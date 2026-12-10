import unittest
from types import SimpleNamespace

from .. import gen7_text, item_labels, item_randomizer, patch_jobs
from ..catalog import PICKUPS, RIDE_NAMES, game_item_name
from ..field_item_placements import FOREIGN_ITEM, native_field_location_ids, native_ids_match
from ..item_labels import PlacementLabel

PROGRESSION, USEFUL, FILLER, TRAP = 0b0001, 0b0010, 0b0000, 0b0100
TEXT_ENTRIES = 960
SUFFIX = "[VAR 1101(00FE,0100)]s"


def _game_text_files() -> list[bytes]:
    files = [b""] * (item_randomizer.ITEM_CONTEXT_NAME_TEXT_SUBFILE + 1)
    for member in range(item_randomizer.ITEM_DESCRIPTION_TEXT_SUBFILE, len(files)):
        suffix = SUFFIX if member == item_randomizer.ITEM_CONTEXT_NAME_TEXT_SUBFILE else ""
        files[member] = gen7_text.save_texts([f"Item {i}{suffix}" for i in range(TEXT_ENTRIES)])
    return files


def _multiworld_seed() -> tuple[dict[int, str], dict[int, PlacementLabel]]:
    """Every overworld pickup filled; the first few hold notable local and StarCraft II items."""
    pickups = [p for p in PICKUPS if not p.hidden and not p.is_tm]
    placements = {p.location_id: game_item_name(p.vanilla_item) for p in PICKUPS if not p.hidden}
    labels = {
        p.location_id: PlacementLabel(placements[p.location_id], "", "", FILLER) for p in PICKUPS if not p.hidden
    }
    notable = [
        ("Stimpack", "Player2", "Starcraft 2", USEFUL),
        (RIDE_NAMES[0], "", "", PROGRESSION),
        ("Rare Candy", "", "", USEFUL),
        ("Marine", "Player2", "Starcraft 2", PROGRESSION),
        ("Bomb Trap", "Player3", "A Link to the Past", TRAP),
    ]
    for pickup, (item, player, game, classification) in zip(pickups, notable):
        placements[pickup.location_id] = FOREIGN_ITEM if player else item
        labels[pickup.location_id] = PlacementLabel(item, player, game, classification)
    return placements, labels


class TestItemLabels(unittest.TestCase):
    def test_multiworld_seed_writes_real_item_names_into_game_text(self) -> None:
        placements, labels = _multiworld_seed()
        config = patch_jobs.PatchConfig(seed=7, randomize_overworld_items=1, remote_items=1)
        donors = patch_jobs.label_donors(config, placements, labels)
        texts = item_labels.donor_texts(labels, donors)
        names = {text.name for text in texts.values()}
        self.assertIn("Player2\u2019s Stimpack", names)
        self.assertIn("Player2\u2019s Marine", names)
        self.assertIn(RIDE_NAMES[0], names)
        self.assertIn("Rare Candy", names)
        self.assertNotIn("Player3\u2019s Bomb Trap", names)  # traps stay disguised
        self.assertTrue(set(texts) <= set(item_labels.DONOR_ITEM_IDS))
        # Progression items claim the first donors.
        first_two = {texts[item_labels.DONOR_ITEM_IDS[0]].name, texts[item_labels.DONOR_ITEM_IDS[1]].name}
        self.assertEqual(first_two, {"Player2\u2019s Marine", RIDE_NAMES[0]})

        jobs = patch_jobs.build_jobs(config, placements, labels)
        text_job = next(job for job in jobs if job.label == "game_text_en")
        files, _ = text_job.apply(SimpleNamespace(files=_game_text_files()), None)
        name_table = gen7_text.read_texts(files[item_randomizer.ITEM_NAME_TEXT_SUBFILE])
        context = gen7_text.read_texts(files[item_randomizer.ITEM_CONTEXT_NAME_TEXT_SUBFILE])
        descriptions = gen7_text.read_texts(files[item_randomizer.ITEM_DESCRIPTION_TEXT_SUBFILE])
        for item_id, text in texts.items():
            self.assertEqual(name_table[item_id], text.name)
            self.assertEqual(context[item_id], text.name + SUFFIX)
        stimpack = next(i for i, t in texts.items() if t.name.endswith("Stimpack"))
        self.assertIn("Starcraft 2", descriptions[stimpack])
        self.assertEqual(name_table[item_randomizer.AP_PLACEHOLDER_TEXT_INDEX], item_randomizer.AP_PLACEHOLDER_NAME)

        item_job = next(job for job in jobs if job.label == "item")
        item_files, _ = item_job.apply(SimpleNamespace(files=[bytes(0x24)] * TEXT_ENTRIES), None)
        for item_id in (*texts, item_randomizer.AP_PLACEHOLDER_GAME_ITEM_ID):
            self.assertTrue(item_randomizer.is_already_placeholder(item_files[item_id]))

    def test_names_are_sanitized_and_fit_the_text_box(self) -> None:
        cases = [
            PlacementLabel("Progressive Hookshot of Extreme Length", "AVeryLongPlayerName", "Zelda", 1),
            PlacementLabel("[Item]\\Name\u3042", "\u30d7\u30ec\u30a4\u30e4\u30fc", "Game", 1),
            PlacementLabel("Caf\u00e9 \u2603 Token", "", "", 1),
        ]
        for label in cases:
            text = item_labels.item_text(label)
            self.assertLessEqual(len(text.name), item_labels.MAX_NAME_LENGTH, text.name)
            self.assertNotIn("[", text.name)
            self.assertNotIn("\\", text.name)
            gen7_text.read_texts(gen7_text.save_texts([text.name, text.description]))
        self.assertEqual(item_labels.item_text(cases[1]).name, "Player\u2019s (Item)/Name")
        self.assertEqual(item_labels.item_text(cases[2]).name, "Caf\u00e9 Token")

    def test_identical_labels_share_a_donor_and_overflow_uses_the_generic_item(self) -> None:
        count = len(item_labels.DONOR_ITEM_IDS)
        labels = {loc: PlacementLabel(f"Thing {loc}", "P2", "G", FILLER) for loc in range(count + 5)}
        labels[count + 10] = labels[0]
        donors = item_labels.assign_donors(labels, labels)
        self.assertEqual(len(set(donors.values())), count)
        self.assertEqual(donors[count + 10], donors[0])
        self.assertEqual(len(donors), count + 1)

    def test_remote_items_keep_tm_balls_native_and_accept_legacy_manifests(self) -> None:
        placements = {p.location_id: game_item_name(p.vanilla_item) for p in PICKUPS}
        native = native_field_location_ids(placements, overworld=True, hidden=True, remote_items=True)
        self.assertEqual(set(native), {p.location_id for p in PICKUPS if p.is_tm})
        self.assertTrue(native_ids_match([], placements, overworld=True, hidden=True, remote_items=True))
        self.assertFalse(native_ids_match([], placements, overworld=True, hidden=True, remote_items=False))

    def test_manifest_labels_round_trip(self) -> None:
        label = PlacementLabel("Stimpack", "Player2", "Starcraft 2", USEFUL)
        self.assertEqual(item_labels.parse_labels({"5": label.to_json()}), {5: label})
        self.assertEqual(item_labels.parse_labels(None), {})
        with self.assertRaises(ValueError):
            item_labels.parse_labels({"5": ["", "", "", 0]})


if __name__ == "__main__":
    unittest.main()
