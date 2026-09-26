import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import USUMTestBase
from ..locations import (
    FIELD_ITEM_LOCATION_FLAGS,
    HIDDEN_ITEM_LOCATION_NAMES,
    LOCATION_NAME_TO_ID,
    OVERWORLD_ITEM_LOCATION_NAMES,
    SEEN_DEXSANITY_LOCATION_NAMES,
    DEXSANITY_LOCATION_NAMES,
)
from ..randomize_overworld_items import (
    AREA_LOCATION_NAMES,
    HIDDEN_PICKUPS,
    OVERWORLD_PICKUPS,
    PICKUPS,
    PICKUP_LOCATION_NAMES,
)


class TestLocations(USUMTestBase):
    def test_location_ids_are_unique(self) -> None:
        self.assertEqual(len(LOCATION_NAME_TO_ID), len(set(LOCATION_NAME_TO_ID.values())))

    def test_all_default_locations_reachable_with_all_state(self) -> None:
        state = self.multiworld.get_all_state()
        for location in self.multiworld.get_locations():
            with self.subTest(location=location.name):
                self.assertTrue(location.can_reach(state))

    def test_field_pickup_flags_are_unique(self) -> None:
        expected = len(OVERWORLD_ITEM_LOCATION_NAMES) + len(HIDDEN_ITEM_LOCATION_NAMES)
        self.assertEqual(len(FIELD_ITEM_LOCATION_FLAGS), expected)
        self.assertEqual(len(set(FIELD_ITEM_LOCATION_FLAGS.values())), expected)

    def test_field_pickup_catalog_matches_verified_rom_counts(self) -> None:
        self.assertEqual(len(PICKUPS), 388)
        self.assertEqual(len(OVERWORLD_PICKUPS), 237)
        self.assertEqual(len(HIDDEN_PICKUPS), 151)
        self.assertEqual(len(FIELD_ITEM_LOCATION_FLAGS), 388)

    def test_pickup_catalog_has_one_archipelago_check_per_flag(self) -> None:
        self.assertEqual(len(PICKUPS), len({pickup.flag for pickup in PICKUPS}))

    def test_every_pickup_has_a_readable_unique_location_name(self) -> None:
        self.assertEqual({pickup.area for pickup in PICKUPS}, set(AREA_LOCATION_NAMES))
        names = [pickup.name for pickup in PICKUPS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(PICKUP_LOCATION_NAMES), len(PICKUPS))
        self.assertFalse(any("Area " in name or "Flag " in name for name in names))


class TestExpandedFieldLocations(USUMTestBase):
    options = {
        "randomize_overworld_items": 1,
        "randomize_hidden_items": 1,
    }

    def test_all_field_checks_are_created(self) -> None:
        created = {location.name for location in self.multiworld.get_locations()}
        self.assertTrue(set(OVERWORLD_ITEM_LOCATION_NAMES) <= created)
        self.assertTrue(set(HIDDEN_ITEM_LOCATION_NAMES) <= created)

    def test_filled_seed_exports_exact_field_placements_and_slot_data(self) -> None:
        world = self.multiworld.worlds[self.player]
        unfilled = [location for location in self.multiworld.get_locations(self.player)
                    if location.item is None]
        self.assertEqual(len(unfilled), len(self.multiworld.itempool))
        for location, item in zip(unfilled, self.multiworld.itempool):
            location.item = item
        field_name = OVERWORLD_ITEM_LOCATION_NAMES[0]
        field_location = self.multiworld.get_location(field_name, self.player)
        field_location.item = world.create_item("TM01 Work Up")
        with TemporaryDirectory() as directory:
            world.generate_output(directory)
            manifest_path = next(Path(directory).glob("*.apusum"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(
            manifest["placements"][str(LOCATION_NAME_TO_ID[field_name])], "TM01 Work Up"
        )
        self.assertIn(LOCATION_NAME_TO_ID[field_name],
                      manifest["native_field_location_ids"])
        self.assertEqual(
            manifest["native_field_location_ids"],
            world.fill_slot_data()["native_field_location_ids"],
        )


class TestSeenDexsanity(USUMTestBase):
    options = {"seen_dexsanity": 1, "dexsanity": 0}

    def test_seen_checks_replace_caught_checks_when_only_seen_enabled(self) -> None:
        created = {location.name for location in self.multiworld.get_locations()}
        self.assertEqual(len(SEEN_DEXSANITY_LOCATION_NAMES), 807)
        self.assertTrue(set(SEEN_DEXSANITY_LOCATION_NAMES) <= created)
        self.assertFalse(set(DEXSANITY_LOCATION_NAMES) & created)


class TestBothDexsanities(USUMTestBase):
    options = {"seen_dexsanity": 1, "dexsanity": 1}

    def test_both_checks_create_unique_ids_and_balanced_pool(self) -> None:
        created = {location.name for location in self.multiworld.get_locations()}
        self.assertTrue(set(SEEN_DEXSANITY_LOCATION_NAMES) <= created)
        self.assertTrue(set(DEXSANITY_LOCATION_NAMES) <= created)
        self.assertEqual(
            len({self.multiworld.get_location(name, self.player).address for name in
                 SEEN_DEXSANITY_LOCATION_NAMES + DEXSANITY_LOCATION_NAMES}),
            1614,
        )
