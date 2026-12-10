"""Archipelago item definitions, built from catalog.py."""

from __future__ import annotations

from BaseClasses import Item, ItemClassification

from .catalog import (
    GAME_NAME,
    ITEM_NAME_TO_ID,
    RIDE_NAMES,
    TM_NAMES,
    TRAP_NAMES,
    game_item_classification,
    game_item_of,
)

# Locked event items (no address).
CHAMPION_EVENT_ITEM = "Alola Champion"
VICTORY_ITEM = "Victory"


class USUMItem(Item):
    game = GAME_NAME


def item_classification(name: str) -> ItemClassification:
    if name in RIDE_NAMES or name in (CHAMPION_EVENT_ITEM, VICTORY_ITEM):
        return ItemClassification.progression
    if name in TRAP_NAMES:
        return ItemClassification.trap
    gid = game_item_of(ITEM_NAME_TO_ID[name])
    if gid is not None and game_item_classification(gid) == "useful":
        return ItemClassification.useful
    return ItemClassification.filler


ITEM_NAME_GROUPS: dict[str, set[str]] = {
    "Rides": set(RIDE_NAMES),
    "Ride Pager": set(RIDE_NAMES),
    "Traps": set(TRAP_NAMES),
    "TMs": set(TM_NAMES),
}
