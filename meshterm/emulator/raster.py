# SPDX-License-Identifier: Apache-2.0
"""Cells to pixels: the display that the emulator shows, drawn from a :class:`~.vt.Terminal`.

The Cardputer Zero's display is 320×170. Its grid of 53 columns of 6 pixels and 14 rows of
12 pixels leaves a two-pixel margin at the right and at the bottom. This module divides
the margin equally, so that the grid is at the centre. A Linux console (the PicoCalc's)
starts its grid at the top-left corner of the display instead. It also draws bold as
bright: a dim palette colour becomes the matching bright colour, in the same glyph.
``top_left`` and ``bold_is_bright`` copy these two behaviours.

The pixels are packed directly into the byte layout that the destination wants: 16-bit
RGB565 for the Cardputer's framebuffer, 24-bit RGB for a desktop window. Thus nothing
converts a full frame on its way out.

Only the rows that the terminal reports as dirty are drawn again. A cell is drawn by
lookup, not pixel by pixel. Each triple of (6-bit row pattern, foreground, background) is
packed one time, and the twelve packed rows of a cell are kept together as a block. A text
row is then twelve joins of its blocks, and each joined pixel row goes to the display in
one piece. This is what makes a full paint affordable on a 1 GHz core.
"""

from __future__ import annotations

from collections.abc import Callable

from .emoji import TILE_H, TILE_W, tile_key
from .font import CELL_H, CELL_W, Font
from .vt import BOLD, DIM, HIDDEN, REVERSE, RGB, STRIKE, UNDERLINE, Terminal

#: The size of the Cardputer Zero's display, in pixels.
PANEL_W = 320
PANEL_H = 170

#: A packer: one colour to the bytes of the destination, for one pixel.
Packer = Callable[[RGB], bytes]

#: The flags that change the shape of a glyph. The other flags change only its colours,
#: and the key of a block holds the colours already.
_SHAPE = HIDDEN | UNDERLINE | STRIKE

#: How many blocks the painter keeps before it starts again. A block is small, because it
#: shares its rows with the spans. But a map can ask for many pairs of colours.
_BLOCK_LIMIT = 16384


def rgb565(colour: RGB) -> bytes:
    """``colour`` as one little-endian RGB565 pixel (the format of the Cardputer's framebuffer)."""
    r, g, b = colour
    value = (r >> 3) << 11 | (g >> 2) << 5 | b >> 3
    return value.to_bytes(2, "little")


def rgb888(colour: RGB) -> bytes:
    """``colour`` as one 24-bit RGB pixel (the format of a desktop window)."""
    return bytes(colour)


def _blend(a: RGB, b: RGB) -> RGB:
    """Halfway from ``a`` to ``b``: how the ink of a dim cell is drawn."""
    return ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2, (a[2] + b[2]) // 2)


class Raster:
    """The pixels of the display, kept in step with a terminal.

    Args:
        terminal: The grid to draw.
        font: The cell font.
        pack: How one pixel is laid out in :attr:`pixels`.
        default_fg: The ink of a cell whose style names none.
        default_bg: The paper of a cell whose style names none.
        width: The width of the display in pixels.
        height: The height of the display in pixels.
        top_left: Start the grid at the top-left corner of the display, as a Linux
            console does, instead of at the centre.
        bold_is_bright: Draw bold as the Linux console does. A foreground from the eight
            dim slots of the palette takes the matching bright colour (slot ``n + 8``),
            and the glyph stays regular, because a console font has no bold face.
    """

    def __init__(
        self,
        terminal: Terminal,
        font: Font,
        *,
        pack: Packer = rgb888,
        default_fg: RGB = (170, 170, 170),
        default_bg: RGB = (0, 0, 0),
        width: int = PANEL_W,
        height: int = PANEL_H,
        top_left: bool = False,
        bold_is_bright: bool = False,
    ) -> None:
        """Lay out the grid on the display, and fill it with the default paper."""
        self.terminal = terminal
        self.font = font
        self.pack = pack
        self.default_fg = default_fg
        self.default_bg = default_bg
        self.width = width
        self.height = height
        self.bpp = len(pack((0, 0, 0)))
        self.stride = width * self.bpp
        self.left = 0 if top_left else (width - terminal.cols * CELL_W) // 2
        self.top = 0 if top_left else (height - terminal.rows * CELL_H) // 2
        palette = terminal.palette
        self._bright = {palette[n]: palette[n + 8] for n in range(8)} if bold_is_bright else None
        self.pixels = bytearray(pack(default_bg) * (width * height))
        self._spans: dict[tuple[int, RGB, RGB], bytes] = {}
        self._blocks: dict[tuple[str, RGB, RGB, int, bool], tuple[bytes, ...]] = {}
        self._tiles: dict[tuple[str, RGB, bool], tuple[bytes, ...] | None] = {}
        # The symbols that are text by default, which the app gives two cells when alone
        # (``☀``, ``❤``). With no request for an emoji, such a symbol stays the glyph of
        # the cell font, if the font has it. The import loads the TUI, so it is here.
        self._text: frozenset[str] = frozenset()
        if font.emoji:
            from ..ui.tui.emoji_width import reserved

            self._text = reserved()

    def _span(self, bits: int, fg: RGB, bg: RGB) -> bytes:
        """The six pixels of one glyph row, packed (cached by pattern and colours)."""
        key = (bits, fg, bg)
        span = self._spans.get(key)
        if span is None:
            ink, paper = self.pack(fg), self.pack(bg)
            span = b"".join(ink if bits & (0x80 >> x) else paper for x in range(CELL_W))
            if len(self._spans) > 65536:
                self._spans.clear()
            self._spans[key] = span
        return span

    def _new_block(self, key: tuple[str, RGB, RGB, int, bool]) -> tuple[bytes, ...]:
        """Pack the twelve pixel rows of one cell, and keep them under ``key``.

        Args:
            key: The character of the cell (``""`` for the right half of a wide
                character), its ink and its paper as they are drawn, the flags that
                change its shape (:data:`_SHAPE`), and whether the glyph has the bold face.
        """
        char, fg, bg, shape, bold = key
        if shape & HIDDEN or char == "":
            glyph = bytes(CELL_H)
        else:
            glyph = self.font.glyph(char, bold=bold)
        if shape & UNDERLINE:
            glyph = glyph[: CELL_H - 2] + b"\xfc" + glyph[CELL_H - 1 :]
        if shape & STRIKE:
            glyph = glyph[:6] + b"\xfc" + glyph[7:]
        if len(self._blocks) >= _BLOCK_LIMIT:
            self._blocks.clear()
        block = self._blocks[key] = tuple(self._span(bits, fg, bg) for bits in glyph)
        return block

    def _tile(self, cluster: str, bg: RGB, dim: bool) -> tuple[bytes, ...] | None:
        """The pixel rows of the emoji ``cluster`` on the paper ``bg``, packed, or ``None``.

        A tile has an alpha channel, so it is mixed with the paper of its cell one time
        for each paper, and then kept. A dim cell draws its emoji at half strength.
        """
        key = (cluster, bg, dim)
        if key in self._tiles:
            return self._tiles[key]
        raw = self.font.emoji.get(tile_key(cluster))
        rows: tuple[bytes, ...] | None = None
        if raw is not None:
            pack = self.pack
            built = []
            for y in range(TILE_H):
                line = []
                for x in range(TILE_W):
                    at = (y * TILE_W + x) * 4
                    alpha = raw[at + 3] // 2 if dim else raw[at + 3]
                    line.append(
                        pack(
                            (
                                (raw[at] * alpha + bg[0] * (255 - alpha)) // 255,
                                (raw[at + 1] * alpha + bg[1] * (255 - alpha)) // 255,
                                (raw[at + 2] * alpha + bg[2] * (255 - alpha)) // 255,
                            )
                        )
                    )
                built.append(b"".join(line))
            rows = tuple(built)
        if len(self._tiles) > 4096:
            self._tiles.clear()
        self._tiles[key] = rows
        return rows

    def update(self) -> list[tuple[int, int]]:
        """Draw again the rows that the terminal reports as changed.

        Returns:
            The bands of pixel rows ``(first_y, last_y_exclusive)`` that changed, in
            order. They are for a destination that writes only the parts that changed.
        """
        rows = sorted(self.terminal.take_dirty())
        for row in rows:
            self._draw_row(row)
        bands: list[tuple[int, int]] = []
        for row in rows:
            y0 = self.top + row * CELL_H
            if bands and bands[-1][1] == y0:
                bands[-1] = (bands[-1][0], y0 + CELL_H)
            else:
                bands.append((y0, y0 + CELL_H))
        return bands

    def redraw(self) -> None:
        """Mark each row as dirty, and draw the whole display again."""
        self.terminal.take_dirty()
        for row in range(self.terminal.rows):
            self._draw_row(row)

    def _draw_row(self, row: int) -> None:
        """Draw one text row: one block for each cell, joined into full pixel rows.

        The blocks of the row are collected first. Then pixel row ``n`` of the text row is
        row ``n`` of each block, joined, and it goes to :attr:`pixels` in one write. The
        painter wrote each pixel row of each cell by itself before, which is 636 writes
        for a text row. A full paint took approximately ten times longer (measured with a
        replay of a session on a PicoCalc, 2026-12-28).

        The picture of an emoji is a block also. It is as tall as a cell and as wide as
        two cells, so it has the place of its two cells in the join.
        """
        cells = self.terminal.screen[row]
        emoji = self.font.emoji
        known = self._blocks
        bright = self._bright
        default_fg, default_bg = self.default_fg, self.default_bg
        last = len(cells) - 1
        blocks: list[tuple[bytes, ...]] = []
        covered = False
        for col, (char, style) in enumerate(cells):
            if covered:
                # The right half of an emoji that the cell before drew.
                covered = False
                continue
            fg = style.fg or default_fg
            bg = style.bg or default_bg
            flags = style.flags
            bold = bool(flags & BOLD)
            if bold and bright is not None:
                fg, bold = bright.get(fg, fg), False
            if flags & REVERSE:
                fg, bg = bg, fg
            if flags & DIM:
                fg = _blend(fg, bg)
            if emoji and char and col < last and cells[col + 1][0] == "" and not flags & HIDDEN:
                # A wide character. A colour tile is drawn across its two cells. A text
                # symbol that the cell font has, written with no request for an emoji,
                # stays the glyph of the font.
                text_glyph = len(char) == 1 and self.font.has(ord(char)) and char in self._text
                tile = None if text_glyph else self._tile(char, bg, bool(flags & DIM))
                if tile is not None:
                    blocks.append(tile)
                    covered = True
                    continue
            key = (char, fg, bg, flags & _SHAPE, bold)
            blocks.append(known.get(key) or self._new_block(key))
        pixels, stride = self.pixels, self.stride
        at = (self.top + row * CELL_H) * stride + self.left * self.bpp
        size = len(cells) * CELL_W * self.bpp
        # Strict: each block has the height of a cell, the picture of an emoji also.
        for parts in zip(*blocks, strict=True):
            pixels[at : at + size] = b"".join(parts)
            at += stride
