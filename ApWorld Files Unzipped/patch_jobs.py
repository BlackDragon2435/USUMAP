"""
patch_jobs.py
=============
The single, world-free definition of *what this seed does to the game*.

Most randomizer passes are pure functions of `(seed, options)`. Field pickup
IDs also depend on the filled Archipelago placements in the manifest.
That property is what makes the `.apusum` client-patcher model possible at
all: the generator can ship nothing but the seed and the option values, and
the player's own machine can reproduce the exact same bytes locally from
their own legally-dumped cartridge image.

This module is deliberately free of any Archipelago imports. It takes a
plain `PatchConfig` (built from a `.apusum` manifest, or from a live
`world.options` via `PatchConfig.from_world()`) and returns a list of
`PatchJob`s. Both `rom.py` (generation side, which only records the job
list) and `usum_patcher.py` (client side, which actually executes them)
build their jobs from here, so the two can never drift out of sync.

Each job is `(garc_index, romfs_path, label, apply)` where `apply` takes an
unpacked `garc_lib.GARC` and returns `(new_files, human_readable_summary)`.
Starters and Totems intentionally share one chained StaticPokemon job so
their edits to different subfiles cannot overwrite one another.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Callable

from . import (
    evolution_randomizer,
    field_item_placements,
    garc_lib,
    item_randomizer,
    learnset_randomizer,
    mega_randomizer,
    personal_randomizer,
    randomize_encounters,
    randomize_overworld_items,
    randomize_starters,
    totem_randomizer,
    trainer_randomizer,
)

# ---------------------------------------------------------------------------
# GARC index -> romfs path (GARCReference.cs's A = N/100%10, B = N/10%10, C = N%10)
# ---------------------------------------------------------------------------

GARC_INDEX_ITEM = 19
GARC_INDEX_EVOLUTION = 14
GARC_INDEX_MEGAEVO = 15
GARC_INDEX_PERSONAL = 17
GARC_INDEX_LEARNSET = learnset_randomizer.GARC_INDEX_LEARNSET_USUM  # 13 = a/0/1/3, level-up moves
GARC_INDEX_TRPOKE = 107  # USUM (SM uses 106)
GARC_INDEX_STATIC = randomize_starters.GARC_INDEX_STATIC_USUM  # 159 = a/1/5/9, gift starters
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
# encdata's GARC index is version-dependent (82=Ultra Sun/a/0/8/2,
# 83=Ultra Moon/a/0/8/3) - resolved via randomize_encounters.py's
# resolve_encdata_garc_index(), the single source of truth.

TITLE_ID_ULTRA_SUN = "00040000001B5000"
TITLE_ID_ULTRA_MOON = "00040000001B5100"

# Must match options.py's BaseFriendshipBoost.option_vanilla/option_high/
# option_maximum == 0/1/2, and personal_randomizer.py's FRIENDSHIP_BOOST_MODES.
FRIENDSHIP_BOOST_MODES = ("vanilla", "high", "maximum")

# Must match options.py's SOSCallRate.option_vanilla/option_frequent/
# option_always == 0/1/2, and personal_randomizer.py's SOS_CALL_RATE_MODES.
SOS_CALL_RATE_MODES = ("vanilla", "frequent", "always")

# Vanilla values for the QoL sliders - used to decide whether the Personal
# GARC needs touching at all when randomize_personal itself is off.
VANILLA_EXP_YIELD_MULTIPLIER = 100
VANILLA_MINIMUM_CATCH_RATE = 3
VANILLA_MAXIMUM_HATCH_CYCLES = 120


def garc_romfs_relpath(garc_index: int) -> str:
    """GARC index -> its forward-slash romfs path, e.g. 83 -> 'a/0/8/3'."""
    a = garc_index // 100 % 10
    b = garc_index // 10 % 10
    c = garc_index % 10
    return f"a/{a}/{b}/{c}"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PatchConfig:
    """
    Every option value that affects the produced bytes, plus the seed.

    Deliberately plain ints/strs so it can round-trip through the `.apusum`
    manifest's JSON without needing Archipelago's Option classes.
    """
    seed: int
    game_version: str = "ultra_sun"

    randomize_encounters: int = 0
    randomize_trainers: int = 0
    randomize_items: int = 0
    randomize_overworld_items: int = 0
    randomize_hidden_items: int = 0
    randomize_evolutions: int = 0
    standardize_trade_evos: int = 1
    randomize_megas: int = 0
    randomize_personal: int = 0
    randomize_abilities: int = 0
    randomize_learnsets: int = 0
    randomize_starters: int = 0
    # Keep old .apusum manifests backward-compatible: missing newly-added
    # static options must mean "do not alter vanilla bytes". New worlds pass
    # the player-facing defaults explicitly through from_world().
    randomize_totems: int = 0
    totem_scaling: int = totem_randomizer.SCALING_PROGRESSIVE
    randomize_totem_allies: int = 1
    randomize_bgm: int = 0
    instant_text: int = 0
    remove_outlines: int = 0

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
        """Builds a config from a live Archipelago world (generation side)."""
        opts = world.options

        def value(name: str) -> int:
            return int(getattr(opts, name).value)

        return cls(
            seed=seed,
            game_version=randomize_encounters.resolve_game_version(opts.game_version),
            randomize_encounters=value("randomize_encounters"),
            randomize_trainers=value("randomize_trainers"),
            randomize_items=value("randomize_items"),
            randomize_overworld_items=value("randomize_overworld_items"),
            randomize_hidden_items=value("randomize_hidden_items"),
            randomize_evolutions=value("randomize_evolutions"),
            standardize_trade_evos=value("standardize_trade_evos"),
            randomize_megas=value("randomize_megas"),
            randomize_personal=value("randomize_personal"),
            randomize_abilities=value("randomize_abilities"),
            randomize_learnsets=value("randomize_learnsets"),
            randomize_starters=value("randomize_starters"),
            randomize_totems=value("randomize_totems"),
            totem_scaling=value("totem_scaling"),
            randomize_totem_allies=value("randomize_totem_allies"),
            randomize_bgm=value("randomize_bgm"),
            instant_text=value("instant_text"),
            remove_outlines=value("remove_outlines"),
            dexsanity=value("dexsanity"),
            seen_dexsanity=value("seen_dexsanity"),
            standardize_encounter_rates=value("standardize_encounter_rates"),
            allow_legendary_evolutions=value("allow_legendary_evolutions"),
            wild_legendaries=value("wild_legendaries"),
            exp_yield_multiplier=value("exp_yield_multiplier"),
            minimum_catch_rate=value("minimum_catch_rate"),
            maximum_hatch_cycles=value("maximum_hatch_cycles"),
            base_friendship_boost=value("base_friendship_boost"),
            sos_call_rate=value("sos_call_rate"),
            shiny_odds=value("shiny_odds"),
            early_game_safety=value("early_game_safety"),
            blind_trainers=value("blind_trainers"),
            metronome_only=value("metronome_only"),
        )

    @classmethod
    def from_dict(cls, data: dict) -> "PatchConfig":
        """
        Builds a config from a `.apusum` manifest's "options" block plus its
        "seed"/"game_version". Unknown keys are ignored so a newer generator
        can add options without hard-breaking an older patcher, and missing
        keys fall back to their vanilla defaults.
        """
        known = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in data.items() if k in known}
        if "seed" not in filtered:
            raise ValueError("Patch manifest is missing the required 'seed' field.")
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
        """
        True if any Personal-GARC Quality of Life slider differs from its
        vanilla default, meaning the Personal GARC needs patching even when
        randomize_personal (ability/type/stat randomization) itself is off.

        (wealth_management is intentionally excluded - it's enforced live by
        usum_memory_client.py, not baked into any GARC.)
        """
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

@dataclass(frozen=True)
class PatchJob:
    garc_index: int
    romfs_path: str
    label: str
    apply: Callable[[garc_lib.GARC], tuple[list[bytes], str]] = field(compare=False, repr=False)


def build_jobs(config: PatchConfig, placements: dict[int, str] | None = None) -> list[PatchJob]:
    """
    Returns every GARC patch this seed requires, in execution order.

    Exactly one job per GARC index: wild encounters and overworld field
    items both live inside the same "encdata" GARC, so they MUST be a single
    combined job that chains its `files` list from one randomizer straight
    into the next - two separate jobs writing the same destination would
    silently clobber each other.
    """
    seed = config.seed
    jobs: list[PatchJob] = []

    encdata_index = randomize_encounters.resolve_encdata_garc_index(config.game_version)

    # Encounters and Trainers share one species permutation for consistency
    # ("every wild/trainer Pidgey becomes the same replacement species")
    # whenever both are enabled. Legendaries/Mythicals/Ultra Beasts are
    # excluded from being shuffled IN - see LEGENDARY_MYTHICAL_ULTRABEAST_IDS
    # in randomize_encounters.py for why placing one in an ordinary wild slot
    # is fatal on hardware/Citra rather than merely odd. The `wild_legendaries`
    # option deliberately empties that exclusion set; its option docstring
    # spells out the crash risk the player is opting into.
    excluded_species: set[int] = (
        set() if config.wild_legendaries else set(randomize_encounters.LEGENDARY_MYTHICAL_ULTRABEAST_IDS)
    )

    encounters_active = bool(
        config.randomize_encounters or config.dexsanity
        or config.seen_dexsanity or config.early_game_safety
    )

    species_map = None
    if config.randomize_encounters or config.randomize_trainers:
        species_map = randomize_encounters.build_species_map(
            seed,
            randomize_encounters.DEFAULT_MAX_SPECIES_ID,
            excluded_species,
        )
    else:
        species_map = {
            species_id: species_id
            for species_id in range(randomize_encounters.DEFAULT_MAX_SPECIES_ID + 1)
        }

    field_checks_active = bool(config.randomize_overworld_items or config.randomize_hidden_items)
    if field_checks_active and placements is not None:
        native_ids = field_item_placements.native_field_location_ids(
            placements,
            overworld=bool(config.randomize_overworld_items),
            hidden=bool(config.randomize_hidden_items),
        )
        selected_names = (
            (field_item_placements.OVERWORLD_ITEM_LOCATION_NAMES if config.randomize_overworld_items else [])
            + (field_item_placements.HIDDEN_ITEM_LOCATION_NAMES if config.randomize_hidden_items else [])
        )
        placeholder_needed = any(
            field_item_placements.FIELD_LOCATION_NAME_TO_ID[name] not in native_ids
            for name in selected_names
        )
    else:
        placeholder_needed = field_checks_active

    if encounters_active or config.randomize_items or field_checks_active:
        def _patch_encdata(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            files: list[bytes] = list(garc.files)
            notes: list[str] = []

            if encounters_active:
                standardize_rates = bool(config.standardize_encounter_rates)
                guarantee_dexsanity = bool(config.dexsanity or config.seen_dexsanity)
                files, changed, flattened, injected = randomize_encounters.randomize_encdata_garc(
                    garc,
                    species_map,
                    standardize_rates=standardize_rates,
                    guarantee_dexsanity=guarantee_dexsanity,
                    max_species_id=randomize_encounters.DEFAULT_MAX_SPECIES_ID,
                    seed=seed,
                    excluded=excluded_species,
                    early_game_safety=bool(config.early_game_safety),
                    early_game_species=randomize_starters.EARLY_GAME_SAFE_SPECIES,
                )
                notes.append(f"randomized {changed} wild encounter slots")
                if standardize_rates:
                    notes.append(f"flattened {flattened} group-0 slots to reduce rare (1%/5%) encounters")
                if guarantee_dexsanity:
                    notes.append(
                        f"Guaranteed Deal dealt {injected} (species, slot) pairs from the shuffled "
                        "full-Dex pool, giving every eligible species a real wild slot"
                    )

            if config.randomize_items:
                files, items_changed, berries_changed = randomize_encounters.randomize_field_items_garc(
                    garc, seed, files=files,
                )
                notes.append(
                    f"shuffled {items_changed} overworld field/hidden item slots and "
                    f"{berries_changed} berry pile slots (TMs/Key Items/Z-Crystals untouched)"
                )
            if field_checks_active:
                files, pickup_count = randomize_overworld_items.patch_overworld_item_checks(
                    garc,
                    include_overworld=bool(config.randomize_overworld_items),
                    include_hidden=bool(config.randomize_hidden_items),
                    files=files,
                    placements=placements,
                )
                notes.append(f"placed {pickup_count} filled Archipelago field pickups")

            return files, "; ".join(notes)

        jobs.append(PatchJob(encdata_index, garc_romfs_relpath(encdata_index), "encdata", _patch_encdata))

    if config.randomize_trainers or config.metronome_only:
        def _patch_trainers(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            files, species_changed, moves_changed = trainer_randomizer.randomize_trpoke_garc(
                garc,
                species_map,
                seed,
                trainer_randomizer.DEFAULT_MAX_MOVE_ID,
                set(),
                4,
                None,
                trainer_randomizer.MOVE_ID_METRONOME if config.metronome_only else None,
            )
            return files, f"randomized {species_changed} trainer species, {moves_changed} move slots"

        jobs.append(PatchJob(GARC_INDEX_TRPOKE, garc_romfs_relpath(GARC_INDEX_TRPOKE), "trpoke", _patch_trainers))

    if placeholder_needed:
        def _patch_items(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            target_ids = {randomize_overworld_items.AP_PLACEHOLDER_GAME_ITEM_ID}
            files, converted, skipped = item_randomizer.randomize_item_garc(garc, target_ids)
            return files, f"converted {len(converted)} item IDs to Archipelago placeholders"

        jobs.append(PatchJob(GARC_INDEX_ITEM, garc_romfs_relpath(GARC_INDEX_ITEM), "item", _patch_items))

    if config.randomize_evolutions or config.standardize_trade_evos:
        def _patch_evolutions(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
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
            return files, "; ".join(notes)

        jobs.append(
            PatchJob(GARC_INDEX_EVOLUTION, garc_romfs_relpath(GARC_INDEX_EVOLUTION), "evolution", _patch_evolutions)
        )

    if config.randomize_megas:
        def _patch_megas(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            files, summary = mega_randomizer.randomize_mega_garc(garc, seed)
            return files, f"moved {summary['mega_blocks_moved']} Mega Evolution slot(s)"

        jobs.append(PatchJob(GARC_INDEX_MEGAEVO, garc_romfs_relpath(GARC_INDEX_MEGAEVO), "megaevo", _patch_megas))

    if config.randomize_personal or config.randomize_abilities or config.qol_options_active:
        def _patch_personal(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            friendship = FRIENDSHIP_BOOST_MODES[config.base_friendship_boost]
            sos = SOS_CALL_RATE_MODES[config.sos_call_rate]
            # randomize_personal implies abilities; randomize_abilities turns
            # ONLY that pass on, leaving types and base stats vanilla.
            do_abilities = bool(config.randomize_personal or config.randomize_abilities)
            files, rows_changed, qol = personal_randomizer.randomize_personal_garc(
                garc,
                seed,
                do_abilities=do_abilities,
                do_types=bool(config.randomize_personal),
                do_stats=bool(config.randomize_personal),
                exp_yield_multiplier=config.exp_yield_multiplier,
                minimum_catch_rate=config.minimum_catch_rate,
                maximum_hatch_cycles=config.maximum_hatch_cycles,
                friendship_boost=friendship,
                sos_call_rate=sos,
            )
            return files, (
                f"touched {rows_changed} Personal-table rows "
                f"(randomize_personal={bool(config.randomize_personal)}, "
                f"abilities={do_abilities}, "
                f"exp_yield x{config.exp_yield_multiplier}%: {qol['exp_yield']} changed, "
                f"min_catch_rate={config.minimum_catch_rate}: {qol['catch_rate']} changed, "
                f"max_hatch_cycles={config.maximum_hatch_cycles}: {qol['hatch_cycles']} changed, "
                f"friendship_boost={friendship}: {qol['friendship']} changed, "
                f"sos_call_rate={sos}: {qol['sos_call_rate']} changed)"
            )

        jobs.append(PatchJob(GARC_INDEX_PERSONAL, garc_romfs_relpath(GARC_INDEX_PERSONAL), "personal", _patch_personal))

    if config.randomize_learnsets or config.early_game_safety or config.metronome_only:
        def _patch_learnsets(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            files = list(garc.files)
            notes: list[str] = []
            if config.randomize_learnsets:
                files, rows_changed, moves_changed = learnset_randomizer.randomize_learnset_garc(
                    garc, seed
                )
                notes.append(f"randomized {moves_changed} moves across {rows_changed} rows")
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

    starters_active = bool(config.randomize_starters or config.early_game_safety)
    safe_starters = (
        randomize_starters.choose_early_game_safe_starters(seed)
        if config.early_game_safety
        else None
    )
    if starters_active or config.randomize_totems:
        def _patch_static(garc: garc_lib.GARC) -> tuple[list[bytes], str]:
            files = list(garc.files)
            notes: list[str] = []
            if starters_active:
                files, chosen, original = randomize_starters.randomize_static_garc(
                    garc, seed, files=files, forced_species=safe_starters
                )
                notes.append(
                    f"randomized gift starters {[entry['species'] for entry in original]} -> {chosen}"
                )
            if config.randomize_totems:
                files, totems, allies = totem_randomizer.randomize_totem_garc(
                    garc,
                    seed,
                    files=files,
                    scaling=config.totem_scaling,
                    randomize_allies=bool(config.randomize_totem_allies),
                )
                notes.append(
                    f"randomized {len(totems)} Totems and {len(allies)} referenced SOS allies "
                    "without changing aura boosts"
                )
            return files, "; ".join(notes)

        jobs.append(PatchJob(GARC_INDEX_STATIC, garc_romfs_relpath(GARC_INDEX_STATIC), "static", _patch_static))

    if starters_active:
        for story_text_index, language in STORY_TEXT_LANGUAGES:
            def _patch_starter_text(
                garc: garc_lib.GARC,
                *,
                update_dialogue: bool = story_text_index == GARC_INDEX_STORY_TEXT_ENGLISH,
                language: str = language,
            ) -> tuple[list[bytes], str]:
                try:
                    files, chosen, changed = randomize_starters.randomize_starter_text_garc(
                        garc,
                        seed,
                        forced_species=safe_starters,
                        update_dialogue=update_dialogue,
                    )
                except ValueError as exc:
                    return list(garc.files), f"skipped unrecognized {language} StoryText layout: {exc}"
                names = [randomize_starters.species_name(species_id) for species_id in chosen]
                return files, (
                    f"updated {changed} {language} starter-selection text entries to show "
                    f"{', '.join(names)} before the player chooses"
                )

            jobs.append(
                PatchJob(
                    story_text_index,
                    garc_romfs_relpath(story_text_index),
                    f"starter_text_{language}",
                    _patch_starter_text,
                )
            )

    if config.blind_trainers or placeholder_needed:
        for game_text_index, language in GAME_TEXT_LANGUAGES:
            def _patch_game_text(
                garc: garc_lib.GARC,
                *,
                language: str = language,
            ) -> tuple[list[bytes], str]:
                files = list(garc.files)
                notes: list[str] = []
                if placeholder_needed:
                    files, text_changed = item_randomizer.patch_archipelago_item_text(
                        garc, files=files
                    )
                    notes.append(
                        f"localized the Archipelago Item shell in {text_changed} "
                        f"{language} item-text tables"
                    )
                if config.blind_trainers:
                    files, names_changed, dialogue_changed = (
                        trainer_randomizer.blind_trainer_text_garc(
                            garc, seed, files=files
                        )
                    )
                    notes.append(
                        f"hid {names_changed} {language} trainer names and shuffled "
                        f"{dialogue_changed} dialogue entries"
                    )
                return files, "; ".join(notes)

            jobs.append(
                PatchJob(
                    game_text_index,
                    garc_romfs_relpath(game_text_index),
                    f"game_text_{language}",
                    _patch_game_text,
                )
            )

    return jobs
