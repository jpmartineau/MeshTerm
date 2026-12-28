#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the file of 12×12 emoji tiles that the emulator draws (``emoji-12.bin``).

    build-emoji-tiles.py PICTURES OUTPUT [--flags DIRECTORY]

``PICTURES`` is a directory of square PNG pictures, one for each emoji. The name of a
picture gives its codepoints in hexadecimal: ``emoji_u1f986.png`` and
``emoji_u1f468_200d_1f469.png`` (Noto Emoji), or ``1f986.png`` and ``1f468-200d-1f469.png``
(Twemoji). ``--flags`` adds a directory of country flags that are named by their
two-letter code (``CA.png``, the ``region-flags`` of Noto Emoji).

Each picture is made smaller to 12×12 pixels with a box filter. A source of 72 pixels
divides by exactly six, so each pixel of a tile is the mean of a 6×6 block. This script
needs Pillow. MeshTerm itself does not: it reads only the file that this script writes.

Some flags of Noto Emoji are symbolic links: ``BV.png`` is the flag of Norway. Git on
Windows writes such a link as a small text file that has the name of its target. The
script reads that name and uses the picture of the target. A file that is not a picture
gets no tile, and the script names it at the end.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PIL import Image, UnidentifiedImageError

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from meshterm.emulator.emoji import TILE_H, TILE_W, dump_tiles  # noqa: E402

_HEX = re.compile(r"[0-9a-fA-F]{2,6}")

#: The largest file that can be a link that git wrote as text: one file name.
_LINK_BYTES = 255


def _key(stem: str) -> str | None:
    """The emoji that the name of a picture gives, with no variation selector."""
    name = stem.removeprefix("emoji_u")
    parts = re.split(r"[_-]", name)
    if not parts or not all(_HEX.fullmatch(part) for part in parts):
        return None
    codes = [int(part, 16) for part in parts]
    return "".join(chr(code) for code in codes if code != 0xFE0F)


def _flag_key(stem: str) -> str | None:
    """The pair of Regional Indicators for a two-letter country code."""
    if len(stem) != 2 or not stem.isalpha() or not stem.isascii():
        return None
    return "".join(chr(0x1F1E6 + ord(letter) - ord("A")) for letter in stem.upper())


def _linked(path: Path) -> Path | None:
    """The picture that ``path`` names, if ``path`` is a link that git wrote as text.

    The text must be the name of one PNG file in the same directory, and nothing else.
    """
    try:
        if path.stat().st_size > _LINK_BYTES:
            return None
        name = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not name.endswith(".png") or Path(name).name != name or name == path.name:
        return None
    target = path.with_name(name)
    return target if target.is_file() else None


def _picture(path: Path) -> Image.Image | None:
    """The picture at ``path``, or ``None`` if the file is not a picture."""
    for candidate in (path, _linked(path)):
        if candidate is None:
            continue
        try:
            return Image.open(candidate).convert("RGBA")
        except (OSError, UnidentifiedImageError):
            continue
    return None


def _tile(path: Path) -> bytes | None:
    """The picture at ``path`` as one tile: 12×12 pixels of red, green, blue, alpha.

    Returns:
        The tile, or ``None`` if the file is not a picture.
    """
    picture = _picture(path)
    if picture is None:
        return None
    width, height = picture.size
    if width != height:
        # A flag is wider than it is high. Fit the width, and put it at the centre.
        scale = TILE_W / width
        small = picture.resize((TILE_W, max(1, round(height * scale))), Image.Resampling.BOX)
        tile = Image.new("RGBA", (TILE_W, TILE_H), (0, 0, 0, 0))
        tile.paste(small, (0, (TILE_H - small.size[1]) // 2))
        return tile.tobytes()
    return picture.resize((TILE_W, TILE_H), Image.Resampling.BOX).tobytes()


def main(argv: list[str]) -> int:
    """Build the file. Refer to the module docstring for the arguments."""
    flags: Path | None = None
    if "--flags" in argv:
        at = argv.index("--flags")
        flags = Path(argv[at + 1])
        del argv[at : at + 2]
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    pictures, output = Path(argv[0]), Path(argv[1])
    tiles: dict[str, bytes] = {}
    refused: list[str] = []

    def add(key: str | None, path: Path) -> None:
        if not key or key in tiles:
            return
        tile = _tile(path)
        if tile is None:
            refused.append(path.name)
        else:
            tiles[key] = tile

    for path in sorted(pictures.glob("*.png")):
        add(_key(path.stem), path)
    if flags is not None:
        for path in sorted(flags.glob("*.png")):
            add(_flag_key(path.stem), path)
    output.write_bytes(dump_tiles(tiles))
    print(f"{len(tiles)} tiles -> {output} ({output.stat().st_size} bytes)")
    if refused:
        print(f"not a picture, no tile: {', '.join(refused)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
