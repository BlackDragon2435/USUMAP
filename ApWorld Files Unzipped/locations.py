"""
Archipelago locations, built from catalog.py.

``active_locations`` is the single place deciding which checks exist for a
given option set; regions.py creates them and __init__.py fills the pool.
"""

from __future__ import annotations

from dataclasses import dataclass

from BaseClasses import Location, LocationProgressType

from .catalog import (
    AREA_EXTRA_RIDES,
    DEX_CAUGHT_LOCATIONS,
    DEX_SEEN_LOCATIONS,
    EVENTS,
    GAME_NAME,
    PICKUPS,
    POSTGAME_MILESTONES,
    REGIONS,
    STICKER_LOCATIONS,
    TM_NAMES,
    game_item_name,
)

POSTGAME_REGION = "Postgame Alola"


class USUMLocation(Location):
    game = GAME_NAME


@dataclass(frozen=True)
class LocationSpec:
    name: str
    address: int
    region: str
    extra_rides: tuple[str, ...] = ()
    vanilla_item: str | None = None   # item this check contributes to the pool
    tm: bool = False                  # TM balls only ever hold TMs
    excluded: bool = False            # never holds progression


def active_locations(options) -> list[LocationSpec]:
    specs: list[LocationSpec] = []
    overworld = bool(options.randomize_overworld_items)
    hidden = bool(options.randomize_hidden_items)
    for pickup in PICKUPS:
        if not (hidden if pickup.hidden else overworld):
            continue
        specs.append(LocationSpec(
            pickup.name, pickup.location_id, pickup.region,
            AREA_EXTRA_RIDES.get(pickup.area, ()),
            vanilla_item=game_item_name(pickup.vanilla_item),
            tm=pickup.is_tm,
        ))
    for event in EVENTS:
        if event.group == "gift" and not options.gift_checks:
            continue
        specs.append(LocationSpec(event.name, event.location_id, event.region, event.extra_rides))
    if options.totem_stickers:
        specs += [LocationSpec(name, address, POSTGAME_REGION) for name, address in STICKER_LOCATIONS.items()]
    if options.dexsanity.caught:
        specs += [
            LocationSpec(name, address, POSTGAME_REGION, excluded=True)
            for name, address in DEX_CAUGHT_LOCATIONS.items()
        ]
    if options.dexsanity.seen:
        specs += [
            LocationSpec(name, address, POSTGAME_REGION, excluded=True)
            for name, address in DEX_SEEN_LOCATIONS.items()
        ]
    for spec in specs:
        assert spec.region in REGIONS, spec
    return specs


def location_name_groups() -> dict[str, set[str]]:
    groups: dict[str, set[str]] = {
        "Overworld Items": {p.name for p in PICKUPS if not p.hidden},
        "Hidden Items": {p.name for p in PICKUPS if p.hidden},
        "TM Balls": {p.name for p in PICKUPS if p.is_tm},
        "Story": {e.name for e in EVENTS if e.group == "story" and e.number not in POSTGAME_MILESTONES},
        "Gift Pokemon": {e.name for e in EVENTS if e.group == "gift"},
        "Postgame Milestones": {e.name for e in EVENTS if e.number in POSTGAME_MILESTONES},
        "Totem Stickers": set(STICKER_LOCATIONS),
        "Caught Dexsanity": set(DEX_CAUGHT_LOCATIONS),
        "Seen Dexsanity": set(DEX_SEEN_LOCATIONS),
    }
    for region in REGIONS:
        groups[region] = (
            {p.name for p in PICKUPS if p.region == region}
            | {e.name for e in EVENTS if e.region == region}
        )
    return groups


__all__ = ["USUMLocation", "LocationSpec", "active_locations", "location_name_groups",
           "LocationProgressType", "TM_NAMES"]
