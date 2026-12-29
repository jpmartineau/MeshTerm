# SPDX-License-Identifier: Apache-2.0
"""Tests for the console guard: what MeshTerm takes from a Linux console, and gives back.

No test here touches a real console. A function of the module stands in for the kernel
(``_ioctl``), and plain files stand in for the terminal, the keyboard, and the display.
The one test that starts the real watchdog runs only where the watchdog can run.
"""

from __future__ import annotations

import os
import signal
import sys
import time

import pytest

from meshterm.emulator import console
from meshterm.emulator import framebuffer as front

_GRAB, _KEYS = console._EVIOCGRAB, console._EVIOCGKEY
_GET, _SET = console._KDGETMODE, console._KDSETMODE


class _Kernel:
    """A stand-in for the kernel: the mode of the console, and the keyboard keys that are down."""

    def __init__(self) -> None:
        self.mode = console._KD_TEXT
        self.calls: list[tuple[str, int]] = []
        #: How many more times ``EVIOCGKEY`` reports a keyboard key as down.
        self.keys_down = 0
        self.refuse: set[int] = set()
        self.grabbed = False

    def ioctl(self, fd: int, request: int, arg=0) -> int:
        if request in self.refuse:
            raise PermissionError(1, "Operation not permitted")
        if request == _GET:
            arg[:] = self.mode.to_bytes(4, sys.byteorder)
            self.calls.append(("mode?", self.mode))
        elif request == _SET:
            self.mode = arg
            self.calls.append(("mode", arg))
        elif request == _GRAB:
            self.grabbed = bool(arg)
            self.calls.append(("grab", arg))
        elif request == _KEYS:
            if self.keys_down:
                self.keys_down -= 1
                arg[0] = 2  # one bit set: a keyboard key is down
            self.calls.append(("keys?", arg[0]))
        return 0


class _Watchdog:
    """A stand-in for the watchdog process."""

    def __init__(self) -> None:
        self.waited = False

    def wait(self, timeout: float) -> int:
        self.waited = True
        return 0


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A handheld made of plain files, with this process on the console that the display shows."""
    kernel = _Kernel()
    tty, keyboard, display = tmp_path / "tty", tmp_path / "event0", tmp_path / "fb0"
    for path in (tty, keyboard, display):
        path.write_bytes(b"")
    watchdogs: list[_Watchdog] = []
    flushed: list[int] = []

    def start_watchdog(fd: int, framebuffer: str = ""):
        watchdogs.append(_Watchdog())
        kernel.calls.append(("watchdog", 1))
        kernel.watched = framebuffer
        return watchdogs[-1], os.pipe()[1]

    monkeypatch.setattr(console, "fcntl", object())  # all its calls go through _ioctl
    monkeypatch.setattr(console, "_ioctl", kernel.ioctl)
    monkeypatch.setattr(console, "_flush_input", lambda fd: kernel.calls.append(("flush", 0)))
    monkeypatch.setattr(console, "_start_watchdog", start_watchdog)
    monkeypatch.setattr(console, "_console_outputs", lambda vt: [])
    monkeypatch.setattr(console, "_controlling_vt", lambda: 1)
    monkeypatch.setattr(console, "_active_vt", lambda: 1)
    monkeypatch.setattr(console, "_TTY", str(tty))
    monkeypatch.setattr(console.modifier_watch, "find_keyboard", lambda name: keyboard)
    monkeypatch.setattr(console.atexit, "register", lambda function: None)
    monkeypatch.setattr(console.time, "sleep", lambda seconds: None)
    kernel.tty, kernel.display, kernel.watchdogs, kernel.flushed = tty, display, watchdogs, flushed
    return kernel


def _take(machine: _Kernel) -> console.Console:
    return console.take("picocalc", framebuffer=str(machine.display))


def test_the_keyboard_is_taken_first_and_the_display_stays_the_consoles(machine) -> None:
    """The start takes the keyboard and nothing else, so a start that fails changes no display.

    The checks come first: the mode of the console, and a mode change that changes nothing,
    which is the question whether this process is permitted to change it. Then the keyboard
    is grabbed. The console still draws.
    """
    _take(machine)
    assert machine.calls == [("mode?", 0), ("mode", 0), ("keys?", 0), ("grab", 1)]
    assert machine.mode == console._KD_TEXT and machine.grabbed
    assert not machine.watchdogs


def test_the_display_is_taken_with_the_watchdog_in_place_and_the_console_awake(machine) -> None:
    """Graphics mode comes last: after the watchdog is there, and after the console woke.

    A console that blanked the display cannot wake it in graphics mode, so the wake-up
    sequence goes out first. The watchdog starts before the mode changes, because from the
    change on, a process that stops leaves a display that no console draws.
    """
    taken = _take(machine)
    del machine.calls[:]
    taken.take_display()
    taken.take_display()  # a second call changes nothing
    assert machine.calls == [("watchdog", 1), ("mode", console._KD_GRAPHICS)]
    assert machine.tty.read_bytes() == b"\x1b[13]"
    assert machine.watched == str(machine.display)  # the watchdog can wake this display


def test_the_display_goes_dark_after_the_time_that_the_kernel_gives_its_consoles(
    tmp_path, monkeypatch
) -> None:
    """The PicoCalc says 300 seconds. A zero is a console that never blanks its display."""
    said = tmp_path / "consoleblank"
    monkeypatch.setattr(console, "_BLANK_INTERVAL", said)
    assert console.blank_interval() is None  # a kernel that does not say
    said.write_text("300\n")
    assert console.blank_interval() == 300.0
    said.write_text("0\n")
    assert console.blank_interval() is None
    said.write_text("soon\n")
    assert console.blank_interval() is None


def test_the_give_back_puts_the_text_back_then_waits_for_the_keys_then_lets_go(machine) -> None:
    """The order of the give-back, and that a second one does nothing.

    The user who quits with a held Esc still holds it when the shell is visible again. The
    kernel repeats a held keyboard key to each reader. Thus the keyboard stays MeshTerm's
    until that key is up, and only then goes back to the console, with its input emptied.
    """
    taken = _take(machine)
    taken.take_display()
    del machine.calls[:]
    machine.keys_down = 3
    taken.give_back()
    assert machine.calls == [
        ("mode", console._KD_TEXT),
        ("keys?", 2),
        ("keys?", 2),
        ("keys?", 2),
        ("keys?", 0),
        ("grab", 0),
        ("flush", 0),
    ]
    assert machine.watchdogs[0].waited
    taken.give_back()
    taken.take_display()  # and a console that was given back is not taken again
    assert len(machine.calls) == 7


def test_a_key_that_stays_down_does_not_hold_the_give_back_for_ever(machine, monkeypatch) -> None:
    """A keyboard key that never comes up ends the wait at its limit, and the keyboard goes back."""
    taken = _take(machine)
    machine.keys_down = 10**9
    clock = iter(range(0, 10**6))
    monkeypatch.setattr(console.time, "monotonic", lambda: next(clock) * 0.25)
    del machine.calls[:]
    taken.give_back()
    asked = [call for call in machine.calls if call[0] == "keys?"]
    assert 2 <= len(asked) <= 10  # two seconds, a quarter of a second for each question
    assert machine.calls[-2:] == [("grab", 0), ("flush", 0)]


def test_a_console_whose_display_was_not_taken_gets_only_its_keyboard_back(machine) -> None:
    """A start that failed before the first frame never set a mode, and sets none at the end."""
    taken = _take(machine)
    del machine.calls[:]
    taken.give_back()
    assert machine.calls == [("keys?", 0), ("grab", 0), ("flush", 0)]


def test_an_ssh_session_is_refused_in_words(machine, monkeypatch) -> None:
    """A terminal that is no console of the handheld has no display to give."""
    monkeypatch.setattr(console, "_controlling_vt", lambda: None)
    with pytest.raises(RuntimeError, match="not the console of the handheld"):
        _take(machine)
    assert machine.calls == []


def test_a_console_that_the_display_does_not_show_is_refused(machine, monkeypatch) -> None:
    """Graphics mode on a console that is not visible leaves the visible one drawing."""
    monkeypatch.setattr(console, "_active_vt", lambda: 2)
    with pytest.raises(RuntimeError, match="shows console 2, and this is console 1"):
        _take(machine)
    assert machine.calls == []


def test_a_display_that_another_program_draws_is_refused(machine) -> None:
    """A console in graphics mode already has a program that draws: a second one is refused."""
    machine.mode = console._KD_GRAPHICS
    with pytest.raises(RuntimeError, match="another program draws"):
        _take(machine)
    assert machine.mode == console._KD_GRAPHICS and not machine.grabbed


def test_a_process_that_cannot_set_the_mode_is_refused_before_it_takes_anything(machine) -> None:
    """The kernel permits the mode change only to the process that the console controls."""
    machine.refuse = {_SET}
    with pytest.raises(RuntimeError, match="not the console of the handheld"):
        _take(machine)
    assert not machine.grabbed


def test_a_keyboard_that_another_program_holds_is_refused(machine) -> None:
    """A grab that the kernel refuses leaves the console as it was."""
    machine.refuse = {_GRAB}
    with pytest.raises(RuntimeError, match="another program holds the keyboard"):
        _take(machine)
    assert machine.mode == console._KD_TEXT


def test_a_machine_with_no_such_keyboard_or_display_is_refused(machine, monkeypatch) -> None:
    """Each thing that the front end needs is checked before the keyboard is taken."""
    with pytest.raises(RuntimeError, match="cannot write to the display"):
        console.take("picocalc", framebuffer=str(machine.display) + "-absent")
    monkeypatch.setattr(console.modifier_watch, "find_keyboard", lambda name: None)
    with pytest.raises(RuntimeError, match="found no picocalc keyboard"):
        _take(machine)
    assert not machine.grabbed


def test_a_terminal_that_is_not_the_console_has_a_refusal_of_its_own(machine, monkeypatch) -> None:
    """An SSH session is no fault of the handheld, and a caller can tell the two apart.

    The own display is the default on the PicoCalc. A start in an SSH session is refused
    each time, and it must not read as a handheld that has a problem.
    """
    monkeypatch.setattr(console, "_controlling_vt", lambda: None)
    with pytest.raises(console.NotTheConsole):
        _take(machine)
    monkeypatch.setattr(console, "_controlling_vt", lambda: 1)
    machine.refuse = {_SET}
    with pytest.raises(console.NotTheConsole):
        _take(machine)
    machine.refuse = set()
    monkeypatch.setattr(console, "fcntl", None)
    with pytest.raises(console.NotTheConsole, match="only a Linux console"):
        _take(machine)
    # A handheld that cannot do what it is made to do is a different refusal.
    monkeypatch.setattr(console, "fcntl", object())
    monkeypatch.setattr(console.modifier_watch, "find_keyboard", lambda name: None)
    with pytest.raises(RuntimeError) as refused:
        _take(machine)
    assert not isinstance(refused.value, console.NotTheConsole)


def test_the_probe_asks_each_question_and_takes_nothing(machine, monkeypatch) -> None:
    """``problem`` gives the refusal of ``take``, and the console keeps all that it has."""
    assert console.problem("picocalc", framebuffer=str(machine.display)) is None
    assert machine.calls == [("mode?", console._KD_TEXT), ("mode", console._KD_TEXT)]
    assert not machine.grabbed and machine.watchdogs == []

    machine.mode = console._KD_GRAPHICS
    why = console.problem("picocalc", framebuffer=str(machine.display))
    assert "another program draws" in str(why) and machine.mode == console._KD_GRAPHICS
    machine.mode = console._KD_TEXT
    monkeypatch.setattr(console, "_controlling_vt", lambda: None)
    why = console.problem("picocalc", framebuffer=str(machine.display))
    assert isinstance(why, console.NotTheConsole)


def test_the_console_refuses_the_display_and_the_watchdog_ends(machine) -> None:
    """A mode change that fails after the checks leaves no watchdog that waits for nothing."""
    taken = _take(machine)
    machine.refuse = {_SET}
    with pytest.raises(RuntimeError, match="did not give its display"):
        taken.take_display()
    assert machine.watchdogs[0].waited and machine.mode == console._KD_TEXT


@pytest.fixture
def output(machine, tmp_path, monkeypatch):
    """A stand-in for the standard output of MeshTerm, which is the console."""
    path = tmp_path / "stdout"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
    monkeypatch.setattr(console, "_console_outputs", lambda vt: [fd])
    yield fd, path
    os.close(fd)


def _console_text(machine: _Kernel) -> bytes:
    """The text that the console got, less the sequence that woke it."""
    return machine.tty.read_bytes().replace(b"\r\n", b"\n").removeprefix(console._UNBLANK)


def test_the_text_for_the_console_waits_until_the_console_draws_again(
    machine, output, monkeypatch
) -> None:
    """A line that MeshTerm writes in graphics mode reaches the console after the give-back.

    A console in graphics mode does not scroll the copy of the text that it draws from.
    On the PicoCalc, the "Goodbye!" of MeshTerm was thus not on the display after the end
    (found on the handheld, 2026-12-28). The text waits in a file. The console gets it
    after the mode is text again, and not before.
    """
    fd, path = output
    taken = _take(machine)
    taken.take_display()
    os.write(fd, b"Goodbye!\n")
    assert path.read_bytes() == b"" and _console_text(machine) == b""
    seen: list[bytes] = []
    kernel = machine.ioctl

    def ioctl(node: int, request: int, arg=0) -> int:
        if request == _SET and arg == console._KD_TEXT:
            seen.append(_console_text(machine))
        return kernel(node, request, arg)

    monkeypatch.setattr(console, "_ioctl", ioctl)
    taken.give_back()
    assert seen == [b""]
    assert _console_text(machine) == b"Goodbye!\n"
    os.write(fd, b"later\n")  # and the output is the console's again
    assert path.read_bytes() == b"later\n"


def test_only_the_end_of_a_long_text_goes_to_the_console(machine, output) -> None:
    """The user reads one display of text, and the end of an error message says what failed."""
    fd, _ = output
    taken = _take(machine)
    taken.take_display()
    lines = [b"line %04d of an error\n" % number for number in range(400)]
    os.write(fd, b"".join(lines))
    taken.give_back()
    text = _console_text(machine)
    assert 0 < len(text) <= console._HELD_MAX
    assert text.startswith(b"line ") and b"".join(lines).endswith(text)


def test_a_display_that_the_console_refused_leaves_the_output_on_the_console(
    machine, output
) -> None:
    """The error message of a start that failed must not wait for a give-back."""
    fd, path = output
    taken = _take(machine)
    machine.refuse = {_SET}
    with pytest.raises(RuntimeError, match="did not give its display"):
        taken.take_display()
    os.write(fd, b"an error\n")
    assert path.read_bytes() == b"an error\n"


def test_an_output_that_is_a_file_or_a_pipe_is_not_the_console(tmp_path, monkeypatch) -> None:
    """Text that the user sent to a file or to a pipe stays there."""
    fd = os.open(tmp_path / "log", os.O_RDWR | os.O_CREAT)
    read_end, write_end = os.pipe()
    monkeypatch.setattr(console, "_OUTPUTS", (fd, write_end, 987654))  # the last is not open
    try:
        assert console._console_outputs(1) == []
    finally:
        for end in (fd, read_end, write_end):
            os.close(end)


@pytest.mark.skipif(not hasattr(os, "major"), reason="this system has no device numbers")
def test_an_output_is_the_console_by_its_device_number(monkeypatch) -> None:
    """The console is a character device with the major number 4 and its own minor number."""
    fd = os.open("/dev/null", os.O_WRONLY)
    device = os.fstat(fd).st_rdev
    monkeypatch.setattr(console, "_OUTPUTS", (fd,))
    monkeypatch.setattr(console, "_VT_MAJOR", os.major(device))
    try:
        assert console._console_outputs(os.minor(device)) == [fd]
        assert console._console_outputs(os.minor(device) + 1) == []
    finally:
        os.close(fd)


def test_the_number_of_the_console_comes_from_the_device_number(tmp_path, monkeypatch) -> None:
    """The controlling terminal is a console when its major number is 4.

    The name of the program is in parentheses and can contain a space and a parenthesis,
    so the numbers are read from the last parenthesis on. The lines are what the PicoCalc
    gave for its console (4, 1) and for an SSH session (136, 0).
    """

    def controlling(stat: str) -> int | None:
        node = tmp_path / "stat"
        node.write_text(stat)
        monkeypatch.setattr(console, "Path", lambda name: node)
        return console._controlling_vt()

    assert controlling("1422 (python3) S 1 1422 1422 1025 1422 4194304 9") == 1
    assert controlling("977 (my (odd) app) S 1 977 977 1026 977 4194304 9") == 2
    assert controlling("2001 (python3) S 1 2001 2001 34816 2001 4194304 9") is None
    assert controlling("2001 (python3) S 1 2001 2001 0 -1 4194304 9") is None
    assert controlling("not a stat line") is None


class _Thread:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    def join(self, timeout: float) -> None:
        self._log.append("the drawer ended")


class _Lent:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    def give_back(self) -> None:
        self._log.append("the console got the display")


def test_the_device_stops_its_drawing_before_the_console_draws_again() -> None:
    """The last band of MeshTerm must not go over the text that the console puts back."""
    import threading

    log: list[str] = []
    device = object.__new__(front.Device)
    device._closing = False
    device._ready = threading.Event()
    device._drawer = _Thread(log)
    device._console = _Lent(log)
    device.close()
    assert device._closing and device._ready.is_set()
    assert log == ["the drawer ended", "the console got the display"]


def test_the_device_reads_a_keyboard_that_the_console_opened_and_does_not_close_it(
    tmp_path,
) -> None:
    """The grab is on one open file, so the reader reads that file and leaves it open."""
    import struct

    path = tmp_path / "event0"
    record = struct.Struct("llHHi")
    path.write_bytes(record.pack(0, 0, 1, 26, 1) + record.pack(0, 0, 1, 26, 0))
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    typed: list[str] = []
    device = object.__new__(front.Device)
    device._closing = False
    device._dark = False
    device._handheld = front.PICOCALC
    device._keyboard = fd
    device._type = typed.append
    try:
        device._read_keys()
        assert typed == ["["]  # the US layout of the PicoCalc, not the Sym layer
        os.fstat(fd)  # still open
    finally:
        os.close(fd)


@pytest.mark.skipif(console.fcntl is None, reason="the watchdog is a Linux program")
def test_the_real_watchdog_waits_for_the_pipe_and_for_no_signal(tmp_path) -> None:
    """The watchdog lives through SIGTERM and SIGHUP, and ends when MeshTerm is gone.

    A plain file is the stand-in for the console. The mode change fails on it, and the
    watchdog ends without an error all the same, as it must on a console that hung up.
    """
    node = tmp_path / "tty"
    node.write_bytes(b"")
    fd = os.open(node, os.O_RDWR)
    try:
        started = console._start_watchdog(fd)
        assert started is not None
        process, write_end = started
        time.sleep(0.5)
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            process.send_signal(number)
        time.sleep(0.2)
        assert process.poll() is None
        os.close(write_end)
        assert process.wait(10) == 0
    finally:
        os.close(fd)
