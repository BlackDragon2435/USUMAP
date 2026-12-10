"""
Starter-selection cutscene actor models (Phase 2).

Where the actors live
---------------------
USUM presents the starters on Route 1 in field script 421 (a/0/9/2), which
spawns zone entities 1, 2 and 3 with ``ChrAdd`` and plays a cry for each:
cry 722 is followed by actor 1, 725 by actor 2 and 728 by actor 3, so the
actors are Rowlet, Litten and Popplio in gift-slot order.

The actors are not defined by the script. They are "EM" entity records in
the Route 1 area (area 10) of the area archive, the same GARC as encdata
(a/0/8/2 on Ultra Sun, a/0/8/3 on Ultra Moon; 11 members per area):

* Member ``area * 11 + 0`` is an "ED" mini pack.
* Its part 1 is the EM table: a 16-byte header (``EM``, version, header
  size, byte size, record count) followed by 0x78-byte records.

Per-record fields used here:

====== ====================================================
Offset Meaning
====== ====================================================
0x24   vanish/event flag (1496-1498 for the three starters)
0x2C   entity id (the ``ChrAdd`` id: 1-3)
0x34   field model id (140 Rowlet, 141 Litten, 142 Popplio)
====== ====================================================

Why only some species can be shown
----------------------------------
Field model ids index the game's own field character resources, not
species. Across every area the EM tables reference about 370 model ids, and
the field model archive (a/0/8/7) holds models for only a few dozen
Pokemon. A rolled species can therefore be shown only when the game already
ships a field model for it, which is ``FIELD_MODEL_BY_SPECIES``.

For every other species the actor keeps its vanilla model (the fallback).
The script, its motions and collision are untouched, so the cutscene plays
exactly as in vanilla and cannot softlock. Gift data and selection text are
synchronized elsewhere (``randomize_starters``).

Supporting arbitrary species would mean authoring new field model packs
from battle models, which this patcher does not do.

Verification status
-------------------
* The layout and vanilla values were read from Ultra Moon 1.0.
* Ultra Sun is assumed to share the area numbering (the archives differ
  only in GARC index). Every edit is guarded by the expected vanilla flag,
  entity id and model: on any mismatch the area is left untouched and the
  summary says so.
* Swapping one starter's field model into another's slot (for example
  Popplio in Rowlet's slot) has not been tested on hardware or emulator.
  The three models share the starter-scene motion set used by the script.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .garc_lib import copy_members

FILES_PER_AREA = 11
ENTITY_MEMBER = 0  # "ED" mini pack within an area's 11 members
EM_PART = 1        # first EM (model entity) table inside the ED pack

EM_HEADER_SIZE = 0x10
EM_RECORD_SIZE = 0x78
OFFSET_FLAG = 0x24
OFFSET_ENTITY_ID = 0x2C
OFFSET_MODEL = 0x34

# Species that USUM ships a field (overworld) model for, as used by the
# starter scene. Verified from the vanilla Route 1 actors plus script 421.
FIELD_MODEL_BY_SPECIES: dict[int, int] = {
    722: 140,  # Rowlet
    725: 141,  # Litten
    728: 142,  # Popplio
}


@dataclass(frozen=True)
class CutsceneActor:
    area: int
    entity_id: int
    flag: int
    vanilla_model: int


# Gift-slot order (slot 0 = vanilla Rowlet slot, ...).
STARTER_SELECTION_ACTORS: tuple[CutsceneActor, ...] = (
    CutsceneActor(area=10, entity_id=1, flag=1496, vanilla_model=140),
    CutsceneActor(area=10, entity_id=2, flag=1497, vanilla_model=141),
    CutsceneActor(area=10, entity_id=3, flag=1498, vanilla_model=142),
)


class CutsceneLayoutError(ValueError):
    """The ROM's entity data does not match the verified vanilla layout."""


def planned_models(chosen_starters: list[int]) -> list[int]:
    """Model id each actor should use: the species' field model, else the vanilla one."""
    if len(chosen_starters) != len(STARTER_SELECTION_ACTORS):
        raise ValueError(f"Expected {len(STARTER_SELECTION_ACTORS)} starters, got {len(chosen_starters)}")
    return [
        FIELD_MODEL_BY_SPECIES.get(species, actor.vanilla_model)
        for species, actor in zip(chosen_starters, STARTER_SELECTION_ACTORS)
    ]


def _em_table_bounds(entity_pack: bytes) -> tuple[int, int]:
    """(absolute start, record count) of the EM table in an ED mini pack."""
    if entity_pack[:2] != b"ED":
        raise CutsceneLayoutError("Area entity member is not an ED pack")
    parts = struct.unpack_from("<H", entity_pack, 2)[0]
    if parts <= EM_PART:
        raise CutsceneLayoutError("ED pack has no EM table")
    start, end = struct.unpack_from("<2I", entity_pack, 4 + 4 * EM_PART)
    if entity_pack[start:start + 2] != b"EM" or end > len(entity_pack):
        raise CutsceneLayoutError("ED part 1 is not an EM table")
    count = struct.unpack_from("<I", entity_pack, start + 12)[0]
    if start + EM_HEADER_SIZE + count * EM_RECORD_SIZE > end:
        raise CutsceneLayoutError("EM record table overruns its part")
    return start, count


def _record_offset(entity_pack: bytes, actor: CutsceneActor) -> int:
    start, count = _em_table_bounds(entity_pack)
    for index in range(count):
        record = start + EM_HEADER_SIZE + index * EM_RECORD_SIZE
        if struct.unpack_from("<I", entity_pack, record + OFFSET_ENTITY_ID)[0] == actor.entity_id:
            flag = struct.unpack_from("<I", entity_pack, record + OFFSET_FLAG)[0]
            if flag != actor.flag:
                raise CutsceneLayoutError(
                    f"Area {actor.area} entity {actor.entity_id} has flag {flag}, expected {actor.flag}"
                )
            return record
    raise CutsceneLayoutError(f"Area {actor.area} has no entity {actor.entity_id}")


def _member_index(actor: CutsceneActor) -> int:
    return actor.area * FILES_PER_AREA + ENTITY_MEMBER


def read_actor_models(area_files: list[bytes]) -> list[int]:
    """Current model id of each starter actor."""
    models = []
    for actor in STARTER_SELECTION_ACTORS:
        pack = area_files[_member_index(actor)]
        models.append(struct.unpack_from("<I", pack, _record_offset(pack, actor) + OFFSET_MODEL)[0])
    return models


def patch_area_files(area_files: list[bytes], chosen_starters: list[int]) -> tuple[list[bytes], str]:
    """
    Point each starter actor at its rolled species' field model when one exists.

    Leaves the files untouched (and says why) if the vanilla layout is not found.
    """
    targets = planned_models(chosen_starters)
    out = copy_members(area_files)
    try:
        if read_actor_models(out) != [actor.vanilla_model for actor in STARTER_SELECTION_ACTORS]:
            raise CutsceneLayoutError("starter actors do not use the vanilla models")
        edited: dict[int, bytearray] = {}
        for actor, model in zip(STARTER_SELECTION_ACTORS, targets):
            member = _member_index(actor)
            pack = edited.setdefault(member, bytearray(out[member]))
            struct.pack_into("<I", pack, _record_offset(bytes(pack), actor) + OFFSET_MODEL, model)
        for member, pack in edited.items():
            out[member] = bytes(pack)
    except (CutsceneLayoutError, IndexError, struct.error) as exc:
        return copy_members(area_files), f"starter cutscene left vanilla ({exc})"

    swapped = sum(model != actor.vanilla_model for model, actor in zip(targets, STARTER_SELECTION_ACTORS))
    kept = sum(species not in FIELD_MODEL_BY_SPECIES for species in chosen_starters)
    return out, (
        f"starter cutscene actors -> models {targets} ({swapped} swapped, "
        f"{kept} without a field model kept vanilla)"
    )
