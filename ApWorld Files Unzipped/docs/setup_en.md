# Pokémon Ultra Sun and Ultra Moon — Archipelago Setup Guide

This guide takes you from nothing to playing in a multiworld. You do **not** need to unzip, extract or copy any game
files by hand.

## What you need

| Thing | Where to get it |
| --- | --- |
| Your own **clean** copy of *Pokémon Ultra Sun* or *Ultra Moon* (`.3ds`, `.cia` or `.cxi`, decrypted) | Dump it from your own 3DS cartridge or eShop copy. Nobody can give you this file. |
| **Archipelago 0.6.8 or newer** | [Archipelago releases](https://github.com/ArchipelagoMW/Archipelago/releases) |
| **Azahar** emulator (recommended) — or a 3DS with Luma3DS 13+ | [azahar-emu.org](https://azahar-emu.org/) |
| **USUM.apworld** and the YAML template | [USUMAP releases](https://github.com/BlackDragon2435/USUMAP/releases/latest) |

> Ultra Sun and Ultra Moon are different games. Your YAML's `game_version` must match the copy you own. Original
> *Sun* / *Moon* (without "Ultra") are not supported.

## Step 1 — Install USUMAP (one time)

1. Install Archipelago.
2. Double-click **`USUM.apworld`**. Archipelago installs it for you.
   (Manual alternative: copy `USUM.apworld` into the `custom_worlds` folder inside your Archipelago folder.)
3. Restart the Archipelago Launcher. You should now see **USUM Patcher** and **USUM Client** in it.

## Step 2 — Make your player YAML

1. Open `Pokemon Ultra Sun and Ultra Moon.yaml` from the release (or click **Generate Template Options** in the
   Launcher) in any text editor.
2. Change `name:` to your player name and `game_version:` to `ultra_sun` or `ultra_moon`.
3. Change any other options you like. Every option has an explanation right above it. Not sure? The files in the
   `Presets` folder are ready to use:
   - **First Run (easy)** — random starters and Pokémon of similar strength, double EXP, easier catching.
   - **Full Chaos** — nearly everything randomized.
4. Give the YAML to whoever is hosting the multiworld.

## Step 3 — Generate and host the multiworld (the host does this)

Custom games can't be *generated* on archipelago.gg, but they can be *hosted* there.

1. Put every player's YAML into the `Players` folder inside your Archipelago folder.
2. In the Launcher click **Generate**. A file named `AP_<numbers>.zip` appears in the `output` folder.
3. Go to **[archipelago.gg/uploads](https://archipelago.gg/uploads)**, upload that zip **without unzipping it**, and
   click **Create New Room**.
4. Share the room link with everyone.

Each USUM player will find a **Download Patch File** link next to their name on the room page. You don't need to send
anybody files.

(Hosting on your own PC instead? Click **Host** in the Launcher and pick the zip. Each USUM player's patch is the
`AP_..._P<number>_<name>.apusum` file inside the zip.)

## Step 4 — Patch your game (each player, once per seed)

1. Open the room page and click **Download Patch File** next to your name. You get a `.apusum` file.
2. **Double-click the `.apusum` file.** The USUM Patcher opens with it already selected.
   (If Windows asks which program to use, choose `ArchipelagoLauncher.exe`, or open the Launcher and click
   **USUM Patcher**.)
3. Click **Browse…** next to *Clean USUM ROM* and pick your game file. The patcher remembers it for next time.
4. Leave **Install straight into my emulator** ticked. The patcher finds Azahar by itself.
5. Leave **Smoothness** on *Smooth – 150% CPU clock (recommended)* (see [Smooth gameplay](#smooth-gameplay)).
6. Click **Patch Game** and wait (usually well under a minute). Your game file is only read, never changed.

That's it — the patched game is installed. When the patcher says "Done", it also shows the server address to connect
to. Close Azahar first if it was open while patching.

**Playing on a real 3DS?** Untick *Install straight into my emulator*, tick *Also package the finished mod into a .zip*,
then follow [Real 3DS (Luma3DS)](#real-3ds-luma3ds).

## Step 5 — Set up Azahar (one time)

With **no game running**, open **Emulation → Configure** in Azahar and:

1. **Debug → Enable RPC server**: tick it. The client uses this to know when you are in a battle or menu.
2. **System → Enable 3GX plugin loader**: tick it if you turned on `follower_pokemon`.
3. **Graphics**: keep *Use hardware shader* and *Use disk shader cache* ticked (both are on by default).

Then add your **clean** game to Azahar's game list (double-click the big empty list and pick the folder with your
game). The patch is applied automatically when the game starts.

## Step 6 — Play

1. Start the game in Azahar and load (or start) your save file.
2. In the Archipelago Launcher click **USUM Client**.
3. In the box at the top type the room's address (for example `archipelago.gg:38281`) and click **Connect**.
4. Enter your player name (and the password, if the room has one).

Keep the client open while you play. It sends your checks and puts received items into your bag. It always waits
until you're walking around in the overworld before giving you items, so it can never break a battle or cutscene.
If you close it, nothing is lost — everything syncs again when you reconnect.

## Smooth gameplay

*Ultra Sun* and *Ultra Moon* lag on a real 3DS too (big towns, double battles, SOS battles). That lag is caused by
the emulated 3DS processor being too slow, so the fix is the same in every emulator: give it a faster processor.

- The patcher's **Smoothness** setting does this for you, for this game only. *Smooth (150%)* removes almost all
  slowdown on a normal PC. Use *Very smooth (200%)* on a strong PC, or *Light (125%)* on a laptop.
- To undo it, patch again with *Reset to the emulator's normal speed*, or in Azahar right-click the game →
  **Properties** → **Debug** → **CPU Clock Speed** → *Use global clock speed*.
- If the game still stutters the *first* time you see a new area or attack, that's the shader cache filling up. It
  goes away after a few minutes of play.
- On weak PCs, turn off `follower_pokemon`. It draws an extra Pokémon every frame.

No game file is changed by this setting, and it never affects your save.

## Real 3DS (Luma3DS)

1. Patch with *Also package the finished mod into a .zip* ticked (and the install box unticked).
2. Unzip that zip and copy everything inside its **`luma`** folder into the `luma` folder on your SD card. Let it
   merge folders.
3. Hold **SELECT** while turning the 3DS on, enable **Enable game patching**, and press **START** to save.
4. Follower Pokémon: open the Rosalina menu (**L + ↓ + SELECT**) → **Plugin Loader** → enable.

Connecting a real 3DS to the client is experimental:
open Rosalina → **Debugger options** → **Enable debugger**, note the port shown under **Process list** for the game,
then start the client from a terminal with
`ArchipelagoLauncher.exe "USUM Client" -- --transport gdb --gdb-host <3DS IP> --gdb-port <port>`.

## Options worth knowing about

- **Starters** — `custom` lets you choose three Pokémon by name, e.g.
  `custom_starters: [Squirtle, Charmander, Bulbasaur]`.
- **Dexsanity** — `caught`, `seen` or `both` adds one check per Pokédex entry. They are all logically postgame.
- **Remote Items** — on: your own items are also sent through the server (good for async play).
- **Follower Pokémon** — the patcher downloads the community *Gen VII Field Follower* plugin automatically and
  checks it against a pinned fingerprint. Press **SELECT** in game for its menu.
- **DeathLink** — when your whole party faints, everyone with DeathLink dies too, and vice versa.

The starter cutscene shows your rolled starters when they are Alola starters. Other species keep the original model
*during that one cutscene only* (the game has no field models for them); the Pokémon you receive is always the
randomized one.

## Client commands

| Command | What it does |
| --- | --- |
| `/state` | Shows whether items are being held and why (battle, menu, …). |
| `/calibrate overworld` (and `menu`, `dialogue`, `cutscene`) | Optional: teaches the client what those screens look like. Run each twice while that screen is showing. |
| `/forcewrite` | Gives held items now if the client wrongly thinks you're still in a battle. |
| `/resync <n>` | Gives items from number *n* again — use after loading an older save. |
| `/rebind` | Use only if you deliberately started a new save file for this slot. |

## Troubleshooting

| Problem | Fix |
| --- | --- |
| Double-clicking the `.apusum` does nothing | Open the Launcher, click **USUM Patcher**, and pick the file with *Browse…*. |
| "This patch is for Ultra Sun/Ultra Moon" | Your YAML's `game_version` doesn't match your game. Pick the other game file (or regenerate). |
| "boot9.bin" or "keys" error | Your dump is encrypted. Decrypt it with GodMode9 (**Decrypt file**) and use that copy. |
| "pyctr library is required" / "not allowed to read" | Follow the one-line fix the patcher shows (usually an `icacls` command run as Administrator), then restart the Launcher. |
| Game looks unrandomized | Close Azahar fully and start it again. If it persists, patch again with the install box ticked. |
| Items aren't arriving | Type `/state` in the client. "held" means it's waiting for you to leave a battle/menu. Check you connected to the right room and slot. |
| Follower doesn't show | Enable the **3GX plugin loader** (Step 5) and restart Azahar. |
| Lag | See [Smooth gameplay](#smooth-gameplay). |

Always keep a backup of your clean game file and of your save data.

Report bugs at <https://github.com/BlackDragon2435/USUMAP/issues>.
