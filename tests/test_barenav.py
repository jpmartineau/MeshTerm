# SPDX-License-Identifier: Apache-2.0
"""The plain keys of the Cardputer Zero as its navigation keys, where nothing is typed."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from meshterm.core.preferences import PREFERENCES, Preferences, install
from meshterm.platforms import (
    ALL_PLATFORMS,
    CARDPUTER_ZERO,
    PICOCALC_LYRA,
    REGULAR,
    set_platform,
)
from meshterm.services import modifier_watch
from meshterm.ui.tui import barenav
from meshterm.ui.tui.prompt import ConfirmScreen
from meshterm.ui.tui.screen import Screen, ScrollScreen, Typed
from meshterm.ui.tui.select import FILTER_ATOM, Choice, SelectScreen
from meshterm.ui.tui.session import TuiSession


@pytest.fixture
def prefs() -> Iterator[Preferences]:
    """A fresh preference set for one test, with the Cardputer Zero as the platform."""
    set_platform(CARDPUTER_ZERO)
    preferences = Preferences()
    install(preferences)
    try:
        yield preferences
    finally:
        install(Preferences())
        modifier_watch.report_shift(False)
        modifier_watch.report_fn(False)


def _list(*, filterable: bool = True, keys: dict | None = None) -> SelectScreen:
    """A short list, with or without its find."""
    return SelectScreen(
        "Nodes",
        [Choice(title="Alice", value="a"), Choice(title="Bob", value="b")],
        filterable=filterable,
        keys=keys,
    )


# --- what each answer gives -----------------------------------------------------------


def test_the_default_answer_gives_the_navigation_keys_back(prefs: Preferences) -> None:
    """A user who asks for nothing gets ``always``.

    JP used each of the three answers on the handheld and chose this one (2026-11-28). So
    the find is off wherever a page can work without it, and the plain keys navigate there.
    """
    assert barenav.mode() == "always"
    assert barenav.filter_off()
    page = ScrollScreen("body")
    assert barenav.action_for(page, "f") == "up"
    assert barenav.action_for(page, "4") == "f4"


def test_the_fn_answer_is_the_keyboard_that_the_driver_gives(prefs: Preferences) -> None:
    """With ``fn``, nothing is translated, on any screen.

    This is the keyboard that the legends on the keys promise, for a user who wants each
    plain key to stay what it is.
    """
    prefs.set("bare_nav", "fn")
    assert not barenav.filter_off()
    page = ScrollScreen("body")
    assert barenav.action_for(page, "f") is None
    assert barenav.action_for(page, "4") is None


def test_a_page_that_types_nothing_gives_its_keys_to_the_navigation(prefs: Preferences) -> None:
    """With ``unfiltered``, each key of the Fn layer does what its own legend says."""
    prefs.set("bare_nav", "unfiltered")
    page = ScrollScreen("body")
    assert barenav.action_for(page, "f") == "up"
    assert barenav.action_for(page, "x") == "down"
    assert barenav.action_for(page, "z") == "left"
    assert barenav.action_for(page, "c") == "right"
    assert barenav.action_for(page, "k") == "home"
    assert barenav.action_for(page, "l") == "pageup"
    assert barenav.action_for(page, "n") == "end"
    assert barenav.action_for(page, "m") == "pagedown"
    assert [barenav.action_for(page, d) for d in "45678"] == ["f4", "f5", "f6", "f7", "f8"]


def test_the_keys_outside_the_layer_stay_what_they_are(prefs: Preferences) -> None:
    """A key that Fn does not change is not ours to take.

    The digits that are F1-F3, F9, and F10 stay digits: no deck of ours uses those keys,
    and a yes/no picker spends ``0`` and ``1`` on its two answers. The volume and the
    brightness keys of the system stay where they are.
    """
    prefs.set("bare_nav", "unfiltered")
    page = ScrollScreen("body")
    for key in "01239qwasd":
        assert barenav.action_for(page, key) is None, key


def test_a_page_with_a_find_keeps_its_keys_until_the_user_says_otherwise(
    prefs: Preferences,
) -> None:
    """``unfiltered`` takes no key from a page that finds as you type. ``always`` does."""
    rows = _list()
    prefs.set("bare_nav", "unfiltered")
    assert rows.typed is Typed.FILTER
    assert barenav.action_for(rows, "f") is None

    prefs.set("bare_nav", "always")
    assert barenav.filter_off()
    assert rows.typed is Typed.NOTHING
    assert barenav.action_for(rows, "f") == "up"


def test_a_page_that_writes_content_never_gives_its_keys_away(prefs: Preferences) -> None:
    """Not even with ``always``: a chat, a password, a path, or a command line needs them."""

    class _Compose(Screen):
        typed = Typed.TEXT

    page = _Compose()
    for answer in ("unfiltered", "always"):
        prefs.set("bare_nav", answer)
        assert barenav.action_for(page, "f") is None
        assert barenav.action_for(page, "4") is None


def test_a_platform_that_names_no_layer_gets_the_keyboard_it_had(prefs: Preferences) -> None:
    """A value left in ``preferences.toml`` never changes another platform.

    No other keyboard puts the navigation behind a modifier, so no other keyboard has keys
    to give back. A desktop list must keep its find whatever the file says.
    """
    prefs.set("bare_nav", "always")
    rows = _list()
    for platform in (REGULAR, PICOCALC_LYRA):
        set_platform(platform)
        assert barenav.mode() == "fn"
        assert not barenav.filter_off()
        assert rows.typed is Typed.FILTER
        assert barenav.action_for(ScrollScreen("body"), "f") is None


def test_the_platform_spec_alone_says_which_keyboards_have_this_problem() -> None:
    """One field carries the feature: :attr:`meshterm.platforms.Platform.fn_layer`.

    A future handheld whose navigation keys need Fn names its layer in its spec, and adds
    that layer to :data:`meshterm.ui.tui.barenav._LAYERS`. It then gets the feature and the
    row on the Preferences page, and nothing else changes. So the gate of the preference is
    derived from the specs, and each layer that MeshTerm deals belongs to a platform.
    """
    gate = next(s for s in PREFERENCES if s.key == "bare_nav").platforms
    assert gate == frozenset(p.name for p in ALL_PLATFORMS if p.fn_layer)
    assert gate == {"cardputer-zero"}
    assert set(barenav._LAYERS) == {p.fn_layer for p in ALL_PLATFORMS if p.fn_layer}


# --- the keys that a screen named itself ----------------------------------------------


def test_a_key_that_the_screen_named_stays_the_screens_own(prefs: Preferences) -> None:
    """A verb on a bare letter wins over the Fn layer, because the screen advertises it.

    A yes/no dialog answers ``n``, and a list can declare shortcuts of its own. Both are
    keys that the user was told about on that screen, so the navigation does not take
    them.
    """
    prefs.set("bare_nav", "unfiltered")
    confirm = ConfirmScreen("Reboot?")
    assert confirm.claims_key("n") and barenav.action_for(confirm, "n") is None
    assert barenav.action_for(confirm, "f") == "up"

    rows = _list(filterable=False, keys={"m": "mine", "H": "all"})
    assert barenav.action_for(rows, "m") is None
    assert barenav.action_for(rows, "h") is None  # the other case of a declared letter
    assert barenav.action_for(rows, "k") == "home"


# --- Shift ----------------------------------------------------------------------------


def test_shift_gives_the_fine_step_and_the_shift_bank(prefs: Preferences) -> None:
    """The keyboard drops Shift from a character, so the state comes from the watcher.

    A letter also arrives in upper case, which says the same thing. Either one is enough:
    the arrows take their fine step, and the digits take the Shift bank of the lane.
    """
    prefs.set("bare_nav", "unfiltered")
    page = ScrollScreen("body")
    assert barenav.action_for(page, "F") == "shift_up"
    assert barenav.action_for(page, "X") == "shift_down"
    assert barenav.action_for(page, "N") == "end"  # no shifted form, so the plain action

    modifier_watch.report_shift(True)
    try:
        assert barenav.action_for(page, "4") == "f16"
        assert barenav.action_for(page, "8") == "f20"
        assert barenav.action_for(page, "f") == "shift_up"
    finally:
        modifier_watch.report_shift(False)
    assert barenav.action_for(page, "4") == "f4"


# --- the find that goes off -----------------------------------------------------------


def test_a_list_with_no_find_says_so_and_shows_each_row(prefs: Preferences) -> None:
    """``always`` takes the find out of the list, out of its footer, and out of its rows.

    A hint never names a key that does nothing, and a query that was typed before the
    find went off is gone, not waiting to come back with it.
    """
    prefs.set("bare_nav", "fn")
    rows = _list()
    rows.handle("text", "a")
    assert FILTER_ATOM in rows.footer_hint
    assert len(rows._rows()) == 1

    prefs.set("bare_nav", "always")
    assert FILTER_ATOM not in rows.footer_hint
    assert len(rows._rows()) == 2
    rows.handle("text", "a")  # the key no longer reaches the query
    assert len(rows._rows()) == 2
    rows.render_body(40)
    prefs.set("bare_nav", "unfiltered")
    assert len(rows._rows()) == 2  # the old query did not come back with the find


# --- the indicator --------------------------------------------------------------------


def test_the_title_bar_lights_its_live_arrows_while_the_keys_are_live(
    prefs: Preferences,
) -> None:
    """The live scroll arrows take the orange of the F-key chips, and the dim ones do not.

    The first thing that the pair of arrows says is whether the body continues. Thus an
    arrow with nothing in its direction stays faint, and the colour is the second thing
    that the pair says.
    """
    prefs.set("bare_nav", "fn")
    page = ScrollScreen("body")
    assert not barenav.lit(page)
    assert "title.barenav" not in _bar_styles(page, more_below=True)

    prefs.set("bare_nav", "unfiltered")
    assert barenav.lit(page)
    assert _bar_styles(page, more_below=True).count("title.barenav") == 1
    assert _bar_styles(page, more_below=True, more_above=True).count("title.barenav") == 2


def test_the_arrows_light_while_fn_is_held_whatever_the_answer_is(prefs: Preferences) -> None:
    """With ``fn``, the one true moment is while Fn is down, and that is when it shows.

    Fn works with each answer, so the indicator reads the same everywhere: these keys are
    live now. On a page that writes content, which never gives its plain keys away, a held
    Fn still lights the arrows.
    """

    class _Compose(Screen):
        typed = Typed.TEXT

    for answer in ("fn", "unfiltered", "always"):
        prefs.set("bare_nav", answer)
        page = _Compose()
        assert not barenav.lit(page)
        modifier_watch.report_fn(True)
        try:
            assert barenav.lit(page)
        finally:
            modifier_watch.report_fn(False)


def test_no_other_platform_lights_the_arrows(prefs: Preferences) -> None:
    """The indicator belongs to the one keyboard that has an Fn layer to give back."""
    modifier_watch.report_fn(True)
    try:
        for platform in (REGULAR, PICOCALC_LYRA):
            set_platform(platform)
            assert not barenav.lit(ScrollScreen("body"))
    finally:
        modifier_watch.report_fn(False)


def _bar_styles(
    screen: Screen,
    *,
    more_above: bool = False,
    more_below: bool = False,
    active: Screen | None = None,
) -> list:
    """The styles of the spans of the title bar of ``screen``."""
    from meshterm.ui.tui import frame

    bar = frame._title_bar(
        screen, CARDPUTER_ZERO.readable_cols, more_above, more_below, None, active
    )
    return [span.style for span in bar.spans]


def test_the_arrows_follow_the_screen_that_the_keyboard_reaches(prefs: Preferences) -> None:
    """A dialog floats over a page, and the keys go to the dialog. The arrows say so.

    The footer and the F-key lane already read the top screen. The colour of the arrows is
    about the keys, so it reads the same screen. The title and the way out stay the base
    screen's, because they say where the user is.
    """
    prefs.set("bare_nav", "unfiltered")
    rows = _list()  # a list with a find keeps its plain keys
    assert "title.barenav" not in _bar_styles(rows, more_below=True)
    confirm = ConfirmScreen("Reboot?")  # the dialog over it writes nothing
    assert "title.barenav" in _bar_styles(rows, more_below=True, active=confirm)


# --- the one place that translates -----------------------------------------------------


def _session(screen: Screen) -> TuiSession:
    """A session with ``screen`` on its stack, and no application to paint."""
    session = TuiSession.__new__(TuiSession)
    session._stack = [screen]
    session._app = None
    session._watched_esc = None
    return session


def test_a_plain_key_reaches_the_screen_as_the_action_of_its_legend(prefs: Preferences) -> None:
    """The translation happens at the one place where each key press arrives.

    Thus the screen answers an ordinary action, and never knows that a letter was pressed.
    """
    prefs.set("bare_nav", "unfiltered")
    rows = _list(filterable=False)
    session = _session(rows)
    session._dispatch("text", "x")
    assert rows._index == 1
    session._dispatch("text", "f")
    assert rows._index == 0


def test_a_plain_digit_resolves_against_the_lane_of_the_top_screen(prefs: Preferences) -> None:
    """A plain digit is the chip above it, exactly as Fn and that digit are.

    The deck resolves both, so neither can name a slot that the other does not. The pager
    is the last pair of the lane, which is the 7 and the 8 of this keyboard. Thus those
    two digits turn the page of a body that is longer than its viewport, and a digit over
    an empty slot does nothing at all.
    """
    prefs.set("bare_nav", "unfiltered")
    page = ScrollScreen("body" + chr(10) * 60)
    page.note_metrics(60, 10)
    session = _session(page)
    session._dispatch("text", "7")
    assert page.scroll > 0
    session._dispatch("text", "8")
    assert page.scroll == 0
    session._dispatch("text", "4")  # an empty slot of this lane
    assert page.scroll == 0


def test_a_plain_key_of_a_page_that_types_is_still_typed(prefs: Preferences) -> None:
    """A list with a find gets the letter as text, and narrows itself with it."""
    prefs.set("bare_nav", "always")
    rows = _list()
    assert rows.typed is Typed.NOTHING
    prefs.set("bare_nav", "unfiltered")
    session = _session(rows)
    session._dispatch("text", "a")
    assert [choice.title for choice in rows._choices()] == ["Alice"]
