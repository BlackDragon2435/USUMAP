"""
trainer_randomizer.py
=======================
Unpacks the Gen 7 Ultra Sun / Ultra Moon trainer roster GARC ("trpoke"),
randomizes every trainer's Pokemon species (species IDs) and movesets, and
repacks a new GARC that can be dropped into a Citra LayeredFS mod folder.

Byte layout reference (translated from the attached C# files)
---------------------------------------------------------------
TrainerData7.cs ("trdata" GARC - one 0x14-byte subfile per trainer index):
    0x00  TrainerClass  (u16)
    0x02  Mode          (u8, BattleMode: Singles/Doubles/Multi)
    0x03  NumPokemon    (u8, 0-6 -- authoritative team size for this trainer)
    0x04  Item1..Item4  (u16 x4)
    0x0C  AI            (u8)
    0x0D  Flag          (u8, bool)
    0x11  Money         (u8)
    -- trdata is NOT modified by this script: none of the fields above are
       species/moveset related, so the original bytes stay byte-identical
       and do not need to be re-patched into LayeredFS.

TrainerPoke7.cs ("trpoke" GARC - one subfile per trainer index, sized to
exactly NumPokemon * 0x20 bytes, i.e. team size is self-describing from the
subfile's own length -- confirmed against TrainerData7.Write()):
    Each 0x20-byte Pokemon slot:
        0x00  Gender (bits 0-1) / Ability slot index (bits 4-5)
        0x01  Nature
        0x02-0x07  EVs (HP/Atk/Def/SpA/SpD/Spe)
        0x08-0x0B  packed IVs (5 bits each) + Shiny flag (bit 30)
        0x0E  Level
        0x10  Species        (u16)   <-- randomized
        0x12  Form           (u8)    <-- reset to 0 when species changes
        0x14  Item           (u16)
        0x18  Move1  0x1A Move2  0x1C Move3  0x1E Move4  (u16 each) <-- randomized

Species are remapped through the same deterministic, seeded 1:1 permutation
used by randomize_encounters.py (shareable via --species-map-in/out), so a
given seed produces the same species swaps across Encounters/Trainers/Items.

Movesets are NOT derived from level-up learnsets (that would require the
"levelup"/"personal" GARCs, which were not provided) - instead, each
originally-non-zero move slot is replaced with a random, distinct move ID
drawn from the configured move ID pool, using Archipelago's/the run's seeded
RNG. Move slots that were already empty (0 = "no move") are left empty.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import struct
from pathlib import Path

from . import garc_lib, gen7_text

# ---------------------------------------------------------------------------
# Constants describing the TrainerData7 / TrainerPoke7 byte layout
# ---------------------------------------------------------------------------

TRDATA_SIZE = 0x14
TRDATA_NUM_POKEMON_OFFSET = 0x03

TRPOKE_SLOT_SIZE = 0x20
TRPOKE_LEVEL_OFFSET = 0x0E  # u16, verified against vanilla trainer rosters
TRPOKE_SPECIES_OFFSET = 0x10
TRPOKE_FORM_OFFSET = 0x12
TRPOKE_MOVE_OFFSETS = (0x18, 0x1A, 0x1C, 0x1E)

# Ultra Sun/Ultra Moon's National Dex tops out at #807 (Zeraora).
DEFAULT_MAX_SPECIES_ID = 807
# Gen 7's last move ID (Double Iron Bash, introduced in USUM).
DEFAULT_MAX_MOVE_ID = 728
MOVE_ID_METRONOME = 118
TRAINER_TEXT_SUBFILE_USUM = 109
TRAINER_NAMES_SUBFILE_USUM = 110


# ---------------------------------------------------------------------------
# Species permutation (shared with randomize_encounters.py / randomize_items.py)
# ---------------------------------------------------------------------------

def build_species_map(seed: int, max_species_id: int, excluded: set[int]) -> dict[int, int]:
    rng = random.Random(seed)
    pool = [s for s in range(1, max_species_id + 1) if s not in excluded]
    shuffled = pool[:]
    rng.shuffle(shuffled)

    species_map = {s: s for s in excluded}
    species_map.update(dict(zip(pool, shuffled)))
    species_map[0] = 0
    return species_map


def load_species_map(path: Path) -> dict[int, int]:
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return {int(k): int(v) for k, v in raw.items()}


def save_species_map(path: Path, species_map: dict[int, int]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in sorted(species_map.items())}, f, indent=2)


# ---------------------------------------------------------------------------
# TrainerPoke7 helpers
# ---------------------------------------------------------------------------

def iter_trpoke_slots(subfile: bytes) -> range:
    """Team size is self-describing: the subfile is exactly N * 0x20 bytes."""
    return range(len(subfile) // TRPOKE_SLOT_SIZE)


def randomize_trainer_roster(
    subfile: bytes,
    species_map: dict[int, int],
    rng: random.Random,
    move_pool: list[int],
    moves_per_pokemon: int,
    forced_move_id: int | None = None,
    level_scale_percent: int = 100,
    randomize_moves: bool = True,
) -> tuple[bytes, int, int]:
    """
    Randomizes every Pokemon slot's Species and (previously non-zero) move
    slots inside one trainer's "trpoke" subfile.
    Returns (new_subfile_bytes, species_changed, moves_changed).
    """
    data = bytearray(subfile)
    species_changed = 0
    moves_changed = 0

    for slot in iter_trpoke_slots(subfile):
        base = slot * TRPOKE_SLOT_SIZE

        if level_scale_percent != 100:
            level = struct.unpack_from("<H", data, base + TRPOKE_LEVEL_OFFSET)[0]
            if level:
                scaled = max(1, min(100, (level * level_scale_percent + 50) // 100))
                struct.pack_into("<H", data, base + TRPOKE_LEVEL_OFFSET, scaled)

        species_ofs = base + TRPOKE_SPECIES_OFFSET
        (species,) = struct.unpack_from("<H", data, species_ofs)
        if species != 0:
            new_species = species_map.get(species, species)
            if new_species != species:
                struct.pack_into("<H", data, species_ofs, new_species)
                data[base + TRPOKE_FORM_OFFSET] = 0  # Old Form index may not exist on the new species.
                species_changed += 1

        # Collect which of this Pokemon's move slots actually held a move.
        move_slot_offsets = [base + o for o in TRPOKE_MOVE_OFFSETS]
        if forced_move_id is not None:
            for index, ofs in enumerate(move_slot_offsets):
                replacement = forced_move_id if index == 0 else 0
                old_move = struct.unpack_from("<H", data, ofs)[0]
                struct.pack_into("<H", data, ofs, replacement)
                moves_changed += old_move != replacement
            continue
        if not randomize_moves:
            continue

        filled_offsets = [
            ofs for ofs in move_slot_offsets if struct.unpack_from("<H", data, ofs)[0] != 0
        ]
        if not filled_offsets:
            continue

        pool = move_pool
        count = min(moves_per_pokemon, len(filled_offsets), len(pool))
        new_moves = rng.sample(pool, count) if count > 0 else []
        # Pad in case the pool is smaller than the number of slots to fill
        # (shouldn't happen with a sane --max-move-id, but stay safe).
        while len(new_moves) < len(filled_offsets):
            new_moves.append(0)

        for ofs, move in zip(filled_offsets, new_moves):
            struct.pack_into("<H", data, ofs, move)
        moves_changed += len(filled_offsets)

    return bytes(data), species_changed, moves_changed


def randomize_trpoke_garc(
    garc: garc_lib.GARC,
    species_map: dict[int, int],
    seed: int,
    max_move_id: int,
    excluded_moves: set[int],
    moves_per_pokemon: int,
    trdata_files: list[bytes] | None = None,
    forced_move_id: int | None = None,
    level_scale_percent: int = 100,
    randomize_moves: bool = True,
) -> tuple[list[bytes], int, int]:
    """
    Walks every trainer's roster subfile inside an unpacked "trpoke" GARC
    and randomizes species + movesets.
    Returns (new_files_list, total_species_changed, total_moves_changed).
    """
    move_pool = [m for m in range(1, max_move_id + 1) if m not in excluded_moves]

    files = list(garc.files)
    total_species_changed = 0
    total_moves_changed = 0

    for trainer_index, subfile in enumerate(files):
        if not subfile:
            continue  # Empty/unused trainer slot (e.g. index 0 placeholder).

        if trdata_files and trainer_index < len(trdata_files):
            trd = trdata_files[trainer_index]
            if len(trd) >= TRDATA_NUM_POKEMON_OFFSET + 1:
                declared = trd[TRDATA_NUM_POKEMON_OFFSET]
                actual = len(subfile) // TRPOKE_SLOT_SIZE
                if declared != actual:
                    logging.warning(
                        f"  [warn] trainer {trainer_index}: trdata declares "
                        f"{declared} Pokemon but trpoke has {actual}; trusting trpoke's own length."
                    )

        # Independent, per-trainer RNG stream (deterministic, order-independent)
        # so trainer N's rolls never depend on how many trainers came before it.
        rng = random.Random(f"{seed}:{trainer_index}")

        new_subfile, species_changed, moves_changed = randomize_trainer_roster(
            subfile, species_map, rng, move_pool, moves_per_pokemon, forced_move_id, level_scale_percent,
            randomize_moves,
        )
        if new_subfile != subfile:
            files[trainer_index] = new_subfile
        total_species_changed += species_changed
        total_moves_changed += moves_changed

    return files, total_species_changed, total_moves_changed


def blind_trainer_text_garc(
    garc: garc_lib.GARC,
    seed: int,
    files: list[bytes] | None = None,
) -> tuple[list[bytes], int, int]:
    """Replace all opponent names with ??? and shuffle trainer dialogue."""
    files = list(garc.files if files is None else files)
    if max(TRAINER_TEXT_SUBFILE_USUM, TRAINER_NAMES_SUBFILE_USUM) >= len(files):
        raise ValueError("GameText GARC does not contain USUM trainer text members 109/110")

    names = gen7_text.read_texts(files[TRAINER_NAMES_SUBFILE_USUM])
    names_changed = 0
    for index, value in enumerate(names):
        if value and value != "???":
            names[index] = "???"
            names_changed += 1
    files[TRAINER_NAMES_SUBFILE_USUM] = gen7_text.save_texts(names)

    dialogue = gen7_text.read_texts(files[TRAINER_TEXT_SUBFILE_USUM])
    populated = [index for index, value in enumerate(dialogue) if value]
    shuffled = [dialogue[index] for index in populated]
    random.Random(f"{seed}:blind_trainer_dialogue").shuffle(shuffled)
    dialogue_changed = sum(
        dialogue[index] != replacement for index, replacement in zip(populated, shuffled)
    )
    for index, replacement in zip(populated, shuffled):
        dialogue[index] = replacement
    files[TRAINER_TEXT_SUBFILE_USUM] = gen7_text.save_texts(dialogue)
    return files, names_changed, dialogue_changed


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Randomize Gen 7 USUM trainer Pokemon species/movesets inside a 'trpoke' GARC file."
    )
    parser.add_argument("--trpoke-input", required=True, help="Path to the source trpoke .garc file")
    parser.add_argument("--trpoke-output", required=True, help="Path to write the randomized trpoke .garc file to")
    parser.add_argument(
        "--trdata-input",
        help="Optional path to the source trdata .garc file, used only to cross-check declared "
        "team sizes against trpoke (trdata itself is never modified or rewritten).",
    )
    parser.add_argument("--seed", type=int, default=0, help="Random seed (ignored if --species-map-in is given)")
    parser.add_argument(
        "--max-species-id",
        type=int,
        default=DEFAULT_MAX_SPECIES_ID,
        help=f"Highest valid species Dex number to randomize into (default: {DEFAULT_MAX_SPECIES_ID})",
    )
    parser.add_argument(
        "--exclude-species",
        default="",
        help="Comma separated species IDs to exclude from the randomization pool (map to themselves).",
    )
    parser.add_argument(
        "--species-map-in",
        help="Load a previously generated species_map.json (e.g. from randomize_encounters.py) "
        "instead of building a new permutation, to keep species swaps consistent across scripts.",
    )
    parser.add_argument(
        "--species-map-out",
        help="Write the species permutation used for this run out to a JSON file.",
    )
    parser.add_argument(
        "--max-move-id",
        type=int,
        default=DEFAULT_MAX_MOVE_ID,
        help=f"Highest valid move ID to randomize into (default: {DEFAULT_MAX_MOVE_ID})",
    )
    parser.add_argument(
        "--exclude-moves",
        default="",
        help="Comma separated move IDs to exclude from the random moveset pool (e.g. '165,166' for HMs).",
    )
    parser.add_argument(
        "--moves-per-pokemon",
        type=int,
        default=4,
        help="Max number of a Pokemon's move slots to re-roll (default: 4, matching the 4 move slots).",
    )
    args = parser.parse_args()

    excluded_species = {int(x) for x in args.exclude_species.split(",") if x.strip()}
    excluded_moves = {int(x) for x in args.exclude_moves.split(",") if x.strip()}

    if args.species_map_in:
        species_map = load_species_map(Path(args.species_map_in))
    else:
        species_map = build_species_map(args.seed, args.max_species_id, excluded_species)

    if args.species_map_out:
        save_species_map(Path(args.species_map_out), species_map)

    trdata_files = None
    if args.trdata_input:
        trdata_garc = garc_lib.GARC.unpack_file(args.trdata_input)
        trdata_files = trdata_garc.files

    trpoke_garc = garc_lib.GARC.unpack_file(args.trpoke_input)
    new_files, species_changed, moves_changed = randomize_trpoke_garc(
        trpoke_garc,
        species_map,
        args.seed,
        args.max_move_id,
        excluded_moves,
        args.moves_per_pokemon,
        trdata_files,
    )

    trpoke_garc.pack_to_file(args.trpoke_output, new_files)
    print(f"Randomized {species_changed} trainer Pokemon species and {moves_changed} move slots.")
    print(f"Wrote randomized trpoke GARC to: {args.trpoke_output}")


if __name__ == "__main__":
    main()
