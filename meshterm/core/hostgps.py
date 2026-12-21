# SPDX-License-Identifier: Apache-2.0
"""A GPS receiver on this computer, for a companion that has no receiver of its own.

Most MeshCore companions have no GPS. Their location is whatever somebody typed, and it
stays wrong after the user walks away with the radio. A receiver on the **computer** that
runs MeshTerm answers that: MeshTerm reads the receiver, and writes each fix to the
companion as its location (:mod:`meshterm.services.gps`). The radio does not know that
the fix came from outside. It advertises the location as it advertises a location that
the user typed.

**This is not the GPS of a board.** A board whose radio sits on the SPI bus of the host
runs a software node, and that node reads its own receiver, as firmware does
(:class:`meshterm.core.radionode.Gps`). This module is for the other case: the radio is a
companion over USB, Bluetooth, or TCP, and the receiver is a separate part on this
computer. The two never share a receiver. :func:`owned_by_a_node` is the test that keeps
them apart.

**What a receiver is here.** A serial port that sends NMEA 0183 sentences, which is what
each GPS receiver with a UART sends. MeshTerm does not care about the chip. It reads the
port, finds the sentences that carry a valid fix, and ignores everything else. The parser
is :func:`meshterm.core.radionode.nmea_fix`, which the software node uses for its own
receiver. One wire format, one parser. The node must import nothing from MeshTerm, so the
code goes the other way: this module imports the node's parser, and the node stays
self-contained.

**Some receivers need a switch first.** On a handheld, a port that a receiver plugs into
is often dead until the board powers it. M5Stack's Cardputer Zero is the example that
this module was written for. Its side port (the HY2.0-4P port, which M5Stack calls Grove)
has 5 V only after ``grove_5v_out`` goes on, and it carries a UART only while
``grove_fun`` is ``0``. Both are LED-class switches, as the switches of the Cap are
(refer to :attr:`meshterm.core.config.SpiWiring.leds`). MeshTerm sets them when the
receiver starts, and puts them back as they were when it stops. Thus a port that the user
did not ask MeshTerm to power stays unpowered.

**Where a receiver is named.** :data:`BUILTIN_RECEIVERS` holds the receivers that MeshTerm
finds by itself, one for each board whose port is a fact about that board. Each other
machine names its port in ``config.toml``:

.. code-block:: toml

    [gps]
    port = "/dev/ttyUSB0"
    baud = 9600

A named port always wins, because the user knows the hardware of the machine better than
a table does.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .radionode import nmea_fix

_log = logging.getLogger(__name__)

#: Where the kernel shows the LED-class switches of a board. The receivers of
#: :data:`BUILTIN_RECEIVERS` name their switches under this directory, as the wiring of a
#: radio on the SPI bus does.
LEDS = Path("/sys/class/leds")

#: The time that a port gets after MeshTerm powers it, before MeshTerm opens it. A
#: receiver needs its supply to be stable before its UART sends a first byte. The
#: Cardputer Zero's side port is ready well before this time.
POWER_SETTLE_S = 0.3

#: NMEA gives a sentence a maximum of 82 characters. A partial line that is much longer is
#: noise on the wire, and not a sentence that is still on its way. The reader then removes
#: it, and does not make it longer.
_NMEA_MAX = 512

#: How many bytes the reader takes from the port in one read.
_CHUNK = 4096


class HostGpsError(Exception):
    """A receiver did not start, in words that tell the user what to correct."""


@dataclass(frozen=True, slots=True)
class GpsSpec:
    """Where a receiver is, and what MeshTerm must switch on to reach it.

    Attributes:
        port: The serial port of the receiver.
        baud: Its line speed. The NMEA default is 9600. M5Stack's receivers run at
            115200.
        switches: The LED-class switches that the board needs before the port carries a
            receiver, each one ``"name=brightness"``. MeshTerm sets them in this order,
            and puts them back as they were when the receiver stops. Empty for a port
            that is always live, such as a USB receiver.
        name: The name of the port for people, as the log writes it ("side port"). Empty
            for a port that the user named, which needs no name but its path.
        marker: A file that proves that this machine is the board of this receiver. Empty
            for a receiver that MeshTerm never finds by itself.
    """

    port: str
    baud: int = 9600
    switches: tuple[str, ...] = ()
    name: str = ""
    marker: str = ""

    def present(self) -> bool:
        """Whether this machine is the board of this receiver, and the port file is there."""
        if self.marker and not os.path.exists(self.marker):
            return False
        return os.path.exists(self.port)


#: The receivers that MeshTerm finds with no configuration, in search order. MeshTerm uses
#: the first one that is present. A port in ``config.toml`` has priority over all of them.
#:
#: The Cardputer Zero has one HY2.0-4P port on its side, and M5Stack's documents give the
#: facts that this entry carries. Its 5 V comes from ``PYG4_GROVE_EN`` on the board's I/O
#: expander, which the device tree gives to the LED class as ``grove_5v_out``, and it is
#: off at each boot. ``G4`` chooses what the two signal pins are, and the device tree calls
#: it ``grove_fun``: ``0`` is the UART (``G14`` transmit, ``G15`` receive) and ``1`` is
#: I2C. The default is the UART, and MeshTerm states it anyway, because a program that ran
#: before could have asked for I2C. We confirmed all of it on the hardware with M5Stack's
#: Unit GPS v1.1 (an ATGM336H-6N at 115200), which sends NMEA 0183 4.1 on ``/dev/serial0``
#: as soon as the port has power.
#:
#: That UART is also the UART of the 14-pin EXT header, where a Cap goes. Both Cap LoRa
#: revisions carry a receiver of their own on it. So a Cap and a receiver on the side port
#: cannot both run, and the board gives MeshTerm no way to silence the Cap's receiver. The
#: software node of the Cap owns the port in that case, and :func:`owned_by_a_node` is what
#: stops this module from opening it.
BUILTIN_RECEIVERS: tuple[GpsSpec, ...] = (
    GpsSpec(
        port="/dev/serial0",
        baud=115200,
        switches=("grove_5v_out=1", "grove_fun=0"),
        name="side port",
        marker="/sys/class/leds/grove_5v_out",
    ),
)


def builtin_receiver(receivers: Iterable[GpsSpec] = BUILTIN_RECEIVERS) -> GpsSpec | None:
    """The receiver of this board, or ``None`` where this machine is no board that we know.

    Args:
        receivers: The table to search, for the tests.

    Returns:
        The first receiver whose board this machine is.
    """
    for spec in receivers:
        if spec.present():
            return spec
    return None


def owned_by_a_node(port: str, ports: Iterable[str]) -> bool:
    """Whether a software node on this machine reads ``port`` as the receiver of its board.

    A board with its radio on the SPI bus runs a node, and the node reads the receiver of
    that board itself. Two readers on one port each get part of the sentences, so neither
    gets a fix. MeshTerm never opens a port that a node reads.

    The comparison uses the real path of each port, because a wiring names the stable
    alias (``/dev/serial0``) and another place can name the device that the alias points
    to (``/dev/ttyS0``). This is the rule that
    :func:`meshterm.core.spiradio.without_radio_ports` uses for the same reason.

    Args:
        port: The port that this module wants to open.
        ports: The receiver port of each radio that this machine has, empty strings
            included.

    Returns:
        Whether a node has a claim on ``port``.
    """
    if not port:
        return False
    mine = os.path.realpath(port)
    return any(os.path.realpath(other) == mine for other in ports if other)


def set_switches(entries: Iterable[str], root: Path = LEDS) -> list[tuple[Path, str]]:
    """Set each ``name=brightness`` switch, and return what each one held, to put it back.

    A switch that is not there means that this is a different board from the one that the
    receiver was written for. A switch that refuses the write means that the user is not
    in the ``gpio`` group, which the radio of such a board also needs.

    Args:
        entries: The switches to set, each one ``"name=brightness"``.
        root: The directory of the LED class, for the tests.

    Returns:
        The file and the old text of each switch that was set, in the order that they were
        set. Give this list to :func:`restore_switches`.

    Raises:
        HostGpsError: A switch is missing, or this user cannot write to it.
    """
    previous: list[tuple[Path, str]] = []
    for entry in entries:
        name, _, value = entry.partition("=")
        path = root / name / "brightness"
        if not path.exists():
            restore_switches(previous)
            raise HostGpsError(f"{path} does not exist, so this board has no {name} switch")
        try:
            before = path.read_text(encoding="ascii").strip()
            path.write_text(value, encoding="ascii")
        except PermissionError:
            restore_switches(previous)
            raise HostGpsError(
                f"no write permission on {path}: add this user to the gpio group"
            ) from None
        except OSError as exc:
            restore_switches(previous)
            raise HostGpsError(f"{path} did not accept {value}: {exc}") from None
        previous.append((path, before))
    return previous


def restore_switches(previous: Iterable[tuple[Path, str]]) -> None:
    """Put each switch back to the text that it held, in reverse order.

    The function writes back the exact text that it read. A board can report a switch that
    it holds as a number other than the number that MeshTerm wrote (the Cardputer Zero
    reports ``255`` for a switch that MeshTerm set to ``1``). The text that was read is
    always a value that the file accepts, and a computed one may not be.

    A failure here is not reported to the caller. The receiver is already stopped, and
    nothing that the user can do about one switch is worth a message over the stop that
    succeeded. The log keeps it.
    """
    for path, value in reversed(list(previous)):
        try:
            path.write_text(value, encoding="ascii")
        except OSError as exc:
            _log.warning("could not put %s back to %s: %s", path, value, exc)


@dataclass(slots=True)
class GpsReader:
    """An open NMEA receiver on a serial port, which reports each valid fix as it arrives.

    The reader does one thing: it turns the bytes of a port into fixes. It holds no
    policy. It does not decide how often a fix matters, where a fix goes, or whether the
    receiver should run at all. :class:`meshterm.services.gps.GpsService` owns all of
    that.

    Use :meth:`open`, then :meth:`close`. While the reader is open, it reads the port on
    the running event loop and calls ``on_fix`` for each sentence that carries a valid
    position. A receiver that sends no fix (indoors, or before its first fix) calls
    nothing, which is not a failure.

    Attributes:
        port: The serial port of the receiver.
        baud: Its line speed.
        on_fix: What to call with each valid fix, as ``(latitude, longitude)`` in degrees.
        bytes_read: How many bytes the port gave since it opened. ``0`` after some seconds
            means that nothing is plugged into the port.
        sentences: How many lines since it opened had the shape of an NMEA sentence. A
            port that gives bytes but no sentence is almost always a line speed that does
            not match the receiver. The count does not check the checksum, which
            :func:`~meshterm.core.radionode.nmea_fix` does for a line that it turns into a
            fix. It only tells apart NMEA from noise, and noise does not hold the shape.
    """

    port: str
    baud: int
    on_fix: Callable[[tuple[float, float]], None]
    bytes_read: int = field(default=0, init=False)
    sentences: int = field(default=0, init=False)
    _fd: int | None = field(default=None, init=False, repr=False)
    _pending: bytes = field(default=b"", init=False, repr=False)

    @property
    def running(self) -> bool:
        """Whether the port is open and the reader reads it."""
        return self._fd is not None

    def open(self) -> None:
        """Open the port raw at the speed of the receiver, and read it on the running loop.

        Idempotent: a reader that is already open does nothing.

        Raises:
            HostGpsError: This system has no serial ports of this shape (Windows), the
                speed is not one that this system has, or the port is missing, is not
                ours, or is not a serial port.
        """
        if self._fd is not None:
            return
        if sys.platform == "win32":  # no termios: a GPS on this computer is POSIX only
            raise HostGpsError("MeshTerm reads a GPS on this computer on Linux and macOS only")
        import termios
        import tty

        speed = getattr(termios, f"B{self.baud}", None)
        if speed is None:
            raise HostGpsError(f"{self.baud} is not a line speed that this system has")
        try:
            fd = os.open(self.port, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            raise HostGpsError(f"{self.port} did not open: {exc}") from None
        try:
            tty.setraw(fd)
            attrs = termios.tcgetattr(fd)
            attrs[4] = attrs[5] = speed  # the input speed and the output speed
            attrs[2] |= termios.CLOCAL | termios.CREAD
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIFLUSH)
            asyncio.get_running_loop().add_reader(fd, self._readable)
        except termios.error as exc:
            os.close(fd)
            raise HostGpsError(f"{self.port} is not a serial port ({exc})") from None
        except BaseException:
            os.close(fd)
            raise
        self._fd, self._pending = fd, b""
        self.bytes_read = self.sentences = 0  # each open counts what that open received
        _log.info("GPS on %s at %d baud", self.port, self.baud)

    def close(self) -> None:
        """Stop the read and close the port. Idempotent."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            asyncio.get_running_loop().remove_reader(fd)
        except RuntimeError:  # there is no loop to remove it from, and the close is enough
            pass
        os.close(fd)
        _log.info("GPS on %s stopped", self.port)

    def _readable(self) -> None:
        """Read what the port has. A port that fails or hangs up stops, with no retry.

        The service starts the reader again. A reader that stayed open on a port that hung
        up reads as ready forever, and spins the event loop.
        """
        try:
            chunk = os.read(self._fd, _CHUNK)  # type: ignore[arg-type]
        except BlockingIOError:
            return
        except OSError as exc:
            _log.warning("GPS on %s failed: %s", self.port, exc)
            self.close()
            return
        if not chunk:
            _log.warning("GPS on %s hung up", self.port)
            self.close()
            return
        self.feed(chunk)

    def feed(self, chunk: bytes) -> None:
        """Take bytes as they arrive, and report the fix of each complete sentence in them.

        A sentence can arrive in two reads, so the reader keeps the part that has no line
        end yet. A partial line that grows past what NMEA permits is noise, and the reader
        removes it.

        Args:
            chunk: The bytes that the port gave.
        """
        self.bytes_read += len(chunk)
        *lines, self._pending = (self._pending + chunk).split(b"\n")
        if len(self._pending) > _NMEA_MAX:
            self._pending = b""
        for raw in lines:
            line = raw.strip()
            if line.startswith(b"$") and b"*" in line:
                self.sentences += 1
            fix = nmea_fix(line.decode("ascii", "replace"))
            if fix is not None:
                self.on_fix(fix)
