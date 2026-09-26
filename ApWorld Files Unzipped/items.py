"""
items.py
========
Real Archipelago item table for the Pokemon Ultra Sun/Ultra Moon apworld.

Grounded in real Gen 7 game data, cross-checked directly against files in
`4_Databases/PKHeX-master` (not invented):

  - 100 TM items (TM01-TM100), one per real Technical Machine in Sun/Moon/
    Ultra Sun/Ultra Moon (unchanged move list between versions). Their
    real in-game item IDs (used by usum_memory_client.py to read/write
    the Bag) come from `PKHeX.Core/Items/ItemStorage7SM.cs`'s `Machine`
    span: TM01-TM92 = item ids 328-419, TM93-95 = 618-620,
    TM96-100 = 690-694.
  - 11 "Key Item" progression items. IMPORTANT CORRECTION vs. an earlier
    draft of this file: USUM does NOT have seven separate "Ride Pager"
    bag items, one per ride Pokemon. There is exactly **one** "Ride
    Pager" bag item (real in-game item id 850, confirmed via
    `PKHeX.Core/Resources/text/items/text_Items_en.txt`), and each
    individual ride ability (Tauros Charge, Stoutland Search, Machamp
    Shove, Mudsdale Gallop, Lapras Paddle, Sharpedo Jet, Charizard Glide)
    is unlocked by a separate **event flag** instead of a separate item.
    Both the "Received Ride Pager" flag and the seven per-ability unlock
    flags are directly named in PKHeX's own curated flag list,
    `PKHeX.Core/Resources/text/script/gen7/flags_usum_en.txt` (flags
    4073-4080). So the 11 key items here are: the real "Ride Pager" bag
    item, the 7 (Archipelago-only, flag-backed) ride ability unlocks,
    and 3 other real bag Key Items - Zygarde Cube (847), Fishing Rod
    (842), Sparkling Stone (845) (ids from the same text_Items_en.txt).
  - A single repeatable "Zygarde Cell" filler item, standing in for the
    95 Zygarde Cell/Totem Sticker pickups scattered across Alola (see
    locations.py for the real per-island distribution this is grounded
    in). Cell collection is tracked by the game via a per-cell u16 "work"
    array and an aggregate collected-count work value (see
    `PKHeX.Core/Saves/Substructures/Gen7/EventWork7.cs`,
    `EventWork7USUM`/`celloffset`/`cellscollected`), not by individual
    named flags, so granting this item back increments that same
    aggregate counter (see usum_memory_client.py's
    `increment_zygarde_cell_count`).
  - 5 repeatable Dexsanity filler items (Poke Ball, Great Ball, Ultra
    Ball, Rare Candy, Max Potion - all real Bag "Items"-pouch items,
    real in-game ids 4/3/2/50/24 confirmed via the same text_Items_en.txt
    used above), only added to the pool when the `dexsanity` option is
    on. locations.py's DEXSANITY_LOCATIONS (one location per real
    National Dex species #1-807, see pokemon_species.py) are filled with
    these round-robin so the item pool always has exactly one item per
    added location, same as every other check in this world.
  - 15 progression-only Virtual Progression Gate items (4 Kahuna
    Medallions, 7 Trial Captain Emblems, 4 Elite Four Tickets - all real
    Alola character names, not invented), only added to the pool when the
    `virtual_progression_gates` option is on. See that section's own
    comment below for exactly how/why these are enforced live.

These are still virtual Archipelago items - item_randomizer.py is what
actually converts the corresponding in-game TM/Key Item slots into
"Archipelago Item" placeholders inside the GARC; nothing here writes to
the ROM directly. usum_memory_client.py is the *live* counterpart: it
grants these same items into a running save via RAM writes instead.
"""

from __future__ import annotations

from BaseClasses import Item, ItemClassification
from .item_catalog import (
    TM_MOVES, TM_ITEM_NAMES, TM_GAME_ITEM_IDS, KEY_ITEM_GAME_ITEM_IDS,
    DEXSANITY_FILLER_GAME_ITEM_IDS, TYPE_Z_CRYSTAL_NAMES,
    TYPE_Z_CRYSTAL_GAME_ITEM_IDS,
)

BASE_ID = 3_890_000

# ---------------------------------------------------------------------------
# TMs (TM number, move name) - Gen 7 TM01-TM100, identical list in Sun/Moon
# and Ultra Sun/Ultra Moon (only their overworld locations differ, which is
# handled in locations.py).
# ---------------------------------------------------------------------------

assert len(TM_MOVES) == 100

# ---------------------------------------------------------------------------
# Key items - the real single "Ride Pager" bag item, the 7 real ride-ability
# unlocks (each a separate event flag, not a separate item - see module
# docstring), and 3 other real, notable Key Items. These are the items
# rules.py gates island/route access behind.
# ---------------------------------------------------------------------------

RIDE_PAGER_ITEM_NAME = "Ride Pager"

RIDE_ABILITY_ITEM_NAMES = [
    "Tauros Charge",
    "Lapras Paddle",
    "Stoutland Search",
    "Charizard Glide",
    "Mudsdale Gallop",
    "Sharpedo Jet",
    "Machamp Shove",
]

OTHER_REAL_KEY_ITEM_NAMES = [
    "Zygarde Cube",
    "Fishing Rod",
    "Sparkling Stone",
]

KEY_ITEM_NAMES = [RIDE_PAGER_ITEM_NAME, *RIDE_ABILITY_ITEM_NAMES, *OTHER_REAL_KEY_ITEM_NAMES]

# Key item name -> real in-game bag item id (imported from item_catalog), for the 4 items that are
# actually a Bag slot (verified line numbers in text_Items_en.txt, 0-indexed
# by "None" at line 1 == item 0): Ride Pager=850, Zygarde Cube=847,
# Fishing Rod=842, Sparkling Stone=845. The 7 ride abilities are NOT bag
# items (see KEY_ITEM_EVENT_FLAGS below) and are intentionally absent here.

# Key item name -> real Gen 7 USUM event flag number, verified against
# PKHeX.Core/Resources/text/script/gen7/flags_usum_en.txt. Only the Ride
# Pager chain has named/curated flags in that file; the other 3 real Key
# Items are bag-only (no dedicated named flag), so they're absent here.
KEY_ITEM_EVENT_FLAGS: dict[str, int] = {
    RIDE_PAGER_ITEM_NAME: 4073,   # "Received Ride Pager"
    "Tauros Charge": 4074,        # "Unlocked Tauros Charge"
    "Stoutland Search": 4075,     # "Unlocked Stoutland Search"
    "Machamp Shove": 4076,        # "Unlocked Machamp Shove"
    "Mudsdale Gallop": 4077,      # "Unlocked Mudsdale Gallop"
    "Lapras Paddle": 4078,        # "Unlocked Lapras Paddle"
    "Sharpedo Jet": 4079,         # "Unlocked Sharpedo Jet"
    "Charizard Glide": 4080,      # "Unlocked Charizard Glide"
}

ZYGARDE_CELL_ITEM_NAME = "Zygarde Cell"

# ---------------------------------------------------------------------------
# Dexsanity filler items - only ever placed when the `dexsanity` option is
# enabled (see __init__.py's create_items()/DEXSANITY_LOCATIONS in
# locations.py), but their names/ids are reserved unconditionally below like
# every other item, per Archipelago's static id-space convention. Real
# in-game "Items"-pouch item ids, verified via
# `PKHeX.Core/Resources/text/items/text_Items_en.txt` (0-indexed, "None" at
# item id 0): Poke Ball=4, Great Ball=3, Ultra Ball=2, Rare Candy=50,
# Max Potion=24. (PlayerBag7USUM.cs confirms Poke Balls live in the
# ordinary "Items" pouch in Gen 7, not a separate Balls pouch.)
# ---------------------------------------------------------------------------

DEXSANITY_FILLER_ITEM_NAMES = [
    "Poke Ball",
    "Great Ball",
    "Ultra Ball",
    "Rare Candy",
    "Max Potion",
]


# ---------------------------------------------------------------------------
# Virtual progression gate items - only ever placed when the
# `virtual_progression_gates` option is enabled (see options.py), same
# unconditional-id-reservation convention as the Dexsanity fillers above.
#
# These are NOT real Bag items - Gen 7 USUM has no "Kahuna Medallion"/
# "Trial Captain Emblem"/"Elite Four Ticket" item anywhere in
# text_Items_en.txt. They exist purely as extra Archipelago logic items,
# added on top of the real Ride Pager/ride-ability items to substantially
# increase how many items are required for progression, as requested.
# Their names are all real Alola characters (not invented):
#   - Kahunas (4, one per island): Hala (Melemele), Olivia (Akala),
#     Nanu (Ula'ula), Hapu (Poni).
#   - Trial Captains (7): Ilima (Melemele); Lana, Kiawe, Mallow (Akala);
#     Sophocles, Acerola (Ula'ula); Mina (Poni).
#   - Elite Four (4): Hala, Olivia, Acerola, Kahili.
# (Note Hala and Acerola each hold two real Alola titles - Kahuna-then-
# Elite-Four for Hala, Trial-Captain-then-Elite-Four for Acerola - which
# is why their names appear in two different item lists here; that's a
# real, documented quirk of Sun/Moon/USUM's story, not a mistake.)
#
# usum_memory_client.py enforces the 4 Kahuna Medallion gates live in a
# running save via its HOSTAGE_FLAG_GATES (see that module's docstring for
# exactly which real, PKHeX-verified event flags are held hostage, and why
# Trial Captain Emblems/Elite Four Tickets are NOT individually
# flag-enforced - no distinct real per-NPC flag for those exists in the
# available PKHeX data).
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
assert len(VIRTUAL_PROGRESSION_ITEM_NAMES) == 15

POKEDEX_DIPLOMA_NAMES = [
    "Melemele Dex Diploma",
    "Akala Dex Diploma",
    "Ula'ula Dex Diploma",
    "Alola Pokedex Diploma",
]


ROADBLOCK_ITEM_NAMES = ["Aether Keycard", "Skull Emblem"]
TRAP_ITEM_NAMES = ["Poison Trap", "Paralysis Trap", "Money Drain Trap"]

ITEM_TABLE = (
    TM_ITEM_NAMES
    + KEY_ITEM_NAMES
    + [ZYGARDE_CELL_ITEM_NAME]
    + DEXSANITY_FILLER_ITEM_NAMES
    + VIRTUAL_PROGRESSION_ITEM_NAMES
    + POKEDEX_DIPLOMA_NAMES
    + TYPE_Z_CRYSTAL_NAMES
    + ROADBLOCK_ITEM_NAMES
    + TRAP_ITEM_NAMES
)
ITEM_NAME_TO_ID = {name: BASE_ID + i for i, name in enumerate(ITEM_TABLE)}


def item_classification(name: str) -> ItemClassification:
    if name in (
        KEY_ITEM_NAMES
        + VIRTUAL_PROGRESSION_ITEM_NAMES
        + POKEDEX_DIPLOMA_NAMES
        + TYPE_Z_CRYSTAL_NAMES
        + ROADBLOCK_ITEM_NAMES
    ):
        return ItemClassification.progression
    if name in TRAP_ITEM_NAMES:
        return ItemClassification.trap
    if name == ZYGARDE_CELL_ITEM_NAME or name in DEXSANITY_FILLER_GAME_ITEM_IDS:
        return ItemClassification.filler
    # TMs are helpful but never logically required.
    return ItemClassification.useful


class USUMItem(Item):
    game = "Pokemon Ultra Sun and Ultra Moon"
