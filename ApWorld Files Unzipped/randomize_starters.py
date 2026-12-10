"""
randomize_starters.py
======================
Randomizes the three Kukui/Hala gift starter Pokemon in Gen 7 Ultra Sun /
Ultra Moon by byte-replacing them in the "StaticPokemon" GARC, exactly the
way the open-source Universal Pokemon Randomizer ZX
(`Ajarmar/universal-pokemon-randomizer-zx`) does it.

No memory client, no live save poking - this is a pure, offline,
byte-for-byte GARC edit that ships inside the same Citra/Azahar LayeredFS
mod tree as every other randomizer in this apworld.

---------------------------------------------------------------------------
IMPORTANT CORRECTION TO THE "event script GARC / .cro" ASSUMPTION
---------------------------------------------------------------------------
UPR-ZX does **not** patch an event script GARC (`a/0/5/6` or otherwise) and
does **not** patch any `.cro` file to change the Gen 7 starters. This was
verified directly against the repository rather than assumed:

  * `src/com/dabomstew/pkrandom/randomizers/StarterRandomizer.java` does not
    exist in UPR-ZX at all (that path belongs to the newer FVX fork). Gen 7
    starter dispatch is `Randomizer.java` -> `romHandler.randomizeStarters()`
    -> `AbstractRomHandler` -> `Gen7RomHandler.setStarters()`.
  * `Gen7RomHandler.java` contains no reference to `.cro`, `DllPoke3Select`
    or `DllField`. The only `.cro` entries in `gen7_offsets.ini` are
    `Battle.cro` (type chart) and `Shop.cro` (shops/tutors).
  * There are no `StarterOffsets` / `StarterScriptOffset` /
    `StarterPokemonOffset` keys anywhere in `gen7_offsets.ini`.
  * `Gen7RomHandler.setStarters()` carries an explicit source comment saying
    script editing is the *correct* approach but was never implemented:
        "TODO: We should be editing the script file so that the game reads
         in our new starters; ... Instead, we're just manually editing all
         strings here"

(For contrast, pk3DS's *Gen 6* starter editor genuinely is CRO-based -
`B_Starter` sits in pk3DS Main.cs's Gen 6 `cro` control list - but that
button is absent from its Gen 7 list, which is why pk3DS cannot edit Gen 7
starters at all and why UPR-ZX is the right reference here.)

What UPR-ZX actually edits is the **gift Pokemon file inside the
StaticPokemon GARC**:

    gen7_offsets.ini, [Ultra Sun] (CTR-P-A2AA):
        File<StaticPokemon>=<a/1/5/9, [82A75234, 82A75234]>
        StarterTextOffset=39
    gen7_offsets.ini, [Ultra Moon] (CTR-P-A2BA):
        CopyFrom=CTR-P-A2AA          <- inherits a/1/5/9 unchanged
    gen7_offsets.ini, [Sun]/[Moon] (SM, for reference only):
        File<StaticPokemon>=<a/1/5/5, [7E3092FF, 7E3092FF]>

Ultra Sun and Ultra Moon share the *same* starter data location - unlike
"encdata", this GARC is NOT version-split.

---------------------------------------------------------------------------
Byte layout (Gen7RomHandler.java:1133-1191, getStarters/setStarters)
---------------------------------------------------------------------------
    GARCArchive staticGarc = readGARC(romEntry.getFile("StaticPokemon"), true);
    byte[] giftsFile = staticGarc.files.get(0).get(0);
    for (int i = 0; i < 3; i++) {
        int offset = i * 0x14;
        ...
        writeWord(giftsFile, offset, starter.number);
        giftsFile[offset + 2] = (byte) forme;
    }

So: subfile 0 of the StaticPokemon GARC is an array of 0x14 (20)-byte gift
records; records 0/1/2 are the three starters (Rowlet / Litten / Popplio
slots, in that order). Within each record:

    +0x00  Species    (u16, little-endian)
    +0x02  Forme      (u8)
    +0x03  Level      (u8)   - read by getStarters(), never written
    +0x08  Held item  (u16, little-endian) - get/setStarterHeldItems()

There is exactly ONE occurrence per starter and no pattern scan at all -
the record index is computed directly as `i * 0x14`. The `true` passed to
`readGARC` is `skipDecompression`, i.e. this subfile is stored raw, not
LZ11-compressed (garc_lib preserves each subfile's original compression
state on repack, so this is handled automatically).

---------------------------------------------------------------------------
Starter-selection text
---------------------------------------------------------------------------
UPR-ZX's `setStarterText()` also rewrites USUM StoryText entry 39 so the
three menu choices and confirmation prompts name the randomized Pokemon.
The StoryText GARC is `a/0/4/2` (NOT the similarly named TextStrings GARC
at `a/0/3/2`). This project ports UPR-ZX's Gen 7 encrypted-text codec in
`gen7_text.py` and applies the same text-table edits, so the player knows
which Pokemon they are choosing before accepting it.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import struct
from pathlib import Path

from . import garc_lib, gen7_text
from .pokemon_species import species_name
from .randomize_encounters import (
    DEFAULT_MAX_SPECIES_ID,
    GAME_VERSION_ULTRA_MOON,
    LEGENDARY_MYTHICAL_ULTRABEAST_IDS,
    resolve_game_version,
)

# ---------------------------------------------------------------------------
# GARC location (gen7_offsets.ini's File<StaticPokemon>)
# ---------------------------------------------------------------------------
#
# GARCReference-style index encoding, same as every other GARC index in this
# project: A = N/100%10, B = N/10%10, C = N%10.
GARC_INDEX_STATIC_USUM = 159  # a/1/5/9 - BOTH Ultra Sun and Ultra Moon
GARC_INDEX_STATIC_SM = 155    # a/1/5/5 - vanilla Sun/Moon, for reference only
GARC_INDEX_STORY_TEXT_USUM = 42  # a/0/4/2 - BOTH Ultra Sun and Ultra Moon

# gen7_offsets.ini [Ultra Sun]/[Ultra Moon] StarterTextOffset=39.
STARTER_TEXT_SUBFILE_INDEX_USUM = 39

# staticGarc.files.get(0).get(0) - the gift Pokemon file.
GIFTS_SUBFILE_INDEX = 0

STARTER_COUNT = 3

# Base species with a three-stage evolution chain in Generation 7.
# Branches such as Wurmple and Oddish are eligible; later-generation
# evolutions (e.g. Obstagoon) are deliberately not included.
THREE_STAGE_BASE_SPECIES = (
    1, 4, 7, 10, 13, 16, 29, 32, 41, 43, 60, 63, 66, 69, 74, 81,
    92, 111, 116, 137, 147, 152, 155, 158, 172, 173, 174, 175,
    179, 187, 220, 239, 240, 246, 252, 255, 258, 265, 270, 273,
    280, 287, 293, 298, 304, 328, 355, 363, 371, 374, 387, 390, 393,
    396, 403, 406, 440, 443, 495, 498, 501, 506, 519, 524,
    532, 535, 540, 543, 551, 574, 577, 582, 599, 602, 607, 610,
    633, 650, 653, 656, 661, 664, 669, 679, 704, 722, 725, 728,
    731, 736, 761, 782,
)

# Curated species whose vanilla USUM base-stat totals are 250-400. The list
# intentionally contains only ordinary, base-form Pokémon and no Legendary,
# Mythical, or Ultra Beast species.
EARLY_GAME_SAFE_SPECIES = (
    1, 4, 7, 19, 21, 23, 25, 27, 29, 32, 35, 37, 43, 46, 48, 50, 52,
    54, 56, 58, 60, 63, 66, 69, 72, 74, 79, 81, 84, 86, 88, 90, 92,
    96, 98, 100, 102, 104, 109, 111, 116, 118, 120, 133, 152, 155,
    158, 252, 255, 258, 387, 390, 393, 495, 498, 501, 650, 653, 656, 722,
    725, 728,
)
STARTER_RECORD_SIZE = 0x14

OFS_GIFT_SPECIES = 0x00     # u16 little-endian
OFS_GIFT_FORME = 0x02       # u8
OFS_GIFT_LEVEL = 0x03       # u8
OFS_GIFT_HELD_ITEM = 0x08   # u16 little-endian

# Gen 7 species IDs are stored in a real u16 here (not the 11-bit packed
# Encounter7 field the wild tables use), but anything above the National Dex
# cutoff is still meaningless to the engine.
MAX_VALID_SPECIES_ID = DEFAULT_MAX_SPECIES_ID


def resolve_static_garc_index(game_version: object) -> int:
    """
    Returns 159 (a/1/5/9) for either USUM version.

    `game_version` is accepted (and validated through the shared
    `resolve_game_version()` resolver) purely so callers can pass
    `world.options.game_version` through uniformly with every other GARC
    resolver in this project, and so an invalid value still raises here
    rather than silently producing a patch. Unlike "encdata", USUM's
    StaticPokemon GARC is NOT version-split: `[Ultra Moon]` in
    `gen7_offsets.ini` inherits `File<StaticPokemon>` from `[Ultra Sun]`
    via `CopyFrom=CTR-P-A2AA` and overrides only `File<WildPokemon>`,
    `CosmoemEvolutionNumber` and `CodeCRC32`.
    """
    resolve_game_version(game_version)  # validation only - result intentionally unused
    return GARC_INDEX_STATIC_USUM


def resolve_static_romfs_relpath(game_version: object) -> Path:
    """Returns the romfs-relative Path ('a/1/5/9') for this game_version."""
    index = resolve_static_garc_index(game_version)
    a, b, c = index // 100 % 10, index // 10 % 10, index % 10
    return Path("a", str(a), str(b), str(c))


def is_ultra_moon(game_version: object) -> bool:
    """Convenience predicate, kept here so callers don't import two modules for one bool."""
    return resolve_game_version(game_version) == GAME_VERSION_ULTRA_MOON


# ---------------------------------------------------------------------------
# Gift record read / write (the actual byte-replacement logic)
# ---------------------------------------------------------------------------

def read_starters(gifts_file: bytes) -> list[dict[str, int]]:
    """
    Decodes the three starter gift records out of the StaticPokemon GARC's
    subfile 0 - the direct Python translation of
    `Gen7RomHandler.getStarters()`.

    Returns a list of 3 dicts: {"species", "forme", "level", "held_item"}.
    """
    _validate_gifts_file(gifts_file)

    starters: list[dict[str, int]] = []
    for i in range(STARTER_COUNT):
        offset = i * STARTER_RECORD_SIZE
        (species,) = struct.unpack_from("<H", gifts_file, offset + OFS_GIFT_SPECIES)
        (held_item,) = struct.unpack_from("<H", gifts_file, offset + OFS_GIFT_HELD_ITEM)
        starters.append(
            {
                "species": species,
                "forme": gifts_file[offset + OFS_GIFT_FORME],
                "level": gifts_file[offset + OFS_GIFT_LEVEL],
                "held_item": held_item,
            }
        )
    return starters


def write_starters(
    gifts_file: bytearray,
    species_ids: list[int],
    formes: list[int] | None = None,
) -> int:
    """
    Byte-replaces the three starter gift records in place - the direct
    Python translation of `Gen7RomHandler.setStarters()`'s inner loop:

        writeWord(giftsFile, offset, starter.number);
        giftsFile[offset + 2] = (byte) forme;

    Only the u16 species at +0x00 and the u8 forme at +0x02 of each record
    are touched. Level (+0x03) and held item (+0x08) are left exactly as
    the vanilla ROM had them, matching UPR-ZX (which likewise never writes
    the level in setStarters, so the classic level-5 gift stays level 5).

    Returns the number of records actually changed.
    """
    _validate_gifts_file(gifts_file)

    if len(species_ids) != STARTER_COUNT:
        raise ValueError(f"Expected exactly {STARTER_COUNT} starter species, got {len(species_ids)}.")
    if formes is None:
        formes = [0] * STARTER_COUNT
    if len(formes) != STARTER_COUNT:
        raise ValueError(f"Expected exactly {STARTER_COUNT} starter formes, got {len(formes)}.")

    changed = 0
    for i, (species, forme) in enumerate(zip(species_ids, formes)):
        if not 1 <= species <= MAX_VALID_SPECIES_ID:
            raise ValueError(
                f"Starter species ID {species} is out of range - must be 1..{MAX_VALID_SPECIES_ID} "
                "(Ultra Sun/Ultra Moon's National Dex cutoff)."
            )
        if not 0 <= forme <= 0xFF:
            raise ValueError(f"Starter forme {forme} does not fit in the u8 forme field.")

        offset = i * STARTER_RECORD_SIZE
        (old_species,) = struct.unpack_from("<H", gifts_file, offset + OFS_GIFT_SPECIES)
        old_forme = gifts_file[offset + OFS_GIFT_FORME]
        if old_species == species and old_forme == forme:
            continue

        struct.pack_into("<H", gifts_file, offset + OFS_GIFT_SPECIES, species)
        gifts_file[offset + OFS_GIFT_FORME] = forme
        changed += 1

    return changed


def _validate_gifts_file(gifts_file: bytes) -> None:
    required = STARTER_COUNT * STARTER_RECORD_SIZE
    if len(gifts_file) < required:
        raise ValueError(
            f"StaticPokemon GARC subfile {GIFTS_SUBFILE_INDEX} is only {len(gifts_file)} bytes - "
            f"too small to hold the {STARTER_COUNT} x 0x{STARTER_RECORD_SIZE:X}-byte starter gift "
            "records. This is not a valid Ultra Sun/Ultra Moon StaticPokemon GARC (check that the "
            f"right GARC index was used - a/1/5/9, index {GARC_INDEX_STATIC_USUM})."
        )


# ---------------------------------------------------------------------------
# Randomization
# ---------------------------------------------------------------------------

def build_starter_pool(
    max_species_id: int = DEFAULT_MAX_SPECIES_ID,
    excluded: set[int] | frozenset[int] | None = None,
) -> list[int]:
    """
    Every species ID eligible to be handed out as a starter.

    Legendaries/Mythicals/Ultra Beasts are excluded by default. Unlike the
    wild-encounter case (where placing one is outright fatal - see
    LEGENDARY_MYTHICAL_ULTRABEAST_IDS in randomize_encounters.py), a gift
    record does load them safely, since gifts use the same scripted path
    vanilla already uses for static legendaries. They are excluded here for
    balance instead: a box legendary as a level-5 starter trivializes the
    entire early game, and several of them (Cosmog, Type: Null, the Ultra
    Beasts) are also story-gated Dexsanity checks elsewhere in this world.
    Pass `excluded=set()` to allow them anyway.
    """
    if excluded is None:
        excluded = LEGENDARY_MYTHICAL_ULTRABEAST_IDS
    return [s for s in range(1, max_species_id + 1) if s not in excluded]


def choose_starters(
    seed: int,
    max_species_id: int = DEFAULT_MAX_SPECIES_ID,
    excluded: set[int] | frozenset[int] | None = None,
    allow_duplicates: bool = False,
) -> list[int]:
    """
    Deterministically picks 3 starter species for `seed`. Distinct by
    default, so the player always gets a real three-way choice.
    """
    pool = build_starter_pool(max_species_id, excluded)
    if len(pool) < STARTER_COUNT:
        raise ValueError(
            f"Starter pool has only {len(pool)} eligible species - need at least {STARTER_COUNT}."
        )

    rng = random.Random(f"{seed}:starters")
    if allow_duplicates:
        return [rng.choice(pool) for _ in range(STARTER_COUNT)]
    return rng.sample(pool, STARTER_COUNT)


def choose_early_game_safe_starters(seed: int) -> list[int]:
    """Choose three distinct 250-400 BST, non-legendary starter species."""
    rng = random.Random(f"{seed}:early_game_safe_starters")
    return rng.sample(list(EARLY_GAME_SAFE_SPECIES), STARTER_COUNT)


def select_starters(seed: int, mode: int, custom: tuple[int, ...],
                    early_game_safety: bool) -> list[int] | None:
    """Resolve all three slots once, shared by gift and dialogue patches."""
    if mode == 0:
        return None
    if mode == 3:
        if len(custom) != STARTER_COUNT or any(
            type(species) is not int or not 1 <= species <= MAX_VALID_SPECIES_ID
            for species in custom
        ):
            raise ValueError("custom_starters must contain exactly three National Dex IDs in 1..807.")
        return list(custom)
    if mode == 2:
        pool = list(THREE_STAGE_BASE_SPECIES)
        if early_game_safety:
            pool = [species for species in pool if species in EARLY_GAME_SAFE_SPECIES]
        return random.Random(f"{seed}:three_stage_starters").sample(pool, STARTER_COUNT)
    if mode != 1:
        raise ValueError(f"Unknown starter mode: {mode!r}")
    return choose_early_game_safe_starters(seed) if early_game_safety else choose_starters(seed)


def randomize_static_garc(
    garc: garc_lib.GARC,
    seed: int,
    files: list[bytes] | None = None,
    max_species_id: int = DEFAULT_MAX_SPECIES_ID,
    excluded: set[int] | frozenset[int] | None = None,
    allow_duplicates: bool = False,
    forced_species: list[int] | None = None,
) -> tuple[list[bytes], list[int], list[dict[str, int]]]:
    """
    Randomizes the three gift starters inside an unpacked StaticPokemon
    GARC (a/1/5/9).

    `files` lets a caller chain this after another pass over the same GARC
    (same pattern rom.py already uses for the shared "encdata" GARC), so
    two jobs targeting one GARC can never clobber each other.
    `forced_species` overrides the RNG entirely (useful for tests and for
    a future "pick your own starters" YAML option).

    Returns (new_files, chosen_species, original_starters).
    """
    out_files = list(garc.files) if files is None else list(files)

    if GIFTS_SUBFILE_INDEX >= len(out_files):
        raise ValueError(
            f"StaticPokemon GARC has only {len(out_files)} subfile(s) - no subfile "
            f"{GIFTS_SUBFILE_INDEX} to read gift Pokemon from. Check that romfs_root points at a "
            "complete Ultra Sun/Ultra Moon RomFS dump and that GARC index "
            f"{GARC_INDEX_STATIC_USUM} (a/1/5/9) was used."
        )

    gifts = bytearray(out_files[GIFTS_SUBFILE_INDEX])
    original = read_starters(gifts)

    if forced_species is not None:
        chosen = list(forced_species)
    else:
        chosen = choose_starters(seed, max_species_id, excluded, allow_duplicates)

    write_starters(gifts, chosen)
    out_files[GIFTS_SUBFILE_INDEX] = bytes(gifts)

    return out_files, chosen, original


def randomize_starter_text_garc(
    garc: garc_lib.GARC,
    seed: int,
    files: list[bytes] | None = None,
    max_species_id: int = DEFAULT_MAX_SPECIES_ID,
    excluded: set[int] | frozenset[int] | None = None,
    allow_duplicates: bool = False,
    forced_species: list[int] | None = None,
    update_dialogue: bool = True,
    language: str | None = None,
) -> tuple[list[bytes], list[int], int]:
    """
    Rewrite USUM's starter-selection StoryText so all three choices display
    their randomized species names before the player confirms a choice.

    UPR-ZX edits entries 1-3 (descriptions), 7-9 (confirmations), and 14-16
    (menu options) inside StoryText file 39. For English, we update those
    same entries with neutral wording rather than claiming a vanilla
    type/behavior that may not fit the randomized species. Other language
    banks can set ``update_dialogue=False`` to replace only the three menu
    labels; the English species names are preferable to showing the wrong
    vanilla starters, without replacing localized dialogue with English.
    When ``language`` names a bank (see ``VANILLA_STARTER_NAMES``), the
    surrounding Route 1 / Iki Town scene text is synchronized as well.

    Returns ``(new_files, chosen_species, strings_changed)``.
    """
    out_files = list(garc.files) if files is None else list(files)
    if STARTER_TEXT_SUBFILE_INDEX_USUM >= len(out_files):
        raise ValueError(
            f"StoryText GARC has only {len(out_files)} subfile(s), but starter text "
            f"requires subfile {STARTER_TEXT_SUBFILE_INDEX_USUM}. Expected a/0/4/2."
        )

    chosen = (
        list(forced_species)
        if forced_species is not None
        else choose_starters(seed, max_species_id, excluded, allow_duplicates)
    )
    if len(chosen) != STARTER_COUNT:
        raise ValueError(f"Expected exactly {STARTER_COUNT} starter species, got {len(chosen)}.")

    strings = gen7_text.read_texts(out_files[STARTER_TEXT_SUBFILE_INDEX_USUM])
    if len(strings) < 17:
        raise ValueError(
            f"USUM starter text file has only {len(strings)} entries (expected at least 17). "
            "This may be the wrong language/version GARC."
        )

    changed = 0
    for slot, species_id in enumerate(chosen):
        name = species_name(species_id)
        descriptor_index = 1 + slot
        confirmation_index = 7 + slot
        option_index = 14 + slot

        descriptor_control = _trailing_control_codes(strings[descriptor_index])
        confirmation_control = _trailing_control_codes(strings[confirmation_index])
        replacements = {option_index: name}
        if update_dialogue:
            replacements.update(
                {
                    descriptor_index: (
                        f"{name} is ready to set off\\non a great adventure with you!"
                        f"{descriptor_control}"
                    ),
                    confirmation_index: (
                        f"So, you wanna go with the Pok\u00e9mon\\n{name}?"
                        f"{confirmation_control}"
                    ),
                }
            )
        for index, replacement in replacements.items():
            if strings[index] != replacement:
                strings[index] = replacement
                changed += 1

    out_files[STARTER_TEXT_SUBFILE_INDEX_USUM] = gen7_text.save_texts(strings)
    if language is not None:
        out_files, scene_changed = patch_starter_scene_text(out_files, chosen, language)
        changed += scene_changed
    return out_files, chosen, changed


def _trailing_control_codes(text: str) -> str:
    """Preserve the game's final voice/text-flow variable."""
    marker = text.rfind("[VAR ")
    if marker < 0:
        return ""
    suffix = text[marker:]
    return suffix if suffix.endswith("]") else ""


# ---------------------------------------------------------------------------
# Route 1 / Iki Town starter-scene dialogue
# ---------------------------------------------------------------------------
#
# StoryText entries (identical layout in every language bank, verified on a
# real Ultra Moon image) that name or "voice" the three vanilla starters.
# Each triple lists the entries for starter slots 0, 1 and 2.
STARTER_SCENE_NAME_ENTRIES: dict[int, tuple[tuple[int, int, int], ...]] = {
    38: ((11, 13, 15),),                       # Kukui introduces the three Pokemon
    39: ((1, 2, 3),),                          # descriptions (English is rewritten above)
    51: ((1, 2, 3), (11, 12, 13)),             # choice labels, "...gazes at you" lines
}
STARTER_SCENE_CRY_ENTRIES: dict[int, tuple[tuple[int, int, int], ...]] = {
    38: ((12, 14, 16),),
    39: ((4, 5, 6),),
    51: ((14, 15, 16), (17, 18, 19)),
}
# English lines that claim the vanilla starter's type for its slot.
STARTER_SCENE_TYPED_ENTRIES_EN: dict[int, tuple[int, ...]] = {
    38: (11, 13, 15),
    51: (1, 2, 3, 4, 5, 6, 35, 36, 37),
}
VANILLA_STARTER_NAMES: dict[str, tuple[str, str, str]] = {
    "ja_kana": ("モクロー", "ニャビー", "アシマリ"),
    "ja_kanji": ("モクロー", "ニャビー", "アシマリ"),
    "en": ("Rowlet", "Litten", "Popplio"),
    "fr": ("Brindibou", "Flamiaou", "Otaquin"),
    "it": ("Rowlet", "Litten", "Popplio"),
    "de": ("Bauz", "Flamiau", "Robball"),
    "es": ("Rowlet", "Litten", "Popplio"),
    "ko": ("나몰빼미", "냐오불", "누리공"),
    "zh_hans": ("木木枭", "火斑喵", "球球海狮"),
    "zh_hant": ("木木梟", "火斑喵", "球球海獅"),
}
_TYPE_BEFORE_POKEMON_EN = re.compile(r"\b(?:Grass|Fire|Water)-type (?=Pok\u00e9mon)")
_TYPE_EN = re.compile(r"\b(?:Grass|Fire|Water)-type ")
_CRY_PUNCTUATION = re.compile(r"[.!?\u2026]*$")


def patch_starter_scene_text(
    files: list[bytes], chosen: list[int], language: str,
) -> tuple[list[bytes], int]:
    """
    Replace the vanilla starters' names and cries in the Route 1 / Iki Town
    scene with the rolled species, and drop English type claims ("the
    Grass-type Pokemon") that no longer hold. Entries that do not contain the
    expected vanilla text are left alone, so an unexpected revision or an
    already-patched bank is never corrupted. Returns (files, entries changed).
    """
    vanilla = VANILLA_STARTER_NAMES.get(language)
    if vanilla is None:
        return files, 0
    names = [species_name(species) for species in chosen]
    out = list(files)
    changed = 0
    for member in sorted({*STARTER_SCENE_NAME_ENTRIES, *STARTER_SCENE_CRY_ENTRIES}):
        if member >= len(out) or not out[member]:
            continue
        strings = gen7_text.read_texts(out[member])
        before = list(strings)
        for triple in STARTER_SCENE_NAME_ENTRIES.get(member, ()):
            for slot, index in enumerate(triple):
                if index < len(strings) and vanilla[slot] in strings[index]:
                    strings[index] = strings[index].replace(vanilla[slot], names[slot])
        if language == "en":
            for index in STARTER_SCENE_TYPED_ENTRIES_EN.get(member, ()):
                if index < len(strings):
                    text = _TYPE_BEFORE_POKEMON_EN.sub("", strings[index])
                    strings[index] = _TYPE_EN.sub("Pok\u00e9mon ", text)
        for triple in STARTER_SCENE_CRY_ENTRIES.get(member, ()):
            for slot, index in enumerate(triple):
                cry = strings[index] if index < len(strings) else ""
                # Cries are short, variable-free interjections such as "Hoo!" or "Mrr...".
                if cry and "[" not in cry and len(cry) <= 16 and names[slot] not in cry:
                    strings[index] = names[slot] + _CRY_PUNCTUATION.search(cry).group(0)
        diff = sum(1 for old, new in zip(before, strings) if old != new)
        if diff:
            out[member] = gen7_text.save_texts(strings)
            changed += diff
    return out, changed


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize the three Gen 7 USUM gift starter Pokemon inside a StaticPokemon "
        "GARC file (a/1/5/9), replicating Universal Pokemon Randomizer ZX's "
        "Gen7RomHandler.setStarters() byte-replacement logic."
    )
    parser.add_argument("--input", required=True, help="Path to the source StaticPokemon (a/1/5/9) .garc file")
    parser.add_argument("--output", required=True, help="Path to write the modified .garc file to")
    parser.add_argument("--seed", type=int, default=0, help="Random seed. Default: 0.")
    parser.add_argument(
        "--max-species-id",
        type=int,
        default=DEFAULT_MAX_SPECIES_ID,
        help=f"Highest valid species Dex number to pick from (default: {DEFAULT_MAX_SPECIES_ID}).",
    )
    parser.add_argument(
        "--allow-legendaries",
        action="store_true",
        help="Allow Legendary/Mythical/Ultra Beast species to be chosen as starters "
        "(excluded by default for balance - see build_starter_pool()).",
    )
    parser.add_argument(
        "--allow-duplicates",
        action="store_true",
        help="Allow the same species to be picked for more than one of the three starters.",
    )
    parser.add_argument(
        "--species",
        default="",
        help="Force exactly 3 comma separated species IDs instead of randomizing, "
        "e.g. '25,133,143'.",
    )
    parser.add_argument("--summary-out", help="Write a small JSON summary to this path.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the current/chosen starters without writing any output file.",
    )
    args = parser.parse_args()

    forced = [int(x) for x in args.species.split(",") if x.strip()] or None
    if forced is not None and len(forced) != STARTER_COUNT:
        parser.error(f"--species needs exactly {STARTER_COUNT} comma separated IDs, got {len(forced)}.")

    garc = garc_lib.GARC.unpack_file(args.input)
    new_files, chosen, original = randomize_static_garc(
        garc,
        args.seed,
        max_species_id=args.max_species_id,
        excluded=set() if args.allow_legendaries else None,
        allow_duplicates=args.allow_duplicates,
        forced_species=forced,
    )

    print("Vanilla starters: " + ", ".join(
        f"species {s['species']} (forme {s['forme']}, level {s['level']})" for s in original
    ))
    print(f"New starters:     {chosen[0]}, {chosen[1]}, {chosen[2]}")

    if args.summary_out:
        with open(args.summary_out, "w", encoding="utf-8") as f:
            json.dump({"original": original, "chosen": chosen, "seed": args.seed}, f, indent=2)

    if args.dry_run:
        print("--dry-run set: no output written.")
        return

    garc.pack_to_file(args.output, new_files)
    print(f"Wrote modified StaticPokemon GARC to: {args.output}")


if __name__ == "__main__":
    main()
