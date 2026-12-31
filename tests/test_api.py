# SPDX-License-Identifier: Apache-2.0
"""Tests for the Python interface: one session that runs the commands of the command line.

A session promises six things to the program that uses it. It answers with the document
of ``--json``. It checks a command with the code of the command line. It prints nothing
and configures nothing in the process. It gives the process back as it found it. It gives
what the device hears, one record at a time, and it stores what it gives. It knows when the
connection drops, and it says so. Each test here holds one of them, against the simulator,
in a directory of its own.

The sweep that compares a session with ``--json`` for each registered command is in
:mod:`tests.test_api_contract`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import typer

from meshterm import api, context
from meshterm.api import Session
from meshterm.core import exitcodes, preferences, transmit_gate
from meshterm.core.connection import DeviceCommandError
from meshterm.core.device_config import DeviceConfigError
from meshterm.core.instancelock import hold_instance_lock
from meshterm.core.models import Contact
from meshterm.core.selection import DeviceSelectionError
from meshterm.services import device_state, link_watch
from meshterm.tools.base import Tool, ToolResult
from meshterm.tools.chat import live_messages
from meshterm.tools.monitor import live_packets
from meshterm.ui import fields
from meshterm.ui.report import Listing
from meshterm.ui.surface import PromptRefused
from tests.conftest import wait_until


@pytest.fixture()
async def mesh(tmp_path: Path):  # noqa: ANN201 - an async generator fixture
    """An open session on the simulator, in a directory that only this test uses."""
    async with Session(mock=True, home=tmp_path / "home") as session:
        yield session


class _Scripted(Tool):
    """A tool that does what the test says: it raises an error, or it returns a result."""

    name = "scripted"

    def __init__(self, outcome: BaseException | ToolResult) -> None:
        """Keep the outcome that :meth:`run` must produce."""
        self.outcome = outcome

    async def run(self, ctx: Any, params: dict[str, Any]) -> ToolResult:
        """Raise the scripted error, or return the scripted result."""
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _script(monkeypatch: pytest.MonkeyPatch, outcome: BaseException | ToolResult) -> None:
    """Make the next command of a session a tool with a known outcome."""
    monkeypatch.setattr(api, "_parse", lambda words, options: (_Scripted(outcome), {}))


class _Acting(Tool):
    """A tool whose work is a function of the test, which gets the context of the session."""

    name = "acting"

    def __init__(self, work: Any) -> None:
        """Keep the function that :meth:`run` awaits."""
        self.work = work

    async def run(self, ctx: Any, params: dict[str, Any]) -> ToolResult:
        """Do the work of the test, then answer with nothing."""
        await self.work(ctx)
        return ToolResult()


def _act(monkeypatch: pytest.MonkeyPatch, work: Any) -> None:
    """Make the next command of a session do the work that the test gives."""
    monkeypatch.setattr(api, "_parse", lambda words, options: (_Acting(work), {}))


@pytest.fixture()
async def watched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201 - a generator
    """An open session whose watch asks the connection many times each second.

    The watch reads its period each time it waits. The period changes before the session
    opens, because the first wait starts when the session opens.
    """
    monkeypatch.setattr(link_watch, "LIVENESS_POLL_S", 0.01)
    monkeypatch.setattr(link_watch, "LIVENESS_CONFIRM_S", 0.0)
    async with Session(mock=True, home=tmp_path / "home") as session:
        yield session


async def _take(stream: AsyncIterator[dict[str, Any]], count: int = 1) -> list[dict[str, Any]]:
    """Read the first records of a stream, and close it. A stream that gives none fails."""

    async def read() -> list[dict[str, Any]]:
        taken: list[dict[str, Any]] = []
        async with aclosing(stream):
            async for record in stream:
                taken.append(record)
                if len(taken) == count:
                    break
        return taken

    return await asyncio.wait_for(read(), timeout=5.0)


async def _unplug(session: Session) -> None:
    """Make the open connection of a session answer that its link is gone."""
    device = await session._ctx.device()

    async def gone() -> bool:
        return False

    device.link_present = gone


def _wrapped_loss() -> DeviceCommandError:
    """A failed command whose cause is a dropped link, as a send method reports it."""
    try:
        try:
            raise ConnectionResetError("the port is gone")
        except ConnectionResetError as cause:
            raise DeviceCommandError("the send failed") from cause
    except DeviceCommandError as error:
        return error


def _words(*words: Any, **options: Any) -> list[str]:
    """The words that a call gives to the parser of the command line."""
    command, name, arguments = api._command(words)
    return api._argv(command, name, options, arguments)


def _commands() -> list[tuple[str, Any]]:
    """Each subcommand of the command line, at each depth, with its full name."""
    found: list[tuple[str, Any]] = []

    def walk(command: Any, prefix: str) -> None:
        for name, sub in getattr(command, "commands", {}).items():
            here = f"{prefix} {name}".strip()
            found.append((here, sub))
            walk(sub, here)

    walk(api._commands(), "")
    return found


# -- the interface ---------------------------------------------------------------------


def test_the_public_names_are_the_whole_interface() -> None:
    """Each name that the module defines without an underscore is a promise.

    ``__all__`` is the list that the guide gives. A class that is added to the module and
    not to the list is public by accident: a program can import it, and no document says
    what it does.
    """
    defined = {
        name
        for name, value in vars(api).items()
        if not name.startswith("_") and getattr(value, "__module__", None) == api.__name__
    }
    assert defined == set(api.__all__)


def test_each_error_has_the_exit_status_of_the_command_line() -> None:
    """A program that moves from a script to a session keeps its own branches.

    A script reads ``$?``. The error classes carry the same numbers, so the question "is a
    retry useful?" has one answer in both places.
    """
    assert api.Failure.exit_code == exitcodes.FAILURE
    assert api.UsageError.exit_code == exitcodes.USAGE
    assert api.NoDevice.exit_code == exitcodes.NO_DEVICE
    assert api.DeviceError.exit_code == exitcodes.DEVICE
    assert api.LinkLost.exit_code == exitcodes.DEVICE
    assert issubclass(api.LinkLost, api.DeviceError)
    for error in (api.Failure, api.UsageError, api.NoDevice, api.DeviceError):
        assert issubclass(error, api.Error)


# -- the answer ------------------------------------------------------------------------


async def test_a_command_answers_with_the_document_of_the_json_face(mesh: Session) -> None:
    """A listing is a list and the facts about one thing are a dictionary, with no wrapper."""
    contacts = await mesh.run("contacts", sort="name")
    assert contacts.exit_code == exitcodes.OK
    assert not contacts.nothing_to_report
    assert [row["node"]["name"] for row in contacts.data] == sorted(
        row["node"]["name"] for row in contacts.data
    )

    info = await mesh.run("info")
    assert isinstance(info.data, dict)
    assert info.data["name"]


async def test_a_session_keeps_one_connection_for_all_its_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This is the reason for a session: the second command does not connect again."""
    made: list[object] = []
    make_device = context.make_device

    def counted(**kwargs: Any) -> object:
        made.append(make_device(**kwargs))
        return made[-1]

    monkeypatch.setattr(context, "make_device", counted)
    async with Session(mock=True, home=tmp_path / "home") as session:
        assert made == []  # a session that runs nothing never opens a connection
        await session.run("info")
        await session.run("contacts")
        await session.run("info")
    assert len(made) == 1


async def test_nothing_to_report_is_an_answer_and_not_an_error(mesh: Session) -> None:
    """An empty list is a result. A program asks about it and does not catch it."""
    answer = await mesh.run("mute", "list")
    assert answer.nothing_to_report
    assert answer.exit_code == exitcodes.NO_RESULT
    assert answer.data == []


async def test_what_a_command_says_comes_back_with_its_answer(mesh: Session) -> None:
    """The closing line and the notes are data for the caller, as plain text."""
    answer = await mesh.run("trace", target="Alice")
    assert answer.message is not None
    assert "traced Alice" in answer.message
    assert answer.notes  # where the trace turned, which the command line says on stderr
    for line in (answer.message, *answer.notes):
        assert "[" not in line  # no console markup reaches a program

    # A command with nothing to say has no closing line, and that is not an empty string.
    assert (await mesh.run("chat", "send", "hello", channel=0)).message is None


async def test_two_tasks_run_one_command_at_a_time(mesh: Session) -> None:
    """A device has one command channel, so a second call waits and does not fail."""
    info, contacts = await asyncio.gather(mesh.run("info"), mesh.run("contacts"))
    assert isinstance(info.data, dict)
    assert isinstance(contacts.data, list)


# -- the words -------------------------------------------------------------------------


def test_a_keyword_is_the_long_option_of_the_command_line() -> None:
    """One rule changes a keyword into an option, so no command needs a table of its own."""
    assert _words("contacts", sort="heard") == ["--sort=heard"]
    assert _words("contacts", sort=None) == []
    assert _words("chat", "history", channel=0, limit=3) == ["--channel=0", "--limit=3"]
    assert _words("contacts", "sweep", dry_run=True) == ["--dry-run"]
    assert _words("contacts", "sweep", dry_run=False) == []
    assert _words("contacts", "sweep", type=["companion", "repeater"]) == [
        "--type=companion",
        "--type=repeater",
    ]
    assert _words("channels", "import", file=Path("mesh.json")) == ["--file=mesh.json"]


def test_a_switch_takes_true_or_false_under_both_of_its_names() -> None:
    """``ble=False`` and ``no_ble=True`` say the same thing, as the two flags do."""
    assert _words("devices", ble=True) == ["--ble"]
    assert _words("devices", ble=False) == ["--no-ble"]
    assert _words("devices", no_ble=True) == ["--no-ble"]
    assert _words("devices", no_ble=False) == ["--ble"]


def test_every_switch_that_is_on_by_default_can_be_switched_off() -> None:
    """``False`` for a switch with no ``--no-...`` form leaves the switch out.

    That is correct only while such a switch is off by default. A switch that is on by
    default and has no second form would stay on when the caller said ``False``, with no
    error. Thus each such switch must have the second form.
    """
    stuck = [
        f"{name} {param.opts[0]}"
        for name, command in _commands()
        for param in command.params
        if param.param_type_name == "option"
        and param.is_flag
        and param.default is True
        and not param.secondary_opts
    ]
    assert stuck == []


def test_every_option_has_a_long_name_for_a_keyword_to_reach() -> None:
    """A keyword becomes ``--name``, so an option with only ``-n`` has no keyword."""
    short_only = [
        f"{name} {param.opts[0]}"
        for name, command in _commands()
        for param in command.params
        if param.param_type_name == "option"
        and not any(flag.startswith("--") for flag in param.opts)
    ]
    assert short_only == []


def test_every_option_takes_one_value_so_the_value_can_be_joined_to_it() -> None:
    """``--to=value`` is one word, which is why a value cannot be read as an option.

    An option that takes two values has no such form. If one is added, the session needs a
    rule for it, and this test fails before a program finds the gap.
    """
    wide = [
        f"{name} {param.opts[0]}"
        for name, command in _commands()
        for param in command.params
        if param.param_type_name == "option" and not param.is_flag and param.nargs != 1
    ]
    assert wide == []


async def test_text_from_the_mesh_is_never_read_as_an_option(mesh: Session) -> None:
    """A bot repeats what it hears. What it hears must not choose what the bot does.

    On a shell, ``meshterm chat send --help`` prints the help and sends nothing. In a
    session, the first argument is the message, and the message is sent as it is.
    """
    assert _words("chat", "send", "--help", channel=0) == ["--channel=0", "--", "--help"]

    await mesh.run("chat", "send", "--channel=5 hello", channel=0)
    history = await mesh.run("chat", "history", channel=0)
    assert history.data[-1]["text"] == "--channel=5 hello"

    # The value of a keyword is joined to its option, so it stays a value too.
    with pytest.raises(api.UsageError, match="no contact matches '--channel=0'"):
        await mesh.run("chat", "send", "hi", to="--channel=0")


async def test_a_message_that_is_too_long_is_a_usage_error_of_a_session(mesh: Session) -> None:
    """A bot that repeats a long text learns that the text did not go out.

    The subcommand of the command line counts the bytes, and a session runs that
    subcommand. Thus the refusal comes before the session opens a connection, and nothing
    is transmitted.
    """
    with pytest.raises(api.UsageError, match="131 bytes long, and a channel message holds 130"):
        await mesh.run("chat", "send", "x" * 131, channel=0)
    with pytest.raises(api.UsageError, match="151 bytes long, and a direct message holds 150"):
        await mesh.run("chat", "send", "x" * 151, to="Alice")
    with pytest.raises(api.UsageError, match="a direct message holds 150"):
        await mesh.run("courier", "queue", "Alice", "x" * 151)
    assert not mesh._ctx.is_connected

    sent = await mesh.run("chat", "send", "x" * 130, channel=0)
    assert sent.data["sent"] is True
    device = await mesh._ctx.device()
    assert [text for _slot, text, _scope in device.sent_channel] == ["x" * 130]


@pytest.mark.parametrize(
    ("words", "options", "why"),
    [
        ((), {}, "give the command"),
        (("nope",), {}, "no command 'nope'"),
        ((7,), {}, "no command 7"),
        (("chat",), {}, "chat needs one of: history, list, listen, send"),
        (("contacts",), {"bogus": 1}, "contacts has no option --bogus"),
        (("contacts",), {"help": True}, "contacts has no option --help"),
        (("contacts",), {"json": True}, "contacts has no option --json"),
        (("contacts",), {"from_": 1}, "contacts has no option --from"),
        (("contacts",), {"sort": "bogus"}, "--sort must be one of"),
        (("contacts",), {"sort": ["name"]}, "--sort takes text or a number, not list"),
        (("contacts", "sweep"), {"dry_run": "yes"}, "--dry-run is a switch"),
        (("chat", "history"), {"channel": True}, "--channel takes text or a number, not bool"),
        (("chat", "history"), {"limit": "many"}, "limit"),
        (("chat", "send", b"raw"), {"channel": 0}, "an argument takes text or a number"),
        (("chat", "send"), {"channel": 0}, "Missing argument 'text'"),
        (("chat", "send", "hi"), {}, "exactly one of --to / --channel"),
        (("trace",), {}, "--target"),
    ],
    ids=lambda value: str(value)[:40],
)
async def test_a_command_that_is_not_written_correctly_is_a_usage_error(
    mesh: Session, words: tuple, options: dict, why: str
) -> None:
    """The parser of the command line refuses it, in its own words, and nothing runs."""
    with pytest.raises(api.UsageError, match=why) as caught:
        await mesh.run(*words, **options)
    assert caught.value.exit_code == exitcodes.USAGE


async def test_a_command_about_the_terminal_is_not_a_command_of_a_session(
    mesh: Session,
) -> None:
    """``emulate``, ``platform``, and ``specimen`` draw on a terminal and state no report.

    The test finds them by the rule that the session uses (the command-line module defines
    them itself) and holds the result to a list. A fourth command of this kind is then a
    decision, and not something that a session starts to run because nobody looked.
    """
    for_a_terminal = {
        name
        for name, command in api._commands().commands.items()
        if getattr(command.callback, "__module__", None) == "meshterm.cli"
    }
    assert for_a_terminal == {"emulate", "platform", "specimen"}
    for name in sorted(for_a_terminal):
        with pytest.raises(api.UsageError, match="only on the command line"):
            await mesh.run(name)


# -- the errors ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (DeviceSelectionError("two devices are attached"), api.NoDevice),
        (DeviceCommandError("no reply from Alice"), api.DeviceError),
        (DeviceConfigError("no setting named bogus"), api.Failure),
        (preferences.PreferenceError("out of range"), api.Failure),
        (PromptRefused("the command asked a question"), api.UsageError),
        (typer.BadParameter("no contact matches 'Zed'"), api.UsageError),
        (typer.Exit(exitcodes.DEVICE), api.DeviceError),
        (typer.Abort(), api.Failure),
        (ConnectionResetError("the port is gone"), api.LinkLost),
        (_wrapped_loss(), api.LinkLost),
    ],
    ids=lambda value: getattr(value, "__name__", type(value).__name__),
)
async def test_a_failure_is_one_of_the_four_errors(
    mesh: Session,
    monkeypatch: pytest.MonkeyPatch,
    raised: BaseException,
    expected: type[api.Error],
) -> None:
    """Each failure that the command line gives an exit status to is an error with that status.

    The mapping is the one of ``run_tool_command``. If the two were different, a program
    would branch one way as a script and another way as a session.
    """
    _script(monkeypatch, raised)
    with pytest.raises(expected) as caught:
        await mesh.run("scripted")
    assert type(caught.value) is expected
    assert caught.value.exit_code == expected.exit_code


async def test_a_fault_of_the_program_is_not_dressed_as_an_error_of_the_session(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bug must look like a bug. The four errors are for what a program can act on."""
    _script(monkeypatch, RuntimeError("a bug"))
    with pytest.raises(RuntimeError, match="a bug") as caught:
        await mesh.run("scripted")
    assert not isinstance(caught.value, api.Error)


async def test_a_tool_that_stops_with_nothing_to_report_gives_an_answer(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exit with status 5 from inside a tool is the same report as a result with it."""
    _script(monkeypatch, typer.Exit(exitcodes.NO_RESULT))
    answer = await mesh.run("scripted")
    assert answer.nothing_to_report
    assert answer.data is None


async def test_a_failure_that_has_a_document_carries_it(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sweep that could remove nothing fails, and its document says which rows failed.

    On the command line the document is on stdout and the failure is in ``$?``. A session
    has one channel, the error, so the error carries the answer.
    """
    report = (Listing(key="rows", columns=(fields.integer("index", "ROW"),), rows=[{"index": 3}]),)
    _script(
        monkeypatch,
        ToolResult(message="[err]✗[/err] 0 of 1 archived", report=report, exit_code=4),
    )
    with pytest.raises(api.DeviceError, match="0 of 1 archived") as caught:
        await mesh.run("scripted")
    assert caught.value.answer is not None
    assert caught.value.answer.data == [{"index": 3}]
    assert caught.value.answer.message == "✗ 0 of 1 archived"


async def test_after_a_lost_link_the_next_command_connects_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session lets go of the dead connection, so it does not talk to it again."""
    made: list[object] = []
    make_device = context.make_device

    def counted(**kwargs: Any) -> object:
        made.append(make_device(**kwargs))
        return made[-1]

    monkeypatch.setattr(context, "make_device", counted)
    async with Session(mock=True, home=tmp_path / "home") as session:
        await session.run("info")
        with monkeypatch.context() as patch:
            patch.setattr(api, "_parse", lambda w, o: (_Scripted(ConnectionResetError("gone")), {}))
            with pytest.raises(api.LinkLost, match="connection to the device was lost"):
                await session.run("scripted")
        answer = await session.run("info")
    assert answer.data["name"]
    assert len(made) == 2


# -- the process -----------------------------------------------------------------------


async def test_a_session_prints_nothing(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """The stdout and the stderr of the process belong to the program, also on a failure."""
    capfd.readouterr()
    async with Session(mock=True, home=tmp_path / "home") as session:
        await session.run("contacts")
        await session.run("about")
        await session.run("chat", "send", "hello", channel=0)
        await session.run("monitor", seconds=1)
        for words in (("nope",), ("chat", "send"), ("trace",), ("contacts", "sweep")):
            with pytest.raises(api.UsageError):
                await session.run(*words)
    assert capfd.readouterr() == ("", "")


async def test_a_session_configures_no_logging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root logger and the log file belong to the application, not to a library.

    The one thing that a session adds is a handler that does nothing, on the logger of
    MeshTerm, and only when that logger has no handler. Without it, Python sends each
    warning of a program with no logging to stderr.
    """
    root = logging.getLogger()
    meshterm = logging.getLogger("meshterm")
    monkeypatch.setattr(meshterm, "handlers", [])
    before = (list(root.handlers), root.level, meshterm.level, meshterm.propagate)

    async with Session(mock=True, home=tmp_path / "home") as session:
        await session.run("info")

    assert (list(root.handlers), root.level, meshterm.level, meshterm.propagate) == before
    assert [type(handler) for handler in meshterm.handlers] == [logging.NullHandler]
    assert not (tmp_path / "home" / "meshterm.log").exists()


def test_the_radio_library_leaves_the_root_logger_alone() -> None:
    """A session has no guard against a library that configures the root logger.

    The ``meshcore`` client once called ``logging.basicConfig`` when it was imported, which
    put a stream handler on the root logger. No version that MeshTerm accepts does this. If
    a later version does it again, a session starts to print, and this test says why.
    """
    code = (
        "import logging, meshcore\n"
        "root = logging.getLogger()\n"
        "assert not root.handlers and root.level == logging.WARNING, (root.handlers, root.level)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


async def test_a_closed_session_gives_the_process_back_as_it_was(tmp_path: Path) -> None:
    """The preferences, the transmit clock, and the directory are as before the session."""
    home = tmp_path / "home"
    installed = preferences.current()

    async with Session(mock=True, home=home):
        assert transmit_gate.current().paced
        assert preferences.current() is not installed

    assert not transmit_gate.current().paced
    assert preferences.current() is installed
    with hold_instance_lock(home):  # the directory is free again
        pass
    async with Session(mock=True, home=home):  # and a new session can open
        pass


async def test_a_directory_that_another_meshterm_holds_is_refused(tmp_path: Path) -> None:
    """Two programs that write the same files write over each other, so the second stops.

    The error names the directory and the way out, in the terms of a program. The session
    that could not open changes nothing in the process.
    """
    home = tmp_path / "home"
    installed = preferences.current()
    with hold_instance_lock(home):
        with pytest.raises(api.Failure, match=r"Session\(home=") as caught:
            async with Session(mock=True, home=home):
                pass  # pragma: no cover - the block must not start
    assert str(home) in str(caught.value)
    assert preferences.current() is installed
    assert not transmit_gate.current().paced
    async with Session(mock=True, home=home):
        pass


async def test_a_second_session_in_the_process_is_refused(tmp_path: Path) -> None:
    """The preferences and the transmit clock are one for each process, so is the session."""
    async with Session(mock=True, home=tmp_path / "one"):
        with pytest.raises(api.Failure, match="open in this process already"):
            async with Session(mock=True, home=tmp_path / "two"):
                pass  # pragma: no cover - the block must not start
    async with Session(mock=True, home=tmp_path / "two"):
        pass


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        ({"mock": True, "port": "COM7"}, "mock and port name different devices"),
        ({"spi": True, "port": "COM7"}, "spi and port name different devices"),
        ({"mock": True, "profile": "yagi"}, "no device profile named 'yagi'"),
    ],
    ids=["mock-and-port", "spi-and-port", "unknown-profile"],
)
async def test_arguments_that_cannot_be_true_are_refused_before_anything_opens(
    tmp_path: Path, arguments: dict, why: str
) -> None:
    """A session that names two devices, or a profile that does not exist, never opens."""
    with pytest.raises(api.UsageError, match=why):
        async with Session(home=tmp_path / "home", **arguments):
            pass  # pragma: no cover - the block must not start
    async with Session(mock=True, home=tmp_path / "home"):  # nothing was left held
        pass


async def test_a_command_outside_the_block_is_a_fault_of_the_program(tmp_path: Path) -> None:
    """A session that is not open has no connection to run a command on."""
    session = Session(mock=True, home=tmp_path / "home")
    with pytest.raises(RuntimeError, match="not open"):
        await session.run("info")
    async with session:
        await session.run("info")
    with pytest.raises(RuntimeError, match="closed"):
        await session.run("info")


# -- the mesh --------------------------------------------------------------------------


async def test_a_session_waits_its_turn_to_transmit(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loop of commands cannot become a burst on the mesh.

    In the menu, a countdown makes the user wait between two transmissions. A session has
    no user to show a countdown to, so it does the wait itself and then sends. The test
    replaces the wait, so it records the delay and takes no time.
    """
    waits: list[float] = []

    async def sleep(delay: float) -> None:
        waits.append(delay)
        transmit_gate.current().reset()

    monkeypatch.setattr(transmit_gate, "asyncio", SimpleNamespace(sleep=sleep))

    await mesh.run("trace", target="Alice")
    assert waits == []  # nothing went out before it, so the first trace owes nothing

    await mesh.run("trace", target="Alice")
    assert [round(delay) for delay in waits] == [round(mesh._ctx.preferences.trace_cooldown_s)]


# -- the streams -----------------------------------------------------------------------


def _json_keys(listing: Listing) -> list[str]:
    """The keys of one record of a live listing on the JSON face, in their order."""
    return [column.key for column in listing.columns if column.json is not None]


async def test_a_packet_stream_gives_the_records_of_the_json_stream(mesh: Session) -> None:
    """A record of :meth:`Session.packets` is one line of ``monitor --json``.

    The keys and their order are those of the listing that the command streams. The values
    are plain values that ``json`` can write again, with no object of MeshTerm in them.
    """
    first, second = await _take(mesh.packets(), 2)
    assert list(first) == _json_keys(live_packets())
    assert list(second) == list(first)
    assert first["node"]["name"] == "Yagi-Repeater"
    assert json.loads(json.dumps(first)) == first


async def test_a_message_stream_gives_each_message_that_arrives(mesh: Session) -> None:
    """A record of :meth:`Session.messages` has the shape of the live message stream."""
    (message,) = await _take(mesh.messages())
    assert list(message) == _json_keys(live_messages())
    assert message["text"].startswith("hello from ")
    assert message["direction"] == "in"
    assert message["channel"] is None  # the simulator sends a direct message
    assert message["node"]["hash"]
    assert json.loads(json.dumps(message)) == message


async def test_a_session_does_not_answer_with_an_old_list_of_contacts(mesh: Session) -> None:
    """A session that stays open reads the contacts again when its copy is old.

    The menu answers a screen at once with the list that it has, and it reads the device
    in the background, because a screen must not wait. In a session, that gave the list of
    the call before, however long ago that call was. The hardware check found it on
    2026-12-30: a radio with 350 contacts answered ``contacts`` in 16 ms.
    """
    names = [row["node"]["name"] for row in (await mesh.run("contacts")).data]
    assert "Newcomer" not in names
    device = await mesh._ctx.device()
    # The radio heard an advert and added the node. No command of the session did it.
    await device.add_contact(Contact(name="Newcomer", public_key="5e" * 32))
    names = [row["node"]["name"] for row in (await mesh.run("contacts")).data]
    assert "Newcomer" not in names  # a copy of a moment ago is not read again
    mesh._ctx.devstate._contacts_at -= device_state._CONTACTS_TTL_S + 1
    names = [row["node"]["name"] for row in (await mesh.run("contacts")).data]
    assert "Newcomer" in names


async def test_a_session_hears_nothing_until_a_stream_asks(mesh: Session) -> None:
    """A program that only runs commands does not take the messages from the device."""
    await mesh.run("info")
    ctx = mesh._ctx
    assert not ctx.events.active
    assert not ctx.chat.active
    assert not ctx.monitor.active


async def test_a_session_that_listens_stores_what_it_gives(mesh: Session) -> None:
    """The message that a stream gave is in the history, where the menu finds it.

    A device gives a waiting message one time only. If a session took it and did not store
    it, no later run of MeshTerm would show it.
    """
    (message,) = await _take(mesh.messages())
    await mesh._ctx.chat._queue.join()  # the worker of the chat service files it
    contacts = (await mesh.run("contacts")).data
    sender = next(c for c in contacts if c["node"]["key"].startswith(message["node"]["hash"]))
    history = (await mesh.run("chat", "history", to=sender["node"]["name"])).data
    assert message["text"] in [row["text"] for row in history]


async def test_a_packet_stream_also_makes_the_session_store_the_messages(mesh: Session) -> None:
    """Each stream starts both kinds of storage, whichever kind it reads.

    When the session listens, it takes the waiting messages from the device, also when the
    program asked only for packets. Thus the message storage must run too.
    """
    await _take(mesh.packets())
    assert mesh._ctx.monitor.active
    assert mesh._ctx.chat.active


async def test_a_command_does_not_stop_a_session_from_listening(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command that stops the packet storage does not end it. The session starts it again."""
    await _take(mesh.packets())

    async def stop_the_storage(ctx: Any) -> None:
        await ctx.monitor.stop()

    _act(monkeypatch, stop_the_storage)
    await mesh.run("acting")
    assert mesh._ctx.monitor.active


async def test_a_capture_stores_the_messages_that_arrive_in_its_window(mesh: Session) -> None:
    """``monitor`` prints only packets, and it stores the messages also.

    While a capture listens, the device gives its waiting messages, and it deletes each
    message that it gives. Before, nothing stored a message during a capture, so the menu
    never showed it. The hardware check found it on 2026-12-30.
    """
    await mesh.run("monitor", seconds=1)
    assert mesh._ctx.repo.last_chat_messages()


async def _listen_and(mesh: Session, monkeypatch: pytest.MonkeyPatch, work: Any = None) -> tuple:
    """Run one command that enters the listening block, and return what ran in the block."""
    inside: list[tuple[bool, bool, bool]] = []

    async def listen(ctx: Any) -> None:
        async with ctx.listening():
            inside.append((ctx.events.active, ctx.monitor.active, ctx.chat.active))
            if work is not None:
                await work(ctx)

    _act(monkeypatch, listen)
    await mesh.run("acting")
    return inside[0]


def _running(mesh: Session) -> tuple[bool, bool, bool]:
    """Whether the hub, the packet storage, and the message storage run."""
    ctx = mesh._ctx
    return ctx.events.active, ctx.monitor.active, ctx.chat.active


async def test_the_listening_block_puts_back_what_it_found(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command that listens for a time does not make its session listen from then on.

    The hub stops with the block. Thus the device keeps the messages that arrive later
    for the next program that asks.
    """
    assert await _listen_and(mesh, monkeypatch) == (True, True, True)
    assert _running(mesh) == (False, False, False)


async def test_the_listening_block_leaves_a_session_that_listens_as_it_was(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The block stops only what it started, so the storage of the session has no gap."""
    await _take(mesh.packets())
    storage = mesh._ctx.chat._run_id
    await _listen_and(mesh, monkeypatch)
    assert _running(mesh) == (True, True, True)
    assert mesh._ctx.chat._run_id == storage  # the same storage, not one that started again


async def test_the_listening_block_stores_a_message_that_waits_at_its_end(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The block does not stop the storage while a message that the device gave waits.

    The worker of the chat service stores a message a moment after the hub gave it. A stop
    cancels the worker. Thus the block lets the worker end its work first.
    """
    from meshterm.services.chat_service import ChatService

    with_the_worker = asyncio.Event()
    the_stop_waits = asyncio.Event()
    listed = ChatService._is_listed
    settle = ChatService.settle

    async def held(self: ChatService, *args: Any) -> bool:
        with_the_worker.set()
        await the_stop_waits.wait()
        return await listed(self, *args)

    async def settle_and_say_so(self: ChatService, *args: Any) -> None:
        the_stop_waits.set()
        await settle(self, *args)

    monkeypatch.setattr(ChatService, "_is_listed", held)
    monkeypatch.setattr(ChatService, "settle", settle_and_say_so)

    async def until_a_message_is_with_the_worker(ctx: Any) -> None:
        await asyncio.wait_for(with_the_worker.wait(), timeout=5.0)

    await _listen_and(mesh, monkeypatch, until_a_message_is_with_the_worker)
    assert mesh._ctx.repo.last_chat_messages()


async def test_a_drop_in_the_listening_block_does_not_make_the_session_listen(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reconnect starts again what ran before the block, not what the block started."""

    async def the_link_drops(ctx: Any) -> None:
        await ctx.release_link()

    await _listen_and(mesh, monkeypatch, the_link_drops)
    assert mesh._ctx._resume_intent == (False, False, False)


async def test_two_streams_each_get_every_record(mesh: Session) -> None:
    """A stream does not take a record away from another stream."""
    first, second = await asyncio.gather(_take(mesh.packets(), 3), _take(mesh.packets(), 3))
    assert [record["node"]["hash"] for record in first] == [r["node"]["hash"] for r in second]


async def test_a_stream_ends_when_the_session_closes(tmp_path: Path) -> None:
    """A task that reads a stream does not wait for a session that is gone."""
    seen: list[dict[str, Any]] = []

    async def read(session: Session) -> None:
        async for record in session.messages():
            seen.append(record)

    async with Session(mock=True, home=tmp_path / "home") as session:
        reader = asyncio.ensure_future(read(session))
        await wait_until(lambda: seen)
    await asyncio.wait_for(reader, timeout=5.0)  # it ended, and with no error


async def test_a_stream_that_nobody_reads_drops_its_oldest_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A program that keeps a stream and stops its loop does not fill its own memory."""
    monkeypatch.setattr(api, "_STREAM_BACKLOG", 3)
    heard = api._Heard()
    for number in range(5):
        heard.add({"n": number})
    assert heard.dropped == 2
    assert [(await heard.next())["n"] for _ in range(3)] == [2, 3, 4]
    heard.end()
    assert await heard.next() is None


async def test_a_session_that_listens_plays_no_sound(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The chat service plays a sound for a message. In a program, it must play none.

    The second half is the control. The same message plays where a person is there to hear
    it. Thus the silence of the first half is the work of the backend of the session, and
    not of a rule that turns the sound off for this message.
    """
    from meshterm.core.events import MeshEvent
    from meshterm.core.models import Message
    from meshterm.services import sound

    played: list[object] = []
    monkeypatch.setattr(sound.Player, "play", lambda self, path: played.append(path) or True)
    await _take(mesh.packets())  # the session listens from here
    ctx = mesh._ctx

    async def arrive(text: str) -> None:
        # A direct message from Alice, a contact that the user can write to.
        ctx.events.publish(MeshEvent.message_event(Message(text=text, sender="d4e5f6a7")))
        await ctx.chat._queue.join()

    await arrive("one")
    assert not ctx.sound.available
    assert played == []

    monkeypatch.setattr(ctx.ui, "audible", True)
    await arrive("two")
    assert len(played) == 1


# -- the connection --------------------------------------------------------------------


async def test_a_stream_raises_link_lost_when_the_connection_drops(watched: Session) -> None:
    """A program that only waits for a message learns that it waits on a dead link.

    No command fails, because none runs. The watch of the session finds the drop.
    """
    stream = watched.messages()
    async with aclosing(stream):
        await asyncio.wait_for(anext(stream), timeout=5.0)
        await _unplug(watched)
        with pytest.raises(api.LinkLost, match="connection to the device was lost"):
            async for _ in stream:
                pass
    assert not watched._ctx.is_connected
    assert not watched._streams


async def test_a_command_that_runs_stops_when_the_connection_drops(
    watched: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command on a dead link does not run to its own timeout and blame a node."""
    stopped: list[bool] = []

    async def wait_on_a_dead_link(ctx: Any) -> None:
        await _unplug(watched)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(True)

    _act(monkeypatch, wait_on_a_dead_link)
    with pytest.raises(api.LinkLost):
        await asyncio.wait_for(watched.run("acting"), timeout=5.0)
    assert stopped == [True]
    assert not watched._ctx.is_connected


async def test_an_idle_session_lets_go_of_a_connection_that_dropped(watched: Session) -> None:
    """With no command and no stream, the next command still opens a new connection."""
    await watched.run("info")
    await _unplug(watched)
    await wait_until(lambda: not watched._ctx.is_connected)
    assert (await watched.run("info")).data["name"]


async def test_a_caller_that_cancels_a_command_stops_its_work(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The work of a command is a task of its own, and a cancellation must reach it."""
    stopped: list[bool] = []

    async def wait_for_nothing(ctx: Any) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(True)

    _act(monkeypatch, wait_for_nothing)
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(mesh.run("acting"), timeout=0.05)
    assert stopped == [True]
    monkeypatch.undo()
    assert (await mesh.run("info")).data["name"]  # the turn is free again


async def test_reconnect_opens_a_new_connection_and_listens_again(watched: Session) -> None:
    """After a drop, one call brings back the connection and the storage."""
    stream = watched.packets()
    async with aclosing(stream):
        await asyncio.wait_for(anext(stream), timeout=5.0)
        await _unplug(watched)
        with pytest.raises(api.LinkLost):
            async for _ in stream:
                pass
    await watched.reconnect(timeout=5.0)
    ctx = watched._ctx
    assert ctx.is_connected
    assert ctx.events.active and ctx.monitor.active and ctx.chat.active
    assert await _take(watched.packets())  # a new stream gives records again


async def test_reconnect_stops_after_its_timeout_and_says_why(
    watched: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A program can put a limit on the wait, and it gets the last reason."""

    async def refuse(self: Any, *, ble_device: object | None = None) -> None:
        raise DeviceSelectionError("could not open COM7: nothing is there")

    await watched.run("info")
    monkeypatch.setattr(context.AppContext, "reconnect", refuse)
    with pytest.raises(api.NoDevice, match=r"did not come back in 0\.2 s: could not open COM7"):
        await watched.reconnect(timeout=0.2)
    assert not watched._ctx.is_connected


async def test_reconnect_keeps_the_streams_of_a_connection_that_was_alive(mesh: Session) -> None:
    """A program can ask for a new connection at any time, and its loops continue."""
    stream = mesh.packets()
    async with aclosing(stream):
        await asyncio.wait_for(anext(stream), timeout=5.0)
        first = await mesh._ctx.device()
        await mesh.reconnect(timeout=5.0)
        assert await mesh._ctx.device() is not first
        assert await asyncio.wait_for(anext(stream), timeout=5.0)


async def test_a_command_that_restarts_the_device_lets_go_of_the_connection(
    mesh: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command answers, and the session does not keep a link to a board that goes down.

    The next reconnect waits a moment first. A serial port can stay in the list through a
    restart, and a connection that opens at once talks to the board before it goes down.
    """
    settles: list[float] = []

    async def restart(ctx: Any) -> None:
        await ctx.device()
        ctx.announce_reboot()

    async def record(ctx: Any, *, settle_s: float = 0.0, **_: Any) -> None:
        settles.append(settle_s)

    _act(monkeypatch, restart)
    answer = await mesh.run("acting")
    assert answer.exit_code == exitcodes.OK
    assert not mesh._ctx.is_connected
    assert mesh._ctx.take_reboot() is False  # the session used the announcement

    monkeypatch.setattr(link_watch, "reconnect_when_present", record)
    await mesh.reconnect()
    await mesh.reconnect()
    assert settles == [link_watch.REBOOT_SETTLE_S, 0.0]


async def test_the_watch_ends_with_the_session(tmp_path: Path) -> None:
    """A closed session leaves no task that asks a connection that is gone."""
    async with Session(mock=True, home=tmp_path / "home") as session:
        watch = session._watcher
        assert watch is not None and not watch.done()
    assert watch.done()
    assert session._watcher is None
