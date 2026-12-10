"""Translate filled Archipelago placements into in-game field pickup item IDs."""

from __future__ import annotations

from .catalog import ITEM_NAME_TO_ID, PICKUPS, game_item_of

FOREIGN_ITEM = "Foreign Item"


def selected_pickups(*, overworld: bool, hidden: bool):
    return [p for p in PICKUPS if (hidden if p.hidden else overworld)]


def game_item_id(item_name: str) -> int | None:
    """In-game item id for one of this world's own bag items, else None."""
    item_id = ITEM_NAME_TO_ID.get(item_name)
    return None if item_id is None else game_item_of(item_id)


def native_pickup_item(pickup, placements: dict[int, str], *, remote_items: bool) -> int | None:
    """
    In-game item the pickup ball hands out directly, or None for the shell item.

    TM balls stay native even with ``remote_items``: they are locked to their
    own TMs, so the client must not deliver them a second time.
    """
    if remote_items and not pickup.is_tm:
        return None
    return game_item_id(placements[pickup.location_id])


def native_field_location_ids(
    placements: dict[int, str], *, overworld: bool, hidden: bool, remote_items: bool = False
) -> list[int]:
    """
    Pickup locations whose ball will hand out the real item natively.

    Everything else (rides, traps, other players' items, or every non-TM item
    when ``remote_items`` is on) becomes an Archipelago shell item and is
    granted by the client instead.
    """
    selected = selected_pickups(overworld=overworld, hidden=hidden)
    missing = [p.name for p in selected if p.location_id not in placements]
    if missing:
        raise ValueError(f"Missing filled placement for field check {missing[0]!r}.")
    return [
        p.location_id for p in selected
        if native_pickup_item(p, placements, remote_items=remote_items) is not None
    ]


def native_ids_match(
    recorded: object, placements: dict[int, str], *, overworld: bool, hidden: bool, remote_items: bool,
) -> bool:
    """
    Whether a manifest's ``native_field_location_ids`` matches its placements.

    Patches generated before TM balls were counted as native under
    ``remote_items`` recorded an empty list; those stay valid.
    """
    expected = native_field_location_ids(
        placements, overworld=overworld, hidden=hidden, remote_items=remote_items,
    )
    return recorded == expected or (remote_items and recorded == [])


def parse_placements(raw: object, *, overworld: bool, hidden: bool) -> dict[int, str]:
    if not isinstance(raw, dict):
        raise ValueError("The .apusum manifest is missing its filled item placements.")
    placements: dict[int, str] = {}
    for key, name in raw.items():
        if not isinstance(key, str) or not key.isdecimal() or not isinstance(name, str) or not name:
            raise ValueError(f"Invalid item placement at {key!r} in the .apusum manifest.")
        placements[int(key)] = name
    native_field_location_ids(placements, overworld=overworld, hidden=hidden)
    return placements
