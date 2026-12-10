"""
Archipelago world for Pokemon Ultra Sun and Ultra Moon.

Generation touches no game data. rom.py writes a data-free ``.apusum``
manifest (seed, options, filled placements) and the player runs
usum_patcher.py against their own clean dump to build a LayeredFS mod.

Module layout
-------------
catalog.py       single source of truth: ids, regions, pickups, events, goals
options.py       YAML options; SLOT_DATA_OPTION_NAMES is derived from it
items.py         item classes and classification
locations.py     ``active_locations`` decides which checks exist
regions.py       stage-gated region graph, champion and goal events
rules.py         completion condition
patch_jobs.py    world-free job builder shared by generator and patcher
rom.py           writes the ``.apusum`` file
usum_patcher.py  player-facing patcher (CLI + Tk GUI)
client_logic.py  pure save-memory logic used by the client (unit-tested)
usum_memory_client.py  live multiworld client (Azahar via pymem)

Item pool
---------
Every enabled pickup contributes its vanilla item; events, gifts, stickers
and Dexsanity contribute weighted filler. The 7 ride unlocks replace filler
(or, if the pool has too little, non-TM pickup items). TM balls are locked
to a shuffled permutation of their own vanilla TMs, because TM-ball records
are only verified to work with TMs. Traps replace generated filler.
"""

from __future__ import annotations

from typing import ClassVar

from BaseClasses import ItemClassification, Tutorial
from worlds.AutoWorld import WebWorld, World

from .catalog import (
    FILLER_GAME_ITEMS,
    GAME_NAME,
    ITEM_NAME_TO_ID,
    LOCATION_NAME_TO_ID,
    RIDE_NAMES,
    TRAP_NAMES,
    game_item_name,
)
from .host_settings import USUMSettings
from .items import ITEM_NAME_GROUPS, USUMItem, item_classification
from .locations import active_locations, location_name_groups
from .options import OPTION_GROUPS, SLOT_DATA_OPTION_NAMES, USUMOptions
from .regions import create_regions
from .rom import generate_output as _rom_generate_output
from .rules import set_rules as _rules_set_rules


def launch_patcher(*args: str) -> None:
    """Launcher entry point; the import is deferred so generation never loads tkinter/pyctr."""
    from .usum_patcher import main

    main(*args)


def launch_client(*args: str) -> None:
    """Launcher entry point for the Azahar memory client (needs pymem)."""
    from .usum_memory_client import main

    main(*args)


def _register_launcher_component() -> None:
    try:
        from worlds.LauncherComponents import Component, SuffixIdentifier, Type, components, launch
    except ImportError:
        return

    if any(component.display_name == "USUM Patcher" for component in components):
        return

    def launch_component(*args: str) -> None:
        launch(launch_patcher, name="USUM Patcher", args=args)

    def launch_client_component(*args: str) -> None:
        launch(launch_client, name="USUM Client", args=args)

    components.append(
        Component(
            "USUM Client",
            func=launch_client_component,
            component_type=Type.CLIENT,
            description="Connect Ultra Sun/Ultra Moon running in Azahar to an Archipelago server.",
            game_name=GAME_NAME,
        )
    )
    components.append(
        Component(
            "USUM Patcher",
            func=launch_component,
            component_type=Type.TOOL,
            description="Turn your clean Ultra Sun/Ultra Moon .3ds or .cia into a LayeredFS mod folder.",
            file_identifier=SuffixIdentifier(".apusum"),
            game_name=GAME_NAME,
        )
    )


_register_launcher_component()

_FILLER_NAMES = [game_item_name(gid) for gid, _ in FILLER_GAME_ITEMS]
_FILLER_WEIGHTS = [weight for _, weight in FILLER_GAME_ITEMS]


class USUMWeb(WebWorld):
    theme = "jungle"
    option_groups = OPTION_GROUPS
    options_presets = {
        "First Run (easy)": {
            "goal": "champion",
            "randomize_starters": "randomized",
            "randomize_encounters": "bst",
            "randomize_trainers": "similar_strength",
            "randomize_totems": "totems_only",
            "exp_yield_multiplier": 200,
            "minimum_catch_rate": 90,
            "base_friendship_boost": "high",
            "instant_text": True,
            "wealth_management": "rich_start",
        },
        "Full Chaos": {
            "randomize_starters": "randomized",
            "early_game_safety": False,
            "randomize_encounters": "randomized",
            "randomize_static_encounters": "any",
            "randomize_gifts": True,
            "randomize_trainers": "randomized",
            "randomize_totems": "totems_and_allies",
            "totem_scaling": "chaotic",
            "randomize_personal": True,
            "randomize_abilities": "randomized",
            "randomize_learnsets": True,
            "tm_compatibility": "randomized",
            "randomize_evolutions": "randomized",
            "randomize_megas": True,
            "randomize_shops": True,
            "randomize_bgm": True,
            "trap_chance": 20,
            "instant_text": True,
        },
    }
    bug_report_page = "https://github.com/BlackDragon2435/USUMAP/issues"
    tutorials = [
        Tutorial(
            "Multiworld Setup Guide",
            "Install USUMAP, patch your own copy of the game, and connect it to a multiworld.",
            "English",
            "setup_en.md",
            "setup/en",
            ["Ash"],
        )
    ]


class USUMWorld(World):
    """
    Pokemon Ultra Sun and Ultra Moon: explore Alola with ride-pager logic,
    randomized Pokemon, trainers, items and shops, delivered as a
    Citra/Azahar/Luma3DS LayeredFS mod.
    """

    game = GAME_NAME
    author: str = "Ash"
    web = USUMWeb()

    options_dataclass = USUMOptions
    options: USUMOptions
    settings: ClassVar[USUMSettings]

    item_name_to_id = ITEM_NAME_TO_ID
    location_name_to_id = LOCATION_NAME_TO_ID
    item_name_groups = ITEM_NAME_GROUPS
    location_name_groups = location_name_groups()

    def generate_early(self) -> None:
        from .randomize_starters import select_starters

        select_starters(
            0, self.options.randomize_starters.value,
            self.options.custom_starters.species_ids()
            if self.options.randomize_starters == self.options.randomize_starters.option_custom
            else (),
            bool(self.options.early_game_safety),
        )

    def create_regions(self) -> None:
        create_regions(self)

    def create_item(self, name: str) -> USUMItem:
        return USUMItem(name, item_classification(name), self.item_name_to_id[name], self.player)

    def get_filler_item_name(self) -> str:
        return self.random.choices(_FILLER_NAMES, _FILLER_WEIGHTS)[0]

    def create_items(self) -> None:
        specs = active_locations(self.options)

        # TM balls: locked to a permutation of their own vanilla TMs.
        tm_specs = [spec for spec in specs if spec.tm]
        tms = [spec.vanilla_item for spec in tm_specs]
        self.random.shuffle(tms)
        for spec, tm in zip(tm_specs, tms):
            location = self.multiworld.get_location(spec.name, self.player)
            location.place_locked_item(self.create_item(tm))

        vanilla = [spec.vanilla_item for spec in specs if not spec.tm and spec.vanilla_item]
        generated = [self.get_filler_item_name() for spec in specs if not spec.tm and not spec.vanilla_item]

        # Rides replace generated filler first, then the least valuable pickup items.
        rides = list(RIDE_NAMES)
        while rides and generated:
            generated.pop()
            rides.pop()
        if rides:
            vanilla.sort(key=lambda name: item_classification(name) != ItemClassification.filler)
            if len(vanilla) < len(rides):
                raise RuntimeError("USUM: not enough locations for the 7 ride unlocks.")
            del vanilla[: len(rides)]

        trap_chance = int(self.options.trap_chance.value)
        generated = [
            self.random.choice(TRAP_NAMES) if self.random.randrange(100) < trap_chance else name
            for name in generated
        ]

        self.multiworld.itempool += [
            self.create_item(name) for name in (*RIDE_NAMES, *vanilla, *generated)
        ]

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
            remote_items=bool(self.options.remote_items),
        )
        data["goal"] = self.options.goal.current_key
        return data

    def generate_output(self, output_directory: str) -> None:
        _rom_generate_output(self, output_directory)
