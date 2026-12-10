"""
Pure save-memory logic for the USUM client (no pymem, no CommonClient).

Everything here works on byte buffers or injected callables so it can be
unit-tested without an emulator: save layout and item/flag encoding, plus the
live-play state machines (write gate, verified delivery, DeathLink, seed
binding). Layout constants come from PKHeX (SaveBlockAccessor7USUM,
MyItem7USUM, EventWork7USUM, Zukan7, MyStatus7, Misc7, PK7); they describe the
decrypted in-RAM save buffer, which the game keeps contiguous in FCRAM.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

# ---------------------------------------------------------------------------
# Block layout (SaveBlockAccessor7USUM.BlockInfoUSUM)
# ---------------------------------------------------------------------------

MYITEM_OFFSET = 0x00000
MYITEM_LENGTH = 0x00E28
# Situation7 (PKHeX): zone u16 at +0, X/Z/Y floats at +8/+0xC/+0x10, last zone
# u16 at +0x74. Whether the game keeps these live in RAM (rather than only
# filling them in when saving) is UNVERIFIED; the telemetry analyzer flags it.
SITUATION_OFFSET = 0x01000
SITUATION_ZONE = 0x00
SITUATION_LAST_ZONE = 0x74
MYSTATUS_OFFSET = 0x01400
MYSTATUS_LENGTH = 0x000C0
PARTY_OFFSET = 0x01600
EVENTWORK_OFFSET = 0x01E00
EVENTWORK_LENGTH = 0x00E00
ZUKAN_OFFSET = 0x02C00
ZUKAN_LENGTH = 0x00F78
MISC_OFFSET = 0x04400
MISC_LENGTH = 0x001FC

# EventWork7USUM: 1000 u16 works, then a 4960-bit flag array.
WORK_COUNT = 1000
FLAG_COUNT = 4960
FLAG_BYTES_OFFSET = WORK_COUNT * 2

# Zukan7: magic, flags, misc(0x80), caught(0x68), then 4 seen regions of 0x8C.
ZUKAN_MAGIC = 0x2F120F17
ZUKAN_CAUGHT_OFFSET = 0x88
ZUKAN_CAUGHT_LENGTH = 0x68
ZUKAN_SEEN_OFFSET = ZUKAN_CAUGHT_OFFSET + ZUKAN_CAUGHT_LENGTH
ZUKAN_SEEN_REGION = 0x8C
ZUKAN_SEEN_REGIONS = 4
NUM_SPECIES = 807

# MyStatus7: TID16/SID16 at 0, game byte at 4, OT name (UTF-16LE, 0x1A bytes) at 0x38.
MYSTATUS_GAME = 0x04
MYSTATUS_OT = 0x38
MYSTATUS_OT_LENGTH = 0x1A
GAME_BYTE_US = 32
GAME_BYTE_UM = 33
GAME_BYTE_BY_VERSION = {0: GAME_BYTE_US, 1: GAME_BYTE_UM}  # options.GameVersion values

# Misc7: money u32 at 4 (capped 9,999,999), stamps in bits 4..18 of the u32 at 8.
MISC_MONEY = 0x04
MISC_STAMPS = 0x08
MONEY_MAX = 9_999_999

# Party: six 0x104-byte PK7 records, count byte after them.
PARTY_RECORD = 0x104
PARTY_SLOTS = 6
PARTY_COUNT = PARTY_RECORD * PARTY_SLOTS
PK7_STATS_OFFSET = 0xE8          # encrypted party-only tail (status, level, stats)
PK7_STATS_LENGTH = PARTY_RECORD - PK7_STATS_OFFSET
PK7_STATUS = 0xE8
PK7_HP = 0xF0
STATUS_BITS = {"poison": 1 << 3, "paralysis": 1 << 6}


@dataclass(frozen=True)
class Pouch:
    offset: int
    slots: int
    max_stack: int


# PlayerBag7USUM: pouches are back to back across MyItem.
POUCHES: dict[str, Pouch] = {
    "items": Pouch(0x000, 427, 999),
    "key_items": Pouch(0x6AC, 198, 1),
    "tms_hms": Pouch(0x9C4, 108, 1),
    "medicine": Pouch(0xB74, 60, 999),
    "berries": Pouch(0xC64, 67, 999),
    "z_crystals": Pouch(0xD70, 35, 1),
    "battle_items": Pouch(0xDFC, 11, 999),
}

# ---------------------------------------------------------------------------
# Bag slots (InventoryItem7)
# ---------------------------------------------------------------------------


def decode_slot(value: int) -> tuple[int, int, int, bool]:
    """(item_id, count, free_space_index, is_new)."""
    return value & 0x3FF, (value >> 10) & 0x3FF, (value >> 20) & 0x3FF, bool(value & 0x4000_0000)


def encode_slot(item_id: int, count: int, free_space: int = 0, is_new: bool = True) -> int:
    value = (item_id & 0x3FF) | (count & 0x3FF) << 10 | (free_space & 0x3FF) << 20
    return value | 0x4000_0000 if is_new else value


def plan_grant(pouch_bytes: bytes, pouch: Pouch, item_id: int, quantity: int) -> Optional[tuple[int, int]]:
    """
    Where to write ``quantity`` of ``item_id`` in a pouch.

    Returns ``(slot_index, new_raw_value)`` or None when the pouch is full.
    Stacks onto an existing slot (capped at the pouch maximum), otherwise uses
    the first empty slot.
    """
    empty: Optional[int] = None
    for slot in range(pouch.slots):
        sid, count, free, _ = decode_slot(struct.unpack_from("<I", pouch_bytes, slot * 4)[0])
        if sid == item_id and count:
            return slot, encode_slot(item_id, min(count + quantity, pouch.max_stack), free)
        if empty is None and sid == 0 and count == 0:
            empty = slot
    if empty is None:
        return None
    return empty, encode_slot(item_id, min(quantity, pouch.max_stack))


def looks_like_bag(myitem: bytes) -> bool:
    """Every slot of every pouch decodes to a plausible (id, count)."""
    if len(myitem) < MYITEM_LENGTH:
        return False
    for pouch in POUCHES.values():
        for slot in range(pouch.slots):
            sid, count, _, _ = decode_slot(struct.unpack_from("<I", myitem, pouch.offset + slot * 4)[0])
            if count > pouch.max_stack or (sid == 0 and count != 0):
                return False
    return True


# ---------------------------------------------------------------------------
# Snapshot of the blocks the client polls
# ---------------------------------------------------------------------------


def _bit(data: bytes, index: int) -> bool:
    return bool(data[index >> 3] & (1 << (index & 7)))


@dataclass(frozen=True)
class SaveSnapshot:
    eventwork: bytes
    zukan: bytes
    misc: bytes

    def work(self, index: int) -> int:
        if not 0 <= index < WORK_COUNT:
            raise ValueError(f"work index out of range: {index}")
        return struct.unpack_from("<H", self.eventwork, index * 2)[0]

    def flag(self, index: int) -> bool:
        if not 0 <= index < FLAG_COUNT:
            raise ValueError(f"flag index out of range: {index}")
        return _bit(self.eventwork, FLAG_BYTES_OFFSET * 8 + index)

    def stamp(self, index: int) -> bool:
        return bool(struct.unpack_from("<I", self.misc, MISC_STAMPS)[0] >> (4 + index) & 1)

    def caught(self, species: int) -> bool:
        return _bit(self.zukan, ZUKAN_CAUGHT_OFFSET * 8 + species - 1)

    def seen(self, species: int) -> bool:
        return any(
            _bit(self.zukan, (ZUKAN_SEEN_OFFSET + region * ZUKAN_SEEN_REGION) * 8 + species - 1)
            for region in range(ZUKAN_SEEN_REGIONS)
        )

    @property
    def money(self) -> int:
        return struct.unpack_from("<I", self.misc, MISC_MONEY)[0]


def trigger_met(snapshot: SaveSnapshot, trigger: tuple) -> bool:
    """Evaluate a catalog trigger (see catalog.location_trigger)."""
    kind = trigger[0]
    if kind == "flag":
        return snapshot.flag(trigger[1])
    if kind == "const":
        return snapshot.work(trigger[1]) >= trigger[2]
    if kind == "stamp":
        return snapshot.stamp(trigger[1])
    if kind == "stamp_any":
        return any(snapshot.stamp(i) for i in trigger[1])
    if kind == "dex":
        return snapshot.caught(trigger[1])
    if kind == "seen":
        return snapshot.seen(trigger[1])
    raise ValueError(f"unknown trigger kind {kind!r}")


def newly_checked(snapshot: SaveSnapshot, location_ids: Iterable[int], trigger_of) -> list[int]:
    """Locations among ``location_ids`` whose trigger is met (in input order)."""
    found = []
    for location_id in location_ids:
        trigger = trigger_of(location_id)
        if trigger is not None and trigger_met(snapshot, trigger):
            found.append(location_id)
    return found


# ---------------------------------------------------------------------------
# Trainer identity and version
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Trainer:
    id32: int
    game: int
    name: str

    def binding(self) -> dict:
        return {"id32": self.id32, "name": self.name}


def read_trainer(mystatus: bytes) -> Trainer:
    raw = mystatus[MYSTATUS_OT:MYSTATUS_OT + MYSTATUS_OT_LENGTH]
    name = raw.decode("utf-16-le", errors="replace").split("\x00", 1)[0]
    return Trainer(struct.unpack_from("<I", mystatus, 0)[0], mystatus[MYSTATUS_GAME], name)


def version_problem(trainer: Trainer, slot_data: dict) -> Optional[str]:
    """Error text when the running game does not match the seed's game_version."""
    expected = GAME_BYTE_BY_VERSION.get(slot_data.get("game_version"))
    if expected is None or trainer.game == expected:
        return None
    names = {GAME_BYTE_US: "Ultra Sun", GAME_BYTE_UM: "Ultra Moon"}
    return (f"This seed was generated for {names[expected]}, but the running save is "
            f"{names.get(trainer.game, f'game {trainer.game}')}.")


def binding_problem(trainer: Trainer, stored: Optional[dict]) -> Optional[str]:
    """Error text when the save belongs to a different trainer than the slot was bound to."""
    if not stored:
        return None
    if stored.get("id32") == trainer.id32 and stored.get("name") == trainer.name:
        return None
    return (f"This slot is bound to trainer {stored.get('name')!r} (ID {stored.get('id32')}), but the "
            f"running save is {trainer.name!r} (ID {trainer.id32}). Load the right save, or use "
            "/rebind if you intentionally started a new save.")


# ---------------------------------------------------------------------------
# Save-block discovery
# ---------------------------------------------------------------------------


def candidate_save_offsets(fcram: bytes) -> list[int]:
    """
    Offsets in an FCRAM dump where a plausible USUM save buffer starts.

    Anchored on the Zukan7 magic, then validated against MyStatus (game byte
    32/33), the bag layout and the money cap.
    """
    magic = struct.pack("<I", ZUKAN_MAGIC)
    found = []
    start = 0
    while True:
        hit = fcram.find(magic, start)
        if hit < 0:
            break
        start = hit + 1
        base = hit - ZUKAN_OFFSET
        if base < 0 or base + MISC_OFFSET + MISC_LENGTH > len(fcram):
            continue
        if fcram[base + MYSTATUS_OFFSET + MYSTATUS_GAME] not in (GAME_BYTE_US, GAME_BYTE_UM):
            continue
        if struct.unpack_from("<I", fcram, base + MISC_OFFSET + MISC_MONEY)[0] > MONEY_MAX:
            continue
        if not looks_like_bag(fcram[base + MYITEM_OFFSET:base + MYITEM_OFFSET + MYITEM_LENGTH]):
            continue
        found.append(base)
    return found


# ---------------------------------------------------------------------------
# PK7 party-stat encryption
# ---------------------------------------------------------------------------


def crypt_party_stats(data: bytes, encryption_constant: int) -> bytes:
    """XOR the PK7 party tail with the EC-seeded LCG stream (symmetric)."""
    out = bytearray(data)
    seed = encryption_constant
    for offset in range(0, len(out) - 1, 2):
        seed = (0x41C64E6D * seed + 0x6073) & 0xFFFFFFFF
        struct.pack_into("<H", out, offset, struct.unpack_from("<H", out, offset)[0] ^ (seed >> 16))
    return bytes(out)


# ---------------------------------------------------------------------------
# Live-play safety: write gate, verified delivery, DeathLink, seed binding
# ---------------------------------------------------------------------------

# Bytes the game rewrites when a battle ends, a menu saves the bag, or the save
# is reloaded; the write gate waits until they stop changing.
GATE_WATCH_LENGTH = PARTY_OFFSET + PARTY_COUNT + 4


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reason: str
    long_battle: bool = False


class WriteGate:
    """
    Decides each tick whether it is safe to write received items into RAM.

    Writes are held while the save is not loaded, while the battle probe says
    "in battle", while the calibrated state probes (state_calibration.py) say
    a menu, dialogue, cutscene or map transition is up, and until the watched
    save bytes (bag + party) have been unchanged for `settle_ticks`
    consecutive ticks - which also covers the write-back after a battle and
    save reloads. Any probe that is unknown (None) falls back to the settle
    rule alone, and the reason says so.
    """

    def __init__(self, settle_ticks: int = 4, long_battle_ticks: int = 1200) -> None:
        self.settle_ticks = settle_ticks
        self.long_battle_ticks = long_battle_ticks
        self.stable_ticks = 0
        self.battle_ticks = 0
        self.last_fingerprint: Optional[bytes] = None
        self.force = False

    def update(self, *, save_valid: bool, in_battle: Optional[bool], fingerprint: Optional[bytes],
               busy: Optional[bool] = None, busy_detail: str = "") -> GateDecision:
        if not save_valid or fingerprint is None:
            self.stable_ticks = 0
            self.last_fingerprint = None
            return GateDecision(False, "waiting for a loaded save")
        if fingerprint == self.last_fingerprint:
            self.stable_ticks += 1
        else:
            self.stable_ticks = 0
            self.last_fingerprint = fingerprint
        if in_battle:
            self.battle_ticks += 1
            self.stable_ticks = 0
            if self.force:
                return GateDecision(True, "forced")
            return GateDecision(False, "in battle", self.battle_ticks >= self.long_battle_ticks)
        self.battle_ticks = 0
        self.force = False
        if busy:
            self.stable_ticks = 0
            return GateDecision(False, busy_detail or "menu, dialogue, cutscene or transition")
        if self.stable_ticks < self.settle_ticks:
            return GateDecision(False, "waiting for the game to finish writing the save")
        if busy is False and in_battle is False:
            return GateDecision(True, "overworld")
        unknown = [name for name, value in (("battle", in_battle), ("field state", busy)) if value is None]
        return GateDecision(True, f"save idle ({' and '.join(unknown)} unknown)")


@dataclass
class PendingDelivery:
    index: int
    name: str
    verify: Callable[[], bool]
    reapply: Callable[[], bool]
    confirmations: int = 0
    retries: int = 0


class DeliveryTracker:
    """
    Write-then-verify bookkeeping for received items.

    An item counts as delivered (and the persistent "received" counter moves
    past it) only after its effect has been seen in RAM on `confirm_ticks`
    consecutive safe ticks. If the game overwrites it in between (battle
    write-back, reloaded save), it is applied again. Deliveries commit in
    order, so the counter never skips an unconfirmed item.
    """

    def __init__(self, confirm_ticks: int = 3, max_retries: int = 5) -> None:
        self.confirm_ticks = confirm_ticks
        self.max_retries = max_retries
        self.pending: list[PendingDelivery] = []
        self.failed: Optional[PendingDelivery] = None

    @property
    def next_index(self) -> Optional[int]:
        return self.pending[-1].index + 1 if self.pending else None

    def add(self, delivery: PendingDelivery) -> None:
        self.pending.append(delivery)

    def reset(self) -> None:
        self.pending.clear()
        self.failed = None

    def tick(self, safe: bool) -> Optional[int]:
        """Verifies pending items; returns the new committed "received" count, if it moved."""
        if not safe:
            return None
        for delivery in self.pending:
            if delivery.verify():
                delivery.confirmations += 1
                continue
            delivery.confirmations = 0
            if delivery.retries >= self.max_retries:
                self.failed = delivery
                continue
            delivery.retries += 1
            delivery.reapply()
        committed = None
        while self.pending and self.pending[0].confirmations >= self.confirm_ticks:
            committed = self.pending.pop(0).index + 1
        return committed


@dataclass(frozen=True)
class DeathLinkActions:
    send: bool = False
    kill: bool = False
    cause: str = ""


class DeathLinkMachine:
    """
    Live DeathLink.

    Outgoing: while the battle probe reports a battle, a death is sent once
    per battle when every occupied player battle slot reads 0 HP on
    `confirm_ticks` consecutive polls (one torn read mid-write must not kill
    the whole multiworld). Gen VII has no overworld blackout - poison stops
    at 1 HP - so battles are the only place a wipe happens; without the
    battle probe it falls back to the save party going from "someone alive"
    to "all fainted". Deaths this client caused itself are never echoed back.

    Incoming: queued and applied only when the write gate says it is safe
    (overworld: never mid-battle, menu, cutscene or transition).
    """

    def __init__(self, confirm_ticks: int = 2) -> None:
        self.confirm_ticks = confirm_ticks
        self.pending_incoming = False
        self.reported_battle = False
        self.wipe_ticks = 0
        self.last_save_alive: Optional[bool] = None
        self.suppress = False

    def receive(self) -> None:
        self.pending_incoming = True

    def tick(self, *, enabled: bool, in_battle: Optional[bool], battle_hp: Optional[tuple[int, ...]],
             save_alive: Optional[bool], safe: bool) -> DeathLinkActions:
        if not enabled:
            self.pending_incoming = False
            self.wipe_ticks = 0
            self.last_save_alive = save_alive
            return DeathLinkActions()
        kill = False
        if self.pending_incoming and safe:
            self.pending_incoming = False
            self.suppress = True
            kill = True

        send, cause = False, ""
        wiped = bool(in_battle and battle_hp and all(hp == 0 for hp in battle_hp))
        self.wipe_ticks = self.wipe_ticks + 1 if wiped else 0
        if self.wipe_ticks >= self.confirm_ticks and not self.reported_battle and not self.suppress:
            send, cause = True, "battle"
            self.reported_battle = True
        if save_alive is not None:
            if (self.last_save_alive and not save_alive and not kill
                    and not self.suppress and not self.reported_battle):
                send, cause = True, "save"
            # save_alive was read before this tick's kill was applied.
            if save_alive and not kill:
                self.suppress = False
            self.last_save_alive = save_alive
        # A whiteout heals the party, so "out of battle and not all fainted"
        # closes the battle that was already reported.
        if in_battle is False and save_alive is not False:
            self.reported_battle = False
        return DeathLinkActions(send, kill, cause)


def seed_binding_problem(record: Optional[dict], seed_name: Optional[str], slot_name: Optional[str]) -> Optional[str]:
    """Error text when this save was already used with a different multiworld seed/slot."""
    if not record or not seed_name:
        return None
    if record.get("seed") == seed_name and record.get("slot") == slot_name:
        return None
    return (f"This save was previously played on seed {record.get('seed')!r} as slot {record.get('slot')!r}, "
            f"but you are connected to seed {seed_name!r} as {slot_name!r}. Load the right save or patched "
            "game, or use /rebind if you really want to reuse it.")
