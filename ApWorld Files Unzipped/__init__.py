"""
__init__.py
=============
Archipelago APWorld definition for Pokemon Ultra Sun and Ultra Moon.

This world does not implement its own ROM/GARC parsing logic - it wraps the
standalone randomizer scripts already developed and validated against real
dumped Ultra Sun/Ultra Moon GARC files.

Generation itself touches NO game data: rom.py writes a small, data-free
`.apusum` manifest (seed + option values), and the player runs
usum_patcher.py locally to reproduce the patched GARCs from their own
clean .3ds/.cia. See rom.py and patch_jobs.py for that split.

PACKAGING NOTE: this file expects all of the following to sit directly
alongside it in this same apworld package directory (i.e.
`worlds/usum_archipelago/garc_lib.py`, `worlds/usum_archipelago/
randomize_encounters.py`, etc.), so they can be imported with plain
relative imports. Copy them in from `3_APWorld_Generator` before packaging:

    garc_lib.py, randomize_encounters.py, trainer_randomizer.py,
    randomize_overworld_items.py, item_randomizer.py,
    evolution_randomizer.py, mega_randomizer.py,
    personal_randomizer.py, randomize_starters.py, totem_randomizer.py,
    bgm_randomizer.py, shiny_patcher.py, patch_jobs.py, version.py,
    usum_patcher.py, requirements.txt, docs/setup_en.md

---------------------------------------------------------------------------
Module layout
---------------------------------------------------------------------------
options.py       - the randomizer toggles + game_version/legendary-gate,
                   plus the Quality of Life sliders
host_settings.py - optional host.yaml paths (no longer needed to generate)
items.py         - real item table (100 TMs, 11 Key Items, Zygarde Cell filler,
                   5 Dexsanity filler items)
locations.py     - real location table (TM/Key Item/Zygarde Cell pickups,
                   plus 807 optional Dexsanity "Catch <Species>" checks)
regions.py       - create_regions() wiring (Melemele/Akala/Ula'ula/Poni)
rules.py         - set_rules() wiring (Ride ability/Kahuna progression gating)
patch_jobs.py    - world-free "what does this seed change" job builder,
                   shared by the generator and the client patcher
rom.py           - generate_output(): writes the slot's .apusum patch file
usum_patcher.py  - the player-facing client patcher (reads a raw .3ds/.cia
                   via pyctr and emits a LayeredFS mod folder), including
                   the Tk GUI behind the Launcher's "USUM Patcher" button

---------------------------------------------------------------------------
Item & location pool
---------------------------------------------------------------------------
items.py/locations.py define real Gen 7 checks grounded in verified Alola
map/item data (see their module docstrings for sources): all 100 TMs, the
real single Ride Pager Key Item plus its 7 flag-gated ride ability unlocks
and 3 other Key Items, and 95 Zygarde Cell/Totem Sticker pickups, each
placed into one of the four island regions and gated by real ride
ability/Kahuna-trial progression logic in rules.py. When the `dexsanity`
option is enabled, 807 additional "Catch <Species>" locations (real
National Dex #1-807, see pokemon_species.py) are added to the pool too,
filled round-robin with 5 Dexsanity filler items (Poke/Great/Ultra Ball,
Rare Candy, Max Potion) so the pool stays exactly 1 item per location.
When the `virtual_progression_gates` option is enabled, 15 additional
Archipelago-only logic locations/items (4 Kahuna Medallions, 7 Trial
Captain Emblems, 4 Elite Four Tickets) are added to the pool too, each
gating island entrances/completion in rules.py alongside the real ride
abilities.
"""

from __future__ import annotations

from typing import ClassVar

from BaseClasses import Item
from worlds.AutoWorld import World

from .host_settings import USUMSettings
from .items import (
    DEXSANITY_FILLER_ITEM_NAMES,
    ITEM_NAME_TO_ID,
    POKEDEX_DIPLOMA_NAMES,
    RIDE_ABILITY_ITEM_NAMES,
    ROADBLOCK_ITEM_NAMES,
    TM_ITEM_NAMES,
    TRAP_ITEM_NAMES,
    TYPE_Z_CRYSTAL_NAMES,
    USUMItem,
    ZYGARDE_CELL_ITEM_NAME,
    item_classification,
)
from .locations import (
    DEXSANITY_LOCATION_ISLANDS,
    DEXSANITY_LOCATION_NAMES,
    SEEN_DEXSANITY_LOCATION_ISLANDS,
    SEEN_DEXSANITY_LOCATION_NAMES,
    HIDDEN_ITEM_LOCATION_ISLANDS,
    HIDDEN_ITEM_LOCATION_NAMES,
    KAHUNA_LOCATIONS,
    LOCATION_DEFAULT_ITEM,
    LOCATION_ISLANDS,
    LOCATION_NAME_TO_ID,
    LOCATION_TABLE,
    OVERWORLD_ITEM_LOCATION_ISLANDS,
    OVERWORLD_ITEM_LOCATION_NAMES,
    POKEDEX_GATE_LOCATION_ISLANDS,
    POKEDEX_GATE_LOCATION_NAMES,
    TRIAL_CAPTAIN_LOCATIONS,
    VIRTUAL_PROGRESSION_LOCATION_NAMES,
    VIRTUAL_PROGRESSION_LOCATION_ISLANDS,
    Z_CRYSTAL_LOCATION_ISLANDS,
    Z_CRYSTAL_LOCATION_NAMES,
    ZYGARDE_CELL_LOCATIONS,
)
from .options import SLOT_DATA_OPTION_NAMES, USUMOptions
from .regions import create_regions
from .rom import generate_output as _rom_generate_output
from .rules import set_rules as _rules_set_rules

# ---------------------------------------------------------------------------
# Archipelago Launcher registration
# ---------------------------------------------------------------------------
# Adds a "USUM Patcher" button to the Launcher so players never need a
# terminal, and registers `.apusum` with the Launcher's "Open Patch" flow
# (and the file associations the installer creates) so double-clicking a
# generated patch opens the patcher with that file already filled in.


def launch_patcher(*args: str) -> None:
    """
    Entry point for the Launcher button.

    The import is deliberately deferred to call time rather than done at
    module scope: this module is imported for *every* generation and by the
    Launcher just to build its button list, and there is no reason to pull
    tkinter (or, transitively, the patcher's pyctr dependency) into those
    processes. A player without tkinter installed can still generate games.

    `*args` matches the Component contract - the Kivy Launcher calls
    `func()` with nothing, while the CLI and patch-file paths forward the
    remaining arguments (such as the .apusum path) straight through.
    """
    from .usum_patcher import main

    main(*args)


def _register_launcher_component() -> None:
    try:
        from worlds.LauncherComponents import Component, SuffixIdentifier, Type, components, launch
    except ImportError:
        # Older Archipelago cores predate LauncherComponents; the world
        # still generates fine, players just use the patcher directly.
        return

    if any(component.display_name == "USUM Patcher" for component in components):
        return

    def launch_component(*args: str) -> None:
        # `launch()` runs the patcher in a subprocess when the Kivy GUI is
        # up, which keeps the Tk window from fighting Kivy for the main
        # thread's event loop, and calls it inline in CLI mode.
        launch(launch_patcher, name="USUM Patcher", args=args)

    components.append(
        Component(
            "USUM Patcher",
            func=launch_component,
            component_type=Type.TOOL,
            description="Turn your clean Ultra Sun/Ultra Moon .3ds or .cia into a LayeredFS mod folder.",
            file_identifier=SuffixIdentifier(".apusum"),
            game_name="Pokemon Ultra Sun and Ultra Moon",
        )
    )


_register_launcher_component()

_ALL_LOCATION_ISLANDS = {
    **LOCATION_ISLANDS,
    **DEXSANITY_LOCATION_ISLANDS,
    **SEEN_DEXSANITY_LOCATION_ISLANDS,
    **VIRTUAL_PROGRESSION_LOCATION_ISLANDS,
    **POKEDEX_GATE_LOCATION_ISLANDS,
    **Z_CRYSTAL_LOCATION_ISLANDS,
    **OVERWORLD_ITEM_LOCATION_ISLANDS,
    **HIDDEN_ITEM_LOCATION_ISLANDS,
}


class USUMWorld(World):
    """
    Pokemon Ultra Sun and Pokemon Ultra Moon, patched via direct GARC
    manipulation (species/trainer/item/evolution/mega/personal-data
    randomization) and delivered as a Citra/Azahar LayeredFS mod.
    """

    game = "Pokemon Ultra Sun and Ultra Moon"
    author: str = "Ash"

    options_dataclass = USUMOptions
    options: USUMOptions
    settings: ClassVar[USUMSettings]

    item_name_to_id = ITEM_NAME_TO_ID
    location_name_to_id = LOCATION_NAME_TO_ID
    item_name_groups = {
        "TMs": set(TM_ITEM_NAMES),
        "Ride Abilities": set(RIDE_ABILITY_ITEM_NAMES),
        "Z-Crystals": set(TYPE_Z_CRYSTAL_NAMES),
        "Traps": set(TRAP_ITEM_NAMES),
        "Pokedex Diplomas": set(POKEDEX_DIPLOMA_NAMES),
    }
    location_name_groups = {
        "Zygarde Cells": {entry[0] for entry in ZYGARDE_CELL_LOCATIONS},
        "Pokedex Gates": set(POKEDEX_GATE_LOCATION_NAMES),
        "Island Trials": {
            entry[0] for entry in (*KAHUNA_LOCATIONS, *TRIAL_CAPTAIN_LOCATIONS)
        },
        "Melemele Checks": {
            name for name, island in _ALL_LOCATION_ISLANDS.items() if island == "melemele"
        },
        "Akala Checks": {
            name for name, island in _ALL_LOCATION_ISLANDS.items() if island == "akala"
        },
        "Ula'ula Checks": {
            name for name, island in _ALL_LOCATION_ISLANDS.items() if island == "ulaula"
        },
        "Poni Checks": {
            name for name, island in _ALL_LOCATION_ISLANDS.items() if island == "poni"
        },
        "Overworld Items": set(OVERWORLD_ITEM_LOCATION_NAMES),
        "Hidden Items": set(HIDDEN_ITEM_LOCATION_NAMES),
        "Seen Dexsanity": set(SEEN_DEXSANITY_LOCATION_NAMES),
        "Caught Dexsanity": set(DEXSANITY_LOCATION_NAMES),
    }

    # ---- required World "steps" -----------------------------------------

    def create_regions(self) -> None:
        create_regions(self)

    def create_item(self, name: str) -> Item:
        return USUMItem(name, item_classification(name), self.item_name_to_id[name], self.player)

    def create_items(self) -> None:
        location_names = list(LOCATION_TABLE)
        if self.options.dexsanity:
            location_names += DEXSANITY_LOCATION_NAMES
        if self.options.seen_dexsanity:
            location_names += SEEN_DEXSANITY_LOCATION_NAMES
        if self.options.virtual_progression_gates:
            location_names += VIRTUAL_PROGRESSION_LOCATION_NAMES
        if self.options.pokedex_gates:
            for location_name in POKEDEX_GATE_LOCATION_NAMES:
                diploma_name = LOCATION_DEFAULT_ITEM[location_name]
                self.multiworld.get_location(location_name, self.player).place_locked_item(
                    self.create_item(diploma_name)
                )
        if self.options.strict_trial_logic:
            location_names += Z_CRYSTAL_LOCATION_NAMES
        if self.options.randomize_overworld_items:
            location_names += OVERWORLD_ITEM_LOCATION_NAMES
        if self.options.randomize_hidden_items:
            location_names += HIDDEN_ITEM_LOCATION_NAMES

        item_names = [LOCATION_DEFAULT_ITEM[location_name] for location_name in location_names]

        # Add the two mandatory roadblocks without changing pool size by
        # replacing ordinary Zygarde Cell filler slots.
        for roadblock in ROADBLOCK_ITEM_NAMES:
            index = item_names.index(ZYGARDE_CELL_ITEM_NAME)
            item_names[index] = roadblock

        trap_chance = int(self.options.trap_chance.value)
        eligible_fillers = {ZYGARDE_CELL_ITEM_NAME, *DEXSANITY_FILLER_ITEM_NAMES}
        for index, name in enumerate(item_names):
            if name in eligible_fillers and self.random.randrange(100) < trap_chance:
                item_names[index] = self.random.choice(TRAP_ITEM_NAMES)

        self.multiworld.itempool += [self.create_item(name) for name in item_names]

    def get_filler_item_name(self) -> str:
        return ZYGARDE_CELL_ITEM_NAME

    def set_rules(self) -> None:
        _rules_set_rules(self)

    def fill_slot_data(self) -> dict:
        from .field_item_placements import FOREIGN_ITEM, native_field_location_ids

        data = self.options.as_dict(*SLOT_DATA_OPTION_NAMES)
        placements = {
            location.address: (
                location.item.name if location.item.player == self.player else FOREIGN_ITEM
            )
            for location in self.multiworld.get_locations(self.player)
            if location.address is not None and location.item is not None
        }
        data["native_field_location_ids"] = native_field_location_ids(
            placements,
            overworld=bool(self.options.randomize_overworld_items),
            hidden=bool(self.options.randomize_hidden_items),
        )
        return data

    # ---- output generation -------------------------------------------------

    def generate_output(self, output_directory: str) -> None:
        _rom_generate_output(self, output_directory)
