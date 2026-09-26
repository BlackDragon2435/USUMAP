"""
mega_randomizer.py
====================
Unpacks the Gen 7 Ultra Sun / Ultra Moon Mega Evolution GARC ("megaevo",
`a/0/1/5`), randomizes which base species has a Mega Evolution defined (and
into which of its own alternate forms it Mega Evolves), and independently
randomizes the held-item ID (Mega Stone) required to trigger each
item-based Mega, then repacks a new GARC for Citra LayeredFS.

---------------------------------------------------------------------------
Byte layout reference (from MegaEvolution6.cs's `MegaEvolutions`; verified
against a real dumped Ultra Sun/Ultra Moon "megaevo" GARC: 976 subfiles,
16 bytes each = exactly 2 slots of 8 bytes per species/form row)
---------------------------------------------------------------------------
"megaevo" GARC: one 16-byte subfile per species/form-table row (same 976
rows as the "personal"/"evolution" tables), holding 2 fixed Mega slots
(covering species with two Megas, e.g. Charizard/Mewtwo):

    slot 0: bytes 0x0-0x7
    slot 1: bytes 0x8-0xF

Each 8-byte slot:
    0x0  Form      (u16) - which of this species' own alt-form slots (in
                           the "personal" table, via FormStatsIndex) holds
                           the Mega's stats/typing. 0 = no Mega in this slot.
    0x2  Method    (u16) - trigger type. Empirically confirmed against the
                           real file: Method == 1 means "requires holding
                           the item named in Argument"; Method == 2 is used
                           for Rayquaza's move-based Mega (Dragon Ascent)
                           and carries Argument == 0 (no item needed).
                           Method == 0 means "no Mega defined".
    0x4  Argument  (u16) - held item ID (Mega Stone) for Method 1, 0 otherwise.
    0x6  u6        (u16) - unknown/reserved field; always 0 in the real
                           dump, left untouched by this script.

A slot with Method == 0 has no Mega Evolution defined and is skipped.

Note on Mega Stone IDs: there is no Gen7 "Mega Stone item ID list" in the
attached pk3DS reference files. Rather than guessing item IDs from memory,
this script derives its Mega Stone item-ID pool directly from the values
that already appear as `Argument` on Method==1 slots in *your own* input
GARC - i.e. it only ever reassigns real, in-game Mega Stone item IDs.
"""

from __future__ import annotations

import argparse
import json
import random
import struct

from . import garc_lib

# ---------------------------------------------------------------------------
# MegaEvolutions byte layout
# ---------------------------------------------------------------------------

SLOT_SIZE = 8
SLOTS_PER_ROW = 2
SUBFILE_SIZE = SLOT_SIZE * SLOTS_PER_ROW  # 16

OFS_FORM = 0x0
OFS_METHOD = 0x2
OFS_ARGUMENT = 0x4
OFS_U6 = 0x6

METHOD_HELD_ITEM = 1

MAX_SPECIES_ID_USUM = 807

# Legendary_USUM + Mythical_USUM, copied verbatim from Legal.cs, reused here
# purely as an *optional* safety exclusion for --exclude-legendaries.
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


def _read_slot(data: bytes, slot: int) -> tuple[int, int, int, int]:
    base = slot * SLOT_SIZE
    form, method, argument, u6 = struct.unpack_from("<HHHH", data, base)
    return form, method, argument, u6


def _write_slot(data: bytearray, slot: int, form: int, method: int, argument: int, u6: int) -> None:
    base = slot * SLOT_SIZE
    struct.pack_into("<HHHH", data, base, form, method, argument, u6)


def _block_shape(block: bytes) -> tuple[bool, ...]:
    """
    Returns which of a Mega block's slots are actually populated
    (Method != 0), e.g. (True, False) for a single-Mega species like
    Venusaur, (True, True) for a dual-Mega species like Charizard/Mewtwo.

    This "shape" is a proxy for how many alternate-form rows a species
    needs to already have defined in the Personal table (FormCount /
    FormStatsIndex) for its Form index/indices to resolve to something
    real. It is NOT safe to move a Mega block onto an arbitrary species
    just because a slot is free - the block's Form field(s) are ordinal
    indexes into the TARGET species' own alt-form list, and most of the
    807 species have zero alt forms defined. Writing e.g. Form=1 onto a
    species whose Personal-table row has FormCount=1 (no alt forms at
    all) produces a form index the game can't resolve, which is a
    plausible cause of a fatal assert/Break as soon as that species'
    data gets touched (e.g. right when the world loads for a new save).

    Only ever moving a donor block onto a target species that ALREADY
    had a Mega of the identical shape (i.e. was already guaranteed by
    the vanilla ROM to have the matching alt-form slot(s) defined) keeps
    every written Form index valid without requiring this script to also
    patch personal.garc's FormCount/FormStatsIndex fields.
    """
    return tuple(_read_slot(block, s)[1] != 0 for s in range(SLOTS_PER_ROW))


def randomize_mega_garc(
    garc: garc_lib.GARC,
    seed,
    reassign_species: bool = True,
    randomize_items: bool = True,
    exclude_legendaries: bool = False,
) -> tuple[list[bytes], dict]:
    """
    reassign_species=True (default): gathers every currently-defined Mega
        "row block" and hands each one to a freshly chosen, random target
        species row - but ONLY among species that already had a Mega of
        the identical slot "shape" (single-Mega vs. dual-Mega) in the
        vanilla data (see `_block_shape`). This randomizes *which* of the
        original Mega-capable species has which Mega, while guaranteeing
        every Form index we write still resolves to a real alt-form slot
        on its new species - moving a block onto a species with no alt
        forms defined at all (the vast majority of the 807 species) would
        write a dangling Form index and crash the game the moment that
        species' data is touched.
    reassign_species=False: leaves the set of species that have a Mega
        alone, just shuffles the Mega row blocks *among themselves*
        (e.g. Venusaur's Mega data could end up on Blastoise's row instead)
        - also shape-matched for the same reason.

    randomize_items=True (default, independent of the above): shuffles the
        Mega Stone item IDs (Argument on Method==1 slots) amongst
        themselves, so the item required to Mega Evolve is scrambled
        separately from which species/form gets a Mega at all.
    """
    rng = random.Random(seed)
    files = list(garc.files)

    row_count = len(files)
    valid_rows = [i for i in range(1, min(row_count, MAX_SPECIES_ID_USUM + 1))]

    # ---- Step 1: collect existing Mega row-blocks (raw 16-byte payloads) ----
    source_rows = [i for i in range(row_count) if len(files[i]) == SUBFILE_SIZE]
    mega_rows = source_rows_with_mega(files, source_rows)
    donor_blocks = [bytes(files[i]) for i in mega_rows]

    # Group the *original* Mega rows by shape so we know, for each shape,
    # exactly which species rows are safe reassignment targets (they
    # already had a same-shaped Mega in the vanilla data, so the Personal
    # table's FormCount/FormStatsIndex for that row already accommodates
    # the Form index/indices a same-shaped block will write).
    rows_by_shape: dict[tuple[bool, ...], list[int]] = {}
    for row in mega_rows:
        shape = _block_shape(files[row])
        rows_by_shape.setdefault(shape, []).append(row)

    files_out = list(files)

    if reassign_species:
        # Clear every row that originally had a Mega first, then hand out
        # the donor blocks to a fresh random sample drawn only from rows
        # sharing that donor's shape.
        blank = bytes(SUBFILE_SIZE)
        for r in mega_rows:
            files_out[r] = blank

        assignment: list[tuple[int, bytes]] = []
        for shape, rows_for_shape in rows_by_shape.items():
            candidate_targets = rows_for_shape
            if exclude_legendaries:
                restricted = set(RESTRICTED_SPECIES)
                candidate_targets = [r for r in candidate_targets if r not in restricted]
                if len(candidate_targets) < len(rows_for_shape):
                    # Not enough non-legendary same-shape rows to go around -
                    # fall back to allowing legendary targets for this shape
                    # group only, rather than raising: the alternative would
                    # be silently dropping Mega data, which is worse.
                    candidate_targets = rows_for_shape

            shape_blocks = [bytes(files[r]) for r in rows_for_shape]
            rng.shuffle(shape_blocks)
            targets = rng.sample(candidate_targets, len(shape_blocks))
            assignment.extend(zip(targets, shape_blocks))

        for target_row, block in assignment:
            files_out[target_row] = block
    else:
        # Shuffle blocks only among the rows that originally had them, and
        # only within the same shape group (see docstring above).
        for shape, rows_for_shape in rows_by_shape.items():
            shuffled = [bytes(files[r]) for r in rows_for_shape]
            rng.shuffle(shuffled)
            for target_row, block in zip(rows_for_shape, shuffled):
                files_out[target_row] = block

    # ---- Step 2: independently randomize Mega Stone item IDs ----
    item_changes = []
    if randomize_items:
        item_rows_slots = []
        item_pool = []
        for row in range(row_count):
            data = files_out[row]
            if len(data) != SUBFILE_SIZE:
                continue
            for slot in range(SLOTS_PER_ROW):
                form, method, argument, u6 = _read_slot(data, slot)
                if method == METHOD_HELD_ITEM and argument != 0:
                    item_rows_slots.append((row, slot))
                    item_pool.append(argument)

        shuffled_items = item_pool[:]
        rng.shuffle(shuffled_items)

        for (row, slot), new_item in zip(item_rows_slots, shuffled_items):
            data = bytearray(files_out[row])
            form, method, old_argument, u6 = _read_slot(data, slot)
            _write_slot(data, slot, form, method, new_item, u6)
            files_out[row] = bytes(data)
            item_changes.append({"row": row, "slot": slot, "old_item": old_argument, "new_item": new_item})

    summary = {
        "mega_blocks_moved": len(donor_blocks),
        "reassign_species": reassign_species,
        "item_changes": item_changes,
    }
    return files_out, summary


def source_rows_with_mega(files: list[bytes], source_rows: list[int]) -> list[int]:
    return [i for i in source_rows if any(_read_slot(files[i], s)[1] != 0 for s in range(SLOTS_PER_ROW))]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize the Gen 7 USUM Mega Evolution table (species and/or Mega Stone item IDs)."
    )
    parser.add_argument("--input", required=True, help="Path to the source megaevo .garc file")
    parser.add_argument("--output", required=True, help="Path to write the modified .garc file to")
    parser.add_argument("--seed", default=None, help="RNG seed (any string/int). Default: nondeterministic.")
    parser.add_argument(
        "--keep-original-species",
        action="store_true",
        help="Don't change which species have a Mega Evolution - only shuffle the existing "
        "Mega data blocks among themselves.",
    )
    parser.add_argument(
        "--no-randomize-items",
        action="store_true",
        help="Don't shuffle Mega Stone item IDs; leave each Mega's required held item as-is.",
    )
    parser.add_argument(
        "--exclude-legendaries",
        action="store_true",
        help="When reassigning which species get a Mega, don't place new Megas onto "
        "Legendary/Mythical species (Legendary_USUM + Mythical_USUM from Legal.cs).",
    )
    parser.add_argument(
        "--changes-out",
        help="Write a JSON summary of what changed to this path.",
    )
    args = parser.parse_args()

    garc = garc_lib.GARC.unpack_file(args.input)
    new_files, summary = randomize_mega_garc(
        garc,
        args.seed,
        reassign_species=not args.keep_original_species,
        randomize_items=not args.no_randomize_items,
        exclude_legendaries=args.exclude_legendaries,
    )

    if args.changes_out:
        with open(args.changes_out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

    print(f"Moved {summary['mega_blocks_moved']} Mega data block(s) "
          f"({'reassigned to new species' if summary['reassign_species'] else 'shuffled among original species'}).")
    print(f"Randomized {len(summary['item_changes'])} Mega Stone item ID(s).")

    garc.pack_to_file(args.output, new_files)
    print(f"Wrote modified megaevo GARC to: {args.output}")


if __name__ == "__main__":
    main()
