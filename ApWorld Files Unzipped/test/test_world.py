from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from BaseClasses import CollectionState, ItemClassification, LocationProgressType
from Fill import distribute_items_restrictive
from test.general import setup_multiworld
from worlds.Files import is_ap_player_container

from . import USUMTestBase
from .. import USUMWorld
from ..catalog import (
    EVENT_BY_NAME,
    GOAL_EVENTS,
    ITEM_NAME_TO_ID,
    LOCATION_NAME_TO_ID,
    PICKUPS,
    REGIONS,
    RIDE_NAMES,
    STAGE_RIDES,
    TM_NAMES,
    game_item_name,
    item_grant,
    location_trigger,
)
from ..items import CHAMPION_EVENT_ITEM, VICTORY_ITEM
from ..item_labels import parse_labels
from ..patch_container import read_patch_file
from ..patch_jobs import PatchConfig, build_jobs
from ..regions import GOAL_EVENT_LOCATION


class TestCatalogConsistency(unittest.TestCase):
    def test_every_location_has_a_client_trigger(self) -> None:
        missing = [name for name, lid in LOCATION_NAME_TO_ID.items() if location_trigger(lid) is None]
        self.assertEqual(missing, [])

    def test_every_item_has_a_client_grant(self) -> None:
        missing = [name for name, iid in ITEM_NAME_TO_ID.items() if item_grant(iid) is None]
        self.assertEqual(missing, [])

    def test_every_pickup_vanilla_item_is_an_archipelago_item(self) -> None:
        for pickup in PICKUPS:
            self.assertIn(game_item_name(pickup.vanilla_item), ITEM_NAME_TO_ID, pickup.name)
            self.assertEqual(pickup.is_tm, game_item_name(pickup.vanilla_item) in TM_NAMES, pickup.name)

    def test_stages_accumulate_rides(self) -> None:
        for earlier, later in zip(STAGE_RIDES, STAGE_RIDES[1:]):
            self.assertLessEqual(set(earlier), set(later))
        self.assertEqual(set(STAGE_RIDES[-1]), set(RIDE_NAMES))


class TestDefaultWorld(USUMTestBase):
    def test_pool_matches_locations_and_rides_are_progression(self) -> None:
        world = self.multiworld.worlds[self.player]
        addressed = [loc for loc in self.multiworld.get_locations(self.player) if loc.address is not None]
        pool = [item for item in self.multiworld.itempool if item.player == self.player]
        locked = [loc for loc in addressed if loc.locked]
        self.assertEqual(len(pool) + len(locked), len(addressed))
        for ride in RIDE_NAMES:
            items = [item for item in pool if item.name == ride]
            self.assertEqual(len(items), 1, ride)
            self.assertTrue(items[0].classification & ItemClassification.progression)
        self.assertEqual(world.options.goal.current_key, "champion")

    def test_tm_balls_hold_their_own_tms(self) -> None:
        tm_locations = [self.multiworld.get_location(p.name, self.player) for p in PICKUPS if p.is_tm]
        self.assertTrue(tm_locations)
        self.assertEqual(
            sorted(loc.item.name for loc in tm_locations),
            sorted(game_item_name(p.vanilla_item) for p in PICKUPS if p.is_tm),
        )

    def test_league_needs_every_ride_and_postgame_needs_champion(self) -> None:
        league_rides = STAGE_RIDES[REGIONS["Pokemon League"]]
        state = CollectionState(self.multiworld)
        for ride in league_rides[:-1]:
            state.collect(self.world.create_item(ride), prevent_sweep=True)
        self.assertFalse(self.multiworld.get_region("Pokemon League", self.player).can_reach(state))
        state.collect(self.world.create_item(league_rides[-1]), prevent_sweep=True)
        self.assertTrue(self.multiworld.get_region("Pokemon League", self.player).can_reach(state))
        self.assertFalse(state.has(CHAMPION_EVENT_ITEM, self.player))
        self.assertFalse(self.multiworld.get_region("Postgame Alola", self.player).can_reach(state))

    def test_postgame_checks_are_excluded_for_champion_goal(self) -> None:
        for loc in self.multiworld.get_region("Postgame Alola", self.player).locations:
            if loc.address is not None:
                self.assertEqual(loc.progress_type, LocationProgressType.EXCLUDED, loc.name)


class TestGoals(unittest.TestCase):
    def test_each_goal_places_victory_in_its_region(self) -> None:
        for seed, goal in enumerate(GOAL_EVENTS, 30):
            with self.subTest(goal=goal):
                multiworld = setup_multiworld(USUMWorld, seed=seed, options={"goal": goal})
                distribute_items_restrictive(multiworld)
                self.assertTrue(multiworld.can_beat_game())
                location = multiworld.get_location(GOAL_EVENT_LOCATION, 1)
                self.assertEqual(location.item.name, VICTORY_ITEM)
                self.assertEqual(location.parent_region.name, EVENT_BY_NAME[GOAL_EVENTS[goal]].region)
                self.assertEqual(multiworld.worlds[1].fill_slot_data()["goal"], goal)


class TestOptionMatrix(unittest.TestCase):
    CASES = (
        ({}, {"game_version": "ultra_moon", "goal": "necrozma"}),
        (
            {"randomize_overworld_items": 0, "randomize_hidden_items": 0, "goal": "rainbow_rocket",
             "randomize_starters": "three_stage", "randomize_encounters": "bst"},
            {"remote_items": 1, "trap_chance": 100, "goal": "battle_tree",
             "randomize_starters": "custom", "custom_starters": ["Bulbasaur", "charmander", 7]},
        ),
        (
            {"dexsanity": "both", "totem_stickers": 1, "gift_checks": 1,
             "randomize_encounters": "area_1to1", "randomize_trainers": "similar_strength",
             "trainer_level_scaling": 150, "randomize_totems": "totems_only"},
            {"randomize_hidden_items": 0, "randomize_shops": 1, "randomize_static_encounters": "any",
             "randomize_gifts": 1, "tm_compatibility": "randomized", "learnset_type_bias": 1,
             "ease_evolutions": 1, "randomize_abilities": "randomized_with_wonder_guard",
             "randomize_evolutions": "randomized_with_legendaries"},
        ),
    )

    # Merged YAML choices -> the flat PatchConfig fields old .apusum files use.
    EXPECTED_FLAGS = {
        (12, 1): {"dexsanity": 1, "seen_dexsanity": 1, "randomize_trainers": 1, "trainer_bst_matching": 1,
                  "randomize_totems": 1, "randomize_totem_allies": 0},
        (12, 2): {"randomize_abilities": 1, "ban_wonder_guard": 0, "randomize_evolutions": 1,
                  "allow_legendary_evolutions": 1, "dexsanity": 0, "seen_dexsanity": 0},
        (11, 2): {"custom_starters": [1, 4, 7]},
    }

    def test_two_player_option_combinations_fill_complete_and_serialize(self) -> None:
        for seed, options in enumerate(self.CASES, 10):
            with self.subTest(seed=seed):
                multiworld = setup_multiworld([USUMWorld, USUMWorld], seed=seed, options=list(options))
                distribute_items_restrictive(multiworld)
                self.assertFalse(multiworld.get_unfilled_locations())
                self.assertTrue(multiworld.can_beat_game())
                for player in multiworld.player_ids:
                    world = multiworld.worlds[player]
                    with TemporaryDirectory() as output:
                        world.generate_output(output)
                        patch_files = list(Path(output).glob("*.apusum"))
                        self.assertEqual(len(patch_files), 1)
                        patch_file = patch_files[0]
                        data_bytes = patch_file.read_bytes()
                        loaded = read_patch_file(patch_file)
                    manifest = loaded.manifest
                    # archipelago.gg room pages only offer a download for real player containers ...
                    self.assertTrue(is_ap_player_container(world.game, data_bytes, player))
                    # ... and WebHostLib.upload parses the slot from AP_<seed>_P<slot>_<name>.
                    _, _, slot_id, *_ = patch_file.name.split(".")[0].split("_", 3)
                    self.assertEqual(int(slot_id[1:]), player)
                    self.assertEqual(loaded.player, player)
                    self.assertEqual(loaded.player_name, multiworld.player_name[player])
                    for key, value in self.EXPECTED_FLAGS.get((seed, player), {}).items():
                        self.assertEqual(manifest["options"][key], value, key)
                    addressed = [loc for loc in multiworld.get_locations(player) if loc.address is not None]
                    self.assertEqual(len(manifest["placements"]), len(addressed))
                    data = world.fill_slot_data()
                    self.assertEqual(data["native_field_location_ids"], manifest["native_field_location_ids"])
                    if world.options.remote_items:
                        tm_ids = {p.location_id for p in PICKUPS if p.is_tm}
                        self.assertTrue(set(data["native_field_location_ids"]) <= tm_ids)
                    config = PatchConfig.from_dict({
                        **manifest["options"], "seed": manifest["seed"],
                        "game_version": manifest["game_version"],
                    })
                    labels = parse_labels(manifest["placement_labels"])
                    if world.options.randomize_overworld_items or world.options.randomize_hidden_items:
                        self.assertTrue(labels)
                    for location in addressed:
                        label = labels.get(location.address)
                        if label is None:
                            continue
                        self.assertEqual(label.item, location.item.name)
                        if location.item.player != player:
                            self.assertEqual(label.player, multiworld.player_name[location.item.player])
                        else:
                            self.assertEqual(label.player, "")
                    jobs = build_jobs(config, {int(k): v for k, v in manifest["placements"].items()}, labels)
                    paths = [job.romfs_path for job in jobs]
                    self.assertEqual(len(paths), len(set(paths)))
                    self.assertIn("scripts", [job.label for job in jobs])

    def test_invalid_custom_starters_fail_during_generation(self) -> None:
        with self.assertRaisesRegex(ValueError, "custom_starters"):
            setup_multiworld(USUMWorld, seed=10, options={
                "randomize_starters": "custom", "custom_starters": [1, 4]
            })
