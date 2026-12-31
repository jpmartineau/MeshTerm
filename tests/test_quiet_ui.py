# SPDX-License-Identifier: Apache-2.0
"""Tests for the surface of a session: it prints nothing, and it never asks.

A program runs a session of :mod:`meshterm.api`, and that program owns stdout and stderr.
These tests cover :class:`~meshterm.ui.surface.QuietUi`, the surface that the tools talk
to there.
"""

from __future__ import annotations

import io

import pytest
from rich.table import Table

from meshterm.ui import script
from meshterm.ui.surface import PromptRefused, QuietUi


@pytest.fixture()
def quiet() -> tuple[QuietUi, io.StringIO]:
    """A quiet surface, and the stream that its console writes to."""
    sink = io.StringIO()
    return QuietUi(script.console(sink)), sink


def test_a_note_and_an_acknowledgement_are_kept_and_not_printed(quiet, capsys) -> None:  # noqa: ANN001
    """What a tool says about the run goes to the caller, as plain text."""
    ui, sink = quiet

    ui.note("[muted]3 settings read[/muted]")
    ui.ack("[ok]✓[/ok] device clock set")

    assert ui.take() == ["3 settings read", "✓ device clock set"]
    assert sink.getvalue() == ""
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_the_kept_lines_are_given_one_time(quiet) -> None:  # noqa: ANN001
    """The session takes the lines after each command, so one command never gets another's."""
    ui, _ = quiet
    ui.ack("first")
    assert ui.take() == ["first"]
    assert ui.take() == []


def test_a_name_with_a_square_bracket_is_kept_as_it_is(quiet) -> None:  # noqa: ANN001
    """A node broadcasts its own name, so malformed markup is a string and not an error."""
    ui, _ = quiet
    ui.ack("[/]Bob was added")
    assert ui.take() == ["[/]Bob was added"]


def test_a_progress_bar_draws_nothing(quiet, capsys) -> None:  # noqa: ANN001
    """A program does not watch a bar, and a bar on stderr damages the output of the caller."""
    ui, sink = quiet
    with ui.progress("Reading") as progress:
        task = progress.add_task("contacts", total=3)
        progress.advance(task)
    assert sink.getvalue() == ""
    assert capsys.readouterr().err == ""


def test_a_shown_table_stays_off_the_terminal(quiet, capsys) -> None:  # noqa: ANN001
    """Anything that a tool draws goes to the console of the session, never to stdout."""
    ui, _ = quiet
    table = Table()
    table.add_column("NAME")
    table.add_row("Alice")
    ui.show(table)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


@pytest.mark.parametrize(
    "ask",
    [
        lambda ui: ui.text("Admin password:", password=True),
        lambda ui: ui.text("Target node:"),
        lambda ui: ui.confirm("Reboot?"),
        lambda ui: ui.select("Node", ["a", "b"]),
        lambda ui: ui.typed_confirm("This deletes all", "delete"),
    ],
)
async def test_each_question_is_refused_and_never_reads_the_keyboard(
    quiet, monkeypatch, ask
) -> None:  # noqa: ANN001
    """A session that waits on a keyboard that nobody watches does not fail. It stops.

    ``text`` is the important case: the surface of the command line asks it on the terminal.
    """

    def no_keyboard(*args: object, **kwargs: object) -> str:
        raise AssertionError("the session read the keyboard")

    monkeypatch.setattr("builtins.input", no_keyboard)
    monkeypatch.setattr("getpass.getpass", no_keyboard)
    ui, _ = quiet

    with pytest.raises(PromptRefused, match="nobody to answer"):
        await ask(ui)
