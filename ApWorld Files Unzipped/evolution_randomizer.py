"""
evolution_randomizer.py
=========================
Unpacks the Gen 7 Ultra Sun / Ultra Moon evolution GARC ("evolution",
`a/0/1/4`), randomizes the target 'evolved species' ID for every defined
evolution slot on every species/form, and repacks a new GARC for Citra
LayeredFS.

---------------------------------------------------------------------------
Byte layout reference (from Evolutions.cs's `EvolutionSet7`; verified
against a real dumped Ultra Sun/Ultra Moon "evolution" GARC: 976 subfiles,
64 bytes each)
---------------------------------------------------------------------------
"evolution" GARC: one 64-byte subfile per species/form-table row (976 rows,
matching the "personal" table's row count - i.e. index N here lines up with
personal-table row N, NOT necessarily raw National Dex number once alt
forms are involved).

Each 64-byte subfile holds exactly 8 evolution "slots" of 8 bytes each
(`EvolutionSet7.ENTRY_COUNT = 8`, `ENTRY_SIZE = 8`):

    0x0  Method   (u16) - evolution trigger (level-up, item, trade, etc.)
    0x2  Argument (u16) - trigger-specific parameter (level #, item ID, ...)
    0x4  Species  (u16) - the National Dex # of the Pokemon evolved INTO
    0x6  Form     (i8)  - specific form of the target species (-1 = n/a)
    0x7  Level    (u8)  - used by some trigger methods

A slot with Species == 0 means "no evolution defined" and is left alone.
This script only rewrites the Species field (and resets Form to 0 so it
doesn't point at a form that doesn't exist on the new target species) -
Method/Argument/Level are left untouched so the trigger condition for the
evolution keeps making sense (e.g. a level-up evolution still triggers at
the same level, an item evolution still asks for the same item).
"""

from __future__ import annotations

import argparse
import json
import random
import struct

from . import garc_lib

# ---------------------------------------------------------------------------
# EvolutionSet7 byte layout
# ---------------------------------------------------------------------------

ENTRY_SIZE = 8
ENTRY_COUNT = 8
SUBFILE_SIZE = ENTRY_SIZE * ENTRY_COUNT  # 64

OFS_METHOD = 0x0
OFS_ARGUMENT = 0x2
OFS_SPECIES = 0x4
OFS_FORM = 0x6
OFS_LEVEL = 0x7

MAX_SPECIES_ID_USUM = 807

# Gen 7 method IDs from UPR-ZX EvolutionType / Gen7RomHandler.
METHOD_LEVEL = 4
METHOD_USE_ITEM = 8
TRADE_METHODS = frozenset((5, 6, 7))
STANDARDIZED_TRADE_LEVEL = 36

# Friendship methods (1 = any time, 2 = day, 3 = night) and the three
# location methods (25 = magnetic field, 26 = Moss Rock, 27 = Ice Rock),
# verified against the vanilla a/0/1/4 rows for Eevee, Magneton, Nosepass,
# Charjabug, Golbat, Pichu and Munchlax.
FRIENDSHIP_METHODS = frozenset((1, 2, 3))
EASED_FRIENDSHIP_LEVEL = 25
ITEM_SUN_STONE = 80
ITEM_MOON_STONE = 81
LOCATION_METHOD_ITEMS = {25: 83, 26: 85, 27: 849}  # Thunder, Leaf, Ice Stone

# Copied verbatim from pk3DS.Core/Legality/Legal.cs (Legendary_USUM / Mythical_USUM).
LEGENDARY_USUM = [
    144, 145, 146, 150, 243, 244, 245, 249, 250, 377, 378, 379, 380, 381, 382, 383, 384,
    480, 481, 482, 483, 484, 485, 486, 487, 488, 638, 639, 640, 641, 642, 643, 644, 645, 646,
    716, 717, 718,
    773, 785, 786, 787, 788, 791, 792, 793, 794, 795, 796, 797, 798, 799, 800,
    804, 805, 806,
]
MYTHICAL_USUM = [
    151, 251, 385, 386, 489, 490, 491, 492, 493, 494, 647, 648, 649, 719, 720, 721,
    801, 802,
    807,
]
RESTRICTED_SPECIES = sorted(set(LEGENDARY_USUM) | set(MYTHICAL_USUM))


def build_target_pool(allow_legendaries: bool) -> list[int]:
    pool = list(range(1, MAX_SPECIES_ID_USUM + 1))
    if not allow_legendaries:
        restricted = set(RESTRICTED_SPECIES)
        pool = [s for s in pool if s not in restricted]
    return pool


def standardize_trade_evolutions(
    files: list[bytes],
    level: int = STANDARDIZED_TRADE_LEVEL,
) -> tuple[list[bytes], list[tuple[int, int, int, int]]]:
    """
    Convert every Gen 7 trade evolution method (plain trade, held-item
    trade, and paired/special trade) into an ordinary level evolution.

    The evolved species and form are preserved. The trigger-specific
    argument is cleared and the level byte is set to ``level``.
    Returns ``(new_files, changes)`` where each change is
    ``(row, slot, old_method, target_species)``.
    """
    if not 1 <= level <= 100:
        raise ValueError(f"Evolution level must be in 1..100, got {level}.")

    out = list(files)
    changes: list[tuple[int, int, int, int]] = []
    for row_index, subfile in enumerate(out):
        if len(subfile) != SUBFILE_SIZE:
            continue

        data = bytearray(subfile)
        modified = False
        for slot in range(ENTRY_COUNT):
            base = slot * ENTRY_SIZE
            method = struct.unpack_from("<H", data, base + OFS_METHOD)[0]
            target = struct.unpack_from("<H", data, base + OFS_SPECIES)[0]
            if not target or method not in TRADE_METHODS:
                continue

            struct.pack_into("<H", data, base + OFS_METHOD, METHOD_LEVEL)
            struct.pack_into("<H", data, base + OFS_ARGUMENT, 0)
            data[base + OFS_LEVEL] = level
            changes.append((row_index, slot, method, target))
            modified = True

        if modified:
            out[row_index] = bytes(data)

    return out, changes


def ease_friendship_and_location_evolutions(
    files: list[bytes],
) -> tuple[list[bytes], list[tuple[int, int, int, int]]]:
    """
    Replace friendship and location-only evolutions with reliable triggers.

    Friendship evolutions become a plain level-25 evolution, except on rows
    that hold both a day and a night friendship branch (Eevee), where day
    becomes a Sun Stone and night a Moon Stone so both targets stay
    reachable. Location evolutions become the matching evolution stone.
    Returns ``(new_files, changes)`` with ``(row, slot, old_method, target)``.
    """
    out = list(files)
    changes: list[tuple[int, int, int, int]] = []
    for row_index, subfile in enumerate(out):
        if len(subfile) != SUBFILE_SIZE:
            continue
        data = bytearray(subfile)
        methods = {
            struct.unpack_from("<H", data, slot * ENTRY_SIZE + OFS_METHOD)[0]
            for slot in range(ENTRY_COUNT)
            if struct.unpack_from("<H", data, slot * ENTRY_SIZE + OFS_SPECIES)[0]
        }
        split_day_night = {2, 3} <= methods
        modified = False
        for slot in range(ENTRY_COUNT):
            base = slot * ENTRY_SIZE
            method = struct.unpack_from("<H", data, base + OFS_METHOD)[0]
            target = struct.unpack_from("<H", data, base + OFS_SPECIES)[0]
            if not target:
                continue
            if method in FRIENDSHIP_METHODS and not (split_day_night and method in (2, 3)):
                new_method, argument, level = METHOD_LEVEL, 0, EASED_FRIENDSHIP_LEVEL
            elif method in (2, 3):
                new_method, argument, level = (
                    METHOD_USE_ITEM, ITEM_SUN_STONE if method == 2 else ITEM_MOON_STONE, 0
                )
            elif method in LOCATION_METHOD_ITEMS:
                new_method, argument, level = METHOD_USE_ITEM, LOCATION_METHOD_ITEMS[method], 0
            else:
                continue
            struct.pack_into("<H", data, base + OFS_METHOD, new_method)
            struct.pack_into("<H", data, base + OFS_ARGUMENT, argument)
            data[base + OFS_LEVEL] = level
            changes.append((row_index, slot, method, target))
            modified = True
        if modified:
            out[row_index] = bytes(data)
    return out, changes


def randomize_evolution_garc(
    garc: garc_lib.GARC, seed, allow_legendaries: bool = False
) -> tuple[list[bytes], list[tuple[int, int, int, int]]]:
    """
    Returns (new_files, changes) where changes is a list of
    (row_index, slot_index, old_species, new_species) for every slot that
    was actually rewritten.
    """
    rng = random.Random(seed)
    pool = build_target_pool(allow_legendaries)
    if not pool:
        raise ValueError("Target species pool is empty - check exclusion settings.")

    files = list(garc.files)
    changes: list[tuple[int, int, int, int]] = []

    for row_index, subfile in enumerate(files):
        if len(subfile) != SUBFILE_SIZE:
            # Not a normal 8-slot evolution table row - leave untouched.
            continue

        data = bytearray(subfile)
        modified = False

        for slot in range(ENTRY_COUNT):
            base = slot * ENTRY_SIZE
            (old_species,) = struct.unpack_from("<H", data, base + OFS_SPECIES)
            if old_species == 0:
                continue  # No evolution defined in this slot.

            new_species = rng.choice(pool)
            struct.pack_into("<H", data, base + OFS_SPECIES, new_species)
            data[base + OFS_FORM] = 0  # Reset to base form of the new target species.
            changes.append((row_index, slot, old_species, new_species))
            modified = True

        files[row_index] = bytes(data) if modified else subfile

    return files, changes


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize the Gen 7 USUM evolution target species table."
    )
    parser.add_argument("--input", required=True, help="Path to the source evolution .garc file")
    parser.add_argument("--output", required=True, help="Path to write the modified .garc file to")
    parser.add_argument("--seed", default=None, help="RNG seed (any string/int). Default: nondeterministic.")
    parser.add_argument(
        "--allow-legendary-evolutions",
        action="store_true",
        help="Allow Legendary/Mythical species (Legendary_USUM + Mythical_USUM from Tables7.cs/Legal.cs) "
        "to be chosen as evolution targets. Off by default.",
    )
    parser.add_argument(
        "--changes-out",
        help="Write the list of (row, slot, old_species, new_species) changes out to a JSON file.",
    )
    args = parser.parse_args()

    garc = garc_lib.GARC.unpack_file(args.input)
    new_files, changes = randomize_evolution_garc(
        garc, args.seed, allow_legendaries=args.allow_legendary_evolutions
    )

    if args.changes_out:
        with open(args.changes_out, "w", encoding="utf-8") as f:
            json.dump(
                [
                    {"row": r, "slot": s, "old_species": o, "new_species": n}
                    for r, s, o, n in changes
                ],
                f,
                indent=2,
            )

    print(f"Randomized {len(changes)} evolution slots across {len(new_files)} table rows.")
    print(f"Legendary/Mythical evolution targets allowed: {args.allow_legendary_evolutions}")

    garc.pack_to_file(args.output, new_files)
    print(f"Wrote modified evolution GARC to: {args.output}")


if __name__ == "__main__":
    main()
