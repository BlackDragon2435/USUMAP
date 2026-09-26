import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from .. import build_poptracker
from ..tracker_art import REGION_MARKERS


class TestPopTrackerVisuals(TestCase):
    def test_pack_has_visible_map_badges_and_layout_in_zip(self) -> None:
        items_mod, locations_mod = build_poptracker._load_apworld_tables()
        items, codes = build_poptracker.build_items_json(items_mod)
        locations = build_poptracker.build_locations_json(locations_mod, codes)
        self.assertEqual(
            {region["name"] for region in locations} | {
                child["name"] for child in locations[2]["children"]
            }, set(REGION_MARKERS),
        )
        for region in (*locations, *locations[2]["children"]):
            marker = region["map_locations"][0]
            self.assertEqual(marker["map"], "alola")
            self.assertTrue(0 <= marker["x"] < 760 and 0 <= marker["y"] < 480)
        with TemporaryDirectory() as root:
            folder = Path(root) / "pack"
            archive = Path(root) / "pack.zip"
            build_poptracker.write_pack(
                folder, build_poptracker.build_manifest(items_mod.USUMItem.game),
                items, locations,
                build_poptracker.build_autotracking_lua(items_mod, locations_mod, codes),
                codes, items_mod,
            )
            self.assertTrue(build_poptracker.validate_json_files(folder))
            build_poptracker.zip_pack(folder, archive)
            self.assertTrue(build_poptracker.validate_zip(archive))
            with ZipFile(archive) as pack:
                layout = json.loads(pack.read("layouts/standard.json"))
                tabs = layout["tracker_default"]["content"]["content"][1]["tabs"]
                self.assertEqual([tab["title"] for tab in tabs],
                                 ["Alola Map", "TMs", "Z-Crystals", "Other Items"])
                self.assertEqual(tabs[0]["content"]["maps"], ["alola"])
                top_grid = layout["tracker_default"]["content"]["content"][0]["content"]["rows"]
                visible_codes = {code for row in top_grid for code in row}
                visible_codes.update(code for tab in tabs[1:] for row in tab["content"]["rows"]
                                     for code in row)
                self.assertEqual(visible_codes, {item["codes"] for item in items})
                image = pack.read("images/alola.png")
                self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(len([name for name in pack.namelist()
                                      if name.startswith("images/")]), len(items) + 3)
