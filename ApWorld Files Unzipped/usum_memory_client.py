"""
usum_memory_client.py
======================
An Archipelago client that attaches to a running Azahar (Citra-fork)
process, locates the 3DS FCRAM region in that process's memory, then
locates the *live Save Data block* inside FCRAM and polls it using the
real Gen 7 USUM save layout (as reverse-engineered by PKHeX) instead of a
single hardcoded, unexplained address.

Where the offsets below come from (all under `4_Databases/PKHeX-master`):

    * Block table (MyItem/EventWork offsets+lengths inside the flat save
      buffer):
        PKHeX.Core/Saves/Access/SaveBlockAccessor7USUM.cs
    * Event Flag / Event Work / Zygarde Cell layout:
        PKHeX.Core/Saves/Substructures/Gen7/EventWork7.cs (EventWork7USUM)
    * Bag pouch offsets+slot counts:
        PKHeX.Core/Items/Bags/PlayerBag7USUM.cs
    * Per-slot 32-bit item packing (item id/count/new flag/free-space idx):
        PKHeX.Core/Saves/Substructures/Inventory/Item/InventoryItem7.cs
        PKHeX.Core/Saves/Substructures/Inventory/Pouch/InventoryPouch7.cs
    * Pokedex ("Zukan7") caught-species bitflag layout (for Dexsanity):
        PKHeX.Core/Saves/Substructures/PokeDex/Zukan7.cs / Zukan.cs
        PKHeX.Core/Util/FlagUtil.cs

These block/pouch offsets are all *relative to the start of the flat save
buffer* (what PKHeX calls the "Save Data block"). They never change - they
are baked into the game's code. What DOES vary is *where in the emulator's
FCRAM that flat buffer happens to live at runtime*, since it's a heap
allocation. `4_Databases/USUMCheatMenu-master/Sources/items.c` and
`pokeutil/pokemon.h` show the real-3DS-hardware analog of this problem:
that NTR plugin hardcodes fixed process addresses (e.g. `0x33011934` for
the bag) that its author found once, for one game version, and that then
work for *every* player on that version, because the 3DS has no ASLR and
allocates deterministically. Those particular hex values are for a live
3DS + NTR CFW process (a different address space than Azahar's own
Windows process), so they cannot be reused verbatim here, but the *method*
is identical: find the save buffer's location once per game
version/revision, then reuse that fixed offset. See
`locate_save_block_base()` below for an automatic version of that
one-time "find it" step, and the module-level "HOW TO FIND THE STATIC
SAVE BLOCK OFFSET FOR v1.2" instructions further down for the manual
Cheat Engine fallback.

Virtual Progression Gates (`virtual_progression_gates` option) honesty
disclosure: no real, individually-addressable event flag exists anywhere
in the available PKHeX data for "defeated this specific Kahuna/Trial
Captain/Elite Four member" - the game only tracks the 8 ride-ability
unlock flags (`KEY_ITEM_EVENT_FLAGS`, already used above for the real
Ride Pager Key Items) as its island-transition checkpoints. Rather than
fabricate flag numbers, this client:
    * reuses those SAME 4 real ride-ability flags for the 4 Kahuna
      Medallion locations/hostage-holds (a thematic relabeling of real
      checkpoints, not new detection - see KAHUNA_MEDALLION_FLAGS), and
    * auto-checks the 7 Trial Captain Emblem + 4 Elite Four Ticket
      locations the moment a live save is found (no real in-game signal
      to wait for - see the `("auto",)` trigger kind), granting them back
      as pure logic-only items via the `("noop",)` grant kind that writes
      nothing to the save.
Hostage-enforcement (forcing a Kahuna's ride-ability flag(s) back to
False every poll tick until its Medallion item is received) only runs
when `ctx.slot_data["virtual_progression_gates"]` is truthy, so a
standalone run of this client against a seed that had the option
disabled never touches those flags.

Pokédex gates use the same verified island-checkpoint flags: the client
counts the real Zukan7 caught bits, checks the 50/150/300/500 threshold
locations, and holds each transition flag until the matching locked
Diploma item is returned by the server. No undocumented event flag is
guessed or written.

Quality of Life: wealth_management is enforced live because money is a
runtime save field, not a static GARC. Boosted sos_call_rate is mostly a
Personal-GARC patch, but the client also ensures 99 Adrenaline Orbs because
USUM's separate one-successful-ally cap is only removed after using one in
that battle. All other Personal QoL options are entirely native GARC edits.

Requires:
    pip install pymem

And a real Archipelago install/checkout so `CommonClient.py` is importable
(it isn't published on PyPI - it lives in the Archipelago repo, e.g.
alongside SNIClient.py/BizHawkClient.py). Run this script from an
environment where Archipelago's repo root is on sys.path, or copy
CommonClient.py + NetUtils.py next to this script.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import struct
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional

sys.path.append(r"C:\ProgramData\Archipelago")
import pymem
import pymem.process

try:
    from .randomize_overworld_items import HIDDEN_PICKUPS, OVERWORLD_PICKUPS
    from .pokedex_seen import (
        NUM_DEXSANITY_SPECIES,
        ZUKAN_BLOCK_OFFSET,
        pokedex_seen_bits_contain_species,
        read_pokedex_seen_bits,
    )
except ImportError:
    from randomize_overworld_items import HIDDEN_PICKUPS, OVERWORLD_PICKUPS
    from pokedex_seen import (
        NUM_DEXSANITY_SPECIES,
        ZUKAN_BLOCK_OFFSET,
        pokedex_seen_bits_contain_species,
        read_pokedex_seen_bits,
    )

# CommonClient.py / NetUtils.py come from the Archipelago repo itself, not
# from PyPI - see the module docstring above.
from CommonClient import ClientCommandProcessor, CommonContext, get_base_parser, gui_enabled, logger, server_loop
# ---------------------------------------------------------------------------
# 3DS / FCRAM constants
# ---------------------------------------------------------------------------

AZAHAR_PROCESS_NAME = "azahar.exe"

# The 3DS's FCRAM is a fixed 128 MiB region. Citra/Azahar forks commit it as
# one contiguous VirtualAlloc'd block inside the emulator's own process, at
# a runtime-chosen address - so it has to be located by scanning, not by a
# fixed offset.
FCRAM_SIZE_BYTES = 0x0800_0000  # 128 MiB

# HOW TO FIND THE STATIC SAVE BLOCK OFFSET FOR USUM v1.2
# --------------------------------------------------------
# `locate_save_block_base()` (below) tries to find the save buffer for you
# automatically every time it attaches, by scanning FCRAM for values that
# match the known Gen 7 save layout. If that ever fails to narrow down to
# exactly one candidate (e.g. because you haven't unlocked Zygarde cells
# yet), you can find + pin the offset yourself once, with Cheat Engine,
# and paste it in here so the scan is skipped on every future run:
#
#   1. Make sure the game running in Azahar is USUM, game version/patch
#      1.2 specifically - these offsets are only guaranteed stable for one
#      exact game revision, since a code/data change can shift where the
#      save buffer gets allocated.
#   2. Boot the save, open the Bag, and note the exact quantity of some
#      item you can freely change (e.g. Potions, or any TM count is not
#      good since TMs are capped at 1 - use a stackable item).
#   3. Attach Cheat Engine to azahar.exe. Do a "Scan Value" (4 Bytes,
#      Exact Value) for that quantity, then buy/use/pick up one and
#      "Next Scan" for the new quantity. Repeat until you have a handful
#      of candidate addresses.
#   4. For each candidate address `A`, run this script once with
#      `find_fcram_base()` logging its result (the client already logs
#      "Located FCRAM base at ...") and compute `offset = A - fcram_base`.
#      The offset that lands inside the "Items" pouch range documented in
#      `POUCHES["items"]` below (i.e. `0x000 <= (offset - MYITEM_BLOCK_OFFSET) < 0x6AC`,
#      landing exactly on a 4-byte slot boundary) is your real bag slot.
#   5. Subtract that slot's known pouch-relative byte position
#      (`MYITEM_BLOCK_OFFSET + pouch_offset + slot_index*4`) from `offset`
#      to get the Save Data block's own FCRAM-relative offset, and put it
#      in `SAVE_BLOCK_FCRAM_OFFSET_OVERRIDE` below. This value should stay
#      valid for every save file/boot on this exact 1.2 build.
#
# Leave this as None to always use the automatic scan in
# `locate_save_block_base()`.
SAVE_BLOCK_FCRAM_OFFSET_OVERRIDE: Optional[int] = None

POLL_INTERVAL_SECONDS = 1.0

logging.basicConfig(level=logging.INFO)


# ---------------------------------------------------------------------------
# Gen 7 USUM save layout (from PKHeX - see module docstring for exact files)
# ---------------------------------------------------------------------------

# SaveBlockAccessor7USUM.BlockInfoUSUM: (index 00) MyItem and (index 05)
# EventWork block offsets/lengths, relative to the start of the flat save
# buffer ("Save Data block").
MYITEM_BLOCK_OFFSET = 0x00000
MYITEM_BLOCK_LENGTH = 0x00E28
EVENTWORK_BLOCK_OFFSET = 0x01E00
EVENTWORK_BLOCK_LENGTH = 0x00E00

# EventWork7USUM: 1000 u16 "works" followed by a 4960-bit flag array.
EVENTWORK_WORK_COUNT = 1000
EVENTWORK_FLAG_COUNT = 4960
EVENTWORK_FLAG_BYTE_OFFSET = EVENTWORK_WORK_COUNT * 2  # 0x7D0, start of FlagSpan
EVENTWORK_FLAG_BYTE_LENGTH = EVENTWORK_FLAG_COUNT // 8  # 0x26C

# EventWork7 work-array indices used for the Zygarde Cell minigame.
ZYGARDE_CELL_TOTAL_WORK_INDEX = 161      # ZygardeCellTotal (100 for USUM)
ZYGARDE_CELL_COLLECTED_WORK_INDEX = 169  # ZygardeCellCount (# collected so far)
ZYGARDE_CELL_ARRAY_WORK_INDEX = 198      # per-cell collected-order array
ZYGARDE_CELL_COUNT_USUM = 100

# SaveBlockAccessor7USUM.BlockInfoUSUM: (index 06) ZukanData block offset/
# length, relative to the start of the flat save buffer, and Zukan7's own
# internal layout within that block (PKHeX.Core/Saves/Substructures/
# PokeDex/Zukan7.cs / Zukan.cs):
#   SIZE_MAGIC(4) + SIZE_FLAGS(4) + SIZE_MISC(0x80) = OFS_CAUGHT (0x88)
# Zukan.GetCaught(species) => GetFlag(OFS_CAUGHT, species - 1) - a flat,
# LSB-first bit array indexed directly by (1-based) National Dex species
# id, using the exact same FlagUtil.GetFlag/SetFlag convention already
# used above for EventWork7 flags.
ZUKAN_BLOCK_LENGTH = 0x00F78
ZUKAN_OFS_CAUGHT = 0x88

# SaveBlockAccessor7USUM.BlockInfoUSUM: (index 09) Misc block offset,
# relative to the start of the flat save buffer, and Misc7.cs's own
# `Money` property within it (SAV7.Money => Misc.Money):
#   public uint Money { get => ReadUInt32LittleEndian(Data[0x4..]); ... }
# Real Money is a u32 little-endian value at offset 0x4 of the Misc
# block, and PKHeX itself clamps writes to 9,999,999 (Misc7.cs's own
# setter does `if (value > 9_999_999) value = 9_999_999;`) - this
# client mirrors that same real in-game cap for wealth_management.
MISC_BLOCK_OFFSET = 0x04400
MISC_BLOCK_LENGTH = 0x001FC
MISC_OFS_MONEY = 0x4
MONEY_MAX_VALUE = 9_999_999
MONEY_DRAIN_TRAP_PERCENT = 25

# SaveBlockAccessor7USUM party block and PK7 party-stat tail.
PARTY_BLOCK_OFFSET = 0x01600
PARTY_RECORD_SIZE = 0x104
PARTY_RECORD_COUNT = 6
PARTY_COUNT_OFFSET = PARTY_RECORD_SIZE * PARTY_RECORD_COUNT
PK7_ENCRYPTION_CONSTANT_OFFSET = 0x00
PK7_PARTY_STATS_OFFSET = 0xE8
PK7_PARTY_STATS_LENGTH = PARTY_RECORD_SIZE - PK7_PARTY_STATS_OFFSET
PK7_STATUS_OFFSET = 0xE8
PK7_CURRENT_HP_OFFSET = 0xF0
PK7_STATUS_POISON = 1 << 3
PK7_STATUS_PARALYSIS = 1 << 6

# Must match options.py's WealthManagement.option_vanilla/option_rich_start/
# option_infinite_wealth == 0/1/2 exactly - slot_data stores the raw int.
WEALTH_MANAGEMENT_VANILLA = 0
WEALTH_MANAGEMENT_RICH_START = 1
WEALTH_MANAGEMENT_INFINITE_WEALTH = 2

# SOSCallRate.option_vanilla/frequent/always == 0/1/2. Raising the
# Personal-table call-rate byte does not remove USUM's separate
# one-successful-ally-per-battle cap; using an Adrenaline Orb does. Supply a
# useful stack once for boosted seeds so the QoL option is complete rather
# than deceptively stopping after the first ally.
SOS_CALL_RATE_VANILLA = 0
ADRENALINE_ORB_GAME_ITEM_ID = 846  # PKHeX Gen 7 item list: Adrenaline Orb
SOS_ADRENALINE_ORB_QUANTITY = 99

# A couple of *verified* (from PKHeX source, not guessed) individual event
# flag numbers outside this apworld's current scope, kept as a reference for
# anyone extending WATCHED_LOCATION_TRIGGERS further.
MAGEARNA_EVENT_FLAG = 4060      # EventWork7USUM.MagearnaEventFlag
CAP_PIKACHU_EVENT_FLAG = 4562   # EventWork7USUM.CapPikachuEventFlag


@dataclass(frozen=True)
class PouchInfo:
    offset: int       # byte offset from MYITEM_BLOCK_OFFSET
    slot_count: int   # number of 4-byte item slots in this pouch
    max_stack: int    # max count per slot (1 for non-stackable, e.g. Key Items)


# PlayerBag7USUM.GetPouches(): every pouch is a flat array of packed u32
# slots, and the pouches are laid out back-to-back covering the whole
# 0xE28-byte MyItem block (0x000 + 427*4 == 0x6AC, 0x6AC + 198*4 == 0x9C4,
# and so on) - there is no padding between them.
POUCHES: dict[str, PouchInfo] = {
    "items": PouchInfo(0x000, 427, 999),
    "key_items": PouchInfo(0x6AC, 198, 1),
    "tms_hms": PouchInfo(0x9C4, 108, 1),
    "medicine": PouchInfo(0xB74, 60, 999),
    "berries": PouchInfo(0xC64, 67, 999),
    "z_crystals": PouchInfo(0xD70, 35, 1),
    "battle_items": PouchInfo(0xDFC, 11, 999),
}

# ---------------------------------------------------------------------------
# Archipelago <-> real game id mapping.
#
# This script is intentionally standalone (see module docstring - it isn't
# imported by the apworld's own items.py/locations.py, which live in a
# different Python runtime/package context), so these constants are kept in
# sync with items.py/locations.py *by convention*: same BASE_ID (3_890_000)
# and the same TM/Key Item enumeration order. If you ever reorder
# items.py's TM_ITEM_NAMES or KEY_ITEM_NAMES, update NUM_TMS/KEY_ITEM_NAMES
# here to match, then re-derive - do not hand-edit the generated dicts
# below directly.
#
# Every location/item id used here was cross-checked against a real,
# stubbed-import run of items.py/locations.py (BASE_ID=3_890_000,
# TM item ids 3_890_000-3_890_099, Key Item ids 3_890_100-3_890_110,
# Zygarde Cell filler item id 3_890_111, Dexsanity filler item ids
# 3_890_112-3_890_116, and location ids offset by len(ITEM_TABLE)==117
# from their matching item id, with the base 206 locations followed by
# 807 Dexsanity locations), not invented.
#
# Four kinds of real, verified game mechanisms back these ids:
#   ("flag", flag_number)            - a single EventWork7 flag bit. Used
#                                       for the Ride Pager + the 7 ride
#                                       ability unlocks (flags 4073-4080,
#                                       PKHeX.Core/Resources/text/script/
#                                       gen7/flags_usum_en.txt).
#   ("bag", pouch, game_item_id, qty)/("bag_pouch", pouch, game_item_id)
#                                     - a real Bag pouch slot (TMs in the
#                                       "tms_hms" pouch, Zygarde Cube/
#                                       Fishing Rod/Sparkling Stone in
#                                       "key_items", Dexsanity fillers in
#                                       "items" - see POUCHES above and
#                                       items.py's TM_GAME_ITEM_IDS/
#                                       KEY_ITEM_GAME_ITEM_IDS/
#                                       DEXSANITY_FILLER_GAME_ITEM_IDS).
#   ("zygarde_progress", n)/("zygarde_cell",)
#                                     - EventWork7's aggregate
#                                       ZygardeCellCount work value. There
#                                       is no public per-cell-location flag
#                                       catalog (would require ROM script
#                                       disassembly), so the 95 real
#                                       Zygarde Cell/Totem Sticker pickups
#                                       are honestly modeled as an ordered
#                                       pool: location n is "checked" once
#                                       the player has collected n total
#                                       cells, and granting the item back
#                                       increments that same counter
#                                       in-game (see
#                                       increment_zygarde_cell_count()).
#   ("dex", species_id)              - a single Zukan7 "caught" flag bit
#                                       (real National Dex species id
#                                       1-807, see read_pokedex_caught()).
#                                       Only used for location triggers
#                                       (Dexsanity has no matching grant
#                                       kind - "catching" a species isn't
#                                       something an item can grant back).
# ---------------------------------------------------------------------------

ITEMS_BASE_ID = 3_890_000
NUM_TMS = 100

# Must match items.py's KEY_ITEM_NAMES order exactly.
KEY_ITEM_NAMES = [
    "Ride Pager", "Tauros Charge", "Lapras Paddle", "Stoutland Search",
    "Charizard Glide", "Mudsdale Gallop", "Sharpedo Jet", "Machamp Shove",
    "Zygarde Cube", "Fishing Rod", "Sparkling Stone",
]
ZYGARDE_CELL_ITEM_NAME = "Zygarde Cell"

# Must match items.py's DEXSANITY_FILLER_ITEM_NAMES/_GAME_ITEM_IDS order
# exactly (real "Items"-pouch ids from text_Items_en.txt).
DEXSANITY_FILLER_ITEM_NAMES = ["Poke Ball", "Great Ball", "Ultra Ball", "Rare Candy", "Max Potion"]
DEXSANITY_FILLER_GAME_ITEM_IDS: dict[str, int] = {
    "Poke Ball": 4,
    "Great Ball": 3,
    "Ultra Ball": 2,
    "Rare Candy": 50,
    "Max Potion": 24,
}

# ---------------------------------------------------------------------------
# Virtual Progression Gates mirror (items.py's KAHUNA_MEDALLION_NAMES /
# TRIAL_CAPTAIN_EMBLEM_NAMES / ELITE_FOUR_TICKET_NAMES /
# VIRTUAL_PROGRESSION_ITEM_NAMES). Appended after the 5 Dexsanity filler
# items, matching items.py's ITEM_TABLE tail exactly - see that module's
# own comment for why these 15 names (all real Alola Kahuna/Trial
# Captain/Elite Four characters) exist as Archipelago-only logic items.
# ---------------------------------------------------------------------------

KAHUNA_MEDALLION_NAMES = [
    "Kahuna Medallion (Hala)",
    "Kahuna Medallion (Olivia)",
    "Kahuna Medallion (Nanu)",
    "Kahuna Medallion (Hapu)",
]
TRIAL_CAPTAIN_EMBLEM_NAMES = [
    "Trial Captain Emblem (Ilima)",
    "Trial Captain Emblem (Lana)",
    "Trial Captain Emblem (Kiawe)",
    "Trial Captain Emblem (Mallow)",
    "Trial Captain Emblem (Sophocles)",
    "Trial Captain Emblem (Acerola)",
    "Trial Captain Emblem (Mina)",
]
ELITE_FOUR_TICKET_NAMES = [
    "Elite Four Ticket (Hala)",
    "Elite Four Ticket (Olivia)",
    "Elite Four Ticket (Acerola)",
    "Elite Four Ticket (Kahili)",
]
VIRTUAL_PROGRESSION_ITEM_NAMES = KAHUNA_MEDALLION_NAMES + TRIAL_CAPTAIN_EMBLEM_NAMES + ELITE_FOUR_TICKET_NAMES

POKEDEX_DIPLOMA_NAMES = [
    "Melemele Dex Diploma",
    "Akala Dex Diploma",
    "Ula'ula Dex Diploma",
    "Alola Pokedex Diploma",
]
POKEDEX_GATE_THRESHOLDS = (50, 150, 300, 500)
TYPE_Z_CRYSTAL_NAMES = [
    "Normalium Z", "Firium Z", "Waterium Z", "Electrium Z", "Grassium Z",
    "Icium Z", "Fightinium Z", "Poisonium Z", "Groundium Z", "Flyinium Z",
    "Psychium Z", "Buginium Z", "Rockium Z", "Ghostium Z", "Dragonium Z",
    "Darkinium Z", "Steelium Z", "Fairium Z",
]
ROADBLOCK_ITEM_NAMES = ["Aether Keycard", "Skull Emblem"]
TRAP_ITEM_NAMES = ["Poison Trap", "Paralysis Trap", "Money Drain Trap"]

NUM_ITEMS_IN_TABLE = (
    NUM_TMS
    + len(KEY_ITEM_NAMES)
    + 1
    + len(DEXSANITY_FILLER_ITEM_NAMES)
    + len(VIRTUAL_PROGRESSION_ITEM_NAMES)
    + len(POKEDEX_DIPLOMA_NAMES)
    + len(TYPE_Z_CRYSTAL_NAMES)
    + len(ROADBLOCK_ITEM_NAMES)
    + len(TRAP_ITEM_NAMES)
)
# Fixed in locations.py so appending items never renumbers existing checks.
LOCATIONS_BASE_ID = 3_890_117
NUM_ZYGARDE_CELL_LOCATIONS = 95
# locations.py appends all 807 "Catch <Species>" ids after the base 206
# (100 TM + 11 Key Item + 95 Zygarde Cell) locations - see its
# LOCATION_NAME_TO_ID = {name: BASE_ID + i for i, name in enumerate(LOCATION_TABLE + DEXSANITY_LOCATION_NAMES)}.
NUM_BASE_LOCATIONS = NUM_TMS + len(KEY_ITEM_NAMES) + NUM_ZYGARDE_CELL_LOCATIONS

# Real event flag numbers for the Ride Pager chain (verified against
# PKHeX.Core/Resources/text/script/gen7/flags_usum_en.txt).
KEY_ITEM_EVENT_FLAGS: dict[str, int] = {
    "Ride Pager": 4073,          # "Received Ride Pager"
    "Tauros Charge": 4074,       # "Unlocked Tauros Charge"
    "Stoutland Search": 4075,    # "Unlocked Stoutland Search"
    "Machamp Shove": 4076,       # "Unlocked Machamp Shove"
    "Mudsdale Gallop": 4077,     # "Unlocked Mudsdale Gallop"
    "Lapras Paddle": 4078,       # "Unlocked Lapras Paddle"
    "Sharpedo Jet": 4079,        # "Unlocked Sharpedo Jet"
    "Charizard Glide": 4080,     # "Unlocked Charizard Glide"
}

# Real in-game bag item ids for the 3 Key Items that aren't flag-gated
# (verified line numbers in PKHeX.Core/Resources/text/items/text_Items_en.txt).
KEY_ITEM_GAME_ITEM_IDS: dict[str, int] = {
    "Zygarde Cube": 847,
    "Fishing Rod": 842,
    "Sparkling Stone": 845,
}

# Virtual Progression Gates: which real event flag(s) each Kahuna
# Medallion both (a) reads to detect its own location check, and (b)
# holds hostage (forces back to False every poll tick, see
# HOSTAGE_FLAG_GATES/memory_poll_loop below) until the matching AP item
# is received back from the server. These are the SAME real, already-
# verified ride-ability-chain flags used above for KEY_ITEM_EVENT_FLAGS -
# a thematic relabeling of the same 4 real island-transition checkpoints,
# NOT a literal distinct per-Kahuna-defeat flag (no such flag exists in
# the available PKHeX data - see items.py's own comment on this). Two
# flags for Olivia/Nanu mirrors rules.py's existing AND-gates for those
# same island transitions.
KAHUNA_MEDALLION_FLAGS: dict[str, tuple[int, ...]] = {
    "Kahuna Medallion (Hala)": (KEY_ITEM_EVENT_FLAGS["Tauros Charge"],),
    "Kahuna Medallion (Olivia)": (KEY_ITEM_EVENT_FLAGS["Stoutland Search"], KEY_ITEM_EVENT_FLAGS["Charizard Glide"]),
    "Kahuna Medallion (Nanu)": (KEY_ITEM_EVENT_FLAGS["Mudsdale Gallop"], KEY_ITEM_EVENT_FLAGS["Sharpedo Jet"]),
    "Kahuna Medallion (Hapu)": (KEY_ITEM_EVENT_FLAGS["Machamp Shove"],),
}


def _virtual_progression_item_id(name: str) -> int:
    return (
        ITEMS_BASE_ID
        + NUM_TMS
        + len(KEY_ITEM_NAMES)
        + 1
        + len(DEXSANITY_FILLER_ITEM_NAMES)
        + VIRTUAL_PROGRESSION_ITEM_NAMES.index(name)
    )


def _virtual_progression_location_id(name: str) -> int:
    # Virtual Progression locations are appended after the base 206 AND
    # after all 807 Dexsanity locations, matching locations.py's
    # LOCATION_NAME_TO_ID enumeration order exactly.
    return LOCATIONS_BASE_ID + NUM_BASE_LOCATIONS + NUM_DEXSANITY_SPECIES + VIRTUAL_PROGRESSION_ITEM_NAMES.index(name)


def _appended_item_id(name: str, names: list[str], prior_count: int) -> int:
    return ITEMS_BASE_ID + prior_count + names.index(name)


_POKEDEX_ITEM_OFFSET = (
    NUM_TMS + len(KEY_ITEM_NAMES) + 1 + len(DEXSANITY_FILLER_ITEM_NAMES)
    + len(VIRTUAL_PROGRESSION_ITEM_NAMES)
)
_Z_CRYSTAL_ITEM_OFFSET = _POKEDEX_ITEM_OFFSET + len(POKEDEX_DIPLOMA_NAMES)
_ROADBLOCK_ITEM_OFFSET = _Z_CRYSTAL_ITEM_OFFSET + len(TYPE_Z_CRYSTAL_NAMES)
_TRAP_ITEM_OFFSET = _ROADBLOCK_ITEM_OFFSET + len(ROADBLOCK_ITEM_NAMES)


def _pokedex_diploma_item_id(name: str) -> int:
    return _appended_item_id(name, POKEDEX_DIPLOMA_NAMES, _POKEDEX_ITEM_OFFSET)


def _z_crystal_item_id(name: str) -> int:
    return _appended_item_id(name, TYPE_Z_CRYSTAL_NAMES, _Z_CRYSTAL_ITEM_OFFSET)


def _roadblock_item_id(name: str) -> int:
    return _appended_item_id(name, ROADBLOCK_ITEM_NAMES, _ROADBLOCK_ITEM_OFFSET)


def _trap_item_id(name: str) -> int:
    return _appended_item_id(name, TRAP_ITEM_NAMES, _TRAP_ITEM_OFFSET)


POKEDEX_HOSTAGE_FLAG_GATES: dict[int, tuple[int, ...]] = {
    _pokedex_diploma_item_id("Melemele Dex Diploma"): (
        KEY_ITEM_EVENT_FLAGS["Tauros Charge"],
    ),
    _pokedex_diploma_item_id("Akala Dex Diploma"): (
        KEY_ITEM_EVENT_FLAGS["Stoutland Search"],
        KEY_ITEM_EVENT_FLAGS["Charizard Glide"],
    ),
    _pokedex_diploma_item_id("Ula'ula Dex Diploma"): (
        KEY_ITEM_EVENT_FLAGS["Mudsdale Gallop"],
        KEY_ITEM_EVENT_FLAGS["Sharpedo Jet"],
    ),
    _pokedex_diploma_item_id("Alola Pokedex Diploma"): (
        KEY_ITEM_EVENT_FLAGS["Machamp Shove"],
    ),
}


# item_id (Kahuna Medallion only) -> real flag numbers to hold hostage.
# Built once here so memory_poll_loop doesn't need to re-derive it every
# tick. Deliberately excludes Trial Captain Emblems/Elite Four Tickets -
# see WATCHED_LOCATION_TRIGGERS/AP_ITEM_GRANTS below for why those 11
# have no real flag to hold hostage against.
HOSTAGE_FLAG_GATES: dict[int, tuple[int, ...]] = {
    _virtual_progression_item_id(_name): _flags for _name, _flags in KAHUNA_MEDALLION_FLAGS.items()
}


def _tm_item_id(tm_number: int) -> int:
    return ITEMS_BASE_ID + (tm_number - 1)


def _tm_location_id(tm_number: int) -> int:
    return LOCATIONS_BASE_ID + (tm_number - 1)


def _tm_game_item_id(tm_number: int) -> int:
    """Real Gen 7 in-game item id for TM01..TM100 (ItemStorage7SM.cs's
    "Machine" span: TM01-92=328-419, TM93-95=618-620, TM96-100=690-694)."""
    if 1 <= tm_number <= 92:
        return 328 + (tm_number - 1)
    if 93 <= tm_number <= 95:
        return 618 + (tm_number - 93)
    if 96 <= tm_number <= 100:
        return 690 + (tm_number - 96)
    raise ValueError(f"tm_number out of range: {tm_number}")


def _key_item_id(name: str) -> int:
    return ITEMS_BASE_ID + NUM_TMS + KEY_ITEM_NAMES.index(name)


def _key_item_location_id(name: str) -> int:
    return LOCATIONS_BASE_ID + NUM_TMS + KEY_ITEM_NAMES.index(name)


ZYGARDE_CELL_FILLER_ITEM_ID = ITEMS_BASE_ID + NUM_TMS + len(KEY_ITEM_NAMES)

# location_id -> ("flag", flag_number) | ("bag_pouch", pouch_name, game_item_id)
#              | ("zygarde_progress", cells_required) | ("dex", species_id)
#              | ("flags_all", (flag_number, ...)) | ("auto",)
WATCHED_LOCATION_TRIGGERS: dict[int, tuple] = {}

# item_id -> ("flag", flag_number) | ("bag", pouch_name, game_item_id, quantity)
#          | ("zygarde_cell",) | ("flags", (flag_number, ...)) | ("noop",)
AP_ITEM_GRANTS: dict[int, tuple] = {}

for _tm_number in range(1, NUM_TMS + 1):
    _game_item_id = _tm_game_item_id(_tm_number)
    WATCHED_LOCATION_TRIGGERS[_tm_location_id(_tm_number)] = ("bag_pouch", "tms_hms", _game_item_id)
    AP_ITEM_GRANTS[_tm_item_id(_tm_number)] = ("bag", "tms_hms", _game_item_id, 1)

for _key_item_name in KEY_ITEM_NAMES:
    _item_id = _key_item_id(_key_item_name)
    _location_id = _key_item_location_id(_key_item_name)
    if _key_item_name in KEY_ITEM_EVENT_FLAGS:
        _flag_number = KEY_ITEM_EVENT_FLAGS[_key_item_name]
        WATCHED_LOCATION_TRIGGERS[_location_id] = ("flag", _flag_number)
        AP_ITEM_GRANTS[_item_id] = ("flag", _flag_number)
    else:
        _game_item_id = KEY_ITEM_GAME_ITEM_IDS[_key_item_name]
        WATCHED_LOCATION_TRIGGERS[_location_id] = ("bag_pouch", "key_items", _game_item_id)
        AP_ITEM_GRANTS[_item_id] = ("bag", "key_items", _game_item_id, 1)

for _pool_index in range(NUM_ZYGARDE_CELL_LOCATIONS):
    _location_id = LOCATIONS_BASE_ID + NUM_TMS + len(KEY_ITEM_NAMES) + _pool_index
    WATCHED_LOCATION_TRIGGERS[_location_id] = ("zygarde_progress", _pool_index + 1)

AP_ITEM_GRANTS[ZYGARDE_CELL_FILLER_ITEM_ID] = ("zygarde_cell",)

for _filler_index, _filler_name in enumerate(DEXSANITY_FILLER_ITEM_NAMES):
    _filler_item_id = ITEMS_BASE_ID + NUM_TMS + len(KEY_ITEM_NAMES) + 1 + _filler_index
    _filler_game_item_id = DEXSANITY_FILLER_GAME_ITEM_IDS[_filler_name]
    AP_ITEM_GRANTS[_filler_item_id] = ("bag", "items", _filler_game_item_id, 1)

# Dexsanity: one location per National Dex species #1-807, checked live via
# the real Zukan7 "caught" bitflag array (read_pokedex_caught() below).
# Only meaningful when the corresponding AP world had `dexsanity` enabled
# at generation time; harmless to always poll otherwise (a nonexistent
# location id is simply never sent/accepted by the server).
for _species_id in range(1, NUM_DEXSANITY_SPECIES + 1):
    _location_id = LOCATIONS_BASE_ID + NUM_BASE_LOCATIONS + (_species_id - 1)
    WATCHED_LOCATION_TRIGGERS[_location_id] = ("dex", _species_id)

# Virtual Progression Gates: 4 Kahuna Medallions (real flag(s) reused for
# both detection and hostage-enforcement - see KAHUNA_MEDALLION_FLAGS/
# HOSTAGE_FLAG_GATES above) + 7 Trial Captain Emblems + 4 Elite Four
# Tickets (no known real per-NPC flag exists anywhere in the available
# PKHeX data for these 11 - see items.py's own comment - so they are
# auto-checked the moment this client successfully attaches to a live
# save, via the special ("auto",) trigger kind, and granted back as a
# ("noop",) write since there is no real flag to set for them).
for _vp_name in VIRTUAL_PROGRESSION_ITEM_NAMES:
    _vp_item_id = _virtual_progression_item_id(_vp_name)
    _vp_location_id = _virtual_progression_location_id(_vp_name)
    if _vp_name in KAHUNA_MEDALLION_FLAGS:
        _vp_flags = KAHUNA_MEDALLION_FLAGS[_vp_name]
        WATCHED_LOCATION_TRIGGERS[_vp_location_id] = (
            ("flag", _vp_flags[0]) if len(_vp_flags) == 1 else ("flags_all", _vp_flags)
        )
        AP_ITEM_GRANTS[_vp_item_id] = ("flags", _vp_flags)
    else:
        WATCHED_LOCATION_TRIGGERS[_vp_location_id] = ("auto",)
        AP_ITEM_GRANTS[_vp_item_id] = ("noop",)

_pokedex_location_offset = NUM_BASE_LOCATIONS + NUM_DEXSANITY_SPECIES + len(VIRTUAL_PROGRESSION_ITEM_NAMES)
for _index, (_diploma_name, _threshold) in enumerate(zip(POKEDEX_DIPLOMA_NAMES, POKEDEX_GATE_THRESHOLDS)):
    WATCHED_LOCATION_TRIGGERS[LOCATIONS_BASE_ID + _pokedex_location_offset + _index] = (
        "dex_count", _threshold
    )
    AP_ITEM_GRANTS[_pokedex_diploma_item_id(_diploma_name)] = ("noop",)

_z_crystal_location_offset = _pokedex_location_offset + len(POKEDEX_DIPLOMA_NAMES)
for _index, _crystal_name in enumerate(TYPE_Z_CRYSTAL_NAMES):
    _game_item_id = 776 + _index
    WATCHED_LOCATION_TRIGGERS[LOCATIONS_BASE_ID + _z_crystal_location_offset + _index] = (
        "bag_pouch", "z_crystals", _game_item_id
    )
    AP_ITEM_GRANTS[_z_crystal_item_id(_crystal_name)] = (
        "bag", "z_crystals", _game_item_id, 1
    )

_field_item_location_offset = _z_crystal_location_offset + len(TYPE_Z_CRYSTAL_NAMES)
for _index, _pickup in enumerate((*OVERWORLD_PICKUPS, *HIDDEN_PICKUPS)):
    WATCHED_LOCATION_TRIGGERS[
        LOCATIONS_BASE_ID + _field_item_location_offset + _index
    ] = ("flag", _pickup.flag)

_seen_dex_location_offset = _field_item_location_offset + len(OVERWORLD_PICKUPS) + len(HIDDEN_PICKUPS)
for _species_id in range(1, NUM_DEXSANITY_SPECIES + 1):
    WATCHED_LOCATION_TRIGGERS[
        LOCATIONS_BASE_ID + _seen_dex_location_offset + _species_id - 1
    ] = ("dex_seen", _species_id)

for _roadblock_name in ROADBLOCK_ITEM_NAMES:
    AP_ITEM_GRANTS[_roadblock_item_id(_roadblock_name)] = ("noop",)
AP_ITEM_GRANTS[_trap_item_id("Poison Trap")] = ("trap_status", PK7_STATUS_POISON)
AP_ITEM_GRANTS[_trap_item_id("Paralysis Trap")] = ("trap_status", PK7_STATUS_PARALYSIS)
AP_ITEM_GRANTS[_trap_item_id("Money Drain Trap")] = ("trap_money", MONEY_DRAIN_TRAP_PERCENT)

del _tm_number, _game_item_id, _key_item_name, _item_id, _location_id, _pool_index, _flag_number
del _filler_index, _filler_name, _filler_item_id, _filler_game_item_id, _species_id
del _vp_name, _vp_item_id, _vp_location_id, _vp_flags
del _index, _diploma_name, _threshold, _crystal_name, _roadblock_name
del _pickup


# ---------------------------------------------------------------------------
# FCRAM locating helpers
# ---------------------------------------------------------------------------

class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", wintypes.LPVOID),
        ("AllocationBase", wintypes.LPVOID),
        ("AllocationProtect", wintypes.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


MEM_COMMIT = 0x1000
PAGE_READWRITE = 0x04
PAGE_READONLY = 0x02


def find_fcram_base(pm: "pymem.Pymem") -> Optional[int]:
    """
    Walk the target process's virtual memory with VirtualQueryEx looking
    for a single committed, read/write region that is exactly
    FCRAM_SIZE_BYTES long. This is how Cheat Engine / Citra-memory-scanner
    tools locate FCRAM in practice, since Azahar does not export a symbol
    or fixed address for it.

    Returns the base address of that region, or None if no matching region
    was found (e.g. the emulator hasn't finished booting a game yet).
    """
    kernel32 = ctypes.windll.kernel32
    address = 0
    mbi = MEMORY_BASIC_INFORMATION()
    mbi_size = ctypes.sizeof(mbi)

    # Practical upper bound for a 64-bit process address space scan.
    max_address = 0x7FFFFFFFFFFF

    while address < max_address:
        result = kernel32.VirtualQueryEx(pm.process_handle, ctypes.c_void_p(address), ctypes.byref(mbi), mbi_size)
        if result == 0:
            break

        base_address = mbi.BaseAddress or 0

        if (
            mbi.State == MEM_COMMIT
            and mbi.Protect in (PAGE_READWRITE, PAGE_READONLY)
            and mbi.RegionSize == FCRAM_SIZE_BYTES
        ):
            return base_address

        if mbi.RegionSize == 0:
            break  # safety net against a stalled scan

        address = base_address + mbi.RegionSize

    return None


def attach_to_azahar() -> "pymem.Pymem":
    pm = pymem.Pymem(AZAHAR_PROCESS_NAME)
    logger.info(f"Attached to {AZAHAR_PROCESS_NAME} (pid {pm.process_id}).")
    return pm


# ---------------------------------------------------------------------------
# Save Data block locating (replaces polling a hardcoded FCRAM address)
# ---------------------------------------------------------------------------

def locate_save_block_base(
    pm: "pymem.Pymem",
    fcram_base: int,
    expected_zygarde_total: int = ZYGARDE_CELL_COUNT_USUM,
) -> list[int]:
    """
    Scan FCRAM for the live Save Data block and return every candidate
    base address that matches the expected Gen 7 USUM layout.

    Strategy: the block layout is fixed (see module docstring), so a real
    save block base `B` must satisfy, using PKHeX's own EventWork7USUM
    offsets:
        u16_at(B + EVENTWORK_BLOCK_OFFSET + ZYGARDE_CELL_TOTAL_WORK_INDEX*2)
            == expected_zygarde_total (100 once unlocked, 0 before that
            point in the story - pass 0 if you haven't reached Poni Island
            yet)
        u16_at(B + EVENTWORK_BLOCK_OFFSET + ZYGARDE_CELL_COLLECTED_WORK_INDEX*2)
            <= expected_zygarde_total

    We do one big read of all of FCRAM, then search that local buffer for
    the 2-byte "total" pattern (cheap - a handful of matches in 128 MiB),
    and validate each candidate against the "collected" field and a basic
    bag sanity check. This is the automatic version of the one-time
    "find the live Save Data block pointer" step described in the module
    docstring, so you don't have to hand-scan with Cheat Engine each time.

    Returns a list of absolute (host-process) candidate addresses, sorted.
    An empty list means nothing matched (try `expected_zygarde_total=0` if
    the save hasn't reached Zygarde Cells yet); more than one entry means
    the scan was ambiguous and you should verify manually or narrow it
    down (e.g. by also checking a known item quantity in the bag).
    """
    dump = pm.read_bytes(fcram_base, FCRAM_SIZE_BYTES)
    pattern = struct.pack("<H", expected_zygarde_total)

    candidates: list[int] = []
    search_from = 0
    total_field_offset = EVENTWORK_BLOCK_OFFSET + (ZYGARDE_CELL_TOTAL_WORK_INDEX * 2)
    collected_field_offset = EVENTWORK_BLOCK_OFFSET + (ZYGARDE_CELL_COLLECTED_WORK_INDEX * 2)

    while True:
        found_at = dump.find(pattern, search_from)
        if found_at == -1:
            break
        search_from = found_at + 1

        candidate_base = found_at - total_field_offset
        if candidate_base < 0 or candidate_base + MYITEM_BLOCK_LENGTH > len(dump):
            continue

        collected = struct.unpack_from("<H", dump, candidate_base + collected_field_offset)[0]
        if collected > expected_zygarde_total:
            continue

        if not _looks_like_bag(dump, candidate_base):
            continue

        candidates.append(fcram_base + candidate_base)

    return sorted(candidates)


def _looks_like_bag(dump: bytes, candidate_base: int) -> bool:
    """Sanity check the "items" pouch's first few slots: every packed u32
    slot must decode to an item id in a plausible range (there are ~2000
    distinct item ids in Gen 7) and a count within that pouch's max stack.
    An unallocated/garbage region will almost always fail this quickly.
    """
    pouch = POUCHES["items"]
    base = candidate_base + MYITEM_BLOCK_OFFSET + pouch.offset
    for slot in range(min(8, pouch.slot_count)):
        value = struct.unpack_from("<I", dump, base + slot * 4)[0]
        item_id, count, _, _ = decode_item_slot(value)
        if item_id > 2000 or count > pouch.max_stack:
            return False
    return True


def get_save_block_base(pm: "pymem.Pymem", fcram_base: int) -> Optional[int]:
    """Resolve the live Save Data block's address, preferring the manual
    override (see SAVE_BLOCK_FCRAM_OFFSET_OVERRIDE above) if one is set,
    falling back to the automatic scan otherwise.
    """
    if SAVE_BLOCK_FCRAM_OFFSET_OVERRIDE is not None:
        return fcram_base + SAVE_BLOCK_FCRAM_OFFSET_OVERRIDE

    candidates = locate_save_block_base(pm, fcram_base)
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        logger.info("No Save Data block candidates found yet (story not far enough, or save not loaded).")
    else:
        logger.warning(f"Save Data block scan was ambiguous: {[hex(c) for c in candidates]}.")
    return None


# ---------------------------------------------------------------------------
# Item slot packing (InventoryItem7.GetValue / InventoryPouch7)
# ---------------------------------------------------------------------------

def decode_item_slot(value: int) -> tuple[int, int, bool, int]:
    """Unpack a raw 32-bit bag slot into (item_id, count, is_new, free_space_index)."""
    item_id = value & 0x3FF
    count = (value >> 10) & 0x3FF
    is_new = bool(value & 0x4000_0000)
    free_space_index = (value >> 20) & 0x3FF
    return item_id, count, is_new, free_space_index


def encode_item_slot(item_id: int, count: int, is_new: bool = False, free_space_index: int = 0) -> int:
    """Pack (item_id, count, is_new, free_space_index) into a raw 32-bit bag slot."""
    value = (item_id & 0x3FF)
    value |= (count & 0x3FF) << 10
    value |= (free_space_index & 0x3FF) << 20
    if is_new:
        value |= 0x4000_0000
    return value


# ---------------------------------------------------------------------------
# Event Flags / Zygarde Cells / Bag reading & writing
# ---------------------------------------------------------------------------

def read_event_flag(pm: "pymem.Pymem", save_block_base: int, flag_number: int) -> bool:
    """Read one bit out of the EventWork FlagSpan (EventWork7.GetEventFlag)."""
    if not 0 <= flag_number < EVENTWORK_FLAG_COUNT:
        raise ValueError(f"flag_number {flag_number} out of range (0..{EVENTWORK_FLAG_COUNT - 1})")
    byte_index, bit_index = divmod(flag_number, 8)
    address = save_block_base + EVENTWORK_BLOCK_OFFSET + EVENTWORK_FLAG_BYTE_OFFSET + byte_index
    byte_value = pm.read_bytes(address, 1)[0]
    return bool(byte_value & (1 << bit_index))


def read_event_flag_bits(pm: "pymem.Pymem", save_block_base: int) -> bytes:
    """Read the complete EventWork flag span in one process-memory call."""
    address = save_block_base + EVENTWORK_BLOCK_OFFSET + EVENTWORK_FLAG_BYTE_OFFSET
    return pm.read_bytes(address, EVENTWORK_FLAG_BYTE_LENGTH)


def event_flag_bits_contain(flags: bytes, flag_number: int) -> bool:
    if not 0 <= flag_number < EVENTWORK_FLAG_COUNT:
        raise ValueError(f"flag_number {flag_number} out of range (0..{EVENTWORK_FLAG_COUNT - 1})")
    byte_index, bit_index = divmod(flag_number, 8)
    return bool(flags[byte_index] & (1 << bit_index))


def set_event_flag(pm: "pymem.Pymem", save_block_base: int, flag_number: int, value: bool = True) -> None:
    """Write one bit into the EventWork FlagSpan (EventWork7.SetEventFlag)."""
    if not 0 <= flag_number < EVENTWORK_FLAG_COUNT:
        raise ValueError(f"flag_number {flag_number} out of range (0..{EVENTWORK_FLAG_COUNT - 1})")
    byte_index, bit_index = divmod(flag_number, 8)
    address = save_block_base + EVENTWORK_BLOCK_OFFSET + EVENTWORK_FLAG_BYTE_OFFSET + byte_index
    byte_value = pm.read_bytes(address, 1)[0]
    if value:
        byte_value |= (1 << bit_index)
    else:
        byte_value &= ~(1 << bit_index)
    pm.write_bytes(address, bytes([byte_value & 0xFF]), 1)


def read_pokedex_caught(pm: "pymem.Pymem", save_block_base: int, species_id: int) -> bool:
    """
    Read the real Zukan7 "caught" bit for `species_id` (1-based National
    Dex id, 1..807 for USUM). Mirrors Zukan.GetCaught(species) =>
    GetFlag(OFS_CAUGHT, species - 1) from PKHeX.Core/Saves/Substructures/
    PokeDex/Zukan7.cs / Zukan.cs, using the exact same LSB-first
    byte/bit convention as read_event_flag() above (FlagUtil.GetFlag).
    """
    if not 1 <= species_id <= NUM_DEXSANITY_SPECIES:
        raise ValueError(f"species_id out of range (1..{NUM_DEXSANITY_SPECIES}): {species_id}")
    bit_index = species_id - 1
    byte_index, bit_in_byte = divmod(bit_index, 8)
    address = save_block_base + ZUKAN_BLOCK_OFFSET + ZUKAN_OFS_CAUGHT + byte_index
    byte_value = pm.read_bytes(address, 1)[0]
    return bool(byte_value & (1 << bit_in_byte))


def read_pokedex_caught_bits(pm: "pymem.Pymem", save_block_base: int) -> bytes:
    """Read the complete #1-807 caught bitset with one process-memory call."""
    byte_count = (NUM_DEXSANITY_SPECIES + 7) // 8
    address = save_block_base + ZUKAN_BLOCK_OFFSET + ZUKAN_OFS_CAUGHT
    return pm.read_bytes(address, byte_count)


def pokedex_bits_contain_species(caught_bits: bytes, species_id: int) -> bool:
    """Check one species against a bitset returned by read_pokedex_caught_bits()."""
    if not 1 <= species_id <= NUM_DEXSANITY_SPECIES:
        raise ValueError(f"species_id out of range (1..{NUM_DEXSANITY_SPECIES}): {species_id}")
    bit_index = species_id - 1
    byte_index, bit_in_byte = divmod(bit_index, 8)
    return bool(caught_bits[byte_index] & (1 << bit_in_byte))


def count_pokedex_caught_bits(caught_bits: bytes) -> int:
    """Count #1-807 caught species in an already-read Zukan7 bitset."""
    byte_count = (NUM_DEXSANITY_SPECIES + 7) // 8
    if len(caught_bits) != byte_count:
        raise ValueError(f"Expected {byte_count} Pokédex caught bytes, got {len(caught_bits)}.")
    raw = bytearray(caught_bits)
    unused_bits = byte_count * 8 - NUM_DEXSANITY_SPECIES
    if unused_bits:
        raw[-1] &= (1 << (8 - unused_bits)) - 1
    return sum(byte.bit_count() for byte in raw)


def count_pokedex_caught(pm: "pymem.Pymem", save_block_base: int) -> int:
    """Count caught National Dex species #1-807 from the Zukan7 bitset."""
    return count_pokedex_caught_bits(read_pokedex_caught_bits(pm, save_block_base))


def read_money(pm: "pymem.Pymem", save_block_base: int) -> int:
    """Read the real Poke Dollar amount (Misc7.Money, a u32 little-endian value)."""
    address = save_block_base + MISC_BLOCK_OFFSET + MISC_OFS_MONEY
    return struct.unpack("<I", pm.read_bytes(address, 4))[0]


def set_money(pm: "pymem.Pymem", save_block_base: int, amount: int) -> None:
    """
    Write a new Poke Dollar amount (Misc7.Money). Mirrors that same
    property's own setter clamp (`if (value > 9_999_999) value =
    9_999_999;`) so this client can never write an out-of-range value
    that the game itself wouldn't have allowed.
    """
    address = save_block_base + MISC_BLOCK_OFFSET + MISC_OFS_MONEY
    clamped = min(max(amount, 0), MONEY_MAX_VALUE)
    pm.write_bytes(address, struct.pack("<I", clamped), 4)


def _crypt_pk7_party_stats(data: bytes, encryption_constant: int) -> bytes:
    """XOR-decrypt or re-encrypt PK7's separately encrypted party-stat tail."""
    if len(data) != PK7_PARTY_STATS_LENGTH or len(data) % 2:
        raise ValueError(f"Expected {PK7_PARTY_STATS_LENGTH} party-stat bytes, got {len(data)}.")
    result = bytearray(data)
    seed = encryption_constant
    for offset in range(0, len(result), 2):
        seed = (0x41C64E6D * seed + 0x6073) & 0xFFFFFFFF
        value = struct.unpack_from("<H", result, offset)[0] ^ (seed >> 16)
        struct.pack_into("<H", result, offset, value)
    return bytes(result)


def read_party_count(pm: "pymem.Pymem", save_block_base: int) -> int:
    address = save_block_base + PARTY_BLOCK_OFFSET + PARTY_COUNT_OFFSET
    return min(pm.read_bytes(address, 1)[0], PARTY_RECORD_COUNT)


def _read_party_stats(pm: "pymem.Pymem", save_block_base: int, slot: int) -> tuple[int, bytearray]:
    if not 0 <= slot < PARTY_RECORD_COUNT:
        raise ValueError(f"Party slot out of range: {slot}")
    record = save_block_base + PARTY_BLOCK_OFFSET + slot * PARTY_RECORD_SIZE
    encryption_constant = struct.unpack(
        "<I", pm.read_bytes(record + PK7_ENCRYPTION_CONSTANT_OFFSET, 4)
    )[0]
    encrypted = pm.read_bytes(record + PK7_PARTY_STATS_OFFSET, PK7_PARTY_STATS_LENGTH)
    return encryption_constant, bytearray(_crypt_pk7_party_stats(encrypted, encryption_constant))


def _write_party_stats(
    pm: "pymem.Pymem",
    save_block_base: int,
    slot: int,
    encryption_constant: int,
    stats: bytearray,
) -> None:
    record = save_block_base + PARTY_BLOCK_OFFSET + slot * PARTY_RECORD_SIZE
    encrypted = _crypt_pk7_party_stats(bytes(stats), encryption_constant)
    pm.write_bytes(record + PK7_PARTY_STATS_OFFSET, encrypted, len(encrypted))


def read_party_current_hp(pm: "pymem.Pymem", save_block_base: int) -> list[int]:
    hp_offset = PK7_CURRENT_HP_OFFSET - PK7_PARTY_STATS_OFFSET
    result: list[int] = []
    for slot in range(read_party_count(pm, save_block_base)):
        _ec, stats = _read_party_stats(pm, save_block_base, slot)
        result.append(struct.unpack_from("<H", stats, hp_offset)[0])
    return result


def faint_party(pm: "pymem.Pymem", save_block_base: int) -> int:
    """Set every occupied party Pokémon's current HP to zero."""
    hp_offset = PK7_CURRENT_HP_OFFSET - PK7_PARTY_STATS_OFFSET
    changed = 0
    for slot in range(read_party_count(pm, save_block_base)):
        encryption_constant, stats = _read_party_stats(pm, save_block_base, slot)
        if struct.unpack_from("<H", stats, hp_offset)[0] == 0:
            continue
        struct.pack_into("<H", stats, hp_offset, 0)
        _write_party_stats(pm, save_block_base, slot, encryption_constant, stats)
        changed += 1
    return changed


def apply_lead_status(pm: "pymem.Pymem", save_block_base: int, status_bit: int) -> bool:
    """Apply a persistent status bit to the lead occupied party Pokémon."""
    if read_party_count(pm, save_block_base) == 0:
        return False
    encryption_constant, stats = _read_party_stats(pm, save_block_base, 0)
    status_offset = PK7_STATUS_OFFSET - PK7_PARTY_STATS_OFFSET
    status = struct.unpack_from("<I", stats, status_offset)[0]
    new_status = status | status_bit
    if new_status == status:
        return True
    struct.pack_into("<I", stats, status_offset, new_status)
    _write_party_stats(pm, save_block_base, 0, encryption_constant, stats)
    return True


def read_zygarde_progress(pm: "pymem.Pymem", save_block_base: int) -> tuple[int, int]:
    """Return (collected, total) Zygarde Cells (EventWork7.ZygardeCellCount/Total)."""
    collected_addr = save_block_base + EVENTWORK_BLOCK_OFFSET + (ZYGARDE_CELL_COLLECTED_WORK_INDEX * 2)
    total_addr = save_block_base + EVENTWORK_BLOCK_OFFSET + (ZYGARDE_CELL_TOTAL_WORK_INDEX * 2)
    collected = struct.unpack("<H", pm.read_bytes(collected_addr, 2))[0]
    total = struct.unpack("<H", pm.read_bytes(total_addr, 2))[0]
    return collected, total


def read_pouch(pm: "pymem.Pymem", save_block_base: int, pouch_name: str) -> list[tuple[int, int, bool, int]]:
    """Read every slot of one bag pouch as decoded (item_id, count, is_new, free_space_index) tuples."""
    pouch = POUCHES[pouch_name]
    base = save_block_base + MYITEM_BLOCK_OFFSET + pouch.offset
    raw = pm.read_bytes(base, pouch.slot_count * 4)
    return [decode_item_slot(struct.unpack_from("<I", raw, i * 4)[0]) for i in range(pouch.slot_count)]


def bag_pouch_contains(pm: "pymem.Pymem", save_block_base: int, pouch_name: str, game_item_id: int) -> bool:
    """True if `game_item_id` currently occupies a nonzero-count slot in
    `pouch_name` - used to detect real TM/Key Item pickups (WATCHED_LOCATION_
    TRIGGERS' ("bag_pouch", ...) entries) since there's no dedicated flag
    for most individual overworld item pickups."""
    return any(
        slot_item_id == game_item_id and slot_count > 0
        for slot_item_id, slot_count, _is_new, _free_space_index in read_pouch(pm, save_block_base, pouch_name)
    )


def grant_item(pm: "pymem.Pymem", save_block_base: int, pouch_name: str, item_id: int, quantity: int = 1) -> bool:
    """
    Add `quantity` of `item_id` to the given pouch, mirroring the "existing
    item -> bump count, else fill the first empty slot" logic that
    USUMCheatMenu-master/Sources/items.c uses for its "All Items"-style
    cheats. Returns True on success, False if the pouch is full and the
    item wasn't already present.
    """
    pouch = POUCHES[pouch_name]
    base = save_block_base + MYITEM_BLOCK_OFFSET + pouch.offset
    raw = pm.read_bytes(base, pouch.slot_count * 4)

    first_empty_slot: Optional[int] = None
    for slot in range(pouch.slot_count):
        value = struct.unpack_from("<I", raw, slot * 4)[0]
        slot_item_id, slot_count, is_new, free_space_index = decode_item_slot(value)

        if slot_item_id == item_id:
            new_count = min(slot_count + quantity, pouch.max_stack)
            new_value = encode_item_slot(item_id, new_count, is_new=True, free_space_index=free_space_index)
            pm.write_bytes(base + slot * 4, struct.pack("<I", new_value), 4)
            return True

        if first_empty_slot is None and slot_item_id == 0 and slot_count == 0:
            first_empty_slot = slot

    if first_empty_slot is None:
        logger.warning(f"Pouch '{pouch_name}' is full - could not grant item {item_id}.")
        return False

    new_value = encode_item_slot(item_id, min(quantity, pouch.max_stack), is_new=True)
    pm.write_bytes(base + first_empty_slot * 4, struct.pack("<I", new_value), 4)
    return True


def ensure_item_quantity(
    pm: "pymem.Pymem",
    save_block_base: int,
    pouch_name: str,
    item_id: int,
    minimum_quantity: int,
) -> bool:
    """
    Ensure a bag item has at least ``minimum_quantity`` without adding more
    every time the client reconnects. Returns False only when the pouch is
    full and the item does not already exist.
    """
    pouch = POUCHES[pouch_name]
    base = save_block_base + MYITEM_BLOCK_OFFSET + pouch.offset
    raw = pm.read_bytes(base, pouch.slot_count * 4)

    for slot in range(pouch.slot_count):
        value = struct.unpack_from("<I", raw, slot * 4)[0]
        slot_item_id, slot_count, is_new, free_space_index = decode_item_slot(value)
        if slot_item_id != item_id:
            continue
        if slot_count >= minimum_quantity:
            return True
        new_value = encode_item_slot(
            item_id,
            min(minimum_quantity, pouch.max_stack),
            is_new=True,
            free_space_index=free_space_index,
        )
        pm.write_bytes(base + slot * 4, struct.pack("<I", new_value), 4)
        return True

    return grant_item(pm, save_block_base, pouch_name, item_id, minimum_quantity)


def increment_zygarde_cell_count(pm: "pymem.Pymem", save_block_base: int) -> Optional[int]:
    """
    Grant one Zygarde Cell: bump EventWork7's ZygardeCellCount work value by
    one (clamped at ZygardeCellTotal) and mark the next unused slot in the
    per-cell collected-order array (work index 198+i, EventWork7USUM's
    per-cell array) as collected. There is no public mapping from array
    index -> real overworld cell location (see module docstring), so this
    is an honest aggregate-progress grant rather than a location-accurate
    one. Returns the new collected count, or None if already maxed out.
    """
    collected, total = read_zygarde_progress(pm, save_block_base)
    if collected >= total:
        logger.warning("Zygarde Cell count is already at its maximum - nothing to grant.")
        return None

    new_collected = collected + 1
    collected_addr = save_block_base + EVENTWORK_BLOCK_OFFSET + (ZYGARDE_CELL_COLLECTED_WORK_INDEX * 2)
    pm.write_bytes(collected_addr, struct.pack("<H", new_collected), 2)

    # Mark the (collected)-th per-cell slot (0-indexed) as collected, mirroring
    # EventWork7's GetZygardeCell/SetZygardeCell nonzero-once-collected convention.
    cell_slot_addr = save_block_base + EVENTWORK_BLOCK_OFFSET + ((ZYGARDE_CELL_ARRAY_WORK_INDEX + collected) * 2)
    pm.write_bytes(cell_slot_addr, struct.pack("<H", 1), 2)

    return new_collected


# ---------------------------------------------------------------------------
# Archipelago client
# ---------------------------------------------------------------------------

class USUMCommandProcessor(ClientCommandProcessor):
    def _cmd_fcram(self):
        """Print the currently located FCRAM base address, if any."""
        if isinstance(self.ctx, USUMContext) and self.ctx.fcram_base is not None:
            self.output(f"FCRAM base: {hex(self.ctx.fcram_base)}")
        else:
            self.output("FCRAM base not located yet - is a game running in Azahar?")

    def _cmd_saveblock(self):
        """Print the currently located Save Data block base address, and
        the FCRAM-relative offset to feed into SAVE_BLOCK_FCRAM_OFFSET_OVERRIDE."""
        ctx = self.ctx
        if isinstance(ctx, USUMContext) and ctx.save_block_base is not None and ctx.fcram_base is not None:
            offset = ctx.save_block_base - ctx.fcram_base
            self.output(f"Save Data block base: {hex(ctx.save_block_base)} (FCRAM offset {hex(offset)})")
        else:
            self.output("Save Data block not located yet - is a save file loaded in-game?")

    def _cmd_zygarde(self):
        """Print current Zygarde Cell progress."""
        ctx = self.ctx
        if isinstance(ctx, USUMContext) and ctx.pm is not None and ctx.save_block_base is not None:
            collected, total = read_zygarde_progress(ctx.pm, ctx.save_block_base)
            self.output(f"Zygarde Cells: {collected}/{total}")
        else:
            self.output("Save Data block not located yet.")

    def _cmd_money(self):
        """Print current Poke Dollars and the active wealth_management mode."""
        ctx = self.ctx
        if isinstance(ctx, USUMContext) and ctx.pm is not None and ctx.save_block_base is not None:
            amount = read_money(ctx.pm, ctx.save_block_base)
            mode = ctx.slot_data.get("wealth_management", WEALTH_MANAGEMENT_VANILLA)
            mode_name = {
                WEALTH_MANAGEMENT_VANILLA: "Vanilla",
                WEALTH_MANAGEMENT_RICH_START: "Rich_Start",
                WEALTH_MANAGEMENT_INFINITE_WEALTH: "Infinite_Wealth",
            }.get(mode, f"unknown ({mode})")
            self.output(f"Poke Dollars: {amount:,} (wealth_management={mode_name})")
        else:
            self.output("Save Data block not located yet.")


class USUMContext(CommonContext):
    command_processor = USUMCommandProcessor
    game = "Pokemon Ultra Sun and Ultra Moon"
    items_handling = 0b111  # receive all items, including our own/starting

    def __init__(self, server_address: Optional[str], password: Optional[str]):
        super().__init__(server_address, password)
        self.pm: Optional["pymem.Pymem"] = None
        self.fcram_base: Optional[int] = None
        self.save_block_base: Optional[int] = None
        self._checked_locations_sent: set[int] = set()
        self.items_applied_count = 0  # how many of ctx.items_received we've written into the bag
        self.slot_data: dict = {}  # this player's fill_slot_data() dict, populated on "Connected"
        self.rich_start_applied = False  # wealth_management == "rich_start": only ever set money once
        self.sos_orbs_applied = False  # boosted SOS mode: ensure an Orb stack once
        self.pending_death_link = False
        self.previous_party_alive: Optional[bool] = None
        self.suppress_next_blackout = False

    async def server_auth(self, password_requested: bool = False):
        if password_requested and not self.password:
            await super(USUMContext, self).server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    def on_package(self, cmd: str, args: dict) -> None:
        if cmd == "Connected":
            logger.info("Connected to Archipelago server.")
            self.slot_data = args.get("slot_data") or {}
        elif cmd == "RoomUpdate":
            pass

    def on_deathlink(self, data: dict) -> None:
        super().on_deathlink(data)
        if self.slot_data.get("death_link"):
            self.pending_death_link = True


# ---------------------------------------------------------------------------
# Memory polling loop
# ---------------------------------------------------------------------------

def _apply_pending_items(ctx: "USUMContext") -> None:
    """Write any newly-received Archipelago items into the save that we
    haven't already applied, using AP_ITEM_GRANTS. Items with no mapping
    are skipped (and logged) but still counted as "applied" so we don't
    retry them forever.
    """
    pending = ctx.items_received[ctx.items_applied_count:]
    for network_item in pending:
        grant = AP_ITEM_GRANTS.get(network_item.item)
        if grant is None:
            logger.warning(f"No grant mapping for received AP item id {network_item.item} - skipping.")
            ctx.items_applied_count += 1
            continue

        kind = grant[0]
        if kind == "bag":
            native_locations = ctx.slot_data.get("native_field_location_ids", ())
            if (
                network_item.player == ctx.slot
                and network_item.location in native_locations
            ):
                trigger = WATCHED_LOCATION_TRIGGERS.get(network_item.location)
                if trigger is None or trigger[0] != "flag":
                    raise ValueError(
                        f"Invalid native field pickup location {network_item.location}"
                    )
                if read_event_flag(ctx.pm, ctx.save_block_base, trigger[1]):
                    logger.info(
                        "Native pickup at location %s was already awarded by the game.",
                        network_item.location,
                    )
                    ctx.items_applied_count += 1
                    continue
            _, pouch_name, game_item_id, quantity = grant
            if not grant_item(ctx.pm, ctx.save_block_base, pouch_name, game_item_id, quantity):
                logger.warning("Could not grant item %s: '%s' pouch is full; retrying later.",
                               game_item_id, pouch_name)
                break
            logger.info(f"Granted {quantity}x item {game_item_id} into '{pouch_name}' pouch.")
        elif kind == "flag":
            _, flag_number = grant
            set_event_flag(ctx.pm, ctx.save_block_base, flag_number, True)
            logger.info(f"Set event flag {flag_number}.")
        elif kind == "flags":
            # Multi-flag grant (Kahuna Medallion (Olivia)/(Nanu) - AND-gates
            # two ride-ability flags, see KAHUNA_MEDALLION_FLAGS above).
            _, flag_numbers = grant
            for flag_number in flag_numbers:
                set_event_flag(ctx.pm, ctx.save_block_base, flag_number, True)
            logger.info(f"Set event flags {list(flag_numbers)}.")
        elif kind == "zygarde_cell":
            new_count = increment_zygarde_cell_count(ctx.pm, ctx.save_block_base)
            if new_count is not None:
                logger.info(f"Granted a Zygarde Cell (now {new_count} collected).")
        elif kind == "noop":
            # Trial Captain Emblem / Elite Four Ticket - no known real
            # per-NPC event flag exists to set (see items.py's own
            # comment); this item is a purely virtual AP logic item.
            logger.info(
                f"Granted virtual progression item id {network_item.item} "
                "(no real in-game flag/bag slot - logic-only item)."
            )
        elif kind == "trap_status":
            _, status_bit = grant
            if apply_lead_status(ctx.pm, ctx.save_block_base, status_bit):
                logger.info(f"Applied status trap 0x{status_bit:X} to the lead Pokémon.")
            else:
                logger.warning("Could not apply status trap because the party is empty.")
        elif kind == "trap_money":
            _, percentage = grant
            current = read_money(ctx.pm, ctx.save_block_base)
            drained = current * percentage // 100
            set_money(ctx.pm, ctx.save_block_base, current - drained)
            logger.info(f"Money Drain Trap removed {drained:,} Poké Dollars ({percentage}%).")
        else:
            logger.warning(f"Unknown grant kind {kind!r} for AP item id {network_item.item} - skipping.")

        ctx.items_applied_count += 1


async def memory_poll_loop(ctx: USUMContext) -> None:
    """
    Every POLL_INTERVAL_SECONDS: (re)attach to Azahar, (re)locate FCRAM and
    the live Save Data block, then, IN THIS ORDER (order matters - see the
    "hostage enforcement" step's own comment below for why):
      1. check every trigger in WATCHED_LOCATION_TRIGGERS (event flags,
         real TM/Key Item bag pickups, Zygarde Cell aggregate progress,
         Dexsanity's per-species Zukan7 "caught" bits, Virtual Progression
         Gate flags/auto-checks) and report newly-satisfied ones as
         location checks.
      2. write any newly-received Archipelago items into the save (flags,
         Bag pouches, or the Zygarde Cell counter, depending on grant
         kind) via _apply_pending_items().
      3. (only when `virtual_progression_gates` was enabled at generation,
         per this player's slot_data) hostage-enforcement: for every
         Kahuna Medallion the player has NOT yet received back from the
         Archipelago server, force its real ride-ability-chain flag(s)
         (HOSTAGE_FLAG_GATES) back to False, re-blocking that island's
         ferry NPC in-game even though the player already beat the real
         Kahuna trial. This step MUST run after steps 1-2 in the same
         tick: step 1 needs to see the flag naturally flip True (from
         real trial completion) at least once in order to ever check
         that Kahuna Medallion location, and step 2 needs the chance to
         set the flag back True first if the AP item was *just* granted
         this same tick - only after both of those have had their chance
         does it become safe to clamp the flag back down.
      4. wealth_management (from slot_data, WEALTH_MANAGEMENT_* ints -
         see options.py's WealthManagement Choice): "Vanilla" does
         nothing; "Rich_Start" sets Poke Dollars to MONEY_MAX_VALUE
         exactly once (guarded by ctx.rich_start_applied) and never
         touches money again; "Infinite_Wealth" re-checks/re-sets money
         to MONEY_MAX_VALUE on every single tick, permanently freezing it.
         Independent of steps 1-3 (money is orthogonal to progression
         flags), so ordering relative to them doesn't matter.
    """
    while not ctx.exit_event.is_set():
        try:
            if ctx.pm is None:
                ctx.pm = attach_to_azahar()

            if ctx.fcram_base is None:
                ctx.fcram_base = find_fcram_base(ctx.pm)
                if ctx.fcram_base is None:
                    logger.info("Waiting for FCRAM to appear (is a game booted in Azahar?)...")
                    await asyncio.sleep(POLL_INTERVAL_SECONDS)
                    continue
                logger.info(f"Located FCRAM base at {hex(ctx.fcram_base)}.")

            if ctx.save_block_base is None:
                ctx.save_block_base = get_save_block_base(ctx.pm, ctx.fcram_base)
                if ctx.save_block_base is None:
                    await asyncio.sleep(POLL_INTERVAL_SECONDS)
                    continue
                logger.info(f"Located Save Data block at {hex(ctx.save_block_base)}.")

            newly_checked: list[int] = []
            zygarde_progress_cache: Optional[tuple[int, int]] = None
            caught_count_cache: Optional[int] = None
            caught_bits_cache: Optional[bytes] = None
            seen_bits_cache: Optional[bytes] = None
            event_flag_bits_cache: Optional[bytes] = None
            pouch_item_cache: dict[str, set[int]] = {}
            for location_id, trigger in WATCHED_LOCATION_TRIGGERS.items():
                if location_id in ctx._checked_locations_sent:
                    continue

                kind = trigger[0]
                if kind == "dex" and not ctx.slot_data.get("dexsanity"):
                    continue
                if kind == "dex_seen" and not ctx.slot_data.get("seen_dexsanity"):
                    continue
                if kind == "flag":
                    if event_flag_bits_cache is None:
                        event_flag_bits_cache = read_event_flag_bits(ctx.pm, ctx.save_block_base)
                    satisfied = event_flag_bits_contain(event_flag_bits_cache, trigger[1])
                elif kind == "flags_all":
                    if event_flag_bits_cache is None:
                        event_flag_bits_cache = read_event_flag_bits(ctx.pm, ctx.save_block_base)
                    satisfied = all(
                        event_flag_bits_contain(event_flag_bits_cache, flag)
                        for flag in trigger[1]
                    )
                elif kind == "bag_pouch":
                    _, pouch_name, game_item_id = trigger
                    if pouch_name not in pouch_item_cache:
                        pouch_item_cache[pouch_name] = {
                            slot[0]
                            for slot in read_pouch(ctx.pm, ctx.save_block_base, pouch_name)
                            if slot[0] and slot[1]
                        }
                    satisfied = game_item_id in pouch_item_cache[pouch_name]
                elif kind == "zygarde_progress":
                    if zygarde_progress_cache is None:
                        zygarde_progress_cache = read_zygarde_progress(ctx.pm, ctx.save_block_base)
                    satisfied = zygarde_progress_cache[0] >= trigger[1]
                elif kind == "dex":
                    if caught_bits_cache is None:
                        caught_bits_cache = read_pokedex_caught_bits(ctx.pm, ctx.save_block_base)
                    satisfied = pokedex_bits_contain_species(caught_bits_cache, trigger[1])
                elif kind == "dex_seen":
                    if seen_bits_cache is None:
                        seen_bits_cache = read_pokedex_seen_bits(ctx.pm, ctx.save_block_base)
                    satisfied = pokedex_seen_bits_contain_species(seen_bits_cache, trigger[1])
                elif kind == "dex_count":
                    if caught_count_cache is None:
                        if caught_bits_cache is None:
                            caught_bits_cache = read_pokedex_caught_bits(ctx.pm, ctx.save_block_base)
                        caught_count_cache = count_pokedex_caught_bits(caught_bits_cache)
                    satisfied = caught_count_cache >= trigger[1]
                elif kind == "auto":
                    # Trial Captain Emblem / Elite Four Ticket locations:
                    # no real per-NPC flag exists to poll (see items.py's
                    # own comment), so these are checked immediately the
                    # first time we have a live save block to poll at all.
                    satisfied = True
                else:
                    satisfied = False

                if satisfied:
                    ctx._checked_locations_sent.add(location_id)
                    newly_checked.append(location_id)

            if newly_checked:
                await ctx.send_msgs([{"cmd": "LocationChecks", "locations": newly_checked}])
                logger.info(f"Sent LocationChecks for {newly_checked}.")

            if ctx.items_applied_count < len(ctx.items_received):
                _apply_pending_items(ctx)

            # ---- DeathLink ------------------------------------------------
            death_link_enabled = bool(ctx.slot_data.get("death_link"))
            if death_link_enabled and "DeathLink" not in ctx.tags:
                await ctx.update_death_link(True)

            if death_link_enabled and ctx.pending_death_link:
                ctx.pending_death_link = False
                ctx.suppress_next_blackout = True
                fainted = faint_party(ctx.pm, ctx.save_block_base)
                logger.info(f"DeathLink: fainted {fainted} occupied party Pokémon.")

            party_hp = read_party_current_hp(ctx.pm, ctx.save_block_base)
            party_alive = bool(party_hp) and any(hp > 0 for hp in party_hp)
            if (
                death_link_enabled
                and ctx.previous_party_alive is True
                and not party_alive
            ):
                if ctx.suppress_next_blackout:
                    ctx.suppress_next_blackout = False
                else:
                    player_name = ctx.player_names.get(ctx.slot, "The USUM player")
                    await ctx.send_death(f"{player_name}'s party was wiped out!")
            if party_alive:
                ctx.suppress_next_blackout = False
            ctx.previous_party_alive = party_alive

            # ---- step 3: Virtual Progression Gate hostage enforcement ---
            # Only active when this player's own generated world actually
            # has the option on (slot_data is populated once "Connected"
            # is received) - otherwise these flags are real, ordinary
            # ride-ability unlocks with no Kahuna Medallion item to wait
            # for, and must never be touched.
            if ctx.slot_data.get("virtual_progression_gates") and ctx.save_block_base is not None:
                received_item_ids = {network_item.item for network_item in ctx.items_received}
                for gated_item_id, flag_numbers in HOSTAGE_FLAG_GATES.items():
                    if gated_item_id in received_item_ids:
                        continue  # Already granted back - leave the real flag(s) alone.
                    for flag_number in flag_numbers:
                        if read_event_flag(ctx.pm, ctx.save_block_base, flag_number):
                            set_event_flag(ctx.pm, ctx.save_block_base, flag_number, False)
                            logger.info(
                                f"Held hostage: re-blocked event flag {flag_number} until its "
                                "Kahuna Medallion is received from Archipelago."
                            )

            # Pokédex gates reuse the same verified island-checkpoint flags
            # rather than guessing undocumented story flags. The matching
            # diploma is locked to its 50/150/300/500 caught-species check.
            if ctx.slot_data.get("pokedex_gates") and ctx.save_block_base is not None:
                received_item_ids = {network_item.item for network_item in ctx.items_received}
                for gated_item_id, flag_numbers in POKEDEX_HOSTAGE_FLAG_GATES.items():
                    if gated_item_id in received_item_ids:
                        continue
                    for flag_number in flag_numbers:
                        if read_event_flag(ctx.pm, ctx.save_block_base, flag_number):
                            set_event_flag(ctx.pm, ctx.save_block_base, flag_number, False)
                            logger.info(
                                f"Pokédex gate: held event flag {flag_number} until its "
                                "caught-species diploma is received."
                            )

            # ---- step 4: wealth_management ------------------------------
            # WealthManagement.option_vanilla/option_rich_start/
            # option_infinite_wealth == 0/1/2 (options.py) - slot_data
            # stores the raw Choice int, same as every other option here.
            if ctx.save_block_base is not None:
                wealth_mode = ctx.slot_data.get("wealth_management", WEALTH_MANAGEMENT_VANILLA)
                if wealth_mode == WEALTH_MANAGEMENT_RICH_START:
                    if not ctx.rich_start_applied:
                        set_money(ctx.pm, ctx.save_block_base, MONEY_MAX_VALUE)
                        ctx.rich_start_applied = True
                        logger.info(f"Rich Start: set Poke Dollars to {MONEY_MAX_VALUE:,} (one-time).")
                elif wealth_mode == WEALTH_MANAGEMENT_INFINITE_WEALTH:
                    if read_money(ctx.pm, ctx.save_block_base) != MONEY_MAX_VALUE:
                        set_money(ctx.pm, ctx.save_block_base, MONEY_MAX_VALUE)
                        logger.info(f"Infinite Wealth: re-froze Poke Dollars at {MONEY_MAX_VALUE:,}.")

                # ---- step 5: SOS chaining supplies ----------------------
                # The Personal byte raises call/answer odds, while an Orb's
                # separate battle flag permits more than one ally in USUM.
                if (
                    not ctx.sos_orbs_applied
                    and ctx.slot_data.get("sos_call_rate", SOS_CALL_RATE_VANILLA)
                    != SOS_CALL_RATE_VANILLA
                ):
                    if ensure_item_quantity(
                        ctx.pm,
                        ctx.save_block_base,
                        "items",
                        ADRENALINE_ORB_GAME_ITEM_ID,
                        SOS_ADRENALINE_ORB_QUANTITY,
                    ):
                        ctx.sos_orbs_applied = True
                        logger.info(
                            f"SOS QoL: ensured {SOS_ADRENALINE_ORB_QUANTITY} Adrenaline Orbs; "
                            "use one at the start of each chain to permit repeated allies."
                        )

        except pymem.exception.ProcessNotFound:
            if ctx.pm is not None:
                logger.warning(f"Lost {AZAHAR_PROCESS_NAME} - will retry attaching.")
            ctx.pm = None
            ctx.fcram_base = None
            ctx.save_block_base = None
            ctx.previous_party_alive = None
        except Exception:
            logger.exception("Error while polling Azahar memory.")
            ctx.pm = None
            ctx.fcram_base = None
            ctx.save_block_base = None

        await asyncio.sleep(POLL_INTERVAL_SECONDS)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

async def main(args) -> None:
    ctx = USUMContext(args.connect, args.password)
    ctx.server_task = asyncio.create_task(server_loop(ctx), name="ServerLoop")

    if gui_enabled:
        ctx.run_gui()
    ctx.run_cli()

    ctx.poll_task = asyncio.create_task(memory_poll_loop(ctx), name="MemoryPollLoop")

    await ctx.exit_event.wait()
    await ctx.shutdown()


if __name__ == "__main__":
    parser = get_base_parser(description="Pokemon Ultra Sun/Ultra Moon Archipelago memory client (Azahar)")
    parser.add_argument("--connect", default=None, help="Archipelago server address, e.g. localhost:38281")
    parser.add_argument("--password", default=None, help="Archipelago server password, if any")
    cli_args = parser.parse_args()

    if cli_args.connect is None:
        cli_args.connect = "localhost:38281"

    asyncio.run(main(cli_args))
