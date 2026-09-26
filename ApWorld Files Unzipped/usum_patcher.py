"""
usum_patcher.py
===============
The player-facing client patcher.

Takes the `.apusum` file Archipelago generated for a slot plus the player's
own clean Ultra Sun / Ultra Moon game image, and produces a ready-to-copy
LayeredFS mod folder. No manual RomFS/ExeFS dumping, no 3dstool/ctrtool
step, and no rebuilding of the multi-gigabyte `.3ds`/`.cia`.

The normal route for a player is the **USUM Patcher** button in the
Archipelago Launcher, which opens the Tk window defined at the bottom of
this file. The same entry point also works standalone:

    pip install -r requirements.txt
    python usum_patcher.py                                   # GUI
    python usum_patcher.py --cli                             # terminal prompts
    python usum_patcher.py --rom "Ultra Moon.3ds" --patch AP_12345_P1.apusum

Supplying both `--rom` and `--patch` runs headless, so existing scripts and
CI keep working; anything less opens the window (falling back to terminal
prompts if there is no display).

Apart from the Launcher registration in `__init__.py`, this script is
deliberately standalone: it needs only Python, `pyctr` and tkinter, NOT an
Archipelago installation. Run it as a plain file (as above) rather than
with `python -m USUM.usum_patcher`, since the latter would execute the
apworld's `__init__.py` and require the Archipelago core to be importable.

---------------------------------------------------------------------------
Why this is fast
---------------------------------------------------------------------------
A USUM cartridge image is ~1.8 GB, but this seed only ever touches a
handful of GARC files totalling a few megabytes. `pyctr` parses the
container structure and exposes the RomFS as a filesystem, so we seek
directly to just the GARCs this seed needs, read those, patch them in
memory, and write them out as loose LayeredFS files. The original image is
opened read-only and never modified or re-encrypted.

---------------------------------------------------------------------------
Supported inputs
---------------------------------------------------------------------------
    .3ds / .cci          -> pyctr.type.cci.CCIReader
    .cia                 -> pyctr.type.cia.CIAReader
    .cxi / .app / .ncch  -> pyctr.type.ncch.NCCHReader

Note on `.3ds`: a `.3ds` file is a **CCI/NCSD** container, not a bare NCCH.
It holds several partitions (game, manual, update data), and the game
itself is partition 0. Handing a `.3ds` straight to `NCCHReader` fails on
the magic check, so CCIReader is used and `reader.contents[0]` gives the
NCCHReader for the game partition. `.cia` behaves the same way
(`contents[0]` is the main content). Only a raw `.cxi`/`.app` is a bare
NCCH that NCCHReader can open directly.

---------------------------------------------------------------------------
Output layout
---------------------------------------------------------------------------
Both major consumers are written in one pass, since they only differ by
folder prefix and cost nothing extra to emit:

    <out>/citra/load/mods/<title_id>/romfs/a/...      Citra / Azahar
    <out>/citra/load/mods/<title_id>/exefs/code.bin   (shiny odds only)

    <out>/luma/titles/<title_id>/romfs/a/...          Luma3DS on hardware
    <out>/luma/titles/<title_id>/code.bin             (shiny odds only)

Luma reads an ExeFS replacement from `code.bin` directly inside the title
folder (with "Enable game patching" switched on in the Luma config menu),
whereas Citra/Azahar expect it under an `exefs/` subfolder - hence the two
slightly different shapes.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import sys
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# ---------------------------------------------------------------------------
# Standalone bootstrap
# ---------------------------------------------------------------------------
# Players run this file directly and will NOT have Archipelago installed, so
# it must never pull in the apworld's __init__.py (which imports BaseClasses,
# Options, settings, ... from the Archipelago core).
#
# Registering a bare namespace module under the name "USUM" - with __path__
# pointed at this directory but no __init__ executed - lets the relative
# sibling imports below resolve to the randomizer modules alone. Without this,
# `from . import garc_lib` would import the real package and immediately die
# on `from BaseClasses import Item`.
if __package__ in (None, ""):
    import types

    _here = Path(__file__).resolve().parent
    sys.path.insert(0, str(_here.parent))
    if "USUM" not in sys.modules:
        _shim = types.ModuleType("USUM")
        _shim.__path__ = [str(_here)]
        sys.modules["USUM"] = _shim
    __package__ = "USUM"

from . import bgm_randomizer, garc_lib, patch_jobs, shiny_patcher  # noqa: E402
from .patch_jobs import PatchConfig  # noqa: E402
from .field_item_placements import native_field_location_ids, parse_placements  # noqa: E402
from .version import APUSUM_FORMAT_VERSION, PACK_VERSION  # noqa: E402

APUSUM_FORMAT = "apusum"

CCI_EXTENSIONS = {".3ds", ".cci"}
CIA_EXTENSIONS = {".cia"}
NCCH_EXTENSIONS = {".cxi", ".app", ".ncch"}
SUPPORTED_EXTENSIONS = CCI_EXTENSIONS | CIA_EXTENSIONS | NCCH_EXTENSIONS

# The ExeFS entry pyctr creates after decompressing the ARM executable.
EXEFS_DECOMPRESSED_CODE = ".code-decompressed"
EXEFS_CODE = ".code"


class PatcherError(Exception):
    """A user-facing error - printed without a traceback."""


def _is_frozen_archipelago() -> bool:
    """
    True when running inside a frozen (cx_Freeze) Archipelago build.

    These ship their own private Python and have no pip, so a plain
    `pip install pyctr` goes into whatever Python happens to own the PATH
    and is invisible here - the single most common support issue.
    """
    return bool(getattr(sys, "frozen", False))


def _frozen_lib_dir() -> Path | None:
    """The frozen build's bundled library directory, if it can be found."""
    candidates = [Path(sys.executable).parent / "lib", Path(sys.executable).parent]
    for candidate in candidates:
        if (candidate / "worlds").is_dir():
            return candidate
    return None


def _missing_pyctr_message() -> str:
    """Builds install instructions that fit the Python actually running."""
    if _is_frozen_archipelago():
        target = _frozen_lib_dir() or (Path(sys.executable).parent / "lib")
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        return (
            "The 'pyctr' library is required to read .3ds/.cia files, but this copy of\n"
            "Archipelago does not have it.\n\n"
            "IMPORTANT: you are running a frozen Archipelago build, which bundles its own\n"
            f"private Python {version} and has no pip of its own. Running 'pip install pyctr'\n"
            "in a normal terminal installs into a DIFFERENT Python and will NOT fix this,\n"
            "even though pip reports success.\n\n"
            "Install it into Archipelago itself by running this in PowerShell (one line):\n\n"
            f'    pip install --target "{target}" --only-binary=:all: '
            f"--python-version {version} --implementation cp --abi cp{sys.version_info.major}"
            f"{sys.version_info.minor} --platform win_amd64 pyctr\n\n"
            "Then restart the Archipelago Launcher.\n\n"
            "(If that folder is read-only, re-run the command from an Administrator\n"
            "PowerShell window.)"
        )

    return (
        "The 'pyctr' library is required to read .3ds/.cia files but is not installed\n"
        f"for this Python ({sys.executable}).\n\n"
        "Install it with:\n\n"
        f'    "{sys.executable}" -m pip install -r requirements.txt\n\n'
        "or directly:\n\n"
        f'    "{sys.executable}" -m pip install pyctr\n\n'
        "Note: if you have several Python installations, plain 'pip install pyctr' may\n"
        "install into a different one. Using the full path above avoids that."
    )


def _require_pyctr():
    """
    Imports pyctr, turning the ImportError into an actionable message.

    Kept lazy so that `--help` and manifest validation still work on a
    machine that hasn't installed the dependency yet.
    """
    try:
        from pyctr.type.cci import CCIReader
        from pyctr.type.cia import CIAReader
        from pyctr.type.ncch import NCCHReader
    except ImportError as exc:
        raise PatcherError(_missing_pyctr_message()) from exc
    return CCIReader, CIAReader, NCCHReader


# ---------------------------------------------------------------------------
# Patch manifest
# ---------------------------------------------------------------------------

def load_patch(path: Path) -> dict:
    """Reads and validates a `.apusum` manifest."""
    if not path.is_file():
        raise PatcherError(f"Patch file not found: {path}")

    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PatcherError(f"{path.name} is not a valid .apusum file (bad JSON: {exc}).") from exc

    if not isinstance(manifest, dict) or manifest.get("format") != APUSUM_FORMAT:
        raise PatcherError(f"{path.name} does not look like an Archipelago USUM patch file.")

    version = manifest.get("format_version")
    if version != APUSUM_FORMAT_VERSION:
        raise PatcherError(
            f"{path.name} needs a different USUM patcher "
            f"(patch format v{version}, installed patcher supports v{APUSUM_FORMAT_VERSION}).\n\n"
            "Update your Archipelago installation and the USUM APWorld, then use the "
            "'USUM Patcher' button from that updated Launcher."
        )

    pack_version = manifest.get("pack_version")
    if pack_version != PACK_VERSION:
        raise PatcherError(
            f"{path.name} was generated by USUM APWorld {pack_version or 'an older unversioned release'}, "
            f"but this patcher is USUM APWorld {PACK_VERSION}.\n\n"
            "Update your Archipelago installation and the USUM APWorld so the generator "
            "and patcher match. Do not continue with mismatched versions."
        )

    return manifest


def config_from_manifest(manifest: dict) -> PatchConfig:
    data = dict(manifest.get("options") or {})
    data["seed"] = manifest.get("seed")
    data["game_version"] = manifest.get("game_version", "ultra_sun")
    config = PatchConfig.from_dict(data)

    manifest_title_id = str(manifest.get("title_id") or "").strip().upper()
    if manifest_title_id and manifest_title_id != config.title_id:
        raise PatcherError(
            "This .apusum file is internally inconsistent: its game version expects "
            f"Title ID {config.title_id}, but the manifest contains {manifest_title_id}.\n\n"
            "Generate the patch again with the current USUM APWorld."
        )
    if (
        isinstance(config.sos_call_rate, bool)
        or not isinstance(config.sos_call_rate, int)
        or config.sos_call_rate not in range(len(patch_jobs.SOS_CALL_RATE_MODES))
    ):
        raise PatcherError(
            f"Invalid sos_call_rate value {config.sos_call_rate!r} in the .apusum file."
        )
    if (
        isinstance(config.shiny_odds, bool)
        or not isinstance(config.shiny_odds, int)
        or not 1 <= config.shiny_odds <= 4096
    ):
        raise PatcherError(
            f"Invalid shiny_odds value {config.shiny_odds!r}; expected a value from 1 to 4096."
        )
    return config


# ---------------------------------------------------------------------------
# ROM access
# ---------------------------------------------------------------------------

# pyctr always builds a CryptoEngine when opening a container, and that
# constructor loads the 3DS bootrom (boot9.bin) to derive key material. It
# does this even for an image that needs no decryption at all, so a perfectly
# good *decrypted* dump fails with BootromNotFoundError before pyctr ever
# looks at the NCCH "NoCrypto" flag.
#
# boot9 is copyrighted Nintendo code and cannot be redistributed, and most
# players dumping with GodMode9 decrypt on the way out anyway, so the patcher
# retries with an engine whose keys are all zero. Those keys are never
# actually applied: a NoCrypto NCCH is read straight through. The guard in
# `_ensure_readable()` makes certain we never use this path on an image that
# genuinely is encrypted, which would silently yield garbage.
_CRYPTO_PATCH_LOCK = threading.Lock()


class _ZeroKeys(dict):
    """Key table that hands out a null key for any unknown keyslot."""

    def __missing__(self, keyslot):
        return 0


@contextmanager
def _keyless_crypto():
    """Temporarily makes pyctr's CryptoEngine construct without boot9."""
    from pyctr.crypto import engine

    with _CRYPTO_PATCH_LOCK:
        original = engine.CryptoEngine.__init__

        def patched(self, boot9=None, dev=False, setup_b9_keys=True):
            original(self, boot9=boot9, dev=dev, setup_b9_keys=False)
            self.key_x = _ZeroKeys(self.key_x)
            self.key_y = _ZeroKeys(self.key_y)
            self.key_normal = _ZeroKeys(self.key_normal)

        engine.CryptoEngine.__init__ = patched
        try:
            yield
        finally:
            engine.CryptoEngine.__init__ = original


def _boot9_search_paths() -> list[str]:
    """The paths pyctr looks in for a bootrom dump."""
    try:
        from pyctr.crypto.engine import b9_paths
    except Exception:
        return []
    return [str(candidate) for candidate in b9_paths]


def _boot9_available() -> bool:
    """True if pyctr can find a bootrom dump in any of its search paths."""
    return any(Path(candidate).is_file() for candidate in _boot9_search_paths())


class RomImage:
    """
    A uniform read-only view over a .3ds/.cci, .cia, .cxi or .ncch image.

    Exposes exactly what the patcher needs: `read_romfs_file()` for GARCs,
    `read_decompressed_code()` for the shiny ExeFS patch, and `title_id`
    for the LayeredFS folder name.
    """

    def __init__(self, path: Path):
        CCIReader, CIAReader, NCCHReader = _require_pyctr()
        self.path = path
        self._readers: list[object] = []
        self.keyless = False

        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise PatcherError(
                f"Unsupported file type '{suffix or path.name}'. Supported: "
                + ", ".join(sorted(SUPPORTED_EXTENSIONS))
            )

        try:
            self._open(suffix, path, CCIReader, CIAReader, NCCHReader)
        except PatcherError:
            self.close()
            raise
        except Exception as exc:
            self.close()
            raise PatcherError(self._open_failure_message(path, exc)) from exc

        self._ensure_readable()

        if self.ncch.romfs is None:
            self.close()
            raise PatcherError(
                f"{path.name} has no RomFS - this is probably an update/DLC or manual partition "
                "rather than the base game. Supply the full base-game .3ds/.cia."
            )

    def _open(self, suffix: str, path: Path, CCIReader, CIAReader, NCCHReader) -> None:
        """
        Opens the container, falling back to a keyless engine when the
        machine has no bootrom dump.
        """
        from pyctr.crypto import BootromNotFoundError

        try:
            self._open_readers(suffix, path, CCIReader, CIAReader, NCCHReader)
            return
        except BootromNotFoundError:
            pass

        self.close()
        self.keyless = True
        with _keyless_crypto():
            self._open_readers(suffix, path, CCIReader, CIAReader, NCCHReader)

    def _open_readers(self, suffix: str, path: Path, CCIReader, CIAReader, NCCHReader) -> None:
        self._readers = []
        if suffix in CIA_EXTENSIONS:
            outer = CIAReader(str(path))
            self._readers.append(outer)
            self.ncch = self._first_content(outer, path)
        elif suffix in CCI_EXTENSIONS:
            outer = CCIReader(str(path))
            self._readers.append(outer)
            self.ncch = self._first_content(outer, path)
        else:
            self.ncch = NCCHReader(str(path))
            self._readers.append(self.ncch)

    def _ensure_readable(self) -> None:
        """
        Refuses to continue if we opened an encrypted image without keys.

        Every byte read would decrypt to noise, which would surface much
        later as a baffling "not a GARC" error, so fail loudly here instead.
        """
        if not self.keyless:
            return
        if getattr(self.ncch.flags, "no_crypto", False):
            return

        self.close()
        raise PatcherError(
            f"{self.path.name} is still encrypted, and this machine has no 3DS bootrom\n"
            "(boot9.bin) available to decrypt it.\n\n"
            "Fix this in either of two ways:\n\n"
            "  1. Decrypt the dump (recommended). In GodMode9 on your console, highlight\n"
            "     the file and choose 'Decrypt file (...)'. Most .3ds dumps shared as\n"
            "     'decrypted' already work without any of this.\n\n"
            "  2. Provide your console's bootrom. Dump boot9.bin with GodMode9 and put it\n"
            "     at one of these paths, or point the BOOT9_PATH environment variable at it:\n"
            + "".join(f"       {candidate}\n" for candidate in _boot9_search_paths())
        )

    @staticmethod
    def _open_failure_message(path: Path, exc: Exception) -> str:
        detail = str(exc) or exc.__class__.__name__
        return (
            f"Could not open {path.name}: {detail}\n\n"
            "Common causes:\n"
            "  - The file is a trimmed or corrupted dump.\n"
            "  - The file is actually a different format than its extension suggests.\n"
            "  - The dump is encrypted and no boot9.bin is available (see the README)."
        )

    @staticmethod
    def _first_content(outer, path: Path):
        """Pulls partition/content 0 (the executable game) out of a CCI or CIA."""
        try:
            return outer.contents[0]
        except (KeyError, IndexError) as exc:
            raise PatcherError(
                f"{path.name} does not contain a game partition (content 0). "
                "It may be a DLC or update-only file rather than the base game."
            ) from exc

    # -- data -------------------------------------------------------------

    @property
    def title_id(self) -> str:
        # pyctr exposes program_id as a lowercase hex *string* (e.g.
        # '00040000001b5100'), but older/other versions have used an int,
        # so both are handled. LayeredFS folder names are uppercase.
        program_id = self.ncch.program_id
        if isinstance(program_id, int):
            return f"{program_id:016X}"
        return str(program_id).strip().upper().zfill(16)

    @property
    def product_code(self) -> str:
        return getattr(self.ncch, "product_code", "unknown")

    def read_romfs_file(self, romfs_path: str) -> bytes:
        """Reads one whole file out of the image's RomFS by path ('a/0/8/3')."""
        try:
            with self.ncch.romfs.open(romfs_path) as handle:
                return handle.read()
        except Exception as exc:
            raise PatcherError(
                f"Could not read '{romfs_path}' from {self.path.name}: {exc}\n"
                "This seed needs that file, so the image is either not Ultra Sun/Ultra Moon "
                "or is an incomplete dump."
            ) from exc

    def list_romfs_directory(self, romfs_path: str) -> list[str]:
        """List the direct children of one RomFS directory."""
        try:
            info = self.ncch.romfs.get_info_from_path(romfs_path)
        except Exception as exc:
            raise PatcherError(
                f"Could not list RomFS directory '{romfs_path}' in {self.path.name}: {exc}"
            ) from exc
        if getattr(info, "type", None) != "dir":
            raise PatcherError(f"RomFS path '{romfs_path}' is not a directory.")
        return list(info.contents)

    def read_decompressed_code(self) -> bytes:
        """
        Returns the game's ARM executable, decompressed.

        Retail `.code` is compressed, and the shiny patch's instruction
        pattern only exists in the decompressed form, so pyctr's
        `decompress_code()` is used to produce `.code-decompressed` first.
        """
        exefs = self.ncch.exefs
        if exefs is None:
            raise PatcherError(
                f"{self.path.name} has no ExeFS, so shiny odds cannot be patched. "
                "Set shiny_odds back to 4096 (vanilla), or supply the full base-game image."
            )

        names = {entry.name for entry in exefs.entries.values()}
        if EXEFS_DECOMPRESSED_CODE not in names:
            try:
                exefs.decompress_code()
            except Exception as exc:
                raise PatcherError(f"Failed to decompress the game's executable: {exc}") from exc

        for name in (EXEFS_DECOMPRESSED_CODE, EXEFS_CODE):
            try:
                with exefs.open(name) as handle:
                    return handle.read()
            except Exception:
                continue

        raise PatcherError(f"Could not read the ARM executable out of {self.path.name}'s ExeFS.")

    # -- lifecycle --------------------------------------------------------

    def close(self) -> None:
        for reader in reversed(self._readers):
            try:
                reader.close()
            except Exception:
                pass
        self._readers.clear()

    def __enter__(self) -> "RomImage":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


# ---------------------------------------------------------------------------
# LayeredFS output
# ---------------------------------------------------------------------------

class LayeredFSWriter:
    """
    Writes the patched files into both the Citra/Azahar and the Luma3DS
    LayeredFS layouts at once.
    """

    def __init__(self, out_root: Path, title_id: str):
        self.out_root = out_root
        self.title_id = title_id
        self.citra_root = out_root / "citra" / "load" / "mods" / title_id
        self.luma_root = out_root / "luma" / "titles" / title_id
        self.written: list[str] = []

    def write_romfs_file(self, romfs_path: str, data: bytes) -> None:
        citra_dest = (self.citra_root / "romfs").joinpath(*romfs_path.split("/"))
        luma_dest = (self.luma_root / "romfs").joinpath(*romfs_path.split("/"))
        citra_dest.parent.mkdir(parents=True, exist_ok=True)
        luma_dest.parent.mkdir(parents=True, exist_ok=True)
        citra_dest.write_bytes(data)
        self._link_or_copy(citra_dest, luma_dest)
        self.written.append(f"romfs/{romfs_path}")

    def write_code_bin(self, data: bytes) -> None:
        # Citra/Azahar want exefs/code.bin; Luma wants a bare code.bin in the
        # title folder (with "Enable game patching" turned on).
        citra_dest = self.citra_root / "exefs" / "code.bin"
        citra_dest.parent.mkdir(parents=True, exist_ok=True)
        citra_dest.write_bytes(data)

        luma_dest = self.luma_root / "code.bin"
        luma_dest.parent.mkdir(parents=True, exist_ok=True)
        self._link_or_copy(citra_dest, luma_dest)
        self.written.append("exefs/code.bin")

    @staticmethod
    def _link_or_copy(source: Path, destination: Path) -> None:
        """
        Avoid storing identical Citra and Luma files twice on filesystems
        that support hard links; fall back to an ordinary copy everywhere
        else.
        """
        try:
            os.link(source, destination)
        except OSError:
            shutil.copyfile(source, destination)

    def write_readme(self, manifest: dict, summaries: list[str]) -> None:
        slot = manifest.get("slot_name", "?")
        seed = manifest.get("seed", "?")
        version = "Ultra Moon" if self.title_id.upper().endswith("5100") else "Ultra Sun"
        has_code = "exefs/code.bin" in self.written

        lines = [
            "Archipelago Pokemon Ultra Sun / Ultra Moon - LayeredFS patch",
            "=" * 60,
            "",
            f"Slot     : {slot}",
            f"Seed     : {seed}",
            f"Game     : {version}",
            f"Title ID : {self.title_id}",
            "",
            "What this seed changes:",
        ]
        lines += [f"  - {s}" for s in summaries] or ["  (nothing - all randomizer options were off)"]
        lines += [
            "",
            "-" * 60,
            "INSTALL - Citra / Azahar",
            "-" * 60,
            "Copy the 'load' folder from inside the 'citra' folder into your",
            "Azahar/Citra user directory, merging with any existing 'load' folder.",
            "(In Azahar/Citra: right click the game -> Open Mod Data Location.)",
            "",
            "-" * 60,
            "INSTALL - Luma3DS (real hardware)",
            "-" * 60,
            "Copy the 'titles' folder from inside the 'luma' folder into the",
            "'luma' folder on your SD card, merging with what's already there,",
            "so you end up with: /luma/titles/" + self.title_id + "/romfs/...",
            "Then hold SELECT while booting and enable 'Enable game patching'.",
            "",
            "Only ONE of the two folders is needed - use whichever matches how",
            "you play. Both contain exactly the same patched game files.",
        ]
        if has_code:
            lines += [
                "",
                "-" * 60,
                "NOTE - modified executable",
                "-" * 60,
                "This seed changes an option hardcoded in the game's ARM executable.",
                "A patched executable is therefore included:",
                "  Citra/Azahar : load/mods/" + self.title_id + "/exefs/code.bin",
                "  Luma3DS      : luma/titles/" + self.title_id + "/code.bin",
                "Luma additionally requires 'Enable game patching' to be switched on,",
                "otherwise executable Quality of Life changes silently will not apply.",
            ]

        readme = self.out_root / "README.txt"
        readme.parent.mkdir(parents=True, exist_ok=True)
        readme.write_text("\n".join(lines) + "\n", encoding="utf-8")

        install_instructions = self.out_root / "INSTALL_INSTRUCTIONS.txt"
        citra_folders = "romfs and exefs folders" if has_code else "romfs folder"
        install_instructions.write_text(
            "\n".join(
                [
                    "Pokemon USUM Archipelago - Installation",
                    "=========================================",
                    "",
                    "Citra / Azahar",
                    "1. Right-click Pokemon Ultra Sun / Ultra Moon in the emulator.",
                    "2. Choose 'Open Mods Location' or 'Open Mod Data Location'.",
                    f"3. Copy the {citra_folders} from:",
                    f"   citra/load/mods/{self.title_id}/",
                    "   into the folder that opened, then restart the emulator.",
                    "",
                    "Luma3DS (real 3DS hardware)",
                    "1. Copy the contents of the output's luma folder to the luma folder",
                    "   on the SD card, merging the existing titles folder.",
                    "2. Hold SELECT while booting the console.",
                    "3. Enable 'Enable game patching', save, and start the game.",
                    "",
                    "Use only the Citra/Azahar instructions OR the Luma3DS instructions,",
                    "depending on where you play.",
                    "",
                ]
            ),
            encoding="utf-8",
        )


# ---------------------------------------------------------------------------
# Patching
# ---------------------------------------------------------------------------

def apply_patch(
    rom_path: Path,
    patch_path: Path,
    out_root: Path | None = None,
    make_zip: bool = False,
    log=print,
) -> Path:
    """
    Full end-to-end run: open the ROM, patch every GARC the seed requires,
    optionally patch the executable's shiny odds, and write LayeredFS trees.

    Returns the output folder (or the .zip, if `make_zip`).
    """
    manifest = load_patch(patch_path)
    config = config_from_manifest(manifest)
    try:
        placements = parse_placements(
            manifest.get("placements"),
            overworld=bool(config.randomize_overworld_items),
            hidden=bool(config.randomize_hidden_items),
        )
        expected_native = native_field_location_ids(
            placements,
            overworld=bool(config.randomize_overworld_items),
            hidden=bool(config.randomize_hidden_items),
        )
        if manifest.get("native_field_location_ids") != expected_native:
            raise ValueError("The native field-item list does not match the filled placements.")
    except ValueError as exc:
        raise PatcherError(f"Invalid .apusum placement data: {exc}") from exc
    jobs = patch_jobs.build_jobs(config, placements)

    slot_name = manifest.get("slot_name") or patch_path.stem
    if out_root is None:
        out_root = patch_path.parent / f"{slot_name}_USUM_LayeredFS"

    log(f"Patch    : {patch_path.name} (slot '{slot_name}', seed {config.seed})")
    log(f"Game     : {'Ultra Moon' if config.is_ultra_moon else 'Ultra Sun'} [{config.title_id}]")
    log(f"ROM      : {rom_path.name}")
    log("")

    if not jobs and not config.randomize_bgm and not config.needs_exefs_patch:
        raise PatcherError(
            "This seed has every randomizer option switched off, so there is nothing to patch. "
            "You can play on an unmodified game."
        )

    staging_root = out_root.with_name(f".{out_root.name}.building")
    if staging_root.exists():
        shutil.rmtree(staging_root)

    writer = LayeredFSWriter(staging_root, config.title_id)
    try:
        with RomImage(rom_path) as rom:
            _verify_title(rom, config)
            summaries: list[str] = []

            for job in jobs:
                log(f"  [{job.label}] reading {job.romfs_path} ...")
                try:
                    raw = rom.read_romfs_file(job.romfs_path)
                    garc = garc_lib.GARC.unpack(raw)
                    new_files, summary = job.apply(garc)
                    packed = garc.pack(new_files)
                    writer.write_romfs_file(job.romfs_path, packed)
                except PatcherError:
                    raise
                except Exception as exc:
                    raise PatcherError(
                        f"Could not patch '{job.label}' ({job.romfs_path}).\n\n"
                        f"{exc}\n\n"
                        "The selected image may be incomplete, corrupted, or from an "
                        "unsupported game revision. No existing mod output was changed."
                    ) from exc

                summaries.append(f"{job.label}: {summary}")
                log(f"  [{job.label}] {summary}")
                log(f"  [{job.label}] wrote {len(packed):,} bytes\n")

            if config.randomize_bgm:
                log("  [bgm] shuffling sound-archive music pointers ...")
                sound_archive = rom.read_romfs_file(bgm_randomizer.BGM_ARCHIVE_PATH)
                patched_archive, bgm_summary = bgm_randomizer.randomize_bgm_archive(
                    sound_archive, config.seed
                )
                writer.write_romfs_file(bgm_randomizer.BGM_ARCHIVE_PATH, patched_archive)
                summaries.append(
                    f"background music: shuffled {bgm_summary['unique_tracks']} BCSTM pointers "
                    "(sound effects and voices untouched)"
                )
                log(
                    f"  [bgm] shuffled {bgm_summary['sound_entries']} sound entries across "
                    f"{bgm_summary['unique_tracks']} tracks\n"
                )

            if config.needs_exefs_patch:
                try:
                    summaries.append(_patch_executable(rom, config, writer, log))
                except PatcherError:
                    raise
                except Exception as exc:
                    raise PatcherError(
                        "Could not apply the executable Quality of Life patch.\n\n"
                        f"{exc}\n\n"
                        "The selected image may use an unsupported game revision. "
                        "No existing mod output was changed."
                    ) from exc

            writer.write_readme(manifest, summaries)

        if out_root.exists():
            shutil.rmtree(out_root)
        staging_root.replace(out_root)
        writer.out_root = out_root
    except Exception:
        if staging_root.exists():
            shutil.rmtree(staging_root)
        raise

    log(f"Done. {len(writer.written)} file(s) written to:\n  {out_root}")

    if make_zip:
        archive = shutil.make_archive(str(out_root), "zip", root_dir=str(out_root))
        shutil.rmtree(out_root)
        log(f"Packaged into: {archive}")
        return Path(archive)

    return out_root


def _verify_title(rom: RomImage, config: PatchConfig) -> None:
    """
    Refuses any image whose Title ID does not exactly match the patch.

    GARC indices and executable offsets differ between games. Continuing
    after a mismatch can create a mod that crashes only after hours of play,
    so an explicit stop is safer than a best-effort warning.
    """
    actual = rom.title_id.upper()
    expected = config.title_id.upper()
    if actual == expected:
        return

    expected_name = "Ultra Moon" if config.is_ultra_moon else "Ultra Sun"
    known_names = {
        patch_jobs.TITLE_ID_ULTRA_SUN: "Ultra Sun",
        patch_jobs.TITLE_ID_ULTRA_MOON: "Ultra Moon",
        "0004000000164800": "Pokemon Sun",
        "0004000000175E00": "Pokemon Moon",
    }
    actual_name = known_names.get(actual, f"an unsupported game ({actual})")
    raise PatcherError(
        f"This patch is for {expected_name} ({expected}), but you selected "
        f"{actual_name} ({rom.product_code}).\n\n"
        "Select the matching clean base-game image. If your YAML chose the wrong "
        "version, change 'game_version' and generate a new patch."
    )


def _patch_executable(rom: RomImage, config: PatchConfig, writer: LayeredFSWriter, log) -> str:
    log("  [exefs] reading + decompressing the ARM executable ...")
    code = rom.read_decompressed_code()
    notes: list[str] = []

    if config.shiny_odds < 4096:
        always_shiny = config.shiny_odds <= 1
        rerolls = None if always_shiny else shiny_patcher.rerolls_for_one_in(config.shiny_odds)
        code, summary = shiny_patcher.patch_code_bin(
            code, rerolls=rerolls, always_shiny=always_shiny
        )
        if always_shiny:
            notes.append("every Pokemon is shiny")
        else:
            notes.append(
                f"shiny odds 1 in {config.shiny_odds} "
                f"(~1 in {summary['approx_odds_one_in']} applied)"
            )

    code, qol = shiny_patcher.patch_usum_quality_of_life(
        code,
        config.game_version,
        instant_text=bool(config.instant_text),
        remove_outlines=bool(config.remove_outlines),
    )
    if config.instant_text:
        notes.append("instant text")
    if config.remove_outlines:
        notes.append("3D model outlines removed")
    if qol["revision"]:
        notes.append(f"executable revision v{qol['revision']}")

    writer.write_code_bin(code)
    text = ", ".join(notes)
    log(f"  [exefs] {text}")
    log(f"  [exefs] wrote {len(code):,} bytes\n")
    return f"executable: {text}"


# ---------------------------------------------------------------------------
# Interactive prompts
# ---------------------------------------------------------------------------

def _clean_input_path(raw: str) -> str:
    """Strips quotes that drag-and-drop into a terminal usually adds."""
    return raw.strip().strip('"').strip("'").strip()


def _prompt_for_file(prompt: str, extensions: set[str] | None, search_dir: Path) -> Path:
    """
    Asks for a path, offering any obvious local candidates as a numbered
    menu first so the common case is a single keystroke.
    """
    candidates = sorted(_find_candidates(search_dir, extensions))
    if candidates:
        print(f"\n{prompt}")
        for i, candidate in enumerate(candidates, 1):
            size = candidate.stat().st_size
            print(f"  {i}. {candidate.name}  ({size / 1024 / 1024:.1f} MB)")
        print("  (or paste/drag a full path)")
    else:
        print(f"\n{prompt}")

    while True:
        raw = _clean_input_path(input("> "))
        if not raw:
            continue

        if candidates and raw.isdigit() and 1 <= int(raw) <= len(candidates):
            return candidates[int(raw) - 1]

        path = Path(raw).expanduser()
        if path.is_file():
            return path
        print(f"  Not a file: {path}  - try again.")


def _find_candidates(search_dir: Path, extensions: set[str] | None) -> Iterator[Path]:
    if extensions is None:
        return
    try:
        entries = list(search_dir.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry.is_file() and entry.suffix.lower() in extensions:
            yield entry


# ---------------------------------------------------------------------------
# Tkinter GUI
# ---------------------------------------------------------------------------
# tkinter is imported lazily, inside the functions that need it, for two
# reasons: a headless machine (CI, a server, a stripped Linux Python without
# the tk bindings) must still be able to use the command-line flow, and the
# Archipelago Launcher imports this module just to register a button, long
# before anyone clicks it.

GUI_TITLE = "Pokemon Ultra Sun / Ultra Moon - Archipelago Patcher"

ROM_FILETYPES = [
    ("3DS game images", "*.3ds *.cci *.cia *.cxi *.app *.ncch"),
    ("CCI / NCSD cartridge dump", "*.3ds *.cci"),
    ("CIA installable archive", "*.cia"),
    ("Raw NCCH / CXI partition", "*.cxi *.app *.ncch"),
    ("All files", "*.*"),
]
PATCH_FILETYPES = [
    ("Archipelago USUM patch", "*.apusum"),
    ("All files", "*.*"),
]


def gui_available() -> bool:
    """
    True if tkinter can actually open a display.

    Importing tkinter can succeed on a headless box while `Tk()` still
    fails with a TclError, so both are checked.
    """
    try:
        import tkinter
    except Exception:
        return False
    try:
        probe = tkinter.Tk()
    except Exception:
        return False
    probe.destroy()
    return True


class PatcherWindow:
    """
    A small Tk front-end over `apply_patch()`.

    The patch run happens on a worker thread so the window keeps repainting
    (reading GARCs out of a 1.8 GB image is not instant). Tk is not
    thread-safe, so the worker never touches a widget: it pushes messages
    onto a queue that the UI thread drains on a timer.
    """

    def __init__(self, master, rom: str = "", patch: str = "", out: str = "", make_zip: bool = False):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.master = master
        self.queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.worker: threading.Thread | None = None
        self.result_path: Path | None = None

        master.title(GUI_TITLE)
        master.minsize(680, 460)
        master.columnconfigure(0, weight=1)
        master.rowconfigure(2, weight=1)

        self.rom_var = tk.StringVar(value=rom)
        self.patch_var = tk.StringVar(value=patch)
        self.out_var = tk.StringVar(value=out)
        self.zip_var = tk.BooleanVar(value=make_zip)
        self.status_var = tk.StringVar(value="Select your game image and patch file, then press Patch Game.")

        # ---- file pickers ------------------------------------------------
        files = ttk.LabelFrame(master, text="Input files", padding=10)
        files.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        files.columnconfigure(1, weight=1)

        self._file_row(
            files, 0,
            "Clean USUM ROM:",
            self.rom_var,
            self._browse_rom,
            "Your own unmodified Ultra Sun / Ultra Moon .3ds, .cia or .cxi. Only ever read from.",
        )
        self._file_row(
            files, 1,
            "Archipelago patch:",
            self.patch_var,
            self._browse_patch,
            "The .apusum file generated for your slot.",
        )

        # ---- options -----------------------------------------------------
        opts = ttk.LabelFrame(master, text="Output", padding=10)
        opts.grid(row=1, column=0, sticky="ew", padx=10, pady=4)
        opts.columnconfigure(1, weight=1)

        self._file_row(
            opts, 0,
            "Output folder:",
            self.out_var,
            self._browse_out,
            "Optional - defaults to a folder next to the .apusum file.",
            browse_label="Browse...",
        )
        ttk.Checkbutton(
            opts, text="Package the finished mod into a .zip", variable=self.zip_var
        ).grid(row=2, column=1, sticky="w", pady=(6, 0))

        # ---- log ---------------------------------------------------------
        logframe = ttk.LabelFrame(master, text="Progress", padding=6)
        logframe.grid(row=2, column=0, sticky="nsew", padx=10, pady=4)
        logframe.columnconfigure(0, weight=1)
        logframe.rowconfigure(0, weight=1)

        self.log_widget = tk.Text(logframe, height=12, wrap="word", state="disabled")
        self.log_widget.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(logframe, orient="vertical", command=self.log_widget.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_widget.configure(yscrollcommand=scroll.set)
        self.log_widget.tag_configure("error", foreground="#b00020")
        self.log_widget.tag_configure("success", foreground="#0a7a28")

        # ---- action bar --------------------------------------------------
        actions = ttk.Frame(master, padding=(10, 4, 10, 10))
        actions.grid(row=3, column=0, sticky="ew")
        actions.columnconfigure(0, weight=1)

        ttk.Label(actions, textvariable=self.status_var).grid(row=0, column=0, sticky="w")

        self.open_button = ttk.Button(
            actions, text="Open Output Folder", command=self._open_output, state="disabled"
        )
        self.open_button.grid(row=0, column=1, padx=(8, 0))

        self.patch_button = ttk.Button(actions, text="Patch Game", command=self.start_patch)
        self.patch_button.grid(row=0, column=2, padx=(8, 0))

        master.protocol("WM_DELETE_WINDOW", self._on_close)
        self.master.after(80, self._pump)
        self._check_dependencies()

    def _check_dependencies(self) -> None:
        """
        Warns about a missing pyctr up front.

        Without this the player picks both files and presses Patch Game
        before discovering the dependency is absent.
        """
        try:
            _require_pyctr()
        except PatcherError as exc:
            self.log("Dependency problem - patching will fail until this is fixed:\n", "error")
            self.log(str(exc), "error")
            self.status_var.set("Missing dependency: pyctr. See the log above.")

    # -- construction helpers ---------------------------------------------

    def _file_row(self, parent, row, label, var, command, hint, browse_label="Browse..."):
        from tkinter import ttk

        ttk.Label(parent, text=label).grid(row=row * 2, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(parent, textvariable=var).grid(row=row * 2, column=1, sticky="ew")
        ttk.Button(parent, text=browse_label, command=command).grid(
            row=row * 2, column=2, sticky="e", padx=(8, 0)
        )
        ttk.Label(parent, text=hint, foreground="#666666").grid(
            row=row * 2 + 1, column=1, sticky="w", pady=(0, 6)
        )

    # -- browse callbacks --------------------------------------------------

    def _browse_rom(self):
        from tkinter import filedialog

        chosen = filedialog.askopenfilename(
            parent=self.master,
            title="Select your clean Ultra Sun / Ultra Moon game image",
            filetypes=ROM_FILETYPES,
            initialdir=self._initial_dir(self.rom_var),
        )
        if chosen:
            self.rom_var.set(chosen)

    def _browse_patch(self):
        from tkinter import filedialog

        chosen = filedialog.askopenfilename(
            parent=self.master,
            title="Select the .apusum patch Archipelago generated",
            filetypes=PATCH_FILETYPES,
            initialdir=self._initial_dir(self.patch_var),
        )
        if chosen:
            self.patch_var.set(chosen)

    def _browse_out(self):
        from tkinter import filedialog

        chosen = filedialog.askdirectory(
            parent=self.master,
            title="Select where the LayeredFS mod folder should be written",
            initialdir=self._initial_dir(self.out_var),
        )
        if chosen:
            self.out_var.set(chosen)

    @staticmethod
    def _initial_dir(var) -> str:
        current = _clean_input_path(var.get())
        if not current:
            return str(Path.cwd())
        path = Path(current).expanduser()
        return str(path.parent if path.parent.exists() else Path.cwd())

    # -- logging -----------------------------------------------------------

    def log(self, message: str = "", tag: str | None = None) -> None:
        self.log_widget.configure(state="normal")
        self.log_widget.insert("end", f"{message}\n", tag or ())
        self.log_widget.see("end")
        self.log_widget.configure(state="disabled")

    def _pump(self) -> None:
        """Drains worker messages on the UI thread."""
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "log":
                    self.log(str(payload))
                elif kind == "done":
                    self._on_success(payload)
                elif kind == "error":
                    self._on_failure(str(payload))
                elif kind == "crash":
                    self._on_failure(str(payload), crash=True)
        except queue.Empty:
            pass
        self.master.after(80, self._pump)

    # -- run ---------------------------------------------------------------

    def start_patch(self) -> None:
        from tkinter import messagebox

        if self.worker and self.worker.is_alive():
            return

        rom = _clean_input_path(self.rom_var.get())
        patch = _clean_input_path(self.patch_var.get())

        if not rom or not patch:
            messagebox.showwarning(
                GUI_TITLE, "Please choose both your game image and your .apusum patch file.", parent=self.master
            )
            return

        rom_path = Path(rom).expanduser()
        patch_path = Path(patch).expanduser()
        for label, path in (("game image", rom_path), ("patch file", patch_path)):
            if not path.is_file():
                messagebox.showerror(GUI_TITLE, f"That {label} does not exist:\n\n{path}", parent=self.master)
                return

        out_raw = _clean_input_path(self.out_var.get())
        out_root = Path(out_raw).expanduser() if out_raw else None

        self.log_widget.configure(state="normal")
        self.log_widget.delete("1.0", "end")
        self.log_widget.configure(state="disabled")

        self.patch_button.configure(state="disabled", text="Patching...")
        self.open_button.configure(state="disabled")
        self.status_var.set("Patching - this can take a moment on a large image...")
        self.result_path = None

        self.worker = threading.Thread(
            target=self._run_patch,
            args=(rom_path, patch_path, out_root, bool(self.zip_var.get())),
            daemon=True,
            name="USUMPatcher",
        )
        self.worker.start()

    def _run_patch(self, rom_path: Path, patch_path: Path, out_root: Path | None, make_zip: bool) -> None:
        """Worker thread - must only ever talk back through the queue."""
        try:
            result = apply_patch(
                rom_path,
                patch_path,
                out_root,
                make_zip=make_zip,
                log=lambda message="": self.queue.put(("log", message)),
            )
            self.queue.put(("done", result))
        except PatcherError as exc:
            self.queue.put(("error", str(exc)))
        except Exception:
            self.queue.put(("crash", traceback.format_exc()))

    def _on_success(self, result) -> None:
        self.result_path = Path(result)
        self.patch_button.configure(state="normal", text="Patch Game")
        self.open_button.configure(state="normal")
        self.status_var.set("Done - your mod folder is ready.")
        self.log("")
        self.log("Patching complete.", "success")

    def _on_failure(self, message: str, crash: bool = False) -> None:
        from tkinter import messagebox

        self.patch_button.configure(state="normal", text="Patch Game")
        self.status_var.set("Patching failed.")
        self.log("")
        self.log(message, "error")
        if crash:
            messagebox.showerror(
                GUI_TITLE,
                "The patcher hit an unexpected error. The full details are in the log below - "
                "please include them in any bug report.",
                parent=self.master,
            )
        else:
            messagebox.showerror(GUI_TITLE, message, parent=self.master)

    def _open_output(self) -> None:
        if not self.result_path:
            return
        target = self.result_path if self.result_path.is_dir() else self.result_path.parent
        _open_in_file_manager(target)

    def _on_close(self) -> None:
        # The worker is a daemon thread, so a half-finished run dies with the
        # process rather than hanging the window open.
        self.master.destroy()


def _open_in_file_manager(path: Path) -> None:
    import subprocess

    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606 - opening a folder we just wrote
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


def run_gui(rom: str = "", patch: str = "", out: str = "", make_zip: bool = False) -> int:
    """Opens the patcher window and blocks until it is closed."""
    import tkinter as tk

    root = tk.Tk()
    try:
        # Tk's default theme on Windows/Linux is dated; use the native one
        # where it exists, but never let a theming failure stop the patcher.
        from tkinter import ttk

        style = ttk.Style(root)
        for preferred in ("vista", "aqua", "clam"):
            if preferred in style.theme_names():
                style.theme_use(preferred)
                break
    except Exception:
        pass

    PatcherWindow(root, rom=rom, patch=patch, out=out, make_zip=make_zip)
    root.mainloop()
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _normalize_argv(args: tuple) -> list[str]:
    """
    Accepts every shape this entry point gets called with.

    The Archipelago Launcher invokes a Component's `func` as `func(*args)`
    (with no args at all from the Kivy GUI, or with a file path when a
    .apusum is opened), while `__main__` and tests pass a plain list. Note
    that argparse must NOT be allowed to fall back to `sys.argv` here: under
    the Launcher, `sys.argv` holds the Launcher's own arguments (e.g.
    "USUM Patcher"), which would abort with an "unrecognized arguments"
    error the moment someone clicked the button.
    """
    if len(args) == 1 and isinstance(args[0], (list, tuple)):
        return [str(item) for item in args[0]]
    return [str(item) for item in args if item is not None]


def main(*args) -> int:
    argv = _normalize_argv(args)

    parser = argparse.ArgumentParser(
        prog="usum_patcher",
        description="Patch a clean Pokemon Ultra Sun/Ultra Moon .3ds or .cia into an Archipelago "
        "LayeredFS mod folder. Nothing is dumped, rebuilt or re-encrypted - the game image is "
        "only ever read from. Run with no arguments to open the graphical patcher.",
    )
    parser.add_argument(
        "patch_file",
        nargs="?",
        help="Path to a .apusum file (so the Launcher can hand over an opened patch).",
    )
    parser.add_argument("--rom", help="Path to your clean USUM .3ds / .cia / .cxi file.")
    parser.add_argument("--patch", help="Path to the .apusum file Archipelago generated.")
    parser.add_argument("--out", help="Output folder (default: next to the .apusum file).")
    parser.add_argument("--zip", action="store_true", help="Package the output into a .zip.")
    parser.add_argument("--gui", action="store_true", help="Force the graphical patcher.")
    parser.add_argument("--cli", action="store_true", help="Force the text-mode patcher.")
    parsed = parser.parse_args(argv)

    patch_arg = parsed.patch or parsed.patch_file
    rom_arg = parsed.rom
    out_arg = parsed.out

    # A fully specified command line is treated as a scripted run and stays
    # headless; anything less is a person who wants the window.
    fully_specified = bool(rom_arg and patch_arg)
    if parsed.gui:
        want_gui = True
    elif parsed.cli or fully_specified:
        want_gui = False
    else:
        want_gui = True

    if want_gui:
        if gui_available():
            return run_gui(
                rom=_clean_input_path(rom_arg) if rom_arg else "",
                patch=_clean_input_path(patch_arg) if patch_arg else "",
                out=_clean_input_path(out_arg) if out_arg else "",
                make_zip=parsed.zip,
            )
        if not parsed.gui:
            print(
                "No graphical display available - falling back to the text-mode patcher.\n",
                file=sys.stderr,
            )
        else:
            print(
                "ERROR: tkinter is not available on this Python installation, so the graphical\n"
                "patcher cannot start. Use the command line instead, e.g.\n\n"
                '    python usum_patcher.py --rom "Ultra Moon.3ds" --patch slot.apusum\n',
                file=sys.stderr,
            )
            return 1

    try:
        cwd = Path.cwd()

        patch_path = (
            Path(_clean_input_path(patch_arg)).expanduser()
            if patch_arg
            else _prompt_for_file(
                "Select the .apusum patch file Archipelago gave you:", {".apusum"}, cwd
            )
        )
        rom_path = (
            Path(_clean_input_path(rom_arg)).expanduser()
            if rom_arg
            else _prompt_for_file(
                "Select your clean Ultra Sun / Ultra Moon .3ds or .cia file:",
                SUPPORTED_EXTENSIONS,
                cwd,
            )
        )

        if not rom_path.is_file():
            raise PatcherError(f"ROM file not found: {rom_path}")

        print()
        out_root = Path(_clean_input_path(out_arg)).expanduser() if out_arg else None
        apply_patch(rom_path, patch_path, out_root, make_zip=parsed.zip)
        return 0

    except PatcherError as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except Exception:
        print("\nUnexpected error - please report this with the traceback below:\n", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
