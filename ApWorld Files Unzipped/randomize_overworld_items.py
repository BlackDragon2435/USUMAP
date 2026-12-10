"""
USUM overworld and hidden-item Archipelago patching.

Gen 7 stores both pickup kinds in the encounter GARC's ``EI`` records:
64 bytes per record, item ID at +0x34, persistent collection flag at
+0x28, and pickup kind at +0x3C (0 = hidden, nonzero = visible). The pickup
catalog (catalog.PICKUPS) was extracted from a clean image; every record is
matched by its unique collection flag and verified against the vanilla item
before it is rewritten, so an unexpected revision fails loudly.
"""

from __future__ import annotations

import argparse
import struct
from typing import TYPE_CHECKING

from .catalog import PICKUP_BY_FLAG

if TYPE_CHECKING:
    from . import garc_lib

AP_PLACEHOLDER_GAME_ITEM_ID = 697  # Intriguing Stone: safe, stackable collectible shell.
EI_FLAG_OFFSET = 0x28

def patch_overworld_item_checks(
    garc: "garc_lib.GARC",
    *,
    include_overworld: bool,
    include_hidden: bool,
    files: list[bytes] | None = None,
    placements: dict[int, str] | None = None,
    remote_items: bool = False,
    donor_items: dict[int, int] | None = None,
) -> tuple[list[bytes], int]:
    """
    Write this world's own bag items into their pickup records natively and
    an Archipelago shell item everywhere else (rides, traps, other players'
    items, or every non-TM item when ``remote_items`` is on). Shell pickups
    use their labelled donor item from ``donor_items`` (location ID -> item
    ID, see :mod:`item_labels`) and the generic item 697 otherwise.
    """
    from . import garc_lib, randomize_encounters
    from .field_item_placements import native_pickup_item, selected_pickups

    if placements is None:
        raise ValueError("Field pickups require filled Archipelago placements.")
    donor_items = donor_items or {}

    selected = {p.flag: p for p in selected_pickups(overworld=include_overworld, hidden=include_hidden)}
    replacements: dict[int, int] = {}
    for flag, pickup in selected.items():
        if pickup.location_id not in placements:
            raise ValueError(f"Missing filled placement for field check {pickup.name!r}.")
        native = native_pickup_item(pickup, placements, remote_items=remote_items)
        replacements[flag] = (
            native if native is not None
            else donor_items.get(pickup.location_id, AP_PLACEHOLDER_GAME_ITEM_ID)
        )

    out = garc_lib.copy_members(garc.files if files is None else files)
    changed = 0
    matched_flags: set[int] = set()

    for area in range(len(out) // randomize_encounters.ENCOUNTER_AREA_STRIDE):
        file_number = area * randomize_encounters.ENCOUNTER_AREA_STRIDE
        subfile = out[file_number]
        if not subfile:
            continue
        environment = garc_lib.mini_unpack(subfile, randomize_encounters.ENVIRONMENT_MINI_IDENT)
        if len(environment) <= randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX:
            continue
        item_blobs = [
            bytearray(blob)
            for blob in garc_lib.mini_unpack(
                environment[randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX],
                randomize_encounters.FIELD_ITEM_MINI_IDENT,
            )
        ]
        touched = False
        for item_data in item_blobs:
            if not item_data:
                continue
            for slot in range(item_data[0]):
                base = slot * randomize_encounters.FIELD_ITEM_SLOT_STRIDE
                if base + randomize_encounters.FIELD_ITEM_SLOT_STRIDE > len(item_data):
                    break
                flag = struct.unpack_from("<H", item_data, base + EI_FLAG_OFFSET)[0]
                if flag not in replacements:
                    continue
                item_offset = base + randomize_encounters.FIELD_ITEM_ID_OFFSET
                vanilla = struct.unpack_from("<H", item_data, item_offset)[0]
                expected = PICKUP_BY_FLAG[flag].vanilla_item
                if vanilla != expected:
                    raise ValueError(
                        f"Pickup flag {flag} holds item {vanilla}, expected vanilla item {expected}. "
                        "The image is not a clean, supported USUM revision."
                    )
                struct.pack_into("<H", item_data, item_offset, replacements[flag])
                changed += 1
                matched_flags.add(flag)
                touched = True
        if touched:
            environment[randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX] = garc_lib.mini_pack(
                [bytes(blob) for blob in item_blobs],
                randomize_encounters.FIELD_ITEM_MINI_IDENT,
            )
            out[file_number] = garc_lib.mini_pack(environment, randomize_encounters.ENVIRONMENT_MINI_IDENT)

    missing = set(replacements) - matched_flags
    if missing:
        raise ValueError(
            f"The selected encounter GARC is missing {len(missing)} expected USUM "
            "field-pickup flag(s). It may be the wrong game or an unsupported revision."
        )
    return out, changed


def main() -> None:
    from . import garc_lib
    from .catalog import PICKUPS
    from .field_item_placements import FOREIGN_ITEM

    parser = argparse.ArgumentParser(
        description="Convert USUM EI overworld/hidden pickups into Archipelago placeholders."
    )
    parser.add_argument("--input", required=True, help="Clean a/0/8/2 or a/0/8/3 GARC")
    parser.add_argument("--output", required=True, help="Patched GARC output path")
    args = parser.parse_args()

    garc = garc_lib.GARC.unpack_file(args.input)
    placements = {p.location_id: FOREIGN_ITEM for p in PICKUPS}
    files, changed = patch_overworld_item_checks(
        garc, include_overworld=True, include_hidden=True, placements=placements,
    )
    garc.pack_to_file(args.output, files)
    print(f"Converted {changed} physical pickup records.")


if __name__ == "__main__":
    main()