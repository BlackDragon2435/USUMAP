"""Translate placed Archipelago items into safe in-game field pickup IDs."""

from __future__ import annotations

from .item_catalog import (
    DEXSANITY_FILLER_GAME_ITEM_IDS,
    KEY_ITEM_GAME_ITEM_IDS,
    TM_GAME_ITEM_IDS,
    TYPE_Z_CRYSTAL_GAME_ITEM_IDS,
)
from .randomize_overworld_items import HIDDEN_PICKUPS, OVERWORLD_PICKUPS

FOREIGN_ITEM = "Foreign Item"
VIRTUAL_ITEM = "Archipelago Item"
NATIVE_ITEM_IDS = {
    **TM_GAME_ITEM_IDS,
    **KEY_ITEM_GAME_ITEM_IDS,
    **DEXSANITY_FILLER_GAME_ITEM_IDS,
    **TYPE_Z_CRYSTAL_GAME_ITEM_IDS,
}
FIELD_LOCATION_BASE_ID = 3_891_167
OVERWORLD_ITEM_LOCATION_NAMES = [pickup.name for pickup in OVERWORLD_PICKUPS]
HIDDEN_ITEM_LOCATION_NAMES = [pickup.name for pickup in HIDDEN_PICKUPS]
FIELD_LOCATION_NAMES = OVERWORLD_ITEM_LOCATION_NAMES + HIDDEN_ITEM_LOCATION_NAMES
FIELD_LOCATION_NAME_TO_ID = {
    name: FIELD_LOCATION_BASE_ID + index for index, name in enumerate(FIELD_LOCATION_NAMES)
}
FIELD_LOCATION_ID_TO_NAME = {address: name for name, address in FIELD_LOCATION_NAME_TO_ID.items()}
FIELD_LOCATION_IDS = set(FIELD_LOCATION_ID_TO_NAME)


def game_item_id(item_name: str) -> int | None:
    return NATIVE_ITEM_IDS.get(item_name)


def native_field_location_ids(
    placements: dict[int, str], *, overworld: bool, hidden: bool
) -> list[int]:
    selected = (
        (OVERWORLD_ITEM_LOCATION_NAMES if overworld else [])
        + (HIDDEN_ITEM_LOCATION_NAMES if hidden else [])
    )
    missing = [name for name in selected if FIELD_LOCATION_NAME_TO_ID[name] not in placements]
    if missing:
        raise ValueError(f"Missing filled placement for field check {missing[0]!r}.")
    return [FIELD_LOCATION_NAME_TO_ID[name] for name in selected
            if game_item_id(placements[FIELD_LOCATION_NAME_TO_ID[name]]) is not None]


def parse_placements(raw: object, *, overworld: bool, hidden: bool) -> dict[int, str]:
    if not isinstance(raw, dict):
        raise ValueError("The .apusum manifest is missing its filled item placements.")
    placements: dict[int, str] = {}
    for key, name in raw.items():
        if not isinstance(key, str) or not key.isdecimal() or not isinstance(name, str) or not name:
            raise ValueError(f"Invalid item placement at {key!r} in the .apusum manifest.")
        address = int(key)
        if address in placements:
            raise ValueError(f"Duplicate item placement for location {address}.")
        placements[address] = name
    native_field_location_ids(placements, overworld=overworld, hidden=hidden)
    return placements
