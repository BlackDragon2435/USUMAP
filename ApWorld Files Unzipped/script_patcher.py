"""
Gen 7 field-script (AMX) patching for USUM.

Field event scripts live in GARC a/0/9/2. Each member is a Pawn/AMX image
with an uncompressed header followed by a compressed code+data section.
Every 32-bit cell is stored as a big-endian run of 7-bit groups; a set high
bit means "more groups follow", and the first group's bit 6 is the sign.

Only same-length operand edits are performed here. Changing a constant
operand never moves code, so jump targets, case tables and the header's
section offsets stay valid. The full image is re-encoded and its stored
length updated, and every edit is guarded by an exact expected match count
so an unexpected ROM revision fails loudly instead of being half-patched.

Ride-ability ownership
----------------------
Vanilla story scripts set the seven ride-unlock event flags directly
(flags 4074-4080). For Archipelago those unlocks are items, so each
``FlagSet(<ride flag>)`` is retargeted to ``FlagSet(4073)`` ("Received
Ride Pager"). That flag is always already set when any ride is handed out
(it is set in the same script that grants Tauros), so the retarget is
idempotent and the story cutscene still plays normally. No story script
reads a ride flag (only the generic obstacle handler, script 4, and the
Stoutland dialogue variant, script 16), so nothing waits on them.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

AMX_MAGIC_32 = b"\xe0\xf1\x0a\x0a"
OP_SYSREQ_N = 0x87
OP_PUSH_P_C = 0xBC  # packed "push constant" (operand in the upper 16 bits)
RIDE_PAGER_FLAG = 4073

# Script index (a/0/9/2 member) -> ride flags set there, with the number of
# FlagSet sites each one has in vanilla USUM v1.0-v1.2 (identical scripts).
RIDE_FLAG_SITES: dict[int, dict[int, int]] = {
    109: {4074: 1},  # Hala: Ride Pager + Tauros Charge
    158: {4075: 1},  # Mallow, Paniola Ranch: Stoutland Search
    428: {4078: 1},  # Lana, Brooklet Hill: Lapras Paddle
    191: {4080: 1},  # Kiawe, Wela Volcano Park: Charizard Glide
    394: {4077: 1},  # Hapu, Route 12: Mudsdale Gallop
    267: {4079: 1},  # Grimsley, Route 15: Sharpedo Jet
    309: {4076: 2},  # Ancient Poni Path: Machamp Shove (two branches)
}


def native_hash(name: str) -> int:
    """Hash used by Gen 7 AMX native tables (multiply-by-131, xor byte)."""
    value = 0
    for char in name.encode("ascii"):
        value = ((value * 131) & 0xFFFFFFFF) ^ char
    return value


def decode_cells(data: bytes, cell_count: int) -> tuple[list[int], list[int]]:
    """Decode cells and return them with each cell's starting byte offset."""
    cells: list[int] = []
    starts: list[int] = []
    pos = 0
    while len(cells) < cell_count:
        starts.append(pos)
        first = data[pos]
        pos += 1
        value = first & 0x7F
        if value & 0x40:
            value -= 0x80
        byte = first
        while byte & 0x80:
            byte = data[pos]
            pos += 1
            value = (value << 7) | (byte & 0x7F)
        cells.append(value & 0xFFFFFFFF)
    if pos != len(data):
        raise ValueError(f"AMX stream has {len(data) - pos} trailing byte(s)")
    starts.append(pos)
    return cells, starts


def encode_cell(cell: int) -> bytes:
    signed = cell - (1 << 32) if cell & 0x80000000 else cell
    groups = [signed & 0x7F]
    signed >>= 7
    # Emit groups until the remaining value is pure sign extension of the
    # last group's bit 6.
    while not ((signed == 0 and not groups[-1] & 0x40) or (signed == -1 and groups[-1] & 0x40)):
        groups.append(signed & 0x7F)
        signed >>= 7
    groups.reverse()
    return bytes([group | 0x80 for group in groups[:-1]] + [groups[-1]])


@dataclass
class AmxScript:
    """
    A parsed script. Unchanged cells keep their original byte encoding
    (the shipped scripts are not always minimally encoded), so a dump with
    no edits is byte-identical to the input.
    """
    header: bytes
    body: bytes
    cells: list[int]
    starts: list[int]
    code_cells: int

    @classmethod
    def parse(cls, raw: bytes) -> "AmxScript":
        if raw[4:8] != AMX_MAGIC_32:
            raise ValueError("Not a 32-bit Gen 7 AMX script")
        length = struct.unpack_from("<I", raw, 0)[0]
        code_start, data_start, heap_start = struct.unpack_from("<3I", raw, 12)
        cell_count = (heap_start - code_start) // 4
        body = bytes(raw[code_start:length])
        cells, starts = decode_cells(body, cell_count)
        return cls(bytes(raw[:code_start]), body, cells, starts, (data_start - code_start) // 4)

    def dump(self) -> bytes:
        original, _ = decode_cells(self.body, len(self.cells))
        out = bytearray(self.header)
        for index, cell in enumerate(self.cells):
            if cell == original[index]:
                out += self.body[self.starts[index]:self.starts[index + 1]]
            else:
                out += encode_cell(cell)
        struct.pack_into("<I", out, 0, len(out))
        return bytes(out)

    def native_index(self, name: str) -> int | None:
        natives_start, libraries_start = struct.unpack_from("<2I", self.header, 36)
        entry_size = struct.unpack_from("<H", self.header, 10)[0]
        wanted = native_hash(name)
        for index, offset in enumerate(range(natives_start, libraries_start, entry_size)):
            if struct.unpack_from("<I", self.header, offset + 4)[0] == wanted:
                return index
        return None

    def find_native_calls_with_constant(self, native: str, constant: int, arg_bytes: int) -> list[int]:
        """Cell indexes of ``PUSH.P.C constant`` immediately followed by ``SYSREQ.N native``."""
        index = self.native_index(native)
        if index is None:
            return []
        packed = ((constant & 0xFFFF) << 16) | OP_PUSH_P_C
        hits = []
        for pos in range(self.code_cells - 3):
            if (
                self.cells[pos] == packed
                and self.cells[pos + 1] == OP_SYSREQ_N
                and self.cells[pos + 2] == index
                and self.cells[pos + 3] == arg_bytes
            ):
                hits.append(pos)
        return hits


def retarget_flag_sets(raw: bytes, replacements: dict[int, tuple[int, int]]) -> bytes:
    """Rewrite ``FlagSet(old)`` to ``FlagSet(new)``; ``replacements[old] = (new, expected_sites)``."""
    script = AmxScript.parse(raw)
    for old, (new, expected) in replacements.items():
        hits = script.find_native_calls_with_constant("FlagSet", old, 4)
        if len(hits) != expected:
            raise ValueError(
                f"Expected {expected} FlagSet({old}) site(s) in this script but found {len(hits)}; "
                "the ROM may be an unsupported revision."
            )
        for pos in hits:
            script.cells[pos] = ((new & 0xFFFF) << 16) | OP_PUSH_P_C
    return script.dump()


def strip_vanilla_ride_unlocks(files: list[bytes]) -> tuple[list[bytes], int]:
    """Make every ride ability an Archipelago item by retargeting its vanilla FlagSet."""
    out = list(files)
    changed = 0
    for script_index, flags in RIDE_FLAG_SITES.items():
        replacements = {flag: (RIDE_PAGER_FLAG, count) for flag, count in flags.items()}
        out[script_index] = retarget_flag_sets(out[script_index], replacements)
        changed += sum(flags.values())
    return out, changed


def count_flag_sets(raw: bytes, flag: int) -> int:
    return len(AmxScript.parse(raw).find_native_calls_with_constant("FlagSet", flag, 4))
