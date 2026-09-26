"""
Reader/writer for the encrypted Gen 7 3DS Pokemon text container.

Ported from UPR-ZX's GPL-licensed ``pptxt.N3DSTxtHandler`` so the USUM
patcher can update starter-selection text natively. The outer GameText
GARC is handled by :mod:`garc_lib`; this module handles one text subfile.
"""

from __future__ import annotations

import re
import struct

KEY_BASE = 0x7C89
KEY_ADVANCE = 0x2983
KEY_TERMINATOR = 0x0000
KEY_VARIABLE = 0x0010
KEY_TEXT_RETURN = 0xBE00
KEY_TEXT_CLEAR = 0xBE01
KEY_TEXT_WAIT = 0xBE02
KEY_TEXT_NULL = 0xBDFF

_DECODE_REMAP = {
    0xE07F: 0x202F,
    0xE08D: 0x2026,
    0xE08E: 0x2642,
    0xE08F: 0x2640,
}
_ENCODE_REMAP = {value: key for key, value in _DECODE_REMAP.items()}

_VARIABLE_RE = re.compile(r"^(?P<code>[0-9A-Fa-f]{4})(?:\((?P<args>[0-9A-Fa-f,]+)\))?$")


def read_texts(data: bytes) -> list[str]:
    """Decode every string in one Gen 7 text-container subfile."""
    if len(data) < 0x14:
        raise ValueError(f"Gen 7 text file is only {len(data)} bytes (minimum is 20).")

    sections, entries = struct.unpack_from("<HH", data, 0)
    total_length, initial_key, section_offset = struct.unpack_from("<III", data, 4)
    if section_offset + 4 > len(data):
        raise ValueError("Gen 7 text section offset points outside the file.")
    section_length = struct.unpack_from("<I", data, section_offset)[0]

    if sections != 1 or initial_key != 0 or section_length != total_length:
        raise ValueError(
            "Invalid Gen 7 text header "
            f"(sections={sections}, initial_key={initial_key}, "
            f"section_length={section_length}, total_length={total_length})."
        )

    table_end = section_offset + 4 + entries * 8
    if table_end > len(data):
        raise ValueError("Gen 7 text entry table extends beyond the file.")

    strings: list[str] = []
    for index in range(entries):
        row = section_offset + 4 + index * 8
        relative_offset, length_words = struct.unpack_from("<IH", data, row)
        start = section_offset + relative_offset
        end = start + length_words * 2
        if end > len(data):
            raise ValueError(f"Text entry {index} extends beyond the file.")
        decrypted = _crypt(data[start:end], _entry_key(index))
        strings.append(_decode_entry(decrypted))
    return strings


def save_texts(values: list[str]) -> bytes:
    """Encode strings into a complete Gen 7 text-container subfile."""
    entry_table = bytearray()
    text_data = bytearray()
    relative_data_offset = 4 + len(values) * 8

    for index, value in enumerate(values):
        plain = _encode_entry(value.strip())
        encrypted = _crypt(plain, _entry_key(index))
        entry_table += struct.pack(
            "<IHH",
            relative_data_offset + len(text_data),
            len(encrypted) // 2,
            0,
        )
        text_data += encrypted
        if len(encrypted) % 4 == 2:
            text_data += b"\x00\x00"

    section_length = 4 + len(entry_table) + len(text_data)
    header = struct.pack("<HHIII", 1, len(values), section_length, 0, 0x10)
    return header + struct.pack("<I", section_length) + entry_table + text_data


def _entry_key(index: int) -> int:
    return (KEY_BASE + index * KEY_ADVANCE) & 0xFFFF


def _rol16(value: int, bits: int) -> int:
    return ((value << bits) | (value >> (16 - bits))) & 0xFFFF


def _crypt(data: bytes, key: int) -> bytes:
    if len(data) % 2:
        raise ValueError("Encrypted Gen 7 text data must be UTF-16 word aligned.")
    result = bytearray(len(data))
    for offset in range(0, len(data), 2):
        word = struct.unpack_from("<H", data, offset)[0] ^ key
        struct.pack_into("<H", result, offset, word)
        key = _rol16(key, 3)
    return bytes(result)


def _decode_entry(data: bytes) -> str:
    words = list(struct.unpack(f"<{len(data) // 2}H", data))
    output: list[str] = []
    index = 0

    while index < len(words):
        value = words[index]
        index += 1
        if value == KEY_TERMINATOR:
            break
        if value == KEY_VARIABLE:
            token, index = _decode_variable(words, index)
            output.append(token)
        elif value == ord("\n"):
            output.append("\\n")
        elif value == ord("\\"):
            output.append("\\\\")
        elif value == ord("["):
            output.append("\\[")
        else:
            output.append(chr(_DECODE_REMAP.get(value, value)))
    return "".join(output)


def _decode_variable(words: list[int], index: int) -> tuple[str, int]:
    if index + 2 > len(words):
        raise ValueError("Truncated variable in Gen 7 text entry.")
    count = words[index]
    variable = words[index + 1]
    index += 2

    if variable == KEY_TEXT_RETURN:
        return "\\r", index
    if variable == KEY_TEXT_CLEAR:
        return "\\c", index
    if variable == KEY_TEXT_WAIT:
        if index >= len(words):
            raise ValueError("Truncated WAIT variable in Gen 7 text entry.")
        return f"[WAIT {words[index]}]", index + 1
    if variable == KEY_TEXT_NULL:
        if index >= len(words):
            raise ValueError("Truncated null-text variable in Gen 7 text entry.")
        return f"[~ {words[index]}]", index + 1

    arg_count = max(0, count - 1)
    if index + arg_count > len(words):
        raise ValueError("Truncated variable arguments in Gen 7 text entry.")
    args = words[index : index + arg_count]
    index += arg_count
    suffix = f"({','.join(f'{arg:04X}' for arg in args)})" if args else ""
    return f"[VAR {variable:04X}{suffix}]", index


def _encode_entry(text: str) -> bytes:
    words: list[int] = []
    index = 0

    while index < len(text):
        char = text[index]
        index += 1
        if char == "[":
            close = text.find("]", index)
            if close < 0:
                raise ValueError(f"Unterminated variable token in text: {text!r}")
            words.extend(_encode_variable(text[index:close]))
            index = close + 1
        elif char == "\\":
            if index >= len(text):
                raise ValueError(f"Trailing escape in text: {text!r}")
            escape = text[index]
            index += 1
            if escape == "n":
                words.append(ord("\n"))
            elif escape == "\\":
                words.append(ord("\\"))
            elif escape == "[":
                words.append(ord("["))
            elif escape == "r":
                words.extend((KEY_VARIABLE, 1, KEY_TEXT_RETURN))
            elif escape == "c":
                words.extend((KEY_VARIABLE, 1, KEY_TEXT_CLEAR))
            else:
                raise ValueError(f"Unsupported text escape \\{escape}.")
        else:
            value = _ENCODE_REMAP.get(ord(char), ord(char))
            if value > 0xFFFF:
                raise ValueError(f"Character {char!r} is outside Gen 7's UTF-16 BMP.")
            words.append(value)

    words.append(KEY_TERMINATOR)
    return struct.pack(f"<{len(words)}H", *words)


def _encode_variable(variable: str) -> list[int]:
    parts = variable.split(" ", 1)
    if len(parts) != 2:
        raise ValueError(f"Malformed Gen 7 text variable: [{variable}]")
    method, payload = parts

    if method == "~":
        return [KEY_VARIABLE, 1, KEY_TEXT_NULL, int(payload)]
    if method == "WAIT":
        return [KEY_VARIABLE, 1, KEY_TEXT_WAIT, int(payload)]
    if method != "VAR":
        raise ValueError(f"Unknown Gen 7 text variable method: {method}")

    match = _VARIABLE_RE.fullmatch(payload)
    if not match:
        raise ValueError(f"Malformed VAR token: [{variable}]")
    code = int(match.group("code"), 16)
    args_text = match.group("args")
    args = [int(arg, 16) for arg in args_text.split(",")] if args_text else []
    return [KEY_VARIABLE, 1 + len(args), code, *args]
