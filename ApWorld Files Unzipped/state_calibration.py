"""
Learns, from samples the player labels, which RAM bytes tell the free-roaming
overworld apart from menus, dialogue, cutscenes and map transitions.

No address for any of those states is publicly documented for USUM, and the
battle probe alone cannot stop item writes from landing mid-menu or
mid-cutscene. So the client finds them the way a Cheat Engine search would:

1. ``/calibrate overworld`` twice or more, standing at different spots: bytes
   that change between overworld samples (timers, RNG, positions, frame
   buffers) are dropped - only bytes that are *constant in the overworld* stay.
2. ``/calibrate menu`` (and ``dialogue`` / ``cutscene`` / ``transition``) twice
   or more each, while that state is on screen: per label, keep only the
   overworld-constant bytes that differ from their overworld value in *every*
   sample of that label.
3. Each tick the client reads a few spread-out probes per label; a label is
   active when at least half its probes are away from their overworld value.
   Any active label means "busy" and item writes are held.

Later overworld samples keep pruning every label, so a probe that misfires in
the overworld removes itself. The learned probes (addresses and values only,
no RAM dumps) are stored per game and revision so calibration is a one-time
step. If addresses ever move (different revision, emulator change), probes
read "away from overworld" and writes are held - the safe failure mode - and
``/calibrate reset`` starts over.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Optional

from .memory_bridge import NEW_LINEAR_HEAP_VA, MemoryTransport, TransportError

BUSY_LABELS = ("menu", "dialogue", "cutscene", "transition")
OVERWORLD = "overworld"
DEFAULT_START = NEW_LINEAR_HEAP_VA
DEFAULT_SIZE = 0x0100_0000  # 16 MiB: the start of the linear heap (game globals)
BLOCK = 0x1_0000
SUB_BLOCK = 0x100
MIN_OVERWORLD_SAMPLES = 2
MIN_LABEL_SAMPLES = 2
MAX_PROBES = 24
PROBES_PER_GROUP = 4  # at most this many probes per 256-byte group (spread over structures)
SPAN_MERGE = 0x100
STORE_VERSION = 1

Snapshot = list[Optional[bytes]]  # one entry per BLOCK; None = unreadable


class CalibrationError(Exception):
    """A sample cannot be taken or used (message is shown to the player)."""


def capture(transport: MemoryTransport, start: int, size: int) -> Snapshot:
    """Reads [start, start+size) block by block; unreadable blocks become None."""
    if size % BLOCK or start % BLOCK:
        raise ValueError("calibration window must be BLOCK aligned")
    try:
        dump = (transport.linear_heap_dump(start - NEW_LINEAR_HEAP_VA + size)
                if start >= NEW_LINEAR_HEAP_VA else None)
    except Exception:  # bulk copy is only an optimisation; fall back to reads
        dump = None
    blocks: Snapshot = []
    for offset in range(0, size, BLOCK):
        if dump is not None:
            begin = start - NEW_LINEAR_HEAP_VA + offset
            data: Optional[bytes] = bytes(dump[begin:begin + BLOCK])
        else:
            try:
                data = transport.read(start + offset, BLOCK)
            except TransportError:
                data = None
        blocks.append(data if data is not None and len(data) == BLOCK else None)
    return blocks


def _ones(mask: bytearray):
    """Offsets of the 1 bytes in a mask (searches in C, iterates only over hits)."""
    position = mask.find(1)
    while position != -1:
        yield position
        position = mask.find(1, position + 1)


def _differences(a: bytes, b: bytes) -> list[int]:
    """Offsets where two equal-length blocks differ (fast path for equal sub-blocks)."""
    out: list[int] = []
    for base in range(0, len(a), SUB_BLOCK):
        x, y = a[base:base + SUB_BLOCK], b[base:base + SUB_BLOCK]
        if x != y:
            out.extend(base + i for i, (p, q) in enumerate(zip(x, y)) if p != q)
    return out


@dataclass(frozen=True)
class Probe:
    address: int
    overworld: int  # byte value whenever the player is in the overworld
    busy: int       # value seen in the first sample of the label
    consistent: bool  # same busy value in every sample of the label


@dataclass
class _LabelModel:
    samples: int = 0
    # block index -> (candidate mask, first busy value, consistent mask)
    blocks: dict[int, tuple[bytearray, bytes, bytearray]] = field(default_factory=dict)

    def count(self) -> int:
        return sum(mask.count(1) for mask, _, _ in self.blocks.values())


@dataclass(frozen=True)
class StateReading:
    busy: Optional[bool]  # None = not calibrated / unreadable
    active: tuple[str, ...] = ()
    detail: str = ""


class StateCalibration:
    """In-memory learner plus the persisted probe sets it produces."""

    def __init__(self, start: int = DEFAULT_START, size: int = DEFAULT_SIZE) -> None:
        self.start = start
        self.size = size
        self.reset()

    def reset(self) -> None:
        self.reference: Optional[list[Optional[bytes]]] = None
        self.unstable: dict[int, bytearray] = {}  # block -> 1 where an overworld sample differed
        self.overworld_samples = 0
        self.labels: dict[str, _LabelModel] = {label: _LabelModel() for label in BUSY_LABELS}
        self.probes: dict[str, list[Probe]] = {}

    # --- learning ------------------------------------------------------------

    def add_sample(self, label: str, snapshot: Snapshot) -> str:
        if len(snapshot) * BLOCK != self.size:
            raise CalibrationError("Snapshot does not cover the calibration window.")
        if label == OVERWORLD:
            self._add_overworld(snapshot)
        elif label in BUSY_LABELS:
            self._add_busy(label, snapshot)
        else:
            raise CalibrationError(f"Unknown state {label!r}; use overworld, {', '.join(BUSY_LABELS)}.")
        self._derive_probes()
        return self.summary_line(label)

    def _stable(self, block: int, offset: int) -> bool:
        mask = self.unstable.get(block)
        return mask is None or not mask[offset]

    def _add_overworld(self, snapshot: Snapshot) -> None:
        if self.reference is None:
            if all(block is None for block in snapshot):
                raise CalibrationError("Nothing in the calibration window could be read.")
            self.reference = list(snapshot)
            self.overworld_samples = 1
            for label in list(self.probes):
                kept = [p for p in self.probes[label] if self._overworld_value(snapshot, p.address) == p.overworld]
                if kept:
                    self.probes[label] = kept
                else:
                    del self.probes[label]
            return
        for index, (ref, new) in enumerate(zip(self.reference, snapshot)):
            if ref is None:
                continue
            if new is None:
                self.reference[index] = None
                self.unstable.pop(index, None)
                for model in self.labels.values():
                    model.blocks.pop(index, None)
                continue
            if ref == new:
                continue
            diffs = _differences(ref, new)
            mask = self.unstable.setdefault(index, bytearray(BLOCK))
            for offset in diffs:
                mask[offset] = 1
            for model in self.labels.values():
                entry = model.blocks.get(index)
                if entry is not None:
                    for offset in diffs:
                        entry[0][offset] = 0
        # Saved probes (from an earlier session) are pruned the same way.
        for label in list(self.probes):
            kept = [p for p in self.probes[label] if self._overworld_value(snapshot, p.address) == p.overworld]
            if kept:
                self.probes[label] = kept
            else:
                del self.probes[label]
        self.overworld_samples += 1

    def _overworld_value(self, snapshot: Snapshot, address: int) -> Optional[int]:
        relative = address - self.start
        if not 0 <= relative < self.size:
            return None
        block = snapshot[relative // BLOCK]
        return None if block is None else block[relative % BLOCK]

    def _add_busy(self, label: str, snapshot: Snapshot) -> None:
        if self.reference is None or self.overworld_samples < MIN_OVERWORLD_SAMPLES:
            raise CalibrationError(f"Take at least {MIN_OVERWORLD_SAMPLES} overworld samples first "
                                   "(/calibrate overworld, standing at different spots).")
        model = self.labels[label]
        if model.samples == 0:
            for index, (ref, new) in enumerate(zip(self.reference, snapshot)):
                if ref is None or new is None or ref == new:
                    continue
                mask = bytearray(BLOCK)
                hits = 0
                for offset in _differences(ref, new):
                    if self._stable(index, offset):
                        mask[offset] = 1
                        hits += 1
                if hits:
                    model.blocks[index] = (mask, new, bytearray(b"\x01" * BLOCK))
        else:
            for index in list(model.blocks):
                mask, first, consistent = model.blocks[index]
                ref, new = self.reference[index], snapshot[index]
                if ref is None or new is None:
                    del model.blocks[index]
                    continue
                for offset in list(_ones(mask)):
                    if new[offset] == ref[offset]:
                        mask[offset] = 0
                    elif new[offset] != first[offset]:
                        consistent[offset] = 0
                if mask.find(1) == -1:
                    del model.blocks[index]
        model.samples += 1

    def _derive_probes(self) -> None:
        """Rebuilds the probe sets from the in-memory model (once it is usable)."""
        if self.reference is None or self.overworld_samples < MIN_OVERWORLD_SAMPLES:
            return
        for label, model in self.labels.items():
            if model.samples < MIN_LABEL_SAMPLES:
                continue
            # Consistent busy values first, then by address.
            ranked = sorted(
                (not consistent[offset], index * BLOCK + offset)
                for index, (mask, _first, consistent) in model.blocks.items()
                for offset in _ones(mask)
            )
            chosen: list[Probe] = []
            per_group: dict[int, int] = {}
            for inconsistent, relative in ranked:
                group = relative // SUB_BLOCK
                if per_group.get(group, 0) >= PROBES_PER_GROUP:
                    continue
                per_group[group] = per_group.get(group, 0) + 1
                index, offset = divmod(relative, BLOCK)
                ref = self.reference[index]
                assert ref is not None
                chosen.append(Probe(self.start + relative, ref[offset], model.blocks[index][1][offset],
                                    not inconsistent))
                if len(chosen) >= MAX_PROBES:
                    break
            if chosen:
                self.probes[label] = chosen
            else:
                self.probes.pop(label, None)

    # --- status --------------------------------------------------------------

    @property
    def ready(self) -> bool:
        return bool(self.probes)

    def summary_line(self, label: str) -> str:
        if label == OVERWORLD:
            line = f"Overworld samples: {self.overworld_samples}."
            if self.overworld_samples < MIN_OVERWORLD_SAMPLES:
                line += f" Take {MIN_OVERWORLD_SAMPLES - self.overworld_samples} more at a different spot."
            return line
        model = self.labels[label]
        line = f"{label}: {model.samples} sample(s), {model.count()} candidate bytes"
        if label in self.probes:
            line += f", {len(self.probes[label])} probes in use"
        elif model.samples < MIN_LABEL_SAMPLES:
            line += f"; take {MIN_LABEL_SAMPLES - model.samples} more while it is on screen"
        elif model.samples:
            line += "; no byte separates it from the overworld - try a different moment"
        return line + "."

    def status_lines(self) -> list[str]:
        lines = [f"Window {self.start:#010x}+{self.size:#x}. " + self.summary_line(OVERWORLD)]
        for label in BUSY_LABELS:
            model = self.labels[label]
            if model.samples or label in self.probes:
                lines.append(self.summary_line(label) if model.samples
                             else f"{label}: {len(self.probes[label])} probes (saved calibration).")
        if not self.ready:
            lines.append("Not calibrated: item writes fall back to waiting for the save to be idle.")
        return lines

    # --- runtime -------------------------------------------------------------

    def classify(self, transport: MemoryTransport) -> StateReading:
        if not self.probes:
            return StateReading(None, (), "state not calibrated (/calibrate)")
        values: dict[int, int] = {}
        try:
            for start, end in _spans(probe.address for probes in self.probes.values() for probe in probes):
                data = transport.read(start, end - start)
                if data is None or len(data) != end - start:
                    return StateReading(None, (), f"state probes unreadable at {start:#010x}")
                values.update((start + i, data[i]) for i in range(len(data)))
        except TransportError as exc:
            return StateReading(None, (), f"state probes unreadable: {exc}")
        active = []
        for label, probes in self.probes.items():
            away = sum(values[probe.address] != probe.overworld for probe in probes)
            if away * 2 >= len(probes):
                active.append(label)
        if active:
            return StateReading(True, tuple(active), "busy: " + ", ".join(active))
        return StateReading(False, (), "overworld (calibrated)")

    # --- persistence ---------------------------------------------------------

    def to_json(self) -> dict:
        return {
            "start": self.start, "size": self.size, "overworld_samples": self.overworld_samples,
            "probes": {label: [[p.address, p.overworld, p.busy, p.consistent] for p in probes]
                       for label, probes in self.probes.items()},
        }

    @classmethod
    def from_json(cls, data: dict) -> "StateCalibration":
        calibration = cls(int(data["start"]), int(data["size"]))
        calibration.overworld_samples = 0  # nothing learned in memory; probes are what was saved
        for label, rows in data.get("probes", {}).items():
            if label in BUSY_LABELS and rows:
                calibration.probes[label] = [Probe(int(a), int(o), int(b), bool(c)) for a, o, b, c in rows]
        return calibration


def _spans(addresses) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for address in sorted(set(addresses)):
        if spans and address - spans[-1][1] < SPAN_MERGE:
            spans[-1] = (spans[-1][0], address + 1)
        else:
            spans.append((address, address + 1))
    return spans


# ---------------------------------------------------------------------------
# Store (one file, keyed by game and revision)
# ---------------------------------------------------------------------------


def default_store_path() -> Path:
    configured = os.environ.get("USUMAP_CACHE_DIR")
    if configured:
        return Path(configured) / "state_calibration.json"
    try:
        import Utils

        return Path(Utils.user_path("usum_state_calibration.json"))
    except Exception:
        return Path.home() / ".cache" / "usumap" / "state_calibration.json"


def store_key(game: Optional[str], revision: Optional[str]) -> str:
    return f"{game or 'unknown'}:{revision or 'unknown'}"


class CalibrationStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or default_store_path()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("version") != STORE_VERSION:
            return {}
        return data

    def load(self, key: str) -> Optional[StateCalibration]:
        entry = self._read().get("entries", {}).get(key)
        if not isinstance(entry, dict):
            return None
        try:
            return StateCalibration.from_json(entry)
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, key: str, calibration: Optional[StateCalibration]) -> None:
        data = self._read() or {"version": STORE_VERSION, "entries": {}}
        entries = data.setdefault("entries", {})
        if calibration is None or not calibration.probes:
            entries.pop(key, None)
        else:
            entries[key] = calibration.to_json()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=1), encoding="utf-8")
        temporary.replace(self.path)
