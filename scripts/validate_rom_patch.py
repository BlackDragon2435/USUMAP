"""Verify LayeredFS tables and ExeFS against a seed and the user's clean ROM.

Checks every patched GARC/raw file, the executable, background music, starter
gifts, starter-selection text in all languages and the starter-scene actor
models. It does not establish playthrough completion.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import types
import zlib


SOURCE = Path(__file__).resolve().parents[1] / "ApWorld Files Unzipped"
package = types.ModuleType("_usum_validation")
package.__path__ = [str(SOURCE)]
sys.modules[package.__name__] = package

from _usum_validation import (  # noqa: E402
    bgm_randomizer, garc_lib, gen7_text, item_labels, item_randomizer, patch_jobs,
    randomize_encounters, randomize_starters, starter_cutscene,
)
from _usum_validation.field_item_placements import (  # noqa: E402
    native_ids_match, parse_placements,
)
from _usum_validation.item_labels import parse_labels  # noqa: E402
from _usum_validation.rom_profiles import ROM_PROFILES  # noqa: E402
from _usum_validation.usum_patcher import (  # noqa: E402
    LayeredFSWriter, RomImage, _patch_executable, _verify_title, config_from_manifest, load_patch,
)


def validate_tables(rom_path: Path, patch_path: Path, output: Path) -> dict[str, object]:
    manifest = load_patch(patch_path)
    config = config_from_manifest(manifest)
    placements = parse_placements(
        manifest.get("placements"), overworld=bool(config.randomize_overworld_items),
        hidden=bool(config.randomize_hidden_items),
    )
    if not native_ids_match(
        manifest.get("native_field_location_ids"), placements,
        overworld=bool(config.randomize_overworld_items),
        hidden=bool(config.randomize_hidden_items), remote_items=bool(config.remote_items),
    ):
        raise ValueError("Native field-item IDs do not match the filled placements.")
    labels = parse_labels(manifest.get("placement_labels"))
    jobs = patch_jobs.build_jobs(config, placements, labels)
    title = config.title_id
    citra = output / "citra" / "load" / "mods" / title
    luma = output / "luma" / "titles" / title
    validated_paths: list[str] = []
    with RomImage(rom_path) as rom:
        _verify_title(rom, config)
        code = rom.read_decompressed_code()
        revision = ROM_PROFILES[config.game_version].identify_executable(code)
        source = patch_jobs.GarcSource(rom.read_romfs_file)
        for job in jobs:
            if job.raw:
                outputs, _ = job.apply(rom.read_romfs_file)
                for romfs_path, data in outputs.items():
                    for root in (citra, luma):
                        if (root / "romfs" / Path(romfs_path)).read_bytes() != data:
                            raise ValueError(f"Patched file does not match the seed: {root / romfs_path}")
                    validated_paths.append(romfs_path)
                continue
            original = source.garc(job.garc_index)
            expected, _ = job.apply(original, source)
            source.record(job.garc_index, expected)
            for root in (citra, luma):
                path = root / "romfs" / Path(job.romfs_path)
                actual = garc_lib.GARC.unpack(path.read_bytes())
                if actual.version != original.version or actual.files != expected:
                    raise ValueError(f"Patched GARC contents do not match the seed: {path}")
            validated_paths.append(job.romfs_path)
        if config.randomize_bgm:
            path = bgm_randomizer.BGM_ARCHIVE_PATH
            expected_bgm, _ = bgm_randomizer.randomize_bgm_archive(
                rom.read_romfs_file(path), config.seed
            )
            for root in (citra, luma):
                if (root / "romfs" / Path(path)).read_bytes() != expected_bgm:
                    raise ValueError(f"Patched background music does not match the seed: {root}")
        if config.needs_exefs_patch:
            with tempfile.TemporaryDirectory(prefix="usum-exefs-validation-") as directory:
                writer = LayeredFSWriter(Path(directory), title)
                _patch_executable(rom, config, writer, lambda message: None)
                expected_code = (
                    Path(directory) / "citra" / "load" / "mods" / title / "exefs" / "code.bin"
                ).read_bytes()
                for path in (citra / "exefs" / "code.bin", luma / "code.bin"):
                    if path.read_bytes() != expected_code:
                        raise ValueError(f"Patched executable does not match the seed: {path}")

        starters = randomize_starters.select_starters(
            config.seed, config.randomize_starters, config.custom_starters,
            bool(config.early_game_safety),
        )
        actor_models: list[int] | None = None
        if starters is not None:
            expected_models = starter_cutscene.planned_models(starters)
            area_index = randomize_encounters.resolve_encdata_garc_index(config.game_version)
            for root in (citra, luma):
                area_path = root / "romfs" / Path(patch_jobs.garc_romfs_relpath(area_index))
                area_files = (
                    garc_lib.GARC.unpack(area_path.read_bytes()).files if area_path.exists()
                    else source.files(area_index)
                )
                actor_models = starter_cutscene.read_actor_models(area_files)
                if actor_models != expected_models:
                    raise ValueError(
                        f"Starter cutscene actor models {actor_models} do not match the seed "
                        f"{expected_models}: {root}"
                    )

    languages: list[str] = []
    if starters is not None:
        for root in (citra, luma):
            static = garc_lib.GARC.unpack(
                (root / "romfs" / "a" / "1" / "5" / "9").read_bytes()
            )
            gifts = randomize_starters.read_starters(static.files[0])
            if [entry["species"] for entry in gifts] != starters:
                raise ValueError("Starter gift species do not match the seed.")
            if any(entry["forme"] != 0 for entry in gifts):
                raise ValueError("Species-only starter selection must use base forms.")
            for index, language in patch_jobs.STORY_TEXT_LANGUAGES:
                text = garc_lib.GARC.unpack(
                    (root / "romfs" / Path(patch_jobs.garc_romfs_relpath(index))).read_bytes()
                )
                strings = gen7_text.read_texts(
                    text.files[randomize_starters.STARTER_TEXT_SUBFILE_INDEX_USUM]
                )
                expected_names = [randomize_starters.species_name(species) for species in starters]
                if strings[14:17] != expected_names:
                    raise ValueError(f"Starter selection labels do not match gifts: {language}")
                vanilla = randomize_starters.VANILLA_STARTER_NAMES[language]
                for member, triples in randomize_starters.STARTER_SCENE_NAME_ENTRIES.items():
                    scene = gen7_text.read_texts(text.files[member])
                    for triple in triples:
                        for slot, entry in enumerate(triple):
                            if vanilla[slot] != expected_names[slot] and vanilla[slot] in scene[entry]:
                                raise ValueError(
                                    f"Starter scene text {member}:{entry} still names {vanilla[slot]}: {language}"
                                )
                if language == "en":
                    intro = gen7_text.read_texts(text.files[38])
                    for slot, entry in enumerate((11, 13, 15)):
                        if expected_names[slot] not in intro[entry]:
                            raise ValueError(f"Kukui's starter introduction {entry} lacks {expected_names[slot]}")
                if language not in languages:
                    languages.append(language)

    donor_text = item_labels.donor_texts(labels, patch_jobs.label_donors(config, placements, labels))
    if donor_text:
        for root in (citra, luma):
            items = garc_lib.GARC.unpack(
                (root / "romfs" / Path(patch_jobs.garc_romfs_relpath(patch_jobs.GARC_INDEX_ITEM))).read_bytes()
            )
            inert = [item for item in donor_text if not item_randomizer.is_already_placeholder(items.files[item])]
            if inert:
                raise ValueError(f"Labelled donor items {inert} were not made inert: {root}")
            for index, language in patch_jobs.GAME_TEXT_LANGUAGES:
                text = garc_lib.GARC.unpack(
                    (root / "romfs" / Path(patch_jobs.garc_romfs_relpath(index))).read_bytes()
                )
                names = gen7_text.read_texts(text.files[item_randomizer.ITEM_NAME_TEXT_SUBFILE])
                wrong = [item for item, expected in donor_text.items() if names[item] != expected.name]
                if wrong:
                    raise ValueError(f"Item names for donors {wrong[:5]} do not match the seed: {language}")
    return {
        "game_version": config.game_version,
        "rom_revision": revision.version,
        "original_code_crc32": f"{zlib.crc32(code):08X}",
        "validated_garcs": validated_paths,
        "executable_validated": config.needs_exefs_patch,
        "background_music_validated": bool(config.randomize_bgm),
        "starter_species": starters,
        "starter_text_languages": languages,
        "labelled_item_names": sorted(text.name for text in donor_text.values()),
        "starter_cutscene_actor_models": actor_models,
        "starter_cutscene_without_field_model": (
            [s for s in starters if s not in starter_cutscene.FIELD_MODEL_BY_SPECIES] if starters else []
        ),
        "playthrough_verified": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--patch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = validate_tables(args.rom, args.patch, args.output)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
