"""
shiny_patcher.py
=================
Patches the shiny-Pokemon generation routine inside a clean, decrypted
Gen 7 Ultra Sun / Ultra Moon `code.bin` (the ExeFS ARM executable).

Shiny odds are hardcoded in the ARM executable, not in any GARC, so this is
the one randomizer pass in this project that does not go through garc_lib.
The patched `code.bin` is dropped into the LayeredFS mod tree next to the
`romfs/` folder, as `exefs/code.bin`.

---------------------------------------------------------------------------
Reference: pk3DS (`kwsch/pk3DS`)
---------------------------------------------------------------------------
The shiny-rate patch does NOT live in a file called `ExeFSPatch.cs` - no
such file exists in pk3DS. The real implementation is
`pk3DS.WinForms/Subforms/ShinyRate.cs`, and pk3DS enables it for Gen 7:
`Main.cs`'s editor wiring lists `B_ShinyRate` in the **Gen 7** ExeFS editor
group (`case 7: exefs = [B_TM, B_TypeChart, B_ShinyRate];`), using the exact
same byte pattern as Gen 6 - there is no per-generation branching in
ShinyRate.cs at all.

It also does not touch any `CMP #0x10` / `0x0F` shiny threshold. The real
mechanism is the PID **reroll count**:

  * The engine generates a PID, checks it for shininess against the fixed
    1/4096 test, and loops that check `N` times; the Pokemon is shiny if any
    roll succeeds. Vanilla loads `N` from a caller struct field (normally 1;
    Shiny Charm/Masuda bump it).
  * pk3DS overwrites the *load* of that count with a constant `MOV`, so the
    loop always runs a fixed number of rerolls.

ShinyRate.cs:31 - the 12-byte anchor pattern it scans `code.bin` for:

    byte[] pattern = [0x01, 0x50, 0x85, 0xE2, 0x05, 0x00, 0x50, 0xE1, 0xDE, 0xFF, 0xFF, 0xCA];
    offset = Util.IndexOfBytes(exefsData, pattern, 0, 0) - 4;

Disassembled (ARM, little-endian words):

    E2855001   ADD  R5, R5, #1      ; reroll counter++
    E1500005   CMP  R0, R5          ; compare against the reroll limit in R0
    CAFFFFDE   BGT  <loop head>     ; keep rerolling while R0 > R5

The 4 bytes immediately *before* that anchor (hence `- 4`) are the
instruction that loads the limit into R0:

    23 00 D4 E5  =  E5D40023  =  LDRB R0, [R4, #0x23]

ShinyRate.cs replaces exactly those 4 bytes with `MOV R0, #rerolls`
(`Instruction.Bytes`, ShinyRate.cs:77-84):

    var bytes = new byte[] { 0, 0, 0xA0, 0xE3 };
    Argument.CopyTo(bytes, 0);

i.e. `<imm8> <rot> A0 E3` == the little-endian ARM word
`0xE3A00000 | (rot << 8) | imm8`. pk3DS ships a precomputed lookup table
(`Resources.asm_mov`) of every encodable value; this module computes the
identical set directly from ARM's immediate encoding rules instead, so
there's no binary blob to carry around.

"Already patched" detection and restore, verbatim from ShinyRate.cs:

    if (exefsData[offset] != 0x23)   // already patched
    ...
    new byte[] { 0x23, 0x00, 0xD4, 0xE5 }.CopyTo(exefsData, offset);   // restore

And the separate "everything is shiny" patch (ShinyRate.cs:88-111) flips one
branch condition byte from `0x0A` (`BEQ`) to `0xEA` (unconditional `B`),
located just past a second anchor pattern:

    byte[] pattern = [0x00, 0x20, 0x22, 0xE0, 0x02, 0x30, 0x21, 0xE2, 0x03, 0x20, 0x92, 0xE1, 0x1C, 0x00, 0x00];
    int index = IndexOfBytes(...) + pattern.Length;
    exefsData[index] = always ? 0xEA : 0x0A;

---------------------------------------------------------------------------
Odds math (ShinyRate.cs:124-129 / 168-177)
---------------------------------------------------------------------------
Each reroll is an independent 1/4096 check, so with `N` rerolls:

    P(shiny) = 1 - ((4096 - 1) / 4096) ** N

pk3DS displays exactly this, and inverts it the same way for its
"percentage -> reroll count" box. `rerolls_for_one_in()` below is that
inverse, expressed as "1 shiny in every N encounters".
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

# ---------------------------------------------------------------------------
# pk3DS ShinyRate.cs constants
# ---------------------------------------------------------------------------

# ShinyRate.cs:31 - anchor for the PID reroll loop.
PID_LOOP_PATTERN = bytes(
    [0x01, 0x50, 0x85, 0xE2, 0x05, 0x00, 0x50, 0xE1, 0xDE, 0xFF, 0xFF, 0xCA]
)
# The patch site is the instruction immediately before the anchor.
PID_LOOP_PATCH_BACKOFF = 4

# `LDRB R0, [R4, #0x23]` - the vanilla instruction at the patch site.
VANILLA_REROLL_LOAD = bytes([0x23, 0x00, 0xD4, 0xE5])

# ShinyRate.cs:89 - anchor for the shiny comparison branch.
ALWAYS_SHINY_PATTERN = bytes(
    [0x00, 0x20, 0x22, 0xE0, 0x02, 0x30, 0x21, 0xE2, 0x03, 0x20, 0x92, 0xE1, 0x1C, 0x00, 0x00]
)
ALWAYS_SHINY_ORIGINAL_BYTE = 0x0A  # BEQ  - only shiny when the check passes
ALWAYS_SHINY_PATCHED_BYTE = 0xEA   # B    - branch unconditionally, everything is shiny

# The per-roll shiny denominator baked into the engine (Gen 6 onward).
SHINY_ROLL_DENOMINATOR = 4096

# A decompressed .code.bin is always a whole number of 0x200-byte blocks
# (ShinyRate.cs:20 rejects anything else as "not decompressed").
CODE_BIN_BLOCK_SIZE = 0x200

# pk3DS clamps its own reroll spinner at ushort.MaxValue (ShinyRate.cs:136-138).
MAX_REROLLS = 0xFFFF


class ShinyPatchError(Exception):
    """Raised when a code.bin can't be patched (wrong file, already modified, etc)."""


# ---------------------------------------------------------------------------
# USUM executable Quality of Life patches
# ---------------------------------------------------------------------------

INSTANT_TEXT_ORIGINAL = (
    bytes.fromhex("00 50 D0 E5"),  # LDRB R5, [R0]
    bytes.fromhex("01 40 A0 E1"),  # MOV  R4, R1
)
INSTANT_TEXT_PATCHED = (
    bytes.fromhex("03 50 A0 E3"),  # MOV R5, #3
    bytes.fromhex("03 40 A0 E3"),  # MOV R4, #3
)
REMOVE_OUTLINES_ORIGINAL = bytes.fromhex("04 20 80 E5")  # STR R2, [R0, #4]
REMOVE_OUTLINES_PATCHED = bytes.fromhex("00 F0 20 E3")   # NOP

# File offsets in a decompressed code.bin. Gateshark runtime addresses are
# offset by 0x100000. v1.0 Ultra Moon was additionally verified byte-for-byte
# against the project's clean dump. v1.1/v1.2 addresses come from Sharkive;
# Ultra Sun v1.2 instant-text locations follow the version's verified +4
# US->UM layout difference and remain protected by the original-byte guard.
EXECUTABLE_QOL_SITES = {
    "ultra_sun": (
        ("1.0", (0x2D08FC, 0x2D0058), 0x32E2B8),
        ("1.1", (0x2D1B54, 0x2D12B0), 0x32FBA0),
        ("1.2", (0x2D1B58, 0x2D12B4), 0x32FBA4),
    ),
    "ultra_moon": (
        ("1.0", (0x2D08FC, 0x2D0058), 0x32E2B8),
        ("1.1", (0x2D1B54, 0x2D12B0), 0x32FBA0),
        ("1.2", (0x2D1B5C, 0x2D12B8), 0x32FBA8),
    ),
}


def _matches(data: bytes | bytearray, offset: int, expected: bytes) -> bool:
    return 0 <= offset <= len(data) - len(expected) and data[offset:offset + len(expected)] == expected


def patch_usum_quality_of_life(
    code_bin: bytes,
    game_version: str,
    *,
    instant_text: bool = False,
    remove_outlines: bool = False,
) -> tuple[bytes, dict[str, object]]:
    """
    Apply guarded instant-text and no-outline patches to USUM v1.0-v1.2.

    No address is written unless every requested site's clean instruction
    matches exactly. This prevents a wrong revision or externally modified
    executable from being corrupted.
    """
    if not instant_text and not remove_outlines:
        return code_bin, {
            "revision": None,
            "instant_text": False,
            "remove_outlines": False,
        }
    if len(code_bin) % CODE_BIN_BLOCK_SIZE:
        raise ShinyPatchError(
            f"code.bin is {len(code_bin)} bytes, which is not decompressed."
        )
    try:
        candidates = EXECUTABLE_QOL_SITES[game_version]
    except KeyError as exc:
        raise ShinyPatchError(f"Unsupported USUM game version {game_version!r}.") from exc

    matches: list[tuple[str, tuple[int, int], int]] = []
    for revision, text_offsets, outline_offset in candidates:
        text_matches = (
            not instant_text
            or all(
                _matches(code_bin, offset, expected)
                for offset, expected in zip(text_offsets, INSTANT_TEXT_ORIGINAL)
            )
        )
        outline_matches = (
            not remove_outlines
            or _matches(code_bin, outline_offset, REMOVE_OUTLINES_ORIGINAL)
        )
        if text_matches and outline_matches:
            matches.append((revision, text_offsets, outline_offset))

    if len(matches) != 1:
        detail = "none" if not matches else "multiple"
        raise ShinyPatchError(
            f"Could not uniquely identify a clean {game_version.replace('_', ' ').title()} "
            f"v1.0-v1.2 executable ({detail} compatible revisions found). "
            "The ROM may use an unsupported update or an externally modified code.bin."
        )

    revision, text_offsets, outline_offset = matches[0]
    data = bytearray(code_bin)
    if instant_text:
        for offset, replacement in zip(text_offsets, INSTANT_TEXT_PATCHED):
            data[offset:offset + 4] = replacement
    if remove_outlines:
        data[outline_offset:outline_offset + 4] = REMOVE_OUTLINES_PATCHED

    return bytes(data), {
        "revision": revision,
        "instant_text": instant_text,
        "remove_outlines": remove_outlines,
        "instant_text_offsets": text_offsets if instant_text else (),
        "remove_outlines_offset": outline_offset if remove_outlines else None,
    }


# ---------------------------------------------------------------------------
# ARM `MOV Rd, #imm` immediate encoding
# ---------------------------------------------------------------------------

def _ror32(value: int, rotation: int) -> int:
    rotation &= 31
    return ((value >> rotation) | (value << (32 - rotation))) & 0xFFFFFFFF


def encodable_mov_immediates() -> list[int]:
    """
    Every value expressible as an ARM data-processing immediate, ascending.

    ARM encodes an immediate as an 8-bit value rotated right by an even
    amount (2 * a 4-bit rotate field), so most integers are NOT directly
    encodable. This is the same set pk3DS ships as its precomputed
    `Resources.asm_mov` lookup table ("lazy precomputed table for MOV0 up to
    9000, lol" - ShinyRate.cs:139), regenerated from first principles.
    """
    values: set[int] = set()
    for rotate in range(16):
        for imm8 in range(256):
            values.add(_ror32(imm8, rotate * 2))
    return sorted(values)


_ENCODABLE_MOV_IMMEDIATES = encodable_mov_immediates()


def encode_mov_r0_immediate(value: int) -> tuple[bytes, int]:
    """
    Builds the 4 little-endian bytes of `MOV R0, #value`.

    Because ARM cannot encode every integer as an immediate, this rounds
    *up* to the next encodable value, exactly like pk3DS does
    (`InstructionList.Find(z => z.Value >= rerolls)` - ShinyRate.cs:140).

    Returns (bytes, actual_value_encoded).
    """
    if value < 0:
        raise ValueError(f"MOV immediate cannot be negative (got {value}).")

    actual = next((v for v in _ENCODABLE_MOV_IMMEDIATES if v >= value), None)
    if actual is None:
        raise ValueError(f"No encodable ARM immediate >= {value}.")

    for rotate in range(16):
        for imm8 in range(256):
            if _ror32(imm8, rotate * 2) == actual:
                # E3A00000 | (rotate << 8) | imm8, little-endian.
                word = 0xE3A00000 | (rotate << 8) | imm8
                return word.to_bytes(4, "little"), actual

    raise ValueError(f"Failed to encode {actual} as an ARM immediate.")  # unreachable


# ---------------------------------------------------------------------------
# Odds <-> reroll count
# ---------------------------------------------------------------------------

def odds_for_rerolls(rerolls: int) -> float:
    """P(shiny) for `rerolls` independent 1/4096 rolls (ShinyRate.cs:124-129)."""
    if rerolls <= 0:
        return 0.0
    return 1.0 - ((SHINY_ROLL_DENOMINATOR - 1) / SHINY_ROLL_DENOMINATOR) ** rerolls


def rerolls_for_one_in(denominator: int) -> int:
    """
    How many PID rerolls give roughly "1 shiny per `denominator` encounters".

    Inverts `odds_for_rerolls` (pk3DS does the same inversion for its
    percentage box, ShinyRate.cs:168-177) and rounds up, so the resulting
    odds are always at least as generous as requested.

    `denominator == SHINY_ROLL_DENOMINATOR` (4096) returns 1 - exactly
    vanilla - and `denominator == 1` ("always shiny") is not reachable by
    rerolling at all, so it returns MAX_REROLLS; use `always_shiny=True`
    in `patch_code_bin()` for a true guarantee.
    """
    if denominator <= 1:
        return MAX_REROLLS
    target = 1.0 / denominator
    rerolls = math.log(1.0 - target) / math.log((SHINY_ROLL_DENOMINATOR - 1) / SHINY_ROLL_DENOMINATOR)
    return max(1, min(MAX_REROLLS, math.ceil(rerolls - 1e-9)))


# ---------------------------------------------------------------------------
# The patch itself
# ---------------------------------------------------------------------------

def find_pid_reroll_patch_offset(code_bin: bytes) -> int:
    """
    Locates the reroll-count load instruction inside `code_bin`
    (ShinyRate.cs:30-36). Raises ShinyPatchError if the routine isn't found.
    """
    index = code_bin.find(PID_LOOP_PATTERN)
    if index < 0:
        raise ShinyPatchError(
            "Unable to find the PID generation routine in this code.bin. Make sure it is a "
            "clean, DECRYPTED and DECOMPRESSED Ultra Sun/Ultra Moon ExeFS .code.bin "
            "(a compressed one will not contain the expected ARM instruction pattern)."
        )
    offset = index - PID_LOOP_PATCH_BACKOFF
    if offset < 0:
        raise ShinyPatchError("PID generation routine found too close to the start of code.bin to patch.")
    return offset


def patch_code_bin(
    code_bin: bytes,
    rerolls: int | None = None,
    always_shiny: bool = False,
    restore: bool = False,
) -> tuple[bytes, dict[str, object]]:
    """
    Applies the pk3DS shiny patches to a clean, decrypted `code.bin` and
    returns (patched_bytes, summary).

    `rerolls`      - how many times the engine rerolls the PID for shininess.
                     1 is vanilla. Rounded up to the nearest ARM-encodable
                     immediate, exactly like pk3DS.
    `always_shiny` - additionally flip the shiny comparison branch so every
                     Pokemon is shiny regardless of PID.
    `restore`      - write the vanilla `LDRB R0, [R4, #0x23]` back instead
                     (pk3DS's "Restore Original" button, ShinyRate.cs:148-156).

    The input is never mutated; a new bytes object is returned.
    """
    if len(code_bin) % CODE_BIN_BLOCK_SIZE != 0:
        raise ShinyPatchError(
            f"code.bin is {len(code_bin)} bytes, which is not a multiple of "
            f"0x{CODE_BIN_BLOCK_SIZE:X} - it is still compressed. Decompress it first "
            "(e.g. with ctrtool/3dstool or pk3DS's own ExeFS extractor)."
        )

    data = bytearray(code_bin)
    offset = find_pid_reroll_patch_offset(data)

    summary: dict[str, object] = {
        "patch_offset": offset,
        "was_already_patched": data[offset] != VANILLA_REROLL_LOAD[0],
        "always_shiny": False,
        "rerolls_requested": rerolls,
        "rerolls_applied": None,
        "approx_odds_one_in": None,
    }

    if restore:
        data[offset:offset + 4] = VANILLA_REROLL_LOAD
        summary["rerolls_applied"] = 1
        summary["approx_odds_one_in"] = SHINY_ROLL_DENOMINATOR
    elif rerolls is not None:
        clamped = max(1, min(MAX_REROLLS, rerolls))
        patch_bytes, actual = encode_mov_r0_immediate(clamped)
        data[offset:offset + 4] = patch_bytes
        odds = odds_for_rerolls(actual)
        summary["rerolls_applied"] = actual
        summary["approx_odds_one_in"] = int(round(1.0 / odds)) if odds > 0 else None

    if always_shiny:
        index = data.find(ALWAYS_SHINY_PATTERN)
        if index < 0:
            raise ShinyPatchError(
                "Unable to find the shiny comparison branch in this code.bin, so 'always shiny' "
                "cannot be applied. The reroll-count patch above is unaffected."
            )
        branch_index = index + len(ALWAYS_SHINY_PATTERN)
        current = data[branch_index]
        if current not in (ALWAYS_SHINY_ORIGINAL_BYTE, ALWAYS_SHINY_PATCHED_BYTE):
            raise ShinyPatchError(
                f"Unexpected byte 0x{current:02X} at the shiny branch site (expected "
                f"0x{ALWAYS_SHINY_ORIGINAL_BYTE:02X} or 0x{ALWAYS_SHINY_PATCHED_BYTE:02X}) - "
                "this code.bin was modified externally."
            )
        data[branch_index] = ALWAYS_SHINY_PATCHED_BYTE
        summary["always_shiny"] = True
        summary["approx_odds_one_in"] = 1

    return bytes(data), summary


def patch_code_bin_file(
    source: Path | str,
    destination: Path | str,
    rerolls: int | None = None,
    always_shiny: bool = False,
    restore: bool = False,
) -> dict[str, object]:
    """
    Reads a clean `code.bin`, patches it, and writes the result to
    `destination` (creating parent directories as needed). The source file
    is only ever read from.
    """
    source = Path(source)
    destination = Path(destination)

    if not source.is_file():
        raise FileNotFoundError(
            f"Could not find a clean code.bin at {source}. Note that the normal flow does not "
            "need this helper at all - usum_patcher.py reads and decompresses the executable "
            "straight out of the player's .3ds/.cia and calls patch_code_bin() on the bytes."
        )

    patched, summary = patch_code_bin(
        source.read_bytes(), rerolls=rerolls, always_shiny=always_shiny, restore=restore
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(patched)
    summary["output"] = str(destination)
    return summary


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Patch shiny odds into a clean, decrypted Gen 7 USUM ExeFS code.bin, "
        "replicating pk3DS's ShinyRate.cs PID-reroll patch."
    )
    parser.add_argument("--input", required=True, help="Path to the clean, decompressed .code.bin")
    parser.add_argument("--output", required=True, help="Path to write the patched code.bin to")

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--rerolls", type=int, help=f"PID reroll count (1 = vanilla, max {MAX_REROLLS}).")
    group.add_argument(
        "--one-in",
        type=int,
        help=f"Target odds expressed as '1 shiny in N' ({SHINY_ROLL_DENOMINATOR} = vanilla). "
        "Converted to the nearest reroll count that is at least this generous.",
    )
    group.add_argument("--restore", action="store_true", help="Restore the vanilla reroll-count load.")

    parser.add_argument(
        "--always-shiny",
        action="store_true",
        help="Also flip the shiny comparison branch so every Pokemon is shiny.",
    )
    args = parser.parse_args()

    rerolls = args.rerolls
    if args.one_in is not None:
        rerolls = rerolls_for_one_in(args.one_in)

    summary = patch_code_bin_file(
        args.input,
        args.output,
        rerolls=rerolls,
        always_shiny=args.always_shiny,
        restore=args.restore,
    )

    print(f"Patch site: 0x{summary['patch_offset']:X} (already patched: {summary['was_already_patched']})")
    if summary["rerolls_applied"] is not None:
        print(f"PID rerolls: {summary['rerolls_applied']} -> approx 1 in {summary['approx_odds_one_in']}")
    if summary["always_shiny"]:
        print("Always-shiny branch patch applied.")
    print(f"Wrote patched code.bin to: {summary['output']}")


if __name__ == "__main__":
    main()
