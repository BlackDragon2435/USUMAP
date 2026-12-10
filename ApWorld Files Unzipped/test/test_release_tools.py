"""Patch-file reading, emulator auto-install and the CPU-clock (smoothness) setting."""

import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from ..emulator_install import install_to_emulator, per_game_config_path, set_cpu_clock
from ..patch_container import AP_HEADER_NAME, MANIFEST_NAME, PatchFileError, read_patch_file
from ..pokemon_species import species_id
from ..version import pack_versions_compatible

TID = "00040000001B5100"


class TestPackVersionCompatibility(unittest.TestCase):
    def test_bugfix_releases_share_seeds(self) -> None:
        self.assertTrue(pack_versions_compatible("1.6.0", "1.6.1"))
        self.assertFalse(pack_versions_compatible("1.5.2", "1.6.1"))
        self.assertFalse(pack_versions_compatible(None, "1.6.1"))


class TestPatchFileReading(unittest.TestCase):
    def test_reads_container_and_legacy_json(self) -> None:
        manifest = {"game": "Pokemon Ultra Sun and Ultra Moon", "player_name": "Ash", "options": {}}
        with TemporaryDirectory() as tmp:
            container = Path(tmp) / "AP_1_P2_Ash.apusum"
            with zipfile.ZipFile(container, "w") as zf:
                zf.writestr(AP_HEADER_NAME, json.dumps({
                    "game": manifest["game"], "player": 2, "player_name": "Ash", "server": "archipelago.gg:1234",
                }))
                zf.writestr(MANIFEST_NAME, json.dumps(manifest))
            loaded = read_patch_file(container)
            self.assertTrue(loaded.is_container)
            self.assertEqual((loaded.player, loaded.server), (2, "archipelago.gg:1234"))
            self.assertEqual(loaded.manifest["player_name"], "Ash")

            legacy = Path(tmp) / "old.apusum"
            legacy.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertFalse(read_patch_file(legacy).is_container)

            wrong = Path(tmp) / "wrong.apusum"
            with zipfile.ZipFile(wrong, "w") as zf:
                zf.writestr(AP_HEADER_NAME, json.dumps({"game": "Pokemon Emerald", "player": 1}))
                zf.writestr(MANIFEST_NAME, "{}")
            with self.assertRaises(PatchFileError):
                read_patch_file(wrong)


class TestEmulatorInstall(unittest.TestCase):
    def test_backs_up_old_mod_and_disables_stale_plugin(self) -> None:
        with TemporaryDirectory() as tmp:
            out, user = Path(tmp) / "out", Path(tmp) / "Azahar"
            (out / "citra" / "load" / "mods" / TID / "romfs").mkdir(parents=True)
            (out / "citra" / "load" / "mods" / TID / "romfs" / "new.bin").write_bytes(b"new")
            old_mod = user / "load" / "mods" / TID
            old_mod.mkdir(parents=True)
            (old_mod / "stale.bin").write_bytes(b"old")
            plugins = user / "sdmc" / "luma" / "plugins" / TID
            plugins.mkdir(parents=True)
            (plugins / "follower.3gx").write_bytes(b"plugin")

            result = install_to_emulator(out, user, TID.lower())

            self.assertTrue((old_mod / "romfs" / "new.bin").is_file())
            self.assertFalse((old_mod / "stale.bin").exists())
            self.assertTrue((result.backup_dir / "stale.bin").is_file())
            self.assertEqual(result.backup_dir.parent.name, "mods_backup")
            self.assertFalse((plugins / "follower.3gx").exists())
            self.assertTrue((plugins / "follower.3gx.disabled").is_file())


class TestCpuClock(unittest.TestCase):
    def test_sets_and_resets_only_the_clock_keys(self) -> None:
        with TemporaryDirectory() as tmp:
            user = Path(tmp)
            ini = per_game_config_path(user, TID)
            ini.parent.mkdir(parents=True)
            ini.write_text("[Core]\ncpu_jit=true\n[Renderer]\nresolution_factor=2\n", encoding="utf-8")

            set_cpu_clock(user, TID, 999)
            text = ini.read_text(encoding="utf-8")
            self.assertIn("cpu_clock_percentage\\use_global=false", text)
            self.assertIn("cpu_clock_percentage=400", text)
            self.assertIn("cpu_jit=true", text)
            self.assertIn("resolution_factor=2", text)
            self.assertLess(text.index("cpu_clock_percentage=400"), text.index("[Renderer]"))

            set_cpu_clock(user, TID, None)
            text = ini.read_text(encoding="utf-8")
            self.assertIn("cpu_clock_percentage\\use_global=true", text)
            self.assertNotIn("cpu_clock_percentage=", text)
            self.assertIn("resolution_factor=2", text)

    def test_creates_core_section_in_new_file(self) -> None:
        with TemporaryDirectory() as tmp:
            path = set_cpu_clock(Path(tmp), TID, 150)
            self.assertEqual(
                path.read_text(encoding="utf-8").splitlines(),
                ["[Core]", "cpu_clock_percentage\\use_global=false", "cpu_clock_percentage=150"],
            )


class TestSpeciesNames(unittest.TestCase):
    def test_names_numbers_and_punctuation(self) -> None:
        self.assertEqual(species_id("Squirtle"), 7)
        self.assertEqual(species_id("  mr. MIME "), 122)
        self.assertEqual(species_id("Nidoran♀"), 29)
        self.assertEqual(species_id("nidoran-m"), 32)
        self.assertEqual(species_id("25"), 25)
        for bad in ("Agumon", 0, 808):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                species_id(bad)


class TestOptionPresets(unittest.TestCase):
    def test_every_preset_value_is_valid(self) -> None:
        from .. import USUMWorld

        fields = USUMWorld.options_dataclass.type_hints
        for preset_name, preset in USUMWorld.web.options_presets.items():
            for name, value in preset.items():
                with self.subTest(preset=preset_name, option=name):
                    self.assertIn(name, fields)
                    fields[name].from_any(value)