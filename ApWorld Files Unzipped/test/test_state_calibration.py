import tempfile
import unittest
from pathlib import Path

from .. import state_calibration as sc
from .memory_fakes import FakeTransport

START = sc.DEFAULT_START
SIZE = 2 * sc.BLOCK
MENU = START + 0x1234       # byte that is 0 in the field and 7 while the menu is open
TIMER = START + 0x2000      # changes every frame
NOISE = START + 0x1_0040    # differs between the two menu samples only by chance


class _Game:
    def __init__(self) -> None:
        self.memory = FakeTransport()
        self.ram = self.memory.map(START, bytes(SIZE))
        self.frame = 0

    def step(self, menu: bool = False) -> sc.Snapshot:
        self.frame += 1
        self.ram[TIMER - START] = self.frame & 0xFF
        self.ram[MENU - START] = 7 if menu else 0
        return sc.capture(self.memory, START, SIZE)


def _calibrated(game: _Game) -> sc.StateCalibration:
    calibration = sc.StateCalibration(START, SIZE)
    calibration.add_sample("overworld", game.step())
    calibration.add_sample("overworld", game.step())
    calibration.add_sample("menu", game.step(menu=True))
    calibration.add_sample("menu", game.step(menu=True))
    return calibration


class TestStateCalibration(unittest.TestCase):
    def test_busy_label_needs_overworld_samples_first(self) -> None:
        game = _Game()
        calibration = sc.StateCalibration(START, SIZE)
        with self.assertRaises(sc.CalibrationError):
            calibration.add_sample("menu", game.step(menu=True))
        calibration.add_sample("overworld", game.step())
        with self.assertRaises(sc.CalibrationError):
            calibration.add_sample("menu", game.step(menu=True))
        with self.assertRaises(sc.CalibrationError):
            calibration.add_sample("battle", game.step())

    def test_learns_the_menu_byte_and_ignores_the_frame_timer(self) -> None:
        game = _Game()
        calibration = _calibrated(game)
        self.assertEqual([p.address for p in calibration.probes["menu"]], [MENU])
        self.assertTrue(calibration.probes["menu"][0].consistent)
        game.step(menu=True)
        reading = calibration.classify(game.memory)
        self.assertEqual((reading.busy, reading.active), (True, ("menu",)))
        game.step()
        self.assertEqual(calibration.classify(game.memory).busy, False)

    def test_one_label_sample_is_not_enough(self) -> None:
        game = _Game()
        calibration = sc.StateCalibration(START, SIZE)
        calibration.add_sample("overworld", game.step())
        calibration.add_sample("overworld", game.step())
        line = calibration.add_sample("menu", game.step(menu=True))
        self.assertIn("1 more", line)
        self.assertFalse(calibration.ready)
        self.assertIsNone(calibration.classify(game.memory).busy)

    def test_later_overworld_sample_prunes_a_misfiring_probe(self) -> None:
        game = _Game()
        game.ram[NOISE - START] = 1
        calibration = sc.StateCalibration(START, SIZE)
        calibration.add_sample("overworld", game.step())
        calibration.add_sample("overworld", game.step())
        game.ram[NOISE - START] = 9
        calibration.add_sample("menu", game.step(menu=True))
        calibration.add_sample("menu", game.step(menu=True))
        self.assertIn(NOISE, [p.address for p in calibration.probes["menu"]])
        calibration.add_sample("overworld", game.step())  # NOISE stays 9 in the field
        self.assertEqual([p.address for p in calibration.probes["menu"]], [MENU])

    def test_probe_count_is_capped_and_spread(self) -> None:
        game = _Game()
        calibration = sc.StateCalibration(START, SIZE)
        calibration.add_sample("overworld", game.step())
        calibration.add_sample("overworld", game.step())
        for _ in range(2):
            game.ram[0x8000:0x8400] = b"\x05" * 0x400  # a big busy-only buffer
            calibration.add_sample("cutscene", game.step())
        probes = calibration.probes["cutscene"]
        self.assertLessEqual(len(probes), sc.MAX_PROBES)
        groups = [p.address // sc.SUB_BLOCK for p in probes]
        self.assertTrue(all(groups.count(g) <= sc.PROBES_PER_GROUP for g in groups))

    def test_unreadable_window_and_probes(self) -> None:
        empty = FakeTransport()
        snapshot = sc.capture(empty, START, SIZE)
        self.assertEqual(snapshot, [None, None])
        with self.assertRaises(sc.CalibrationError):
            sc.StateCalibration(START, SIZE).add_sample("overworld", snapshot)
        calibration = _calibrated(_Game())
        self.assertIsNone(calibration.classify(empty).busy)

    def test_store_round_trip(self) -> None:
        game = _Game()
        calibration = _calibrated(game)
        with tempfile.TemporaryDirectory() as directory:
            store = sc.CalibrationStore(Path(directory) / "cal.json")
            key = sc.store_key("ultra_moon", "1.0")
            store.save(key, calibration)
            self.assertIsNone(store.load(sc.store_key("ultra_moon", "1.2")))
            loaded = store.load(key)
            self.assertEqual(loaded.probes, calibration.probes)
            game.step(menu=True)
            self.assertTrue(loaded.classify(game.memory).busy)
            store.save(key, None)
            self.assertIsNone(store.load(key))

    def test_client_takes_samples_and_persists_the_result(self) -> None:
        import asyncio
        from types import SimpleNamespace

        from .. import usum_memory_client as client

        game = _Game()
        with tempfile.TemporaryDirectory() as directory:
            ctx = SimpleNamespace(calibration=sc.StateCalibration(START, SIZE), transport=game.memory,
                                  calibration_key="ultra_moon:1.0", calibration_request=None,
                                  calibration_store=sc.CalibrationStore(Path(directory) / "cal.json"),
                                  events=client.ce.EventLog(None))
            for label in ("overworld", "overworld", "menu", "menu"):
                game.step(menu=label == "menu")
                ctx.calibration_request = label
                asyncio.run(client._take_calibration_sample(ctx))
                self.assertIsNone(ctx.calibration_request)
            self.assertEqual([p.address for p in ctx.calibration_store.load("ultra_moon:1.0").probes["menu"]],
                             [MENU])
