"""
rules.py
========
Progression logic for the Pokemon Ultra Sun/Ultra Moon apworld.

Two kinds of real gating are modeled here, both grounded in verified real
game data:

1. Island entrances - each island's Kahuna grand trial is what rewards the
   ride ability unlock(s) that let you leave for the next island. USUM has
   a single "Ride Pager" bag item (received early, see locations.py) plus
   7 separate ride-ability *event flags* (Tauros Charge, Lapras Paddle,
   Stoutland Search, Charizard Glide, Mudsdale Gallop, Sharpedo Jet,
   Machamp Shove - each verified against PKHeX's own curated flag list,
   `PKHeX.Core/Resources/text/script/gen7/flags_usum_en.txt`, flags
   4074-4080; see items.py's KEY_ITEM_EVENT_FLAGS). Reaching each island is
   gated behind that island's ride ability unlock(s):

       Melemele -> Akala:   Tauros Charge
       Akala -> Ula'ula:    Stoutland Search + Charizard Glide
       Ula'ula -> Poni:     Mudsdale Gallop + Sharpedo Jet

   (Lapras Paddle is itself obtained ON Akala - Brooklet Hill - so it can't
   gate reaching Akala; it's instead used below as a cross-island
   backtracking requirement, matching its real in-game utility.)

2. Cross-island backtracking - several real TM/Zygarde Cell spots require
   a specific Ride ability that is obtained on a *later* island (this is a
   real, documented mechanic - e.g. Lush Jungle's east cave on Akala needs
   Machamp Shove, but Machamp is a Poni Island reward). Those individual
   locations get an extra access_rule requiring the matching ride ability,
   on top of whatever region they're physically placed in.

The Aether Paradise sub-area (part of the Ula'ula region, see regions.py)
is additionally gated behind the Zygarde Cube, matching its real unlock
condition.

Completion is set to require Machamp Shove, the last ride ability unlocked
in the story (obtained on Poni Island), as a stand-in for "cleared the
main game".

Virtual Progression Gates (optional, `virtual_progression_gates`, default
on) layer 15 additional Archipelago-only logic items on top of the real
Ride Pager/ride-ability gating above, to substantially raise the number of
items required for progression:

  - 4 Kahuna Medallions (Hala/Olivia/Nanu/Hapu) - required, one per
    island, alongside that island's real ride-ability item(s), to leave
    for the next island (or to complete the game, for Hapu). These are a
    thematic relabeling of the same 4 real island-transition checkpoints;
    see items.py's own comment for why no distinct real per-Kahuna flag
    exists to check them against 1:1.
  - 7 Trial Captain Emblems (Ilima; Lana/Kiawe/Mallow; Sophocles/Acerola;
    Mina) - required alongside that island's Kahuna Medallion, matching
    the real story requirement that you must clear all of an island's
    trials before that island's grand trial unlocks.
  - 4 Elite Four Tickets (Hala/Olivia/Acerola/Kahili) - required for
    completion alongside Hapu's Kahuna Medallion and Mina's Trial Captain
    Emblem, matching the real Pokemon League being Poni Island's final
    story gate.

When `virtual_progression_gates` is off, none of this section's rules add
any restriction (see `_requires` below).

Dexsanity's 807 "Catch <Species>" locations need no additional rules here:
they're placed directly inside one of the four island regions (see
regions.py), so they already inherit that region's entrance access_rule
(e.g. a Dexsanity location placed in Poni Island is already unreachable
without Mudsdale Gallop + Sharpedo Jet, exactly like every other Poni
Island location).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from BaseClasses import CollectionState

    from . import USUMWorld

# location name -> required item name, or a tuple of item names meaning
# "any one of these" (e.g. Route 7's cell is reachable by either Lapras
# Paddle or Sharpedo Jet in Ultra Sun/Ultra Moon).
_RIDE_GATED_LOCATIONS: dict[str, tuple[str, ...]] = {
    "TM24 Thunderbolt": ("Machamp Shove",),
    "TM26 Earthquake": ("Tauros Charge",),
    "TM35 Flamethrower": ("Sharpedo Jet",),
    "TM46 Thief": ("Tauros Charge",),
    "TM53 Energy Ball": ("Machamp Shove",),
    "TM61 Will-O-Wisp": ("Machamp Shove",),
    "TM62 Acrobatics": ("Sharpedo Jet",),
    "TM64 Explosion": ("Sharpedo Jet",),
    "TM83 Infestation": ("Tauros Charge",),
    "Zygarde Cell - Route 7": ("Lapras Paddle", "Sharpedo Jet"),
}

# Virtual Progression Gate item requirements, per island transition /
# completion. Only enforced when `virtual_progression_gates` is on (see
# `_requires` below). Each island's Trial Captain Emblems are required
# alongside that island's Kahuna Medallion, matching the real story order
# (clear all trials on an island before that island's grand trial opens).
_MELEMELE_TO_AKALA_GATES = ("Kahuna Medallion (Hala)", "Trial Captain Emblem (Ilima)")
_AKALA_TO_ULAULA_GATES = (
    "Kahuna Medallion (Olivia)",
    "Trial Captain Emblem (Lana)",
    "Trial Captain Emblem (Kiawe)",
    "Trial Captain Emblem (Mallow)",
)
_ULAULA_TO_PONI_GATES = (
    "Kahuna Medallion (Nanu)",
    "Trial Captain Emblem (Sophocles)",
    "Trial Captain Emblem (Acerola)",
)
_COMPLETION_GATES = (
    "Kahuna Medallion (Hapu)",
    "Trial Captain Emblem (Mina)",
    "Elite Four Ticket (Hala)",
    "Elite Four Ticket (Olivia)",
    "Elite Four Ticket (Acerola)",
    "Elite Four Ticket (Kahili)",
)

_POKEDEX_ISLAND_GATES = (
    "Melemele Dex Diploma",
    "Akala Dex Diploma",
    "Ula'ula Dex Diploma",
)


def set_rules(world: "USUMWorld") -> None:
    player = world.player
    multiworld = world.multiworld
    gates_enabled = bool(world.options.virtual_progression_gates)
    pokedex_gates = bool(world.options.pokedex_gates)
    strict_trials = bool(world.options.strict_trial_logic)

    def has_any(state: CollectionState, item_names: tuple[str, ...]) -> bool:
        return any(state.has(name, player) for name in item_names)

    def _requires(state: CollectionState, item_names: tuple[str, ...]) -> bool:
        # No-op when the option is off, so this module behaves exactly as
        # before whenever virtual_progression_gates is disabled.
        if not gates_enabled:
            return True
        return all(state.has(name, player) for name in item_names)

    def optional_item(state: CollectionState, enabled: bool, name: str) -> bool:
        return not enabled or state.has(name, player)

    def add_location_requirement(location_name: str, item_name: str) -> None:
        location = multiworld.get_location(location_name, player)
        previous = location.access_rule
        location.access_rule = (
            lambda state, old=previous, item=item_name: old(state) and state.has(item, player)
        )

    # ---- island entrances --------------------------------------------
    multiworld.get_entrance("Sail to Akala Island", player).access_rule = (
        lambda state: state.has("Tauros Charge", player)
        and _requires(state, _MELEMELE_TO_AKALA_GATES)
        and optional_item(state, pokedex_gates, _POKEDEX_ISLAND_GATES[0])
        and optional_item(state, strict_trials, "Normalium Z")
    )
    multiworld.get_entrance("Sail to Ula'ula Island", player).access_rule = (
        lambda state: state.has("Stoutland Search", player)
        and state.has("Charizard Glide", player)
        and _requires(state, _AKALA_TO_ULAULA_GATES)
        and optional_item(state, pokedex_gates, _POKEDEX_ISLAND_GATES[1])
        and optional_item(state, strict_trials, "Grassium Z")
    )
    multiworld.get_entrance("Sail to Poni Island", player).access_rule = (
        lambda state: state.has("Mudsdale Gallop", player)
        and state.has("Sharpedo Jet", player)
        and _requires(state, _ULAULA_TO_PONI_GATES)
        and optional_item(state, pokedex_gates, _POKEDEX_ISLAND_GATES[2])
        and optional_item(state, strict_trials, "Ghostium Z")
        and optional_item(state, strict_trials, "Darkinium Z")
    )

    # ---- per-location Ride gating (cross-island backtracking) ---------
    for location_name, required_items in _RIDE_GATED_LOCATIONS.items():
        location = multiworld.get_location(location_name, player)
        location.access_rule = lambda state, items=required_items: has_any(state, items)

    # ---- strict trial chain --------------------------------------------
    if strict_trials:
        for name in ("Charizard Glide", "TM39 Rock Tomb", "Zygarde Cell - Wela Volcano Park"):
            add_location_requirement(name, "Waterium Z")
        for name in ("TM53 Energy Ball", "TM67 Smart Strike", "Zygarde Cell - Lush Jungle"):
            add_location_requirement(name, "Firium Z")

    # ---- dedicated roadblock regions ---------------------------------
    multiworld.get_entrance("Access Aether Paradise", player).access_rule = (
        lambda state: state.has("Zygarde Cube", player) and state.has("Aether Keycard", player)
    )
    multiworld.get_entrance("Enter Po Town", player).access_rule = (
        lambda state: state.has("Skull Emblem", player)
        and optional_item(state, strict_trials, "Electrium Z")
    )

    # ---- goal ----------------------------------------------------------
    multiworld.completion_condition[player] = (
        lambda state: state.has("Machamp Shove", player)
        and _requires(state, _COMPLETION_GATES)
        and optional_item(state, pokedex_gates, "Alola Pokedex Diploma")
        and optional_item(state, strict_trials, "Dragonium Z")
        and optional_item(state, strict_trials, "Fairium Z")
    )
