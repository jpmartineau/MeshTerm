# SPDX-License-Identifier: Apache-2.0
"""Tests for the Python interface: one session that runs the commands of the command line.

A session promises four things to the program that uses it. It answers with the document
of ``--json``. It checks a command with the code of the command line. It prints nothing
and configures nothing in the process. It gives the process back as it found it. Each test
here holds one of them, against the simulator, in a directory of its own.

The sweep that compares a session with ``--json`` for each registered command is in
:mod:`tests.test_api_contract`.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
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
from meshterm.core.selection import DeviceSelectionError
from meshterm.tools.base import Tool, ToolResult
from meshterm.ui import fields
from meshterm.ui.report import Listing
from meshterm.ui.surface import PromptRefused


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


@pytest.mark.parametrize(
    ("words", "options", "why"),
    [
        ((), {}, "give the command"),
        (("nope",), {}, "no command 'nope'"),
        ((7,), {}, "no command 7"),
        (("chat",), {}, "chat needs one of: history, list, send"),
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
