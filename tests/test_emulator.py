# SPDX-License-Identifier: Apache-2.0
"""Tests for the emulator of the Cardputer: its terminal, keys, font, pixels, and a whole run."""

from __future__ import annotations

import logging
import mmap
import os
import random
import threading
import time

import pytest
from prompt_toolkit.input.vt100_parser import Vt100Parser
from prompt_toolkit.keys import Keys

from meshterm.emulator import raster as raster_module
from meshterm.emulator.font import CELL_H, CELL_W, MARKS, MISSING, build_font, load_bdf
from meshterm.emulator.framebuffer import (
    CARDPUTER,
    PICOCALC,
    PICOCALC_LAYOUT,
    Device,
    Framebuffer,
    KeyState,
    WrittenFramebuffer,
)
from meshterm.emulator.keys import Key, encode
from meshterm.emulator.raster import PANEL_H, PANEL_W, Raster, rgb565, rgb888
from meshterm.emulator.run import panel_output, run
from meshterm.emulator.vt import BOLD, DIM, HIDDEN, REVERSE, STRIKE, UNDERLINE, Style, Terminal
from meshterm.emulator.window import key_from_tk
from meshterm.ui.tui.fkeys import CARDPUTER_ZERO_DECK

_BDF = """STARTFONT 2.1
FONT test
SIZE 12 72 72
FONTBOUNDINGBOX 6 12 0 -2
FONT_ASCENT 10
FONT_DESCENT 2
CHARS 1
STARTCHAR A
ENCODING 65
BBX 6 12 0 -2
BITMAP
00
00
70
88
88
88
F8
88
88
88
00
00
ENDCHAR
ENDFONT
"""


def _parsed(data: str) -> list[Keys | str]:
    keys: list[Keys | str] = []
    parser = Vt100Parser(lambda press: keys.append(press.key))
    parser.feed(data)
    parser.flush()
    return keys


# --- the terminal ---------------------------------------------------------------------


def test_text_lands_where_the_cursor_is_and_wraps_at_the_edge() -> None:
    """The text starts at the cursor and wraps to the next row at the right edge."""
    term = Terminal(6, 3)
    term.feed("\x1b[2;3Habcdef")
    assert term.line(1) == "  abcd"
    assert term.line(2) == "ef    "


def test_erase_and_cursor_moves() -> None:
    """Erase-to-end and erase-to-start clear the cells that they name, and no other cells."""
    term = Terminal(8, 2)
    term.feed("abcdefgh\r\nijklmnop\x1b[1;4H\x1b[K\x1b[2;2H\x1b[1K")
    assert term.text() == "abc     \n  klmnop"


def test_sgr_in_every_colour_depth() -> None:
    """The terminal parses SGR with 16 colours, 256 colours, and truecolor.

    It handles each separator and the flags.
    """
    term = Terminal(8, 1, palette=[(i, i, i) for i in range(16)])
    term.feed("\x1b[31ma\x1b[38;5;196mb\x1b[38;2;1;2;3mc\x1b[38:2::4:5:6md\x1b[1;4;7me\x1b[0mf")
    styles = [style for _, style in term.screen[0][:6]]
    assert styles[0].fg == (1, 1, 1)  # palette slot 1
    assert styles[1].fg == (255, 0, 0)  # the pure red of the 256-colour cube
    assert styles[2].fg == (1, 2, 3) and styles[3].fg == (4, 5, 6)
    assert styles[4].flags == BOLD | UNDERLINE | REVERSE
    assert styles[5].fg is None and styles[5].flags == 0


def test_unknown_sequences_are_skipped_whole() -> None:
    """A sequence that the parser does not model leaves no text on the screen."""
    term = Terminal(10, 1)
    term.feed("\x1b]0;a title\x07\x1b[?2004h\x1b[>4;2m\x1bPq#0;\x1b\\x\x1b(By")
    assert term.line(0) == "xy        "


def test_the_alternate_screen_keeps_the_main_one() -> None:
    """When the terminal leaves the alternate screen, the main screen comes back as it was."""
    term = Terminal(4, 1)
    term.feed("main\x1b[?1049h\x1b[2J\x1b[Halt")
    assert term.line(0) == "alt "
    term.feed("\x1b[?1049l")
    assert term.line(0) == "main"


def test_only_changed_rows_are_dirty() -> None:
    """A change of one cell marks one row to draw again."""
    term = Terminal(4, 3)
    term.take_dirty()
    term.feed("\x1b[3;1Hx")
    assert term.take_dirty() == {2}


def test_prompt_toolkit_draws_into_it() -> None:
    """The output that the host gives to prompt_toolkit puts its text in the grid."""
    term = Terminal(20, 2)
    frames: list[int] = []
    output = panel_output(term, threading.Lock(), lambda: frames.append(1))
    output.cursor_goto(2, 4)  # 1-based, in the same way as a terminal counts
    output.write("hello")
    output.flush()
    assert term.line(1).startswith("   hello") and frames
    assert output.get_size().columns == 20 and output.get_size().rows == 2


# The parts of a stream of bytes for the terminal. They are the things that the fast paths
# of ``Terminal.feed`` read in one piece, and the things that can make those paths wrong.
_NARROW = "abcXYZ 019.,\u2500\u2502\u28ff\u2809\u25cf\u2026\u00e9"
_WIDE = ("\U0001f4e1", "\U0001f512", "\u6f22")
_PARTS = (
    "\u0301",  # a combining accent
    "\u200d",  # a joiner
    "\ufe0f",  # the selector for emoji presentation
    "\u20e3",  # the mark of a keycap
    "\U0001f3fd",  # a skin tone
    "\U0001f1e8",  # half of a flag
    "\U0001f1e6",  # half of a flag
    "\u2600",  # a sun, which is text by default
)
_CONTROLS = (
    "\r", "\n", "\r\n", "\b", "\t", "\x07", "\x18", "\x7f", "\x1b7", "\x1b8", "\x1bM", "\x1bD",
    "\x1b(B", "\x1b]0;a title\x07", "\x1bPq\x1b\\", "\x1b[", "\x1b[1\n", "\x1b[3\x1b[1m",
    "\x1b[1\x182m", "\x1bc",
)  # fmt: skip
_SEQUENCES = (
    "\x1b[{n};{m}H", "\x1b[H", "\x1b[{n}C", "\x1b[{n}D", "\x1b[{n}A", "\x1b[{n}B", "\x1b[{n}G",
    "\x1b[K", "\x1b[1K", "\x1b[2K", "\x1b[J", "\x1b[2J", "\x1b[{n}X", "\x1b[{n}@", "\x1b[{n}P",
    "\x1b[{n}L", "\x1b[{n}M", "\x1b[{n}S", "\x1b[{n}T", "\x1b[{n};{m}r", "\x1b[?7l", "\x1b[?7l",
    "\x1b[?7h", "\x1b[?1049h", "\x1b[?1049l", "\x1b[?25l", "\x1b[6n", "\x1b[s", "\x1b[u",
    "\x1b[>4;2m", "\x1b[ q",
)  # fmt: skip
_COLOURS = (
    "\x1b[0m", "\x1b[m", "\x1b[1m", "\x1b[2m", "\x1b[7m", "\x1b[22;33m", "\x1b[27m", "\x1b[9{m}m",
    "\x1b[4{m}m", "\x1b[39m", "\x1b[0;38;2;{n};9;9m", "\x1b[38;5;{n}m", "\x1b[48;2;1;{n};3m",
    "\x1b[0m\x1b[3{m}m", "\x1b[0m\x1b[38;2;{n};{n};{n}m\x1b[1m", "\x1b[1m\x1b[0;4m",
    "\x1b[38:2::1:2:{n}m", "\x1b[;1m", "\x1b[0 m", "\x1b[38;2;{n}m",
)  # fmt: skip


def _stream(rng: random.Random) -> str:
    """A stream of text and sequences in a random order, for the two paths of the parser."""
    pieces = []
    for _ in range(rng.randrange(10, 90)):
        kind = rng.random()
        if kind < 0.35:
            piece = "".join(rng.choice(_NARROW) for _ in range(rng.randrange(1, 12)))
        elif kind < 0.45:
            piece = rng.choice(_WIDE)
        elif kind < 0.57:
            piece = rng.choice(_PARTS)
        elif kind < 0.67:
            piece = rng.choice(_CONTROLS)
        elif kind < 0.82:
            piece = rng.choice(_SEQUENCES)
        else:
            piece = rng.choice(_COLOURS)
        pieces.append(piece.format(n=rng.randrange(12), m=rng.randrange(8)))
    return "".join(pieces)


def _all_of(term: Terminal) -> tuple:
    """All that the parser changes in a terminal."""
    return (
        term._main, term._alt, term.screen is term._alt, term.x, term.y, term.style,
        term.cursor_visible, term.autowrap, term.application_cursor, term._wrap_pending,
        term._top, term._bottom, term._saved, term._state, term._dirty,
    )  # fmt: skip


def _fed_both_ways(cols: int, rows: int, *chunks: str) -> Terminal:
    """A terminal after ``chunks``, which gave the same result one character at a time.

    One terminal gets each chunk through ``feed``, which reads runs of text and whole
    sequences in one piece. The other terminal gets each character through the state
    machine, which is the definition of the result.
    """
    replies: tuple[list[str], list[str]] = ([], [])
    fast = Terminal(cols, rows, reply=replies[0].append)
    slow = Terminal(cols, rows, reply=replies[1].append)
    for at, chunk in enumerate(chunks):
        fast.feed(chunk)
        for char in chunk:
            slow._step(char)
        assert _all_of(fast) == _all_of(slow), chunks[: at + 1]
        assert replies[0] == replies[1], chunks[: at + 1]
    return fast


@pytest.mark.parametrize("seed", range(6))
def test_the_fast_paths_of_the_parser_give_the_grid_of_the_state_machine(seed: int) -> None:
    """A stream gives the same terminal in whole pieces and one character at a time.

    ``feed`` writes a run of text into its row as one slice, and it reads a group of SGR
    sequences as one match with a cached style. Each of these paths has conditions: a
    wide character at an end of the run, a glyph with a joiner before the run, no
    autowrap on the last cell, a sequence that a chunk cuts. The streams here are random,
    on small grids, so that they meet these conditions often.
    """
    rng = random.Random(seed)
    for _ in range(50):
        data = _stream(rng)
        size = rng.choice((1, 4, 25, 10_000))
        chunks = []
        at = 0
        while at < len(data):
            step = rng.randrange(1, size + 1)
            chunks.append(data[at : at + step])
            at += step
        _fed_both_ways(rng.choice((1, 2, 3, 5, 8, 13)), rng.choice((1, 2, 4)), *chunks)


def test_a_run_of_text_splits_a_wide_character_at_each_of_its_ends() -> None:
    """Text over half of a wide character blanks the other half, at the two ends of the run."""
    term = _fed_both_ways(8, 1, "\u6f22\u6f22\u6f22\u6f22", "\x1b[1;2Habcd")
    assert [char for char, _ in term.screen[0]] == [" ", "a", "b", "c", "d", " ", "\u6f22", ""]


def test_with_no_autowrap_a_glyph_with_a_joiner_takes_the_text_on_the_last_cell() -> None:
    """With no autowrap, the glyph before the last cell is the glyph before each character.

    The cursor stays on the last cell, so the second character of a run there has the same
    glyph before it as the first one. A run that only looked before its first character
    wrote the braille cell after the joiner as a cell of its own.
    """
    term = _fed_both_ways(4, 1, "\x1b[?7labc\u200d", "d\u28ff")
    assert term.screen[0][2][0] == "c\u200d\u28ff"


def test_a_wrap_that_waits_ends_when_autowrap_goes_off() -> None:
    """Text after a full row stays on that row, if autowrap went off before the text came.

    A delete of lines moves the cursor to the first cell and keeps the wrap that waits.
    The text that comes then ends the wrap on that first cell.
    """
    term = _fed_both_ways(4, 2, "abcd", "\x1b[?7l", "e")
    assert term.text() == "abce\n    "
    term = _fed_both_ways(4, 2, "abcd", "\x1b[M\x1b[?7l", "e", "f")
    assert term.text() == "ef  \n    " and not term._wrap_pending


def test_after_a_delete_moved_half_of_a_wide_character_each_character_is_printed_alone() -> None:
    """A delete of characters can leave two right halves in sequence, and a run must see them.

    A run writes its row as one slice, because a right half is always directly after its
    left half, so only the two ends of the run can split a wide character. A delete of
    one character between two wide characters breaks that rule. The state machine then
    blanks a cell that it wrote one character before, and the run must give the same row.
    """
    term = _fed_both_ways(8, 1, "\u6f22\u6f22", "\x1b[1;3H\x1b[P", "\x1b[1;2Hab")
    assert term._ragged
    assert [char for char, _ in term.screen[0][:4]] == [" ", " ", "b", " "]


def test_a_run_inside_its_row_gives_its_first_character_to_a_glyph_with_a_joiner() -> None:
    """A run that ends before the last cell is one slice, but not after a joiner.

    ``feed`` writes such a run without the questions that a run at the end of a row
    needs. One question stays: the glyph before the run can end on a joiner, and then
    the first character of the run is a part of that glyph and takes no cell.
    """
    term = _fed_both_ways(8, 1, "ab\u200d", "\u28ffcd", "\x1b[1;7Hx")
    assert [char for char, _ in term.screen[0]] == [
        "a", "b\u200d\u28ff", "c", "d", " ", " ", "x", " ",
    ]  # fmt: skip
    assert term.x == 7 and not term._wrap_pending


def test_an_erase_gives_each_paper_one_style() -> None:
    """Two erases on the same paper give their cells the same style, not two equal ones.

    The painter finds what it packed for a style by the identity of that style. A new
    style for each erase made the painter work out its colours again for each erased row.
    """
    term = Terminal(4, 2)
    term.feed("\x1b[0;44m\x1b[K\r\n\x1b[0;1;44m\x1b[K\x1b[0;41m\x1b[2K")
    first, second = term.screen[0][0][1], term.screen[1][0][1]
    assert first == Style(bg=term.palette[4]) and second == Style(bg=term.palette[1])
    term.feed("\x1b[H\x1b[0;7;44m\x1b[K")
    assert term.screen[0][3][1] is first


def test_an_sgr_sequence_from_the_cache_keeps_the_style_before_it() -> None:
    """A sequence that only adds a flag gives a different style after each colour.

    The parser caches the style that a group of SGR sequences gives. A group with no reset
    changes the style before it, so the same group must not give the first answer again.
    """
    palette = [(n, n, n) for n in range(16)]
    term = Terminal(8, 1, palette=palette)
    for _ in range(2):  # the second pass has each style from the cache
        term.feed("\x1b[H\x1b[0;31mx\x1b[1ma\x1b[0;32my\x1b[1mb\x1b[0m\x1b[34m\x1b[7mc")
        styles = {char: style for char, style in term.screen[0][:5]}
        assert (styles["a"].fg, styles["a"].flags) == ((1, 1, 1), BOLD)
        assert (styles["b"].fg, styles["b"].flags) == ((2, 2, 2), BOLD)
        assert (styles["c"].fg, styles["c"].flags) == ((4, 4, 4), REVERSE)
        assert styles["x"].flags == styles["y"].flags == 0


def test_a_sequence_that_two_chunks_share_is_parsed_as_one() -> None:
    """A chunk can end in the middle of a sequence. The next chunk finishes it."""
    term = _fed_both_ways(8, 1, "ab\x1b[3", "1mc\x1b", "[1;1", "Hd\x1b[0m\x1b[3", "2me")
    assert term.line(0) == "dec     "
    assert term.screen[0][2][1].fg == term.palette[1]
    assert term.screen[0][1][1].fg == term.palette[2]


# --- keys -----------------------------------------------------------------------------


def test_the_lane_keys_reach_prompt_toolkit_as_the_deck_expects() -> None:
    """Fn+4..8 parse as F4-F8, and Shift with them parses as F16-F20.

    These are the banks of the Cardputer deck.
    """
    plain = [_parsed(encode(Key(name=f"f{n}")))[0] for n in range(4, 9)]
    shifted = [_parsed(encode(Key(name=f"f{n}", shift=True)))[0] for n in range(4, 9)]
    assert [k.value for k in plain] == [f"f{n}" for n in CARDPUTER_ZERO_DECK.keys]
    assert [k.value for k in shifted] == [f"f{n}" for n in CARDPUTER_ZERO_DECK.shift_keys]


def test_modified_navigation_and_control_letters() -> None:
    """The encoder handles Ctrl+PgUp (the section jump), the arrows, and Shift+Tab.

    It also handles the C0 control letters.
    """
    assert _parsed(encode(Key(name="pageup", ctrl=True))) == [Keys.ControlPageUp]
    assert _parsed(encode(Key(name="up"))) == [Keys.Up]
    assert _parsed(encode(Key(name="tab", shift=True))) == [Keys.BackTab]
    assert encode(Key(text="q", ctrl=True)) == "\x11"
    assert encode(Key(text="w", ctrl=True)) == "\x17"
    assert encode(Key(name="escape")) == "\x1b"
    assert encode(Key(name="backspace")) == "\x7f"


def test_tk_events_become_keys() -> None:
    """The window gets Shift, Ctrl, and text from the events of Tk."""
    assert key_from_tk("F4", "", 0x0001) == Key(name="f4", shift=True)
    assert key_from_tk("q", "\x11", 0x0004) == Key(text="q", ctrl=True)
    assert key_from_tk("a", "a", 0) == Key(text="a")
    assert key_from_tk("Shift_L", "", 0) is None


def test_the_device_keyboard_types_what_its_keycaps_say() -> None:
    """The keyboard of the device types the letters and digits that are printed on its keys.

    The placeholder codes of Sym have the names that the keymap of M5 gives.
    """
    keys = KeyState()
    assert keys.event(30, 1) == Key(text="a")  # KEY_A
    keys.event(42, 1)  # Shift down. The driver also holds it for a sticky Shift
    assert keys.event(30, 1) == Key(text="A")
    assert keys.event(62, 1) == Key(name="f4", shift=True)  # Shift+Fn+4
    keys.event(42, 0)
    assert keys.event(26, 1) == Key(text="!")  # Sym+1 arrives as KEY_LEFTBRACE
    assert keys.event(93, 1) == Key(text="?")  # Sym+M
    assert keys.event(389, 1) is None  # the Fn key (KEY_DVD) types nothing
    assert keys.event(30, 0) is None  # a release types nothing


def test_the_device_keyboard_reports_the_fn_key_that_it_types_nothing_from() -> None:
    """The Fn key is held state and nothing else. The indicator of the title bar reads it.

    The driver makes the Fn layer itself, so a held Fn arrives as a real arrow or a real
    F-key. The key of the layer switch also arrives, as the placeholder code that the
    keymap of M5 puts at its position, and the front end turns that into the one answer
    that MeshTerm needs: whether it is down now (refer to
    :func:`meshterm.services.modifier_watch.report_fn`).
    """
    keys = KeyState()
    assert not keys.fn
    assert keys.event(389, 1) is None and keys.fn
    assert keys.event(389, 2) is None and keys.fn  # a repeat is still one hold
    assert keys.event(30, 1) == Key(text="a")  # the layer is the driver's work, not ours
    assert keys.event(389, 0) is None and not keys.fn


def test_the_picocalc_keyboard_types_the_us_layout() -> None:
    """The keyboard of the PicoCalc types what the console of the handheld types from it.

    The console keymap of the handheld is the US table (read from it with ``KDGKBENT``,
    2026-12-28). On the Cardputer Zero, the same key codes are the placeholders of the
    Sym layer: ``KEY_LEFTBRACE`` is ``!`` there, and it is ``[`` here.
    """
    keys = KeyState(PICOCALC_LAYOUT)
    assert keys.event(30, 1) == Key(text="a")
    assert keys.event(26, 1) == Key(text="[")  # KEY_LEFTBRACE is itself
    assert keys.event(2, 1) == Key(text="1")
    assert keys.event(43, 1) == Key(text="\\")
    keys.event(42, 1)  # Shift stays down for a capital letter and for a symbol
    assert keys.event(30, 1) == Key(text="A")
    assert keys.event(26, 1) == Key(text="{")
    assert keys.event(2, 1) == Key(text="!")
    assert keys.event(3, 1) == Key(text="@")
    assert keys.event(40, 1) == Key(text='"')
    assert keys.event(53, 1) == Key(text="?")
    assert keys.event(57, 1) == Key(text=" ")  # Shift changes no space
    keys.event(42, 0)
    assert keys.event(53, 1) == Key(text="/")
    assert keys.event(30, 2) == Key(text="a")  # a held key types again
    keys.event(29, 1)  # Ctrl
    assert keys.event(25, 1) == Key(text="p", ctrl=True)
    keys.event(29, 0)
    assert keys.event(119, 1) is None  # Pause, which Shift+Esc sends, types nothing


def test_the_picocalc_keyboard_sends_its_shift_bank_with_no_shift() -> None:
    """Shift with F1 to F5 arrives as F6 to F10, after the release of Shift.

    The microcontroller of the keyboard makes the chord. It sends the release of Shift,
    then the changed key, and no Shift event after that while the user holds Shift.
    These are the events of one such chord, and of Shift with ↑, as the handheld sent
    them on 2026-12-28. The key arrives with no Shift, which is what the F-key lane of
    the PicoCalc expects: F7 is the name of the chord.
    """
    keys = KeyState(PICOCALC_LAYOUT)
    assert keys.event(42, 1) is None and keys.shift
    assert keys.event(42, 0) is None and not keys.shift
    assert keys.event(65, 1) == Key(name="f7")
    assert keys.event(65, 0) is None
    keys.event(42, 1)
    keys.event(42, 0)
    assert keys.event(104, 1) == Key(name="pageup")
    assert encode(Key(name="f7")) == "\x1b[18~"


def test_caps_lock_turns_shift_over_for_a_letter_and_for_nothing_else() -> None:
    """MeshTerm keeps the state of Caps Lock, because no console keeps it for these keys.

    Caps Lock is a plain key event on the PicoCalc. A press turns it over, and a held
    key does not turn it again. With Caps Lock on, a letter is a capital and Shift
    makes it small again, as on a console. A digit and a symbol do not change.
    """
    keys = KeyState(PICOCALC_LAYOUT)
    assert keys.event(58, 1) is None
    assert keys.event(58, 2) is None  # the repeat of the held key
    assert keys.event(58, 0) is None
    assert keys.event(30, 1) == Key(text="A")
    assert keys.event(2, 1) == Key(text="1")
    keys.event(42, 1)
    assert keys.event(30, 1) == Key(text="a")
    assert keys.event(2, 1) == Key(text="!")
    keys.event(42, 0)
    keys.event(58, 1)
    assert keys.event(30, 1) == Key(text="a")
    # The Cardputer Zero has no Caps Lock, and the same code types nothing there.
    cardputer = KeyState()
    assert cardputer.event(58, 1) is None
    assert cardputer.event(30, 1) == Key(text="a")


# --- the font and the pixels ------------------------------------------------------------


def test_a_bdf_glyph_lands_in_the_cell(tmp_path) -> None:
    """The loader puts a BDF glyph in the 6x12 cell where its bounding box says."""
    path = tmp_path / "t.bdf"
    path.write_text(_BDF)
    glyph = load_bdf(path)[65]
    assert len(glyph) == CELL_H
    assert glyph[2] == 0x70 and glyph[6] == 0xF8


def test_meshterm_marks_draw_over_the_base_and_gaps_show() -> None:
    """The marks of MeshTerm have priority over the base font.

    A missing glyph draws as a box.
    """
    font = build_font({0x2605: bytes(12)})
    assert font.glyph("★") == MARKS[0x2605]  # the mark has priority over the glyph of the base
    assert font.glyph("⋯") == MARKS[0x2026]  # an alias, as on the PicoCalc
    assert font.glyph("一") == MISSING


def test_braille_draws_as_solid_tiles_with_no_gap() -> None:
    """Braille is pixels here, as on the PicoCalc.

    Each dot is a 3x3 tile, and the tiles fill the cell. The tiles have priority over the
    dotted braille of the base. They also have priority over the bold smear, which would only
    close the seam between the two columns of a cell.
    """
    dotted = bytes([0x6C, 0x6C, 0, 0x6C, 0x6C, 0, 0x6C, 0x6C, 0, 0x6C, 0x6C, 0])
    font = build_font({0x28FF: dotted})
    assert font.glyph("⣿") == bytes([0xFC] * 12)  # each dot: the cell is solid
    assert font.glyph("⣿", bold=True) == bytes([0xFC] * 12)
    assert font.glyph("⡇") == bytes([0xE0] * 12)  # the left column: three pixels wide
    assert font.glyph("⠉") == bytes([0xFC] * 3 + [0] * 9)  # the top row: three pixels tall
    assert font.glyph("⢀", bold=True) == bytes([0] * 9 + [0x1C] * 3)  # dot 8, with no smear


def test_the_raster_draws_a_cell_in_its_colours() -> None:
    """The ink and the paper of a cell go to the correct pixels.

    Only the dirty rows are drawn again.
    """
    term = Terminal(53, 14)
    font = build_font({0x41: bytes([0, 0, 0x70, 0x88, 0x88, 0x88, 0xF8, 0x88, 0x88, 0x88, 0, 0])})
    raster = Raster(term, font, pack=rgb565, default_bg=(0, 0, 0))
    term.feed("\x1b[38;2;255;255;255m\x1b[48;2;0;0;255mA")
    bands = raster.update()
    assert bands == [(raster.top, raster.top + 12 * 14)]  # the first paint has each row
    assert len(raster.pixels) == PANEL_W * PANEL_H * 2

    def pixel(x: int, y: int) -> bytes:
        at = (raster.top + y) * raster.stride + (raster.left + x) * 2
        return bytes(raster.pixels[at : at + 2])

    assert pixel(1, 2) == rgb565((255, 255, 255))  # ink: the top bar of the A
    assert pixel(0, 2) == rgb565((0, 0, 255))  # paper beside it
    term.feed("\x1b[14;1Hz")
    assert raster.update() == [(raster.top + 13 * 12, raster.top + 14 * 12)]


_A = bytes([0, 0, 0x70, 0x88, 0x88, 0x88, 0xF8, 0x88, 0x88, 0x88, 0, 0])
_BOLD_A = bytes([0, 0, 0xF8] * 4)


def _painted_by_pixel(raster: Raster, *, console: bool) -> bytes:
    """The display of ``raster``, painted one pixel at a time from the rules of a cell.

    This is the slow painter that the tests compare the real one with. It knows the rules
    (bold, reverse, dim, underline, strike, hidden) and nothing of blocks or joins.
    """
    term, font, pack = raster.terminal, raster.font, raster.pack
    palette = term.palette
    bright = {palette[n]: palette[n + 8] for n in range(8)} if console else {}
    image = bytearray(pack(raster.default_bg) * (raster.width * raster.height))
    for row, cells in enumerate(term.screen):
        for col, (char, style) in enumerate(cells):
            fg, bg = style.fg or raster.default_fg, style.bg or raster.default_bg
            bold = bool(style.flags & BOLD)
            if bold and console:
                fg, bold = bright.get(fg, fg), False
            if style.flags & REVERSE:
                fg, bg = bg, fg
            if style.flags & DIM:
                fg = ((fg[0] + bg[0]) // 2, (fg[1] + bg[1]) // 2, (fg[2] + bg[2]) // 2)
            hidden = bool(style.flags & HIDDEN) or char == ""
            glyph = bytes(CELL_H) if hidden else font.glyph(char, bold=bold)
            for y in range(CELL_H):
                bits = glyph[y]
                if style.flags & UNDERLINE and y == CELL_H - 2:
                    bits = 0xFC
                if style.flags & STRIKE and y == 6:
                    bits = 0xFC
                for x in range(CELL_W):
                    pixel = (raster.top + row * CELL_H + y) * raster.width
                    at = (pixel + raster.left + col * CELL_W + x) * raster.bpp
                    image[at : at + raster.bpp] = pack(fg if bits & (0x80 >> x) else bg)
    return bytes(image)


@pytest.mark.parametrize("console", [False, True], ids=["panel", "console"])
@pytest.mark.parametrize("pack", [rgb565, rgb888], ids=["rgb565", "rgb888"])
def test_the_raster_paints_the_same_pixels_as_a_painter_of_single_pixels(pack, console) -> None:
    """Each style of a cell gives the pixels that the rules of a cell give.

    The raster keeps the pixel rows of a cell as a block, and joins the blocks of a text
    row. A slow painter with no blocks must give the same display: on the centred grid of
    the Cardputer and on the grid of a console, in both pixel formats, after the first
    paint and after a change to one cell.
    """
    from meshterm.emulator.run import _palette

    term = Terminal(12, 3, palette=_palette())
    term.feed(
        "A\x1b[1mA\x1b[0;7mA\x1b[0;2mA\x1b[0;4mA\x1b[0;9mA\x1b[0;8mA"  # each flag alone
        "\x1b[0;38;2;10;200;30;48;2;40;0;90mA"  # ink and paper by value
        "\x1b[0;1;31mA"  # bold on a dim slot: bright on a console
        "\x1b[0;1;2;4;7;9;34;43mA"  # each flag together
        "\r\n\x1b[0mA A"
    )
    raster = Raster(
        term,
        build_font({0x41: _A}, {0x41: _BOLD_A}),
        pack=pack,
        default_fg=(204, 204, 204),
        default_bg=(0, 0, 0),
        width=80,
        height=40,
        top_left=console,
        bold_is_bright=console,
    )
    raster.update()
    assert bytes(raster.pixels) == _painted_by_pixel(raster, console=console)
    term.feed("\x1b[2;2H\x1b[0;7;32mA")  # one cell of the second row changes
    assert raster.update() == [(raster.top + CELL_H, raster.top + 2 * CELL_H)]
    assert bytes(raster.pixels) == _painted_by_pixel(raster, console=console)


def test_the_raster_keeps_a_limited_number_of_blocks(monkeypatch) -> None:
    """The kept blocks of the raster stay under their limit, and the display stays correct.

    A map gives each cell its own pair of colours, so the blocks could grow without an end.
    At the limit the raster starts again. A row that is drawn at that moment keeps the
    blocks that it collected, so its pixels are complete.
    """
    monkeypatch.setattr(raster_module, "_BLOCK_LIMIT", 8)
    term = Terminal(40, 1)
    term.feed("".join(f"\x1b[38;2;{6 * n};0;{255 - 6 * n}mA" for n in range(40)))
    raster = Raster(term, build_font({0x41: _A}), pack=rgb565, width=240, height=12)
    raster.update()
    assert 0 < raster.kept_blocks <= 8
    assert sum(len(blocks) for blocks in raster._blocks.values()) <= 8
    assert bytes(raster.pixels) == _painted_by_pixel(raster, console=False)


def test_two_styles_that_draw_the_same_thing_share_what_the_raster_packed() -> None:
    """A default colour and the same colour by value are two styles and one set of blocks.

    The raster keeps its blocks for the ink, the paper, the shape, and the face that a
    style gives, and it finds them by the identity of the style. Thus a second style
    that draws the same thing packs nothing.
    """
    term = Terminal(4, 1)
    term.feed("A\x1b[38;2;204;204;204mA\x1b[0;7;30;48;2;204;204;204mA")
    raster = Raster(
        term, build_font({0x41: _A}), pack=rgb565, default_fg=(204, 204, 204), width=24, height=12
    )
    raster.update()
    assert len(raster._looks) == 3  # the three styles of the row
    assert raster.kept_blocks == 2  # the letter and the blank cell, one time each
    assert bytes(raster.pixels) == _painted_by_pixel(raster, console=False)


def test_a_second_paint_of_the_same_frame_packs_nothing() -> None:
    """The same frame again finds each look and each block that the first paint kept.

    A frame of the TUI names the same styles again and again, and it erases the end of
    each row. The terminal gives the same style for the same sequences and for the same
    erase, so the second paint is only lookups. If it did not, each frame cost as much
    as the first one.
    """
    term = Terminal(12, 2)
    frame = (
        "\x1b[H\x1b[0;38;2;10;200;30;48;2;40;0;90mAA\x1b[0;1mA\x1b[0;48;2;40;0;90m\x1b[K\r\n"
        "\x1b[0;2;4mA\x1b[0;44m \x1b[K"
    )
    raster = Raster(term, build_font({0x41: _A}, {0x41: _BOLD_A}), pack=rgb565, width=80, height=40)
    term.feed(frame)
    raster.update()
    kept = (len(raster._looks), raster.kept_blocks, raster.kept_spans)
    first = bytes(raster.pixels)
    term.feed(frame)
    assert raster.update() == [(raster.top, raster.top + 2 * CELL_H)]
    assert (len(raster._looks), raster.kept_blocks, raster.kept_spans) == kept
    assert bytes(raster.pixels) == first == _painted_by_pixel(raster, console=False)


@pytest.mark.skipif(not hasattr(mmap, "MAP_SHARED"), reason="the panel is Linux's")
def test_the_panel_is_written_through_its_mapping(tmp_path, monkeypatch) -> None:
    """The rows go to their stride through the map.

    The panel draws again only what the map makes dirty. A ``pwrite`` to the ``/dev/fb0`` of
    the Cardputer reaches the buffer, but it never reaches the glass. Thus MeshTerm ran
    behind the loading screen of the launcher. A plain file is a stand-in for the device.
    The test makes sure that the bytes go through the mapping, to the correct place.

    The test removes the sysfs read. A Linux CI runner has a real
    ``/sys/class/graphics/fb0``, and its stride is not the stride of this small file. With
    that stride, the map was longer than the file, and ``mmap`` refused it.
    """
    monkeypatch.setattr(Framebuffer, "_sysfs", lambda self, name: None)
    path = tmp_path / "fb0"
    path.write_bytes(bytes(8 * 4))
    fb = Framebuffer(str(path), width=4, height=4)  # no sysfs: the stride is width * 2
    write = os.pwrite
    try:
        os.pwrite = lambda *a: pytest.fail("the panel must not be written with pwrite")  # type: ignore[assignment]
        image = bytes(range(32))
        fb.write(image, 8, 1, 3)
    finally:
        os.pwrite = write  # type: ignore[assignment]
        fb.close()
    assert path.read_bytes() == bytes(8) + image[8:24] + bytes(8)


def test_the_picocalc_panel_is_written_and_never_mapped(tmp_path, monkeypatch) -> None:
    """The rows go to their stride with a write, because that is what this display draws at once.

    The PicoCalc is the opposite of the Cardputer Zero. Its display draws a band when a
    write to ``/dev/fb0`` ends, and it draws a change of a memory mapping 50 ms later.
    A plain file is a stand-in for the device. One band of an image that is as wide as
    the framebuffer goes out in one write.
    """
    monkeypatch.setattr(mmap, "mmap", lambda *a, **k: pytest.fail("this panel is not mapped"))
    path = tmp_path / "fb0"
    path.write_bytes(bytes(8 * 4))
    fb = WrittenFramebuffer(str(path), width=4, height=4)  # no sysfs: the stride is width * 2
    writes: list[int] = []
    put = fb._put
    monkeypatch.setattr(fb, "_put", lambda offset, data: (writes.append(offset), put(offset, data)))
    image = bytes(range(32))
    fb.write(image, 8, 1, 3)
    fb.write(image, 8, 3, 9)  # a band that runs off the display stops at its last row
    fb.write(image, 8, 4, 9)  # and a band that starts off the display writes nothing
    fb.close()
    assert writes == [8, 24]
    assert path.read_bytes() == bytes(8) + image[8:32]


def test_a_written_panel_puts_each_row_at_a_stride_that_is_wider_than_the_image(tmp_path) -> None:
    """A framebuffer whose rows are longer than the rows of the image gets each row alone."""
    path = tmp_path / "fb0"
    path.write_bytes(bytes(12 * 3))
    fb = WrittenFramebuffer(str(path), width=4, height=3)
    fb.stride = 12  # what sysfs says on a display that pads its rows
    image = bytes(range(1, 25))
    fb.write(image, 8, 0, 3)
    fb.close()
    pad = bytes(4)
    assert path.read_bytes() == image[0:8] + pad + image[8:16] + pad + image[16:24] + pad


def test_a_written_panel_refuses_a_depth_that_meshterm_does_not_draw(tmp_path, monkeypatch) -> None:
    """A framebuffer that is not 16 bits a pixel stops the start, with the reason in words."""
    from meshterm.emulator import framebuffer

    monkeypatch.setattr(
        framebuffer, "_sysfs", lambda path, name: {"bits_per_pixel": "32"}.get(name)
    )
    path = tmp_path / "fb0"
    path.write_bytes(bytes(16))
    with pytest.raises(RuntimeError, match="32 bits a pixel"):
        WrittenFramebuffer(str(path), width=2, height=2)


def test_each_handheld_opens_its_display_in_its_own_way(tmp_path, monkeypatch) -> None:
    """The PicoCalc writes, the Cardputer Zero maps, and each has the size of its display."""
    from meshterm.emulator import framebuffer

    opened: list[tuple[str, int, int]] = []

    def opener(kind: str):
        return lambda path, *, width, height: opened.append((kind, width, height))

    monkeypatch.setattr(framebuffer, "Framebuffer", opener("mapped"))
    monkeypatch.setattr(framebuffer, "WrittenFramebuffer", opener("written"))
    CARDPUTER.open("fb")
    PICOCALC.open("fb")
    assert opened == [("mapped", 320, 170), ("written", 320, 320)]


class _Recorded:
    """A display that keeps the bands that it was given."""

    def __init__(self) -> None:
        self.bands: list[tuple[int, int]] = []
        self.images: list[object] = []
        #: The bands and the changes of power, in the order in which they came.
        self.log: list[object] = []
        self.closed = False

    def write(self, pixels, row_bytes: int, first: int, last: int) -> None:
        self.bands.append((first, last))
        self.images.append(pixels)
        self.log.append((first, last))

    def power(self, on: bool) -> bool:
        self.log.append("on" if on else "off")
        return True

    def close(self) -> None:
        self.closed = True


def test_the_first_frame_goes_out_whole_and_the_next_ones_in_bands() -> None:
    """The first frame clears the margin around the grid, which no row of the grid draws.

    The grid of the PicoCalc is 318 by 312 pixels at the centre of a display of 320 by
    320. The rows above and below the grid kept a line of the console that was there
    before, because a band is only ever the rows of a text row. Thus the first frame is
    all the rows of the display, and each later frame is only the rows that changed.

    Each band goes out from the pixels of the painter itself. A copy of the full frame
    for each paint is slow on a handheld, and nothing needs one: only the thread that
    paints draws into those pixels.
    """
    term = Terminal(53, 26)
    device = object.__new__(Device)
    device._lock = threading.Lock()
    device._raster = Raster(term, build_font({0x41: _A}), pack=rgb565, width=320, height=320)
    device._fb = shown = _Recorded()
    device._whole = True
    term.feed("A")
    device._paint()
    assert shown.bands == [(0, 320)]
    assert device._raster.top == 4 and device._raster.left == 1  # the margin that it clears
    term.feed("\x1b[3;1HA")
    device._paint()
    assert shown.bands == [(0, 320), (4 + 2 * CELL_H, 4 + 3 * CELL_H)]
    assert all(image is device._raster.pixels for image in shown.images)


def _sleepy(monkeypatch, *, idle: float) -> tuple[Device, _Recorded, Terminal, list[float]]:
    """A PicoCalc that goes dark after 300 s, with ``idle`` seconds since its last key press."""
    from meshterm.emulator import framebuffer

    now = [1000.0]
    monkeypatch.setattr(framebuffer.time, "monotonic", lambda: now[0])
    term = Terminal(53, 26)
    device = object.__new__(Device)
    device._lock = threading.Lock()
    device._raster = Raster(term, build_font({0x41: _A}), pack=rgb565, width=320, height=320)
    device._fb = shown = _Recorded()
    device._whole = False
    device._blank_after = 300.0
    device._last_key = now[0] - idle
    device._dark = False
    device._ready = threading.Event()
    return device, shown, term, now


def test_the_display_goes_dark_after_the_time_of_the_console_and_a_key_wakes_it(
    monkeypatch,
) -> None:
    """With no key press for the time of the console, the display goes dark.

    The black frame goes out before the request to sleep. On the PicoCalc, that request
    sends nothing to the display, so without the black frame the display kept its last
    picture. While the display is dark, no frame goes out. The first frame after a key
    press is the whole display, because the black frame is on it.
    """
    device, shown, term, now = _sleepy(monkeypatch, idle=299.0)
    term.feed("A")
    device._turn()
    assert not device._dark and "off" not in shown.log  # one second too early
    del shown.log[:], shown.images[:]

    now[0] += 1.0
    device._turn()
    assert device._dark
    assert shown.log == [(0, 320), "off"]
    assert not any(shown.images[0]) and len(shown.images[0]) == len(device._raster.pixels)

    term.feed("\x1b[3;1HA")  # a frame of the idle tick, while the display is dark
    device._turn()
    assert shown.log == [(0, 320), "off"]

    device._last_key = now[0]  # a key press
    device._turn()
    assert not device._dark
    assert shown.log == [(0, 320), "off", "on", (0, 320)]
    assert shown.images[-1] is device._raster.pixels


def test_the_wait_for_a_frame_ends_when_the_display_must_go_dark(monkeypatch) -> None:
    """The thread that draws waits for a frame, but not past the moment of the dark display."""
    device, _, _, now = _sleepy(monkeypatch, idle=120.0)
    assert device._until_dark() == 180.0
    now[0] += 500.0
    assert device._until_dark() == 0.0
    device._dark = True
    assert device._until_dark() is None  # dark already: only a key press is news
    device._dark, device._blank_after = False, None
    assert device._until_dark() is None  # the Cardputer Zero: its launcher has the display


def test_a_key_press_wakes_a_dark_display_and_is_typed(monkeypatch, tmp_path) -> None:
    """The key press that wakes the display also goes to the TUI, as on the console."""
    import struct

    device, _, _, now = _sleepy(monkeypatch, idle=900.0)
    device._dark = True
    record = struct.Struct("llHHi")
    keyboard = tmp_path / "event0"
    keyboard.write_bytes(record.pack(0, 0, 1, 30, 1) + record.pack(0, 0, 1, 30, 0))
    typed: list[str] = []
    device._closing = False
    device._handheld = PICOCALC
    device._keyboard = str(keyboard)
    device._type = typed.append
    device._read_keys()
    assert typed == ["a"]
    assert device._ready.is_set() and device._last_key == now[0]


def test_a_dark_display_is_woken_before_the_device_lets_it_go(monkeypatch) -> None:
    """The console gets a display that is on, also when MeshTerm ends while it is dark."""
    device, shown, _, _ = _sleepy(monkeypatch, idle=900.0)
    device._dark = True
    device._closing = True
    device._draw()
    assert shown.log == ["on"] and shown.closed


def test_the_request_to_sleep_is_the_one_that_a_console_makes(monkeypatch, tmp_path) -> None:
    """``FBIOBLANK`` with power down, and with unblank to wake. A refusal is an answer."""
    import types

    from meshterm.emulator import framebuffer

    asked: list[tuple[int, int]] = []

    def ioctl(fd: int, request: int, arg: int) -> int:
        asked.append((request, arg))
        if len(asked) == 3:
            raise OSError(22, "Invalid argument")
        return 0

    monkeypatch.setattr(framebuffer, "fcntl", types.SimpleNamespace(ioctl=ioctl))
    path = tmp_path / "fb0"
    path.write_bytes(bytes(32))
    fb = WrittenFramebuffer(str(path), width=4, height=4)
    try:
        assert fb.power(False) and fb.power(True)
        assert asked == [(0x4611, 4), (0x4611, 0)]
        assert fb.power(False) is False  # a driver that cannot
        monkeypatch.setattr(framebuffer, "fcntl", None)
        assert fb.power(False) is False  # a machine that is not Linux
    finally:
        fb.close()


# --- the keyboard reader --------------------------------------------------------------


def test_the_reader_says_so_when_the_keyboard_ends(tmp_path, caplog):
    """A keyboard device file that ends stops the reader, which must leave a record.

    On the handheld, the keypad shares a noisy I2C bus with the fuel gauge and the clock.
    When the driver lets the device go, the read ends and no key can arrive. The app keeps
    running, and the screen looks exactly as it does in a freeze. Thus the warning is the
    only sign that the keyboard went away (2026-11-21).
    """
    keyboard = tmp_path / "event"
    keyboard.write_bytes(b"")  # an empty device file: the first read ends at once
    device = object.__new__(Device)  # only the four fields that the reader touches
    device._closing = False
    device._handheld = CARDPUTER
    device._keyboard = str(keyboard)
    device._type = lambda text: None
    with caplog.at_level(logging.WARNING, logger="meshterm.emulator.framebuffer"):
        device._read_keys()
    assert "cardputer keyboard" in caplog.text
    assert "no key can arrive now" in caplog.text


# --- a whole run ----------------------------------------------------------------------


def test_meshterm_runs_inside_the_host(monkeypatch) -> None:
    """The normal CLI runs in the host. ^Q^Q leaves.

    The menu draws at 53x14 with the lane of the Cardputer. There is no header row. The title
    bar is the top row, and the title of the menu is the wordmark.
    """
    from meshterm import __version__
    from meshterm.ui import menu

    # When the user quits, the app arms a watchdog. It ends the process at once if the
    # teardown does not finish. This is correct for the host, which ends with the TUI. But
    # it would stop the test run that hosts it here.
    monkeypatch.setattr(menu, "_arm_exit_watchdog", lambda *args, **kwargs: None)
    seen: dict[str, str] = {}
    wordmark = f"MeshTerm v{__version__}"

    class Headless:
        def __init__(self, terminal, lock, type_text):
            self._terminal, self._lock = terminal, lock

            def drive():
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    with self._lock:
                        text = terminal.text()
                    if text.startswith("↑↓") and wordmark in text.splitlines()[0]:
                        seen["menu"] = text
                        break
                    time.sleep(0.1)
                type_text("\x11")
                time.sleep(0.3)
                type_text("\x11")

            threading.Thread(target=drive, daemon=True).start()

        def frame_ready(self):
            pass

        def close(self):
            pass

    assert run(["--mock"], Headless) == 0
    menu = seen["menu"].splitlines()
    assert len(menu) == 14 and all(len(line) == 53 for line in menu)
    assert "Quit?" in menu[-1]  # the lane of the main menu, drawn by the Cardputer deck


def test_the_cardputer_inventory_is_what_the_host_draws() -> None:
    """``fontset.CARDPUTER_ZERO_CODEPOINTS`` has each mark, and it is exactly the installed font."""
    from meshterm.emulator.font import ALIASES, BRAILLE, font_dir, load_bdf
    from meshterm.ui.fontset import CARDPUTER_ZERO_CODEPOINTS

    ours = set(MARKS) | set(ALIASES) | set(BRAILLE)
    assert ours <= CARDPUTER_ZERO_CODEPOINTS
    installed = font_dir() / "ter-u12n.bdf"
    if not installed.is_file():
        return  # no Terminus on this machine (CI): the marks are the part that we own
    drawn = {cp for cp in load_bdf(installed) if cp >= 0x20} | ours
    assert drawn == CARDPUTER_ZERO_CODEPOINTS


# --- the devices that the emulator stands in for -------------------------------------------


def test_every_device_is_named_for_its_platform() -> None:
    """``meshterm emulate picocalc-lyra`` and ``--platform picocalc-lyra`` name one device."""
    import pytest

    from meshterm.emulator.devices import CONSOLES, DEVICES, device
    from meshterm.platforms import CARDPUTER_ZERO, PICOCALC_LYRA, in_full_colour

    assert DEVICES["cardputer-zero"].platform is CARDPUTER_ZERO
    # The PicoCalc as MeshTerm draws it, and the same handheld as its console does.
    assert DEVICES["picocalc-lyra"].platform == in_full_colour(PICOCALC_LYRA)
    assert CONSOLES["picocalc-lyra"].platform is PICOCALC_LYRA
    assert device(" PicoCalc-Lyra ").id == "picocalc-lyra"
    with pytest.raises(ValueError, match="cardputer-zero, picocalc-lyra"):
        device("picocalc")


def test_the_picocalc_s_shift_bank_arrives_as_f6_to_f10() -> None:
    """The keyboard of the PicoCalc sends F6–F10 for Shift+F1–F5.

    The keyboard of the Cardputer sends a shifted F4–F8.
    """
    from meshterm.emulator.devices import (
        CARDPUTER_ZERO_DEVICE,
        PICOCALC_LYRA_CONSOLE,
        PICOCALC_LYRA_DEVICE,
    )

    # The keyboard is the same, whoever draws the display.
    for picocalc in (PICOCALC_LYRA_DEVICE.translate, PICOCALC_LYRA_CONSOLE.translate):
        assert encode(picocalc(Key(name="f1", shift=True))) == encode(Key(name="f6"))
        assert encode(picocalc(Key(name="f5", shift=True))) == encode(Key(name="f10"))
        assert picocalc(Key(name="f1")) == Key(name="f1")  # no Shift, no change
    shifted_f4 = Key(name="f4", shift=True)
    assert CARDPUTER_ZERO_DEVICE.translate(shifted_f4) == shifted_f4


def test_a_window_shows_the_picocalc_as_meshterm_draws_it_or_as_its_console_does() -> None:
    """The PicoCalc of the emulator is in full colour, and ``console`` asks for the other one.

    MeshTerm draws the display of the handheld by default, so that is what a window
    shows. The Linux console is still there for a user who asks for it, on the handheld
    and thus in the window. No console draws the Cardputer Zero, and the error says so.
    """
    from prompt_toolkit.output.color_depth import ColorDepth

    from meshterm.emulator.devices import (
        DEVICES,
        PICOCALC_LYRA_CONSOLE,
        PICOCALC_LYRA_DEVICE,
        device,
    )
    from meshterm.emulator.run import _palette, default_colours

    assert DEVICES["picocalc-lyra"] is PICOCALC_LYRA_DEVICE
    assert device("picocalc-lyra") is PICOCALC_LYRA_DEVICE
    assert not PICOCALC_LYRA_DEVICE.console and PICOCALC_LYRA_DEVICE.platform.truecolor
    assert PICOCALC_LYRA_DEVICE.platform.own_display
    assert PICOCALC_LYRA_DEVICE.color_depth is ColorDepth.TRUE_COLOR

    assert device("PicoCalc-Lyra ", console=True) is PICOCALC_LYRA_CONSOLE
    assert PICOCALC_LYRA_CONSOLE.console and not PICOCALC_LYRA_CONSOLE.platform.truecolor
    assert PICOCALC_LYRA_CONSOLE.color_depth is ColorDepth.DEPTH_4_BIT
    assert default_colours(PICOCALC_LYRA_CONSOLE) == (_palette()[7], _palette()[0])
    # The same handheld: one id, one display, one grid.
    assert PICOCALC_LYRA_CONSOLE.id == PICOCALC_LYRA_DEVICE.id
    assert PICOCALC_LYRA_CONSOLE.panel == PICOCALC_LYRA_DEVICE.panel

    with pytest.raises(ValueError, match="no console draws the Cardputer Zero"):
        device("cardputer-zero", console=True)


def test_a_console_draws_bold_as_bright_from_the_top_left_corner() -> None:
    """The Linux console of the PicoCalc has its grid at (0, 0).

    Bold is the bright twin of a dim colour. The console never uses a heavier glyph, because
    a console font has no bold face. The panel of the Cardputer keeps its centred grid and
    its bold weight.
    """
    from meshterm.emulator.run import _palette

    palette = _palette()
    font = build_font(
        {0x41: bytes([0, 0, 0x70, 0x88, 0x88, 0x88, 0xF8, 0x88, 0x88, 0x88, 0, 0])},
        {0x41: bytes([0, 0, 0xF8] * 4)},
    )
    term = Terminal(2, 1, palette=palette)
    term.feed("\x1b[1;31mA")  # bold, dim red (slot 1)
    console = Raster(term, font, width=12, height=12, top_left=True, bold_is_bright=True)
    console.redraw()
    assert (console.left, console.top) == (0, 0)
    lit = {bytes(console.pixels[i : i + 3]) for i in range(0, len(console.pixels), 3)}
    assert bytes(palette[9]) in lit  # the bright twin (slot 9)
    assert bytes(palette[1]) not in lit  # not the dim red that the text asked for
    # The console draws row 2 of the regular glyph (0x70), not row 2 of the bold glyph (0xF8).
    row2 = console.pixels[2 * 12 * 3 : 2 * 12 * 3 + 6 * 3]
    assert bytes(row2[:3]) != bytes(palette[9])  # the pixel at the far left of 0x70 is off

    term.feed("\x1b[2J\x1b[H\x1b[1;31mA")
    panel = Raster(term, font, width=16, height=14)
    panel.redraw()
    assert (panel.left, panel.top) == (2, 1)  # centred
    assert bytes(palette[1]) in {
        bytes(panel.pixels[i : i + 3]) for i in range(0, len(panel.pixels), 3)
    }


def test_meshterm_runs_as_a_picocalc_inside_the_emulator(monkeypatch) -> None:
    """The screen is 53x26, with the header and the F1–F5 lane of the PicoCalc.

    This is the PicoCalc as its console draws it, in 16 colours. MeshTerm draws it in the
    window. The platform is the PicoCalc in each way but one. In the emulator, only
    MeshTerm draws it. Thus it resolves with ``own_display`` set, and it never offers to
    move to another terminal.
    """
    from meshterm import __version__
    from meshterm.emulator.devices import PICOCALC_LYRA_CONSOLE
    from meshterm.platforms import get_platform
    from meshterm.ui import menu

    monkeypatch.setattr(menu, "_arm_exit_watchdog", lambda *args, **kwargs: None)
    seen: dict[str, str] = {}
    wordmark = f"MeshTerm v{__version__}"

    class Headless:
        def __init__(self, terminal, lock, type_text):
            def drive():
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    with lock:
                        text = terminal.text()
                    if text.startswith(wordmark) and "What would you like to do?" in text:
                        seen["menu"] = text
                        seen["platform"] = get_platform()
                        break
                    time.sleep(0.1)
                type_text("\x11")
                time.sleep(0.3)
                type_text("\x11")

            threading.Thread(target=drive, daemon=True).start()

        def frame_ready(self):
            pass

        def close(self):
            pass

    assert run(["--mock"], Headless, PICOCALC_LYRA_CONSOLE) == 0
    screen = seen["menu"].splitlines()
    assert len(screen) == 26 and all(len(line) == 53 for line in screen)
    assert screen[-1].startswith("F1") and "F3 Quit?" in screen[-1]  # the lane of the PicoCalc
    assert seen["platform"].name == "picocalc-lyra" and seen["platform"].own_display
    assert not seen["platform"].truecolor and seen["platform"].font == "picocalc-lyra"


def test_emulate_hands_the_global_options_to_the_meshterm_it_runs(monkeypatch, tmp_path) -> None:
    """``meshterm emulate picocalc-lyra --mock``: the MeshTerm in the window gets ``--mock``.

    The outer run parses a global option where the user typed it. If the outer run did not
    pass it on, the emulated MeshTerm would start without it and look for real hardware.
    """
    from typer.testing import CliRunner

    from meshterm.cli import app
    from meshterm.emulator import __main__ as entry

    calls: list = []
    monkeypatch.setattr(
        entry, "start", lambda name, argv, **kw: calls.append((name, argv, kw)) or 0
    )
    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path))
    result = CliRunner().invoke(app, ["emulate", "picocalc-lyra", "--mock", "--scale", "2"])
    assert result.exit_code == 0, result.output
    ((name, argv, kw),) = calls
    assert name == "picocalc-lyra" and "--mock" in argv and kw["scale"] == 2
    assert "--platform" not in argv  # the emulator gives the name of the platform itself
    assert kw["console"] is False

    del calls[:]
    result = CliRunner().invoke(app, ["emulate", "picocalc-lyra", "--console", "--mock"])
    assert result.exit_code == 0, result.output
    ((name, argv, kw),) = calls
    assert kw["console"] is True and argv == ["--mock"]  # the option is the emulator's own


# --- the PicoCalc that MeshTerm draws itself ---------------------------------------------


def test_the_picocalc_draws_its_own_display_in_full_colour(monkeypatch) -> None:
    """On its own display, the PicoCalc keeps its screen and gets the colours of a desktop.

    The screen is the screen of the PicoCalc: 53 by 26, with its header and its F1–F5
    lane. The platform has the same name. But no console draws it, so it resolves in full
    colour, and a cell of the frame has a colour that is not one of the 16 of the console.
    The run has ``MESHTERM_OWN_DISPLAY`` in its environment, as the real one has when the
    user set it: the MeshTerm that draws the display must not start a second one.
    """
    from meshterm import __version__
    from meshterm.emulator.devices import PICOCALC_LYRA_DEVICE
    from meshterm.emulator.run import _palette
    from meshterm.platforms import get_platform
    from meshterm.ui import menu

    monkeypatch.setattr(menu, "_arm_exit_watchdog", lambda *args, **kwargs: None)
    monkeypatch.setenv("MESHTERM_OWN_DISPLAY", "1")
    seen: dict = {}
    wordmark = f"MeshTerm v{__version__}"

    class Headless:
        def __init__(self, terminal, lock, type_text):
            def drive():
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    with lock:
                        text = terminal.text()
                        inks = {style.fg for row in terminal.screen for _, style in row}
                    if text.startswith(wordmark) and "What would you like to do?" in text:
                        seen["menu"], seen["inks"] = text, inks
                        seen["platform"] = get_platform()
                        break
                    time.sleep(0.1)
                type_text("\x11")
                time.sleep(0.3)
                type_text("\x11")

            threading.Thread(target=drive, daemon=True).start()

        def frame_ready(self):
            pass

        def close(self):
            pass

    assert run(["--mock"], Headless, PICOCALC_LYRA_DEVICE) == 0
    screen = seen["menu"].splitlines()
    assert len(screen) == 26 and all(len(line) == 53 for line in screen)
    assert screen[-1].startswith("F1") and "F3 Quit?" in screen[-1]  # the lane of the PicoCalc
    drawn = seen["platform"]
    assert drawn.name == "picocalc-lyra" and drawn.own_display
    assert drawn.truecolor and drawn.font == "cardputer-zero"
    assert seen["inks"] - {None, *_palette()}  # a colour that the console does not have


def test_the_framebuffer_is_the_picocalcs_when_its_name_says_so(monkeypatch) -> None:
    """``start`` on the framebuffer: the PicoCalc by its name, else the Cardputer Zero.

    The launcher of the Cardputer Zero gives no name, so no name stays that handheld.
    """
    from meshterm.emulator import __main__ as entry
    from meshterm.emulator import framebuffer
    from meshterm.emulator import run as run_module
    from meshterm.emulator.devices import CARDPUTER_ZERO_DEVICE, PICOCALC_LYRA_DEVICE

    ran: list = []
    monkeypatch.setattr(framebuffer, "front_end", lambda: "the cardputer")
    monkeypatch.setattr(framebuffer, "picocalc_front_end", lambda: "the picocalc")
    monkeypatch.setattr(
        run_module, "run", lambda argv, build, device: ran.append((argv, build, device)) or 0
    )
    assert entry.start("picocalc-lyra", ["--mock"], framebuffer=True) == 0
    assert entry.start(None, [], framebuffer=True) == 0
    assert entry.start("cardputer-zero", [], framebuffer=True) == 0
    assert ran == [
        (["--mock"], "the picocalc", PICOCALC_LYRA_DEVICE),
        ([], "the cardputer", CARDPUTER_ZERO_DEVICE),
        ([], "the cardputer", CARDPUTER_ZERO_DEVICE),
    ]
    assert not PICOCALC_LYRA_DEVICE.console and PICOCALC_LYRA_DEVICE.platform.truecolor


def test_a_console_that_refuses_is_said_in_words_and_nothing_runs(monkeypatch) -> None:
    """A front end that cannot take the console gives a sentence and status 1, not a traceback."""
    from meshterm.emulator import __main__ as entry
    from meshterm.emulator import framebuffer
    from meshterm.emulator import run as run_module

    def refuse():
        raise RuntimeError("this terminal is not the console of the handheld")

    said: list[str] = []
    monkeypatch.setattr(framebuffer, "picocalc_front_end", refuse)
    monkeypatch.setattr(run_module, "run", lambda *a: pytest.fail("nothing must run"))
    assert entry.start("picocalc-lyra", [], framebuffer=True, complain=said.append) == 1
    assert said == ["this terminal is not the console of the handheld"]


def test_the_picocalc_front_end_takes_the_keyboard_first_and_builds_on_the_console(
    monkeypatch,
) -> None:
    """The factory takes the keyboard, and the device that it builds gets the console to take.

    The device reads the keyboard through the open file that the console grabbed, and it
    is the device that takes the display, when it is built.
    """
    from meshterm.emulator import console, font, framebuffer

    class Taken:
        keyboard = 7

    took: list = []
    built: dict = {}
    monkeypatch.setattr(font, "installed_font", lambda: took.append("the file of the font"))
    monkeypatch.setattr(font, "find_font", lambda: took.append("the font") or "the font")
    monkeypatch.setattr(
        console,
        "take",
        lambda keyboard, *, framebuffer: took.append((keyboard, framebuffer)) or Taken,
    )
    monkeypatch.setattr(framebuffer.hold_to_quit, "leave_on_sigterm", lambda: None)
    monkeypatch.setattr(framebuffer, "Device", lambda *args, **kwargs: built.update(kwargs) or "d")
    build = framebuffer.picocalc_front_end()
    # The cheap question first, then the console, and the font (0.64 s there) last.
    assert took == ["the file of the font", ("picocalc", "/dev/fb0"), "the font"] and not built
    assert build("terminal", "lock", "type") == "d"
    assert built["keyboard"] == 7 and built["console"] is Taken
    assert built["handheld"] is framebuffer.PICOCALC and built["framebuffer"] == "/dev/fb0"
    assert built["font"] == "the font"


def test_a_terminal_that_is_not_the_console_costs_no_font(monkeypatch) -> None:
    """An SSH session is refused before MeshTerm reads the font.

    The own display is the default on the PicoCalc, so each start in an SSH session asks
    for it and is refused. The font costs 0.64 s there, and such a start must not pay it.
    """
    from meshterm.emulator import console, font, framebuffer

    def refuse(keyboard, *, framebuffer):
        raise console.NotTheConsole("not the console")

    monkeypatch.setattr(font, "installed_font", lambda: None)
    monkeypatch.setattr(font, "find_font", lambda: pytest.fail("the font must not be read"))
    monkeypatch.setattr(console, "take", refuse)
    with pytest.raises(console.NotTheConsole):
        framebuffer.picocalc_front_end()


def test_a_missing_font_is_found_before_the_keyboard_is_taken(monkeypatch, tmp_path) -> None:
    """With no font installed, the console is not asked for anything."""
    from meshterm.emulator import console, font, framebuffer

    monkeypatch.setenv(font.FONT_ENV, str(tmp_path))
    monkeypatch.setattr(console, "take", lambda *a, **k: pytest.fail("nothing must be taken"))
    with pytest.raises(FileNotFoundError, match="--fetch-fonts"):
        framebuffer.picocalc_front_end()


def test_a_font_that_cannot_be_read_gives_the_keyboard_back(monkeypatch) -> None:
    """A damaged font file is found after the keyboard is taken, so MeshTerm gives it back."""
    from meshterm.emulator import console, font, framebuffer

    class Taken:
        keyboard = 7
        given_back = 0

        @classmethod
        def give_back(cls):
            cls.given_back += 1

    def damaged():
        raise ValueError("ter-u12n.bdf is not a BDF font")

    monkeypatch.setattr(font, "installed_font", lambda: None)
    monkeypatch.setattr(font, "find_font", damaged)
    monkeypatch.setattr(console, "take", lambda keyboard, *, framebuffer: Taken)
    with pytest.raises(RuntimeError, match="is not a BDF font"):
        framebuffer.picocalc_front_end()
    assert Taken.given_back == 1


def test_the_probe_of_the_picocalc_asks_each_question_and_takes_nothing(
    monkeypatch, tmp_path
) -> None:
    """``picocalc_problem`` gives the refusal of the front end, and it takes no console."""
    from meshterm.emulator import console, font, framebuffer

    monkeypatch.setattr(console, "take", lambda *a, **k: pytest.fail("nothing must be taken"))
    monkeypatch.setenv(font.FONT_ENV, str(tmp_path))
    assert isinstance(framebuffer.picocalc_problem(), FileNotFoundError)

    asked: list = []
    monkeypatch.setattr(font, "installed_font", lambda: None)
    monkeypatch.setattr(
        console,
        "problem",
        lambda keyboard, *, framebuffer: asked.append((keyboard, framebuffer)),
    )
    assert framebuffer.picocalc_problem() is None
    assert asked == [("picocalc", "/dev/fb0")]


def _own_display(
    monkeypatch,
    tmp_path,
    *args: str,
    env: dict[str, str] | None = None,
    refusal: Exception | None = None,
):
    """Run the CLI with ``args``, with a stand-in for the emulator on the display.

    Args:
        monkeypatch: The fixture.
        tmp_path: The data directory of the run.
        *args: The command line.
        env: More variables for the environment of the run.
        refusal: What the emulator raises when MeshTerm asks it for the display. With
            none, it gives the display, and the MeshTerm that runs there ends with ``7``.

    Returns:
        The result of the run, and each call of the stand-in: ``("prepare", name, kw)``,
        then ``("run", argv, device)`` for a menu that ran on the display.
    """
    from typer.testing import CliRunner

    from meshterm import cli
    from meshterm.emulator import __main__ as entry
    from meshterm.emulator import run as run_module

    calls: list = []

    def prepare(name, **kw):
        calls.append(("prepare", name, kw))
        if refusal is not None:
            raise refusal
        return "the front end", "the picocalc"

    def run_on_display(argv, build, device):
        assert build == "the front end"
        calls.append(("run", argv, device))
        return 7

    monkeypatch.setattr(entry, "prepare", prepare)
    monkeypatch.setattr(run_module, "run", run_on_display)
    monkeypatch.setattr(cli, "_display_fallback", None)
    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path))
    monkeypatch.delenv("MESHTERM_OWN_DISPLAY", raising=False)
    return CliRunner().invoke(cli.app, list(args), env=env), calls


def _menu_in_the_terminal(monkeypatch) -> list:
    """Stand in for the menu that runs in the terminal, and say when it ran."""
    from meshterm.ui import menu

    ran: list = []

    async def run_menu(ctx):
        ran.append(ctx)

    monkeypatch.setattr(menu, "run_menu", run_menu)
    return ran


def test_own_display_starts_the_menu_on_the_display_of_the_picocalc(monkeypatch, tmp_path) -> None:
    """``meshterm --own-display`` on the PicoCalc runs the menu on its framebuffer.

    That MeshTerm gets the global options of the user, but not the request itself and not
    the platform, which the emulator names. Its exit status is the exit status of the run.
    """
    result, calls = _own_display(
        monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--own-display", "--mock"
    )
    assert result.exit_code == 7, result.output
    assert calls == [
        ("prepare", "picocalc-lyra", {"framebuffer": True}),
        ("run", ["--mock"], "the picocalc"),
    ]


def test_own_display_can_come_from_the_environment(monkeypatch, tmp_path) -> None:
    """``MESHTERM_OWN_DISPLAY=1`` is the same request, for a user who wants it at each start."""
    result, calls = _own_display(
        monkeypatch, tmp_path, "--platform", "picocalc-lyra", env={"MESHTERM_OWN_DISPLAY": "1"}
    )
    assert result.exit_code == 7 and len(calls) == 2, result.output


def test_the_picocalc_draws_its_own_display_with_no_option(monkeypatch, tmp_path) -> None:
    """On the PicoCalc, a plain ``meshterm`` runs the menu on the display, in full colour.

    The own display is the default there (JP, 2026-12-28). The ``own_display``
    preference is its switch, and the preference is on until the user sets it off.
    """
    result, calls = _own_display(monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--mock")
    assert result.exit_code == 7, result.output
    assert [call[0] for call in calls] == ["prepare", "run"]
    assert calls[1] == ("run", ["--mock"], "the picocalc")


def test_the_preference_keeps_the_console_of_the_picocalc(monkeypatch, tmp_path) -> None:
    """With the preference off, the menu runs in the console, and the display is not asked for."""
    (tmp_path / "preferences.toml").write_text("own_display = false\n", encoding="utf-8")
    ran = _menu_in_the_terminal(monkeypatch)
    result, calls = _own_display(monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--mock")
    assert result.exit_code == 0 and calls == [] and len(ran) == 1, result.output


def test_the_option_wins_over_the_preference_in_each_direction(monkeypatch, tmp_path) -> None:
    """``--no-own-display`` keeps the console for one run, and ``--own-display`` leaves it."""
    ran = _menu_in_the_terminal(monkeypatch)
    result, calls = _own_display(
        monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--no-own-display", "--mock"
    )
    assert result.exit_code == 0 and calls == [] and len(ran) == 1, result.output

    (tmp_path / "preferences.toml").write_text("own_display = false\n", encoding="utf-8")
    result, calls = _own_display(
        monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--own-display", "--mock"
    )
    assert result.exit_code == 7 and len(calls) == 2, result.output
    result, calls = _own_display(
        monkeypatch,
        tmp_path,
        "--platform",
        "picocalc-lyra",
        "--mock",
        env={"MESHTERM_OWN_DISPLAY": "0"},
    )
    assert result.exit_code == 0 and calls == [] and len(ran) == 2, result.output


def test_a_default_that_cannot_apply_runs_the_menu_in_the_terminal(monkeypatch, tmp_path) -> None:
    """With no option, a display that MeshTerm cannot take is not an error.

    The menu runs in the terminal that started it, as it did before the own display was
    the default. MeshTerm keeps the reason for the log.
    """
    from meshterm import cli
    from meshterm.emulator.console import NotTheConsole

    ran = _menu_in_the_terminal(monkeypatch)
    refusal = NotTheConsole("this terminal is not the console of the handheld")
    reported: list = []
    monkeypatch.setattr(
        cli, "_report_display_fallback", lambda log: reported.append(cli._display_fallback)
    )
    result, calls = _own_display(
        monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--mock", refusal=refusal
    )
    assert result.exit_code == 0 and len(ran) == 1, result.output
    assert [call[0] for call in calls] == ["prepare"]
    assert reported == [refusal]


def test_the_log_says_why_the_console_draws_the_menu(monkeypatch) -> None:
    """A terminal that is not the console is no fault. Each other reason is a warning.

    An SSH session has no display to take, and the menu belongs in its terminal: the
    log has a debug line. A PicoCalc with no font for the emulator is different. Its
    user sees 16 colours and no reason, so the log has a warning that says what to do.
    """
    import logging

    from meshterm import cli
    from meshterm.emulator.console import NotTheConsole

    class Log:
        def __init__(self):
            self.records: list = []

        def debug(self, message, *args):
            self.records.append((logging.DEBUG, message % args))

        def warning(self, message, *args):
            self.records.append((logging.WARNING, message % args))

    def said(why: Exception | None) -> list:
        log = Log()
        monkeypatch.setattr(cli, "_display_fallback", why)
        cli._report_display_fallback(log)
        return log.records

    assert said(None) == []
    ((level, line),) = said(NotTheConsole("this terminal is not the console of the handheld"))
    assert level == logging.DEBUG and "not the console" in line
    ((level, line),) = said(FileNotFoundError("no ter-u12n.bdf - meshterm emulate --fetch-fonts"))
    assert level == logging.WARNING and "16 colours" in line and "--fetch-fonts" in line


def test_a_request_that_cannot_be_met_is_an_error_and_no_menu(monkeypatch, tmp_path) -> None:
    """``--own-display`` is a request: a display that MeshTerm cannot take ends the run."""
    from meshterm.emulator.console import NotTheConsole

    ran = _menu_in_the_terminal(monkeypatch)
    result, calls = _own_display(
        monkeypatch,
        tmp_path,
        "--platform",
        "picocalc-lyra",
        "--own-display",
        "--mock",
        refusal=NotTheConsole("this terminal is not the console of the handheld"),
    )
    assert result.exit_code == 1 and ran == [], result.output
    assert "--own-display: this terminal is not the console" in result.output


def test_a_desktop_does_not_ask_for_the_display_of_a_handheld(monkeypatch, tmp_path) -> None:
    """Only the PicoCalc has the default. A desktop and the Cardputer Zero never ask."""
    ran = _menu_in_the_terminal(monkeypatch)
    for platform in ("regular", "cardputer-zero"):
        result, calls = _own_display(monkeypatch, tmp_path, "--platform", platform, "--mock")
        assert result.exit_code == 0 and calls == [], result.output
    assert len(ran) == 2


def test_the_platform_command_says_who_draws_the_menu(monkeypatch, tmp_path) -> None:
    """``meshterm platform`` reports the display, the input that decided, and the problem."""
    import json

    from meshterm.emulator import framebuffer

    def report(*args: str, problem: Exception | None = None, env=None) -> dict:
        monkeypatch.setattr(framebuffer, "picocalc_problem", lambda: problem)
        result, calls = _own_display(monkeypatch, tmp_path, *args, "--json", "platform", env=env)
        assert result.exit_code == 0 and calls == [], result.output
        data = json.loads(result.output)
        return {key: data[key] for key in ("display", "display_source", "display_problem")}

    def shown(display: str, source: str, problem: str | None = None) -> dict:
        return {"display": display, "display_source": source, "display_problem": problem}

    picocalc = ("--platform", "picocalc-lyra")
    assert report("--platform", "regular") == shown("terminal", "platform")
    assert report(*picocalc) == shown("own", "preference")
    refused = RuntimeError("found no picocalc keyboard among the input devices")
    assert report(*picocalc, problem=refused) == shown("terminal", "fallback", str(refused))
    assert report(*picocalc, "--own-display", problem=refused) == shown("own", "flag", str(refused))
    assert report(*picocalc, "--no-own-display") == shown("terminal", "flag")
    assert report(*picocalc, env={"MESHTERM_OWN_DISPLAY": "1"}) == shown("own", "env")
    (tmp_path / "preferences.toml").write_text("own_display = false\n", encoding="utf-8")
    assert report(*picocalc) == shown("terminal", "preference")


def test_own_display_is_for_the_menu_and_a_subcommand_ignores_it(monkeypatch, tmp_path) -> None:
    """A subcommand prints into the terminal that started it, and takes no display."""
    result, calls = _own_display(
        monkeypatch, tmp_path, "--platform", "picocalc-lyra", "--own-display", "platform"
    )
    assert result.exit_code == 0 and calls == [], result.output
    assert "picocalc-lyra" in result.output


def test_own_display_on_another_machine_is_a_usage_error(monkeypatch, tmp_path) -> None:
    """Only the PicoCalc has a console to draw in place of. Each other platform says so."""
    result, calls = _own_display(monkeypatch, tmp_path, "--platform", "regular", "--own-display")
    assert result.exit_code == 2 and calls == [], result.output
    assert "only the PicoCalc" in result.output


# --- the lane under the mouse --------------------------------------------------------------


def test_a_clicked_lane_key_types_its_slot_or_with_shift_its_companion() -> None:
    """A click types what the F-key of the desktop types.

    This is the plain bank of the deck, or with Shift its own bank.
    """
    from meshterm.emulator.devices import DEVICES
    from meshterm.emulator.window import lane_press

    for emulated in DEVICES.values():
        deck = emulated.deck
        for slot, (plain, shifted) in enumerate(zip(deck.keys, deck.shift_keys, strict=True)):
            assert _parsed(lane_press(emulated, slot, shift=False))[0].value == f"f{plain}"
            assert _parsed(lane_press(emulated, slot, shift=True))[0].value == f"f{shifted}"


def test_a_click_finds_the_chip_under_it_only_on_a_drawn_lane() -> None:
    """Each cell of a chip is that slot, in each bank.

    A gap between chips, another row, or a frame with no lane on its last row is not a
    slot.
    """
    from meshterm.emulator.window import chip_at
    from meshterm.ui.tui.fkeys import DEFAULT_LANE, PICOCALC_LYRA_DECK

    deck = PICOCALC_LYRA_DECK
    term = Terminal(53, 3)
    term.feed("\x1b[3;1H" + deck.lane_text(DEFAULT_LANE).plain)
    assert [chip_at(term, deck, col, 2) for col in (0, 8, 11, 44, 52)] == [0, 0, 1, 4, 4]
    assert chip_at(term, deck, 9, 2) is None  # the gap between two chips
    assert chip_at(term, deck, 0, 1) is None  # not the row of the lane
    term.feed("\x1b[3;1H" + deck.lane_text(DEFAULT_LANE, shifted=True).plain)
    assert chip_at(term, deck, 46, 2) == 4  # F10, captioned "10"
    term.feed("\x1b[3;1H\x1b[2Kscan me")
    assert chip_at(term, deck, 0, 2) is None  # the last row of a bare frame


def test_the_drawn_keys_wear_the_lane_s_fills() -> None:
    """The drawn keys have the fills of the lane.

    The Cardputer has the fn orange and its Shift blue. The chips of a console are palette
    slots. The PicoCalc that MeshTerm draws has the fills of the desktop theme for its
    deck.
    """
    from meshterm.emulator.devices import (
        CARDPUTER_ZERO_DEVICE,
        PICOCALC_LYRA_CONSOLE,
        PICOCALC_LYRA_DEVICE,
    )
    from meshterm.emulator.run import _palette
    from meshterm.emulator.window import lane_fills

    assert lane_fills(CARDPUTER_ZERO_DEVICE) == ("#e34b0f", "#0f72bd")
    palette = _palette()
    plain, shifted = (f"#{r:02x}{g:02x}{b:02x}" for r, g, b in (palette[7], palette[2]))
    assert lane_fills(PICOCALC_LYRA_CONSOLE) == (plain, shifted)
    assert lane_fills(PICOCALC_LYRA_DEVICE) == ("#545454", "#16a34a")


@pytest.mark.parametrize("name", ["cardputer-zero", "picocalc-lyra"])
def test_a_shift_click_on_the_menu_s_quit_chip_leaves_at_once(monkeypatch, name) -> None:
    """A click reaches the lane in the same way as the key.

    Shift on ``Quit?`` is ``Quit!``, with no question.
    """
    from meshterm.emulator.devices import device
    from meshterm.emulator.window import chip_at, lane_press
    from meshterm.ui import menu

    monkeypatch.setattr(menu, "_arm_exit_watchdog", lambda *args, **kwargs: None)
    emulated = device(name)
    seen: dict[str, object] = {}
    closed = threading.Event()

    class Headless:
        def __init__(self, terminal, lock, type_text):
            def drive():
                last = terminal.rows - 1
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and "slot" not in seen:
                    with lock:
                        lane = terminal.line(last)
                        if "Quit?" in lane:
                            col = lane.index("Quit?")
                            seen["slot"] = chip_at(terminal, emulated.deck, col, last)
                    time.sleep(0.1)
                type_text(lane_press(emulated, 2, shift=True))
                if not closed.wait(5):
                    seen["stuck"] = True  # still running: leave in the same way as the window
                    type_text("\x11")
                    time.sleep(0.3)
                    type_text("\x11")

            threading.Thread(target=drive, daemon=True).start()

        def frame_ready(self):
            pass

        def close(self):
            closed.set()

    assert run(["--mock"], Headless, emulated) == 0
    assert seen["slot"] == 2  # the click on Quit? is on its chip
    assert "stuck" not in seen  # and Shift with it leaves with no question
