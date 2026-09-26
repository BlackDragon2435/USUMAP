"""
Deterministic USUM Totem and SOS ally randomization.

Totems live in subfile 1 of StaticPokemon GARC ``a/1/5/9`` as 0x38-byte
EncounterStatic7 records.  Aura and ally fields are deliberately left
untouched; ally values are one-based references to other records in the
same subfile, so allies are randomized by editing those referenced records.
"""

from __future__ import annotations

import random
import struct
from dataclasses import dataclass

from . import garc_lib
from .randomize_encounters import LEGENDARY_MYTHICAL_ULTRABEAST_IDS

STATIC_ENCOUNTERS_SUBFILE_INDEX = 1
STATIC_RECORD_SIZE = 0x38
OFS_SPECIES = 0x00
OFS_FORM = 0x02
OFS_LEVEL = 0x03
OFS_AURA = 0x25
OFS_ALLY_1 = 0x28
OFS_ALLY_2 = 0x2C

SCALING_PROGRESSIVE = 0
SCALING_BALANCED = 1
SCALING_CHAOTIC = 2


@dataclass(frozen=True)
class TotemRecord:
    index: int
    expected_species: int
    island: str


# Verified directly against clean Ultra Sun/Ultra Moon StaticPokemon data.
# The GARC contains both version-exclusive Melemele records and legacy
# static Totems retained for script compatibility, so every known Totem is
# patched rather than trying to infer which version's scripts will call it.
TOTEM_RECORDS = (
    TotemRecord(4, 735, "melemele"),   # Gumshoos
    TotemRecord(9, 20, "melemele"),    # Raticate
    TotemRecord(14, 746, "akala"),     # Wishiwashi
    TotemRecord(19, 758, "akala"),     # Salazzle
    TotemRecord(24, 754, "akala"),     # Lurantis
    TotemRecord(137, 752, "akala"),    # Araquanid
    TotemRecord(249, 105, "akala"),    # Marowak
    TotemRecord(33, 738, "ulaula"),    # Vikavolt
    TotemRecord(39, 778, "ulaula"),    # Mimikyu
    TotemRecord(146, 777, "ulaula"),   # Togedemaru
    TotemRecord(45, 784, "poni"),      # Kommo-o
    TotemRecord(162, 743, "poni"),     # Ribombee
)

# National Dex #1..#807 BST values extracted from clean USUM Personal GARC
# a/0/1/7. Randomize Personal only permutes each row's six stats, preserving
# these totals, so the tier guarantees remain true under that option.
SPECIES_BST = (
    318, 405, 525, 309, 405, 534, 314, 405, 530, 195, 205, 395, 195, 205, 395, 251, 349, 479, 253, 413, 262, 442,
    288, 448, 320, 485, 300, 450, 275, 365, 505, 273, 365, 505, 323, 483, 299, 505, 270, 435, 245, 455, 320, 395,
    490, 285, 405, 305, 450, 265, 425, 290, 440, 320, 500, 305, 455, 350, 555, 300, 385, 510, 310, 400, 500, 305,
    405, 505, 300, 390, 490, 335, 515, 300, 390, 495, 410, 500, 315, 490, 325, 465, 377, 310, 470, 325, 475, 325,
    500, 305, 525, 310, 405, 500, 385, 328, 483, 325, 475, 330, 490, 325, 530, 320, 425, 455, 455, 385, 340, 490,
    345, 485, 450, 435, 490, 295, 440, 320, 450, 340, 520, 460, 500, 455, 490, 495, 500, 490, 200, 540, 535, 288,
    325, 525, 525, 525, 395, 355, 495, 355, 495, 515, 540, 580, 580, 580, 300, 420, 600, 680, 600, 318, 405, 525,
    309, 405, 534, 314, 405, 530, 215, 415, 262, 452, 265, 390, 250, 400, 535, 330, 460, 205, 218, 210, 245, 405,
    320, 470, 280, 365, 510, 490, 250, 420, 410, 500, 250, 340, 460, 360, 180, 425, 390, 210, 430, 525, 525, 405,
    490, 435, 336, 405, 455, 290, 465, 415, 430, 510, 300, 450, 440, 500, 505, 500, 430, 330, 500, 250, 430, 250,
    450, 410, 300, 480, 330, 485, 465, 330, 500, 540, 330, 500, 515, 465, 250, 210, 455, 305, 360, 365, 490, 540,
    580, 580, 580, 300, 410, 600, 680, 680, 600, 310, 405, 530, 310, 405, 530, 310, 405, 535, 220, 420, 240, 420,
    195, 205, 395, 205, 385, 220, 340, 480, 220, 340, 480, 270, 455, 270, 440, 198, 278, 518, 269, 454, 295, 460,
    280, 440, 670, 266, 456, 236, 240, 360, 490, 237, 474, 190, 375, 260, 400, 380, 380, 330, 430, 530, 280, 410,
    295, 475, 405, 405, 430, 430, 400, 302, 467, 305, 460, 400, 500, 305, 460, 470, 330, 470, 360, 290, 340, 520,
    335, 475, 310, 490, 458, 458, 460, 460, 288, 468, 308, 468, 300, 500, 355, 495, 355, 495, 200, 540, 420, 440,
    295, 455, 295, 455, 460, 455, 465, 260, 300, 480, 290, 410, 530, 345, 485, 485, 485, 330, 300, 420, 600, 300,
    420, 600, 580, 580, 580, 600, 600, 670, 670, 680, 600, 600, 318, 405, 525, 309, 405, 534, 314, 405, 530, 245,
    340, 485, 250, 410, 194, 384, 263, 363, 523, 280, 515, 350, 495, 350, 495, 224, 424, 424, 244, 474, 405, 330,
    495, 275, 450, 325, 475, 482, 348, 498, 350, 480, 495, 505, 310, 452, 285, 329, 479, 300, 500, 290, 310, 220,
    411, 485, 300, 410, 600, 390, 285, 525, 330, 525, 330, 500, 300, 490, 454, 330, 460, 345, 334, 494, 510, 535,
    515, 535, 535, 540, 540, 545, 515, 525, 525, 510, 530, 535, 518, 525, 525, 480, 440, 580, 580, 580, 680, 680,
    600, 670, 680, 600, 480, 600, 600, 600, 720, 600, 308, 413, 528, 308, 418, 528, 308, 413, 528, 255, 420, 275,
    370, 500, 281, 446, 316, 498, 316, 498, 316, 498, 292, 487, 264, 358, 488, 295, 497, 280, 390, 515, 323, 425,
    328, 508, 445, 305, 405, 505, 294, 384, 509, 465, 465, 310, 380, 500, 260, 360, 485, 280, 480, 280, 480, 460,
    292, 351, 519, 315, 480, 461, 325, 485, 348, 488, 490, 303, 483, 355, 495, 401, 567, 329, 474, 330, 510, 300,
    470, 290, 390, 490, 290, 370, 490, 305, 473, 305, 395, 535, 335, 475, 428, 315, 495, 294, 464, 335, 480, 470,
    319, 472, 305, 489, 300, 440, 520, 275, 405, 515, 335, 485, 275, 370, 520, 320, 410, 540, 305, 505, 515, 305,
    495, 471, 350, 510, 485, 303, 483, 340, 490, 490, 350, 510, 370, 510, 484, 484, 300, 420, 600, 360, 550, 580,
    580, 580, 580, 580, 680, 680, 600, 660, 580, 600, 600, 313, 405, 530, 307, 409, 534, 314, 405, 530, 237, 423,
    278, 382, 499, 200, 213, 411, 369, 507, 303, 371, 552, 350, 531, 348, 495, 472, 355, 466, 325, 448, 520, 341,
    462, 341, 480, 288, 482, 306, 500, 320, 494, 330, 500, 289, 481, 362, 521, 362, 521, 525, 500, 431, 500, 300,
    452, 600, 470, 309, 474, 335, 494, 304, 514, 245, 535, 680, 680, 600, 600, 600, 600, 320, 420, 530, 320, 420,
    530, 320, 420, 530, 265, 355, 485, 253, 418, 300, 400, 500, 338, 478, 476, 304, 464, 280, 487, 175, 305, 495,
    385, 500, 269, 454, 250, 480, 285, 405, 320, 480, 340, 500, 210, 290, 510, 485, 490, 490, 230, 530, 320, 480,
    410, 534, 570, 440, 480, 485, 435, 476, 475, 485, 517, 300, 420, 600, 570, 570, 570, 570, 200, 400, 680, 680,
    570, 570, 570, 570, 570, 570, 570, 600, 600, 600, 420, 540, 570, 570, 600
)
assert len(SPECIES_BST) == 807

_PROGRESSIVE_RANGES = {
    "melemele": (250, 399),
    "akala": (350, 449),
    "ulaula": (425, 524),
    "poni": (500, 600),
}


def _species_pool(island: str, scaling: int) -> list[int]:
    if scaling == SCALING_PROGRESSIVE:
        minimum, maximum = _PROGRESSIVE_RANGES[island]
    elif scaling == SCALING_BALANCED:
        minimum, maximum = 350, 500
    elif scaling == SCALING_CHAOTIC:
        minimum, maximum = 250, 600
    else:
        raise ValueError(f"Unknown Totem scaling mode {scaling}.")

    return [
        species_id
        for species_id, bst in enumerate(SPECIES_BST, start=1)
        if minimum <= bst <= maximum
        and species_id not in LEGENDARY_MYTHICAL_ULTRABEAST_IDS
    ]


def _record_slice(index: int) -> slice:
    start = index * STATIC_RECORD_SIZE
    return slice(start, start + STATIC_RECORD_SIZE)


def _read_species(data: bytes | bytearray, index: int) -> int:
    return struct.unpack_from("<H", data, index * STATIC_RECORD_SIZE + OFS_SPECIES)[0]


def _write_species(data: bytearray, index: int, species: int) -> None:
    offset = index * STATIC_RECORD_SIZE
    struct.pack_into("<H", data, offset + OFS_SPECIES, species)
    data[offset + OFS_FORM] = 0


def randomize_totem_garc(
    garc: garc_lib.GARC,
    seed: int,
    *,
    files: list[bytes] | None = None,
    scaling: int = SCALING_PROGRESSIVE,
    randomize_allies: bool = True,
) -> tuple[list[bytes], list[tuple[int, int, int]], list[tuple[int, int, int]]]:
    """
    Randomize all known Totems and their referenced SOS allies.

    Returns ``(files, totem_changes, ally_changes)``. Each change tuple is
    ``(record_index, old_species, new_species)``.
    """
    out_files = list(garc.files) if files is None else list(files)
    if STATIC_ENCOUNTERS_SUBFILE_INDEX >= len(out_files):
        raise ValueError("StaticPokemon GARC is missing encounter subfile 1.")

    encounters = bytearray(out_files[STATIC_ENCOUNTERS_SUBFILE_INDEX])
    if len(encounters) % STATIC_RECORD_SIZE:
        raise ValueError(
            f"Static encounter subfile size {len(encounters)} is not a multiple of "
            f"0x{STATIC_RECORD_SIZE:X}."
        )

    record_count = len(encounters) // STATIC_RECORD_SIZE
    rng = random.Random(f"{seed}:totems")
    used_totems: set[int] = set()
    totem_changes: list[tuple[int, int, int]] = []
    ally_changes: list[tuple[int, int, int]] = []
    randomized_allies: set[int] = set()

    for totem in TOTEM_RECORDS:
        if totem.index >= record_count:
            raise ValueError(
                f"Static encounter table has {record_count} records; "
                f"Totem record {totem.index} is missing."
            )
        old_species = _read_species(encounters, totem.index)
        if old_species != totem.expected_species:
            raise ValueError(
                f"Static record {totem.index} contains species {old_species}, "
                f"expected Totem species {totem.expected_species}."
            )

        pool = [species for species in _species_pool(totem.island, scaling) if species not in used_totems]
        if not pool:
            raise ValueError(f"No unused Totem species remain for {totem.island}.")
        new_species = rng.choice(pool)
        used_totems.add(new_species)
        _write_species(encounters, totem.index, new_species)
        totem_changes.append((totem.index, old_species, new_species))

        if not randomize_allies:
            continue

        record = encounters[_record_slice(totem.index)]
        for ally_offset in (OFS_ALLY_1, OFS_ALLY_2):
            reference = record[ally_offset]
            if not reference:
                continue
            ally_index = reference - 1
            if ally_index >= record_count:
                raise ValueError(
                    f"Totem record {totem.index} has invalid ally reference {reference}."
                )
            if ally_index in randomized_allies:
                continue

            old_ally = _read_species(encounters, ally_index)
            ally_pool = [
                species
                for species in _species_pool(totem.island, scaling)
                if species != new_species
            ]
            new_ally = rng.choice(ally_pool)
            _write_species(encounters, ally_index, new_ally)
            ally_changes.append((ally_index, old_ally, new_ally))
            randomized_allies.add(ally_index)

    out_files[STATIC_ENCOUNTERS_SUBFILE_INDEX] = bytes(encounters)
    return out_files, totem_changes, ally_changes
