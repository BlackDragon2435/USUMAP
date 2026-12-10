import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from .. import garc_lib, usum_patcher
from ..patch_jobs import PatchConfig, PatchJob
from ..rom import build_manifest
from ..usum_patcher import PatcherError, apply_patch


class TestPatcherOutput(unittest.TestCase):
    def test_existing_outputs_are_not_removed_or_overwritten(self) -> None:
        for zipped in (False, True):
            with self.subTest(zipped=zipped), TemporaryDirectory() as directory:
                root = Path(directory)
                manifest = root / "seed.apusum"
                manifest.write_text(json.dumps(build_manifest(
                    PatchConfig(seed=42, randomize_starters=1), "Player"
                )))
                output = root / "output"
                if zipped:
                    sentinel = root / "output.zip"
                else:
                    output.mkdir()
                    sentinel = output / "keep.txt"
                sentinel.write_text("existing output")
                with patch.object(usum_patcher, "RomImage") as image:
                    with self.assertRaisesRegex(PatcherError, "already exists"):
                        apply_patch(root / "game.3ds", manifest, output,
                                    make_zip=zipped, log=lambda message: None)
                    image.assert_not_called()
                self.assertEqual(sentinel.read_text(), "existing output")

    def test_failed_patch_cleans_only_its_own_staging_directory(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "seed.apusum"
            manifest.write_text(json.dumps(build_manifest(
                PatchConfig(seed=42, randomize_starters=1), "Player"
            )))
            previous_staging = root / ".output.building"
            previous_staging.mkdir()
            sentinel = previous_staging / "keep.txt"
            sentinel.write_text("not owned by this invocation")
            with patch.object(usum_patcher, "RomImage", side_effect=PatcherError("invalid ROM")):
                with self.assertRaisesRegex(PatcherError, "invalid ROM"):
                    apply_patch(root / "game.3ds", manifest, root / "output",
                                log=lambda message: None)
            self.assertEqual(sentinel.read_text(), "not owned by this invocation")
            self.assertFalse((root / "output").exists())
            self.assertFalse(list(root.glob(".usum-patch-*")))

    def test_bad_garc_repack_is_not_published(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / "seed.apusum"
            config = PatchConfig(seed=42, randomize_starters=1)
            manifest.write_text(json.dumps(build_manifest(config, "Player")))
            original = garc_lib.GARC(garc_lib.VER_6, 4, files=[b"original"]).pack()
            job = PatchJob(159, "a/1/5/9", "static", lambda garc, source: ([b"patched"], "patched"))
            with (
                patch.object(usum_patcher, "RomImage") as image,
                patch.object(usum_patcher.patch_jobs, "build_jobs", return_value=[job]),
                patch.object(garc_lib.GARC, "pack", return_value=original),
            ):
                image.return_value.__enter__.return_value = SimpleNamespace(
                    title_id=config.title_id, read_romfs_file=lambda path: original
                )
                with self.assertRaisesRegex(PatcherError, "round-trip"):
                    apply_patch(root / "game.3ds", manifest, root / "output",
                                log=lambda message: None)
            self.assertFalse((root / "output").exists())
            self.assertFalse(list(root.glob(".usum-patch-*")))
