"""
regions.py
==========
Region/location wiring for the Pokemon Ultra Sun/Ultra Moon apworld.

Models the real Alola island progression as four regions, connected in
their real story order:

    Menu -> Melemele Island -> Akala Island -> Ula'ula Island -> Poni Island

Every location from locations.py is placed into the region matching its
real island tag. Entrance access rules (Ride Pager/Kahuna gating) are
applied separately in rules.py, once every region/entrance exists.

Dexsanity's 807 "Catch <Species>" locations (locations.py's
DEXSANITY_LOCATION_ISLANDS) are placed the same way, but only when the
player has the `dexsanity` option enabled - their location ids are always
reserved (see locations.py), but they're only added to a given seed's
regions here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from BaseClasses import Region

from .locations import (
    DEXSANITY_LOCATION_ISLANDS,
    SEEN_DEXSANITY_LOCATION_ISLANDS,
    HIDDEN_ITEM_LOCATION_ISLANDS,
    ISLAND_ORDER,
    LOCATION_ISLANDS,
    POKEDEX_GATE_LOCATION_ISLANDS,
    OVERWORLD_ITEM_LOCATION_ISLANDS,
    USUMLocation,
    VIRTUAL_PROGRESSION_LOCATION_ISLANDS,
    Z_CRYSTAL_LOCATION_ISLANDS,
)

if TYPE_CHECKING:
    from . import USUMWorld

ISLAND_REGION_NAMES = {
    "melemele": "Melemele Island",
    "akala": "Akala Island",
    "ulaula": "Ula'ula Island",
    "poni": "Poni Island",
}


def create_regions(world: "USUMWorld") -> None:
    player = world.player
    multiworld = world.multiworld

    menu = Region("Menu", player, multiworld)
    multiworld.regions.append(menu)

    island_regions = {}
    for island in ISLAND_ORDER:
        region = Region(ISLAND_REGION_NAMES[island], player, multiworld)
        island_regions[island] = region
        multiworld.regions.append(region)

    aether = Region("Aether Paradise", player, multiworld)
    po_town = Region("Po Town", player, multiworld)
    multiworld.regions += [aether, po_town]

    def destination(name: str, island: str) -> Region:
        if name in {"TM06 Toxic", "TM29 Psychic"} or name.startswith("Zygarde Cell - Aether Paradise"):
            return aether
        if name == "TM36 Sludge Bomb" or name.startswith("Zygarde Cell - Po Town"):
            return po_town
        return island_regions[island]

    for name, island in LOCATION_ISLANDS.items():
        region = destination(name, island)
        location = USUMLocation(player, name, world.location_name_to_id[name], region)
        region.locations.append(location)

    # Dexsanity: only placed into the world when the player has the option
    # enabled (see options.py's Dexsanity toggle). The location ids are
    # always reserved (locations.py's LOCATION_NAME_TO_ID), but they're
    # only ever added to a given seed's regions/pool here.
    if world.options.dexsanity:
        for name, island in DEXSANITY_LOCATION_ISLANDS.items():
            region = island_regions[island]
            location = USUMLocation(player, name, world.location_name_to_id[name], region)
            region.locations.append(location)

    if world.options.seen_dexsanity:
        for name, island in SEEN_DEXSANITY_LOCATION_ISLANDS.items():
            region = island_regions[island]
            region.locations.append(
                USUMLocation(player, name, world.location_name_to_id[name], region)
            )

    # Virtual Progression Gates: same conditional-placement pattern as
    # Dexsanity above - only placed into the world when the player has the
    # `virtual_progression_gates` option enabled (see options.py), even
    # though their ids are always reserved (locations.py's
    # LOCATION_NAME_TO_ID).
    if world.options.virtual_progression_gates:
        for name, island in VIRTUAL_PROGRESSION_LOCATION_ISLANDS.items():
            region = island_regions[island]
            location = USUMLocation(player, name, world.location_name_to_id[name], region)
            region.locations.append(location)

    if world.options.pokedex_gates:
        for name, island in POKEDEX_GATE_LOCATION_ISLANDS.items():
            region = island_regions[island]
            region.locations.append(USUMLocation(player, name, world.location_name_to_id[name], region))

    if world.options.strict_trial_logic:
        for name, island in Z_CRYSTAL_LOCATION_ISLANDS.items():
            region = island_regions[island]
            region.locations.append(USUMLocation(player, name, world.location_name_to_id[name], region))

    if world.options.randomize_overworld_items:
        for name, island in OVERWORLD_ITEM_LOCATION_ISLANDS.items():
            region = island_regions[island]
            region.locations.append(USUMLocation(player, name, world.location_name_to_id[name], region))

    if world.options.randomize_hidden_items:
        for name, island in HIDDEN_ITEM_LOCATION_ISLANDS.items():
            region = island_regions[island]
            region.locations.append(USUMLocation(player, name, world.location_name_to_id[name], region))

    # Menu -> Melemele -> Akala -> Ula'ula -> Poni, in real story order.
    menu.connect(island_regions["melemele"], "Start Melemele Trials")
    island_regions["melemele"].connect(island_regions["akala"], "Sail to Akala Island")
    island_regions["akala"].connect(island_regions["ulaula"], "Sail to Ula'ula Island")
    island_regions["ulaula"].connect(island_regions["poni"], "Sail to Poni Island")
    island_regions["ulaula"].connect(aether, "Access Aether Paradise")
    island_regions["ulaula"].connect(po_town, "Enter Po Town")
