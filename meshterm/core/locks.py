# SPDX-License-Identifier: Apache-2.0
"""The review of the locks: each claim that the user made by hand, and what repeats it.

A **lock** says that one node stays, whatever the archive sweep calculates about it (refer
to :data:`~meshterm.core.contact_score.PROTECT_LOCKED`). It is the one protection that the
user sets, and it holds on every radio (refer to
:class:`~meshterm.core.contact_store.ContactStore`).

A user who locks each contact that the user recognizes gets a second list that nothing
reads back. MeshTerm learns some of the same claims on its own: you wrote to that node, you
manage it, you starred it in the Watchtower, or it wrote to you. A lock on such a contact
holds nothing up, and it is noise in the one list that says *these are my decisions*. Over
one mesh, measured on the table of the author, 21 locks of 109 were of that kind.

This module resolves the list, so that the screen and any later scripted face cannot drift
about what a lock is (the same arrangement as the mute list in
:func:`~meshterm.core.mutes.muted_entries`). One :class:`LockedNode` per lock, with:

* the contact that names the node, when this radio holds one. A lock holds for every
  radio, so a node that another radio locked is in this list with no contact at all. It is
  in no other list of this device, and a claim that nobody can find is a claim that nobody
  can withdraw.
* the time of the lock, when MeshTerm has it. A lock from before MeshTerm stored the time
  reads ``None``, and never the time that the store was migrated.
* the rule that already keeps the contact, from
  :func:`~meshterm.core.contact_score.covering_protection`. It is ``None`` for a lock that
  is the only thing holding its contact, and for each node that this radio does not hold:
  there is no contact row to measure, and the sweep of this radio can take nothing that is
  not in its table anyway.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .contact_score import PROTECTION_LABELS, covering_protection

if TYPE_CHECKING:
    from .contact_score import ScoredContact
    from .contact_store import ContactStore
    from .models import Contact


def _norm(pubkey: str) -> str:
    """Normalize a public key to the lowercase hex that the stores keep."""
    return (pubkey or "").lower().removeprefix("0x")


@dataclass(frozen=True)
class LockedNode:
    """One locked node, with the contact that names it and the rule that repeats its lock.

    Attributes:
        key: The full public key that the lock is stored under (lowercase hex).
        contact: The contact of this device that holds the key, or ``None`` when this radio
            does not hold the node.
        locked_at: The Unix seconds when the lock was made, or ``None`` when MeshTerm does
            not have the time (refer to
            :meth:`~meshterm.core.contact_store.ContactStore.locks`).
        covered_by: The ``PROTECT_*`` constant of the rule that already keeps this contact,
            or ``None`` when the lock is the only thing that keeps it.
    """

    key: str
    contact: Contact | None = None
    locked_at: int | None = None
    covered_by: str | None = None

    @property
    def name(self) -> str:
        """The name of the contact, or ``""`` when this radio does not hold the node."""
        return self.contact.name if self.contact is not None else ""

    @property
    def covered(self) -> bool:
        """Whether another rule already keeps this contact, so that the lock adds nothing."""
        return self.covered_by is not None

    @property
    def covered_label(self) -> str:
        """The UI text of the covering rule, or ``""`` when there is none."""
        return PROTECTION_LABELS.get(self.covered_by or "", "")


def locked_nodes(store: ContactStore | None, scored: Sequence[ScoredContact]) -> list[LockedNode]:
    """Each locked node, named and explained, ordered by name and then by key.

    Args:
        store: The contact store that holds the locks. ``None`` gives an empty list.
        scored: The scored contacts of this device (refer to
            :func:`~meshterm.core.contact_score.rank_contacts`). The evidence of each one
            answers which rule covers its lock. A locked key that is not among them has no
            contact row on this radio, so it gets no contact and no covering rule.

    Returns:
        One :class:`LockedNode` for each lock, in a stable order. The screen sorts them
        again by whichever column the user chose.
    """
    if store is None:
        return []
    locks = store.locks()
    known = {_norm(sc.contact.public_key): sc for sc in scored if sc.contact.public_key}
    nodes = []
    for key, when in locks.items():
        found = known.get(key)
        contact = found.contact if found is not None else None
        covered = covering_protection(contact, found.signals) if found is not None else None
        nodes.append(LockedNode(key=key, contact=contact, locked_at=when, covered_by=covered))
    return sorted(nodes, key=lambda node: (node.name.casefold(), node.key))
