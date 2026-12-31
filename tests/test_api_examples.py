# SPDX-License-Identifier: Apache-2.0
"""Run each example program of the Python interface on the simulator.

The cookbook of the interface (``docs/api/cookbook.md``) shows complete programs. A program
in a document that nobody runs becomes wrong, and nothing shows it. Thus each program is a
file in ``examples/``. This module runs each file against the simulator, and one test makes
sure that the cookbook shows each file as it is.

An example opens its session with ``Session()``, which finds a real device. Here, each
example gets a session on the simulator instead, in a directory that only the test uses.
Nothing else of the program changes.
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import runpy
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from meshterm import api
from meshterm.api import NoDevice, Session
from meshterm.core import transmit_gate
from meshterm.core.events import MeshEvent
from meshterm.core.models import Message
from meshterm.services import link_watch
from tests.conftest import wait_until

ROOT = Path(__file__).parent.parent
EXAMPLES = ROOT / "examples"
COOKBOOK = ROOT / "docs" / "api" / "cookbook.md"

#: The key prefix of Alice, a contact of the simulator.
ALICE = "d4e5f6a7"


@pytest.fixture()
def simulator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Load an example so that its ``Session()`` opens on the simulator.

    Returns:
        ``load``, which gives the module of one example, ``opened``, the sessions that the
        examples opened, and ``home``, the directory of those sessions.
    """
    home = tmp_path / "home"
    opened: list[Session] = []

    def session(**_device: Any) -> Session:
        opened.append(Session(mock=True, home=home))
        return opened[-1]

    # An example imports the name from the module, so it takes this one.
    monkeypatch.setattr(api, "Session", session)

    def load(name: str) -> ModuleType:
        spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return SimpleNamespace(load=load, opened=opened, home=home)


@pytest.fixture()
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Replace the wait between two transmissions. It records the delay and takes no time."""
    owed: list[float] = []

    async def sleep(delay: float) -> None:
        owed.append(delay)
        transmit_gate.current().reset()

    monkeypatch.setattr(transmit_gate, "asyncio", SimpleNamespace(sleep=sleep))
    return owed


async def _stop(task: asyncio.Task) -> None:
    """Stop a program that has no end of its own, as Ctrl-C does."""
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def _run_as_a_program(monkeypatch: pytest.MonkeyPatch, name: str, *arguments: str) -> object:
    """Run an example as ``python <name>.py <arguments>`` does, and return its exit status.

    The program starts its own event loop, so the test that calls this is not a coroutine.
    """
    monkeypatch.setattr(sys, "argv", [f"{name}.py", *arguments])
    with pytest.raises(SystemExit) as end:
        runpy.run_path(str(EXAMPLES / f"{name}.py"), run_name="__main__")
    return end.value.code


def _printed(capsys: pytest.CaptureFixture[str]) -> Callable[[], str]:
    """Return a function that gives all that the program printed until now."""
    seen: list[str] = []

    def read() -> str:
        seen.append(capsys.readouterr().out)
        return "".join(seen)

    return read


# -- the programs that end ---------------------------------------------------------------


async def test_heard_nodes_prints_each_node_that_sent_an_advert(
    simulator: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The program listens for its time, stops the stream, and prints one line for a node."""
    heard_nodes = simulator.load("heard_nodes")
    monkeypatch.setattr(heard_nodes, "LISTEN_S", 0.2)

    await heard_nodes.main()

    printed = capsys.readouterr().out
    for name in ("Alice", "Yagi-Repeater", "Local-Repeater"):
        assert f"{name:<24}" in printed
    assert "adverts, best SNR" in printed
    assert simulator.opened[0]._ctx is None  # the block closed the session


async def test_trace_route_prints_each_hop_and_gives_the_exit_status(
    simulator: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    """A trace that got its reply prints the signal of each hop, and the status is 0."""
    trace_route = simulator.load("trace_route")

    assert await trace_route.main("Alice") == 0

    printed = capsys.readouterr().out
    assert "MockCompanion -> Yagi-Repeater: " in printed
    assert " hops in " in printed


def test_trace_route_ends_with_the_exit_status_of_the_command_line(
    simulator: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last lines of the program give the status of the trace to the shell."""
    assert _run_as_a_program(monkeypatch, "trace_route", "Alice") == 0
    assert _run_as_a_program(monkeypatch, "trace_route") == "usage: python trace_route.py NAME"


def test_trace_route_ends_with_the_exit_status_of_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An error of the session goes to stderr, and its exit status goes to the shell."""

    class Unattached(Session):
        async def run(self, *words: Any, **options: Any) -> Any:
            raise NoDevice("no device is attached")

    monkeypatch.setattr(api, "Session", lambda: Unattached(mock=True, home=tmp_path / "home"))

    assert _run_as_a_program(monkeypatch, "trace_route", "Alice") == 3
    assert capsys.readouterr().err == "no device is attached\n"


async def test_roll_call_sends_to_each_name_and_waits_between_two_sends(
    simulator: SimpleNamespace, waits: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    """A name that no contact has does not stop the loop, and it costs no transmission."""
    roll_call = simulator.load("roll_call")

    await roll_call.main(["Alice", "Nobody-Here", "Observer-Bot"])

    printed = capsys.readouterr().out
    assert "Alice: acknowledged" in printed
    assert "Nobody-Here: not sent (" in printed
    assert "Observer-Bot: acknowledged" in printed
    assert len(waits) == 1  # two transmissions, thus one wait between them


# -- the programs that run until somebody stops them ------------------------------------


async def test_ping_bot_answers_a_ping_and_no_other_message(
    simulator: SimpleNamespace, waits: list[float], capsys: pytest.CaptureFixture[str]
) -> None:
    """The bot prints each direct message, and it transmits only for a ``ping``."""
    ping_bot = simulator.load("ping_bot")
    printed = _printed(capsys)
    program = asyncio.create_task(ping_bot.main())
    try:
        await wait_until(lambda: "hello from " in printed())  # the simulator said something
        device = await simulator.opened[0]._ctx.device()
        ping = Message(text="ping", sender=ALICE, is_channel=False, snr=4.5)
        for listener in list(device._listeners):
            listener(MeshEvent.message_event(ping))
        await wait_until(lambda: "  answered" in printed())
    finally:
        await _stop(program)

    said = printed()
    assert "Alice: ping\n  answered\n" in said
    assert said.count("answered") == 1

    async with Session(mock=True, home=simulator.home) as mesh:
        history = await mesh.run("chat", "history", to="Alice")
    sent = [line["text"] for line in history.data if line["direction"] == "out"]
    assert sent == ["pong, I heard you at 4.5 dB"]


async def test_station_runs_its_two_tasks_and_comes_back_after_a_drop(
    simulator: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The timer and the listener share one session, and one of them owns the reconnect."""
    monkeypatch.setattr(link_watch, "LIVENESS_POLL_S", 0.01)
    monkeypatch.setattr(link_watch, "LIVENESS_CONFIRM_S", 0.0)
    # The program configures the logging of its process. The process here is the test run.
    monkeypatch.setattr(logging, "basicConfig", lambda **_settings: None)
    station = simulator.load("station")
    monkeypatch.setattr(station, "EVERY_S", 0.01)
    caplog.set_level(logging.INFO, logger="station")

    def logged(start: str) -> int:
        return sum(
            record.name == "station" and record.getMessage().startswith(start)
            for record in caplog.records
        )

    program = asyncio.create_task(station.main())
    try:
        await wait_until(lambda: logged("battery ") and logged("message: "))

        session = simulator.opened[0]
        device = await session._ctx.device()

        async def gone() -> bool:
            return False

        device.link_present = gone
        await wait_until(lambda: logged("the device is back"))
        assert logged("the device is gone") == 1

        reports, messages = logged("battery "), logged("message: ")
        await wait_until(lambda: logged("battery ") > reports and logged("message: ") > messages)
    finally:
        await _stop(program)


# -- the cookbook --------------------------------------------------------------------------


def test_the_cookbook_shows_each_example_as_it_is() -> None:
    """The program that a reader copies from the cookbook is the program that ran here.

    The cookbook shows a file without its licence line, which is the first line of the
    file.
    """
    cookbook = COOKBOOK.read_text(encoding="utf-8")
    for path in sorted(EXAMPLES.glob("*.py")):
        licence, _, program = path.read_text(encoding="utf-8").partition("\n")
        assert licence == "# SPDX-License-Identifier: Apache-2.0"
        assert f"```python\n{program}```\n" in cookbook, (
            f"the cookbook does not show examples/{path.name} as it is"
        )
        assert f"(../../examples/{path.name})" in cookbook, (
            f"the cookbook has no link to examples/{path.name}"
        )


def test_each_example_has_a_test_that_runs_it() -> None:
    """An example that somebody adds later is not in the cookbook before it ran here."""
    tests = [name for name in globals() if name.startswith("test_")]
    for path in sorted(EXAMPLES.glob("*.py")):
        assert any(name.startswith(f"test_{path.stem}_") for name in tests), (
            f"no test runs examples/{path.name}"
        )
