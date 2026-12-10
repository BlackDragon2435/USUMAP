"""In-memory stand-ins for the emulator used by the transport and live-client tests."""

from __future__ import annotations

from typing import Optional

from .. import memory_bridge as mb


class FakePm:
    """pymem-like view of one host allocation."""

    def __init__(self, host_base: int, data: bytearray) -> None:
        self.host_base = host_base
        self.data = data
        self.closed = False

    def _offset(self, address: int, length: int) -> int:
        offset = address - self.host_base
        if offset < 0 or offset + length > len(self.data):
            raise OSError(f"unmapped host address {address:#x}")
        return offset

    def read_bytes(self, address: int, length: int) -> bytes:
        offset = self._offset(address, length)
        return bytes(self.data[offset:offset + length])

    def write_bytes(self, address: int, data: bytes, length: int) -> None:
        offset = self._offset(address, length)
        self.data[offset:offset + length] = data[:length]

    def close_process(self) -> None:
        self.closed = True


class FakeTransport(mb.MemoryTransport):
    """Sparse VA -> byte memory; regions must be mapped before use."""

    name = "fake"

    def __init__(self, exact: bool = True, writable: bool = True) -> None:
        self.regions: list[tuple[int, bytearray]] = []
        self.exact = exact
        self.writable = writable
        self.writes: list[tuple[int, bytes]] = []

    def map(self, address: int, data: bytes | bytearray) -> bytearray:
        region = bytearray(data)
        self.regions.append((address, region))
        return region

    def _find(self, address: int, length: int) -> Optional[tuple[bytearray, int]]:
        for start, region in self.regions:
            if start <= address and address + length <= start + len(region):
                return region, address - start
        return None

    def can_read(self, address: int, length: int = 1) -> bool:
        return self._find(address, length) is not None

    def can_write(self, address: int, length: int = 1) -> bool:
        return self.writable and self.can_read(address, length)

    def read(self, address: int, length: int) -> bytes:
        found = self._find(address, length)
        if found is None:
            raise mb.TransportError(f"unmapped {address:#x}")
        region, offset = found
        return bytes(region[offset:offset + length])

    def write(self, address: int, data: bytes) -> None:
        found = self._find(address, len(data))
        if found is None or not self.writable:
            raise mb.TransportError(f"cannot write {address:#x}")
        region, offset = found
        region[offset:offset + len(data)] = data
        self.writes.append((address, bytes(data)))

    @property
    def addresses_exact(self) -> bool:
        return self.exact
