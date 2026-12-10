"""
Per-location item names for Archipelago field pickups.

A pickup that hands out an Archipelago shell item (another player's item, a
ride unlock, or anything under ``remote_items``) used to say "Archipelago
Item". Instead, each distinct label is given its own *donor* item ID: an
unobtainable legacy key item (Gen 4-6 story items that still have text,
an attribute struct and a Key Items pocket placement in USUM). The donor is
made inert like item 697, and its name/description text is replaced with
the real multiworld item, for example ``Player2's Stimpack``.

Capacity: ``len(DONOR_ITEM_IDS)`` distinct labels per seed. Identical labels
share one donor. Progression items are labelled first, then useful items,
then everything else; traps stay disguised, and any overflow falls back to
the generic item 697 "Archipelago Item". The client detects pickups by
their collection flag, never by the item ID, so donors never affect checks.

Unverified on hardware: every donor is a pocket-4 / classification-8 key
item like 697, but whether each donor's bag icon renders is unconfirmed.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Iterable, Mapping

from .catalog import GAME_ITEM_IDS

# Longest vanilla English item name is 19 characters ("Ilima's Normalium Z");
# a 20-character cap keeps pickup messages and the bag list within bounds.
MAX_NAME_LENGTH = 20
MAX_PLAYER_IN_NAME = 8
MAX_DESCRIPTION_LINE = 40
ELLIPSIS = "\u2026"

TIER_PROGRESSION, TIER_USEFUL, TIER_OTHER = 0, 1, 2
_CLASS_PROGRESSION, _CLASS_USEFUL, _CLASS_TRAP = 0b0001, 0b0010, 0b0100

# Key items from earlier generations that USUM keeps in its tables but can
# never award. Excluded: anything with a field effect, every Mega/Key Stone
# variant (the game checks for those), Eon Flute, and item 697 itself.
_DONOR_CANDIDATES: tuple[int, ...] = (
    *range(428, 445), *range(448, 465), 467, 468, 469, 470, *range(472, 485),
    501, 502, 503, 532, 533, 536, 574, 578, 579, 616, 617, 621,
    623, 624, 625, 626, 627, 630, 634, 635, 636, 637, 641, 642, 643, 651, 689,
    695, 698, 700, 701, 702, 703, 707, 712, 713, 714, 720, 721, 722, 723,
    *range(725, 737), 738, 739, 740, 741, 742, 743, 751, 771, 772, 774,
)
_USUM_KEY_ITEMS = frozenset({
    216, 465, 466, 628, 629, 631, 632, 633, 638, 696, 697, 705, 706, 765, 773, 797,
    841, 842, 843, 845, 847, 850, 857, 858, 860,
})
DONOR_ITEM_IDS: tuple[int, ...] = tuple(
    item for item in _DONOR_CANDIDATES if item not in _USUM_KEY_ITEMS and item not in GAME_ITEM_IDS
)


@dataclass(frozen=True)
class PlacementLabel:
    """What sits at one location, as exported by the generator."""

    item: str
    player: str = ""  # empty for this world's own items
    game: str = ""
    classification: int = 0

    @property
    def tier(self) -> int | None:
        if self.classification & _CLASS_TRAP:
            return None  # traps stay disguised as the generic Archipelago item
        if self.classification & _CLASS_PROGRESSION:
            return TIER_PROGRESSION
        if self.classification & _CLASS_USEFUL:
            return TIER_USEFUL
        return TIER_OTHER

    def to_json(self) -> list:
        return [self.item, self.player, self.game, self.classification]

    @classmethod
    def from_json(cls, raw: object) -> "PlacementLabel":
        if (
            not isinstance(raw, list) or len(raw) != 4
            or not all(isinstance(value, str) for value in raw[:3])
            or not isinstance(raw[3], int) or not raw[0]
        ):
            raise ValueError(f"Invalid placement label {raw!r} in the .apusum manifest.")
        return cls(raw[0], raw[1], raw[2], raw[3])


@dataclass(frozen=True)
class ItemText:
    name: str
    description: str


def sanitize(text: str, fallback: str) -> str:
    """Map arbitrary multiworld text onto characters the Gen 7 font can draw."""
    out: list[str] = []
    for char in unicodedata.normalize("NFC", text):
        code = ord(char)
        if char in "[{":
            out.append("(")
        elif char in "]}":
            out.append(")")
        elif char == "\\":
            out.append("/")
        elif 0x20 <= code <= 0x7E or 0xC0 <= code <= 0xFF or char in "\u2019\u2026\u2642\u2640":
            out.append(char)
        elif char.isspace():
            out.append(" ")
        else:
            base = "".join(
                c for c in unicodedata.normalize("NFKD", char)
                if 0x20 <= ord(c) <= 0x7E and c not in "[]{}\\"
            )
            out.append(base)
    cleaned = " ".join("".join(out).split())
    return cleaned if any(c.isalnum() for c in cleaned) else fallback


def fit(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + ELLIPSIS


def item_text(label: PlacementLabel) -> ItemText:
    """Bag name (<= MAX_NAME_LENGTH) and a three-line description for one label."""
    item = sanitize(label.item, "Item")
    if not label.player:
        return ItemText(
            fit(item, MAX_NAME_LENGTH),
            f"{fit(item, MAX_DESCRIPTION_LINE)}\\nAn Archipelago item for your own world.",
        )
    player = sanitize(label.player, "Player")
    owner = player
    if len(player) + 3 + len(item) > MAX_NAME_LENGTH:
        owner = fit(player, min(len(player), MAX_PLAYER_IN_NAME, MAX_NAME_LENGTH - 5))
    name = f"{owner}\u2019s {fit(item, MAX_NAME_LENGTH - len(owner) - 3)}"
    game = sanitize(label.game, "another world")
    return ItemText(
        name,
        f"{fit(item, MAX_DESCRIPTION_LINE)}\\n"
        f"{fit('For ' + player, MAX_DESCRIPTION_LINE)}\\n"
        f"{fit('(' + game + ')', MAX_DESCRIPTION_LINE)}",
    )


def assign_donors(
    labels: Mapping[int, PlacementLabel], location_ids: Iterable[int],
) -> dict[int, int]:
    """
    Deterministically map shell-item locations to donor item IDs.

    Locations without a label, trap locations and any overflow beyond
    ``DONOR_ITEM_IDS`` are left out (they use the generic item 697).
    """
    groups: dict[ItemText, list[int]] = {}
    priority: dict[ItemText, tuple[int, int]] = {}
    for location_id in sorted(set(location_ids)):
        label = labels.get(location_id)
        if label is None or label.tier is None:
            continue
        text = item_text(label)
        groups.setdefault(text, []).append(location_id)
        priority.setdefault(text, (label.tier, location_id))
        priority[text] = min(priority[text], (label.tier, location_id))

    ordered = sorted(groups, key=lambda text: priority[text])
    return {
        location_id: donor
        for text, donor in zip(ordered, DONOR_ITEM_IDS)
        for location_id in groups[text]
    }


def donor_texts(
    labels: Mapping[int, PlacementLabel], donors: Mapping[int, int],
) -> dict[int, ItemText]:
    """Item ID -> text for every donor in use."""
    return {donor: item_text(labels[location_id]) for location_id, donor in donors.items()}


def parse_labels(raw: object) -> dict[int, PlacementLabel]:
    """Read the optional ``placement_labels`` manifest key (absent in older patches)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("The .apusum placement_labels entry must be an object.")
    labels: dict[int, PlacementLabel] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.isdecimal():
            raise ValueError(f"Invalid placement label key {key!r} in the .apusum manifest.")
        labels[int(key)] = PlacementLabel.from_json(value)
    return labels
