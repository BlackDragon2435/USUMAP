"""
Level-up move (learnset) randomizer for Pokemon Ultra Sun / Ultra Moon.

Target GARC
-----------
USUM stores every species/form's level-up moveset in the "wazaoboe"
(level-up) GARC at romfs `a/0/1/3` (GARC index 13). This index was NOT
taken on faith from a reference table - it was confirmed empirically
against a real Ultra Moon RomFS dump, because guessing wrong here would
silently corrupt an unrelated GARC:

  * `a/0/1/3` unpacks to 976 subfiles - exactly the same subfile count as
    the Personal GARC (`a/0/1/7`), i.e. one row per species/form.
  * All 976 subfiles parse cleanly as the Gen 7 Learnset7 structure
    (below) with zero exceptions, for 16,052 total level-up moves.
  * Spot checks decode to the correct real movesets: subfile 1 is
    Bulbasaur (Lv1 Tackle, Lv3 Growl, Lv7 Leech Seed, Lv9 Vine Whip,
    Lv13 PoisonPowder + Sleep Powder, Lv15 Take Down, Lv19 Razor Leaf),
    subfile 4 is Charmander (Lv1 Scratch + Growl, Lv7 Ember, Lv10
    Smokescreen, Lv16 Dragon Rage) and subfile 25 is Pikachu.

The neighbouring candidates were ruled out the same way: `a/0/1/4` is the
evolution GARC, `a/0/1/6` holds only 8 subfiles and `a/0/1/8` (809
subfiles, non-4-byte-aligned) is the egg-move GARC.

Learnset7 binary format
-----------------------
Each subfile is a flat array of 4-byte entries, little-endian:

    u16 move_id
    u16 level

terminated by a sentinel entry of `FF FF FF FF`. Subfile 0 is an empty
(terminator-only) dummy row, mirroring how species IDs are 1-indexed.

Randomization policy
--------------------
Levels are deliberately NOT touched - only the move IDs at each level are
replaced. Keeping the original level schedule preserves the game's
difficulty pacing (a species still learns exactly as many moves, at
exactly the same levels, as it did in vanilla) and avoids any risk of
producing an out-of-order or empty learnset that the engine would have to
cope with.

Two safety rails are applied, both mirroring the Universal Pokemon
Randomizer's long-standing behaviour:

  1. No duplicate moves within a single species' learnset, so a moveset
     can't degenerate into the same move four times.
  2. The earliest move a species learns is forced to be a damaging
     attacking move (see `EARLY_DAMAGING_MOVE_IDS`). Without this, a
     starter can roll four status moves and be literally unable to deal
     damage, which soft-locks the opening hours of the run - you cannot
     win a battle or weaken anything to catch it.

Z-Moves are excluded from the random pool. In Gen 7 they occupy real move
IDs but are not usable as ordinary moves - the engine only ever grants
them through a held Z-Crystal, so handing one out as a level-up move
produces a dead, unusable slot.
"""

from __future__ import annotations

import argparse
import json
import random
import struct

from . import garc_lib

# ---------------------------------------------------------------------------
# GARC location + binary layout
# ---------------------------------------------------------------------------

# a/0/1/3 - see the module docstring for how this was verified.
GARC_INDEX_LEARNSET_USUM = 13

LEARNSET_ENTRY_SIZE = 4
LEARNSET_TERMINATOR = b"\xff\xff\xff\xff"

# Highest valid move ID in Ultra Sun/Ultra Moon (728 = Clangorous Soulblaze),
# matching trainer_randomizer.DEFAULT_MAX_MOVE_ID.
DEFAULT_MAX_MOVE_ID = 728

MAX_LEVEL = 100


# ---------------------------------------------------------------------------
# Move pool restrictions
# ---------------------------------------------------------------------------

# Gen 7 Z-Move IDs. These are real entries in the move table but are only
# ever reachable via a held Z-Crystal, so they are useless (and confusing)
# as level-up moves. Ranges cross-checked against PKHeX's Gen 7 move list:
#   622-658 : the 18 type-generic Z-Moves (two IDs each) + Catastropika
#   695-703 : the signature Z-Moves (Sinister Arrow Raid .. Genesis Supernova)
#   719     : 10,000,000 Volt Thunderbolt
#   723-728 : Light That Burns the Sky .. Clangorous Soulblaze
# Note 704-718 and 720-722 are deliberately NOT banned - those are ordinary
# Gen 7 moves (Shell Trap, Accelerock, Liquidation, Multi-Attack, Mind Blown,
# Plasma Fists, Photon Geyser, ...).
Z_MOVE_IDS = frozenset(range(622, 659)) | frozenset(range(695, 704)) | {719} | frozenset(range(723, 729))

# Struggle is the engine's "you have no usable moves" fallback and must never
# be handed out as a real move.
MOVE_ID_STRUGGLE = 165
MOVE_ID_METRONOME = 118
MOVE_ID_DRAGON_RAGE = 82
MOVE_ID_SONIC_BOOM = 49

BANNED_MOVE_IDS = Z_MOVE_IDS | {0, MOVE_ID_STRUGGLE}

# A curated pool of low-power, universally-usable DAMAGING moves used to
# guarantee every species can actually attack from its very first level-up
# move (see rail #2 in the module docstring). Every ID here is an ordinary
# damaging move that exists in USUM; none are Z-Moves, signature moves, or
# status moves.
EARLY_DAMAGING_MOVE_IDS = (
    33,   # Tackle
    10,   # Scratch
    98,   # Quick Attack
    84,   # Thunder Shock
    52,   # Ember
    55,   # Water Gun
    22,   # Vine Whip
    64,   # Peck
    40,   # Poison Sting
    71,   # Absorb
    16,   # Gust
    145,  # Bubble
    189,  # Mud-Slap
    210,  # Fury Cutter
    122,  # Lick
    175,  # Flail
    360,  # Wake-Up Slap
    233,  # Pursuit
    2,    # Karate Chop
    44,   # Bite
)


# ---------------------------------------------------------------------------
# Parsing / serialization
# ---------------------------------------------------------------------------

def parse_learnset(subfile: bytes) -> list[tuple[int, int]]:
    """
    Decodes one Learnset7 subfile into a list of (move_id, level) pairs,
    stopping at the FF FF FF FF terminator.

    Raises ValueError if the subfile isn't a well-formed learnset, so a
    wrong-GARC mistake fails loudly instead of writing garbage.
    """
    if len(subfile) < LEARNSET_ENTRY_SIZE or len(subfile) % LEARNSET_ENTRY_SIZE != 0:
        raise ValueError(
            f"learnset subfile is {len(subfile)} bytes, which is not a positive multiple of "
            f"{LEARNSET_ENTRY_SIZE} - this does not look like a Gen 7 Learnset7 record."
        )
    if subfile[-LEARNSET_ENTRY_SIZE:] != LEARNSET_TERMINATOR:
        raise ValueError(
            "learnset subfile does not end with the expected FF FF FF FF terminator - "
            "the wrong GARC was almost certainly passed in (expected a/0/1/3)."
        )

    entries: list[tuple[int, int]] = []
    for i in range((len(subfile) - LEARNSET_ENTRY_SIZE) // LEARNSET_ENTRY_SIZE):
        move, level = struct.unpack_from("<HH", subfile, i * LEARNSET_ENTRY_SIZE)
        if move == 0xFFFF:
            break
        entries.append((move, level))
    return entries


def build_learnset(entries: list[tuple[int, int]]) -> bytes:
    """Re-encodes (move_id, level) pairs back into a Learnset7 subfile."""
    out = bytearray()
    for move, level in entries:
        out += struct.pack("<HH", move & 0xFFFF, level & 0xFFFF)
    out += LEARNSET_TERMINATOR
    return bytes(out)


# ---------------------------------------------------------------------------
# Randomization
# ---------------------------------------------------------------------------

def randomize_learnset(
    entries: list[tuple[int, int]],
    rng: random.Random,
    max_move_id: int = DEFAULT_MAX_MOVE_ID,
    banned_moves: frozenset[int] | set[int] | None = None,
    force_damaging_first_move: bool = True,
) -> list[tuple[int, int]]:
    """
    Returns a new list of (move_id, level) pairs with every move ID
    replaced by a random one, preserving the original levels and their
    order exactly.

    No move repeats within the returned learnset, and (when
    `force_damaging_first_move` is set) the entry learned at the lowest
    level is drawn from EARLY_DAMAGING_MOVE_IDS so the species always has
    a way to deal damage.
    """
    if not entries:
        return []

    banned = set(BANNED_MOVE_IDS if banned_moves is None else banned_moves)
    used: set[int] = set()
    new_entries: list[tuple[int, int]] = []

    # `entries` is already sorted by level in vanilla, so index 0 is the
    # earliest move. Guard with min() anyway rather than trusting that.
    first_index = min(range(len(entries)), key=lambda i: entries[i][1])

    for index, (_old_move, level) in enumerate(entries):
        if force_damaging_first_move and index == first_index:
            candidates = [m for m in EARLY_DAMAGING_MOVE_IDS if m not in banned and m not in used]
            move = rng.choice(candidates) if candidates else _roll_move(rng, max_move_id, banned, used)
        else:
            move = _roll_move(rng, max_move_id, banned, used)
        used.add(move)
        new_entries.append((move, level))

    return new_entries


def _roll_move(rng: random.Random, max_move_id: int, banned: set[int], used: set[int]) -> int:
    """
    Picks a random legal, not-yet-used move ID.

    Rejection-samples first (cheap and uniform for the normal case where
    the used set is tiny compared to ~700 legal moves), then falls back to
    an explicit candidate list so this can never spin forever on a species
    with an unusually long learnset or a huge ban list.
    """
    for _ in range(100):
        move = rng.randint(1, max_move_id)
        if move not in banned and move not in used:
            return move

    candidates = [m for m in range(1, max_move_id + 1) if m not in banned and m not in used]
    if not candidates:
        # Every legal move is already in this one learnset - allow a repeat
        # rather than failing the whole patch.
        fallback = [m for m in range(1, max_move_id + 1) if m not in banned]
        return rng.choice(fallback) if fallback else MOVE_ID_STRUGGLE
    return rng.choice(candidates)


def randomize_learnset_garc(
    garc: garc_lib.GARC,
    seed,
    max_move_id: int = DEFAULT_MAX_MOVE_ID,
    banned_moves: frozenset[int] | set[int] | None = None,
    force_damaging_first_move: bool = True,
) -> tuple[list[bytes], int, int]:
    """
    Randomizes every species/form's level-up moveset in an unpacked
    level-up GARC (`a/0/1/3`).

    Returns (files, rows_changed, moves_changed).

    Subfiles that hold no moves (the 1-indexing dummy at index 0) are left
    exactly as-is. A subfile that fails to parse as a learnset raises,
    since that means the wrong GARC was routed here.
    """
    rng = random.Random(seed)
    files = list(garc.files)
    rows_changed = 0
    moves_changed = 0

    for i, subfile in enumerate(files):
        entries = parse_learnset(subfile)
        if not entries:
            continue

        new_entries = randomize_learnset(
            entries,
            rng,
            max_move_id=max_move_id,
            banned_moves=banned_moves,
            force_damaging_first_move=force_damaging_first_move,
        )
        rebuilt = build_learnset(new_entries)
        if rebuilt != subfile:
            files[i] = rebuilt
            rows_changed += 1
            moves_changed += sum(1 for old, new in zip(entries, new_entries) if old[0] != new[0])

    return files, rows_changed, moves_changed


def apply_early_game_moves(
    files: list[bytes],
    species_ids: set[int] | frozenset[int],
) -> tuple[list[bytes], int]:
    """Give each early-safe species a normal damaging move by level 5."""
    out = list(files)
    changed = 0
    banned = {MOVE_ID_DRAGON_RAGE, MOVE_ID_SONIC_BOOM}
    for species_id in species_ids:
        if not 0 < species_id < len(out):
            continue
        entries = parse_learnset(out[species_id])
        safe_entries = [(move, level) for move, level in entries if move not in banned]
        replacement = (EARLY_DAMAGING_MOVE_IDS[species_id % len(EARLY_DAMAGING_MOVE_IDS)], 5)
        if safe_entries:
            first = min(range(len(safe_entries)), key=lambda i: safe_entries[i][1])
            safe_entries[first] = (replacement[0], min(safe_entries[first][1], 5))
        else:
            safe_entries = [replacement]
        rebuilt = build_learnset(safe_entries)
        if rebuilt != out[species_id]:
            out[species_id] = rebuilt
            changed += 1
    return out, changed


def apply_metronome_only(files: list[bytes]) -> tuple[list[bytes], int]:
    """Replace every nonempty species/form learnset with Metronome at level 1."""
    out = list(files)
    changed = 0
    replacement = build_learnset([(MOVE_ID_METRONOME, 1)])
    for index, subfile in enumerate(out):
        if not parse_learnset(subfile):
            continue
        if subfile != replacement:
            out[index] = replacement
            changed += 1
    return out, changed


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize the Gen 7 USUM level-up move (learnset) GARC a/0/1/3, "
        "keeping every species' original level schedule intact."
    )
    parser.add_argument("--input", required=True, help="Path to the source level-up .garc file (a/0/1/3)")
    parser.add_argument("--output", required=True, help="Path to write the modified .garc file to")
    parser.add_argument("--seed", default=None, help="RNG seed (any string/int). Default: nondeterministic.")
    parser.add_argument(
        "--max-move-id",
        type=int,
        default=DEFAULT_MAX_MOVE_ID,
        help=f"Highest move ID to randomize into (default: {DEFAULT_MAX_MOVE_ID})",
    )
    parser.add_argument(
        "--allow-status-first-move",
        action="store_true",
        help="Allow a species' earliest level-up move to be a status move. Off by default because "
        "a starter with no damaging move can soft-lock the opening of a run.",
    )
    parser.add_argument(
        "--banned-moves",
        default="",
        help="Extra comma separated move IDs to exclude from the random pool (Z-Moves and "
        "Struggle are always excluded).",
    )
    parser.add_argument("--json", action="store_true", help="Emit a machine readable JSON summary.")
    args = parser.parse_args()

    extra_banned = {int(x) for x in args.banned_moves.split(",") if x.strip()}
    banned = BANNED_MOVE_IDS | extra_banned

    garc = garc_lib.GARC.unpack_file(args.input)

    files, rows_changed, moves_changed = randomize_learnset_garc(
        garc,
        args.seed,
        max_move_id=args.max_move_id,
        banned_moves=banned,
        force_damaging_first_move=not args.allow_status_first_move,
    )

    garc.pack_to_file(args.output, files)

    if args.json:
        print(json.dumps({
            "input": args.input,
            "output": args.output,
            "seed": args.seed,
            "rows_changed": rows_changed,
            "moves_changed": moves_changed,
            "max_move_id": args.max_move_id,
            "force_damaging_first_move": not args.allow_status_first_move,
        }, indent=2))
    else:
        print(f"Randomized {moves_changed} level-up moves across {rows_changed} species/form rows.")


if __name__ == "__main__":
    main()
