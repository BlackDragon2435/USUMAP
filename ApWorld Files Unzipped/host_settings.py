"""
host_settings.py
=================
Host-level (host.yaml) settings.

As of the `.apusum` client-patcher model, **generation needs no game files
at all** - `rom.py` writes a small, data-free patch manifest and the player
reproduces the patched GARCs locally with `usum_patcher.py` against their
own `.3ds`/`.cia`. Neither setting below is required to generate a
multiworld; both exist purely as optional conveniences for developers and
for running the standalone randomizer scripts by hand.

Named "host_settings.py" rather than "settings.py" to avoid any ambiguity
with Archipelago core's own top-level `settings` module, which this file
itself imports from.
"""

from __future__ import annotations

import typing

import settings


class USUMSettings(settings.Group):
    class RomfsRoot(settings.UserFolderPath):
        """
        Optional, and no longer used during generation.

        The root of a clean, decrypted Ultra Sun/Ultra Moon RomFS dump - the
        folder that directly contains the 'a' subfolder (a/0/1/9, a/0/1/4,
        a/1/0/7, ...). Players do NOT need this: usum_patcher.py reads the
        equivalent files straight out of a raw .3ds/.cia. Kept for local
        development and for running the standalone randomizer scripts by
        hand against an already-extracted dump.
        """
        description = "USUM Clean RomFS Root (optional)"

    romfs_root: RomfsRoot = RomfsRoot("")

    class ExefsCodeBin(settings.UserFilePath):
        """
        Optional, and no longer used during generation.

        Path to a clean, decrypted and decompressed ExeFS '.code.bin'.
        Shiny odds live in the ARM executable rather than in any GARC, but
        usum_patcher.py now extracts and decompresses that executable from
        the player's own .3ds/.cia automatically, so this is only useful for
        running shiny_patcher.py standalone.
        """
        description = "USUM Clean ExeFS code.bin (optional)"

    exefs_code_bin: ExefsCodeBin = ExefsCodeBin("")

    class FollowerPlugin(settings.OptionalUserFilePath):
        """
        Optional. The Follower Pokemon plugin you downloaded from
        https://gamebanana.com/mods/694400 (the Ultra Sun or Ultra Moon .zip,
        or the Gen7FieldFollower.3gx inside it). The patcher installs it when
        a seed enables follower_pokemon and no plugin is given explicitly.
        """
        description = "USUM Follower Pokemon plugin (.zip or .3gx, optional)"

    follower_plugin: FollowerPlugin = FollowerPlugin("")

    class FollowerAutoDownload(settings.Bool):
        """
        When a seed enables follower_pokemon and no follower_plugin is set,
        let the patcher download the plugin's official archive from
        GameBanana and install it only if it matches the SHA-256 pinned in
        follower_plugin.py. Set to false to never touch the network.
        """
        description = "USUM Follower plugin auto-download"

    follower_auto_download: typing.Union[FollowerAutoDownload, bool] = True
