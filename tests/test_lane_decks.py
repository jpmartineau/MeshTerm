# SPDX-License-Identifier: Apache-2.0
"""Each handheld has its own F-key lane: its keys, its chips, and its lane definitions."""

from __future__ import annotations

from prompt_toolkit.keys import Keys
from rich.cells import cell_len

from meshterm.core.preferences import Preferences, install
from meshterm.platforms import CARDPUTER_ZERO, PICOCALC_LYRA, REGULAR, resolve, set_platform
from meshterm.services import modifier_watch
from meshterm.ui.tui import session
from meshterm.ui.tui.fkeys import (
    CARDPUTER_ZERO_DECK,
    DECKS,
    DEFAULT_LANE,
    EMPTY_LANE,
    PICOCALC_LYRA_DECK,
    UP_SIDES,
    FPair,
    active_deck,
    arrange,
)
from meshterm.ui.tui.screen import ScrollScreen

#: A grouped list on the handheld: the section jumps on the left pair, a verb in the
#: middle, and the shared pager on the right pair. The Shift halves of the left pair are
#: the verbs that the Contacts list puts there, and neither of them goes up or down.
_GROUPED: tuple[FPair, ...] = (
    FPair("Sect ↑", "ctrl_pageup", "Map", "locate"),
    FPair("Sect ↓", "ctrl_pagedown", "Lock", "lock"),
    FPair("Del", "delete"),
    FPair("Page ↓", "pagedown", "Bottom", "end"),
    FPair("Page ↑", "pageup", "Top", "home"),
)


class _OwnCardputerLane(ScrollScreen):
    """A screen that has its own lane for the Cardputer."""

    @property
    def cardputer_zero_lane(self):
        return (FPair("Mine", "mine"), None, None, None, None)


def test_every_handheld_names_a_deck_of_its_own() -> None:
    """A platform with a lane names a deck that exists. The desktop names no deck."""
    assert (
        PICOCALC_LYRA.lane_deck == "picocalc-lyra" and CARDPUTER_ZERO.lane_deck == "cardputer-zero"
    )
    assert all(DECKS[p.lane_deck].name == p.lane_deck for p in (PICOCALC_LYRA, CARDPUTER_ZERO))
    assert REGULAR.lane_deck == "" and not REGULAR.footer_fkeys
    assert PICOCALC_LYRA.footer_fkeys and CARDPUTER_ZERO.footer_fkeys


def test_the_active_deck_follows_the_platform() -> None:
    """MeshTerm binds the deck when the platform changes.

    It never looks up the deck for each frame.
    """
    assert active_deck() is None
    set_platform(PICOCALC_LYRA)
    assert active_deck() is PICOCALC_LYRA_DECK
    set_platform(CARDPUTER_ZERO)
    assert active_deck() is CARDPUTER_ZERO_DECK


def test_the_cardputer_deals_the_picocalc_lanes_until_a_screen_says_otherwise() -> None:
    """JP, 2026-09-30: same entries for now, and each platform reads its own definition."""
    screen = ScrollScreen("body")
    assert screen.cardputer_zero_lane == screen.picocalc_lyra_lane

    own = _OwnCardputerLane("body")
    set_platform(CARDPUTER_ZERO)
    assert own.fkey_lane[0].label == "Mine"
    set_platform(PICOCALC_LYRA)
    assert own.fkey_lane == own.picocalc_lyra_lane  # the PicoCalc never uses the Cardputer lane
    set_platform(REGULAR)
    assert own.fkey_lane == EMPTY_LANE  # the desktop has no lane


def test_cardputer_keys_are_fn_4_to_8_with_their_shift_bank() -> None:
    """Fn+4..8 arrive as F4-F8, and Shift with them arrives as F16-F20.

    No other key belongs to the lane.
    """
    lane = DEFAULT_LANE
    assert CARDPUTER_ZERO_DECK.action_for(lane, 7) == "pagedown"
    assert CARDPUTER_ZERO_DECK.action_for(lane, 8) == "pageup"
    assert CARDPUTER_ZERO_DECK.action_for(lane, 19) == "end"
    assert CARDPUTER_ZERO_DECK.action_for(lane, 20) == "home"
    assert all(CARDPUTER_ZERO_DECK.action_for(lane, n) is None for n in (1, 2, 3, 9, 10, 11, 12))
    assert CARDPUTER_ZERO_DECK.is_shift_key(16) and not CARDPUTER_ZERO_DECK.is_shift_key(6)
    # The same lane on the keys of the PicoCalc. The keys of the Cardputer do not change it.
    assert PICOCALC_LYRA_DECK.action_for(lane, 4) == "pagedown"
    assert PICOCALC_LYRA_DECK.action_for(lane, 10) == "home"
    assert PICOCALC_LYRA_DECK.action_for(lane, 16) is None


def test_the_session_binds_every_key_a_deck_can_use() -> None:
    """The deck decides which F-keys drive the lane, so all 24 keys reach _dispatch."""
    for deck in DECKS.values():
        for number in deck.keys + deck.shift_keys:
            assert session._KEY_ACTIONS[getattr(Keys, f"F{number}")] == f"f{number}"


def test_cardputer_chips_are_laid_out_as_the_picocalcs() -> None:
    """The chips of the Cardputer have the layout of the PicoCalc.

    A chip has a caption and a width of 9 cells. The gaps are 2 cells.
    """
    assert CARDPUTER_ZERO_DECK.columns == PICOCALC_LYRA_DECK.columns
    assert CARDPUTER_ZERO_DECK.chip_width == PICOCALC_LYRA_DECK.chip_width
    lane = (FPair("Region", "home"), FPair("You", "locate", enabled=False), None, *DEFAULT_LANE[3:])
    row = CARDPUTER_ZERO_DECK.lane_text(lane)
    assert cell_len(row.plain) == CARDPUTER_ZERO.readable_cols
    chips = [row.plain[c : c + CARDPUTER_ZERO_DECK.chip_width] for c in CARDPUTER_ZERO_DECK.columns]
    assert chips == ["F4 Region", "F5 You   ", "F6       ", "F7 Page ↓", "F8 Page ↑"]
    styles = {row.plain[s.start : s.end].strip(): str(s.style) for s in row.spans}
    assert styles["F4 Region"] == "fkey.chip.cardputer_zero"
    assert styles["F5 You"] == "muted" and styles["F6"] == "muted"


def test_cardputer_shift_bank_draws_in_its_own_fill() -> None:
    """When Shift is held, the opposite chips show in the Shift fill.

    They have the same key captions.
    """
    row = CARDPUTER_ZERO_DECK.lane_text(DEFAULT_LANE, shifted=True)
    styles = {row.plain[s.start : s.end].strip(): str(s.style) for s in row.spans}
    assert styles["F7 Bottom"] == "fkey.chip.cardputer_zero.shift"
    assert styles["F8 Top"] == "fkey.chip.cardputer_zero.shift"
    assert styles["F4"] == "muted"


def test_the_picocalc_row_is_unchanged() -> None:
    """The row has five chips, each with a caption and 9 cells, and gaps of 2 cells.

    This is exactly the 53 columns of the console.
    """
    row = PICOCALC_LYRA_DECK.lane_text(DEFAULT_LANE)
    assert cell_len(row.plain) == PICOCALC_LYRA.readable_cols
    assert row.plain.startswith("F1       ")
    assert row.plain.endswith("F5 Page ↑")


def test_the_platform_resolves_by_name() -> None:
    """Only a flag or the environment chooses this platform.

    MeshTerm does not know a device-tree model for it yet.
    """
    assert resolve("cardputer-zero").platform is CARDPUTER_ZERO
    assert CARDPUTER_ZERO.readable_cols == 53 and CARDPUTER_ZERO.readable_rows == 14


def test_the_shift_watcher_looks_for_the_platforms_keyboard(tmp_path, monkeypatch) -> None:
    """The watcher finds the keyboard that the platform names, with the name of its input device."""
    for event, name in (("event0", "gpio-keys"), ("event1", "tca8418c")):
        device = tmp_path / event / "device"
        device.mkdir(parents=True)
        (device / "name").write_text(f"{name}\n")
    monkeypatch.setattr(modifier_watch, "_SYS_INPUT", tmp_path)
    assert modifier_watch._find_keyboard(CARDPUTER_ZERO.modifier_watch).name == "event1"
    assert modifier_watch._find_keyboard(PICOCALC_LYRA.modifier_watch) is None


# -- which key of a pair goes up -------------------------------------------------------


def _labels(lane) -> list[str]:
    """The plain label of each slot, with ``""`` for a slot that nothing claims."""
    return ["" if pair is None else pair.label for pair in lane]


def _opp_labels(lane) -> list[str]:
    """The Shift-bank label of each slot."""
    return ["" if pair is None else pair.opp_label for pair in lane]


def test_the_default_rocks_each_pair_toward_the_edge_of_the_lane() -> None:
    """``outer`` is the layout that MeshTerm always drew (JP, 2026-08-08).

    The pager rises toward F5 on the right of the lane, and the section jumps rise toward
    F1 on the left. Thus each half of the lane is a mirror of the other half.
    """
    assert _labels(arrange(DEFAULT_LANE, "outer"))[3:] == ["Page ↓", "Page ↑"]
    assert _labels(arrange(_GROUPED, "outer"))[:2] == ["Sect ↑", "Sect ↓"]


def test_each_side_puts_up_where_its_name_says() -> None:
    """The four values of ``lane_up_side``, read on a lane that has two pairs.

    ``outer`` and ``inner`` are the two mirrors, so the two pairs of one lane disagree
    about which key goes up. ``left`` and ``right`` are the two straight answers, so both
    pairs agree.
    """
    assert _labels(arrange(_GROUPED, "outer")) == ["Sect ↑", "Sect ↓", "Del", "Page ↓", "Page ↑"]
    assert _labels(arrange(_GROUPED, "inner")) == ["Sect ↓", "Sect ↑", "Del", "Page ↑", "Page ↓"]
    assert _labels(arrange(_GROUPED, "left")) == ["Sect ↑", "Sect ↓", "Del", "Page ↑", "Page ↓"]
    assert _labels(arrange(_GROUPED, "right")) == ["Sect ↓", "Sect ↑", "Del", "Page ↓", "Page ↑"]


def test_a_directional_shift_half_travels_with_its_pager() -> None:
    """``Top`` is the end that ``Page ↑`` goes to, so the two stay on one keyboard key."""
    for side in UP_SIDES:
        lane = arrange(DEFAULT_LANE, side)
        pager = {pair.label: pair.opp_label for pair in lane[3:]}
        assert pager == {"Page ↑": "Top", "Page ↓": "Bottom"}


def test_a_shift_half_that_goes_nowhere_keeps_its_keyboard_key() -> None:
    """``Map`` and ``Lock`` are not an axis, so the section jumps turn around under them.

    The user looks for such a verb on the key where the lane last drew it. Turning the
    section jumps around is no reason to move it (refer to
    :func:`~meshterm.ui.tui.fkeys._exchanged`).
    """
    for side in UP_SIDES:
        assert _opp_labels(arrange(_GROUPED, side))[:2] == ["Map", "Lock"]


def test_a_lone_end_of_an_axis_never_moves() -> None:
    """The map's ``Region`` is ``home`` with no ``end`` beside it, so it keeps F1.

    Only two adjacent slots that are the two ends of one axis are a pair.
    """
    lane = (
        FPair("Region", "home"),
        FPair("You", "locate", "You +", "locate_zoom"),
        FPair("Frame", "frame", "Clear", "clear_find"),
        FPair("Zoom -", "pagedown"),
        FPair("Zoom +", "pageup"),
    )
    for side in UP_SIDES:
        assert _labels(arrange(lane, side))[:3] == ["Region", "You", "Frame"]
    # The zoom rocker is a pair, and it reads as the lane's own pager does.
    assert _labels(arrange(lane, "outer"))[3:] == ["Zoom -", "Zoom +"]
    assert _labels(arrange(lane, "left"))[3:] == ["Zoom +", "Zoom -"]


def test_arranging_keeps_every_slot_and_every_action() -> None:
    """No value puts a chip on the lane, takes one off, or loses an action.

    A slot that nothing claims stays unclaimed, and a disabled chip stays disabled. Thus
    the only change is which keyboard key each half of a pair arrives on.
    """
    for side in UP_SIDES:
        lane = arrange(_GROUPED, side)
        assert len(lane) == len(_GROUPED)
        assert [pair is None for pair in lane] == [pair is None for pair in _GROUPED]
        assert sorted(p.action for p in lane if p) == sorted(p.action for p in _GROUPED if p)
        assert sorted(p.opp_action for p in lane if p) == sorted(
            p.opp_action for p in _GROUPED if p
        )


def test_the_preference_decides_the_lane_that_a_screen_resolves() -> None:
    """``Screen.fkey_lane`` reads ``lane_up_side``, and the screen itself never asks.

    The screen keeps its pairs in one canonical order, so a value of the preference is
    answered at one place, for each screen at the same time.
    """
    set_platform(PICOCALC_LYRA)
    screen = ScrollScreen("body\n" * 200)
    prefs = Preferences()
    install(prefs)
    try:
        assert _labels(screen.fkey_lane)[3:] == ["Page ↓", "Page ↑"]
        prefs.set("lane_up_side", "left")
        assert _labels(screen.fkey_lane)[3:] == ["Page ↑", "Page ↓"]
        # The lane definition of the screen is untouched: only the resolved lane turns.
        assert _labels(screen.picocalc_lyra_lane)[3:] == ["Page ↓", "Page ↑"]
    finally:
        install(Preferences())


def test_a_key_press_follows_the_chip_that_the_lane_drew() -> None:
    """F5 sends the action of the chip above it, whichever end of the pair that is.

    The deck resolves a key against the arranged lane, so the chip and the key can never
    disagree.
    """
    set_platform(PICOCALC_LYRA)
    deck = active_deck()
    assert deck is not None
    assert deck.action_for(arrange(DEFAULT_LANE, "outer"), 5) == "pageup"
    assert deck.action_for(arrange(DEFAULT_LANE, "left"), 5) == "pagedown"
    assert deck.action_for(arrange(DEFAULT_LANE, "left"), 10) == "end"  # Bottom, behind it


def test_a_value_that_the_file_cannot_hold_falls_back_to_the_default() -> None:
    """A hand-edited file with a word that no version wrote draws the default layout."""
    assert _labels(arrange(DEFAULT_LANE, "sideways")) == _labels(arrange(DEFAULT_LANE, "outer"))
