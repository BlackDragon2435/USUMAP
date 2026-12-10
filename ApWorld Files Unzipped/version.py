"""Shared `.apusum` and patcher compatibility versions."""

APUSUM_FORMAT_VERSION = 3
PACK_VERSION = "1.6.1"


def pack_versions_compatible(generated: object, installed: str = PACK_VERSION) -> bool:
    """Bugfix releases (same major.minor) can patch each other's seeds; anything else must match."""
    if not isinstance(generated, str):
        return False
    return generated.split(".")[:2] == installed.split(".")[:2]
