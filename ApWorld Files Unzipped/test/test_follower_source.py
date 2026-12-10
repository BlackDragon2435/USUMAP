"""Keeps follower_plugin_src/include/offsets.hpp in sync with the Python tables.

The C++ plugin cannot import Python, so its copies of the save layout, the
executable fingerprints and the battle probe are checked here. The source tree
is not shipped inside USUM.apworld; these tests skip unless it can be found
(scripts/build_apworld.py sets USUMAP_FOLLOWER_SRC).
"""
import os
from pathlib import Path
import re
import unittest

from .. import client_logic, game_state, rom_profiles, shiny_patcher


def _find_source() -> Path | None:
    configured = os.environ.get("USUMAP_FOLLOWER_SRC")
    candidates = [Path(configured)] if configured else []
    candidates += [parent / "follower_plugin_src" for parent in Path(__file__).resolve().parents]
    for candidate in candidates:
        if (candidate / "include" / "offsets.hpp").is_file():
            return candidate
    return None


SOURCE = _find_source()


def _int(text: str) -> int:
    return int(text.rstrip("uUlL"), 0)


@unittest.skipIf(SOURCE is None, "follower_plugin_src not found (set USUMAP_FOLLOWER_SRC)")
class TestOffsetsHeaderSync(unittest.TestCase):
    header: str

    @classmethod
    def setUpClass(cls) -> None:
        assert SOURCE is not None
        cls.header = (SOURCE / "include" / "offsets.hpp").read_text(encoding="utf-8")

    def constant(self, name: str) -> int:
        match = re.search(rf"constexpr\s+\w+\s+{name}\s*=\s*([0-9A-Fa-fxX]+[uUlL]*)\s*;", self.header)
        self.assertIsNotNone(match, f"{name} missing from offsets.hpp")
        return _int(match.group(1))

    def words(self, name: str) -> list[int]:
        match = re.search(rf"constexpr\s+uint32_t\s+{name}\[2\]\s*=\s*\{{([^}}]*)\}}", self.header)
        self.assertIsNotNone(match, f"{name} missing from offsets.hpp")
        return [_int(word.strip()) for word in match.group(1).split(",")]

    def test_title_ids(self) -> None:
        self.assertEqual(self.constant("kTitleUltraSun"), int(rom_profiles.TITLE_ID_ULTRA_SUN, 16))
        self.assertEqual(self.constant("kTitleUltraMoon"), int(rom_profiles.TITLE_ID_ULTRA_MOON, 16))

    def test_save_layout(self) -> None:
        expected = {
            "kMyStatus": client_logic.MYSTATUS_OFFSET,
            "kMyStatusGame": client_logic.MYSTATUS_GAME,
            "kParty": client_logic.PARTY_OFFSET,
            "kPartyRecord": client_logic.PARTY_RECORD,
            "kPartySlots": client_logic.PARTY_SLOTS,
            "kZukan": client_logic.ZUKAN_OFFSET,
            "kZukanMagic": client_logic.ZUKAN_MAGIC,
            "kMisc": client_logic.MISC_OFFSET,
            "kMiscMoney": client_logic.MISC_MONEY,
            "kMoneyMax": client_logic.MONEY_MAX,
            "kGameByteUltraSun": client_logic.GAME_BYTE_US,
            "kGameByteUltraMoon": client_logic.GAME_BYTE_UM,
            "kVaHint": game_state.SAVE_VA_HINTS[0],
        }
        for name, value in expected.items():
            with self.subTest(name=name):
                self.assertEqual(self.constant(name), value)
        # C++ spells the count byte as kParty + record * slots (absolute in the save).
        self.assertIn("kPartyCount = kParty + kPartyRecord * kPartySlots", self.header)
        self.assertEqual(client_logic.PARTY_COUNT, client_logic.PARTY_RECORD * client_logic.PARTY_SLOTS)

    def test_instruction_words(self) -> None:
        def le(blob: bytes) -> int:
            return int.from_bytes(blob, "little")

        self.assertEqual(self.words("kInstantTextOriginal"), [le(b) for b in shiny_patcher.INSTANT_TEXT_ORIGINAL])
        self.assertEqual(self.words("kInstantTextPatched"), [le(b) for b in shiny_patcher.INSTANT_TEXT_PATCHED])
        self.assertEqual(self.constant("kRemoveOutlinesOriginal"), le(shiny_patcher.REMOVE_OUTLINES_ORIGINAL))
        self.assertEqual(self.constant("kRemoveOutlinesPatched"), le(shiny_patcher.REMOVE_OUTLINES_PATCHED))

    def test_revision_fingerprints(self) -> None:
        rows = re.findall(
            r"\{Game::(UltraSun|UltraMoon),\s*\"([\d.]+)\",\s*\{\{(\w+),\s*(\w+)\},\s*(\w+)\},\s*(\w+),\s*(\w+)\}",
            self.header,
        )
        found = {
            ("ultra_sun" if game == "UltraSun" else "ultra_moon", version): ((_int(a), _int(b)), _int(outline))
            for game, version, a, b, outline, _probe, _hooks in rows
        }
        expected = {
            (game, revision.version): (revision.instant_text_offsets, revision.remove_outlines_offset)
            for game, profile in rom_profiles.ROM_PROFILES.items()
            for revision in profile.revisions
        }
        self.assertEqual(found, expected)
        self.assertEqual(len(rows), len(expected))
        # No row may claim engine hooks until they are reverse engineered.
        self.assertEqual({row[6] for row in rows}, {"kHooksUnknown"})
        self.assertRegex(self.header, r"kHooksUnknown\s*=\s*\{0, 0, 0, 0, 0, 0, 0, 0, false\}")

    def test_battle_probe(self) -> None:
        match = re.search(r"kBattleProbeAlolanV12\s*=\s*\{([^}]*\{[^}]*\}[^}]*)\}", self.header)
        self.assertIsNotNone(match)
        tokens = [token for token in re.split(r"[\s,{}]+", match.group(1)) if token]
        values = [_int(token) for token in tokens[:-1]]
        self.assertEqual(tokens[-1], "false")
        for key, probe in game_state.RUNTIME_PROBES.items():
            with self.subTest(key=key):
                self.assertEqual(values, [
                    probe.battle_status_va, probe.battle_status_value, probe.battle_substatus_offset,
                    probe.battle_substatus_value, probe.battle_party_table_va, probe.battle_species_offset,
                    *probe.battle_hp_offsets,
                ])
                self.assertFalse(probe.verified)


if __name__ == "__main__":
    unittest.main()
