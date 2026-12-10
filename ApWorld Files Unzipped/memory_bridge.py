"""
memory_bridge.py
================
One read/write interface over every way the client can reach the game's RAM.

All addresses are 3DS *process virtual addresses* of the running USUM title
(for example the save buffer around 0x33xxxxxx in the new linear heap). Each
transport translates them to whatever it talks to:

ProcessTransport  (Azahar / Citra / Lime3DS on Windows, via pymem)
    Reads and writes the emulator's host-side copy of FCRAM directly. Only the
    application's linear heap (VA 0x30000000 + FCRAM offset) is reachable this
    way, which is where the save buffer and the battle structures live. This is
    the only emulator path that can *write* the save: see CitraRpcTransport.

CitraRpcTransport (Azahar / Citra / Lime3DS "RPC server", UDP 45987)
    Protocol from azahar-emu/azahar src/core/rpc (packet.h, rpc_server.cpp,
    udp_server.cpp): little-endian header (version, id, type, size) + payload.
    Version 1 (Citra, Azahar <= 2121: up to 1024 data bytes, 32 on old Citra)
    and version 2 (Azahar 2127+: up to 32 KiB) are both negotiated. The server
    refuses WriteMemory outside the process image, the 0x08000000 heap, the
    legacy 0x14000000 linear heap and the N3DS extra RAM - so writes to USUM's
    0x30000000 linear heap (the save) are silently dropped. This transport is
    therefore read-only for our purposes and rejects such writes loudly.

GdbTransport      (Luma3DS Rosalina GDB stub, real hardware, TCP 4000+n)
    Plain GDB remote serial protocol (`m`/`M`). Rosalina's stub is all-stop, so
    every batch of accesses interrupts the game (0x03), does its work and
    continues (`c`): a short pause per poll. Untested on hardware.

HybridTransport
    Routes linear-heap accesses to a ProcessTransport and everything else
    (code fingerprinting, out-of-heap pointers) to an RPC transport.
"""

from __future__ import annotations

import contextlib
import ctypes
import random
import socket
import struct
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Iterator, Optional, Sequence

NEW_LINEAR_HEAP_VA = 0x3000_0000
FCRAM_OLD_SIZE = 0x0800_0000
FCRAM_N3DS_SIZE = 0x1000_0000
PROCESS_IMAGE_VA = 0x0010_0000

TITLE_IDS = (0x0004_0000_001B_5000, 0x0004_0000_001B_5100)  # Ultra Sun, Ultra Moon

# Azahar ships with its RPC server off (qt-config.ini: enable_rpc_server=false), which
# is what made the first live session produce no telemetry or client RAM reads.
RPC_DISABLED_HINT = (
    "In Azahar/Citra/Lime3DS open Emulation > Configure > Debug, tick 'Enable RPC Server' "
    "(qt-config.ini: enable_rpc_server=true), then restart the emulator."
)


class TransportError(Exception):
    """The transport cannot perform the requested access (yet)."""


class MemoryTransport(ABC):
    name = "memory"

    @abstractmethod
    def read(self, address: int, length: int) -> bytes: ...

    @abstractmethod
    def write(self, address: int, data: bytes) -> None: ...

    def can_read(self, address: int, length: int = 1) -> bool:
        return True

    def can_write(self, address: int, length: int = 1) -> bool:
        return True

    def close(self) -> None:
        pass

    @contextlib.contextmanager
    def session(self) -> Iterator[None]:
        """Groups several accesses (GDB pauses the game once per session)."""
        yield

    def linear_heap_dump(self, length: int) -> Optional[bytes]:
        """Fast bulk copy of the linear heap from VA 0x30000000, if supported."""
        return None

    @property
    def addresses_exact(self) -> bool:
        """False when absolute VAs are only known up to an uncalibrated shift."""
        return True

    def read_u32(self, address: int) -> int:
        return struct.unpack("<I", self.read(address, 4))[0]

    def read_u16(self, address: int) -> int:
        return struct.unpack("<H", self.read(address, 2))[0]


# ---------------------------------------------------------------------------
# pymem / host process
# ---------------------------------------------------------------------------


class _MBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", ctypes.c_uint32),
        ("RegionSize", ctypes.c_size_t),
        ("State", ctypes.c_uint32),
        ("Protect", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
    ]


MEM_COMMIT = 0x1000
PAGE_READWRITE = 0x04
MEM_PRIVATE = 0x20000
# Large NT-heap blocks (HeapAlloc/operator new above ~512 KiB) are their own
# VirtualAlloc region with a 0x40-byte _HEAP_VIRTUAL_ALLOC_ENTRY in front on
# x64; CommitSize and ReserveSize are the u64s at +0x20/+0x28.
NT_HEAP_LARGE_HEADER = 0x40
_SLACK = 0x10000


@dataclass(frozen=True)
class FcramCandidate:
    region_base: int
    region_size: int
    data_start: int
    size: int
    exact: bool


def classify_fcram_region(region_base: int, region_size: int, header: bytes) -> Optional[FcramCandidate]:
    """
    Decides whether a committed RW private region is the emulated FCRAM.

    Older Citra builds mapped FCRAM as its own 128 MiB region (data at the
    region base). Azahar allocates `new u8[FCRAM_N3DS_SIZE]` (256 MiB), which
    on the Windows NT heap becomes a slightly larger region whose data starts
    after the large-block header. `header` is the region's first 0x40 bytes.
    """
    for size in (FCRAM_N3DS_SIZE, FCRAM_OLD_SIZE):
        if region_size == size:
            return FcramCandidate(region_base, region_size, region_base, size, True)
        if size < region_size <= size + _SLACK:
            if len(header) >= 0x30:
                commit, reserve = struct.unpack_from("<QQ", header, 0x20)
                if any(size + NT_HEAP_LARGE_HEADER <= value <= region_size for value in (commit, reserve)):
                    return FcramCandidate(region_base, region_size, region_base + NT_HEAP_LARGE_HEADER, size, True)
            # Unknown allocator: the save can still be found by scanning, but
            # absolute VAs (battle probes) need calibration.
            return FcramCandidate(region_base, region_size, region_base + NT_HEAP_LARGE_HEADER, size, False)
    return None


def _iter_regions(process_handle: int) -> Iterator[tuple[int, int, int, int, int]]:
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    mbi = _MBI()
    address = 0
    while address < 0x7FFF_FFFF_FFFF:
        if not kernel32.VirtualQueryEx(process_handle, ctypes.c_void_p(address), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            return
        base = mbi.BaseAddress or 0
        if not mbi.RegionSize:
            return
        yield base, mbi.RegionSize, mbi.State, mbi.Protect, mbi.Type
        address = base + mbi.RegionSize


class ProcessTransport(MemoryTransport):
    """
    `pm` is any object with pymem's read_bytes(address, n) / write_bytes(address,
    data, n); `data_start` is the host address of FCRAM offset 0.
    """

    name = "process"

    def __init__(self, pm, data_start: int, size: int, exact: bool = True, label: str = "process") -> None:
        self.pm = pm
        self.data_start = data_start
        self.size = size
        self.exact = exact
        self.label = label

    @classmethod
    def candidates(cls, process_name: str) -> tuple[object, list[FcramCandidate]]:
        if sys.platform != "win32":
            raise TransportError("The process transport needs Windows; use --transport rpc or gdb.")
        try:
            import pymem
        except ImportError as exc:
            raise TransportError("The process transport needs 'pip install pymem'.") from exc
        try:
            pm = pymem.Pymem(process_name)
        except Exception as exc:  # pymem raises its own ProcessNotFound
            raise TransportError(f"{process_name} is not running.") from exc
        found = []
        for base, size, state, protect, kind in _iter_regions(pm.process_handle):
            if state != MEM_COMMIT or protect != PAGE_READWRITE or kind != MEM_PRIVATE:
                continue
            if not (FCRAM_OLD_SIZE <= size <= FCRAM_N3DS_SIZE + _SLACK):
                continue
            candidate = classify_fcram_region(base, size, pm.read_bytes(base, NT_HEAP_LARGE_HEADER))
            if candidate is not None:
                found.append(candidate)
        return pm, found

    @property
    def addresses_exact(self) -> bool:
        return self.exact

    def calibrate(self, reference: MemoryTransport,
                  probe_vas: Sequence[int] = (NEW_LINEAR_HEAP_VA + 0x100, NEW_LINEAR_HEAP_VA + 0x1_0000,
                                              NEW_LINEAR_HEAP_VA + 0x10_0000),
                  length: int = 0x200, slack: int = NT_HEAP_LARGE_HEADER) -> bool:
        """
        Fixes `data_start` exactly by locating bytes read through another
        transport. The real start is within `slack` bytes of the guess, so the
        search window never leaves the FCRAM region.
        """
        for probe_va in probe_vas:
            try:
                wanted = reference.read(probe_va, length)
            except TransportError:
                return False
            if len(set(wanted)) < 8:
                continue  # too uniform to locate unambiguously
            offset = probe_va - NEW_LINEAR_HEAP_VA
            window_start = self.data_start + offset - slack
            try:
                window = self.pm.read_bytes(window_start, length + 2 * slack)
            except Exception:
                return False
            hit = window.find(wanted)
            if hit < 0 or window.find(wanted, hit + 1) >= 0:
                continue
            self.data_start = window_start + hit - offset
            self.exact = True
            return True
        return False

    def _host(self, address: int, length: int) -> int:
        offset = address - NEW_LINEAR_HEAP_VA
        if offset < 0 or offset + length > self.size:
            raise TransportError(f"{address:#010x} is outside the linear heap the process transport can reach.")
        return self.data_start + offset

    def can_read(self, address: int, length: int = 1) -> bool:
        return 0 <= address - NEW_LINEAR_HEAP_VA and address - NEW_LINEAR_HEAP_VA + length <= self.size

    can_write = can_read

    def read(self, address: int, length: int) -> bytes:
        return self.pm.read_bytes(self._host(address, length), length)

    def write(self, address: int, data: bytes) -> None:
        self.pm.write_bytes(self._host(address, len(data)), data, len(data))

    def linear_heap_dump(self, length: int) -> Optional[bytes]:
        return self.pm.read_bytes(self.data_start, min(length, self.size))

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.pm.close_process()


# ---------------------------------------------------------------------------
# Citra / Azahar RPC
# ---------------------------------------------------------------------------

RPC_DEFAULT_PORT = 45987
RPC_HEADER = struct.Struct("<IIII")
RPC_READ_MEMORY = 1
RPC_WRITE_MEMORY = 2
RPC_PROCESS_LIST = 3
RPC_SET_GET_PROCESS = 4
RPC_PROCESS_INFO = struct.Struct("<IQ8s")

# HandleWriteMemory only checks the start address against these ranges.
RPC_WRITABLE_RANGES = (
    (0x0010_0000, 0x0400_0000),  # process image
    (0x0800_0000, 0x1000_0000),  # heap
    (0x1400_0000, 0x1C00_0000),  # legacy linear heap
    (0x1E80_0000, 0x1EC0_0000),  # N3DS extra RAM
)


class CitraRpcTransport(MemoryTransport):
    name = "rpc"

    def __init__(self, host: str = "127.0.0.1", port: int = RPC_DEFAULT_PORT, timeout: float = 1.0,
                 writable_ranges: Sequence[tuple[int, int]] = RPC_WRITABLE_RANGES,
                 title_ids: Sequence[int] = TITLE_IDS) -> None:
        self.address = (host, port)
        self.timeout = timeout
        self.writable_ranges = tuple(writable_ranges)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(timeout)
        self.version = 0
        self.max_data = 0
        self.title_id: Optional[int] = None
        self.pid: Optional[int] = None
        try:
            self._negotiate()
            self._select_process(title_ids)
        except Exception:
            self.sock.close()
            raise

    # -- protocol -------------------------------------------------------

    def _request(self, kind: int, payload: bytes, version: Optional[int] = None) -> bytes:
        version = self.version if version is None else version
        request_id = random.getrandbits(32)
        self.sock.sendto(RPC_HEADER.pack(version, request_id, kind, len(payload)) + payload, self.address)
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TransportError(
                    f"No RPC reply from {self.address[0]}:{self.address[1]}. {RPC_DISABLED_HINT}"
                )
            self.sock.settimeout(remaining)
            try:
                reply, _ = self.sock.recvfrom(RPC_HEADER.size + 0x8000)
            except socket.timeout as exc:
                raise TransportError(
                    f"No RPC reply from {self.address[0]}:{self.address[1]}. {RPC_DISABLED_HINT}"
                ) from exc
            except OSError as exc:  # Windows reports ICMP port-unreachable here
                raise TransportError(f"RPC server unreachable ({exc}). {RPC_DISABLED_HINT}") from exc
            if len(reply) < RPC_HEADER.size:
                continue
            r_version, r_id, r_kind, r_size = RPC_HEADER.unpack_from(reply)
            if r_id != request_id or r_kind != kind:
                continue  # stale reply to an earlier, timed-out request
            data = reply[RPC_HEADER.size:]
            if r_version != version or len(data) != r_size:
                raise TransportError("Malformed RPC reply.")
            return data

    def _negotiate(self) -> None:
        for version, max_data in ((2, 0x8000), (1, 0x400)):
            try:
                reply = self._request(RPC_PROCESS_LIST, struct.pack("<II", 0, 64), version)
            except TransportError:
                continue
            if len(reply) >= 4:
                self.version, self.max_data = version, max_data
                self._process_reply = reply
                return
        # Pre-Azahar Citra: version 1, 32-byte packets, no process list.
        reply = self._request(RPC_READ_MEMORY, struct.pack("<II", NEW_LINEAR_HEAP_VA, 4), 1)
        if len(reply) != 4:
            raise TransportError("The emulator's RPC server did not answer a memory read.")
        self.version, self.max_data = 1, 32
        self._process_reply = b""

    def _select_process(self, title_ids: Sequence[int]) -> None:
        reply = self._process_reply
        if not reply:
            return
        count = struct.unpack_from("<I", reply)[0]
        for index in range(count):
            start = 4 + index * RPC_PROCESS_INFO.size
            if start + RPC_PROCESS_INFO.size > len(reply):
                break
            pid, title_id, _ = RPC_PROCESS_INFO.unpack_from(reply, start)
            if title_id in title_ids:
                self._request(RPC_SET_GET_PROCESS, struct.pack("<II", 1, pid))
                self.pid, self.title_id = pid, title_id
                return
        raise TransportError("Ultra Sun / Ultra Moon is not running in the emulator yet.")

    # -- access ---------------------------------------------------------

    def read(self, address: int, length: int) -> bytes:
        out = bytearray()
        while len(out) < length:
            chunk = min(self.max_data, length - len(out))
            data = self._request(RPC_READ_MEMORY, struct.pack("<II", address + len(out), chunk))
            if len(data) != chunk:
                raise TransportError(f"RPC read of {address + len(out):#010x} failed.")
            out += data
        return bytes(out)

    def can_write(self, address: int, length: int = 1) -> bool:
        return any(start <= address < end for start, end in self.writable_ranges)

    def write(self, address: int, data: bytes) -> None:
        step = self.max_data - 8
        for offset in range(0, len(data), step):
            target = address + offset
            if not self.can_write(target):
                raise TransportError(
                    f"The emulator RPC server ignores writes to {target:#010x} (USUM's linear heap). "
                    "Item delivery needs the process transport on Windows."
                )
            piece = data[offset:offset + step]
            self._request(RPC_WRITE_MEMORY, struct.pack("<II", target, len(piece)) + piece)

    def close(self) -> None:
        self.sock.close()


# ---------------------------------------------------------------------------
# Luma3DS Rosalina GDB stub
# ---------------------------------------------------------------------------

GDB_PORT_BASE = 4000


def gdb_checksum(payload: bytes) -> bytes:
    return b"%02x" % (sum(payload) & 0xFF)


def gdb_frame(payload: bytes) -> bytes:
    return b"$" + payload + b"#" + gdb_checksum(payload)


def gdb_decode(body: bytes) -> bytes:
    """Undo GDB binary escaping ('}') and run-length encoding ('*')."""
    out = bytearray()
    index = 0
    while index < len(body):
        char = body[index]
        if char == 0x7D and index + 1 < len(body):
            out.append(body[index + 1] ^ 0x20)
            index += 2
        elif char == 0x2A and out and index + 1 < len(body):
            out += bytes([out[-1]]) * (body[index + 1] - 29)
            index += 2
        else:
            out.append(char)
            index += 1
    return bytes(out)


class GdbTransport(MemoryTransport):
    """
    Connect after selecting the game in Rosalina's process list (it shows the
    port, 4000-4002) or after "Force-debug next application at launch".
    """

    name = "gdb"

    def __init__(self, host: str, port: int = GDB_PORT_BASE, timeout: float = 3.0,
                 sock: Optional[socket.socket] = None) -> None:
        self.sock = sock or socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buffer = b""
        self.ack = True
        self.packet_size = 0x400
        self.depth = 0
        self.stopped = True  # attaching stops the process
        try:
            supported = self._command(b"qSupported:multiprocess+;swbreak+")
            for feature in supported.split(b";"):
                if feature.startswith(b"PacketSize="):
                    self.packet_size = int(feature[11:], 16)
            if b"QStartNoAckMode+" in supported and self._command(b"QStartNoAckMode") == b"OK":
                self.ack = False
            self._command(b"?")
            self._resume()
        except Exception:
            self.sock.close()
            raise

    def _recv_byte(self) -> int:
        if not self.buffer:
            try:
                self.buffer = self.sock.recv(4096)
            except socket.timeout as exc:
                raise TransportError("The 3DS GDB stub stopped responding.") from exc
            if not self.buffer:
                raise TransportError("The 3DS closed the GDB connection.")
        byte, self.buffer = self.buffer[0], self.buffer[1:]
        return byte

    def _read_packet(self) -> bytes:
        while self._recv_byte() != 0x24:  # skip acks/noise until '$'
            pass
        body = bytearray()
        while (byte := self._recv_byte()) != 0x23:
            body.append(byte)
        checksum = bytes([self._recv_byte(), self._recv_byte()])
        if self.ack:
            self.sock.sendall(b"+" if checksum.lower() == gdb_checksum(bytes(body)) else b"-")
        return gdb_decode(bytes(body))

    def _send(self, payload: bytes) -> None:
        self.sock.sendall(gdb_frame(payload))

    def _command(self, payload: bytes) -> bytes:
        self._send(payload)
        return self._read_packet()

    def _pause(self) -> None:
        if self.stopped:
            return
        self.sock.sendall(b"\x03")
        while True:
            reply = self._read_packet()
            if reply[:1] in (b"T", b"S"):
                break
            if reply[:1] in (b"W", b"X"):
                raise TransportError("The game process exited.")
        self.stopped = True

    def _resume(self) -> None:
        if self.stopped:
            self._send(b"c")
            self.stopped = False

    @contextlib.contextmanager
    def session(self) -> Iterator[None]:
        if self.depth == 0:
            self._pause()
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
            if self.depth == 0:
                self._resume()

    def read(self, address: int, length: int) -> bytes:
        step = max(16, (self.packet_size - 8) // 2)
        out = bytearray()
        with self.session():
            while len(out) < length:
                chunk = min(step, length - len(out))
                reply = self._command(b"m%x,%x" % (address + len(out), chunk))
                if reply.startswith(b"E") or len(reply) != chunk * 2:
                    raise TransportError(f"GDB read of {address + len(out):#010x} failed ({reply[:8]!r}).")
                out += bytes.fromhex(reply.decode())
        return bytes(out)

    def write(self, address: int, data: bytes) -> None:
        step = max(16, (self.packet_size - 32) // 2)
        with self.session():
            for offset in range(0, len(data), step):
                piece = data[offset:offset + step]
                reply = self._command(b"M%x,%x:%s" % (address + offset, len(piece), piece.hex().encode()))
                if reply != b"OK":
                    raise TransportError(f"GDB write of {address + offset:#010x} failed ({reply[:8]!r}).")

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._pause()
            self._send(b"D")
        self.sock.close()


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


class HybridTransport(MemoryTransport):
    """Linear heap through `local`, everything else read through `remote`."""

    name = "process+rpc"

    def __init__(self, local: ProcessTransport, remote: MemoryTransport) -> None:
        self.local = local
        self.remote = remote

    def _pick(self, address: int, length: int) -> MemoryTransport:
        return self.local if self.local.can_read(address, length) else self.remote

    def read(self, address: int, length: int) -> bytes:
        return self._pick(address, length).read(address, length)

    def write(self, address: int, data: bytes) -> None:
        self._pick(address, len(data)).write(address, data)

    def can_write(self, address: int, length: int = 1) -> bool:
        return self._pick(address, length).can_write(address, length)

    def linear_heap_dump(self, length: int) -> Optional[bytes]:
        return self.local.linear_heap_dump(length)

    @property
    def addresses_exact(self) -> bool:
        return self.local.addresses_exact

    def close(self) -> None:
        self.local.close()
        self.remote.close()


def scan_linear_heap(transport: MemoryTransport, finder: Callable[[bytes], list[int]],
                     length: int = FCRAM_OLD_SIZE, chunk: int = 0x40_0000, overlap: int = 0x8000,
                     progress: Optional[Callable[[int], None]] = None) -> list[int]:
    """
    Runs `finder` (returns offsets) over the linear heap and returns matching
    VAs. Uses one bulk copy when the transport offers it, else chunked reads.
    """
    dump = transport.linear_heap_dump(length)
    if dump is not None:
        return [NEW_LINEAR_HEAP_VA + offset for offset in finder(dump)]
    found: set[int] = set()
    for start in range(0, length, chunk):
        size = min(chunk + overlap, length - start)
        try:
            data = transport.read(NEW_LINEAR_HEAP_VA + start, size)
        except TransportError:
            continue
        found.update(NEW_LINEAR_HEAP_VA + start + offset for offset in finder(data))
        if progress:
            progress(start + size)
    return sorted(found)
