"""Gen 7 USUM Zukan7 seen-species flags, independent of the emulator client."""

from __future__ import annotations

from typing import Protocol

NUM_DEXSANITY_SPECIES = 807
ZUKAN_BLOCK_OFFSET = 0x02C00
ZUKAN_OFS_SEEN = 0x88 + 0x68
ZUKAN_SEEN_REGION_SIZE = 0x8C
ZUKAN_SEEN_REGION_COUNT = 4


class MemoryReader(Protocol):
    def read_bytes(self, address: int, size: int) -> bytes: ...


def read_pokedex_seen_bits(pm: MemoryReader, save_block_base: int) -> bytes:
    """Read all four Gen 7 seen gender/shiny regions in one memory call."""
    address = save_block_base + ZUKAN_BLOCK_OFFSET + ZUKAN_OFS_SEEN
    return pm.read_bytes(address, ZUKAN_SEEN_REGION_SIZE * ZUKAN_SEEN_REGION_COUNT)


def pokedex_seen_bits_contain_species(seen_bits: bytes, species_id: int) -> bool:
    """Mirror PKHeX's GetSeen: any of four gender/shiny flags counts."""
    if not 1 <= species_id <= NUM_DEXSANITY_SPECIES:
        raise ValueError(f"species_id out of range (1..{NUM_DEXSANITY_SPECIES}): {species_id}")
    expected = ZUKAN_SEEN_REGION_SIZE * ZUKAN_SEEN_REGION_COUNT
    if len(seen_bits) != expected:
        raise ValueError(f"Expected {expected} Pokédex seen bytes, got {len(seen_bits)}.")
    bit_index = species_id - 1
    byte_index, bit_in_byte = divmod(bit_index, 8)
    return any(
        seen_bits[region * ZUKAN_SEEN_REGION_SIZE + byte_index] & (1 << bit_in_byte)
        for region in range(ZUKAN_SEEN_REGION_COUNT)
    )
