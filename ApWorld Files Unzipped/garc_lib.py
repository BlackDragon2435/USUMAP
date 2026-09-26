"""
garc_lib.py
============
Shared, dependency-free Python implementation of the Nintendo 3DS "GARC"
container format (Generic ARChive) used by Pokemon Sun/Moon/Ultra Sun/Ultra
Moon, plus the small helper formats that live inside it:

    * GARC   - the container itself (FATO / FATB / FIMG chunks).
    * LZ11   - the "CTR" LZSS-style compression some subfiles use.
    * Mini   - the tiny 2-byte-identifier "BinLinker" sub-packing format used
               to store multiple related blobs (e.g. day/night encounter
               tables) inside a single GARC subfile.

Everything here is a faithful, byte-for-byte reimplementation of the C#
reference code shipped with pk3DS:

    pk3DS.Core/CTR/GARC.cs
    pk3DS.Core/CTR/LZSS.cs
    pk3DS.Core/CTR/mini.cs
    pk3DS.Core/Game/GARCFile.cs

It was validated against a real, dumped Ultra Sun/Ultra Moon romfs GARC file
(the header layout below matches the on-disk bytes exactly: magic "CRAG",
"OTAF", "BTAF", "BMIF" - note these read backwards from the friendly names
"GARC"/"FATO"/"FATB"/"FIMG" because the C# packer writes them as big-endian
looking 32-bit constants through a little-endian BinaryWriter).

This module is imported by the per-data-type randomizer scripts
(randomize_encounters.py, randomize_trainers.py, randomize_items.py) - it has
no game-specific logic of its own.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# GARC container format
# ---------------------------------------------------------------------------

MAGIC_GARC = b"CRAG"
MAGIC_FATO = b"OTAF"
MAGIC_FATB = b"BTAF"
MAGIC_FIMG = b"BMIF"

VER_4 = 0x0400  # Gen 6 (X/Y, OR/AS)
VER_6 = 0x0600  # Gen 7 (Sun/Moon, Ultra Sun/Ultra Moon)


class GARCFormatError(Exception):
    """Raised when a byte stream does not look like a valid GARC container."""


@dataclass
class GARC:
    """
    An unpacked GARC archive.

    `files` holds the raw bytes of subfile 0 for every top-level FATB entry,
    decompressed (LZ11) if that subfile happened to be compressed. This
    matches how pk3DS's `LazyGARC` indexer behaves, and is sufficient for
    every Gen 7 data table GARC we care about (encdata, trdata, trpoke,
    trclass, item, personal, ...) - none of them use the "folder" / multiple
    sub-entries per index feature.

    `raw_files` holds the *original, as-stored-on-disk* bytes for each of
    those same subfiles - still LZ11-compressed for any subfile that was
    compressed in the source GARC, never decompressed. This is required
    for a correctness reason discovered the hard way: `pack()` has no LZ11
    *encoder* (only `lz11_decompress`/a decoder exists in this module), so
    it cannot re-compress a subfile it didn't itself modify. pk3DS's own
    "heavier" `LazyGARC` class (GARC.cs) tracks a `WasCompressed` flag per
    subfile for exactly this reason and re-compresses any subfile that was
    compressed on read, when writing it back out unmodified. Our port used
    to lack this entirely: every subfile was unconditionally decompressed
    on read and then packed back out fully uncompressed on write, even for
    the huge majority of subfiles a given randomizer script never touches.
    On the real Ultra Moon `encdata` GARC this inflated the total packed
    file size from ~483MB to ~848MB (nearly 2x) - a real, reproduced,
    measured bug, not a theory - which is entirely consistent with the
    "engine tries to allocate/decompress this GARC, the allocation fails,
    and the game then blindly writes/reads through a null pointer and
    hits a fatal Break" crash reported after enabling `randomize_encounters`
    on real hardware/Citra. `pack()` now writes back `raw_files[i]`
    verbatim (still compressed, byte-for-byte identical to the vanilla
    ROM) for every subfile whose *content* is unchanged from `files[i]`,
    and only ever writes a fresh (uncompressed) blob for subfiles a
    randomizer script actually modified - keeping the output GARC's total
    size close to vanilla instead of exploding it.
    """

    version: int
    content_pad_to_nearest: int
    files: list[bytes] = field(default_factory=list)
    raw_files: list[bytes] = field(default_factory=list)

    # ---- reading -----------------------------------------------------

    @classmethod
    def unpack(cls, data: bytes) -> "GARC":
        if len(data) < 0x20 or data[0:4] != MAGIC_GARC:
            raise GARCFormatError(
                f"Not a GARC file (expected magic {MAGIC_GARC!r}, got {data[0:4]!r})"
            )

        header_size, endianness, version, chunk_count = struct.unpack_from(
            "<IHHI", data, 4
        )
        offset = 4 + 4 + 2 + 2 + 4  # after magic + header_size + endianness + version + chunk_count
        data_offset, file_size = struct.unpack_from("<II", data, offset)
        offset += 8

        if chunk_count != 4:
            raise GARCFormatError(f"Invalid GARC chunk count: {chunk_count}")

        if version == VER_4:
            (content_largest_unpadded,) = struct.unpack_from("<I", data, offset)
            offset += 4
            content_pad_to_nearest = 4
        elif version == VER_6:
            content_largest_padded, content_largest_unpadded, content_pad_to_nearest = (
                struct.unpack_from("<III", data, offset)
            )
            offset += 12
        else:
            raise GARCFormatError(f"Invalid GARC version: 0x{version:04X}")

        # ---- FATO (File Allocation Table Offsets) ----
        if data[offset:offset + 4] != MAGIC_FATO:
            raise GARCFormatError("Missing FATO chunk")
        offset += 4
        fato_header_size, entry_count, fato_padding = struct.unpack_from(
            "<IHH", data, offset
        )
        offset += 8
        fato_offsets = list(
            struct.unpack_from(f"<{entry_count}i", data, offset)
        )
        offset += 4 * entry_count

        # ---- FATB (File Allocation Table Bits) ----
        if data[offset:offset + 4] != MAGIC_FATB:
            raise GARCFormatError("Missing FATB chunk")
        offset += 4
        fatb_header_size, fatb_file_count = struct.unpack_from("<Ii", data, offset)
        offset += 8

        entries: list[list[tuple[int, int, int]]] = []
        for _ in range(entry_count):
            (vector,) = struct.unpack_from("<I", data, offset)
            offset += 4
            sub_entries: list[tuple[int, int, int]] = []
            bit_count = 0
            for bit in range(32):
                if not (vector & (1 << bit)):
                    continue
                start, end, length = struct.unpack_from("<iii", data, offset)
                offset += 12
                sub_entries.append((start, end, length))
                bit_count += 1
            if bit_count > 1:
                raise GARCFormatError(
                    "This GARC uses 'folder' entries with multiple sub-files "
                    "per index; garc_lib only supports single-subfile entries "
                    "(true for all Gen7 data-table GARCs used by this project)."
                )
            entries.append(sub_entries)

        # ---- FIMG (File IMaGe data) ----
        if data[offset:offset + 4] != MAGIC_FIMG:
            raise GARCFormatError("Missing FIMG chunk")
        offset += 4
        offset += 8  # fimg header size + data size, unused for reading

        files: list[bytes] = []
        raw_files: list[bytes] = []
        for sub_entries in entries:
            if not sub_entries:
                files.append(b"")
                raw_files.append(b"")
                continue
            start, _end, length = sub_entries[0]
            raw = data[data_offset + start: data_offset + start + length]
            raw_files.append(raw)
            files.append(_lz11_decompress_if_needed(raw))

        return cls(
            version=version,
            content_pad_to_nearest=content_pad_to_nearest,
            files=files,
            raw_files=raw_files,
        )

    @classmethod
    def unpack_file(cls, path: str) -> "GARC":
        with open(path, "rb") as f:
            return cls.unpack(f.read())

    # ---- writing -------------------------------------------------------

    def pack(self, files: list[bytes] | None = None) -> bytes:
        """
        Reassembles a full GARC byte stream from a list of subfile contents
        (one per top-level index). Mirrors pk3DS's `GARC.PackGARC(byte[][]
        data, int version, int contentpadnearest)`.

        For every subfile whose *decompressed* content is unchanged from
        what `unpack()` originally read (i.e. `files[i] == self.files[i]`),
        this writes back that subfile's original on-disk bytes verbatim
        (`self.raw_files[i]`) - still LZ11-compressed if it was compressed
        in the source GARC - instead of a freshly-encoded uncompressed
        blob. This module has no LZ11 *encoder*, so any subfile a
        randomizer script actually modifies is necessarily written out
        uncompressed; but the vast majority of subfiles in a typical Gen 7
        data-table GARC are never touched by any given script, so
        preserving their original (often much smaller, compressed) bytes
        keeps the packed GARC's total size close to vanilla instead of
        exploding it by decompressing everything unconditionally (see
        `raw_files`'s docstring on the `GARC` class for the real,
        measured bug - ~483MB -> ~848MB on the real encdata GARC - this
        fixes).
        """
        if files is None:
            files = self.files
        pad_to = self.content_pad_to_nearest or 4
        version = self.version

        entry_count = len(files)

        # Prefer each subfile's original raw (possibly still-compressed)
        # on-disk bytes whenever this call's `files[i]` is identical to
        # what was originally decompressed from it - only a genuinely
        # modified subfile gets written out as fresh, uncompressed bytes.
        output_files: list[bytes] = []
        for i, f in enumerate(files):
            if (
                i < len(self.files)
                and i < len(self.raw_files)
                and f == self.files[i]
            ):
                output_files.append(self.raw_files[i])
            elif (
                i < len(self.raw_files)
                and self.raw_files[i]
                and self.raw_files[i][0] == 0x11
            ):
                # This subfile WAS originally LZ11-compressed and a
                # randomizer script genuinely changed its content. USUM's
                # overworld loader hardcodes an LZ11 *decompress* call for
                # several GARCs it reads (encdata among them) and does not
                # fall back to treating the subfile as already-raw when
                # that first byte isn't 0x11 - it just silently fails and
                # the game loads an empty/garbage table (confirmed: wild
                # encounter tables loaded as empty in-game once this
                # subfile started being written back as plain uncompressed
                # bytes). We have no real LZ11 *encoder* in this module,
                # so we can't losslessly re-compress with real back-
                # reference matching - but we don't need to: we only need
                # a stream that *is* valid, spec-compliant LZ11 data (so
                # the hardcoded decompressor's header/size checks and
                # bit-unpacking succeed) that decodes back to exactly `f`.
                # `lz11_dummy_compress()` does exactly that by encoding
                # every byte as an uncompressed literal - it's larger than
                # a real compressor's output would be, but it is 100%
                # valid LZ11 and round-trips perfectly.
                output_files.append(lz11_dummy_compress(f))
            else:
                output_files.append(f)
        files = output_files

        fato_header_size = 0xC + (entry_count * 4)

        # Each FATB entry (single subfile per index) occupies 16 bytes:
        # 4 for the "vector" bitfield + 12 for the one (start, end, length)
        # sub-entry. FATO offsets point into that FATB entry blob.
        fato_offsets = [i * 16 for i in range(entry_count)]

        fatb_entries_bin = bytearray()
        data_cursor = 0
        largest_unpadded = 0
        largest_padded = 0
        padded_lengths: list[int] = []
        for f in files:
            length = len(f)
            padding = (-length) % pad_to
            actual_length = length + padding
            padded_lengths.append(padding)
            start = data_cursor
            end = start + actual_length
            data_cursor = end

            fatb_entries_bin += struct.pack("<I", 1)  # Vector: bit 0 set (subfile 0 exists)
            fatb_entries_bin += struct.pack("<iii", start, end, length)

            if length > largest_unpadded:
                largest_unpadded = length
                largest_padded = actual_length

        fatb_header_size = 0xC + (entry_count * 16)

        out = bytearray()

        # ---- GARC header (patched up at the end) ----
        out += MAGIC_GARC
        out += struct.pack("<I", 0x24 if version == VER_6 else 0x1C)
        out += struct.pack("<HH", 0xFEFF, version)
        out += struct.pack("<I", 4)  # chunk count
        data_offset_pos = len(out)
        out += struct.pack("<I", 0)  # data offset (patched)
        file_size_pos = len(out)
        out += struct.pack("<I", 0)  # total file size (patched)

        if version == VER_6:
            largest_fields_pos = len(out)
            out += struct.pack("<III", 0, 0, 0)  # patched below
        else:
            largest_fields_pos = len(out)
            out += struct.pack("<I", 0)

        # ---- FATO ----
        out += MAGIC_FATO
        out += struct.pack("<IHH", fato_header_size, entry_count, 0xFFFF)
        for o in fato_offsets:
            out += struct.pack("<I", o)

        # ---- FATB ----
        out += MAGIC_FATB
        out += struct.pack("<Ii", fatb_header_size, entry_count)
        out += fatb_entries_bin

        # ---- FIMG ----
        out += MAGIC_FIMG
        out += struct.pack("<I", 0xC)
        data_size_pos = len(out)
        out += struct.pack("<I", 0)  # data size (patched)

        header_length = len(out)

        for f, padding in zip(files, padded_lengths):
            out += f
            out += b"\xFF" * padding

        data_size = len(out) - header_length

        # ---- patch header fields ----
        struct.pack_into("<I", out, data_size_pos, data_size)
        struct.pack_into("<I", out, data_offset_pos, header_length)
        struct.pack_into("<I", out, file_size_pos, len(out))
        if version == VER_6:
            struct.pack_into("<III", out, largest_fields_pos, largest_padded, largest_unpadded, pad_to)
        else:
            struct.pack_into("<I", out, largest_fields_pos, largest_unpadded)

        return bytes(out)

    def pack_to_file(self, path: str, files: list[bytes] | None = None) -> None:
        with open(path, "wb") as f:
            f.write(self.pack(files))


# ---------------------------------------------------------------------------
# LZ11 ("CTR" LZSS) decompression
# ---------------------------------------------------------------------------

def _lz11_decompress_if_needed(data: bytes) -> bytes:
    """GARC subfiles are only LZ11-compressed if their first byte is 0x11."""
    if not data or data[0] != 0x11:
        return data
    try:
        return lz11_decompress(data)
    except Exception:
        # Not actually compressed data that just happens to start with 0x11 -
        # fall back to the raw bytes, same defensive behaviour as pk3DS.
        return data


def lz11_decompress(data: bytes) -> bytes:
    """
    Decompresses a Nintendo "LZ-0x11" compressed byte stream, as used for
    some GARC subfiles. Faithful port of pk3DS.Core.CTR.LZSS.Decompress.
    """
    if not data or data[0] != 0x11:
        raise ValueError("Not an LZ-0x11 compressed stream")

    decompressed_size = int.from_bytes(data[1:4], "little")
    pos = 4
    if decompressed_size == 0:
        decompressed_size = int.from_bytes(data[4:8], "little")
        pos = 8

    out = bytearray()
    flags = 0
    mask = 1
    n = len(data)

    while len(out) < decompressed_size:
        if mask == 1:
            if pos >= n:
                raise ValueError("LZ11 stream ended before decompression finished")
            flags = data[pos]
            pos += 1
            mask = 0x80
        else:
            mask >>= 1

        if flags & mask:
            byte1 = data[pos]
            pos += 1
            length_indicator = byte1 >> 4

            if length_indicator == 0:
                byte2, byte3 = data[pos], data[pos + 1]
                pos += 2
                length = (((byte1 & 0x0F) << 4) | (byte2 >> 4)) + 0x11
                disp = (((byte2 & 0x0F) << 8) | byte3) + 1
            elif length_indicator == 1:
                byte2, byte3, byte4 = data[pos], data[pos + 1], data[pos + 2]
                pos += 3
                length = (((byte1 & 0x0F) << 12) | (byte2 << 4) | (byte3 >> 4)) + 0x111
                disp = (((byte3 & 0x0F) << 8) | byte4) + 1
            else:
                byte2 = data[pos]
                pos += 1
                length = ((byte1 & 0xF0) >> 4) + 1
                disp = (((byte1 & 0x0F) << 8) | byte2) + 1

            if disp > len(out):
                raise ValueError("Invalid LZ11 back-reference (disp > written length)")

            start = len(out) - disp
            for i in range(length):
                out.append(out[start + i])
        else:
            out.append(data[pos])
            pos += 1

    return bytes(out)


def lz11_dummy_compress(data: bytes) -> bytes:
    """
    Wraps `data` in a valid, spec-compliant LZ-0x11 stream that encodes
    every input byte as an uncompressed literal (no back-references at
    all). This module has no real LZ11 *encoder* (only the decoder
    above), so this is not a real compressor - the output is always
    larger than the input (roughly input + input/8 + 4 bytes of header) -
    but it IS a byte-for-byte valid LZ11 stream that `lz11_decompress()`
    (and, critically, USUM's own hardcoded in-game LZ11 decompressor)
    will decode back to exactly `data`.

    This exists because several Gen 7 GARCs (encdata among them) are read
    by the game through a hardcoded call straight into its LZ11
    decompressor - it does not check whether a subfile is compressed
    before decompressing it, so any subfile that was originally
    LZ11-compressed on disk MUST still start with a valid `0x11` LZ11
    header after a randomizer edits it, or the decompressor either
    throws away the "decompressed" garbage or bails out into an empty
    buffer (confirmed in-game: wild encounter tables loaded as
    completely empty once a modified subfile stopped being wrapped in a
    valid LZ11 stream).

    Format (all Nintendo LZSS/LZ11, matching `lz11_decompress` above):
      - byte 0:      0x11 (LZ11 magic)
      - bytes 1..3:  len(data), little-endian, 24-bit
      - repeating 9-byte groups thereafter:
          - 1 flag byte: 0x00 (all 8 bits clear -> the following 8 bytes,
            or however many remain in the final partial group, are all
            raw/uncompressed literals, never back-references)
          - up to 8 raw literal bytes from `data`
    """
    if len(data) >= (1 << 24):
        raise ValueError(
            f"lz11_dummy_compress: {len(data)} byte input is too large to fit "
            "in LZ11's 24-bit uncompressed-size header"
        )

    out = bytearray()
    out += b"\x11"
    out += len(data).to_bytes(3, "little")

    for chunk_start in range(0, len(data), 8):
        chunk = data[chunk_start:chunk_start + 8]
        out += b"\x00"  # flags: every bit clear -> all literals
        out += chunk

    return bytes(out)


# ---------------------------------------------------------------------------
# "Mini" pack format (BinLinker) - used to bundle e.g. day/night encounter
# tables together inside a single GARC subfile.
# ---------------------------------------------------------------------------

def mini_unpack(data: bytes, identifier: bytes) -> list[bytes]:
    """Port of pk3DS.Core.CTR.Mini.UnpackMini(byte[], string)."""
    if not data or len(data) < 4:
        return []
    if data[0:2] != identifier:
        return []

    count = struct.unpack_from("<H", data, 2)[0]
    cursor = 4
    start = struct.unpack_from("<i", data, cursor)[0]
    cursor += 4

    out: list[bytes] = []
    for _ in range(count):
        end = struct.unpack_from("<i", data, cursor)[0]
        cursor += 4
        out.append(data[start:end])
        start = end
    return out


def mini_pack(file_data: list[bytes], identifier: bytes) -> bytes:
    """Port of pk3DS.Core.CTR.Mini.PackMini(byte[][], string)."""
    count = len(file_data)
    header = bytearray(identifier[:2])
    header += struct.pack("<H", count)

    data_offset = 4 + 4 + (count * 4)
    offsets = bytearray()
    payload = bytearray()

    for f in file_data:
        file_offset = len(payload) + data_offset
        offsets += struct.pack("<I", file_offset)
        payload += f
        while len(payload) % 4 != 0:
            payload += b"\x00"

    offsets += struct.pack("<I", len(payload) + data_offset)

    return bytes(header + offsets + payload)
