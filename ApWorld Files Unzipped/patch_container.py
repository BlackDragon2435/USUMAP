"""
patch_container.py
==================
The on-disk `.apusum` file: a standard Archipelago player container.

Layout (a normal zip file):

    archipelago.json   - Archipelago's own header: game, player slot number,
                         player name, server address, patch_file_ending.
    usum_patch.json    - the USUM manifest built by rom.build_manifest().

Why a container instead of plain JSON:

  * archipelago.gg (and any self-hosted WebHost) only accepts an uploaded
    multiworld zip if every non-world-specific file follows the
    `AP_<seed>_P<slot>_<name>.<ext>` naming scheme, and it only shows a
    per-player "Download Patch File" link on the room page when the file is
    a zip whose `archipelago.json` names the right game and player.
  * When a player downloads their patch from the room page, the website
    rewrites `archipelago.json["server"]` to the room's address, so the
    patcher can tell the player exactly where to connect.

Reading is deliberately implemented with plain `zipfile`/`json` (no
Archipelago imports) so `usum_patcher.py` keeps working as a standalone
script. Writing uses Archipelago's `APPlayerContainer`, which only exists
inside Archipelago, so it is imported lazily.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GAME_NAME = "Pokemon Ultra Sun and Ultra Moon"
PATCH_FILE_ENDING = ".apusum"
AP_HEADER_NAME = "archipelago.json"
MANIFEST_NAME = "usum_patch.json"


@dataclass(frozen=True)
class LoadedPatch:
    """Everything the patcher needs out of a `.apusum` file."""

    manifest: dict[str, Any]
    server: str = ""
    player_name: str = ""
    player: int | None = None
    is_container: bool = False


class PatchFileError(ValueError):
    """The file is not a readable `.apusum` patch."""


def write_patch_container(
    path: Path,
    manifest: dict[str, Any],
    player: int,
    player_name: str,
) -> Path:
    """Writes `manifest` as an Archipelago player container at `path`."""
    from worlds.Files import APPlayerContainer  # only available inside Archipelago

    class USUMPatchContainer(APPlayerContainer):
        game = GAME_NAME
        patch_file_ending = PATCH_FILE_ENDING

        def write_contents(self, opened_zipfile: zipfile.ZipFile) -> None:
            super().write_contents(opened_zipfile)
            opened_zipfile.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))

    container = USUMPatchContainer(str(path), player, player_name, server="")
    container.write()
    return path


def read_patch_file(path: Path) -> LoadedPatch:
    """Reads either a container `.apusum` or a legacy plain-JSON one."""
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                if MANIFEST_NAME not in names:
                    raise PatchFileError(f"{path.name} does not contain a USUM patch ({MANIFEST_NAME}).")
                header: dict[str, Any] = {}
                if AP_HEADER_NAME in names:
                    header = json.loads(zf.read(AP_HEADER_NAME).decode("utf-8"))
                manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
        except (zipfile.BadZipFile, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise PatchFileError(f"{path.name} is damaged ({exc}). Download or generate it again.") from exc
        if header and header.get("game") not in (None, GAME_NAME):
            raise PatchFileError(
                f"{path.name} is a patch for {header.get('game')!r}, not Pokemon Ultra Sun/Ultra Moon."
            )
        player = header.get("player")
        return LoadedPatch(
            manifest=manifest,
            server=str(header.get("server") or ""),
            player_name=str(header.get("player_name") or ""),
            player=player if isinstance(player, int) else None,
            is_container=True,
        )

    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PatchFileError(f"{path.name} is not a valid .apusum file ({exc}).") from exc
    return LoadedPatch(manifest=manifest)
