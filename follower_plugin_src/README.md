# USUM Follower plugin (source)

CTRPluginFramework (`.3gx`) plugin for a Follower Pokémon in Pokémon Ultra Sun / Ultra Moon. It targets Luma3DS 13+ and the 3GX plugin loader in Azahar/Citra.

## Status: read this first

| Part | State |
| --- | --- |
| Title and revision detection (US/UM 1.0, 1.1, 1.2) | Done. Uses the same executable fingerprints as the patcher. |
| Locating the save buffer in RAM (incremental, never stalls a frame) | Done. Unit tested. |
| PK7 party decryption, choosing the lead (first non-egg Pokémon with HP left), detecting evolution, reorder and faint | Done. Unit tested and cross-checked against PKHeX fixtures. |
| Follower state machine (trail breadcrumbs, walk/run/idle gait, facing, hide in battle/cutscene/menu/ride/interior/transition, settle delay, respawn on lead change, fail-safe) | Done. Unit tested. |
| Battle probe | Values from AlolanCTRPF v1.2. **Unverified** on every revision. |
| **Field-engine hooks**: player actor, scene/menu state, ride state, zone, and model create/destroy/transform/motion from the Pokémon model GARC | **Not mapped.** All `EngineHooks` rows in `include/offsets.hpp` are zero. |

Because the engine hooks are missing, `CreateFieldBackend` in `src/main.cpp` returns `nullptr`. This plugin therefore runs in **diagnostics-only mode**:
- It detects the game, finds the save and tracks the lead Pokémon and the battle probe.
- It shows all of that under **Follower status** in the plugin menu (press Select in game).
- It does **not** draw a model.

For an in-game follower today, the patcher installs the official **Gen7FieldFollower** plugin instead:
- It downloads the plugin from GameBanana and checks the SHA-256 pinned in `follower_plugin.py`. See the main [README](../README.md).
- Luma loads only one plugin per title, so do not install both.

The engine hooks are guarded twice. A row is used only when every hook address is non-zero **and** `verified = true`, and `test_follower_source.py` fails if any row claims hooks. Never fill one in from guesswork.

## Layout

```
include/offsets.hpp            versioned table: title IDs, save layout, fingerprints, battle probe, EngineHooks
include/follower_core.hpp      portable logic (no 3DS APIs, no exceptions/RTTI/heap)
include/follower_runtime.hpp   per-frame orchestration + FieldBackend interface
src/follower_core.cpp
src/follower_runtime.cpp
src/main.cpp                   CTRPF shell: in-process MemoryView, menu, backend factory
tests/test_core.cpp            host unit tests (+ --pk7 fixture checker)
tests/ctrpf_stub/              CTRPF signature stub for a host syntax check of main.cpp
USUMFollower.plgInfo           3gxtool metadata (targets 0x001B5000 / 0x001B5100)
3gx.ld, LICENSE-ctrpf-template.txt   linker script from the CTRPF template (licence retained)
Makefile, build.ps1, build.sh
```

Every value in `offsets.hpp` mirrors a Python table:
- `client_logic` (save layout)
- `rom_profiles` (fingerprints)
- `shiny_patcher` (instruction words)
- `game_state.RUNTIME_PROBES` / `SAVE_VA_HINTS`

`ApWorld Files Unzipped/test/test_follower_source.py` checks that they match. It runs as part of `scripts/build_apworld.py`.

## Building

### Host tests (any OS, no 3DS toolchain)

You need `g++` (C++17) and `make`, for example from [w64devkit](https://github.com/skeeto/w64devkit), MSYS2, or a Linux distribution.

```
./build.sh --host-only        # or:  .\build.ps1 -HostOnly   or:  make host-test
```

This builds and runs `tests/test_core.cpp` with `-Werror`, and syntax-checks `src/main.cpp` against the CTRPF stub.

### The `.3gx`

1. Install [devkitPro](https://devkitpro.org/wiki/Getting_Started) with devkitARM and libctru (the `3ds-dev` group).
2. Add the ThePixellizerOSS package databases, as described in the [CTRPluginFramework README](https://gitlab.com/thepixellizeross/ctrpluginframework). On Windows, run this in `C:\devkitPro\msys2\msys2_shell.bat`:
   ```sh
   if ! grep -Fxq "[thepixellizeross-lib]" /etc/pacman.conf; then echo -e "\n[thepixellizeross-lib]\nServer = https://thepixellizeross.gitlab.io/packages/any\nSigLevel = Optional" | tee -a /etc/pacman.conf > /dev/null; fi; if ! grep -Fxq "[thepixellizeross-win]" /etc/pacman.conf; then echo -e "\n[thepixellizeross-win]\nServer = https://thepixellizeross.gitlab.io/packages/x86_64/win\nSigLevel = Optional" | tee -a /etc/pacman.conf > /dev/null; fi
   pacman -Sy
   ```
   On Linux, use `/opt/devkitpro/pacman/etc/pacman.conf`, the `thepixellizeross-linux` database and `dkp-pacman`.
3. Run `pacman -S libctrpf 3gxtool`. If `3gxtool` is not packaged for your platform, put a 3gxtool release binary on `PATH`.
4. From this folder, run `./build.sh` or `.\build.ps1` (it runs the host tests first). Alternatively, run `make`. The output is:
   - `USUMFollower.3gx` (release)
   - `USUMFollower-debug.3gx`

### Installing a self-built plugin

Pass it to the patcher. It replaces the official download:

```
python usum_patcher.py --rom "Ultra Moon.3ds" --patch "Player_USUM.apusum" --out "Player_USUM_LayeredFS" --follower-plugin path/to/USUMFollower.3gx
```

Alternatively, set `usum_options.follower_plugin` in `host.yaml`. The patcher checks the `3GX$` magic and writes the file to `luma/plugins/<TitleID>/`.

## Reverse-engineering checklist (to leave diagnostics mode)

Fill in one `kBindings` row per revision. Start with Ultra Moon 1.0, the dump the project was validated against. Work in Azahar with its GDB stub, or use the Luma3DS debugger.

1. **`player_actor_ptr`**: a static pointer chain to the player's field actor. Find it by scanning for float xyz that change as you walk. Record the position and yaw offsets inside the actor; this also settles the yaw convention (`FrameOutput::yaw` currently assumes `atan2(dx, dz)`, with 0 facing +Z).
2. **`field_scene_state`**: a value that tells overworld control apart from event script, menu, and map change. The client's `/calibrate` learner (see the main README) records candidate bytes per state and can shortlist these.
3. **`ride_state`** and **`zone_id`**: current Poké Ride and zone. Cramped interiors are a zone list built on top of `zone_id`.
4. **`model_create_fn`, `model_destroy_fn`, `model_transform_fn`, `model_motion_fn`**: the field functions that build an `NPC`/`Pokémon` model from the Pokémon model GARC (`a/0/9/4`) and play its walk/run motions. Field code partly lives in CROs that load at run-time addresses, so these may need to be resolved as "CRO + offset" at start-up rather than fixed addresses.
5. Implement `EngineFieldBackend : FieldBackend` in `src/main.cpp`. `ReadFieldState` reads hooks 1–3. `Apply` calls hook 4. Any failure must return `false`: the runtime then despawns and disables the follower for the session.
6. Tune `FollowerConfig` (field units are unverified) and set `verified = true` for that row only.

## PK7 layout cross-check

`tests/test_core.cpp --pk7 <file> <species> <form> <shiny>` decodes a decrypted `.pk7`. It checks species, form, shiny and checksum, and confirms that an encrypt/decrypt round trip is lossless.

Run against four PKHeX test fixtures (GPL, not vendored; fetched separately), all OK:

| Fixture | Species | Form | Shiny | Format |
| --- | --- | --- | --- | --- |
| Marowak | 105 | 2 (Alola) | – | stored |
| Meowstic | 678 | 1 | ★ | stored |
| Dragonite | 149 | 0 | – | party |
| Scyther | 123 | 0 | ★ | party, level 50, HP 141/141 |

The cipher and block shuffle were also compared line by line with PKHeX `PokeCrypto.cs`:
- the LCG `0x41C64E6D/0x6073` XOR stream;
- a fresh seed for the party tail at 0xE8;
- `BlockPosition` rows 24–31 equal rows 0–7.

## Licence

`3gx.ld` and the Makefile structure come from the CTRPluginFramework TestPlugin template. Their licence is in `LICENSE-ctrpf-template.txt` and must be kept with the source. The plugin links against libctrpf under that licence.
