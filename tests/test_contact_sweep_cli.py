# SPDX-License-Identifier: Apache-2.0
"""Tests for the scripted face of the sweep (``meshterm contacts sweep``).

The menu asks a person one question at a time. A script states a policy and nobody reads
the answer, so these tests examine the rules that keep the scripted face safe:

* A protection holds, whatever the flags say.
* Two limits intersect, so a second flag can only make a sweep smaller.
* A limit is needed, and so is a decision between ``--dry-run`` and ``--yes``.
* The write archives in the store **after** each successful removal, and one bad contact
  costs its own row and nothing more.
* The exit status reports what occurred, and the two faces agree about it.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from meshterm.core import exitcodes
from meshterm.core.contact_score import ContactSignals
from meshterm.core.contact_store import ContactStore
from meshterm.core.models import (
    NODE_TYPE_CHAT,
    NODE_TYPE_REPEATER,
    NODE_TYPE_ROOM,
    Contact,
)
from meshterm.tools.contacts import ContactsTool

#: The self key of the device under test. An archive stamp is the fact of one radio, so the
#: store keeps it under this key.
_SELF = "dd" * 32


def _contact(name: str, byte: str, node_type: int | None = NODE_TYPE_CHAT) -> Contact:
    """A contact with a distinct key, so each one has its own node id."""
    return Contact(name=name, public_key=byte * 32, key_prefix=byte * 6, node_type=node_type)


class _Repo:
    """The history, stated as the signals that it would give."""

    def __init__(self, ages: dict[str, float]) -> None:
        self._ages = ages

    def contact_signals(self, nodes):  # noqa: ANN001, ANN202
        return {
            node: ContactSignals(
                node=node,
                heard_age_days=self._ages.get(node, 100.0),
                known_days=self._ages.get(node, 100.0) + 30.0,
                packets=4,
            )
            for node in nodes
        }

    def channel_post_counts(self):  # noqa: ANN202
        return {}


class _Device:
    """A companion that drops a contact from its table, and can refuse one by name."""

    def __init__(self, contacts: list[Contact], *, refuses: set[str] | None = None) -> None:
        self.contacts = list(contacts)
        self.removed: list[str] = []
        self._refuses = refuses or set()

    async def remove_contact(self, contact: Contact) -> None:
        if contact.name in self._refuses:
            raise RuntimeError("the radio said no")
        self.removed.append(contact.name)
        self.contacts = [c for c in self.contacts if c.public_key != contact.public_key]


class _Ctx:
    """A context with a history, a store, and a device. No screen and no session."""

    def __init__(
        self,
        tmp_path: Path,
        contacts: list[Contact],
        ages: dict[str, float],
        *,
        refuses: set[str] | None = None,
    ) -> None:
        self.repo = _Repo(ages)
        self.log = logging.getLogger("test.sweep")
        self.contact_store = ContactStore(tmp_path / "contacts.json")
        self.watch_store = None
        self.admin_store = None
        self.mute_store = None
        self.places = None
        self._device = _Device(contacts, refuses=refuses)
        self.devstate = SimpleNamespace(
            self_info=self._self_info,
            contacts=self._contacts,
            path_hash_mode=self._mode,
            invalidate_contacts=lambda: None,
        )

    async def _self_info(self) -> dict:
        return {"public_key": _SELF}

    async def _contacts(self) -> list[Contact]:
        return list(self._device.contacts)

    async def _mode(self) -> int:
        return 0

    async def device(self) -> _Device:
        return self._device


def _world(tmp_path: Path, **kwargs) -> _Ctx:  # noqa: ANN003
    """Five contacts, from the weakest (longest silent) to the strongest."""
    contacts = [
        _contact("Ancient", "a1"),
        _contact("Old", "b2", NODE_TYPE_REPEATER),
        _contact("Board", "c3", NODE_TYPE_ROOM),
        _contact("Recent", "d4"),
        _contact("Fresh", "e5", None),
    ]
    ages = {
        "a1" * 6: 400.0,
        "b2" * 6: 200.0,
        "c3" * 6: 100.0,
        "d4" * 6: 20.0,
        "e5" * 6: 1.0,
    }
    return _Ctx(tmp_path, contacts, ages, **kwargs)


async def _sweep(ctx: _Ctx, **params) -> object:  # noqa: ANN003
    """Run the sweep action with the defaults that the CLI validates."""
    base = {
        "action": "sweep",
        "keep": None,
        "keep_percent": None,
        "older_than_days": None,
        "types": (),
        "max": None,
        "dry_run": True,
        "yes": False,
    }
    return await ContactsTool().run(ctx, {**base, **params})


def _names(result) -> list[str]:  # noqa: ANN001
    """The names of the selected contacts, in the order of the report."""
    return [row["node"].name for row in result.report[1].rows]


def _counts(result) -> dict:  # noqa: ANN001
    """The counts block, which prints nothing and is the whole machine answer."""
    return dict(result.report[0].values)


async def test_keep_takes_the_weakest_and_leaves_the_strongest(tmp_path: Path) -> None:
    """``--keep`` is a count of the contacts to keep, and the weakest go first."""
    result = await _sweep(_world(tmp_path), keep=3)

    assert _names(result) == ["Ancient", "Old"]
    assert _counts(result)["selected"] == 2
    assert result.exit_code == exitcodes.OK


async def test_keep_percent_is_the_same_limit_in_the_unit_of_the_menu(tmp_path: Path) -> None:
    """``--keep-percent`` is the ladder of the menu, and it rounds up as the ladder does.

    Keeping 60% of five contacts keeps three. You cannot keep two and a half, and when you
    keep contacts, more is the safe direction.
    """
    result = await _sweep(_world(tmp_path), keep_percent=60)

    assert _names(result) == ["Ancient", "Old"]


async def test_older_than_days_takes_only_the_contacts_that_went_quiet(tmp_path: Path) -> None:
    """The age limit reads the last time that MeshTerm heard the node, and nothing else."""
    result = await _sweep(_world(tmp_path), older_than_days=150)

    assert _names(result) == ["Ancient", "Old"]


async def test_two_limits_intersect_so_a_second_flag_only_narrows(tmp_path: Path) -> None:
    """A script states a policy, and two limits together are a narrower policy than one.

    This is the safe direction for a command that nobody watches: another flag can only
    ever archive fewer contacts.
    """
    ctx = _world(tmp_path)
    wide = _names(await _sweep(ctx, keep=1))
    narrow = _names(await _sweep(ctx, keep=1, older_than_days=150))

    assert wide == ["Ancient", "Old", "Board", "Recent"]
    assert narrow == ["Ancient", "Old"]
    assert set(narrow) < set(wide)


async def test_max_caps_the_list_at_its_weakest_end(tmp_path: Path) -> None:
    """``--max`` keeps the first rows, which are the contacts that the sweep is most sure of."""
    result = await _sweep(_world(tmp_path), keep=0, max=2)

    assert _names(result) == ["Ancient", "Old"]


async def test_type_filters_by_role_and_never_takes_a_contact_with_no_type(
    tmp_path: Path,
) -> None:
    """``--type`` narrows to a role, and a node whose role MeshTerm never learned stays out.

    A filter narrows a destructive operation. The protections read a missing type the other
    way round, and that is the same intention: when the type is unknown, do less.
    """
    ctx = _world(tmp_path)
    assert _names(await _sweep(ctx, keep=0, types=("repeater",))) == ["Old"]
    assert _names(await _sweep(ctx, keep=0, types=("room",))) == ["Board"]
    assert _names(await _sweep(ctx, keep=0, types=("companion",))) == ["Ancient", "Recent"]
    # "Fresh" advertised no type at all, so no --type value matches it.
    assert "Fresh" not in _names(await _sweep(ctx, keep=0, types=("companion",)))


async def test_a_protected_contact_is_never_selected_whatever_the_flags_say(
    tmp_path: Path,
) -> None:
    """A lock holds against the most aggressive sweep that the flags can state."""
    ctx = _world(tmp_path)
    locked = next(c for c in ctx._device.contacts if c.name == "Ancient")
    ctx.contact_store.set_locked(_SELF, locked, True)

    result = await _sweep(ctx, keep=0, older_than_days=1)

    assert "Ancient" not in _names(result)
    assert _names(result) == ["Old", "Board", "Recent", "Fresh"]


async def test_nothing_selected_is_not_a_failure(tmp_path: Path) -> None:
    """A sweep that found nothing weak enough reports an empty result, and that is a fact."""
    result = await _sweep(_world(tmp_path), older_than_days=5000)

    assert _names(result) == []
    assert result.exit_code == exitcodes.NO_RESULT
    assert _counts(result) == {
        "selected": 0,
        "archived": 0,
        "failed": 0,
        "kept": 5,
        "dry_run": True,
    }


async def test_a_dry_run_archives_nothing_and_says_so_on_each_row(tmp_path: Path) -> None:
    """``--dry-run`` reports what it would take. The device keeps every contact."""
    ctx = _world(tmp_path)

    result = await _sweep(ctx, keep=3, dry_run=True)

    assert ctx._device.removed == []
    assert all(row["archived"] is False for row in result.report[1].rows)
    assert _counts(result)["dry_run"] is True
    assert len(ctx.contact_store.archived(_SELF)) == 0


async def test_yes_removes_each_contact_from_the_device_and_archives_it_here(
    tmp_path: Path,
) -> None:
    """The write: off the device, and into the store with an archive stamp."""
    ctx = _world(tmp_path)

    result = await _sweep(ctx, keep=3, dry_run=False, yes=True)

    assert ctx._device.removed == ["Ancient", "Old"]
    assert [c.name for c in ctx._device.contacts] == ["Board", "Recent", "Fresh"]
    assert sorted(r.name for r in ctx.contact_store.archived(_SELF)) == ["Ancient", "Old"]
    assert all(row["archived"] is True for row in result.report[1].rows)
    assert _counts(result)["archived"] == 2
    assert result.exit_code == exitcodes.OK


async def test_one_contact_that_cannot_be_removed_costs_its_own_row_and_no_more(
    tmp_path: Path,
) -> None:
    """The sweep goes on after a failure, and the document names the row that failed.

    A caller reads which contact needs attention, and not only how many do.
    """
    ctx = _world(tmp_path, refuses={"Ancient"})

    result = await _sweep(ctx, keep=3, dry_run=False, yes=True)

    assert ctx._device.removed == ["Old"]
    assert [r.name for r in ctx.contact_store.archived(_SELF)] == ["Old"]
    rows = {row["node"].name: row["archived"] for row in result.report[1].rows}
    assert rows == {"Ancient": False, "Old": True}
    assert _counts(result)["failed"] == 1
    # One removal worked, so the run was a success with a count. A caller can run it again.
    assert result.exit_code == exitcodes.OK


async def test_a_sweep_that_removed_nothing_at_all_is_a_device_failure(tmp_path: Path) -> None:
    """The removal is a local command to the companion.

    Thus a refusal of every one of them is a failure of the device.
    """
    ctx = _world(tmp_path, refuses={"Ancient", "Old"})

    result = await _sweep(ctx, keep=3, dry_run=False, yes=True)

    assert result.exit_code == exitcodes.DEVICE
    assert _counts(result)["archived"] == 0
    assert _counts(result)["failed"] == 2


async def test_the_rank_is_in_the_document_and_in_no_column(tmp_path: Path) -> None:
    """The rank repeats the order of the rows, so it earns no column and stays in the document.

    The preview of the menu dropped the same lane for the same reason. A caller that sets
    its own threshold needs the number, and has no table to read an order from.
    """
    result = await _sweep(_world(tmp_path), keep=3)
    listing = result.report[1]

    percentile = next(c for c in listing.columns if c.key == "percentile")
    assert percentile.lanes == ()
    assert all(isinstance(row["percentile"], int) for row in listing.rows)
    assert "percentile" not in listing.order


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (["sweep"], "a sweep needs a limit"),
        (["sweep", "--keep", "2", "--keep-percent", "50", "--dry-run"], "two units of one limit"),
        (["sweep", "--keep", "2"], "--dry-run"),
        (["sweep", "--keep", "2", "--dry-run", "--yes"], "--dry-run"),
        (["sweep", "--keep", "-1", "--dry-run"], "cannot be negative"),
        (["sweep", "--keep-percent", "0", "--dry-run"], "from 1 to 100"),
        (["sweep", "--older-than-days", "0", "--dry-run"], "more than zero"),
        (["sweep", "--keep", "2", "--max", "0", "--dry-run"], "at least 1"),
        (["sweep", "--keep", "2", "--type", "gateway", "--dry-run"], "--type must be one of"),
    ],
)
def test_a_command_line_that_states_no_clear_intention_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], says: str
) -> None:
    """Each of these refusals exists because the alternative is a silent sweep.

    A missing limit would sweep everything. A missing decision would archive on a command
    line that only asked a question. Two units of one limit, or two intentions, state two
    different things, and the command cannot choose between them.
    """
    from meshterm.cli import app

    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path / "home"))
    result = CliRunner().invoke(app, ["--mock", "contacts", *args])

    assert result.exit_code == exitcodes.USAGE
    assert says in result.stderr + result.stdout


def test_the_bare_command_is_still_the_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``contacts`` became a group, and ``meshterm contacts`` must still print the list.

    ``--sort`` moved to the group itself for this reason, so no caller has to change.
    """
    from meshterm.cli import app

    monkeypatch.setenv("MESHTERM_HOME", str(tmp_path / "home"))
    result = CliRunner().invoke(app, ["--mock", "contacts", "--sort", "name"])

    assert result.exit_code == exitcodes.OK
    assert result.stdout.splitlines()[0].split() == [
        "NAME",
        "TYPE",
        "HEARD",
        "PKTS",
        "HASH",
        "LOCATION",
        "PLACE",
        "KEY",
    ]


async def test_the_tool_itself_archives_nothing_without_an_explicit_yes(tmp_path: Path) -> None:
    """The refusal lives in the tool, and not only in the flag that the CLI validates.

    A caller that reaches the tool another way, with neither flag set, must not archive. The
    report then says ``dry_run``, because that is what occurred and not what was asked for.
    """
    ctx = _world(tmp_path)

    result = await _sweep(ctx, keep=3, dry_run=False, yes=False)

    assert ctx._device.removed == []
    assert _counts(result)["dry_run"] is True
    assert _counts(result)["selected"] == 2
