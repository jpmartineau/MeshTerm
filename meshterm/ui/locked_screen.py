# SPDX-License-Identifier: Apache-2.0
"""The Locked contacts list: every lock that you set, and which of them a rule repeats.

A lock is the decision of the user that one contact stays, whatever the archive sweep
calculates about it (refer to :data:`~meshterm.core.contact_score.PROTECT_LOCKED`). It is
set where the contact is: ^K on the Contacts list, the ``Lock`` row of the Node detail page,
or ^K on the author of a message. **This screen is where the locks are seen together, and
it is the one place that takes one off.** It exists for two reasons.

The first is that a lock holds on **every** radio (refer to
:class:`~meshterm.core.contact_store.ContactStore`), so a node that one radio locked is
locked on a radio that never held it as a contact. Such a lock is in no other list of this
device. The Muted nodes list is here for the same reason, and the two screens are built the
same way.

The second is that the locks and the rules of MeshTerm **overlap**. You wrote to that node,
you manage it, you starred it, or it wrote to you: each of those keeps the contact on its
own, so the lock on it holds nothing up (refer to
:func:`~meshterm.core.contact_score.covering_protection`). The ``COVERED`` lane names that
rule where there is one, the list opens sorted on that lane, and the row at the bottom
takes every such lock off in one action. Without the review, a user who locks each
recognized contact builds a second list of claims that nothing ever reads back, and the
locks that matter are lost among the locks that repeat MeshTerm.

The lanes are ``NAME · HEARD · LOCKED · COVERED · KEY``
(:data:`~meshterm.ui.contactlist.LOCKED_LANES`), with the sort, the filter, and the panning
of each other contact list. ``HEARD`` and ``LOCKED`` are the two halves of *is this claim
still worth anything*: a node that went quiet a year ago, locked the year before, is the
first lock to go. A lock whose time MeshTerm does not have draws ``—`` on the ``LOCKED``
lane and never ``never``, which would say that the node was never locked.

A node that this radio does not hold as a contact draws the ``○`` of an unidentified node,
with ``—`` in each lane. Nothing here can name it or measure it, and the sweep of this radio
can take nothing that is not in its table. The grammar of the app says that on its own, so
the screen needs no sentence for it.

**Enter unlocks**, and it is the only verb on a row. Each row is locked, so there is exactly
one thing to do to a row. There is no confirm: an unlock writes nothing to the device and
loses nothing, the title counts down, and the contact can be locked again where it was
locked from. When the last row goes, the screen closes, because a list with nothing in it
says less than the note that MeshTerm shows instead.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from ..core.locks import LockedNode, locked_nodes
from .contactlist import (
    LOCKED_LANES,
    LOCKED_SORT_COLUMNS,
    LOCKED_SORT_OPENS_ASCENDING,
    ContactListScreen,
    ContactRow,
)
from .menus import marked_label
from .tui import Choice, Separator
from .tui.screen import CANCEL
from .widgets import ContactsSort

if TYPE_CHECKING:
    from ..context import AppContext
    from ..services.places import PlaceService

#: The footer of the list: navigation, the sort, the filter, the verb, then Esc last. The
#: verb is ``Enter unlock`` and not the generic ``Enter select``, because the row commits one
#: named action (refer to the UX standards: a specific committing verb is allowed where it is
#: not a synonym of the generic three).
_HINT = "↑↓ move · ^←→↑↓ sort · type to filter · Enter unlock · Esc back"

#: The value of the bulk row, which is no :class:`~meshterm.core.locks.LockedNode`.
_UNLOCK_COVERED = ("unlock-covered",)


def _locked_time(stamp: int | None) -> datetime | None:
    """A stored lock time as a UTC datetime with a time zone, or ``None`` if it has none.

    The store keeps the time as Unix seconds (refer to
    :meth:`~meshterm.core.contact_store.ContactStore.locks`), and the lane draws it as an age
    in local time.
    """
    return None if stamp is None else datetime.fromtimestamp(stamp, tz=timezone.utc)


def locked_list_rows(nodes: list[LockedNode]) -> list[ContactRow]:
    """Change the resolved locks into row data for the shared contact list.

    Args:
        nodes: The resolved locks (refer to :func:`~meshterm.core.locks.locked_nodes`).

    Returns:
        One :class:`~meshterm.ui.contactlist.ContactRow` for each lock. The
        :class:`~meshterm.core.locks.LockedNode` is the value of the row, so Enter has
        everything that the unlock needs and looks nothing up again.

    A row carries no padlock. Each row of this list is locked, so a mark on all of them says
    nothing, exactly as the Archived list draws no ``💾`` and the Muted list no ``🙊``.
    """
    rows = []
    for node in nodes:
        contact = node.contact
        rows.append(
            ContactRow(
                value=node,
                name=node.name or None,
                key=(contact.public_key if contact is not None else "") or node.key,
                node_type=contact.node_type if contact is not None else None,
                last_seen=contact.last_seen if contact is not None else None,
                locked_at=_locked_time(node.locked_at),
                covered_by=node.covered_label or None,
                # A lock on a node that this radio does not hold as a contact. A type mark
                # would be a claim about a node that nothing here identified.
                unknown=contact is None,
            )
        )
    return rows


def _title(total: int, covered: int) -> str:
    """The heading of the list, which carries both counts.

    The first count is the acknowledgement of an unlock: the row goes and the number goes
    down. The second is the finding of the screen, and it is why the screen is worth
    opening.
    """
    title = f"Locked contacts · {total} locked"
    return f"{title} · {covered} covered" if covered else title


def _short_title(total: int, covered: int) -> str:
    """The heading for a frame that is too narrow for the words, with both counts kept.

    The numbers are what the title says. The words around them are what a narrow frame can
    give up, the same trade that the Contacts title makes (``Contacts · 198 + 123``).
    """
    return f"Locked · {total} · {covered}" if covered else f"Locked · {total}"


def _bulk_row(covered: int) -> list:
    """The row that takes off every lock that a rule already covers, or no row at all.

    It is a row that **acts on the page**, so a typed filter keeps it (``always_shown``):
    the filter searches the locks, and this is not one of them. The ``…`` says that it asks
    first. It appears only while there is something for it to do.
    """
    if not covered:
        return []
    # "the one lock" and not "the 1 lock": the row is a sentence, and a numeral of one in it
    # reads as a count that MeshTerm left in by mistake.
    many = f"the {covered} locks" if covered > 1 else "the one lock"
    label = marked_label("🔓", f"Unlock {many} that a rule covers…", "")
    return [
        Separator(" "),
        Choice(title=label, value=_UNLOCK_COVERED, always_shown=True),
    ]


class LockedScreen(ContactListScreen):
    """A full-screen, sortable list of every node that the user locked."""

    def __init__(
        self,
        rows: list[ContactRow],
        covered: int,
        prefix_bytes: int,
        sort: ContactsSort,
        places: PlaceService | None = None,
    ) -> None:
        """Build the list over locks that MeshTerm already resolved.

        Args:
            rows: The lane data of the locks (refer to :func:`locked_list_rows`).
            covered: How many of those locks another rule already covers. It gates the bulk
                row and it is in the title.
            prefix_bytes: The path hash width in bytes to highlight in each key.
            sort: The sort. The Ctrl+arrows change it in place. Its ring should span
                :data:`~meshterm.ui.contactlist.LOCKED_SORT_COLUMNS`.
            places: The places of the nodes, for the filter. With ``None``, the filter
                matches the name and the key alone.
        """
        super().__init__(
            _title(len(rows), covered),
            rows=rows,
            prefix_bytes=prefix_bytes,
            sort=sort,
            tail=_bulk_row(covered),
            footer_hint=_HINT,
            lanes=LOCKED_LANES,
            pan=True,
            places=places,
        )
        self.short_title = _short_title(len(rows), covered)

    def drop(self, rows: list[ContactRow], covered: int) -> None:
        """Draw the list again after an unlock, with both counts of the title down.

        The rows are *data* here, and the data is a file that answers from memory. So this
        is the case for drawing in place and not for a new screen: the highlight moves to
        the next row, and the sort, the scroll, and a typed filter all stay where they were
        (refer to :meth:`~meshterm.ui.contactlist.ContactListScreen.update_rows`). The bulk
        row is composed again with them, because its own count just changed.
        """
        self.title = _title(len(rows), covered)
        self.short_title = _short_title(len(rows), covered)
        self._tail = _bulk_row(covered)
        self.update_rows(rows)


async def open_locked(ctx: AppContext, self_key: str, prefix_bytes: int) -> bool:
    """Open the locked list. Enter unlocks the highlighted node, and Esc leaves.

    The list stays pushed for the whole visit. An unlock needs no device and no other page,
    so only the confirm of the bulk row floats above this screen.

    The ranking runs one time, before the screen is drawn, because the ``COVERED`` lane
    needs the same evidence that the sweep reads (refer to
    :func:`~meshterm.ui.sweep_screen.rank_for_sweep`). An unlock changes no evidence, so the
    rows after it are composed again from the answer that MeshTerm already has.

    Args:
        ctx: The shared application context (interactive menu).
        self_key: The public key of the device (hex), for the ranking.
        prefix_bytes: The path hash width in bytes to highlight in each key.

    Returns:
        ``True`` if the user unlocked anything, so that the list of the caller knows that it
        must draw its mark column again.

    Raises:
        RuntimeError: If the caller is outside the interactive menu.
    """
    from .surface import TuiUi
    from .sweep_screen import rank_for_sweep

    if not isinstance(ctx.ui, TuiUi):  # pragma: no cover - the caller is for the menu only
        raise RuntimeError("the locked list is only available in the menu")
    store = getattr(ctx, "contact_store", None)
    async with ctx.ui.busy_overlay("Reading the locks"):
        contacts = await ctx.devstate.contacts()
        ranked = await rank_for_sweep(ctx, contacts, self_key)
    nodes = locked_nodes(store, ranked)
    if not nodes or store is None:  # pragma: no cover - the row that opens this is gated
        ctx.ui.note("[muted]nothing is locked[/muted]")
        return False

    def compose() -> tuple[list[ContactRow], int]:
        """The rows of the locks that are left, and how many of them a rule covers."""
        left = [node for node in nodes if store.is_locked(node.key)]
        return locked_list_rows(left), sum(1 for node in left if node.covered)

    session = ctx.ui.session
    sort = ContactsSort.from_name("covered", LOCKED_SORT_COLUMNS, LOCKED_SORT_OPENS_ASCENDING)
    rows, covered = compose()
    screen = LockedScreen(rows, covered, prefix_bytes, sort, getattr(ctx, "places", None))
    changed = False
    async with session.stay(screen) as visit:
        while True:
            chosen = await visit.result()
            if chosen is CANCEL or chosen is None:  # Esc
                return changed
            if chosen == _UNLOCK_COVERED:
                if not await _confirm_covered(ctx, covered):
                    continue
                for node in nodes:
                    if node.covered:
                        store.unlock(node.key)
            elif isinstance(chosen, LockedNode):
                # No confirm and no notice, as on the node page and on ^K. The row that goes
                # is the acknowledgement, and the lock can be set again where it was set.
                store.unlock(chosen.key)
            else:  # pragma: no cover - the list has no other value
                continue
            changed = True
            rows, covered = compose()
            if not rows:
                # The last lock went. An empty screen that the user must leave with Esc
                # says less than the note that MeshTerm shows instead.
                ctx.ui.note("[muted]nothing is locked now[/muted]")
                return changed
            screen.drop(rows, covered)


async def _confirm_covered(ctx: AppContext, covered: int) -> bool:
    """Ask before the bulk unlock. Return whether the user commits.

    It is not ``destructive`` and not ``danger``: each of those contacts stays on the device,
    kept by the rule that the dialog names. Nothing is lost, and each lock can be set again
    on the page of its contact.
    """
    word = "lock" if covered == 1 else "locks"
    them = "that contact" if covered == 1 else "those contacts"
    return bool(
        await ctx.ui.dialog(
            f"MeshTerm already keeps {them} on its own: you wrote to them, you manage them, "
            f"you starred them, or they wrote to you. Take off the {covered} {word} that say "
            "the same thing? The contacts stay, and you can lock any of them again.",
            [("Cancel", False), ("Unlock", True)],
            title="Unlock",
            default=1,
        )
    )
