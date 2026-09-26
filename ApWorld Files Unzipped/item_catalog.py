"""Gen 7 bag item identities shared by the Archipelago world and standalone patcher."""

TM_MOVES = [
    "Work Up", "Dragon Claw", "Psyshock", "Calm Mind", "Roar", "Toxic", "Hail",
    "Bulk Up", "Venoshock", "Hidden Power", "Sunny Day", "Taunt", "Ice Beam",
    "Blizzard", "Hyper Beam", "Light Screen", "Protect", "Rain Dance", "Roost",
    "Safeguard", "Frustration", "Solar Beam", "Smack Down", "Thunderbolt",
    "Thunder", "Earthquake", "Return", "Leech Life", "Psychic", "Shadow Ball",
    "Brick Break", "Double Team", "Reflect", "Sludge Wave", "Flamethrower",
    "Sludge Bomb", "Sandstorm", "Fire Blast", "Rock Tomb", "Aerial Ace",
    "Torment", "Facade", "Flame Charge", "Rest", "Attract", "Thief",
    "Low Sweep", "Round", "Echoed Voice", "Overheat", "Steel Wing",
    "Focus Blast", "Energy Ball", "False Swipe", "Scald", "Fling",
    "Charge Beam", "Sky Drop", "Brutal Swing", "Quash", "Will-O-Wisp",
    "Acrobatics", "Embargo", "Explosion", "Shadow Claw", "Payback",
    "Smart Strike", "Giga Impact", "Rock Polish", "Aurora Veil", "Stone Edge",
    "Volt Switch", "Thunder Wave", "Gyro Ball", "Swords Dance", "Fly",
    "Psych Up", "Bulldoze", "Frost Breath", "Rock Slide", "X-Scissor",
    "Dragon Tail", "Infestation", "Poison Jab", "Dream Eater", "Grass Knot",
    "Swagger", "Sleep Talk", "U-turn", "Substitute", "Flash Cannon",
    "Trick Room", "Wild Charge", "Surf", "Snarl", "Nature Power",
    "Dark Pulse", "Waterfall", "Dazzling Gleam", "Confide",
]
assert len(TM_MOVES) == 100
TM_ITEM_NAMES = [f"TM{i + 1:02d} {move}" for i, move in enumerate(TM_MOVES)]


def _tm_game_item_id(number: int) -> int:
    if 1 <= number <= 92:
        return 327 + number
    if 93 <= number <= 95:
        return 618 + number - 93
    if 96 <= number <= 100:
        return 690 + number - 96
    raise ValueError(f"TM number out of range: {number}")


TM_GAME_ITEM_IDS = {
    name: _tm_game_item_id(i + 1) for i, name in enumerate(TM_ITEM_NAMES)
}
KEY_ITEM_GAME_ITEM_IDS = {
    "Ride Pager": 850,
    "Zygarde Cube": 847,
    "Fishing Rod": 842,
    "Sparkling Stone": 845,
}
DEXSANITY_FILLER_GAME_ITEM_IDS = {
    "Poke Ball": 4,
    "Great Ball": 3,
    "Ultra Ball": 2,
    "Rare Candy": 50,
    "Max Potion": 24,
}
TYPE_Z_CRYSTAL_NAMES = [
    "Normalium Z", "Firium Z", "Waterium Z", "Electrium Z", "Grassium Z",
    "Icium Z", "Fightinium Z", "Poisonium Z", "Groundium Z", "Flyinium Z",
    "Psychium Z", "Buginium Z", "Rockium Z", "Ghostium Z", "Dragonium Z",
    "Darkinium Z", "Steelium Z", "Fairium Z",
]
TYPE_Z_CRYSTAL_GAME_ITEM_IDS = {
    name: 776 + index for index, name in enumerate(TYPE_Z_CRYSTAL_NAMES)
}
