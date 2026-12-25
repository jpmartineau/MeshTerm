# SPDX-License-Identifier: Apache-2.0
"""A store for the contacts that MeshTerm heard, so that they stay when a device forgets them.

Most companions keep their contact table in firmware. Thus MeshTerm reads the contacts live
from the device, and it does not have to remember them. A radio bridge without firmware is the
exception. It keeps its contact table only in RAM, so all the contacts are gone when the bridge
process starts again. Then the Contacts screen and the list of chat recipients are empty, or
they show only the nodes whose adverts MeshTerm heard in this session. This occurs although
you sent messages to those nodes in the last session.

This store is the durable backup for exactly that case. Each time MeshTerm reads the contacts
of the device, it stores them here, under the public key of the device itself. Thus two
devices keep separate sets. When MeshTerm draws a list, :func:`merge_contacts` makes the union
of the live contacts of the device and each remembered contact that the device does not report
now. Thus a device that forgets still shows the nodes that you know, and you can still send
messages to them.

A direct message addresses a node by its key prefix (the first six bytes of its public key),
and the remembered contact has the full key. Thus MeshTerm does not have to write anything
back to the device to reach these nodes.

The union has no effect where it is not necessary. A companion with firmware always reports
its full table. Thus each remembered contact is already present, and the union adds nothing.
No check of the device type is necessary. The store never removes a contact because a device
read is empty. Thus a bridge that started again does not delete the memory of what it knew.

A contact can also be **archived**. This is the opposite arrangement, and the Contacts sweep
uses it (refer to :mod:`~meshterm.core.contact_score`). MeshTerm deletes the contact from the
device, which makes a slot free in the limited contact table of a companion. The store keeps
the contact here with an :attr:`~RememberedContact.archived_at` stamp, so no information about
it is lost. :func:`merge_contacts` skips an archived contact. Without this, the union above
puts it back into each list immediately, the user cannot tell it from a live contact, and the
sweep seems to do nothing.

**An archived record goes on learning.** A device read reports only the contacts that the
device holds, so an archived record was written one time and never again: its name and its
position stayed as they were on the day of the sweep. MeshTerm keeps hearing the node
itself, and :meth:`ContactStore.remember_heard` gives the record what it heard. Thus the
Archived list can be searched by the name that the node uses now, and an unarchive writes
the current name to the radio instead of a name from months ago. The archive stamp does not
change, because hearing a node says nothing about the contact table of a device.

An archive keeps all the data except the device row: the full reception history of the node
(not changed, because it is in the SQLite database, not here), its direct-message transcript
(stored under the key prefix, not under a contact row), and its full public key.
The full key is exactly what :meth:`~meshterm.core.connection.Device.add_contact` must have
to put the contact back. Thus an unarchive is one write. The chat screen already does this write
when the device rejects a send to an unknown recipient (refer to
:class:`~meshterm.core.connection.ContactNotOnDeviceError`).

**An archived contact can come back without an unarchive.** The device is the authority on
its own table: when a device read reports a contact that this store holds as archived, the
contact has a device row again, and MeshTerm must say so. The radio added it from an advert
(refer to the auto-add settings in :mod:`~meshterm.core.device_config`), or another program
wrote it. :meth:`ContactStore.remember_all` then puts a
:attr:`~RememberedContact.returned_at` stamp on the record and keeps the
:attr:`~RememberedContact.archived_at` stamp next to it, so the record holds the whole
story. The contact counts as live again from that moment, because it is. Before this, the
new record from the device read simply replaced the old one, the archive stamp went away
with no word, and the Archived list silently became shorter. Thus a sweep that the radio
undid could not be seen at all.

A contact can also be **locked**. This is the decision of the user that the contact stays. A
locked contact is never a candidate for a sweep (refer to
:data:`~meshterm.core.contact_score.PROTECT_LOCKED`), and its page does not offer Archive.
The flag is in this store, not on the device, because the firmware has no such field. A
device read never clears it.

**A lock is one claim about a node, and it holds for every device.** An archive stamp belongs
to a device, because the contact left *that* radio's table. A lock says "this node matters to
me", which is true wherever you read the node. Thus the locks are one entry at the top of the
file, keyed by the public key of the node, and not a flag on a device's row. Before this, the
locks of one radio did nothing on the next radio, and the same person had to be locked again
on each one. The one-shot migration in :meth:`ContactStore._load` takes the union of the
flags that each device's rows carried, and the next write stores only that entry.

**A lock carries the time when it was made.** The locks are a map of node key to that
time, under the key ``locks``. The time is what makes a lock reviewable: a claim from last
year about a node that nobody heard since is the first candidate to go (refer to
:mod:`~meshterm.ui.locked_screen`). The time of a lock that MeshTerm made before it stored
one is ``None``, which the review draws as ``—``. MeshTerm does not put the time of the
migration there, because that would say that the user locked the node today.

The old name of the whole set is ``locked``, a plain list of keys. It is a **retired** name
(refer to :attr:`RememberedContact.RETIRED`, which retires the same word for the flag that
each device's row carried before that). The load migrates a list that it finds, with no
time on each lock, and the next write stores only the map. The name does not return in any
shape. A list that loaded as a map, or a map that loaded as a list, would read the file of
one version as the shape of another.

A lock and an archive can meet now, where they could not before: a contact archived on one
radio can be locked on a radio that still holds it. A surface that draws both marks resolves
it, and the archive wins where the contact is archived (refer to
:meth:`meshterm.ui.node_detail_screen.ContactPages.locked_keys`). The store refuses a lock on
a contact that is archived on the device that you are looking at, which is where the user can
see the state. An **unlock** has no such guard, and :meth:`ContactStore.unlock` asks for no
device at all: it withdraws a claim instead of making one, and a claim that nothing can take
off is the one state that must not exist.

Be careful with a radio bridge without firmware. Its contact table is only in RAM, and for
this bridge, this store is the memory. An archive there removes the contact from the lists
completely, and only an unarchive brings it back.

This store is global machine state in a small JSON file (``<config_dir>/contacts.json``), the
same as the other user state (mutes, remembered channels, saved settings). It is not in the
per-run SQLite database. After the first read of the file, reads come from memory. A write
occurs only when the set of contacts changes, and the write is atomic.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import ClassVar

from .atomicwrite import write_atomically
from .models import Contact, advert_time


def _norm(pubkey: str) -> str:
    """Normalize a public key (of a device or a contact) to the lowercase hex of the store."""
    return (pubkey or "").lower().removeprefix("0x")


def _opt_int(value: object) -> int | None:
    """Coerce a JSON value to ``int``, or ``None`` if it is absent or cannot be parsed."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _opt_float(value: object) -> float | None:
    """Coerce a JSON value to ``float``, or ``None`` if it is absent or cannot be parsed."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class RememberedContact:
    """A remembered contact of a device: enough data to list it and to send a message to it.

    Attributes:
        public_key: The full public key of the contact (lowercase hex). A direct message
            addresses the contact by this key, so with this key, you can send messages to
            a remembered contact.
        name: The advertised name of the node.
        node_type: The advert type (refer to the ``NODE_TYPE_*`` constants). Thus the filter
            of the chat picker for direct messages works the same as for a live contact.
        last_advert: The Unix seconds of the most recent advert of the node when it was last
            heard, for the last-heard column of the list. ``None`` when it is not known.
        lat: The last advertised latitude, if the node shared one.
        lon: The last advertised longitude, if the node shared one.
        archived_at: The Unix seconds when a sweep removed this contact from the device, or
            ``None`` if no sweep ever took it. The store remembers an archived contact
            completely, but keeps it out of :func:`merge_contacts`. Thus the contact does not
            use a device slot, but MeshTerm does not forget it. With the stamp, a list can
            show how long ago the contact went. The stamp stays after the contact comes
            back, so the record keeps the whole story (refer to :attr:`returned_at`).
        returned_at: The Unix seconds when a device read found this archived contact on the
            device again, or ``None``. While it is set, the contact is **live**: the device
            holds the row, so :attr:`archived` is false and :func:`merge_contacts` has
            nothing to add. A new archive of the same contact starts a new record and
            clears the stamp.
    """

    public_key: str
    name: str
    node_type: int | None = None
    last_advert: int | None = None
    lat: float | None = None
    lon: float | None = None
    archived_at: int | None = None
    returned_at: int | None = None

    #: The fields that this record once held and must never hold again with a different
    #: meaning (refer to :data:`meshterm.core.preferences.RETIRED` for the reason why a name
    #: is never used again). ``locked`` was a flag on each device's row, and a lock is one
    #: claim about a node: it is :attr:`ContactStore.locked_keys` now, one set for every
    #: device.
    RETIRED: ClassVar[frozenset[str]] = frozenset({"locked"})

    @property
    def archived(self) -> bool:
        """Whether a sweep took this contact off the device, and no device read brought it back.

        This is the one test for "the device has no row for it": each list, the merge, and
        the marks read it. A contact that came back is live again, whatever took it away
        (refer to :attr:`returned_at`).
        """
        return self.archived_at is not None and self.returned_at is None

    @property
    def returned(self) -> bool:
        """Whether this contact was archived and the device holds it again."""
        return self.archived_at is not None and self.returned_at is not None

    @classmethod
    def from_contact(cls, contact: Contact) -> RememberedContact:
        """Reduce a live :class:`~meshterm.core.models.Contact` to the fields that we store."""
        epoch = int(contact.last_seen.timestamp()) if contact.last_seen else None
        return cls(
            public_key=_norm(contact.public_key),
            name=contact.name,
            node_type=contact.node_type,
            last_advert=epoch,
            lat=contact.lat,
            lon=contact.lon,
        )

    def to_contact(self) -> Contact:
        """Build a :class:`~meshterm.core.models.Contact` again, for the merged list.

        The learned route is removed (``route_hops=None``). A remembered contact floods until
        the device learns a path again from received traffic, exactly as a newly heard
        contact does. The stored epoch goes back in through
        :func:`~meshterm.core.models.advert_time`. Thus, if the store remembered an advert
        with a future time before the clock of its sender was corrected, the time is
        unknown. It does not come back as "heard in the future".
        """
        last_seen = advert_time(self.last_advert)
        return Contact(
            name=self.name,
            public_key=self.public_key,
            key_prefix=self.public_key[:12],
            last_seen=last_seen,
            node_type=self.node_type,
            lat=self.lat,
            lon=self.lon,
            route_hops=None,
        )


class ContactStore:
    """Reads and writes the set of remembered contacts of each device, from memory first.

    Use :meth:`contacts` (the remembered contacts of a device) and :meth:`remember_all`
    (store the contacts just read from a device). :meth:`remember_all` is an upsert that
    never removes a contact because it is absent. The store reads the backing map one time,
    at the first access, and keeps it in memory. A change writes the full map atomically, and
    only when something changed.
    """

    def __init__(self, path: Path) -> None:
        """Open the store on a JSON file location.

        Args:
            path: The path to the JSON state file (created lazily at the first remembered
                contact).
        """
        self._path = path
        self._devices: dict[str, dict[str, RememberedContact]] | None = None
        #: Each locked node, by its key, with the Unix seconds when the lock was made.
        #: ``None`` is a lock from before MeshTerm stored the time (refer to the module
        #: docstring).
        self._locks: dict[str, int | None] = {}
        #: Whether the load read locks in an older shape (the one-shot migration): the
        #: ``locked`` list of keys, or a flag on the rows of a device. The first access
        #: then writes the file once in the shape that it reads next time.
        self._migrated = False

    @property
    def _state(self) -> dict[str, dict[str, RememberedContact]]:
        """The map of device -> {contact key -> remembered contact}, read at the first access."""
        self._ensure_loaded()
        assert self._devices is not None  # noqa: S101 - _ensure_loaded set it
        return self._devices

    def _ensure_loaded(self) -> None:
        """Read the file one time: the contacts of each device, and the locks of all of them."""
        if self._devices is not None:
            return
        self._devices = self._load()
        if self._migrated:
            # The locks are one set at the top of the file now. The write happens one time,
            # here, so that a session which only reads still leaves the file in the shape
            # that it reads next time.
            self._migrated = False
            self._save()

    def _load(self) -> dict[str, dict[str, RememberedContact]]:
        """Parse the file into the device map, and read the locks into :attr:`_locks`.

        The map is empty if the file is missing or corrupt.

        There are two **old** shapes of a lock, and the load migrates both (refer to the
        module docstring). A ``locked`` flag on the row of a device is the older of the
        two: the load takes the union of those flags, over every device. A ``locked`` list
        at the top is the newer one. Either way the lock holds and its time is unknown, and
        the next write stores only the ``locks`` map.
        """
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        self._locks = {}
        stored = data.get("locks")
        if isinstance(stored, dict):
            for key, when in stored.items():
                node = _norm(str(key))
                if node:
                    self._locks[node] = _opt_int(when)
        legacy = data.get("locked")
        # A list, or nothing. A string here would otherwise read as its own characters.
        if isinstance(legacy, list):
            for key in legacy:
                node = _norm(str(key))
                if node and node not in self._locks:
                    # The lock holds, and its time is unknown. The time of this load would
                    # say that the user locked the node today.
                    self._locks[node] = None
                    self._migrated = True
        devices: dict[str, dict[str, RememberedContact]] = {}
        for pubkey, entries in (data.get("devices") or {}).items():
            if not isinstance(entries, list):
                continue
            contacts: dict[str, RememberedContact] = {}
            for entry in entries:
                contact = _contact_from_json(entry)
                if contact is None:
                    continue
                contacts[contact.public_key] = contact
                if isinstance(entry, dict) and entry.get("locked") is True:
                    self._locks.setdefault(contact.public_key, None)
                    self._migrated = True
            if contacts:
                devices[_norm(str(pubkey))] = contacts
        return devices

    def contacts(self, device_pubkey: str) -> list[RememberedContact]:
        """The contacts remembered for a device (a copy, sorted by name), or an empty list."""
        remembered = self._state.get(_norm(device_pubkey), {})
        return sorted(remembered.values(), key=lambda c: (c.name.lower(), c.public_key))

    def remember_all(
        self, device_pubkey: str, contacts: list[Contact], *, when: int | None = None
    ) -> list[RememberedContact]:
        """Store the contacts just read from a device, with an upsert by public key.

        The store keeps a contact that is new to the device, or one whose fields changed (a
        new name, a newer advert). It does not touch a contact that did not change. A contact
        that the device does not report now is **kept**. Thus an empty read from a device that
        forgets never deletes what the device knew before. The store writes one time, and only
        if something changed.

        A contact that this store holds as **archived** and that the device reports now has a
        device row again. The record takes a :attr:`~RememberedContact.returned_at` stamp and
        keeps its archive stamp, so the contact is live again and the store still knows that a
        sweep took it. The method reports those contacts, so that the caller can say so.

        Args:
            device_pubkey: The public key of the device itself.
            contacts: The contacts just read from that device.
            when: The Unix seconds of this read, for a return stamp. The current time by
                default.

        Returns:
            The contacts that were archived and that this read found on the device again, in
            the order of the read. Empty in the usual case.
        """
        dev = _norm(device_pubkey)
        if not dev:
            return []
        stamp = int(time.time()) if when is None else int(when)
        current = dict(self._state.get(dev, {}))
        changed = False
        returned: list[RememberedContact] = []
        for contact in contacts:
            if not contact.public_key:
                continue  # no key to address it: nothing to remember it by
            remembered = RememberedContact.from_contact(contact)
            known = current.get(remembered.public_key)
            if known is not None and known.archived:
                # The device is the authority on its own table: the row is there, so the
                # contact is live. The archive stamp stays next to the new one.
                remembered = replace(remembered, archived_at=known.archived_at, returned_at=stamp)
                returned.append(remembered)
            elif known is not None and known.returned:
                # It came back in an earlier read. Keep both stamps, and do not move the
                # return to the time of each read after it.
                remembered = replace(
                    remembered, archived_at=known.archived_at, returned_at=known.returned_at
                )
            if known != remembered:
                current[remembered.public_key] = remembered
                changed = True
        if changed:
            self._state[dev] = current
            self._save()
        return returned

    def remember_heard(
        self, device_pubkey: str, heard: Mapping[str, Contact]
    ) -> list[RememberedContact]:
        """Teach the **archived** records what MeshTerm heard about those nodes.

        A device read is the authority on the contacts that a device holds, and
        :meth:`remember_all` writes them. It can say nothing about an archived contact: the
        device does not hold it, so it does not report it, and the record is frozen at the
        time of the sweep. Our own receptions are the only evidence left, and this method is
        how they reach the record.

        Only an archived record changes. A live contact already gets each field from the
        device read, and a device knows its own table better than we do.

        The method takes the newer of the two values for each field, and it never replaces a
        value with nothing: a node that advertised no position keeps the position that the
        record has. A reception that is older than the advert time of the record changes
        nothing, because the radio can hear a newer advert while MeshTerm is not attached.
        The archive stamp and the return stamp do not change. Hearing a node is not evidence
        about the contact table of a radio.

        Args:
            device_pubkey: The public key of the device itself.
            heard: What MeshTerm heard, as one contact for each canonical node id (12 hex
                digits). ``last_seen`` is the time of our own reception, which is
                first-hand, so the method takes it when it is later than the stored advert
                time.

        Returns:
            The records that changed, in the order of the store. Empty in the usual case,
            because a node that renames or moves is rare.
        """
        dev = _norm(device_pubkey)
        current = self._state.get(dev)
        if not dev or not current or not heard:
            return []
        changed: list[RememberedContact] = []
        updated = dict(current)
        now = int(time.time())
        for key, record in current.items():
            if not record.archived:
                continue
            fresh = heard.get(key[:12])
            if fresh is None:
                continue
            when = int(fresh.last_seen.timestamp()) if fresh.last_seen else None
            stored = record.last_advert
            if when is not None and stored is not None and when < stored <= now:
                # The record is newer than what we heard. The radio can hear an advert
                # while MeshTerm is not attached, so its last read can hold a name that
                # our history never saw. An older reception must not put an old name back.
                # An advert time in the future is a wrong clock, and it proves nothing.
                continue
            fields: dict[str, object] = {}
            if fresh.name and fresh.name != record.name:
                fields["name"] = fresh.name
            if fresh.node_type is not None and fresh.node_type != record.node_type:
                fields["node_type"] = fresh.node_type
            if fresh.lat is not None and fresh.lon is not None:
                if (fresh.lat, fresh.lon) != (record.lat, record.lon):
                    fields["lat"], fields["lon"] = fresh.lat, fresh.lon
            if when is not None and when > (record.last_advert or 0):
                fields["last_advert"] = when
            if not fields:
                continue
            updated[key] = replace(record, **fields)
            changed.append(updated[key])
        if changed:
            self._state[dev] = updated
            self._save()
        return changed

    def returned(self, device_pubkey: str) -> list[RememberedContact]:
        """The archived contacts of this device that came back, the most recent return first.

        A returned contact is live, so it is in the contact list and not in the Archived
        list. This is the only place that can report the event.
        """
        remembered = self._state.get(_norm(device_pubkey), {}).values()
        return sorted(
            (c for c in remembered if c.returned),
            key=lambda c: (-(c.returned_at or 0), c.name.lower()),
        )

    def archived(self, device_pubkey: str) -> list[RememberedContact]:
        """The contacts archived from this device, the most recently archived first.

        This is the ``Archived`` section of the Contacts screen. The order is by the time of
        each sweep, not by name, because the section answers the question: what did the last
        sweep take? Thus the work of a new sweep is at the top of the section.
        """
        remembered = self._state.get(_norm(device_pubkey), {}).values()
        return sorted(
            (c for c in remembered if c.archived),
            key=lambda c: (-(c.archived_at or 0), c.name.lower()),
        )

    def archive(self, device_pubkey: str, contact: Contact, *, when: int) -> None:
        """Mark one contact as archived: remembered completely, but not merged into lists.

        This is the store part of a sweep. The device part is
        :meth:`~meshterm.core.connection.Device.remove_contact`, and this part makes sure
        that the removal is not a loss. The store first does an upsert of the contact. Thus,
        if the store did not have a record of the contact before (a contact that is only
        live, on a companion with firmware, which is the usual case), the archive still
        remembers all that is necessary to put it back.

        Args:
            device_pubkey: The public key of the device itself.
            contact: The contact that the sweep removes.
            when: The Unix seconds for the archive stamp.
        """
        dev = _norm(device_pubkey)
        if not dev or not contact.public_key:
            return  # no key to address it: nothing to unarchive it by
        entry = replace(RememberedContact.from_contact(contact), archived_at=int(when))
        current = dict(self._state.get(dev, {}))
        if current.get(entry.public_key) == entry:
            return
        current[entry.public_key] = entry
        self._state[dev] = current
        self._save()

    def archived_keys(self, device_pubkey: str) -> frozenset[str]:
        """The full keys (lowercase hex) of all the archived contacts on this device.

        A chat compares it at each paint, to draw again the sender chips that gained or lost
        the mark of the archive (refer to :class:`~meshterm.ui.chat.ChatScreen`). It is the
        same shape as :meth:`locked_keys`, and for the same reason: a set of keys is cheap
        to build and cheap to compare, where the sorted records of :meth:`archived` are
        neither.
        """
        remembered = self._state.get(_norm(device_pubkey), {}).values()
        return frozenset(c.public_key for c in remembered if c.archived)

    def unarchive(self, device_pubkey: str, contact_pubkey: str) -> RememberedContact | None:
        """Clear the archived mark of one contact, and return the archived record.

        This is only the store part. The caller writes the contact back to the device (refer
        to :meth:`~meshterm.core.connection.Device.add_contact`), and calls this method after
        that write succeeded. Thus a failed write never leaves a contact listed as live on a
        device that does not hold it.

        Args:
            device_pubkey: The public key of the device itself.
            contact_pubkey: The contact to take out of the archive.

        Returns:
            The record as it was archived, or ``None`` if no archived contact matched.
        """
        dev = _norm(device_pubkey)
        key = _norm(contact_pubkey)
        contacts = self._state.get(dev) or {}
        entry = contacts.get(key)
        if entry is None or not entry.archived:
            return None
        current = dict(contacts)
        current[key] = replace(entry, archived_at=None)
        self._state[dev] = current
        self._save()
        return entry

    def locked_keys(self) -> frozenset[str]:
        """The full keys (lowercase hex) of every locked node, on each device.

        A lock is one claim about a node (refer to the module docstring), so this answer
        names no device. A surface that also draws the archive resolves the two itself,
        because a node can be archived on one radio and locked on another.
        """
        self._ensure_loaded()
        return frozenset(self._locks)

    def is_locked(self, contact_pubkey: str) -> bool:
        """Whether this node is locked against an archive."""
        key = _norm(contact_pubkey)
        return bool(key) and key in self.locked_keys()

    def locks(self) -> dict[str, int | None]:
        """Each locked node, by its key, with the Unix seconds when the lock was made.

        The time is ``None`` for a lock that MeshTerm made before it stored one (refer to
        the module docstring). This is the whole review (refer to
        :mod:`~meshterm.ui.locked_screen`), so it names no device: a lock holds for every
        device, and a node that one radio locked is in the list of them all.
        """
        self._ensure_loaded()
        return dict(self._locks)

    def locked_at(self, contact_pubkey: str) -> int | None:
        """The Unix seconds when this node was locked, or ``None``.

        ``None`` is the answer for a node that is not locked and for a lock whose time
        MeshTerm does not have. The two are different states, and :meth:`is_locked`
        separates them. A review that shows the time asks both.
        """
        return self.locks().get(_norm(contact_pubkey))

    def set_locked(
        self, device_pubkey: str, contact: Contact, locked: bool, *, when: int | None = None
    ) -> None:
        """Lock one node, or unlock it. The lock holds for every device.

        Only a contact that the device holds can be **locked**. The lock exists to keep a
        contact off the archive path, so a lock on a contact that a sweep already took makes
        a claim about a contact that is gone from that radio. ``device_pubkey`` says which
        radio the user is looking at, and it decides that one question. The lock itself is
        not the device's. The store writes only a real change.

        To **unlock** needs none of that, and this method does not ask for it: it removes a
        claim instead of making one, so :meth:`unlock` does it from the key alone. Without
        this, a lock on a contact that a sweep archived here could not be taken off at all,
        because the same guard refused both halves.

        Args:
            device_pubkey: The public key of the device that the user is looking at.
            contact: The contact to lock or unlock, addressed by its full key.
            locked: The state in which to leave it.
            when: The Unix seconds to stamp a new lock with. The current time by default.
        """
        key = _norm(contact.public_key)
        if not locked:
            self.unlock(key)
            return
        dev = _norm(device_pubkey)
        if not dev or not key:
            return  # no key to address it: nothing to make a claim about
        known = self._state.get(dev, {}).get(key)
        if known is not None and known.archived:
            return
        if key in self.locked_keys():
            return
        self._locks[key] = int(time.time()) if when is None else int(when)
        self._save()

    def unlock(self, contact_pubkey: str) -> bool:
        """Take the lock off one node, from its key alone. Return whether a lock went.

        This is the review of the locks (refer to :mod:`~meshterm.ui.locked_screen`) and the
        unlock half of :meth:`set_locked`. It asks for no device and for no contact record. A
        lock is one claim about a node, and a claim that the user wants to withdraw must
        always come off: a lock that nobody can find and nobody can undo is the state that
        this method exists to make impossible.
        """
        key = _norm(contact_pubkey)
        if not key or key not in self.locked_keys():
            return False
        del self._locks[key]
        self._save()
        return True

    def forget(self, device_pubkey: str, contact_pubkey: str) -> None:
        """Remove one remembered contact, and write only a real change.

        The lock of the node goes with it, but only when no device remembers the node any
        more. A lock is one claim for every device, so a delete on this radio must not take
        the lock away from a radio that still holds the contact.
        """
        dev = _norm(device_pubkey)
        contacts = self._state.get(dev)
        key = _norm(contact_pubkey)
        if not contacts or key not in contacts:
            return
        contacts = {k: v for k, v in contacts.items() if k != key}
        if contacts:
            self._state[dev] = contacts
        else:
            del self._state[dev]
        if not any(key in known for known in self._state.values()):
            self._locks.pop(key, None)
        self._save()

    def _save(self) -> None:
        """Write the locks and the full device map atomically.

        If a crash occurs during the write, the old file stays. The locks go first, because
        they belong to no device.
        """
        data = {
            "locks": {key: self._locks[key] for key in sorted(self._locks)},
            "devices": {
                pubkey: [
                    _contact_to_json(c)
                    for c in sorted(contacts.values(), key=lambda c: (c.name.lower(), c.public_key))
                ]
                for pubkey, contacts in sorted(self._state.items())
                if contacts
            },
        }
        write_atomically(self._path, json.dumps(data, indent=2))


def _contact_to_json(contact: RememberedContact) -> dict:
    """Serialize one remembered contact, without the fields that it does not have."""
    entry: dict = {"public_key": contact.public_key, "name": contact.name}
    if contact.node_type is not None:
        entry["node_type"] = contact.node_type
    if contact.last_advert is not None:
        entry["last_advert"] = contact.last_advert
    if contact.lat is not None:
        entry["lat"] = contact.lat
    if contact.lon is not None:
        entry["lon"] = contact.lon
    if contact.archived_at is not None:
        entry["archived_at"] = contact.archived_at
    if contact.returned_at is not None:
        entry["returned_at"] = contact.returned_at
    return entry


def _contact_from_json(entry: object) -> RememberedContact | None:
    """Parse one stored contact entry, or ``None`` if it is malformed (no key or no name).

    An old ``locked`` flag on the entry is not read here. It is a lock of the whole store
    now, and :meth:`ContactStore._load` migrates it (refer to
    :attr:`RememberedContact.RETIRED`).
    """
    if not isinstance(entry, dict):
        return None
    pubkey = _norm(str(entry.get("public_key", "")))
    name = entry.get("name")
    if not pubkey or not isinstance(name, str):
        return None
    return RememberedContact(
        public_key=pubkey,
        name=name,
        node_type=_opt_int(entry.get("node_type")),
        last_advert=_opt_int(entry.get("last_advert")),
        lat=_opt_float(entry.get("lat")),
        lon=_opt_float(entry.get("lon")),
        archived_at=_opt_int(entry.get("archived_at")),
        returned_at=_opt_int(entry.get("returned_at")),
    )


def merge_contacts(store: ContactStore, device_pubkey: str, live: list[Contact]) -> list[Contact]:
    """Join the live contacts of a device with the remembered contacts that it does not report.

    The live contacts come first, without a change. If the device already reports the key of
    a remembered contact, the function uses the live entry (the newer of the two), so nothing
    is duplicated. A companion with firmware reports its full table, so this function adds
    nothing there. A device that forgets gets the missing contacts back, built again from the
    remembered data.

    Args:
        store: The contact store from which to read the remembered contacts.
        device_pubkey: The public key of the device itself.
        live: The contacts that the device reports now.

    Returns:
        The live contacts, then the remembered contacts that the device does not have.
    """
    present = {_norm(c.public_key) for c in live if c.public_key}
    extra = [
        remembered.to_contact()
        for remembered in store.contacts(device_pubkey)
        # The merge does not add an archived contact, on purpose. A sweep removed it from the
        # device to make a slot free. If the merge adds it back, this undoes the sweep in the
        # only place where anyone looks.
        if remembered.public_key
        and not remembered.archived
        and remembered.public_key not in present
    ]
    return list(live) + extra
