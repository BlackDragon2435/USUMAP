"""
item_randomizer.py
====================
Unpacks the Gen 7 Ultra Sun / Ultra Moon item ATTRIBUTE GARC ("item"), and
neuters a configurable set of item IDs (by default: all TMs/HMs and all Key
Items) into inert "Archipelago Item" placeholders, then repacks a new GARC
that can be dropped into a Citra LayeredFS mod folder.

---------------------------------------------------------------------------
IMPORTANT SCOPE NOTE (please read)
---------------------------------------------------------------------------
None of the pk3DS C# source attached to this project (Item6.cs,
EncounterTable.cs, MegaEvolution6.cs, EvolutionRandomizer.cs,
GenericRandomizer.cs, SpeciesRandomizer.cs, Tables7.cs) actually describes
*overworld item placement* - i.e. which map/x/y coordinate a visible field
item, hidden item, or a Zygarde Cell/Core sits at. pk3DS is a species/
item-stat/trainer editor; it has no support for editing map object
placement, and Zygarde Cells specifically aren't even regular bag items in
USUM - they're tracked by a separate overworld/save-block flag system, not
by an item ID at all.

What *is* fully defined by the attached files is the ITEM ATTRIBUTE TABLE
(`Item6.cs`'s `Item` struct - reused as-is for Gen 7 by `ItemEditor7.cs`)
and the item-ID pools that classify which IDs are TMs/HMs vs. Key Items
(`Tables7.cs`'s `Pouch_TMHM_SM` / `Pouch_Key_SM` / `Pouch_ZCrystal*_USUM`).

So, per your direction, this script works **by item ID**, not by map
location: for every item ID in the selected pool(s) (TMs/HMs and Key Items
by default), it rewrites that ID's entry in the item attribute table so the
item is functionally inert (can't be used, grants no stat/HP/PP/friendship
effects) and stamps a recognizable marker byte into it, so it can serve as
a safe "this is an Archipelago-controlled slot" placeholder wherever that
item ID is dispensed elsewhere in the ROM (e.g. from a randomized static
item/TM giver script, once you have the actual placement data for that).

---------------------------------------------------------------------------
Byte layout reference (from Item6.cs / ItemEditor7.cs; verified against a
real dumped Ultra Sun/Ultra Moon "item" GARC: 960 subfiles, 0x24 bytes each)
---------------------------------------------------------------------------
"item" GARC: one 0x24 (36) byte subfile per item ID (index 0 is unused).

    0x00-0x01  Price          (u16, BuyPrice = Price*10, SellPrice = Price*5)
    0x02       HeldEffect
    0x03       HeldArgument
    0x04       NaturalGiftEffect
    0x05       FlingEffect
    0x06       FlingPower
    0x07       NaturalGiftPower
    0x08-0x09  Packed          (u16: NaturalGiftType/Flag1/Flag2/PocketField/PocketBattle)
    0x0A       EffectField     (routine # to call when used in the field; 0 = unusable)
    0x0B       EffectBattle    (routine # to call when used in battle; 0 = unusable)
    0x0C       Unk_0xC
    0x0D       Unk_0xD         (Classification: 0-3 Battle, 4 Balls, 5 Mail)
    0x0E       Consumable      (low nibble = UseConsume, high nibble = UseKeep)
    0x0F       SortIndex
    0x10       CureInflict     (status-cure bitflags)
    0x11-0x14  Boost0-3        (revive/rare candy/evo-stone/stat-boost flags)
    0x15       FunctionFlags0  (RestorePP/RestorePPAll/RestoreHP/AddEV* bitflags)
    0x16       FunctionFlags1  (AddEVSpD/AddEVAbove100/AddFriendship* bitflags)
    0x17-0x1C  EVHP/ATK/DEF/SPE/SPA/SPD  (sbyte each)
    0x1D       HealAmount
    0x1E       PPGain
    0x1F-0x21  Friendship1-3   (sbyte each)
    0x22-0x23  _0x23, _0x24    (padding - repurposed here as the AP marker byte)
"""

from __future__ import annotations

import argparse
import json

from typing import Mapping

from . import garc_lib, gen7_text
from .item_labels import ItemText

# ---------------------------------------------------------------------------
# Item struct byte layout (Item6.cs / ItemEditor7.cs)
# ---------------------------------------------------------------------------

ITEM_STRUCT_SIZE = 0x24

OFS_PRICE = 0x00
OFS_HELD_EFFECT = 0x02
OFS_HELD_ARGUMENT = 0x03
OFS_NATURAL_GIFT_EFFECT = 0x04
OFS_FLING_EFFECT = 0x05
OFS_FLING_POWER = 0x06
OFS_NATURAL_GIFT_POWER = 0x07
OFS_PACKED = 0x08
OFS_EFFECT_FIELD = 0x0A
OFS_EFFECT_BATTLE = 0x0B
OFS_UNK_0XC = 0x0C
OFS_CLASSIFICATION = 0x0D
OFS_CONSUMABLE = 0x0E
OFS_SORT_INDEX = 0x0F
OFS_CURE_INFLICT = 0x10
OFS_BOOST0 = 0x11
OFS_BOOST1 = 0x12
OFS_BOOST2 = 0x13
OFS_BOOST3 = 0x14
OFS_FUNCTION_FLAGS0 = 0x15
OFS_FUNCTION_FLAGS1 = 0x16
OFS_EV_HP = 0x17
OFS_EV_ATK = 0x18
OFS_EV_DEF = 0x19
OFS_EV_SPE = 0x1A
OFS_EV_SPA = 0x1B
OFS_EV_SPD = 0x1C
OFS_HEAL_AMOUNT = 0x1D
OFS_PP_GAIN = 0x1E
OFS_FRIENDSHIP1 = 0x1F
OFS_FRIENDSHIP2 = 0x20
OFS_FRIENDSHIP3 = 0x21
OFS_MARKER = 0x22  # _0x23 padding byte, repurposed to flag AP placeholders
OFS_PADDING2 = 0x23  # _0x24 padding byte, left as 0

# Stamped into OFS_MARKER for any item this script has converted into an
# Archipelago placeholder, so other tooling (or a second run of this script)
# can recognize/skip already-converted entries.
AP_PLACEHOLDER_MARKER = 0xAF

# USUM GameText (a/0/3/<language>) stores item descriptions and the three
# name forms in parallel 960-entry text files. Item table ID 697 maps to
# text entry 697. The text containers are indexed directly by game item ID.
AP_PLACEHOLDER_GAME_ITEM_ID = 697
AP_PLACEHOLDER_TEXT_INDEX = AP_PLACEHOLDER_GAME_ITEM_ID
ITEM_DESCRIPTION_TEXT_SUBFILE = 39
ITEM_NAME_TEXT_SUBFILE = 40
ITEM_PLURAL_NAME_TEXT_SUBFILE = 41
ITEM_CONTEXT_NAME_TEXT_SUBFILE = 42
AP_PLACEHOLDER_NAME = "Archipelago Item"
AP_PLACEHOLDER_DESCRIPTION = "An anomaly belonging to another world."


def patch_archipelago_item_text(
    garc: garc_lib.GARC,
    files: list[bytes] | None = None,
    labels: Mapping[int, ItemText] | None = None,
) -> tuple[list[bytes], int]:
    """
    Give the inert item-697 shell an Archipelago name and description, and
    every labelled donor item (item ID -> :class:`item_labels.ItemText`) its
    real multiworld item name. Each text member is decoded and encoded once.
    Returns the new members and how many text members changed.
    """
    out = list(garc.files if files is None else files)
    required = (
        ITEM_DESCRIPTION_TEXT_SUBFILE,
        ITEM_NAME_TEXT_SUBFILE,
        ITEM_PLURAL_NAME_TEXT_SUBFILE,
        ITEM_CONTEXT_NAME_TEXT_SUBFILE,
    )
    if max(required) >= len(out):
        raise ValueError(
            f"GameText GARC has only {len(out)} subfiles; item text requires "
            f"members {min(required)}-{max(required)}."
        )

    entries: dict[int, ItemText] = {
        AP_PLACEHOLDER_TEXT_INDEX: ItemText(AP_PLACEHOLDER_NAME, AP_PLACEHOLDER_DESCRIPTION),
        **(labels or {}),
    }
    last_index = max(entries)
    changed = 0
    for subfile_index in required:
        strings = gen7_text.read_texts(out[subfile_index])
        if last_index >= len(strings):
            raise ValueError(
                f"GameText member {subfile_index} has only {len(strings)} entries; "
                f"item {last_index} requires entry {last_index}."
            )
        touched = False
        for index, text in entries.items():
            if subfile_index == ITEM_DESCRIPTION_TEXT_SUBFILE:
                replacement = text.description
            elif subfile_index == ITEM_CONTEXT_NAME_TEXT_SUBFILE:
                # Keep the article/plural control suffix the game appends to item names.
                original = strings[index]
                control_start = original.find("[")
                replacement = text.name + (original[control_start:] if control_start >= 0 else "")
            elif subfile_index == ITEM_PLURAL_NAME_TEXT_SUBFILE and index == AP_PLACEHOLDER_TEXT_INDEX:
                replacement = f"{text.name}s"
            else:
                replacement = text.name
            if strings[index] != replacement:
                strings[index] = replacement
                touched = True
        if touched:
            out[subfile_index] = gen7_text.save_texts(strings)
            changed += 1

    return out, changed

# ---------------------------------------------------------------------------
# Item-ID pools, copied verbatim from pk3DS.Core/Legality/Tables7.cs
# ---------------------------------------------------------------------------

POUCH_TMHM_SM = [
    328, 329, 330, 331, 332, 333, 334, 335, 336, 337, 338, 339, 340, 341, 342, 343, 344, 345,
    346, 347, 348, 349, 350, 351, 352, 353, 354, 355, 356, 357, 358, 359, 360, 361, 362, 363,
    364, 365, 366, 367, 368, 369, 370, 371, 372, 373, 374, 375, 376, 377, 378, 379, 380, 381,
    382, 383, 384, 385, 386, 387, 388, 389, 390, 391, 392, 393, 394, 395, 396, 397, 398, 399,
    400, 401, 402, 403, 404, 405, 406, 407, 408, 409, 410, 411, 412, 413, 414, 415, 416, 417,
    418, 419, 618, 619, 620, 690, 691, 692, 693, 694,
]

POUCH_KEY_SM = [
    216, 465, 466, 628, 629, 631, 632, 633, 638, 696,
    705, 706, 765, 773, 797,
    841, 842, 843, 845, 847, 850, 857, 858, 860,
]

# USUM added a second wave of Z-Crystals (Ultra Necrozma/Kartana/etc's exclusives).
POUCH_ZCRYSTAL_BEAD_USUM = [927, 928, 929, 930, 931, 932]
POUCH_ZCRYSTALHELD_USUM = [921, 922, 923, 924, 925, 926]

ITEM_POOLS = {
    "tms": POUCH_TMHM_SM,
    "key-items": POUCH_KEY_SM,
    "zcrystals": POUCH_ZCRYSTAL_BEAD_USUM + POUCH_ZCRYSTALHELD_USUM,
}


# ---------------------------------------------------------------------------
# Item struct editing
# ---------------------------------------------------------------------------

def is_already_placeholder(item_bytes: bytes) -> bool:
    return len(item_bytes) > OFS_MARKER and item_bytes[OFS_MARKER] == AP_PLACEHOLDER_MARKER


def make_archipelago_placeholder(item_bytes: bytes) -> bytes:
    """
    Rewrites one 0x24-byte Item struct so the item is functionally inert:
    it cannot be used in the field or in battle, and grants none of its
    original stat/HP/PP/friendship/status effects. Cosmetic/shop fields
    (Price, Pocket placement, SortIndex, Classification) are left untouched
    so it still displays/sorts sensibly in the bag. A marker byte is
    stamped into the struct's trailing padding so converted entries are
    identifiable later.
    """
    if len(item_bytes) != ITEM_STRUCT_SIZE:
        # Not a real item entry (e.g. an empty/placeholder subfile) - leave alone.
        return item_bytes

    data = bytearray(item_bytes)

    data[OFS_EFFECT_FIELD] = 0
    data[OFS_EFFECT_BATTLE] = 0
    data[OFS_FUNCTION_FLAGS0] = 0
    data[OFS_FUNCTION_FLAGS1] = 0
    data[OFS_CURE_INFLICT] = 0
    data[OFS_BOOST0] = 0
    data[OFS_BOOST1] = 0
    data[OFS_BOOST2] = 0
    data[OFS_BOOST3] = 0
    data[OFS_HELD_EFFECT] = 0
    data[OFS_HELD_ARGUMENT] = 0
    data[OFS_NATURAL_GIFT_EFFECT] = 0
    data[OFS_FLING_EFFECT] = 0
    data[OFS_FLING_POWER] = 0
    data[OFS_NATURAL_GIFT_POWER] = 0

    # EVs / friendship / heal / PP gain are signed bytes - zero is neutral for all of them.
    for ofs in (
        OFS_EV_HP, OFS_EV_ATK, OFS_EV_DEF, OFS_EV_SPE, OFS_EV_SPA, OFS_EV_SPD,
        OFS_HEAL_AMOUNT, OFS_PP_GAIN,
        OFS_FRIENDSHIP1, OFS_FRIENDSHIP2, OFS_FRIENDSHIP3,
    ):
        data[ofs] = 0

    data[OFS_CONSUMABLE] = 0  # UseConsume = False, UseKeep = False -> "Use" does nothing.

    data[OFS_MARKER] = AP_PLACEHOLDER_MARKER

    return bytes(data)


# ---------------------------------------------------------------------------
# Top-level GARC processing
# ---------------------------------------------------------------------------

def resolve_target_ids(pools: list[str], extra_ids: set[int], exclude_ids: set[int]) -> list[int]:
    ids: set[int] = set()
    for pool in pools:
        ids.update(ITEM_POOLS[pool])
    ids.update(extra_ids)
    ids -= exclude_ids
    ids.discard(0)
    return sorted(ids)


def randomize_item_garc(
    garc: garc_lib.GARC, target_ids: list[int], dry_run: bool = False
) -> tuple[list[bytes], list[int], list[int]]:
    """
    Converts every item ID in `target_ids` (that actually exists in the
    GARC) into an Archipelago placeholder.
    Returns (new_files, converted_ids, skipped_ids_out_of_range).
    """
    files = list(garc.files)
    converted: list[int] = []
    skipped: list[int] = []

    for item_id in target_ids:
        if item_id >= len(files):
            skipped.append(item_id)
            continue
        original = files[item_id]
        if len(original) != ITEM_STRUCT_SIZE:
            skipped.append(item_id)
            continue

        if dry_run:
            converted.append(item_id)
            continue

        files[item_id] = make_archipelago_placeholder(original)
        converted.append(item_id)

    return files, converted, skipped


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert selected Gen 7 USUM item IDs (by default: TMs/HMs and Key Items) "
        "into inert 'Archipelago Item' placeholders inside the 'item' attribute GARC."
    )
    parser.add_argument("--input", required=True, help="Path to the source item .garc file")
    parser.add_argument("--output", required=True, help="Path to write the modified .garc file to")
    parser.add_argument(
        "--pools",
        default="tms,key-items",
        help="Comma separated item-ID pools to convert. Choices: "
        f"{', '.join(ITEM_POOLS)}. Default: 'tms,key-items'.",
    )
    parser.add_argument(
        "--extra-ids",
        default="",
        help="Comma separated extra item IDs to convert on top of the selected pools.",
    )
    parser.add_argument(
        "--exclude-ids",
        default="",
        help="Comma separated item IDs to exclude even if they're part of a selected pool.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Don't modify anything; just report which item IDs would be converted.",
    )
    parser.add_argument(
        "--placeholder-list-out",
        help="Write the list of converted item IDs out to a JSON file "
        "(useful for cross-referencing against your Archipelago location table).",
    )
    args = parser.parse_args()

    pools = [p.strip() for p in args.pools.split(",") if p.strip()]
    for p in pools:
        if p not in ITEM_POOLS:
            parser.error(f"Unknown pool '{p}'. Choices: {', '.join(ITEM_POOLS)}")

    extra_ids = {int(x) for x in args.extra_ids.split(",") if x.strip()}
    exclude_ids = {int(x) for x in args.exclude_ids.split(",") if x.strip()}

    target_ids = resolve_target_ids(pools, extra_ids, exclude_ids)

    garc = garc_lib.GARC.unpack_file(args.input)
    new_files, converted, skipped = randomize_item_garc(garc, target_ids, dry_run=args.dry_run)

    if args.placeholder_list_out:
        with open(args.placeholder_list_out, "w", encoding="utf-8") as f:
            json.dump({"converted_item_ids": converted, "skipped_item_ids": skipped}, f, indent=2)

    print(f"Converted {len(converted)} item IDs to Archipelago placeholders.")
    if skipped:
        print(f"Skipped {len(skipped)} item IDs (out of range or not a plain item entry): {skipped}")

    if args.dry_run:
        print("Dry run - no output file written.")
        return

    garc.pack_to_file(args.output, new_files)
    print(f"Wrote modified item GARC to: {args.output}")


if __name__ == "__main__":
    main()
