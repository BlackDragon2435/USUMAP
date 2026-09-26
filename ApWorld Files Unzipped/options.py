"""
options.py
==========
Player-facing YAML options for the Pokemon Ultra Sun/Ultra Moon apworld.

The randomizer toggles (including starters, Totems, and SOS allies), plus supporting
options those modules already know how to use:
  - game_version: needed to pick the right encdata GARC index + Title ID
  - allow_legendary_evolutions: the "specific setting" gate requested when
    evolution_randomizer.py was originally written
  - dexsanity / virtual_progression_gates / standardize_encounter_rates:
    see their own docstrings below

Plus 7 granular, slider-based Quality of Life options (Range/Choice, not
plain Toggles) that let a player dial in exactly how forgiving their
playthrough is, rather than an all-or-nothing switch:
  - exp_yield_multiplier / minimum_catch_rate / maximum_hatch_cycles:
    Range sliders applied deterministically to every species row in the
    Personal GARC by personal_randomizer.py's apply_* functions,
    independent of whether randomize_personal (ability/type/stat
    randomization) is also on.
  - base_friendship_boost / sos_call_rate: 3-way Choices, same GARC/module.
  - shiny_odds: a "1 shiny in N" Range that is NOT a GARC patch at all -
    shiny rates are hardcoded in the ARM executable, so shiny_patcher.py
    rewrites the PID-reroll instruction in the ExeFS code.bin, which the
    client patcher decompresses out of the player's own game image.
  - wealth_management: a 3-way Choice enforced LIVE by
    usum_memory_client.py (money is runtime save-memory, not a GARC
    field - see that module's memory_poll_loop()).

All of the above are ordinary Archipelago YAML options: running the
Archipelago "Generate Template Options"/options-creator webpage (or
`python Launcher.py`'s "Open Player Options" flow) against this apworld
autogenerates a fully-commented YAML for a player, with each option's
docstring shown as an inline explanation and every valid value/range
listed - nothing extra to configure. See the display_name/docstring on
each option class below; those are exactly what shows up in that
generated YAML and in the web options page.
"""

from __future__ import annotations

from dataclasses import dataclass

from Options import Choice, DefaultOnToggle, PerGameCommonOptions, Range, StartInventoryPool, Toggle


class RandomizeEncounters(DefaultOnToggle):
    """Randomize wild Pokemon encounter species using randomize_encounters.py (the 'encdata' GARC)."""
    display_name = "Randomize Wild Encounters"


class RandomizeTrainers(DefaultOnToggle):
    """Randomize trainer Pokemon species and movesets using trainer_randomizer.py (the 'trpoke' GARC)."""
    display_name = "Randomize Trainer Pokemon"


class RandomizeItems(DefaultOnToggle):
    """Convert TM/HM and Key Item entries into Archipelago placeholders using item_randomizer.py (the 'item' GARC)."""
    display_name = "Randomize Items"


class RandomizeOverworldItems(Toggle):
    """Add visible ground Poké Ball pickups as Archipelago locations."""
    display_name = "Randomize Overworld Items"


class RandomizeHiddenItems(Toggle):
    """Add hidden-item pickups as Archipelago locations."""
    display_name = "Randomize Hidden Items"


class RandomizeEvolutions(Toggle):
    """Randomize every Pokemon's evolution target species using evolution_randomizer.py (the 'evolution' GARC)."""
    display_name = "Randomize Evolutions"


class StandardizeTradeEvolutions(DefaultOnToggle):
    """
    Replace every trade-based evolution, including held-item and paired
    trades, with a level-36 evolution. The evolved species is unchanged,
    so the full Pokedex is obtainable without another player or console.
    """
    display_name = "Standardize Trade Evolutions"


class RandomizeMegas(Toggle):
    """Randomize which species Mega Evolve, into which form, and which Mega Stone triggers it, using mega_randomizer.py (the 'megaevo' GARC)."""
    display_name = "Randomize Mega Evolutions"


class RandomizePersonal(Toggle):
    """
    Randomize Abilities, Types, and BST-preserving Base Stats using
    personal_randomizer.py (the 'personal' GARC).

    This is the all-in-one switch. If you only want abilities shuffled and
    would rather keep vanilla types and base stats, leave this off and use
    the separate Randomize Abilities option instead.
    """
    display_name = "Randomize Personal Data"


class VirtualProgressionGates(DefaultOnToggle):
    """
    Add 15 extra Archipelago-only progression items (4 Kahuna Medallions,
    7 Trial Captain Emblems, 4 Elite Four Tickets - all real Alola
    character names, see items.py) to the pool, and require them
    alongside the existing Ride Pager/ride-ability items to leave each
    island and to finish the game. Significantly increases the number of
    items required for progression. usum_memory_client.py actively
    enforces the 4 Kahuna Medallion gates live in-game (see its
    HOSTAGE_FLAG_GATES) by holding the real ride-ability event flag(s)
    for that island transition forced False until the matching Medallion
    is received back from the Archipelago server, then releasing it.
    Trial Captain Emblems/Elite Four Tickets have no known distinct real
    per-NPC event flag in the available PKHeX data, so they are not
    individually hostage-enforced in-game (see that module's docstring);
    they still count fully as logic-gating items.
    """
    display_name = "Virtual Progression Gates"


class StandardizeEncounterRates(DefaultOnToggle):
    """
    When randomize_encounters.py randomizes the wild encounter GARC, also
    flatten each area's base wild-encounter slot group so no species is
    stuck at a rare (1%/5%) appearance rate: species are duplicated across
    multiple slots of the same grass/cave patch until every species
    present has a combined appearance chance of at least 20% (the real
    Rates[] percentages themselves are never altered - only which species
    occupies which slot).

    Dexsanity's Guaranteed Deal is independent of this option and still
    assigns every eligible species a wild slot when this is off. Leave this
    on to make those guaranteed species substantially easier to find.
    """
    display_name = "Standardize Wild Encounter Rates"


class Dexsanity(Toggle):
    """
    Add a location check for catching/registering each of the 807 real
    Generation 7 National Pokedex species as caught (Bulbasaur through
    Zeraora - see pokemon_species.py). Off by default since it adds 807
    extra locations/filler items to the pool. Tracked live by
    usum_memory_client.py via the real Zukan7 "caught" bitflag array (see
    its read_pokedex_caught()).

    Enabling Dexsanity automatically activates the wild-encounter
    Guaranteed Deal even if Randomize Wild Encounters is off: every eligible
    species is assigned one real wild slot before any species repeats.
    Legendary/Mythical/Ultra Beast species remain excluded unless the
    explicitly unstable Wild Legendaries option is also enabled.
    """
    display_name = "Dexsanity"


class SeenDexsanity(Toggle):
    """
    Add 807 "See <Species>" checks, one for each National Dex species.
    A check clears when the species is registered as seen in the Pokédex;
    no capture is required. Enables the Guaranteed Deal encounter pool.
    Independent of caught Dexsanity: enabling both adds both sets of checks.
    Pokédex diploma gates still count caught species, not seen species.
    """
    display_name = "Seen Dexsanity"


class AllowLegendaryEvolutions(Toggle):
    """
    If off (default), Randomize Evolutions will never pick a Legendary or
    Mythical species (Legendary_USUM/Mythical_USUM) as an evolution target.
    Enable this to allow Pokemon to evolve into Legendaries/Mythicals.
    """
    display_name = "Allow Legendary Evolution Targets"


# ---------------------------------------------------------------------------
# Quality of Life sliders (personal_randomizer.py's apply_exp_yield_multiplier/
# apply_minimum_catch_rate/apply_maximum_hatch_cycles/apply_friendship_boost).
# Unlike the randomizer toggles above, these are deterministic Range/Choice
# adjustments (no RNG) applied to every real species row in the Personal
# GARC, independent of whether "Randomize Personal Data" is also enabled.
# ---------------------------------------------------------------------------

class ExpYieldMultiplier(Range):
    """
    Percentage to scale every species' Base EXP Yield by. 100 = vanilla
    EXP gain. 200 = double EXP from every battle. 500 = quintuple EXP -
    useful for a short, level-focused playthrough. Values are clamped so
    the underlying game field can never overflow/wrap around.
    """
    display_name = "EXP Yield Multiplier (%)"
    range_start = 100
    range_end = 500
    default = 100


class MinimumCatchRate(Range):
    """
    Floors every species' Catch Rate up to at least this value (vanilla
    Catch Rates as low as 3 exist for some Legendaries/late-game
    Pokemon). 3 = vanilla catch rates, unchanged. 255 = every species is
    guaranteed to be caught with a single throw of any Poke Ball,
    strongly recommended if you're also playing with Dexsanity on so
    catching the full Pokedex doesn't require farming rare candy/status
    effects against a stubborn wild Pokemon.
    """
    display_name = "Minimum Catch Rate"
    range_start = 3
    range_end = 255
    default = 3


class MaximumHatchCycles(Range):
    """
    Caps every species' Egg Hatch Cycles (1 cycle = 255 steps) down to at
    most this value. 120 = vanilla hatch times, unchanged (some
    Legendary/baby Pokemon eggs vanilla-take up to 120 cycles = over
    30,000 steps). 1 = every egg hatches after a single cycle (255
    steps), making breeding essentially instant.
    """
    display_name = "Maximum Egg Hatch Cycles"
    range_start = 1
    range_end = 120
    default = 120


class BaseFriendshipBoost(Choice):
    """
    Vanilla: no change to any species' starting Base Friendship.
    High: floors every species' Base Friendship up to at least 160, the
        real threshold most friendship-evolution methods check (e.g.
        Golbat -> Crobat, Riolu -> Lucario) - those species can still
        take a little playtime to tip over the edge from normal play,
        but never start from a cold, low value.
    Maximum: sets every species' Base Friendship to 255 (the real
        maximum), so any friendship-evolution species evolves on its
        very next level up with zero extra effort.
    """
    display_name = "Base Friendship Boost"
    option_vanilla = 0
    option_high = 1
    option_maximum = 2
    default = 0


class SOSCallRate(Choice):
    """
    How often wild Pokemon call for help (SOS battles), applied to every
    species' SOS Call Rate byte in the Personal GARC.

    Vanilla: no change - each species keeps its own (often very low)
        native call rate.
    Frequent: floors every species' call rate up to at least 15, the same
        value pk3DS's own "Modify SOS Call Rate" tool pre-fills. Noticeably
        faster chaining while still leaving plenty of call-free turns.
    Always: sets every species' call rate to 255 (the real maximum for
        this byte), so essentially every wild Pokemon calls for help at
        every eligible opportunity.

    Important USUM rule: call rate and the Adrenaline Orb are two separate
    mechanics. The byte changed here controls the chance to call and the
    chance that an ally answers. USUM still allows only one successful ally
    per battle until the player uses an Adrenaline Orb. When either boosted
    mode is selected, the Archipelago client supplies 99 Adrenaline Orbs
    once it finds the player's save; use one at the start of each chain to
    remove that one-ally cap. A statused wild Pokemon still cannot call.

    SOS chaining is the only in-game source of Hidden Abilities, egg moves
    and several evolution-only species, so this makes those drastically
    faster to obtain in a full Dexsanity run.
    """
    display_name = "SOS Call Rate"
    option_vanilla = 0
    option_frequent = 1
    option_always = 2
    default = 0


class RandomizeStarters(Toggle):
    """
    Randomize the three gift starter Pokemon Kukui/Hala offer you, using
    randomize_starters.py (the 'StaticPokemon' GARC, a/1/5/9).

    This replicates Universal Pokemon Randomizer ZX's own Gen 7 logic
    (Gen7RomHandler.setStarters()), which byte-replaces the species ID in
    the first three 0x14-byte gift records - it does NOT need the memory
    client, and it is baked straight into the LayeredFS patch.

    The encrypted StoryText banks are patched alongside the gift records,
    so the three randomized species names are visible before the player
    chooses. English descriptions and confirmations are also updated.
    Legendaries/Mythicals/Ultra Beasts are never chosen.
    """
    display_name = "Randomize Starters"


class RandomizeTotems(DefaultOnToggle):
    """
    Randomize all Totem Pokemon in Ultra Sun/Ultra Moon while preserving
    their original levels, aura stat boosts, held items, battle flags, and
    SOS ally references. This is an offline StaticPokemon GARC patch and
    adds no runtime polling or emulator overhead.
    """
    display_name = "Randomize Totem Pokemon"


class TotemScaling(Choice):
    """
    Controls the strength pools used for randomized Totems and their allies.

    Progressive uses island-based BST bands: Melemele 250-399, Akala
    350-449, Ula'ula 425-524, and Poni 500-600. Balanced uses 350-500 on
    every island. Chaotic uses 250-600 everywhere. Legendary, Mythical,
    and Ultra Beast species are excluded from every mode.
    """
    display_name = "Totem Strength Scaling"
    option_progressive = 0
    option_balanced = 1
    option_chaotic = 2
    default = 0


class RandomizeTotemAllies(DefaultOnToggle):
    """Randomize each Totem battle's SOS allies using the same strength pool as its Totem."""
    display_name = "Randomize Totem SOS Allies"


class RandomizeBGM(Toggle):
    """
    Shuffle USUM's streamed background music by permuting the external
    BCSTM file pointers in niji_sound.bcsar. Sound effects, cries, voices,
    and the music streams themselves are untouched, keeping the LayeredFS
    output small.
    """
    display_name = "Randomize Background Music"


class InstantText(Toggle):
    """Force dialogue text to render instantly using a guarded code.bin patch."""
    display_name = "Instant Text"


class RemoveOutlines(Toggle):
    """Disable the heavy black outlines around 3D models using a guarded code.bin patch."""
    display_name = "Remove 3D Model Outlines"


class ShinyOdds(Range):
    """
    Shiny encounter odds, expressed as "1 shiny in every N Pokemon".

    4096 is vanilla (no patch is applied at all at this value). Lower
    numbers are shinier - e.g. 512 is roughly Shiny-Charm-plus territory,
    64 makes shinies a regular occurrence, and 1 patches the shiny check
    branch itself so that every single Pokemon is shiny.

    Unlike every other option here, shiny odds are hardcoded in the game's
    ARM executable rather than in a GARC, so the client patcher rewrites
    the ExeFS code.bin instead. It decompresses the executable straight out
    of your .3ds/.cia automatically - nothing extra to set up - and ships
    the patched code.bin in the same LayeredFS mod folder as the romfs
    files. (Patch logic mirrors pk3DS's ShinyRate.cs, which turns the
    engine's PID reroll count into a constant.)
    """
    display_name = "Shiny Odds (1 in N)"
    range_start = 1
    range_end = 4096
    default = 4096


class WealthManagement(Choice):
    """
    Vanilla: no change - money behaves exactly like a normal playthrough.
    Rich_Start: the memory client (usum_memory_client.py) sets your Poke
        Dollars to the real in-game maximum (9,999,999) exactly once,
        the first time it detects your save, then leaves your money
        alone for the rest of the playthrough - a one-time head start,
        not an ongoing freeze.
    Infinite_Wealth: the memory client continuously overwrites your Poke
        Dollars back to 9,999,999 on every single polling cycle (about
        once per second) for the entire playthrough, effectively
        freezing your money at the cap permanently. Note this is a
        LIVE, in-game-memory effect enforced by usum_memory_client.py
        while it's running and connected - it is not baked into the
        LayeredFS GARC patch itself, so it only applies while the
        Archipelago client is attached to a running game.
    """
    display_name = "Wealth Management"
    option_vanilla = 0
    option_rich_start = 1
    option_infinite_wealth = 2
    default = 0


class RandomizeAbilities(Toggle):
    """
    Randomizes every species' Ability 1, Ability 2 and Hidden Ability
    independently of their types and base stats.

    This is the ability half of Randomize Personal split out on its own, so
    you can shake up abilities while leaving types and base stats vanilla.
    Turning on Randomize Personal already includes ability randomization -
    this option is only needed if you want abilities and nothing else.

    Abilities that the engine hardcodes to a specific species are never
    rolled (see MECHANIC_LOCKED_ABILITY_IDS in personal_randomizer.py).
    """
    display_name = "Randomize Abilities"


class RandomizeLearnsets(Toggle):
    """
    Randomizes every species' level-up moves.

    Each Pokemon keeps its vanilla level schedule exactly - it still learns
    the same number of moves at the same levels - but which move it learns
    at each of those levels is randomized. No move repeats within a single
    species' moveset.

    The earliest move a species learns is always a damaging attacking move,
    so a starter can never roll four status moves and leave you unable to
    win a battle or weaken anything to catch it. Z-Moves and Struggle are
    never handed out, since they aren't usable as ordinary moves.

    Patches the level-up GARC a/0/1/3.
    """
    display_name = "Randomize Level-Up Moves"


class WildLegendaries(Toggle):
    """
    Allows Legendary, Mythical and Ultra Beast species to be shuffled INTO
    ordinary wild encounter slots (and, with Dexsanity on, into the
    guaranteed full-Dex deal).

    *** READ THIS BEFORE ENABLING - THIS OPTION CAN CRASH YOUR GAME. ***

    These species have no "wandering wild Pokemon" overworld actor baked
    into the ROM; vanilla only ever spawns them through scripted static
    encounters, which use a completely different loading path. When a zone
    loads and tries to pre-render its wandering-Pokemon pool, a legendary
    in an ordinary grass/cave slot dereferences a null asset pointer and
    the game hangs. This is the exact cause of the previously reported
    "unmapped Read16 @ 0x0000000A" / Cosmog crash, which is why these 79
    species are excluded by default.

    Leave this OFF unless you specifically want to gamble on it. It is
    offered because it is what makes a true 807/807 Dexsanity deal
    possible: with it off the guaranteed deal covers 728 species, and the
    remaining 79 legendaries are only obtainable from their normal static
    encounters.
    """
    display_name = "Wild Legendaries (unstable)"


class PokedexGates(Toggle):
    """Require 50/150/300/500 caught species for Akala/Ula'ula/Poni/the League."""
    display_name = "Pokedex Completion Gates"


class StrictTrialLogic(Toggle):
    """Add all 18 type Z-Crystals and require key crystals for later trials."""
    display_name = "Strict Trial and Z-Crystal Logic"


class DeathLink(Toggle):
    """Share natural party blackouts with other DeathLink-enabled players."""
    display_name = "DeathLink"


class TrapChance(Range):
    """Percentage of eligible filler items replaced by Poison, Paralysis, or Money Drain traps."""
    display_name = "Trap Chance (%)"
    range_start = 0
    range_end = 100
    default = 10


class EarlyGameSafety(Toggle):
    """Keep Route 1 and starter species between 250-400 BST with a safe damaging move by level 5."""
    display_name = "Early Game Safety"
    default = 1


class BlindTrainers(Toggle):
    """Replace opponent names with ??? and shuffle their dialogue."""
    display_name = "Blind Trainers"


class MetronomeOnly(Toggle):
    """Replace every species and trainer moveset with Metronome."""
    display_name = "Extreme Metronome Mode"


class GameVersion(Choice):
    """Which game you're generating a LayeredFS patch for. Determines the wild-encounter GARC index and output Title ID."""
    display_name = "Game Version"
    option_ultra_sun = 0
    option_ultra_moon = 1
    default = 0


@dataclass
class USUMOptions(PerGameCommonOptions):
    start_inventory_from_pool: StartInventoryPool
    randomize_encounters: RandomizeEncounters
    randomize_trainers: RandomizeTrainers
    randomize_items: RandomizeItems
    randomize_overworld_items: RandomizeOverworldItems
    randomize_hidden_items: RandomizeHiddenItems
    randomize_evolutions: RandomizeEvolutions
    standardize_trade_evos: StandardizeTradeEvolutions
    randomize_megas: RandomizeMegas
    randomize_personal: RandomizePersonal
    randomize_abilities: RandomizeAbilities
    randomize_learnsets: RandomizeLearnsets
    randomize_starters: RandomizeStarters
    randomize_totems: RandomizeTotems
    totem_scaling: TotemScaling
    randomize_totem_allies: RandomizeTotemAllies
    randomize_bgm: RandomizeBGM
    instant_text: InstantText
    remove_outlines: RemoveOutlines
    dexsanity: Dexsanity
    seen_dexsanity: SeenDexsanity
    virtual_progression_gates: VirtualProgressionGates
    standardize_encounter_rates: StandardizeEncounterRates
    allow_legendary_evolutions: AllowLegendaryEvolutions
    wild_legendaries: WildLegendaries
    exp_yield_multiplier: ExpYieldMultiplier
    minimum_catch_rate: MinimumCatchRate
    maximum_hatch_cycles: MaximumHatchCycles
    base_friendship_boost: BaseFriendshipBoost
    sos_call_rate: SOSCallRate
    shiny_odds: ShinyOdds
    wealth_management: WealthManagement
    pokedex_gates: PokedexGates
    strict_trial_logic: StrictTrialLogic
    death_link: DeathLink
    trap_chance: TrapChance
    early_game_safety: EarlyGameSafety
    blind_trainers: BlindTrainers
    metronome_only: MetronomeOnly
    game_version: GameVersion


# Slot-data keys, kept here so __init__.py's fill_slot_data() and this
# module stay in sync without repeating the option name list twice.
SLOT_DATA_OPTION_NAMES = (
    "randomize_encounters",
    "randomize_trainers",
    "randomize_items",
    "randomize_overworld_items",
    "randomize_hidden_items",
    "randomize_evolutions",
    "standardize_trade_evos",
    "randomize_megas",
    "randomize_personal",
    "randomize_abilities",
    "randomize_learnsets",
    "randomize_starters",
    "randomize_totems",
    "totem_scaling",
    "randomize_totem_allies",
    "randomize_bgm",
    "instant_text",
    "remove_outlines",
    "dexsanity",
    "seen_dexsanity",
    "virtual_progression_gates",
    "standardize_encounter_rates",
    "allow_legendary_evolutions",
    "wild_legendaries",
    "exp_yield_multiplier",
    "minimum_catch_rate",
    "maximum_hatch_cycles",
    "base_friendship_boost",
    "sos_call_rate",
    "shiny_odds",
    "wealth_management",
    "pokedex_gates",
    "strict_trial_logic",
    "death_link",
    "trap_chance",
    "early_game_safety",
    "blind_trainers",
    "metronome_only",
    "game_version",
)
