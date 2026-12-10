import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .. import gen7_text, patch_jobs, randomize_starters, starter_cutscene


def _area_files_with_starter_actors(models=(140, 141, 142), flags=(1496, 1497, 1498)) -> list[bytes]:
    """Synthetic area archive whose Route 1 ED pack holds a decoy plus the three starter actors."""
    records = bytearray()
    for entity_id, flag, model in ((9, 0, 5), *zip((1, 2, 3), flags, models)):
        record = bytearray(starter_cutscene.EM_RECORD_SIZE)
        struct.pack_into("<I", record, starter_cutscene.OFFSET_FLAG, flag)
        struct.pack_into("<I", record, starter_cutscene.OFFSET_ENTITY_ID, entity_id)
        struct.pack_into("<I", record, starter_cutscene.OFFSET_MODEL, model)
        records += record
    em = b"EM" + struct.pack("<HIII", 1, 12, 16 + len(records), 4) + records
    parts = [b"EP\x01\x00", em]
    header_size = 4 + 4 * (len(parts) + 1)
    offsets, position = [], header_size
    for part in parts:
        offsets.append(position)
        position += len(part)
    pack = b"ED" + struct.pack("<H", len(parts)) + struct.pack(f"<{len(parts) + 1}I", *offsets, position)
    files = [b""] * (11 * 12)
    files[10 * 11] = pack + b"".join(parts)
    return files


class TestStarterOptions(unittest.TestCase):
    def test_safety_does_not_randomize_vanilla_starters(self) -> None:
        config = patch_jobs.PatchConfig(
            seed=42, randomize_starters=0, early_game_safety=1, randomize_totems=1
        )
        jobs = patch_jobs.build_jobs(config)
        self.assertFalse(any(job.label.startswith("starter_text_") for job in jobs))
        static_job = next(job for job in jobs if job.label == "static")
        gifts = bytes(range(60))
        garc = SimpleNamespace(files=[gifts])
        with patch.object(
            patch_jobs.totem_randomizer, "randomize_totem_garc",
            return_value=([gifts], [], []),
        ):
            files, _ = static_job.apply(garc, None)
        self.assertEqual(files[0], gifts)

    def test_randomized_safe_starters_match_selection_text(self) -> None:
        config = patch_jobs.PatchConfig(
            seed=42, randomize_starters=1, early_game_safety=1
        )
        jobs = patch_jobs.build_jobs(config)
        static_job = next(job for job in jobs if job.label == "static")
        gifts = bytearray(60)
        randomize_starters.write_starters(gifts, [722, 725, 728])
        files, _ = static_job.apply(SimpleNamespace(files=[bytes(gifts)]), None)
        chosen = [entry["species"] for entry in randomize_starters.read_starters(files[0])]
        self.assertEqual(chosen, randomize_starters.choose_early_game_safe_starters(42))

        text_files = [b""] * (randomize_starters.STARTER_TEXT_SUBFILE_INDEX_USUM + 1)
        text_files[-1] = gen7_text.save_texts([""] * 17)
        text_job = next(job for job in jobs if job.label == "starter_text_en")
        patched, _ = text_job.apply(SimpleNamespace(files=text_files), None)
        strings = gen7_text.read_texts(patched[-1])
        self.assertEqual(
            strings[14:17], [randomize_starters.species_name(species) for species in chosen]
        )

    def test_safety_disabled_uses_unrestricted_starter_selection(self) -> None:
        config = patch_jobs.PatchConfig(
            seed=42, randomize_starters=1, early_game_safety=0
        )
        job = next(job for job in patch_jobs.build_jobs(config) if job.label == "static")
        files, _ = job.apply(SimpleNamespace(files=[bytes(60)]), None)
        chosen = [entry["species"] for entry in randomize_starters.read_starters(files[0])]
        self.assertEqual(chosen, randomize_starters.choose_starters(42))

    def test_custom_starters_override_safety_in_both_tables(self) -> None:
        config = patch_jobs.PatchConfig(
            seed=42, randomize_starters=3, custom_starters=(150, 25, 807),
            early_game_safety=1,
        )
        jobs = patch_jobs.build_jobs(config)
        static = next(job for job in jobs if job.label == "static")
        files, _ = static.apply(SimpleNamespace(files=[bytes(60)]), None)
        chosen = [entry["species"] for entry in randomize_starters.read_starters(files[0])]
        self.assertEqual(chosen, [150, 25, 807])
        text_files = [b""] * (randomize_starters.STARTER_TEXT_SUBFILE_INDEX_USUM + 1)
        text_files[-1] = gen7_text.save_texts([""] * 17)
        text = next(job for job in jobs if job.label == "starter_text_en")
        patched, _ = text.apply(SimpleNamespace(files=text_files), None)
        self.assertEqual(
            gen7_text.read_texts(patched[-1])[14:17],
            [randomize_starters.species_name(species) for species in chosen],
        )

    def test_scene_dialogue_names_rolled_starters_without_vanilla_types(self) -> None:
        def bank(entries: dict[int, str], size: int) -> bytes:
            return gen7_text.save_texts([entries.get(i, f"line {i}") for i in range(size)])

        voice = "[VAR 0114(0005)]"
        files = [b""] * 52
        files[38] = bank({
            11: f"This is the Grass-type Pokémon Rowlet.{voice}", 12: "Hoo!",
            13: f"And the Fire-type Pokémon Litten.{voice}", 14: "Mrawr.",
            15: f"And the Water-type Pokémon Popplio.{voice}", 16: "Bwark?",
        }, 20)
        files[39] = bank({14: "Rowlet", 15: "Litten", 16: "Popplio"}, 17)
        files[51] = bank({
            1: "The Grass-type Rowlet", 4: "Will you choose the Grass-type Pokémon\\n[VAR 0101(0001)]?",
            11: "Rowlet has its gaze fixed on you...", 14: "Koo...", 19: "Bwark bwark!",
        }, 48)
        files, _, _ = randomize_starters.randomize_starter_text_garc(
            SimpleNamespace(files=files), 0, forced_species=[7, 387, 32], language="en",
        )
        scene = gen7_text.read_texts(files[38])
        self.assertEqual(scene[11], f"This is the Pokémon Squirtle.{voice}")
        self.assertEqual(scene[15], f"And the Pokémon {randomize_starters.species_name(32)}.{voice}")
        self.assertEqual(scene[12:17:2], ["Squirtle!", "Turtwig.", f"{randomize_starters.species_name(32)}?"])
        choose = gen7_text.read_texts(files[51])
        self.assertEqual(choose[1], "The Pokémon Squirtle")
        self.assertEqual(choose[4], "Will you choose the Pokémon\\n[VAR 0101(0001)]?")
        self.assertEqual(choose[11], "Squirtle has its gaze fixed on you...")
        self.assertEqual(choose[14], "Squirtle...")
        self.assertEqual(choose[19], f"{randomize_starters.species_name(32)}!")

    def test_three_stage_starters_respect_safety_and_seed(self) -> None:
        for safe in (False, True):
            with self.subTest(safe=safe):
                chosen = randomize_starters.select_starters(42, 2, (), safe)
                self.assertEqual(chosen, randomize_starters.select_starters(42, 2, (), safe))
                self.assertEqual(len(set(chosen)), 3)
                self.assertTrue(set(chosen) <= set(randomize_starters.THREE_STAGE_BASE_SPECIES))
                if safe:
                    self.assertTrue(set(chosen) <= set(randomize_starters.EARLY_GAME_SAFE_SPECIES))

    def test_invalid_custom_starters_fail_before_patching(self) -> None:
        for custom in ((1, 4), (0, 4, 7), (1, 4, 808), (True, 4, 7), ("1", 4, 7)):
            with self.subTest(custom=custom), self.assertRaisesRegex(ValueError, "custom_starters"):
                patch_jobs.build_jobs(patch_jobs.PatchConfig(
                    seed=42, randomize_starters=3, custom_starters=custom
                ))

    def test_unrecognized_text_layout_fails_instead_of_skipping(self) -> None:
        jobs = patch_jobs.build_jobs(patch_jobs.PatchConfig(seed=42, randomize_starters=1))
        for job in jobs:
            if job.label.startswith("starter_text_"):
                with self.subTest(language=job.label), self.assertRaisesRegex(
                    ValueError, "Cannot synchronize"
                ):
                    job.apply(SimpleNamespace(files=[]), None)

    def test_trainers_do_not_randomize_vanilla_wild_species(self) -> None:
        config = patch_jobs.PatchConfig(
            seed=42, randomize_trainers=1, randomize_encounters=0, early_game_safety=1
        )
        job = next(job for job in patch_jobs.build_jobs(config) if job.label == "encdata")
        with patch.object(
            patch_jobs.randomize_encounters, "randomize_encdata_garc",
            return_value=([b""], 0, 0, 0),
        ) as randomize:
            job.apply(SimpleNamespace(files=[b""]), None)
        mapping = randomize.call_args.args[1]
        self.assertEqual(mapping, {species: species for species in range(808)})

    def test_cutscene_actors_follow_starter_slots_with_vanilla_fallback(self) -> None:
        files, note = starter_cutscene.patch_area_files(_area_files_with_starter_actors(), [728, 722, 1])
        self.assertEqual(starter_cutscene.read_actor_models(files), [142, 140, 142])
        self.assertIn("2 swapped", note)
        self.assertIn("1 without a field model", note)

    def test_cutscene_left_vanilla_when_layout_does_not_match(self) -> None:
        original = _area_files_with_starter_actors(flags=(1496, 9999, 1498))
        files, note = starter_cutscene.patch_area_files(original, [728, 725, 722])
        self.assertEqual(files, original)
        self.assertIn("left vanilla", note)

    def test_encdata_job_applies_cutscene_for_custom_alola_starters(self) -> None:
        config = patch_jobs.PatchConfig(seed=1, randomize_starters=3, custom_starters=(725, 728, 722))
        job = next(job for job in patch_jobs.build_jobs(config) if job.label == "encdata")
        with patch.object(
            patch_jobs.randomize_encounters, "randomize_encdata_garc",
            side_effect=lambda garc, *args, **kwargs: (list(garc.files), 0, 0, 0),
        ):
            files, _ = job.apply(SimpleNamespace(files=_area_files_with_starter_actors()), None)
        self.assertEqual(starter_cutscene.read_actor_models(files), [141, 142, 140])
