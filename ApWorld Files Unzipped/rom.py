"""
rom.py
======
Generation-side output: writes the slot's `.apusum` patch file.

This world does NOT patch any game data during generation. Most randomizer
passes are pure functions of `(seed, options)`; field pickups additionally
depend on the filled Archipelago item placements, which are serialized
into the manifest after fill.
the player's own copy of `usum_patcher.py` reproduces the identical bytes
locally against their own legally-dumped cartridge image.

That split matters for three reasons:

  1. The Archipelago host no longer needs a RomFS dump at all. Previously
     `host.yaml: romfs_root` had to point at a full extracted dump on the
     *host* machine, which made hosting for other people impractical.
  2. The generated output contains no game data whatsoever - it is a compact
     JSON manifest of the seed, options and filled placements, safe to pass
     around, and generation stays fast no matter how many USUM slots are in
     the multiworld.
  3. Players supply a raw `.3ds`/`.cia` and never have to dump RomFS/ExeFS
     by hand.

---------------------------------------------------------------------------
The `.apusum` format
---------------------------------------------------------------------------
A standard Archipelago player container (a zip, see patch_container.py)
named `AP_<seed>_P<slot>_<name>.apusum`, so the generated multiworld zip can
be uploaded to archipelago.gg as-is and every player gets a "Download Patch
File" link on the room page. Inside, `usum_patch.json` is plain UTF-8 JSON
(deliberately readable, so a player or a support channel can unzip it and
eyeball exactly what a seed is supposed to do):

    {
      "format": "apusum",
      "format_version": 3,
      "pack_version": "1.6.1",
      "game": "Pokemon Ultra Sun and Ultra Moon",
      "slot_name": "Ash",
      "seed": 1234567890123,
      "game_version": "ultra_moon",
      "title_id": "00040000001B5100",
      "options": { "randomize_encounters": 1, "shiny_odds": 512, ... },
      "placements": { "3890201": "TM01 Work Up", ... },
      "romfs_files": ["a/0/8/3", "a/1/0/7", ...],
      "patches_executable": true
    }

`romfs_files` and `patches_executable` are informational - the patcher
recomputes the real job list from `options` via patch_jobs.build_jobs(), so
the manifest never has to be trusted to be self-consistent.

The randomizer modules those jobs call into:

    garc_lib.py               - shared GARC/LZ11/Mini container library
    randomize_encounters.py   - wild encounter species  ("encdata")
    trainer_randomizer.py     - trainer species/movesets ("trpoke")
    item_randomizer.py        - item-697 shell for remote/virtual field pickups ("item")
    evolution_randomizer.py   - evolution target species ("evolution")
    mega_randomizer.py        - Mega Evolution species/Mega Stones ("megaevo")
    personal_randomizer.py    - abilities/types/BST-preserving stats, plus the
                                 exp_yield/catch_rate/hatch_cycles/friendship/
                                 SOS-call-rate Quality of Life sliders ("personal")
    randomize_starters.py     - Kukui/Hala gift starters ("static")
    shiny_patcher.py          - shiny odds, in the ARM executable (not a GARC)
    bgm_randomizer.py         - loose data/sound/bgm_*.bcstm stream shuffle

Note: the `wealth_management` QoL option appears in neither place - money is
runtime save state, not anything stored in a GARC or in code.bin, so it's
enforced live by usum_memory_client.py's memory_poll_loop().
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from . import bgm_randomizer, patch_jobs
from .catalog import PICKUP_BY_LOCATION_ID
from .field_item_placements import FOREIGN_ITEM, native_field_location_ids
from .item_labels import PlacementLabel
from .patch_container import write_patch_container
from .patch_jobs import PatchConfig
from .version import APUSUM_FORMAT_VERSION, PACK_VERSION

if TYPE_CHECKING:
    from . import USUMWorld

APUSUM_FORMAT = "apusum"
APUSUM_EXTENSION = ".apusum"


def generate_output(world: "USUMWorld", output_directory: str) -> None:
    try:
        _write_patch_file(world, output_directory)
    except Exception:
        logging.exception(
            f"USUM ({world.multiworld.player_name[world.player]}): failed to write patch file."
        )
        raise


def _write_patch_file(world: "USUMWorld", output_directory: str) -> Path:
    # Deterministic per-slot seed: world.random is already seeded by the
    # Archipelago core from the multiworld seed + this player's slot, so the
    # client patcher reproduces randomized game data from this value; filled
    # item placements are exported separately below.
    seed = world.random.getrandbits(64)
    config = PatchConfig.from_world(world, seed)

    slot_name = world.multiworld.get_file_safe_player_name(world.player)
    placements: dict[int, str] = {}
    labels: dict[int, PlacementLabel] = {}
    for location in world.multiworld.get_locations(world.player):
        if location.address is None:
            continue
        item = location.item
        if item is None:
            raise ValueError(f"Location {location.name!r} has no placed item at output time.")
        own = item.player == world.player
        placements[location.address] = item.name if own else FOREIGN_ITEM
        if location.address in PICKUP_BY_LOCATION_ID:
            labels[location.address] = PlacementLabel(
                item.name,
                "" if own else world.multiworld.player_name[item.player],
                "" if own else world.multiworld.game[item.player],
                int(item.classification),
            )
    manifest = build_manifest(config, slot_name, placements, labels)

    # AP_<seed>_P<slot>_<name>.apusum: the only naming the Archipelago
    # website accepts for a world it doesn't have installed.
    out_path = Path(output_directory) / (
        world.multiworld.get_out_file_name_base(world.player) + APUSUM_EXTENSION
    )
    write_patch_container(
        out_path, manifest, world.player, world.multiworld.player_name[world.player]
    )

    logging.info(
        f"USUM ({slot_name}): wrote {out_path.name} - "
        f"{'Ultra Moon' if config.is_ultra_moon else 'Ultra Sun'} [{config.title_id}], "
        f"{len(manifest['romfs_files'])} GARC(s) to patch"
        f"{', plus the ARM executable' if config.needs_exefs_patch else ''}. "
        "The player runs usum_patcher.py against their own .3ds/.cia to build the LayeredFS mod."
    )
    return out_path


def build_manifest(
    config: PatchConfig,
    slot_name: str,
    placements: dict[int, str] | None = None,
    labels: dict[int, PlacementLabel] | None = None,
) -> dict:
    """
    Serializes a PatchConfig into the `.apusum` manifest dict.

    Kept separate from file writing so it can be unit-tested and so other
    tooling can build a patch file without a live multiworld.
    """
    field_checks = bool(config.randomize_overworld_items or config.randomize_hidden_items)
    if field_checks and placements is None:
        raise ValueError("Field-item randomization requires filled Archipelago placements.")
    if field_checks:
        assert placements is not None
        native_ids = native_field_location_ids(
            placements,
            overworld=bool(config.randomize_overworld_items),
            hidden=bool(config.randomize_hidden_items),
            remote_items=bool(config.remote_items),
        )
    else:
        native_ids = []
    jobs = patch_jobs.build_jobs(config, placements, labels)
    options = config.to_dict()
    options.pop("seed", None)
    options.pop("game_version", None)

    return {
        "format": APUSUM_FORMAT,
        "format_version": APUSUM_FORMAT_VERSION,
        "pack_version": PACK_VERSION,
        "game": "Pokemon Ultra Sun and Ultra Moon",
        "slot_name": slot_name,
        "seed": config.seed,
        "game_version": config.game_version,
        "title_id": config.title_id,
        "options": options,
        "placements": {str(key): value for key, value in (placements or {}).items()},
        "placement_labels": {str(key): label.to_json() for key, label in (labels or {}).items()},
        "native_field_location_ids": native_ids,
        "romfs_files": [
            *[job.romfs_path for job in jobs],
            *([bgm_randomizer.BGM_ARCHIVE_PATH] if config.randomize_bgm else []),
        ],
        "randomizes_bgm": bool(config.randomize_bgm),
        "patches_executable": config.needs_exefs_patch,
    }
