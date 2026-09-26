import unittest
from unittest.mock import Mock

from .. import pokedex_seen as client
from ..patch_jobs import PatchConfig
from ..rom import build_manifest
from ..locations import (
    DEXSANITY_LOCATION_NAMES,
    LOCATION_NAME_TO_ID,
    SEEN_DEXSANITY_LOCATION_NAMES,
)


class TestSeenDexMemory(unittest.TestCase):
    def test_seen_bit_in_each_gender_shiny_region_without_caught_bit(self) -> None:
        species = (1, 25, 807, 403)
        seen = bytearray(client.ZUKAN_SEEN_REGION_SIZE * client.ZUKAN_SEEN_REGION_COUNT)
        for region, species_id in enumerate(species):
            bit = species_id - 1
            seen[region * client.ZUKAN_SEEN_REGION_SIZE + bit // 8] |= 1 << (bit % 8)

        pm = Mock()
        pm.read_bytes.return_value = bytes(seen)
        seen_bits = client.read_pokedex_seen_bits(pm, 0x100000)
        pm.read_bytes.assert_called_once_with(
            0x100000 + client.ZUKAN_BLOCK_OFFSET + client.ZUKAN_OFS_SEEN,
            4 * client.ZUKAN_SEEN_REGION_SIZE,
        )
        for species_id in species:
            self.assertTrue(client.pokedex_seen_bits_contain_species(seen_bits, species_id))
        self.assertFalse(client.pokedex_seen_bits_contain_species(seen_bits, 2))

    def test_invalid_seen_bitsets_and_species_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            client.pokedex_seen_bits_contain_species(b"", 1)
        for species_id in (0, 808):
            with self.subTest(species_id=species_id):
                with self.assertRaises(ValueError):
                    client.pokedex_seen_bits_contain_species(bytes(560), species_id)

    def test_seen_location_ids_are_reserved_after_caught_ids(self) -> None:
        for species_id in (1, 25, 807):
            name = SEEN_DEXSANITY_LOCATION_NAMES[species_id - 1]
            self.assertGreater(
                LOCATION_NAME_TO_ID[name],
                LOCATION_NAME_TO_ID[DEXSANITY_LOCATION_NAMES[-1]],
            )

    def test_seen_option_serializes_and_enables_encounter_job(self) -> None:
        config = PatchConfig(
            seed=3,
            game_version="ultra_moon",
            randomize_encounters=0,
            seen_dexsanity=1,
        )
        manifest = build_manifest(config, "SeenOnly")
        self.assertEqual(manifest["options"]["seen_dexsanity"], 1)
        self.assertEqual(manifest["options"]["dexsanity"], 0)
        self.assertIn("a/0/8/3", manifest["romfs_files"])
