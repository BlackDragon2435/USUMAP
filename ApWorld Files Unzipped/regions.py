"""
Region graph.

Menu connects straight to every logical region. Each entrance requires the
cumulative rides of that region's stage (catalog.STAGE_RIDES); postgame
regions (stage 9) additionally need the locked "Alola Champion" event from
the Pokemon League. Individual checks add their own extra ride needs
(e.g. a Lapras-only islet), so logic follows the real map rather than story
order alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from BaseClasses import CollectionState, LocationProgressType, Region

from .catalog import EVENT_BY_NAME, GOAL_EVENTS, POSTGAME_STAGE, REGIONS, STAGE_RIDES
from .items import CHAMPION_EVENT_ITEM, VICTORY_ITEM, USUMItem
from .locations import USUMLocation, active_locations

if TYPE_CHECKING:
    from . import USUMWorld

MENU = "Menu"
CHAMPION_EVENT_LOCATION = "Pokemon League - Champion (event)"
GOAL_EVENT_LOCATION = "Goal (event)"
LEAGUE_REGION = "Pokemon League"


def _rides_rule(player: int, rides: tuple[str, ...], champion: bool = False):
    rides = tuple(sorted(set(rides)))

    def rule(state: CollectionState) -> bool:
        return state.has_all(rides, player) and (not champion or state.has(CHAMPION_EVENT_ITEM, player))

    return rule


def region_rides(region: str) -> tuple[str, ...]:
    return STAGE_RIDES[REGIONS[region]]


def create_regions(world: "USUMWorld") -> None:
    player = world.player
    multiworld = world.multiworld
    menu = Region(MENU, player, multiworld)
    multiworld.regions.append(menu)

    regions: dict[str, Region] = {}
    for name, stage in REGIONS.items():
        region = Region(name, player, multiworld)
        multiworld.regions.append(region)
        regions[name] = region
        menu.connect(region, f"To {name}", _rides_rule(player, STAGE_RIDES[stage], stage >= POSTGAME_STAGE))

    champion_goal = world.options.goal.current_key == "champion"
    for spec in active_locations(world.options):
        region = regions[spec.region]
        location = USUMLocation(player, spec.name, spec.address, region)
        if spec.extra_rides:
            location.access_rule = _rides_rule(player, spec.extra_rides)
        postgame = REGIONS[spec.region] >= POSTGAME_STAGE
        if spec.excluded or (postgame and champion_goal):
            location.progress_type = LocationProgressType.EXCLUDED
        region.locations.append(location)

    league = regions[LEAGUE_REGION]
    champion = USUMLocation(player, CHAMPION_EVENT_LOCATION, None, league)
    champion.place_locked_item(USUMItem(CHAMPION_EVENT_ITEM, _progression(), None, player))
    league.locations.append(champion)

    goal_event = EVENT_BY_NAME[GOAL_EVENTS[world.options.goal.current_key]]
    goal_region = regions[goal_event.region]
    goal = USUMLocation(player, GOAL_EVENT_LOCATION, None, goal_region)
    if goal_event.extra_rides:
        goal.access_rule = _rides_rule(player, goal_event.extra_rides)
    goal.place_locked_item(USUMItem(VICTORY_ITEM, _progression(), None, player))
    goal_region.locations.append(goal)


def _progression():
    from BaseClasses import ItemClassification

    return ItemClassification.progression
