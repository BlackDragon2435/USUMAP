"""
USUM overworld and hidden-item Archipelago patching.

Gen 7 stores both pickup kinds in the encounter GARC's ``EI`` records:
64 bytes per record, item ID at +0x34, persistent collection flag at
+0x28, and pickup kind at +0x3C (0 = hidden, nonzero = visible/special).
The compact metadata below was extracted from a clean Ultra Moon image
and is guarded against the selected ROM before edits are made.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
import struct
from typing import TYPE_CHECKING
import zlib

if TYPE_CHECKING:
    from . import garc_lib

AP_PLACEHOLDER_GAME_ITEM_ID = 697  # Intriguing Stone: safe, stackable collectible shell.
_RECORD = struct.Struct("<HBBHB")  # area, EI blob, slot, collection flag, visible

AREA_LOCATION_NAMES = {
    0: "Route 1 / Melemele Sea",
    2: "Melemele Sea / Hau'oli City Beachfront",
    3: "Hau'oli City Shopping District / Marina",
    4: "Route 3 / Kala'e Bay",
    5: "Route 2",
    6: "Big Wave Beach",
    14: "Mahalo Trail - Plank Bridge",
    20: "Ten Carat Hill",
    21: "Ten Carat Hill - Farthest Hollow",
    22: "Hau'oli Cemetery",
    23: "Melemele Meadow",
    24: "Seaward Cave",
    25: "Berry Fields",
    26: "Sandy Cave",
    27: "Verdant Cavern - Trial Site",
    28: "Verdant Cavern - Totem's Den",
    47: "Route 1 - Trainers' School",
    65: "Heahea City",
    66: "Route 4",
    67: "Paniola Town",
    68: "Route 5",
    69: "Route 6",
    70: "Route 7",
    71: "Route 8",
    72: "Route 9",
    73: "Hano Grand Resort / Hano Beach",
    74: "Konikoni City",
    75: "Royal Avenue",
    76: "Heahea Beach",
    81: "Memorial Hill / Akala Outskirts",
    82: "Diglett's Tunnel",
    83: "Wela Volcano Park",
    85: "Brooklet Hill",
    86: "Brooklet Hill - Totem's Den",
    87: "Lush Jungle",
    88: "Lush Jungle",
    89: "Lush Jungle",
    90: "Lush Jungle",
    91: "Lush Jungle",
    100: "Heahea City",
    102: "Heahea City",
    119: "Route 8",
    121: "Paniola Ranch",
    122: "Paniola Ranch",
    128: "Pikachu Valley",
    135: "Malie City / Outer Cape",
    136: "Route 10",
    137: "Route 12",
    138: "Route 13",
    139: "Tapu Village / Route 14",
    140: "Route 15 / Route 16",
    141: "Route 17",
    142: "Route 11",
    143: "Ula'ula Beach",
    144: "Po Town",
    145: "Haina Desert",
    146: "Haina Desert",
    147: "Ula'ula Meadow",
    148: "Malie Garden",
    149: "Mount Hokulani",
    150: "Blush Mountain",
    163: "Mount Lanakila",
    164: "Mount Lanakila",
    165: "Mount Lanakila",
    166: "Mount Lanakila",
    167: "Mount Lanakila",
    168: "Mount Lanakila",
    169: "Mount Lanakila",
    174: "Shady House",
    175: "Shady House",
    179: "Shady House",
    181: "Shady House",
    224: "Poni Wilds",
    225: "Ancient Poni Path / Poni Breaker Coast",
    226: "Poni Grove",
    227: "Poni Plains",
    228: "Poni Coast",
    229: "Poni Gauntlet",
    230: "Poni Beach",
    231: "Poni Meadow",
    232: "Vast Poni Canyon",
    233: "Vast Poni Canyon",
    234: "Vast Poni Canyon",
    235: "Vast Poni Canyon",
    236: "Vast Poni Canyon",
    245: "Resolution Cave",
    246: "Resolution Cave",
    248: "Exeggutor Island",
    260: "Aether Paradise",
    265: "Aether Paradise",
    269: "Aether Paradise",
    282: "Ultra Plant",
    297: "Team Rocket's Castle",
    299: "Team Rocket's Castle",
    301: "Team Rocket's Castle",
    304: "Team Rocket's Castle",
    311: "Team Rocket's Castle",
    316: "Team Rocket's Castle",
    318: "Team Rocket's Castle",
    320: "Team Rocket's Castle",
    322: "Team Rocket's Castle",
    324: "Team Rocket's Castle",
    325: "Team Rocket's Castle",
    326: "Team Rocket's Castle",
    327: "Team Rocket's Castle",
    330: "Team Rocket's Castle",
    331: "Team Rocket's Castle",
    332: "Team Rocket's Castle",
    333: "Team Rocket's Castle",
}

AREA_ISLANDS = {
    **{area: "melemele" for area in range(0, 65)},
    **{area: "akala" for area in range(65, 135)},
    **{area: "ulaula" for area in range(135, 224)},
    **{area: "poni" for area in range(224, 260)},
    260: "ulaula",
    265: "ulaula",
    269: "ulaula",
    282: "poni",
    **{area: "poni" for area in range(297, 334)},
}

_PICKUP_METADATA_B85 = (
    "c-ke_cd%Yn6$S9U&N=t{-rbu}6H=wO5RiaC03ndxfh2?kLMKFekrIMsaBS2-02vi@fP^X}LO>~kqmFH47#L(MqnJV}p(rMVCa$yi=ly1_z0Y|s-{ie}&CLGUf?x4)@T;W(BJWgzEw3|RrARA8UM0$E(fq5D?0tbPBE8{Ayx_6m#PDHTQ(B^w2UTE?hGnjN+#)l5B+?qM<h7!#bFQEnSU1txS#)<1J-dY!Uj2wj@3kQLCraf%O3fuv>CCGou(6g%Z;AYNTg&o}QuA($hCj<1f%PJ-6M3yD8(JgHg<ezV0=Etid_F*MK-83;7Wo-bhKlB@u=wnQBv>KRYLWTTZOvQOJ9?A<wH18Y8cClhl?`4~v#CX&`q8_QRJ^7PQ5w-~Zm}a*!i^*sx$CtoJ)&tvXV<X4{C-<G2)6N>(sm+mD@rfTnynrExU#)SJBZxRjg-Ek>8-NUM|3}E(Vtfj@Cy2iG|-LYi`)iqc4>g%vcNzx$SY|lk#}(;WoO4A&USM<fCu&x*waDM?jr9Y%Eg*B=PPwS7dC<iHaZB-2ph?CgoEIVA{{C6QC??dxKeY8Qs+|9Jtb@u4_xV$bd|`vhmGcCM>|LwA@XRiWf>!yv7$Rtvz}3oF+4CqV4@pI<CXGdZev+ac966*YRW$q<xQ2%>0#q|{8$IU@ghwXdAcYkcwK2`i0(9%J(nxBhXuy-_)M?h8*UT$e{hO};8Bqt6M2a!v$fJJj!Nf#(S1PlJSf_S!Y1<0E4-3sIVLfkB5<lm^V~?j+HEpt&qf8$iF9>fD$CQng40DhL*z5vNSQC1J+#@`GivJYRRQ)EX&;dXhfU*UXE_MY7U>+XWxhs~uZU)jV>(x^73n;Y-x1}szzp89w^uOOjih~Qg6%7?pU6YpPOQK0j+tbrz=0wi<VNzrQByf2Y!+vSI8Nf`p#lfHk#uO-$t;IC2!@5tW;)C(INULZ>7c0Kiojf^F9=*2n8!5NEBLD0e5Nls2+kGhYbx_wN@a(rsp%~`eMI-vuxohkZLeTQrPMd<T9)$z-{n90`(D8hM7qOq9cSMZ_?AfDb|d*aZr5{mgM;8kk!}+CX3feyjvKi0uE3C}q;tY<<ac;nqy-L=pHM1i2X5klWnl!jc}?kdk)Nz3@SfvluG}fo_EE|Ibt7eyXyybK@c4CJN!PnAs4Hzv<;yCYuZzyVHS6;4^DVsd9)WvBx=-Xqq8uI|%@JX@a&xnT;C+#{i2Q*lGr|_uXR2c%A5&)qZsW)Lx|3wH1GjVbL$9EpQtBVLgXMCsV1-C4MP4P!>#co{D|b0a`p|32`$kRWR+Y^{$DLfcTi{0`{n%|0%X=M*>R-OVVy62X_mjnL50In69wdt#50T+f!O<ce6ZSC65rHM-BgfMExOOb7&nm}L<Wt9T@`}K#B8`kn9u-)@*;22h$3=d^jg)1gnHvQ5WKF<@O6lalN}hYlEBKj6IcycnpF0Si7U>z0pY=K`e|EgVmFGk%VXK**cM$wtq$Vo4qggpusW~sOhMS`Vei25}^CG_xwzmGN1qgoWmHdJzmj~9de9bHA*KQ>LN~!$DZ9U7sI7og?l)tKM{^quUcmCEv@H>%y@Af9kKR5_32yA5fqgT?OL_R;TiRFu4Nj+gC?-$t2vK4TVLgcN&ws7{6gP@mE+Mh2&d_&uYuSPIzE7C<GUmU1!Z~yQLUUt4;DEVip7t?lpc$4G92quU$TI2&oNun7OHkg~^14GEz!2V=hU?@2*FpNwN97(1GhLd9h$B;>Zkz`_EG&vzKhD;5NCDQ`q$n?NOa#COtIWaJq%nVE+vjYDI`gLbQ"
)


@dataclass(frozen=True)
class Pickup:
    area: int
    blob: int
    slot: int
    flag: int
    hidden: bool

    @property
    def name(self) -> str:
        return PICKUP_LOCATION_NAMES[(self.area, self.blob, self.slot)]

    @property
    def island(self) -> str:
        return AREA_ISLANDS[self.area]


def _decode_pickups() -> tuple[Pickup, ...]:
    raw = zlib.decompress(base64.b85decode(_PICKUP_METADATA_B85))
    rows = [
        Pickup(area, blob, slot, flag, not bool(visible))
        for area, blob, slot, flag, visible in _RECORD.iter_unpack(raw)
    ]
    # Multiple EI records can mirror one persistent pickup. One AP location
    # per collection flag prevents duplicate checks for the same object.
    by_flag: dict[int, Pickup] = {}
    for pickup in rows:
        by_flag.setdefault(pickup.flag, pickup)
    return tuple(by_flag.values())


PICKUPS = _decode_pickups()
_pickup_ordinals: dict[tuple[str, bool], int] = {}
PICKUP_LOCATION_NAMES: dict[tuple[int, int, int], str] = {}
for _pickup in PICKUPS:
    _map_name = AREA_LOCATION_NAMES[_pickup.area]
    _ordinal_key = (_map_name, _pickup.hidden)
    _ordinal = _pickup_ordinals.get(_ordinal_key, 0) + 1
    _pickup_ordinals[_ordinal_key] = _ordinal
    _kind = "Hidden Item" if _pickup.hidden else "Overworld Item"
    PICKUP_LOCATION_NAMES[(_pickup.area, _pickup.blob, _pickup.slot)] = (
        f"{_map_name} - {_kind} #{_ordinal}"
    )
PICKUP_BY_FLAG: dict[int, Pickup] = {}
for _pickup in PICKUPS:
    PICKUP_BY_FLAG.setdefault(_pickup.flag, _pickup)
OVERWORLD_PICKUPS = tuple(p for p in PICKUP_BY_FLAG.values() if not p.hidden)
HIDDEN_PICKUPS = tuple(p for p in PICKUP_BY_FLAG.values() if p.hidden)


def patch_overworld_item_checks(
    garc: "garc_lib.GARC",
    *,
    include_overworld: bool,
    include_hidden: bool,
    files: list[bytes] | None = None,
    placements: dict[int, str] | None = None,
) -> tuple[list[bytes], int]:
    """Write filled local items to EI; use the AP shell for virtual or remote items."""
    from . import garc_lib, randomize_encounters
    from .field_item_placements import (
        FIELD_LOCATION_NAME_TO_ID, game_item_id, native_field_location_ids,
    )

    if placements is None:
        raise ValueError("Field pickups require filled Archipelago placements.")
    native_field_location_ids(
        placements, overworld=include_overworld, hidden=include_hidden
    )

    out = list(garc.files if files is None else files)
    selected_flags = {
        pickup.flag
        for pickup in PICKUPS
        if (include_hidden and pickup.hidden) or (include_overworld and not pickup.hidden)
    }
    changed = 0
    matched_flags: set[int] = set()

    for area in range(len(out) // randomize_encounters.ENCOUNTER_AREA_STRIDE):
        file_number = area * randomize_encounters.ENCOUNTER_AREA_STRIDE
        subfile = out[file_number]
        if not subfile:
            continue
        environment = garc_lib.mini_unpack(
            subfile, randomize_encounters.ENVIRONMENT_MINI_IDENT
        )
        if len(environment) <= randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX:
            continue
        item_blobs = [
            bytearray(blob)
            for blob in garc_lib.mini_unpack(
                environment[randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX],
                randomize_encounters.FIELD_ITEM_MINI_IDENT,
            )
        ]
        touched = False
        for item_data in item_blobs:
            if not item_data:
                continue
            for slot in range(item_data[0]):
                base = slot * randomize_encounters.FIELD_ITEM_SLOT_STRIDE
                if base + randomize_encounters.FIELD_ITEM_SLOT_STRIDE > len(item_data):
                    break
                flag = struct.unpack_from("<H", item_data, base + 0x28)[0]
                if flag not in selected_flags:
                    continue
                item_offset = base + randomize_encounters.FIELD_ITEM_ID_OFFSET
                item_id = struct.unpack_from("<H", item_data, item_offset)[0]
                if item_id == 0 or item_id in randomize_encounters.DEFAULT_FIELD_ITEM_EXCLUDED_IDS:
                    continue
                pickup = PICKUP_BY_FLAG[flag]
                address = FIELD_LOCATION_NAME_TO_ID[pickup.name]
                replacement = game_item_id(placements[address]) or AP_PLACEHOLDER_GAME_ITEM_ID
                struct.pack_into("<H", item_data, item_offset, replacement)
                changed += 1
                matched_flags.add(flag)
                touched = True
        if touched:
            environment[randomize_encounters.ENVIRONMENT_ITEM_BLOB_INDEX] = garc_lib.mini_pack(
                [bytes(blob) for blob in item_blobs],
                randomize_encounters.FIELD_ITEM_MINI_IDENT,
            )
            out[file_number] = garc_lib.mini_pack(
                environment, randomize_encounters.ENVIRONMENT_MINI_IDENT
            )

    missing = selected_flags - matched_flags
    if missing:
        raise ValueError(
            f"The selected encounter GARC is missing {len(missing)} expected USUM "
            "field-pickup flag(s). It may be the wrong game or an unsupported revision."
        )
    return out, changed


def main() -> None:
    from . import garc_lib

    parser = argparse.ArgumentParser(
        description="Convert USUM EI overworld/hidden pickups into Archipelago placeholders."
    )
    parser.add_argument("--input", required=True, help="Clean a/0/8/2 or a/0/8/3 GARC")
    parser.add_argument("--output", required=True, help="Patched GARC output path")
    parser.add_argument("--overworld", action="store_true", help="Patch visible ground pickups")
    parser.add_argument("--hidden", action="store_true", help="Patch hidden pickups")
    args = parser.parse_args()
    if not args.overworld and not args.hidden:
        parser.error("select --overworld, --hidden, or both")

    garc = garc_lib.GARC.unpack_file(args.input)
    from .field_item_placements import FIELD_LOCATION_NAME_TO_ID, VIRTUAL_ITEM

    placements = {FIELD_LOCATION_NAME_TO_ID[p.name]: VIRTUAL_ITEM for p in PICKUPS}
    files, changed = patch_overworld_item_checks(
        garc,
        include_overworld=args.overworld,
        include_hidden=args.hidden,
        placements=placements,
    )
    garc.pack_to_file(args.output, files)
    print(f"Converted {changed} physical pickup records.")


if __name__ == "__main__":
    main()
