"""
patch_jobs.py
=============
The single, world-free definition of *what this seed does to the game*.

Every randomizer pass is a pure function of ``(seed, options)``, plus the
filled Archipelago placements for field pickups. The generator therefore
ships only a small ``.apusum`` manifest, and the player's machine rebuilds the
exact same bytes from their own legally dumped cartridge image.

This module has no Archipelago imports. ``build_jobs`` turns a plain
``PatchConfig`` into an ordered list of ``PatchJob``s that ``usum_patcher``
executes (and ``rom.py`` / ``validate_rom_patch`` inspect):

* GARC jobs: ``apply(garc, source) -> (new_files, summary)``. ``source`` is a
  ``GarcSource`` returning GARC members already patched earlier in this run
  (else vanilla), so later passes can depend on earlier ones (e.g. learnset
  type bias reads the randomized Personal types).
* Raw jobs (``raw=True``): ``apply(read) -> ({romfs_path: bytes}, summary)``
  for non-GARC RomFS files such as ``Shop.cro`` / ``.crr/static.crr``.

There is exactly one job per output file; passes that touch the same file are
chained inside that job so they can never overwrite each other.
"""

from __future__ import annotations

import dataclasses
from dataclasses import asdict, dataclass, field
from typing import Callable

from . import (
    evolution_randomizer,
    field_item_placements,
    garc_lib,
    item_labels,
    item_randomizer,
    learnset_randomizer,
    mega_randomizer,
    personal_randomizer,
    randomize_encounters,
    randomize_overworld_items,
    randomize_starters,
    script_patcher,
    shop_randomizer,
    starter_cutscene,
    static_randomizer,
    totem_randomizer,
    trainer_randomizer,
)
from .rom_profiles import ROM_PROFILES, TITLE_ID_ULTRA_MOON, TITLE_ID_ULTRA_SUN

# ---------------------------------------------------------------------------
# GARC index -> romfs path (GARCReference.cs: A = N/100%10, B = N/10%10, C = N%10)
# ---------------------------------------------------------------------------

GARC_INDEX_ITEM = 19
GARC_INDEX_EVOLUTION = 14
GARC_INDEX_MEGAEVO = 15
GARC_INDEX_PERSONAL = 17
GARC_INDEX_LEARNSET = learnset_randomizer.GARC_INDEX_LEARNSET_USUM  # 13 = a/0/1/3
GARC_INDEX_SCRIPTS = 92  # a/0/9/2, field AMX scripts
GARC_INDEX_TRPOKE = 107  # USUM (SM uses 106)
GARC_INDEX_STATIC = randomize_starters.GARC_INDEX_STATIC_USUM  # 159 = a/1/5/9
GARC_INDEX_STORY_TEXT_ENGLISH = randomize_starters.GARC_INDEX_STORY_TEXT_USUM  # 42 = a/0/4/2
STORY_TEXT_LANGUAGES = (
    (40, "ja_kana"),
    (41, "ja_kanji"),
    (42, "en"),
    (43, "fr"),
    (44, "it"),
    (45, "de"),
    (46, "es"),
    (47, "ko"),
    (48, "zh_hans"),
    (49, "zh_hant"),
)
GAME_TEXT_LANGUAGES = tuple((30 + index, language) for index, (_, language) in enumerate(STORY_TEXT_LANGUAGES))
# encdata's GARC index is version-dependent; see rom_profiles / resolve_encdata_garc_index().

# Option value -> mode name; indices must match options.py.
FRIENDSHIP_BOOST_MODES = ("vanilla", "high", "maximum")
SOS_CALL_RATE_MODES = ("vanilla", "frequent", "always")
ENCOUNTER_MODE_VANILLA, ENCOUNTER_MODE_RANDOM, ENCOUNTER_MODE_BST, ENCOUNTER_MODE_AREA = range(4)

VANILLA_EXP_YIELD_MULTIPLIER = 100
VANILLA_MINIMUM_CATCH_RATE = 3
VANILLA_MAXIMUM_HATCH_CYCLES = 120
WONDER_GUARD = 25


def garc_romfs_relpath(garc_index: int) -> str:
    """GARC index -> its forward-slash romfs path, e.g. 83 -> 'a/0/8/3'."""
    return f"a/{garc_index // 100 % 10}/{garc_index // 10 % 10}/{garc_index % 10}"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PatchConfig:
    """
    Every option value that affects the produced bytes, plus the seed.

    Plain ints/strs so it round-trips through the ``.apusum`` JSON. Defaults
    are the "do not alter vanilla bytes" values.
    """
    seed: int
    game_version: str = "ultra_sun"

    randomize_encounters: int = 0
    randomize_trainers: int = 0
    trainer_bst_matching: int = 0
    trainer_level_scaling: int = 100
    randomize_static_encounters: int = 0
    randomize_gifts: int = 0
    randomize_shops: int = 0
    randomize_overworld_items: int = 0
    randomize_hidden_items: int = 0
    remote_items: int = 0
    randomize_evolutions: int = 0
    standardize_trade_evos: int = 0
    ease_evolutions: int = 0
    randomize_megas: int = 0
    randomize_personal: int = 0
    randomize_abilities: int = 0
    ban_wonder_guard: int = 1
    tm_compatibility: int = 0
    randomize_learnsets: int = 0
    learnset_type_bias: int = 0
    randomize_starters: int = 0
    custom_starters: tuple[int, ...] = (722, 725, 728)
    randomize_totems: int = 0
    totem_scaling: int = totem_randomizer.SCALING_PROGRESSIVE
    randomize_totem_allies: int = 1
    randomize_bgm: int = 0
    instant_text: int = 0
    remove_outlines: int = 0
    follower_pokemon: int = 0

    dexsanity: int = 0
    seen_dexsanity: int = 0
    standardize_encounter_rates: int = 0
    allow_legendary_evolutions: int = 0
    wild_legendaries: int = 0

    exp_yield_multiplier: int = VANILLA_EXP_YIELD_MULTIPLIER
    minimum_catch_rate: int = VANILLA_MINIMUM_CATCH_RATE
    maximum_hatch_cycles: int = VANILLA_MAXIMUM_HATCH_CYCLES
    base_friendship_boost: int = 0
    sos_call_rate: int = 0
    shiny_odds: int = 4096
    early_game_safety: int = 0
    blind_trainers: int = 0
    metronome_only: int = 0

    @classmethod
    def from_world(cls, world, seed: int) -> "PatchConfig":
        """
        Builds a config from a live Archipelago world (generation side).

        A few YAML choices are stored as two flat fields here, the shape older
        `.apusum` files already use, so those files keep patching identically.
        """
        opts = world.options
        values: dict = {}
        for name in cls.__dataclass_fields__:
            if name in ("seed", "game_version"):
                continue
            option = getattr(opts, name, None)
            if option is None:  # derived below, or retired (e.g. wild_legendaries): keep the default
                continue
            if name == "custom_starters":
                if opts.randomize_starters.value == opts.randomize_starters.option_custom:
                    values[name] = option.species_ids()
            else:
                values[name] = int(option.value)

        trainers = int(opts.randomize_trainers.value)
        values["randomize_trainers"] = int(trainers > 0)
        values["trainer_bst_matching"] = int(trainers == opts.randomize_trainers.option_similar_strength)
        totems = int(opts.randomize_totems.value)
        values["randomize_totems"] = int(totems > 0)
        values["randomize_totem_allies"] = int(totems == opts.randomize_totems.option_totems_and_allies)
        abilities = int(opts.randomize_abilities.value)
        values["randomize_abilities"] = int(abilities > 0)
        values["ban_wonder_guard"] = int(
            abilities != opts.randomize_abilities.option_randomized_with_wonder_guard
        )
        evolutions = int(opts.randomize_evolutions.value)
        values["randomize_evolutions"] = int(evolutions > 0)
        values["allow_legendary_evolutions"] = int(
            evolutions == opts.randomize_evolutions.option_randomized_with_legendaries
        )
        values["dexsanity"] = int(opts.dexsanity.caught)
        values["seen_dexsanity"] = int(opts.dexsanity.seen)

        return cls(
            seed=seed,
            game_version=randomize_encounters.resolve_game_version(opts.game_version),
            **values,
        )

    @classmethod
    def from_dict(cls, data: dict) -> "PatchConfig":
        """
        Builds a config from a manifest's "options" block plus "seed"/"game_version".
        Unknown keys are ignored; missing keys fall back to vanilla defaults.
        """
        known = set(cls.__dataclass_fields__)
        filtered = {k: v for k, v in data.items() if k in known}
        if "seed" not in filtered:
            raise ValueError("Patch manifest is missing the required 'seed' field.")
        if "custom_starters" in filtered:
            filtered["custom_starters"] = tuple(filtered["custom_starters"])
        return cls(**filtered)

    def to_dict(self) -> dict:
        return asdict(self)

    # -- derived ------------------------------------------------------------

    @property
    def is_ultra_moon(self) -> bool:
        return self.game_version == randomize_encounters.GAME_VERSION_ULTRA_MOON

    @property
    def title_id(self) -> str:
        return TITLE_ID_ULTRA_MOON if self.is_ultra_moon else TITLE_ID_ULTRA_SUN

    @property
    def qol_options_active(self) -> bool:
        """True if any Personal-GARC QoL slider differs from vanilla."""
        return (
            self.exp_yield_multiplier != VANILLA_EXP_YIELD_MULTIPLIER
            or self.minimum_catch_rate != VANILLA_MINIMUM_CATCH_RATE
            or self.maximum_hatch_cycles != VANILLA_MAXIMUM_HATCH_CYCLES
            or self.base_friendship_boost != 0
            or self.sos_call_rate != 0
        )

    @property
    def needs_exefs_patch(self) -> bool:
        """Whether any option requires a patched ARM executable."""
        return self.shiny_odds < 4096 or bool(self.instant_text or self.remove_outlines)


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

class GarcSource:
    """
    Supplies GARC member lists to jobs: the version patched earlier in this run
    if there is one, otherwise the vanilla archive from the ROM.
    """

    def __init__(self, read_romfs: Callable[[str], bytes]):
        self._read = read_romfs
        self._vanilla: dict[int, garc_lib.GARC] = {}
        self._patched: dict[int, list[bytes]] = {}

    def garc(self, index: int) -> garc_lib.GARC:
        if index not in self._vanilla:
            self._vanilla[index] = garc_lib.GARC.unpack(self._read(garc_romfs_relpath(index)))
        return self._vanilla[index]

    def files(self, index: int) -> list[bytes]:
        if index in self._patched:
            return garc_lib.copy_members(self._patched[index])
        return garc_lib.copy_members(self.garc(index).files)

    def record(self, index: int, files: list[bytes]) -> None:
        self._patched[index] = garc_lib.copy_members(files)


@dataclass(frozen=True)
class PatchJob:
    garc_index: int | None
    romfs_path: str
    label: str
    apply: Callable = field(compare=False, repr=False)
    raw: bool = False


def _with_files(garc: garc_lib.GARC, files: list[bytes]) -> garc_lib.GARC:
    """A copy of ``garc`` whose decompressed members are ``files`` (raw members kept for repacking)."""
    return dataclasses.replace(garc, files=list(files))


def shell_pickup_location_ids(config: PatchConfig, placements: dict[int, str] | None) -> list[int]:
    """Selected field pickups that hand out an Archipelago shell item instead of a native item."""
    overworld, hidden = bool(config.randomize_overworld_items), bool(config.randomize_hidden_items)
    if not (overworld or hidden):
        return []
    selected = field_item_placements.selected_pickups(overworld=overworld, hidden=hidden)
    if placements is None:
        return [p.location_id for p in selected]
    native = set(field_item_placements.native_field_location_ids(
        placements, overworld=overworld, hidden=hidden, remote_items=bool(config.remote_items),
    ))
    return [p.location_id for p in selected if p.location_id not in native]


def label_donors(
    config: PatchConfig,
    placements: dict[int, str] | None,
    labels: dict[int, item_labels.PlacementLabel] | None,
) -> dict[int, int]:
    """Location ID -> donor item ID for every shell pickup that shows its real item name."""
    if not labels:
        return {}
    return item_labels.assign_donors(labels, shell_pickup_location_ids(config, placements))


def build_jobs(
    config: PatchConfig,
    placements: dict[int, str] | None = None,
    labels: dict[int, item_labels.PlacementLabel] | None = None,
) -> list[PatchJob]:
    """Returns every patch this seed requires, in execution order."""
    seed = config.seed
    jobs: list[PatchJob] = []
    max_species = randomize_encounters.DEFAULT_MAX_SPECIES_ID
    identity = {s: s for s in range(max_species + 1)}

    # Legendaries/Mythicals/UBs have no wandering overworld actor and crash the
    # zone loader when placed in an ordinary wild slot. wild_legendaries is no longer a
    # player option; it is honoured only for manifests generated before it was retired.
    excluded: set[int] = (
        set() if config.wild_legendaries else set(randomize_encounters.LEGENDARY_MYTHICAL_ULTRABEAST_IDS)
    )
    encounter_mode = int(config.randomize_encounters)
    random_map = (
        randomize_encounters.build_species_map(seed, max_species, excluded)
        if encounter_mode == ENCOUNTER_MODE_RANDOM or (config.randomize_trainers and not config.trainer_bst_matching)
        else identity
    )
    bst_map = (
        randomize_encounters.build_bst_species_map(seed, max_species, excluded)
        if encounter_mode == ENCOUNTER_MODE_BST or (config.randomize_trainers and config.trainer_bst_matching)
        else identity
    )
    encounter_map = {ENCOUNTER_MODE_RANDOM: random_map, ENCOUNTER_MODE_BST: bst_map}.get(encounter_mode, identity)
    area_factory = None
    if encounter_mode == ENCOUNTER_MODE_AREA:
        frozen_excluded = frozenset(excluded)
        area_factory = lambda area: randomize_encounters.AreaOneToOneResolver(
            seed, area, max_species, frozen_excluded
        )

    chosen_starters = randomize_starters.select_starters(
        seed, config.randomize_starters, config.custom_starters, bool(config.early_game_safety)
    )
    starters_active = chosen_starters is not None
    # The starter-scene actors live in the same area archive as encdata, so
    # their model swap is applied inside the encdata job.
    cutscene_active = starters_active and starter_cutscene.planned_models(chosen_starters) != [
        actor.vanilla_model for actor in starter_cutscene.STARTER_SELECTION_ACTORS
    ]

    # -- encdata: wild encounters + field pickups + starter-scene actors ------
    encdata_index = randomize_encounters.resolve_encdata_garc_index(config.game_version)
    encounters_active = bool(
        encounter_mode or config.dexsanity or config.seen_dexsanity or config.early_game_safety
    )
    field_checks_active = bool(config.randomize_overworld_items or config.randomize_hidden_items)
    placeholder_needed = bool(shell_pickup_location_ids(config, placements))
    donors = label_donors(config, placements, labels)
    donor_text = item_labels.donor_texts(labels or {}, donors)

    if encounters_active or field_checks_active or cutscene_active:
        def _patch_encdata(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files = garc_lib.copy_members(garc.files)
            notes: list[str] = []
            if encounters_active:
                guarantee = bool(config.dexsanity or config.seen_dexsanity)
                files, changed, flattened, injected = randomize_encounters.randomize_encdata_garc(
                    garc,
                    encounter_map,
                    standardize_rates=bool(config.standardize_encounter_rates),
                    guarantee_dexsanity=guarantee,
                    max_species_id=max_species,
                    seed=seed,
                    excluded=excluded,
                    early_game_safety=bool(config.early_game_safety),
                    early_game_species=randomize_starters.EARLY_GAME_SAFE_SPECIES,
                    area_resolver_factory=area_factory,
                )
                notes.append(f"randomized {changed} wild encounter slots")
                if config.standardize_encounter_rates:
                    notes.append(f"flattened {flattened} rare slots")
                if guarantee:
                    notes.append(f"Dexsanity deal placed {injected} species/slot pairs")
            if field_checks_active:
                files, pickup_count = randomize_overworld_items.patch_overworld_item_checks(
                    garc,
                    include_overworld=bool(config.randomize_overworld_items),
                    include_hidden=bool(config.randomize_hidden_items),
                    files=files,
                    placements=placements,
                    remote_items=bool(config.remote_items),
                    donor_items=donors,
                )
                notes.append(
                    f"placed {pickup_count} Archipelago field pickups"
                    + (f" ({len(donor_text)} distinct real item names)" if donor_text else "")
                )
            if cutscene_active:
                files, cutscene_note = starter_cutscene.patch_area_files(files, chosen_starters)
                game = randomize_encounters.resolve_game_version(config.game_version)
                if not ROM_PROFILES[game].starter_scene_verified:
                    cutscene_note += " [actor table not yet verified on this game; layout-guarded]"
                notes.append(cutscene_note)
            return files, "; ".join(notes)

        jobs.append(PatchJob(encdata_index, garc_romfs_relpath(encdata_index), "encdata", _patch_encdata))

    # -- trainers -------------------------------------------------------------
    if config.randomize_trainers or config.metronome_only or config.trainer_level_scaling != 100:
        trainer_map = (
            (bst_map if config.trainer_bst_matching else random_map) if config.randomize_trainers else identity
        )

        def _patch_trainers(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files, species_changed, moves_changed = trainer_randomizer.randomize_trpoke_garc(
                garc,
                trainer_map,
                seed,
                trainer_randomizer.DEFAULT_MAX_MOVE_ID,
                set(learnset_randomizer.BANNED_MOVE_IDS),
                4,
                None,
                trainer_randomizer.MOVE_ID_METRONOME if config.metronome_only else None,
                level_scale_percent=int(config.trainer_level_scaling),
                randomize_moves=bool(config.randomize_trainers),
            )
            return files, (
                f"randomized {species_changed} trainer species, {moves_changed} move slots; "
                f"levels x{config.trainer_level_scaling}%"
            )

        jobs.append(PatchJob(GARC_INDEX_TRPOKE, garc_romfs_relpath(GARC_INDEX_TRPOKE), "trpoke", _patch_trainers))

    # -- item data: Archipelago placeholder item ---------------------------------
    if placeholder_needed:
        def _patch_items(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files, converted, _skipped = item_randomizer.randomize_item_garc(
                garc, sorted({randomize_overworld_items.AP_PLACEHOLDER_GAME_ITEM_ID, *donor_text})
            )
            return files, f"converted {len(converted)} item IDs to Archipelago placeholders"

        jobs.append(PatchJob(GARC_INDEX_ITEM, garc_romfs_relpath(GARC_INDEX_ITEM), "item", _patch_items))

    # -- evolutions --------------------------------------------------------------
    if config.randomize_evolutions or config.standardize_trade_evos or config.ease_evolutions:
        def _patch_evolutions(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files = list(garc.files)
            notes: list[str] = []
            if config.randomize_evolutions:
                files, changes = evolution_randomizer.randomize_evolution_garc(
                    garc, seed, allow_legendaries=bool(config.allow_legendary_evolutions)
                )
                notes.append(f"randomized {len(changes)} evolution targets")
            if config.standardize_trade_evos:
                files, standardized = evolution_randomizer.standardize_trade_evolutions(files)
                notes.append(
                    f"converted {len(standardized)} trade evolutions to level "
                    f"{evolution_randomizer.STANDARDIZED_TRADE_LEVEL}"
                )
            if config.ease_evolutions:
                files, eased = evolution_randomizer.ease_friendship_and_location_evolutions(files)
                notes.append(f"eased {len(eased)} friendship/location evolutions")
            return files, "; ".join(notes)

        jobs.append(
            PatchJob(GARC_INDEX_EVOLUTION, garc_romfs_relpath(GARC_INDEX_EVOLUTION), "evolution", _patch_evolutions)
        )

    if config.randomize_megas:
        def _patch_megas(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files, summary = mega_randomizer.randomize_mega_garc(garc, seed)
            return files, f"moved {summary['mega_blocks_moved']} Mega Evolution slot(s)"

        jobs.append(PatchJob(GARC_INDEX_MEGAEVO, garc_romfs_relpath(GARC_INDEX_MEGAEVO), "megaevo", _patch_megas))

    # -- personal (must run before learnsets: type bias reads the new types) -----
    tm_mode = personal_randomizer.TM_COMPATIBILITY_MODES[int(config.tm_compatibility)]
    if config.randomize_personal or config.randomize_abilities or config.qol_options_active or tm_mode != "vanilla":
        def _patch_personal(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            friendship = FRIENDSHIP_BOOST_MODES[config.base_friendship_boost]
            sos = SOS_CALL_RATE_MODES[config.sos_call_rate]
            do_abilities = bool(config.randomize_abilities)
            files, rows_changed, qol = personal_randomizer.randomize_personal_garc(
                garc,
                seed,
                do_abilities=do_abilities,
                do_types=bool(config.randomize_personal),
                do_stats=bool(config.randomize_personal),
                allow_wonder_guard=not config.ban_wonder_guard,
                exp_yield_multiplier=config.exp_yield_multiplier,
                minimum_catch_rate=config.minimum_catch_rate,
                maximum_hatch_cycles=config.maximum_hatch_cycles,
                friendship_boost=friendship,
                sos_call_rate=sos,
            )
            notes = [
                f"touched {rows_changed} Personal rows (types/stats={bool(config.randomize_personal)}, "
                f"abilities={do_abilities}, exp x{config.exp_yield_multiplier}%, "
                f"min catch rate {config.minimum_catch_rate}, max hatch cycles {config.maximum_hatch_cycles}, "
                f"friendship {friendship}, SOS {sos}; QoL changes {qol})"
            ]
            if tm_mode != "vanilla":
                files, tm_rows = personal_randomizer.apply_tm_compatibility(files, seed, tm_mode)
                notes.append(f"TM compatibility {tm_mode} on {tm_rows} rows")
            return files, "; ".join(notes)

        jobs.append(PatchJob(GARC_INDEX_PERSONAL, garc_romfs_relpath(GARC_INDEX_PERSONAL), "personal", _patch_personal))

    if config.randomize_learnsets or config.early_game_safety or config.metronome_only:
        def _patch_learnsets(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files = list(garc.files)
            notes: list[str] = []
            if config.randomize_learnsets:
                types = (
                    personal_randomizer.species_types(source.files(GARC_INDEX_PERSONAL))
                    if config.learnset_type_bias else None
                )
                files, rows_changed, moves_changed = learnset_randomizer.randomize_learnset_garc(
                    garc, seed, species_types=types, type_bias=int(config.learnset_type_bias),
                )
                notes.append(
                    f"randomized {moves_changed} moves across {rows_changed} rows "
                    f"(same-type bias {config.learnset_type_bias}%)"
                )
            if config.early_game_safety:
                files, safe_rows = learnset_randomizer.apply_early_game_moves(
                    files, frozenset(randomize_starters.EARLY_GAME_SAFE_SPECIES)
                )
                notes.append(f"gave {safe_rows} early-game species a safe damaging move by level 5")
            if config.metronome_only:
                files, metronome_rows = learnset_randomizer.apply_metronome_only(files)
                notes.append(f"replaced {metronome_rows} learnsets with Metronome")
            return files, "; ".join(notes)

        jobs.append(
            PatchJob(GARC_INDEX_LEARNSET, garc_romfs_relpath(GARC_INDEX_LEARNSET), "learnset", _patch_learnsets)
        )

    # -- static: starters, totems, legendaries/UBs, gift Pokemon ------------------
    static_mode = int(config.randomize_static_encounters)
    if starters_active or config.randomize_totems or static_mode or config.randomize_gifts:
        def _patch_static(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
            files = list(garc.files)
            notes: list[str] = []
            if starters_active:
                files, chosen, original = randomize_starters.randomize_static_garc(
                    garc, seed, files=files, forced_species=chosen_starters
                )
                notes.append(f"gift starters {[entry['species'] for entry in original]} -> {chosen}")
            if config.randomize_totems:
                files, totems, allies = totem_randomizer.randomize_totem_garc(
                    garc,
                    seed,
                    files=files,
                    scaling=config.totem_scaling,
                    randomize_allies=bool(config.randomize_totem_allies),
                )
                notes.append(f"randomized {len(totems)} Totems and {len(allies)} SOS allies")
            if static_mode:
                files, changes = static_randomizer.randomize_static_records(files, seed, static_mode)
                notes.append(f"randomized {len(changes)} static legendary/Ultra Beast encounters")
            if config.randomize_gifts:
                files, changes = static_randomizer.randomize_gift_records(files, seed)
                notes.append(f"randomized {len(changes)} gift Pokemon")
            return files, "; ".join(notes)

        jobs.append(PatchJob(GARC_INDEX_STATIC, garc_romfs_relpath(GARC_INDEX_STATIC), "static", _patch_static))

    if starters_active:
        for story_text_index, language in STORY_TEXT_LANGUAGES:
            def _patch_starter_text(
                garc: garc_lib.GARC,
                source: GarcSource,
                *,
                update_dialogue: bool = story_text_index == GARC_INDEX_STORY_TEXT_ENGLISH,
                language: str = language,
            ) -> tuple[list[bytes], str]:
                try:
                    files, chosen, changed = randomize_starters.randomize_starter_text_garc(
                        garc, seed, forced_species=chosen_starters, update_dialogue=update_dialogue,
                        language=language,
                    )
                except ValueError as exc:
                    raise ValueError(f"Cannot synchronize {language} starter-selection text: {exc}") from exc
                names = [randomize_starters.species_name(species_id) for species_id in chosen]
                return files, f"updated {changed} {language} starter text entries to {', '.join(names)}"

            jobs.append(PatchJob(
                story_text_index, garc_romfs_relpath(story_text_index), f"starter_text_{language}", _patch_starter_text,
            ))

    if config.blind_trainers or placeholder_needed:
        for game_text_index, language in GAME_TEXT_LANGUAGES:
            def _patch_game_text(
                garc: garc_lib.GARC, source: GarcSource, *, language: str = language,
            ) -> tuple[list[bytes], str]:
                files = list(garc.files)
                notes: list[str] = []
                if placeholder_needed:
                    files, text_changed = item_randomizer.patch_archipelago_item_text(
                        garc, files=files, labels=donor_text,
                    )
                    named = f" and {len(donor_text)} real item names" if donor_text else ""
                    notes.append(f"named the Archipelago item{named} in {text_changed} {language} text tables")
                if config.blind_trainers:
                    files, names_changed, dialogue_changed = trainer_randomizer.blind_trainer_text_garc(
                        garc, seed, files=files
                    )
                    notes.append(
                        f"hid {names_changed} {language} trainer names, shuffled {dialogue_changed} lines"
                    )
                return files, "; ".join(notes)

            jobs.append(PatchJob(
                game_text_index, garc_romfs_relpath(game_text_index), f"game_text_{language}", _patch_game_text,
            ))

    # -- field scripts: ride unlocks become Archipelago items (always) -------------
    def _patch_scripts(garc: garc_lib.GARC, source: GarcSource) -> tuple[list[bytes], str]:
        files, changed = script_patcher.strip_vanilla_ride_unlocks(list(garc.files))
        return files, f"retargeted {changed} vanilla ride-unlock flag writes (rides are Archipelago items)"

    jobs.append(PatchJob(GARC_INDEX_SCRIPTS, garc_romfs_relpath(GARC_INDEX_SCRIPTS), "scripts", _patch_scripts))

    # -- shops (raw RomFS files) ---------------------------------------------------
    if config.randomize_shops:
        def _patch_shops(read: Callable[[str], bytes]) -> tuple[dict[str, bytes], str]:
            cro, crr, changed = shop_randomizer.patch_shop_files(
                read(shop_randomizer.SHOP_CRO_PATH), read(shop_randomizer.CRR_PATH), seed
            )
            return (
                {shop_randomizer.SHOP_CRO_PATH: cro, shop_randomizer.CRR_PATH: crr},
                f"randomized {changed} Poke Mart slots (Shop.cro rehashed, static.crr updated)",
            )

        jobs.append(PatchJob(None, shop_randomizer.SHOP_CRO_PATH, "shops", _patch_shops, raw=True))

    return jobs
