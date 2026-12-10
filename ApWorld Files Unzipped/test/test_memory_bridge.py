import socket
import struct
import threading
import unittest

from .. import memory_bridge as mb
from .memory_fakes import FakePm, FakeTransport

HEAP = mb.NEW_LINEAR_HEAP_VA


class TestFcramDiscovery(unittest.TestCase):
    def test_exact_regions_start_at_their_base(self) -> None:
        for size in (mb.FCRAM_OLD_SIZE, mb.FCRAM_N3DS_SIZE):
            candidate = mb.classify_fcram_region(0x1000_0000, size, b"")
            self.assertEqual((candidate.data_start, candidate.size, candidate.exact), (0x1000_0000, size, True))

    def test_nt_heap_block_skips_the_verified_header(self) -> None:
        region = mb.FCRAM_N3DS_SIZE + 0x1000
        header = bytearray(0x40)
        struct.pack_into("<QQ", header, 0x20, mb.FCRAM_N3DS_SIZE + 0x40, region)
        candidate = mb.classify_fcram_region(0x2000_0000, region, bytes(header))
        self.assertEqual((candidate.data_start, candidate.exact), (0x2000_0040, True))

    def test_unknown_allocator_is_flagged_inexact(self) -> None:
        candidate = mb.classify_fcram_region(0x2000_0000, mb.FCRAM_N3DS_SIZE + 0x1000, bytes(0x40))
        self.assertFalse(candidate.exact)
        self.assertIsNone(mb.classify_fcram_region(0, 0x0400_0000, b""))


class TestProcessTransport(unittest.TestCase):
    def test_translates_linear_heap_addresses_only(self) -> None:
        pm = FakePm(0x5000_0000, bytearray(0x2000))
        transport = mb.ProcessTransport(pm, 0x5000_0000, 0x2000)
        transport.write(HEAP + 0x10, b"\x01\x02")
        self.assertEqual(pm.data[0x10:0x12], b"\x01\x02")
        self.assertEqual(transport.read(HEAP + 0x10, 2), b"\x01\x02")
        self.assertFalse(transport.can_write(0x0010_0000, 4))
        with self.assertRaises(mb.TransportError):
            transport.read(HEAP + 0x1FFF, 2)

    def test_calibration_finds_the_true_data_start(self) -> None:
        payload = bytes(range(256)) * 0x200
        host = bytearray(0x40) + bytearray(payload)  # real data 0x40 into the region
        pm = FakePm(0x5000_0000, host)
        guess = mb.ProcessTransport(pm, 0x5000_0000, len(payload), exact=False)
        reference = FakeTransport()
        reference.map(HEAP, payload)
        self.assertTrue(guess.calibrate(reference, probe_vas=(HEAP + 0x1000,)))
        self.assertEqual(guess.data_start, 0x5000_0040)
        self.assertTrue(guess.addresses_exact)

    def test_uniform_probe_data_is_not_trusted(self) -> None:
        pm = FakePm(0x5000_0000, bytearray(0x4000))
        guess = mb.ProcessTransport(pm, 0x5000_0000, 0x3000, exact=False)
        reference = FakeTransport()
        reference.map(HEAP, bytes(0x3000))
        self.assertFalse(guess.calibrate(reference, probe_vas=(HEAP + 0x100,)))
        self.assertFalse(guess.addresses_exact)


class FakeRpcServer(threading.Thread):
    """Azahar's RPC server semantics: exact version match, process selection, write ranges."""

    def __init__(self, version: int, max_data: int, memory: FakeTransport, title_id: int) -> None:
        super().__init__(daemon=True)
        self.version = version
        self.max_data = max_data
        self.memory = memory
        self.title_id = title_id
        self.selected = None
        self.accepted_writes: list[int] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.stopping = threading.Event()

    def run(self) -> None:
        while not self.stopping.is_set():
            try:
                packet, client = self.sock.recvfrom(0x10000)
            except socket.timeout:
                continue
            except OSError:
                return
            version, request_id, kind, size = mb.RPC_HEADER.unpack_from(packet)
            body = packet[mb.RPC_HEADER.size:]
            if version != self.version:
                continue
            reply = b""
            if kind == mb.RPC_PROCESS_LIST:
                reply = struct.pack("<I", 2) + mb.RPC_PROCESS_INFO.pack(3, 0x0004_0130_0000_2002, b"menu") \
                    + mb.RPC_PROCESS_INFO.pack(0x2A, self.title_id, b"game")
            elif kind == mb.RPC_SET_GET_PROCESS:
                self.selected = struct.unpack_from("<II", body)[1]
            elif kind == mb.RPC_READ_MEMORY:
                address, length = struct.unpack_from("<II", body)
                if self.selected is not None and length <= self.max_data:
                    reply = self.memory.read(address, length)
            elif kind == mb.RPC_WRITE_MEMORY:
                address, length = struct.unpack_from("<II", body)
                if any(start <= address < end for start, end in mb.RPC_WRITABLE_RANGES):
                    self.memory.write(address, body[8:8 + length])
                    self.accepted_writes.append(address)
            self.sock.sendto(mb.RPC_HEADER.pack(version, request_id, kind, len(reply)) + reply, client)

    def stop(self) -> None:
        self.stopping.set()
        self.join()
        self.sock.close()


class TestCitraRpcTransport(unittest.TestCase):
    def _server(self, version: int, max_data: int) -> tuple[FakeRpcServer, FakeTransport]:
        memory = FakeTransport()
        memory.map(HEAP, bytes(i & 0xFF for i in range(0x3000)))
        memory.map(0x0010_0000, bytes(0x100))
        server = FakeRpcServer(version, max_data, memory, mb.TITLE_IDS[1])
        server.start()
        self.addCleanup(server.stop)
        return server, memory

    def test_negotiates_and_selects_the_game(self) -> None:
        for version, max_data in ((2, 0x8000), (1, 0x400)):
            with self.subTest(version=version):
                server, memory = self._server(version, max_data)
                transport = mb.CitraRpcTransport("127.0.0.1", server.port, timeout=0.3)
                self.addCleanup(transport.close)
                self.assertEqual((transport.version, transport.max_data), (version, max_data))
                self.assertEqual((server.selected, transport.title_id), (0x2A, mb.TITLE_IDS[1]))
                self.assertEqual(transport.read(HEAP + 5, 0x2800), memory.read(HEAP + 5, 0x2800))

    def test_save_writes_are_refused_before_reaching_the_emulator(self) -> None:
        server, memory = self._server(2, 0x8000)
        transport = mb.CitraRpcTransport("127.0.0.1", server.port, timeout=0.3)
        self.addCleanup(transport.close)
        self.assertFalse(transport.can_write(HEAP + 0x10))
        with self.assertRaisesRegex(mb.TransportError, "linear heap"):
            transport.write(HEAP + 0x10, b"\xFF")
        transport.write(0x0010_0010, b"\xAB")
        self.assertEqual(server.accepted_writes, [0x0010_0010])
        self.assertEqual(memory.read(0x0010_0010, 1), b"\xAB")

    def test_missing_server_is_a_transport_error(self) -> None:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        with self.assertRaises(mb.TransportError):
            mb.CitraRpcTransport("127.0.0.1", port, timeout=0.1)


class FakeGdbStub(threading.Thread):
    """Minimal all-stop Rosalina-like stub speaking the GDB remote protocol."""

    def __init__(self, sock: socket.socket, memory: FakeTransport) -> None:
        super().__init__(daemon=True)
        self.sock = sock
        self.memory = memory
        self.ack = True
        self.running = False
        self.log: list[bytes] = []

    def _send(self, payload: bytes) -> None:
        self.sock.sendall(mb.gdb_frame(payload))

    def run(self) -> None:
        buffer = b""
        while True:
            try:
                data = self.sock.recv(4096)
            except OSError:
                return
            if not data:
                return
            buffer += data
            while buffer:
                head = buffer[:1]
                if head in (b"+", b"-"):
                    buffer = buffer[1:]
                elif head == b"\x03":
                    buffer = buffer[1:]
                    self.running = False
                    self._send(b"T02")
                elif head == b"$":
                    end = buffer.find(b"#")
                    if end < 0 or len(buffer) < end + 3:
                        break
                    payload, buffer = buffer[1:end], buffer[end + 3:]
                    if self.ack:
                        self.sock.sendall(b"+")
                    self._dispatch(payload)
                else:
                    buffer = buffer[1:]

    def _dispatch(self, payload: bytes) -> None:
        self.log.append(payload[:1])
        if payload.startswith(b"qSupported"):
            self._send(b"PacketSize=400;QStartNoAckMode+;multiprocess+")
        elif payload == b"QStartNoAckMode":
            self._send(b"OK")
            self.ack = False
        elif payload == b"?":
            self._send(b"T05")
        elif payload == b"c":
            self.running = True
        elif payload == b"D":
            self._send(b"OK")
        elif payload.startswith(b"m"):
            assert not self.running, "memory read while the game is running"
            address, length = (int(v, 16) for v in payload[1:].split(b","))
            self._send(self.memory.read(address, length).hex().encode())
        elif payload.startswith(b"M"):
            assert not self.running, "memory write while the game is running"
            head, data = payload[1:].split(b":")
            address = int(head.split(b",")[0], 16)
            self.memory.write(address, bytes.fromhex(data.decode()))
            self._send(b"OK")


class TestGdbTransport(unittest.TestCase):
    def test_reads_and_writes_while_paused_then_resumes(self) -> None:
        memory = FakeTransport()
        memory.map(HEAP, bytes(i % 251 for i in range(0x1000)))
        client, server = socket.socketpair()
        stub = FakeGdbStub(server, memory)
        stub.start()
        transport = mb.GdbTransport("unused", sock=client, timeout=2.0)
        self.assertEqual(transport.packet_size, 0x400)
        self.assertFalse(transport.ack)
        with transport.session():
            self.assertEqual(transport.read(HEAP + 3, 0x700), memory.read(HEAP + 3, 0x700))
            transport.write(HEAP + 0x20, b"\xDE\xAD")
        self.assertEqual(memory.read(HEAP + 0x20, 2), b"\xDE\xAD")
        self.assertFalse(transport.stopped)
        transport.close()
        stub.join(2)
        server.close()

    def test_decode_handles_escapes_and_run_length(self) -> None:
        self.assertEqual(mb.gdb_decode(b"}\x03ab"), b"#ab")
        self.assertEqual(mb.gdb_decode(b"0* "), b"0" * 4)  # ' ' = 32 -> 3 repeats


class TestLinearHeapScan(unittest.TestCase):
    def test_chunked_scan_finds_matches_across_chunk_edges(self) -> None:
        memory = FakeTransport()
        heap = bytearray(0x3000)
        heap[0x0FFE:0x1002] = b"MAGC"
        memory.map(HEAP, heap)
        found = mb.scan_linear_heap(memory, lambda data: [i for i in range(len(data)) if data.startswith(b"MAGC", i)],
                                    length=0x3000, chunk=0x1000, overlap=0x10)
        self.assertEqual(found, [HEAP + 0x0FFE])
