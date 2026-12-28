# SPDX-License-Identifier: Apache-2.0
"""The colour emoji that the emulator draws: one 12×12 tile for each emoji.

The cell font (:mod:`~.font`) has one ink colour for each cell and no emoji. An emoji is
two cells wide, thus it has a box of 12×12 pixels. The emulator draws that box from a
small colour picture, a *tile*. The size is the size of the first emoji sets of the
Japanese telephones, which also were 12×12.

The tiles are in one file, :data:`EMOJI_FILE`, next to the font of the emulator
(:func:`~.font.font_dir`). ``scripts/cardputer-zero/build-emoji-tiles.py`` builds the
file from a directory of emoji pictures. When the file is absent, the emulator draws no
emoji, and the fold of the platform changes each emoji to a mark of the cell font.

The layout of the file is: the 8 bytes of :data:`MAGIC`, then the number of tiles (4
bytes, little-endian), then each tile. A tile is the length of its key (1 byte), the key
(UTF-8), and ``TILE_W × TILE_H`` pixels of 4 bytes (red, green, blue, alpha), row by row.
The key is the emoji with each variation selector removed (:func:`tile_key`).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..platforms import Platform

#: The size of a tile, in pixels: two cells wide, one cell high.
TILE_W = 12
TILE_H = 12

#: The name of the file of tiles in the font directory of the emulator.
EMOJI_FILE = "emoji-12.bin"

#: The first bytes of a file of tiles.
MAGIC = b"MTEMOJI1"

_TILE_BYTES = TILE_W * TILE_H * 4

_VS16 = "️"
_VS15 = "︎"

#: The codepoints that build an emoji from several parts, and draw nothing alone: the
#: joiner, the selector for emoji presentation, the keycap, the five skin tones, and the
#: tag characters of the subdivision flags.
PARTS: frozenset[int] = frozenset(
    (0x200D, 0xFE0F, 0x20E3, *range(0x1F3FB, 0x1F400), *range(0xE0020, 0xE0080))
)


def tile_key(cluster: str) -> str:
    """The key of the tile for ``cluster``: the emoji with each variation selector removed."""
    return cluster.replace(_VS16, "")


def load_tiles(path: Path) -> dict[str, bytes]:
    """The tiles of the file ``path``, by key.

    Raises:
        OSError: The file cannot be read.
        ValueError: The file is not a file of tiles.
    """
    data = path.read_bytes()
    if data[:8] != MAGIC:
        raise ValueError(f"{path} is not a file of emoji tiles")
    count = int.from_bytes(data[8:12], "little")
    tiles: dict[str, bytes] = {}
    at = 12
    for _ in range(count):
        if at >= len(data):
            raise ValueError(f"{path} ends before its last tile")
        size = data[at]
        key = data[at + 1 : at + 1 + size].decode("utf-8")
        at += 1 + size
        tile = data[at : at + _TILE_BYTES]
        if len(tile) != _TILE_BYTES:
            raise ValueError(f"{path} ends before its last tile")
        tiles[key] = tile
        at += _TILE_BYTES
    return tiles


def dump_tiles(tiles: dict[str, bytes]) -> bytes:
    """The bytes of a file of tiles: the opposite of :func:`load_tiles`."""
    parts = [MAGIC, len(tiles).to_bytes(4, "little")]
    for key in sorted(tiles):
        raw = key.encode("utf-8")
        parts.append(bytes((len(raw),)) + raw + tiles[key])
    return b"".join(parts)


@lru_cache(maxsize=1)
def find_tiles() -> dict[str, bytes]:
    """The tiles of the emulator, or an empty table when the file is absent or damaged."""
    from .font import font_dir

    try:
        return load_tiles(font_dir() / EMOJI_FILE)
    except (OSError, ValueError):
        return {}


def drawn_platform(platform: Platform) -> Platform:
    """``platform`` as the emulator draws it: with emoji, if the emulator has their tiles.

    Only a display in full colour gets them. The PicoCalc has 16 colours, and its real
    console draws no emoji, so its emulated display draws none either.
    """
    from ..platforms import with_emoji

    if platform.truecolor and platform.font and find_tiles():
        return with_emoji(platform)
    return platform


def inventory() -> frozenset[int]:
    """Each codepoint that is in an emoji with a tile, and the parts that join them.

    The fold of the platform lets these codepoints pass. With no file of tiles, the result
    is empty, and the fold changes each emoji as it does on a display with no emoji.
    """
    tiles = find_tiles()
    if not tiles:
        return frozenset()
    return frozenset(ord(char) for key in tiles for char in key) | PARTS
