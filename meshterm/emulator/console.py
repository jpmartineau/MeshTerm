# SPDX-License-Identifier: Apache-2.0
"""The Linux console of a handheld, lent to MeshTerm while MeshTerm draws the display itself.

The Cardputer Zero gives an app the whole display, and its launcher takes the display back.
The PicoCalc is different. A Linux console draws its display and reads its keyboard, and a
shell runs on that console. Before MeshTerm draws that display itself, it must ask the
console to stand back. When MeshTerm ends, it must put the console back, in whatever way
it ends. This module does both.

**What MeshTerm takes.**

* *The keyboard* (``EVIOCGRAB``). MeshTerm reads the key events from the event device.
  Without the grab, the console reads them too, and each keyboard key that the user
  presses in MeshTerm is also typed into the shell behind it. The grab belongs to the open
  file. Thus the kernel releases it when the process ends, in any way.
* *The display* (``KDSETMODE`` with ``KD_GRAPHICS``). In graphics mode, the console keeps
  its text but does not draw it, and it does not blank the display. The mode belongs to
  the console and not to the process. Thus a process that stops without a word leaves a
  display that shows its last frame for ever, in front of a shell that the user cannot
  see. This is the reason for the watchdog below. And because the console does not
  blank the display in that time, MeshTerm does, after the time that the console waits
  (:func:`blank_interval`, :meth:`meshterm.emulator.framebuffer.Device._sleep`).

**How MeshTerm gives it back** (:meth:`Console.give_back`). The console draws its text
again, and it gets the text that waited for it (refer to "The text that waits" below).
Then MeshTerm waits until no keyboard key is down, releases the keyboard, and throws away
what was typed in the meantime. The wait is important. The kernel repeats a
held keyboard key to each reader. A user who leaves with a held Esc still holds it at
that moment, and a keyboard that MeshTerm releases too early types that Esc into the
shell again and again.

**Three ways lead to the give-back**, because no keyboard key repairs a display that the
console does not draw:

1. The front end calls it when the TUI ends, also after an error and after SIGTERM.
2. ``atexit`` calls it if the front end did not.
3. A small child process, the *watchdog*, does it for a process that could not: after
   SIGKILL, after a crash of the interpreter, or when the kernel stops MeshTerm because
   the memory is full. The watchdog holds one end of a pipe. When the other end closes,
   MeshTerm is gone, and the watchdog wakes the display and puts the console in text
   mode. It costs 2.4 MB of the 104 MB of the PicoCalc, and its start of 235 ms does not
   delay MeshTerm (measured on the handheld, 2026-12-28).

**The text that waits.** A console in graphics mode still accepts text, but it does not
scroll the copy of the text that it draws from. Thus a line that MeshTerm writes at the
bottom of the console in that time is not there when the console draws again, and a long
error message stays as one mixed line. So for the time that the display is MeshTerm's,
the standard output and the standard error of the process go to a file, if they are this
console. At the give-back, after the console draws again, MeshTerm writes the end of that
file to the console. An output that the user sent to a file or to a pipe does not change.

Only the console of the handheld can do this. ``KDSETMODE`` needs the console as the
controlling terminal of the process (or root). Thus an SSH session cannot take the
display, and :func:`take` refuses it with a sentence that says so. That refusal has a
class of its own (:class:`NotTheConsole`), because it is no fault: MeshTerm asks for the
display at each start on the PicoCalc, and in an SSH session the menu then runs in the
terminal of that session. :func:`problem` asks the same questions and takes nothing, for
a caller that only reports.
"""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from ..services import modifier_watch

try:
    import fcntl
    import termios
except ImportError:  # not Linux. Nothing here can run, and :func:`take` says so.
    fcntl = termios = None  # type: ignore[assignment]

_log = logging.getLogger(__name__)

# linux/kd.h
_KDGETMODE = 0x4B3B
_KDSETMODE = 0x4B3A
_KD_TEXT = 0
_KD_GRAPHICS = 1

#: ``EVIOCGRAB`` (linux/input.h): a non-zero argument takes the keyboard for this open
#: file alone, and zero releases it.
_EVIOCGRAB = (1 << 30) | (4 << 16) | (ord("E") << 8) | 0x90
#: ``EVIOCGKEY`` for a buffer of 96 bytes: one bit for each keyboard key that is down now.
_EVIOCGKEY = (2 << 30) | (96 << 16) | (ord("E") << 8) | 0x18

#: The escape sequence that wakes a blanked console (``console_codes(4)``). The console
#: blanks the display after five minutes with no key press. In graphics mode it cannot
#: wake the display, so MeshTerm wakes it first.
_UNBLANK = b"\x1b[13]"

#: ``FBIOBLANK`` (linux/fb.h), and its argument for a display that is on. The watchdog
#: makes this request for a MeshTerm that stopped while its display slept.
_FBIOBLANK = 0x4611
_FB_BLANK_UNBLANK = 0

#: Where the kernel says after how many seconds a console blanks its display.
_BLANK_INTERVAL = Path("/sys/module/kernel/parameters/consoleblank")

#: The major number of a Linux virtual terminal (``/dev/tty1`` is 4, 1).
_VT_MAJOR = 4

#: The controlling terminal of the process, under the one name that each process has for it.
_TTY = "/dev/tty"

#: The longest wait for the user to let go of each keyboard key, before MeshTerm takes
#: the keyboard and before it releases it. A user who holds Esc to quit lets go when the
#: shell is visible again, and that is well in this time.
KEYS_UP_S = 2.0

#: The longest wait for the watchdog to end, after MeshTerm closes its end of the pipe.
_WATCHDOG_END_S = 1.0

#: The standard output and the standard error of a process.
_OUTPUTS = (1, 2)

#: How much of the text that waited goes to the console at the give-back: its end. The
#: user reads one display of text, and the end of an error message says what failed.
_HELD_MAX = 4096

#: The watchdog: a program of its own, because it must live when MeshTerm does not. It
#: ignores the signals that a shell sends to all the processes of a terminal, and it ends
#: only when the pipe on its standard input closes. Then it wakes the display, which can
#: sleep (refer to :func:`blank_interval`), and it puts the console in text mode. The two
#: steps change nothing if MeshTerm did them itself.
_WATCHDOG = f"""\
import fcntl, os, signal, sys
for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT"):
    signal.signal(getattr(signal, name), signal.SIG_IGN)
tty = int(sys.argv[1])
try:
    while os.read(0, 1):
        pass
except OSError:
    pass
try:
    fcntl.ioctl(os.open(sys.argv[2], os.O_RDWR), {_FBIOBLANK}, {_FB_BLANK_UNBLANK})
except (OSError, IndexError):
    pass
try:
    fcntl.ioctl(tty, {_KDSETMODE}, {_KD_TEXT})
except OSError:
    pass
"""

_NOT_THE_CONSOLE = (
    "this terminal is not the console of the handheld, so there is no display to take "
    "(an SSH session has none)"
)


class NotTheConsole(RuntimeError):
    """This process does not run on the console of the handheld, so it has no display to take.

    It is a refusal of its own class because it is not a fault. A MeshTerm that a user
    starts in an SSH session, or on a desktop that shows the platform of the handheld,
    draws in the terminal that started it, and that is the correct result there. Each
    other refusal of :func:`take` is a handheld that cannot do what it is made to do.
    """


def _ioctl(fd: int, request: int, arg: int | bytearray = 0) -> int:
    """One ``ioctl``. It is a function of this module so that a test can stand in for the kernel."""
    return fcntl.ioctl(fd, request, arg)


def _flush_input(tty: int) -> None:
    """Throw away what the console got from the keyboard and no program read."""
    with contextlib.suppress(OSError, termios.error):
        termios.tcflush(tty, termios.TCIFLUSH)


def _flush_streams() -> None:
    """Write out what Python still keeps for the standard output and the standard error."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(OSError, ValueError, AttributeError):
            stream.flush()


def _console_outputs(vt: int) -> list[int]:
    """Which of the standard output and the standard error write to console ``vt``.

    An output that the user sent to a file or to a pipe is not in the list.
    """
    found = []
    for fd in _OUTPUTS:
        try:
            status = os.fstat(fd)
        except OSError:
            continue
        if not stat.S_ISCHR(status.st_mode):
            continue
        if (os.major(status.st_rdev), os.minor(status.st_rdev)) == (_VT_MAJOR, vt):
            found.append(fd)
    return found


class _HeldOutput:
    """What the process writes for the console while the console does not draw.

    Each output in ``outputs`` goes to one file that waits, so the text keeps its order.
    The change is made on the file descriptor. Thus it also holds the text of a child
    process, and the last words of an interpreter that stops on an error.
    """

    def __init__(self, outputs: Sequence[int]) -> None:
        """Send each output in ``outputs`` to the file that waits.

        Raises:
            OSError: The outputs could not change. They are as they were.
        """
        self._file = tempfile.TemporaryFile(buffering=0)
        self._saved: list[tuple[int, int]] = []
        _flush_streams()
        try:
            for fd in outputs:
                saved = os.dup(fd)
                self._saved.append((fd, saved))
                os.dup2(self._file.fileno(), fd)
        except OSError:
            self._restore()
            self._file.close()
            raise

    def _restore(self) -> None:
        """Point each output at the console again."""
        _flush_streams()
        for fd, saved in self._saved:
            with contextlib.suppress(OSError):
                os.dup2(saved, fd)
            with contextlib.suppress(OSError):
                os.close(saved)
        self._saved.clear()

    def release(self, tty: int) -> None:
        """Point each output at the console again, and write the text that waited to ``tty``."""
        self._restore()
        with contextlib.suppress(OSError, ValueError):
            size = self._file.seek(0, os.SEEK_END)
            self._file.seek(max(0, size - _HELD_MAX))
            text = self._file.read()
            if size > _HELD_MAX:
                # The start is cut. Begin at the first whole line.
                text = text[text.find(b"\n") + 1 :]
            while text:
                text = text[os.write(tty, text) :]
        with contextlib.suppress(OSError):
            self._file.close()


def _controlling_vt() -> int | None:
    """The number of the virtual terminal that controls this process, or ``None``.

    ``/proc/self/stat`` gives the device number of the controlling terminal. A virtual
    terminal has major number 4 and a minor number from 1 to 63. The pseudo-terminal of
    an SSH session has a different major number, and a process with no terminal has 0.
    """
    try:
        stat = Path("/proc/self/stat").read_text()
        # The name of the program is in parentheses and can contain a space. The numbers
        # start after the last parenthesis: state, ppid, pgrp, session, tty_nr.
        number = int(stat.rsplit(")", 1)[1].split()[4])
    except (OSError, ValueError, IndexError):
        return None
    major, minor = (number >> 8) & 0xFFF, (number & 0xFF) | ((number >> 12) & 0xFFF00)
    return minor if major == _VT_MAJOR and 1 <= minor <= 63 else None


def _active_vt() -> int | None:
    """The number of the virtual terminal that the display shows now, or ``None``."""
    try:
        name = Path("/sys/class/tty/tty0/active").read_text().strip()
        return int(name.removeprefix("tty"))
    except (OSError, ValueError):
        return None


def _keys_down(keyboard: int) -> bool:
    """Whether a keyboard key is down now. ``False`` if the keyboard cannot say."""
    state = bytearray(96)
    try:
        _ioctl(keyboard, _EVIOCGKEY, state)
    except OSError:
        return False
    return any(state)


def _wait_for_keys_up(keyboard: int, limit_s: float = KEYS_UP_S) -> None:
    """Wait until no keyboard key is down, for ``limit_s`` seconds at most."""
    end = time.monotonic() + limit_s
    while _keys_down(keyboard) and time.monotonic() < end:
        time.sleep(0.02)


def blank_interval() -> float | None:
    """The seconds with no key press after which a console of this machine blanks its display.

    The PicoCalc starts its kernel with ``consoleblank=300``, which is five minutes. The
    display that MeshTerm draws itself goes dark after the same time, so the two ways to
    run MeshTerm on the handheld stop at the same moment. They do not look the same. A
    console that blanks sends nothing to the display of the PicoCalc, so the display keeps
    its last picture, with its light on, and shows nothing new until a key press
    (measured on the handheld, 2026-12-29).

    Returns:
        The seconds, or ``None`` when a console never blanks its display (the kernel
        says 0), or when the kernel does not say.
    """
    try:
        seconds = int(_BLANK_INTERVAL.read_text().strip())
    except (OSError, ValueError):
        return None
    return float(seconds) if seconds > 0 else None


def _start_watchdog(tty: int, framebuffer: str = "") -> tuple[subprocess.Popen[bytes], int] | None:
    """Start the watchdog for the console at ``tty``, whose display is at ``framebuffer``.

    Returns:
        The process and the end of the pipe that keeps it waiting, or ``None`` if it did
        not start. MeshTerm continues without it, because the two other ways to the
        give-back stay.
    """
    if getattr(sys, "frozen", False):
        # A frozen build has no interpreter to run a second program with.
        return None
    read_end, write_end = os.pipe()
    try:
        process = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", _WATCHDOG, str(tty), framebuffer],
            stdin=read_end,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(tty,),
        )
    except OSError as why:
        os.close(write_end)
        _log.warning("console: the watchdog did not start (%s)", why)
        return None
    finally:
        os.close(read_end)
    return process, write_end


class Console:
    """The console that lent its keyboard, and then its display, to MeshTerm."""

    def __init__(
        self, tty: int, keyboard: int, vt: int | None = None, framebuffer: str = ""
    ) -> None:
        """Keep the two open files: the console, and the keyboard that MeshTerm grabbed.

        ``vt`` is the number of the console. With it, the text that the process writes for
        the console waits while the display is MeshTerm's. ``framebuffer`` is the path of
        the display, which the watchdog wakes for a MeshTerm that stopped while it slept.
        """
        self._tty = tty
        self._keyboard = keyboard
        self._vt = vt
        self._framebuffer = framebuffer
        self._held: _HeldOutput | None = None
        self._lock = threading.Lock()
        self._display_taken = False
        self._given_back = False
        self._watchdog: tuple[subprocess.Popen[bytes], int] | None = None

    @property
    def keyboard(self) -> int:
        """The open file of the keyboard. The key events arrive on this file and on no other."""
        return self._keyboard

    def take_display(self) -> None:
        """Ask the console to stop drawing. The display is MeshTerm's from here.

        Raises:
            RuntimeError: The console refused. It still draws, and nothing changed.
        """
        with self._lock:
            if self._display_taken or self._given_back:
                return
            self._watchdog = _start_watchdog(self._tty, self._framebuffer)
            self._hold_output()
            try:
                os.write(self._tty, _UNBLANK)
                _ioctl(self._tty, _KDSETMODE, _KD_GRAPHICS)
            except OSError as why:
                self._release_output()
                self._stop_watchdog()
                raise RuntimeError(f"the console did not give its display ({why})") from None
            self._display_taken = True

    def give_back(self) -> None:
        """Put the console back as it was: its text on the display, and its keyboard.

        The method is safe to call more than once, and from each way out of MeshTerm.
        Each step continues after an error, because a later step can still help.
        """
        with self._lock:
            if self._given_back:
                return
            self._given_back = True
            if self._display_taken:
                with contextlib.suppress(OSError):
                    _ioctl(self._tty, _KDSETMODE, _KD_TEXT)
            # The console draws again, so now it can show what MeshTerm wrote for it.
            self._release_output()
            # The shell is visible again, and the keyboard is still MeshTerm's. Wait here
            # for the user to let go (refer to the module doc).
            _wait_for_keys_up(self._keyboard)
            with contextlib.suppress(OSError):
                _ioctl(self._keyboard, _EVIOCGRAB, 0)
            _flush_input(self._tty)
            self._stop_watchdog()

    def _hold_output(self) -> None:
        """Keep what the process writes for the console until the console draws again."""
        if self._vt is None:
            return
        try:
            outputs = _console_outputs(self._vt)
            if outputs:
                self._held = _HeldOutput(outputs)
        except OSError as why:
            _log.warning("console: the text for the console does not wait (%s)", why)

    def _release_output(self) -> None:
        """Write the text that waited to the console, which draws again."""
        if self._held is None:
            return
        held, self._held = self._held, None
        held.release(self._tty)

    def _stop_watchdog(self) -> None:
        """Let the watchdog end. It finds the console in text mode, and changes nothing."""
        if self._watchdog is None:
            return
        process, write_end = self._watchdog
        self._watchdog = None
        with contextlib.suppress(OSError):
            os.close(write_end)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(_WATCHDOG_END_S)


def take(keyboard: str, *, framebuffer: str) -> Console:
    """Take the keyboard of the handheld from its console, after each check that can fail.

    The display stays the console's until :meth:`Console.take_display`. Thus the shell
    stays visible while MeshTerm starts, and a start that fails here leaves the display
    as it was.

    Args:
        keyboard: The keyboard, by a part of the name of its input device (``picocalc``).
        framebuffer: The framebuffer of the display, which MeshTerm must be able to write.

    Returns:
        The console, with its keyboard grabbed and its give-back registered with
        ``atexit``.

    Raises:
        RuntimeError: This process cannot take the console. The message is a sentence for
            the user that says why. A :class:`NotTheConsole` is the refusal of a terminal
            that is not the console of the handheld.
    """
    tty, ours, events = _open(keyboard, framebuffer)
    # The console must see the release of each keyboard key that it saw go down. If it
    # did not, it took that key for held until the next press of the same key.
    _wait_for_keys_up(events)
    try:
        _ioctl(events, _EVIOCGRAB, 1)
    except OSError:
        os.close(events)
        os.close(tty)
        raise RuntimeError("another program holds the keyboard now - close it first") from None
    console = Console(tty, events, vt=ours, framebuffer=framebuffer)
    atexit.register(console.give_back)
    return console


def problem(keyboard: str, *, framebuffer: str) -> RuntimeError | None:
    """Why this process cannot take the console of the handheld, if it cannot.

    The function does each check of :func:`take` and takes nothing: the keyboard stays
    the console's, and so does the display. It is the answer for a caller that only
    reports (``meshterm platform``). One thing it cannot know is a keyboard that another
    program holds, because only a grab can find that.

    Args:
        keyboard: The keyboard, by a part of the name of its input device.
        framebuffer: The framebuffer of the display.

    Returns:
        The refusal that :func:`take` would raise, or ``None`` if each check passes.
    """
    try:
        tty, _vt, events = _open(keyboard, framebuffer)
    except RuntimeError as why:
        return why
    os.close(events)
    os.close(tty)
    return None


def _open(keyboard: str, framebuffer: str) -> tuple[int, int, int]:
    """Open the console and the keyboard of the handheld, after each check that can fail.

    Nothing changes here: no grab, and no mode.

    Returns:
        The open console, the number of its virtual terminal, and the open keyboard.

    Raises:
        NotTheConsole: This process does not run on a Linux console that it can command.
        RuntimeError: It does, and something else is in the way. The message is a sentence
            for the user that says what.
    """
    if fcntl is None:
        raise NotTheConsole("only a Linux console can give its display to MeshTerm")
    ours = _controlling_vt()
    if ours is None:
        raise NotTheConsole(_NOT_THE_CONSOLE)
    shown = _active_vt()
    if shown is not None and shown != ours:
        raise RuntimeError(f"the display shows console {shown}, and this is console {ours}")
    try:
        tty = os.open(_TTY, os.O_RDWR | getattr(os, "O_NOCTTY", 0))
    except OSError:
        raise NotTheConsole(_NOT_THE_CONSOLE) from None
    try:
        mode = bytearray(4)
        _ioctl(tty, _KDGETMODE, mode)
        if int.from_bytes(mode, sys.byteorder) != _KD_TEXT:
            raise RuntimeError("another program draws on the display now - close it first")
        # The console is in text mode already, so this changes nothing. It asks the one
        # question that only the kernel can answer: may this process set the mode?
        _ioctl(tty, _KDSETMODE, _KD_TEXT)
    except OSError:
        os.close(tty)
        raise NotTheConsole(_NOT_THE_CONSOLE) from None
    except RuntimeError:
        os.close(tty)
        raise
    if not os.access(framebuffer, os.R_OK | os.W_OK):
        os.close(tty)
        raise RuntimeError(f"cannot write to the display at {framebuffer} (the video group can)")
    path = modifier_watch.find_keyboard(keyboard)
    if path is None:
        os.close(tty)
        raise RuntimeError(f"found no {keyboard} keyboard among the input devices")
    try:
        events = os.open(path, os.O_RDONLY)
    except OSError:
        os.close(tty)
        raise RuntimeError(f"cannot read the keyboard at {path} (the input group can)") from None
    return tty, ours, events
