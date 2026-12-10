"""
emulator_install.py
===================
Copies a finished patcher output straight into an Azahar / Citra / Lime3DS
user folder, so players never have to find "Open Mod Data Location" and
merge folders by hand.

The patcher's `citra/` output folder is laid out exactly like an emulator
user folder:

    citra/load/mods/<TitleID>/romfs/...         patched game files
    citra/load/mods/<TitleID>/exefs/code.bin    patched executable (some seeds)
    citra/sdmc/luma/plugins/<TitleID>/*.3gx     follower plugin (some seeds)

so installing is "replace load/mods/<TitleID>, then copy the plugin".

Safety rules:
  * The previous `load/mods/<TitleID>` folder is never deleted; it is renamed
    to `load/mods_backup/<TitleID>_<timestamp>` (outside `mods/`, so the
    emulator ignores it). A different seed's leftover files therefore can
    never mix with the new seed.
  * If this seed has no follower plugin but an older seed left one behind,
    that plugin is renamed to `*.disabled`, so it stops loading.
  * Nothing outside `load/mods/<TitleID>`, `load/mods_backup/` and
    `sdmc/luma/plugins/<TitleID>/` is touched. Save data is never touched.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Folder names from Azahar's src/common/common_paths.h (EMU_DATA_DIR and the
# legacy Citra / Lime3DS names it still migrates from).
_WINDOWS_NAMES = ("Azahar", "Lime3DS", "Citra")
_MAC_NAMES = ("Azahar", "Lime3DS", "Citra")
_LINUX_NAMES = ("azahar-emu", "lime3ds-emu", "citra-emu")

PLUGIN_FILENAME_SUFFIX = ".3gx"


@dataclass
class InstallResult:
    user_dir: Path
    mod_dir: Path
    backup_dir: Path | None = None
    plugin_paths: list[Path] = field(default_factory=list)
    disabled_plugins: list[Path] = field(default_factory=list)

    def describe(self) -> list[str]:
        lines = [f"Installed the mod into {self.mod_dir}"]
        if self.backup_dir:
            lines.append(f"Your previous mod files were moved to {self.backup_dir}")
        for plugin in self.plugin_paths:
            lines.append(f"Installed the follower plugin at {plugin}")
        for plugin in self.disabled_plugins:
            lines.append(f"Disabled an old follower plugin from a previous seed: {plugin}")
        return lines


def candidate_user_dirs() -> list[Path]:
    """Every standard emulator user folder for this OS, most preferred first."""
    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
        return [base / name for name in _WINDOWS_NAMES]
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
        return [base / name for name in _MAC_NAMES]
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return [data_home / name for name in _LINUX_NAMES]


def looks_like_user_dir(path: Path) -> bool:
    """An emulator user folder always contains at least one of these after first launch."""
    return path.is_dir() and any((path / child).exists() for child in ("config", "sdmc", "nand", "load"))


def find_user_dir() -> Path | None:
    """The first installed emulator's user folder, or None."""
    for candidate in candidate_user_dirs():
        if looks_like_user_dir(candidate):
            return candidate
    return None


def install_to_emulator(patch_output: Path, user_dir: Path, title_id: str) -> InstallResult:
    """Installs the patcher output folder `patch_output` into `user_dir`."""
    title_id = title_id.upper()
    source_mod = patch_output / "citra" / "load" / "mods" / title_id
    if not source_mod.is_dir():
        raise FileNotFoundError(f"{source_mod} is missing - patch the game again before installing.")
    if not user_dir.is_dir():
        raise FileNotFoundError(f"Emulator folder not found: {user_dir}")

    mods_root = user_dir / "load" / "mods"
    target_mod = mods_root / title_id
    result = InstallResult(user_dir=user_dir, mod_dir=target_mod)

    if target_mod.exists():
        stamp = time.strftime("%Y%m%d_%H%M%S")
        backup = user_dir / "load" / "mods_backup" / f"{title_id}_{stamp}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target_mod), str(backup))
        result.backup_dir = backup

    mods_root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_mod, target_mod)

    source_plugins = patch_output / "citra" / "sdmc" / "luma" / "plugins" / title_id
    target_plugins = user_dir / "sdmc" / "luma" / "plugins" / title_id
    new_plugins = sorted(source_plugins.glob(f"*{PLUGIN_FILENAME_SUFFIX}")) if source_plugins.is_dir() else []
    if new_plugins:
        target_plugins.mkdir(parents=True, exist_ok=True)
        for plugin in new_plugins:
            destination = target_plugins / plugin.name
            shutil.copyfile(plugin, destination)
            result.plugin_paths.append(destination)
    elif target_plugins.is_dir():
        for old in sorted(target_plugins.glob(f"*{PLUGIN_FILENAME_SUFFIX}")):
            disabled = old.with_name(old.name + ".disabled")
            if disabled.exists():
                disabled.unlink()
            old.rename(disabled)
            result.disabled_plugins.append(disabled)

    return result


# ---------------------------------------------------------------------------
# Performance: per-game emulated CPU clock
# ---------------------------------------------------------------------------
# Ultra Sun/Ultra Moon drop frames on a real 3DS too (towns, double battles,
# SOS battles). Emulators can fix that by overclocking the *emulated* 3DS CPU.
# Azahar stores this per game in <user>/config/custom/<TitleID>.ini under
# [Core] (see azahar src/citra_qt/configuration/config.cpp, ReadCoreValues):
#     cpu_clock_percentage\use_global=false
#     cpu_clock_percentage=<percent>
# Only those two keys are ever touched; every other per-game setting is kept.

CPU_CLOCK_KEY = "cpu_clock_percentage"
KEEP_CPU_CLOCK = -1  # leave the per-game ini untouched
CPU_CLOCK_CHOICES: dict[str, int | None] = {
    "Don't change my emulator settings": KEEP_CPU_CLOCK,
    "Smooth - 150% CPU clock (recommended)": 150,
    "Very smooth - 200% CPU clock (fast PCs only)": 200,
    "Light - 125% CPU clock": 125,
    "Reset to the emulator's normal speed": None,
}
DEFAULT_CPU_CLOCK_CHOICE = "Smooth - 150% CPU clock (recommended)"


def per_game_config_path(user_dir: Path, title_id: str) -> Path:
    return user_dir / "config" / "custom" / f"{title_id.upper()}.ini"


def set_cpu_clock(user_dir: Path, title_id: str, percent: int | None) -> Path:
    """
    Sets (percent) or resets (None) the per-game emulated CPU clock.

    Azahar accepts 5-400%; values are clamped to a sane 100-400 here.
    """
    path = per_game_config_path(user_dir, title_id)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []

    if percent is None:
        wanted = {f"{CPU_CLOCK_KEY}\\use_global": "true"}
        drop = {CPU_CLOCK_KEY}
    else:
        percent = max(100, min(400, int(percent)))
        wanted = {f"{CPU_CLOCK_KEY}\\use_global": "false", CPU_CLOCK_KEY: str(percent)}
        drop = set()

    out: list[str] = []
    in_core = False
    core_seen = False
    written: set[str] = set()

    def flush_core() -> None:
        for key, value in wanted.items():
            if key not in written:
                out.append(f"{key}={value}")
                written.add(key)

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_core:
                flush_core()
            in_core = stripped == "[Core]"
            core_seen = core_seen or in_core
            out.append(line)
            continue
        if in_core and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in wanted:
                out.append(f"{key}={wanted[key]}")
                written.add(key)
                continue
            if key in drop:
                continue
        out.append(line)
    if in_core:
        flush_core()
    if not core_seen:
        if out and out[-1].strip():
            out.append("")
        out.append("[Core]")
        flush_core()

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
