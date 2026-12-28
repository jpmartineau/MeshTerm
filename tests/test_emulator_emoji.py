# SPDX-License-Identifier: Apache-2.0
"""Tests for the colour emoji of the emulator: the file of tiles, the terminal, and the pixels."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from prompt_toolkit.application.current import create_app_session
from prompt_toolkit.data_structures import Size

from meshterm import platforms
from meshterm.emulator import emoji
from meshterm.emulator.emoji import (
    EMOJI_FILE,
    TILE_H,
    TILE_W,
    drawn_platform,
    dump_tiles,
    inventory,
    load_tiles,
    tile_key,
)
from meshterm.emulator.font import MISSING, build_font
from meshterm.emulator.raster import Raster
from meshterm.emulator.vt import Terminal
from meshterm.platforms import CARDPUTER_ZERO, PICOCALC_LYRA, REGULAR, set_platform, with_emoji

_DUCK = "\U0001f986"
_CAT = "\U0001f431"
_RED = (255, 0, 0, 255)
_CLEAR = (0, 0, 0, 0)


def _tile(*, corner: tuple[int, int, int, int] = _RED) -> bytes:
    """A red tile. Its top-left pixel is ``corner``."""
    pixels = [_RED] * (TILE_W * TILE_H)
    pixels[0] = corner
    return bytes(channel for pixel in pixels for channel in pixel)


@pytest.fixture
def tiles(monkeypatch) -> dict[str, bytes]:
    """The emulator has a tile for the duck, and for no other emoji."""
    table = {_DUCK: _tile()}
    monkeypatch.setattr(emoji, "find_tiles", lambda: table)
    return table


# --- the file of tiles ----------------------------------------------------------------


def test_a_file_of_tiles_reads_back_as_it_was_written(tmp_path) -> None:
    """The key and the pixels of each tile survive the file."""
    flag = "\U0001f1e8\U0001f1e6"
    table = {_DUCK: _tile(), flag: _tile(corner=_CLEAR)}
    path = tmp_path / EMOJI_FILE
    path.write_bytes(dump_tiles(table))
    assert load_tiles(path) == table


def test_a_file_that_is_not_tiles_is_refused(tmp_path) -> None:
    """A file with other bytes at its start is not read as tiles."""
    path = tmp_path / EMOJI_FILE
    path.write_bytes(b"not a file of tiles")
    with pytest.raises(ValueError):
        load_tiles(path)


def test_an_absent_or_damaged_file_gives_no_tiles(tmp_path, monkeypatch) -> None:
    """With no file, or with a damaged file, the emulator has no tiles, and it does not stop."""
    monkeypatch.setenv("MESHTERM_EMULATOR_FONTS", str(tmp_path))
    emoji.find_tiles.cache_clear()
    try:
        assert emoji.find_tiles() == {}
        (tmp_path / EMOJI_FILE).write_bytes(dump_tiles({_DUCK: _tile()})[:40])
        emoji.find_tiles.cache_clear()
        assert emoji.find_tiles() == {}
        assert inventory() == frozenset()
    finally:
        emoji.find_tiles.cache_clear()


def test_the_key_of_a_tile_has_no_variation_selector() -> None:
    """A satellite with the selector for emoji presentation has the key of the bare satellite."""
    assert tile_key("\U0001f6f0️") == "\U0001f6f0"


def test_the_inventory_has_each_codepoint_of_a_tile_and_the_parts(tiles) -> None:
    """The fold lets the emoji of a tile pass, and also the parts that build an emoji."""
    found = inventory()
    assert ord(_DUCK) in found
    assert {0x200D, 0xFE0F, 0x20E3, 0x1F3FD} <= found
    assert ord(_CAT) not in found


# --- the platform ---------------------------------------------------------------------


def test_with_emoji_moves_one_flag_and_nothing_else() -> None:
    """``with_emoji`` sets the one flag. A platform that draws emoji already is not copied."""
    drawn = with_emoji(CARDPUTER_ZERO)
    assert drawn.emoji is True
    assert platforms.without_emoji(drawn) == CARDPUTER_ZERO
    assert with_emoji(REGULAR) is REGULAR


def test_the_emulator_draws_emoji_only_with_tiles_and_in_full_colour(tiles) -> None:
    """The Cardputer gets emoji when it has the tiles. The PicoCalc has 16 colours and gets none."""
    assert drawn_platform(CARDPUTER_ZERO).emoji is True
    assert drawn_platform(PICOCALC_LYRA) is PICOCALC_LYRA
    tiles.clear()
    assert drawn_platform(CARDPUTER_ZERO) is CARDPUTER_ZERO


def test_the_fold_lets_an_emoji_with_a_tile_pass(tiles) -> None:
    """An emoji with a tile stays. An emoji with no tile is ``?`` at its width, as before."""
    from meshterm.ui.theme import fold_text

    set_platform(with_emoji(CARDPUTER_ZERO))
    try:
        assert fold_text(f"{_DUCK}Steve {_CAT}") == f"{_DUCK}Steve ??"
        # A text mark of the app keeps its glyph of one cell.
        assert "\U0001f5d1" not in fold_text("\U0001f5d1 Clear")
    finally:
        set_platform(REGULAR)


def test_the_pinned_output_is_the_display_of_the_emulator(monkeypatch) -> None:
    """With emoji on, the session pins the output of the app session, not a new terminal.

    The emulator sets its own output on the app session. A new output would write the
    frames to the terminal that started the emulator.
    """
    from meshterm.ui.tui.colsnap import PinnedOutput
    from meshterm.ui.tui.session import TuiSession

    panel = SimpleNamespace(get_size=lambda: Size(rows=14, columns=53))
    monkeypatch.delenv("MESHTERM_COLUMN_SNAP", raising=False)
    monkeypatch.setenv("MESHTERM_FULL_WIDTH", "0")
    set_platform(with_emoji(CARDPUTER_ZERO))
    try:
        with create_app_session(output=panel):  # type: ignore[arg-type]
            out = TuiSession()._resolve_output()
        assert isinstance(out, PinnedOutput) and out._inner is panel
    finally:
        set_platform(REGULAR)


# --- the terminal ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "glyph",
    [
        _DUCK,
        "\U0001f6f0️",  # a satellite, with the selector for emoji presentation
        "\U0001f44b\U0001f3fd",  # a hand, with a skin tone
        "\U0001f469‍\U0001f4bb",  # a woman and a computer, joined
        "\U0001f1e8\U0001f1e6",  # the two halves of a flag
        "1️⃣",  # a keycap
    ],
)
def test_an_emoji_of_several_parts_is_one_glyph_of_two_cells(glyph: str) -> None:
    """Each part goes into the cell of its emoji. The text after it starts two cells later."""
    term = Terminal(8, 2)
    term.feed(glyph + "x")
    row = term.screen[0]
    assert row[0][0] == glyph
    assert row[1][0] == ""
    assert row[2][0] == "x"


def test_a_stranded_joiner_does_not_take_the_text_after_it() -> None:
    """A name that was cut after a joiner keeps the space and the text that follow it."""
    term = Terminal(8, 2)
    term.feed("\U0001f468‍ ab")
    row = term.screen[0]
    assert row[0][0] == "\U0001f468‍"
    assert [cell[0] for cell in row[2:5]] == [" ", "a", "b"]


def test_text_over_half_of_an_emoji_blanks_the_other_half() -> None:
    """A glyph written over the right half of a flag does not leave half a flag."""
    term = Terminal(8, 2)
    term.feed("\U0001f1e8\U0001f1e6\x1b[1;2Hz")
    row = term.screen[0]
    assert row[0][0] == " "
    assert row[1][0] == "z"


# --- the pixels -----------------------------------------------------------------------


def _pixel(raster: Raster, x: int, y: int) -> bytes:
    at = (raster.top + y) * raster.stride + (raster.left + x) * 3
    return bytes(raster.pixels[at : at + 3])


def test_an_emoji_is_drawn_from_its_tile_across_two_cells() -> None:
    """The tile fills the 12 pixels of both cells. A clear pixel shows the paper of the cell."""
    term = Terminal(53, 14)
    font = build_font({}, emoji={_DUCK: _tile(corner=_CLEAR)})
    raster = Raster(term, font, default_bg=(0, 0, 0))
    term.feed(f"\x1b[48;2;0;0;255m{_DUCK}")
    raster.update()
    assert _pixel(raster, 0, 0) == bytes((0, 0, 255))  # the clear corner: the paper
    assert _pixel(raster, 1, 0) == bytes((255, 0, 0))
    assert _pixel(raster, 11, 11) == bytes((255, 0, 0))  # the last pixel of the right cell
    assert _pixel(raster, 12, 0) == bytes((0, 0, 0))  # the cell after the emoji


def test_a_dim_emoji_is_drawn_at_half_strength() -> None:
    """A dim cell mixes its emoji halfway into the paper, as it mixes the ink of a glyph."""
    term = Terminal(53, 14)
    raster = Raster(term, build_font({}, emoji={_DUCK: _tile()}), default_bg=(0, 0, 0))
    term.feed(f"\x1b[2m{_DUCK}")
    raster.update()
    assert _pixel(raster, 5, 5) == bytes((127, 0, 0))


def test_an_emoji_with_no_tile_shows_as_a_gap() -> None:
    """With no tile, the left cell shows the hollow box of a missing glyph."""
    term = Terminal(53, 14)
    raster = Raster(term, build_font({}, emoji={_DUCK: _tile()}), default_bg=(0, 0, 0))
    term.feed("\x1b[38;2;255;255;255m" + _CAT)
    raster.update()
    for y, bits in enumerate(MISSING):
        for x in range(6):
            lit = bool(bits & (0x80 >> x))
            assert _pixel(raster, x, y) == bytes((255, 255, 255) if lit else (0, 0, 0))


def test_a_text_symbol_of_the_font_stays_text() -> None:
    """A sun with no request for an emoji is the glyph of the cell font, in the ink of its cell."""
    from meshterm.ui.tui.emoji_width import _reserved

    sun = "☀"
    assert sun in _reserved()
    solid = bytes([0xFC] * 12)
    font = build_font({ord(sun): solid}, emoji={sun: _tile()})

    term = Terminal(53, 14)
    raster = Raster(term, font, default_bg=(0, 0, 0))
    # The app gives a lone sun two cells. The emulator does the same when its widths are set.
    term.screen[0][0] = (sun, term.screen[0][0][1])
    term.screen[0][1] = ("", term.screen[0][1][1])
    raster.redraw()
    ink = raster.default_fg
    assert _pixel(raster, 0, 0) == bytes(ink)

    # With the selector, the same sun is an emoji, and its tile is drawn.
    term.screen[0][0] = (sun + "️", term.screen[0][0][1])
    raster.redraw()
    assert _pixel(raster, 0, 0) == bytes((255, 0, 0))
