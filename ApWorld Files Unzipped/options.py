"""
Player-facing YAML options for the Pokemon Ultra Sun/Ultra Moon apworld.

Each option is consumed by exactly one layer:
  * generation (goal, check toggles, remote_items, trap_chance, dexsanity),
  * the offline LayeredFS patcher (every randomizer/QoL option; see
    patch_jobs.PatchConfig), or
  * the live client (wealth_management, death_link, SOS Adrenaline Orbs).
Every option is copied into slot data (SLOT_DATA_OPTION_NAMES) so the
patcher and client see exactly what generation used.

Docstrings are shown to players on the options page and in template YAMLs,
so they describe effects, not implementation.
"""

from __future__ import annotations

from dataclasses import dataclass

from Options import (
    Choice, DefaultOnToggle, OptionGroup, OptionList, PerGameCommonOptions, Range, StartInventoryPool, Toggle,
)


# ---------------------------------------------------------------------------
# Game & goal
# ---------------------------------------------------------------------------

class GameVersion(Choice):
    """Which game you will patch and play. Must match your ROM."""
    display_name = "Game Version"
    option_ultra_sun = 0
    option_ultra_moon = 1
    default = 0


class Goal(Choice):
    """
    What completes your game.

    Champion: enter the Hall of Fame for the first time.
    Necrozma: defeat the postgame Necrozma (requires becoming Champion first).
    Rainbow Rocket: clear Episode RR (postgame).
    Battle Tree: earn the Battle Tree 50-win streak stamps (postgame).
    """
    display_name = "Goal"
    option_champion = 0
    option_necrozma = 1
    option_rainbow_rocket = 2
    option_battle_tree = 3
    default = 0


# ---------------------------------------------------------------------------
# Locations & items
# ---------------------------------------------------------------------------

class RandomizeOverworldItems(DefaultOnToggle):
    """Visible Poke Ball pickups in the field are Archipelago checks."""
    display_name = "Overworld Item Checks"


class RandomizeHiddenItems(DefaultOnToggle):
    """Hidden (sparkle) items in the field are Archipelago checks."""
    display_name = "Hidden Item Checks"


class GiftChecks(DefaultOnToggle):
    """Story NPC gifts (Exp. Share, Z-Ring rewards, Mega Ring...) are Archipelago checks."""
    display_name = "Gift Checks"


class TotemStickers(Toggle):
    """The 100 Totem Stickers are Archipelago checks (all logically postgame)."""
    display_name = "Totem Sticker Checks"


class Dexsanity(Choice):
    """
    Adds a check for each of the 807 National Dex species (all logically
    postgame, so they never block your main progress).

    Off: no Pokedex checks.
    Caught: a check for catching each species.
    Seen: a check for seeing each species (no capture needed).
    Both: a check for seeing AND one for catching each species.

    Any setting except Off also guarantees every catchable non-legendary
    species appears in some wild slot. Legendaries, Mythicals and Ultra
    Beasts come from their usual static encounters.
    """
    display_name = "Dexsanity"
    option_off = 0
    option_caught = 1
    option_seen = 2
    option_both = 3
    alias_false = 0
    alias_true = 1
    default = 0

    @property
    def caught(self) -> bool:
        return self.value in (self.option_caught, self.option_both)

    @property
    def seen(self) -> bool:
        return self.value in (self.option_seen, self.option_both)


class RemoteItems(Toggle):
    """
    Your own items are also sent through the Archipelago server. Field
    pickups show the real item name but give nothing until the client
    delivers it. Off: your own items are placed directly in the field and
    work offline. TM pickups are always placed directly.
    """
    display_name = "Remote Items"


class TrapChance(Range):
    """Percentage of filler items replaced by Poison, Paralysis or Money Drain traps."""
    display_name = "Trap Chance (%)"
    range_start = 0
    range_end = 100
    default = 10


class RandomizeShops(Toggle):
    """
    Shuffle Poke Mart stock. TMs and the basic Poke Ball/Potion slots stay
    vanilla. On real hardware this needs Luma3DS game patching enabled.
    """
    display_name = "Randomize Shops"


# ---------------------------------------------------------------------------
# Starters & gifts
# ---------------------------------------------------------------------------

class RandomizeStarters(Choice):
    """
    The three starter Pokemon offered on Route 1.

    Vanilla: Rowlet, Litten and Popplio.
    Randomized: any non-legendary species.
    Three Stage: base forms of species with two further evolutions.
    Custom: the three species listed in Custom Starters.

    Names in the selection scene and dialogue are updated to match.
    """
    display_name = "Starters"
    option_vanilla = 0
    option_randomized = 1
    option_three_stage = 2
    option_custom = 3
    alias_false = 0
    alias_true = 1
    default = 0


class CustomStarters(OptionList):
    """
    Exactly three Pokemon, used when Starters is Custom. Use names or
    National Dex numbers (1-807), e.g. [Squirtle, Charmander, Bulbasaur].
    """
    display_name = "Custom Starters"
    default = ["Rowlet", "Litten", "Popplio"]

    def species_ids(self) -> tuple[int, ...]:
        """The three species as National Dex numbers; ValueError if invalid."""
        from .pokemon_species import species_id

        try:
            ids = tuple(species_id(value) for value in self.value)
        except ValueError as exc:
            raise ValueError(f"custom_starters: {exc}") from None
        if len(ids) != 3:
            raise ValueError(f"custom_starters must list exactly three Pokemon, got {len(ids)}.")
        return ids


class EarlyGameSafety(DefaultOnToggle):
    """
    Keeps Route 1 wild Pokemon and random starters between 250 and 400 base
    stat total, with a damaging move by level 5. Custom and vanilla starters
    are never changed.
    """
    display_name = "Early Game Safety"


class RandomizeGifts(Toggle):
    """
    Randomize gift Pokemon: revived fossils, the Eevee egg, Porygon,
    Type: Null, Magearna, Cosmog, Aerodactyl, Surfing Pikachu and Poipole.
    Never gives legendaries.
    """
    display_name = "Randomize Gift Pokemon"


# ---------------------------------------------------------------------------
# Wild Pokemon
# ---------------------------------------------------------------------------

class RandomizeEncounters(Choice):
    """
    Wild Pokemon species.

    Vanilla: unchanged.
    Randomized: each species is swapped for a random species.
    BST: each species is swapped for one of similar strength (base stat total +/-10%).
    Area 1to1: inside each area, every species gets its own distinct replacement.
    """
    display_name = "Wild Pokemon"
    option_vanilla = 0
    option_randomized = 1
    option_bst = 2
    option_area_1to1 = 3
    alias_false = 0
    alias_true = 1
    default = 1


class StandardizeEncounterRates(DefaultOnToggle):
    """
    No wild Pokemon is stuck in a rare 1%/5% slot: every species in an area
    gets at least a 20% combined appearance chance. Strongly recommended
    with Dexsanity.
    """
    display_name = "Even Wild Encounter Rates"


class RandomizeStaticEncounters(Choice):
    """
    The one-off catchable legendaries and Ultra Beasts (Tapus, postgame
    Necrozma, Ultra Space Wilds, Zygarde, Stakataka, Blacephalon). Story
    battles always keep their vanilla species.

    Vanilla: unchanged.
    Legendaries: replaced by other legendaries, Mythicals or Ultra Beasts.
    Similar Strength: replaced by a species of similar base stat total.
    Any: replaced by any species.
    """
    display_name = "Legendary & Static Encounters"
    option_vanilla = 0
    option_legendaries = 1
    option_similar_strength = 2
    option_any = 3
    default = 0


class SOSCallRate(Choice):
    """
    How often wild Pokemon call for help in SOS battles.

    Vanilla: unchanged.
    Frequent: every species calls at least sometimes.
    Always: every species calls at every opportunity.

    With Frequent or Always the client also gives you 99 Adrenaline Orbs;
    use one at the start of a chain, since the game otherwise allows only
    one ally per battle.
    """
    display_name = "SOS Call Rate"
    option_vanilla = 0
    option_frequent = 1
    option_always = 2
    default = 0


# ---------------------------------------------------------------------------
# Trainers & Totems
# ---------------------------------------------------------------------------

class RandomizeTrainers(Choice):
    """
    Every trainer's Pokemon and moves, including Trial Captains, Kahunas,
    the Elite Four and the Champion.

    Vanilla: unchanged.
    Randomized: any species.
    Similar Strength: each Pokemon is replaced by one of similar base stat total.
    """
    display_name = "Trainers"
    option_vanilla = 0
    option_randomized = 1
    option_similar_strength = 2
    alias_false = 0
    alias_true = 1
    default = 1


class TrainerLevelScaling(Range):
    """Trainer Pokemon levels in percent: 100 is vanilla, 150 is 50% higher (capped at level 100)."""
    display_name = "Trainer Level Scaling (%)"
    range_start = 50
    range_end = 200
    default = 100


class BlindTrainers(Toggle):
    """Opponent names become ??? and trainer dialogue is shuffled."""
    display_name = "Blind Trainers"


class RandomizeTotems(Choice):
    """
    Totem Pokemon (the boosted trial bosses). Levels, aura boosts and held
    items are always kept.

    Vanilla: unchanged.
    Totems Only: the Totem is randomized, the allies it calls are not.
    Totems And Allies: both are randomized, using the same strength range.
    """
    display_name = "Totem Pokemon"
    option_vanilla = 0
    option_totems_only = 1
    option_totems_and_allies = 2
    alias_false = 0
    alias_true = 2
    default = 2


class TotemScaling(Choice):
    """
    Strength of randomized Totems and their allies (base stat total).

    Progressive: grows by island - Melemele 250-399, Akala 350-449,
        Ula'ula 425-524, Poni 500-600.
    Balanced: 350-500 everywhere.
    Chaotic: 250-600 everywhere.
    """
    display_name = "Totem Strength"
    option_progressive = 0
    option_balanced = 1
    option_chaotic = 2
    default = 0


# ---------------------------------------------------------------------------
# Pokemon data
# ---------------------------------------------------------------------------

class RandomizePersonal(Toggle):
    """
    Randomize every species' types and shuffle its base stats (base stat
    total is kept). Abilities have their own option.
    """
    display_name = "Randomize Types & Base Stats"


class RandomizeAbilities(Choice):
    """
    Every species' abilities, including Hidden Abilities. Abilities tied to
    one species' mechanics (e.g. Schooling, Disguise) are never handed out.

    Vanilla: unchanged.
    Randomized: random abilities, but never Wonder Guard.
    Randomized With Wonder Guard: Wonder Guard is allowed too.
    """
    display_name = "Abilities"
    option_vanilla = 0
    option_randomized = 1
    option_randomized_with_wonder_guard = 2
    alias_false = 0
    alias_true = 1
    default = 0


class RandomizeLearnsets(Toggle):
    """
    Randomize level-up moves. Each species keeps its vanilla learn levels,
    never repeats a move, and always starts with a damaging move.
    """
    display_name = "Randomize Level-Up Moves"


class LearnsetTypeBias(Range):
    """With randomized level-up moves, the percentage of moves that match the Pokemon's own types."""
    display_name = "Level-Up Move Type Bias (%)"
    range_start = 0
    range_end = 100
    default = 0


class TMCompatibility(Choice):
    """
    Which TMs each species can learn.

    Vanilla: unchanged.
    Randomized: each species/TM pair has a 50% chance.
    Full: every species learns every TM.
    """
    display_name = "TM Compatibility"
    option_vanilla = 0
    option_randomized = 1
    option_full = 2
    default = 0


class MetronomeOnly(Toggle):
    """Every Pokemon, yours and the trainers', only knows Metronome."""
    display_name = "Metronome Only"


# ---------------------------------------------------------------------------
# Evolutions
# ---------------------------------------------------------------------------

class StandardizeTradeEvolutions(DefaultOnToggle):
    """Trade evolutions (with or without a held item) happen at level 36 instead."""
    display_name = "No Trade Evolutions"


class EaseEvolutions(DefaultOnToggle):
    """
    Friendship evolutions happen at level 25 (Eevee's day/night ones use the
    Sun/Moon Stone), and location evolutions (Magnezone, Leafeon, Glaceon...)
    use the matching stone.
    """
    display_name = "Easy Friendship & Location Evolutions"


class RandomizeEvolutions(Choice):
    """
    What each Pokemon evolves into.

    Vanilla: unchanged.
    Randomized: a random non-legendary species.
    Randomized With Legendaries: Legendaries and Mythicals are possible too.
    """
    display_name = "Evolutions"
    option_vanilla = 0
    option_randomized = 1
    option_randomized_with_legendaries = 2
    alias_false = 0
    alias_true = 1
    default = 0


class RandomizeMegas(Toggle):
    """Randomize which species Mega Evolve, into which form, and with which Mega Stone."""
    display_name = "Randomize Mega Evolutions"


# ---------------------------------------------------------------------------
# Quality of life
# ---------------------------------------------------------------------------

class ExpYieldMultiplier(Range):
    """EXP gained from battles in percent: 100 is vanilla, 200 is double."""
    display_name = "EXP Multiplier (%)"
    range_start = 100
    range_end = 500
    default = 100


class MinimumCatchRate(Range):
    """
    Raise every species' catch rate to at least this value. 3 is vanilla;
    255 means any ball always catches. High values help with Dexsanity.
    """
    display_name = "Minimum Catch Rate"
    range_start = 3
    range_end = 255
    default = 3


class MaximumHatchCycles(Range):
    """
    Cap egg hatch time in cycles (one cycle is 255 steps). 120 is vanilla;
    1 hatches every egg almost immediately.
    """
    display_name = "Maximum Egg Hatch Cycles"
    range_start = 1
    range_end = 120
    default = 120


class BaseFriendshipBoost(Choice):
    """
    Starting friendship of newly obtained Pokemon.

    Vanilla: unchanged.
    High: at least 160, close to the friendship-evolution threshold.
    Maximum: 255, so friendship evolutions trigger on the next level up.
    """
    display_name = "Starting Friendship"
    option_vanilla = 0
    option_high = 1
    option_maximum = 2
    default = 0


class ShinyOdds(Range):
    """Shiny odds as "1 in N": 4096 is vanilla, 1 makes every Pokemon shiny."""
    display_name = "Shiny Odds (1 in N)"
    range_start = 1
    range_end = 4096
    default = 4096


class WealthManagement(Choice):
    """
    Money, applied by the client while connected.

    Vanilla: unchanged.
    Rich Start: your money is set to 9,999,999 once, then left alone.
    Infinite Wealth: your money is kept at 9,999,999.
    """
    display_name = "Money"
    option_vanilla = 0
    option_rich_start = 1
    option_infinite_wealth = 2
    default = 0


class InstantText(Toggle):
    """Dialogue text appears instantly."""
    display_name = "Instant Text"


# ---------------------------------------------------------------------------
# Cosmetic
# ---------------------------------------------------------------------------

class RemoveOutlines(Toggle):
    """Remove the black outlines drawn around 3D models."""
    display_name = "Remove Model Outlines"


class RandomizeBGM(Toggle):
    """Shuffle the background music."""
    display_name = "Randomize Music"


class FollowerPokemon(Toggle):
    """
    Your lead Pokemon walks behind you in the overworld with its real model
    and animations, and hides during battles, rides, menus and cutscenes.

    The patcher installs the community "Gen VII Field Follower" 3GX plugin
    (https://gamebanana.com/mods/694400) for Azahar/Citra and Luma3DS; turn
    on the emulator's or Luma3DS's 3GX plugin loader to use it. Drawing an
    extra Pokemon costs some frame rate, so leave this off on slower PCs.
    """
    display_name = "Follower Pokemon"


# ---------------------------------------------------------------------------
# Multiworld
# ---------------------------------------------------------------------------

class DeathLink(Toggle):
    """When your whole party faints, everyone with DeathLink faints too, and vice versa."""
    display_name = "DeathLink"


@dataclass
class USUMOptions(PerGameCommonOptions):
    start_inventory_from_pool: StartInventoryPool
    # Game & Goal
    game_version: GameVersion
    goal: Goal
    # Locations & Items
    randomize_overworld_items: RandomizeOverworldItems
    randomize_hidden_items: RandomizeHiddenItems
    gift_checks: GiftChecks
    totem_stickers: TotemStickers
    dexsanity: Dexsanity
    remote_items: RemoteItems
    trap_chance: TrapChance
    randomize_shops: RandomizeShops
    # Starters & Gifts
    randomize_starters: RandomizeStarters
    custom_starters: CustomStarters
    early_game_safety: EarlyGameSafety
    randomize_gifts: RandomizeGifts
    # Wild Pokemon
    randomize_encounters: RandomizeEncounters
    standardize_encounter_rates: StandardizeEncounterRates
    randomize_static_encounters: RandomizeStaticEncounters
    sos_call_rate: SOSCallRate
    # Trainers & Totems
    randomize_trainers: RandomizeTrainers
    trainer_level_scaling: TrainerLevelScaling
    blind_trainers: BlindTrainers
    randomize_totems: RandomizeTotems
    totem_scaling: TotemScaling
    # Pokemon Data
    randomize_personal: RandomizePersonal
    randomize_abilities: RandomizeAbilities
    randomize_learnsets: RandomizeLearnsets
    learnset_type_bias: LearnsetTypeBias
    tm_compatibility: TMCompatibility
    metronome_only: MetronomeOnly
    # Evolutions
    standardize_trade_evos: StandardizeTradeEvolutions
    ease_evolutions: EaseEvolutions
    randomize_evolutions: RandomizeEvolutions
    randomize_megas: RandomizeMegas
    # Quality of Life
    exp_yield_multiplier: ExpYieldMultiplier
    minimum_catch_rate: MinimumCatchRate
    maximum_hatch_cycles: MaximumHatchCycles
    base_friendship_boost: BaseFriendshipBoost
    shiny_odds: ShinyOdds
    wealth_management: WealthManagement
    instant_text: InstantText
    # Cosmetic
    remove_outlines: RemoveOutlines
    randomize_bgm: RandomizeBGM
    follower_pokemon: FollowerPokemon
    # Multiworld
    death_link: DeathLink


OPTION_GROUPS: list[OptionGroup] = [
    OptionGroup("Game & Goal", [GameVersion, Goal]),
    OptionGroup("Locations & Items", [
        RandomizeOverworldItems, RandomizeHiddenItems, GiftChecks, TotemStickers, Dexsanity,
        RemoteItems, TrapChance, RandomizeShops,
    ]),
    OptionGroup("Starters & Gifts", [RandomizeStarters, CustomStarters, EarlyGameSafety, RandomizeGifts]),
    OptionGroup("Wild Pokemon", [
        RandomizeEncounters, StandardizeEncounterRates, RandomizeStaticEncounters, SOSCallRate,
    ]),
    OptionGroup("Trainers & Totems", [
        RandomizeTrainers, TrainerLevelScaling, BlindTrainers, RandomizeTotems, TotemScaling,
    ]),
    OptionGroup("Pokemon Data", [
        RandomizePersonal, RandomizeAbilities, RandomizeLearnsets, LearnsetTypeBias, TMCompatibility,
        MetronomeOnly,
    ]),
    OptionGroup("Evolutions", [StandardizeTradeEvolutions, EaseEvolutions, RandomizeEvolutions, RandomizeMegas]),
    OptionGroup("Quality of Life", [
        ExpYieldMultiplier, MinimumCatchRate, MaximumHatchCycles, BaseFriendshipBoost, ShinyOdds,
        WealthManagement, InstantText,
    ]),
    OptionGroup("Cosmetic", [RemoveOutlines, RandomizeBGM, FollowerPokemon]),
    OptionGroup("Multiworld", [DeathLink]),
]

# Every option except the AP-internal start inventory goes into slot data so the
# client and patcher see exactly what generation used.
SLOT_DATA_OPTION_NAMES: tuple[str, ...] = tuple(
    name for name in USUMOptions.__annotations__
    if name not in {"start_inventory_from_pool", "local_items", "non_local_items", "start_inventory",
                    "start_hints", "start_location_hints", "exclude_locations", "priority_locations",
                    "item_links", "plando_items", "progression_balancing", "accessibility"}
)
