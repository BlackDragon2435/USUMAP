"""
pokemon_species.py
===================
Real National Pokedex species names for Generation 7 (Bulbasaur #1 through
Zeraora #807, the last species Ultra Sun/Ultra Moon's Pokedex tracks).

Extracted verbatim (not retyped/guessed) from PKHeX''s own bundled species
name resource, `PKHeX.Core/Resources/text/other/en/text_Species_en.txt`
(that file is 0-indexed with line 1 == species 0 == "Egg"; this list starts
at line 2 == species 1 == Bulbasaur, so `NATIONAL_DEX_SPECIES_NAMES[i]` is
species `i + 1`'s real name).

This is what backs items.py/locations.py's Dexsanity check names, and what
usum_memory_client.py's `read_pokedex_caught()` cross-references by index
when reporting which species a real, live Zukan7 "caught" bit corresponds
to (PKHeX.Core/Saves/Substructures/PokeDex/Zukan7.cs's
`GetCaught(species) => GetFlag(OFS_CAUGHT, species - 1)` - i.e. the same
"species id - 1 == bit index" convention this list already uses for its
own indexing).
"""

from __future__ import annotations

NATIONAL_DEX_SPECIES_NAMES: list[str] = [
    "Bulbasaur", "Ivysaur", "Venusaur", "Charmander", "Charmeleon", "Charizard",
    "Squirtle", "Wartortle", "Blastoise", "Caterpie", "Metapod", "Butterfree",
    "Weedle", "Kakuna", "Beedrill", "Pidgey", "Pidgeotto", "Pidgeot",
    "Rattata", "Raticate", "Spearow", "Fearow", "Ekans", "Arbok",
    "Pikachu", "Raichu", "Sandshrew", "Sandslash", "Nidoran♀", "Nidorina",
    "Nidoqueen", "Nidoran♂", "Nidorino", "Nidoking", "Clefairy", "Clefable",
    "Vulpix", "Ninetales", "Jigglypuff", "Wigglytuff", "Zubat", "Golbat",
    "Oddish", "Gloom", "Vileplume", "Paras", "Parasect", "Venonat",
    "Venomoth", "Diglett", "Dugtrio", "Meowth", "Persian", "Psyduck",
    "Golduck", "Mankey", "Primeape", "Growlithe", "Arcanine", "Poliwag",
    "Poliwhirl", "Poliwrath", "Abra", "Kadabra", "Alakazam", "Machop",
    "Machoke", "Machamp", "Bellsprout", "Weepinbell", "Victreebel", "Tentacool",
    "Tentacruel", "Geodude", "Graveler", "Golem", "Ponyta", "Rapidash",
    "Slowpoke", "Slowbro", "Magnemite", "Magneton", "Farfetch’d", "Doduo",
    "Dodrio", "Seel", "Dewgong", "Grimer", "Muk", "Shellder",
    "Cloyster", "Gastly", "Haunter", "Gengar", "Onix", "Drowzee",
    "Hypno", "Krabby", "Kingler", "Voltorb", "Electrode", "Exeggcute",
    "Exeggutor", "Cubone", "Marowak", "Hitmonlee", "Hitmonchan", "Lickitung",
    "Koffing", "Weezing", "Rhyhorn", "Rhydon", "Chansey", "Tangela",
    "Kangaskhan", "Horsea", "Seadra", "Goldeen", "Seaking", "Staryu",
    "Starmie", "Mr. Mime", "Scyther", "Jynx", "Electabuzz", "Magmar",
    "Pinsir", "Tauros", "Magikarp", "Gyarados", "Lapras", "Ditto",
    "Eevee", "Vaporeon", "Jolteon", "Flareon", "Porygon", "Omanyte",
    "Omastar", "Kabuto", "Kabutops", "Aerodactyl", "Snorlax", "Articuno",
    "Zapdos", "Moltres", "Dratini", "Dragonair", "Dragonite", "Mewtwo",
    "Mew", "Chikorita", "Bayleef", "Meganium", "Cyndaquil", "Quilava",
    "Typhlosion", "Totodile", "Croconaw", "Feraligatr", "Sentret", "Furret",
    "Hoothoot", "Noctowl", "Ledyba", "Ledian", "Spinarak", "Ariados",
    "Crobat", "Chinchou", "Lanturn", "Pichu", "Cleffa", "Igglybuff",
    "Togepi", "Togetic", "Natu", "Xatu", "Mareep", "Flaaffy",
    "Ampharos", "Bellossom", "Marill", "Azumarill", "Sudowoodo", "Politoed",
    "Hoppip", "Skiploom", "Jumpluff", "Aipom", "Sunkern", "Sunflora",
    "Yanma", "Wooper", "Quagsire", "Espeon", "Umbreon", "Murkrow",
    "Slowking", "Misdreavus", "Unown", "Wobbuffet", "Girafarig", "Pineco",
    "Forretress", "Dunsparce", "Gligar", "Steelix", "Snubbull", "Granbull",
    "Qwilfish", "Scizor", "Shuckle", "Heracross", "Sneasel", "Teddiursa",
    "Ursaring", "Slugma", "Magcargo", "Swinub", "Piloswine", "Corsola",
    "Remoraid", "Octillery", "Delibird", "Mantine", "Skarmory", "Houndour",
    "Houndoom", "Kingdra", "Phanpy", "Donphan", "Porygon2", "Stantler",
    "Smeargle", "Tyrogue", "Hitmontop", "Smoochum", "Elekid", "Magby",
    "Miltank", "Blissey", "Raikou", "Entei", "Suicune", "Larvitar",
    "Pupitar", "Tyranitar", "Lugia", "Ho-Oh", "Celebi", "Treecko",
    "Grovyle", "Sceptile", "Torchic", "Combusken", "Blaziken", "Mudkip",
    "Marshtomp", "Swampert", "Poochyena", "Mightyena", "Zigzagoon", "Linoone",
    "Wurmple", "Silcoon", "Beautifly", "Cascoon", "Dustox", "Lotad",
    "Lombre", "Ludicolo", "Seedot", "Nuzleaf", "Shiftry", "Taillow",
    "Swellow", "Wingull", "Pelipper", "Ralts", "Kirlia", "Gardevoir",
    "Surskit", "Masquerain", "Shroomish", "Breloom", "Slakoth", "Vigoroth",
    "Slaking", "Nincada", "Ninjask", "Shedinja", "Whismur", "Loudred",
    "Exploud", "Makuhita", "Hariyama", "Azurill", "Nosepass", "Skitty",
    "Delcatty", "Sableye", "Mawile", "Aron", "Lairon", "Aggron",
    "Meditite", "Medicham", "Electrike", "Manectric", "Plusle", "Minun",
    "Volbeat", "Illumise", "Roselia", "Gulpin", "Swalot", "Carvanha",
    "Sharpedo", "Wailmer", "Wailord", "Numel", "Camerupt", "Torkoal",
    "Spoink", "Grumpig", "Spinda", "Trapinch", "Vibrava", "Flygon",
    "Cacnea", "Cacturne", "Swablu", "Altaria", "Zangoose", "Seviper",
    "Lunatone", "Solrock", "Barboach", "Whiscash", "Corphish", "Crawdaunt",
    "Baltoy", "Claydol", "Lileep", "Cradily", "Anorith", "Armaldo",
    "Feebas", "Milotic", "Castform", "Kecleon", "Shuppet", "Banette",
    "Duskull", "Dusclops", "Tropius", "Chimecho", "Absol", "Wynaut",
    "Snorunt", "Glalie", "Spheal", "Sealeo", "Walrein", "Clamperl",
    "Huntail", "Gorebyss", "Relicanth", "Luvdisc", "Bagon", "Shelgon",
    "Salamence", "Beldum", "Metang", "Metagross", "Regirock", "Regice",
    "Registeel", "Latias", "Latios", "Kyogre", "Groudon", "Rayquaza",
    "Jirachi", "Deoxys", "Turtwig", "Grotle", "Torterra", "Chimchar",
    "Monferno", "Infernape", "Piplup", "Prinplup", "Empoleon", "Starly",
    "Staravia", "Staraptor", "Bidoof", "Bibarel", "Kricketot", "Kricketune",
    "Shinx", "Luxio", "Luxray", "Budew", "Roserade", "Cranidos",
    "Rampardos", "Shieldon", "Bastiodon", "Burmy", "Wormadam", "Mothim",
    "Combee", "Vespiquen", "Pachirisu", "Buizel", "Floatzel", "Cherubi",
    "Cherrim", "Shellos", "Gastrodon", "Ambipom", "Drifloon", "Drifblim",
    "Buneary", "Lopunny", "Mismagius", "Honchkrow", "Glameow", "Purugly",
    "Chingling", "Stunky", "Skuntank", "Bronzor", "Bronzong", "Bonsly",
    "Mime Jr.", "Happiny", "Chatot", "Spiritomb", "Gible", "Gabite",
    "Garchomp", "Munchlax", "Riolu", "Lucario", "Hippopotas", "Hippowdon",
    "Skorupi", "Drapion", "Croagunk", "Toxicroak", "Carnivine", "Finneon",
    "Lumineon", "Mantyke", "Snover", "Abomasnow", "Weavile", "Magnezone",
    "Lickilicky", "Rhyperior", "Tangrowth", "Electivire", "Magmortar", "Togekiss",
    "Yanmega", "Leafeon", "Glaceon", "Gliscor", "Mamoswine", "Porygon-Z",
    "Gallade", "Probopass", "Dusknoir", "Froslass", "Rotom", "Uxie",
    "Mesprit", "Azelf", "Dialga", "Palkia", "Heatran", "Regigigas",
    "Giratina", "Cresselia", "Phione", "Manaphy", "Darkrai", "Shaymin",
    "Arceus", "Victini", "Snivy", "Servine", "Serperior", "Tepig",
    "Pignite", "Emboar", "Oshawott", "Dewott", "Samurott", "Patrat",
    "Watchog", "Lillipup", "Herdier", "Stoutland", "Purrloin", "Liepard",
    "Pansage", "Simisage", "Pansear", "Simisear", "Panpour", "Simipour",
    "Munna", "Musharna", "Pidove", "Tranquill", "Unfezant", "Blitzle",
    "Zebstrika", "Roggenrola", "Boldore", "Gigalith", "Woobat", "Swoobat",
    "Drilbur", "Excadrill", "Audino", "Timburr", "Gurdurr", "Conkeldurr",
    "Tympole", "Palpitoad", "Seismitoad", "Throh", "Sawk", "Sewaddle",
    "Swadloon", "Leavanny", "Venipede", "Whirlipede", "Scolipede", "Cottonee",
    "Whimsicott", "Petilil", "Lilligant", "Basculin", "Sandile", "Krokorok",
    "Krookodile", "Darumaka", "Darmanitan", "Maractus", "Dwebble", "Crustle",
    "Scraggy", "Scrafty", "Sigilyph", "Yamask", "Cofagrigus", "Tirtouga",
    "Carracosta", "Archen", "Archeops", "Trubbish", "Garbodor", "Zorua",
    "Zoroark", "Minccino", "Cinccino", "Gothita", "Gothorita", "Gothitelle",
    "Solosis", "Duosion", "Reuniclus", "Ducklett", "Swanna", "Vanillite",
    "Vanillish", "Vanilluxe", "Deerling", "Sawsbuck", "Emolga", "Karrablast",
    "Escavalier", "Foongus", "Amoonguss", "Frillish", "Jellicent", "Alomomola",
    "Joltik", "Galvantula", "Ferroseed", "Ferrothorn", "Klink", "Klang",
    "Klinklang", "Tynamo", "Eelektrik", "Eelektross", "Elgyem", "Beheeyem",
    "Litwick", "Lampent", "Chandelure", "Axew", "Fraxure", "Haxorus",
    "Cubchoo", "Beartic", "Cryogonal", "Shelmet", "Accelgor", "Stunfisk",
    "Mienfoo", "Mienshao", "Druddigon", "Golett", "Golurk", "Pawniard",
    "Bisharp", "Bouffalant", "Rufflet", "Braviary", "Vullaby", "Mandibuzz",
    "Heatmor", "Durant", "Deino", "Zweilous", "Hydreigon", "Larvesta",
    "Volcarona", "Cobalion", "Terrakion", "Virizion", "Tornadus", "Thundurus",
    "Reshiram", "Zekrom", "Landorus", "Kyurem", "Keldeo", "Meloetta",
    "Genesect", "Chespin", "Quilladin", "Chesnaught", "Fennekin", "Braixen",
    "Delphox", "Froakie", "Frogadier", "Greninja", "Bunnelby", "Diggersby",
    "Fletchling", "Fletchinder", "Talonflame", "Scatterbug", "Spewpa", "Vivillon",
    "Litleo", "Pyroar", "Flabébé", "Floette", "Florges", "Skiddo",
    "Gogoat", "Pancham", "Pangoro", "Furfrou", "Espurr", "Meowstic",
    "Honedge", "Doublade", "Aegislash", "Spritzee", "Aromatisse", "Swirlix",
    "Slurpuff", "Inkay", "Malamar", "Binacle", "Barbaracle", "Skrelp",
    "Dragalge", "Clauncher", "Clawitzer", "Helioptile", "Heliolisk", "Tyrunt",
    "Tyrantrum", "Amaura", "Aurorus", "Sylveon", "Hawlucha", "Dedenne",
    "Carbink", "Goomy", "Sliggoo", "Goodra", "Klefki", "Phantump",
    "Trevenant", "Pumpkaboo", "Gourgeist", "Bergmite", "Avalugg", "Noibat",
    "Noivern", "Xerneas", "Yveltal", "Zygarde", "Diancie", "Hoopa",
    "Volcanion", "Rowlet", "Dartrix", "Decidueye", "Litten", "Torracat",
    "Incineroar", "Popplio", "Brionne", "Primarina", "Pikipek", "Trumbeak",
    "Toucannon", "Yungoos", "Gumshoos", "Grubbin", "Charjabug", "Vikavolt",
    "Crabrawler", "Crabominable", "Oricorio", "Cutiefly", "Ribombee", "Rockruff",
    "Lycanroc", "Wishiwashi", "Mareanie", "Toxapex", "Mudbray", "Mudsdale",
    "Dewpider", "Araquanid", "Fomantis", "Lurantis", "Morelull", "Shiinotic",
    "Salandit", "Salazzle", "Stufful", "Bewear", "Bounsweet", "Steenee",
    "Tsareena", "Comfey", "Oranguru", "Passimian", "Wimpod", "Golisopod",
    "Sandygast", "Palossand", "Pyukumuku", "Type: Null", "Silvally", "Minior",
    "Komala", "Turtonator", "Togedemaru", "Mimikyu", "Bruxish", "Drampa",
    "Dhelmise", "Jangmo-o", "Hakamo-o", "Kommo-o", "Tapu Koko", "Tapu Lele",
    "Tapu Bulu", "Tapu Fini", "Cosmog", "Cosmoem", "Solgaleo", "Lunala",
    "Nihilego", "Buzzwole", "Pheromosa", "Xurkitree", "Celesteela", "Kartana",
    "Guzzlord", "Necrozma", "Magearna", "Marshadow", "Poipole", "Naganadel",
    "Stakataka", "Blacephalon", "Zeraora",
]
assert len(NATIONAL_DEX_SPECIES_NAMES) == 807


def species_name(species_id: int) -> str:
    if not 1 <= species_id <= len(NATIONAL_DEX_SPECIES_NAMES):
        raise ValueError(f"species_id out of range (1..{len(NATIONAL_DEX_SPECIES_NAMES)}): {species_id}")
    return NATIONAL_DEX_SPECIES_NAMES[species_id - 1]


def _name_key(name: str) -> str:
    """Case/punctuation-insensitive lookup key ("Mr. Mime" == "mr mime", "Nidoran♀" == "nidoran f")."""
    name = name.replace("♀", "f").replace("♂", "m")
    return "".join(ch for ch in name.lower() if ch.isalnum())


_SPECIES_ID_BY_KEY: dict[str, int] = {
    _name_key(name): index for index, name in enumerate(NATIONAL_DEX_SPECIES_NAMES, 1)
}


def species_id(value: int | str) -> int:
    """A National Dex number from a number, a numeric string, or a species name."""
    if isinstance(value, bool):
        raise ValueError(f"Not a Pokemon: {value!r}")
    if isinstance(value, int):
        species = value
    else:
        text = str(value).strip()
        if text.isdigit():
            species = int(text)
        else:
            try:
                return _SPECIES_ID_BY_KEY[_name_key(text)]
            except KeyError:
                raise ValueError(f"Unknown Pokemon name: {value!r}") from None
    if not 1 <= species <= len(NATIONAL_DEX_SPECIES_NAMES):
        raise ValueError(f"National Dex number out of range (1-807): {value!r}")
    return species
