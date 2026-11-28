# SPDX-License-Identifier: Apache-2.0
"""The plain keys of the Cardputer Zero as its navigation keys, where nothing is typed.

On that handheld, each navigation key is on the **Fn layer** of the keypad: Fn and one
more key. Fn+4 to Fn+8 are the F-keys of the lane, Fn+F is up, and Fn+Z, Fn+X, and Fn+C
are left, down, and right. The driver of the keypad makes that layer in the kernel, so
MeshTerm gets a real ``KEY_F4`` or a real arrow, and cannot tell that Fn was held. The
cost is a press of two fingers for each step through a list. A user of the handheld
reported it (2026-11-28), and this module is the answer.

The answer is possible because of what the plain keys do, which is usually nothing. A
page that finds as you type needs each letter and each digit. A list of nodes, a menu, a
node page, or the packet viewer needs none of them. There, the keys of the Fn layer can
do what their own legends promise, with no Fn held. Each screen says which of the three
cases it is (:class:`~meshterm.ui.tui.screen.Typed`), and the preference ``bare_nav``
says how much of this the user wants:

``fn``
    The keyboard as the driver gives it. Each navigation key needs Fn. This is the
    default, because the legends on the keys promise it, and because a plain key that
    navigates is a surprise to a user who did not ask for it.
``unfiltered``
    On a page that does not find as you type, the plain keys navigate.
``always``
    The find goes off wherever a page can work without it, which makes that page one of
    the pages above. A page that must take text (a chat, a password, a path, a command
    line) keeps its keyboard, and the plain keys never navigate there.

**Fn continues to work with each answer.** This module adds a way to the navigation keys.
It takes none away: a held Fn still sends the real keycode, which never reaches this
module at all.

**The title bar says when the plain keys navigate.** Its live scroll arrows take the
orange of the F-key chips (:func:`lit`, drawn by
:func:`~meshterm.ui.tui.frame._title_bar`). That orange is the fill of the chips of this
keyboard, which is the orange that M5 prints the fn key and its F4-F8 legends in. Thus
the two indicators of the platform say one thing in one colour: these keys are live now.
With ``fn``, the arrows take that orange while Fn is held, which says the same thing at
the one time that it is true.

The translation happens in :meth:`~meshterm.ui.tui.session.TuiSession._dispatch`, at the
one place where each key press arrives, before the F-key of the lane resolves. Thus a
plain ``4`` resolves against the lane of the top screen exactly as Fn+4 does, and no
screen knows that anything was translated.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...core.preferences import current as current_preferences
from ...platforms import Platform, on_platform
from ...services import modifier_watch
from .screen import Typed

if TYPE_CHECKING:
    from .screen import Screen

#: The answers of the ``bare_nav`` preference, in the order that the page offers them. The
#: first is the default, and it is the keyboard that the driver gives (refer to the module
#: docstring).
MODES: tuple[str, ...] = ("fn", "unfiltered", "always")

#: The Fn layer of the Cardputer Zero keypad, as the overlay of its driver spells it
#: (``tca8418_m5stack.dtbo``, read on the handheld 2026-11-28) and as the legends on the
#: keys print it: the character that MeshTerm gets from the plain key, and the action that
#: Fn gives on that same key. **The legend of the key is the whole design.** A user who
#: presses Z for left is reading the key, and is not learning a mapping of ours.
#:
#: The digits are the five keys under the display, which are the lane (F4-F8). The other
#: five digits of the Fn layer are F1-F3, F9, and F10, which no deck of ours uses, and
#: which a yes/no picker spends on ``0`` and ``1``. They stay digits.
#:
#: The rest of the Fn layer stays where it is. Fn+Q to Fn+I are the volume, the brightness,
#: and the media keys of the system, and MeshTerm has no business with them. Fn+O and Fn+P
#: are F11 and F12, which no lane uses. Fn+B is Insert, which nothing in MeshTerm answers.
#: Fn+Backspace is Delete, and Backspace itself must keep working on each screen.
_CARDPUTER_ZERO_LAYER: dict[str, str] = {
    "f": "up",
    "x": "down",
    "z": "left",
    "c": "right",
    "k": "home",
    "l": "pageup",
    "n": "end",
    "m": "pagedown",
    "4": "f4",
    "5": "f5",
    "6": "f6",
    "7": "f7",
    "8": "f8",
}

#: What the same key gives while Shift is held: the fine step of an arrow, and the Shift
#: bank of the lane. The keyboard of the handheld sends Shift as a key of its own, and
#: drops it from a character, so the state comes from the watcher that the lane already
#: reads (:func:`meshterm.services.modifier_watch.shift_down`). An action with no shifted
#: form keeps its plain form: Home, End, and the page keys have no Shift of their own.
_SHIFTED: dict[str, str] = {
    "up": "shift_up",
    "down": "shift_down",
    "left": "shift_left",
    "right": "shift_right",
    "f4": "f16",
    "f5": "f17",
    "f6": "f18",
    "f7": "f19",
    "f8": "f20",
}

#: The layers, by the name of the platform whose keyboard has one. A platform that is not
#: here has no Fn layer to give back, and each function of this module is inert there.
_LAYERS: dict[str, dict[str, str]] = {"cardputer-zero": _CARDPUTER_ZERO_LAYER}

#: The layer of the active platform, bound at each platform switch and never asked for per
#: frame (refer to :func:`meshterm.platforms.on_platform`). It is empty on each platform
#: whose keyboard has no such layer, where this module then costs one dictionary read.
_LAYER: dict[str, str] = {}


@on_platform
def _bind(platform: Platform) -> None:
    """Install the Fn layer of ``platform``, or none."""
    global _LAYER
    _LAYER = _LAYERS.get(platform.name, {})


def available() -> bool:
    """Whether the keyboard of the active platform has an Fn layer to give back.

    The Cardputer Zero alone, today. It is the question that the Preferences page answers
    with its own platform gate, and that the acceptance card asks before it draws the
    orange arrows of an indicator that no other platform has (refer to
    :func:`meshterm.ui.specimen.specimen_lines`).
    """
    return bool(_LAYER)


def mode() -> str:
    """The answer of ``bare_nav``, or ``"fn"`` where the keyboard has no Fn layer.

    A platform with no layer always answers ``"fn"``. The preference is offered only on the
    Cardputer Zero, and a value left in ``preferences.toml`` by another machine must never
    turn the find of a desktop list off.
    """
    if not _LAYER:
        return MODES[0]
    value = current_preferences().bare_nav
    return value if value in MODES else MODES[0]


def filter_off() -> bool:
    """Whether a page that can work without its find-as-you-type must turn it off.

    This is the ``always`` answer, and it is the only one that changes what a page does
    with a key that the page would otherwise take. A page asks this question itself (refer
    to :class:`~meshterm.ui.tui.select.SelectScreen` and
    :class:`~meshterm.ui.map_screen.MapScreen`), because only the page knows whether its
    typing is a find or is content.
    """
    return mode() == "always"


def live(screen: Screen | None) -> bool:
    """Whether the plain keys navigate on ``screen`` now.

    One rule covers the two answers that give the keys away: the plain keys navigate where
    they would write **nothing**. The ``always`` answer gets no rule of its own, because
    what it does is turn the find off, and a page with no find is a page where the plain
    keys write nothing (refer to :func:`filter_off`).
    """
    if not _LAYER or screen is None or mode() == "fn":
        return False
    return screen.typed is Typed.NOTHING


def lit(screen: Screen | None) -> bool:
    """Whether the live scroll arrows of the title bar take the orange of the F-key chips.

    The arrows are orange while the navigation keys are live, which is either because the
    page gave its plain keys away (:func:`live`) or because Fn is held. Thus with the
    ``fn`` answer the orange appears only while Fn is down, and on a page that takes text
    it still appears then, because Fn works everywhere.
    """
    return bool(_LAYER) and (live(screen) or modifier_watch.fn_down())


def action_for(screen: Screen | None, data: str) -> str | None:
    """The action that the plain key ``data`` gives on ``screen``, or ``None`` for none.

    ``None`` means that the key press is not translated, and goes on as the text that it
    is. That is the answer for a key outside the layer, for a page that writes something
    with its plain keys, and for a key that the screen named itself
    (:meth:`~meshterm.ui.tui.screen.Screen.claims_key`).

    Args:
        screen: The top screen, which the key press would reach.
        data: The character of the ``text`` action.

    Returns:
        The action name, in the vocabulary of :meth:`~meshterm.ui.tui.screen.Screen.handle`
        and of the F-key lane (``up``, ``pagedown``, ``f4``, ``f16``), or ``None``.
    """
    if len(data) != 1 or not live(screen):
        return None
    plain = _LAYER.get(data.lower())
    if plain is None or screen is None or screen.claims_key(data):
        return None
    if data.isupper() or modifier_watch.shift_down():
        return _SHIFTED.get(plain, plain)
    return plain


__all__ = ["MODES", "action_for", "available", "filter_off", "lit", "live", "mode"]
