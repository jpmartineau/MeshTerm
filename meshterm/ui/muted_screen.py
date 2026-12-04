# SPDX-License-Identifier: Apache-2.0
"""The Muted nodes list: who you silenced, and the one way to let them speak again.

A mute on a node is set where the node is: the ``Mute node`` row of its Node detail page,
which ^O opens in a conversation for **each** author, contact of this device or not (refer
to :meth:`~meshterm.ui.node_detail_screen.ContactPages.show_writer`).
**This screen is where a mute is seen and undone**, and it is the only place in the menu
that shows the whole list. Two kinds of mute are in no other list:

* A mute on a node that is **not a contact of this device**. Its page opens from the
  message that it wrote, but no *list* of this device names it, so a user who wants to know
  what is muted has nowhere to look.
* A mute on a **name**, which is what MeshTerm must store for a channel sender that never
  advertised (refer to :mod:`~meshterm.core.mute_store`). Such a node is in no list of the
  device at all.

Without this screen, a mute of either kind was a door that only closed. The messages of a
muted node are left out of a channel, so there is no message left to open its page from,
and ``meshterm mute list`` on the command line was the one thing that could say what was
muted. A mute that the user cannot find is a mute that the user cannot undo.

The list has the same sortable and filterable lane layout as its two siblings, the Contacts
list and the Archived list, with its own lane set (``NAME · HEARD · PKTS · KEY``,
:data:`~meshterm.ui.contactlist.MUTED_LANES`). The ``HEARD`` and ``PKTS`` lanes answer the
question that brings the user here: *is this node still talking?* A node that went quiet a
year ago is a mute that can go.

A **name** mute draws the ``○`` unknown mark in place of a node type, and its name is in
the grey of an unidentified node, because that is what it is: nothing on this machine can
say which node writes that name. The same grammar as everywhere else in the app says it, so
the screen needs no sentence to explain the difference.

The F-key lane carries nothing of its own, and neither does the Archived list. The lane is
there to advertise what a handheld cannot otherwise reach: a Ctrl chord, or a bare letter.
Enter is a key of both keyboards and the border hint names it, so a chip for it would say a
second time what the hint already says.

**Enter unmutes**, and it is the only verb. Each row is muted, so there is exactly one thing
to do to a row, and Enter is how a list commits the action of its row. There is no confirm:
an unmute writes nothing to the device and loses nothing, the title counts down, and the
node can be muted again where it was muted from. When the last row goes, the screen closes,
because a list with nothing in it says less than the note that MeshTerm shows instead.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..core.mutes import MuteEntry, muted_entries
from .contactlist import (
    MUTED_LANES,
    SORT_COLUMNS,
    SORT_OPENS_ASCENDING,
    ContactListScreen,
    ContactRow,
)
from .tui.screen import CANCEL
from .widgets import ContactsSort, contact_packets

if TYPE_CHECKING:
    from ..context import AppContext
    from ..core.models import Contact
    from ..services.places import PlaceService

#: The footer of the list: navigation, the sort, the filter, the verb, then Esc last. The
#: verb is ``Enter unmute`` and not the generic ``Enter select``, because the row commits
#: one named action (refer to the UX standards: a specific committing verb is allowed where
#: it is not a synonym of the generic three).
_HINT = "↑↓ move · ^←→↑↓ sort · type to filter · Enter unmute · Esc back"


def _title(count: int) -> str:
    """The heading of the list, which carries its count.

    The count is the acknowledgement of an unmute: the row goes and this number goes down.
    A row that turns into its opposite is what a mute toggle shows everywhere else, and
    this list has no opposite row to turn into.
    """
    return f"Muted nodes · {count} silenced"


def muted_rows(entries: list[MuteEntry], counts: dict[str, int]) -> list[ContactRow]:
    """Change the mute list into row data for the shared contact list.

    Args:
        entries: The resolved mutes (refer to
            :func:`~meshterm.core.mutes.muted_entries`).
        counts: The counts of overheard packets, keyed by the node id in lowercase (12 hex
            digits), as the Contacts list takes them.

    Returns:
        One :class:`~meshterm.ui.contactlist.ContactRow` for each mute. The
        :class:`~meshterm.core.mutes.MuteEntry` is the value of the row, so Enter has
        everything that the unmute needs and looks nothing up again.

    A row carries no ``🙊``. Each row of this list is muted, so a mark on all of them says
    nothing, exactly as the Archived list draws no ``💾``.
    """
    rows = []
    for entry in entries:
        contact = entry.contact
        rows.append(
            ContactRow(
                value=entry,
                name=entry.name or None,
                key=(contact.public_key if contact is not None else "") or entry.key,
                node_type=contact.node_type if contact is not None else None,
                last_seen=contact.last_seen if contact is not None else None,
                count=contact_packets(contact, counts) if contact is not None else None,
                # A row with no contact behind it wears the `○` of an unidentified node,
                # and its name is grey. Both kinds of row can be in that state: a name
                # mute, which nothing can place at all, and a key mute of a node that this
                # device does not hold as a contact. Either way a node type mark would be
                # a claim about a node that nothing here identified.
                unknown=contact is None,
            )
        )
    return rows


class MutedScreen(ContactListScreen):
    """A full-screen, sortable list of the nodes and names that the user silenced."""

    def __init__(
        self,
        rows: list[ContactRow],
        prefix_bytes: int,
        sort: ContactsSort,
        places: PlaceService | None = None,
    ) -> None:
        """Build the list over rows that MeshTerm already resolved.

        Args:
            rows: The lane data of the mutes (refer to :func:`muted_rows`).
            prefix_bytes: The path hash width in bytes to highlight in each key.
            sort: The sort. The Ctrl+arrows change it in place. Its ring should span
                :data:`~meshterm.ui.contactlist.SORT_COLUMNS`.
            places: The places of the nodes, for the filter. With ``None``, the filter
                matches the name and the key alone.
        """
        super().__init__(
            _title(len(rows)),
            rows=rows,
            prefix_bytes=prefix_bytes,
            sort=sort,
            footer_hint=_HINT,
            lanes=MUTED_LANES,
            pan=True,
            places=places,
        )

    def drop(self, rows: list[ContactRow]) -> None:
        """Draw the list again after an unmute, with the count of the title down by one.

        The rows are *data* here, and the data is a file that answers from memory. So this
        is the case for drawing in place and not for a new screen: the highlight moves to
        the next row, and the sort, the scroll, and a typed filter all stay where they were
        (refer to :meth:`~meshterm.ui.contactlist.ContactListScreen.update_rows`).
        """
        self.title = _title(len(rows))
        self.update_rows(rows)


async def open_muted(
    ctx: AppContext,
    prefix_bytes: int,
    contacts: list[Contact],
    counts: dict[str, int],
) -> bool:
    """Open the muted list. Enter unmutes the highlighted node, and Esc leaves.

    The list stays pushed for the whole visit, and the whole visit is one screen: an unmute
    needs no device, no dialog, and no other page. Thus nothing nests above this screen.

    Args:
        ctx: The shared application context (interactive menu).
        prefix_bytes: The path hash width in bytes to highlight in each key.
        contacts: The contacts of the device, to name the mutes that hold a key.
        counts: The counts of overheard packets, keyed by the node id in lowercase.

    Returns:
        ``True`` if the user unmuted anything, so that the list of the caller knows that it
        must draw its mark column again.

    Raises:
        RuntimeError: If the caller is outside the interactive menu.
    """
    from .surface import TuiUi

    if not isinstance(ctx.ui, TuiUi):  # pragma: no cover - the caller is for the menu only
        raise RuntimeError("the muted list is only available in the menu")
    store = getattr(ctx, "mute_store", None)
    rows = muted_rows(muted_entries(store, contacts), counts)
    if not rows:  # pragma: no cover - the row that opens this screen is gated on the count
        ctx.ui.note("[muted]nothing is muted[/muted]")
        return False
    session = ctx.ui.session
    sort = ContactsSort.from_name("name", SORT_COLUMNS, SORT_OPENS_ASCENDING)
    screen = MutedScreen(rows, prefix_bytes, sort, getattr(ctx, "places", None))
    changed = False
    async with session.stay(screen) as visit:
        while True:
            chosen = await visit.result()
            if chosen is CANCEL or chosen is None:  # Esc
                return changed
            if not isinstance(chosen, MuteEntry) or store is None:  # pragma: no cover
                continue
            # The store holds the key where it has one, and the name where no key could
            # place the node. The entry says which, so the unmute asks the store nothing.
            if chosen.by_name:
                store.set_name_muted(chosen.name, False)
            else:
                store.set_node_muted(chosen.key, False)
            changed = True
            rows = muted_rows(muted_entries(store, contacts), counts)
            if not rows:
                # The user let the last node speak again. An empty screen that the user
                # must leave with Esc says less than the note that MeshTerm shows instead.
                ctx.ui.note("[muted]nothing is muted now[/muted]")
                return changed
            screen.drop(rows)
