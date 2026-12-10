"""
Loads the USUM world's Archipelago-free modules (memory_bridge, live_memory,
game_state, client_logic, state_calibration, catalog, client_events) for the
telemetry tools, without executing the world's __init__.py (which needs
Archipelago itself).

The world folder is, in order: --world, $USUMAP_WORLD, then
"<repo>/ApWorld Files Unzipped". A path inside a .apworld zip (for example
"USUM.apworld/USUM") also works.
"""

from __future__ import annotations

import importlib
import os
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WORLD = REPO_ROOT / "ApWorld Files Unzipped"
PACKAGE = "usumap_world"
MODULES = ("memory_bridge", "client_logic", "game_state", "live_memory", "state_calibration",
           "catalog", "client_events")


@dataclass(frozen=True)
class World:
    path: str
    mb: types.ModuleType
    cl: types.ModuleType
    gs: types.ModuleType
    lm: types.ModuleType
    sc: types.ModuleType
    catalog: types.ModuleType
    ce: types.ModuleType


_loaded: Optional[World] = None


def world_path(override: Optional[str] = None) -> str:
    return str(override or os.environ.get("USUMAP_WORLD") or DEFAULT_WORLD)


def load_world(override: Optional[str] = None) -> World:
    """Imports the world modules once per process (the first path wins)."""
    global _loaded
    if _loaded is not None:
        return _loaded
    path = world_path(override)
    in_zip = ".apworld" in path
    if not in_zip and not (Path(path) / "live_memory.py").exists():
        raise FileNotFoundError(f"USUM world not found at {path!r} (use --world or $USUMAP_WORLD).")
    package = types.ModuleType(PACKAGE)
    package.__path__ = [path]  # type: ignore[attr-defined]
    package.__package__ = PACKAGE
    sys.modules[PACKAGE] = package
    modules = {name: importlib.import_module(f"{PACKAGE}.{name}") for name in MODULES}
    _loaded = World(path, modules["memory_bridge"], modules["client_logic"], modules["game_state"],
                    modules["live_memory"], modules["state_calibration"], modules["catalog"],
                    modules["client_events"])
    return _loaded
