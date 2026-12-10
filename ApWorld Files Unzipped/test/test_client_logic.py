import struct
import unittest

from .. import catalog
from .. import client_logic as cl


def _empty_save() -> bytearray:
    save = bytearray(cl.MISC_OFFSET + cl.MISC_LENGTH)
    struct.pack_into("<I", save, cl.ZUKAN_OFFSET, cl.ZUKAN_MAGIC)
    save[cl.MYSTATUS_OFFSET + cl.MYSTATUS_GAME] = cl.GAME_BYTE_UM
    struct.pack_into("<I", save, cl.MYSTATUS_OFFSET, 0x1234_5678)
    save[cl.MYSTATUS_OFFSET + cl.MYSTATUS_OT:cl.MYSTATUS_OFFSET + cl.MYSTATUS_OT + 6] = "Ash".encode("utf-16-le")
    return save


def _snapshot(save: bytes) -> cl.SaveSnapshot:
    return cl.SaveSnapshot(
        bytes(save[cl.EVENTWORK_OFFSET:cl.EVENTWORK_OFFSET + cl.EVENTWORK_LENGTH]),
        bytes(save[cl.ZUKAN_OFFSET:cl.ZUKAN_OFFSET + cl.ZUKAN_LENGTH]),
        bytes(save[cl.MISC_OFFSET:cl.MISC_OFFSET + cl.MISC_LENGTH]),
    )


def _set_flag(save: bytearray, flag: int) -> None:
    save[cl.EVENTWORK_OFFSET + cl.FLAG_BYTES_OFFSET + flag // 8] |= 1 << (flag % 8)


class TestTriggers(unittest.TestCase):
    def test_every_catalog_location_has_an_evaluable_trigger(self) -> None:
        snapshot = _snapshot(_empty_save())
        for location_id in catalog.LOCATION_ID_TO_NAME:
            trigger = catalog.location_trigger(location_id)
            self.assertIsNotNone(trigger, location_id)
            self.assertFalse(cl.trigger_met(snapshot, trigger), catalog.LOCATION_ID_TO_NAME[location_id])

    def test_trigger_kinds_read_the_right_bits(self) -> None:
        save = _empty_save()
        pickup = catalog.PICKUPS[0]
        _set_flag(save, pickup.flag)
        struct.pack_into("<H", save, cl.EVENTWORK_OFFSET + catalog.STORY_WORK * 2, 700)
        struct.pack_into("<I", save, cl.MISC_OFFSET + cl.MISC_STAMPS, 1 << (4 + 2))
        save[cl.ZUKAN_OFFSET + cl.ZUKAN_CAUGHT_OFFSET] |= 1 << 0          # Bulbasaur caught
        save[cl.ZUKAN_OFFSET + cl.ZUKAN_SEEN_OFFSET + 2 * cl.ZUKAN_SEEN_REGION] |= 1 << 3  # Charmander seen (region 2)
        snapshot = _snapshot(save)

        names = catalog.LOCATION_NAME_TO_ID
        met = set(cl.newly_checked(snapshot, catalog.LOCATION_ID_TO_NAME, catalog.location_trigger))
        self.assertIn(pickup.location_id, met)
        self.assertIn(names["Wela Volcano Park - Gift from Kiawe"], met)          # story 700
        self.assertNotIn(names["Hano Grand Resort - Battle Plumeria"], met)       # story 830
        self.assertIn(names["Ruins of Life - Olivia's Grand Trial"], met)        # stamp 2
        self.assertNotIn(names["Iki Town - Hala's Grand Trial"], met)            # stamp 1
        self.assertIn(catalog.DEX_CAUGHT_OFFSET + 1, met)
        self.assertIn(catalog.DEX_SEEN_OFFSET + 4, met)
        self.assertNotIn(catalog.DEX_SEEN_OFFSET + 1, met)

    def test_goal_triggers(self) -> None:
        save = _empty_save()
        _set_flag(save, catalog.CHAMPION_FLAG)
        struct.pack_into("<I", save, cl.MISC_OFFSET + cl.MISC_STAMPS, 1 << (4 + catalog.BATTLE_TREE_STAMPS[1]))
        snapshot = _snapshot(save)
        self.assertTrue(cl.trigger_met(snapshot, catalog.goal_trigger("champion")))
        self.assertTrue(cl.trigger_met(snapshot, catalog.goal_trigger("battle_tree")))
        self.assertFalse(cl.trigger_met(snapshot, catalog.goal_trigger("necrozma")))


class TestBag(unittest.TestCase):
    def test_grant_stacks_then_fills_empty_slot(self) -> None:
        pouch = cl.POUCHES["items"]
        raw = bytearray(pouch.slots * 4)
        struct.pack_into("<I", raw, 0, cl.encode_slot(50, 998, free_space=3, is_new=False))
        slot, value = cl.plan_grant(bytes(raw), pouch, 50, 5)
        self.assertEqual((slot, cl.decode_slot(value)[:3]), (0, (50, 999, 3)))
        slot, value = cl.plan_grant(bytes(raw), pouch, 24, 1)
        self.assertEqual((slot, cl.decode_slot(value)[:2]), (1, (24, 1)))

    def test_full_pouch_defers(self) -> None:
        pouch = cl.POUCHES["z_crystals"]
        raw = b"".join(struct.pack("<I", cl.encode_slot(807 + i, 1)) for i in range(pouch.slots))
        self.assertIsNone(cl.plan_grant(raw, pouch, 1, 1))

    def test_every_bag_grant_targets_a_known_pouch(self) -> None:
        for item_id in catalog.ITEM_ID_TO_NAME:
            grant = catalog.item_grant(item_id)
            self.assertIsNotNone(grant, catalog.ITEM_ID_TO_NAME[item_id])
            if grant[0] == "bag":
                self.assertIn(grant[1], cl.POUCHES)
            elif grant[0] == "trap_status":
                self.assertIn(grant[1], cl.STATUS_BITS)


class TestIdentityAndDiscovery(unittest.TestCase):
    def test_version_and_binding(self) -> None:
        trainer = cl.read_trainer(bytes(_empty_save()[cl.MYSTATUS_OFFSET:cl.MYSTATUS_OFFSET + cl.MYSTATUS_LENGTH]))
        self.assertEqual((trainer.id32, trainer.name, trainer.game), (0x1234_5678, "Ash", cl.GAME_BYTE_UM))
        self.assertIsNone(cl.version_problem(trainer, {"game_version": 1}))
        self.assertIsNotNone(cl.version_problem(trainer, {"game_version": 0}))
        self.assertIsNone(cl.binding_problem(trainer, None))
        self.assertIsNone(cl.binding_problem(trainer, trainer.binding()))
        self.assertIsNotNone(cl.binding_problem(trainer, {"id32": 1, "name": "Ash"}))

    def test_scan_finds_only_plausible_saves(self) -> None:
        save = _empty_save()
        decoy = bytearray(save)
        decoy[cl.MYSTATUS_OFFSET + cl.MYSTATUS_GAME] = 30  # Sun/Moon, not USUM
        fcram = bytes(0x100) + bytes(save) + bytes(0x40) + bytes(decoy)
        self.assertEqual(cl.candidate_save_offsets(fcram), [0x100])

    def test_party_crypt_round_trips(self) -> None:
        data = bytes(range(cl.PK7_STATS_LENGTH))
        encrypted = cl.crypt_party_stats(data, 0xDEADBEEF)
        self.assertNotEqual(encrypted, data)
        self.assertEqual(cl.crypt_party_stats(encrypted, 0xDEADBEEF), data)


if __name__ == "__main__":
    unittest.main()
