"""
catalog.py
==========
Single source of truth for every Archipelago item and location in the
Pokemon Ultra Sun / Ultra Moon world.

Imported by the world (items/locations/regions/rules), by the offline
patcher (field pickup placement) and by the live memory client (location
triggers and item grants), so the three can never drift apart. It has no
Archipelago imports and is safe to load from a plain Python process.

ID namespace (clean break from the 3_890_000 draft)
---------------------------------------------------
Items
    BASE + 1..7          ride abilities (granted by setting flags 4074-4080)
    BASE + 100..102      traps
    BASE + 1000 + gid    a real Gen 7 bag item, ``gid`` = in-game item id
Locations
    BASE + 10000 + flag  a field pickup, keyed by its persistent pickup flag
    BASE + 20000 + n     story, trial and gift events (explicit stable ids)
    BASE + 30000 + n     Totem Sticker count ``n`` (1-100)
    BASE + 40000 + dex   caught Dexsanity
    BASE + 41000 + dex   seen Dexsanity

Logic model
-----------
Progression is modelled as cumulative "stages" (S0 Melemele .. S9
postgame). Each stage requires every ride needed by the vanilla story up to
that point; the only progression items are the seven ride abilities. A
stage is therefore always at least as strict as vanilla, so logic can never
expect the player to pass an obstacle without the ride that clears it.
Areas with optional ride-gated pockets add extra per-location rides (see
``AREA_EXTRA_RIDES``, a conservative union taken from Serebii's per-area
"Poke Ride required" notes).

Event triggers (read by the client from the live save):
    ("flag", n)            EventWork flag n is set
    ("const", work, v)     EventWork work value (u16) >= v
    ("stamp", bit)         Trainer Passport stamp bit is set
    ("stamp_any", bits)    any of several stamp bits is set
    ("dex", species)       Pokedex caught bit
    ("seen", species)      Pokedex seen bit

Story-progress anchors use work 0x4044 (index 68), the main story
counter. Values were read from the field scripts that perform each event
(a/0/9/2) and are documented beside each entry.
"""

from __future__ import annotations

import base64
import struct
import zlib
from dataclasses import dataclass
from typing import Optional

from .item_catalog import TM_GAME_ITEM_IDS, TM_ITEM_NAMES
from .pokemon_species import species_name

GAME_NAME = "Pokemon Ultra Sun and Ultra Moon"
BASE_ID = 8_500_000

# ---------------------------------------------------------------------------
# Save-memory constants shared with the client
# ---------------------------------------------------------------------------

STORY_WORK = 68                 # work 0x4044, main story progress
STICKER_COUNT_WORK = 169        # number of Totem Stickers collected
RIDE_PAGER_FLAG = 4073
CHAMPION_FLAG = 4060            # set after the first Hall of Fame entry
RAINBOW_ROCKET_FLAG = 322       # Episode RR cleared
NECROZMA_POSTGAME_FLAG = 1552   # postgame Necrozma battle (script 488)
BATTLE_TREE_STAMPS = (11, 12, 13)  # Battle Tree 50-win streak stamps

# ---------------------------------------------------------------------------
# Ride abilities
# ---------------------------------------------------------------------------

TAUROS = "Tauros Charge"
STOUTLAND = "Stoutland Search"
LAPRAS = "Lapras Paddle"
CHARIZARD = "Charizard Glide"
MUDSDALE = "Mudsdale Gallop"
SHARPEDO = "Sharpedo Jet"
MACHAMP = "Machamp Shove"

RIDE_FLAGS: dict[str, int] = {
    TAUROS: 4074,
    STOUTLAND: 4075,
    MACHAMP: 4076,
    MUDSDALE: 4077,
    LAPRAS: 4078,
    SHARPEDO: 4079,
    CHARIZARD: 4080,
}
RIDE_ITEM_IDS: dict[str, int] = {
    TAUROS: BASE_ID + 1,
    STOUTLAND: BASE_ID + 2,
    LAPRAS: BASE_ID + 3,
    CHARIZARD: BASE_ID + 4,
    MUDSDALE: BASE_ID + 5,
    SHARPEDO: BASE_ID + 6,
    MACHAMP: BASE_ID + 7,
}
RIDE_NAMES: tuple[str, ...] = tuple(RIDE_ITEM_IDS)

TRAP_ITEM_IDS: dict[str, int] = {
    "Poison Trap": BASE_ID + 100,
    "Paralysis Trap": BASE_ID + 101,
    "Money Drain Trap": BASE_ID + 102,
}
TRAP_NAMES: tuple[str, ...] = tuple(TRAP_ITEM_IDS)

# ---------------------------------------------------------------------------
# Bag items
# ---------------------------------------------------------------------------

GAME_ITEM_ID_OFFSET = BASE_ID + 1000

# In-game singular item names (game text file 40), restricted to items this
# world can place. Pickup vanilla items plus the generated filler pool.
_GAME_ITEM_NAMES: dict[int, str] = {
    2: 'Ultra Ball',
    3: 'Great Ball',
    4: 'Poke Ball',
    6: 'Net Ball',
    7: 'Dive Ball',
    8: 'Nest Ball',
    9: 'Repeat Ball',
    10: 'Timer Ball',
    11: 'Luxury Ball',
    13: 'Dusk Ball',
    14: 'Heal Ball',
    15: 'Quick Ball',
    17: 'Potion',
    18: 'Antidote',
    19: 'Burn Heal',
    21: 'Awakening',
    22: 'Paralyze Heal',
    23: 'Full Restore',
    24: 'Max Potion',
    25: 'Hyper Potion',
    26: 'Super Potion',
    27: 'Full Heal',
    28: 'Revive',
    29: 'Max Revive',
    30: 'Fresh Water',
    31: 'Soda Pop',
    32: 'Lemonade',
    33: 'Moomoo Milk',
    35: 'Energy Root',
    36: 'Heal Powder',
    37: 'Revival Herb',
    38: 'Ether',
    40: 'Elixir',
    41: 'Max Elixir',
    45: 'HP Up',
    46: 'Protein',
    47: 'Iron',
    48: 'Carbos',
    49: 'Calcium',
    50: 'Rare Candy',
    51: 'PP Up',
    52: 'Zinc',
    53: 'PP Max',
    55: 'Guard Spec.',
    56: 'Dire Hit',
    57: 'X Attack',
    58: 'X Defense',
    59: 'X Speed',
    60: 'X Accuracy',
    61: 'X Sp. Atk',
    62: 'X Sp. Def',
    76: 'Super Repel',
    77: 'Max Repel',
    78: 'Escape Rope',
    79: 'Repel',
    80: 'Sun Stone',
    81: 'Moon Stone',
    82: 'Fire Stone',
    83: 'Thunder Stone',
    84: 'Water Stone',
    86: 'Tiny Mushroom',
    87: 'Big Mushroom',
    88: 'Pearl',
    89: 'Big Pearl',
    90: 'Stardust',
    91: 'Star Piece',
    92: 'Nugget',
    93: 'Heart Scale',
    94: 'Honey',
    106: 'Rare Bone',
    107: 'Shiny Stone',
    108: 'Dusk Stone',
    214: 'White Herb',
    222: 'Silver Powder',
    223: 'Amulet Coin',
    224: 'Cleanse Tag',
    228: 'Smoke Ball',
    233: 'Metal Coat',
    236: 'Light Ball',
    237: 'Soft Sand',
    238: 'Hard Stone',
    239: 'Miracle Seed',
    240: 'Black Glasses',
    242: 'Magnet',
    244: 'Sharp Beak',
    245: 'Poison Barb',
    246: 'Never-Melt Ice',
    247: 'Spell Tag',
    268: 'Expert Belt',
    269: 'Light Clay',
    271: 'Power Herb',
    272: 'Toxic Orb',
    278: 'Iron Ball',
    289: 'Power Bracer',
    291: 'Power Lens',
    292: 'Power Band',
    293: 'Power Anklet',
    294: 'Power Weight',
    296: 'Big Root',
    298: 'Flame Plate',
    301: 'Meadow Plate',
    302: 'Icicle Plate',
    304: 'Toxic Plate',
    305: 'Earth Plate',
    307: 'Mind Plate',
    308: 'Insect Plate',
    310: 'Spooky Plate',
    311: 'Draco Plate',
    329: 'TM02',
    330: 'TM03',
    332: 'TM05',
    333: 'TM06',
    340: 'TM13',
    350: 'TM23',
    351: 'TM24',
    353: 'TM26',
    355: 'TM28',
    357: 'TM30',
    358: 'TM31',
    359: 'TM32',
    362: 'TM35',
    363: 'TM36',
    366: 'TM39',
    368: 'TM41',
    373: 'TM46',
    376: 'TM49',
    377: 'TM50',
    380: 'TM53',
    382: 'TM55',
    384: 'TM57',
    386: 'TM59',
    388: 'TM61',
    389: 'TM62',
    391: 'TM64',
    399: 'TM72',
    400: 'TM73',
    401: 'TM74',
    406: 'TM79',
    407: 'TM80',
    408: 'TM81',
    410: 'TM83',
    411: 'TM84',
    412: 'TM85',
    413: 'TM86',
    415: 'TM88',
    418: 'TM91',
    492: 'Fast Ball',
    493: 'Level Ball',
    495: 'Heavy Ball',
    504: 'Rage Candy Bar',
    537: 'Prism Scale',
    538: 'Eviolite',
    539: 'Float Stone',
    546: 'Cell Battery',
    564: 'Normal Gem',
    565: 'Health Wing',
    570: 'Swift Wing',
    581: 'Big Nugget',
    582: 'Pearl String',
    583: 'Comet Shard',
    618: 'TM93',
    645: 'Ability Capsule',
    691: 'TM97',
    693: 'TM99',
    694: 'TM100',
    795: 'Bottle Cap',
    846: 'Adrenaline Orb',
    849: 'Ice Stone',
    879: 'Terrain Extender',
    881: 'Electric Seed',
    883: 'Misty Seed',
    884: 'Grassy Seed',
}

_TM_NAME_BY_GID = {gid: name for name, gid in TM_GAME_ITEM_IDS.items()}

# Generated filler for non-pickup locations, weighted toward common items.
FILLER_GAME_ITEMS: tuple[tuple[int, int], ...] = (
    (2, 12),    # Ultra Ball
    (23, 6),    # Full Restore
    (24, 8),    # Max Potion
    (29, 6),    # Max Revive
    (50, 10),   # Rare Candy
    (51, 4),    # PP Up
    (53, 2),    # PP Max
    (92, 6),    # Nugget
    (581, 2),   # Big Nugget
    (645, 1),   # Ability Capsule
    (795, 2),   # Bottle Cap
)

_MEDICINE = frozenset(
    list(range(17, 55)) + [65, 66, 67, 134, 504, 565, 566, 567, 568, 569, 570,
                           591, 645, 708, 709, 852]
)
_TMS = frozenset(TM_GAME_ITEM_IDS.values())
_BERRIES = frozenset(range(149, 213)) | frozenset({686, 687, 688})
_Z_CRYSTALS = frozenset(range(807, 836))
_USEFUL = frozenset({50, 53, 80, 81, 82, 83, 84, 107, 108, 223, 581, 645, 795, 849})


def game_item_name(gid: int) -> str:
    if gid in _TM_NAME_BY_GID:
        return _TM_NAME_BY_GID[gid]
    return _GAME_ITEM_NAMES[gid]


def pouch_for_game_item(gid: int) -> str:
    """Bag pouch a game item lives in (PKHeX ItemStorage7USUM)."""
    if gid in _TMS:
        return "tms_hms"
    if gid in _MEDICINE:
        return "medicine"
    if gid in _BERRIES:
        return "berries"
    if gid in _Z_CRYSTALS:
        return "z_crystals"
    return "items"


def game_item_classification(gid: int) -> str:
    """'useful' or 'filler' (rides are the only progression items)."""
    return "useful" if gid in _TMS or gid in _USEFUL else "filler"


# ---------------------------------------------------------------------------
# Areas and logic stages
# ---------------------------------------------------------------------------

AREA_NAMES: dict[int, str] = {
    0: "Route 1 / Melemele Sea",
    2: "Melemele Sea / Hau'oli City Beachfront",
    3: "Hau'oli City Shopping District / Marina",
    4: "Route 3 / Kala'e Bay",
    5: "Route 2",
    6: "Big Wave Beach",
    14: "Mahalo Trail - Plank Bridge",
    20: "Ten Carat Hill",
    21: "Ten Carat Hill - Farthest Hollow",
    22: "Hau'oli Cemetery",
    23: "Melemele Meadow",
    24: "Seaward Cave",
    25: "Berry Fields",
    26: "Sandy Cave",
    27: "Verdant Cavern - Trial Site",
    28: "Verdant Cavern - Totem's Den",
    47: "Route 1 - Trainers' School",
    65: "Heahea City",
    66: "Route 4",
    67: "Paniola Town",
    68: "Route 5",
    69: "Route 6",
    70: "Route 7",
    71: "Route 8",
    72: "Route 9",
    73: "Hano Grand Resort / Hano Beach",
    74: "Konikoni City",
    75: "Royal Avenue",
    76: "Heahea Beach",
    81: "Memorial Hill / Akala Outskirts",
    82: "Diglett's Tunnel",
    83: "Wela Volcano Park",
    85: "Brooklet Hill",
    86: "Brooklet Hill - Totem's Den",
    87: "Lush Jungle",
    88: "Lush Jungle",
    89: "Lush Jungle",
    90: "Lush Jungle",
    91: "Lush Jungle",
    100: "Heahea City",
    102: "Heahea City",
    119: "Route 8",
    121: "Paniola Ranch",
    122: "Paniola Ranch",
    128: "Pikachu Valley",
    135: "Malie City / Outer Cape",
    136: "Route 10",
    137: "Route 12",
    138: "Route 13",
    139: "Tapu Village / Route 14",
    140: "Route 15 / Route 16",
    141: "Route 17",
    142: "Route 11",
    143: "Ula'ula Beach",
    144: "Po Town",
    145: "Haina Desert",
    146: "Haina Desert",
    147: "Ula'ula Meadow",
    148: "Malie Garden",
    149: "Mount Hokulani",
    150: "Blush Mountain",
    155: "Lake of the Sunne/Moone",
    163: "Mount Lanakila",
    164: "Mount Lanakila",
    165: "Mount Lanakila",
    166: "Mount Lanakila",
    167: "Mount Lanakila",
    168: "Mount Lanakila",
    169: "Mount Lanakila",
    174: "Shady House",
    175: "Shady House",
    177: "Shady House",
    179: "Shady House",
    181: "Shady House",
    223: "Seafolk Village",
    224: "Poni Wilds",
    225: "Ancient Poni Path / Poni Breaker Coast",
    226: "Poni Grove",
    227: "Poni Plains",
    228: "Poni Coast",
    229: "Poni Gauntlet",
    230: "Poni Beach",
    231: "Poni Meadow",
    232: "Vast Poni Canyon",
    233: "Vast Poni Canyon",
    234: "Vast Poni Canyon",
    235: "Vast Poni Canyon",
    236: "Vast Poni Canyon",
    237: "Vast Poni Canyon - Trial Site",
    245: "Resolution Cave",
    246: "Resolution Cave",
    248: "Exeggutor Island",
    260: "Aether Paradise",
    265: "Aether Paradise",
    269: "Aether Paradise",
    282: "Ultra Plant",
    **{area: "Team Rocket's Castle" for area in range(297, 334)},
}

# Rides required to *reach* each stage (cumulative, in vanilla story order).
STAGE_RIDES: tuple[tuple[str, ...], ...] = (
    (),                                                              # S0
    (TAUROS,),                                                       # S1
    (TAUROS, STOUTLAND),                                             # S2
    (TAUROS, STOUTLAND, LAPRAS),                                     # S3
    (TAUROS, STOUTLAND, LAPRAS, CHARIZARD),                          # S4
    (TAUROS, STOUTLAND, LAPRAS, CHARIZARD),                          # S5
    (TAUROS, STOUTLAND, LAPRAS, CHARIZARD, MUDSDALE),                # S6
    (TAUROS, STOUTLAND, LAPRAS, CHARIZARD, MUDSDALE, SHARPEDO),      # S7
    RIDE_NAMES,                                                      # S8
    RIDE_NAMES,                                                      # S9 (+ Champion)
)
POSTGAME_STAGE = 9

# Region per stage. Several regions share a stage so the spoiler and
# trackers read naturally; each region's entrance requires its stage rides.
REGIONS: dict[str, int] = {
    "Melemele Island": 0,
    "Akala Island - Heahea and Paniola": 1,
    "Akala Island - Route 5 and Brooklet Hill": 2,
    "Akala Island - Royal Avenue and Wela Volcano": 3,
    "Akala Island - Lush Jungle and Konikoni": 4,
    "Ula'ula Island - Malie and Hokulani": 5,
    "Ula'ula Island - Haina Desert and Route 15": 6,
    "Ula'ula Island - Po Town": 7,
    "Aether Paradise": 7,
    "Poni Island - Seafolk and Ancient Poni Path": 7,
    "Poni Island - Vast Poni Canyon": 8,
    "Ultra Megalopolis": 8,
    "Mount Lanakila": 8,
    "Pokemon League": 8,
    "Postgame Alola": 9,
    "Rainbow Rocket": 9,
    "Ultra Space": 9,
}

_AREA_REGIONS: dict[str, tuple[int, ...]] = {
    "Melemele Island": (0, 2, 3, 4, 5, 6, 14, 20, 21, 22, 23, 24, 25, 26, 27, 28, 47),
    "Akala Island - Heahea and Paniola": (65, 100, 102, 66, 67, 121, 122, 128),
    "Akala Island - Route 5 and Brooklet Hill": (68, 85, 86),
    "Akala Island - Royal Avenue and Wela Volcano": (69, 75, 70, 83),
    "Akala Island - Lush Jungle and Konikoni": (71, 119, 87, 88, 89, 90, 91, 72, 74, 81, 73, 82, 76),
    "Ula'ula Island - Malie and Hokulani": (135, 136, 148, 149, 142, 137, 143),
    "Ula'ula Island - Haina Desert and Route 15": (150, 138, 145, 146, 139, 140),
    "Ula'ula Island - Po Town": (141, 144, 174, 175, 177, 179, 181, 147),
    "Aether Paradise": (260, 265, 269),
    "Poni Island - Seafolk and Ancient Poni Path": (223, 224, 225),
    "Poni Island - Vast Poni Canyon": (226, 227, 228, 230, 231, 232, 233, 234, 235, 236, 237, 155),
    "Mount Lanakila": (163, 164, 165, 166, 167, 168, 169),
    "Postgame Alola": (229, 245, 246, 248),
    "Ultra Space": (282,),
    "Rainbow Rocket": tuple(range(297, 334)),
}
AREA_REGION: dict[int, str] = {
    area: region for region, areas in _AREA_REGIONS.items() for area in areas
}

_ALL = RIDE_NAMES
AREA_EXTRA_RIDES: dict[int, tuple[str, ...]] = {
    0: (TAUROS, LAPRAS, SHARPEDO), 2: (LAPRAS, SHARPEDO), 4: (TAUROS, LAPRAS),
    5: (TAUROS,), 20: (TAUROS, LAPRAS, SHARPEDO), 21: (TAUROS, LAPRAS),
    24: (TAUROS, LAPRAS), 26: (LAPRAS, SHARPEDO, MACHAMP), 27: (TAUROS,), 28: (TAUROS,),
    69: (TAUROS,), 70: (LAPRAS,), 71: (LAPRAS, SHARPEDO), 119: (LAPRAS, SHARPEDO),
    73: (LAPRAS,), 76: (LAPRAS,), 82: (TAUROS, MACHAMP), 83: (TAUROS,),
    85: (LAPRAS,), 86: (LAPRAS,),
    **{area: (TAUROS, MACHAMP) for area in (87, 88, 89, 90, 91)},
    137: (MUDSDALE,), 145: (MUDSDALE,), 146: (MUDSDALE,),
    140: (LAPRAS, SHARPEDO), 144: (TAUROS,), 141: (TAUROS,),
    **{area: (TAUROS, MACHAMP) for area in range(163, 170)},
    226: (LAPRAS,), 227: (TAUROS,), 228: (TAUROS,),
    **{area: _ALL for area in range(232, 238)},
    245: (TAUROS, MUDSDALE), 246: (TAUROS, MUDSDALE), 248: (CHARIZARD,),
}

# ---------------------------------------------------------------------------
# Field pickups (extracted from a clean Ultra Moon image; identical in US)
# ---------------------------------------------------------------------------
# 430 records of (area, EI blob, slot, flag, kind, vanilla item). Kind 0 is a
# hidden item; 2 and 5 are visible balls. Every flag is unique.

PICKUP_KIND_HIDDEN = 0
_PICKUP_RECORD = struct.Struct("<HBBHBH")
_PICKUP_BLOB = (
    'c-k%3ceqs56$S9U*SUA*-F*ZRm0qO?Do7PUM5R0g9w<nWB6d{l6*0ybqrrkG_E=)U8oQ{mMALi!l9(=FM?q{LYK*QW^Vj^o)9b!x%*_5<VQ2oBKalNE0iCi9b|Q7lHk5E%TVV$k@mDG=5U{R7J0ZPVp-CuSZ<Hz5R4CMpeOzIq;9Dy+gTQN1wlKr&Vf97$rz)(xN3wMjQkQH49qja>Y(p%u@c$}wBHTW!&{y!+1Lrz{Hv+SjlHLq-5sJ6M<_TrzY{OKh);-$*q243gAfaiOY$IG_e7{1A;NR1D2z*$fE~E#u%@v9dDs<F@%2P8sDy6n0+kC?9oeDRzy8DI-A1MVJE3_8UyA_8)6q_`7qI^#aRkG7JDh`$K^(su@tqSvn^ri|E#oLt~B$Ow`wv^h5npch02WGq^_?{XwfoB>>&uR^cVo)QcJSSUsYt35g1E;5*i2qlB5&lJG{RDhoVWf}{Smrya_ppIVDK~38U!9J?Lf={Y9h^IXBJi$|JdlK<4D2YBTXaZtI%<KZbxb@5w}e21^%YV*m_ZaxnjleDfjL60XSTh(J*#gQ*ldJvAGT1y4h^I>4HT^cHKA;+VRT@vc7Yq5@V0^N1nd~tqO8<GYe*FBH4CELDKJf_?Ht?-qW+1d+>z~c(s&5(7<gGg=isIg>Ez%*JF(1Z8FK|cJ)@NqI3we5@64>OfklFM(F6%}YasOq>mn501EWZ@o`JKS@Lj@s*`7@4s}&=>Pw-k1=+!{#9cU{QrvwicQ7+bE61A?`cJl*ReS-#1_z~G!Y%EhoX?+OaM>mDQXwE$mY2UEfN-4$!dI{yJVS5X;)57Km^#z&p9LIL%1#Wl3&ki0o0_SKtMCzr!#<R?R>Vok71E)EG0|K3ulE#M(6^aRA3xu*+dqLDD1};+J`q<z_Bbvr(#U`-9Nr54PPY&Bhz=7(5NT-JlvSyZ<5;)EYZwX9Q3Le!hAkt%*mw_nWiL$Lw9<D1qk+r4;caZRdgZF~K^k4)a(jigK6pEQ)Q-yL?aFvPL?7;a>)Msd@MAMmJ(-Kkbow3OdWXp4OG70}?*l3%?a4|LTp5PB@7z7@UvM!`YqHG3H%ny#4DDTd8m{7Z?f%?69TUOJ34OI8*c28zsX9a^5;d28QJAp&FbeO`d1%UxZ_+gqLfhECOL^?MZU|U$`IW<W5^O;*o;M|PvHl0}u10M^1cwnu7BQ#|q9jPf3#nP}oN-2Bu76`RI*?J50zB&@qIrobKM?2xWW}YYl{W4D-k@^cW*w;~k8G;`jY=^+HVIzffo=yu<e2tw7<uMw@A*}U{z$s4ng^d)Ppg=^VO+0lViiMe1W)=(Ys)Iy$|6ueZ&`;YmizD1Eu&>~I=x7lb5V+8Zw7U+#Y{g!6F^3owjG2TF4h$7AL^p*<!!r6gQ4H6-^hF&SxXlS4uJb&XDSHLF3O+0tPzdamxrXzYH9|3g@DW<W`Apec+eG+C^?nRfhGcXT{H%;oSfnm8$Gk|lGGjQFFlA9-u@QcLFeoo&%5e&DgdeYPLE!6QV}!IZutq3$)P5~hVARoCs=%oIBI<`_8)fIQop*Kd32&Df4+*r-*3&Lz*3yg*Y#A5xCdDYizZ3ix5V$U|k6p?#-_jxwez6vTz$J=5MEZ7E54((IF4s&6zar32z;Z1(k*-t#A&NV+%a^n8dx7bK@18M2z_EHcT)|;n6*$%je_UU40xJR?g!F{YJW(8-IgI6OXEh%TAp9Cd00P%)7({wfg_r9w5V*vbv*qgpHwpfs4#1VHeuF|B;Wq|ubOLQNdMG7*q+?7Jn-y2D)alK946I<SWr3AW_@#mEm4eF@4_ByG#TZT$XXueblo!Odl-m3HkP&su#8qtP4o#5oJ2g}ScQue!HL{A4IwV9nDzoO*thGg<lJJiM?FDQNye6bixT=XLW@#~3>Y=EmTgf-tn!v5TlHaGJ^dh>3tMPJRBCcW9{EP{>mW6K)j4{GHWPW7`bj+yiI%cg6oRtV)r|A%QC9u_r^lBh0rFglr#X@;x#?^j3Yu%#W3IBKCDy864-3ub^ma$PO#npigLb)=q$!}n-TLT9h;kN}sz<0xj*)7bvJuul<5qIhhuu5OXj9Zj~(Y!=<H?!{25xs}FJ8Zb!OYEEZ+PIHcr4=Lm!N5$vpDAN9`WxZ<=|mCOUrYA@vku5yjYo*j0=?}~y=m3*<HYBI6MeNFW`RBJDdG!_XARLh<1SxI{8>?p@V{sg2#n1*Nl4=|cW@ocJgTob;g1C_Z~~9BWo4x&6rYJ=weAj4F3NoCtmDQ#88%q(ld?5~z`R^`wO82SQ|gQGrxh3pq-_1|Rc3u(+fDd0fj&;)Sw$@(J*R~tioXU1*=sEPe4wWj{)5139xgr|vvsxCne{?oz2N@}-dqA@#+ivoHU9NbN^yMVIuqpy8NK}twWIS);DrX#i#qCWD#U5!3I8EqGEU$}fu%xvk@rg|&di+GTP*xDMo19;H+^mh{6vE%(vNkQiQ=chptqi7UJ5+L!5aRqjU$SGD0mX(KXtp`W`jQu3>5qqS~>#1)Mx7*X8lTgO8AM4*tUTwzt)}-{u>U%3H(+kib#tyW2XK&{V_1fHxs`LoSF##ec(u?poxEKj7WQA^z|()Q|Y1+9vK^qK+b5Rth8OW3E0Xqf6%9m@K#!00t3GKo5MeO+h<Oh@HSul&2huYjg)js=7*zVng3|ag#SrLf<T?e&s#BT2W?X);^53rFX59K!1xBz;06jbP)-o~v(|yCzB|#ZP6rSZGXwr0;vi*>AX+lo`DkLQ;`|t5nznL(VoK(~#uAei;>Hs*HH!(vbfq*CGctzRMB<Rl7tv&5u1?DoVs^%0Ya!-j2J@-Jp&7g2OFb<3Yy'
)
PICKUP_LOCATION_OFFSET = BASE_ID + 10_000


@dataclass(frozen=True)
class Pickup:
    area: int
    blob: int
    slot: int
    flag: int
    kind: int
    vanilla_item: int
    name: str

    @property
    def hidden(self) -> bool:
        return self.kind == PICKUP_KIND_HIDDEN

    @property
    def is_tm(self) -> bool:
        return self.vanilla_item in _TMS

    @property
    def location_id(self) -> int:
        return PICKUP_LOCATION_OFFSET + self.flag

    @property
    def region(self) -> str:
        return AREA_REGION[self.area]


def _decode_pickups() -> tuple[Pickup, ...]:
    raw = zlib.decompress(base64.b85decode(_PICKUP_BLOB))
    rows = sorted(_PICKUP_RECORD.iter_unpack(raw))
    counts: dict[str, int] = {}
    bases: list[str] = []
    for area, _blob, _slot, _flag, kind, item in rows:
        prefix = "Hidden " if kind == PICKUP_KIND_HIDDEN else ""
        base_name = f"{AREA_NAMES[area]} - {prefix}{game_item_name(item)}"
        counts[base_name] = counts.get(base_name, 0) + 1
        bases.append(base_name)
    seen: dict[str, int] = {}
    pickups: list[Pickup] = []
    for row, base_name in zip(rows, bases):
        if counts[base_name] > 1:
            seen[base_name] = seen.get(base_name, 0) + 1
            name = f"{base_name} #{seen[base_name]}"
        else:
            name = base_name
        pickups.append(Pickup(*row, name=name))
    return tuple(pickups)


PICKUPS: tuple[Pickup, ...] = _decode_pickups()
PICKUP_BY_FLAG: dict[int, Pickup] = {p.flag: p for p in PICKUPS}
PICKUP_BY_LOCATION_ID: dict[int, Pickup] = {p.location_id: p for p in PICKUPS}

# ---------------------------------------------------------------------------
# Events: story milestones, grand trials, ride gifts, gift Pokemon
# ---------------------------------------------------------------------------

EVENT_LOCATION_OFFSET = BASE_ID + 20_000


@dataclass(frozen=True)
class Event:
    number: int            # stable id offset
    name: str
    region: str
    trigger: tuple
    group: str             # "story" | "gift"
    extra_rides: tuple[str, ...] = ()

    @property
    def location_id(self) -> int:
        return EVENT_LOCATION_OFFSET + self.number


def _story(value: int) -> tuple:
    return ("const", STORY_WORK, value)


EVENTS: tuple[Event, ...] = (
    # Melemele
    Event(1, "Iki Town - Hala's Grand Trial", "Melemele Island", ("stamp", 1), "story"),
    Event(2, "Iki Town - Ride Pager from Hala", "Melemele Island", ("flag", RIDE_PAGER_FLAG), "story"),
    # Akala
    Event(3, "Paniola Ranch - Gift from Mallow's Family", "Akala Island - Heahea and Paniola",
          _story(560), "story"),
    Event(4, "Route 5 - Battle Gladion", "Akala Island - Route 5 and Brooklet Hill", _story(570), "story"),
    Event(5, "Brooklet Hill - Gift from Lana", "Akala Island - Route 5 and Brooklet Hill", _story(580), "story"),
    Event(6, "Wela Volcano Park - Gift from Kiawe", "Akala Island - Royal Avenue and Wela Volcano",
          _story(700), "story"),
    Event(7, "Hano Grand Resort - Battle Plumeria", "Akala Island - Lush Jungle and Konikoni",
          _story(830), "story"),
    Event(8, "Ruins of Life - Olivia's Grand Trial", "Akala Island - Lush Jungle and Konikoni",
          ("stamp", 2), "story"),
    # Ula'ula
    Event(9, "Route 12 - Gift from Hapu", "Ula'ula Island - Malie and Hokulani", _story(1100), "story"),
    Event(10, "Route 15 - Gift from Grimsley", "Ula'ula Island - Haina Desert and Route 15",
          _story(1180), "story"),
    Event(11, "Shady House - Battle Guzma", "Ula'ula Island - Po Town", _story(1220), "story"),
    Event(12, "Route 17 - Battle Gladion", "Ula'ula Island - Po Town", _story(1240), "story"),
    Event(13, "Tapu Village - Nanu's Grand Trial", "Ula'ula Island - Po Town", ("stamp", 3), "story"),
    Event(14, "Aether Paradise - Battle Faba", "Aether Paradise", _story(1270), "story"),
    Event(15, "Aether Paradise - Battle Faba and Gladion", "Aether Paradise", _story(1340), "story"),
    Event(16, "Aether Paradise - Battle Guzma", "Aether Paradise", _story(1360), "story"),
    Event(17, "Aether Paradise - Battle Lusamine", "Aether Paradise", _story(1410), "story"),
    Event(18, "Ancient Poni Path - Gift from Hapu", "Poni Island - Seafolk and Ancient Poni Path",
          _story(1530), "story"),
    # Poni, Ultra Megalopolis, League
    Event(19, "Megalopolis - Defeat Ultra Necrozma", "Ultra Megalopolis", _story(1794), "story"),
    Event(20, "Megalopolis - Poipole from the Ultra Recon Squad", "Ultra Megalopolis", _story(1796), "story"),
    Event(21, "Vast Poni Canyon - Mina's Trial", "Poni Island - Vast Poni Canyon", _story(1810), "story"),
    Event(22, "Exeggutor Island - Hapu's Grand Trial", "Poni Island - Vast Poni Canyon", ("stamp", 4), "story"),
    Event(23, "Pokemon League - Become Champion", "Pokemon League", ("flag", CHAMPION_FLAG), "story"),
    # Postgame gift Pokemon (verified receive flags)
    Event(40, "Gift Eevee Egg", "Postgame Alola", ("flag", 443), "gift"),
    Event(41, "Gift Porygon", "Postgame Alola", ("flag", 493), "gift"),
    Event(42, "Gift Aerodactyl", "Postgame Alola", ("flag", 504), "gift"),
    Event(43, "Aether Paradise - Gift Type: Null", "Postgame Alola", ("flag", 654), "gift"),
    Event(44, "Lake of the Sunne/Moone - Gift Cosmog", "Postgame Alola", ("flag", 503), "gift"),
    Event(45, "Gift Magearna (QR)", "Postgame Alola", ("flag", 4447), "gift"),
    Event(46, "Gift Surfing Pikachu", "Postgame Alola", ("flag", 518), "gift"),
    # Postgame milestones
    Event(60, "Ultra Space - Defeat Necrozma", "Ultra Space", ("flag", NECROZMA_POSTGAME_FLAG), "story"),
    Event(61, "Rainbow Rocket - Defeat Giovanni", "Rainbow Rocket", ("flag", RAINBOW_ROCKET_FLAG), "story"),
    Event(62, "Battle Tree - 50 Win Streak", "Postgame Alola", ("stamp_any", BATTLE_TREE_STAMPS), "story"),
)
EVENT_BY_NAME: dict[str, Event] = {e.name: e for e in EVENTS}
EVENT_BY_LOCATION_ID: dict[int, Event] = {e.location_id: e for e in EVENTS}

# Goals: option value -> event that completes the seed.
GOAL_EVENTS: dict[str, str] = {
    "champion": "Pokemon League - Become Champion",
    "necrozma": "Ultra Space - Defeat Necrozma",
    "rainbow_rocket": "Rainbow Rocket - Defeat Giovanni",
    "battle_tree": "Battle Tree - 50 Win Streak",
}
GOAL_NAMES: tuple[str, ...] = tuple(GOAL_EVENTS)
POSTGAME_MILESTONES = frozenset({60, 61, 62})

# ---------------------------------------------------------------------------
# Totem Stickers and Dexsanity
# ---------------------------------------------------------------------------

STICKER_LOCATION_OFFSET = BASE_ID + 30_000
STICKER_COUNT = 100
STICKER_LOCATIONS: dict[str, int] = {
    f"Totem Stickers - Collect {n}": STICKER_LOCATION_OFFSET + n for n in range(1, STICKER_COUNT + 1)
}

DEX_CAUGHT_OFFSET = BASE_ID + 40_000
DEX_SEEN_OFFSET = BASE_ID + 41_000
NUM_SPECIES = 807
DEX_CAUGHT_LOCATIONS: dict[str, int] = {
    f"Pokedex - Catch {species_name(s)}": DEX_CAUGHT_OFFSET + s for s in range(1, NUM_SPECIES + 1)
}
DEX_SEEN_LOCATIONS: dict[str, int] = {
    f"Pokedex - See {species_name(s)}": DEX_SEEN_OFFSET + s for s in range(1, NUM_SPECIES + 1)
}

# ---------------------------------------------------------------------------
# Name <-> id tables
# ---------------------------------------------------------------------------

GAME_ITEM_IDS: tuple[int, ...] = tuple(sorted(
    set(_GAME_ITEM_NAMES) | set(_TM_NAME_BY_GID) | {gid for gid, _ in FILLER_GAME_ITEMS}
))

ITEM_NAME_TO_ID: dict[str, int] = {
    **RIDE_ITEM_IDS,
    **TRAP_ITEM_IDS,
    **{game_item_name(gid): GAME_ITEM_ID_OFFSET + gid for gid in GAME_ITEM_IDS},
}
ITEM_ID_TO_NAME: dict[int, str] = {v: k for k, v in ITEM_NAME_TO_ID.items()}
TM_NAMES = frozenset(TM_ITEM_NAMES)

LOCATION_NAME_TO_ID: dict[str, int] = {
    **{p.name: p.location_id for p in PICKUPS},
    **{e.name: e.location_id for e in EVENTS},
    **STICKER_LOCATIONS,
    **DEX_CAUGHT_LOCATIONS,
    **DEX_SEEN_LOCATIONS,
}
LOCATION_ID_TO_NAME: dict[int, str] = {v: k for k, v in LOCATION_NAME_TO_ID.items()}

assert len(ITEM_ID_TO_NAME) == len(ITEM_NAME_TO_ID), "duplicate item names"
assert len(LOCATION_ID_TO_NAME) == len(LOCATION_NAME_TO_ID), "duplicate location names"


def game_item_of(item_id: int) -> Optional[int]:
    """In-game item id for a bag-item AP id, else None."""
    gid = item_id - GAME_ITEM_ID_OFFSET
    return gid if gid in GAME_ITEM_IDS else None


# ---------------------------------------------------------------------------
# Client-facing lookups
# ---------------------------------------------------------------------------

def location_trigger(location_id: int) -> Optional[tuple]:
    """Save-memory condition that marks ``location_id`` as checked."""
    pickup = PICKUP_BY_LOCATION_ID.get(location_id)
    if pickup is not None:
        return ("flag", pickup.flag)
    event = EVENT_BY_LOCATION_ID.get(location_id)
    if event is not None:
        return event.trigger
    offset = location_id - STICKER_LOCATION_OFFSET
    if 1 <= offset <= STICKER_COUNT:
        return ("const", STICKER_COUNT_WORK, offset)
    offset = location_id - DEX_CAUGHT_OFFSET
    if 1 <= offset <= NUM_SPECIES:
        return ("dex", offset)
    offset = location_id - DEX_SEEN_OFFSET
    if 1 <= offset <= NUM_SPECIES:
        return ("seen", offset)
    return None


def item_grant(item_id: int) -> Optional[tuple]:
    """How the client writes a received item into the save."""
    for name, rid in RIDE_ITEM_IDS.items():
        if rid == item_id:
            return ("flag", RIDE_FLAGS[name])
    if item_id == TRAP_ITEM_IDS["Poison Trap"]:
        return ("trap_status", "poison")
    if item_id == TRAP_ITEM_IDS["Paralysis Trap"]:
        return ("trap_status", "paralysis")
    if item_id == TRAP_ITEM_IDS["Money Drain Trap"]:
        return ("trap_money", 25)
    gid = game_item_of(item_id)
    if gid is not None:
        return ("bag", pouch_for_game_item(gid), gid, 1)
    return None


def goal_trigger(goal: str) -> tuple:
    return EVENT_BY_NAME[GOAL_EVENTS[goal]].trigger
