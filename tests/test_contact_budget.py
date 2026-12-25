# SPDX-License-Identifier: Apache-2.0
"""Tests for the contact budget (``services.contact_budget``).

A companion holds a fixed number of contacts, and a contact that the radio does not hold
cannot send a direct message at all. Thus these tests examine the rules on which the
safety of the service depends:

* It measures at connection, one time for each connection, and never on a clock.
* It reads the capacity and never guesses one.
* ``propose`` archives nothing. ``auto`` archives exactly the slots that were asked for.
* A protection holds against ``auto`` as it holds against the menu and the command line.
* The proposal shows where the room is made: on the ``Archive contacts`` row itself.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from meshterm.core.contact_score import ContactSignals
from meshterm.core.contact_store import ContactStore
from meshterm.core.models import Contact
from meshterm.services.contact_budget import BudgetReport, ContactBudget, report_notice

#: The self key of the device under test.
_SELF = "dd" * 32


def _contact(name: str, byte: str) -> Contact:
    """A contact with a distinct key, so each one has its own node id."""
    return Contact(name=name, public_key=byte * 32, key_prefix=byte * 6)


class _Repo:
    """The history, stated as the signals that it would give. Older names rank lower."""

    def __init__(self, ages: dict[str, float]) -> None:
        self._ages = ages

    def contact_signals(self, nodes):  # noqa: ANN001, ANN202
        return {
            node: ContactSignals(
                node=node,
                heard_age_days=self._ages.get(node, 50.0),
                known_days=self._ages.get(node, 50.0) + 30.0,
                packets=3,
            )
            for node in nodes
        }

    def channel_post_counts(self):  # noqa: ANN202
        return {}


class _Device:
    """A companion with a contact table of a stated size."""

    def __init__(self, contacts: list[Contact], capacity: object) -> None:
        self.contacts = list(contacts)
        self.removed: list[str] = []
        self._capacity = capacity
        self.queries = 0

    async def get_device_info(self) -> dict:
        self.queries += 1
        if isinstance(self._capacity, Exception):
            raise self._capacity
        return {"model": "test", "max_contacts": self._capacity}

    async def remove_contact(self, contact: Contact) -> None:
        self.removed.append(contact.name)
        self.contacts = [c for c in self.contacts if c.public_key != contact.public_key]


class _Ctx:
    """A context with a history, a store, a device, and the two preferences."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        count: int = 10,
        capacity: object = 20,
        headroom: int = 10,
        mode: str = "propose",
    ) -> None:
        contacts = [_contact(f"Node{i:02d}", f"{i + 16:02x}") for i in range(count)]
        # The first contact is the oldest, so it is the weakest and goes first.
        ages = {c.public_key[:12]: 400.0 - i * 10 for i, c in enumerate(contacts)}
        self.repo = _Repo(ages)
        self.log = logging.getLogger("test.budget")
        self.contact_store = ContactStore(tmp_path / "contacts.json")
        self.watch_store = None
        self.admin_store = None
        self.mute_store = None
        self.preferences = SimpleNamespace(contact_headroom=headroom, contact_sweep_mode=mode)
        self._dev = _Device(contacts, capacity)
        self._device = self._dev
        self.devstate = SimpleNamespace(
            self_info=self._self_info,
            contacts=self._contacts,
            invalidate_contacts=self._invalidate,
        )
        self.invalidated = 0

    async def _self_info(self) -> dict:
        return {"public_key": _SELF}

    async def _contacts(self) -> list[Contact]:
        return list(self._dev.contacts)

    def _invalidate(self) -> None:
        self.invalidated += 1

    async def device(self) -> _Device:
        return self._dev


async def test_a_table_with_room_is_measured_and_nothing_happens(tmp_path: Path) -> None:
    """The usual answer: the radio has the room that was asked for, and the report says so."""
    ctx = _Ctx(tmp_path, count=5, capacity=20, headroom=10)

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert (report.used, report.capacity, report.free) == (5, 20, 15)
    assert not report.tight
    assert report.archived == 0
    assert ctx._dev.removed == []


async def test_a_tight_table_is_reported_and_propose_archives_nothing(tmp_path: Path) -> None:
    """``propose`` measures and reports. An archive is a decision that the user makes."""
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=10)

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert report.free == 2
    assert report.tight
    assert report.short_by == 8
    assert report.archived == 0
    assert ctx._dev.removed == []


async def test_auto_archives_exactly_the_slots_that_were_asked_for(tmp_path: Path) -> None:
    """``auto`` frees the slots that the headroom is short by, and not one more.

    The weakest contacts go first, in the order of every preview, so a radio that is one
    contact over its headroom loses one contact.
    """
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=10, mode="auto")

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert report.archived == 8
    assert report.free == 10
    assert not report.tight
    # The weakest eight, which are the oldest eight.
    assert ctx._dev.removed == [f"Node{i:02d}" for i in range(8)]
    assert len(ctx.contact_store.archived(_SELF)) == 8
    assert ctx.invalidated == 1


async def test_auto_leaves_a_protected_contact_alone(tmp_path: Path) -> None:
    """A lock holds against the service as it holds against the menu and the command line.

    The service then archives what it can, and the report still says that the radio is
    short, because it is.
    """
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=10, mode="auto")
    for contact in ctx._dev.contacts[:6]:
        ctx.contact_store.set_locked(_SELF, contact, True)

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert not set(ctx._dev.removed) & {f"Node{i:02d}" for i in range(6)}
    assert report.archived == 8
    assert sorted(ctx._dev.removed) == [f"Node{i:02d}" for i in range(6, 14)]


async def test_auto_that_can_free_nothing_says_so_and_leaves_the_table(tmp_path: Path) -> None:
    """Every contact protected is a real answer, and the service must not force a sweep."""
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=10, mode="auto")
    for contact in ctx._dev.contacts:
        ctx.contact_store.set_locked(_SELF, contact, True)

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert report.archived == 0
    assert report.tight
    assert ctx._dev.removed == []


async def test_auto_leaves_every_kind_of_protected_contact_alone(tmp_path: Path) -> None:
    """Each rule that protects a contact holds against ``auto``, and not only the lock.

    The six weakest contacts each carry one rule: a star, a message that waits in the
    outbox, an admin login, a message that we sent, a message that it sent to us, and a
    lock. ``auto`` must go past all six and take the next weakest contacts.
    """
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=10, mode="auto")
    weakest = ctx._dev.contacts[:6]
    star, queued, managed, messaged, wrote = (c.public_key[:12] for c in weakest[:5])
    ctx.watch_store = SimpleNamespace(is_watched=lambda node: node == star)
    ctx.courier_store = SimpleNamespace(pending=lambda: [SimpleNamespace(node_key=queued)])
    ctx.admin_store = SimpleNamespace(get=lambda c: c.public_key[:12] == managed)
    ctx.contact_store.set_locked(_SELF, weakest[5], True)
    signals = ctx.repo.contact_signals

    def with_messages(nodes):  # noqa: ANN001, ANN202
        found = signals(nodes)
        for node, counts in ((messaged, (1, 1)), (wrote, (1, 0))):
            if node in found:
                found[node] = replace(found[node], dm_total=counts[0], dm_outbound=counts[1])
        return found

    ctx.repo.contact_signals = with_messages

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert not set(ctx._dev.removed) & {c.name for c in weakest}
    assert sorted(ctx._dev.removed) == [f"Node{i:02d}" for i in range(6, 14)]


async def test_auto_removes_nothing_when_the_device_has_no_key(tmp_path: Path) -> None:
    """Without a device key the store cannot keep an archived record.

    A removal there would be a delete that nothing can undo. Thus ``auto`` removes nothing,
    and the report counts each contact that it could not archive.
    """
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=10, mode="auto")

    async def no_key() -> dict:
        return {}

    ctx.devstate.self_info = no_key

    report = await ContactBudget(ctx).measure()

    assert report is not None
    assert ctx._dev.removed == []
    assert report.archived == 0
    assert report.failed == 8
    assert report.tight


async def test_the_mode_off_does_not_even_measure(tmp_path: Path) -> None:
    """``off`` reads nothing from the radio. Thus it costs a round trip of nothing."""
    ctx = _Ctx(tmp_path, count=18, capacity=20, mode="off")

    assert await ContactBudget(ctx).measure() is None
    assert ctx._dev.queries == 0


async def test_a_headroom_of_zero_switches_the_check_off(tmp_path: Path) -> None:
    """Zero free slots asked for is no budget to keep, so there is nothing to measure."""
    ctx = _Ctx(tmp_path, count=18, capacity=20, headroom=0)

    assert await ContactBudget(ctx).measure() is None
    assert ctx._dev.queries == 0


async def test_firmware_that_reports_no_capacity_gets_no_budget(tmp_path: Path) -> None:
    """The capacity is read and never guessed. Without it there is nothing to measure.

    A guessed capacity would archive contacts to fit a table size that MeshTerm invented.
    """
    for capacity in (None, 0, "many", RuntimeError("no such frame")):
        ctx = _Ctx(tmp_path, count=18, capacity=capacity, mode="auto")
        assert await ContactBudget(ctx).measure() is None, capacity
        assert ctx._dev.removed == []


async def test_one_connection_is_measured_one_time(tmp_path: Path) -> None:
    """The same connection is not measured again, and a new one is.

    A measurement reads the radio, so a hook that fires more than once for one connection
    would cost a round trip for an answer that cannot have changed.
    """
    ctx = _Ctx(tmp_path, count=5, capacity=20)
    service = ContactBudget(ctx)
    await service.start()
    assert service._task is not None
    await service._task
    assert ctx._dev.queries == 1

    service.on_connected(ctx._dev)
    assert ctx._dev.queries == 1

    other = _Device(list(ctx._dev.contacts), 20)
    ctx._dev = other
    service.on_connected(other)
    assert service._task is not None
    await service._task
    assert other.queries == 1


async def test_an_idle_service_does_nothing_at_a_connection(tmp_path: Path) -> None:
    """A scripted run never starts the service, so a connection there measures nothing."""
    ctx = _Ctx(tmp_path, count=18, capacity=20, mode="auto")
    service = ContactBudget(ctx)

    service.on_connected(ctx._dev)

    assert service._task is None
    assert ctx._dev.queries == 0
    assert ctx._dev.removed == []


async def test_a_measurement_that_fails_never_breaks_the_session(tmp_path: Path) -> None:
    """The service is best-effort at a connection, as each other step at a connection is."""
    ctx = _Ctx(tmp_path, count=5, capacity=20)

    async def _boom() -> list[Contact]:
        raise RuntimeError("the radio went away")

    ctx.devstate.contacts = _boom
    service = ContactBudget(ctx)
    await service.start()
    assert service._task is not None
    await service._task

    assert service.last_report is None


def test_the_notice_names_the_numbers_and_not_a_verdict() -> None:
    """A count can be checked against the Contacts list. The word "full" cannot be."""
    assert report_notice(BudgetReport(capacity=20, used=5, wanted=10)) == (
        "5 of 20 contacts, 15 free"
    )
    assert report_notice(BudgetReport(capacity=20, used=18, wanted=10)) == (
        "18 of 20 contacts, 2 free; 8 short of the 10 you asked to keep"
    )
    assert report_notice(BudgetReport(capacity=20, used=18, wanted=10, archived=8)) == (
        "18 of 20 contacts, 10 free (archived 8)"
    )
    assert report_notice(BudgetReport(capacity=20, used=18, wanted=10, archived=7, failed=1)) == (
        "18 of 20 contacts, 9 free (archived 7, 1 could not be removed)"
    )


def test_the_proposal_rides_the_row_that_makes_the_room() -> None:
    """``propose`` needs no place of its own: the sweep row says how little room is left.

    The row says nothing while the radio has the room that was asked for, and nothing at
    all before a measurement, because the atom reports a measurement and never a guess.
    """
    import re

    from meshterm.ui.contactlist import SORT_COLUMNS, SORT_OPENS_ASCENDING
    from meshterm.ui.contacts_screen import ContactsScreen
    from meshterm.ui.widgets import ContactsSort

    sort = ContactsSort.from_name("name", SORT_COLUMNS, SORT_OPENS_ASCENDING)
    contacts = [_contact("Alice", "aa"), _contact("Bob", "bb")]

    def body(**kwargs) -> str:  # noqa: ANN003
        screen = ContactsScreen("Us", "cc" * 32, contacts, 1, {}, sort, **kwargs)
        lines = screen.render_body(72)
        return "\n".join(re.sub(r"\x1b\[[0-9;]*m", "", line) for line in lines)

    # A measurement that found the table tight: the count rides the row.
    assert "Archive contacts…  ·  2 slots free" in body(slots_free=2)
    # One slot is one slot. "1 slots free" would read as a bug.
    assert "Archive contacts…  ·  1 slot free" in body(slots_free=1)
    # No measurement, or room to spare: the row is what it always was.
    plain = body()
    assert "Archive contacts…" in plain
    assert "free" not in plain


def test_the_two_preferences_are_in_the_registry_with_their_units() -> None:
    """A behaviour value belongs in the preference registry, and its unit lives in its name.

    A code constant that a reader cannot reach is a preference that nobody has.
    """
    from meshterm.core.preferences import PREFERENCES, current

    specs = {spec.key: spec for spec in PREFERENCES}
    headroom = specs["contact_headroom"]
    assert (headroom.group, headroom.value_type, headroom.unit) == ("Nodes", "int", "slots")
    assert headroom.minimum == 0
    mode = specs["contact_sweep_mode"]
    assert mode.value_type == "enum"
    assert set(mode.choices or {}) == {"off", "propose", "auto"}
    # Shipping as propose: the measurement is free, and the archive is the user's decision.
    prefs = current()
    assert prefs.contact_sweep_mode == "propose"
    assert prefs.contact_headroom == 10
