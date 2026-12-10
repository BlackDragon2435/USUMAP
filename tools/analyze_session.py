#!/usr/bin/env python3
"""
Turns a tools/azahar_telemetry.py session log (.jsonl) into a Markdown report:

  1. Address health check   - probes stuck at 0x00/0xFF, garbage values,
                              probes that did not react inside labelled markers
  2. Item gate audit        - every received item, how long it was held (and
                              by which state), and whether it was written
                              during a battle, menu, dialogue, cutscene or
                              map transition (from the probes, calibration,
                              or your labelled markers)
  3. Event flag & check diff - flipped flags/works/dex/stamps mapped to
                              location names, plus unknown flags to map
  4. Anomalies & crashes    - RPC timeouts, read failures, duplicate sends,
                              unexpected HP drops, DeathLink misfires
  5. Next-fix summary       - a JSON block of suspect offsets/recommendations

Usage:
    python tools/analyze_session.py [logs/session_....jsonl] [--out report.md]
Without a path the newest logs/session_*.jsonl is analysed.
"""

from __future__ import annotations

import argparse
import bisect
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _world import REPO_ROOT  # noqa: E402

MARKER_WINDOW = 30.0  # seconds a marker's expectation may take to show up (or until the next marker)
DEATH_WINDOW = 10.0
LINEAR_HEAP = (0x3000_0000, 0x3800_0000)
MAX_ZONE = 0x7FF  # USUM has ~1,100 zones; far larger means the read is wrong
MAX_HP = 999
BATTLE_TAGS = {"wild_battle", "trainer_battle", "totem_battle", "sos_battle", "battle", "double_battle"}
BUSY_TAGS = {"menu": "menu", "dialogue": "dialogue", "cutscene": "cutscene", "transition": "transition",
             "starter_scene": "cutscene", "map_transition": "transition"}
LIST_LIMIT = 60


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_records(path: Path) -> tuple[list[dict], int]:
    """Records sorted by time (stable); also the number of unparseable lines (e.g. a torn last line)."""
    records, bad = [], 0
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                bad += 1
                continue
            if isinstance(record, dict) and "type" in record:
                records.append(record)
            else:
                bad += 1
    ordered = sorted(enumerate(records), key=lambda pair: (pair[1].get("t") or 0, pair[0]))
    return [record for _, record in ordered], bad


@dataclass
class LocationMaps:
    flags: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    works: dict[int, list[tuple[int, str]]] = field(default_factory=lambda: defaultdict(list))
    dex: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    stamps: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    names: dict[int, str] = field(default_factory=dict)
    available: bool = False


def location_maps(world: Any) -> LocationMaps:
    maps = LocationMaps()
    if world is None:
        return maps
    catalog = world.catalog
    for location_id, name in catalog.LOCATION_ID_TO_NAME.items():
        maps.names[location_id] = name
        try:
            trigger = catalog.location_trigger(location_id)
        except Exception:
            continue
        if not trigger:
            continue
        kind = trigger[0]
        if kind == "flag":
            maps.flags[trigger[1]].append(name)
        elif kind == "const":
            maps.works[trigger[1]].append((trigger[2], name))
        elif kind == "dex":
            maps.dex[trigger[1]].append(name)
        elif kind == "stamp":
            maps.stamps[trigger[1]].append(name)
    maps.available = True
    return maps


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------


class Timeline:
    """Full collector state after every state/heartbeat/disconnect record."""

    def __init__(self, records: list[dict]) -> None:
        self.times: list[float] = []
        self.states: list[dict] = []
        state: dict = {}
        for record in records:
            kind = record["type"]
            if kind == "state":
                state = {**state, **record.get("changed", {})}
                for key in record.get("removed", ()):
                    state.pop(key, None)
            elif kind == "heartbeat":
                state = dict(record.get("state", {}))
            elif kind == "disconnect":
                state = {}
            else:
                continue
            self.times.append(record["t"])
            self.states.append(state)

    def at(self, t: float) -> dict:
        index = bisect.bisect_right(self.times, t) - 1
        return self.states[index] if index >= 0 else {}

    def window(self, start: float, end: float) -> list[dict]:
        first = bisect.bisect_right(self.times, start) - 1
        last = bisect.bisect_right(self.times, end)
        return self.states[max(first, 0):last]

    def live(self) -> list[dict]:
        return [s for s in self.states if s]


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


@dataclass
class Analysis:
    meta: dict = field(default_factory=dict)
    health: list[dict] = field(default_factory=list)
    markers: list[dict] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)
    item_notes: list[str] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    unknown_flags: list[dict] = field(default_factory=list)
    other_diffs: list[str] = field(default_factory=list)
    unsent: list[str] = field(default_factory=list)
    anomalies: list[dict] = field(default_factory=list)
    fixes: dict = field(default_factory=dict)


def _int(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value), 0)
    except ValueError:
        return None


def _fmt_time(t: Optional[float], start: float) -> str:
    return "-" if t is None else f"+{t - start:.1f}s"


def _probe_addresses(world: Any, game: Optional[str], revision: Optional[str]) -> dict[str, str]:
    out = {"zone": "save+0x1000 (Situation7.M)", "last_zone": "save+0x1074 (Situation7.LastZoneID)",
           "save_party_hp": "save+0x1600 party stats (+0xF0)", "save_va": "linear heap scan"}
    if world is None:
        return out
    probes = world.gs.probes_for(game or "ultra_moon", revision)
    if probes is not None:
        out["battle_status"] = f"0x{probes.battle_status_va:08X} (u32, expect 0x{probes.battle_status_value:X})"
        out["battle_sub"] = (f"0x{probes.battle_status_va + probes.battle_substatus_offset:08X} "
                             f"(u8, expect {probes.battle_substatus_value})")
        out["battle_ptrs"] = f"0x{probes.battle_party_table_va:08X} (6 x u32)"
        out["battle_hp"] = f"*battle_ptrs + {', '.join(hex(o) for o in probes.battle_hp_offsets)}"
        out["in_battle"] = out["battle_status"]
    return out


def analyze(records: list[dict], world: Any = None, bad_lines: int = 0) -> Analysis:
    result = Analysis()
    timeline = Timeline(records)
    maps = location_maps(world)
    by_type: dict[str, list[dict]] = defaultdict(list)
    client: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        by_type[record["type"]].append(record)
        if record["type"] == "client":
            client[record.get("event", "?")].append(record)
    start = records[0]["t"] if records else 0.0
    end = records[-1]["t"] if records else 0.0
    live = timeline.live()
    last = live[-1] if live else {}
    session = (by_type.get("session") or [{}])[0]
    connects = by_type.get("connect", [])
    calibrations = by_type.get("calibration", [])
    death_link_on = any(e.get("death_link") for e in client.get("session_start", ()))
    game = last.get("game") or next((c.get("game") for c in connects if c.get("game")), None)
    revision = last.get("revision")
    addresses = _probe_addresses(world, game, revision)
    result.meta = {
        "start": start, "duration": end - start, "records": len(records), "bad_lines": bad_lines,
        "title_id": last.get("title_id") or next((c.get("title_id") for c in connects), None),
        "game": game, "revision": revision, "transport": last.get("transport"),
        "exact": last.get("exact"), "probes_verified": last.get("probes_verified"),
        "save_va": last.get("save_va"), "client_events": bool(client),
        "end": (by_type.get("session_end") or [{}])[-1], "host": session.get("host"), "port": session.get("port"),
        "markers": len(by_type.get("marker", [])), "location_maps": maps.available,
        "calibration": (calibrations[-1] if calibrations else None),
    }
    _health(result, timeline, live, by_type, addresses)
    _markers(result, timeline, by_type.get("marker", []))
    _items(result, timeline, client, start, by_type.get("marker", []))
    _checks(result, by_type, client, maps, timeline, start)
    _anomalies(result, timeline, by_type, client, death_link_on, start)
    _fixes(result, addresses)
    return result


def _field_values(live: list[dict], key: str) -> list[Any]:
    return [s[key] for s in live if key in s]


def _health(result: Analysis, timeline: Timeline, live: list[dict], by_type: dict, addresses: dict) -> None:
    def add(name: str, status: str, detail: str, fix: Optional[str] = None) -> None:
        result.health.append({"field": name, "address": addresses.get(name, ""), "status": status,
                              "detail": detail, "fix": fix})

    if not live:
        add("transport", "FAIL", "never attached to the game - nothing to check",
            "Enable Azahar's RPC server (Emulation > Configure > Debug) and start the game.")
        return
    saves = [s for s in live if s.get("save_va")]
    if not saves:
        add("save_va", "FAIL", "the save buffer was never found",
            "Load your save past the title screen; if it still fails, pin it with --save-va.")
    else:
        vas = Counter(s["save_va"] for s in saves)
        lost = sum(1 for r in by_type.get("save", ()) if r.get("lost"))
        add("save_va", "OK" if len(vas) == 1 and not lost else "WARN",
            f"{', '.join(vas)}; lost {lost} time(s)",
            None if len(vas) == 1 and not lost else "Save buffer moved/was lost - check soft resets in the log.")
        stable = _field_values(live, "save_stable_polls")
        crcs = set(_field_values(live, "save_crc"))
        add("save_crc", "OK" if len(crcs) > 1 else "INFO",
            f"{len(crcs)} distinct fingerprints; longest stable run {max(stable, default=0)} polls (heartbeats)",
            None)

    statuses = _field_values(live, "battle_status")
    if statuses:
        distinct = Counter(statuses)
        values = [_int(v) for v in distinct]
        battle_marked = any(m.get("tag") in BATTLE_TAGS for m in by_type.get("marker", ()))
        constant = values[0] if len(distinct) == 1 else None
        stuck = constant == 0xFFFFFFFF or (constant == 0 and battle_marked)
        battles = sum(1 for v in _field_values(live, "in_battle") if v)
        status = "FAIL" if stuck else ("OK" if battles else "WARN")
        add("battle_status", status,
            "values " + ", ".join(f"{v} x{n}" for v, n in distinct.most_common(5))
            + f"; in_battle true in {battles} sample(s)",
            "Probe never moved, even during a labelled battle; re-find the battle flag for this revision."
            if stuck else (None if battles else
                           "Never read as 'in battle' - fight a wild battle and type wild_battle to verify."))
    elif any(s.get("in_battle") is None for s in live):
        add("battle_status", "WARN", "battle probe unavailable (no probes or uncalibrated process transport)",
            "Use --transport rpc (exact addresses).")

    pointers = [p for s in live for p in (s.get("battle_ptrs") or ())]
    if pointers:
        values = [_int(p) or 0 for p in pointers]
        garbage = sorted({f"0x{v:08X}" for v in values if v and not (LINEAR_HEAP[0] <= v < LINEAR_HEAP[1])})
        nonzero = sum(1 for v in values if v)
        add("battle_ptrs", "FAIL" if garbage else ("OK" if nonzero else "WARN"),
            f"{nonzero} non-null pointer reads" + (f"; outside the linear heap: {', '.join(garbage[:8])}"
                                                   if garbage else ""),
            "Battle party table offset is wrong." if garbage else
            (None if nonzero else "Pointers were always 0; check them during a battle."))

    hp_reads = [hp for hp in _field_values(live, "battle_hp") if hp]
    bad_hp = sorted({v for hp in hp_reads for v in hp if v > MAX_HP})
    if hp_reads or bad_hp:
        add("battle_hp", "FAIL" if bad_hp else "OK",
            f"{len(hp_reads)} decoded reads" + (f"; impossible HP {bad_hp[:6]}" if bad_hp else ""),
            "HP offsets inside the battle record are wrong." if bad_hp else None)

    party = [hp for hp in _field_values(live, "save_party_hp") if hp is not None]
    bad_party = sorted({v for hp in party for v in hp if v > MAX_HP})
    if party:
        add("save_party_hp", "FAIL" if bad_party else "OK",
            f"{len(set(map(tuple, party)))} distinct party HP readings"
            + (f"; impossible HP {bad_party[:6]}" if bad_party else ""),
            "Party stats decryption/offset is wrong." if bad_party else None)

    zones = _field_values(live, "zone")
    if zones:
        distinct = set(zones)
        garbage = sorted(z for z in distinct if z is not None and z > MAX_ZONE)
        crc_changes = len(set(_field_values(live, "save_crc")))
        markers = len(by_type.get("marker", ()))
        if garbage:
            add("zone", "FAIL", f"implausible zone ids {garbage[:6]}", "Situation offset is wrong.")
        elif len(distinct) == 1 and (crc_changes > 2 or markers > 1):
            add("zone", "WARN", f"stayed {next(iter(distinct))} the whole session while the save changed",
                "Situation7.M may only be written when saving, not live; confirm by walking between maps.")
        else:
            add("zone", "OK" if len(distinct) > 1 else "INFO", f"{len(distinct)} distinct zone id(s)", None)

    busy = _field_values(live, "busy")
    if busy and all(b is None for b in busy):
        add("busy", "WARN", "field-state calibration not loaded - menus/dialogue/cutscenes are not detected",
            "Run /calibrate in the USUM Client (see the setup guide); the collector reloads it automatically.")
    elif busy:
        add("busy", "OK" if any(busy) else "WARN",
            f"busy in {sum(1 for b in busy if b)} of {len(busy)} samples",
            None if any(busy) else "Calibration never fired - re-run /calibrate for the busy labels.")


def _expectation(tag: str) -> Optional[tuple[str, Any]]:
    if tag in BATTLE_TAGS:
        return "in_battle", True
    if tag in BUSY_TAGS:
        return "active", BUSY_TAGS[tag]
    if tag == "overworld":
        return "overworld", True
    return None


def _markers(result: Analysis, timeline: Timeline, markers: list[dict]) -> None:
    for index, marker in enumerate(markers):
        tag = marker.get("tag", "mark")
        t = marker["t"]
        nxt = markers[index + 1]["t"] if index + 1 < len(markers) else float("inf")
        states = [s for s in timeline.window(t - 1.0, min(t + MARKER_WINDOW, nxt)) if s]
        expectation = _expectation(tag)
        row = {"tag": tag, "t": t, "expect": None, "result": "INFO", "detail": ""}
        if expectation is None:
            row["detail"] = "no expectation for this tag (bookmark only)"
            result.markers.append(row)
            continue
        key, wanted = expectation
        if not states:
            row.update(expect=key, result="UNKNOWN", detail="not attached at the time")
        elif key == "in_battle":
            values = [s.get("in_battle") for s in states]
            row["expect"] = "in_battle = true"
            if any(v is True for v in values):
                row.update(result="PASS", detail="battle probe fired")
            elif all(v is None for v in values):
                row.update(result="UNKNOWN", detail="battle probe unavailable")
            else:
                row.update(result="FAIL", detail="battle probe stayed false; statuses "
                           + ", ".join(sorted({str(s.get('battle_status')) for s in states}))[:120])
        elif key == "active":
            row["expect"] = f"calibration label '{wanted}' active"
            if all(s.get("busy") is None for s in states):
                row.update(result="UNKNOWN", detail="calibration not loaded")
            elif any(wanted in (s.get("active") or ()) for s in states):
                row.update(result="PASS", detail="detected")
            elif any(s.get("busy") for s in states):
                row.update(result="PARTIAL", detail="busy, but as "
                           + ", ".join(sorted({a for s in states for a in (s.get("active") or ())})))
            else:
                row.update(result="FAIL", detail="never detected as busy")
        else:
            row["expect"] = "not in battle and not busy"
            calm = [s for s in states if s.get("in_battle") is False and s.get("busy") is False]
            if calm:
                row.update(result="PASS", detail="overworld confirmed")
            elif all(s.get("busy") is None for s in states):
                row.update(result="UNKNOWN" if not any(s.get("in_battle") for s in states) else "FAIL",
                           detail="calibration not loaded" + ("; but in_battle was true"
                                                              if any(s.get("in_battle") for s in states) else ""))
            else:
                row.update(result="FAIL", detail="in battle or busy the whole time; active "
                           + ", ".join(sorted({a for s in states for a in (s.get("active") or ())})))
        result.markers.append(row)


UNSAFE_STATES = ("battle", "menu", "dialogue", "cutscene", "transition")


def _marker_state(tag: str) -> Optional[str]:
    """The unsafe state a marker tag stands for (None for overworld/bookmarks)."""
    if tag in BATTLE_TAGS:
        return "battle"
    return BUSY_TAGS.get(tag)


def _marker_at(markers: list[dict], t: float) -> Optional[dict]:
    """The latest marker at or before t, if it is recent enough to still describe the screen."""
    latest = None
    for marker in markers:
        if marker["t"] > t:
            break
        latest = marker
    if latest is None or t - latest["t"] > MARKER_WINDOW:
        return None
    return latest


def _unsafe_states(state: dict, marker: Optional[dict]) -> list[str]:
    """Every unsafe state in effect at a write, with where the evidence came from."""
    found: list[str] = []
    if state.get("in_battle") is True:
        found.append("battle (probe)")
    if state.get("busy") is True:
        labels = [a for a in (state.get("active") or ()) if a in UNSAFE_STATES] or ["busy"]
        found += [f"{label} (calibration)" for label in labels]
    if marker is not None:
        kind = _marker_state(marker.get("tag", ""))
        if kind is not None and not any(entry.startswith(kind) for entry in found):
            found.append(f"{kind} (marker '{marker['tag']}')")
    return found


def _held_states(reasons: list[str]) -> list[str]:
    """Which unsafe states the gate reported while holding an item."""
    states: list[str] = []
    for reason in reasons:
        text = reason.lower()
        if "battle" in text:
            states.append("battle")
        states += [label for label in UNSAFE_STATES[1:] if label in text]
    return list(dict.fromkeys(states))


def _items(result: Analysis, timeline: Timeline, client: dict, start: float,
           markers: Optional[list[dict]] = None) -> None:
    markers = sorted(markers or (), key=lambda m: m["t"])
    if not client:
        result.item_notes.append("No USUM Client events were captured (client not running, or started with "
                                 "--event-log none / a different path).")
        return
    gates = sorted(client.get("gate", ()), key=lambda e: e["t"])
    written: dict[int, dict] = {}
    for event in client.get("item_written", ()):
        written.setdefault(event.get("index"), event)
    commits = sorted(client.get("item_committed", ()), key=lambda e: e["t"])
    failed = {e.get("index"): e for e in client.get("item_failed", ())}
    seen: set[int] = set()
    for event in sorted(client.get("item_received", ()), key=lambda e: e["t"]):
        index = event.get("index")
        if index in seen or event.get("already_written"):
            continue
        seen.add(index)
        received = event["t"]
        write = written.get(index)
        row: dict = {"index": index, "name": event.get("name"), "received": received,
                     "written": write["t"] if write else None, "wait": None, "held_by": [],
                     "status": "QUEUED", "state_at_write": None, "held_during": [], "unsafe_during": []}
        held = [g.get("reason") for g in gates
                if g.get("allowed") is False and received <= g["t"] <= (write["t"] if write else float("inf"))]
        before = [g for g in gates if g["t"] <= received]
        if before and before[-1].get("allowed") is False:
            held.insert(0, before[-1].get("reason"))
        row["held_by"] = list(dict.fromkeys(r for r in held if r))
        row["held_during"] = _held_states(row["held_by"])
        if write:
            row["wait"] = max(0.0, write["t"] - received)
            state = timeline.at(write["t"])
            marker = _marker_at(markers, write["t"])
            row["state_at_write"] = {k: state.get(k) for k in ("in_battle", "busy", "active")}
            if marker is not None:
                row["state_at_write"]["marker"] = marker.get("tag")
            row["unsafe_during"] = _unsafe_states(state, marker)
            committed = any(c.get("received", 0) > index and c["t"] >= write["t"] for c in commits)
            row["status"] = ("UNSAFE WRITE" if row["unsafe_during"]
                             else ("COMMITTED" if committed else "WRITTEN"))
        if index in failed:
            row["status"] = "FAILED (undone by the game)"
        result.items.append(row)
    if not result.items:
        result.item_notes.append("No new items were received during this session.")
        return
    held = Counter(s for row in result.items if row["status"] != "UNSAFE WRITE" for s in row["held_during"])
    unsafe = Counter(entry.split(" ", 1)[0] for row in result.items for entry in row["unsafe_during"])
    result.item_notes.append("Held safely during: " + ", ".join(f"{s} {held[s]}" for s in UNSAFE_STATES)
                             + " item(s).")
    result.item_notes.append("Written during an unsafe state: "
                             + ", ".join(f"{s} {unsafe[s]}" for s in UNSAFE_STATES) + " item(s)"
                             + (" - see UNSAFE WRITE rows." if sum(unsafe.values()) else "."))
    if any(row["written"] is not None for row in result.items) and all(
            row["state_at_write"] and row["state_at_write"].get("busy") is None for row in result.items
            if row["written"] is not None) and not markers:
        result.item_notes.append("Menus/dialogue/cutscenes/transitions could not be audited: calibration was "
                                 "not loaded and no markers were typed. Run /calibrate, or type `cutscene`, "
                                 "`menu`, ... in the collector while those screens are up.")


def _checks(result: Analysis, by_type: dict, client: dict, maps: LocationMaps, timeline: Timeline,
            start: float) -> None:
    observed: dict[str, float] = {}
    for record in by_type.get("flags", ()):
        if record.get("bulk"):
            result.other_diffs.append(f"{_fmt_time(record['t'], start)}: {len(record.get('set', ()))} flags set / "
                                      f"{len(record.get('cleared', ()))} cleared at once (save loaded or reset)")
            continue
        for flag in record.get("set", ()):
            names = maps.flags.get(flag, [])
            for name in names:
                observed.setdefault(name, record["t"])
                result.checks.append({"t": record["t"], "source": f"flag {flag}", "location": name})
            if not names:
                state = timeline.at(record["t"])
                result.unknown_flags.append({"flag": flag, "t": record["t"], "zone": state.get("zone"),
                                             "story_work": state.get("story_work")})
        for flag in record.get("cleared", ()):
            result.other_diffs.append(f"{_fmt_time(record['t'], start)}: flag {flag} cleared"
                                      + (f" ({', '.join(maps.flags[flag])})" if flag in maps.flags else ""))
    for record in by_type.get("works", ()):
        if record.get("bulk"):
            continue
        for index, old, new in record.get("changed", ()):
            hits = [name for threshold, name in maps.works.get(index, ()) if old < threshold <= new]
            for name in hits:
                observed.setdefault(name, record["t"])
                result.checks.append({"t": record["t"], "source": f"work {index} {old}->{new}", "location": name})
            if not hits:
                result.other_diffs.append(f"{_fmt_time(record['t'], start)}: work {index} {old} -> {new}")
    for record in by_type.get("dex", ()):
        for species in record.get("caught", ()):
            for name in maps.dex.get(species, ()):
                observed.setdefault(name, record["t"])
                result.checks.append({"t": record["t"], "source": f"caught #{species}", "location": name})
    for record in by_type.get("stamps", ()):
        for stamp in record.get("set", ()):
            for name in maps.stamps.get(stamp, ()):
                observed.setdefault(name, record["t"])
                result.checks.append({"t": record["t"], "source": f"stamp {stamp}", "location": name})
    if client:
        sent = {name for e in client.get("location_sent", ()) for name in (e.get("names") or ())}
        for name, t in observed.items():
            if name not in sent:
                result.unsent.append(f"{name} (seen {_fmt_time(t, start)}) - no location_sent; already checked, "
                                     "not in this slot's pool, or the client missed it")


def _anomalies(result: Analysis, timeline: Timeline, by_type: dict, client: dict, death_link_on: bool,
               start: float) -> None:
    def add(kind: str, t: Optional[float], detail: str, severity: str = "WARN") -> None:
        result.anomalies.append({"kind": kind, "t": t, "detail": detail, "severity": severity})

    timeouts = [r for r in by_type.get("disconnect", ()) if "RPC" in str(r.get("error"))]
    for record in by_type.get("disconnect", ()):
        add("disconnect", record["t"], str(record.get("error")),
            "WARN" if record in timeouts else "ERROR")
    failed = by_type.get("connect_failed", ())
    if failed and not by_type.get("connect"):
        add("never_connected", failed[0]["t"], str(failed[-1].get("error")), "ERROR")
    for record in by_type.get("read_error", ()):
        add("read_failure", record["t"], f"{record.get('field')}: {record.get('error')}", "ERROR")
    for record in by_type.get("save", ()):
        if record.get("lost"):
            add("save_lost", record["t"], f"save buffer at {record['lost']} stopped validating")
        if record.get("candidates"):
            add("save_ambiguous", record["t"], "several save buffers: " + ", ".join(record["candidates"]))
    # Duplicate check sends.
    counts: Counter = Counter()
    for event in client.get("location_sent", ()):
        counts.update(event.get("ids") or ())
    for location, n in counts.items():
        if n > 1:
            add("duplicate_check", None, f"location {location} sent {n} times", "ERROR")
    # Unexpected HP drops outside battle.
    applied = [e["t"] for e in client.get("deathlink_applied", ())]
    previous: Optional[list] = None
    for t, state in zip(timeline.times, timeline.states):
        hp = state.get("save_party_hp")
        if hp is None:
            continue
        if previous is not None and len(previous) == len(hp) and state.get("in_battle") is False:
            drops = [(i, a, b) for i, (a, b) in enumerate(zip(previous, hp)) if b < a]
            recent_battle = any(s.get("in_battle") for s in timeline.window(t - 5.0, t))
            near_death = any(abs(t - a) < 3.0 for a in applied)
            if drops and not recent_battle and not near_death:
                add("hp_drop", t, "party HP fell outside battle: "
                    + ", ".join(f"slot {i}: {a}->{b}" for i, a, b in drops)
                    + " (poison, a trap item, or a bad read)", "INFO")
        previous = hp
    # DeathLink.
    wipes = []
    run = 0
    for t, state in zip(timeline.times, timeline.states):
        hp = state.get("battle_hp")
        wiped = bool(state.get("in_battle") and hp and all(v == 0 for v in hp))
        run = run + 1 if wiped else 0
        if run == 2:
            wipes.append(t)
    sent = [e["t"] for e in client.get("deathlink_sent", ())]
    for t in sent:
        if not any(t - DEATH_WINDOW <= w <= t + 1.0 for w in wipes):
            state_hp = [s.get("save_party_hp") for s in timeline.window(t - DEATH_WINDOW, t + 1.0)]
            if not any(hp and all(v == 0 for v in hp) for hp in state_hp):
                add("deathlink_misfire", t, "DeathLink sent but the collector saw no wipe", "ERROR")
    if death_link_on:
        for w in wipes:
            if not any(w - 1.0 <= t <= w + DEATH_WINDOW for t in sent):
                add("deathlink_missed", w, "party wiped in battle but no DeathLink was sent", "ERROR")
    for event in client.get("deathlink_applied", ()):
        state = timeline.at(event["t"])
        if state.get("in_battle") or state.get("busy") or event.get("in_battle") or event.get("busy"):
            add("deathlink_unsafe", event["t"], "incoming DeathLink applied while in battle/busy", "ERROR")
    # Client warnings/errors, grouped.
    grouped: Counter = Counter()
    first: dict[tuple, float] = {}
    for event in client.get("log", ()):
        key = (event.get("level", "warning"), str(event.get("message"))[:200])
        grouped[key] += 1
        first.setdefault(key, event["t"])
    for (level, message), n in grouped.most_common():
        add(f"client_{level}", first[(level, message)], message + (f" (x{n})" if n > 1 else ""),
            "ERROR" if level in ("error", "critical") else "WARN")
    for event in client.get("item_failed", ()):
        add("item_failed", event["t"], f"item #{event.get('index')} {event.get('name')} kept being undone", "ERROR")
    for row in result.items:
        if row["status"] == "UNSAFE WRITE":
            add("unsafe_item_write", row["written"], f"item #{row['index']} {row['name']} written during "
                + ", ".join(row["unsafe_during"]), "ERROR")


def _fixes(result: Analysis, addresses: dict) -> None:
    suspects = []
    for row in result.health:
        if row["status"] in ("FAIL", "WARN") and row.get("fix"):
            suspects.append({"field": row["field"], "address": row["address"], "status": row["status"],
                             "observed": row["detail"], "recommendation": row["fix"]})
    marker_fails = [m for m in result.markers if m["result"] in ("FAIL", "PARTIAL")]
    for marker in marker_fails:
        field_name = "battle_status" if marker["tag"] in BATTLE_TAGS else "busy"
        suspects.append({"field": field_name, "address": addresses.get(field_name, "calibration probes"),
                         "status": marker["result"], "observed": f"marker '{marker['tag']}': {marker['detail']}",
                         "recommendation": "Battle probe did not fire during a labelled battle." if
                         field_name == "battle_status" else f"Re-run /calibrate {BUSY_TAGS.get(marker['tag'], marker['tag'])}."})
    recommendations = []
    kinds = Counter(a["kind"] for a in result.anomalies)
    if kinds.get("disconnect"):
        recommendations.append("RPC connection dropped; keep Azahar's RPC server enabled and avoid pausing.")
    if kinds.get("unsafe_item_write"):
        during = sorted({entry for row in result.items for entry in row["unsafe_during"]})
        recommendations.append("Write gate let items through during " + ", ".join(during) + " - check the "
                               "battle probe for battles and re-run /calibrate for menu/dialogue/cutscene/"
                               "transition.")
    if kinds.get("deathlink_missed") or kinds.get("deathlink_misfire"):
        recommendations.append("DeathLink disagreed with the battle HP probe - verify battle_hp offsets.")
    if kinds.get("duplicate_check"):
        recommendations.append("Duplicate location sends - check client sent_locations bookkeeping.")
    if result.unknown_flags:
        recommendations.append("Map the unknown flags below to locations (catalog.py) if they are item pickups.")
    result.fixes = {
        "game": result.meta.get("game"), "revision": result.meta.get("revision"),
        "title_id": result.meta.get("title_id"), "transport": result.meta.get("transport"),
        "suspect_offsets": suspects,
        "recommendations": recommendations,
        "unknown_flags": sorted({u["flag"] for u in result.unknown_flags})[:LIST_LIMIT],
        "marker_results": {r: sum(1 for m in result.markers if m["result"] == r)
                           for r in ("PASS", "FAIL", "PARTIAL", "UNKNOWN")},
    }


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _cell(value: Any) -> str:
    text = "-" if value is None or value == "" else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(result: Analysis, source: str = "") -> str:
    meta, start = result.meta, result.meta.get("start", 0.0)
    out = [f"# USUMAP session report", ""]
    if source:
        out.append(f"Log: `{source}`  ")
    end = meta.get("end") or {}
    out += [
        f"Duration: {meta.get('duration', 0):.1f}s, {meta.get('records', 0)} records"
        + (f", {meta['bad_lines']} unreadable line(s)" if meta.get("bad_lines") else "") + "  ",
        f"Game: {meta.get('game') or 'unknown'} (title {meta.get('title_id') or '?'}), "
        f"revision {meta.get('revision') or 'undetected'}, transport {meta.get('transport') or '-'}"
        + ("" if meta.get("exact") is not False else " (addresses uncalibrated)") + "  ",
        f"Save VA: {meta.get('save_va') or '-'}; battle probes verified: {bool(meta.get('probes_verified'))}; "
        f"client events: {'yes' if meta.get('client_events') else 'no'}; markers: {meta.get('markers', 0)}  ",
        f"Ended: {end.get('reason', 'unknown (log cut short?)')}"
        + (f", {end.get('polls')} polls, {end.get('disconnects')} disconnect(s), "
           f"{end.get('read_errors')} read error(s)" if end else ""),
        "",
        "## 1. Address health check", "",
        "| Field | Address | Status | Observed | Suggested fix |", "|---|---|---|---|---|",
    ]
    for row in result.health:
        out.append(f"| {_cell(row['field'])} | {_cell(row['address'])} | **{row['status']}** | "
                   f"{_cell(row['detail'])} | {_cell(row.get('fix'))} |")
    if not result.health:
        out.append("| - | - | - | no data | - |")
    out += ["", "### Labelled markers", ""]
    if result.markers:
        out += ["| Time | Tag | Expectation | Result | Detail |", "|---|---|---|---|---|"]
        for m in result.markers:
            out.append(f"| {_fmt_time(m['t'], start)} | {_cell(m['tag'])} | {_cell(m['expect'])} | "
                       f"**{m['result']}** | {_cell(m['detail'])} |")
    else:
        out.append("No markers. Type `wild_battle`, `menu`, `cutscene`, `overworld`, ... in the collector "
                   "terminal while in that state to get ground-truth checks.")
    out += ["", "## 2. Item gate audit", ""]
    out += [f"- {note}" for note in result.item_notes]
    if result.items:
        out += ["| # | Item | Received | Written | Waited | Held by | Held during | State at write | "
                "Unsafe during | Status |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for row in result.items:
            wait = "-" if row["wait"] is None else f"{row['wait']:.1f}s"
            state = row["state_at_write"]
            state_text = "-" if not state else ", ".join(f"{k}={v}" for k, v in state.items())
            out.append(f"| {row['index']} | {_cell(row['name'])} | {_fmt_time(row['received'], start)} | "
                       f"{_fmt_time(row['written'], start)} | {wait} | {_cell('; '.join(row['held_by']))} | "
                       f"{_cell(', '.join(row['held_during']) or '-')} | {_cell(state_text)} | "
                       f"{_cell(', '.join(row['unsafe_during']) or '-')} | **{row['status']}** |")
    out += ["", "## 3. Event flag & check diff", ""]
    if not result.meta.get("location_maps"):
        out.append("- World catalog unavailable: flags are listed without location names.")
    if result.checks:
        out += ["| Time | Source | Location |", "|---|---|---|"]
        for row in result.checks[:LIST_LIMIT * 2]:
            out.append(f"| {_fmt_time(row['t'], start)} | {_cell(row['source'])} | {_cell(row['location'])} |")
    else:
        out.append("No known location triggers flipped.")
    if result.unknown_flags:
        out += ["", "**Unknown flags that flipped** (not tied to any location):", "",
                "| Time | Flag | Zone | Story work |", "|---|---|---|---|"]
        for row in result.unknown_flags[:LIST_LIMIT]:
            out.append(f"| {_fmt_time(row['t'], start)} | {row['flag']} | {_cell(row['zone'])} | "
                       f"{_cell(row['story_work'])} |")
        if len(result.unknown_flags) > LIST_LIMIT:
            out.append(f"| ... | {len(result.unknown_flags) - LIST_LIMIT} more | | |")
    if result.unsent:
        out += ["", "**Seen in RAM but not sent by the client:**", ""] + [f"- {u}" for u in result.unsent]
    if result.other_diffs:
        out += ["", "<details><summary>Other changes (works, cleared flags, bulk loads)</summary>", ""]
        out += [f"- {d}" for d in result.other_diffs[:LIST_LIMIT * 2]]
        out += ["", "</details>"]
    out += ["", "## 4. Anomalies & crashes", ""]
    if result.anomalies:
        out += ["| Time | Severity | Kind | Detail |", "|---|---|---|---|"]
        for row in result.anomalies:
            out.append(f"| {_fmt_time(row['t'], start)} | **{row['severity']}** | {row['kind']} | "
                       f"{_cell(row['detail'])} |")
    else:
        out.append("None detected.")
    out += ["", "## 5. Next-fix summary", "",
            "Paste this block back for the next patching pass:", "", "```json",
            json.dumps(result.fixes, indent=2), "```", ""]
    return "\n".join(out)


def analyze_file(path: Path, out: Optional[Path] = None, world: Any = None) -> Path:
    path = Path(path)
    if world is None:
        try:
            from _world import load_world

            world = load_world()
        except Exception:
            world = None
    records, bad = load_records(path)
    report = render_markdown(analyze(records, world, bad), str(path))
    out = out or path.with_name(path.stem + "_report.md")
    out.write_text(report, encoding="utf-8")
    return out


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Analyse a USUMAP telemetry session log.")
    parser.add_argument("log", nargs="?", help="session .jsonl (default: newest in logs/)")
    parser.add_argument("--out", default=None, help="report path (default: <log>_report.md)")
    parser.add_argument("--world", default=None, help="USUM world folder")
    args = parser.parse_args(argv)
    if args.log:
        path = Path(args.log)
    else:
        logs = sorted((REPO_ROOT / "logs").glob("session_*.jsonl"))
        if not logs:
            parser.error("no logs/session_*.jsonl found")
        path = logs[-1]
    world = None
    try:
        from _world import load_world

        world = load_world(args.world)
    except Exception as exc:
        print(f"[analyze] world not loaded ({exc}); location names unavailable", file=sys.stderr)
    report = analyze_file(path, Path(args.out) if args.out else None, world=world)
    print(f"[analyze] report: {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
