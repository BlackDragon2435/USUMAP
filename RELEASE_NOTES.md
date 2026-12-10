# USUMAP v1.6.1

## v1.6.1 fixes

- Patch files from any v1.6.x release now work with any other v1.6.x patcher, so future bugfix updates won't
  invalidate seeds that are already generated.
- Removed the leftover PopTracker build folder from the repository.

## Downloads

| File | What it is |
| --- | --- |
| `USUM.apworld` | The game for Archipelago. Double-click it to install. |
| `Pokemon Ultra Sun and Ultra Moon.yaml` | Player settings template. Edit `name` and `game_version`. |
| `Presets/` | Ready-made YAMLs: **First Run (easy)** and **Full Chaos**. |

New here? Follow the [setup guide](https://github.com/BlackDragon2435/USUMAP/blob/main/ApWorld%20Files%20Unzipped/docs/setup_en.md).

## Highlights

- **Host on archipelago.gg.** Each player's patch is now a proper Archipelago patch file. Upload the generated zip to
  archipelago.gg as-is; every USUM player gets a **Download Patch File** link on the room page.
- **Double-click to patch.** Opening a `.apusum` launches the USUM Patcher with it selected. The patcher remembers
  your game file and **installs the mod straight into Azahar** (your previous mod files are backed up, never deleted).
- **Smoothness setting.** The patcher can overclock Azahar's emulated 3DS for this game only (150% recommended),
  removing most of USUM's built-in slowdown.
- **Cleaner options.** Paired options were merged into single clear choices (Trainers, Totems, Abilities, Evolutions,
  Dexsanity). Custom starters accept names: `[Squirtle, Charmander, Bulbasaur]`.
- **Real item names** on every pickup, including other players' items (`Player2’s Stimpack`).
- **Starter text** in the Route 1 scene now names your rolled starters.
- Patching takes seconds instead of minutes.
- Rewritten setup guide and a new [How it works](https://github.com/BlackDragon2435/USUMAP/blob/main/docs/HOW_IT_WORKS.md) page.

## Upgrading from v1.5

Patch files from v1.5 and earlier need to be regenerated with v1.6. Old YAMLs still generate, but the removed options
(`trainer_bst_matching`, `randomize_totem_allies`, `ban_wonder_guard`, `allow_legendary_evolutions`,
`seen_dexsanity`) are ignored with a warning — use the new choices above instead (for example
`randomize_trainers: similar_strength`).
