# SPDX-License-Identifier: Apache-2.0
"""Tests for the colour emoji of the emulator: the file of tiles, the terminal, and the pixels."""

from __future__ import annotations

import importlib.util
import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from prompt_toolkit.application.current import create_app_session
from prompt_toolkit.data_structures import Size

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
from meshterm.platforms import (
    CARDPUTER_ZERO,
    PICOCALC_LYRA,
    REGULAR,
    set_platform,
    with_emoji_tiles,
)

_DUCK = "\U0001f986"
_CAT = "\U0001f431"
_KEY = "\U0001f511"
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


def test_a_damaged_file_gets_a_warning_and_an_absent_file_gets_none(
    tmp_path, monkeypatch, caplog
) -> None:
    """A file that MeshTerm cannot read is named in the log. No file is the usual state.

    The read itself writes nothing, because MeshTerm has no log at that time. The report
    writes the line later, and only for a display that takes the tiles.
    """
    monkeypatch.setenv("MESHTERM_EMULATOR_FONTS", str(tmp_path))
    log = logging.getLogger("meshterm")
    emoji.find_tiles.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="meshterm"):
            assert emoji.find_tiles() == {}
            emoji.report_damage(CARDPUTER_ZERO, log)
            assert not caplog.records
            (tmp_path / EMOJI_FILE).write_bytes(b"not a file of tiles")
            emoji.find_tiles.cache_clear()
            assert emoji.find_tiles() == {}
            assert not caplog.records
            emoji.report_damage(PICOCALC_LYRA, log)
            assert not caplog.records
            emoji.report_damage(CARDPUTER_ZERO, log)
        assert [record.levelname for record in caplog.records] == ["WARNING"]
        assert EMOJI_FILE in caplog.records[0].getMessage()
    finally:
        emoji.find_tiles.cache_clear()


def test_the_key_of_a_tile_has_no_variation_selector() -> None:
    """A satellite with the selector for emoji presentation has the key of the bare satellite."""
    assert tile_key("\U0001f6f0\ufe0f") == "\U0001f6f0"


def test_the_inventory_has_each_codepoint_of_a_tile_and_the_parts(tiles) -> None:
    """The fold lets the emoji of a tile pass, and also the parts that build an emoji."""
    found = inventory()
    assert ord(_DUCK) in found
    assert {0x200D, 0xFE0F, 0x20E3, 0x1F3FD} <= found
    assert ord(_CAT) not in found


# --- the platform ---------------------------------------------------------------------


def test_with_emoji_tiles_moves_one_flag_and_nothing_else() -> None:
    """``with_emoji_tiles`` sets the one flag. ``emoji`` stays clear for an icon with no tile."""
    drawn = with_emoji_tiles(CARDPUTER_ZERO)
    assert drawn.emoji_tiles is True
    assert drawn.emoji is False
    assert replace(drawn, emoji_tiles=False) == CARDPUTER_ZERO
    assert with_emoji_tiles(drawn) is drawn
    # A terminal draws the emoji of the regular platform, so it has no use for pictures.
    assert with_emoji_tiles(REGULAR) is REGULAR


def test_the_emulator_draws_emoji_only_with_tiles_and_in_full_colour(tiles) -> None:
    """The Cardputer gets emoji when it has the tiles. The PicoCalc has 16 colours and gets none."""
    assert drawn_platform(CARDPUTER_ZERO).emoji_tiles is True
    assert drawn_platform(PICOCALC_LYRA) is PICOCALC_LYRA
    tiles.clear()
    assert drawn_platform(CARDPUTER_ZERO) is CARDPUTER_ZERO


def test_the_fold_lets_an_emoji_with_a_tile_pass(tiles) -> None:
    """An emoji with a tile stays. An emoji with no tile is ``?`` at its width, as before."""
    from meshterm.ui.theme import fold_text

    set_platform(with_emoji_tiles(CARDPUTER_ZERO))
    try:
        assert fold_text(f"{_DUCK}Steve {_CAT}") == f"{_DUCK}Steve ??"
        # A text mark of the app keeps its glyph of one cell.
        assert "\U0001f5d1" not in fold_text("\U0001f5d1 Clear")
    finally:
        set_platform(REGULAR)


def test_an_icon_of_the_app_is_its_emoji_where_the_display_has_its_tile(tiles) -> None:
    """An icon of MeshTerm with a tile is the emoji. With no tile, it is its compact glyph.

    The key is an icon of MeshTerm (a managed node). Without tiles, the Cardputer Zero draws
    it as a glyph of the basic character set. With a tile for it, the display draws the
    emoji, in two cells, as a terminal does. The padlock has no tile here, so it keeps its
    glyph: the display can only draw ``?`` for it. The bin is a text mark of the app. It
    measures one cell on each platform, so it keeps its glyph also with a tile.
    """
    from rich.cells import cell_len

    from meshterm.ui.fontset import FONTS
    from meshterm.ui.theme import fold_text, glyph

    lock, trash = "\U0001f512", "\U0001f5d1"
    tiles[_KEY] = _tile()
    tiles[trash] = _tile()
    font = FONTS[CARDPUTER_ZERO.font]
    set_platform(CARDPUTER_ZERO)
    try:
        compact = {icon: glyph(icon) for icon in (_KEY, lock, trash)}
        assert all(mark != icon for icon, mark in compact.items())
        assert all(ord(char) in font for mark in compact.values() for char in mark)
        set_platform(with_emoji_tiles(CARDPUTER_ZERO))
        assert glyph(_KEY) == _KEY and cell_len(_KEY) == 2
        assert fold_text(glyph(_KEY)) == _KEY
        assert glyph(lock) == compact[lock]
        assert glyph(trash) == compact[trash]
        assert fold_text(f"the {_KEY} is here") == f"the {_KEY} is here"
        set_platform(CARDPUTER_ZERO)
        assert glyph(_KEY) == compact[_KEY]
    finally:
        set_platform(REGULAR)


def test_each_icon_is_two_cells_or_keeps_its_glyph(monkeypatch) -> None:
    """With a tile for each icon, an icon is its emoji only if it measures two cells.

    A tile is two cells wide. An icon of one cell (a text mark of the app, or an icon that
    is no emoji) keeps its compact glyph, so no row gets a picture in half of its cells.
    """
    from rich.cells import cell_len

    from meshterm.ui.theme import _GLYPH_MAP, glyph
    from meshterm.ui.tui.emoji_width import APP_TEXT_MARKS

    table = {icon: _tile() for icon in _GLYPH_MAP}
    monkeypatch.setattr(emoji, "find_tiles", lambda: table)
    set_platform(with_emoji_tiles(CARDPUTER_ZERO))
    try:
        for icon, compact in _GLYPH_MAP.items():
            drawn = glyph(icon)
            assert drawn == (icon if cell_len(icon) == 2 else compact), icon
        assert all(glyph(mark) != mark for mark in APP_TEXT_MARKS if mark in _GLYPH_MAP)
    finally:
        set_platform(REGULAR)


def test_a_reaction_shows_its_emoji_where_the_display_has_tiles(tiles) -> None:
    """A reaction is content. With its tile it is the emoji, and without it its stand-in.

    The display has a tile for the duck only. A reaction with the cat keeps its stand-in
    there, because the display can only draw the cat as ``?``.
    """
    from meshterm.ui import widgets

    reaction = SimpleNamespace(emoji=_DUCK, plain="duck")
    no_tile = SimpleNamespace(emoji=_CAT, plain="cat")
    set_platform(CARDPUTER_ZERO)
    try:
        assert widgets.reaction_mark(reaction) == "duck"  # type: ignore[arg-type]
        set_platform(with_emoji_tiles(CARDPUTER_ZERO))
        assert widgets.reaction_mark(reaction) == _DUCK  # type: ignore[arg-type]
        assert widgets.reaction_mark(no_tile) == "cat"  # type: ignore[arg-type]
        set_platform(REGULAR)
        assert widgets.reaction_mark(no_tile) == _CAT  # type: ignore[arg-type]
    finally:
        set_platform(REGULAR)


def test_the_tiles_need_no_pins(monkeypatch) -> None:
    """With the tiles, the session wraps no output: the pins stay off.

    MeshTerm's own terminal gives each glyph the cells that the app measured. Thus the
    session uses the output that the emulator set on the app session, with no wrapper.
    """
    from meshterm.ui.tui import colsnap
    from meshterm.ui.tui.session import TuiSession

    panel = SimpleNamespace(get_size=lambda: Size(rows=14, columns=53))
    monkeypatch.delenv("MESHTERM_COLUMN_SNAP", raising=False)
    monkeypatch.setenv("MESHTERM_FULL_WIDTH", "0")
    set_platform(with_emoji_tiles(CARDPUTER_ZERO))
    try:
        assert colsnap.enabled() is False
        with create_app_session(output=panel):  # type: ignore[arg-type]
            assert TuiSession()._resolve_output() is None
    finally:
        set_platform(REGULAR)


def test_the_pinned_output_is_the_display_of_the_emulator(monkeypatch) -> None:
    """Where the pins are on, the session pins the output of the app session, not a new terminal.

    The emulator sets its own output on the app session. A new output would write the
    frames to the terminal that started the emulator. The pins are on for a display of
    MeshTerm's own only where the platform itself draws emoji.
    """
    from meshterm.ui.tui.colsnap import PinnedOutput
    from meshterm.ui.tui.session import TuiSession

    panel = SimpleNamespace(get_size=lambda: Size(rows=14, columns=53))
    monkeypatch.delenv("MESHTERM_COLUMN_SNAP", raising=False)
    monkeypatch.setenv("MESHTERM_FULL_WIDTH", "0")
    set_platform(replace(CARDPUTER_ZERO, emoji=True))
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
        "\U0001f6f0\ufe0f",  # a satellite, with the selector for emoji presentation
        "\U0001f44b\U0001f3fd",  # a hand, with a skin tone
        "\U0001f469\u200d\U0001f4bb",  # a woman and a computer, joined
        "\U0001f1e8\U0001f1e6",  # the two halves of a flag
        "1\ufe0f\u20e3",  # a keycap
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
    term.feed("\U0001f468\u200d ab")
    row = term.screen[0]
    assert row[0][0] == "\U0001f468\u200d"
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
    from meshterm.ui.tui.emoji_width import reserved

    sun = "☀"
    assert sun in reserved()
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
    term.screen[0][0] = (sun + "\ufe0f", term.screen[0][0][1])
    raster.redraw()
    assert _pixel(raster, 0, 0) == bytes((255, 0, 0))


# --- the script that builds the file --------------------------------------------------


def _builder():  # noqa: ANN202 - a module
    """The script that builds the file of tiles, loaded from its path. It needs Pillow."""
    pytest.importorskip("PIL")
    root = Path(__file__).resolve().parent.parent
    script = root / "scripts" / "cardputer-zero" / "build-emoji-tiles.py"
    spec = importlib.util.spec_from_file_location("build_emoji_tiles", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_builder_follows_a_link_that_git_wrote_as_text(tmp_path, capsys) -> None:
    """A flag that is a link in Noto Emoji gets the tile of its target, also on Windows.

    Some flags of Noto Emoji are symbolic links: the flag of Bouvet Island is the flag of
    Norway. Git on Windows writes such a link as a small text file that has the name of its
    target, and the script stopped at the first one. A file that is not a picture, and not
    such a link, gets no tile, and the build continues. A name that leaves the directory is
    not a link.
    """
    builder = _builder()
    from PIL import Image

    pictures = tmp_path / "pictures"
    flags = tmp_path / "flags"
    pictures.mkdir()
    flags.mkdir()
    Image.new("RGBA", (72, 72), (255, 0, 0, 255)).save(pictures / "emoji_u1f986.png")
    Image.new("RGBA", (72, 48), (0, 0, 255, 255)).save(flags / "NO.png")
    (flags / "BV.png").write_text("NO.png", encoding="utf-8")
    (flags / "XX.png").write_text("not a picture", encoding="utf-8")
    (flags / "YY.png").write_text("../flags/NO.png", encoding="utf-8")
    output = tmp_path / EMOJI_FILE

    assert builder.main([str(pictures), str(output), "--flags", str(flags)]) == 0

    built = load_tiles(output)
    norway, bouvet = "\U0001f1f3\U0001f1f4", "\U0001f1e7\U0001f1fb"
    assert set(built) == {_DUCK, norway, bouvet}
    assert built[bouvet] == built[norway]
    refused = capsys.readouterr().err
    assert "XX.png" in refused and "YY.png" in refused and "BV.png" not in refused
