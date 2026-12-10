"""Build and validate USUM.apworld without changing an Archipelago installation."""

from __future__ import annotations

import argparse
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


WORKSPACE = Path(__file__).resolve().parents[1]
SOURCE = WORKSPACE / "ApWorld Files Unzipped"

VALIDATE = r"""
import importlib
import os
from pathlib import Path
import sys
import unittest

archive, ap_root, *dependencies = sys.argv[1:]
sys.path[:0] = [ap_root, *dependencies]
os.chdir(ap_root)
os.environ["AP_TEST_WORLDS"] = "generic"
import Utils
if tuple(Utils.version_tuple) != (0, 6, 8):
    raise RuntimeError(f"Expected Archipelago 0.6.8, found {Utils.version_tuple}")
import worlds
from worlds.Files import APWorldContainer
source = worlds.WorldSource(archive, is_zip=True, relative=False)
container = APWorldContainer(archive)
container.read()
worlds.add_apworld_spec(source, container)
if not source.load():
    raise RuntimeError(worlds.failed_world_loads)
from worlds.AutoWorld import AutoWorldRegister
world = AutoWorldRegister.world_types["Pokemon Ultra Sun and Ultra Moon"]
module = importlib.import_module(world.__module__)
if not Path(module.__file__).resolve().is_relative_to(Path(archive).resolve()):
    raise RuntimeError(f"World was not loaded from the built archive: {module.__file__}")
AutoWorldRegister.testable_worlds = {world.game: world}
worlds.network_data_package["games"][world.game] = world.get_data_package_data()
with __import__("zipfile").ZipFile(archive) as packed:
    names = sorted(
        name[:-3].replace("/", ".")
        for name in packed.namelist()
        if name.startswith("USUM/test/test_") and name.endswith(".py")
    )
suite = unittest.TestSuite(
    unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module("worlds." + name))
    for name in names
)
for name in ("ids", "items", "locations", "names", "implemented", "reachability", "options"):
    suite.addTests(unittest.defaultTestLoader.loadTestsFromName("test.general.test_" + name))
result = unittest.TextTestRunner(verbosity=1).run(suite)
if not result.wasSuccessful():
    raise SystemExit(1)
print(f"Verified {world.__module__}: {result.testsRun} tests under Archipelago {Utils.__version__}")
template_dir = os.environ.get("USUMAP_TEMPLATE_OUT")
if template_dir:
    import Options
    every_world = AutoWorldRegister.world_types
    AutoWorldRegister.world_types = {world.game: world}
    try:
        Options.generate_yaml_templates(template_dir)
    finally:
        AutoWorldRegister.world_types = every_world
"""


def build(source: Path, destination: Path, ap_root: Path, python: Path,
          dependency_dirs: list[Path], release_dir: Path | None = None) -> None:
    if destination.name != "USUM.apworld":
        raise ValueError("The archive must be named USUM.apworld to match its USUM package.")
    if not (ap_root / "test" / "bases.py").is_file():
        raise ValueError("--archipelago-root must contain the Archipelago 0.6.8 source test harness.")
    if not (source / "__init__.py").is_file():
        raise ValueError(f"No world package found at {source}")
    version_tree = ast.parse((source / "version.py").read_text(encoding="utf-8"))
    version = next(
        ast.literal_eval(node.value)
        for node in version_tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "PACK_VERSION" for target in node.targets)
    )
    import json

    manifest = json.dumps({
        "game": "Pokemon Ultra Sun and Ultra Moon",
        "compatible_version": 7,
        "version": 7,
        "world_version": version,
        "minimum_ap_version": "0.6.8",
    }, indent=2).encode("utf-8")
    files = sorted(source.glob("*.py"))
    files += sorted((source / "docs").glob("*.md"))
    files += sorted((source / "test").glob("*.py"))
    files += [source / "requirements.txt"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".usum-build-", dir=destination.parent) as directory:
        archive = Path(directory) / destination.name
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=9) as packed:
            for name, data in [
                ("USUM/archipelago.json", manifest),
                *((f"USUM/{file.relative_to(source).as_posix()}", file.read_bytes())
                  for file in files),
            ]:
                info = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                packed.writestr(info, data, compresslevel=9)
        with ZipFile(archive) as packed:
            if packed.testzip() is not None or "USUM/__init__.py" not in packed.namelist():
                raise ValueError("Invalid archive")
            if {name.split("/")[0] for name in packed.namelist()} != {"USUM"}:
                raise ValueError("Unexpected archive roots")
        follower_source = source.parent / "follower_plugin_src"
        environment = dict(os.environ)
        if follower_source.is_dir():
            environment["USUMAP_FOLLOWER_SRC"] = str(follower_source)
        template_dir = Path(directory) / "templates"
        if release_dir is not None:
            environment["USUMAP_TEMPLATE_OUT"] = str(template_dir)
        subprocess.run(
            [str(python), "-B", "-c", VALIDATE, str(archive), str(ap_root),
             *(str(path) for path in dependency_dirs)], check=True, env=environment,
        )
        archive.replace(destination)
        if release_dir is not None:
            _assemble_release(release_dir, destination, template_dir, version)
    print(f"Built {destination} ({destination.stat().st_size:,} bytes)")


def _assemble_release(release_dir: Path, apworld: Path, template_dir: Path, version: str) -> None:
    """Everything a player downloads from a GitHub release, in one flat folder."""
    target = release_dir / f"USUMAP-v{version}"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    shutil.copyfile(apworld, target / apworld.name)
    templates = sorted(template_dir.glob("*.yaml"))
    if len(templates) != 1:
        raise RuntimeError(f"Expected one YAML template, found {templates}")
    shutil.copyfile(templates[0], target / templates[0].name)
    for preset in sorted((template_dir / "Presets").glob("*.yaml")):
        (target / "Presets").mkdir(exist_ok=True)
        shutil.copyfile(preset, target / "Presets" / preset.name)
    notes = WORKSPACE / "RELEASE_NOTES.md"
    if notes.is_file():
        shutil.copyfile(notes, target / notes.name)
    print(f"Release files ready in {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=WORKSPACE / "USUM.apworld")
    parser.add_argument("--archipelago-root", type=Path, required=True)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--dependency-dir", type=Path, action="append", default=[])
    parser.add_argument("--release-dir", type=Path, default=None,
                        help="also write USUMAP-v<version>/ (apworld, YAML template, presets, notes) here")
    args = parser.parse_args()
    build(args.source.resolve(), args.output.resolve(), args.archipelago_root.resolve(),
          args.python.resolve(), [path.resolve() for path in args.dependency_dir],
          args.release_dir.resolve() if args.release_dir else None)


if __name__ == "__main__":
    main()
