import struct
import unittest
from types import SimpleNamespace

from NetUtils import NetworkItem

from .. import catalog
from .. import client_logic as cl
from .. import game_state as gs
from .. import memory_bridge as mb
from .. import usum_memory_client as client
from ..rom_profiles import ROM_PROFILES
from ..shiny_patcher import INSTANT_TEXT_ORIGINAL, REMOVE_OUTLINES_PATCHED
from .memory_fakes import FakeTransport
from .test_client_logic import _empty_save, _snapshot

HEAP = mb.NEW_LINEAR_HEAP_VA


class TestWriteGate(unittest.TestCase):
    def test_holds_until_the_save_settles_outside_battle(self) -> None:
        gate = cl.WriteGate(settle_ticks=2)
        self.assertFalse(gate.update(save_valid=False, in_battle=False, fingerprint=None).allowed)
        decisions = [gate.update(save_valid=True, in_battle=False, fingerprint=b"a").allowed for _ in range(3)]
        self.assertEqual(decisions, [False, False, True])
        self.assertFalse(gate.update(save_valid=True, in_battle=False, fingerprint=b"b").allowed)

    def test_never_writes_in_battle_unless_forced(self) -> None:
        gate = cl.WriteGate(settle_ticks=0, long_battle_ticks=3)
        results = [gate.update(save_valid=True, in_battle=True, fingerprint=b"a") for _ in range(3)]
        self.assertFalse(any(r.allowed for r in results))
        self.assertTrue(results[-1].long_battle)
        gate.force = True
        self.assertTrue(gate.update(save_valid=True, in_battle=True, fingerprint=b"a").allowed)
        gate.update(save_valid=True, in_battle=False, fingerprint=b"a")
        self.assertFalse(gate.force)

    def test_unknown_battle_state_relies_on_settling(self) -> None:
        gate = cl.WriteGate(settle_ticks=1)
        gate.update(save_valid=True, in_battle=None, fingerprint=b"a")
        decision = gate.update(save_valid=True, in_battle=None, fingerprint=b"a")
        self.assertTrue(decision.allowed)
        self.assertIn("unknown", decision.reason)

    def test_calibrated_busy_state_holds_and_resets_settling(self) -> None:
        gate = cl.WriteGate(settle_ticks=2)
        for _ in range(2):
            gate.update(save_valid=True, in_battle=False, fingerprint=b"a", busy=False)
        self.assertTrue(gate.update(save_valid=True, in_battle=False, fingerprint=b"a", busy=False).allowed)
        held = gate.update(save_valid=True, in_battle=False, fingerprint=b"a", busy=True, busy_detail="menu")
        self.assertFalse(held.allowed)
        self.assertEqual(held.reason, "menu")
        # Back in the field the save must settle again before writing.
        self.assertFalse(gate.update(save_valid=True, in_battle=False, fingerprint=b"a", busy=False).allowed)
        decision = gate.update(save_valid=True, in_battle=False, fingerprint=b"a", busy=False)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reason, "overworld")


class TestDeliveryTracker(unittest.TestCase):
    def _delivery(self, index: int, state: dict) -> cl.PendingDelivery:
        def reapply() -> bool:
            state["applied"] += 1
            state["present"] = True
            return True
        return cl.PendingDelivery(index, f"item{index}", lambda: state["present"], reapply)

    def test_commits_in_order_after_confirmation(self) -> None:
        tracker = cl.DeliveryTracker(confirm_ticks=2)
        first = {"present": False, "applied": 0}
        second = {"present": True, "applied": 0}
        tracker.add(self._delivery(4, first))
        tracker.add(self._delivery(5, second))
        self.assertIsNone(tracker.tick(safe=False))
        self.assertIsNone(tracker.tick(safe=True))  # first reverted -> reapplied
        self.assertEqual(first["applied"], 1)
        self.assertIsNone(tracker.tick(safe=True))
        self.assertEqual(tracker.tick(safe=True), 6)
        self.assertFalse(tracker.pending)

    def test_gives_up_after_retries(self) -> None:
        tracker = cl.DeliveryTracker(confirm_ticks=1, max_retries=2)
        tracker.add(cl.PendingDelivery(0, "stubborn", lambda: False, lambda: True))
        for _ in range(4):
            self.assertIsNone(tracker.tick(safe=True))
        self.assertEqual(tracker.failed.name, "stubborn")


class TestDeathLinkMachine(unittest.TestCase):
    def tick(self, machine: cl.DeathLinkMachine, **kwargs) -> cl.DeathLinkActions:
        values = dict(enabled=True, in_battle=False, battle_hp=None, save_alive=True, safe=True)
        values.update(kwargs)
        return machine.tick(**values)

    def test_battle_wipe_is_sent_once_per_battle(self) -> None:
        machine = cl.DeathLinkMachine()
        self.assertFalse(self.tick(machine, in_battle=True, battle_hp=(12, 0)).send)
        self.assertFalse(self.tick(machine, in_battle=True, battle_hp=(0, 0)).send)  # debounce
        self.assertEqual(self.tick(machine, in_battle=True, battle_hp=(0, 0)).cause, "battle")
        self.assertFalse(self.tick(machine, in_battle=True, battle_hp=(0, 0)).send)
        # Post-battle write-back of the fainted party must not count again.
        self.assertFalse(self.tick(machine, in_battle=False, save_alive=False).send)
        self.assertFalse(self.tick(machine, in_battle=False, save_alive=True).send)
        self.tick(machine, in_battle=True, battle_hp=(0,))
        self.assertTrue(self.tick(machine, in_battle=True, battle_hp=(0,)).send)

    def test_single_torn_zero_hp_read_is_ignored(self) -> None:
        machine = cl.DeathLinkMachine()
        for hp in ((0, 0), (7, 0), (0, 0), (7, 0)):
            self.assertFalse(self.tick(machine, in_battle=True, battle_hp=hp).send)

    def test_save_fallback_without_battle_probe(self) -> None:
        machine = cl.DeathLinkMachine()
        self.tick(machine, in_battle=None, save_alive=True)
        self.assertEqual(self.tick(machine, in_battle=None, save_alive=False).cause, "save")
        self.assertFalse(self.tick(machine, in_battle=None, save_alive=False).send)

    def test_incoming_death_waits_for_safety_and_is_not_echoed(self) -> None:
        machine = cl.DeathLinkMachine()
        self.tick(machine)
        machine.receive()
        self.assertFalse(self.tick(machine, in_battle=True, battle_hp=(5,), safe=False).kill)
        self.assertTrue(self.tick(machine).kill)
        self.assertFalse(self.tick(machine, save_alive=False).send)
        self.tick(machine, save_alive=True)
        self.assertTrue(self.tick(machine, save_alive=False).send)

    def test_disabled_drops_incoming_deaths(self) -> None:
        machine = cl.DeathLinkMachine()
        machine.receive()
        self.assertFalse(self.tick(machine, enabled=False).kill)
        self.assertFalse(self.tick(machine).kill)


class TestSeedBinding(unittest.TestCase):
    def test_mismatch_is_reported(self) -> None:
        self.assertIsNone(cl.seed_binding_problem(None, "seedA", "Ash"))
        self.assertIsNone(cl.seed_binding_problem({"seed": "seedA", "slot": "Ash"}, "seedA", "Ash"))
        self.assertIn("/rebind", cl.seed_binding_problem({"seed": "seedA", "slot": "Ash"}, "seedB", "Ash"))
        self.assertIsNotNone(cl.seed_binding_problem({"seed": "seedA", "slot": "Ash"}, "seedA", "Gary"))


class TestRuntimeProbes(unittest.TestCase):
    def _game(self, in_battle: bool, species: tuple[int, ...], hp: tuple[int, ...]) -> FakeTransport:
        probes = gs.probes_for(1, "1.2")
        memory = FakeTransport()
        heap = memory.map(HEAP, bytes(0x10000))
        status = probes.battle_status_va - HEAP
        struct.pack_into("<I", heap, status, probes.battle_status_value if in_battle else 0)
        heap[status + probes.battle_substatus_offset] = probes.battle_substatus_value
        table = probes.battle_party_table_va - HEAP
        for slot, (dex, value) in enumerate(zip(species, hp)):
            record = 0x8000 + slot * 0x100
            struct.pack_into("<I", heap, table + slot * 4, HEAP + record)
            struct.pack_into("<HHH", heap, record + probes.battle_species_offset, dex, value, value + 20)
        return memory

    def test_reads_battle_party_hp(self) -> None:
        state = gs.read_runtime_state(self._game(True, (25, 6), (0, 3)), gs.probes_for(1, None))
        self.assertTrue(state.in_battle)
        self.assertEqual(state.battle_party_hp, (0, 3))

    def test_out_of_battle_and_garbage(self) -> None:
        probes = gs.probes_for(1, "1.0")
        self.assertFalse(gs.read_runtime_state(self._game(False, (25,), (1,)), probes).in_battle)
        self.assertIsNone(gs.read_runtime_state(self._game(True, (999,), (1,)), probes).battle_party_hp)
        inexact = self._game(True, (25,), (1,))
        inexact.exact = False
        self.assertIsNone(gs.read_runtime_state(inexact, probes).in_battle)

    def test_revision_fingerprint(self) -> None:
        revision = ROM_PROFILES["ultra_moon"].revisions[0]
        memory = FakeTransport()
        code = memory.map(mb.PROCESS_IMAGE_VA, bytes(0x40_0000))
        code[revision.remove_outlines_offset:revision.remove_outlines_offset + 4] = REMOVE_OUTLINES_PATCHED
        for offset, original in zip(revision.instant_text_offsets, INSTANT_TEXT_ORIGINAL):
            code[offset:offset + 4] = original
        self.assertEqual(gs.detect_revision(memory, 1), "1.0")
        self.assertIsNone(gs.detect_revision(FakeTransport(), 1))


class TestClientSaveAccess(unittest.TestCase):
    def _ctx(self, **extra) -> SimpleNamespace:
        values = dict(save_va_override=None, last_save_va=None, warned=set(),
                      warn_once=lambda key, message: None)
        values.update(extra)
        return SimpleNamespace(**values)

    def test_finds_the_save_near_the_version_hint(self) -> None:
        memory = FakeTransport()
        start = gs.SAVE_VA_HINTS[0] - gs.SAVE_HINT_WINDOW
        region = memory.map(start, bytes(2 * gs.SAVE_HINT_WINDOW))
        offset = 0x12340
        region[offset:offset + cl.MISC_OFFSET + cl.MISC_LENGTH] = _empty_save()
        self.assertEqual(client._find_saves(self._ctx(), memory), [start + offset])

    def test_bag_delivery_is_verified_and_reapplied_after_a_revert(self) -> None:
        item_id = next(i for i in sorted(catalog.ITEM_ID_TO_NAME)
                       if (catalog.item_grant(i) or ("",))[0] == "bag")
        _, pouch, game_item, _ = catalog.item_grant(item_id)
        memory = FakeTransport()
        save_va = HEAP + 0x1000
        save = memory.map(save_va, _empty_save())
        save_memory = client.SaveMemory(memory, save_va)
        ctx = self._ctx(memory=save_memory, slot=1, items_received=[NetworkItem(item_id, 1, 2, 0)])
        delivery = client._start_delivery(ctx, 0, _snapshot(save), set())
        slot_va = cl.MYITEM_OFFSET + cl.POUCHES[pouch].offset
        self.assertEqual(cl.decode_slot(struct.unpack_from("<I", save, slot_va)[0])[:2], (game_item, 1))
        self.assertTrue(delivery.verify())
        save[slot_va:slot_va + 4] = bytes(4)  # the game wrote back an older bag
        tracker = cl.DeliveryTracker(confirm_ticks=1)
        tracker.add(delivery)
        self.assertIsNone(tracker.tick(safe=True))
        self.assertEqual(cl.decode_slot(struct.unpack_from("<I", save, slot_va)[0])[:2], (game_item, 1))
        self.assertEqual(tracker.tick(safe=True), 1)

    def test_deliveries_are_recorded_in_the_event_log(self) -> None:
        import json
        import tempfile
        from pathlib import Path

        from .. import client_events as ce

        item_id = next(i for i in sorted(catalog.ITEM_ID_TO_NAME)
                       if (catalog.item_grant(i) or ("",))[0] == "bag")
        memory = FakeTransport()
        save = memory.map(HEAP, _empty_save())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.jsonl"
            events = ce.EventLog(path)
            ctx = self._ctx(memory=client.SaveMemory(memory, HEAP), slot=1, slot_data={}, items_written=0,
                            items_received=[NetworkItem(item_id, 1, 2, 0)], delivery=cl.DeliveryTracker(),
                            events=events, update_state=lambda **changes: None)
            client._deliver_items(ctx, _snapshot(save), cl.GateDecision(True, "overworld"))
            events.close()
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(r["event"], r["index"], r["gate"]) for r in records], [("item_written", 0, "overworld")])

    def test_read_only_transport_queues_items(self) -> None:
        memory = FakeTransport(writable=False)
        memory.map(HEAP, _empty_save())
        self.assertFalse(client.SaveMemory(memory, HEAP).writable)
