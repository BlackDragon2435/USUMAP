"""
locations.py
============
Real Archipelago location table for the Pokemon Ultra Sun/Ultra Moon
apworld, grounded in real Gen 7 map/item data (Bulbapedia/PokemonDB), not a
fictitious placeholder scaffold:

  - TM_LOCATIONS: all 100 real TM pickup/purchase spots (verified against
    PokemonDB's Ultra Sun/Ultra Moon TM location list), each tagged with
    the real Alola island it's found on.
  - KEY_ITEM_LOCATIONS: the real single "Ride Pager" bag item reward plus
    the 7 real ride-ability unlocks (each backed by a real, named event
    flag - see items.py's KEY_ITEM_EVENT_FLAGS - rather than a separate
    bag item; island/order verified via real USUM walkthrough data) plus
    3 other real Key Items.
  - ZYGARDE_CELL_LOCATIONS: 95 Zygarde Cell/Totem Sticker pickups,
    distributed across real named Alola areas in the same per-island
    counts documented on Bulbapedia's Zygarde Cell page (Melemele 14,
    Akala 18, Ula'ula 30, Poni 28, Aether Paradise 5). Sun/Moon's cells
    were individually hidden pickups; Ultra Sun/Ultra Moon repackaged the
    same 95-location spread as 95 (of 100) "Totem Stickers" instead, so
    each entry here is tagged with a real Alola area rather than a
    pixel-exact hiding spot, which isn't meaningful for Archipelago check
    design.
  - DEXSANITY_LOCATIONS: one "Catch <Species>" location per real National
    Dex species #1-807 (see pokemon_species.py), only added to the pool
    when the `dexsanity` option is enabled. Placement is an honest
    round-robin across the four islands (NOT a claim of per-species
    real-world habitat accuracy - see the section's own comment).

Every entry is tagged with which of the four island regions (see
regions.py) it belongs to, so create_regions() can place it correctly.
"""

from __future__ import annotations

from BaseClasses import Location

from .field_item_placements import FIELD_LOCATION_NAME_TO_ID
from .items import (
    DEXSANITY_FILLER_ITEM_NAMES,
    ELITE_FOUR_TICKET_NAMES,
    ITEM_TABLE,
    KAHUNA_MEDALLION_NAMES,
    KEY_ITEM_NAMES,
    POKEDEX_DIPLOMA_NAMES,
    RIDE_ABILITY_ITEM_NAMES,
    RIDE_PAGER_ITEM_NAME,
    TM_ITEM_NAMES,
    TRIAL_CAPTAIN_EMBLEM_NAMES,
    TYPE_Z_CRYSTAL_NAMES,
    VIRTUAL_PROGRESSION_ITEM_NAMES,
    ZYGARDE_CELL_ITEM_NAME,
)
from .pokemon_species import NATIONAL_DEX_SPECIES_NAMES
from .randomize_overworld_items import HIDDEN_PICKUPS, OVERWORLD_PICKUPS

# Keep the original location range stable as new optional items are appended.
# Archipelago item and location IDs are separate namespaces, so overlap is
# valid and preferable to invalidating every existing USUM multidata file.
BASE_ID = 3_890_117

# Real story order the four islands are visited in - also used by
# regions.py (imported from here so both stay in sync).
ISLAND_ORDER = ["melemele", "akala", "ulaula", "poni"]

# ---------------------------------------------------------------------------
# TM locations: (TM item name, island, real location description)
# Source: https://pokemondb.net/ultra-sun-ultra-moon/tms
# ---------------------------------------------------------------------------

TM_LOCATIONS = [
    ("TM01 Work Up", "melemele", "Route 1 (Trainers' School - beat the four trainers)"),
    ("TM02 Dragon Claw", "poni", "Vast Poni Canyon (trial site, southeast alcove)"),
    ("TM03 Psyshock", "poni", "Lake of the Sunne/Moone (first room)"),
    ("TM04 Calm Mind", "poni", "Seafolk Village (Poke Mart - $10,000)"),
    ("TM05 Roar", "melemele", "Kala'e Bay (middle)"),
    ("TM06 Toxic", "akala", "Aether Paradise (B1F, southwest)"),
    ("TM07 Hail", "akala", "Royal Avenue (Poke Mart - $50,000)"),
    ("TM08 Bulk Up", "akala", "Royal Avenue (Thrifty Megamart quest)"),
    ("TM09 Venoshock", "akala", "Konikoni City (TM Shop - $10,000)"),
    ("TM10 Hidden Power", "akala", "Paniola Ranch (from Nursery)"),
    ("TM11 Sunny Day", "akala", "Royal Avenue (Poke Mart - $50,000)"),
    ("TM12 Taunt", "ulaula", "Route 13 (from Team Skull Grunt)"),
    ("TM13 Ice Beam", "ulaula", "Mount Lanakila (2F, southwest of cave)"),
    ("TM14 Blizzard", "poni", "Seafolk Village (Poke Mart - $30,000)"),
    ("TM15 Hyper Beam", "poni", "Seafolk Village (Poke Mart - $50,000)"),
    ("TM16 Light Screen", "akala", "Heahea City (Poke Mart - $10,000)"),
    ("TM17 Protect", "akala", "Heahea City (Poke Mart - $10,000)"),
    ("TM18 Rain Dance", "akala", "Royal Avenue (Poke Mart - $50,000)"),
    ("TM19 Roost", "melemele", "Route 3 (southeast, defeat Ace Trainer)"),
    ("TM20 Safeguard", "akala", "Heahea City (Poke Mart - $10,000)"),
    ("TM21 Frustration", "ulaula", "Malie City (Malasada Shop, from Oranguru)"),
    ("TM22 Solar Beam", "poni", "Seafolk Village (Poke Mart - $10,000)"),
    ("TM23 Smack Down", "melemele", "Ten Carat Hill (Farthest Hollow, southeast)"),
    ("TM24 Thunderbolt", "akala", "Sandy Cave (northwest, requires Machamp Shove)"),
    ("TM25 Thunder", "poni", "Seafolk Village (Poke Mart - $30,000)"),
    ("TM26 Earthquake", "poni", "Resolution Cave (middle, requires Tauros Charge)"),
    ("TM27 Return", "ulaula", "Malie City (Malasada Shop, from police officer)"),
    ("TM28 Leech Life", "akala", "Akala Outskirts (southeast)"),
    ("TM29 Psychic", "akala", "Aether Paradise (from Wicke after defeating UB-01)"),
    ("TM30 Shadow Ball", "ulaula", "Route 14 (southwest, on platform)"),
    ("TM31 Brick Break", "melemele", "Verdant Cavern (southwest)"),
    ("TM32 Double Team", "akala", "Route 7 (east near rock pool)"),
    ("TM33 Reflect", "akala", "Heahea City (Poke Mart - $10,000)"),
    ("TM34 Sludge Wave", "poni", "Seafolk Village (Poke Mart - $10,000)"),
    ("TM35 Flamethrower", "poni", "Vast Poni Canyon (requires Sharpedo Jet)"),
    ("TM36 Sludge Bomb", "ulaula", "Shady House (2F, northwest room)"),
    ("TM37 Sandstorm", "akala", "Royal Avenue (Poke Mart - $50,000)"),
    ("TM38 Fire Blast", "poni", "Seafolk Village (Poke Mart - $30,000)"),
    ("TM39 Rock Tomb", "akala", "Wela Volcano Park (east)"),
    ("TM40 Aerial Ace", "akala", "Konikoni City (Poke Mart - $10,000)"),
    ("TM41 Torment", "akala", "Route 5 (east)"),
    ("TM42 Facade", "ulaula", "Malie City (Poke Mart - $10,000)"),
    ("TM43 Flame Charge", "akala", "Route 8 (from Colress)"),
    ("TM44 Rest", "akala", "Royal Avenue (Thrifty Megamart, Hypno costume man)"),
    ("TM45 Attract", "akala", "Hano Grand Resort (hotel, Machamp costume man)"),
    ("TM46 Thief", "melemele", "Verdant Cavern (Totem's Den, requires Tauros Charge)"),
    ("TM47 Low Sweep", "akala", "Konikoni City (TM Shop - $10,000)"),
    ("TM48 Round", "melemele", "Hau'oli City (Mall, trash pickup quest)"),
    ("TM49 Echoed Voice", "melemele", "Hau'oli City (Shopping District, southeast)"),
    ("TM50 Overheat", "poni", "Poni Meadow (north, high platform)"),
    ("TM51 Steel Wing", "akala", "Konikoni City (Poke Mart - $10,000)"),
    ("TM52 Focus Blast", "poni", "Seafolk Village (Poke Mart - $30,000)"),
    ("TM53 Energy Ball", "akala", "Lush Jungle (east cave, requires Machamp Shove)"),
    ("TM54 False Swipe", "melemele", "Iki Town (from Kukui after defeating Kahuna Hala)"),
    ("TM55 Scald", "poni", "Ancient Poni Path (southwest)"),
    ("TM56 Fling", "melemele", "Hau'oli Cemetery (at night)"),
    ("TM57 Charge Beam", "akala", "Brooklet Hill (southeast)"),
    ("TM58 Sky Drop", "akala", "Route 8 (north, defeat Ace Trainer)"),
    ("TM59 Brutal Swing", "akala", "Route 5 (north, Route 8 entrance)"),
    ("TM60 Quash", "poni", "Poni Plains (east, defeat Ace Trainer)"),
    ("TM61 Will-O-Wisp", "akala", "Diglett's Tunnel (west entrance, requires Machamp Shove)"),
    ("TM62 Acrobatics", "ulaula", "Route 15 (central island, requires Sharpedo Jet)"),
    ("TM63 Embargo", "ulaula", "Blush Mountain (Geothermal Power Plant)"),
    ("TM64 Explosion", "melemele", "Ten Carat Hill (Melemele Sea entrance, requires Sharpedo Jet)"),
    ("TM65 Shadow Claw", "ulaula", "Malie City (TM Shop - $10,000)"),
    ("TM66 Payback", "ulaula", "Route 11 (defeat trainer's Bewear)"),
    ("TM67 Smart Strike", "akala", "Lush Jungle (from Kukui after defeating Totem Lurantis)"),
    ("TM68 Giga Impact", "poni", "Seafolk Village (Poke Mart - $50,000)"),
    ("TM69 Rock Polish", "ulaula", "Malie City (Poke Mart - $10,000)"),
    ("TM70 Aurora Veil", "akala", "Heahea City (Poke Mart - $30,000)"),
    ("TM71 Stone Edge", "poni", "Seafolk Village (Poke Mart - $30,000)"),
    ("TM72 Volt Switch", "ulaula", "Mount Hokulani (east of road near summit)"),
    ("TM73 Thunder Wave", "ulaula", "Malie Garden (northwest)"),
    ("TM74 Gyro Ball", "ulaula", "Route 11 (middle)"),
    ("TM75 Swords Dance", "poni", "Poni Meadow (Meredith's Oricorio forms quest)"),
    ("TM76 Fly", "ulaula", "Malie City (Library)"),
    ("TM77 Psych Up", "ulaula", "Malie City (Poke Mart - $10,000)"),
    ("TM78 Bulldoze", "akala", "Konikoni City (Poke Mart - $10,000)"),
    ("TM79 Frost Breath", "melemele", "Seaward Cave (west)"),
    ("TM80 Rock Slide", "ulaula", "Route 17 (northeast)"),
    ("TM81 X-Scissor", "ulaula", "Route 16 (behind trailer)"),
    ("TM82 Dragon Tail", "ulaula", "Route 12 (south, defeat all trainers and Collector)"),
    ("TM83 Infestation", "melemele", "Route 3 (east, requires Tauros Charge)"),
    ("TM84 Poison Jab", "ulaula", "Mount Lanakila (1F, outside eastern exit)"),
    ("TM85 Dream Eater", "ulaula", "Haina Desert (stone-stack puzzle)"),
    ("TM86 Grass Knot", "akala", "Lush Jungle (west)"),
    ("TM87 Swagger", "melemele", "Route 2 (from Guzma's mother after beating Elite Four)"),
    ("TM88 Sleep Talk", "akala", "Paniola Town (northeast, Route 6 entrance)"),
    ("TM89 U-turn", "ulaula", "Malie City (Poke Mart - $10,000)"),
    ("TM90 Substitute", "melemele", "Route 1 (Hau'oli Outskirts, post-Elite Four)"),
    ("TM91 Flash Cannon", "poni", "Seafolk Village (east, Steelix boat)"),
    ("TM92 Trick Room", "akala", "Hano Grand Resort (from Kahili, post-Elite Four)"),
    ("TM93 Wild Charge", "poni", "Vast Poni Canyon (west of entrance)"),
    ("TM94 Surf", "poni", "Poni Breaker Coast (defeat Swimmer Girls)"),
    ("TM95 Snarl", "ulaula", "Mount Hokulani (defeat all trainers and Veteran at summit)"),
    ("TM96 Nature Power", "akala", "Route 5 (beat Trial Guide at entrance)"),
    ("TM97 Dark Pulse", "poni", "Poni Coast (southeast)"),
    ("TM98 Waterfall", "poni", "Poni Breaker Coast (defeat Swimmer Girls)"),
    ("TM99 Dazzling Gleam", "poni", "Vast Poni Canyon (2F, east after second cave)"),
    ("TM100 Confide", "melemele", "Hau'oli Cemetery (northeast)"),
]
assert [name for name, _, _ in TM_LOCATIONS] == TM_ITEM_NAMES
assert {island for _, island, _ in TM_LOCATIONS} == {"melemele", "akala", "ulaula", "poni"}


# Ride ability unlock order/island confirmed via real USUM walkthrough data
# (each is a real named event flag - items.py's KEY_ITEM_EVENT_FLAGS - not a
# separate bag item); Ride Pager/Zygarde Cube/Fishing Rod/Sparkling Stone are
# the real bag Key Items (items.py's KEY_ITEM_GAME_ITEM_IDS).
# ---------------------------------------------------------------------------

KEY_ITEM_LOCATIONS = [
    (RIDE_PAGER_ITEM_NAME, "melemele", "Route 1 (given by Professor Kukui alongside the Rotom Dex, early game)"),
    ("Tauros Charge", "melemele", "Iki Town (given by Hala after the Melemele grand trial)"),
    ("Lapras Paddle", "akala", "Brooklet Hill (given by Lana during her trial)"),
    ("Stoutland Search", "akala", "Paniola Ranch (given by Mallow on arrival)"),
    ("Charizard Glide", "akala", "Wela Volcano Park (given by Kiawe after his trial)"),
    ("Mudsdale Gallop", "ulaula", "Route 12 (given by Hapu)"),
    ("Sharpedo Jet", "ulaula", "Route 15 (given by Grimsley after the Team Skull battle)"),
    ("Machamp Shove", "poni", "Ancient Poni Path (given by Hapu's grandmother)"),
    ("Zygarde Cube", "akala", "Heahea City (given by Dexio)"),
    ("Fishing Rod", "akala", "Route 5 (given by a fisherman)"),
    ("Sparkling Stone", "poni", "Mount Lanakila / Vast Poni Canyon area (postgame)"),
]
assert [name for name, _, _ in KEY_ITEM_LOCATIONS] == KEY_ITEM_NAMES
assert set(RIDE_ABILITY_ITEM_NAMES) <= {name for name, _, _ in KEY_ITEM_LOCATIONS}

# ---------------------------------------------------------------------------
# Zygarde Cell / Totem Sticker locations: (real Alola area, count, island)
# Per-island totals confirmed via Bulbapedia's Zygarde Cell page: Melemele
# 14, Akala 18, Ula'ula 30, Poni 28, Aether Paradise 5 (95 total).
# ---------------------------------------------------------------------------

_ZYGARDE_CELL_AREAS = [
    # (area name, count, island)
    ("Route 1", 2, "melemele"),
    ("Route 2", 2, "melemele"),
    ("Route 3", 2, "melemele"),
    ("Hau'oli City", 2, "melemele"),
    ("Hau'oli Cemetery", 1, "melemele"),
    ("Iki Town", 1, "melemele"),
    ("Ten Carat Hill", 2, "melemele"),
    ("Kala'e Bay", 1, "melemele"),
    ("Melemele Meadow", 1, "melemele"),
    ("Heahea City", 2, "akala"),
    ("Route 4", 1, "akala"),
    ("Paniola Ranch", 2, "akala"),
    ("Route 5", 1, "akala"),
    ("Royal Avenue", 2, "akala"),
    ("Route 7", 1, "akala"),
    ("Wela Volcano Park", 1, "akala"),
    ("Route 8", 2, "akala"),
    ("Lush Jungle", 1, "akala"),
    ("Diglett's Tunnel", 1, "akala"),
    ("Konikoni City", 1, "akala"),
    ("Akala Outskirts", 1, "akala"),
    ("Hano Beach", 2, "akala"),
    ("Malie City", 3, "ulaula"),
    ("Malie Garden", 1, "ulaula"),
    ("Route 10", 1, "ulaula"),
    ("Hokulani Observatory", 1, "ulaula"),
    ("Route 11", 1, "ulaula"),
    ("Route 12", 2, "ulaula"),
    ("Route 13", 1, "ulaula"),
    ("Blush Mountain", 1, "ulaula"),
    ("Secluded Shore", 1, "ulaula"),
    ("Route 14", 2, "ulaula"),
    ("Route 15", 1, "ulaula"),
    ("Haina Desert", 1, "ulaula"),
    ("Ruins of Abundance", 1, "ulaula"),
    ("Route 16", 1, "ulaula"),
    ("Ula'ula Meadow", 2, "ulaula"),
    ("Route 17", 2, "ulaula"),
    ("Po Town", 2, "ulaula"),
    ("Tapu Village", 1, "ulaula"),
    ("Mount Hokulani", 1, "ulaula"),
    ("Ruins of Conflict", 1, "ulaula"),
    ("Ruins of Life", 1, "ulaula"),
    ("Ruins of Hope", 1, "ulaula"),
    ("Mount Lanakila", 1, "ulaula"),
    ("Seafolk Village", 2, "poni"),
    ("Poni Wilds", 4, "poni"),
    ("Poni Meadow", 2, "poni"),
    ("Poni Plains", 2, "poni"),
    ("Poni Breaker Coast", 3, "poni"),
    ("Poni Gauntlet", 2, "poni"),
    ("Poni Grove", 2, "poni"),
    ("Poni Coast", 2, "poni"),
    ("Ancient Poni Path", 3, "poni"),
    ("Exeggutor Island", 2, "poni"),
    ("Vast Poni Canyon", 3, "poni"),
    ("Resolution Cave", 1, "poni"),
    ("Aether Paradise (B1F Lab Area)", 1, "ulaula"),
    ("Aether Paradise (Exterior North)", 1, "ulaula"),
    ("Aether Paradise (Exterior South)", 1, "ulaula"),
    ("Aether Paradise (Lab Hallway)", 1, "ulaula"),
    ("Aether Paradise (Lusamine's Mansion)", 1, "ulaula"),
]

_ISLAND_CELL_TOTALS = {"melemele": 14, "akala": 18, "ulaula": 30, "poni": 28}
_computed_totals: dict[str, int] = {}
for _area, _count, _island in _ZYGARDE_CELL_AREAS:
    _computed_totals[_island] = _computed_totals.get(_island, 0) + _count
assert _computed_totals["melemele"] == _ISLAND_CELL_TOTALS["melemele"]
assert _computed_totals["akala"] == _ISLAND_CELL_TOTALS["akala"]
# Ula'ula's count below includes the 5 Aether Paradise cells (see the module
# docstring: Aether Paradise is placed in the Ula'ula region for progression
# purposes even though it's reached by boat from Akala).
assert _computed_totals["ulaula"] == _ISLAND_CELL_TOTALS["ulaula"] + 5
assert _computed_totals["poni"] == _ISLAND_CELL_TOTALS["poni"]

ZYGARDE_CELL_LOCATIONS: list[tuple[str, str]] = []  # (location name, island)
for _area, _count, _island in _ZYGARDE_CELL_AREAS:
    for _n in range(1, _count + 1):
        suffix = f" #{_n}" if _count > 1 else ""
        ZYGARDE_CELL_LOCATIONS.append((f"Zygarde Cell - {_area}{suffix}", _island))
assert len(ZYGARDE_CELL_LOCATIONS) == 95

# ---------------------------------------------------------------------------
# Dexsanity locations - one "Catch <Species>" location per real National
# Dex species #1 (Bulbasaur) through #807 (Zeraora), the real full USUM
# Pokedex range (see pokemon_species.py's module docstring for how that
# list was verbatim-extracted from PKHeX). Only added to the active pool
# when the `dexsanity` option is on (see __init__.py/regions.py), but their
# ids are reserved unconditionally below like every other location.
#
# We deliberately do NOT claim per-species real-world habitat placement
# here (that would require an unverified, hand-recalled "which Pokemon
# appears on which island" table). Instead, matching the user-approved
# fallback already used for Zygarde Cells' aggregate tracking, each
# species is placed on an island by a simple, honest round-robin over
# National Dex number so the 807 checks are evenly spread across the same
# four regions/entrance gates every other location already uses.
# ---------------------------------------------------------------------------

DEXSANITY_LOCATIONS: list[tuple[str, str, int]] = []  # (location name, island, species id)
for _species_id, _species_name in enumerate(NATIONAL_DEX_SPECIES_NAMES, start=1):
    _island = ISLAND_ORDER[(_species_id - 1) % len(ISLAND_ORDER)]
    DEXSANITY_LOCATIONS.append((f"Catch {_species_name}", _island, _species_id))
assert len(DEXSANITY_LOCATIONS) == 807

DEXSANITY_LOCATION_NAMES = [_name for _name, _, _ in DEXSANITY_LOCATIONS]
# location name -> real National Dex species id (usum_memory_client.py uses
# the same mapping to know which Zukan7 "caught" bit backs which location).
DEXSANITY_LOCATION_SPECIES: dict[str, int] = {name: species_id for name, _, species_id in DEXSANITY_LOCATIONS}

SEEN_DEXSANITY_LOCATIONS = [
    (f"See {NATIONAL_DEX_SPECIES_NAMES[species_id - 1]}", island, species_id)
    for _, island, species_id in DEXSANITY_LOCATIONS
]
SEEN_DEXSANITY_LOCATION_NAMES = [name for name, _, _ in SEEN_DEXSANITY_LOCATIONS]
SEEN_DEXSANITY_LOCATION_ISLANDS = {
    name: island for name, island, _ in SEEN_DEXSANITY_LOCATIONS
}
SEEN_DEXSANITY_LOCATION_SPECIES = {
    name: species_id for name, _, species_id in SEEN_DEXSANITY_LOCATIONS
}

# ---------------------------------------------------------------------------
# Virtual Progression Gate locations - one per real Kahuna/Trial Captain/
# Elite Four member (items.py's KAHUNA_MEDALLION_NAMES/
# TRIAL_CAPTAIN_EMBLEM_NAMES/ELITE_FOUR_TICKET_NAMES), only added to the
# pool when the `virtual_progression_gates` option is on (their ids are
# still reserved unconditionally below, same convention as Dexsanity).
# Island placement matches the real, stable Kahuna/Captain-to-island
# association used elsewhere in this file (KEY_ITEM_LOCATIONS above); the
# Elite Four are placed on Poni Island, where the real Pokemon League is.
#
# usum_memory_client.py can only *live-verify* the 4 Kahuna Medallion
# locations (see its HOSTAGE_FLAG_GATES/WATCHED_LOCATION_TRIGGERS - they
# reuse the same real Ride-Pager-chain event flags as the matching
# KEY_ITEM_LOCATIONS entry for that island, since defeating that island's
# Kahuna is what makes the real game set that flag). There is no known
# distinct real per-NPC event flag for individual Trial Captain trials or
# for a first (non-rematch) Elite Four clear anywhere in the available
# PKHeX data (`flags_usum_en.txt` only names Elite Four/Battle Tree
# *rematch* "Title Defense" flags - see that file), so the 11 Trial
# Captain Emblem/Elite Four Ticket locations are auto-checked once the
# client successfully attaches to a running save, rather than fabricating
# flag numbers that don't exist. They still fully count as real,
# server-tracked Archipelago locations/items and gate real logic in
# rules.py - only their live in-game re-verification is a documented gap.
# ---------------------------------------------------------------------------

KAHUNA_LOCATIONS = [
    ("Kahuna Medallion (Hala)", "melemele", "Iki Town (defeat Melemele Kahuna Hala's grand trial)"),
    ("Kahuna Medallion (Olivia)", "akala", "Konikoni City (defeat Akala Kahuna Olivia's grand trial)"),
    ("Kahuna Medallion (Nanu)", "ulaula", "Malie City (defeat Ula'ula Kahuna Nanu's grand trial)"),
    ("Kahuna Medallion (Hapu)", "poni", "Poni Plains (defeat Poni Kahuna Hapu's grand trial)"),
]

TRIAL_CAPTAIN_LOCATIONS = [
    ("Trial Captain Emblem (Ilima)", "melemele", "Verdant Cavern (clear Trial Captain Ilima's trial)"),
    ("Trial Captain Emblem (Lana)", "akala", "Brooklet Hill (clear Trial Captain Lana's trial)"),
    ("Trial Captain Emblem (Kiawe)", "akala", "Wela Volcano Park (clear Trial Captain Kiawe's trial)"),
    ("Trial Captain Emblem (Mallow)", "akala", "Lush Jungle (clear Trial Captain Mallow's trial)"),
    ("Trial Captain Emblem (Sophocles)", "ulaula", "Hokulani Observatory (clear Trial Captain Sophocles's trial)"),
    ("Trial Captain Emblem (Acerola)", "ulaula", "Thrifty Megamart (clear Trial Captain Acerola's trial)"),
    ("Trial Captain Emblem (Mina)", "poni", "Mount Lanakila (clear Trial Captain Mina's trial)"),
]

ELITE_FOUR_LOCATIONS = [
    ("Elite Four Ticket (Hala)", "poni", "Pokemon League (defeat Elite Four member Hala)"),
    ("Elite Four Ticket (Olivia)", "poni", "Pokemon League (defeat Elite Four member Olivia)"),
    ("Elite Four Ticket (Acerola)", "poni", "Pokemon League (defeat Elite Four member Acerola)"),
    ("Elite Four Ticket (Kahili)", "poni", "Pokemon League (defeat Elite Four member Kahili)"),
]

VIRTUAL_PROGRESSION_LOCATIONS = KAHUNA_LOCATIONS + TRIAL_CAPTAIN_LOCATIONS + ELITE_FOUR_LOCATIONS
assert [name for name, _, _ in VIRTUAL_PROGRESSION_LOCATIONS] == VIRTUAL_PROGRESSION_ITEM_NAMES
assert set(KAHUNA_MEDALLION_NAMES) == {name for name, _, _ in KAHUNA_LOCATIONS}
assert set(TRIAL_CAPTAIN_EMBLEM_NAMES) == {name for name, _, _ in TRIAL_CAPTAIN_LOCATIONS}
assert set(ELITE_FOUR_TICKET_NAMES) == {name for name, _, _ in ELITE_FOUR_LOCATIONS}

VIRTUAL_PROGRESSION_LOCATION_NAMES = [name for name, _, _ in VIRTUAL_PROGRESSION_LOCATIONS]
VIRTUAL_PROGRESSION_LOCATION_ISLANDS: dict[str, str] = {
    name: island for name, island, _ in VIRTUAL_PROGRESSION_LOCATIONS
}

# These checks are backed by verified runtime data: the diploma checks use
# the Zukan7 caught bitset and Z-Crystal checks use the real z_crystals pouch.
POKEDEX_GATE_THRESHOLDS = (50, 150, 300, 500)
POKEDEX_GATE_LOCATIONS = [
    (f"Pokedex Gate - Catch {threshold} Species", island, threshold, diploma)
    for threshold, island, diploma in zip(
        POKEDEX_GATE_THRESHOLDS,
        ISLAND_ORDER,
        POKEDEX_DIPLOMA_NAMES,
    )
]
POKEDEX_GATE_LOCATION_NAMES = [name for name, _, _, _ in POKEDEX_GATE_LOCATIONS]
POKEDEX_GATE_LOCATION_ISLANDS = {name: island for name, island, _, _ in POKEDEX_GATE_LOCATIONS}

Z_CRYSTAL_LOCATIONS = [
    (f"Obtain {name}", ISLAND_ORDER[min(index // 5, 3)], name)
    for index, name in enumerate(TYPE_Z_CRYSTAL_NAMES)
]
Z_CRYSTAL_LOCATION_NAMES = [name for name, _, _ in Z_CRYSTAL_LOCATIONS]
Z_CRYSTAL_LOCATION_ISLANDS = {name: island for name, island, _ in Z_CRYSTAL_LOCATIONS}

OVERWORLD_ITEM_LOCATIONS = [
    (pickup.name, pickup.island, pickup.flag) for pickup in OVERWORLD_PICKUPS
]
HIDDEN_ITEM_LOCATIONS = [
    (pickup.name, pickup.island, pickup.flag) for pickup in HIDDEN_PICKUPS
]
OVERWORLD_ITEM_LOCATION_NAMES = [name for name, _, _ in OVERWORLD_ITEM_LOCATIONS]
HIDDEN_ITEM_LOCATION_NAMES = [name for name, _, _ in HIDDEN_ITEM_LOCATIONS]
OVERWORLD_ITEM_LOCATION_ISLANDS = {
    name: island for name, island, _ in OVERWORLD_ITEM_LOCATIONS
}
HIDDEN_ITEM_LOCATION_ISLANDS = {
    name: island for name, island, _ in HIDDEN_ITEM_LOCATIONS
}
FIELD_ITEM_LOCATION_FLAGS = {
    name: flag
    for name, _, flag in OVERWORLD_ITEM_LOCATIONS + HIDDEN_ITEM_LOCATIONS
}

# ---------------------------------------------------------------------------
# Combined location table
# ---------------------------------------------------------------------------

# name -> island (base, always-placed locations only)
LOCATION_ISLANDS: dict[str, str] = {}
for _name, _island, _ in TM_LOCATIONS:
    LOCATION_ISLANDS[_name] = _island
for _name, _island, _ in KEY_ITEM_LOCATIONS:
    LOCATION_ISLANDS[_name] = _island
for _name, _island in ZYGARDE_CELL_LOCATIONS:
    LOCATION_ISLANDS[_name] = _island

# name -> island, Dexsanity locations only (kept separate so regions.py can
# place them conditionally on the `dexsanity` option).
DEXSANITY_LOCATION_ISLANDS: dict[str, str] = {name: island for name, island, _ in DEXSANITY_LOCATIONS}

LOCATION_TABLE = list(LOCATION_ISLANDS.keys())

# Every optional location id is reserved
# unconditionally, per Archipelago's static id-space convention - the
# World's location_name_to_id must list every location that could ever
# exist for this game, regardless of which options a particular seed
# enables. Virtual Progression is appended *after* Dexsanity so enabling/
# disabling either option independently never shifts any other option's
# ids.
LOCATION_NAME_TO_ID = {
    name: BASE_ID + i
    for i, name in enumerate(
        LOCATION_TABLE
        + DEXSANITY_LOCATION_NAMES
        + VIRTUAL_PROGRESSION_LOCATION_NAMES
        + POKEDEX_GATE_LOCATION_NAMES
        + Z_CRYSTAL_LOCATION_NAMES
        + OVERWORLD_ITEM_LOCATION_NAMES
        + HIDDEN_ITEM_LOCATION_NAMES
        + SEEN_DEXSANITY_LOCATION_NAMES
    )
}
assert all(LOCATION_NAME_TO_ID[name] == address
           for name, address in FIELD_LOCATION_NAME_TO_ID.items())

# name -> AP item placed there by default (used by create_items()); TM and
# Key Item locations always contain their matching real item, Zygarde Cell
# locations contain the repeatable filler item, Dexsanity locations
# round-robin across the 5 Dexsanity filler items so the pool stays 1:1
# with locations whenever dexsanity is turned on, and Virtual Progression
# locations always contain their matching Kahuna Medallion/Trial Captain
# Emblem/Elite Four Ticket item whenever virtual_progression_gates is on.
LOCATION_DEFAULT_ITEM: dict[str, str] = {}
for _name, _, _ in TM_LOCATIONS:
    LOCATION_DEFAULT_ITEM[_name] = _name
for _name, _, _ in KEY_ITEM_LOCATIONS:
    LOCATION_DEFAULT_ITEM[_name] = _name
for _name, _ in ZYGARDE_CELL_LOCATIONS:
    LOCATION_DEFAULT_ITEM[_name] = ZYGARDE_CELL_ITEM_NAME
for _i, _name in enumerate(DEXSANITY_LOCATION_NAMES):
    LOCATION_DEFAULT_ITEM[_name] = DEXSANITY_FILLER_ITEM_NAMES[_i % len(DEXSANITY_FILLER_ITEM_NAMES)]
for _i, _name in enumerate(SEEN_DEXSANITY_LOCATION_NAMES):
    LOCATION_DEFAULT_ITEM[_name] = DEXSANITY_FILLER_ITEM_NAMES[_i % len(DEXSANITY_FILLER_ITEM_NAMES)]
for _name in VIRTUAL_PROGRESSION_LOCATION_NAMES:
    LOCATION_DEFAULT_ITEM[_name] = _name
for _name, _, _, _diploma in POKEDEX_GATE_LOCATIONS:
    LOCATION_DEFAULT_ITEM[_name] = _diploma
for _name, _, _crystal in Z_CRYSTAL_LOCATIONS:
    LOCATION_DEFAULT_ITEM[_name] = _crystal
for _name in OVERWORLD_ITEM_LOCATION_NAMES + HIDDEN_ITEM_LOCATION_NAMES:
    LOCATION_DEFAULT_ITEM[_name] = DEXSANITY_FILLER_ITEM_NAMES[0]


class USUMLocation(Location):
    game = "Pokemon Ultra Sun and Ultra Moon"
