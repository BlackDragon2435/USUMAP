# Pokémon Ultra Sun and Ultra Moon Setup Guide

## What You Need

- A legally dumped, clean copy of **Pokémon Ultra Sun** or **Pokémon Ultra Moon** as a `.3ds`, `.cia`, or `.cxi` file.
  Archipelago cannot provide game files.
- The current [Archipelago release](https://github.com/ArchipelagoMW/Archipelago/releases) with this USUM APWorld
  installed.
- [Azahar](https://azahar-emu.org/) on Windows. The memory client attaches to `azahar.exe` to exchange items and
  checks with the Archipelago server.
- The `.apusum` patch file generated for your player slot.

Your game dump must match the version selected in your YAML. An Ultra Moon patch cannot be applied to Ultra Sun, and
neither patch works with the original Sun or Moon.

### Encrypted Dumps

The patcher can use a decrypted dump directly. If it says that `boot9.bin` or keys are missing, the selected dump is
encrypted. Decrypt your own dump with GodMode9's **Decrypt file (...)** option, then select the decrypted file. Do not
download keys or another person's game dump.

## Patching

1. Start `ArchipelagoLauncher.exe`.
2. Click **USUM Patcher**.
3. Click **Select Clean USUM ROM** and choose your clean `.3ds`, `.cia`, or `.cxi`.
4. Click **Select Archipelago Patch** and choose your slot's `.apusum` file.
5. Choose an output folder, or leave the suggested location.
6. Click **Patch Game**.
7. Wait for the success message. The original game file is opened read-only and is never modified.

The output contains ready-made `citra` and `luma` folders plus `INSTALL_INSTRUCTIONS.txt`.

### Installing in Azahar

1. Open Azahar and add your clean game to the game list.
2. Right-click the game and choose **Open Mods Location**.
3. Copy the contents of:
   `citra/load/mods/<title_id>/`
   from the patcher's output into the folder Azahar opened.
4. Restart Azahar and launch the game.

Do not copy the outer `citra` folder into the mods location. Copy the contents of the matching Title ID folder so
`romfs` and, when present, `exefs` are directly inside the game's mod folder.

### Installing on Luma3DS

1. Copy the contents of the output's `luma` folder to the `luma` folder on your SD card and allow the `titles` folders
   to merge.
2. Hold **SELECT** while booting the console.
3. Enable **Enable game patching**, save, and launch the game.

The included memory client currently connects to Azahar on Windows. Real-hardware play can use the static randomized
game files, but live Archipelago item delivery requires a supported memory bridge.

## Connecting

Keep Azahar, the game, and the USUM memory client running while playing.

1. Launch the patched game in Azahar and load your save.
2. Open `usum_memory_client.py` from the Archipelago Launcher component if one is available, or run it from the
   Archipelago installation:

   ```text
   python usum_memory_client.py --connect archipelago.gg:38281
   ```

3. Replace `archipelago.gg:38281` with the address and port shown on your room page.
4. Enter your slot name and password when the client asks for them.
5. Wait for both messages:
   - the client connected to the Archipelago server;
   - the client located Azahar's FCRAM and Save Data block.

The client must remain open to send checks, receive items, enforce optional progression gates, and use DeathLink. If
it is closed temporarily, you can keep playing, but Archipelago changes will not synchronize until it reconnects.

## PopTracker

Run `python build_poptracker.py` from the USUM APWorld folder to generate
`build/USUM-PopTracker-Pack.zip`. Put the ZIP in PopTracker's `packs` folder
and select **Pokemon Ultra Sun and Ultra Moon Archipelago** when opening a
tracker. The Alola map appears first: click an island marker (or the Aether
Paradise/Po Town markers) to see its checks. The top row shows ride abilities
and roadblocks; the tabs show TMs, Z-Crystals, and other items. The pack includes
its own map and badges, so no images need to be downloaded separately.
Connect PopTracker to the same Archipelago room and slot for automatic item
and check updates. If your seed enables optional checks, rebuild the pack with
the matching switches (run `python build_poptracker.py --help` to list them).
Replace an older pack ZIP if it opens to an empty view.

### Seen Dexsanity

Set `seen_dexsanity: true` in your player YAML to add one **See** check for each of the 807 National Dex species.
Encountering a Pokémon registers it as seen; you do not need to catch it. Leave `dexsanity: false` if you want
seen-only checks. Turning both options on creates separate **See** and **Catch** checks for every species.
Both options enable the Guaranteed Deal for wild encounters. The separate `pokedex_gates` option still requires
**caught** species for its diploma thresholds. The memory client must stay connected to report seen checks; it
will pick up previously registered species when it reconnects. If legendary encounters are excluded, the
Guaranteed Deal only covers eligible species, not all 807.

## Troubleshooting

- **Wrong game warning:** Select the exact Ultra version named by the `.apusum` patch.
- **Patcher version warning:** Update the APWorld/Archipelago installation and regenerate or repatch with matching
  versions. Do not bypass this check.
- **Missing `pyctr`:** Follow the command shown by the patcher. A frozen Archipelago install has its own private Python,
  so installing into an unrelated system Python does not fix it.
- **Client cannot find Azahar:** Use the Windows Azahar build named `azahar.exe`, launch the game first, and load a save.
- **Items are not arriving:** Confirm the client is connected to the correct room and slot and has located the Save
  Data block.
- **Game behaves as if unmodified:** Reopen the game's Mods Location and verify `romfs` is directly inside the Title ID
  mod folder.

Always keep an unmodified backup of your legally dumped game and normal save backups.
# Field pickups

When Overworld or Hidden Item checks are enabled, the seed records the actual
filled Archipelago placements. A locally owned Pokémon bag item (including
TMs, Z-Crystals and supported key items) appears as the real item when picked
up, with its normal name, description and model. Items from another game, and
virtual USUM unlocks without a physical bag item, appear as **Archipelago
Item**; the memory client delivers their actual effects after the check reaches
the server. Keep the client connected for remote items and progression.
Offline local pickups are reconciled when you reconnect. Use the matching
patcher version for each `.apusum` seed.
