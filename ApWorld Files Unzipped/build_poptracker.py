"""
build_poptracker.py
====================
Standalone generator that turns this apworld's real item/location tables -
items.py's ITEM_TABLE and locations.py's LOCATION_TABLE - plus the Ride
Pager ride-ability / Kahuna Medallion access semantics already encoded in
rules.py/regions.py, into a ready-to-drop PopTracker pack:

    manifest.json, items/items.json, locations/locations.json,
    maps/alola.json, layouts/standard.json, images/*.png,
    scripts/init.lua, scripts/autotracking.lua

...zipped into a single archive a player can drop straight into
PopTracker's `packs/` folder (or load directly as a `.zip` pack).

This script is intentionally standalone: it does not modify
rules.py, items.py, locations.py, or any other production module, and it
never runs `python -m USUM` / imports the `USUM` package's `__init__.py`
(which pulls in the full Archipelago `World`/`WebWorld` machinery, plus
every randomizer module - all unnecessary just to read two data tables).

---------------------------------------------------------------------------
Why a synthetic package instead of `import items`/`import locations`
---------------------------------------------------------------------------
items.py/locations.py both do `from BaseClasses import ...` at module
level (Archipelago core). That package isn't installed/available
standalone in this repo (there is no Archipelago checkout alongside this
project - only the apworld's own source). Rather than requiring a full
Archipelago install just to read ITEM_TABLE/LOCATION_TABLE, `_load_apworld_tables`
below:

  1. Installs a tiny, inert stand-in `BaseClasses` module in
     `sys.modules` - only the 3 names items.py/locations.py actually
     import (`Item`, `ItemClassification`, `Location`) - IF a real one
     isn't already importable (so this stays a no-op inside an actual
     Archipelago install).
  2. Registers a *synthetic* parent package (a name that cannot collide
     with the real `USUM` apworld package) directly in `sys.modules`,
     pointing its `__path__` at this directory, then imports
     `<synthetic>.items` / `<synthetic>.locations` as ordinary submodules.

Because Python's import system only ever executes a package's
`__init__.py` when that package name is *not yet* in `sys.modules`, and
step 2 registers the synthetic package by hand before importing anything
under it, `__init__.py` (the real apworld definition) is never executed -
only items.py/locations.py's own top-level code runs, unmodified, exactly
as it's checked into this repo.

---------------------------------------------------------------------------
Why a hardcoded rule mirror instead of executing rules.py
---------------------------------------------------------------------------
rules.py's `set_rules()` only makes sense against a live Archipelago
`multiworld`/`CollectionState` (real Region/Entrance/Location objects,
a player id, etc.) that doesn't exist outside of an actual generation
run, and every rule it installs is a Python closure, not data - there is
no `RIDE_GATED_LOCATIONS`-shaped table to import. Constructing a fake
multiworld (or worse, executing rules.py's closures out of context with
a mocked CollectionState) would be fragile and well into "unsafe
arbitrary execution" territory.

Instead, the `# --- RULE MIRROR ---` section below is a small, explicit,
hand-maintained copy of rules.py's own gating *data* - its
`_RIDE_GATED_LOCATIONS` dict and its `_MELEMELE_TO_AKALA_GATES` /
`_AKALA_TO_ULAULA_GATES` / `_ULAULA_TO_PONI_GATES` tuples (the Ride Pager
ride-ability requirements and the Kahuna Medallion/Trial Captain Emblem
virtual-progression-gate requirements, respectively) - plus the
Aether Paradise/Po Town roadblock rules and regions.py's
Aether-Paradise/Po-Town location overrides. Each constant is commented
with exactly which rules.py/regions.py constant it mirrors, so a future
change to either source file is easy to notice and port here. If rules.py
changes, THIS FILE'S "RULE MIRROR" section must be updated to match -
that is the intentional maintenance cost of not executing rules.py
directly.

The CLI defaults mirror the APWorld defaults. Flags can generate a pack
for Dexsanity, Pokédex gates, strict trial logic, or disabled virtual
progression gates; the corresponding optional locations and requirements
are included only when their flag is supplied.

Usage:
    python build_poptracker.py --output-dir build/poptracker --zip-path build/USUM-PopTracker-Pack.zip
"""
from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import types
import zipfile
from pathlib import Path
from typing import Any

if __package__:
    from . import tracker_art
else:
    import tracker_art

PACKAGE_DIR = Path(__file__).resolve().parent

# A name that cannot collide with the real "USUM" apworld package (or any
# real top-level module), used purely as a synthetic import root - see the
# module docstring's "Why a synthetic package" section.
_SYNTHETIC_PACKAGE_NAME = "_usum_apworld_standalone_poptracker_loader"

PACK_PACKAGE_UID = "pokemon_usum_archipelago"
PACK_VERSION = "1.2.0"
MIN_POPTRACKER_VERSION = "0.30.4"


# ---------------------------------------------------------------------------
# Step 1: load ITEM_TABLE/LOCATION_TABLE from the real items.py/locations.py
# without executing USUM/__init__.py (see module docstring).
# ---------------------------------------------------------------------------

def _install_baseclasses_stub() -> None:
    """Install a minimal, inert stand-in for Archipelago's BaseClasses module.

    Only defines the 3 names items.py/locations.py import from it
    (Item, ItemClassification, Location). No-op if a real BaseClasses is
    already importable (e.g. running inside an actual Archipelago install).
    """
    try:
        import BaseClasses  # noqa: F401  (real Archipelago core, if present)
        return
    except ImportError:
        pass

    from enum import IntFlag

    stub = types.ModuleType("BaseClasses")

    class ItemClassification(IntFlag):
        # Values are irrelevant here (nothing outside Archipelago's own
        # CollectionState reads them) - only identity/equality matters for
        # items.py's item_classification() bucketing, which this script uses.
        filler = 0b0000
        progression = 0b0001
        useful = 0b0010
        trap = 0b0100
        skip_balancing = 0b1000
        progression_skip_balancing = progression | skip_balancing

    class Item:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    class Location:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    stub.Item = Item
    stub.ItemClassification = ItemClassification
    stub.Location = Location
    sys.modules["BaseClasses"] = stub


def _load_apworld_tables() -> tuple[types.ModuleType, types.ModuleType]:
    """Import the real items.py/locations.py as submodules of a synthetic
    package, WITHOUT ever importing/executing the real USUM/__init__.py.

    Python only executes a package's __init__.py when that package name is
    not yet present in sys.modules. By registering `_SYNTHETIC_PACKAGE_NAME`
    in sys.modules ourselves (with __path__ pointing at this directory)
    before importing anything under it, `<synthetic>.items` and
    `<synthetic>.locations` resolve to the real items.py/locations.py files
    in this directory, unmodified, while the real `USUM` package name is
    never referenced at all.
    """
    _install_baseclasses_stub()

    if _SYNTHETIC_PACKAGE_NAME not in sys.modules:
        pkg = types.ModuleType(_SYNTHETIC_PACKAGE_NAME)
        pkg.__path__ = [str(PACKAGE_DIR)]
        pkg.__package__ = _SYNTHETIC_PACKAGE_NAME
        sys.modules[_SYNTHETIC_PACKAGE_NAME] = pkg

    items_mod = importlib.import_module(f"{_SYNTHETIC_PACKAGE_NAME}.items")
    # locations.py does `from .items import ...` / `from .pokemon_species import
    # ...`; both resolve fine against the synthetic package registered above.
    locations_mod = importlib.import_module(f"{_SYNTHETIC_PACKAGE_NAME}.locations")
    return items_mod, locations_mod


# ---------------------------------------------------------------------------
# Step 2: item codes + items.json
# ---------------------------------------------------------------------------

def _slugify(name: str, existing: set[str]) -> str:
    """Deterministic PopTracker item/location `code` for a display name.

    PopTracker codes are plain identifiers referenced from access_rules
    strings (see PACKS.md - "Most strings/identifiers are case-sensitive").
    Collisions are not expected (ITEM_TABLE/LOCATION_TABLE are already
    unique - both items.py and locations.py assert this), but a numeric
    suffix is appended defensively if one ever occurs, so generation never
    silently drops an item/location.
    """
    slug = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower() or "item"
    candidate = slug
    n = 2
    while candidate in existing:
        candidate = f"{slug}_{n}"
        n += 1
    existing.add(candidate)
    return candidate


def build_items_json(items_mod: types.ModuleType) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build PopTracker items/items.json from items.py's real ITEM_TABLE.

    Type mapping (grounded in items.py's own item_classification()):
      - the single repeatable Zygarde Cell filler item -> "consumable"
        (0..95, matching the real 95 Zygarde Cell/Totem Sticker total -
        see locations.py's ZYGARDE_CELL_LOCATIONS)
      - the 5 Dexsanity filler items (Poke/Great/Ultra Ball, Rare Candy,
        Max Potion) -> "consumable", uncapped (round-robin filler, no
        fixed real per-item count)
      - everything else (100 TMs, 11 Key Items including the 7 Ride
        ability unlocks, Virtual Progression Gate items, Pokedex Diplomas,
        Type Z-Crystals, roadblock items, traps) -> "toggle" (owned/not)
    """
    existing_codes: set[str] = set()
    name_to_code: dict[str, str] = {}
    items_json: list[dict[str, Any]] = []

    for name in items_mod.ITEM_TABLE:
        code = _slugify(name, existing_codes)
        name_to_code[name] = code

        if name == items_mod.ZYGARDE_CELL_ITEM_NAME:
            entry = {
                "name": name,
                "type": "consumable",
                "codes": code,
                "min_quantity": 0,
                "max_quantity": 95,  # real 95-cell total (see locations.py's ZYGARDE_CELL_LOCATIONS)
                "increment": 1,
                "decrement": 1,
            }
        elif name in items_mod.DEXSANITY_FILLER_GAME_ITEM_IDS:
            entry = {
                "name": name,
                "type": "consumable",
                "codes": code,
                "min_quantity": 0,
                "increment": 1,
                "decrement": 1,
            }
        else:
            entry = {
                "name": name,
                "type": "toggle",
                "codes": code,
            }
        entry["img"] = f"images/{code}.png"
        items_json.append(entry)

    return items_json, name_to_code


# ---------------------------------------------------------------------------
# Step 3: RULE MIRROR - explicit, hand-maintained translation of rules.py's
# Ride Pager ride-ability gating and regions.py's real island/story order.
# See the module docstring for why this is a mirror instead of executing
# rules.py. build_locations_json applies the selected option flags to it.
# ---------------------------------------------------------------------------

# Mirrors regions.py's ISLAND_REGION_NAMES.
ISLAND_REGION_NAMES = {
    "melemele": "Melemele Island",
    "akala": "Akala Island",
    "ulaula": "Ula'ula Island",
    "poni": "Poni Island",
}

# Mirrors regions.py's real story order (Menu -> Melemele -> Akala ->
# Ula'ula -> Poni), i.e. the parent/child nesting of the 4 island
# locations below, plus regions.py's `destination()` special-casing of
# Aether Paradise/Po Town as their own sub-locations off Ula'ula Island.
ISLAND_ORDER = ["melemele", "akala", "ulaula", "poni"]

_AETHER_LOCATION_NAMES = {"TM06 Toxic", "TM29 Psychic"}
_AETHER_LOCATION_PREFIX = "Zygarde Cell - Aether Paradise"  # mirrors rules.py's own constant of the same name
_PO_TOWN_LOCATION_NAMES = {"TM36 Sludge Bomb"}
_PO_TOWN_LOCATION_PREFIX = "Zygarde Cell - Po Town"


def _region_for(location_name: str, island: str) -> str:
    """Mirrors regions.py's create_regions()'s inner `destination()`."""
    if location_name in _AETHER_LOCATION_NAMES or location_name.startswith(_AETHER_LOCATION_PREFIX):
        return "Aether Paradise"
    if location_name in _PO_TOWN_LOCATION_NAMES or location_name.startswith(_PO_TOWN_LOCATION_PREFIX):
        return "Po Town"
    return ISLAND_REGION_NAMES[island]


# Mirrors rules.py's _RIDE_GATED_LOCATIONS: cross-island backtracking spots
# that need a specific (real) Ride ability obtained on a *later* island,
# beyond whatever region they're physically placed in. Tuple = OR (any one
# of these ride abilities is sufficient).
RIDE_GATED_LOCATIONS: dict[str, tuple[str, ...]] = {
    "TM24 Thunderbolt": ("Machamp Shove",),
    "TM26 Earthquake": ("Tauros Charge",),
    "TM35 Flamethrower": ("Sharpedo Jet",),
    "TM46 Thief": ("Tauros Charge",),
    "TM53 Energy Ball": ("Machamp Shove",),
    "TM61 Will-O-Wisp": ("Machamp Shove",),
    "TM62 Acrobatics": ("Sharpedo Jet",),
    "TM64 Explosion": ("Sharpedo Jet",),
    "TM83 Infestation": ("Tauros Charge",),
    "Zygarde Cell - Route 7": ("Lapras Paddle", "Sharpedo Jet"),
}

# Mirrors rules.py's entrance access_rules (the real Ride ability
# requirement plus, since virtual_progression_gates defaults on, that
# island transition's Kahuna Medallion + Trial Captain Emblem(s) -
# rules.py's _MELEMELE_TO_AKALA_GATES/_AKALA_TO_ULAULA_GATES/
# _ULAULA_TO_PONI_GATES). Each region's access_rules is a list of AND
# groups; PopTracker ORs top-level list entries together and ANDs items
# within a single comma-separated string, so a single AND-only group is
# expressed as one array containing one comma-joined string.
ISLAND_ENTRANCE_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "Akala Island": (
        "Tauros Charge",
        "Kahuna Medallion (Hala)",
        "Trial Captain Emblem (Ilima)",
    ),
    "Ula'ula Island": (
        "Stoutland Search",
        "Charizard Glide",
        "Kahuna Medallion (Olivia)",
        "Trial Captain Emblem (Lana)",
        "Trial Captain Emblem (Kiawe)",
        "Trial Captain Emblem (Mallow)",
    ),
    "Poni Island": (
        "Mudsdale Gallop",
        "Sharpedo Jet",
        "Kahuna Medallion (Nanu)",
        "Trial Captain Emblem (Sophocles)",
        "Trial Captain Emblem (Acerola)",
    ),
}

# Mirrors rules.py's dedicated roadblock entrances (Access Aether
# Paradise/Enter Po Town), gating the Aether Paradise/Po Town
# sub-locations placed under Ula'ula Island above.
SUBREGION_ENTRANCE_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "Aether Paradise": ("Zygarde Cube", "Aether Keycard"),
    "Po Town": ("Skull Emblem",),
}

# Mirrors rules.py's completion_condition (Machamp Shove + the completion
# leg of the Virtual Progression Gate chain, _COMPLETION_GATES). Modeled
# as a synthetic goal location placed under Poni Island, matching the real
# Pokemon League being Poni Island's final story gate.
GOAL_LOCATION_NAME = "Champion Title Defense"
GOAL_REQUIREMENTS: tuple[str, ...] = (
    "Machamp Shove",
    "Kahuna Medallion (Hapu)",
    "Trial Captain Emblem (Mina)",
    "Elite Four Ticket (Hala)",
    "Elite Four Ticket (Olivia)",
    "Elite Four Ticket (Acerola)",
    "Elite Four Ticket (Kahili)",
)


# ---------------------------------------------------------------------------
# Step 4: locations.json - real island/story hierarchy (regions.py) with
# access_rules translated from the RULE MIRROR above.
# ---------------------------------------------------------------------------

def build_locations_json(
    locations_mod: types.ModuleType,
    name_to_code: dict[str, str],
    *,
    dexsanity: bool = False,
    seen_dexsanity: bool = False,
    virtual_progression_gates: bool = True,
    pokedex_gates: bool = False,
    strict_trial_logic: bool = False,
    randomize_overworld_items: bool = False,
    randomize_hidden_items: bool = False,
) -> list[dict[str, Any]]:
    region_locations: dict[str, list[str]] = {name: [] for name in ISLAND_REGION_NAMES.values()}
    region_locations["Aether Paradise"] = []
    region_locations["Po Town"] = []

    # LOCATION_ISLANDS iterates in insertion order (TM_LOCATIONS, then
    # KEY_ITEM_LOCATIONS, then ZYGARDE_CELL_LOCATIONS - locations.py's own
    # build order), so section order below is stable and matches
    # locations.py.
    for name, island in locations_mod.LOCATION_ISLANDS.items():
        region_locations[_region_for(name, island)].append(name)
    if dexsanity:
        for name, island in locations_mod.DEXSANITY_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)
    if seen_dexsanity:
        for name, island in locations_mod.SEEN_DEXSANITY_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)
    if virtual_progression_gates:
        for name, island in locations_mod.VIRTUAL_PROGRESSION_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)
    if pokedex_gates:
        for name, island in locations_mod.POKEDEX_GATE_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)
    if strict_trial_logic:
        for name, island in locations_mod.Z_CRYSTAL_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)
    if randomize_overworld_items:
        for name, island in locations_mod.OVERWORLD_ITEM_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)
    if randomize_hidden_items:
        for name, island in locations_mod.HIDDEN_ITEM_LOCATION_ISLANDS.items():
            region_locations[ISLAND_REGION_NAMES[island]].append(name)

    def and_rule(item_names: tuple[str, ...]) -> str:
        return ",".join(name_to_code[item_name] for item_name in item_names)

    def sections_for(names: list[str]) -> list[dict[str, Any]]:
        sections = []
        for name in names:
            section: dict[str, Any] = {"name": name, "item_count": 1}
            ride_options = RIDE_GATED_LOCATIONS.get(name)
            if ride_options:
                # OR of single-item requirements (rules.py's has_any()).
                section["access_rules"] = [name_to_code[item_name] for item_name in ride_options]
            strict_requirement = {
                "Charizard Glide": "Waterium Z",
                "TM39 Rock Tomb": "Waterium Z",
                "Zygarde Cell - Wela Volcano Park": "Waterium Z",
                "TM53 Energy Ball": "Firium Z",
                "TM67 Smart Strike": "Firium Z",
                "Zygarde Cell - Lush Jungle": "Firium Z",
            }.get(name)
            if strict_trial_logic and strict_requirement:
                existing = section.get("access_rules")
                requirement = name_to_code[strict_requirement]
                if existing:
                    section["access_rules"] = [f"{rule},{requirement}" for rule in existing]
                else:
                    section["access_rules"] = [requirement]
            sections.append(section)
        return sections

    def entrance_requirements(region_name: str) -> tuple[str, ...]:
        requirements = list(ISLAND_ENTRANCE_REQUIREMENTS[region_name])
        if not virtual_progression_gates:
            requirements = [
                name for name in requirements
                if not name.startswith(("Kahuna Medallion", "Trial Captain Emblem"))
            ]
        if pokedex_gates:
            requirements.append({
                "Akala Island": "Melemele Dex Diploma",
                "Ula'ula Island": "Akala Dex Diploma",
                "Poni Island": "Ula'ula Dex Diploma",
            }[region_name])
        if strict_trial_logic:
            requirements.extend({
                "Akala Island": ("Normalium Z",),
                "Ula'ula Island": ("Grassium Z",),
                "Poni Island": ("Ghostium Z", "Darkinium Z"),
            }[region_name])
        return tuple(requirements)

    aether_paradise = {
        "name": "Aether Paradise",
        "chest_unopened_img": "images/check_closed.png",
        "chest_opened_img": "images/check_open.png",
        "access_rules": [and_rule(SUBREGION_ENTRANCE_REQUIREMENTS["Aether Paradise"])],
        "sections": sections_for(region_locations["Aether Paradise"]),
        "map_locations": [{"map": "alola", "x": tracker_art.REGION_MARKERS["Aether Paradise"][0],
                           "y": tracker_art.REGION_MARKERS["Aether Paradise"][1]}],
    }
    po_town = {
        "name": "Po Town",
        "chest_unopened_img": "images/check_closed.png",
        "chest_opened_img": "images/check_open.png",
        "access_rules": [and_rule(
            SUBREGION_ENTRANCE_REQUIREMENTS["Po Town"]
            + (("Electrium Z",) if strict_trial_logic else ())
        )],
        "sections": sections_for(region_locations["Po Town"]),
        "map_locations": [{"map": "alola", "x": tracker_art.REGION_MARKERS["Po Town"][0],
                           "y": tracker_art.REGION_MARKERS["Po Town"][1]}],
    }

    poni_sections = sections_for(region_locations["Poni Island"])
    goal_requirements = list(GOAL_REQUIREMENTS)
    if not virtual_progression_gates:
        goal_requirements = [name for name in goal_requirements if name == "Machamp Shove"]
    if pokedex_gates:
        goal_requirements.append("Alola Pokedex Diploma")
    if strict_trial_logic:
        goal_requirements.extend(("Dragonium Z", "Fairium Z"))
    poni_sections.append(
        {
            "name": GOAL_LOCATION_NAME,
            "item_count": 1,
            "access_rules": [and_rule(tuple(goal_requirements))],
        }
    )

    regions = [
        {
            "name": "Melemele Island",
            "sections": sections_for(region_locations["Melemele Island"]),
        },
        {
            "name": "Akala Island",
            "access_rules": [and_rule(entrance_requirements("Akala Island"))],
            "sections": sections_for(region_locations["Akala Island"]),
        },
        {
            "name": "Ula'ula Island",
            "access_rules": [and_rule(entrance_requirements("Ula'ula Island"))],
            "sections": sections_for(region_locations["Ula'ula Island"]),
            "children": [aether_paradise, po_town],
        },
        {
            "name": "Poni Island",
            "access_rules": [and_rule(entrance_requirements("Poni Island"))],
            "sections": poni_sections,
        },
    ]
    for region in regions:
        x, y = tracker_art.REGION_MARKERS[region["name"]]
        region["map_locations"] = [{"map": "alola", "x": x, "y": y}]
        region["chest_unopened_img"] = "images/check_closed.png"
        region["chest_opened_img"] = "images/check_open.png"
    return regions


def build_layout(name_to_code: dict[str, str], items_mod: types.ModuleType) -> dict[str, Any]:
    """Show a map immediately, with navigable grids for every item category."""
    def grid(names: list[str], columns: int = 8) -> dict[str, Any]:
        codes = [name_to_code[name] for name in names]
        return {
            "type": "itemgrid",
            "item_size": "44,44",
            "rows": [codes[start:start + columns] for start in range(0, len(codes), columns)],
        }

    ride = [items_mod.RIDE_PAGER_ITEM_NAME, *items_mod.RIDE_ABILITY_ITEM_NAMES]
    important = ride + list(items_mod.ROADBLOCK_ITEM_NAMES)
    trials = list(items_mod.TYPE_Z_CRYSTAL_NAMES)
    other = [name for name in items_mod.ITEM_TABLE
             if name not in set(items_mod.TM_ITEM_NAMES + important + trials)]
    tabs = [
        {"title": "Alola Map", "content": {"type": "map", "maps": ["alola"]}},
        {"title": "TMs", "content": grid(items_mod.TM_ITEM_NAMES, 10)},
        {"title": "Z-Crystals", "content": grid(trials)},
        {"title": "Other Items", "content": grid(other)},
    ]
    return {
        "tracker_default": {
            "type": "container",
            "content": {
                "type": "dock",
                "content": [
                    {"type": "group", "dock": "top", "header": "Ride & Roadblocks",
                     "content": grid(important)},
                    {"type": "tabbed", "tabs": tabs},
                ],
            },
        },
    }


def build_maps() -> list[dict[str, Any]]:
    return [{"name": "alola", "img": "images/alola.png",
             "location_size": 22, "location_border_thickness": 2}]


# ---------------------------------------------------------------------------
# Step 5: manifest.json + scripts/init.lua
# ---------------------------------------------------------------------------

def build_manifest(game_name: str) -> dict[str, Any]:
    return {
        "name": "Pokemon Ultra Sun and Ultra Moon Archipelago",
        "game_name": game_name,
        "package_uid": PACK_PACKAGE_UID,
        "package_version": PACK_VERSION,
        "platform": "none",
        "author": "USUM Archipelago Project",
        "min_poptracker_version": MIN_POPTRACKER_VERSION,
        "variants": {
            "standard": {
                "display_name": "Standard (default options: Virtual Progression Gates on)",
                "flags": ["ap"],
            }
        },
    }


INIT_LUA = """\
-- init.lua
-- Loads the Pokemon Ultra Sun/Ultra Moon Archipelago item and location
-- tables generated by build_poptracker.py from this apworld's real
-- items.py (ITEM_TABLE) / locations.py (LOCATION_TABLE), with access
-- rules translated from rules.py/regions.py (Ride Pager ride abilities +
-- Kahuna Medallion/Trial Captain Emblem/Elite Four Ticket virtual
-- progression gates - see build_poptracker.py's module docstring).
--
Tracker:AddItems("items/items.json")
Tracker:AddLocations("locations/locations.json")
Tracker:AddMaps("maps/alola.json")
Tracker:AddLayouts("layouts/standard.json")
ScriptHost:LoadScript("scripts/autotracking.lua")
"""


def build_autotracking_lua(
    items_mod: types.ModuleType,
    locations_mod: types.ModuleType,
    name_to_code: dict[str, str],
    *,
    dexsanity: bool = False,
    seen_dexsanity: bool = False,
    virtual_progression_gates: bool = True,
    pokedex_gates: bool = False,
    strict_trial_logic: bool = False,
    randomize_overworld_items: bool = False,
    randomize_hidden_items: bool = False,
) -> str:
    """Build standard PopTracker Archipelago receive-side handlers."""
    item_mapping = {
        item_id: name_to_code[name]
        for name, item_id in items_mod.ITEM_NAME_TO_ID.items()
    }

    active_locations = list(locations_mod.LOCATION_TABLE)
    if dexsanity:
        active_locations += locations_mod.DEXSANITY_LOCATION_NAMES
    if seen_dexsanity:
        active_locations += locations_mod.SEEN_DEXSANITY_LOCATION_NAMES
    if virtual_progression_gates:
        active_locations += locations_mod.VIRTUAL_PROGRESSION_LOCATION_NAMES
    if pokedex_gates:
        active_locations += locations_mod.POKEDEX_GATE_LOCATION_NAMES
    if strict_trial_logic:
        active_locations += locations_mod.Z_CRYSTAL_LOCATION_NAMES
    if randomize_overworld_items:
        active_locations += locations_mod.OVERWORLD_ITEM_LOCATION_NAMES
    if randomize_hidden_items:
        active_locations += locations_mod.HIDDEN_ITEM_LOCATION_NAMES

    all_islands = {
        **locations_mod.LOCATION_ISLANDS,
        **locations_mod.DEXSANITY_LOCATION_ISLANDS,
        **locations_mod.SEEN_DEXSANITY_LOCATION_ISLANDS,
        **locations_mod.VIRTUAL_PROGRESSION_LOCATION_ISLANDS,
        **locations_mod.POKEDEX_GATE_LOCATION_ISLANDS,
        **locations_mod.Z_CRYSTAL_LOCATION_ISLANDS,
        **locations_mod.OVERWORLD_ITEM_LOCATION_ISLANDS,
        **locations_mod.HIDDEN_ITEM_LOCATION_ISLANDS,
    }
    location_mapping = {}
    for name in active_locations:
        region = _region_for(name, all_islands[name])
        if region in {"Aether Paradise", "Po Town"}:
            code = f"@Ula'ula Island/{region}/{name}"
        else:
            code = f"@{region}/{name}"
        location_mapping[locations_mod.LOCATION_NAME_TO_ID[name]] = code

    def lua_table(mapping: dict[int, str]) -> str:
        rows = [
            f"    [{key}] = {json.dumps(value, ensure_ascii=False)},"
            for key, value in sorted(mapping.items())
        ]
        return "{\n" + "\n".join(rows) + "\n}"

    return f"""\
-- Generated by build_poptracker.py. Standard receive-side AP autotracking.
local ITEM_MAPPING = {lua_table(item_mapping)}
local LOCATION_MAPPING = {lua_table(location_mapping)}
local last_item_index = -1

local function reset_object(code)
    local object = Tracker:FindObjectForCode(code)
    if not object then return end
    if object.AcquiredCount ~= nil then
        object.AcquiredCount = 0
    elseif object.AvailableChestCount ~= nil then
        object.AvailableChestCount = object.ChestCount or 1
    else
        object.Active = false
    end
end

local function on_clear(slot_data)
    last_item_index = -1
    for _, code in pairs(ITEM_MAPPING) do reset_object(code) end
    for _, code in pairs(LOCATION_MAPPING) do reset_object(code) end
end

local function on_item(index, item_id, item_name, player_number)
    if index <= last_item_index then return end
    last_item_index = index
    local code = ITEM_MAPPING[item_id]
    local object = code and Tracker:FindObjectForCode(code)
    if not object then return end
    if object.AcquiredCount ~= nil then
        object.AcquiredCount = object.AcquiredCount + 1
    else
        object.Active = true
    end
end

local function on_location(location_id, location_name)
    local code = LOCATION_MAPPING[location_id]
    local object = code and Tracker:FindObjectForCode(code)
    if not object then return end
    if object.AvailableChestCount ~= nil then
        object.AvailableChestCount = 0
    else
        object.Active = true
    end
end

Archipelago:AddClearHandler("USUM clear", on_clear)
Archipelago:AddItemHandler("USUM items", on_item)
Archipelago:AddLocationHandler("USUM locations", on_location)
"""

README_MD = """\
# Pokemon Ultra Sun/Ultra Moon Archipelago - PopTracker Pack

Generated by `build_poptracker.py` from this apworld's real
`items.py` (`ITEM_TABLE`) and `locations.py` (`LOCATION_TABLE`), with
access rules translated from `rules.py`/`regions.py`'s real Ride Pager
ride-ability gating and Kahuna Medallion/Trial Captain Emblem/Elite Four
Ticket "Virtual Progression Gates" logic (on by default - see
`options.py`'s `VirtualProgressionGates`).

## Scope / known limitations

* The default build mirrors the default APWorld options. Use
  `--dexsanity`, `--seen-dexsanity`, `--pokedex-gates`, `--strict-trial-logic`, and
  `--no-virtual-progression-gates` to match a specific seed. These flags
  include the corresponding optional checks and access rules.
* Connect PopTracker to the same Archipelago room and slot. Received items
  and server-confirmed checks update automatically.
* The Alola overview shows a clickable marker for each island, Aether
  Paradise and Po Town. Click a marker to see its checks and reachability.
  Use the tabs for TMs, Z-Crystals, and other items. All badge and map
  artwork is generated locally with this pack, without external assets.

Re-run `build_poptracker.py` any time `items.py`/`locations.py` change to
regenerate this pack. If `rules.py`'s gating logic changes, update
`build_poptracker.py`'s "RULE MIRROR" section to match (see that file's
module docstring).
"""


# ---------------------------------------------------------------------------
# Step 6: write the pack directory, validate, and zip it up.
# ---------------------------------------------------------------------------

def write_pack(
    output_dir: Path,
    manifest: dict,
    items_json: list,
    locations_json: list,
    autotracking_lua: str,
    name_to_code: dict[str, str],
    items_mod: types.ModuleType,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "items").mkdir(exist_ok=True)
    (output_dir / "locations").mkdir(exist_ok=True)
    (output_dir / "scripts").mkdir(exist_ok=True)
    (output_dir / "layouts").mkdir(exist_ok=True)
    (output_dir / "maps").mkdir(exist_ok=True)

    def dump(path: Path, data: Any) -> None:
        with path.open("w", encoding="utf-8", newline=chr(10)) as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write(chr(10))

    dump(output_dir / "manifest.json", manifest)
    dump(output_dir / "items" / "items.json", items_json)
    dump(output_dir / "locations" / "locations.json", locations_json)
    dump(output_dir / "layouts" / "standard.json", build_layout(name_to_code, items_mod))
    dump(output_dir / "maps" / "alola.json", build_maps())
    tracker_art.write_art(output_dir / "images", items_json)
    (output_dir / "scripts" / "init.lua").write_text(INIT_LUA, encoding="utf-8", newline=chr(10))
    (output_dir / "scripts" / "autotracking.lua").write_text(
        autotracking_lua, encoding="utf-8", newline=chr(10)
    )
    (output_dir / "README.md").write_text(README_MD, encoding="utf-8", newline=chr(10))


def validate_json_files(output_dir: Path, schema_dir: Path | None = None) -> list[str]:
    """Structural + (if the `jsonschema` package is available) official
    PopTracker schema validation. Returns a list of human-readable
    validation result lines; raises AssertionError on any failure.
    """
    results: list[str] = []

    manifest_path = output_dir / "manifest.json"
    items_path = output_dir / "items" / "items.json"
    locations_path = output_dir / "locations" / "locations.json"
    layouts_path = output_dir / "layouts" / "standard.json"
    maps_path = output_dir / "maps" / "alola.json"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    items_json = json.loads(items_path.read_text(encoding="utf-8"))
    locations_json = json.loads(locations_path.read_text(encoding="utf-8"))
    layouts = json.loads(layouts_path.read_text(encoding="utf-8"))
    maps = json.loads(maps_path.read_text(encoding="utf-8"))
    results.append(f"[OK] manifest.json is valid JSON ({manifest_path})")
    results.append(f"[OK] items/items.json is valid JSON ({len(items_json)} items)")
    results.append(f"[OK] locations/locations.json is valid JSON ({len(locations_json)} top-level regions)")

    assert layouts["tracker_default"]["content"]["content"][1]["tabs"][0]["content"]["maps"] == ["alola"]
    assert maps[0]["name"] == "alola"
    for item in items_json:
        image_path = output_dir / item["img"]
        assert image_path.is_file(), f"missing item badge: {image_path}"
        assert image_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"invalid badge: {image_path}"
    map_image = output_dir / maps[0]["img"]
    assert map_image.is_file() and map_image.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert all(region.get("map_locations") for region in locations_json)
    assert all(child.get("map_locations") for child in locations_json[2]["children"])
    for marker in (output_dir / "images" / "check_closed.png",
                   output_dir / "images" / "check_open.png"):
        assert marker.is_file() and marker.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert 'Tracker:AddLayouts("layouts/standard.json")' in (
        output_dir / "scripts" / "init.lua"
    ).read_text(encoding="utf-8")
    results.append(f"[OK] visible map, six markers, four layout tabs and {len(items_json)} PNG item badges")

    # Manual structural checks (always run, no extra dependency required).
    assert "package_uid" in manifest, "manifest.json missing required package_uid"
    for item in items_json:
        assert "type" in item, f"item missing type: {item}"
        assert "codes" in item, f"item missing codes: {item}"
    results.append("[OK] manual structural checks passed (manifest package_uid, item type/codes)")

    try:
        import jsonschema
        from referencing import Registry
        from referencing.jsonschema import DRAFT202012
    except ImportError:
        results.append("[SKIP] `jsonschema`/`referencing` not installed - skipped official PopTracker schema validation")
        return results

    if schema_dir is None or not schema_dir.exists():
        results.append("[SKIP] no --schema-dir provided (or path missing) - skipped official schema validation")
        return results

    items_schema = json.loads((schema_dir / "items_strict.json").read_text(encoding="utf-8"))
    locations_schema = json.loads((schema_dir / "locations_strict.json").read_text(encoding="utf-8"))
    manifest_strict_schema = json.loads((schema_dir / "manifest_strict.json").read_text(encoding="utf-8"))
    manifest_base_schema = json.loads((schema_dir / "manifest_base.json").read_text(encoding="utf-8"))

    registry = Registry().with_resource(
        manifest_base_schema["$id"], DRAFT202012.create_resource(manifest_base_schema)
    )

    jsonschema.validate(items_json, items_schema)
    results.append("[OK] items/items.json matches the official PopTracker strict items.json schema")

    jsonschema.validate(locations_json, locations_schema)
    results.append("[OK] locations/locations.json matches the official PopTracker strict locations.json schema")

    validator_cls = jsonschema.validators.validator_for(manifest_strict_schema)
    validator = validator_cls(manifest_strict_schema, registry=registry)
    validator.validate(manifest)
    results.append("[OK] manifest.json matches the official PopTracker strict manifest.json schema")

    return results


def zip_pack(output_dir: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(output_dir.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=path.relative_to(output_dir).as_posix())


def validate_zip(zip_path: Path) -> list[str]:
    results = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad_file = zf.testzip()
        assert bad_file is None, f"corrupt zip member: {bad_file}"
        names = set(zf.namelist())
        assert "manifest.json" in names, "manifest.json missing from zip root"
        assert "items/items.json" in names, "items/items.json missing from zip"
        assert "locations/locations.json" in names, "locations/locations.json missing from zip"
        assert "scripts/init.lua" in names, "scripts/init.lua missing from zip"
        assert "scripts/autotracking.lua" in names, "scripts/autotracking.lua missing from zip"
        assert "layouts/standard.json" in names, "tracker layout missing from zip"
        assert "maps/alola.json" in names, "Alola map missing from zip"
        assert "images/alola.png" in names, "Alola map image missing from zip"
        assert {"images/check_closed.png", "images/check_open.png"} <= names
        items = json.loads(zf.read("items/items.json"))
        for item in items:
            assert item["img"] in names, f"missing image for {item['name']}"
        layout = json.loads(zf.read("layouts/standard.json"))
        assert "tracker_default" in layout, "no default visible tracker layout"
        init = zf.read("scripts/init.lua")
        assert b'Tracker:AddLayouts("layouts/standard.json")' in init
        assert b'Tracker:AddMaps("maps/alola.json")' in init
        results.append(f"[OK] {zip_path.name} is a valid zip ({len(names)} files, CRC-checked via testzip())")
        results.append(
            "[OK] manifest.json/items/items.json/locations/locations.json/scripts/init.lua/"
            "scripts/autotracking.lua, layouts, map and item artwork present at expected paths"
        )
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Generate a standalone PopTracker pack (manifest.json, items/items.json, "
            "locations/locations.json, scripts/init.lua, scripts/autotracking.lua) from this apworld's real "
            "items.py ITEM_TABLE / locations.py LOCATION_TABLE, with Ride Pager ride-ability "
            "and Kahuna Medallion/Trial Captain Emblem/Elite Four Ticket access rules "
            "translated from rules.py/regions.py, then zip it."
        )
    )
    parser.add_argument(
        "--output-dir",
        default=str(PACKAGE_DIR / "build" / "poptracker_pack"),
        help="Directory to write the unpacked pack contents to (default: build/poptracker_pack next to this script)",
    )
    parser.add_argument(
        "--zip-path",
        default=str(PACKAGE_DIR / "build" / "USUM-PopTracker-Pack.zip"),
        help="Path to write the zipped pack to (default: build/USUM-PopTracker-Pack.zip next to this script)",
    )
    parser.add_argument(
        "--schema-dir",
        default=None,
        help=(
            "Optional directory containing cached official PopTracker JSON schema files "
            "(items_strict.json, locations_strict.json, manifest_strict.json, manifest_base.json) "
            "for full jsonschema validation, in addition to this script's own manual structural checks. "
            "Requires the `jsonschema`/`referencing` packages to be installed. Skipped if omitted."
        ),
    )
    parser.add_argument(
        "--dexsanity",
        action="store_true",
        help="Include all 807 Catch <Species> checks.",
    )
    parser.add_argument(
        "--seen-dexsanity",
        action="store_true",
        help="Include all 807 See <Species> checks.",
    )
    parser.add_argument(
        "--no-virtual-progression-gates",
        action="store_true",
        help="Generate logic for a seed with Virtual Progression Gates disabled.",
    )
    parser.add_argument(
        "--pokedex-gates",
        action="store_true",
        help="Include 50/150/300/500 caught-species diploma checks and requirements.",
    )
    parser.add_argument(
        "--strict-trial-logic",
        action="store_true",
        help="Include all Z-Crystal checks and strict trial-chain requirements.",
    )
    parser.add_argument(
        "--randomize-overworld-items",
        action="store_true",
        help="Include visible overworld pickup checks.",
    )
    parser.add_argument(
        "--randomize-hidden-items",
        action="store_true",
        help="Include hidden-item pickup checks.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    zip_path = Path(args.zip_path)
    schema_dir = Path(args.schema_dir) if args.schema_dir else None

    items_mod, locations_mod = _load_apworld_tables()
    print(f"[load] {len(items_mod.ITEM_TABLE)} items from items.py ITEM_TABLE")
    print(f"[load] {len(locations_mod.LOCATION_TABLE)} locations from locations.py LOCATION_TABLE")

    items_json, name_to_code = build_items_json(items_mod)
    locations_json = build_locations_json(
        locations_mod,
        name_to_code,
        dexsanity=args.dexsanity,
        seen_dexsanity=args.seen_dexsanity,
        virtual_progression_gates=not args.no_virtual_progression_gates,
        pokedex_gates=args.pokedex_gates,
        strict_trial_logic=args.strict_trial_logic,
        randomize_overworld_items=args.randomize_overworld_items,
        randomize_hidden_items=args.randomize_hidden_items,
    )
    manifest = build_manifest(items_mod.USUMItem.game)
    autotracking_lua = build_autotracking_lua(
        items_mod,
        locations_mod,
        name_to_code,
        dexsanity=args.dexsanity,
        seen_dexsanity=args.seen_dexsanity,
        virtual_progression_gates=not args.no_virtual_progression_gates,
        pokedex_gates=args.pokedex_gates,
        strict_trial_logic=args.strict_trial_logic,
        randomize_overworld_items=args.randomize_overworld_items,
        randomize_hidden_items=args.randomize_hidden_items,
    )

    write_pack(output_dir, manifest, items_json, locations_json, autotracking_lua,
               name_to_code, items_mod)
    print(f"[write] pack contents written to {output_dir}")

    for line in validate_json_files(output_dir, schema_dir):
        print(line)

    zip_pack(output_dir, zip_path)
    print(f"[zip] pack archived to {zip_path}")

    for line in validate_zip(zip_path):
        print(line)


if __name__ == "__main__":
    main()
