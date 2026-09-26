from . import USUMTestBase
from BaseClasses import CollectionState
from ..randomize_encounters import LEGENDARY_MYTHICAL_ULTRABEAST_IDS
from ..randomize_starters import EARLY_GAME_SAFE_SPECIES
from ..totem_randomizer import SPECIES_BST


class TestPokedexGates(USUMTestBase):
    options = {
        "pokedex_gates": 1,
        "virtual_progression_gates": 0,
        "strict_trial_logic": 0,
    }

    def test_diplomas_gate_island_progression(self) -> None:
        cases = (
            ("Sail to Akala Island", "Melemele Dex Diploma", ("Tauros Charge",)),
            (
                "Sail to Ula'ula Island",
                "Akala Dex Diploma",
                ("Stoutland Search", "Charizard Glide"),
            ),
            (
                "Sail to Poni Island",
                "Ula'ula Dex Diploma",
                ("Mudsdale Gallop", "Sharpedo Jet"),
            ),
        )
        for entrance, diploma, rides in cases:
            with self.subTest(entrance=entrance):
                state = CollectionState(self.multiworld)
                for ride in rides:
                    state.add_item(ride, self.player)
                rule = self.multiworld.get_entrance(entrance, self.player).access_rule
                self.assertFalse(rule(state))
                state.add_item(diploma, self.player)
                self.assertTrue(rule(state))

    def test_alola_diploma_gates_completion(self) -> None:
        state = CollectionState(self.multiworld)
        state.add_item("Machamp Shove", self.player)
        condition = self.multiworld.completion_condition[self.player]
        self.assertFalse(condition(state))
        state.add_item("Alola Pokedex Diploma", self.player)
        self.assertTrue(condition(state))


class TestRoadblockRules(USUMTestBase):
    options = {"virtual_progression_gates": 0}

    def test_aether_keycard_and_skull_emblem(self) -> None:
        for region, item in (
            ("Aether Paradise", "Aether Keycard"),
            ("Po Town", "Skull Emblem"),
        ):
            with self.subTest(region=region):
                self.multiworld.state = type(self.multiworld.state)(self.multiworld)
                self.collect_all_but(item)
                self.assertFalse(self.can_reach_region(region))
                self.collect_by_name(item)
                self.assertTrue(self.can_reach_region(region))


class TestEarlyGameSafety(USUMTestBase):
    options = {"early_game_safety": 1}

    def test_safe_species_pool_is_mathematically_valid(self) -> None:
        self.assertTrue(EARLY_GAME_SAFE_SPECIES)
        for species in EARLY_GAME_SAFE_SPECIES:
            with self.subTest(species=species):
                self.assertGreaterEqual(SPECIES_BST[species - 1], 250)
                self.assertLessEqual(SPECIES_BST[species - 1], 400)
                self.assertNotIn(species, LEGENDARY_MYTHICAL_ULTRABEAST_IDS)
