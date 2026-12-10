"""
game_state.py
=============
Versioned RAM probes for live game state (battle detection, battle party HP)
and the executable-revision fingerprint used to pick them.

Sources and verification status
-------------------------------
* Battle flag, battle party table, battle Pokemon field offsets:
  AlolanCTRPluginFramework (biometrix76, GPL-3.0) Sources/Helpers.cpp
  (`IfInBattle`, `SetBattleOffset`) and Sources/Codes.cpp (`GetBattleParty`,
  `UpdateHealthAndMana`). That plugin only supports update v1.2 (title
  versions 2080/2112) and uses the *same* values for Sun/Moon and Ultra
  Sun/Ultra Moon, which suggests they are fixed linear-heap structures rather
  than code addresses - but they have NOT been checked on v1.0 or v1.1, or by
  this project on any revision. `verified=False` everywhere; use the client's
  /state command in and out of battle to confirm them.
* Revision fingerprint: the guarded QoL instruction sites from rom_profiles /
  shiny_patcher (code.bin offset + 0x00100000 = process VA), which this
  project checked on Ultra Moon v1.0. Either the clean or our patched
  instruction is accepted.

Nothing here writes memory.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

try:
    from .memory_bridge import PROCESS_IMAGE_VA, MemoryTransport, TransportError
    from .rom_profiles import ROM_PROFILES
    from .shiny_patcher import (
        INSTANT_TEXT_ORIGINAL,
        INSTANT_TEXT_PATCHED,
        REMOVE_OUTLINES_ORIGINAL,
        REMOVE_OUTLINES_PATCHED,
    )
except ImportError:  # imported as a plain module from the world folder
    from memory_bridge import PROCESS_IMAGE_VA, MemoryTransport, TransportError  # type: ignore[no-redef]
    from rom_profiles import ROM_PROFILES  # type: ignore[no-redef]
    from shiny_patcher import (  # type: ignore[no-redef]
        INSTANT_TEXT_ORIGINAL,
        INSTANT_TEXT_PATCHED,
        REMOVE_OUTLINES_ORIGINAL,
        REMOVE_OUTLINES_PATCHED,
    )

SPECIES_MAX = 807
BATTLE_PARTY_SLOTS = 6


@dataclass(frozen=True)
class RuntimeProbes:
    battle_status_va: int
    battle_status_value: int
    battle_substatus_offset: int
    battle_substatus_value: int
    # Six u32 pointers to the player's battle Pokemon.
    battle_party_table_va: int
    battle_species_offset: int
    # Two u16 HP fields (one is current, one is max - the plugin writes both);
    # the smaller one is treated as current HP.
    battle_hp_offsets: tuple[int, int]
    source: str
    verified: bool = False


_ALOLAN_CTRPF_V12 = RuntimeProbes(
    battle_status_va=0x3000_0158,
    battle_status_value=0x0004_0001,
    battle_substatus_offset=0x28,
    battle_substatus_value=3,
    battle_party_table_va=0x3000_0484,
    battle_species_offset=0x0C,
    battle_hp_offsets=(0x0E, 0x10),
    source="AlolanCTRPluginFramework Helpers.cpp/Codes.cpp (v1.2)",
)

# (game_version, executable revision) -> probes. v1.0/v1.1 borrow the v1.2
# values (see module docstring); keep them as separate rows so a verified
# per-revision value can replace one without touching the others.
RUNTIME_PROBES: dict[tuple[str, str], RuntimeProbes] = {
    (game, revision): _ALOLAN_CTRPF_V12
    for game in ("ultra_sun", "ultra_moon")
    for revision in ("1.0", "1.1", "1.2")
}

# Revision the probe values were sourced from (everything else is borrowed).
PROBE_SOURCE_REVISION = "1.2"

# slot_data "game_version" (options.GameVersion) -> ROM_PROFILES key.
GAME_KEYS = {0: "ultra_sun", 1: "ultra_moon"}

# Where the save buffer is looked for before a full linear-heap scan (which is
# slow over RPC v1 and very slow over GDB). Unverified hint derived from
# AlolanCTRPF's v1.2 trainer-ID address (0x33012818) minus MyStatus (0x1400);
# the client also remembers the last VA it found.
SAVE_VA_HINTS = (0x3301_1418,)
SAVE_HINT_WINDOW = 0x0010_0000


def game_key(game_version: object) -> Optional[str]:
    if isinstance(game_version, str):
        return game_version if game_version in ROM_PROFILES else None
    return GAME_KEYS.get(game_version)  # type: ignore[arg-type]


def probes_for(game_version: object, revision: Optional[str]) -> Optional[RuntimeProbes]:
    """Probes for the game; an undetected revision borrows the source revision's values."""
    key = game_key(game_version)
    if key is None:
        return None
    return RUNTIME_PROBES.get((key, revision or PROBE_SOURCE_REVISION))


def detect_revision(transport: MemoryTransport, game_version: object) -> Optional[str]:
    """
    Executable revision of the running game, or None if the process image is
    unreadable (process transport) or no single revision matches.
    """
    profile = ROM_PROFILES.get(game_key(game_version) or "")
    if profile is None or not transport.can_read(PROCESS_IMAGE_VA, 4):
        return None
    matches = []
    for revision in profile.revisions:
        try:
            outline = transport.read(PROCESS_IMAGE_VA + revision.remove_outlines_offset, 4)
            text = [transport.read(PROCESS_IMAGE_VA + offset, 4) for offset in revision.instant_text_offsets]
        except TransportError:
            return None
        if outline not in (REMOVE_OUTLINES_ORIGINAL, REMOVE_OUTLINES_PATCHED):
            continue
        if all(t in (clean, patched)
               for t, clean, patched in zip(text, INSTANT_TEXT_ORIGINAL, INSTANT_TEXT_PATCHED)):
            matches.append(revision.version)
    return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True)
class RuntimeState:
    """`None` means "unknown" (probe unavailable or unreadable)."""
    in_battle: Optional[bool]
    battle_party_hp: Optional[tuple[int, ...]]
    detail: str = ""


def read_runtime_state(transport: Optional[MemoryTransport], probes: Optional[RuntimeProbes]) -> RuntimeState:
    if transport is None or probes is None:
        return RuntimeState(None, None, "no battle probes for this game revision")
    if not transport.addresses_exact:
        return RuntimeState(None, None, "emulator memory not calibrated (enable the RPC server once)")
    try:
        status = transport.read_u32(probes.battle_status_va)
        sub = transport.read(probes.battle_status_va + probes.battle_substatus_offset, 1)[0]
    except TransportError as exc:
        return RuntimeState(None, None, str(exc))
    in_battle = status == probes.battle_status_value and sub == probes.battle_substatus_value
    detail = f"status={status:#010x} sub={sub}"
    if not in_battle:
        return RuntimeState(False, None, detail)
    return RuntimeState(True, _battle_party_hp(transport, probes), detail)


def _battle_party_hp(transport: MemoryTransport, probes: RuntimeProbes) -> Optional[tuple[int, ...]]:
    """Current HP of each occupied player battle slot; None if anything looks off."""
    try:
        table = transport.read(probes.battle_party_table_va, 4 * BATTLE_PARTY_SLOTS)
    except TransportError:
        return None
    hp_values = []
    for slot in range(BATTLE_PARTY_SLOTS):
        pointer = int.from_bytes(table[slot * 4:slot * 4 + 4], "little")
        if pointer == 0:
            continue
        span = max(probes.battle_hp_offsets) + 2
        if not transport.can_read(pointer, span):
            return None
        try:
            record = transport.read(pointer, span)
        except TransportError:
            return None
        species = int.from_bytes(record[probes.battle_species_offset:probes.battle_species_offset + 2], "little")
        if species == 0:
            continue
        if species > SPECIES_MAX:
            return None
        hp_values.append(min(int.from_bytes(record[o:o + 2], "little") for o in probes.battle_hp_offsets))
    return tuple(hp_values) if hp_values else None
