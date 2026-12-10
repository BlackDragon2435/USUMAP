# How USUMAP Works

This page explains what each part of USUMAP does and how the parts fit together. Players don't need any of it; the
[setup guide](../ApWorld%20Files%20Unzipped/docs/setup_en.md) is enough to play.

## The big picture

```mermaid
flowchart LR
    Y[Player YAML] --> G[Archipelago Generate<br/>USUM.apworld]
    G -->|AP_seed.zip| W[archipelago.gg room<br/>or local host]
    W -->|Download Patch File| P[.apusum patch]
    R[(Your clean<br/>USUM game file)] --> T[USUM Patcher]
    P --> T
    T -->|LayeredFS mod<br/>+ follower plugin<br/>+ CPU clock| E[Azahar / Luma3DS]
    E <-->|RAM reads/writes| C[USUM Client]
    C <-->|items, checks, DeathLink| W
```

1. **Generate** (`__init__.py`, `options.py`, `regions.py`, `rules.py`, `locations.py`, `items.py`). Archipelago
   builds the item placement for everyone. USUMAP never touches game files here; it only records *what* should change.
2. **Patch file** (`rom.py`, `patch_container.py`). Each USUM player gets one `AP_<seed>_P<slot>_<name>.apusum`. It is
   a standard Archipelago *player container*: a small zip with `archipelago.json` (game, slot, server) and
   `usum_patch.json` (seed, options, item placements, in-game item labels). Because it's a proper container,
   archipelago.gg shows a **Download Patch File** link for it and fills in the room's server address.
3. **Patcher** (`usum_patcher.py`, `patch_jobs.py`, the `*_randomizer.py` modules). Reads the player's own clean game
   file (read-only, through `pyctr`), applies every randomizer job, and writes a **LayeredFS** mod: replacement files
   that the emulator or Luma3DS loads *instead of* the originals. The game file itself is never modified. It then
   installs the mod straight into the emulator (`emulator_install.py`) and, optionally, raises the emulated CPU clock.
4. **Client** (`usum_memory_client.py` + helpers). While you play, it reads the game's memory to spot checks you
   completed and writes items you receive into your save data in RAM.

## The world (logic)

- **Regions**: Melemele, Akala, Ula'ula and Poni islands; Aether Paradise; Ultra Space / Ultra Megalopolis; Mount
  Lanakila; the Pokémon League; postgame areas.
- **Progression**: the seven Ride Pager abilities. Each story stage requires every ride the vanilla story requires up
  to that point, so logic is never looser than the real game. Ride-gated pockets (Lapras/Sharpedo water, Machamp
  boulders, Mudsdale rocks, Stoutland items, Charizard flights) add their own requirements.
- **Checks**: overworld Poké Balls, hidden items, NPC gifts, trial and Kahuna rewards, static encounters, story events,
  and optionally Totem Stickers and Dexsanity (caught and/or seen).
- **Goals**: `champion`, `necrozma`, `rainbow_rocket`, `battle_tree`.
- `catalog.py` is the single source of truth for every item and location ID, event flag and pickup.

### Options

Options are grouped the same way on the website (`OPTION_GROUPS` in `options.py`). Several older yes/no options were
folded into clearer multiple-choice options in v1.6:

| Old options | Now |
| --- | --- |
| `randomize_trainers` + `trainer_bst_matching` | `randomize_trainers: vanilla / randomized / similar_strength` |
| `randomize_totems` + `randomize_totem_allies` | `randomize_totems: vanilla / totems_only / totems_and_allies` |
| `randomize_abilities` + `ban_wonder_guard` | `randomize_abilities: vanilla / randomized / randomized_with_wonder_guard` |
| `randomize_evolutions` + `allow_legendary_evolutions` | `randomize_evolutions: vanilla / randomized / randomized_with_legendaries` |
| `dexsanity` + `seen_dexsanity` | `dexsanity: off / caught / seen / both` |
| `custom_starters: [1, 4, 7]` | `custom_starters: [Bulbasaur, Charmander, Squirtle]` (numbers still work) |

Inside the patch file the patcher still uses the old flat fields (`PatchConfig` in `patch_jobs.py`), so patch files
made by older versions patch exactly as before.

## The patcher

The patcher runs a list of independent jobs, each owning specific files inside the game's `romfs`:

| Job | What it changes |
| --- | --- |
| Starters (`randomize_starters.py`, `starter_cutscene.py`, `script_patcher.py`) | the three gift Pokémon, selection text in all 10 languages, Kukui's Route 1 lines and the 3D models in the starter cutscene |
| Wild / static / gifts / totems (`randomize_encounters.py`, `static_randomizer.py`, `totem_randomizer.py`) | encounter tables, legendaries, gift Pokémon, Totem Pokémon |
| Trainers (`trainer_randomizer.py`) | trainer teams, moves and level scaling |
| Pokémon data (`personal_randomizer.py`, `learnset_randomizer.py`, `evolution_randomizer.py`, `mega_randomizer.py`) | types, stats, abilities, TM compatibility, level-up moves, evolutions, Mega Evolutions |
| Items (`randomize_overworld_items.py`, `field_item_placements.py`, `item_labels.py`) | which item every field pickup gives, and the name shown for multiworld items |
| Shops, music, shiny odds, QoL (`shop_randomizer.py`, `bgm_randomizer.py`, `shiny_patcher.py`) | Poké Mart stock, BGM, small executable patches |

Game data lives in **GARC** archives. `garc_lib.py` unpacks, edits and repacks them; each repacked archive is
decompressed again and compared with the intended contents before it is written. Executable patches check the
original instruction bytes first, so a wrong game revision is rejected instead of corrupted. Only archives that a job
actually changes are rebuilt (about 6 seconds for a typical seed).

### In-game item names

Field pickups holding an Archipelago item show its real name: `Rare Candy`, `Tauros Charge`, or `Player2’s Stimpack`
for another player's item. Names reuse about 115 unused item IDs; identical labels share one ID. Priority is
progression, then useful, then filler; any overflow and every trap shows "Archipelago Item". Names are capped at 20
characters (8 for the player part) and characters the 3DS font lacks are replaced.

### Starter cutscene

The Route 1 starter scene (script 421) spawns three field models (Rowlet/Litten/Popplio). The patcher points each at
the model of the species rolled for that slot. The game only has field models for about 30 Pokémon, so a species
without one keeps the vanilla model for that scene only — the scene never softlocks, and the Pokémon you receive is
always the randomized one.

### Version-specific data

Everything that differs between games or revisions is in `rom_profiles.py` (patcher) and `game_state.py` (client).

| Game | Title ID | encdata GARC | v1.0 code CRC32 | v1.2 code CRC32 |
| --- | --- | --- | --- | --- |
| Ultra Sun | `00040000001B5000` | `a/0/8/2` | `6DBB9B4D` | `CE281B2B` |
| Ultra Moon | `00040000001B5100` | `a/0/8/3` | `1C3F1290` | `061A17D2` |

Fingerprints come from UPR-ZX's `gen7_offsets.ini`. Verified on an Ultra Moon v1.0 dump; Ultra Sun's starter-scene area
numbering and the v1.1 executable fingerprint still need a real dump (both are guarded, never guessed).

## Smoothness (CPU clock)

USUM's slowdown happens on real hardware too: the game asks more of the 3DS CPU than it has. Emulators can emulate a
faster CPU. When **Smoothness** is set, `emulator_install.set_cpu_clock` writes exactly two keys into Azahar's
per-game config, `config/custom/<TitleID>.ini`:

```ini
[Core]
cpu_clock_percentage\use_global=false
cpu_clock_percentage=150
```

Every other line in that file is kept. This is the same setting as Azahar's *Properties → Debug → CPU Clock Speed*,
applied to this game only. No frame-rate code patch is shipped: none has been verified for USUM, and a wrong one would
break the game's timing.

## The client

The client talks to the game through a transport layer (`memory_bridge.py`):

| `--transport` | Target | Can write items? |
| --- | --- | --- |
| `auto` (default) | Azahar process + its RPC server | yes |
| `process` | emulator process via `pymem` (`--process azahar.exe`) | yes |
| `rpc` | Azahar/Citra RPC server, UDP 45987 | no (Azahar only allows RPC writes to fixed regions) |
| `gdb` | Luma3DS Rosalina debugger (`--gdb-host`, `--gdb-port`) | yes (experimental) |

Every tick it:

- **finds the save** in RAM (pinned address, last address, version hint, then a scan);
- **checks identity**: the slot is bound to one save; a different save or seed is refused (`/rebind` overrides);
- **sends checks** from event flags, stamps and Pokédex bits, each only once;
- **gives items through a safety gate** (`client_logic.WriteGate`): nothing is written during a battle, menu,
  dialogue, cutscene, map transition, or while the game is writing its save. Each write is re-checked and reapplied if
  the game overwrote it, and the "items received" counter only advances past verified items, so nothing is lost or
  duplicated across reconnects;
- **runs DeathLink** (`client_logic.DeathLinkMachine`): a death is sent once per battle when every party slot reads 0
  HP twice in a row. Incoming deaths wait for the overworld.

Menus, dialogue and cutscenes have no documented RAM flag in USUM, so `/calibrate` learns them from labelled samples
(`state_calibration.py`), like a Cheat Engine search. Without calibration the gate uses the battle probe plus "save
hasn't changed recently".

### Runtime offsets (still unverified)

`game_state.py` currently uses the AlolanCTRPF v1.2 values for every revision, flagged `verified=False`:

| Probe | Address |
| --- | --- |
| Battle status | `0x30000158` (u32) == `0x40001` and byte at `+0x28` == 3 |
| Battle party | `0x30000484` (6 × u32 pointers; HP u16 at `+0xE`) |
| Save address hint | `0x33011418` (falls back to a scan) |

They are only trusted once the address mapping is exact (RPC calibration); otherwise the gate falls back to the
save-stability rule, which is safe but slower.

## Follower Pokémon

`follower_pokemon: true` installs a 3GX plugin into `sdmc/luma/plugins/<TitleID>/`. The patcher picks:

1. a plugin you supply (`--follower-plugin`, the GUI field, or `host.yaml`), else
2. the community **Gen VII Field Follower** release ([GameBanana 694400](https://gamebanana.com/mods/694400)),
   downloaded and checked against a pinned SHA-256 (it can't be bundled: CC BY-NC-ND), else
3. nothing, with `FOLLOWER_PLUGIN_NEEDED.txt` explaining why.

[`follower_plugin_src/`](../follower_plugin_src) is this project's own plugin (C++17, CTRPluginFramework). Its logic
(party decryption, lead selection, breadcrumb trail, walk/run, hide/respawn state machine) is host-tested, but the
engine hooks that spawn a model are not mapped yet, so a self-built plugin runs in diagnostics mode. See its README for
build steps and the offset table.

## Live telemetry (for debugging)

```powershell
python tools/azahar_telemetry.py
```

Run it before starting the game (with Azahar's RPC server on). It logs RAM probes, flag changes and client events to
`logs/session_*.jsonl`; type a tag such as `wild_battle` or `menu` and press Enter to bookmark a moment. On exit,
`tools/analyze_session.py` writes `logs/session_*_report.md` with address health, an item-gate audit, unknown flags and
a JSON "next fix" block.

## Building and testing

```powershell
python scripts\build_apworld.py --archipelago-root "path\to\Archipelago-0.6.8" --release-dir release
```

This packages `USUM.apworld`, loads it through Archipelago's own loader, runs the world's tests plus Archipelago's
generic world tests, and only then replaces `USUM.apworld`. With `--release-dir` it also writes
`release/USUMAP-v<version>/` containing the apworld, the YAML template, the presets and the release notes.

Other checks:

```powershell
python scripts\validate_rom_patch.py --rom "Ultra Moon.3ds" --patch "AP_..._P1_Name.apusum" --output "Patched"
python -m unittest discover -s tools/tests
```

The validator replays a seed against the clean game and checks every patched file, the starter data, the starter text
in all languages and the cutscene models.

## Repository layout

```text
ApWorld Files Unzipped/   the world, patcher, client and their tests (packaged as USUM.apworld)
  docs/                   setup guide + game page shown on the Archipelago website
docs/HOW_IT_WORKS.md      this page
follower_plugin_src/      Follower Pokémon 3GX plugin source
scripts/                  build_apworld.py, validate_rom_patch.py
tools/                    live telemetry collector + analyzer
USUM.apworld              the built world
```
