"""
personal_randomizer.py
=========================
Unpacks the Gen 7 Ultra Sun / Ultra Moon "Personal" GARC ("personal",
`a/0/1/7`), which holds each species/form's base stats, types, abilities,
and misc per-species fields. Provides three independently toggleable
*randomization* passes:

    1. randomize_abilities  - reroll Ability 1 / Ability 2 / Hidden Ability
    2. randomize_types      - reroll Type 1 / Type 2
    3. shuffle_base_stats   - permute the 6 base stats amongst themselves
                              (Base Stat Total is mathematically unchanged,
                              since it's the same 6 numbers reordered)

...plus five independently toggleable, non-random *Quality of Life*
sliders (these never touch RNG - they are deterministic transforms driven
directly by player-chosen option values):

    4. apply_exp_yield_multiplier - scale Base EXP Yield by a percentage
    5. apply_minimum_catch_rate   - floor every species' Catch Rate
    6. apply_maximum_hatch_cycles - ceiling every species' Egg Hatch Cycles
    7. apply_friendship_boost     - floor/max every species' Base Friendship
    8. apply_sos_call_rate_boost  - floor/max every species' SOS Call Rate

...then repacks a new GARC for Citra LayeredFS.

---------------------------------------------------------------------------
Byte layout reference (from PersonalInfo.cs / PersonalInfoXY.cs /
PersonalInfoSM.cs - Gen 7 SM/USUM reuse `PersonalInfoSM`, confirmed via
PersonalEditor7.cs; verified against a real dumped Ultra Sun/Ultra Moon
"personal" GARC: 977 subfiles, 976 of which are exactly 0x54 (84) bytes -
one per species/form-table row - plus one oversized trailing subfile that
isn't part of the per-species table and is left completely untouched)
---------------------------------------------------------------------------
Fields touched by this script (offsets from PersonalInfoXY.cs, all still
valid for the 0x54-byte PersonalInfoSM layout since PersonalInfoSM only
overrides/appends fields after 0x28 - see PersonalInfoSM.cs):

    0x00  HP    (u8)
    0x01  ATK   (u8)
    0x02  DEF   (u8)
    0x03  SPE   (u8)   (in-game "Speed" - note pk3DS's odd HP/ATK/DEF/SPE/SPA/SPD order)
    0x04  SPA   (u8)
    0x05  SPD   (u8)
    0x06  Type1 (u8)
    0x07  Type2 (u8)
    0x08  CatchRate (u8)
    0x13  HatchCycles (u8)
    0x14  BaseFriendship (u8)
    0x18  Ability1 (u8)
    0x19  Ability2 (u8)
    0x1A  AbilityHidden (u8)
    0x1B  SOS Call Rate (u8, PersonalInfo7.cs's legacy `EscapeRate` name -
          see OFS_SOS_CALL_RATE below)
    0x22  BaseEXP (u16, little-endian - NOT a single byte; see
          apply_exp_yield_multiplier()'s own docstring for why this
          matters for overflow clamping)

Untouched fields (EVs, items, egg groups, forme info, height/weight,
TM/HM learnsets, tutors, etc.) are all preserved byte-for-byte.

Special-case parity with pk3DS's own PersonalRandomizer.cs: any row whose
HP stat == 1 (i.e. Shedinja) is skipped by the stat-shuffle pass, since
Shedinja's entire gimmick (1 HP, OHKO immunity) depends on that exact value.
"""

from __future__ import annotations

import argparse
import json
import random

from . import garc_lib

# ---------------------------------------------------------------------------
# PersonalInfoSM byte layout (subset touched by this script)
# ---------------------------------------------------------------------------

PERSONAL_STRUCT_SIZE = 0x54

OFS_HP = 0x00
OFS_ATK = 0x01
OFS_DEF = 0x02
OFS_SPE = 0x03
OFS_SPA = 0x04
OFS_SPD = 0x05
STAT_OFFSETS = [OFS_HP, OFS_ATK, OFS_DEF, OFS_SPE, OFS_SPA, OFS_SPD]

OFS_TYPE1 = 0x06
OFS_TYPE2 = 0x07

# PersonalInfoXY.cs: `CatchRate => Data[0x08]`.
OFS_CATCH_RATE = 0x08

# PersonalInfoXY.cs: `HatchCycles => Data[0x13]` / `BaseFriendship => Data[0x14]`.
OFS_HATCH_CYCLES = 0x13
OFS_BASE_FRIENDSHIP = 0x14

OFS_ABILITY1 = 0x18
OFS_ABILITY2 = 0x19
OFS_ABILITY_HIDDEN = 0x1A

# PersonalInfo7.cs still calls byte 0x1B `EscapeRate` (the name it carried
# in Gen 1-6, where it controlled wild-battle flee chance), but Gen 7
# repurposed it: it is the species' SOS Call Rate, i.e. how often a wild
# Pokemon of this species calls for help mid-battle. This is not
# guesswork - pk3DS's own Gen 7 Personal editor binds its "Modify SOS Call
# Rate" control (`CHK_CallRate`/`NUD_CallRate`, max 255) directly to this
# field:
#     PersonalEditor7.cs:222  TB_CallRate.Text = sm.EscapeRate.ToString("000");
#     PersonalEditor7.cs:308  pkm.EscapeRate = Convert.ToByte(TB_CallRate.Text);
# Raising it for every species makes SOS chaining (the only source of Hidden
# Abilities, egg moves, boosted-IV allies, and several evolution-only
# species in USUM) drastically faster natively, with no in-battle setup.
OFS_SOS_CALL_RATE = 0x1B

# PersonalInfoXY.cs: `BaseEXP => BitConverter.ToUInt16(Data, 0x22)` - a real
# 16-bit little-endian field (max vanilla value is Blissey's 608), NOT the
# single byte the multiplier math might suggest. Overflow is clamped at
# 0xFFFF (65535) defensively, though in practice even a 500% multiplier on
# the highest vanilla BaseEXP never comes close to that ceiling.
OFS_BASE_EXP = 0x22
BASE_EXP_MAX_VALUE = 0xFFFF

# QoL slider constants.
FRIENDSHIP_HIGH_FLOOR = 160     # "High": every species' Base Friendship >= 160
FRIENDSHIP_MAXIMUM_VALUE = 255  # "Maximum": every species' Base Friendship == 255
FRIENDSHIP_BOOST_MODES = ("vanilla", "high", "maximum")

# SOS Call Rate slider (byte 0x1B - see OFS_SOS_CALL_RATE above).
# "frequent" floors every species to 15, which is exactly the value
# pk3DS's own "Modify SOS Call Rate" spinner ships pre-filled with
# (PersonalEditor7.Designer.cs: NUD_CallRate.Value = 15, Maximum = 255) -
# noticeably faster chaining while still leaving some battles call-free.
# "always" sets the byte to the real maximum 255, so essentially every
# eligible wild Pokemon attempts a call. In USUM this does NOT replace the
# Adrenaline Orb's separate battle flag: without using an Orb, only one ally
# may successfully join per battle. The Archipelago client supplies Orbs
# when either boosted mode is selected; see options.py/usum_memory_client.py.
SOS_CALL_RATE_FREQUENT_FLOOR = 15
SOS_CALL_RATE_MAXIMUM_VALUE = 255
SOS_CALL_RATE_MODES = ("vanilla", "frequent", "always")

# Gen 7 has 18 types (0=Normal .. 17=Fairy).
TYPE_COUNT = 18

# Tables7.cs: MaxAbilityID_7_USUM = 233. Ability ID 0 is "no ability" and
# is never used by pk3DS's own randomizer (it always rerolls into [1, Max]).
MAX_ABILITY_ID_USUM = 233
WONDER_GUARD_ID = 25

# These abilities are hardcoded by the game engine to a specific species'
# forme-change / forme-swap table entry (Multitype -> Arceus/plate table,
# Battle Bond -> Greninja's Ash-form table, Schooling -> Wishiwashi,
# Shields Down -> Minior, Disguise -> Mimikyu, Stance Change -> Aegislash,
# Zen Mode -> Darmanitan, Power Construct -> Zygarde, RKS System ->
# Silvally). If one of these lands on a species that doesn't have the
# matching forme table entry, the game tries to resolve a forme index
# that doesn't exist as soon as that Pokemon is loaded (e.g. right when a
# save is loaded and the party/overworld actors are parsed) and hits a
# fatal internal assert/Break. They are excluded unconditionally - there
# is no legitimate reason to ever randomize one of these onto an
# unrelated species.
#
# IDs below are the actual PKHeX.Core `Ability` enum ordinals (verified
# directly against 4_Databases/PKHeX-master/PKHeX.Core/Game/Enums/Ability.cs
# - Ability is a 0-indexed C# enum, so an ability's ID is simply its
# position in that file counting from `None` = 0). Gen 8's Gulp Missile
# (Cramorant) is intentionally NOT listed: its real ID (241) is already
# above MAX_ABILITY_ID_USUM (233) and was never reachable in Gen 7 USUM
# data in the first place.
MECHANIC_LOCKED_ABILITY_IDS = {
    121,  # Multitype (Arceus)
    161,  # Zen Mode (Darmanitan)
    176,  # Stance Change (Aegislash)
    197,  # Shields Down (Minior)
    208,  # Schooling (Wishiwashi)
    209,  # Disguise (Mimikyu)
    210,  # Battle Bond (Greninja)
    211,  # Power Construct (Zygarde)
    225,  # RKS System (Silvally)
}


def _is_shedinja(data: bytes) -> bool:
    return data[OFS_HP] == 1


# ---------------------------------------------------------------------------
# Pass 1: Abilities
# ---------------------------------------------------------------------------

def randomize_abilities(
    data: bytearray, rng: random.Random, allow_wonder_guard: bool = True, banned_abilities: set[int] | None = None
) -> None:
    banned = MECHANIC_LOCKED_ABILITY_IDS | (banned_abilities or set())

    def roll() -> int:
        while True:
            candidate = rng.randint(1, MAX_ABILITY_ID_USUM)
            if candidate == WONDER_GUARD_ID and not allow_wonder_guard:
                continue
            if candidate in banned:
                continue
            return candidate

    data[OFS_ABILITY1] = roll()
    data[OFS_ABILITY2] = roll()
    data[OFS_ABILITY_HIDDEN] = roll()


# ---------------------------------------------------------------------------
# Pass 2: Types
# ---------------------------------------------------------------------------

def randomize_types(data: bytearray, rng: random.Random, same_type_chance: float = 50.0) -> None:
    type1 = rng.randrange(TYPE_COUNT)
    if rng.uniform(0, 100) < same_type_chance:
        type2 = type1
    else:
        type2 = rng.randrange(TYPE_COUNT)
    data[OFS_TYPE1] = type1
    data[OFS_TYPE2] = type2


# ---------------------------------------------------------------------------
# Pass 3: Base stat shuffle (BST-preserving)
# ---------------------------------------------------------------------------

def shuffle_base_stats(data: bytearray, rng: random.Random) -> None:
    if _is_shedinja(bytes(data)):
        return  # Don't touch Shedinja's 1 HP.
    stats = [data[o] for o in STAT_OFFSETS]
    rng.shuffle(stats)
    for offset, value in zip(STAT_OFFSETS, stats):
        data[offset] = value


# ---------------------------------------------------------------------------
# Quality of Life passes (deterministic - no RNG involved). Each function
# returns True if it actually changed the row's byte(s), False if the row
# was already at/above/below the target and was left untouched, so the
# caller can report an accurate "N species affected" summary.
# ---------------------------------------------------------------------------

def apply_exp_yield_multiplier(data: bytearray, multiplier_percent: int) -> bool:
    """
    Scale this species' Base EXP Yield (a real 16-bit little-endian field
    at 0x22 - see OFS_BASE_EXP's own comment, NOT a single byte) by
    `multiplier_percent / 100`, floor-dividing and clamping to
    BASE_EXP_MAX_VALUE (0xFFFF) so a value can never wrap around to a
    tiny number on write. multiplier_percent == 100 is a no-op.
    """
    if multiplier_percent == 100:
        return False
    original = data[OFS_BASE_EXP] | (data[OFS_BASE_EXP + 1] << 8)
    scaled = min((original * multiplier_percent) // 100, BASE_EXP_MAX_VALUE)
    if scaled == original:
        return False
    data[OFS_BASE_EXP] = scaled & 0xFF
    data[OFS_BASE_EXP + 1] = (scaled >> 8) & 0xFF
    return True


def apply_minimum_catch_rate(data: bytearray, minimum_catch_rate: int) -> bool:
    """Floor this species' Catch Rate byte up to `minimum_catch_rate` if it's currently lower."""
    if data[OFS_CATCH_RATE] < minimum_catch_rate:
        data[OFS_CATCH_RATE] = minimum_catch_rate
        return True
    return False


def apply_maximum_hatch_cycles(data: bytearray, maximum_hatch_cycles: int) -> bool:
    """Cap this species' Egg Hatch Cycles byte down to `maximum_hatch_cycles` if it's currently higher."""
    if data[OFS_HATCH_CYCLES] > maximum_hatch_cycles:
        data[OFS_HATCH_CYCLES] = maximum_hatch_cycles
        return True
    return False


def apply_friendship_boost(data: bytearray, mode: str) -> bool:
    """
    mode == "vanilla": no-op.
    mode == "high": floor this species' Base Friendship up to
        FRIENDSHIP_HIGH_FLOOR (160) if it's currently lower - matches the
        real friendship-evolution threshold (e.g. Golbat -> Crobat,
        Riolu -> Lucario both require friendship >= 160), so "High"
        guarantees every species could theoretically friendship-evolve
        without needing to be walked/battled up from a low starting value.
    mode == "maximum": set this species' Base Friendship to exactly
        FRIENDSHIP_MAXIMUM_VALUE (255), the real maximum byte value, so
        any friendship-evolution species evolves on its very next level up.
    """
    if mode == "vanilla":
        return False
    if mode == "high":
        if data[OFS_BASE_FRIENDSHIP] < FRIENDSHIP_HIGH_FLOOR:
            data[OFS_BASE_FRIENDSHIP] = FRIENDSHIP_HIGH_FLOOR
            return True
        return False
    if mode == "maximum":
        if data[OFS_BASE_FRIENDSHIP] != FRIENDSHIP_MAXIMUM_VALUE:
            data[OFS_BASE_FRIENDSHIP] = FRIENDSHIP_MAXIMUM_VALUE
            return True
        return False
    raise ValueError(f"Unknown friendship boost mode {mode!r}, expected one of {FRIENDSHIP_BOOST_MODES}")


def apply_sos_call_rate_boost(data: bytearray, mode: str) -> bool:
    """
    Adjusts this species' SOS Call Rate byte (0x1B in the 0x54-byte
    PersonalInfo7 struct - see OFS_SOS_CALL_RATE, confirmed against
    pk3DS's own Gen 7 "Modify SOS Call Rate" control).

    mode == "vanilla": no-op.
    mode == "frequent": floor the byte up to SOS_CALL_RATE_FREQUENT_FLOOR
        (15, pk3DS's own pre-filled suggestion) if it's currently lower.
    mode == "always": set the byte to SOS_CALL_RATE_MAXIMUM_VALUE (255,
        the real maximum for this u8 field), making SOS chaining about as
        fast as the engine natively allows.

    Returns True only if the byte actually changed, so the caller can
    report an accurate "N species affected" count.
    """
    if mode == "vanilla":
        return False
    if mode == "frequent":
        if data[OFS_SOS_CALL_RATE] < SOS_CALL_RATE_FREQUENT_FLOOR:
            data[OFS_SOS_CALL_RATE] = SOS_CALL_RATE_FREQUENT_FLOOR
            return True
        return False
    if mode == "always":
        if data[OFS_SOS_CALL_RATE] != SOS_CALL_RATE_MAXIMUM_VALUE:
            data[OFS_SOS_CALL_RATE] = SOS_CALL_RATE_MAXIMUM_VALUE
            return True
        return False
    raise ValueError(f"Unknown SOS call rate mode {mode!r}, expected one of {SOS_CALL_RATE_MODES}")


# ---------------------------------------------------------------------------
# Top-level GARC processing
# ---------------------------------------------------------------------------

def randomize_personal_garc(
    garc: garc_lib.GARC,
    seed,
    do_abilities: bool = True,
    do_types: bool = True,
    do_stats: bool = True,
    allow_wonder_guard: bool = True,
    banned_abilities: set[int] | None = None,
    same_type_chance: float = 50.0,
    exp_yield_multiplier: int = 100,
    minimum_catch_rate: int = 3,
    maximum_hatch_cycles: int = 120,
    friendship_boost: str = "vanilla",
    sos_call_rate: str = "vanilla",
) -> tuple[list[bytes], int, dict[str, int]]:
    """
    Runs the 3 randomization passes (gated individually by do_abilities/
    do_types/do_stats, as before) AND the 5 deterministic Quality of Life
    passes (always attempted per-row, but each is itself a no-op at its
    "vanilla" default value: exp_yield_multiplier=100,
    minimum_catch_rate=3, maximum_hatch_cycles=120,
    friendship_boost="vanilla", sos_call_rate="vanilla" - see options.py
    for how these map from the player's chosen Range/Choice YAML values)
    over every real per-species row in the Personal GARC.

    Returns (files, rows_changed, qol_summary) where qol_summary is a
    dict of {"exp_yield": N, "catch_rate": N, "hatch_cycles": N,
    "friendship": N, "sos_call_rate": N} counting how many species rows
    each QoL pass actually modified (as opposed to rows that were already
    compliant).
    """
    rng = random.Random(seed)
    files = list(garc.files)
    rows_changed = 0
    qol_summary = {
        "exp_yield": 0,
        "catch_rate": 0,
        "hatch_cycles": 0,
        "friendship": 0,
        "sos_call_rate": 0,
    }

    for i, subfile in enumerate(files):
        if len(subfile) != PERSONAL_STRUCT_SIZE:
            continue  # Not a normal per-species row (e.g. the trailing oversized blob).

        data = bytearray(subfile)
        row_touched = False

        if do_abilities:
            randomize_abilities(data, rng, allow_wonder_guard=allow_wonder_guard, banned_abilities=banned_abilities)
            row_touched = True
        if do_types:
            randomize_types(data, rng, same_type_chance=same_type_chance)
            row_touched = True
        if do_stats:
            shuffle_base_stats(data, rng)
            row_touched = True

        if apply_exp_yield_multiplier(data, exp_yield_multiplier):
            qol_summary["exp_yield"] += 1
            row_touched = True
        if apply_minimum_catch_rate(data, minimum_catch_rate):
            qol_summary["catch_rate"] += 1
            row_touched = True
        if apply_maximum_hatch_cycles(data, maximum_hatch_cycles):
            qol_summary["hatch_cycles"] += 1
            row_touched = True
        if apply_friendship_boost(data, friendship_boost):
            qol_summary["friendship"] += 1
            row_touched = True
        if apply_sos_call_rate_boost(data, sos_call_rate):
            qol_summary["sos_call_rate"] += 1
            row_touched = True

        if row_touched:
            files[i] = bytes(data)
            rows_changed += 1

    return files, rows_changed, qol_summary


OFS_TM_BITS = 0x28  # 100 TM compatibility bits (TM01 = bit 0), verified on Mew/Magikarp rows
TM_COUNT = 100
TM_COMPATIBILITY_MODES = ("vanilla", "random", "full")


def apply_tm_compatibility(files: list[bytes], seed, mode: str) -> tuple[list[bytes], int]:
    """
    Rewrite every species row's TM compatibility bits.

    ``random`` gives each TM an independent 50% chance per row; ``full``
    makes every species compatible with every TM. Uses its own RNG stream
    so enabling it never shifts the ability/type/stat rolls of a seed.
    """
    if mode == "vanilla":
        return list(files), 0
    if mode not in TM_COMPATIBILITY_MODES:
        raise ValueError(f"Unknown TM compatibility mode {mode!r}.")
    rng = random.Random(f"{seed}:tm_compatibility")
    out = list(files)
    changed = 0
    for index, subfile in enumerate(out):
        if index == 0 or len(subfile) != PERSONAL_STRUCT_SIZE:
            continue
        data = bytearray(subfile)
        bits = (1 << TM_COUNT) - 1 if mode == "full" else rng.getrandbits(TM_COUNT)
        current = int.from_bytes(data[OFS_TM_BITS:OFS_TM_BITS + 16], "little")
        merged = (current & ~((1 << TM_COUNT) - 1)) | bits
        data[OFS_TM_BITS:OFS_TM_BITS + 16] = merged.to_bytes(16, "little")
        if bytes(data) != subfile:
            out[index] = bytes(data)
            changed += 1
    return out, changed


def species_types(files: list[bytes]) -> dict[int, tuple[int, int]]:
    """Row index -> (type1, type2) for every per-species Personal row."""
    return {
        index: (subfile[OFS_TYPE1], subfile[OFS_TYPE2])
        for index, subfile in enumerate(files)
        if len(subfile) == PERSONAL_STRUCT_SIZE
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize the Gen 7 USUM Personal table (abilities, types, and/or base stats), "
        "and/or apply deterministic Quality of Life adjustments (EXP yield, catch rate, "
        "hatch cycles, friendship, SOS call rate)."
    )
    parser.add_argument("--input", required=True, help="Path to the source personal .garc file")
    parser.add_argument("--output", required=True, help="Path to write the modified .garc file to")
    parser.add_argument("--seed", default=None, help="RNG seed (any string/int). Default: nondeterministic.")

    parser.add_argument("--no-abilities", action="store_true", help="Disable the ability randomization pass.")
    parser.add_argument("--no-types", action="store_true", help="Disable the type randomization pass.")
    parser.add_argument("--no-stats", action="store_true", help="Disable the base-stat shuffle pass.")

    parser.add_argument(
        "--exclude-wonder-guard",
        action="store_true",
        help="Never roll Wonder Guard (ability ID 25) as a random ability. "
        "pk3DS itself allows it by default, so this is off (allowed) unless set.",
    )
    parser.add_argument(
        "--banned-abilities",
        default="",
        help="Comma separated ability IDs to exclude from the random ability pool.",
    )
    parser.add_argument(
        "--same-type-chance",
        type=float,
        default=50.0,
        help="Percent chance (0-100) that a species' second type is rerolled to match its "
        "(new) first type rather than being independently random. Default: 50.",
    )
    parser.add_argument(
        "--exp-yield-multiplier",
        type=int,
        default=100,
        help="Percentage to scale every species' Base EXP Yield by (100-500). Default: 100 (vanilla).",
    )
    parser.add_argument(
        "--minimum-catch-rate",
        type=int,
        default=3,
        help="Floor every species' Catch Rate byte up to this value if it's lower (3-255). Default: 3 (vanilla).",
    )
    parser.add_argument(
        "--maximum-hatch-cycles",
        type=int,
        default=120,
        help="Cap every species' Egg Hatch Cycles byte down to this value if it's higher (1-120). "
        "Default: 120 (vanilla).",
    )
    parser.add_argument(
        "--friendship-boost",
        choices=FRIENDSHIP_BOOST_MODES,
        default="vanilla",
        help="Base Friendship QoL mode: 'vanilla' (no change), 'high' (floor to 160), "
        "'maximum' (set to 255). Default: vanilla.",
    )
    parser.add_argument(
        "--sos-call-rate",
        choices=SOS_CALL_RATE_MODES,
        default="vanilla",
        help="SOS Call Rate QoL mode: 'vanilla' (no change), 'frequent' (floor to 15), "
        "'always' (set to 255). Default: vanilla.",
    )
    parser.add_argument(
        "--summary-out",
        help="Write a small JSON summary (rows changed, settings used) to this path.",
    )

    args = parser.parse_args()

    banned = {int(x) for x in args.banned_abilities.split(",") if x.strip()}

    garc = garc_lib.GARC.unpack_file(args.input)
    new_files, rows_changed, qol_summary = randomize_personal_garc(
        garc,
        args.seed,
        do_abilities=not args.no_abilities,
        do_types=not args.no_types,
        do_stats=not args.no_stats,
        allow_wonder_guard=not args.exclude_wonder_guard,
        banned_abilities=banned,
        same_type_chance=args.same_type_chance,
        exp_yield_multiplier=args.exp_yield_multiplier,
        minimum_catch_rate=args.minimum_catch_rate,
        maximum_hatch_cycles=args.maximum_hatch_cycles,
        friendship_boost=args.friendship_boost,
        sos_call_rate=args.sos_call_rate,
    )

    if args.summary_out:
        with open(args.summary_out, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "rows_changed": rows_changed,
                    "abilities": not args.no_abilities,
                    "types": not args.no_types,
                    "stats": not args.no_stats,
                    "allow_wonder_guard": not args.exclude_wonder_guard,
                    "banned_abilities": sorted(banned),
                    "same_type_chance": args.same_type_chance,
                    "exp_yield_multiplier": args.exp_yield_multiplier,
                    "minimum_catch_rate": args.minimum_catch_rate,
                    "maximum_hatch_cycles": args.maximum_hatch_cycles,
                    "friendship_boost": args.friendship_boost,
                    "sos_call_rate": args.sos_call_rate,
                    "qol_summary": qol_summary,
                },
                f,
                indent=2,
            )

    print(f"Randomized/adjusted {rows_changed} personal-table rows.")
    print(
        f"Passes: abilities={not args.no_abilities}, types={not args.no_types}, "
        f"stats={not args.no_stats}"
    )
    print(
        f"QoL: exp_yield x{args.exp_yield_multiplier}% ({qol_summary['exp_yield']} species changed), "
        f"min_catch_rate={args.minimum_catch_rate} ({qol_summary['catch_rate']} species changed), "
        f"max_hatch_cycles={args.maximum_hatch_cycles} ({qol_summary['hatch_cycles']} species changed), "
        f"friendship_boost={args.friendship_boost} ({qol_summary['friendship']} species changed), "
        f"sos_call_rate={args.sos_call_rate} ({qol_summary['sos_call_rate']} species changed)"
    )

    garc.pack_to_file(args.output, new_files)
    print(f"Wrote modified personal GARC to: {args.output}")


if __name__ == "__main__":
    main()
