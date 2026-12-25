# SPDX-License-Identifier: Apache-2.0
"""Set the location of the companion from a GPS receiver that is attached to this computer.

Most MeshCore companions have no GPS. Their location is whatever somebody typed on Device
config, and it is wrong as soon as the user carries the radio somewhere else. This service
corrects that for the case where the **computer** has a receiver and the radio does not.
It reads the receiver, and writes each fix to the radio as its location. The radio
advertises that location as it advertises one that the user typed, so each other node on
the mesh sees the user move.

The **Set location from a GPS** preference turns the service on, and it is off until the
user asks. MeshTerm never reads the hardware of a machine, and never writes to a radio,
because a feature exists. On a handheld the preference also powers a port, which is a
choice that belongs to the owner of the board.

**What the service writes, and how often.** A fix arrives approximately each second, and
the service writes almost none of them. Two preferences hold it back:

- **GPS interval** is the shortest time between two writes. Each write is a command to a
  companion over USB or Bluetooth, and a walking user does not move far in a minute.
- **GPS move** is how far the node must move before a write at all. A receiver that sits
  on a desk still reports a position that moves by some metres, because each fix carries
  noise. Without this floor, a radio that never moves takes a write at each interval
  forever.

The first fix after the service starts, and the first fix after each connection, is
always written, whatever the two preferences say. It is the fix that corrects a location
that the user typed last week.

**The service writes only the location.** It does not touch the clock of the radio
(:mod:`meshterm.services.clock_sync` does that), and it does not decide whether an advert
carries the location. That is the **Share location** setting of the radio itself. With
that setting off, a fix still moves the node on MeshTerm's own map, and nobody else sees
where the user is.

**One receiver, one reader.** A board whose radio is on the SPI bus runs a software node,
and that node reads the receiver of its own board
(:class:`meshterm.core.radionode.Gps`). On M5Stack's Cardputer Zero the two receivers are
on one UART, because the side port and the header where a Cap goes share it. So the
service never opens a port that a node reads. It says so one time in the log, and stays
idle.

The question is about **the connection that exists now**, and not about the boards that
this machine could have (:func:`~meshterm.core.spiradio.node_gps_port`). That difference
is the whole point on a handheld. A Cardputer Zero reports its Cap LoRa slot as present
whatever is plugged into it, because a slot is a fact about the board. So a test against
the board table said that the side port was always taken, also with no Cap powered and a
Bluetooth companion connected, which is the one case the side port exists for.
:meth:`GpsService.on_connected` gives the port back the moment a node that reads it
connects, so the two never read it together.

One reader that the service cannot see is the standalone ``meshterm-spi-bridge``. It holds
a radio all the time, in a process of its own, and the user reaches it over TCP. The
service cannot tell such a connection from any other network companion. A machine that
runs the bridge on a board with a receiver must not also point this service at that
board's GPS port.

**Nothing here blocks the screen.** The service reconciles in its own task: each pass asks
whether the receiver should be open, opens or closes it, and writes a fix that is due. A
receiver that is unplugged closes itself, and the next pass opens it again when it comes
back. A failure goes to the log, never to the screen.
"""

from __future__ import annotations

import asyncio
import sys
import time
from typing import TYPE_CHECKING

from ..core.geo import haversine_km, usable_fix
from ..core.hostgps import (
    POWER_SETTLE_S,
    GpsReader,
    GpsSpec,
    HostGpsError,
    builtin_receiver,
    owned_by_a_node,
    restore_switches,
    set_switches,
)
from ..core.spiradio import node_gps_port

if TYPE_CHECKING:
    from pathlib import Path

    from ..context import AppContext
    from ..core.connection import Device

#: How often the service looks at its own state: the preference, the port, and a fix that
#: is due. The pass is a few comparisons and at most one device command, so it is cheap.
#: Five seconds is short enough that the Preferences page feels immediate, and long enough
#: that a port which refuses to open does not fill the log.
RECONCILE_S = 5.0

#: How long the service waits before it tries a port that failed to open again. A port
#: fails because the receiver is not plugged in, or because this user cannot reach it.
#: Neither changes in five seconds, and the log gets one line for each try.
RETRY_S = 60.0

#: How long a port that opened gets to prove that a receiver is on it, before the service
#: says in the log what it got. A receiver sends some sentences each second, so a port that
#: is still silent after this time has nothing on it. The time is generous, because a
#: receiver that is still starting up must not read as an absent one.
QUIET_S = 20.0

#: Whether this system can read a serial receiver at all. The reader needs ``termios``,
#: which Windows does not have (refer to :meth:`meshterm.core.hostgps.GpsReader.open`).
SUPPORTED = sys.platform != "win32"


class GpsService:
    """Owns the GPS receiver of this computer, and the location writes that it causes.

    Use :meth:`start`, then :meth:`stop` or :meth:`aclose`. The service holds the port and
    the board switches for exactly as long as it runs, and puts the switches back as it
    found them when it stops.
    """

    def __init__(self, ctx: AppContext) -> None:
        """Make an idle service for an application context.

        Args:
            ctx: The shared application context. The service reads the preferences, the
                config, the device, and the logger from it. It changes nothing until
                :meth:`start`.
        """
        self._ctx = ctx
        self._task: asyncio.Task | None = None
        self._reader: GpsReader | None = None
        self._switches: list[tuple[Path, str]] = []
        self._fix: tuple[float, float] | None = None
        self._written: tuple[float, float] | None = None
        # The time of the last write or of the last try that failed, ``None`` for no try
        # since the service started or since the last connection.
        self._written_at: float | None = None
        self._failed_at = 0.0
        self._opened_at = 0.0
        # The log says one time that a node owns the port, and one time that this machine
        # has no receiver. Each pass finds the same fact, and a line each five seconds
        # says nothing new. The third flag is per open, because what a port gave is a fact
        # about that open, and a receiver that is plugged back in deserves a new answer.
        self._told_owned = False
        self._told_absent = False
        self._told_quiet = False

    @property
    def active(self) -> bool:
        """Whether the reconcile task runs."""
        return self._task is not None and not self._task.done()

    @property
    def running(self) -> bool:
        """Whether the receiver is open now, and the service reads it."""
        return self._reader is not None and self._reader.running

    def fix(self) -> tuple[float, float] | None:
        """The last valid fix that the receiver reported, or ``None`` for none yet."""
        return self._fix

    async def start(self) -> None:
        """Start the reconcile task. Idempotent. It opens no port before its first pass."""
        if self.active:
            return
        self._task = asyncio.ensure_future(self._run())
        self._ctx.log.info("GPS service started")

    async def stop(self) -> None:
        """Stop the task, close the receiver, and put the board switches back. Idempotent."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._close()
        if task is not None:
            self._ctx.log.info("GPS service stopped")

    async def aclose(self) -> None:
        """Stop at the end of the session (an alias for :meth:`stop`)."""
        await self.stop()

    # --- the loop ----------------------------------------------------------------------

    async def _run(self) -> None:
        """Reconcile with no end. A failed pass waits for the next tick, as a good one does."""
        while True:
            try:
                await self._pass()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one bad pass must not stop the loop
                self._ctx.log.debug("GPS service: pass failed: %s", exc)
            await asyncio.sleep(RECONCILE_S)

    async def _pass(self) -> None:
        """Open or close the receiver as the preference asks, then write a fix that is due."""
        if not self._ctx.preferences.gps_sets_location:
            self._close()
            # The first fix after the user switches the preference on again is a first
            # fix, because the user can have typed a location while it was off.
            self._written, self._written_at = None, None
            return
        if self._reader is not None and not self._reader.running:
            # The reader closed itself (a port that failed or hung up). Put the switches
            # back before the next open, which reads them again. Without this, the next
            # open keeps the "on" text as the text to restore, and the port stays powered
            # after MeshTerm stops.
            self._close()
        if self.running and self._node_owns(self._reader.port):  # type: ignore[union-attr]
            # A node that connected while the port was open must have it back.
            self._give_the_port_back()
            return
        if not self.running:
            await self._open()
        if self.running:
            self._report_what_the_port_gave()
            await self._write_if_due()

    # --- the receiver ------------------------------------------------------------------

    def _spec(self) -> GpsSpec | None:
        """The receiver to read: the one that ``config.toml`` names, or the one of this board.

        A named port always wins, because the user knows the hardware of the machine
        better than a table does. A named port needs no marker: the user named it, so the
        service tries it and reports what the port says.
        """
        named = self._ctx.settings.gps
        if named.port:
            return GpsSpec(port=named.port, baud=named.baud, switches=named.switches)
        return builtin_receiver()

    async def _open(self) -> None:
        """Set the switches of the board, then open the port. A failure waits :data:`RETRY_S`.

        The function returns with nothing open and nothing switched when there is no
        receiver, when a software node owns the port, or when a try failed recently. On
        Windows it says one time that the feature needs Linux or macOS, because there a
        port in ``config.toml`` cannot help.
        """
        if time.monotonic() < self._failed_at + RETRY_S:
            return
        if not SUPPORTED:
            if not self._told_absent:
                self._told_absent = True
                self._ctx.log.info(
                    "GPS service: MeshTerm reads a GPS on this computer on Linux and macOS only"
                )
            return
        spec = self._spec()
        if spec is None:
            if not self._told_absent:
                self._told_absent = True
                self._ctx.log.info(
                    "GPS service: this machine has no receiver that MeshTerm knows. "
                    "Name its port in a [gps] table in config.toml"
                )
            return
        self._told_absent = False
        if self._node_owns(spec.port):
            self._tell_the_node_owns_it(spec.port)
            return
        self._told_owned = False
        try:
            self._switches = set_switches(spec.switches)
            if self._switches:
                # The supply of the port must be stable before its UART sends a byte. The
                # wait gives the event loop back, so it holds up nothing that draws.
                await asyncio.sleep(POWER_SETTLE_S)
            reader = GpsReader(spec.port, spec.baud, self._take)
            reader.open()
        except HostGpsError as exc:
            self._unswitch()
            self._failed_at = time.monotonic()
            self._ctx.log.warning("GPS service: %s", exc)
            return
        except BaseException:
            # Any other failure is ours, and the board must still not be left with a
            # powered port that nothing reads.
            self._unswitch()
            raise
        self._reader = reader
        self._failed_at = 0.0
        self._opened_at = time.monotonic()
        self._told_quiet = False
        where = f" ({spec.name})" if spec.name else ""
        self._ctx.log.info("GPS service: reading %s%s at %d baud", spec.port, where, spec.baud)

    def _report_what_the_port_gave(self) -> None:
        """Say in the log what the open port gave, one time for each open.

        A port that opens proves nothing. MeshTerm powers the port of a board that it
        knows, and opens it, whether or not a receiver is plugged in. Without this line, a
        user whose receiver is absent or whose line speed is wrong gets silence, and
        nothing in the log to act on. Three answers are possible, and they need three
        different actions:

        - **No bytes at all.** Nothing is on the port.
        - **Bytes, but no sentence.** Something is on the port, and it does not talk NMEA
          at this speed. A line speed that does not match the receiver gives exactly this.
        - **Sentences, but no fix.** The receiver works, and it has no fix yet. That is
          normal indoors, and the line only says so, because the user who sees the two
          lines above must be able to tell this case from them.
        """
        reader = self._reader
        if self._told_quiet or reader is None:
            return
        if time.monotonic() < self._opened_at + QUIET_S:
            return
        self._told_quiet = True
        if reader.bytes_read == 0:
            self._ctx.log.warning(
                "GPS service: nothing answered on %s after %.0f s. Check that the receiver "
                "is plugged in",
                reader.port,
                QUIET_S,
            )
        elif reader.sentences == 0:
            self._ctx.log.warning(
                "GPS service: %s gave %d bytes and no NMEA sentence. The line speed of "
                "%d does not match the receiver",
                reader.port,
                reader.bytes_read,
                reader.baud,
            )
        elif self._fix is None:
            self._ctx.log.info(
                "GPS service: the receiver on %s answers (%d sentences) and has no fix "
                "yet. Outdoors the first fix takes approximately one minute, and indoors "
                "it may never come",
                reader.port,
                reader.sentences,
            )

    def _node_owns(self, port: str) -> bool:
        """Whether the node of the device that is connected now reads ``port``.

        The question is about the live connection, and not about the boards that this
        machine could have. Only a radio on the SPI bus has a node of MeshTerm's own, and
        only such a node reads a receiver of this computer.
        """
        return owned_by_a_node(port, [node_gps_port(self._ctx._device)])

    def _tell_the_node_owns_it(self, port: str) -> None:
        """Say one time that a node reads the port, and that MeshTerm leaves it alone."""
        if self._told_owned:
            return
        self._told_owned = True
        self._ctx.log.info(
            "GPS service: %s is the receiver of the radio that is connected, which the "
            "node of that radio reads. MeshTerm leaves it alone",
            port,
        )

    def _give_the_port_back(self) -> None:
        """Close an open receiver because a node that reads its port is now connected."""
        port = self._reader.port if self._reader is not None else ""
        self._close()
        self._tell_the_node_owns_it(port)

    def on_connected(self, device: Device) -> None:
        """Give the port back at once when a device whose node reads it connects.

        The context calls this method when each connection is stable. Without it the
        reconcile pass would find the same fact some seconds later, and for those seconds
        the node and this service would both read the port. Then each one would get part
        of the sentences, and neither would get a fix.

        The method returns at once, and does nothing for each device that has no node of
        MeshTerm's own, which is each companion over USB, Bluetooth, or TCP.

        Each connection also makes the next fix a first fix again. The radio that connected
        can be another radio, which holds a location that somebody typed, and the fix that
        the last radio took says nothing about it.

        Args:
            device: The device whose connection the context completed a moment ago.
        """
        self._written, self._written_at = None, None
        if not self.running or self._reader is None:
            return
        if owned_by_a_node(self._reader.port, [node_gps_port(device)]):
            self._give_the_port_back()

    def _close(self) -> None:
        """Close the receiver and put the board switches back. Idempotent.

        The last fix goes too. It came from a receiver that is closed now, and a fix from
        an hour ago must not be written as the position of the radio after the next open.
        """
        reader, self._reader = self._reader, None
        if reader is not None:
            reader.close()
        self._fix = None
        self._unswitch()

    def _unswitch(self) -> None:
        """Put the board switches back, and forget them. Idempotent."""
        switches, self._switches = self._switches, []
        restore_switches(switches)

    def _take(self, fix: tuple[float, float]) -> None:
        """Keep the newest valid fix. The next pass decides whether it is worth a write."""
        if usable_fix(*fix):
            self._fix = fix

    # --- the write ---------------------------------------------------------------------

    def _is_due(self, fix: tuple[float, float], now: float) -> bool:
        """Whether ``fix`` is worth a write now: the first one, or far enough and late enough.

        The first fix of a run is always worth a write, because what the radio holds is a
        location that somebody typed, and it can be a continent away. But a first fix that
        the radio refused waits for the interval too, as each other try does.
        """
        interval = self._ctx.preferences.gps_interval_s
        if self._written_at is not None and now < self._written_at + interval:
            return False
        if self._written is None:
            return True
        moved_m = haversine_km(*self._written, *fix) * 1000
        return moved_m >= self._ctx.preferences.gps_move_m

    async def _write_if_due(self) -> None:
        """Write the newest fix to the companion, when it is due and a device is connected.

        A pass with no device does nothing and says nothing. The service is on while the
        user walks between two places, and a link that drops is normal there. The fix
        stays, and the first pass after the reconnect writes it.
        """
        fix = self._fix
        device = self._ctx._device
        if fix is None or device is None or not self._ctx.is_connected:
            return
        now = time.monotonic()
        if not self._is_due(fix, now):
            return
        try:
            await device.set_coords(*fix)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a radio that refused is for the log alone
            self._ctx.log.warning("GPS service: the radio did not take the location: %s", exc)
            # Count the try, so a radio that refuses each time is asked at the interval
            # and not at each pass.
            self._written_at = now
            return
        self._written, self._written_at = fix, now
        # The session cache holds the self-info of the radio, and the location is part of
        # it. Without this, the map and Device config show the old location until the
        # next reconnect.
        self._ctx.devstate.invalidate_self_info()
        self._ctx.log.info("GPS service: set the location of the radio from a fix")
