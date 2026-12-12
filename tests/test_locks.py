# SPDX-License-Identifier: Apache-2.0
"""Tests for the review of the locks: the covering rule, the list, and the screen.

A lock is the one protection that the user sets by hand, and the rules of MeshTerm overlap
with it. These tests examine what the review promises:

* A covering rule is a rule that **stays**. "Never heard here" is not one of them.
* The question is asked without the lock, because a lock hides each rule behind it.
* Every lock is in the list, including a lock on a node that this radio does not hold.
* Enter takes one lock off, and the bulk row takes off each lock that a rule covers.
* An unlock always comes off, also on a contact that this radio archived.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from meshterm.core.contact_score import (
    COVERING_PROTECTIONS,
    PROTECT_ADMIN,
    PROTECT_LOCKED,
    PROTECT_MESSAGED,
    PROTECT_QUEUED,
    PROTECT_UNOBSERVED,
    PROTECT_WATCHED,
    PROTECT_WROTE_TO_US,
    PROTECTION_ORDER,
    ContactSignals,
    ScoredContact,
    covering_protection,
)
from meshterm.core.contact_store import ContactStore
from meshterm.core.locks import LockedNode, locked_nodes
from meshterm.core.models import NODE_TYPE_CHAT, NODE_TYPE_REPEATER, Contact

#: The self key of the radio under test.
_SELF = "dd" * 32


def _contact(name: str, byte: str, node_type: int | None = NODE_TYPE_CHAT) -> Contact:
    """A contact with a key of its own, so that it has its own node id."""
    return Contact(name=name, public_key=byte * 32, key_prefix=byte * 6, node_type=node_type)


def _scored(contact: Contact, **signals) -> ScoredContact:  # noqa: ANN003
    """A scored contact over stated evidence. The score and the rank are not read here."""
    node = (contact.public_key or "")[:12]
    return ScoredContact(
        contact=contact,
        signals=ContactSignals(node=node, **signals),
        score=0.0,
        percentile=50,
    )


# -- the covering rule ------------------------------------------------------------------


def test_a_rule_that_stays_covers_a_lock_and_the_most_deliberate_one_answers() -> None:
    """Each covering rule is a fact that is still true tomorrow, and the order is kept.

    A contact that is both starred and messaged is explained by the star, exactly as
    :func:`~meshterm.core.contact_score.protection_for` explains it.
    """
    alice = _contact("Alice", "aa")
    assert covering_protection(alice, ContactSignals(node="a", dm_outbound=2)) == PROTECT_MESSAGED
    assert covering_protection(alice, ContactSignals(node="a", has_admin=True)) == PROTECT_ADMIN
    assert covering_protection(alice, ContactSignals(node="a", watched=True)) == PROTECT_WATCHED
    wrote = ContactSignals(node="a", dm_total=3)
    assert covering_protection(alice, wrote) == PROTECT_WROTE_TO_US
    both = ContactSignals(node="a", watched=True, dm_outbound=2)
    assert covering_protection(alice, both) == PROTECT_WATCHED


def test_the_lock_itself_is_never_the_answer() -> None:
    """The question is asked without the lock, which would otherwise hide each other rule.

    A lock is the first protection in the order, so ``protection_for`` on a locked contact
    always answers ``locked`` and says nothing about what else holds it.
    """
    alice = _contact("Alice", "aa")
    held = ContactSignals(node="a", locked=True, dm_outbound=2, heard_age_days=1.0, known_days=9.0)
    assert covering_protection(alice, held) == PROTECT_MESSAGED
    # A lock that nothing else stands beside: the lock is the only thing keeping it.
    alone = ContactSignals(node="a", locked=True, heard_age_days=1.0, known_days=9.0)
    assert covering_protection(alice, alone) is None


def test_never_heard_here_does_not_cover_a_lock() -> None:
    """It is the one protection that ends at the moment that it starts to matter.

    An unobserved contact is kept because MeshTerm never heard it. The first transmission
    from the node takes that away, and then the lock is the only thing left. A review that
    called it a covering rule would ask the user to drop the lock exactly then.
    """
    ghost = _contact("Ghost", "ab")
    never = ContactSignals(node="ab", known_days=None)
    from meshterm.core.contact_score import protection_for

    assert protection_for(ghost, never) == PROTECT_UNOBSERVED
    assert covering_protection(ghost, never) is None


def test_an_inbound_message_covers_a_companion_and_not_a_repeater() -> None:
    """The covering rule asks what the node is, the same as the protection does.

    An inbound direct message from a repeater is its answer to a command of ours.
    """
    bot = _contact("Bot", "ac")
    relay = _contact("Relay", "ad", NODE_TYPE_REPEATER)
    inbound = ContactSignals(node="ac", dm_total=2, heard_age_days=1.0, known_days=9.0)
    assert covering_protection(bot, inbound) == PROTECT_WROTE_TO_US
    assert covering_protection(relay, inbound) is None


def test_every_protection_is_classified() -> None:
    """A new protection must say whether it covers a lock, and this test is the gate.

    Three do not cover a lock: the lock itself, which is the question, and the two
    temporary ones, "never heard here" and "a message waits". Any protection that is added
    to the order and left out of both groups fails here.
    """
    temporary = {PROTECT_UNOBSERVED, PROTECT_QUEUED}
    classified = set(COVERING_PROTECTIONS) | {PROTECT_LOCKED} | temporary
    assert classified == set(PROTECTION_ORDER)
    assert not set(COVERING_PROTECTIONS) & temporary


def test_a_waiting_message_does_not_cover_a_lock() -> None:
    """It is the protection that MeshTerm can take back in the same hour.

    The outbox empties, and then the lock is the only thing left. A review that called a
    queued message a covering rule would ask the user to drop the lock exactly then.
    """
    alice = _contact("Alice", "aa")
    waiting = ContactSignals(node="aa", queued=True, heard_age_days=1.0, known_days=9.0)
    from meshterm.core.contact_score import protection_for

    assert protection_for(alice, waiting) == PROTECT_QUEUED
    assert covering_protection(alice, waiting) is None


# -- the list ---------------------------------------------------------------------------


def test_the_list_names_each_lock_and_keeps_the_lock_that_nothing_names(tmp_path: Path) -> None:
    """Every lock is in the review, named where this radio holds the node.

    A lock holds on every radio, so a node that another radio locked has no contact here.
    It is in no other list of this device, and a claim that nobody can find is a claim that
    nobody can withdraw. It gets no covering rule either: there is no contact row to
    measure, and the sweep of this radio cannot take what is not in its table.
    """
    store = ContactStore(tmp_path / "contacts.json")
    alice = _contact("Alice", "aa")
    bob = _contact("Bob", "bb")
    store.remember_all(_SELF, [alice, bob])
    store.set_locked(_SELF, alice, True, when=1_700_000_000)
    store.set_locked(_SELF, bob, True, when=1_700_000_500)
    # A lock from another radio, on a node that this one never held.
    store.set_locked("ee" * 32, _contact("Elsewhere", "ef"), True, when=1_700_000_900)

    scored = [
        _scored(alice, dm_outbound=2, heard_age_days=1.0, known_days=9.0),
        _scored(bob, heard_age_days=1.0, known_days=9.0),
    ]
    nodes = locked_nodes(store, scored)
    assert [node.name for node in nodes] == ["", "Alice", "Bob"]
    unnamed, first, second = nodes
    assert unnamed.key == "ef" * 32
    assert unnamed.contact is None
    assert unnamed.covered_by is None
    assert first.covered_by == PROTECT_MESSAGED
    assert first.covered_label == "you messaged"
    assert first.locked_at == 1_700_000_000
    assert second.covered_by is None
    assert second.covered is False
    assert locked_nodes(None, scored) == []


# -- the screen -------------------------------------------------------------------------


def _screen(nodes: list[LockedNode]):  # noqa: ANN202 - the screen under test
    """The locked screen over resolved locks, in the order that the list opens with."""
    from meshterm.ui.contactlist import LOCKED_SORT_COLUMNS, LOCKED_SORT_OPENS_ASCENDING
    from meshterm.ui.locked_screen import LockedScreen, locked_list_rows
    from meshterm.ui.widgets import ContactsSort

    rows = locked_list_rows(nodes)
    sort = ContactsSort.from_name("covered", LOCKED_SORT_COLUMNS, LOCKED_SORT_OPENS_ASCENDING)
    return LockedScreen(rows, sum(1 for node in nodes if node.covered), 2, sort), rows


def test_the_screen_opens_on_the_locks_that_a_rule_covers() -> None:
    """The locks that the screen exists to find are at the top of it.

    A text lane sorts a blank value after each value, so the covered locks lead and the
    locks that nothing else holds collect at the bottom.
    """
    alice = _contact("Alice", "aa")
    zoe = _contact("Zoe", "bb")
    nodes = [
        LockedNode(key="aa" * 32, contact=alice, locked_at=1_700_000_000),
        LockedNode(key="bb" * 32, contact=zoe, covered_by=PROTECT_MESSAGED),
    ]
    screen, _ = _screen(nodes)
    assert screen.title == "Locked contacts · 2 locked · 1 covered"
    # A narrow frame gives up the words and keeps both numbers.
    assert screen.short_title == "Locked · 2 · 1"
    assert "Enter unlock" in screen.footer_hint
    drawn = screen.render_body(72)
    # The header is the first line, then Zoe (covered), then Alice.
    assert "NAME" in drawn[0]
    assert "Zoe" in drawn[1]
    assert "Alice" in drawn[2]
    # The lane adds nothing of its own: Enter is a key of both handhelds and the border hint
    # names it, so the list keeps the shared pager of each select list. A screen that draws
    # the bulk row has a section, and F1 and F2 then carry the section jumps, exactly as
    # they do on the Contacts list with its tail.
    bare, _ = _screen([LockedNode(key="aa" * 32, contact=alice)])
    assert [slot.label if slot else "" for slot in bare.picocalc_lyra_lane] == [
        "",
        "",
        "Sort →",
        "Page ↓",
        "Page ↑",
    ]
    assert [slot.label if slot else "" for slot in screen.picocalc_lyra_lane][:2] == [
        "Sect ↑",
        "Sect ↓",
    ]


def test_a_lock_with_no_time_draws_a_dash_and_never_the_word_never() -> None:
    """``never`` on that lane would say that the node was never locked.

    Each row of this screen is locked. A lock from before MeshTerm stored the time is still
    a lock, so the lane says that it has no value and nothing else.
    """
    from datetime import datetime, timezone

    heard = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)
    alice = Contact(name="Alice", public_key="aa" * 32, key_prefix="aa" * 6, last_seen=heard)
    screen, _ = _screen([LockedNode(key="aa" * 32, contact=alice)])
    body = "".join(screen.render_body(72))
    # The HEARD lane has an age, so the one lane that could say "never" is the LOCKED lane,
    # and it says nothing of the kind.
    assert "never" not in body
    assert "—" in body


def test_no_row_wears_a_padlock() -> None:
    """Each row of this list is locked, so a mark on all of them says nothing."""
    from meshterm.ui.contactlist import _row_marks

    _, rows = _screen([LockedNode(key="aa" * 32, contact=_contact("Alice", "aa"))])
    assert [_row_marks(row) for row in rows] == [""]
    assert rows[0].locked is False


def test_the_bulk_row_appears_only_where_a_rule_covers_a_lock() -> None:
    """It is a row that acts on the page, so it is there only while it has work.

    The words count the locks, and one lock reads as a sentence and not as a numeral.
    """
    alice = LockedNode(key="aa" * 32, contact=_contact("Alice", "aa"))
    covered = LockedNode(key="bb" * 32, contact=_contact("Zoe", "bb"), covered_by=PROTECT_MESSAGED)
    assert "Unlock" not in "".join(_screen([alice])[0].render_body(72))
    one = "".join(_screen([alice, covered])[0].render_body(72))
    assert "Unlock the one lock that a rule covers…" in one
    two = _contact("Yan", "cc")
    many = "".join(
        _screen([covered, LockedNode(key="cc" * 32, contact=two, covered_by=PROTECT_ADMIN)])[
            0
        ].render_body(72)
    )
    assert "Unlock the 2 locks that a rule covers…" in many


def test_the_title_and_the_bulk_row_count_down_together() -> None:
    """The counts are the acknowledgement of an unlock, so both are composed again."""
    from meshterm.ui.locked_screen import locked_list_rows

    alice = LockedNode(key="aa" * 32, contact=_contact("Alice", "aa"))
    covered = LockedNode(key="bb" * 32, contact=_contact("Zoe", "bb"), covered_by=PROTECT_MESSAGED)
    screen, _ = _screen([alice, covered])
    screen.drop(locked_list_rows([alice]), 0)
    assert screen.title == "Locked contacts · 1 locked"
    assert screen.short_title == "Locked · 1"
    assert "Unlock" not in "".join(screen.render_body(72))


# -- the visit --------------------------------------------------------------------------


class _Repo:
    """The history, stated as the signals that it would give."""

    def __init__(self, signals: dict[str, ContactSignals]) -> None:
        self._signals = signals

    def contact_signals(self, nodes):  # noqa: ANN001, ANN202
        return {
            node: self._signals.get(node, ContactSignals(node=node, heard_age_days=200.0))
            for node in nodes
        }

    def channel_post_counts(self):  # noqa: ANN202
        return {}


class _Session:
    """The part of the session that the visit of the list needs."""

    def __init__(self, picks: list[str], *, commits: bool = True) -> None:
        self.picks = picks
        self.pushed: list = []
        self.asked: list[str] = []
        self._commits = commits

    @asynccontextmanager
    async def stay(self, screen: object):  # noqa: ANN202 - the visit of the stub
        self.pushed.append(screen)
        yield _Visit(screen, self.picks)

    @asynccontextmanager
    async def busy_overlay(self, message: str = "", *, title: str = ""):  # noqa: ANN202
        yield

    async def button_dialog(self, prompt, buttons, **kwargs):  # noqa: ANN001, ANN003, ANN202
        self.asked.append(str(prompt))
        return buttons[1][1] if self._commits else buttons[0][1]


class _Visit:
    """One round of the screen that stays: the next row that the script picks."""

    def __init__(self, screen: object, picks: list[str]) -> None:
        self._screen = screen
        self._picks = picks

    async def result(self) -> object:
        """The value of the row that the script named next, or the bulk row."""
        wanted = self._picks.pop(0)
        if wanted == "*covered":
            return ("unlock-covered",)
        if wanted == "*esc":
            from meshterm.ui.tui.screen import CANCEL

            return CANCEL
        rows = self._screen._contact_rows  # noqa: SLF001 - the rows under test
        return next(row.value for row in rows if (row.name or row.key) == wanted)


class _Ctx:
    """A context with a history, a store, and a menu surface. No device writes occur here."""

    def __init__(self, tmp_path: Path, contacts: list[Contact], session: _Session) -> None:
        from meshterm.ui.surface import TuiUi

        self.repo = _Repo(
            {
                (c.public_key or "")[:12]: ContactSignals(
                    node=(c.public_key or "")[:12],
                    heard_age_days=2.0,
                    known_days=40.0,
                    dm_outbound=2 if c.name == "Zoe" else 0,
                    dm_total=2 if c.name == "Zoe" else 0,
                )
                for c in contacts
            }
        )
        self.log = logging.getLogger("test.locks")
        self.contact_store = ContactStore(tmp_path / "contacts.json")
        self.watch_store = None
        self.admin_store = None
        self.mute_store = None
        self.places = None
        self.ui = TuiUi(session)
        self.devstate = SimpleNamespace(self_info=self._self_info, contacts=self._contacts)
        self._contact_list = list(contacts)

    async def _self_info(self) -> dict:
        return {"public_key": _SELF}

    async def _contacts(self) -> list[Contact]:
        return list(self._contact_list)


@pytest.mark.asyncio
async def test_enter_takes_one_lock_off_and_the_bulk_row_takes_off_the_covered_ones(
    tmp_path: Path,
) -> None:
    """The two verbs of the screen, and the close when the last lock goes.

    The bulk row asks first, because it acts on rows that the user did not highlight. It is
    not a loss: each contact stays, kept by the rule that the dialog names.
    """
    from meshterm.ui.locked_screen import open_locked

    alice = _contact("Alice", "aa")
    zoe = _contact("Zoe", "bb")
    session = _Session(["Alice", "*covered"])
    ctx = _Ctx(tmp_path, [alice, zoe], session)
    ctx.contact_store.remember_all(_SELF, [alice, zoe])
    ctx.contact_store.set_locked(_SELF, alice, True, when=1_700_000_000)
    ctx.contact_store.set_locked(_SELF, zoe, True, when=1_700_000_500)

    changed = await open_locked(ctx, _SELF, 2)

    assert changed is True
    assert ctx.contact_store.locked_keys() == frozenset()
    assert len(session.pushed) == 1  # one screen for the whole visit, drawn again in place
    assert len(session.asked) == 1  # the bulk row asked, and Enter on a row did not
    assert "you wrote to them" in session.asked[0]


@pytest.mark.asyncio
async def test_the_bulk_row_takes_nothing_off_when_the_user_backs_out(tmp_path: Path) -> None:
    """Cancel on the confirm leaves every lock, and the screen stays where it was."""
    from meshterm.ui.locked_screen import open_locked

    zoe = _contact("Zoe", "bb")
    session = _Session(["*covered", "*esc"], commits=False)
    ctx = _Ctx(tmp_path, [zoe], session)
    ctx.contact_store.remember_all(_SELF, [zoe])
    ctx.contact_store.set_locked(_SELF, zoe, True, when=1_700_000_500)

    changed = await open_locked(ctx, _SELF, 2)

    assert changed is False
    assert ctx.contact_store.locked_keys() == frozenset({"bb" * 32})


# -- the way in -------------------------------------------------------------------------


def test_the_contacts_list_offers_the_locked_list_only_while_something_is_locked() -> None:
    """The row is a way into a list, so it is absent while that list is empty.

    It is the same rule that the two rows above it follow. The row carries its count, so
    the user sees it without opening the list.
    """
    from meshterm.ui.contacts_screen import ContactsScreen
    from meshterm.ui.widgets import ContactsSort

    def rows_of(locked_count: int) -> str:
        screen = ContactsScreen(
            "Us",
            "cc" * 32,
            [_contact("Alice", "aa")],
            1,
            {},
            ContactsSort.from_name("name"),
            locked_count=locked_count,
        )
        return "".join(screen.render_body(72))

    assert "Locked contacts" not in rows_of(0)
    drawn = rows_of(37)
    assert "Locked contacts" in drawn
    assert "37" in drawn
