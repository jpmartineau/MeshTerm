# SPDX-License-Identifier: Apache-2.0
"""The Python interface of MeshTerm: one session that runs the commands of the command line.

This module is for a program that does more than one thing with a device: a bot, a bridge
to another network, a job that sends a message and then reads the answers. Such a program
can call ``meshterm --json`` for each step. But each call opens the connection to the
device and closes it again, and over Bluetooth that takes seconds. A session opens the
connection one time and keeps it::

    import asyncio

    from meshterm.api import Session


    async def main() -> None:
        async with Session() as mesh:
            contacts = await mesh.run("contacts", sort="heard")
            for contact in contacts.data:
                print(contact["node"]["name"])
            await mesh.run("chat", "send", "Hello from Python", channel=0)


    asyncio.run(main())

**Python is a third face of the same answer.** The command line has a face for a person
and a face for a program (``--json``). A session is the face for a program that runs in
the same process. It adds no command of its own, and it has no second vocabulary:

* :meth:`Session.run` takes the words of the command line. ``mesh.run("chat", "send",
  "Hello", channel=0)`` is ``meshterm chat send Hello --channel 0``. The code that checks
  the options of the command line also checks them here.
* :attr:`Answer.data` is the document that ``--json`` prints, as Python values. The guide
  to the command line describes each document, and that description is true here.
* A command that fails raises one of four errors. They match the exit statuses 1 to 4 of
  the command line (refer to :mod:`meshterm.core.exitcodes`).
* :meth:`Session.packets` and :meth:`Session.messages` give what the device hears, one
  record at a time. A record is one line of the stream that ``--json`` prints.

**This module is the whole interface.** Each other module of the package is private. A
release can change a private module without a notice, so import nothing but the names in
``__all__`` below.

**The interface is provisional.** It is new, and nobody used it for long before it was
released. It can change in a release that the changelog names. When that stops, the
changelog says so.

A session is different from a run of the command line in five ways:

* It prints nothing. The stdout and the stderr of the process belong to the program. What
  a command says while it runs comes back in :attr:`Answer.notes`.
* It never asks a question. A command that needs a value that the caller did not give
  raises :class:`UsageError`.
* It holds its directory, as the menu does. A second MeshTerm that uses the same
  directory at the same time writes over the files of the first. Thus a session refuses
  to open when another session or a menu holds the directory.
* It waits its turn to transmit. Each transmission of a node uses air time that each
  other node in range waits for. In the menu, a countdown makes the user wait between two
  transmissions. A session has no user to show a countdown to, so it does the wait itself
  and then sends. Thus a loop of commands cannot become a burst.
* It watches the connection. A run of the command line is over in a moment. A session
  stays open for hours, and a cable that somebody disconnects fails no command. Thus the
  session asks the connection if it is alive, and reports :class:`LinkLost` when it is not.
"""

from __future__ import annotations

import asyncio
import enum
import functools
import io
import logging
import os
from collections import deque
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import typer

from . import cli
from .context import AppContext, build_context
from .core import exitcodes, transmit_gate
from .core.config import Settings
from .core.connection import DeviceCommandError, is_connection_lost
from .core.device_config import DeviceConfigError
from .core.events import EventKind, MeshEvent
from .core.instancelock import InstanceBusy, hold_instance_lock
from .core.preferences import PREFERENCES_FILENAME, PreferenceError, Preferences
from .core.preferences import current as current_preferences
from .core.preferences import install as install_preferences
from .core.selection import ConflictingRadios, DeviceSelectionError, RadioChoice, UnknownProfile
from .persistence.logging import get_logger
from .services import link_watch
from .tools.base import Tool
from .tools.chat import live_messages, message_record
from .tools.monitor import live_packets, packet_record
from .ui import renderers, script
from .ui.renderers import OutputFormat
from .ui.surface import PromptRefused, QuietUi, plain_text

__all__ = [
    "Answer",
    "DeviceError",
    "Error",
    "Failure",
    "LinkLost",
    "NoDevice",
    "Session",
    "UsageError",
]


class Error(Exception):
    """The base of each error that a session raises for a command that did not work.

    A program that only wants to know that a command failed catches this class. A program
    that decides what to do next catches the subclass, because each subclass has a
    different answer to the question "is a retry useful?".

    Attributes:
        exit_code: The exit status with which the command line ends in the same case.
        answer: What the command stated before it failed, for the few commands that state
            a document and also fail (a sweep that could remove none of the contacts that
            it selected). In each other case it is ``None``.
    """

    exit_code: int = exitcodes.FAILURE

    def __init__(self, message: str, *, answer: Answer | None = None) -> None:
        """Keep the message, and the answer of the command when it stated one."""
        super().__init__(message)
        self.answer = answer


class Failure(Error):
    """The command could not do its work, and the same command will fail again.

    Examples are a setting that the device does not have, and a directory that another
    MeshTerm holds. Change what you asked for. This is exit status 1.
    """

    exit_code = exitcodes.FAILURE


class UsageError(Error):
    """The command is not written correctly, and nothing was transmitted.

    Examples are a command or an option that does not exist, a value of the wrong type,
    an argument that is absent, and a command that must ask a question to continue. This
    is exit status 2.
    """

    exit_code = exitcodes.USAGE


class NoDevice(Error):
    """MeshTerm found no device to connect to, or it could not choose between several.

    Nothing was transmitted. A retry is useful only after somebody attaches a device, or
    after the session names one. This is exit status 3.
    """

    exit_code = exitcodes.NO_DEVICE


class DeviceError(Error):
    """MeshTerm reached a device, and the operation failed.

    Examples are a node that did not answer and a password that the node refused. A
    retry can succeed. This is exit status 4.
    """

    exit_code = exitcodes.DEVICE


class LinkLost(DeviceError):
    """The connection to the device dropped.

    The device was disconnected, lost its power, went out of range, or restarted. A
    command that was running did not finish, and this error does not tell you how much of
    it reached the mesh. A stream that was open is over.

    The session lets go of the dead connection. :meth:`Session.reconnect` waits for the
    device and opens a new connection. Without it, the next :meth:`Session.run` tries one
    time to open one.
    """


#: The error for each exit status that reports a failure.
_ERRORS: dict[int, type[Error]] = {
    exitcodes.FAILURE: Failure,
    exitcodes.USAGE: UsageError,
    exitcodes.NO_DEVICE: NoDevice,
    exitcodes.DEVICE: DeviceError,
}

#: The message of :class:`LinkLost`, in the words that the command line uses.
_LINK_LOST = "the connection to the device was lost (it may have been unplugged or powered off)"


@dataclass(frozen=True)
class Answer:
    """What one command answered.

    Attributes:
        data: The document of the command. It is exactly the value that ``json.loads``
            gives for the output of the same command with ``--json``: a ``list`` for a
            listing, a ``dict`` for the facts about one thing. It is ``None`` for a command
            that has no document, which is the case where ``--json`` prints nothing.
        exit_code: ``0``, or ``5`` when the command ran correctly and had nothing to report
            (refer to :attr:`nothing_to_report`). A session reports each other status as an
            error.
        message: The closing line of the command ("sent to Alice"), as plain text. It is
            ``None`` when the command has no closing line.
        notes: The other lines that the command said while it ran, in order, as plain
            text. On the command line they go to stderr. They are for a person or for a
            log, and their words can change in each release. Do not parse them.
    """

    data: Any = None
    exit_code: int = exitcodes.OK
    message: str | None = None
    notes: tuple[str, ...] = ()

    @property
    def nothing_to_report(self) -> bool:
        """Whether the command ran correctly and found nothing.

        An empty list of contacts and a search with no match are examples. This is not a
        failure, so a session does not raise an error for it. It is exit status 5 on the
        command line, where a script reads it before it reads the document.
        """
        return self.exit_code == exitcodes.NO_RESULT


class _Nowhere(io.TextIOBase):
    """A text stream that keeps nothing: the console of a session writes to it.

    A tool states its answer as a report, and the session returns the report as data. But
    a tool can also print directly on the console of its context, for example the live
    records of ``monitor``. A session has no terminal to show them on. A buffer in memory
    would grow for as long as the session stays open, so the stream drops the text.
    """

    encoding = "utf-8"

    def writable(self) -> bool:
        """Say that the stream accepts text."""
        return True

    def write(self, text: str) -> int:
        """Drop the text, and report that all of it was written."""
        return len(text)


#: How many records a stream keeps for a program that did not read them yet. A mesh does
#: not wait for the program that listens to it, and a list with no limit fills the memory
#: of a program that stopped its loop and kept its stream. At a packet each second, this
#: limit is almost three hours.
_STREAM_BACKLOG = 10_000


class _Heard:
    """The records of one stream that the program did not read yet, oldest first.

    A record arrives when the device hears something, and the program reads it when its
    loop comes back. The two do not occur at the same rate, so the records wait here. When
    more than :data:`_STREAM_BACKLOG` wait, the oldest one is dropped. Nothing is lost from
    the database, because the session stores what it hears before a stream gets it.
    """

    def __init__(self) -> None:
        """Make an empty list that is open."""
        self._records: deque[dict[str, Any]] = deque(maxlen=_STREAM_BACKLOG)
        self._changed = asyncio.Event()
        self._over = False
        self._lost = False
        self.dropped = 0

    def add(self, record: dict[str, Any]) -> None:
        """Keep one record, and drop the oldest one if the list is full."""
        if len(self._records) == self._records.maxlen:
            self.dropped += 1
            if self.dropped == 1:
                get_logger().warning(
                    "a stream holds %d records that nobody read; it drops the oldest ones",
                    _STREAM_BACKLOG,
                )
        self._records.append(record)
        self._changed.set()

    def end(self, *, lost: bool = False) -> None:
        """Say that no record comes after the ones that wait.

        Args:
            lost: Whether the cause is a connection that dropped. Then the stream raises
                :class:`LinkLost` after its last record. In the other case, it only stops.
        """
        if not self._over:
            self._over, self._lost = True, lost
            self._changed.set()

    async def next(self) -> dict[str, Any] | None:
        """Wait for the oldest record, and return it.

        Returns:
            The record. ``None`` when the stream ended and no record waits.

        Raises:
            LinkLost: If the connection dropped and no record waits.
        """
        while not self._records:
            if self._over:
                if self._lost:
                    raise LinkLost(_LINK_LOST)
                return None
            self._changed.clear()
            await self._changed.wait()
        return self._records.popleft()


#: The session that is open in this process, if there is one. Refer to :class:`Session` for
#: the reason why there can be only one.
_open_session: Session | None = None


class Session:
    """One open MeshTerm: the files of one directory, and one connection that stays open.

    Use a session only in an ``async with`` block. The block opens the files and takes the
    directory. The connection to the device opens at the first command that needs it, and
    the end of the block closes it::

        async with Session(port="/dev/ttyUSB0") as mesh:
            info = await mesh.run("info")

    The arguments are the global options of the command line, with the same meaning. With
    no argument, a session finds the device as a bare ``meshterm`` does: the device that it
    used last, or the only device that is attached.

    **One session in each process.** The preferences and the clock that keeps the
    transmissions apart belong to the process, so two sessions would share them without a
    notice. A second session that opens while the first is open raises :class:`Failure`.

    **One command at a time.** A device has one command channel. Calls to :meth:`run` from
    two tasks do not fail: the second call waits for the first to end.

    **It listens only when you ask.** A session that only runs commands hears nothing
    between them. The first call to :meth:`packets` or :meth:`messages` makes the session
    listen. From then until it closes, it stores each packet and each message that the
    device hears in the database, as the menu does. It must: a device gives a waiting
    message one time only, so a message that a session took and did not store would be
    lost for the menu too.

    **It does not do the other work of the menu.** A session does not deliver the queued
    messages of the courier, and it sends no scheduled advert.

    **It knows when the connection drops.** A session checks the connection every two
    seconds. When the connection is gone, a command that is running and each open stream
    raise :class:`LinkLost`. :meth:`reconnect` waits for the device to come back.
    """

    def __init__(
        self,
        *,
        port: str | None = None,
        ble: str | None = None,
        ble_pin: str | None = None,
        tcp: str | None = None,
        spi: bool = False,
        profile: str | None = None,
        mock: bool = False,
        home: str | os.PathLike[str] | None = None,
        db: str | os.PathLike[str] | None = None,
    ) -> None:
        """Say which device to use and where the files are. Nothing opens yet.

        Args:
            port: The serial port of the device (``--port``).
            ble: The Bluetooth address of the device (``--ble``).
            ble_pin: The pairing PIN of a Bluetooth device, if it has one (``--ble-pin``).
            tcp: The network address of the device, ``host[:port]`` (``--tcp``).
            spi: Whether to run a node on the radio on the SPI bus of this machine
                (``--spi``).
            profile: The name of a device profile from ``config.toml`` (``--profile``).
            mock: Whether to use the simulator and no hardware (``--mock``). The simulator
                invents nodes, so give it a ``home`` of its own.
            home: The directory for the configuration and the data. The default is the
                directory of the user, which ``$MESHTERM_HOME`` can change. A program that
                runs beside the menu of the same user must give a directory of its own.
            db: The database file (``--db``). The default is the database in ``home``.
        """
        self._choice = RadioChoice(
            profile=profile,
            port=port,
            ble=ble,
            ble_pin=ble_pin,
            tcp=tcp,
            spi=spi,
            mock=mock,
        )
        self._home = Path(home) if home is not None else None
        self._db = Path(db) if db is not None else None
        self._ctx: AppContext | None = None
        self._ui: QuietUi | None = None
        self._busy: asyncio.Lock | None = None
        self._closing = ExitStack()
        # The watch on the connection (refer to _watch). ``_down`` is set from the moment
        # the watch finds the link gone until the session let go of it.
        self._watcher: asyncio.Future | None = None
        self._down = asyncio.Event()
        # Whether the device restarts because a command of this session told it to. Then
        # the next reconnect gives the board time to go down before it tries.
        self._restarting = False
        # The open streams, and whether the session stores what the device hears.
        self._streams: set[_Heard] = set()
        self._listening = False

    async def __aenter__(self) -> Session:
        """Open the files, take the directory, and return the session.

        Raises:
            UsageError: If the arguments name two different devices, or a profile that
                ``config.toml`` does not define.
            Failure: If another MeshTerm holds the directory, if a session is open in this
                process already, or if ``config.toml`` cannot be read.
        """
        global _open_session
        if self._ctx is not None:
            raise RuntimeError("this session is open already")
        if _open_session is not None:
            raise Failure(
                "a session is open in this process already; "
                "run the commands through that session, or close it first"
            )
        closing = ExitStack()
        try:
            self._ctx, self._ui = self._open(closing)
        except BaseException:
            closing.close()
            raise
        self._closing = closing
        self._busy = asyncio.Lock()
        self._down = asyncio.Event()
        self._watcher = asyncio.ensure_future(self._watch(self._ctx))
        _open_session = self
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        """Close the connection and the files, and let go of the directory."""
        global _open_session
        ctx, self._ctx = self._ctx, None
        watcher, self._watcher = self._watcher, None
        try:
            if watcher is not None:
                await link_watch.cancel_and_wait(watcher)
            # A stream that another task still reads stops here. If it did not, that task
            # would wait for a record from a session that hears nothing more.
            for heard in tuple(self._streams):
                heard.end()
            self._listening = False
            if ctx is not None:
                await ctx.aclose()
        finally:
            self._closing.close()
            if _open_session is self:
                _open_session = None

    def _open(self, closing: ExitStack) -> tuple[AppContext, QuietUi]:
        """Build the context of the session, in the order in which the command line does.

        Each thing that the session changes for the process (the lock on the directory, the
        installed preferences, the pacing of the transmit clock) registers its own undo on
        ``closing``. Thus a failure in the middle and the normal end leave the process the
        same.

        Args:
            closing: The stack that undoes what this method did, last thing first.

        Returns:
            The context, and the surface that keeps what the tools say.
        """
        try:
            self._choice.check()
        except ConflictingRadios as exc:
            raise UsageError(str(exc)) from None
        try:
            settings = Settings.load(config_dir=self._home)
        except (OSError, ValueError) as exc:
            # A config file that is not valid TOML, or that describes a profile that cannot
            # exist. The caller must correct the file. A retry changes nothing.
            raise Failure(f"the configuration could not be read: {exc}") from exc
        settings.place_database(db_path=self._db, mock=self._choice.mock)
        try:
            closing.enter_context(hold_instance_lock(settings.config_dir))
        except InstanceBusy:
            # The message of the exception is for a person at a terminal: it tells them
            # which command to type. A program gets the same fact in its own terms.
            raise Failure(
                f"another MeshTerm is using {settings.config_dir}; "
                "close it, or give this session a directory of its own: Session(home=...)"
            ) from None
        # The context installs the preferences for the whole process. The session puts back
        # the set that was there, so a program that closes its session gets the process as
        # it was.
        closing.callback(install_preferences, current_preferences())
        preferences = Preferences.load(settings.config_dir / PREFERENCES_FILENAME)
        _keep_the_log_off_the_terminal()
        console = script.console(_Nowhere())
        try:
            ctx = build_context(
                console=console,
                settings=settings,
                preferences=preferences,
                choice=self._choice,
                # The tools must behave exactly as they do for ``--json``, because the
                # document of that face is the contract of this one.
                output=OutputFormat.JSON,
                interactive=False,
            )
        except UnknownProfile as exc:
            raise UsageError(str(exc)) from None
        ui = QuietUi(console)
        ctx.ui = ui
        # The menu answers a screen at once from the copy that it has of the contacts and
        # of the settings of our node, and it reads the device in the background. A
        # session has no screen to keep quick, and its copy can be days old. Thus a
        # command waits for the read, and no answer is older than the time limit of the
        # copy.
        ctx.devstate.stale_while_revalidate = False
        clock = transmit_gate.current()
        closing.callback(setattr, clock, "paced", clock.paced)
        clock.paced = True
        return ctx, ui

    async def run(self, *words: str | float, **options: Any) -> Answer:
        """Run one command of the command line, and return what it answered.

        The positional words are the command and its arguments, in the order in which you
        type them: ``run("chat", "send", "Hello")``. Each keyword is a long option, with an
        underscore for each dash: ``dry_run=True`` is ``--dry-run``. A keyword that is a
        word of Python takes an underscore at its end (``from_=`` is ``--from``).

        * A switch takes ``True`` or ``False``. ``False`` gives the ``--no-...`` form where
          the command has one, and in other cases it leaves the switch out.
        * An option that can repeat takes a list.
        * ``None`` leaves the option out, so a program can pass a value that it may not
          have.

        **A positional word is never read as an option.** ``run("chat", "send", text)``
        sends ``text`` as the message also when it starts with a dash. The same is true
        for the value of a keyword. Thus a program can pass text that came from the mesh,
        and that text cannot change what the command does.

        The options of the whole program (``--port``, ``--mock``, ``--json``) are not
        keywords here. They are the arguments of the session.

        Args:
            *words: The command, then its arguments.
            **options: The options of the command.

        Returns:
            The answer of the command.

        Raises:
            UsageError: If the command is not written correctly. Nothing was transmitted.
            NoDevice: If MeshTerm found no device to connect to.
            DeviceError: If the device was reached and the operation failed.
            LinkLost: If the connection dropped while the command ran. It is a
                :class:`DeviceError`.
            Failure: If the command could not do its work and a retry does not help.
        """
        async with self._turn() as ctx:
            ui = self._ui
            assert ui is not None
            tool, params = _parse(words, options)
            ui.take()
            try:
                return await self._answer(ctx, ui, tool, params)
            finally:
                if ctx.take_reboot():
                    # The command told the device to restart, and the device does it now.
                    # The connection is as good as gone, so the session lets go of it
                    # before a later command talks to a board that is going down. The
                    # command itself did its work, and its answer goes back as usual.
                    self._restarting = True
                    await self._let_go()
                await self._keep_listening(ctx)

    async def _answer(self, ctx: AppContext, ui: QuietUi, tool: Tool, params: dict) -> Answer:
        """Run one parsed command, and state its result in the terms of a session.

        Args:
            ctx: The context of the session.
            ui: The backend that keeps what the tool says.
            tool: The tool to run.
            params: Its parameters.

        Returns:
            The answer of the command.

        Raises:
            Error: The subclass that matches how the command failed.
        """
        try:
            result = await self._watched(tool.execute(ctx, params))
        except Error:
            raise
        except DeviceSelectionError as exc:
            raise NoDevice(str(exc)) from exc
        except DeviceCommandError as exc:
            if is_connection_lost(exc):
                # A send method reports a failed command in its own words, also when the
                # cause under it is a link that dropped. For one run of the command line
                # the difference does not matter. A session must know it, because it
                # keeps the connection for the next command.
                await self._let_go()
                raise LinkLost(_LINK_LOST) from exc
            raise DeviceError(str(exc)) from exc
        except (DeviceConfigError, PreferenceError) as exc:
            raise Failure(str(exc)) from exc
        except PromptRefused as exc:
            raise UsageError(str(exc)) from exc
        except _parser_error() as exc:
            # A tool refused one of its own arguments, in the words of the parser (a
            # ``--to`` that names no contact, a path that is malformed).
            raise UsageError(exc.format_message()) from exc
        except typer.Exit as exc:
            status = exc.exit_code
            if status not in (exitcodes.OK, exitcodes.NO_RESULT):
                raise _ERRORS.get(status, Failure)(
                    f"{tool.name} stopped with status {status}"
                ) from exc
            return Answer(exit_code=status, notes=tuple(ui.take()))
        except typer.Abort as exc:
            raise Failure(f"{tool.name} stopped before it finished") from exc
        except Exception as exc:
            if not is_connection_lost(exc):
                raise
            # The device object is dead. If the session kept it, each later command would
            # talk to a connection that is not there. Without it, the next command opens a
            # new connection, in the same way as the first command did.
            await self._let_go()
            raise LinkLost(_LINK_LOST) from exc
        answer = Answer(
            data=renderers.as_data(result.report),
            exit_code=result.exit_code,
            message=plain_text(result.message) if result.message else None,
            notes=tuple(ui.take()),
        )
        if answer.exit_code not in (exitcodes.OK, exitcodes.NO_RESULT):
            # A tool raises its failures. The exception is a tool that also has a document
            # to give, which states the failure in its result.
            raise _ERRORS.get(answer.exit_code, Failure)(
                answer.message or f"{tool.name} failed", answer=answer
            )
        return answer

    async def packets(self) -> AsyncIterator[dict[str, Any]]:
        """Give each packet that the device hears, when the device hears it.

        Use it in an ``async for`` loop. The loop waits for the next packet, and it has
        no end of its own::

            async for packet in mesh.packets():
                print(packet["node"]["name"], packet["snr_db"])

        Each record is one line of ``meshterm monitor --json``, as Python values. The
        guide to the command line describes its fields.

        The stream transmits nothing. It starts at the packets that arrive after the loop
        starts, and it gives nothing from the history. The first stream of a session makes
        the session listen (refer to :class:`Session`).

        Yields:
            One record for each packet.

        Raises:
            NoDevice: If MeshTerm found no device to connect to.
            LinkLost: If the connection dropped. The stream is over.
        """
        ctx = self._open_context()
        listing = live_packets()

        def record(event: MeshEvent) -> dict[str, Any] | None:
            packet = event.observation
            if packet is None:
                return None
            return renderers.record_as_data(listing, packet_record(ctx, packet))

        async for item in self._heard(ctx, EventKind.OBSERVATION, record):
            yield item

    async def messages(self) -> AsyncIterator[dict[str, Any]]:
        """Give each message that the device receives, when it arrives.

        Use it in an ``async for`` loop. The loop waits for the next message, and it has
        no end of its own::

            async for message in mesh.messages():
                if message["channel"] and message["text"].endswith("ping"):
                    await mesh.run("chat", "send", "pong", channel=message["channel"]["slot"])

        Each record has the shape of one line of the live message stream of the command
        line: ``received_at``, ``node`` (the sender of a direct message or the room of a
        post, ``None`` for a channel message), ``channel`` (``None`` unless it is a
        channel message), ``author`` (the writer of a room post), ``snr_db``, ``text``,
        ``direction`` (always ``"in"``), and ``acked`` (always ``None``).

        A record says only what the message carries. A sender is a key prefix in
        ``node["hash"]``, and a channel is its slot. In a channel message, the name of the
        sender is the start of ``text`` (``Alice: hello``), because that is how MeshCore
        sends it.

        The stream gives the messages that arrive after the loop starts. If it is the
        first stream of the session, it also gives the messages that the device kept
        while nothing was connected to it. Each message is stored, so
        ``run("chat", "history", ...)`` has it too.

        Yields:
            One record for each message.

        Raises:
            NoDevice: If MeshTerm found no device to connect to.
            LinkLost: If the connection dropped. The stream is over.
        """
        ctx = self._open_context()
        listing = live_messages()

        def record(event: MeshEvent) -> dict[str, Any] | None:
            message = event.message
            if message is None:
                return None
            return renderers.record_as_data(listing, message_record(message))

        async for item in self._heard(ctx, EventKind.MESSAGE, record):
            yield item

    async def reconnect(self, *, timeout: float | None = None) -> None:
        """Wait for the device to be there again, and open a new connection to it.

        Call it after :class:`LinkLost`. It waits for as long as the device is away: for a
        serial port to be back in the list of the system, or for a Bluetooth device to
        advertise again. Then it connects, and it tries again while the device refuses,
        because a board that just started can refuse one time.

        If the session was listening, it listens again. A stream that raised
        :class:`LinkLost` stays over, so start a new loop.

        On a connection that is alive, this method closes it and opens a new one. The open
        streams continue.

        Args:
            timeout: How many seconds to wait for the device. ``None`` waits with no
                limit, which is right for a program that has nothing to do without its
                device.

        Raises:
            NoDevice: If the device did not come back in ``timeout`` seconds.
        """
        async with self._turn() as ctx:
            settle = link_watch.REBOOT_SETTLE_S if self._restarting else 0.0
            self._restarting = False
            reasons: list[str] = []

            def refused(exc: Exception) -> None:
                # One line in the log for each reason, not one line for each try.
                reason = str(exc)
                if reasons[-1:] != [reason]:
                    reasons.append(reason)
                    ctx.log.warning("reconnect failed: %s", reason)

            waiting = link_watch.reconnect_when_present(ctx, settle_s=settle, refused=refused)
            try:
                await asyncio.wait_for(waiting, timeout)
            except BaseException as exc:
                # A wait that stops in the middle of a try can leave a connection that is
                # half open. The context would then give it to the next command as if it
                # worked.
                await ctx.release_link()
                if not isinstance(exc, asyncio.TimeoutError):
                    raise
                why = f": {reasons[-1]}" if reasons else ""
                raise NoDevice(f"the device did not come back in {timeout:g} s{why}") from None
            self._down.clear()
            if self._listening:
                await self._start_to_listen(ctx)

    # -- the turn of one caller -----------------------------------------------------------

    def _open_context(self) -> AppContext:
        """Return the context of the session, or say why there is none."""
        if self._busy is None:
            raise RuntimeError("the session is not open; use it in an 'async with' block")
        if self._ctx is None:
            raise RuntimeError("the session is closed")
        return self._ctx

    def _turn(self) -> _Turn:
        """Take the command channel of the device for one caller at a time."""
        self._open_context()
        assert self._busy is not None
        return _Turn(self, self._busy)

    # -- the connection -------------------------------------------------------------------

    async def _watch(self, ctx: AppContext) -> None:
        """Find a connection that dropped, for as long as the session is open.

        A command that fails on a dead link reports it (refer to :meth:`_answer`). But a
        session can wait for a message for hours and send nothing. And after a serial
        cable is disconnected, the ``meshcore`` client gives cached data and raises no
        error. Thus this task asks the link itself, every few seconds (refer to
        :mod:`meshterm.services.link_watch`).

        When the link is gone, the task sets ``_down``. A command that runs sees it at
        once, stops, and lets go of the link (:meth:`_watched`). With no command, this
        task takes the turn and does it.

        Args:
            ctx: The context of the session.
        """
        assert self._busy is not None
        while True:
            await link_watch.poll_for_disconnect(ctx)
            self._down.set()
            try:
                async with self._busy:
                    if self._down.is_set():
                        await self._let_go()
            except Exception as exc:  # noqa: BLE001 - the watch must live as long as the session
                ctx.log.warning("session: could not let go of the lost link: %s", exc)

    async def _watched(self, work: Coroutine[Any, Any, Any]) -> Any:
        """Run the work of one command, and stop it if the connection drops under it.

        Without this, a command on a dead link runs to its own timeout, and then reports
        a node that did not answer. That is a different fault, and a program that reads
        it tries the command again on a link that is not there.

        Args:
            work: The coroutine of the command.

        Returns:
            What the work returned.

        Raises:
            LinkLost: If the watch found the link gone before the work ended.
        """
        task = asyncio.ensure_future(work)
        down = asyncio.ensure_future(self._down.wait())
        try:
            await asyncio.wait({task, down}, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            # The caller cancelled the command. The work is a task of its own, so the
            # cancellation does not reach it unless this method sends it on.
            await link_watch.cancel_and_wait(task)
            raise
        finally:
            await link_watch.cancel_and_wait(down)
        if task.done():
            return task.result()
        await link_watch.cancel_and_wait(task)
        await self._let_go()
        raise LinkLost(_LINK_LOST)

    async def _let_go(self) -> None:
        """Let go of a connection that is dead, and end each open stream.

        The context closes what is left of the link and stops the services on it. It
        keeps a note of what was running, so that :meth:`reconnect` starts it again. Each
        open stream gives the records that it holds, and then raises :class:`LinkLost`.
        """
        try:
            if self._ctx is not None:
                await self._ctx.release_link()
        finally:
            for heard in tuple(self._streams):
                heard.end(lost=True)
            self._down.clear()

    # -- the streams ----------------------------------------------------------------------

    async def _heard(
        self,
        ctx: AppContext,
        kind: EventKind,
        record: Callable[[MeshEvent], dict[str, Any] | None],
    ) -> AsyncIterator[dict[str, Any]]:
        """Give the records of one kind of event, from now until the stream ends.

        Args:
            ctx: The context of the session.
            kind: The kind of event to take from the event hub.
            record: Makes the record of one event, or ``None`` for an event to leave out.

        Yields:
            Each record, in the order of arrival.
        """
        heard = _Heard()

        def keep(event: MeshEvent) -> None:
            item = record(event)
            if item is not None:
                heard.add(item)

        # The stream takes its place on the hub before the session starts to listen. Thus
        # it gets the first thing that the device gives, which can arrive in the same
        # moment as the start.
        stop = ctx.events.subscribe(keep, kind)
        self._streams.add(heard)
        try:
            async with self._turn():
                await self._start_to_listen(ctx)
            while (item := await heard.next()) is not None:
                yield item
        finally:
            stop()
            self._streams.discard(heard)

    async def _start_to_listen(self, ctx: AppContext) -> None:
        """Store what the device hears, from now until the session closes.

        The two services are those of the menu. The monitor service stores each packet,
        and the chat service stores each message. Both start, whichever stream asked:
        when the event hub runs, it takes the waiting messages from the device, and a
        message that nothing stores is gone.

        The caller holds the turn, because the start reads the channels from the device.

        Raises:
            NoDevice: If MeshTerm found no device to connect to.
            LinkLost: If the connection dropped during the start.
            DeviceError: If the device cannot give its events.
        """
        try:
            # The monitor service first. It takes its place on the hub and touches no
            # device, so it is there when the hub starts and the first packets arrive.
            await ctx.monitor.start()
            await ctx.chat.start()
        except Exception as exc:
            if not self._listening:
                await ctx.monitor.stop()
            if isinstance(exc, DeviceSelectionError):
                raise NoDevice(str(exc)) from exc
            if is_connection_lost(exc):
                await self._let_go()
                raise LinkLost(_LINK_LOST) from exc
            if isinstance(exc, DeviceCommandError):
                raise DeviceError(str(exc)) from exc
            raise
        self._listening = True

    async def _keep_listening(self, ctx: AppContext) -> None:
        """Start the storage again after a command that found it stopped.

        A command that opened a new connection after a drop finds the two services
        stopped, and a session that listens must continue to listen. A command that
        listens for a time (``monitor``, ``chat listen``) does not stop them: its block
        puts back what it found (refer to
        :meth:`~meshterm.context.AppContext.listening`). A failure here goes to the log,
        because the command that just ran has an answer of its own to give.
        """
        if not (self._listening and ctx.is_connected):
            return
        try:
            await ctx.monitor.start()
            await ctx.chat.start()
        except Exception as exc:  # noqa: BLE001 - never replace the result of the command
            ctx.log.warning("session: could not continue to listen: %s", exc)


class _Turn:
    """The turn of one caller on the command channel of the device.

    A device answers one command at a time. Each thing that a session does with its
    device takes the turn first: a command, the start of a stream, a reconnect, and the
    watch when it lets go of a dead link. The turn gives the context, and it refuses a
    session that closed while the caller waited.
    """

    def __init__(self, session: Session, lock: asyncio.Lock) -> None:
        """Keep the session and its lock."""
        self._session = session
        self._lock = lock

    async def __aenter__(self) -> AppContext:
        """Wait for the turn, and return the context of the session."""
        await self._lock.acquire()
        ctx = self._session._ctx
        if ctx is None:
            self._lock.release()
            raise RuntimeError("the session is closed")
        return ctx

    async def __aexit__(self, *exc_info: object) -> None:
        """Give the turn to the next caller."""
        self._lock.release()


def _keep_the_log_off_the_terminal() -> None:
    """Give the logger of MeshTerm a handler that does nothing, if it has no handler.

    A logger with no handler anywhere above it sends each warning to stderr, through the
    handler of last resort of Python. That is the terminal of the program that uses the
    session. A :class:`~logging.NullHandler` stops that, and it changes nothing for a
    program that configured its own logging: each record still goes up to the handlers of
    the program. A session never configures the root logger and never opens the log file
    of MeshTerm, because both belong to the application and not to a library.
    """
    logger = get_logger()
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())


def _parser_error() -> type[Exception]:
    """The base class of each error that the parser of the command line raises.

    Typer 0.29 carries its own copy of Click, and an older Typer uses the ``click``
    package. The class has the same name and the same methods in both. This function finds
    it through a class that Typer exports, so this module names neither package.
    """
    return next(base for base in typer.BadParameter.__mro__ if base.__name__ == "ClickException")


@functools.cache
def _commands() -> Any:
    """The tree of subcommands, as the parser holds it. It is built one time."""
    return typer.main.get_command(cli.app)


def _is_group(command: Any) -> bool:
    """Whether a command has subcommands of its own."""
    return hasattr(command, "commands")


def _command(words: tuple[Any, ...]) -> tuple[Any, str, tuple[Any, ...]]:
    """Find the subcommand that the first words name.

    Args:
        words: The positional words of :meth:`Session.run`.

    Returns:
        The subcommand, its full name (``chat send``), and the words that are left. The
        words that are left are the arguments of the subcommand.

    Raises:
        UsageError: If the words name no command that a session can run.
    """
    if not words:
        raise UsageError("give the command to run, for example run('contacts')")
    first = words[0]
    command = _commands().commands.get(first) if isinstance(first, str) else None
    if command is None:
        raise UsageError(f"there is no command {first!r}")
    if getattr(command.callback, "__module__", None) == cli.__name__:
        # A subcommand that the command-line module defines itself (the emulator, the
        # specimen card, the platform report) is about the terminal that it runs in. It is
        # not a tool, it states no report, and it reads the state of a command-line run.
        raise UsageError(f"{first} works only on the command line; a session cannot run it")
    path = [first]
    rest = list(words[1:])
    while _is_group(command) and rest and isinstance(rest[0], str) and rest[0] in command.commands:
        path.append(rest.pop(0))
        command = command.commands[path[-1]]
    name = " ".join(path)
    if _is_group(command) and not command.invoke_without_command:
        raise UsageError(f"{name} needs one of: {', '.join(sorted(command.commands))}")
    return command, name, tuple(rest)


def _word(value: Any, where: str) -> str:
    """Write one value as the word that the command line takes for it.

    Args:
        value: The value from the caller.
        where: The name of the option, or "an argument", for the error message.

    Raises:
        UsageError: If the value is not text, a number, a path, or an enum of those.
    """
    if isinstance(value, enum.Enum):
        value = value.value
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise UsageError(f"{where} takes text or a number, not {type(value).__name__}")
    return str(value)


def _option(param: Any, flag: str, negative: bool, value: Any) -> list[str]:
    """Write one keyword as the words of its option.

    A value is always joined to its option (``--to=Alice``), and never the word after it.
    Thus a value that starts with a dash cannot be read as another option.

    Args:
        param: The option, as the parser declares it.
        flag: The name that the caller used (``--dry-run``, or ``--no-dry-run``).
        negative: Whether ``flag`` is the form that switches the option off.
        value: The value from the caller, which is not ``None``.

    Returns:
        The words to give to the parser. The list is empty for a switch that stays off.
    """
    if param.is_flag:
        if not isinstance(value, bool):
            raise UsageError(f"{flag} is a switch; give True or False")
        if value is not negative:
            return [next(name for name in param.opts if name.startswith("--"))]
        return list(param.secondary_opts[:1])
    repeated = param.multiple and isinstance(value, (list, tuple, set, frozenset))
    return [f"{flag}={_word(item, flag)}" for item in (value if repeated else [value])]


def _argv(
    command: Any, name: str, options: dict[str, Any], arguments: tuple[Any, ...]
) -> list[str]:
    """Write the keywords and the arguments of one call as the words that the parser reads.

    The options come first. Then ``--`` ends them, and the arguments follow. The parser
    reads nothing after ``--`` as an option, which is what keeps a message that starts with
    a dash a message.

    Args:
        command: The subcommand, as the parser holds it.
        name: The full name of the subcommand, for the error message.
        options: The keywords of :meth:`Session.run`.
        arguments: The positional words that are left after the name of the command.

    Raises:
        UsageError: If a keyword names no option of the command.
    """
    declared: dict[str, tuple[Any, bool]] = {}
    for param in command.params:
        if param.param_type_name != "option":
            continue
        declared.update({flag: (param, False) for flag in param.opts})
        declared.update({flag: (param, True) for flag in param.secondary_opts})
    argv: list[str] = []
    for key, value in options.items():
        flag = "--" + key.rstrip("_").replace("_", "-")
        if flag not in declared:
            raise UsageError(f"{name} has no option {flag}")
        param, negative = declared[flag]
        if value is not None:
            argv.extend(_option(param, flag, negative, value))
    if arguments:
        argv.append("--")
        argv.extend(_word(word, "an argument") for word in arguments)
    return argv


def _parse(words: tuple[Any, ...], options: dict[str, Any]) -> tuple[Tool, dict]:
    """Change the words of one call into a tool and its parameters.

    The subcommand of the command line does the work: it checks each option, and it builds
    the parameters. It then hands them to :func:`meshterm.cli.run_tool_command`, which
    records them here and does not run them (refer to
    :func:`meshterm.cli.parsed_commands`).

    The parse is synchronous, and nothing in it waits. While it runs, stdout and stderr go
    to a buffer, so a subcommand that prints why it refuses its arguments cannot write on
    the terminal of the program. The buffer becomes the message of the error.

    Args:
        words: The positional words of :meth:`Session.run`.
        options: Its keywords.

    Returns:
        The tool to run, and the parameters to run it with.

    Raises:
        UsageError: If the parser or the subcommand refuses the words.
    """
    command, name, arguments = _command(words)
    argv = _argv(command, name, options, arguments)
    said = io.StringIO()
    with cli.parsed_commands() as taken, redirect_stdout(said), redirect_stderr(said):
        try:
            command.main(args=argv, prog_name=f"meshterm {name}", standalone_mode=False)
        except _parser_error() as exc:
            raise UsageError(exc.format_message()) from None
        except typer.Abort:
            raise UsageError(f"{name} stopped before it ran") from None
    if len(taken) != 1:
        raise UsageError(said.getvalue().strip() or f"{name} gave no command to run")
    return taken[0]
