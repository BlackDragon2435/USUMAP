# USUMAP — Pokémon Ultra Sun & Ultra Moon for Archipelago

Play **Pokémon Ultra Sun / Ultra Moon** in an [Archipelago](https://archipelago.gg) multiworld: your items are
scattered across everyone's games, and theirs across Alola. Ride Pager Pokémon unlock the island roadblocks,
and almost everything else can be randomized — starters, wild Pokémon, trainers, Totems, abilities, moves,
evolutions, shops and music.

**[⬇ Download the latest release](https://github.com/BlackDragon2435/USUMAP/releases/latest)** ·
**[📖 Setup guide](ApWorld%20Files%20Unzipped/docs/setup_en.md)** ·
**[🐛 Report a bug](https://github.com/BlackDragon2435/USUMAP/issues)**

## Quick start

1. **Install** [Archipelago 0.6.8+](https://github.com/ArchipelagoMW/Archipelago/releases) and
   [Azahar](https://azahar-emu.org/), then double-click **`USUM.apworld`** from the release.
2. **Make a YAML** from `Pokemon Ultra Sun and Ultra Moon.yaml` (or one of the `Presets`) — set your `name` and
   `game_version` — and give it to your host.
3. **Host**: generate in the Archipelago Launcher, upload the `AP_….zip` to
   [archipelago.gg/uploads](https://archipelago.gg/uploads) as-is, and create a room.
4. **Patch**: click **Download Patch File** next to your name on the room page, then **double-click the `.apusum`**.
   Pick your clean game file and click **Patch Game**. It installs itself into Azahar.
5. **Play**: start the game in Azahar, open **USUM Client** from the Launcher, and connect to the room.

No unzipping and no copying folders by hand. The full walkthrough, including real 3DS hardware, is in the
**[setup guide](ApWorld%20Files%20Unzipped/docs/setup_en.md)**.

> You need your own legally dumped, **decrypted** copy of Ultra Sun or Ultra Moon. USUMAP never includes or
> downloads game files, and never modifies your game file — it builds a separate mod that the emulator loads on top.

## Features

- **Full Alola**: all four islands, Aether Paradise, Ultra Space and Ultra Megalopolis, Mount Lanakila, the League
  and the postgame, with logic that is never looser than the real story.
- **Real item names in-game**: picking up a check shows `Rare Candy`, `Tauros Charge`, or `Player2’s Stimpack`.
- **Four goals**: Champion, Ultra Necrozma, Rainbow Rocket, Battle Tree.
- **Randomizers**: starters (random / fully-evolving / your own picks by name), wild and legendary Pokémon, trainers,
  Totems, gifts, types and stats, abilities, moves, TMs, evolutions, Megas, shops, music.
- **Quality of life**: instant text, EXP multiplier, no trade evolutions, easier evolutions, catch-rate floor, faster
  eggs, shiny odds, money options.
- **Smooth gameplay**: the patcher can overclock Azahar's emulated 3DS for this game only, removing most of USUM's
  built-in lag.
- **Follower Pokémon** (optional) and **DeathLink** (optional).
- **Safe item delivery**: items arrive only while you are walking around, never mid-battle or mid-cutscene.

## Known limitations

- The starter cutscene can only show Alola starters' 3D models; other species use the original model during that one
  scene (you still receive the right Pokémon).
- Some live-client memory addresses are not yet confirmed on every game revision. The client falls back to a slower,
  safe mode when unsure, and `/state` explains any held items.
- Real 3DS live play (via Luma3DS's debugger) is experimental.

## For developers

How everything fits together — generation, the patch container, the patcher jobs, the client's safety gate,
version-specific offsets, the follower plugin and the telemetry tools — is explained in
**[docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md)**.

Build and verify the world (needs an Archipelago 0.6.8 source checkout):

```powershell
python scripts\build_apworld.py --archipelago-root "path\to\Archipelago-0.6.8" --release-dir release
```

Upload the contents of `release/USUMAP-v<version>/` as the assets of a GitHub release.
