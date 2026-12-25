# SPDX-License-Identifier: Apache-2.0
"""An archived record goes on learning from what MeshTerm hears.

A device read reports only the contacts that the device holds. An archived contact is not
one of them, so its record was written one time, on the day of the sweep, and nothing
updated it after that. The node went on advertising, and MeshTerm went on hearing it.

These tests examine the repair:

* The store takes a newer name, type, position, and time for an **archived** record, and it
  leaves a live contact to its device read.
* It never replaces a value with nothing, and it never moves the archive stamp.
* The history can be asked about a set of nodes, so the refresh reads no more than it needs.
* The Archived list does the refresh one time for each visit, so each other surface reads a
  record that is current.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from meshterm.core.contact_store import ContactStore
from meshterm.core.models import NODE_TYPE_CHAT, NODE_TYPE_REPEATER, Contact, Observation
from meshterm.persistence.repository import Repository

#: The public key of the radio under test.
_SELF = "dd" * 32

_THEN = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)
_NOW = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)


def _contact(name: str, byte: str, **kwargs) -> Contact:  # noqa: ANN003
    """A contact with a key of its own."""
    return Contact(name=name, public_key=byte * 32, key_prefix=byte * 6, **kwargs)


def _heard(name: str, byte: str, **kwargs) -> dict[str, Contact]:  # noqa: ANN003
    """What MeshTerm heard, in the shape that ``remember_heard`` takes."""
    return {byte * 6: _contact(name, byte, **kwargs)}


# -- the store --------------------------------------------------------------------------


def test_an_archived_record_takes_the_name_and_the_place_that_we_hear(tmp_path: Path) -> None:
    """The record stops being frozen, and the archive stamp does not move.

    The Archived list can then be searched by the name that the node uses now, and an
    unarchive writes that name to the radio instead of the name of the sweep day.
    """
    store = ContactStore(tmp_path / "contacts.json")
    alice = _contact("Alice", "aa", node_type=NODE_TYPE_CHAT, lat=45.5, lon=-73.6)
    store.archive(_SELF, alice, when=1_700_000_000)

    changed = store.remember_heard(
        _SELF,
        _heard("Alice II", "aa", node_type=NODE_TYPE_REPEATER, lat=46.0, lon=-74.0, last_seen=_NOW),
    )

    assert [c.name for c in changed] == ["Alice II"]
    record = store.archived(_SELF)[0]
    assert record.name == "Alice II"
    assert record.node_type == NODE_TYPE_REPEATER
    assert (record.lat, record.lon) == (46.0, -74.0)
    assert record.last_advert == int(_NOW.timestamp())
    assert record.archived_at == 1_700_000_000  # hearing a node says nothing about a table
    assert record.archived is True
    # It is on the file, so the next session and the unarchive write both read it.
    assert ContactStore(tmp_path / "contacts.json").archived(_SELF)[0].name == "Alice II"


def test_a_live_contact_keeps_what_its_device_said(tmp_path: Path) -> None:
    """A device knows its own table better than we do, so only an archived record changes.

    A live contact gets each field from the device read (``remember_all``). If this method
    touched it as well, our own reception would argue with the radio about a row that the
    radio holds.
    """
    store = ContactStore(tmp_path / "contacts.json")
    store.remember_all(_SELF, [_contact("Bob", "bb")])

    assert store.remember_heard(_SELF, _heard("Bob II", "bb", last_seen=_NOW)) == []
    assert store.contacts(_SELF)[0].name == "Bob"


def test_the_refresh_never_replaces_a_value_with_nothing(tmp_path: Path) -> None:
    """A node that advertises no position keeps the position that the record has.

    An advert without a position is not evidence that the node moved to nowhere. The same
    holds for a name and for a type. The store writes only a real change, so a reception
    that says nothing new writes nothing at all.
    """
    store = ContactStore(tmp_path / "contacts.json")
    alice = _contact("Alice", "aa", node_type=NODE_TYPE_CHAT, lat=45.5, lon=-73.6)
    store.archive(_SELF, alice, when=1_700_000_000)
    before = (tmp_path / "contacts.json").read_text(encoding="utf-8")

    assert store.remember_heard(_SELF, _heard("", "aa")) == []
    record = store.archived(_SELF)[0]
    assert record.name == "Alice"
    assert (record.lat, record.lon) == (45.5, -73.6)
    assert record.node_type == NODE_TYPE_CHAT
    assert (tmp_path / "contacts.json").read_text(encoding="utf-8") == before

    # An older reception does not pull the advert time backwards either.
    store.remember_heard(_SELF, _heard("Alice", "aa", last_seen=_NOW))
    store.remember_heard(_SELF, _heard("Alice", "aa", last_seen=_THEN))
    assert store.archived(_SELF)[0].last_advert == int(_NOW.timestamp())


def test_an_older_reception_never_puts_an_old_name_back(tmp_path: Path) -> None:
    """The radio can hear a newer advert while MeshTerm is not attached.

    The record then holds a name that our history never saw. A reception from before that
    advert is older evidence, so it must not rename the record to the old name. An advert
    time in the future is a wrong clock, and it does not stop a real reception.
    """
    store = ContactStore(tmp_path / "contacts.json")
    radio = _contact("Alice New", "aa", last_seen=_NOW, lat=45.5, lon=-73.6)
    store.archive(_SELF, radio, when=1_700_000_000)

    older = _heard("Alice Old", "aa", last_seen=_THEN, lat=1.0, lon=2.0)
    assert store.remember_heard(_SELF, older) == []
    record = store.archived(_SELF)[0]
    assert record.name == "Alice New"
    assert (record.lat, record.lon) == (45.5, -73.6)

    future = datetime(2099, 1, 1, tzinfo=timezone.utc)
    store.archive(_SELF, _contact("Bob", "bb", last_seen=future), when=1_700_000_000)
    changed = store.remember_heard(_SELF, _heard("Bob II", "bb", last_seen=_NOW))
    assert [c.name for c in changed] == ["Bob II"]


def test_the_refresh_asks_for_nothing_when_there_is_nothing_to_teach(tmp_path: Path) -> None:
    """An unknown device, an empty store, and an empty reception map all change nothing."""
    store = ContactStore(tmp_path / "contacts.json")
    store.archive(_SELF, _contact("Alice", "aa"), when=1_700_000_000)
    assert store.remember_heard("", _heard("X", "aa", last_seen=_NOW)) == []
    assert store.remember_heard("ee" * 32, _heard("X", "aa", last_seen=_NOW)) == []
    assert store.remember_heard(_SELF, {}) == []
    assert store.archived(_SELF)[0].name == "Alice"


# -- the history ------------------------------------------------------------------------


def test_the_history_can_be_asked_about_a_set_of_nodes(tmp_path: Path) -> None:
    """The refresh asks about the archived nodes alone, so the index answers the query.

    A scan of all the history for a handful of records would be the whole cost of the
    feature. An empty set reads nothing at all.
    """
    repo = Repository(tmp_path / "test.db")
    try:
        run = repo.start_run("monitor", {})
        repo.record_observation(run, Observation(node="aa" * 6, name="Alice", observed_at=_NOW))
        repo.record_observation(run, Observation(node="bb" * 6, name="Bob", observed_at=_NOW))

        assert {n.node for n in repo.heard_nodes()} == {"aa" * 6, "bb" * 6}
        assert [n.name for n in repo.heard_nodes(nodes=["aa" * 6])] == ["Alice"]
        assert repo.heard_nodes(nodes=[]) == []
        assert repo.heard_nodes(nodes=["ff" * 6]) == []
    finally:
        repo.close()


# -- the list ---------------------------------------------------------------------------


def test_the_archived_list_refreshes_its_records_when_it_opens(tmp_path: Path) -> None:
    """One refresh for each visit, and the rows draw the name that the node uses now.

    The surfaces after it (the node page, the unarchive write, the places of the nodes) all
    read the same record, so the refresh happens in one place and not in each of them.
    """
    from meshterm.ui.archived_screen import _relearn, archived_rows

    store = ContactStore(tmp_path / "contacts.json")
    store.archive(_SELF, _contact("Alice", "aa", lat=45.5, lon=-73.6), when=1_700_000_000)
    repo = Repository(tmp_path / "test.db")
    try:
        run = repo.start_run("monitor", {})
        repo.record_observation(
            run,
            Observation(node="aa" * 6, name="Alice II", lat=46.0, lon=-74.0, observed_at=_NOW),
        )
        ctx = SimpleNamespace(repo=repo, log=logging.getLogger("test.archived"))

        _relearn(ctx, store, _SELF)
    finally:
        repo.close()

    rows = archived_rows(store.archived(_SELF))
    assert [row.name for row in rows] == ["Alice II"]
    assert rows[0].value.lat == 46.0  # the record that Enter gives to the node page


def test_a_failed_history_read_never_stops_the_list(tmp_path: Path) -> None:
    """The list opens with the records that it has. A refresh is never a gate."""
    from meshterm.ui.archived_screen import _relearn

    store = ContactStore(tmp_path / "contacts.json")
    store.archive(_SELF, _contact("Alice", "aa"), when=1_700_000_000)

    class _Broken:
        def heard_nodes(self, **kwargs):  # noqa: ANN003, ANN202
            raise RuntimeError("the history is busy")

    ctx = SimpleNamespace(repo=_Broken(), log=logging.getLogger("test.archived"))
    _relearn(ctx, store, _SELF)
    _relearn(ctx, None, _SELF)
    _relearn(ctx, store, "")
    assert store.archived(_SELF)[0].name == "Alice"
