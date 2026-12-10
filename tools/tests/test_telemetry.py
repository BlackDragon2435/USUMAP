"""
Tests for tools/azahar_telemetry.py and tools/analyze_session.py.

Run:  python -m unittest discover -s tools/tests
(The world modules are loaded from "ApWorld Files Unzipped" or $USUMAP_WORLD.)
"""

from __future__ import annotations

import json
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

import analyze_session as an  # noqa: E402
import azahar_telemetry as at  # noqa: E402
from _world import load_world  # noqa: E402

W = load_world()
mb, cl, gs, lm, catalog = W.mb, W.cl, W.gs, W.lm, W.catalog
PROBES = gs.probes_for("ultra_moon", None)
SAVE_VA = gs.SAVE_VA_HINTS[0]
BATTLE_RECORD = 0x3000_0800


def _flag_location() -> tuple[int, str]:
    for location_id, name in sorted(catalog.LOCATION_ID_TO_NAME.items()):
        trigger = catalog.location_trigger(location_id)
        if trigger and trigger[0] == "flag":
            return trigger[1], name
    raise AssertionError("catalog has no flag-triggered location")


FLAG, FLAG_NAME = _flag_location()
UNKNOWN_FLAG = next(f for f in range(cl.FLAG_COUNT - 1, 0, -1)
                    if f not in an.location_maps(W).flags)


class Memory:
    """Sparse VA -> bytes, like the emulated FCRAM."""

    def __init__(self) -> None:
        self.regions: list[tuple[int, bytearray]] = []
        self.lock = threading.Lock()

    def map(self, address: int, data: bytes) -> bytearray:
        region = bytearray(data)
        self.regions.append((address, region))
        return region

    def read(self, address: int, length: int) -> bytes:
        with self.lock:
            for start, region in self.regions:
                if start <= address and address + length <= start + len(region):
                    return bytes(region[address - start:address - start + length])
        return b""  # Azahar answers an unreadable range with an empty reply


def _party_save(hp: int) -> bytearray:
    save = bytearray(at.SAVE_SPAN)
    struct.pack_into("<I", save, cl.ZUKAN_OFFSET, cl.ZUKAN_MAGIC)
    save[cl.MYSTATUS_OFFSET + cl.MYSTATUS_GAME] = cl.GAME_BYTE_UM
    struct.pack_into("<I", save, cl.MYSTATUS_OFFSET, 0x1234_5678)
    save[cl.MYSTATUS_OFFSET + cl.MYSTATUS_OT:cl.MYSTATUS_OFFSET + cl.MYSTATUS_OT + 6] = "Ash".encode("utf-16-le")
    ec = 0xCAFE_F00D
    struct.pack_into("<I", save, cl.PARTY_OFFSET, ec)
    stats = bytearray(cl.PK7_STATS_LENGTH)
    struct.pack_into("<H", stats, cl.PK7_HP - cl.PK7_STATS_OFFSET, hp)
    start = cl.PARTY_OFFSET + cl.PK7_STATS_OFFSET
    save[start:start + cl.PK7_STATS_LENGTH] = cl.crypt_party_stats(bytes(stats), ec)
    save[cl.PARTY_OFFSET + cl.PARTY_COUNT] = 1
    struct.pack_into("<H", save, cl.SITUATION_OFFSET + cl.SITUATION_ZONE, 12)
    return save


class FakeAzahar(threading.Thread):
    """Azahar's RPC server (v2): process list, process selection, reads. `paused` drops packets."""

    def __init__(self, memory: Memory) -> None:
        super().__init__(daemon=True)
        self.memory = memory
        self.paused = threading.Event()
        self.stopping = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]

    def run(self) -> None:
        while not self.stopping.is_set():
            try:
                packet, peer = self.sock.recvfrom(0x10000)
            except socket.timeout:
                continue
            except OSError:
                return
            if self.paused.is_set():
                continue
            version, request_id, kind, _ = mb.RPC_HEADER.unpack_from(packet)
            if version != 2:
                continue
            body = packet[mb.RPC_HEADER.size:]
            reply = b""
            if kind == mb.RPC_PROCESS_LIST:
                reply = struct.pack("<I", 1) + mb.RPC_PROCESS_INFO.pack(0x2A, mb.TITLE_IDS[1], b"game")
            elif kind == mb.RPC_READ_MEMORY:
                address, length = struct.unpack_from("<II", body)
                reply = self.memory.read(address, length)
            try:
                self.sock.sendto(mb.RPC_HEADER.pack(version, request_id, kind, len(reply)) + reply, peer)
            except OSError:
                return

    def stop(self) -> None:
        self.stopping.set()
        self.join()
        self.sock.close()


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


class TestCollector(unittest.TestCase):
    def setUp(self) -> None:
        self.memory = Memory()
        self.save = self.memory.map(SAVE_VA, _party_save(hp=31))
        self.heap = self.memory.map(0x3000_0000, bytes(0x1000))
        self.server = FakeAzahar(self.memory)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.records: list[dict] = []
        self.clock = Clock()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.collector = at.Collector(
            W, self.records.append, clock=self.clock, heartbeat=1000.0,
            transport_factory=lambda: [mb.CitraRpcTransport("127.0.0.1", self.server.port, timeout=0.2)],
            calibration_path=self.folder / "missing.json", client_events=self.folder / "events.jsonl")
        self.addCleanup(lambda: self.collector.close("test"))

    def poll(self) -> None:
        self.clock.now += 0.5
        self.collector.poll()

    def _types(self, kind: str) -> list[dict]:
        return [r for r in self.records if r["type"] == kind]

    def _enter_battle(self, hp: int) -> None:
        struct.pack_into("<I", self.heap, PROBES.battle_status_va - 0x3000_0000, PROBES.battle_status_value)
        self.heap[PROBES.battle_status_va + PROBES.battle_substatus_offset - 0x3000_0000] = \
            PROBES.battle_substatus_value
        struct.pack_into("<I", self.heap, PROBES.battle_party_table_va - 0x3000_0000, BATTLE_RECORD)
        record = BATTLE_RECORD - 0x3000_0000
        struct.pack_into("<H", self.heap, record + PROBES.battle_species_offset, 25)
        for offset in PROBES.battle_hp_offsets:
            struct.pack_into("<H", self.heap, record + offset, hp)

    def test_records_connect_state_diffs_markers_and_reconnects(self) -> None:
        self.poll()
        connect = self._types("connect")[0]
        self.assertEqual((connect["title_id"], connect["game"], connect["transport"]),
                         ("0x00040000001B5100", "ultra_moon", "rpc"))
        self.assertEqual(self._types("save")[0]["found"], f"0x{SAVE_VA:08X}")
        self.assertEqual(len(self._types("baseline")), 1)
        first = self._types("state")[0]["changed"]
        self.assertEqual((first["in_battle"], first["save_party_hp"], first["zone"], first["battle_status"]),
                         (False, [31], 12, "0x00000000"))
        self.assertEqual(len(self._types("heartbeat")), 1)

        self.poll()  # nothing changed: no new state record
        self.assertEqual(len(self._types("state")), 1)

        self.save[cl.EVENTWORK_OFFSET + cl.FLAG_BYTES_OFFSET + FLAG // 8] |= 1 << (FLAG % 8)
        self._enter_battle(hp=17)
        self.poll()
        self.assertEqual(self._types("flags")[0]["set"], [FLAG])
        changed = self._types("state")[-1]["changed"]
        self.assertEqual((changed["in_battle"], changed["battle_hp"], changed["battle_ptrs"][0]),
                         (True, [17], f"0x{BATTLE_RECORD:08X}"))

        self.collector.mark("wild_battle")
        self.poll()
        marker = self._types("marker")[0]
        self.assertEqual((marker["tag"], marker["state"]["in_battle"]), ("wild_battle", True))

        self.server.paused.set()
        self.poll()
        self.assertEqual(len(self._types("disconnect")), 1)
        self.assertFalse(self.collector.connected)
        self.poll()  # still down: logged once, not every poll
        self.assertEqual(len(self._types("connect_failed")), 1)
        self.server.paused.clear()
        self.poll()
        self.assertEqual(len(self._types("connect")), 2)
        self.assertEqual(len(self._types("baseline")), 2)

        analysis = an.analyze(self.records, W)
        self.assertEqual([(m["tag"], m["result"]) for m in analysis.markers], [("wild_battle", "PASS")])
        self.assertIn(FLAG_NAME, [c["location"] for c in analysis.checks])
        self.assertIn("disconnect", [a["kind"] for a in analysis.anomalies])

    def test_client_events_are_merged(self) -> None:
        path = self.folder / "events.jsonl"
        old = {"time": self.collector.started - 50, "event": "session_start", "seed": "S1", "death_link": True}
        stale = {"time": self.collector.started - 40, "event": "item_written", "index": 0}
        path.write_text(json.dumps(old) + "\n" + json.dumps(stale) + "\n", encoding="utf-8")
        self.poll()
        client = self._types("client")
        self.assertEqual([(c["event"], c.get("replayed")) for c in client], [("session_start", True)])
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"time": self.clock.now, "event": "item_received", "index": 3}) + "\n")
            handle.write('{"time": 1, "event": "loc')  # half-written line
        self.poll()
        self.assertEqual([c["event"] for c in self._types("client")][1:], ["item_received"])
        with open(path, "a", encoding="utf-8") as handle:
            handle.write('ation_sent", "ids": [5]}\n')
        self.poll()
        self.assertEqual(self._types("client")[-1]["ids"], [5])
        path.write_text(json.dumps({"time": self.clock.now, "event": "client_start"}) + "\n", encoding="utf-8")
        self.poll()  # truncated by a client restart
        self.assertEqual(self._types("client")[-1]["event"], "client_start")


def _session(*records: dict) -> list[dict]:
    return [{"t": 100.0, "type": "session", "host": "127.0.0.1", "port": 45987},
            {"t": 100.1, "type": "connect", "transport": "rpc", "game": "ultra_moon",
             "title_id": "0x00040000001B5100"}, *records]


def _state(t: float, **changed) -> dict:
    return {"t": t, "type": "state", "changed": changed}


class TestAnalyzer(unittest.TestCase):
    def test_stuck_battle_probe_and_gate_audit(self) -> None:
        records = _session(
            {"t": 100.2, "type": "heartbeat", "state": {
                "transport": "rpc", "exact": True, "save_va": "0x33011418", "game": "ultra_moon",
                "battle_status": "0x00000000", "battle_sub": 0, "in_battle": False, "busy": None,
                "active": [], "zone": 12, "save_party_hp": [31], "save_crc": "0x1", "battle_ptrs": ["0x00000000"] * 6}},
            {"t": 101.0, "type": "client", "event": "session_start", "death_link": True},
            {"t": 101.5, "type": "client", "event": "gate", "allowed": False, "reason": "in battle"},
            {"t": 102.0, "type": "client", "event": "item_received", "index": 0, "name": "Potion"},
            {"t": 103.0, "type": "marker", "tag": "wild_battle", "state": {}},
            _state(104.0, save_party_hp=[20], save_crc="0x2"),
            _state(105.0, busy=True, active=["menu"], save_crc="0x3"),
            {"t": 105.5, "type": "client", "event": "item_written", "index": 0, "name": "Potion", "gate": "?"},
            {"t": 106.0, "type": "client", "event": "location_sent", "ids": [7, 8], "names": ["A", "B"]},
            {"t": 107.0, "type": "client", "event": "location_sent", "ids": [7], "names": ["A"]},
            {"t": 108.0, "type": "client", "event": "deathlink_sent", "cause": "battle"},
            {"t": 109.0, "type": "flags", "set": [FLAG, UNKNOWN_FLAG], "cleared": [], "bulk": False},
            {"t": 110.0, "type": "read_error", "field": "battle_probe", "error": "TransportError: boom"},
            {"t": 111.0, "type": "session_end", "reason": "user", "polls": 20, "disconnects": 0, "read_errors": 1},
        )
        result = an.analyze(records, W)
        health = {row["field"]: row["status"] for row in result.health}
        self.assertEqual(health["battle_status"], "FAIL")  # constant 0x00000000
        self.assertEqual([(m["tag"], m["result"]) for m in result.markers], [("wild_battle", "FAIL")])
        item = result.items[0]
        self.assertEqual((item["status"], item["wait"], item["held_by"]), ("UNSAFE WRITE", 3.5, ["in battle"]))
        self.assertEqual(result.checks[0]["location"], FLAG_NAME)
        self.assertEqual([u["flag"] for u in result.unknown_flags], [UNKNOWN_FLAG])
        kinds = {a["kind"] for a in result.anomalies}
        self.assertTrue({"duplicate_check", "deathlink_misfire", "read_failure", "unsafe_item_write",
                         "hp_drop"} <= kinds, kinds)

        markdown = an.render_markdown(result, "x.jsonl")
        for heading in ("## 1. Address health check", "## 2. Item gate audit", "## 3. Event flag & check diff",
                        "## 4. Anomalies & crashes", "## 5. Next-fix summary"):
            self.assertIn(heading, markdown)
        block = markdown.split("```json\n", 1)[1].split("```", 1)[0]
        fixes = json.loads(block)
        self.assertIn("battle_status", [s["field"] for s in fixes["suspect_offsets"]])
        self.assertEqual(fixes["unknown_flags"], [UNKNOWN_FLAG])

    def test_healthy_session_and_missed_deathlink(self) -> None:
        records = _session(
            {"t": 100.2, "type": "heartbeat", "state": {
                "transport": "rpc", "exact": True, "save_va": "0x33011418", "battle_status": "0x00000000",
                "in_battle": False, "busy": False, "active": [], "zone": 12, "save_party_hp": [31]}},
            {"t": 100.5, "type": "client", "event": "session_start", "death_link": True},
            {"t": 101.0, "type": "marker", "tag": "menu", "state": {}},
            _state(101.5, busy=True, active=["menu"]),
            {"t": 102.0, "type": "marker", "tag": "overworld", "state": {}},
            _state(102.5, busy=False, active=[], zone=13),
            {"t": 103.0, "type": "marker", "tag": "trainer_battle", "state": {}},
            _state(103.5, in_battle=True, battle_status="0x00040001", battle_hp=[5],
                   battle_ptrs=["0x30000800"] + ["0x00000000"] * 5),
            _state(104.0, battle_hp=[0]),
            _state(104.5, battle_hp=[0], save_crc="0x9"),
        )
        result = an.analyze(records, W)
        self.assertEqual([m["result"] for m in result.markers], ["PASS", "PASS", "PASS"])
        health = {row["field"]: row["status"] for row in result.health}
        self.assertEqual((health["battle_status"], health["battle_ptrs"], health["zone"]), ("OK", "OK", "OK"))
        self.assertEqual([a["kind"] for a in result.anomalies], ["deathlink_missed"])

    def test_gate_audit_covers_cutscenes(self) -> None:
        def item(t: float, event: str, index: int, **extra) -> dict:
            return {"t": t, "type": "client", "event": event, "index": index, "name": f"Item{index}", **extra}

        records = _session(
            {"t": 100.2, "type": "heartbeat", "state": {
                "transport": "rpc", "exact": True, "in_battle": False, "busy": False, "active": []}},
            {"t": 100.5, "type": "client", "event": "session_start", "death_link": False},
            # 0: calibration sees the cutscene, but the item is written anyway.
            _state(101.0, busy=True, active=["cutscene"]),
            item(101.2, "item_received", 0),
            item(101.5, "item_written", 0),
            # 1: held while the gate reports the cutscene, written back in the overworld.
            {"t": 102.0, "type": "client", "event": "gate", "allowed": False, "reason": "busy: cutscene"},
            item(102.1, "item_received", 1),
            _state(103.0, busy=False, active=[]),
            {"t": 103.1, "type": "marker", "tag": "overworld", "state": {}},
            {"t": 103.2, "type": "client", "event": "gate", "allowed": True, "reason": "overworld"},
            item(103.5, "item_written", 1),
            # 2: calibration lost, but the player marked the starter cutscene.
            _state(104.0, busy=None, active=[]),
            {"t": 104.1, "type": "marker", "tag": "starter_scene", "state": {}},
            item(104.2, "item_received", 2),
            item(104.5, "item_written", 2),
        )
        result = an.analyze(records, W)
        rows = {row["index"]: row for row in result.items}
        self.assertEqual((rows[0]["status"], rows[0]["unsafe_during"]), ("UNSAFE WRITE", ["cutscene (calibration)"]))
        self.assertEqual((rows[1]["status"], rows[1]["held_during"], rows[1]["unsafe_during"]),
                         ("WRITTEN", ["cutscene"], []))
        self.assertEqual((rows[2]["status"], rows[2]["unsafe_during"]),
                         ("UNSAFE WRITE", ["cutscene (marker 'starter_scene')"]))
        unsafe = [a["detail"] for a in result.anomalies if a["kind"] == "unsafe_item_write"]
        self.assertEqual(len(unsafe), 2)
        self.assertTrue(all("cutscene" in message for message in unsafe), unsafe)
        self.assertIn("cutscene 2", next(n for n in result.item_notes if n.startswith("Written during")))
        self.assertIn("cutscene 1", next(n for n in result.item_notes if n.startswith("Held safely")))
        self.assertIn("Unsafe during", an.render_markdown(result, "x.jsonl"))

    def test_torn_last_line_and_report_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "session_20250101_000000.jsonl"
            lines = [json.dumps(r) for r in _session()]
            log.write_text("\n".join(lines) + '\n{"t": 1, "ty', encoding="utf-8")
            report = an.analyze_file(log, world=W)
            self.assertEqual(report.name, "session_20250101_000000_report.md")
            text = report.read_text(encoding="utf-8")
        self.assertIn("1 unreadable line(s)", text)
        self.assertIn("never attached", text)


if __name__ == "__main__":
    unittest.main()
