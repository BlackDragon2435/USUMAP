"""Original, dependency-free PNG artwork for the generated PopTracker pack."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

FONT = {
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
    "C": ("011", "100", "100", "100", "011"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "G": ("011", "100", "101", "101", "011"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "J": ("001", "001", "001", "101", "010"),
    "K": ("101", "101", "110", "101", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("101", "111", "111", "111", "101"),
    "O": ("010", "101", "101", "101", "010"),
    "P": ("110", "101", "110", "100", "100"),
    "Q": ("010", "101", "101", "111", "011"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("011", "100", "010", "001", "110"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "V": ("101", "101", "101", "101", "010"),
    "W": ("101", "101", "111", "111", "101"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("110", "001", "010", "100", "111"),
    "3": ("110", "001", "010", "001", "110"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"),
    "6": ("011", "100", "110", "101", "010"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("010", "101", "010", "101", "010"),
    "9": ("010", "101", "011", "001", "110"),
    "!": ("010", "010", "010", "000", "010"),
    " ": ("000",) * 5,
}

PALETTES = {
    "tm": ((48, 96, 151), (122, 210, 250)),
    "ride": ((42, 115, 109), (129, 235, 190)),
    "crystal": ((122, 67, 154), (241, 167, 243)),
    "progress": ((169, 97, 49), (255, 205, 129)),
    "dex": ((79, 118, 55), (191, 229, 128)),
    "trap": ((146, 58, 75), (255, 151, 166)),
    "supply": ((66, 92, 133), (184, 205, 240)),
}

MAP_SIZE = (760, 480)
REGION_MARKERS = {
    "Melemele Island": (180, 335),
    "Akala Island": (360, 320),
    "Ula'ula Island": (445, 165),
    "Poni Island": (625, 330),
    "Aether Paradise": (305, 208),
    "Po Town": (530, 88),
}


class Canvas:
    def __init__(self, width: int, height: int, background: tuple[int, int, int]):
        self.width = width
        self.height = height
        self.pixels = bytearray(background * (width * height))

    def pixel(self, x: int, y: int, color: tuple[int, int, int]) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            pos = (y * self.width + x) * 3
            self.pixels[pos:pos + 3] = bytes(color)

    def rect(self, left: int, top: int, right: int, bottom: int, color: tuple[int, int, int]) -> None:
        for y in range(max(0, top), min(self.height, bottom)):
            for x in range(max(0, left), min(self.width, right)):
                self.pixel(x, y, color)

    def ellipse(self, cx: int, cy: int, rx: int, ry: int, color: tuple[int, int, int]) -> None:
        for y in range(max(0, cy - ry), min(self.height, cy + ry + 1)):
            for x in range(max(0, cx - rx), min(self.width, cx + rx + 1)):
                if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1:
                    self.pixel(x, y, color)

    def text(self, label: str, x: int, y: int, scale: int, color: tuple[int, int, int]) -> None:
        for letter in label.upper():
            for row, bits in enumerate(FONT.get(letter, FONT[" "])):
                for column, bit in enumerate(bits):
                    if bit == "1":
                        self.rect(x + column * scale, y + row * scale,
                                  x + (column + 1) * scale, y + (row + 1) * scale, color)
            x += 4 * scale

    def png(self) -> bytes:
        def chunk(tag: bytes, payload: bytes) -> bytes:
            return struct.pack(">I", len(payload)) + tag + payload + struct.pack(
                ">I", zlib.crc32(tag + payload)
            )

        stride = self.width * 3
        raw = b"".join(b"\x00" + self.pixels[y * stride:(y + 1) * stride]
                       for y in range(self.height))
        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9))
                + chunk(b"IEND", b""))


def item_category(name: str) -> str:
    if name.startswith("TM"):
        return "tm"
    if name.endswith("ium Z") or name in {"Fightinium Z", "Flyinium Z", "Psychium Z", "Buginium Z",
                                           "Ghostium Z", "Darkinium Z", "Steelium Z", "Fairium Z"}:
        return "crystal"
    if name in {"Ride Pager", "Tauros Charge", "Lapras Paddle", "Stoutland Search",
                "Charizard Glide", "Mudsdale Gallop", "Sharpedo Jet", "Machamp Shove"}:
        return "ride"
    if "Trap" in name:
        return "trap"
    if "Dex Diploma" in name or "Pokedex Diploma" in name:
        return "dex"
    if name in {"Zygarde Cell", "Poke Ball", "Great Ball", "Ultra Ball", "Rare Candy", "Max Potion"}:
        return "supply"
    return "progress"


def item_badge(name: str, category: str) -> bytes:
    background, accent = PALETTES[category]
    image = Canvas(64, 64, (17, 28, 43))
    image.rect(3, 3, 61, 61, background)
    image.rect(5, 5, 59, 7, accent)
    image.rect(5, 57, 59, 59, accent)
    initials = "".join(word[0] for word in name.replace("(", " ").replace(")", " ").split())
    label = {
        "tm": name[:5],
        "crystal": name[:3],
        "ride": "R" + initials[:2],
        "dex": name[:3],
        "trap": name[:3],
        "supply": name[:3],
        "progress": initials[:4] if len(initials) > 1 else name[:3],
    }[category].upper()
    scale = 3 if len(label) > 3 else 4
    image.text(label, (64 - len(label) * 4 * scale) // 2, 22, scale, (255, 255, 244))
    return image.png()


def alola_map() -> bytes:
    image = Canvas(*MAP_SIZE, (20, 52, 79))
    for y in range(0, 480, 26):
        for x in range((y // 26 % 2) * 20, 760, 40):
            image.rect(x, y, x + 8, y + 2, (38, 79, 103))
    image.rect(0, 0, 760, 55, (13, 33, 55))
    image.text("ALOLA REGION", 28, 13, 5, (251, 222, 161))
    image.text("USUM ARCHIPELAGO", 495, 28, 2, (159, 201, 216))
    islands = (
        ("MELEMELE", 180, 335, 96, 63, (89, 155, 104)),
        ("AKALA", 360, 320, 87, 65, (196, 143, 91)),
        ("ULAULA", 445, 165, 114, 72, (157, 104, 141)),
        ("PONI", 625, 330, 99, 77, (122, 168, 125)),
    )
    for label, x, y, rx, ry, land in islands:
        image.ellipse(x + 4, y + 5, rx + 7, ry + 7, (14, 38, 56))
        image.ellipse(x, y, rx + 5, ry + 5, (216, 207, 152))
        image.ellipse(x, y, rx - 5, ry - 5, land)
        image.ellipse(x - 15, y - 12, rx // 3, ry // 3, (223, 195, 123))
        image.text(label, x - len(label) * 8, y + 19, 4, (17, 36, 49))
    image.ellipse(305, 208, 32, 25, (214, 216, 178))
    image.text("AETHER", 285, 202, 2, (21, 39, 53))
    image.ellipse(530, 88, 17, 12, (207, 144, 138))
    image.text("PO TOWN", 548, 85, 2, (255, 230, 196))
    image.text("SELECT A MARKER TO VIEW CHECKS", 24, 454, 2, (200, 228, 227))
    return image.png()


def chest_badge(opened: bool) -> bytes:
    image = Canvas(32, 32, (22, 46, 67))
    image.ellipse(16, 16, 14, 14, (56, 83, 99))
    image.ellipse(16, 16, 11, 11, (105, 174, 160) if opened else (246, 206, 115))
    image.text("O" if opened else "!", 10, 9, 3, (22, 46, 67))
    return image.png()


def write_art(images_dir: Path, items: list[dict]) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    (images_dir / "alola.png").write_bytes(alola_map())
    (images_dir / "check_open.png").write_bytes(chest_badge(True))
    (images_dir / "check_closed.png").write_bytes(chest_badge(False))
    for item in items:
        category = item_category(item["name"])
        (images_dir / f"{item['codes']}.png").write_bytes(item_badge(item["name"], category))
