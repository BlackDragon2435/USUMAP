"""
follower_plugin.py
==================
Installs a Follower Pokemon 3GX plugin into the patcher's output.

Why a third-party plugin instead of our own code
------------------------------------------------
A follower that uses each species' real 3D model and walk/run animations has
to hook the field actor system at run time: spawn a model from the Pokemon
model GARC, feed it the player's movement trail, and tear it down for
battles, rides, cutscenes and map loads. None of those field-actor hooks are
documented, and we will not ship invented addresses. The existing
"Gen VII Field Follower" 3GX plugin (GameBanana mod 694400) already does all
of this for Sun/Moon/Ultra Sun/Ultra Moon, auto-detects the unpatched game
versus v1.2, and hides the follower in menus, rides, cutscenes and map
transitions.

Its licence is CC BY-NC-ND 4.0 with no published source, so this project
does not bundle, mirror or modify it. When a seed enables follower_pokemon
the patcher either uses a `.zip`/`.3gx` the player supplies, or (unless
downloads are switched off) fetches the author's own GameBanana archive on
the player's machine and checks it against the SHA-256 pinned in
`OFFICIAL_RELEASES` before copying the plugin unchanged into the output.
A changed upstream file is rejected rather than installed unchecked.

The project's own plugin source (`follower_plugin_src/` in the repository)
can replace it once its engine hooks are reverse engineered; a `.3gx` built
from it is installed the same way through `--follower-plugin`.

Output layout (title ID ``<TID>``):

    luma/plugins/<TID>/Gen7FieldFollower.3gx             (Luma3DS SD card)
    citra/sdmc/luma/plugins/<TID>/Gen7FieldFollower.3gx  (Azahar/Citra user folder)

Luma3DS and Azahar load only one 3GX plugin per title, which is why the live
client talks to real hardware over the Rosalina GDB stub rather than its own
plugin.
"""

from __future__ import annotations

import hashlib
import io
import os
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

PLUGIN_FILENAME = "Gen7FieldFollower.3gx"
DOWNLOAD_PAGE = "https://gamebanana.com/mods/694400"
PLUGIN_MAGIC = b"3GX$"
LICENSE_NOTE = "Gen VII Field Follower is CC BY-NC-ND 4.0 by its original author; it is not part of USUMAP."


@dataclass(frozen=True)
class OfficialRelease:
    """One archive from the plugin's GameBanana page, pinned by content hash."""

    title_id: str
    game: str
    url: str
    sha256: str
    size: int


# Hashes taken from the archives on DOWNLOAD_PAGE. If the author uploads a
# new build the hash no longer matches and the patcher refuses to install it
# until this table is updated (or the player supplies the file themselves).
OFFICIAL_RELEASES: dict[str, OfficialRelease] = {
    release.title_id: release
    for release in (
        OfficialRelease(
            "00040000001B5000",
            "Ultra Sun",
            "https://gamebanana.com/dl/1773645",
            "6d9b7aa5c6e51535762b60fba4fea8ca107f282cf15108e5de8e422a6ae5028a",
            310_732,
        ),
        OfficialRelease(
            "00040000001B5100",
            "Ultra Moon",
            "https://gamebanana.com/dl/1773643",
            "827aa0239324dad6fd23748b4722152a2a18a7d8875c49b025bb3f741e5b0485",
            310_732,
        ),
    )
}

# (url, timeout seconds, byte limit) -> archive bytes
Downloader = Callable[[str, float, int], bytes]

# 3GX headers are tiny; anything smaller is not a plugin. The upper limit
# only stops an obviously wrong file (e.g. a ROM) from being copied around.
_MIN_PLUGIN_SIZE = 0x100
_MAX_PLUGIN_SIZE = 32 * 1024 * 1024

# Romfs files the plugin documents as conflicting with it. Our patcher never
# writes these; they come from the old CRO-based follower mod.
LEGACY_FOLLOWER_FILES = ("romfs/FieldRo.cro", "romfs/FieldDebug.cro")


class FollowerPluginError(ValueError):
    """The supplied file is not a usable follower plugin for this game."""


@dataclass(frozen=True)
class FollowerPlugin:
    data: bytes
    source_name: str


def _check_plugin_bytes(data: bytes, source_name: str) -> bytes:
    if len(data) < _MIN_PLUGIN_SIZE or len(data) > _MAX_PLUGIN_SIZE:
        raise FollowerPluginError(f"{source_name} is {len(data):,} bytes, which is not a plausible 3GX plugin.")
    if not data.startswith(PLUGIN_MAGIC):
        raise FollowerPluginError(f"{source_name} is not a 3GX plugin (missing the '3GX$' header).")
    return data


def _from_zip(raw: bytes, source_name: str, title_id: str) -> FollowerPlugin:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise FollowerPluginError(f"{source_name} is not a valid .zip archive.") from exc
    with archive:
        plugins = [info for info in archive.infolist() if not info.is_dir() and info.filename.lower().endswith(".3gx")]
        if not plugins:
            raise FollowerPluginError(f"{source_name} does not contain a .3gx plugin.")
        wanted = f"/PLUGINS/{title_id.upper()}/"
        matching = [info for info in plugins if wanted in "/" + info.filename.upper().replace("\\", "/")]
        if not matching:
            # The GameBanana zips are per game; catch the classic "downloaded
            # the Ultra Sun zip for Ultra Moon" mistake instead of installing a
            # plugin into a folder the game never reads.
            folders = sorted({Path(info.filename).parent.name for info in plugins})
            raise FollowerPluginError(
                f"{source_name} contains plugins for {', '.join(folders)} but not for this game "
                f"({title_id}). Download the archive for the right game."
            )
        if len(matching) > 1:
            raise FollowerPluginError(f"{source_name} contains more than one plugin for {title_id}.")
        info = matching[0]
        data = archive.read(info)
    return FollowerPlugin(_check_plugin_bytes(data, info.filename), f"{source_name}:{info.filename}")


def load_follower_plugin(path: Path, title_id: str) -> FollowerPlugin:
    """
    Reads a follower plugin from a `.3gx` file or from the GameBanana
    `.zip` (which contains `luma/plugins/<TID>/Gen7FieldFollower.3gx`).
    A bare `.3gx` cannot be checked against the title ID, so the caller is
    trusted to have picked the right game's file.
    """
    path = Path(path)
    if not path.is_file():
        raise FollowerPluginError(f"Follower plugin not found: {path}")
    raw = path.read_bytes()
    if path.suffix.lower() == ".zip" or raw.startswith(b"PK\x03\x04"):
        return _from_zip(raw, path.name, title_id)
    return FollowerPlugin(_check_plugin_bytes(raw, path.name), path.name)


def _urllib_download(url: str, timeout: float, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "USUMAP-patcher (Archipelago)"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise FollowerPluginError(f"{url} returned more than {limit:,} bytes.")
    return data


def default_cache_dir() -> Path:
    """`USUMAP_CACHE_DIR`, else Archipelago's cache folder, else ~/.cache/usumap."""
    override = os.environ.get("USUMAP_CACHE_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    try:
        import Utils

        return Path(Utils.cache_path("usumap"))
    except Exception:
        return Path.home() / ".cache" / "usumap"


def fetch_official_plugin(
    title_id: str,
    cache_dir: Optional[Path] = None,
    downloader: Optional[Downloader] = None,
    timeout: float = 30.0,
) -> FollowerPlugin:
    """
    Returns the official plugin for `title_id`, downloading the author's
    archive on first use. Both cached and freshly downloaded archives must
    match the pinned SHA-256; a mismatching download is never cached.
    """
    release = OFFICIAL_RELEASES.get(title_id.upper())
    if release is None:
        raise FollowerPluginError(f"No official follower plugin is known for title {title_id}.")
    cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    cached = cache_dir / f"Gen7FieldFollower_{release.title_id}_{release.sha256[:12]}.zip"

    if cached.is_file():
        raw = cached.read_bytes()
        if hashlib.sha256(raw).hexdigest() == release.sha256:
            return _from_zip(raw, f"{release.game} official archive (cached)", release.title_id)
        cached.unlink()

    try:
        raw = (downloader or _urllib_download)(release.url, timeout, release.size * 4)
    except FollowerPluginError:
        raise
    except Exception as exc:
        raise FollowerPluginError(f"Could not download {release.url}: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    if digest != release.sha256:
        raise FollowerPluginError(
            f"The archive at {release.url} has SHA-256 {digest}, not the pinned {release.sha256}. "
            "The upload may have changed; download it yourself and pass it with --follower-plugin."
        )
    plugin = _from_zip(raw, f"{release.game} official archive", release.title_id)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(raw)
    except OSError:
        pass
    return plugin


def plugin_destinations(out_root: Path, title_id: str) -> tuple[Path, Path]:
    """(Luma3DS SD path, Azahar/Citra sdmc path) for the plugin file."""
    relative = Path("luma", "plugins", title_id.upper(), PLUGIN_FILENAME)
    return out_root / relative, out_root / "citra" / "sdmc" / relative


def install_follower_plugin(out_root: Path, title_id: str, plugin: FollowerPlugin) -> list[Path]:
    written = []
    for destination in plugin_destinations(out_root, title_id):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(plugin.data)
        written.append(destination)
    return written


def missing_plugin_notice(title_id: str, reason: str = "") -> str:
    lines = [
        "Follower Pokemon - plugin needed",
        "================================",
        "",
        "This seed has follower_pokemon enabled, but no follower plugin could be",
        "installed, so the game will run without a follower.",
    ]
    if reason:
        lines += ["", f"Reason: {reason}"]
    lines += [
        "",
        f"1. Download the Ultra Sun or Ultra Moon archive from {DOWNLOAD_PAGE}",
        "   (Gen VII Field Follower by its original author; CC BY-NC-ND 4.0).",
        "2. Either re-run the patcher with --follower-plugin <downloaded .zip>",
        "   (or the 'Follower plugin' field in the patcher window), or copy the",
        f"   plugin yourself to luma/plugins/{title_id.upper()}/{PLUGIN_FILENAME}",
        "   on the SD card / in the Azahar 'sdmc' folder.",
        "",
    ]
    return "\n".join(lines)


def install_notes(title_id: str, has_shop_cro: bool) -> list[str]:
    tid = title_id.upper()
    lines = [
        "",
        "-" * 60,
        "FOLLOWER POKEMON (3GX plugin)",
        "-" * 60,
        LICENSE_NOTE,
        "Azahar / Citra:",
        "  Copy the 'sdmc' folder from inside the 'citra' folder into your",
        "  emulator user folder (File -> Open Azahar Folder), merging folders, so",
        f"  you end up with sdmc/luma/plugins/{tid}/{PLUGIN_FILENAME}.",
        "  Then Emulation -> Configure -> System -> tick 'Enable 3GX plugin loader'.",
        "Luma3DS (13.0 or newer):",
        f"  Copy luma/plugins/{tid}/{PLUGIN_FILENAME} to the SD card,",
        "  open the Rosalina menu (L + Down + Select) -> Plugin Loader -> Enabled.",
        "In game, Select (the CTRPluginFramework default hotkey) opens the plugin's own menu.",
        "Only one 3GX plugin can load per game: remove any other plugin in that folder.",
        "Do NOT also install the old CRO follower mod (FieldRo.cro / FieldDebug.cro).",
    ]
    if has_shop_cro:
        lines += [
            "",
            "Note: this seed also replaces romfs/Shop.cro and romfs/.crr/static.crr",
            "(shop randomization). These are not the legacy follower files the plugin",
            "warns about, but the combination has not been tested on hardware yet.",
            "If the plugin reports a CRO conflict, regenerate with randomize_shops off.",
        ]
    return lines
