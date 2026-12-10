"""
Static encounter and gift Pokemon randomization for USUM (GARC a/1/5/9).

Subfile 0 holds 0x14-byte gift records (species u16 at +0, form u8 at +2);
subfile 1 holds 0x38-byte EncounterStatic7 records (species u16 at +0,
form u8 at +2). Only records that are plain one-off catches or gifts are
touched; story-scripted battles (Necrozma forms, Solgaleo/Lunala, the
Melemele Tapu Koko cutscene), Totems and their allies, and the Ultra
Beast quest records are left vanilla because scripts key off them.

Every record is guarded by its vanilla species, verified against a clean
Ultra Moon image; Ultra Sun shares the table, but a mismatch on any other
revision raises instead of silently patching the wrong entries.
"""

from __future__ import annotations

import random
import struct

from .randomize_encounters import (
    DEFAULT_MAX_SPECIES_ID,
    LEGENDARY_MYTHICAL_ULTRABEAST_IDS,
    build_bst_species_map,
)

GIFTS_SUBFILE_INDEX = 0
GIFT_RECORD_SIZE = 0x14
STATIC_SUBFILE_INDEX = 1
STATIC_RECORD_SIZE = 0x38
OFS_SPECIES = 0x00
OFS_FORM = 0x02

STATIC_MODE_VANILLA = 0
STATIC_MODE_LEGENDARIES = 1
STATIC_MODE_SIMILAR_STRENGTH = 2
STATIC_MODE_ANY = 3

# (record index, vanilla species) in subfile 1.
STATIC_RECORDS: tuple[tuple[int, int], ...] = (
    (129, 785), (130, 786), (131, 787), (132, 788),  # Tapu shrines
    (161, 800),                                       # postgame Necrozma
    (165, 144), (166, 145), (167, 146), (168, 250), (169, 384), (170, 488),
    (171, 641), (172, 642), (173, 645), (174, 717), (175, 150), (176, 243),
    (177, 244), (178, 483), (179, 638), (180, 639), (181, 640), (182, 643),
    (183, 644), (184, 716), (185, 377), (186, 378), (187, 379), (188, 383),
    (189, 485), (190, 486), (191, 484), (192, 487), (193, 245), (194, 249),
    (195, 380), (196, 381), (197, 382), (198, 480), (199, 481), (200, 482),
    (201, 646),                                       # Ultra Space Wilds legendaries
    (222, 793), (223, 794), (224, 795), (225, 796), (226, 797), (227, 798),
    (228, 799),                                       # Ultra Space Wilds Ultra Beasts
    (246, 718),                                       # Zygarde
    (247, 805), (248, 806),                           # Stakataka, Blacephalon
)

# (record index, vanilla species) in subfile 0. Starters (0-2) are handled
# by randomize_starters; Totem-sticker rewards (22-34) stay vanilla.
GIFT_RECORDS: tuple[tuple[int, int], ...] = (
    (3, 138), (4, 140), (5, 142), (6, 345), (7, 347), (8, 408), (9, 410),
    (10, 564), (11, 566), (12, 696), (13, 698),       # fossils
    (14, 133),                                        # Eevee egg
    (15, 137),                                        # Porygon
    (16, 772),                                        # Type: Null
    (17, 801),                                        # Magearna
    (18, 789),                                        # Cosmog
    (19, 142),                                        # Aerodactyl
    (20, 25),                                         # Surfing Pikachu
    (21, 803),                                        # Poipole
)


def _patch_records(
    data: bytearray, records: tuple[tuple[int, int], ...], size: int, choose,
) -> list[tuple[int, int, int]]:
    changes: list[tuple[int, int, int]] = []
    for index, vanilla in records:
        offset = index * size
        if offset + size > len(data):
            raise ValueError(f"Static/gift record {index} is missing from this image.")
        current = struct.unpack_from("<H", data, offset + OFS_SPECIES)[0]
        if current != vanilla:
            raise ValueError(
                f"Record {index} holds species {current}, expected vanilla {vanilla}. "
                "The image is not a clean, supported USUM revision."
            )
        new = choose(vanilla)
        struct.pack_into("<H", data, offset + OFS_SPECIES, new)
        data[offset + OFS_FORM] = 0
        changes.append((index, vanilla, new))
    return changes


def randomize_static_records(files: list[bytes], seed, mode: int) -> tuple[list[bytes], list[tuple[int, int, int]]]:
    out = list(files)
    if mode == STATIC_MODE_VANILLA:
        return out, []
    rng = random.Random(f"{seed}:static")
    if mode == STATIC_MODE_LEGENDARIES:
        pool = sorted(LEGENDARY_MYTHICAL_ULTRABEAST_IDS)
        choose = lambda _species: rng.choice(pool)
    elif mode == STATIC_MODE_SIMILAR_STRENGTH:
        bst_map = build_bst_species_map(f"{seed}:static", DEFAULT_MAX_SPECIES_ID, frozenset())
        choose = lambda species: bst_map[species]
    elif mode == STATIC_MODE_ANY:
        choose = lambda _species: rng.randint(1, DEFAULT_MAX_SPECIES_ID)
    else:
        raise ValueError(f"Unknown static randomization mode {mode}.")
    data = bytearray(out[STATIC_SUBFILE_INDEX])
    changes = _patch_records(data, STATIC_RECORDS, STATIC_RECORD_SIZE, choose)
    out[STATIC_SUBFILE_INDEX] = bytes(data)
    return out, changes


def randomize_gift_records(files: list[bytes], seed) -> tuple[list[bytes], list[tuple[int, int, int]]]:
    out = list(files)
    rng = random.Random(f"{seed}:gifts")
    pool = [s for s in range(1, DEFAULT_MAX_SPECIES_ID + 1) if s not in LEGENDARY_MYTHICAL_ULTRABEAST_IDS]
    data = bytearray(out[GIFTS_SUBFILE_INDEX])
    changes = _patch_records(data, GIFT_RECORDS, GIFT_RECORD_SIZE, lambda _species: rng.choice(pool))
    out[GIFTS_SUBFILE_INDEX] = bytes(data)
    return out, changes
