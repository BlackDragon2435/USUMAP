"""
randomize_encounters.py
========================
Unpacks the Gen 7 Ultra Sun / Ultra Moon wild-encounter GARC ("encdata"),
randomizes every wild Pokemon species slot according to the byte layout
defined by pk3DS's `Encounter7` / `EncounterTable` / `Area7` C# structures,
and repacks a new GARC that can be dropped into a Citra LayeredFS mod folder.

------------------------------------------------------------------------
Where this file comes from in the real ROM (for reference / LayeredFS path)
------------------------------------------------------------------------
pk3DS locates "encdata" via `GARCReference`, which encodes a GARC's 3DS
"a/x/y/z" romfs path from a single decimal number (A = N/100%10,
B = N/10%10, C = N%10):

    Ultra Sun  : encdata = 082  ->  romfs/a/0/8/2
    Ultra Moon : encdata = 083  ->  romfs/a/0/8/3

To mod this in Citra:
    <Load Dir>/luma/titles/<TITLE_ID>/romfs/a/0/8/2   (Ultra Sun)
    <Load Dir>/luma/titles/<TITLE_ID>/romfs/a/0/8/3   (Ultra Moon)

------------------------------------------------------------------------
Byte layout reference (translated from the attached C# files)
------------------------------------------------------------------------
Encounter7.cs (32-bit encounter slot value):
    bits 0-10   Species  (mask 0x7FF)
    bits 11-15  Forme    (mask 0x1F, shifted by 11)
    RawValue = Species | (Forme << 11)

EncounterTable.cs (one 0x164-byte "day" or "night" table):
    0x00        MinLevel            (u8)
    0x01        MaxLevel            (u8)
    0x02-0x0B   Rates[10]           (u8 each)
    0x0C-0x14B  Encounter7s[8][10]  (8 slot-groups x 10 slots x u32 RawValue)
                (group 0 = base slots, groups 1-7 = SOS-ally / weather slots)
    0x14C-0x163 AdditionalSOS[6]    (6 x u32 RawValue, weather SOS chain-only)

Area7.cs ("EA" Mini-pack, one GARC subfile per map area):
    Each GARC subfile at index `9 + 11*areaIndex` is a Mini-pack (2-byte
    identifier "EA") of N "table" blobs, one per encounter method
    (grass/cave, surf, old rod, good rod, super rod, fishing SOS, etc).
    Each table blob is:
        0x000-0x003  4-byte per-table header (left untouched by this script)
        0x004-0x167  Day EncounterTable   (0x164 bytes)
        0x168-....   Night EncounterTable (Area7.cs's real C# takes this as
                     `Table.Skip(0x168)` - i.e. "everything remaining", NOT
                     a second fixed 0x164-byte block. On real Ultra Sun/
                     Ultra Moon retail ROMs this "everything remaining"
                     portion is verified (by directly unpacking the real
                     encdata GARC) to always be 0x198 (408) bytes, not
                     0x164 (356) - 52 bytes longer than Day. EncounterTable's
                     own Reset()/Write() only ever read/write its first
                     0x164 bytes regardless of the array's real length
                     though (every offset inside it is hardcoded), so those
                     52 trailing bytes are legacy/unused padding that
                     neither pk3DS nor this script ever interprets as
                     Encounter7 slots - they are simply carried through
                     byte-for-byte, untouched, on every table this script
                     rewrites. Treating them as a fixed second 0x164-byte
                     block (as an earlier version of this script did) makes
                     every real table blob's total length compare unequal
                     to the assumed constant, so every single table gets
                     silently treated as "not one we understand" and
                     skipped - this was the root cause of a previous
                     "randomized 0 wild encounter slots" bug and is why
                     the day/night split below is asymmetric.

This script randomizes every non-zero Species value it finds inside every
Day/Night EncounterTable of every area, using a single deterministic,
seeded, 1:1 species permutation (so "every wild Pidgey in the game becomes
the same replacement species", matching how most Pokemon randomizers work
and making it possible to reason about logic in the Archipelago world). The
permutation can be exported to / imported from a JSON file so the upcoming
Trainer and Item randomizer scripts can share the exact same species
mapping for a given seed.
"""

from __future__ import annotations

import argparse
import json
import random
import struct
from pathlib import Path

from . import garc_lib, item_randomizer
from .rom_profiles import ROM_PROFILES

# ---------------------------------------------------------------------------
# Constants describing the Encounter7 / EncounterTable / Area7 byte layout
# ---------------------------------------------------------------------------

ENCOUNTER_AREA_STRIDE = 11          # subfiles per map area
ENCOUNTER_TABLES_SUBFILE_OFFSET = 9  # the Mini-packed "tables" subfile within each area
MINI_IDENT = b"EA"

# ---------------------------------------------------------------------------
# Field/hidden item + berry pile byte layout.
#
# Discovered by reading the real, working, open-source Java implementation
# of Gen 7 field item randomization in Universal Pokemon Randomizer ZX/FVX
# (com.dabomstew.pkrandom.romhandlers.Gen7RomHandler's getFieldItems() /
# setFieldItems()) - none of the pk3DS C# files attached to this project
# describe overworld item placement at all (pk3DS genuinely has no field
# item editor - confirmed by grepping its entire source tree), so this is
# NOT translated from any file in this repo's own reference material.
#
# The critical fact this revealed: ground/hidden items and berry piles are
# NOT stored in a separate GARC. They live INSIDE THE SAME "encdata" GARC
# already used for wild encounter tables (subfile index `11*area_index + 0`
# in every area, versus `11*area_index + 9` for the Day/Night encounter
# tables this script already handles) - both are Mini-packed sub-archives
# read via the same BinLinker format as the "EA" tables blob. That subfile
# 0 unpacks (identifier "ED", Environment Data) into a list of sub-blobs;
# sub-blob index 10 (identifier "EI") holds field/hidden item placements,
# and sub-blob index 11 (identifier "EB") holds berry pile placements.
#
#   "EI" (field/hidden items) - one blob per encounter-method sub-area:
#       byte 0        itemCount (u8)
#       for j in 0..itemCount:
#           offset (j*64)+52   item ID (u16, little-endian)
#
#   "EB" (berry piles) - one blob per encounter-method sub-area:
#       byte 0        pileCount (u8)
#       for j in 0..pileCount, k in 0..7 (7 possible berry slots per pile):
#           offset 4 + j*68 + 54 + k*2   item ID (u16, little-endian)
# ---------------------------------------------------------------------------

ENVIRONMENT_DATA_SUBFILE_OFFSET = 0  # the Mini-packed "ED" subfile within each area
ENVIRONMENT_MINI_IDENT = b"ED"
FIELD_ITEM_MINI_IDENT = b"EI"
BERRY_PILE_MINI_IDENT = b"EB"
ENVIRONMENT_ITEM_BLOB_INDEX = 10   # environmentData[10] in Gen7RomHandler.getFieldItems()
ENVIRONMENT_BERRY_BLOB_INDEX = 11  # environmentData[11] in Gen7RomHandler.getFieldItems()

FIELD_ITEM_SLOT_STRIDE = 64
FIELD_ITEM_ID_OFFSET = 52

BERRY_PILE_STRIDE = 68
BERRY_PILE_BASE_OFFSET = 54
BERRY_PILE_SLOTS_PER_PILE = 7

# Item IDs that must never be shuffled into/out of a field item or berry
# pile slot: TMs/HMs, Key Items, and Z-Crystals are all progression-
# sensitive (TMs have their own dedicated AP-placeholder handling in
# item_randomizer.py; Key Items and Z-Crystals gate story/logic progress)
# - shuffling those into an arbitrary ground pickup would silently break
# game logic or duplicate/strand a required item. Everything else placed
# on the ground in vanilla USUM (Potions, Poke Balls, berries, vitamins,
# battle items, evolution stones, etc.) is safe to shuffle amongst itself.
DEFAULT_FIELD_ITEM_EXCLUDED_IDS: frozenset[int] = frozenset(
    item_randomizer.POUCH_TMHM_SM
    + item_randomizer.POUCH_KEY_SM
    + item_randomizer.POUCH_ZCRYSTAL_BEAD_USUM
    + item_randomizer.POUCH_ZCRYSTALHELD_USUM
)

TABLE_HEADER_SIZE = 0x4
TABLE_DAY_SIZE = 0x164
# The *meaningful* (randomizable) portion of Night - identical byte layout
# to Day (see module docstring above). The real Night segment on disk can
# be, and on real Ultra Sun/Ultra Moon ROMs always is, longer than this
# (0x198/408 bytes observed vs this 0x164/356) - any bytes beyond
# TABLE_NIGHT_SIZE are trailing padding this script never touches; see
# `TABLE_MIN_SIZE` below.
TABLE_NIGHT_SIZE = 0x164
# Minimum total blob size (header + Day + meaningful Night) for a table to
# be recognized/randomized. This is a *minimum*, not an exact match - the
# real blob can (and on real USUM ROMs, does) run longer than this because
# of the trailing Night padding described above; any bytes past this point
# are preserved byte-for-byte untouched when the table is rewritten.
TABLE_MIN_SIZE = TABLE_HEADER_SIZE + TABLE_DAY_SIZE + TABLE_NIGHT_SIZE  # 0x2CC / 716

ENCOUNTER_TABLE_SIZE = 0x164
RATES_COUNT = 10
SLOT_GROUP_COUNT = 8
SLOTS_PER_GROUP = 10
SLOT_GROUPS_OFFSET = 0x0C
ADDITIONAL_SOS_COUNT = 6
ADDITIONAL_SOS_OFFSET = 0x14C

SPECIES_MASK = 0x7FF
FORME_MASK = 0x1F
FORME_SHIFT = 11

# Every Encounter7 slot offset inside one 0x164-byte EncounterTable, in the
# exact order every pass in this module visits them. Declared once here and
# shared by `randomize_encounter_table()` and `scan_encdata_slots()` so the
# two can never disagree about "which byte offset is global slot #N" - the
# Guaranteed Deal (see `DexsanityDealAssigner`) picks its guaranteed slots
# by global index during a read-only pre-pass and then hands them out
# during the real write pass, so a single ordering mismatch between those
# two traversals would silently deal species into the wrong slots.
#
# `PRIMARY` = slot-group 0 only: the base grass/cave/surf/fishing slots a
# player can encounter directly just by walking into the area. Groups 1-7
# are SOS-ally slots and `AdditionalSOS` is weather-chain-only, all of
# which require an *already started* battle to ever appear - a species that
# only exists in one of those is technically "in the game" but is not
# realistically findable, which is not good enough for Dexsanity.
PRIMARY_SLOT_OFFSETS: tuple[int, ...] = tuple(
    SLOT_GROUPS_OFFSET + (slot * 4) for slot in range(SLOTS_PER_GROUP)
)
ENCOUNTER_SLOT_OFFSETS: tuple[int, ...] = tuple(
    SLOT_GROUPS_OFFSET + (group * SLOTS_PER_GROUP * 4) + (slot * 4)
    for group in range(SLOT_GROUP_COUNT)
    for slot in range(SLOTS_PER_GROUP)
) + tuple(ADDITIONAL_SOS_OFFSET + (i * 4) for i in range(ADDITIONAL_SOS_COUNT))
PRIMARY_SLOT_OFFSET_SET: frozenset[int] = frozenset(PRIMARY_SLOT_OFFSETS)

# A group-0 slot must have at least this appearance rate (out of the 100
# that a table's `Rates[10]` sum to) to be considered a "common" slot that
# the Guaranteed Deal prefers to place its one-and-only copy of a species
# into. Slots below this are still perfectly valid encounters, they are
# just a miserable place to strand the single guaranteed copy of a species
# the player is required to catch.
DEAL_PREFERRED_MIN_SLOT_RATE = 10

# Ultra Sun/Ultra Moon's National Dex tops out at #807 (Zeraora).
DEFAULT_MAX_SPECIES_ID = 807

# Legendary / Sub-Legendary / Mythical / Ultra Beast species IDs (1..807).
# `build_species_map`'s permutation has no knowledge of "which species are
# safe to place in an ordinary wild grass/cave slot" - without this
# exclusion set, a totally ordinary source species (e.g. a Route 1 bug)
# could get remapped onto e.g. Cosmog/Solgaleo/Necrozma/an Ultra Beast, all
# of which are LEGITIMATE members of range 1..807 as far as the permutation
# is concerned. On the real 3DS engine this is fatal, not just thematically
# odd: these species have no "wandering wild Pokemon" overworld actor/model
# variant baked into the ROM (vanilla only ever spawns them via scripted
# static encounters, which use a completely different loading path), so the
# very first zone load that tries to pre-render its wandering-Pokemon pool
# dereferences a null asset pointer and the game hangs/`Break`s - this
# reproduced exactly the "unmapped Read16 @ 0x0000000A" / Cosmog-cutscene
# crash reported after enabling *only* `randomize_encounters` with no other
# randomizer active, which pinned the bug down to this exact permutation.
# Species in this set are still valid keys in `species_map` (they map to
# themselves, same as before) - they are simply never eligible to be
# SHUFFLED IN as a replacement for some other, ordinary wild species.
# IDs cross-checked directly against PKHeX's own
# `PKHeX.Core/Legality/Tables/SpeciesCategory.cs`
# (IsLegendary/IsSubLegendary/IsMythical/IsUltraBeast), restricted to the
# subset that exists at or below species #807 (USUM's National Dex cutoff -
# anything from later generations, e.g. Paradox Pokemon, cannot appear here
# at all and is intentionally omitted).
LEGENDARY_MYTHICAL_ULTRABEAST_IDS = frozenset({
    144, 145, 146,            # Articuno, Zapdos, Moltres
    150, 151,                 # Mewtwo, Mew
    243, 244, 245,            # Raikou, Entei, Suicune
    249, 250, 251,            # Lugia, Ho-Oh, Celebi
    377, 378, 379, 380, 381,  # Regirock, Regice, Registeel, Latias, Latios
    382, 383, 384,            # Kyogre, Groudon, Rayquaza
    385, 386,                 # Jirachi, Deoxys
    480, 481, 482,            # Uxie, Mesprit, Azelf
    483, 484,                 # Dialga, Palkia
    485, 486, 487, 488,       # Heatran, Regigigas, Giratina, Cresselia
    489, 490, 491, 492, 493, 494,  # Phione, Manaphy, Darkrai, Shaymin, Arceus, Victini
    638, 639, 640,            # Cobalion, Terrakion, Virizion
    641, 642, 645,            # Tornadus, Thundurus, Landorus
    643, 644, 646,            # Reshiram, Zekrom, Kyurem
    647, 648, 649,            # Keldeo, Meloetta, Genesect
    716, 717, 718,            # Xerneas, Yveltal, Zygarde
    719, 720, 721,            # Diancie, Hoopa, Volcanion
    772, 773,                 # Type: Null, Silvally
    785, 786, 787, 788,       # Tapu Koko, Tapu Lele, Tapu Bulu, Tapu Fini
    789, 790, 791, 792,       # Cosmog, Cosmoem, Solgaleo, Lunala
    793, 794, 795, 796, 797, 798, 799,  # Nihilego..Guzzlord (Ultra Beasts)
    800,                      # Necrozma
    801, 802,                 # Magearna, Marshadow
    803, 804, 805, 806,       # Poipole, Naganadel, Stakataka, Blacephalon (Ultra Beasts)
    807,                      # Zeraora
})

# ---------------------------------------------------------------------------
# game_version resolution (GARCReference.cs: encdata = 082 -> a/0/8/2 for
# Ultra Sun, encdata = 083 -> a/0/8/3 for Ultra Moon)
# ---------------------------------------------------------------------------
#
# Version-specific indices live in rom_profiles; callers use the resolvers
# here so Option objects, integers and strings follow the same validation.

GAME_VERSION_ULTRA_SUN = "ultra_sun"
GAME_VERSION_ULTRA_MOON = "ultra_moon"

GARC_INDEX_ENCDATA_ULTRA_SUN = ROM_PROFILES[GAME_VERSION_ULTRA_SUN].encdata_index
GARC_INDEX_ENCDATA_ULTRA_MOON = ROM_PROFILES[GAME_VERSION_ULTRA_MOON].encdata_index
ROUTE_1_AREA_INDICES_USUM = frozenset({0, 1, 3})


def resolve_game_version(game_version: object) -> str:
    """
    Normalizes whatever form `game_version` arrives in into the canonical
    string "ultra_sun" or "ultra_moon" - never silently guesses, and
    raises a clear, immediate error for anything it doesn't recognize
    (matching options.py's GameVersion Choice: option_ultra_sun=0,
    option_ultra_moon=1) instead of quietly falling back to a default and
    patching the wrong version's GARC.

    Accepts:
      * an Archipelago Options.Choice instance itself (uses its
        `.current_key` string property, e.g. world.options.game_version)
      * a raw int 0 or 1 (a Choice option's own `.value`, e.g. from
        world.options.game_version.value, or from ctx.slot_data[...]
        which stores that same raw int)
      * a raw string, case/space/dash/underscore-insensitive - any of
        "ultra_sun", "UltraSun", "Ultra Sun", "ultra-sun", "sun", etc.
        (covers ctx.slot_data values re-serialized through JSON/the
        network layer, which always come back as plain strings there)
    """
    # Unwrap an Options.Choice instance (or anything else exposing this
    # same real Archipelago Option API) down to its raw value first.
    if hasattr(game_version, "current_key"):
        game_version = game_version.current_key
    elif hasattr(game_version, "value"):
        game_version = game_version.value

    if isinstance(game_version, bool):
        raise ValueError(f"game_version resolved to a bool ({game_version!r}) - expected an int or string.")
    if isinstance(game_version, int):
        if game_version == 0:
            return GAME_VERSION_ULTRA_SUN
        if game_version == 1:
            return GAME_VERSION_ULTRA_MOON
        raise ValueError(
            f"Unknown game_version index {game_version!r} - expected 0 (Ultra Sun) or 1 (Ultra Moon)."
        )
    if isinstance(game_version, str):
        normalized = game_version.strip().lower().replace(" ", "_").replace("-", "_")
        if normalized in ("ultra_sun", "ultrasun", "sun"):
            return GAME_VERSION_ULTRA_SUN
        if normalized in ("ultra_moon", "ultramoon", "moon"):
            return GAME_VERSION_ULTRA_MOON
        raise ValueError(
            f"Unknown game_version string {game_version!r} - expected 'ultra_sun' or 'ultra_moon'."
        )
    raise TypeError(f"Unsupported game_version type {type(game_version).__name__!r}: {game_version!r}")


def resolve_encdata_garc_index(game_version: object) -> int:
    """Returns 82 (a/0/8/2, Ultra Sun) or 83 (a/0/8/3, Ultra Moon) - see resolve_game_version()."""
    resolved = resolve_game_version(game_version)
    return GARC_INDEX_ENCDATA_ULTRA_MOON if resolved == GAME_VERSION_ULTRA_MOON else GARC_INDEX_ENCDATA_ULTRA_SUN


def resolve_encdata_romfs_relpath(game_version: object) -> Path:
    """Returns the real romfs-relative Path ('a/0/8/2' or 'a/0/8/3') for this game_version."""
    index = resolve_encdata_garc_index(game_version)
    a, b, c = index // 100 % 10, index // 10 % 10, index % 10
    return Path("a", str(a), str(b), str(c))


# ---------------------------------------------------------------------------
# Encounter7 / EncounterTable helpers
# ---------------------------------------------------------------------------

def _decode_encounter7(raw: int) -> tuple[int, int]:
    species = raw & SPECIES_MASK
    forme = (raw >> FORME_SHIFT) & FORME_MASK
    return species, forme


def _encode_encounter7(species: int, forme: int) -> int:
    return (species & SPECIES_MASK) | ((forme & FORME_MASK) << FORME_SHIFT)


def _lookup(resolver: dict[int, int] | "DexsanityDealAssigner", species: int, primary: bool = False) -> int:
    """
    `resolver` is either a plain 1:1 permutation `dict` (the normal
    `species_map` - callers `[]`-index it directly), or a
    `DexsanityDealAssigner` (callable - see its own docstring for why it
    can't be a simple dict: the same old species must be able to resolve
    to a *different* new species in two different slots). Dicts aren't
    callable, so `callable(resolver)` cleanly distinguishes the two
    without needing an explicit isinstance check on every call site.

    `primary` marks this slot as a slot-group-0 (directly walkable) slot -
    see PRIMARY_SLOT_OFFSETS. The dict path ignores it entirely; the
    Guaranteed Deal only ever hands out its non-repeating guaranteed
    species to primary slots.
    """
    return resolver(species, primary=primary) if callable(resolver) else resolver[species]


def randomize_encounter_table(table: bytearray, species_map: dict[int, int] | "DexsanityDealAssigner") -> int:
    """
    Randomizes every non-zero Species value inside one 0x164-byte
    EncounterTable in-place - all 8 slot-groups x 10 slots plus the 6
    additional weather-SOS slots, visited in ENCOUNTER_SLOT_OFFSETS order.
    Returns the number of slots that were changed.
    """
    assert len(table) == ENCOUNTER_TABLE_SIZE

    changed = 0
    for ofs in ENCOUNTER_SLOT_OFFSETS:
        (raw,) = struct.unpack_from("<I", table, ofs)
        species, forme = _decode_encounter7(raw)
        if species == 0:
            continue  # "no encounter" slot - leave untouched
        new_species = _lookup(species_map, species, primary=ofs in PRIMARY_SLOT_OFFSET_SET)
        new_raw = _encode_encounter7(new_species, forme if new_species == species else 0)
        struct.pack_into("<I", table, ofs, new_raw)
        changed += 1

    return changed


def randomize_area_tables_subfile(
    data: bytes,
    species_map: dict[int, int] | "DexsanityDealAssigner",
    standardize_rates: bool = False,
    min_percent: int = 20,
    area_index: int | None = None,
) -> tuple[bytes, int, int]:
    """
    Randomizes every Day/Night EncounterTable inside one Mini-packed "EA"
    GARC subfile. When `standardize_rates` is on, also flattens each
    table's group-0 (base grass/cave) slots so every distinct species in
    that patch has at least `min_percent`% appearance odds (see
    `flatten_group0` below).
    Returns (new_subfile_bytes, slots_changed, slots_flattened).

    Raises ValueError if `data` is non-empty but doesn't start with the
    expected Mini "EA" identifier - callers only ever pass non-empty
    `data` here (an empty subfile means "this area has no wild encounter
    tables at all" and is already filtered out before this call), so a
    non-empty subfile that fails to unpack means the wrong encdata GARC
    (wrong game_version, or a corrupt/non-USUM RomFS dump) was loaded.
    Previously this was silently treated the same as "no tables in this
    area" and returned (data, 0, 0), which is exactly how a whole-GARC
    version mismatch could quietly produce "randomized 0 wild encounter
    slots" with no error at all.
    """
    tables = garc_lib.mini_unpack(data, MINI_IDENT)
    if len(data) < 4 or data[0:2] != MINI_IDENT:
        area_desc = f"area index {area_index}" if area_index is not None else "this area"
        raise ValueError(
            f"Encounter-tables subfile for {area_desc} does not start with the expected Mini "
            f"{MINI_IDENT!r} identifier (got {len(data)} bytes starting with {data[:4]!r}). "
            "This almost always means the wrong encdata GARC was loaded for the selected "
            "game_version (Ultra Sun uses a/0/8/2, Ultra Moon uses a/0/8/3 - see "
            "resolve_encdata_garc_index()), or the configured romfs_root isn't a clean/complete "
            "Ultra Sun/Ultra Moon RomFS dump."
        )
    if not any(len(t) > 0 for t in tables):
        return data, 0, 0  # Unpacked fine, but this area genuinely has no table content - not an error.

    total_changed = 0
    total_flattened = 0
    new_tables: list[bytes] = []
    for table_blob in tables:
        if len(table_blob) < TABLE_MIN_SIZE:
            # Not a table we understand (e.g. an empty placeholder) - keep as-is.
            new_tables.append(table_blob)
            continue

        night_end = TABLE_HEADER_SIZE + TABLE_DAY_SIZE + TABLE_NIGHT_SIZE
        header = table_blob[:TABLE_HEADER_SIZE]
        day = bytearray(table_blob[TABLE_HEADER_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE])
        night = bytearray(table_blob[TABLE_HEADER_SIZE + TABLE_DAY_SIZE:night_end])
        # Trailing bytes past the meaningful Night portion (see module
        # docstring) - carried through untouched, whatever their length.
        tail = table_blob[night_end:]

        total_changed += randomize_encounter_table(day, species_map)
        total_changed += randomize_encounter_table(night, species_map)

        if standardize_rates:
            total_flattened += flatten_group0(day, min_percent)
            total_flattened += flatten_group0(night, min_percent)

        new_tables.append(bytes(header) + bytes(day) + bytes(night) + tail)

    return garc_lib.mini_pack(new_tables, MINI_IDENT), total_changed, total_flattened


# ---------------------------------------------------------------------------
# Encounter rate flattening (`standardize_encounter_rates` option)
# ---------------------------------------------------------------------------
#
# Only slot-group 0 (the base grass/cave/rock-smash slots, see
# EncounterTable.cs's layout comment above) is ever touched here - groups
# 1-7 are SOS-ally/weather-chain slots that only ever appear *after* a
# first, group-0 encounter has already happened, so equalizing their odds
# doesn't change what species a player can first find in a given spot; the
# real, per-ROM `Rates[10]` byte values are never modified by this script,
# only *which* already-remapped species occupies which of the 10 group-0
# slots. Because a single EncounterTable only has 10 slots summing to
# 100%, it is mathematically impossible to guarantee every distinct
# species reaches 20% if a table has more than 5 distinct species in its
# group-0 slots; this is a documented, unavoidable limitation of the real
# 10-slot format, not a bug - `_redistribute_group0_slots` makes a
# best-effort pass and stops once no further improvement is possible.

def _decode_group0(table: bytearray) -> tuple[list[int], list[int]]:
    """Returns (species_per_slot, forme_per_slot) for the 10 group-0 slots."""
    species_list: list[int] = []
    forme_list: list[int] = []
    for slot in range(SLOTS_PER_GROUP):
        ofs = SLOT_GROUPS_OFFSET + (slot * 4)
        (raw,) = struct.unpack_from("<I", table, ofs)
        species, forme = _decode_encounter7(raw)
        species_list.append(species)
        forme_list.append(forme)
    return species_list, forme_list


def _encode_group0(table: bytearray, species_list: list[int], forme_list: list[int]) -> None:
    for slot in range(SLOTS_PER_GROUP):
        ofs = SLOT_GROUPS_OFFSET + (slot * 4)
        raw = _encode_encounter7(species_list[slot], forme_list[slot])
        struct.pack_into("<I", table, ofs, raw)


def _group0_rates(table: bytearray) -> list[int]:
    return list(table[2:2 + RATES_COUNT])


def _redistribute_group0_slots(
    species_list: list[int], rates: list[int], min_percent: int = 20
) -> int:
    """
    Mutates `species_list` in place so that every distinct *nonzero*
    species reaches at least `min_percent` total weight (summed `rates`
    across every slot assigned to it), by copying an already-present
    species into slots stolen from whichever other species currently has
    the most weight to spare. Never changes `rates` itself - only which
    species occupies which slot index. "No encounter" (species == 0)
    slots are always left untouched. Returns the number of slots
    reassigned.
    """
    active_indices = [i for i, s in enumerate(species_list) if s != 0]
    if len(active_indices) <= 1:
        return 0  # Nothing to redistribute with 0 or 1 real species present.

    changed = 0
    # Each successful iteration reassigns exactly one slot, so bounding the
    # loop by the number of active slots guarantees termination even in
    # pathological inputs.
    for _ in range(len(active_indices)):
        weights: dict[int, int] = {}
        for i in active_indices:
            weights[species_list[i]] = weights.get(species_list[i], 0) + rates[i]

        distinct = sorted(weights.items(), key=lambda kv: kv[1])
        weakest_species, weakest_weight = distinct[0]
        if weakest_weight >= min_percent or len(distinct) <= 1:
            break  # Everyone already meets the bar (or only one species left).

        # Find the best donor: the highest-weight *other* species that has
        # a slot it can give up without either disappearing entirely or
        # (preferably) dropping below min_percent itself.
        chosen_slot = None
        for donor_species, donor_weight in reversed(distinct):
            if donor_species == weakest_species:
                continue
            donor_slots = sorted(
                (i for i in active_indices if species_list[i] == donor_species), key=lambda i: rates[i]
            )
            if len(donor_slots) <= 1:
                continue  # Would erase this species from the table entirely - skip it.
            # Prefer the smallest-rate slot that keeps the donor >= min_percent;
            # otherwise still take its smallest-rate slot rather than give up.
            preferred = next((i for i in donor_slots if donor_weight - rates[i] >= min_percent), donor_slots[0])
            chosen_slot = preferred
            break

        if chosen_slot is None:
            break  # No safe donor exists - stop (documented >5-species limitation).

        species_list[chosen_slot] = weakest_species
        changed += 1

    return changed


def flatten_group0(table: bytearray, min_percent: int = 20) -> int:
    """
    Flattens one Day or Night EncounterTable's group-0 slots in place.
    Returns the number of slots reassigned.
    """
    species_list, forme_list = _decode_group0(table)
    rates = _group0_rates(table)
    changed = _redistribute_group0_slots(species_list, rates, min_percent)
    if changed:
        _encode_group0(table, species_list, forme_list)
    return changed


# ---------------------------------------------------------------------------
# Dexsanity species-injection ("guarantee every species a wild slot")
# ---------------------------------------------------------------------------
# NOTE: superseded by `DexsanityDealAssigner` above, which now runs for
# the *whole* encounter pass whenever `guarantee_dexsanity=True` is
# passed to `randomize_encdata_garc` - species coverage is guaranteed by
# construction (every species is dealt a slot before any repeats) rather
# than by this best-effort post-hoc injection into an already-completed
# permutation. The functions below are kept as-is (still fully functional,
# still covered by the same test pattern used elsewhere in this module)
# for reference and in case a future mode wants best-effort injection on
# top of a plain permutation instead of the full Deal algorithm.
#
# `species_map` (see build_species_map above) is a strict 1:1 permutation
# over every species ID 1..max_species_id - but `randomize_encounter_table`
# only ever *looks up* species_map[X] for species X that already occupy a
# real vanilla wild slot somewhere in the ROM. Species with zero vanilla
# wild presence (starters, trade evolutions, Legendaries/Mythicals, etc.)
# can therefore never be placed by the permutation alone, no matter how
# many slots exist. This section adds a deliberate, documented second pass
# that forces every species missing from the permutation's output into at
# least one real, high-probability (>= min_percent) Day-table slot
# somewhere in Alola, so Dexsanity is always fully completable via wild
# encounters. This intentionally breaks strict permutation purity (a
# species may end up appearing both from natural remapping AND from this
# forced injection) - that tradeoff is the whole point of the feature.

def collect_present_species(files: list[bytes]) -> set[int]:
    """
    Scans every area's already-(re)mapped encounter-tables subfile and
    returns the set of every distinct nonzero species value present
    anywhere (group-0 + SOS slots, Day + Night, every area).
    """
    present: set[int] = set()
    num_areas = len(files) // ENCOUNTER_AREA_STRIDE
    for area_index in range(num_areas):
        file_number = ENCOUNTER_TABLES_SUBFILE_OFFSET + (ENCOUNTER_AREA_STRIDE * area_index)
        if file_number >= len(files):
            continue
        subfile = files[file_number]
        if not subfile:
            continue
        tables = garc_lib.mini_unpack(subfile, MINI_IDENT)
        for table_blob in tables:
            if len(table_blob) < TABLE_MIN_SIZE:
                continue
            day = table_blob[TABLE_HEADER_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE]
            night = table_blob[TABLE_HEADER_SIZE + TABLE_DAY_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE + TABLE_NIGHT_SIZE]
            for table in (day, night):
                for group in range(SLOT_GROUP_COUNT):
                    group_offset = SLOT_GROUPS_OFFSET + (group * SLOTS_PER_GROUP * 4)
                    for slot in range(SLOTS_PER_GROUP):
                        (raw,) = struct.unpack_from("<I", table, group_offset + (slot * 4))
                        species, _forme = _decode_encounter7(raw)
                        if species:
                            present.add(species)
                for i in range(ADDITIONAL_SOS_COUNT):
                    (raw,) = struct.unpack_from("<I", table, ADDITIONAL_SOS_OFFSET + (i * 4))
                    species, _forme = _decode_encounter7(raw)
                    if species:
                        present.add(species)
    return present


def _find_day_tables(subfile: bytes) -> list[tuple[int, bytes]] | None:
    """Returns [(table_index, day_table_bytes)] for every real table blob in this subfile."""
    tables = garc_lib.mini_unpack(subfile, MINI_IDENT)
    if not tables:
        return None
    result = []
    for i, table_blob in enumerate(tables):
        if len(table_blob) < TABLE_MIN_SIZE:
            continue
        day = table_blob[TABLE_HEADER_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE]
        result.append((i, day))
    return result or None


def inject_species_into_table(day_table: bytearray, target_species: int, min_percent: int = 20) -> bool:
    """
    Forces `target_species` into this Day table's group-0 slots if it
    isn't already present, then re-flattens so it (and everything else)
    reaches at least `min_percent`. Returns True if the table was changed,
    False if either the species was already present, or the table has no
    safe slot to give up.

    A slot is only ever "stolen" if doing so doesn't erase some other
    species from the table entirely: first choice is a genuinely empty
    ("no encounter", species == 0) slot (adds the new species without
    reducing anyone else's presence at all); second choice is a slot
    that's already redundant (some other species occupies >1 of the 10
    slots - common after `flatten_group0` has run, or in a low-diversity
    vanilla patch). If neither exists (the table already has 10 distinct
    real species, one per slot), this deliberately refuses to inject
    here and returns False so the caller can try a different table
    instead of silently evicting an already-guaranteed species.
    """
    species_list, forme_list = _decode_group0(day_table)
    if target_species in species_list:
        return False  # Already present here - nothing to inject.

    counts: dict[int, int] = {}
    for s in species_list:
        if s != 0:
            counts[s] = counts.get(s, 0) + 1

    rates = _group0_rates(day_table)
    empty_slots = [i for i, s in enumerate(species_list) if s == 0]
    redundant_slots = [i for i, s in enumerate(species_list) if s != 0 and counts[s] > 1]

    if empty_slots:
        chosen_slot = empty_slots[0]
    elif redundant_slots:
        chosen_slot = min(redundant_slots, key=lambda i: rates[i])
    else:
        return False  # Every slot holds a unique species - refuse to evict one.

    species_list[chosen_slot] = target_species
    forme_list[chosen_slot] = 0
    _redistribute_group0_slots(species_list, rates, min_percent)
    _encode_group0(day_table, species_list, forme_list)
    return True


def guarantee_species_placement(
    files: list[bytes], max_species_id: int, seed: int, min_percent: int = 20
) -> tuple[list[bytes], int]:
    """
    Ensures every species ID 1..max_species_id has at least one real,
    high-probability (>= min_percent) Day-table wild slot somewhere among
    `files` (only the Day table of one area is targeted per species - see
    module docstring above). Returns (new_files_list, species_injected_count).

    Missing species are spread evenly across every valid Day-table
    candidate (a shuffled round-robin, not pure random choice-with-
    replacement) so no single table is asked to absorb more species than
    its 10 real slots can hold; if a candidate table has no safe slot left
    (see `inject_species_into_table`), the next candidate in rotation is
    tried instead. On a real ROM there are always far more candidate
    tables than there are species missing from the wild pool, so in
    practice every species gets placed; species that still can't be
    placed after trying every candidate table once are left as a
    documented best-effort gap rather than evicting an already-placed
    species to make room.
    """
    files = list(files)
    present = collect_present_species(files)
    missing = sorted(s for s in range(1, max_species_id + 1) if s not in present)
    if not missing:
        return files, 0

    # Build the list of (file_number, table_index) candidate injection
    # targets once, up front, from the current (already-remapped) files.
    candidates: list[tuple[int, int]] = []
    num_areas = len(files) // ENCOUNTER_AREA_STRIDE
    for area_index in range(num_areas):
        file_number = ENCOUNTER_TABLES_SUBFILE_OFFSET + (ENCOUNTER_AREA_STRIDE * area_index)
        if file_number >= len(files) or not files[file_number]:
            continue
        day_tables = _find_day_tables(files[file_number])
        if day_tables:
            candidates.extend((file_number, table_index) for table_index, _day in day_tables)

    if not candidates:
        return files, 0  # No valid injection target exists at all (shouldn't happen on a real ROM).

    rng = random.Random(seed ^ 0x44585300)  # "DXS\0" salt - keeps this independent of the main species_map RNG stream.
    rng.shuffle(candidates)
    injected = 0

    # Cache the unpacked Mini tables per touched subfile so repeated
    # injections into the same area don't repeatedly re-encode from scratch.
    unpacked_cache: dict[int, list[bytes]] = {}

    def _get_day_night(file_number: int, table_index: int) -> tuple[bytes, bytearray, bytes]:
        tables = unpacked_cache.get(file_number)
        if tables is None:
            tables = garc_lib.mini_unpack(files[file_number], MINI_IDENT)
            unpacked_cache[file_number] = tables
        table_blob = tables[table_index]
        header = table_blob[:TABLE_HEADER_SIZE]
        day = bytearray(table_blob[TABLE_HEADER_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE])
        # Only Day is ever mutated by `inject_species_into_table` - keep
        # everything after it (Night's meaningful bytes *and* its trailing
        # padding, see module docstring) as one untouched blob so it's
        # never accidentally truncated on reconstruction below.
        rest = table_blob[TABLE_HEADER_SIZE + TABLE_DAY_SIZE:]
        return header, day, rest

    num_candidates = len(candidates)
    for i, species in enumerate(missing):
        placed = False
        # Start at an evenly-spread offset for this species, then linearly
        # probe forward through every other candidate if that one has no
        # safe slot, wrapping around at most once.
        start = (i * max(1, num_candidates // max(1, len(missing)))) % num_candidates
        for probe in range(num_candidates):
            file_number, table_index = candidates[(start + probe) % num_candidates]
            header, day, rest = _get_day_night(file_number, table_index)
            if inject_species_into_table(day, species, min_percent):
                unpacked_cache[file_number][table_index] = bytes(header) + bytes(day) + rest
                injected += 1
                placed = True
                break
        # If `placed` is False here, every candidate table already had 10
        # distinct real species and refused to evict one - documented
        # best-effort gap; this species simply keeps zero wild presence.

    for file_number, tables in unpacked_cache.items():
        files[file_number] = garc_lib.mini_pack(tables, MINI_IDENT)

    return files, injected


# ---------------------------------------------------------------------------
# Species permutation (shared with the upcoming Trainer / Item scripts)
# ---------------------------------------------------------------------------

class DexsanityDealAssigner:
    """
    The "Guaranteed Deal" Dexsanity algorithm.

    Build one mutable list of every valid species ID `1..max_species_id`
    minus `excluded`, shuffle it once, then `.pop()` one species out of it
    for individual *percentage slots* (never whole tables) as the encounter
    pass walks every Route/Cave/Water/Fishing table in the game. Every
    species in that shuffled pool lands in a real, walkable slot before any
    species is allowed to repeat; once the pool is empty every remaining
    slot in the game is filled with a purely random species drawn *with*
    replacement from the same valid pool. That is what makes 100% of the
    Dex encounterable by construction.

    Two structural details make the difference between "technically
    present in the ROM" and "actually catchable", and both are driven by
    the read-only `scan_encdata_slots()` pre-pass:

    1. **Spread, not front-loading.** A naive `.pop()`-per-slot in file
       order dumps the entire shuffled pool into the first two or three
       map areas the GARC happens to store first, because a real USUM
       `encdata` GARC has tens of thousands of slots versus only ~700
       eligible species. Instead, the pre-pass counts the eligible slots
       first, then `_guaranteed_slots` is a random sample of that many
       global slot indices spanning the *whole game*, so the guaranteed
       copies are scattered across every island.

    2. **Walkable slots only.** Guaranteed species are only ever dealt to
       slot-group 0 (`primary=True`, see PRIMARY_SLOT_OFFSETS) - the base
       grass/cave/surf/fishing slots. SOS-ally and weather-chain slots can
       only appear once a battle is already in progress, so a species
       stranded there is not realistically obtainable. Where enough
       candidates exist the sample is further restricted to slots whose
       own appearance rate is >= `preferred_min_rate`, so the single
       guaranteed copy of a species does not land in a 1% slot.

    Callable directly (`assigner(old_species, primary=...)`) so it is a
    drop-in replacement for a plain `species_map` dict wherever
    `_lookup()` is used - `old_species` is accepted only for interface
    compatibility with the dict path and is otherwise ignored, since the
    whole point is to break the old-species -> new-species dependency.
    """

    def __init__(
        self,
        seed: int,
        max_species_id: int,
        excluded: set[int] | frozenset[int],
        primary_slot_rates: list[int] | None = None,
        preferred_min_rate: int = DEAL_PREFERRED_MIN_SLOT_RATE,
    ) -> None:
        self.pool: list[int] = [s for s in range(1, max_species_id + 1) if s not in excluded]
        rng = random.Random(f"{seed}:dexsanity_deal")
        self._deal: list[int] = list(self.pool)
        rng.shuffle(self._deal)
        self._rng = rng

        self.dealt_count = 0
        self.fallback_count = 0
        self.primary_slot_total = len(primary_slot_rates) if primary_slot_rates is not None else 0
        self._primary_index = 0
        self._guaranteed_slots = self._choose_guaranteed_slots(primary_slot_rates, preferred_min_rate)

    def _choose_guaranteed_slots(
        self, primary_slot_rates: list[int] | None, preferred_min_rate: int
    ) -> set[int] | None:
        """
        Picks which global primary-slot indices receive a guaranteed
        (non-repeating) species. Returns None to mean "no pre-pass data
        available - deal sequentially into every primary slot until the
        pool runs dry", which is still correct, just front-loaded.
        """
        if primary_slot_rates is None:
            return None

        needed = len(self._deal)
        if len(primary_slot_rates) < needed:
            # Fewer walkable slots than species: every primary slot has to
            # take a guaranteed species and some species still miss out.
            # Sequential dealing places as many as physically fit.
            return None

        valid = [i for i, rate in enumerate(primary_slot_rates) if rate >= 0]
        common = [i for i in valid if primary_slot_rates[i] >= preferred_min_rate]
        candidates = common if len(common) >= needed else valid
        if len(candidates) < needed:
            return None
        return set(self._rng.sample(candidates, needed))

    @property
    def undealt_count(self) -> int:
        """Species still left in the guarantee pool (0 on any real encdata GARC)."""
        return len(self._deal)

    def __call__(self, _old_species: int, primary: bool = False) -> int:
        if primary:
            index = self._primary_index
            self._primary_index += 1
            is_guaranteed = self._guaranteed_slots is None or index in self._guaranteed_slots
            if self._deal and is_guaranteed:
                self.dealt_count += 1
                return self._deal.pop()

        self.fallback_count += 1
        return self._rng.choice(self.pool)


class EarlyGameSafetyResolver:
    """Advance the normal resolver while forcing a curated Route 1 species."""

    def __init__(self, resolver, seed: int, pool: tuple[int, ...]):
        self.resolver = resolver
        self.rng = random.Random(f"{seed}:route1_safety")
        self.pool = pool

    def __call__(self, old_species: int, primary: bool = False) -> int:
        _lookup(self.resolver, old_species, primary=primary)
        return self.rng.choice(self.pool)


def scan_encdata_slots(
    files: list[bytes],
    excluded_guarantee_areas: frozenset[int] = frozenset(),
) -> tuple[int, list[int]]:
    """
    Read-only pre-pass over an unpacked encdata GARC's subfile list.

    Returns `(total_slots, primary_slot_rates)`:
      * `total_slots` - every non-zero encounter slot in the game
        (all 8 slot-groups + weather SOS, Day + Night, every area).
      * `primary_slot_rates` - the table `Rates[N]` byte of every
        non-zero slot-group-0 slot, in the exact order
        `randomize_encdata_garc()` will visit them, so index N of this
        list is global primary slot N during the real write pass.

    Both traversals iterate areas ascending, tables in Mini order, Day
    before Night, and offsets in ENCOUNTER_SLOT_OFFSETS order - that
    shared ordering is what lets `DexsanityDealAssigner` decide which
    slots get guaranteed species before a single byte is written.
    """
    total_slots = 0
    primary_slot_rates: list[int] = []

    num_areas = len(files) // ENCOUNTER_AREA_STRIDE
    for area_index in range(num_areas):
        file_number = ENCOUNTER_TABLES_SUBFILE_OFFSET + (ENCOUNTER_AREA_STRIDE * area_index)
        if file_number >= len(files):
            continue
        subfile = files[file_number]
        if not subfile or len(subfile) < 4 or subfile[0:2] != MINI_IDENT:
            continue

        for table_blob in garc_lib.mini_unpack(subfile, MINI_IDENT):
            if len(table_blob) < TABLE_MIN_SIZE:
                continue
            day = table_blob[TABLE_HEADER_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE]
            night = table_blob[
                TABLE_HEADER_SIZE + TABLE_DAY_SIZE:TABLE_HEADER_SIZE + TABLE_DAY_SIZE + TABLE_NIGHT_SIZE
            ]
            for table in (day, night):
                rates = table[2:2 + RATES_COUNT]
                for ofs in ENCOUNTER_SLOT_OFFSETS:
                    (raw,) = struct.unpack_from("<I", table, ofs)
                    if (raw & SPECIES_MASK) == 0:
                        continue
                    total_slots += 1
                    if ofs in PRIMARY_SLOT_OFFSET_SET:
                        rate = rates[(ofs - SLOT_GROUPS_OFFSET) // 4]
                        primary_slot_rates.append(-1 if area_index in excluded_guarantee_areas else rate)

    return total_slots, primary_slot_rates


def build_species_map(seed: int, max_species_id: int, excluded: set[int]) -> dict[int, int]:
    """
    Builds a deterministic 1:1 permutation of species IDs 1..max_species_id.
    Species in `excluded` map to themselves (e.g. to keep certain
    legendaries/mythicals out of the wild encounter pool).
    """
    rng = random.Random(seed)
    pool = [s for s in range(1, max_species_id + 1) if s not in excluded]
    shuffled = pool[:]
    rng.shuffle(shuffled)

    species_map = {s: s for s in excluded}
    species_map.update(dict(zip(pool, shuffled)))
    species_map[0] = 0  # 0 always means "no encounter" - never remap it.
    return species_map


def species_bst(species: int) -> int:
    from .totem_randomizer import SPECIES_BST

    return SPECIES_BST[species - 1] if 1 <= species <= len(SPECIES_BST) else 0


def build_bst_species_map(
    seed, max_species_id: int, excluded: set[int] | frozenset[int], tolerance_percent: int = 10,
) -> dict[int, int]:
    """
    Map every species to a random species with a similar base stat total.

    The window starts at +/- ``tolerance_percent`` of the original BST and
    widens until at least five candidates exist, so every species always
    resolves. Excluded species map to themselves and are never targets.
    """
    rng = random.Random(f"{seed}:bst_map")
    pool = [s for s in range(1, max_species_id + 1) if s not in excluded]
    species_map: dict[int, int] = {s: s for s in excluded}
    species_map[0] = 0
    for species in range(1, max_species_id + 1):
        if species in excluded:
            continue
        bst = species_bst(species)
        window = max(1, bst * tolerance_percent // 100)
        while True:
            candidates = [s for s in pool if abs(species_bst(s) - bst) <= window and s != species]
            if len(candidates) >= 5 or window > 800:
                break
            window *= 2
        species_map[species] = rng.choice(candidates or pool)
    return species_map


class AreaOneToOneResolver:
    """
    Per-area 1:1 replacement: within one map area every distinct vanilla
    species becomes one distinct random species, so an area keeps the same
    number of distinct encounters it had in vanilla.
    """

    def __init__(self, seed, area_index: int, max_species_id: int, excluded: set[int] | frozenset[int]):
        self._rng = random.Random(f"{seed}:area:{area_index}")
        self._pool = [s for s in range(1, max_species_id + 1) if s not in excluded]
        self._excluded = excluded
        self._mapping: dict[int, int] = {}

    def __call__(self, species: int, primary: bool = False) -> int:
        if species in self._excluded:
            return species
        if species not in self._mapping:
            used = set(self._mapping.values())
            choice = self._rng.choice(self._pool)
            while choice in used and len(used) < len(self._pool):
                choice = self._rng.choice(self._pool)
            self._mapping[species] = choice
        return self._mapping[species]


def load_species_map(path: Path) -> dict[int, int]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {int(k): int(v) for k, v in raw.items()}


def save_species_map(path: Path, species_map: dict[int, int]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in sorted(species_map.items())}, f, indent=2)


# ---------------------------------------------------------------------------
# Top-level GARC randomization
# ---------------------------------------------------------------------------

def randomize_encdata_garc(
    garc: garc_lib.GARC,
    species_map: dict[int, int],
    standardize_rates: bool = False,
    guarantee_dexsanity: bool = False,
    max_species_id: int = DEFAULT_MAX_SPECIES_ID,
    seed: int = 0,
    min_percent: int = 20,
    excluded: set[int] | frozenset[int] | None = None,
    early_game_safety: bool = False,
    early_game_species: tuple[int, ...] = (),
    area_resolver_factory=None,
) -> tuple[list[bytes], int, int, int]:
    """
    Walks every map area's encounter-tables subfile inside an unpacked
    "encdata" GARC and randomizes its wild encounter species.

    `standardize_rates` (the `standardize_encounter_rates` option) flattens
    every table's group-0 slots so no species is stuck at a rare 1%/5%
    slot (see `flatten_group0`).

    `guarantee_dexsanity` switches the ENTIRE encounter pass from the
    normal 1:1 `species_map` permutation over to the "Guaranteed Deal"
    algorithm (see `DexsanityDealAssigner`): individual percentage slots -
    not whole tables - are dealt species one at a time from a single
    shuffled, non-repeating pool of every valid species `1..max_species_id`
    (minus `excluded`), spread across walkable slot-group-0 slots in every
    area of the game, before any species is allowed to repeat. Once that
    pool is exhausted every remaining slot in the game takes a purely
    random species. This guarantees every species used for Dexsanity gets
    a real, findable wild slot - not just the ones that happened to have
    vanilla wild presence somewhere, which is the permutation's
    fundamental limitation.     It is independent of `standardize_rates`: the Deal guarantees that a
    species exists in a real slot, while optional group-0 flattening turns
    "has a slot" into "has a *findable, high-probability* slot".

    Returns (new_files_list, total_slots_changed, total_slots_flattened,
    total_species_dealt) - `total_species_dealt` is the number of
    (species, slot) assignments that came from the shuffled guarantee
    pool itself (as opposed to the pure-random fallback used once that
    pool runs out), only meaningful when `guarantee_dexsanity` is True.
    """
    files = garc_lib.copy_members(garc.files)
    num_areas = len(files) // ENCOUNTER_AREA_STRIDE
    if num_areas == 0:
        raise ValueError(
            f"encdata GARC has only {len(files)} subfile(s) - far too few to be a real Ultra "
            "Sun/Ultra Moon 'encdata' GARC (expect hundreds of subfiles, "
            f"{ENCOUNTER_AREA_STRIDE} per map area). Double check that the correct GARC index "
            "was resolved for the selected game_version (see resolve_encdata_garc_index()) and "
            "that romfs_root points at a real, complete RomFS dump."
        )
    total_changed = 0
    total_flattened = 0
    areas_with_tables = 0

    if guarantee_dexsanity:
        # Read-only pre-pass first: the deal can only be spread evenly
        # across the whole game (rather than dumped into whichever areas
        # the GARC happens to store first) if it knows how many walkable
        # slots exist and how common each one is before writing anything.
        _total_slots, primary_slot_rates = scan_encdata_slots(
            files,
            ROUTE_1_AREA_INDICES_USUM if early_game_safety else frozenset(),
        )
        assigner = DexsanityDealAssigner(
            seed,
            max_species_id,
            excluded if excluded is not None else LEGENDARY_MYTHICAL_ULTRABEAST_IDS,
            primary_slot_rates=primary_slot_rates,
        )
        resolver: dict[int, int] | DexsanityDealAssigner = assigner
    else:
        assigner = None
        resolver = species_map

    for area_index in range(num_areas):
        file_number = ENCOUNTER_TABLES_SUBFILE_OFFSET + (ENCOUNTER_AREA_STRIDE * area_index)
        if file_number >= len(files):
            continue
        subfile = files[file_number]
        if not subfile:
            continue  # Area has no wild encounter tables at all.
        areas_with_tables += 1
        area_resolver = resolver
        if area_resolver_factory is not None and assigner is None:
            area_resolver = area_resolver_factory(area_index)
        if early_game_safety and area_index in ROUTE_1_AREA_INDICES_USUM:
            if not early_game_species:
                raise ValueError("early_game_safety requires a non-empty safe species pool")
            area_resolver = EarlyGameSafetyResolver(resolver, seed + area_index, early_game_species)

        new_subfile, changed, flattened = randomize_area_tables_subfile(
            subfile,
            area_resolver,
            standardize_rates=standardize_rates,
            min_percent=min_percent,
            area_index=area_index,
        )
        if changed or flattened:
            files[file_number] = new_subfile
            total_changed += changed
            total_flattened += flattened

    if areas_with_tables == 0:
        raise ValueError(
            f"None of this encdata GARC's {num_areas} map areas contained any wild encounter "
            "tables at all - this is not a valid encdata GARC (or romfs_root points at the wrong "
            "game's dump). Expected at least some areas with real Day/Night encounter tables."
        )

    total_dealt = assigner.dealt_count if assigner is not None else 0

    if assigner is not None and assigner.undealt_count:
        raise ValueError(
            f"Guaranteed Deal ran out of walkable (slot-group 0) encounter slots with "
            f"{assigner.undealt_count} species still undealt - only {assigner.primary_slot_total} "
            "such slots exist in this encdata GARC. Dexsanity cannot be guaranteed completable "
            "against this RomFS dump."
        )

    return files, total_changed, total_flattened, total_dealt


def randomize_field_items_garc(
    garc: garc_lib.GARC,
    seed: int,
    files: list[bytes] | None = None,
    exclude_item_ids: frozenset[int] | set[int] | None = None,
) -> tuple[list[bytes], int, int]:
    """
    Shuffles the item IDs sitting in every overworld ground/hidden item
    slot and berry pile slot inside the "encdata" GARC (see the big
    layout comment above `ENVIRONMENT_DATA_SUBFILE_OFFSET` for exactly
    where these live and why - it's the same GARC as the wild encounter
    tables, not a separate "field item" GARC).

    This is a permutation, not a "pick any random item" replacement: every
    eligible slot's value is collected into one pool, that pool is
    shuffled, and the shuffled values are written back into the exact same
    slots - so every item that ends up placed was already a real,
    legitimately-placed vanilla item somewhere else in the game (never an
    unobtainable/invalid ID), matching how `randomize_encdata_garc`'s
    species permutation works for wild encounters.

    TMs/HMs, Key Items, and Z-Crystals (`DEFAULT_FIELD_ITEM_EXCLUDED_IDS`)
    are left untouched in-place, along with any slot that's already empty
    (item ID 0) - only "regular" items (Potions, Poke Balls, berries,
    vitamins, battle items, evolution stones, etc.) are shuffled amongst
    themselves.

    `files` lets this be chained onto the output of `randomize_encdata_garc`
    for the same GARC object (both wild encounters and field items live in
    the same subfiles' surrounding structure, so they must be applied to
    one running `files` list rather than each starting fresh from
    `garc.files` and clobbering the other's edits).

    Returns (new_files, items_changed, berries_changed).
    """
    if files is None:
        files = list(garc.files)
    else:
        files = list(files)
    if exclude_item_ids is None:
        exclude_item_ids = DEFAULT_FIELD_ITEM_EXCLUDED_IDS

    rng = random.Random(f"{seed}:field_items")

    num_areas = len(files) // ENCOUNTER_AREA_STRIDE

    # Pass 1: collect every eligible slot's current value, plus enough
    # information to write a (possibly different) value back into that
    # exact same slot later.
    item_pool: list[int] = []
    item_refs: list[tuple[int, int, int]] = []  # (file_number, blob_index, offset)
    berry_pool: list[int] = []
    berry_refs: list[tuple[int, int, int]] = []  # (file_number, blob_index, offset)

    area_environment_data: dict[int, list[bytes]] = {}
    area_item_blobs: dict[int, list[bytearray]] = {}
    area_berry_blobs: dict[int, list[bytearray]] = {}

    for area_index in range(num_areas):
        file_number = ENVIRONMENT_DATA_SUBFILE_OFFSET + (ENCOUNTER_AREA_STRIDE * area_index)
        if file_number >= len(files):
            continue
        subfile = files[file_number]
        if not subfile:
            continue

        environment_data = garc_lib.mini_unpack(subfile, ENVIRONMENT_MINI_IDENT)
        if len(environment_data) <= max(ENVIRONMENT_ITEM_BLOB_INDEX, ENVIRONMENT_BERRY_BLOB_INDEX):
            continue  # This area's "ED" blob doesn't have item/berry sub-blobs at all.
        area_environment_data[file_number] = environment_data

        item_blobs = [bytearray(b) for b in garc_lib.mini_unpack(
            environment_data[ENVIRONMENT_ITEM_BLOB_INDEX], FIELD_ITEM_MINI_IDENT
        )]
        area_item_blobs[file_number] = item_blobs
        for blob_index, item_data in enumerate(item_blobs):
            if not item_data:
                continue
            item_count = item_data[0]
            for j in range(item_count):
                offset = (j * FIELD_ITEM_SLOT_STRIDE) + FIELD_ITEM_ID_OFFSET
                if offset + 2 > len(item_data):
                    break  # Malformed/truncated blob - stop reading this one defensively.
                item_id = struct.unpack_from("<H", item_data, offset)[0]
                if item_id == 0 or item_id in exclude_item_ids:
                    continue
                item_pool.append(item_id)
                item_refs.append((file_number, blob_index, offset))

        berry_blobs = [bytearray(b) for b in garc_lib.mini_unpack(
            environment_data[ENVIRONMENT_BERRY_BLOB_INDEX], BERRY_PILE_MINI_IDENT
        )]
        area_berry_blobs[file_number] = berry_blobs
        for blob_index, berry_data in enumerate(berry_blobs):
            if not berry_data:
                continue
            pile_count = berry_data[0]
            for j in range(pile_count):
                for k in range(BERRY_PILE_SLOTS_PER_PILE):
                    offset = 4 + (j * BERRY_PILE_STRIDE) + BERRY_PILE_BASE_OFFSET + (k * 2)
                    if offset + 2 > len(berry_data):
                        break
                    item_id = struct.unpack_from("<H", berry_data, offset)[0]
                    if item_id == 0 or item_id in exclude_item_ids:
                        continue
                    berry_pool.append(item_id)
                    berry_refs.append((file_number, blob_index, offset))

    # Pass 2: shuffle each pool, then write the shuffled values back into
    # the exact refs they were collected from.
    rng.shuffle(item_pool)
    rng.shuffle(berry_pool)

    for (file_number, blob_index, offset), new_item_id in zip(item_refs, item_pool):
        struct.pack_into("<H", area_item_blobs[file_number][blob_index], offset, new_item_id)
    for (file_number, blob_index, offset), new_item_id in zip(berry_refs, berry_pool):
        struct.pack_into("<H", area_berry_blobs[file_number][blob_index], offset, new_item_id)

    # Pass 3: re-pack every touched area's "EI"/"EB"/"ED" blobs and write
    # them back into `files`.
    for file_number, environment_data in area_environment_data.items():
        item_blobs = area_item_blobs[file_number]
        berry_blobs = area_berry_blobs[file_number]
        environment_data[ENVIRONMENT_ITEM_BLOB_INDEX] = garc_lib.mini_pack(
            [bytes(b) for b in item_blobs], FIELD_ITEM_MINI_IDENT
        )
        environment_data[ENVIRONMENT_BERRY_BLOB_INDEX] = garc_lib.mini_pack(
            [bytes(b) for b in berry_blobs], BERRY_PILE_MINI_IDENT
        )
        files[file_number] = garc_lib.mini_pack(environment_data, ENVIRONMENT_MINI_IDENT)

    return files, len(item_refs), len(berry_refs)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize Gen 7 USUM wild encounter species inside an 'encdata' GARC file."
    )
    parser.add_argument("--input", required=True, help="Path to the source encdata .garc file")
    parser.add_argument("--output", required=True, help="Path to write the randomized .garc file to")
    parser.add_argument(
        "--game-version",
        default=None,
        help="Optional sanity check only (e.g. 'ultra_sun'/'ultra_moon', 'Ultra Sun'/'Ultra Moon', or "
        "0/1) - if given, verifies --input's GARC index (82=a/0/8/2 Ultra Sun, 83=a/0/8/3 Ultra Moon "
        "- see resolve_encdata_garc_index()) matches what you intended before wasting time on a "
        "randomize pass against the wrong game's dump.",
    )
    parser.add_argument("--seed", type=int, default=0, help="Random seed (ignored if --species-map-in is given)")
    parser.add_argument(
        "--max-species-id",
        type=int,
        default=DEFAULT_MAX_SPECIES_ID,
        help=f"Highest valid species Dex number to randomize into (default: {DEFAULT_MAX_SPECIES_ID})",
    )
    parser.add_argument(
        "--exclude",
        default="",
        help="Comma separated list of species IDs to exclude from the randomization pool "
        "(e.g. to keep legendaries out of the wild encounter table): '150,151,249,250'",
    )
    parser.add_argument(
        "--species-map-in",
        help="Load a previously generated species_map.json instead of building a new permutation "
        "(use this to keep Encounters/Trainers/Items consistent for one seed).",
    )
    parser.add_argument(
        "--species-map-out",
        help="Write the species permutation used for this run out to a JSON file.",
    )
    parser.add_argument(
        "--standardize-rates",
        action="store_true",
        help="Flatten group-0 encounter slots so no species is stuck at a rare 1%%/5%% slot "
        "(matches the apworld's `standardize_encounter_rates` option).",
    )
    parser.add_argument(
        "--guarantee-dexsanity",
        action="store_true",
        help="Additionally force every species with zero vanilla wild presence into a real, "
        "high-probability Day-table slot somewhere in Alola (matches enabling both "
        "`standardize_encounter_rates` and `dexsanity`). Implies --standardize-rates.",
    )
    args = parser.parse_args()

    excluded = {int(x) for x in args.exclude.split(",") if x.strip()}

    if args.game_version is not None:
        expected_index = resolve_encdata_garc_index(args.game_version)
        expected_relpath = resolve_encdata_romfs_relpath(args.game_version)
        print(f"--game-version {args.game_version!r} resolved to encdata GARC index "
              f"{expected_index} ({expected_relpath}) - make sure --input actually came from there.")

    if args.species_map_in:
        species_map = load_species_map(Path(args.species_map_in))
    else:
        species_map = build_species_map(args.seed, args.max_species_id, excluded)

    if args.species_map_out:
        save_species_map(Path(args.species_map_out), species_map)

    garc = garc_lib.GARC.unpack_file(args.input)
    new_files, changed, flattened, injected = randomize_encdata_garc(
        garc,
        species_map,
        standardize_rates=args.standardize_rates or args.guarantee_dexsanity,
        guarantee_dexsanity=args.guarantee_dexsanity,
        max_species_id=args.max_species_id,
        seed=args.seed,
    )

    garc.pack_to_file(args.output, new_files)
    print(f"Randomized {changed} wild encounter slots.")
    if args.standardize_rates or args.guarantee_dexsanity:
        print(f"Flattened {flattened} group-0 slots to reduce rare (1%/5%) encounter odds.")
    if args.guarantee_dexsanity:
        print(f"Injected {injected} species with zero vanilla wild presence into new high-probability slots.")
    print(f"Wrote randomized encdata GARC to: {args.output}")


if __name__ == "__main__":
    main()
