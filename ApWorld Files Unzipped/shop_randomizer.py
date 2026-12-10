"""
Poke Mart inventory randomization for USUM (RomFS Shop.cro).

Layout (matches pk3DS MartEditor7UU and verified against a clean Ultra
Moon dump; versioned in rom_profiles):
  * 28 regular/specialty marts. u8 item counts start at SHOP_COUNTS_OFFSET
    (terminated by a negative byte); u16 item IDs are packed contiguously
    from SHOP_ITEMS_OFFSET in the same order.
  * The table lives in the CRO .rodata segment, which the RO loader hashes.
    After editing, the four CRO header hashes are recomputed and the
    SHA-256 of the new 0x80-byte header replaces the old entry in
    .crr/static.crr, keeping that list sorted (RO binary-searches it). The CRR
    signature is not re-signed: Citra/Azahar/Lime3DS do not check it, and on
    hardware Luma3DS's loader skips it when game patching is enabled.

TMs stay where they are (several are only sold, never found), and the Poke
Ball and Potion slots in the tiered marts stay vanilla so early-game supplies
are always purchasable.
"""

from __future__ import annotations

import hashlib
import random
import struct

from .catalog import _GAME_ITEM_NAMES, _TMS, _Z_CRYSTALS

SHOP_CRO_PATH = "Shop.cro"
CRR_PATH = ".crr/static.crr"
SHOP_ITEMS_OFFSET = 0x50BC
SHOP_COUNTS_OFFSET = 0x52D2 + 4 + 7
SHOP_COUNT = 28
TIERED_MART_COUNT = 8
ALWAYS_STOCKED = frozenset({4, 17})  # Poke Ball, Potion
AP_PLACEHOLDER_ITEM = 697

SHOP_MODES = ("vanilla", "randomized")

CRO_HEADER_SIZE = 0x80
CRR_HASH_TABLE_OFFSET_FIELD = 0x350
CRR_HASH_COUNT_FIELD = 0x354


def shop_item_pool() -> list[int]:
    """Field-obtainable, sellable bag items: excludes TMs, Z-Crystals and the AP placeholder."""
    return sorted(
        gid for gid in _GAME_ITEM_NAMES
        if gid not in _TMS and gid not in _Z_CRYSTALS and gid != AP_PLACEHOLDER_ITEM
    )


def read_shop_counts(cro: bytes) -> list[int]:
    counts = list(cro[SHOP_COUNTS_OFFSET:SHOP_COUNTS_OFFSET + SHOP_COUNT])
    if len(counts) != SHOP_COUNT or any(c == 0 or c > 0x7F for c in counts):
        raise ValueError("Shop.cro count table is not where this profile expects it.")
    if cro[SHOP_COUNTS_OFFSET + SHOP_COUNT] < 0x80:
        raise ValueError("Shop.cro count table is not terminated where expected.")
    return counts


def read_shops(cro: bytes) -> list[list[int]]:
    shops, offset = [], SHOP_ITEMS_OFFSET
    for count in read_shop_counts(cro):
        shops.append(list(struct.unpack_from(f"<{count}H", cro, offset)))
        offset += count * 2
    if shops[0][:2] != [4, 17]:
        raise ValueError("Shop.cro first mart does not start with Poke Ball, Potion; unsupported revision.")
    return shops


def write_shops(cro: bytes, shops: list[list[int]]) -> bytes:
    data = bytearray(cro)
    offset = SHOP_ITEMS_OFFSET
    for items, count in zip(shops, read_shop_counts(cro)):
        if len(items) != count:
            raise ValueError("Mart sizes cannot change.")
        struct.pack_into(f"<{count}H", data, offset, *items)
        offset += count * 2
    return bytes(data)


def randomize_shops(cro: bytes, seed) -> tuple[bytes, int]:
    rng = random.Random(f"{seed}:shops")
    pool = shop_item_pool()
    shops = read_shops(cro)
    changed = 0
    for index, items in enumerate(shops):
        used = set(items)
        for slot, item in enumerate(items):
            if item in _TMS or (index < TIERED_MART_COUNT and item in ALWAYS_STOCKED):
                continue
            choices = [g for g in pool if g not in used] or pool
            new = rng.choice(choices)
            used.add(new)
            if new != item:
                items[slot] = new
                changed += 1
    return write_shops(cro, shops), changed


def rehash_cro(cro: bytes) -> bytes:
    """Recompute the four SHA-256 region hashes in a CRO header."""
    data = bytearray(cro)
    code_ofs = struct.unpack_from("<I", data, 0xB0)[0]
    data_ofs, data_size = struct.unpack_from("<2I", data, 0xB8)
    name_ofs = struct.unpack_from("<I", data, 0xC0)[0]
    regions = (
        (CRO_HEADER_SIZE, code_ofs),
        (code_ofs, name_ofs),
        (name_ofs, data_ofs),
        (data_ofs, data_ofs + data_size),
    )
    for i, (start, end) in enumerate(regions):
        data[i * 0x20:(i + 1) * 0x20] = hashlib.sha256(data[start:end]).digest()
    return bytes(data)


def cro_crr_hash(cro: bytes) -> bytes:
    return hashlib.sha256(cro[:CRO_HEADER_SIZE]).digest()


def replace_crr_hash(crr: bytes, old: bytes, new: bytes) -> bytes:
    data = bytearray(crr)
    table, count = struct.unpack_from("<2I", data, CRR_HASH_TABLE_OFFSET_FIELD)
    hashes = [bytes(data[table + 32 * i:table + 32 * (i + 1)]) for i in range(count)]
    if old not in hashes:
        raise ValueError("static.crr does not list the vanilla Shop.cro hash; unsupported revision.")
    hashes[hashes.index(old)] = new
    hashes.sort()
    data[table:table + 32 * count] = b"".join(hashes)
    return bytes(data)


def patch_shop_files(cro: bytes, crr: bytes, seed) -> tuple[bytes, bytes, int]:
    """Return (patched Shop.cro, patched static.crr, changed slot count)."""
    new_cro, changed = randomize_shops(cro, seed)
    new_cro = rehash_cro(new_cro)
    new_crr = replace_crr_hash(crr, cro_crr_hash(cro), cro_crr_hash(new_cro))
    return new_cro, new_crr, changed
