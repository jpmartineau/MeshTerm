# SPDX-License-Identifier: Apache-2.0
"""A session and ``--json`` are two faces of one answer, for each registered command.

:mod:`tests.test_api` holds the promises of a session one at a time. This file holds the
contract between the two faces, as :mod:`tests.test_cli_contract` does for the plain face
and the JSON face. It finds the commands by a walk through the real Typer app and keeps no
list. Thus a command that is added later is in the contract on the day that it is added.

Each command runs two times against the simulator, each time in a directory of its own:
one time as ``meshterm --mock --json <command>``, and one time through
:meth:`meshterm.api.Session.run`. A command that needs arguments fails with a usage error
on both faces, and that is also a result to compare.

A stream is held in the same way: a record of :meth:`meshterm.api.Session.packets` against
a line of ``meshterm monitor --json``, and a record of
:meth:`meshterm.api.Session.messages` against a line of ``meshterm chat listen --json``.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import aclosing
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from meshterm import api
from meshterm.core import exitcodes
from tests.test_cli_contract import _KEEPS_ITS_COLOUR, _NOT_ONE_SHOT, _leaf_commands, _sweep


def _session_commands() -> list[tuple[str, ...]]:
    """The one-shot commands that a session can run.

    The commands that work only on a terminal are left out by the rule that the session
    itself uses, and :mod:`tests.test_api` holds that rule to its list of three.
    """
    for_a_terminal = {
        name
        for name, command in api._commands().commands.items()
        if getattr(command.callback, "__module__", None) == "meshterm.cli"
    }
    return [
        leaf
        for leaf in _leaf_commands()
        if leaf not in _NOT_ONE_SHOT | _KEEPS_ITS_COLOUR and leaf[0] not in for_a_terminal
    ]


def _shape(value: Any) -> Any:
    """The structure of a document: its keys in their order, and which values are lists.

    The simulator invents its readings, so two runs of one command do not give the same
    numbers. The structure is the part that a program is written against. A key that one
    face has and the other face does not have is exactly the difference that this file must
    find. The order of the keys is part of it, because the JSON face promises that order.
    """
    if isinstance(value, dict):
        return [(key, _shape(item)) for key, item in value.items()]
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    return "value"


async def _in_a_session(home: Path, words: tuple[str, ...]) -> tuple[int, Any]:
    """Run one command in a session of its own, and return its status and its document."""
    async with api.Session(mock=True, home=home) as mesh:
        try:
            answer = await mesh.run(*words)
        except api.Error as error:
            return error.exit_code, None
        return answer.exit_code, answer.data


@pytest.mark.parametrize("leaf", _session_commands(), ids=lambda leaf: "-".join(leaf))
def test_a_session_and_the_json_face_give_the_same_answer(
    leaf: tuple[str, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same command has the same status and the same document on both faces.

    The guide to the command line describes each document one time. A session is allowed to
    say "the document is the one of ``--json``" only while this test passes. The status is
    compared first, because it is the report: an error of a session carries the exit status
    that the command line ends with.
    """
    from meshterm.cli import app

    words = _sweep(leaf)
    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path / "command-line"))
    printed = CliRunner().invoke(app, ["--mock", "--json", *words])
    lines = printed.stdout.splitlines()

    status, data = asyncio.run(_in_a_session(tmp_path / "session", words))

    name = " ".join(leaf)
    assert status == printed.exit_code, f"{name}: the two faces disagree about the status"
    if status not in (exitcodes.OK, exitcodes.NO_RESULT):
        assert lines == [], f"{name}: a failure printed a document"
        return
    assert len(lines) <= 1, f"{name}: a one-shot command printed {len(lines)} documents"
    document = json.loads(lines[0]) if lines else None
    assert type(data) is type(document), f"{name}: {type(data)} and {type(document)}"
    assert _shape(data) == _shape(document), f"{name}: the two documents differ"


def test_the_sweep_runs_commands_that_answer_and_commands_that_refuse() -> None:
    """A sweep that compares only usage errors proves nothing about a document.

    Most commands need an argument and refuse to run with none. The commands below answer
    with none, and each has a different kind of document. If a change gave one of them a
    required argument, the sweep would still pass, and it would compare less.
    """
    swept = set(_session_commands())
    for answers in (("contacts",), ("info",), ("config",), ("chat", "list"), ("about",)):
        assert answers in swept, " ".join(answers)


async def _first_packet(home: Path) -> dict[str, Any]:
    """Open a session of its own, and return the first record of its packet stream."""
    async with api.Session(mock=True, home=home) as mesh:
        async with aclosing(mesh.packets()) as packets:
            return await asyncio.wait_for(anext(packets), timeout=5.0)


def test_the_packet_stream_of_a_session_is_the_stream_of_the_json_face(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A record of ``Session.packets`` has the shape of a line of ``monitor --json``.

    The guide to the command line describes the record of a packet one time. The guide to
    the Python interface points there, and this test is what lets it. The simulator starts
    each capture with the same node, so the two first records have the same fields filled.
    """
    from meshterm.cli import app

    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path / "command-line"))
    printed = CliRunner().invoke(app, ["--mock", "--json", "monitor", "--seconds", "1"])
    assert printed.exit_code == exitcodes.OK
    line = json.loads(printed.stdout.splitlines()[0])

    record = asyncio.run(_first_packet(tmp_path / "session"))

    assert _shape(record) == _shape(line)
    assert record["node"]["key"] == line["node"]["key"]


async def _first_message(home: Path) -> dict[str, Any]:
    """Open a session of its own, and return the first record of its message stream."""
    async with api.Session(mock=True, home=home) as mesh:
        async with aclosing(mesh.messages()) as messages:
            return await asyncio.wait_for(anext(messages), timeout=5.0)


def test_the_message_stream_of_a_session_is_the_stream_of_the_json_face(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A record of ``Session.messages`` has the shape of a line of ``chat listen --json``.

    The command left the command line by accident on 2026-10-05, and its guide stayed. The
    record builder stayed also, and a session used it. This test holds the two together,
    and it fails if the command leaves again.
    """
    from meshterm.cli import app

    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path / "command-line"))
    printed = CliRunner().invoke(app, ["--mock", "--json", "chat", "listen", "--seconds", "1"])
    assert printed.exit_code == exitcodes.OK
    line = json.loads(printed.stdout.splitlines()[0])

    record = asyncio.run(_first_message(tmp_path / "session"))

    assert _shape(record) == _shape(line)
    assert record["node"]["hash"] == line["node"]["hash"]
