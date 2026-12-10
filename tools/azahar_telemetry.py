#!/usr/bin/env python3
"""
Azahar gameplay telemetry collector for USUMAP.

Runs next to Azahar (and optionally the USUM Client), polls the game's
memory through the same transports and save/battle/state readers the client
uses, and writes a crash-safe newline-delimited JSON session log:

    logs/session_YYYYMMDD_HHMMSS.jsonl

When it exits (Ctrl+C, "q" + Enter, or the emulator staying gone for
--exit-after-disconnect seconds), tools/analyze_session.py turns the log into
logs/session_YYYYMMDD_HHMMSS_report.md.

While it runs, press Enter to stamp a "mark" bookmark, or type a tag
(wild_battle, trainer_battle, menu, dialogue, cutscene, transition,
starter_scene, overworld, or anything else) and press Enter to stamp a
labelled marker at the moment the game is in that state.

Record types (one JSON object per line, "t" = epoch seconds):
  session      collector settings, world path, tool version
  connect      transport attached (title id, game, revision, exact)
  connect_failed / disconnect   transport problems (logged once per streak)
  save         save buffer found / lost (VA)
  baseline     counts of set flags etc. right after a save is (re)found
  state        only the state fields that changed since the last poll
  heartbeat    the full state, every --heartbeat seconds
  flags / works / dex / stamps   event-flag, work, Pokedex and stamp diffs
  read_error   a probe read failed (field + error), once per streak
  calibration  field-state calibration (re)loaded from the client's store
  marker       a bookmark typed in the terminal
  client       an event tailed from the USUM Client's event log
  session_end  reason and poll statistics
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import queue
import struct
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _world import REPO_ROOT, World, load_world  # noqa: E402

TOOL_VERSION = 1
DEFAULT_LOG_DIR = REPO_ROOT / "logs"
SAVE_SPAN = 0x4600  # MyItem .. end of Misc7; one read per poll keeps the snapshot consistent
FULL_SCAN_INTERVAL = 300.0  # seconds between slow full linear-heap scans for the save
FIND_INTERVAL = 3.0  # seconds between hint/window searches while no save is loaded
BULK_DIFF = 64  # more changed flags than this in one poll = save loaded / reset
LINEAR_HEAP = (0x3000_0000, 0x3800_0000)
VOLATILE = {"save_stable_polls"}  # changes every poll; heartbeat only
GAME_BY_TITLE = {0x0004_0000_001B_5000: "ultra_sun", 0x0004_0000_001B_5100: "ultra_moon"}
GAME_BY_BYTE = {32: "ultra_sun", 33: "ultra_moon"}


def _hex(value: Optional[int], width: int = 8) -> Optional[str]:
    return None if value is None else f"0x{value:0{width}X}"


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


class JsonlWriter:
    """Appends one flushed JSON line per record so a crash never corrupts the log."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._file = open(path, "a", encoding="utf-8")
        self._lock = threading.Lock()
        self.count = 0

    def __call__(self, record: dict) -> None:
        line = json.dumps(record, default=str, separators=(",", ":"))
        with self._lock:
            if self._file.closed:
                return
            self._file.write(line + "\n")
            self._file.flush()
            self.count += 1

    def close(self) -> None:
        with self._lock:
            self._file.close()


# ---------------------------------------------------------------------------
# Client event tailing
# ---------------------------------------------------------------------------


class ClientEventTail:
    """
    Follows the USUM Client's event log (client_events.py). Survives the file
    not existing yet, being truncated (client restart) and half-written lines.
    The first read replays only the latest session_start/client_start (and
    anything newer than `since`), so a client started before the collector is
    still identified.
    """

    CONTEXT_EVENTS = ("client_start", "session_start", "attached")

    def __init__(self, path: Path, since: float) -> None:
        self.path = path
        self.since = since
        self.position = 0
        self.partial = ""
        self.first = True

    def poll(self) -> list[dict]:
        try:
            size = self.path.stat().st_size
        except OSError:
            return []
        if size < self.position:
            self.position, self.partial = 0, ""
        if size == self.position:
            return []
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as handle:
                handle.seek(self.position)
                chunk = handle.read()
                self.position = handle.tell()
        except OSError:
            return []
        text = self.partial + chunk
        lines = text.split("\n")
        self.partial = lines.pop()
        events = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and "event" in event:
                events.append(event)
        if self.first:
            self.first = False
            context = {}
            for event in events:
                if event.get("time", 0) < self.since and event["event"] in self.CONTEXT_EVENTS:
                    context[event["event"]] = event
            recent = [e for e in events if e.get("time", 0) >= self.since]
            for event in context.values():
                event["replayed"] = True
            events = sorted(context.values(), key=lambda e: e.get("time", 0)) + recent
        return events


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------


class _Frozen:
    """A MemoryTransport-like view of one buffer, so SaveMemory decodes a single consistent read."""

    name = "frozen"
    addresses_exact = True

    def __init__(self, base: int, data: bytes) -> None:
        self.base, self.data = base, data

    def read(self, address: int, length: int) -> bytes:
        start = address - self.base
        if start < 0 or start + length > len(self.data):
            raise IndexError(f"{address:#x}+{length:#x} outside the frozen save read")
        return self.data[start:start + length]

    def can_write(self, address: int, length: int = 1) -> bool:
        return False


class Collector:
    """
    One `poll()` = one sample. Everything slow or fallible is wrapped so a
    poll never raises: transport errors become disconnect records and the
    next poll reconnects.
    """

    def __init__(self, world: World, sink: Callable[[dict], None], *,
                 transport_factory: Callable[[], list], clock: Callable[[], float] = time.time,
                 heartbeat: float = 10.0, save_va: Optional[int] = None,
                 calibration_path: Optional[Path] = None, client_events: Optional[Path] = None,
                 echo: Callable[[str], None] = lambda message: None) -> None:
        self.w = world
        self.sink = sink
        self.transport_factory = transport_factory
        self.clock = clock
        self.heartbeat = heartbeat
        self.save_va_override = save_va
        self.calibration_path = calibration_path
        self.calibration_path_pinned = calibration_path is not None
        self.echo = echo
        self.started = clock()
        self.tail = ClientEventTail(client_events, self.started) if client_events else None
        self.markers: "queue.Queue[str]" = queue.Queue()
        self.stats = {"polls": 0, "connected_polls": 0, "disconnects": 0, "read_errors": 0}
        self.transport = None
        self.connected_once = False
        self.disconnected_since: Optional[float] = None
        self.failure_logged: Optional[str] = None
        self._reset_attachment()

    # -- helpers -----------------------------------------------------------

    def emit(self, kind: str, **fields: Any) -> None:
        self.sink({"t": round(self.clock(), 3), "type": kind, **fields})

    def _reset_attachment(self) -> None:
        self.save_va: Optional[int] = None
        self.last_save_va: Optional[int] = None
        self.last_full_scan = float("-inf")
        self.last_find = float("-inf")
        self.game: Optional[str] = None
        self.revision: Optional[str] = None
        self.revision_checked = False
        self.probes = None
        self.calibration = None
        self.calibration_key: Optional[str] = None
        self.calibration_mtime: Optional[float] = None
        self.prev_state: dict = {}
        self.last_heartbeat = float("-inf")
        self.prev_save: Optional[dict] = None
        self.prev_fingerprint: Optional[int] = None
        self.stable_polls = 0
        self.read_errors: set[str] = set()

    def mark(self, tag: str) -> None:
        self.markers.put(tag)

    @property
    def connected(self) -> bool:
        return self.transport is not None

    # -- connection --------------------------------------------------------

    def _connect(self) -> bool:
        mb = self.w.mb
        try:
            transports = self.transport_factory()
        except (mb.TransportError, OSError) as exc:
            message = str(exc)
            if message != self.failure_logged:
                self.failure_logged = message
                self.emit("connect_failed", error=message)
                self.echo(f"waiting for the emulator: {message}")
            return False
        self.failure_logged = None
        self.transport = transports[0]
        for extra in transports[1:]:
            try:
                extra.close()
            except Exception:
                pass
        title = getattr(self.transport, "title_id", None)
        self.game = GAME_BY_TITLE.get(title)
        self.connected_once = True
        self.disconnected_since = None
        self.emit("connect", transport=self.transport.name, exact=self.transport.addresses_exact,
                  title_id=_hex(title, 16), game=self.game,
                  rpc_version=getattr(self.transport, "version", None),
                  max_data=getattr(self.transport, "max_data", None))
        self.echo(f"connected via {self.transport.name}" + (f" ({self.game})" if self.game else ""))
        return True

    def _disconnect(self, error: str) -> None:
        if self.transport is not None:
            try:
                self.transport.close()
            except Exception:
                pass
        self.transport = None
        self.stats["disconnects"] += 1
        self.disconnected_since = self.clock()
        self.emit("disconnect", error=error)
        self.echo(f"disconnected: {error}")
        self._reset_attachment()

    def _read_error(self, field: str, exc: BaseException) -> None:
        self.stats["read_errors"] += 1
        if field not in self.read_errors:
            self.read_errors.add(field)
            self.emit("read_error", field=field, error=f"{type(exc).__name__}: {exc}")

    def _read_ok(self, field: str) -> None:
        if field in self.read_errors:
            self.read_errors.discard(field)
            self.emit("read_recovered", field=field)

    # -- save --------------------------------------------------------------

    def _find_save(self) -> Optional[int]:
        lm, mb = self.w.lm, self.w.mb
        if self.save_va is not None and lm.SaveMemory(self.transport, self.save_va).still_valid():
            return self.save_va
        now = self.clock()
        if self.save_va is None and now - self.last_find < FIND_INTERVAL:
            return None
        self.last_find = now
        full = self.save_va_override is None and now - self.last_full_scan >= FULL_SCAN_INTERVAL
        if full:
            self.last_full_scan = now
        found = lm.find_saves(self.transport, override=self.save_va_override, last=self.last_save_va,
                              full_scan=full)
        va = found[0] if len(found) == 1 else None
        if len(found) > 1:
            self.emit("save", found=None, candidates=[_hex(v) for v in found],
                      note="several save buffers match; pin one with --save-va")
        if va != self.save_va:
            if va is None:
                self.emit("save", found=None, lost=_hex(self.save_va))
                self.prev_save = None
            else:
                self.emit("save", found=_hex(va), full_scan=full)
                self.echo(f"save buffer at {va:#010x}")
                self.last_save_va = va
            self.save_va = va
        return va

    def _save_fields(self, va: int, state: dict) -> None:
        cl, lm, mb = self.w.cl, self.w.lm, self.w.mb
        try:
            raw = self.transport.read(va, SAVE_SPAN)
        except mb.TransportError as exc:
            self._read_error("save", exc)
            state["save_valid"] = False
            return
        self._read_ok("save")
        memory = lm.SaveMemory(_Frozen(va, raw), va)
        state["save_valid"] = memory.still_valid()
        if not state["save_valid"]:
            return
        game = GAME_BY_BYTE.get(raw[cl.MYSTATUS_OFFSET + cl.MYSTATUS_GAME])
        state["save_game"] = game
        if self.game is None and game is not None:
            self.game = game
        fingerprint = zlib.crc32(memory.fingerprint())
        self.stable_polls = self.stable_polls + 1 if fingerprint == self.prev_fingerprint else 0
        self.prev_fingerprint = fingerprint
        state["save_crc"] = _hex(fingerprint)
        state["save_stable_polls"] = self.stable_polls
        try:
            trainer = memory.trainer()
            state["trainer"] = f"{trainer.name} ({trainer.id32})"
            state["party_count"] = memory.party_count()
            state["save_party_hp"] = memory.party_hp()
            state["zone"], state["last_zone"] = memory.zone()
            state["money"] = memory.money()
        except Exception as exc:  # decoding garbage must not kill the poll
            self._read_error("save_decode", exc)
        snapshot = memory.snapshot()
        state["story_work"] = snapshot.work(self.w.catalog.STORY_WORK)
        self._save_diffs(snapshot)

    def _save_diffs(self, snapshot) -> None:
        cl = self.w.cl
        flags = snapshot.eventwork[cl.FLAG_BYTES_OFFSET:cl.FLAG_BYTES_OFFSET + (cl.FLAG_COUNT + 7) // 8]
        works = struct.unpack_from(f"<{cl.WORK_COUNT}H", snapshot.eventwork)
        caught = bytes(snapshot.zukan[cl.ZUKAN_CAUGHT_OFFSET:cl.ZUKAN_CAUGHT_OFFSET + cl.ZUKAN_CAUGHT_LENGTH])
        stamps = struct.unpack_from("<I", snapshot.misc, cl.MISC_STAMPS)[0]
        current = {"flags": flags, "works": works, "caught": caught, "stamps": stamps}
        previous, self.prev_save = self.prev_save, current
        if previous is None:
            self.emit("baseline", save_va=_hex(self.save_va),
                      flags_set=sum(bin(b).count("1") for b in flags),
                      works_nonzero=sum(1 for v in works if v),
                      caught=sum(bin(b).count("1") for b in caught),
                      story_work=works[self.w.catalog.STORY_WORK])
            return
        set_, cleared = _bit_diff(previous["flags"], flags)
        if set_ or cleared:
            self.emit("flags", set=set_, cleared=cleared, bulk=len(set_) + len(cleared) > BULK_DIFF)
        changed = [[i, a, b] for i, (a, b) in enumerate(zip(previous["works"], works)) if a != b]
        if changed:
            self.emit("works", changed=changed, bulk=len(changed) > BULK_DIFF)
        new_caught, lost_caught = _bit_diff(previous["caught"], caught)
        if new_caught or lost_caught:
            self.emit("dex", caught=[s + 1 for s in new_caught], uncaught=[s + 1 for s in lost_caught])
        if stamps != previous["stamps"]:
            gained, lost = _bit_diff(previous["stamps"].to_bytes(4, "little"), stamps.to_bytes(4, "little"))
            self.emit("stamps", set=[b - 4 for b in gained], cleared=[b - 4 for b in lost], raw=_hex(stamps))

    # -- runtime probes ------------------------------------------------------

    def _probe_fields(self, state: dict) -> None:
        gs, mb = self.w.gs, self.w.mb
        if not self.revision_checked and self.game is not None:
            self.revision_checked = True
            self.revision = gs.detect_revision(self.transport, self.game)
            self.probes = gs.probes_for(self.game, self.revision)
        probes = self.probes or gs.probes_for(self.game or "ultra_moon", self.revision)
        state["revision"] = self.revision
        state["probes_verified"] = bool(probes and probes.verified)
        if probes is None or not self.transport.addresses_exact:
            state["in_battle"] = None
            return
        try:
            status = self.transport.read_u32(probes.battle_status_va)
            sub = self.transport.read(probes.battle_status_va + probes.battle_substatus_offset, 1)[0]
            table = self.transport.read(probes.battle_party_table_va, 4 * gs.BATTLE_PARTY_SLOTS)
        except mb.TransportError as exc:
            self._read_error("battle_probe", exc)
            state["in_battle"] = None
            return
        self._read_ok("battle_probe")
        pointers = list(struct.unpack("<6I", table))
        state["battle_status"] = _hex(status)
        state["battle_sub"] = sub
        state["battle_ptrs"] = [_hex(p) for p in pointers]
        runtime = gs.read_runtime_state(self.transport, probes)
        state["in_battle"] = runtime.in_battle
        state["battle_hp"] = list(runtime.battle_party_hp) if runtime.battle_party_hp else None
        records = []
        span = max(probes.battle_hp_offsets) + 2
        for pointer in pointers:
            if pointer and LINEAR_HEAP[0] <= pointer < LINEAR_HEAP[1]:
                try:
                    records.append(self.transport.read(pointer, span).hex())
                except mb.TransportError:
                    records.append(None)
            else:
                records.append(None)
        state["battle_raw"] = records

    def _calibration_fields(self, state: dict) -> None:
        self._maybe_reload_calibration()
        if self.calibration is None or not self.calibration.probes:
            state["busy"] = None
            state["active"] = []
            return
        if not self.transport.addresses_exact:
            state["busy"] = None
            state["active"] = []
            return
        reading = self.calibration.classify(self.transport)
        state["busy"] = reading.busy
        state["active"] = list(reading.active)

    def _maybe_reload_calibration(self) -> None:
        sc, gs = self.w.sc, self.w.gs
        path = self.calibration_path or sc.default_store_path()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = None
        key = sc.store_key(gs.game_key(self.game), self.revision)
        if mtime == self.calibration_mtime and key == self.calibration_key:
            return
        self.calibration_mtime, self.calibration_key = mtime, key
        self.calibration = sc.CalibrationStore(path).load(key) if mtime is not None else None
        ready = bool(self.calibration and self.calibration.probes)
        self.emit("calibration", path=str(path), key=key, loaded=ready,
                  labels=sorted(self.calibration.probes) if ready else [],
                  probe_addresses={label: [_hex(p.address) for p in probes]
                                   for label, probes in self.calibration.probes.items()} if ready else {})

    # -- main step -----------------------------------------------------------

    def _client_events(self) -> None:
        if self.tail is None:
            return
        for event in self.tail.poll():
            event = dict(event)
            t = event.pop("time", None)
            if event.get("event") == "session_start" and event.get("calibration_store") \
                    and not self.calibration_path_pinned:
                self.calibration_path = Path(event["calibration_store"])
            self.sink({"t": t if t is not None else round(self.clock(), 3), "type": "client", **event})
            if event.get("event") not in ("gate",) and not event.get("replayed"):
                self.echo(f"client: {event.get('event')} "
                          + " ".join(f"{k}={v}" for k, v in event.items() if k != "event")[:160])

    def _drain_markers(self) -> None:
        while True:
            try:
                tag = self.markers.get_nowait()
            except queue.Empty:
                return
            self.emit("marker", tag=tag, state=dict(self.prev_state))
            self.echo(f"marker '{tag}'")

    def poll(self) -> None:
        mb = self.w.mb
        self.stats["polls"] += 1
        self._client_events()
        if self.transport is None and not self._connect():
            self._drain_markers()
            return
        self.stats["connected_polls"] += 1
        state: dict = {"transport": self.transport.name, "exact": self.transport.addresses_exact,
                       "title_id": _hex(getattr(self.transport, "title_id", None), 16)}
        try:
            with self.transport.session():
                # Liveness: probe reads below swallow errors, so a dead link must surface here.
                self.transport.read(mb.NEW_LINEAR_HEAP_VA, 4)
                va = self._find_save()
                state["save_va"] = _hex(va)
                if va is not None:
                    self._save_fields(va, state)
                state["game"] = self.game
                self._probe_fields(state)
                self._calibration_fields(state)
        except mb.TransportError as exc:
            self._disconnect(str(exc))
            self._drain_markers()
            return
        except Exception as exc:  # never crash the session over one bad poll
            self._read_error("poll", exc)
        self._record_state(state)
        self._drain_markers()

    def _record_state(self, state: dict) -> None:
        now = self.clock()
        changed = {k: v for k, v in state.items()
                   if k not in VOLATILE and self.prev_state.get(k, object()) != v}
        removed = [k for k in self.prev_state if k not in state and k not in VOLATILE]
        if changed or removed:
            record: dict = {"changed": changed}
            if removed:
                record["removed"] = removed
            self.emit("state", **record)
            if "in_battle" in changed and self.prev_state:
                self.echo(f"in_battle -> {changed['in_battle']}")
        if now - self.last_heartbeat >= self.heartbeat:
            self.last_heartbeat = now
            self.emit("heartbeat", state=state)
        self.prev_state = state

    def close(self, reason: str) -> None:
        if self.tail is not None:
            self._client_events()
        self._drain_markers()
        if self.transport is not None:
            try:
                self.transport.close()
            except Exception:
                pass
            self.transport = None
        self.emit("session_end", reason=reason, **self.stats)


def _bit_diff(old: bytes, new: bytes) -> tuple[list[int], list[int]]:
    set_, cleared = [], []
    for index, (a, b) in enumerate(zip(old, new)):
        if a == b:
            continue
        for bit in range(8):
            mask = 1 << bit
            if b & mask and not a & mask:
                set_.append(index * 8 + bit)
            elif a & mask and not b & mask:
                cleared.append(index * 8 + bit)
    return set_, cleared


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _stdin_markers(collector: Collector, stop: threading.Event) -> None:
    for line in _lines(sys.stdin):
        tag = line.strip().lower().replace(" ", "_")
        if tag in ("q", "quit", "exit"):
            stop.set()
            return
        collector.mark(tag or "mark")


def _lines(stream) -> Iterator[str]:
    try:
        for line in stream:
            yield line
    except (OSError, ValueError):
        return


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record USUM gameplay telemetry from Azahar for analysis.")
    parser.add_argument("--host", default="127.0.0.1", help="Azahar RPC server host")
    parser.add_argument("--port", type=int, default=45987, help="Azahar RPC server port")
    parser.add_argument("--transport", choices=("rpc", "auto", "process", "gdb"), default="rpc",
                        help="memory transport (same meaning as the client's --transport)")
    parser.add_argument("--process", default="azahar.exe", help="emulator executable (process/auto)")
    parser.add_argument("--gdb-host", default=None, help="3DS IP for the Rosalina GDB stub (gdb)")
    parser.add_argument("--gdb-port", type=int, default=4000)
    parser.add_argument("--interval", type=float, default=0.5, help="seconds between polls (default 0.5)")
    parser.add_argument("--heartbeat", type=float, default=10.0, help="seconds between full-state records")
    parser.add_argument("--log-dir", default=str(DEFAULT_LOG_DIR), help="where session logs are written")
    parser.add_argument("--client-events", default="auto",
                        help="USUM Client event log to merge: auto, none, or a path")
    parser.add_argument("--calibration", default=None, help="state calibration store (default: the client's)")
    parser.add_argument("--save-va", type=lambda v: int(v, 16), default=None, help="pin the save buffer VA (hex)")
    parser.add_argument("--world", default=None, help="USUM world folder (default: ApWorld Files Unzipped)")
    parser.add_argument("--exit-after-disconnect", type=float, default=120.0,
                        help="stop after the emulator has been gone this many seconds (0 = never)")
    parser.add_argument("--no-analyze", action="store_true", help="do not write the report on exit")
    parser.add_argument("--no-stdin", action="store_true", help="do not read bookmarks from the terminal")
    parser.add_argument("--quiet", action="store_true", help="only print the log/report paths")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    world = load_world(args.world)
    log_path = Path(args.log_dir) / f"session_{_dt.datetime.now():%Y%m%d_%H%M%S}.jsonl"
    writer = JsonlWriter(log_path)
    echo = (lambda message: None) if args.quiet else (lambda message: print(f"[telemetry] {message}", flush=True))
    if args.client_events == "none":
        events_path = None
    elif args.client_events == "auto":
        events_path = world.ce.default_path()
    else:
        events_path = Path(args.client_events)

    def factory() -> list:
        return world.lm.open_transports(args.transport, (args.host, args.port), (args.gdb_host, args.gdb_port),
                                        args.process)

    collector = Collector(world, writer, transport_factory=factory, heartbeat=args.heartbeat,
                          save_va=args.save_va, calibration_path=Path(args.calibration) if args.calibration else None,
                          client_events=events_path, echo=echo)
    collector.emit("session", tool_version=TOOL_VERSION, world=world.path, host=args.host, port=args.port,
                   transport_mode=args.transport, interval=args.interval, heartbeat=args.heartbeat,
                   client_events=str(events_path) if events_path else None, save_va_override=_hex(args.save_va),
                   python=sys.version.split()[0])
    print(f"[telemetry] logging to {log_path}", flush=True)
    if not args.quiet:
        print("[telemetry] Enter = bookmark; type a tag (wild_battle, menu, cutscene, overworld, ...) + Enter; "
              "q + Enter or Ctrl+C = stop", flush=True)
    stop = threading.Event()
    if not args.no_stdin and sys.stdin is not None and sys.stdin.isatty():
        threading.Thread(target=_stdin_markers, args=(collector, stop), daemon=True).start()
    reason = "user"
    try:
        while not stop.is_set():
            started = time.monotonic()
            collector.poll()
            if (args.exit_after_disconnect > 0 and collector.connected_once and collector.disconnected_since
                    and time.time() - collector.disconnected_since >= args.exit_after_disconnect):
                reason = "emulator gone"
                break
            stop.wait(max(0.0, args.interval - (time.monotonic() - started)))
    except KeyboardInterrupt:
        reason = "interrupted"
    finally:
        collector.close(reason)
        writer.close()
    print(f"[telemetry] session closed ({reason}): {writer.count} records in {log_path}", flush=True)
    if not args.no_analyze:
        import analyze_session

        report = analyze_session.analyze_file(log_path, world=world)
        print(f"[telemetry] report: {report}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
