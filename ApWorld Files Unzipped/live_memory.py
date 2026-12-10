"""
Live save-buffer access and attaching, shared by the USUM Client and the
telemetry tools (tools/azahar_telemetry.py). Nothing here imports
Archipelago, so the tools can load it straight from the world folder.
"""

from __future__ import annotations

import struct
from typing import Callable, Optional

try:
    from . import client_logic as cl
    from . import game_state as gs
    from . import memory_bridge as mb
except ImportError:  # imported as a plain module from the world folder
    import client_logic as cl  # type: ignore[no-redef]
    import game_state as gs  # type: ignore[no-redef]
    import memory_bridge as mb  # type: ignore[no-redef]

Warn = Callable[[str, str], None]  # (dedupe key, message)
Info = Callable[[str], None]


def _no_warn(key: str, message: str) -> None:
    pass


def _no_info(message: str) -> None:
    pass


class SaveMemory:
    """The live save buffer at process VA `base` behind a MemoryTransport."""

    def __init__(self, transport: mb.MemoryTransport, base: int) -> None:
        self.transport = transport
        self.base = base

    @property
    def writable(self) -> bool:
        return self.transport.can_write(self.base, cl.MISC_OFFSET + cl.MISC_LENGTH)

    def read(self, offset: int, length: int) -> bytes:
        return self.transport.read(self.base + offset, length)

    def write(self, offset: int, data: bytes) -> None:
        self.transport.write(self.base + offset, data)

    def still_valid(self) -> bool:
        try:
            magic = struct.unpack("<I", self.read(cl.ZUKAN_OFFSET, 4))[0]
            game = self.read(cl.MYSTATUS_OFFSET + cl.MYSTATUS_GAME, 1)[0]
        except mb.TransportError:
            return False
        return magic == cl.ZUKAN_MAGIC and game in (cl.GAME_BYTE_US, cl.GAME_BYTE_UM)

    def snapshot(self) -> cl.SaveSnapshot:
        return cl.SaveSnapshot(
            self.read(cl.EVENTWORK_OFFSET, cl.EVENTWORK_LENGTH),
            self.read(cl.ZUKAN_OFFSET, cl.ZUKAN_LENGTH),
            self.read(cl.MISC_OFFSET, cl.MISC_LENGTH),
        )

    def fingerprint(self) -> bytes:
        return self.read(0, cl.GATE_WATCH_LENGTH)

    def zone(self) -> tuple[int, int]:
        """(current zone, last zone) from the Situation block - see SITUATION_* in client_logic."""
        data = self.read(cl.SITUATION_OFFSET, cl.SITUATION_LAST_ZONE + 2)
        return (struct.unpack_from("<H", data, cl.SITUATION_ZONE)[0],
                struct.unpack_from("<H", data, cl.SITUATION_LAST_ZONE)[0])

    def trainer(self) -> cl.Trainer:
        return cl.read_trainer(self.read(cl.MYSTATUS_OFFSET, cl.MYSTATUS_LENGTH))

    def _flag_offset(self, index: int) -> int:
        return cl.EVENTWORK_OFFSET + cl.FLAG_BYTES_OFFSET + (index >> 3)

    def flag(self, index: int) -> bool:
        return bool(self.read(self._flag_offset(index), 1)[0] & (1 << (index & 7)))

    def set_flag(self, index: int) -> None:
        offset = self._flag_offset(index)
        self.write(offset, bytes([self.read(offset, 1)[0] | (1 << (index & 7))]))

    def pouch_slot(self, pouch_name: str, slot: int) -> int:
        pouch = cl.POUCHES[pouch_name]
        return struct.unpack("<I", self.read(cl.MYITEM_OFFSET + pouch.offset + slot * 4, 4))[0]

    def grant(self, pouch_name: str, item_id: int, quantity: int,
              minimum: bool = False) -> Optional[tuple[int, int, int]]:
        """Adds items; returns (slot, old raw value, new raw value), or None if the pouch is full."""
        pouch = cl.POUCHES[pouch_name]
        raw = self.read(cl.MYITEM_OFFSET + pouch.offset, pouch.slots * 4)
        if minimum:
            for slot in range(pouch.slots):
                value = struct.unpack_from("<I", raw, slot * 4)[0]
                sid, count, _, _ = cl.decode_slot(value)
                if sid == item_id and count >= quantity:
                    return slot, value, value
                if sid == item_id:
                    quantity -= count
                    break
        plan = cl.plan_grant(raw, pouch, item_id, quantity)
        if plan is None:
            return None
        slot, value = plan
        old = struct.unpack_from("<I", raw, slot * 4)[0]
        self.write(cl.MYITEM_OFFSET + pouch.offset + slot * 4, struct.pack("<I", value))
        return slot, old, value

    def money(self) -> int:
        return struct.unpack("<I", self.read(cl.MISC_OFFSET + cl.MISC_MONEY, 4))[0]

    def set_money(self, amount: int) -> None:
        self.write(cl.MISC_OFFSET + cl.MISC_MONEY, struct.pack("<I", max(0, min(amount, cl.MONEY_MAX))))

    def _party_stats(self, slot: int) -> tuple[int, bytearray]:
        record = cl.PARTY_OFFSET + slot * cl.PARTY_RECORD
        ec = struct.unpack("<I", self.read(record, 4))[0]
        stats = cl.crypt_party_stats(self.read(record + cl.PK7_STATS_OFFSET, cl.PK7_STATS_LENGTH), ec)
        return ec, bytearray(stats)

    def _write_party_stats(self, slot: int, ec: int, stats: bytearray) -> None:
        record = cl.PARTY_OFFSET + slot * cl.PARTY_RECORD
        self.write(record + cl.PK7_STATS_OFFSET, cl.crypt_party_stats(bytes(stats), ec))

    def party_count(self) -> int:
        return min(self.read(cl.PARTY_OFFSET + cl.PARTY_COUNT, 1)[0], cl.PARTY_SLOTS)

    def party_hp(self) -> list[int]:
        hp = cl.PK7_HP - cl.PK7_STATS_OFFSET
        return [struct.unpack_from("<H", self._party_stats(s)[1], hp)[0] for s in range(self.party_count())]

    def party_alive(self) -> Optional[bool]:
        """None before the player has a party."""
        hp = self.party_hp()
        return any(value > 0 for value in hp) if hp else None

    def faint_party(self) -> int:
        hp = cl.PK7_HP - cl.PK7_STATS_OFFSET
        changed = 0
        for slot in range(self.party_count()):
            ec, stats = self._party_stats(slot)
            if struct.unpack_from("<H", stats, hp)[0]:
                struct.pack_into("<H", stats, hp, 0)
                self._write_party_stats(slot, ec, stats)
                changed += 1
        return changed

    def apply_status(self, status_bit: int) -> bool:
        """Give the first conscious party member a persistent status."""
        hp = cl.PK7_HP - cl.PK7_STATS_OFFSET
        status = cl.PK7_STATUS - cl.PK7_STATS_OFFSET
        for slot in range(self.party_count()):
            ec, stats = self._party_stats(slot)
            if struct.unpack_from("<H", stats, hp)[0] == 0:
                continue
            struct.pack_into("<I", stats, status, status_bit)
            self._write_party_stats(slot, ec, stats)
            return True
        return False


# ---------------------------------------------------------------------------
# Attaching
# ---------------------------------------------------------------------------


def open_transports(mode: str, rpc_address: tuple[str, int], gdb_address: tuple[Optional[str], int],
                    process_name: str, warn: Warn = _no_warn) -> list[mb.MemoryTransport]:
    """Possible transports for the selected mode (auto/process/rpc/gdb), best first."""
    if mode == "gdb":
        host, port = gdb_address
        if not host:
            raise mb.TransportError("--transport gdb needs --gdb-host <3DS IP address>.")
        return [mb.GdbTransport(host, port)]
    rpc: Optional[mb.CitraRpcTransport] = None
    if mode in ("auto", "rpc"):
        try:
            rpc = mb.CitraRpcTransport(*rpc_address)
        except (mb.TransportError, OSError) as exc:
            if mode == "rpc":
                raise mb.TransportError(f"Emulator RPC server: {exc}") from exc
    if mode == "rpc":
        return [rpc]  # type: ignore[list-item]
    try:
        pm, candidates = mb.ProcessTransport.candidates(process_name)
    except mb.TransportError:
        if rpc is not None:
            warn("rpc-only", "Using the emulator RPC server only: checks work, but received items "
                             "cannot be written (Azahar ignores RPC writes to USUM's save).")
            return [rpc]
        raise
    if not candidates:
        raise mb.TransportError(f"No emulated FCRAM found in {process_name}; is a game running?")
    transports: list[mb.MemoryTransport] = []
    for candidate in candidates:
        local = mb.ProcessTransport(pm, candidate.data_start, candidate.size, candidate.exact)
        if rpc is not None:
            local.calibrate(rpc)
            transports.append(mb.HybridTransport(local, rpc))
        else:
            transports.append(local)
    return transports


def _scan_window(transport: mb.MemoryTransport, center: int) -> list[int]:
    start = max(mb.NEW_LINEAR_HEAP_VA, center - gs.SAVE_HINT_WINDOW)
    try:
        data = transport.read(start, 2 * gs.SAVE_HINT_WINDOW)
    except mb.TransportError:
        return []
    return [start + offset for offset in cl.candidate_save_offsets(data)]


def find_saves(transport: mb.MemoryTransport, *, override: Optional[int] = None, last: Optional[int] = None,
               warn: Warn = _no_warn, info: Info = _no_info, full_scan: bool = True) -> list[int]:
    """VAs of plausible save buffers: pinned VA, last VA, version hints, then (optionally) a full scan."""
    if override is not None:
        return [override] if SaveMemory(transport, override).still_valid() else []
    for hint in (last, *gs.SAVE_VA_HINTS):
        if hint is not None and SaveMemory(transport, hint).still_valid():
            return [hint]
    if not isinstance(transport, (mb.ProcessTransport, mb.HybridTransport)):  # no fast bulk copy
        for hint in gs.SAVE_VA_HINTS:
            found = _scan_window(transport, hint)
            if found:
                return found
        if isinstance(transport, mb.GdbTransport):
            warn("gdb-scan", "Save buffer not at the expected address; a full scan over GDB would "
                             "take very long. Find it once with the emulator, then use /saveva.")
            return []
        if not full_scan:
            return []
        info("Scanning the game's memory for the save buffer (this can take a minute over RPC)...")
    if not full_scan:
        return []
    return mb.scan_linear_heap(transport, cl.candidate_save_offsets)
