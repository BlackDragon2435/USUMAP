"""Version-specific USUM identifiers and guarded executable patch sites.

Code fingerprints: UPR-ZX gen7_offsets.ini. QoL addresses: Sharkive's USUM
revision tables. Only Ultra Moon 1.0 has been checked against a local image;
all executable writes must additionally verify the original instruction bytes.
"""

from dataclasses import dataclass
import zlib


TITLE_ID_ULTRA_SUN = "00040000001B5000"
TITLE_ID_ULTRA_MOON = "00040000001B5100"


@dataclass(frozen=True)
class ExecutableRevision:
    version: str
    code_crc32: int | None
    instant_text_offsets: tuple[int, int]
    remove_outlines_offset: int


@dataclass(frozen=True)
class RomProfile:
    title_id: str
    product_code: str
    encdata_index: int
    revisions: tuple[ExecutableRevision, ...]
    # Route 1 starter-scene actors (starter_cutscene.STARTER_SELECTION_ACTORS:
    # area 10, entities 1-3, flags 1496-1498, models 140-142) were read from a
    # real dump only where this is True. Elsewhere the patch is still guarded
    # and falls back to vanilla if the layout differs.
    starter_scene_verified: bool = False

    def identify_executable(self, code: bytes) -> ExecutableRevision:
        fingerprint = zlib.crc32(code)
        for revision in self.revisions:
            if revision.code_crc32 == fingerprint:
                return revision
        raise ValueError(
            f"Unrecognized clean executable for {self.product_code}: CRC32 {fingerprint:08X}. "
            "The 1.1 fingerprint is unverified; modified executables cannot be identified."
        )


ROM_PROFILES = {
    "ultra_sun": RomProfile(
        TITLE_ID_ULTRA_SUN, "CTR-P-A2AA", 82,
        (
            ExecutableRevision("1.0", 0x6DBB9B4D, (0x2D08FC, 0x2D0058), 0x32E2B8),
            ExecutableRevision("1.1", None, (0x2D1B54, 0x2D12B0), 0x32FBA0),
            ExecutableRevision("1.2", 0xCE281B2B, (0x2D1B58, 0x2D12B4), 0x32FBA4),
        ),
    ),
    "ultra_moon": RomProfile(
        TITLE_ID_ULTRA_MOON, "CTR-P-A2BA", 83,
        (
            ExecutableRevision("1.0", 0x1C3F1290, (0x2D08FC, 0x2D0058), 0x32E2B8),
            ExecutableRevision("1.1", None, (0x2D1B54, 0x2D12B0), 0x32FBA0),
            ExecutableRevision("1.2", 0x061A17D2, (0x2D1B5C, 0x2D12B8), 0x32FBA8),
        ),
        starter_scene_verified=True,
    ),
}

EXECUTABLE_QOL_SITES = {
    game: tuple(
        (revision.version, revision.instant_text_offsets, revision.remove_outlines_offset)
        for revision in profile.revisions
    )
    for game, profile in ROM_PROFILES.items()
}
