# SPDX-License-Identifier: Apache-2.0
"""A GPS receiver on this computer (``meshterm/core/hostgps.py``, ``meshterm/services/gps.py``).

The tests are of three types. The first type covers the hardware facts: which receiver
this board has, which ports a software node already owns, and the switches that a board
needs before its port carries a receiver. The second type covers the reader, which turns
the bytes of a port into fixes. The third type covers the service, which decides when a
fix is worth a write to the companion.

The NMEA bytes in these tests are the real sentences that M5Stack's Unit GPS v1.1 sends on
the side port of a Cardputer Zero, which we read from the hardware.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from meshterm.core import hostgps
from meshterm.core.config import GpsConfig, Settings, SpiWiring
from meshterm.core.preferences import Preferences
from meshterm.core.spiradio import SpiRadioDevice, node_gps_port
from meshterm.services.gps import GpsService

#: One valid fix in Montréal, as a receiver sends it: a GGA with a fix quality of 1.
FIX_GGA = b"$GPGGA,123519,4531.000,N,07336.000,W,1,08,0.9,545.4,M,46.9,M,,*55\r\n"

#: The sentences of a receiver that has power but no fix yet. The Unit GPS v1.1 sends
#: exactly these indoors.
NO_FIX = (
    b"$GNRMC,,V,,,,,,,,,,N,V*37\r\n"
    b"$GNGGA,,,,,,0,00,25.5,,,,,,*64\r\n"
    b"$GPTXT,01,01,01,ANTENNA OPEN*25\r\n"
)


def _switch(root: Path, name: str, value: str = "0") -> Path:
    """Make a fake LED-class switch under ``root``, and return its ``brightness`` file."""
    path = root / name / "brightness"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="ascii")
    return path


# --- which receiver this machine has -------------------------------------------------------


def test_a_receiver_is_found_only_where_its_board_is(tmp_path: Path) -> None:
    """The marker proves the board, and the port file proves that the receiver is reachable."""
    port = tmp_path / "serial0"
    marker = tmp_path / "grove_5v_out"
    spec = hostgps.GpsSpec(port=str(port), marker=str(marker))
    assert hostgps.builtin_receiver([spec]) is None, "no marker and no port is not this board"
    marker.touch()
    assert hostgps.builtin_receiver([spec]) is None, "the marker alone is not enough"
    port.touch()
    assert hostgps.builtin_receiver([spec]) is spec


def test_a_receiver_with_no_marker_needs_only_its_port(tmp_path: Path) -> None:
    """A port that the user named in ``config.toml`` proves nothing about the board."""
    port = tmp_path / "ttyUSB0"
    spec = hostgps.GpsSpec(port=str(port))
    assert hostgps.builtin_receiver([spec]) is None
    port.touch()
    assert hostgps.builtin_receiver([spec]) is spec


def test_the_cardputer_zero_reads_its_side_port_as_we_found_it() -> None:
    """The one receiver that MeshTerm knows is the side port, as the hardware reported it.

    M5Stack's Unit GPS v1.1 sends NMEA at 115200 on ``/dev/serial0`` as soon as
    ``grove_5v_out`` is on, and ``grove_fun`` at ``0`` is what puts a UART on that port.
    """
    (spec,) = hostgps.BUILTIN_RECEIVERS
    assert spec.port == "/dev/serial0"
    assert spec.baud == 115200
    assert spec.switches == ("grove_5v_out=1", "grove_fun=0")
    assert spec.marker == "/sys/class/leds/grove_5v_out"


# --- a port that a software node already owns ----------------------------------------------


def test_a_port_that_a_node_reads_is_never_this_modules_port(tmp_path: Path) -> None:
    """Two readers on one port each get part of the sentences, so neither gets a fix."""
    port = tmp_path / "ttyS0"
    port.touch()
    assert hostgps.owned_by_a_node(str(port), [str(port)]) is True
    assert hostgps.owned_by_a_node(str(port), [str(tmp_path / "ttyUSB0")]) is False
    assert hostgps.owned_by_a_node(str(port), []) is False
    assert hostgps.owned_by_a_node("", [str(port)]) is False


def test_an_alias_and_the_device_it_points_to_are_one_port(tmp_path: Path) -> None:
    """A wiring names ``/dev/serial0`` and a scan names ``/dev/ttyS0``, and both are the Cap's."""
    real = tmp_path / "ttyS0"
    real.touch()
    alias = tmp_path / "serial0"
    try:
        alias.symlink_to(real)
    except OSError:  # Windows without developer mode cannot make a link
        pytest.skip("this system does not let a test make a symbolic link")
    assert hostgps.owned_by_a_node(str(alias), [str(real)]) is True


def test_a_node_that_reads_no_port_claims_none(tmp_path: Path) -> None:
    """A wiring with an empty ``gps_port`` is a board with no receiver, and claims nothing."""
    port = tmp_path / "ttyUSB0"
    port.touch()
    assert hostgps.owned_by_a_node(str(port), ["", ""]) is False


# --- the switches of a board ---------------------------------------------------------------


def test_the_switches_are_set_and_put_back_as_found(tmp_path: Path) -> None:
    """A board gets its port powered while the receiver runs, and no longer."""
    power = _switch(tmp_path, "grove_5v_out", "0")
    function = _switch(tmp_path, "grove_fun", "1")
    previous = hostgps.set_switches(("grove_5v_out=1", "grove_fun=0"), root=tmp_path)
    assert power.read_text(encoding="ascii") == "1"
    assert function.read_text(encoding="ascii") == "0"
    hostgps.restore_switches(previous)
    assert power.read_text(encoding="ascii") == "0"
    assert function.read_text(encoding="ascii") == "1"


def test_a_switch_is_put_back_to_the_text_that_it_held(tmp_path: Path) -> None:
    """A board can report a switch as a number other than the one that MeshTerm wrote.

    The Cardputer Zero reports ``255`` for a switch that MeshTerm set to ``1``. The text
    that was read is always a value that the file accepts, and a computed one may not be.
    """
    power = _switch(tmp_path, "grove_5v_out", "255")
    previous = hostgps.set_switches(("grove_5v_out=1",), root=tmp_path)
    assert previous == [(power, "255")]
    hostgps.restore_switches(previous)
    assert power.read_text(encoding="ascii") == "255"


def test_a_missing_switch_is_another_board(tmp_path: Path) -> None:
    """The receiver was written for a board that this machine is not."""
    with pytest.raises(hostgps.HostGpsError, match="has no grove_5v_out switch"):
        hostgps.set_switches(("grove_5v_out=1",), root=tmp_path)


def test_a_missing_switch_puts_back_the_ones_already_set(tmp_path: Path) -> None:
    """A half-switched board leaves the port as it was, not half powered."""
    power = _switch(tmp_path, "grove_5v_out", "0")
    with pytest.raises(hostgps.HostGpsError):
        hostgps.set_switches(("grove_5v_out=1", "grove_fun=0"), root=tmp_path)
    assert power.read_text(encoding="ascii") == "0"


def test_a_failed_restore_is_only_logged(tmp_path: Path) -> None:
    """The receiver is already stopped, so nothing that the user can do is worth an error."""
    hostgps.restore_switches([(tmp_path / "gone" / "brightness", "0")])


# --- the reader --------------------------------------------------------------------------


def _reader() -> tuple[hostgps.GpsReader, list[tuple[float, float]]]:
    """A reader that is not open, and the list of fixes that it reports."""
    fixes: list[tuple[float, float]] = []
    return hostgps.GpsReader("/dev/null", 9600, fixes.append), fixes


def test_the_reader_reports_the_fix_of_a_valid_sentence() -> None:
    """A GGA with a fix quality that is not zero carries a position."""
    reader, fixes = _reader()
    reader.feed(FIX_GGA)
    assert len(fixes) == 1
    lat, lon = fixes[0]
    assert lat == pytest.approx(45.51667, abs=1e-4)
    assert lon == pytest.approx(-73.6, abs=1e-4)


def test_a_receiver_with_no_fix_reports_nothing() -> None:
    """A receiver that has power but no satellites is not a failure, and says nothing."""
    reader, fixes = _reader()
    reader.feed(NO_FIX)
    assert fixes == []


def test_a_sentence_that_arrives_in_two_reads_is_one_sentence() -> None:
    """A port gives whatever bytes it has, and a sentence can cross two of those reads."""
    reader, fixes = _reader()
    reader.feed(FIX_GGA[:20])
    assert fixes == []
    reader.feed(FIX_GGA[20:])
    assert len(fixes) == 1


def test_noise_that_never_ends_is_removed() -> None:
    """A partial line longer than NMEA permits is noise on the wire, not a sentence."""
    reader, fixes = _reader()
    reader.feed(b"$" + b"x" * 600)
    reader.feed(FIX_GGA)
    assert len(fixes) == 1, "the reader recovered at the next line end"


def test_a_sentence_with_a_broken_checksum_is_dropped() -> None:
    """A byte lost on the wire must never become a position."""
    reader, fixes = _reader()
    reader.feed(FIX_GGA.replace(b"*55", b"*56"))
    assert fixes == []


def test_the_reader_tells_what_it_cannot_do_in_words_the_user_can_act_on() -> None:
    """A port that cannot open says why: the wrong system, or a speed that has no name.

    Windows has no ``termios``, so a receiver on this computer is a POSIX feature. The
    reader says that first, because on Windows no line speed would work either.
    """
    reader = hostgps.GpsReader("/dev/null", 1234, lambda fix: None)
    expected = "Linux and macOS only" if sys.platform == "win32" else "line speed"
    with pytest.raises(hostgps.HostGpsError, match=expected):
        reader.open()
    assert reader.running is False


# --- the service ---------------------------------------------------------------------------


class _FakeDevice:
    """A companion that records each location that the service writes to it."""

    def __init__(self, fails: bool = False) -> None:
        """Record nothing yet. With ``fails``, each write raises, as a dead link does."""
        self.coords: list[tuple[float, float]] = []
        self.tries = 0
        self._fails = fails

    async def set_coords(self, lat: float, lon: float) -> None:
        """Take a location, or refuse it."""
        self.tries += 1
        if self._fails:
            raise RuntimeError("the radio did not answer")
        self.coords.append((lat, lon))


def _service(tmp_path: Path, device: Any = None, **prefs: Any) -> tuple[GpsService, Any]:
    """A service on a context with the given preferences and device, and that context."""
    values = {"gps_sets_location": True, **prefs}
    ctx = SimpleNamespace(
        preferences=Preferences(values=values),
        settings=Settings(config_dir=tmp_path),
        log=SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            debug=lambda *a, **k: None,
        ),
        _device=device,
        is_connected=device is not None,
        devstate=SimpleNamespace(invalidate_self_info=lambda: None),
    )
    return GpsService(ctx), ctx  # type: ignore[arg-type]


def test_a_named_port_wins_over_the_receiver_of_the_board(tmp_path: Path) -> None:
    """The user knows the hardware of the machine better than a table does."""
    service, ctx = _service(tmp_path)
    ctx.settings.gps = GpsConfig(port="/dev/ttyUSB0", baud=4800, switches=("x=1",))
    spec = service._spec()
    assert spec is not None
    assert (spec.port, spec.baud, spec.switches) == ("/dev/ttyUSB0", 4800, ("x=1",))


def test_the_first_fix_is_always_written(tmp_path: Path) -> None:
    """What the radio holds can be a location that somebody typed on another continent."""
    device = _FakeDevice()
    service, _ctx = _service(tmp_path, device)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    assert device.coords == [(45.5, -73.6)]


def test_a_fix_that_did_not_move_far_enough_is_not_written(tmp_path: Path) -> None:
    """A receiver on a desk reports a position that moves by metres, because a fix has noise."""
    device = _FakeDevice()
    service, _ctx = _service(tmp_path, device, gps_interval_s=5, gps_move_m=10)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    service._written_at = 0.0  # the interval has passed
    service._take((45.50001, -73.60001))  # approximately 1.4 m away
    asyncio.run(service._write_if_due())
    assert device.coords == [(45.5, -73.6)], "the second fix was noise, not a move"


def test_a_fix_that_moved_far_enough_is_written(tmp_path: Path) -> None:
    """A real move always passes the floor, which is under the accuracy of a receiver."""
    device = _FakeDevice()
    service, _ctx = _service(tmp_path, device, gps_interval_s=5, gps_move_m=10)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    service._written_at = 0.0
    service._take((45.51, -73.6))  # approximately 1.1 km away
    asyncio.run(service._write_if_due())
    assert len(device.coords) == 2


def test_a_fix_inside_the_interval_waits(tmp_path: Path) -> None:
    """Each write is a command to a companion, and a walking user does not move far."""
    device = _FakeDevice()
    service, _ctx = _service(tmp_path, device, gps_interval_s=60, gps_move_m=0)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    service._take((46.5, -73.6))  # a long way, but far too soon
    asyncio.run(service._write_if_due())
    assert len(device.coords) == 1


def test_a_pass_with_no_device_writes_nothing(tmp_path: Path) -> None:
    """A link that drops while the user walks is normal, and the fix waits for the next one."""
    service, _ctx = _service(tmp_path, None)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    assert service.fix() == (45.5, -73.6), "the fix is kept for the reconnect"


def test_a_radio_that_refuses_is_asked_again_at_the_interval(tmp_path: Path) -> None:
    """A radio that refuses each write must not be asked again at each pass."""
    device = _FakeDevice(fails=True)
    service, _ctx = _service(tmp_path, device, gps_interval_s=60)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    assert service._written is None, "nothing was written, so the next fix is still the first"
    assert service._written_at is not None, "but the try was counted, so the next one waits"
    asyncio.run(service._write_if_due())
    assert device.tries == 1, "a first fix that the radio refused waits for the interval too"
    service._written_at = 0.0  # the interval has passed
    asyncio.run(service._write_if_due())
    assert device.tries == 2


def test_a_new_connection_gets_the_first_fix_again(tmp_path: Path) -> None:
    """The radio that connects can be another radio, which holds a location somebody typed."""
    device = _FakeDevice()
    service, ctx = _service(tmp_path, device, gps_interval_s=60, gps_move_m=10)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    other = _FakeDevice()
    ctx._device = other
    service.on_connected(other)
    asyncio.run(service._write_if_due())
    assert other.coords == [(45.5, -73.6)], "no interval and no move holds back a new radio"


def test_the_first_fix_after_the_preference_goes_on_again_is_written(tmp_path: Path) -> None:
    """While the preference was off, the user can have typed a location on Device config."""
    device = _FakeDevice()
    service, ctx = _service(tmp_path, device, gps_interval_s=60, gps_move_m=10)
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    ctx.preferences = Preferences(values={"gps_sets_location": False})
    asyncio.run(service._pass())
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    assert device.coords == [(45.5, -73.6)] * 2


def test_a_write_drops_the_cached_location_of_the_radio(tmp_path: Path) -> None:
    """The map and Device config read the self-info cache, which holds the old location."""
    dropped: list[str] = []
    service, ctx = _service(tmp_path, _FakeDevice())
    ctx.devstate = SimpleNamespace(invalidate_self_info=lambda: dropped.append("self-info"))
    service._take((45.5, -73.6))
    asyncio.run(service._write_if_due())
    assert dropped == ["self-info"]


def test_a_closed_receiver_leaves_no_fix_to_write(tmp_path: Path) -> None:
    """A fix from a receiver that is closed now is not the position of the radio later."""
    service, _ctx = _service(tmp_path, _FakeDevice())
    service._take((45.5, -73.6))
    service._close()
    assert service.fix() is None


def test_a_fix_that_is_not_a_position_is_dropped(tmp_path: Path) -> None:
    """Null island is what a receiver reports when it has no fix, and it is not a place."""
    service, _ctx = _service(tmp_path, _FakeDevice())
    service._take((0.0, 0.0))
    assert service.fix() is None


def test_the_service_opens_nothing_while_its_preference_is_off(tmp_path: Path) -> None:
    """MeshTerm never powers the port of a board, and never writes, until the user asks."""
    device = _FakeDevice()
    service, _ctx = _service(tmp_path, device, gps_sets_location=False)
    service._take((45.5, -73.6))
    asyncio.run(service._pass())
    assert service.running is False
    assert device.coords == []


def _spi_radio(tmp_path: Path, gps_port: str) -> SpiRadioDevice:
    """A real radio on the SPI bus, whose node reads ``gps_port``. Nothing is started."""
    return SpiRadioDevice(SpiWiring(gps_port=gps_port), tmp_path / "state")


def test_the_node_of_an_spi_radio_claims_the_receiver_of_its_board(tmp_path: Path) -> None:
    """Only a radio with a node of ours reads a port of this computer."""
    assert node_gps_port(_spi_radio(tmp_path, "/dev/serial0")) == "/dev/serial0"
    assert node_gps_port(_spi_radio(tmp_path, "")) == "", "a board with no receiver claims none"
    assert node_gps_port(_FakeDevice()) == "", "a companion reads its own board, not our port"
    assert node_gps_port(None) == ""


def test_the_service_leaves_a_port_that_the_connected_node_reads_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a Cardputer Zero with a Cap connected, the node of the Cap owns the one UART."""
    monkeypatch.setattr("meshterm.services.gps.SUPPORTED", True)
    port = tmp_path / "ttyS0"
    port.touch()
    service, ctx = _service(tmp_path, _spi_radio(tmp_path, str(port)))
    ctx.settings.gps = GpsConfig(port=str(port))
    asyncio.run(service._open())
    assert service.running is False
    assert service._switches == [], "a port that is not ours gets no switch either"


def test_a_board_that_could_carry_a_radio_does_not_own_the_port(tmp_path: Path) -> None:
    """The question is the live connection, and not the boards that this machine could have.

    A Cardputer Zero reports its Cap LoRa slot as present whatever is plugged into it,
    because a slot is a fact about the board. A test against the board table said that the
    side port was always taken, also with a Bluetooth companion connected and no Cap
    powered, which is the one case the side port exists for.
    """
    port = tmp_path / "ttyS0"
    port.touch()
    service, ctx = _service(tmp_path, _FakeDevice())  # a companion with no node of ours
    ctx.settings.gps = GpsConfig(port=str(port))
    assert service._node_owns(str(port)) is False


class _OpenReader:
    """A reader that reports itself open, for the tests about giving a port back."""

    def __init__(self, port: str) -> None:
        """Report ``port`` as open, with nothing read on it yet."""
        self.port = port
        self.baud = 9600
        self.running = True
        self.bytes_read = 0
        self.sentences = 0

    def close(self) -> None:
        """Stop reporting as open, as the real reader does."""
        self.running = False


def test_a_node_that_connects_gets_the_port_back_at_once(tmp_path: Path) -> None:
    """Two readers on one port each get part of the sentences, so neither gets a fix."""
    port = tmp_path / "ttyS0"
    port.touch()
    service, ctx = _service(tmp_path, _FakeDevice())
    told = _told(service, ctx)
    _opened(service, _OpenReader(str(port)), waited=0.0)
    assert service.running is True
    service.on_connected(_spi_radio(tmp_path, str(port)))
    assert service.running is False
    assert any("leaves it alone" in line for line in told)


def test_a_companion_that_connects_leaves_the_receiver_open(tmp_path: Path) -> None:
    """A companion over USB, Bluetooth, or TCP has no node of ours, so it claims no port."""
    port = tmp_path / "ttyS0"
    port.touch()
    service, _ctx = _service(tmp_path, _FakeDevice())
    _opened(service, _OpenReader(str(port)), waited=0.0)
    service.on_connected(_FakeDevice())
    assert service.running is True


def test_a_port_that_fails_to_open_puts_the_switches_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A board whose receiver is not plugged in must not be left with a powered port."""
    power = _switch(tmp_path, "grove_5v_out", "0")
    service, ctx = _service(tmp_path)
    ctx.settings.gps = GpsConfig(port=str(tmp_path / "gone"), switches=("grove_5v_out=1",))
    set_here = _switches_under(tmp_path, monkeypatch)
    monkeypatch.setattr("meshterm.services.gps.POWER_SETTLE_S", 0.0)
    monkeypatch.setattr("meshterm.services.gps.SUPPORTED", True)
    asyncio.run(service._open())
    assert set_here == [("grove_5v_out=1",)], "the switch was set before the port failed"
    assert service.running is False
    assert power.read_text(encoding="ascii") == "0"
    assert service._failed_at > 0.0, "the next try waits, so the log gets one line"


def _switches_under(root: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Make the service set its switches under ``root``, and record each set of them.

    The default root of :func:`~meshterm.core.hostgps.set_switches` is bound when the
    module loads, so a patch of ``hostgps.LEDS`` does not reach it.
    """
    calls: list[tuple[str, ...]] = []

    def set_switches(entries: Any) -> list[tuple[Path, str]]:
        calls.append(tuple(entries))
        return hostgps.set_switches(entries, root=root)

    monkeypatch.setattr("meshterm.services.gps.set_switches", set_switches)
    return calls


def test_a_receiver_that_closed_itself_gives_the_board_back_as_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A port that hung up is opened again, and the switches still go back to their old text.

    Before, the next open read the switches while they were on, and kept "on" as the text
    to put back. Thus the port stayed powered after MeshTerm stopped.
    """
    power = _switch(tmp_path, "grove_5v_out", "0")
    _switches_under(tmp_path, monkeypatch)
    monkeypatch.setattr("meshterm.services.gps.POWER_SETTLE_S", 0.0)
    monkeypatch.setattr("meshterm.services.gps.SUPPORTED", True)
    service, ctx = _service(tmp_path)
    ctx.settings.gps = GpsConfig(port=str(tmp_path / "gone"), switches=("grove_5v_out=1",))
    service._switches = hostgps.set_switches(["grove_5v_out=1"], root=tmp_path)
    hung_up = _OpenReader(str(tmp_path / "gone"))
    hung_up.close()
    service._reader = hung_up  # type: ignore[assignment]
    assert power.read_text(encoding="ascii") == "1"

    asyncio.run(service._pass())
    asyncio.run(service.stop())

    assert power.read_text(encoding="ascii") == "0"


def test_the_wait_for_the_power_of_a_port_does_not_stop_the_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service runs on the event loop of the screen, so its wait must give the loop back."""
    _switch(tmp_path, "grove_5v_out", "0")
    _switches_under(tmp_path, monkeypatch)
    monkeypatch.setattr("meshterm.services.gps.POWER_SETTLE_S", 0.2)
    monkeypatch.setattr("meshterm.services.gps.SUPPORTED", True)
    service, ctx = _service(tmp_path)
    ctx.settings.gps = GpsConfig(port=str(tmp_path / "gone"), switches=("grove_5v_out=1",))
    ticks: list[float] = []

    async def both() -> None:
        async def tick() -> None:
            await asyncio.sleep(0.05)
            ticks.append(time.monotonic())

        task = asyncio.ensure_future(tick())
        await service._open()
        assert ticks, "the loop ran another task while the port got its power"
        await task

    asyncio.run(both())


def test_a_board_with_no_receiver_asks_for_a_config_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A desktop has no receiver that MeshTerm can find, and the log says what to write."""
    monkeypatch.setattr("meshterm.services.gps.SUPPORTED", True)
    monkeypatch.setattr("meshterm.services.gps.builtin_receiver", lambda: None)
    told: list[str] = []
    service, ctx = _service(tmp_path)
    ctx.log.info = lambda message, *args: told.append(message % args if args else message)
    asyncio.run(service._open())
    assert service.running is False
    assert any("config.toml" in line for line in told)
    asyncio.run(service._open())
    assert len(told) == 1, "each pass finds the same fact, and says it one time"


def test_windows_says_one_time_that_it_cannot_read_a_receiver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows has no termios, so a port in config.toml cannot help, and the log says that.

    Before, the log asked for a [gps] table, and a user who wrote one got a warning each
    minute instead.
    """
    monkeypatch.setattr("meshterm.services.gps.SUPPORTED", False)
    service, ctx = _service(tmp_path)
    ctx.settings.gps = GpsConfig(port="COM9")
    lines = _told(service, ctx)
    asyncio.run(service._open())
    asyncio.run(service._open())
    assert service.running is False
    assert len(lines) == 1
    assert "Linux and macOS only" in lines[0]
    assert service._failed_at == 0.0, "nothing was tried, so nothing waits"


# --- what an open port gave ----------------------------------------------------------------


def test_the_reader_counts_what_the_port_gave() -> None:
    """The service reads these two counts to tell an absent receiver from a wrong speed."""
    reader, _fixes = _reader()
    reader.feed(NO_FIX)
    assert reader.bytes_read == len(NO_FIX)
    assert reader.sentences == 3
    reader.feed(b"\x00\xff\xfe noise with no shape\n")
    assert reader.sentences == 3, "noise does not hold the shape of a sentence"


def test_a_sentence_with_a_broken_checksum_still_counts_as_a_sentence() -> None:
    """The count tells NMEA from noise. A lost byte is NMEA, and the fix parser drops it."""
    reader, fixes = _reader()
    reader.feed(FIX_GGA.replace(b"*55", b"*56"))
    assert reader.sentences == 1
    assert fixes == []


def _told(service: GpsService, ctx: Any) -> list[str]:
    """Record what the service writes to the log, and return the growing list."""
    lines: list[str] = []

    def write(message: str, *args: Any) -> None:
        lines.append(message % args if args else message)

    ctx.log.info = write
    ctx.log.warning = write
    return lines


def _opened(service: GpsService, reader: Any, *, waited: float = 30.0) -> None:
    """Put the service in the state of a port that opened ``waited`` seconds ago."""
    service._reader = reader
    service._opened_at = time.monotonic() - waited
    service._told_quiet = False


def test_a_port_that_gave_nothing_says_that_nothing_is_plugged_in(tmp_path: Path) -> None:
    """MeshTerm opens the port of a board that it knows, whether or not a receiver is there."""
    service, ctx = _service(tmp_path)
    lines = _told(service, ctx)
    reader, _fixes = _reader()
    _opened(service, reader)
    service._report_what_the_port_gave()
    assert len(lines) == 1
    assert "nothing answered" in lines[0]
    assert "plugged in" in lines[0]


def test_a_port_that_gave_noise_names_the_line_speed(tmp_path: Path) -> None:
    """Something is on the port, and it does not talk NMEA at this speed."""
    service, ctx = _service(tmp_path)
    lines = _told(service, ctx)
    reader, _fixes = _reader()
    reader.feed(b"\x00\xff\xfe\x80 not NMEA at all\n")
    _opened(service, reader)
    service._report_what_the_port_gave()
    assert len(lines) == 1
    assert "no NMEA sentence" in lines[0]
    assert "9600" in lines[0], "the line that the user must correct names the speed"


def test_a_receiver_that_answers_with_no_fix_says_so(tmp_path: Path) -> None:
    """The user who sees the two warnings above must be able to tell this case from them."""
    service, ctx = _service(tmp_path)
    lines = _told(service, ctx)
    reader, _fixes = _reader()
    reader.feed(NO_FIX)
    _opened(service, reader)
    service._report_what_the_port_gave()
    assert len(lines) == 1
    assert "answers" in lines[0]
    assert "no fix yet" in lines[0]


def test_a_receiver_with_a_fix_says_nothing(tmp_path: Path) -> None:
    """A receiver that works needs no line. The write of the location is the report."""
    service, ctx = _service(tmp_path)
    lines = _told(service, ctx)
    reader, _fixes = _reader()
    reader.feed(FIX_GGA)
    service._take((45.5, -73.6))
    _opened(service, reader)
    service._report_what_the_port_gave()
    assert lines == []


def test_the_port_gets_time_before_the_service_judges_it(tmp_path: Path) -> None:
    """A receiver that is still starting up must not read as an absent one."""
    service, ctx = _service(tmp_path)
    lines = _told(service, ctx)
    reader, _fixes = _reader()
    _opened(service, reader, waited=1.0)
    service._report_what_the_port_gave()
    assert lines == [], "one second is not long enough to call a port empty"


def test_the_port_is_judged_one_time_for_each_open(tmp_path: Path) -> None:
    """Each pass finds the same fact, and a line each five seconds says nothing new."""
    service, ctx = _service(tmp_path)
    lines = _told(service, ctx)
    reader, _fixes = _reader()
    _opened(service, reader)
    service._report_what_the_port_gave()
    service._report_what_the_port_gave()
    assert len(lines) == 1


# --- the [gps] table of config.toml --------------------------------------------------------


def test_a_gps_table_names_the_port_the_speed_and_the_switches() -> None:
    """Each key of the table reaches the receiver, and each key that is absent is a default."""
    gps = GpsConfig.from_toml({"port": "/dev/ttyUSB0", "baud": 4800, "switches": ["a=1"]})
    assert (gps.port, gps.baud, gps.switches) == ("/dev/ttyUSB0", 4800, ("a=1",))
    assert GpsConfig.from_toml({}) == GpsConfig()


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ({"prt": "/dev/ttyUSB0"}, "unknown"),
        ({"port": 7}, "is not a str"),
        ({"baud": True}, "is not a int"),
        ({"baud": 0}, "is not a line speed"),
        ({"switches": "a=1"}, "is not a tuple"),
        ({"switches": ["a"]}, "is not name=brightness"),
        ({"switches": ["a=on"]}, "is not name=brightness"),
    ],
)
def test_a_gps_table_that_is_wrong_says_what_is_wrong(table: dict, expected: str) -> None:
    """A misspelled key that MeshTerm ignored would leave no receiver and no reason."""
    with pytest.raises(ValueError, match=expected):
        GpsConfig.from_toml(table)


def test_a_gps_key_that_is_not_a_table_is_refused_in_words(tmp_path: Path) -> None:
    """``gps = "/dev/ttyUSB0"`` is a likely mistake, and each letter is not an unknown key."""
    config = tmp_path / "config.toml"
    config.write_text('gps = "/dev/ttyUSB0"\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"^\[gps\] must be a table"):
        Settings.load(config)


def test_config_toml_gives_its_gps_table_to_the_settings(tmp_path: Path) -> None:
    """The service reads the receiver from the settings, and nowhere else."""
    config = tmp_path / "config.toml"
    config.write_text('[gps]\nport = "/dev/ttyACM0"\nbaud = 115200\n', encoding="utf-8")
    gps = Settings.load(config).gps
    assert (gps.port, gps.baud) == ("/dev/ttyACM0", 115200)
