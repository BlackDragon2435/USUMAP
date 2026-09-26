import struct
from types import SimpleNamespace
from unittest.mock import patch

from . import USUMTestBase
from .. import evolution_randomizer, garc_lib, gen7_text, item_randomizer, randomize_encounters
from ..field_item_placements import (
    FOREIGN_ITEM,
    game_item_id,
    native_field_location_ids,
    parse_placements,
)
from ..items import ITEM_NAME_TO_ID, ITEM_TABLE
from ..locations import HIDDEN_ITEM_LOCATION_NAMES, LOCATION_NAME_TO_ID, OVERWORLD_ITEM_LOCATION_NAMES
from ..patch_jobs import PatchConfig, build_jobs
from ..randomize_overworld_items import PICKUPS, patch_overworld_item_checks
from ..rom import build_manifest


class TestItems(USUMTestBase):
    def test_filled_field_pickups_preserve_native_items(self) -> None:
        placements = {
            LOCATION_NAME_TO_ID[name]: FOREIGN_ITEM
            for name in OVERWORLD_ITEM_LOCATION_NAMES + HIDDEN_ITEM_LOCATION_NAMES
        }
        first = LOCATION_NAME_TO_ID[OVERWORLD_ITEM_LOCATION_NAMES[0]]
        second = LOCATION_NAME_TO_ID[OVERWORLD_ITEM_LOCATION_NAMES[1]]
        placements[first] = "TM01 Work Up"
        placements[second] = "Poke Ball"
        config = PatchConfig(seed=42, randomize_overworld_items=1)
        manifest = build_manifest(config, "Test", placements)
        self.assertEqual(manifest["placements"][str(first)], "TM01 Work Up")
        self.assertEqual(manifest["native_field_location_ids"], [first, second])
        self.assertIsNotNone(game_item_id("TM01 Work Up"))
        self.assertEqual(game_item_id("Poke Ball"), 4)
        self.assertIsNone(game_item_id(FOREIGN_ITEM))
        self.assertIsNone(game_item_id("Tauros Charge"))
        self.assertEqual(
            parse_placements(
                manifest["placements"], overworld=True, hidden=False
            ), placements
        )
        job_names = [job.label for job in build_jobs(config, placements)]
        self.assertIn("item", job_names)
        self.assertIn("game_text_en", job_names)

    def test_all_native_fields_do_not_relabel_any_item_text(self) -> None:
        placements = {
            LOCATION_NAME_TO_ID[name]: "Poke Ball"
            for name in OVERWORLD_ITEM_LOCATION_NAMES
        }
        config = PatchConfig(seed=42, randomize_items=1, randomize_overworld_items=1)
        manifest = build_manifest(config, "Test", placements)
        self.assertEqual(len(manifest["native_field_location_ids"]), len(placements))
        jobs = [job.label for job in build_jobs(config, placements)]
        self.assertNotIn("item", jobs)
        self.assertNotIn("game_text_en", jobs)
        self.assertIn("encdata", jobs)

    def test_missing_field_placement_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Missing filled placement"):
            native_field_location_ids({}, overworld=True, hidden=False)
        with self.assertRaisesRegex(ValueError, "Invalid item placement"):
            parse_placements({"not-a-location": "Poke Ball"}, overworld=True, hidden=False)
        with self.assertRaisesRegex(ValueError, "missing its filled item placements"):
            parse_placements(None, overworld=True, hidden=False)

    def test_native_pickup_is_not_delivered_twice_after_reconnect(self) -> None:
        from .. import usum_memory_client as client

        location = LOCATION_NAME_TO_ID[OVERWORLD_ITEM_LOCATION_NAMES[0]]
        other = LOCATION_NAME_TO_ID[OVERWORLD_ITEM_LOCATION_NAMES[1]]
        ctx = SimpleNamespace(
            slot=1, slot_data={"native_field_location_ids": [location]},
            pm=object(), save_block_base=123, items_applied_count=0,
            items_received=[
                SimpleNamespace(player=1, location=location, item=ITEM_NAME_TO_ID["Poke Ball"]),
                SimpleNamespace(player=1, location=other, item=ITEM_NAME_TO_ID["Poke Ball"]),
                SimpleNamespace(player=2, location=location, item=ITEM_NAME_TO_ID["Poke Ball"]),
            ],
        )
        with patch.object(client, "read_event_flag", return_value=True) as read_flag, \
                patch.object(client, "grant_item", return_value=True) as grant:
            client._apply_pending_items(ctx)
        self.assertEqual(ctx.items_applied_count, 3)
        read_flag.assert_called_once()
        self.assertEqual(grant.call_count, 2)

    def test_native_item_received_before_pickup_is_delivered(self) -> None:
        from .. import usum_memory_client as client

        location = LOCATION_NAME_TO_ID[OVERWORLD_ITEM_LOCATION_NAMES[0]]
        ctx = SimpleNamespace(
            slot=1, slot_data={"native_field_location_ids": [location]},
            pm=object(), save_block_base=123, items_applied_count=0,
            items_received=[
                SimpleNamespace(player=1, location=location, item=ITEM_NAME_TO_ID["Poke Ball"])
            ],
        )
        with patch.object(client, "read_event_flag", return_value=False), \
                patch.object(client, "grant_item", return_value=True) as grant:
            client._apply_pending_items(ctx)
        self.assertEqual(ctx.items_applied_count, 1)
        grant.assert_called_once()

    def test_ei_records_use_filled_item_ids_for_all_flag_aliases(self) -> None:
        from collections import defaultdict

        from ..randomize_overworld_items import AP_PLACEHOLDER_GAME_ITEM_ID

        first, second = PICKUPS[:2]
        grouped = defaultdict(lambda: defaultdict(list))
        for pickup in PICKUPS:
            grouped[pickup.area][pickup.blob].append(pickup.flag)
        grouped[first.area][first.blob].append(first.flag)
        files = [b""] * ((max(grouped) + 1) * randomize_encounters.ENCOUNTER_AREA_STRIDE)
        for area, blobs in grouped.items():
            item_blobs = [b""] * (max(blobs) + 1)
            for blob, flags in blobs.items():
                records = bytearray(len(flags) * 64)
                records[0] = len(flags)
                for slot, flag in enumerate(flags):
                    struct.pack_into("<H", records, slot * 64 + 0x28, flag)
                    struct.pack_into("<H", records, slot * 64 + 0x34, 4)
                item_blobs[blob] = bytes(records)
            environment = [b""] * (randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX + 1)
            environment[randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX] = garc_lib.mini_pack(
                item_blobs, randomize_encounters.FIELD_ITEM_MINI_IDENT
            )
            files[area * randomize_encounters.ENCOUNTER_AREA_STRIDE] = garc_lib.mini_pack(
                environment, randomize_encounters.ENVIRONMENT_MINI_IDENT
            )
        placements = {LOCATION_NAME_TO_ID[p.name]: FOREIGN_ITEM for p in PICKUPS}
        placements[LOCATION_NAME_TO_ID[first.name]] = "TM01 Work Up"
        patched, changed = patch_overworld_item_checks(
            SimpleNamespace(files=files),
            include_overworld=True, include_hidden=True, placements=placements,
        )
        self.assertEqual(changed, len(PICKUPS) + 1)
        for pickup, expected in ((first, game_item_id("TM01 Work Up")),
                                 (second, AP_PLACEHOLDER_GAME_ITEM_ID)):
            environment = garc_lib.mini_unpack(
                patched[pickup.area * randomize_encounters.ENCOUNTER_AREA_STRIDE],
                randomize_encounters.ENVIRONMENT_MINI_IDENT,
            )
            blobs = garc_lib.mini_unpack(
                environment[randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX],
                randomize_encounters.FIELD_ITEM_MINI_IDENT,
            )
            flags = grouped[pickup.area][pickup.blob]
            for slot, flag in enumerate(flags):
                if flag == pickup.flag:
                    self.assertEqual(struct.unpack_from("<H", blobs[pickup.blob], slot * 64 + 0x34)[0],
                                     expected)

    def test_item_names_and_ids_are_unique(self) -> None:
        self.assertEqual(len(ITEM_TABLE), len(set(ITEM_TABLE)))
        self.assertEqual(len(ITEM_NAME_TO_ID), len(set(ITEM_NAME_TO_ID.values())))

    def test_generated_pool_matches_unlocked_locations(self) -> None:
        unlocked = [
            location for location in self.multiworld.get_locations()
            if location.item is None
        ]
        self.assertEqual(len(self.multiworld.itempool), len(unlocked))

    def test_trade_evolutions_become_level_36(self) -> None:
        row = bytearray(evolution_randomizer.SUBFILE_SIZE)
        for slot, method in enumerate(sorted(evolution_randomizer.TRADE_METHODS)):
            base = slot * evolution_randomizer.ENTRY_SIZE
            struct.pack_into("<H", row, base + evolution_randomizer.OFS_METHOD, method)
            struct.pack_into("<H", row, base + evolution_randomizer.OFS_ARGUMENT, 999)
            struct.pack_into("<H", row, base + evolution_randomizer.OFS_SPECIES, 100 + slot)
            row[base + evolution_randomizer.OFS_FORM] = slot

        files, changes = evolution_randomizer.standardize_trade_evolutions([bytes(row)])
        self.assertEqual(len(changes), len(evolution_randomizer.TRADE_METHODS))
        for slot in range(len(evolution_randomizer.TRADE_METHODS)):
            base = slot * evolution_randomizer.ENTRY_SIZE
            self.assertEqual(
                struct.unpack_from("<H", files[0], base + evolution_randomizer.OFS_METHOD)[0],
                evolution_randomizer.METHOD_LEVEL,
            )
            self.assertEqual(
                struct.unpack_from("<H", files[0], base + evolution_randomizer.OFS_ARGUMENT)[0],
                0,
            )
            self.assertEqual(
                files[0][base + evolution_randomizer.OFS_LEVEL],
                evolution_randomizer.STANDARDIZED_TRADE_LEVEL,
            )
            self.assertEqual(
                struct.unpack_from("<H", files[0], base + evolution_randomizer.OFS_SPECIES)[0],
                100 + slot,
            )
            self.assertEqual(files[0][base + evolution_randomizer.OFS_FORM], slot)

    def test_archipelago_placeholder_has_name_and_description(self) -> None:
        entries = [""] * (item_randomizer.AP_PLACEHOLDER_TEXT_INDEX + 1)
        files = [b""] * (item_randomizer.ITEM_CONTEXT_NAME_TEXT_SUBFILE + 1)
        for subfile in (
            item_randomizer.ITEM_DESCRIPTION_TEXT_SUBFILE,
            item_randomizer.ITEM_NAME_TEXT_SUBFILE,
            item_randomizer.ITEM_PLURAL_NAME_TEXT_SUBFILE,
        ):
            files[subfile] = gen7_text.save_texts(entries)

        contextual = list(entries)
        contextual[item_randomizer.AP_PLACEHOLDER_TEXT_INDEX] = (
            "Strange Souvenir[VAR 1101(00FE,0100)]s"
        )
        files[item_randomizer.ITEM_CONTEXT_NAME_TEXT_SUBFILE] = gen7_text.save_texts(
            contextual
        )

        patched, changed = item_randomizer.patch_archipelago_item_text(
            SimpleNamespace(files=files)
        )
        self.assertEqual(changed, 4)
        expected = {
            item_randomizer.ITEM_DESCRIPTION_TEXT_SUBFILE:
                item_randomizer.AP_PLACEHOLDER_DESCRIPTION,
            item_randomizer.ITEM_NAME_TEXT_SUBFILE:
                item_randomizer.AP_PLACEHOLDER_NAME,
            item_randomizer.ITEM_PLURAL_NAME_TEXT_SUBFILE:
                f"{item_randomizer.AP_PLACEHOLDER_NAME}s",
            item_randomizer.ITEM_CONTEXT_NAME_TEXT_SUBFILE:
                f"{item_randomizer.AP_PLACEHOLDER_NAME}[VAR 1101(00FE,0100)]s",
        }
        for subfile, value in expected.items():
            strings = gen7_text.read_texts(patched[subfile])
            self.assertEqual(
                strings[item_randomizer.AP_PLACEHOLDER_TEXT_INDEX],
                value,
            )
