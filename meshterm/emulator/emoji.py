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

The tiles are for each emoji on the display: an emoji that a person wrote (in a node name,
a message, or a reaction), and an icon of MeshTerm itself. An icon that has no tile keeps
its mark of the cell font (refer to :attr:`~meshterm.platforms.Platform.emoji_tiles`).

The layout of the file is: the 8 bytes of :data:`MAGIC`, then the number of tiles (4
bytes, little-endian), then each tile. A tile is the length of its key (1 byte), the key
(UTF-8), and ``TILE_W × TILE_H`` pixels of 4 bytes (red, green, blue, alpha), row by row.
The key is the emoji with each variation selector removed (:func:`tile_key`).
"""

from __future__ import annotations

import logging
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

#: Variation selector 16, the request for emoji presentation. No key of a tile has it.
_VS16 = "\ufe0f"

#: Why the file of tiles gave no tiles, when the file is there and MeshTerm cannot read
#: it. :func:`find_tiles` sets it, and :func:`report_damage` writes it to the log.
_damage: str | None = None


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
    """The tiles of the emulator, or an empty table when the file is absent or damaged.

    An absent file is the usual state, and it has no message. A file that is there, but that
    MeshTerm cannot read, is damage, and the function keeps the reason for
    :func:`report_damage`. It does not write the reason to the log itself, because the
    first read is while MeshTerm chooses its platform, and MeshTerm has no log then.
    """
    global _damage
    from .font import font_dir

    _damage = None
    path = font_dir() / EMOJI_FILE
    if not path.is_file():
        return {}
    try:
        return load_tiles(path)
    except (OSError, ValueError) as error:
        _damage = f"cannot read the emoji tiles in {path}, so no emoji is drawn: {error}"
        return {}


def has_tile(cluster: str) -> bool:
    """Whether the emulator has a tile for the emoji ``cluster``, and thus can draw it."""
    return tile_key(cluster) in find_tiles()


def _takes_tiles(platform: Platform) -> bool:
    """Whether the emulator draws emoji tiles on the display of ``platform``.

    Only a display in full colour gets them. The PicoCalc has 16 colours, and its real
    console draws no emoji, so its emulated display draws none either.
    """
    return bool(platform.truecolor and platform.font)


def drawn_platform(platform: Platform) -> Platform:
    """``platform`` as the emulator draws it: with emoji tiles, if the emulator has them."""
    from ..platforms import with_emoji_tiles

    if _takes_tiles(platform) and find_tiles():
        return with_emoji_tiles(platform)
    return platform


def report_damage(platform: Platform, log: logging.Logger) -> None:
    """Write to ``log`` why the display of ``platform`` has no emoji, if a file is damaged.

    An absent file gets no line, and neither does a display that takes no tiles. A file
    that MeshTerm cannot read gets one warning. Without that line, a damaged file and an
    absent file look the same to the user: no emoji, and no reason. The command line
    calls this function when the log is ready (refer to :func:`find_tiles`).
    """
    if _takes_tiles(platform) and not find_tiles() and _damage is not None:
        log.warning("%s", _damage)


def inventory() -> frozenset[int]:
    """Each codepoint that is in an emoji with a tile, and the parts that join them.

    The fold of the platform lets these codepoints pass. With no file of tiles, the result
    is empty, and the fold changes each emoji as it does on a display with no emoji. The
    parts are those of the app's own rule for a glyph
    (:data:`~meshterm.ui.tui.emoji_width.PARTS`).
    """
    tiles = find_tiles()
    if not tiles:
        return frozenset()
    from ..ui.tui.emoji_width import PARTS

    return frozenset(ord(char) for key in tiles for char in key) | {ord(part) for part in PARTS}
