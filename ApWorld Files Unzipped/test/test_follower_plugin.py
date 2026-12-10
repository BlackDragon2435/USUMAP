import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch

from .. import follower_plugin as fp
from .. import randomize_encounters, usum_patcher
from ..patch_jobs import PatchConfig, PatchJob
from ..rom import build_manifest

UM = "00040000001B5100"
US = "00040000001B5000"
PLUGIN = b"3GX$0002" + bytes(0x200)


def _zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _pinned(title_id: str, archive: bytes):
    """Pins `archive` as the official release for `title_id` for the duration of a test."""
    release = fp.OfficialRelease(title_id, "test", "https://example.invalid/dl", hashlib.sha256(archive).hexdigest(),
                                 len(archive))
    return patch.dict(fp.OFFICIAL_RELEASES, {title_id: release})


class TestOfficialDownload(unittest.TestCase):
    def test_pinned_table_covers_both_games(self) -> None:
        self.assertEqual(set(fp.OFFICIAL_RELEASES), {US, UM})
        for release in fp.OFFICIAL_RELEASES.values():
            self.assertRegex(release.sha256, "^[0-9a-f]{64}$")

    def test_verified_download_is_cached_and_reused(self) -> None:
        archive = _zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN})
        calls = []

        def downloader(url, timeout, limit):
            calls.append(url)
            return archive

        with TemporaryDirectory() as directory, _pinned(UM, archive):
            first = fp.fetch_official_plugin(UM, Path(directory), downloader)
            second = fp.fetch_official_plugin(UM, Path(directory), downloader)
        self.assertEqual(first.data, PLUGIN)
        self.assertEqual(second.data, PLUGIN)
        self.assertEqual(len(calls), 1)

    def test_corrupted_cache_is_replaced(self) -> None:
        archive = _zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN})
        with TemporaryDirectory() as directory, _pinned(UM, archive):
            fp.fetch_official_plugin(UM, Path(directory), lambda *args: archive)
            for cached in Path(directory).iterdir():
                cached.write_bytes(b"garbage")
            plugin = fp.fetch_official_plugin(UM, Path(directory), lambda *args: archive)
        self.assertEqual(plugin.data, PLUGIN)


class TestFollowerPluginLoading(unittest.TestCase):
    def test_zip_for_the_right_game_is_accepted(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory, "ultra_moon.zip")
            path.write_bytes(_zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN, "readme.txt": b"hi"}))
            plugin = fp.load_follower_plugin(path, UM)
            self.assertEqual(plugin.data, PLUGIN)

    def test_zip_for_the_other_game_is_rejected(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory, "ultra_sun.zip")
            path.write_bytes(_zip({f"luma/plugins/{US}/{fp.PLUGIN_FILENAME}": PLUGIN}))
            with self.assertRaisesRegex(fp.FollowerPluginError, US):
                fp.load_follower_plugin(path, UM)

    def test_non_plugin_files_are_rejected(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory, "follower.3gx")
            path.write_bytes(b"NCSD" + bytes(0x200))
            with self.assertRaisesRegex(fp.FollowerPluginError, "3GX"):
                fp.load_follower_plugin(path, UM)
            path.write_bytes(b"3GX$")
            with self.assertRaisesRegex(fp.FollowerPluginError, "plausible"):
                fp.load_follower_plugin(path, UM)


class TestFollowerPatcherOutput(unittest.TestCase):
    def _run(self, root: Path, follower: int, plugin: Path | None, default: Path | None = None,
             download=None, follower_download: bool | None = None) -> Path:
        config = PatchConfig(seed=42, follower_pokemon=follower,
                             game_version=randomize_encounters.GAME_VERSION_ULTRA_MOON)
        manifest = root / "seed.apusum"
        manifest.write_text(json.dumps(build_manifest(config, "Player")))
        job = PatchJob(None, "a/0/0/1", "raw", lambda read: ({"a/0/0/1": b"patched"}, "ok"), raw=True)
        calls = []

        def offline(url, timeout, limit):
            calls.append(url)
            if download is None:
                raise OSError("network disabled in tests")
            return download

        with (
            patch.object(usum_patcher, "RomImage") as image,
            patch.object(usum_patcher.patch_jobs, "build_jobs", return_value=[job]),
            patch.object(usum_patcher, "_default_follower_plugin", return_value=default),
            patch.object(usum_patcher, "_default_follower_download", return_value=True),
            patch.object(fp, "_urllib_download", offline),
            patch.object(fp, "default_cache_dir", return_value=root / "cache"),
        ):
            image.return_value.__enter__.return_value = SimpleNamespace(
                title_id=config.title_id, read_romfs_file=lambda path: b""
            )
            out = usum_patcher.apply_patch(root / "game.3ds", manifest, root / "out",
                                           log=lambda message: None, follower_plugin=plugin,
                                           follower_download=follower_download)
        self.download_calls = calls
        return out

    def _plugin_zip(self, root: Path) -> Path:
        path = root / "follower.zip"
        path.write_bytes(_zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN}))
        return path

    def test_enabled_installs_for_luma_and_azahar(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            out = self._run(root, 1, self._plugin_zip(root))
            for destination in fp.plugin_destinations(out, UM):
                self.assertEqual(destination.read_bytes(), PLUGIN)
            self.assertIn("FOLLOWER POKEMON", (out / "README.txt").read_text(encoding="utf-8"))

    def test_host_setting_is_used_when_no_plugin_is_passed(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            out = self._run(root, 1, None, default=self._plugin_zip(root))
            self.assertTrue(fp.plugin_destinations(out, UM)[0].is_file())

    def test_enabled_without_plugin_explains_instead_of_failing(self) -> None:
        with TemporaryDirectory() as directory:
            out = self._run(Path(directory), 1, None)
            notice = (out / "FOLLOWER_PLUGIN_NEEDED.txt").read_text(encoding="utf-8")
            self.assertIn(fp.DOWNLOAD_PAGE, notice)
            self.assertIn("network disabled", notice)
            self.assertFalse(list(out.rglob("*.3gx")))

    def test_enabled_without_plugin_downloads_the_pinned_archive(self) -> None:
        archive = _zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN})
        with TemporaryDirectory() as directory, _pinned(UM, archive):
            out = self._run(Path(directory), 1, None, download=archive)
            for destination in fp.plugin_destinations(out, UM):
                self.assertEqual(destination.read_bytes(), PLUGIN)
            self.assertEqual(self.download_calls, [fp.OFFICIAL_RELEASES[UM].url])

    def test_download_with_a_different_hash_is_not_installed(self) -> None:
        archive = _zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN})
        with TemporaryDirectory() as directory, _pinned(UM, archive):
            tampered = _zip({f"luma/plugins/{UM}/{fp.PLUGIN_FILENAME}": PLUGIN + b"x"})
            out = self._run(Path(directory), 1, None, download=tampered)
            self.assertFalse(list(out.rglob("*.3gx")))
            self.assertIn("SHA-256", (out / "FOLLOWER_PLUGIN_NEEDED.txt").read_text(encoding="utf-8"))
            cache = Path(directory) / "cache"
            self.assertFalse(cache.exists() and any(cache.iterdir()))

    def test_download_opt_out_never_touches_the_network(self) -> None:
        with TemporaryDirectory() as directory:
            out = self._run(Path(directory), 1, None, download=b"unused", follower_download=False)
            self.assertEqual(self.download_calls, [])
            self.assertIn("switched off", (out / "FOLLOWER_PLUGIN_NEEDED.txt").read_text(encoding="utf-8"))

    def test_disabled_never_installs_a_plugin(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            out = self._run(root, 0, self._plugin_zip(root))
            self.assertFalse(list(out.rglob("*.3gx")))
            self.assertFalse((out / "FOLLOWER_PLUGIN_NEEDED.txt").exists())

    def test_wrong_plugin_aborts_without_output(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            bad = root / "follower.zip"
            bad.write_bytes(_zip({f"luma/plugins/{US}/{fp.PLUGIN_FILENAME}": PLUGIN}))
            with self.assertRaisesRegex(usum_patcher.PatcherError, "Follower plugin rejected"):
                self._run(root, 1, bad)
            self.assertFalse((root / "out").exists())
