"""Deterministic pointer shuffling for USUM's BCSAR music catalog."""

from __future__ import annotations

import random
import struct

BGM_ARCHIVE_PATH = "data/sound/niji_sound.bcsar"
_CSAR_MAGIC = b"CSAR"
_INFO_MAGIC = b"INFO"
_INFO_BLOCK_TYPE = 0x2001
_EXTERNAL_FILE_REFERENCE_TYPE = 0x220D


class BGMRandomizerError(ValueError):
    """Raised when the sound archive is not the expected USUM structure."""


def _u16(data: bytes | bytearray, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise BGMRandomizerError("Sound archive contains an out-of-range u16 reference.")
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes | bytearray, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise BGMRandomizerError("Sound archive contains an out-of-range u32 reference.")
    return struct.unpack_from("<I", data, offset)[0]


def _reference(data: bytes | bytearray, offset: int, base: int) -> int:
    relative = _u32(data, offset + 4)
    if relative == 0xFFFFFFFF:
        raise BGMRandomizerError("Sound archive contains a missing resource reference.")
    target = base + relative
    if not 0 <= target < len(data):
        raise BGMRandomizerError("Sound archive contains an out-of-range resource reference.")
    return target


def _info_block(data: bytes) -> tuple[int, bytearray]:
    if data[:4] != _CSAR_MAGIC or _u16(data, 4) != 0xFEFF:
        raise BGMRandomizerError("Expected a little-endian USUM CSAR sound archive.")
    block_count = _u16(data, 16)
    if block_count > 16:
        raise BGMRandomizerError(f"Invalid BCSAR block count {block_count}.")
    for index in range(block_count):
        entry = 20 + index * 12
        if _u16(data, entry) != _INFO_BLOCK_TYPE:
            continue
        offset = _u32(data, entry + 4)
        size = _u32(data, entry + 8)
        if offset + size > len(data):
            raise BGMRandomizerError("BCSAR INFO block exceeds the archive.")
        info = bytearray(data[offset:offset + size])
        if info[:4] != _INFO_MAGIC:
            raise BGMRandomizerError("BCSAR INFO block has the wrong magic.")
        return offset, info
    raise BGMRandomizerError("BCSAR has no INFO block.")


def _music_sound_records(info: bytearray) -> tuple[list[tuple[int, int]], int]:
    """
    Return ``(sound_record_offset, file_id)`` for external BGM streams and
    the number of unique non-silence files.
    """
    sounds = _reference(info, 8, 8)
    files = _reference(info, 56, 8)
    sound_count = _u32(info, sounds)
    file_count = _u32(info, files)
    records: list[tuple[int, int]] = []

    for index in range(sound_count):
        sound = _reference(info, sounds + 4 + index * 8, sounds)
        file_id = _u32(info, sound)
        if file_id >= file_count:
            raise BGMRandomizerError(f"Sound {index} references missing file {file_id}.")
        file_record = _reference(info, files + 4 + file_id * 8, files)
        if _u16(info, file_record) != _EXTERNAL_FILE_REFERENCE_TYPE:
            continue
        path_offset = _reference(info, file_record, file_record)
        try:
            path_end = info.index(0, path_offset)
            filename = bytes(info[path_offset:path_end]).decode("ascii")
        except (ValueError, UnicodeDecodeError) as exc:
            raise BGMRandomizerError("BCSAR contains an invalid external filename.") from exc
        lower = filename.lower()
        if not lower.startswith("bgm_") or not lower.endswith(".bcstm") or "silence" in lower:
            continue
        records.append((sound, file_id))

    unique_files = len({file_id for _, file_id in records})
    return records, unique_files


def randomize_bgm_archive(data: bytes, seed: int) -> tuple[bytes, dict[str, int]]:
    """
    Shuffle external BGM file-ID pointers in ``niji_sound.bcsar``.

    Every sound event keeps its own volume and behavior while resolving to
    another valid catalogued BGM stream. Duplicate references are changed
    together, and silence entries remain silence.
    """
    info_offset, info = _info_block(data)
    records, unique_count = _music_sound_records(info)
    if unique_count < 2:
        raise BGMRandomizerError(f"Need at least two BGM files to shuffle, found {unique_count}.")

    file_ids = sorted({file_id for _, file_id in records})
    shuffled = list(file_ids)
    rng = random.Random(f"{seed}:bgm")
    # One cycle guarantees that every music file maps to a different file.
    for index in range(len(shuffled) - 1, 0, -1):
        swap_index = rng.randrange(index)
        shuffled[index], shuffled[swap_index] = shuffled[swap_index], shuffled[index]
    mapping = dict(zip(file_ids, shuffled))

    for sound_offset, file_id in records:
        struct.pack_into("<I", info, sound_offset, mapping[file_id])

    output = bytearray(data)
    output[info_offset:info_offset + len(info)] = info
    return bytes(output), {
        "sound_entries": len(records),
        "unique_tracks": unique_count,
    }
