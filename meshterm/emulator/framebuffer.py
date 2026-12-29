# SPDX-License-Identifier: Apache-2.0
"""On a handheld: pixels to the framebuffer, key events from the keyboard's device file.

MeshTerm draws the display of two handhelds itself, and this module is their front end.
The two differ in three things only, which a :class:`Handheld` records: the size of the
display, how the pixels get to it, and what the keyboard types (a :class:`Layout`). The
rest is the same code.

**The Cardputer Zero.**

The launcher starts an app with the screen for that app only, and tells it where things
are. ``APPLAUNCH_LINUX_FBDEV_DEVICE`` names the framebuffer of the display, and
``APPLAUNCH_LINUX_KEYBOARD_DEVICE`` names its keyboard. The launcher shares the keyboard
and does not grab it. Thus the app reads the key events itself, while the launcher
watches the same stream for a held Esc key (3 s, then SIGTERM to the process group of the
app, and SIGKILL 3 s after that).

This front end obeys that contract. The Esc key goes through
:mod:`~meshterm.services.hold_to_quit`, which shows the hold on the display, where the
launcher does not draw any more. The front end takes the SIGTERM as a quit, because that is
what it is (:func:`~meshterm.services.hold_to_quit.leave_on_sigterm`).

**Written before the hardware was available** (2026-09-30), from the published sources of
M5:

* the framebuffer and keyboard paths, and the Esc policy, from the launcher,
* the key codes, from the keymaps of the keyboard driver, and
* the characters of the Sym layer, from the console keymap of M5
  (``tca8418_keypad_m5stack_keymap.map``).

The key mapping has unit tests. **Run on the handheld since 2026-10-05.** There, the key
codes and the Sym layer agreed with the keyboard and with the installed keymap of M5. We
also found there that the display must get its pixels through a memory mapping
(:class:`Framebuffer`).

The keyboard driver does the Fn layer in the kernel. Thus Fn+4 arrives as a plain
``KEY_F4``, and the arrows arrive as real arrow keys. Shift is a real ``KEY_LEFTSHIFT``
that stays down while the sticky Shift is armed. The Fn key itself also arrives, as the
placeholder code that the keymap puts at its position (:data:`_FN`). Nothing is typed from
it, and the one reader is the indicator of the title bar, which lights the live scroll
arrows while the navigation keys are live (refer to :mod:`meshterm.ui.tui.barenav`). Sym
is the exception. Its layer sends placeholder key codes (``KEY_LEFTBRACE`` for ``!``, …),
and the keymap of M5 gives them their symbols. This module gives them the same symbols,
and it is the only place in MeshTerm that knows them.

**The PicoCalc (Luckfox Lyra).** The handheld has a Linux console, and a shell runs on
it. MeshTerm draws the display itself by default (:func:`picocalc_front_end`), unless
the user keeps the console with the ``own_display`` preference. It takes the keyboard
and the display from that console, and gives them back at the end (:mod:`.console`).
Where it cannot take them, the menu runs in the terminal that started it. We measured
these facts on the handheld, 2026-12-28:

* The display is 320×320 pixels in RGB565, and its ``/dev/fb0`` takes the pixels with a
  ``write``. A memory mapping also gets them there, but 50 ms later
  (:class:`WrittenFramebuffer`).
* The keyboard is a plain keyboard in the US layout. Shift stays down while the user
  types a capital letter or a symbol, and Caps Lock is a key event like each other one.
  The console keymap of the handheld gives each key code the character that
  :data:`PICOCALC_LAYOUT` gives it (read from the console with ``KDGKBENT``).
* The microcontroller of the keyboard changes some chords before the kernel sees them.
  Shift+F1…F5 arrive as F6…F10, Shift+↑ and Shift+↓ as PgUp and PgDn, Shift+Tab as Home,
  and Shift+Del as End. It sends the release of Shift first each time. Thus these keys
  arrive with no Shift, and that is correct: the chord is the name of the key.
* The console makes the display dark after five minutes with no key press, and a console
  that MeshTerm asked to stand back does not. Thus MeshTerm does it itself, after the same
  time (:meth:`Device._sleep`). The request that the console makes (``FBIOBLANK``) sends
  nothing to this display, so MeshTerm paints a black frame first.
"""

from __future__ import annotations

import logging
import mmap
import os
import struct
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Protocol

from ..services import hold_to_quit, modifier_watch
from .font import Font
from .keys import Key, encode
from .raster import Raster, rgb565
from .run import DEFAULT_BG, DEFAULT_FG
from .vt import Terminal

try:
    import fcntl
except ImportError:  # not Linux. No handheld display is there to sleep.
    fcntl = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from .console import Console

_log = logging.getLogger(__name__)

FB_ENV = "APPLAUNCH_LINUX_FBDEV_DEVICE"
KEYBOARD_ENV = "APPLAUNCH_LINUX_KEYBOARD_DEVICE"
#: The keyboard device file in the launcher's own default, when no variable names one.
DEFAULT_KEYBOARD = "/dev/input/by-path/platform-3f804000.i2c-event"
#: The framebuffer of the PicoCalc's display. The handheld has one display.
PICOCALC_FB = "/dev/fb0"

#: The longest wait for the thread that draws to end, when a console waits for the
#: display. A frame is some milliseconds, so the wait is short in practice.
_DRAW_END_S = 1.0

#: ``FBIOBLANK`` (linux/fb.h): the request that puts a display to sleep or wakes it. A
#: Linux console makes the same request when it blanks its display.
_FBIOBLANK = 0x4611
#: The two arguments of that request that MeshTerm uses: the display on, and the display
#: with its power off.
_FB_BLANK_UNBLANK = 0
_FB_BLANK_POWERDOWN = 4

#: ``struct input_event``: timeval, then type, code, and value. The two longs of the
#: timeval have the size of the machine, so the record is 24 bytes on the Cardputer Zero
#: (64-bit) and 16 bytes on the PicoCalc (32-bit).
_EVENT = struct.Struct("llHHi")
_EV_KEY = 0x01

#: ``KEY_ESC``. When it is held, it is the launcher's way out (refer to
#: :mod:`~meshterm.services.hold_to_quit`).
_ESC = 1

# Modifier key codes (linux/input-event-codes.h).
_SHIFT = {42, 54}
_CTRL = {29, 97}
_ALT = {56, 100}

#: ``KEY_DVD``, which is the keycode that the keymap of M5 puts at the position of the Fn
#: key (row 4, column 2 of the keypad, which ``fn-button-code`` also names: read from
#: ``tca8418_m5stack.dtbo`` on the handheld, 2026-11-28). The driver makes the Fn layer
#: itself, so this code says only that the key is down, and nothing is typed from it. The
#: indicator of the title bar is the one reader (refer to
#: :func:`meshterm.services.modifier_watch.report_fn`).
_FN = 389

#: Key codes that are not text, mapped to the names that :mod:`.keys` spells them with.
_NAMED: dict[int, str] = {
    1: "escape",
    14: "backspace",
    15: "tab",
    28: "enter",
    96: "enter",
    102: "home",
    103: "up",
    104: "pageup",
    105: "left",
    106: "right",
    107: "end",
    108: "down",
    109: "pagedown",
    110: "insert",
    111: "delete",
    **{59 + n: f"f{n + 1}" for n in range(10)},  # KEY_F1..KEY_F10
    87: "f11",
    88: "f12",
}

#: The characters of the base layer.
_TEXT: dict[int, str] = {
    **{2 + n: "1234567890"[n] for n in range(10)},
    **{16 + n: "qwertyuiop"[n] for n in range(10)},
    **{30 + n: "asdfghjkl"[n] for n in range(9)},
    **{44 + n: "zxcvbnm"[n] for n in range(7)},
    57: " ",
}

#: The placeholder codes of the Sym layer, and the characters that the console keymap of
#: M5 gives them.
_SYM: dict[int, str] = {
    26: "!", 27: "@", 39: "#", 40: "$", 41: "%", 43: "^", 51: "&", 52: "*",
    53: "(", 94: ")", 55: "~", 69: "`", 70: "_", 71: "-", 72: "+", 73: "=",
    74: "[", 75: "]", 76: "{", 77: "}", 79: ";", 80: ":", 81: "'", 82: '"',
    83: "<", 85: ">", 86: "\\", 89: "|", 90: ",", 91: ".", 92: "/", 93: "?",
}  # fmt: skip

#: The symbol keys of a keyboard in the US layout: what each one types alone, and what it
#: types with Shift.
_US_SYMBOLS: dict[int, tuple[str, str]] = {
    2: ("1", "!"), 3: ("2", "@"), 4: ("3", "#"), 5: ("4", "$"), 6: ("5", "%"),
    7: ("6", "^"), 8: ("7", "&"), 9: ("8", "*"), 10: ("9", "("), 11: ("0", ")"),
    12: ("-", "_"), 13: ("=", "+"), 26: ("[", "{"), 27: ("]", "}"), 39: (";", ":"),
    40: ("'", '"'), 41: ("`", "~"), 43: ("\\", "|"), 51: (",", "<"), 52: (".", ">"),
    53: ("/", "?"),
}  # fmt: skip

#: ``KEY_CAPSLOCK``.
_CAPS_LOCK = 58


@dataclass(frozen=True)
class Layout:
    """What the keyboard of one handheld types.

    Attributes:
        named: The key codes that are not text, mapped to the names that :mod:`.keys`
            spells them with.
        text: The character that each other key code types with no modifier.
        shifted: The character that a key code types while Shift is held, where that
            character is not the capital of its letter. Empty for a keyboard that sends
            a key code of its own for each symbol.
        fn: The key code of the Fn key, or ``None`` for a keyboard that reports none.
        caps_lock: The key code of Caps Lock, or ``None`` for a keyboard that has none.
            A console keeps the state of Caps Lock for its keyboard. MeshTerm reads the
            key events itself, so it keeps that state itself.
    """

    named: Mapping[int, str]
    text: Mapping[int, str]
    shifted: Mapping[int, str] = field(default_factory=dict)
    fn: int | None = None
    caps_lock: int | None = None


#: The keyboard of the Cardputer Zero. Its Sym layer sends a key code for each symbol.
CARDPUTER_LAYOUT = Layout(named=_NAMED, text={**_TEXT, **_SYM}, fn=_FN)

#: The keyboard of the PicoCalc: the same key codes, in the US layout, with a Caps Lock.
PICOCALC_LAYOUT = Layout(
    named=_NAMED,
    text={**_TEXT, **{code: plain for code, (plain, _) in _US_SYMBOLS.items()}},
    shifted={code: shifted for code, (_, shifted) in _US_SYMBOLS.items()},
    caps_lock=_CAPS_LOCK,
)


class KeyState:
    """Changes keyboard events into :class:`~.keys.Key` presses, and tracks the modifiers."""

    def __init__(self, layout: Layout = CARDPUTER_LAYOUT) -> None:
        """Start with no modifier held, on the keyboard that ``layout`` describes."""
        self._layout = layout
        self._held: set[int] = set()
        self._caps = False

    @property
    def shift(self) -> bool:
        """Whether a Shift key is held or armed. The driver reports the two in the same way."""
        return bool(self._held & _SHIFT)

    @property
    def fn(self) -> bool:
        """Whether the Fn key is held (refer to :data:`_FN`)."""
        return self._layout.fn in self._held

    def event(self, code: int, value: int) -> Key | None:
        """The key press that one ``EV_KEY`` event makes (``value`` 1 down, 2 repeat, 0 up)."""
        layout = self._layout
        if code in _SHIFT | _CTRL | _ALT or code == layout.fn:
            if value:
                self._held.add(code)
            else:
                self._held.discard(code)
            return None
        if code == layout.caps_lock:
            if value == 1:  # the press alone: a repeat of the held key changes nothing
                self._caps = not self._caps
            return None
        if value == 0:
            return None
        shift = self.shift
        ctrl = bool(self._held & _CTRL)
        alt = bool(self._held & _ALT)
        name = layout.named.get(code)
        if name is not None:
            return Key(name=name, shift=shift, ctrl=ctrl, alt=alt)
        text = layout.text.get(code)
        if text is None:
            return None  # Sym itself, media keys, brightness, Pause: nothing to type
        if text.isalpha():
            # Caps Lock turns Shift over for a letter, as it does on a console.
            if shift != self._caps:
                text = text.upper()
        elif shift:
            text = layout.shifted.get(code, text)
        return Key(text=text, ctrl=ctrl, alt=alt)


class Pixels(Protocol):
    """Where the pixels of a display go: one of the two classes below."""

    def write(self, pixels: bytes | bytearray, row_bytes: int, first: int, last: int) -> None:
        """Write pixel rows ``first`` to ``last`` (exclusive) of a ``row_bytes``-wide image."""

    def power(self, on: bool) -> bool:
        """Ask the driver to wake the display (``True``) or to put it to sleep.

        Returns:
            Whether the driver did it.
        """

    def close(self) -> None:
        """Let the framebuffer go."""


def _set_power(fd: int, on: bool) -> bool:
    """Ask the driver of the framebuffer ``fd`` for a display that is on, or that sleeps.

    Returns:
        Whether the driver did it. A driver that cannot gives an error, and so does a
        machine that is not Linux.
    """
    if fcntl is None:
        return False
    try:
        fcntl.ioctl(fd, _FBIOBLANK, _FB_BLANK_UNBLANK if on else _FB_BLANK_POWERDOWN)
    except OSError:
        return False
    return True


def _sysfs(path: str, name: str) -> str | None:
    """What sysfs says about ``name`` for the framebuffer at ``path``, or ``None``."""
    node = Path("/sys/class/graphics") / Path(path).name / name
    try:
        return node.read_text().strip()
    except OSError:
        return None


class Framebuffer:
    """The Cardputer Zero's framebuffer, written a band of pixel rows at a time through a mapping.

    **Through a memory mapping, never ``write()``.** The display has a DRM driver
    (``panel-mipi-dbi``), and its ``/dev/fb0`` is the fbdev emulation of the kernel. That
    is a buffer that the kernel copies to the display only where it knows that something
    changed. What the kernel watches is the memory mapping. A write through the mapping
    causes a page fault, and the kernel sends that page at the next update of the display.

    Bytes from ``pwrite`` go into the same buffer, and a read of ``/dev/fb0`` shows them.
    But they never get to the display. On the handheld, MeshTerm ran while the loading
    screen of the launcher stayed visible over it, and the user quit a splash that they
    could not see. The apps of M5 also draw through the memory mapping (LVGL's
    ``lv_linux_fbdev``). We found this on the hardware, 2026-10-05.
    """

    def __init__(self, path: str, *, width: int, height: int) -> None:
        """Open and map the framebuffer at ``path``, for a ``width`` × ``height`` display."""
        self.path = path
        self._fd = os.open(path, os.O_RDWR)
        stride = self._sysfs("stride")
        self.stride = int(stride) if stride else width * 2
        self.width = width
        self.height = height
        self._map = mmap.mmap(
            self._fd,
            self.stride * height,
            mmap.MAP_SHARED,  # type: ignore[attr-defined]  # Linux only, as is the display
            mmap.PROT_READ | mmap.PROT_WRITE,  # type: ignore[attr-defined]
        )

    def _sysfs(self, name: str) -> str | None:
        return _sysfs(self.path, name)

    def write(self, pixels: bytes | bytearray, row_bytes: int, first: int, last: int) -> None:
        """Write pixel rows ``first`` to ``last`` (exclusive) of a ``row_bytes``-wide image."""
        view = memoryview(pixels)
        for y in range(first, min(last, self.height)):
            start = y * self.stride
            self._map[start : start + row_bytes] = view[y * row_bytes : (y + 1) * row_bytes]

    def power(self, on: bool) -> bool:
        """Ask the driver to wake the display (``True``) or to put it to sleep."""
        return _set_power(self._fd, on)

    def close(self) -> None:
        """Unmap and close the framebuffer."""
        self._map.close()
        os.close(self._fd)


class WrittenFramebuffer:
    """The PicoCalc's framebuffer, written a band of pixel rows at a time with ``write``.

    **With ``write``, not through a memory mapping.** This is the opposite of the
    Cardputer Zero, and for the same reason: each display must be told that its pixels
    changed. The driver of this display sends a band to the display when a ``write`` to
    ``/dev/fb0`` ends. It also watches a memory mapping, but it collects the changes of
    the mapping for 50 ms before it sends them. A key press that waits 50 ms more for
    each frame is a slow key press. We measured both on the handheld, 2026-12-28.
    """

    def __init__(self, path: str, *, width: int, height: int) -> None:
        """Open the framebuffer at ``path``, for a ``width`` × ``height`` display in RGB565.

        Raises:
            RuntimeError: The framebuffer is not 16 bits a pixel. MeshTerm has the
                pixels of no other format, and the wrong format draws noise.
        """
        depth = _sysfs(path, "bits_per_pixel")
        if depth and depth != "16":
            raise RuntimeError(f"{path} has {depth} bits a pixel, and MeshTerm draws 16")
        self.path = path
        stride = _sysfs(path, "stride")
        self.stride = int(stride) if stride else width * 2
        self.width = width
        self.height = height
        self._file: BinaryIO = open(path, "r+b", buffering=0)

    def write(self, pixels: bytes | bytearray, row_bytes: int, first: int, last: int) -> None:
        """Write pixel rows ``first`` to ``last`` (exclusive) of a ``row_bytes``-wide image.

        A band goes out in one ``write`` where the rows of the image are as wide as the
        rows of the framebuffer, because the display then gets the band in one piece.
        """
        view = memoryview(pixels)
        last = min(last, self.height)
        if first >= last:
            return
        if row_bytes == self.stride:
            self._put(first * self.stride, view[first * row_bytes : last * row_bytes])
            return
        for y in range(first, last):
            self._put(y * self.stride, view[y * row_bytes : (y + 1) * row_bytes])

    def _put(self, offset: int, data: memoryview) -> None:
        self._file.seek(offset)
        while data:
            # An unbuffered file can take less than it was given. Continue with the rest.
            data = data[self._file.write(data) or len(data) :]

    def power(self, on: bool) -> bool:
        """Ask the driver to wake the display (``True``) or to put it to sleep."""
        return _set_power(self._file.fileno(), on)

    def close(self) -> None:
        """Close the framebuffer."""
        self._file.close()


@dataclass(frozen=True)
class Handheld:
    """What this front end must know of one handheld.

    Attributes:
        name: A short name for the threads and for the log (``cardputer``).
        size: The size of the display in pixels, ``(width, height)``.
        layout: What the keyboard types.
        written: Whether the pixels go to the display with ``write``
            (:class:`WrittenFramebuffer`) and not through a memory mapping
            (:class:`Framebuffer`).
    """

    name: str
    size: tuple[int, int]
    layout: Layout
    written: bool = False

    def open(self, path: str) -> Pixels:
        """Open the framebuffer of this handheld at ``path``, in the way that its display needs."""
        width, height = self.size
        opener = WrittenFramebuffer if self.written else Framebuffer
        return opener(path, width=width, height=height)


#: M5Stack's Cardputer Zero.
CARDPUTER = Handheld(name="cardputer", size=(320, 170), layout=CARDPUTER_LAYOUT)

#: ClockworkPi's PicoCalc with a Luckfox Lyra core.
PICOCALC = Handheld(name="picocalc", size=(320, 320), layout=PICOCALC_LAYOUT, written=True)


class Device:
    """The front end on the handheld: a framebuffer writer and a keyboard reader."""

    def __init__(
        self,
        terminal: Terminal,
        lock: threading.Lock,
        type_text: Callable[[str], None],
        *,
        font: Font,
        framebuffer: str,
        keyboard: str | int,
        handheld: Handheld = CARDPUTER,
        console: Console | None = None,
        blank_after: float | None = None,
    ) -> None:
        """Open the framebuffer, then start two threads: one draws, one reads the keyboard.

        Args:
            terminal: The grid that the TUI writes to.
            lock: The lock that guards ``terminal``.
            type_text: Types into the TUI.
            font: The cell font.
            framebuffer: The path of the framebuffer of the display.
            keyboard: The event device of the keyboard: its path, or an open file
                descriptor that stays the caller's to close.
            handheld: Which handheld this is.
            console: The Linux console that draws this display when MeshTerm does
                not, if there is one. The device takes the display from it here,
                and gives it back in :meth:`close`.
            blank_after: The seconds with no key press after which the display goes
                dark, as the console of the handheld makes it dark. ``None`` is for a
                display that something else makes dark, or that stays on.
        """
        self._lock = lock
        self._type = type_text
        self._handheld = handheld
        width, height = handheld.size
        self._raster = Raster(
            terminal,
            font,
            pack=rgb565,
            default_fg=DEFAULT_FG,
            default_bg=DEFAULT_BG,
            width=width,
            height=height,
        )
        self._fb = handheld.open(framebuffer)
        self._console = console
        if console is not None:
            console.take_display()
        self._keyboard = keyboard
        self._ready = threading.Event()
        self._closing = False
        self._blank_after = blank_after
        self._last_key = time.monotonic()
        self._dark = False
        # The grid does not fill the display. A thin margin stays around it, and no row
        # of the grid ever draws there. Thus the first frame goes out whole. If it did
        # not, the margin kept what was on the display before MeshTerm: a line of the
        # console, or of the loading screen of the launcher.
        self._whole = True
        name = handheld.name
        self._drawer = threading.Thread(target=self._draw, name=f"{name}-fb", daemon=True)
        self._drawer.start()
        threading.Thread(target=self._read_keys, name=f"{name}-keys", daemon=True).start()

    def frame_ready(self) -> None:
        """Wake the thread that draws: a frame is complete."""
        self._ready.set()

    def close(self) -> None:
        """Stop both threads, and give the display back to the console that had it."""
        self._closing = True
        self._ready.set()
        if self._console is not None:
            # The console draws its text again when it gets the display back. The
            # thread that draws must be done before that, or its last band goes
            # over that text.
            self._drawer.join(_DRAW_END_S)
            self._console.give_back()

    def _draw(self) -> None:
        while not self._closing:
            self._ready.wait(self._until_dark())
            self._ready.clear()
            if self._closing:
                break
            self._turn()
        if self._dark:
            # The console gets a display that is on. A display that sleeps shows
            # nothing of what the console draws on it.
            self._fb.power(True)
        self._fb.close()

    def _until_dark(self) -> float | None:
        """The seconds until the display must go dark, or ``None`` if nothing is due."""
        if self._blank_after is None or self._dark:
            return None
        return max(0.0, self._blank_after - (time.monotonic() - self._last_key))

    def _turn(self) -> None:
        """Do what the display needs now: go dark, wake, or paint a frame.

        While the display is dark, a frame is not painted. The terminal keeps the rows
        that changed, and the frame that follows the next key press has all of them.
        """
        if self._blank_after is not None:
            if time.monotonic() - self._last_key >= self._blank_after:
                if not self._dark:
                    self._sleep()
                return
            if self._dark:
                self._wake()
        self._paint()

    def _sleep(self) -> None:
        """Make the display dark: nobody pressed a key for the time of the console.

        A console of the PicoCalc blanks its display after five minutes. In graphics
        mode it does not, so MeshTerm does. The black frame goes out first, because the
        request to sleep sends nothing to the display of the PicoCalc: the display then
        kept the last frame, at full light (measured on the handheld, 2026-12-28). With
        the black frame, a driver that does nothing still gives a dark display. The
        light of the display stays on, because only root can switch it.
        """
        raster = self._raster
        self._fb.write(bytes(len(raster.pixels)), raster.stride, 0, raster.height)
        self._fb.power(False)
        self._dark = True

    def _wake(self) -> None:
        """Put the display on again. The frame that follows goes out whole."""
        self._fb.power(True)
        self._dark = False
        self._whole = True

    def _paint(self) -> None:
        """Send the rows that changed to the display (all the rows, for the first frame).

        The rows go out from the pixels of the painter, with no copy of the frame. The
        lock guards the terminal, which the TUI writes to from its own thread. Only this
        thread draws into the pixels, so they stay the same after the lock is free. A
        copy of the frame for each paint cost approximately 1 ms on a PicoCalc, also for
        a change to one row (measured on the handheld, 2026-12-28).
        """
        raster = self._raster
        with self._lock:
            bands = raster.update()
        if self._whole:
            bands, self._whole = [(0, raster.height)], False
        for first, last in bands:
            self._fb.write(raster.pixels, raster.stride, first, last)

    def _read_keys(self) -> None:
        state = KeyState(self._handheld.layout)
        esc = hold_to_quit.EscKey(self._type)
        # An open file descriptor is the caller's (a console grabbed the keyboard
        # on it), so this thread does not close it.
        ours = isinstance(self._keyboard, str)
        with open(self._keyboard, "rb", buffering=0, closefd=ours) as stream:
            while not self._closing:
                data = stream.read(_EVENT.size)
                if self._closing:
                    # The TUI ended while this thread waited for a key. Nothing is left
                    # to type into.
                    break
                if len(data) < _EVENT.size:
                    # The device file ended. The driver let the keypad go, or the keypad
                    # went away. No key event can arrive after this, and the app keeps
                    # running without a keyboard, which looks exactly like a freeze. Thus
                    # leave a record: it is the only sign that the reader stopped.
                    _log.warning(
                        "%s keyboard: %s ended after %d of %d bytes, no key can arrive now",
                        self._handheld.name,
                        self._keyboard,
                        len(data),
                        _EVENT.size,
                    )
                    break
                _, _, kind, code, value = _EVENT.unpack(data)
                if kind != _EV_KEY:
                    continue
                self._last_key = time.monotonic()
                if self._dark:
                    # The key press that wakes the display also goes to the TUI, as
                    # it does on the console of the handheld.
                    self._ready.set()
                if code == _ESC:
                    # Down and its repeats are one hold. A tap is typed when it comes up.
                    if value:
                        esc.down()
                    else:
                        esc.up()
                    continue
                was_shifted, was_fn = state.shift, state.fn
                key = state.event(code, value)
                if state.shift != was_shifted:
                    modifier_watch.report_shift(state.shift)
                if state.fn != was_fn:
                    modifier_watch.report_fn(state.fn)
                if key is not None:
                    sequence = encode(key)
                    if sequence:
                        esc.before()
                        self._type(sequence)


def front_end():
    """The Cardputer Zero as a :data:`~.run.FrontEndFactory`, from the launcher's environment."""
    from .font import find_font

    font = find_font()
    framebuffer = os.environ.get(FB_ENV) or "/dev/fb0"
    keyboard = os.environ.get(KEYBOARD_ENV) or DEFAULT_KEYBOARD
    # From here, not only from the CLI: the launcher's SIGTERM can arrive while MeshTerm
    # still imports its modules. Then MeshTerm must stop as an interrupt, not unhandled.
    hold_to_quit.leave_on_sigterm()

    def build(terminal: Terminal, lock: threading.Lock, type_text: Callable[[str], None]):
        return Device(
            terminal, lock, type_text, font=font, framebuffer=framebuffer, keyboard=keyboard
        )

    return build


def picocalc_front_end():
    """The PicoCalc as a :data:`~.run.FrontEndFactory`, with its console asked to stand back.

    The keyboard is taken here, and the display only when the front end is built
    (:mod:`.console`). Thus the shell stays visible while MeshTerm starts, and each key
    press of that time waits for MeshTerm instead of going to the shell.

    The order of the checks is the order of their cost. The file of the font is one
    question to the file system. The console refuses a terminal that is not the console
    of the handheld (an SSH session) at once. Only then does MeshTerm read the font,
    which costs 0.64 s on the PicoCalc. Thus a start that cannot get the display, and
    that continues in its terminal, loses almost no time here.

    Raises:
        FileNotFoundError: The font of the emulator is not installed.
        RuntimeError: This process cannot take the console. The message says why. A
            :class:`~.console.NotTheConsole` is a terminal that is not that console.
    """
    from ..platforms import PICOCALC_LYRA
    from . import console
    from .font import find_font, installed_font

    installed_font()
    taken = console.take(PICOCALC_LYRA.modifier_watch, framebuffer=PICOCALC_FB)
    try:
        font = find_font()
    except (OSError, ValueError) as why:
        # The keyboard is MeshTerm's already. A font file that MeshTerm cannot read must
        # not leave the shell with no keyboard.
        taken.give_back()
        raise RuntimeError(f"cannot read the font of the emulator ({why})") from why
    hold_to_quit.leave_on_sigterm()

    def build(terminal: Terminal, lock: threading.Lock, type_text: Callable[[str], None]):
        return Device(
            terminal,
            lock,
            type_text,
            font=font,
            framebuffer=PICOCALC_FB,
            keyboard=taken.keyboard,
            handheld=PICOCALC,
            console=taken,
            blank_after=console.blank_interval(),
        )

    return build


def picocalc_problem() -> Exception | None:
    """Why MeshTerm cannot draw the display of the PicoCalc from this process, if it cannot.

    It asks each question of :func:`picocalc_front_end` and takes nothing, for a caller
    that only reports (``meshterm platform``).

    Returns:
        The refusal that :func:`picocalc_front_end` would raise, or ``None``.
    """
    from ..platforms import PICOCALC_LYRA
    from . import console
    from .font import installed_font

    try:
        installed_font()
    except FileNotFoundError as why:
        return why
    return console.problem(PICOCALC_LYRA.modifier_watch, framebuffer=PICOCALC_FB)
