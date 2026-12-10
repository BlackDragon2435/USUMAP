"""Completion condition. Access rules live on entrances/locations (regions.py)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .items import VICTORY_ITEM

if TYPE_CHECKING:
    from . import USUMWorld


def set_rules(world: "USUMWorld") -> None:
    player = world.player
    world.multiworld.completion_condition[player] = lambda state: state.has(VICTORY_ITEM, player)
