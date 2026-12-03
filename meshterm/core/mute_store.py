# SPDX-License-Identifier: Apache-2.0
"""Storage for what the user silenced: channels, and the nodes that write on them.

MeshTerm silences two kinds of thing, and it keeps both here.

**A muted channel** carries traffic that you want MeshTerm to store, but you do not want a
notification for it: an automatic ``#wardriving`` beacon, or a public relay with much
traffic. When you mute a channel, its new messages do not increase the unread badge. They
do not increase the unread count of the conversation, so the channel list, the conversation
picker, and the unread total in the header do not count them. But MeshTerm still writes the
transcript to history, so the full conversation is there when you open it.

**A muted node** is one node that you silenced, wherever it writes (JP, 2026-12-03). It
makes no sound and it adds nothing to the unread count, the same as a muted channel. It
also goes one step further: a conversation that the node shares with others leaves its
messages out. Refer to :mod:`~meshterm.core.mutes`, which holds that rule and finds the
node that wrote a message.

The default is the opposite of a mute: each channel and each node notifies until you
change it.

A channel mute finds its channel by the *intrinsic identity* of the channel (refer to
:func:`~meshterm.core.channels.channel_identity`). The chat history and the unread counter
of the channel use the same identifier, which does not depend on the slot. It is never a
slot index. Thus a muted channel stays muted after the user moves it to another slot. Also,
two devices that share the key of a channel share the mute.

A node mute finds its node by its **key**, which is how MeshTerm identifies each node. The
store keeps the longest key that it is given, and it matches a key against a key prefix in
either direction. Thus a mute that the user set on a full public key still answers for the
six-byte prefix that a direct message carries, and for the four-byte prefix that a room
signs a post with.

**A node with no key is muted by the name that it writes.** A channel packet has no sender
field, so a sender puts its own name in front of the text, and MeshTerm changes that name
back into a key (refer to
:func:`~meshterm.services.trace_runner.make_name_key_resolver`). Some senders never
advertised, so no key can be found for them, and a mute must still be possible (JP,
2026-12-03). A name mute is weaker than a key mute, and deliberately narrow: it matches
only the name in the **sender position** of a channel message, never a mention of that
name inside the message of somebody else. The two weaknesses are real, and the UX says so:
the node leaves the mute behind when it changes its name, and another node that writes the
same name is caught by it. For this reason a mute on a node that MeshTerm *can* place is
always stored as its key.

The mute is global state of the machine, in a small JSON file (``<config_dir>/mutes.json``),
the same as the other choices of the user (remembered devices, watched nodes, admin
passwords). It is not in the SQLite database of each invocation. After the first read, the
store answers reads from memory, because the chat recorder examines it for each received
message, and the channel list examines it at each paint. The writes are rare, and only the
user causes them. The store writes them immediately and atomically.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .atomicwrite import write_atomically


def _norm_key(key: str) -> str:
    """Normalize the key of a node to the lowercase hex of the store."""
    return (key or "").strip().lower().removeprefix("0x")


def _norm_name(name: str) -> str:
    """Normalize the name that a sender writes, for a comparison that ignores case."""
    return (name or "").strip().casefold()


@dataclass
class _State:
    """What the file holds, already normalized.

    ``names`` is a mapping and not a set, because a name has two jobs. The comparison
    ignores case, so the folded form is the key. But a listing shows the name as the node
    writes it, so the value keeps what the user gave.
    """

    channels: set[str] = field(default_factory=set)
    nodes: set[str] = field(default_factory=set)
    names: dict[str, str] = field(default_factory=dict)


class MuteStore:
    """Reads and writes what the user silenced, from memory first.

    The channel half is :meth:`is_muted` (the check on the hot path), :meth:`set_muted`
    (the toggle), and :meth:`muted` (the full set). The node half is
    :meth:`is_node_muted`, :meth:`set_node_muted`, and :meth:`muted_nodes`, with
    :meth:`is_name_muted`, :meth:`set_name_muted`, and :meth:`muted_names` for a node that
    has no key. :meth:`any_writer_muted` answers the hot path in one test, so a user who
    muted nobody pays nothing for the feature.

    The store reads the file one time, at the first access, and then keeps it in memory.
    Each change stores the whole file atomically.
    """

    def __init__(self, path: Path) -> None:
        """Open the store on the location of a JSON file.

        Args:
            path: The path to the JSON state file. The store makes the file at the first
                mute.
        """
        self._path = path
        self._loaded: _State | None = None

    @property
    def _state(self) -> _State:
        """The sets in memory, read from disk at the first access."""
        if self._loaded is None:
            self._loaded = self._load()
        return self._loaded

    def _load(self) -> _State:
        """Parse the file into the three sets (all empty for a bad or missing file)."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _State()
        if not isinstance(data, dict):
            return _State()

        def strings(name: str) -> list[str]:
            """The string members of one list in the file, or none for anything else.

            The check that the value **is a list** is load-bearing: a string is iterable,
            so a hand-edited ``"muted_nodes": "a1b2"`` would otherwise be read as one mute
            for each letter of it.
            """
            found = data.get(name)
            return [x for x in found if isinstance(x, str)] if isinstance(found, list) else []

        return _State(
            channels=set(strings("muted")),
            nodes={k for k in map(_norm_key, strings("muted_nodes")) if k},
            names={_norm_name(n): n.strip() for n in strings("muted_names") if _norm_name(n)},
        )

    # --- channels ----------------------------------------------------------------------

    def is_muted(self, channel_id: str | None) -> bool:
        """Whether the notifications of the channel with this intrinsic identity are muted.

        Args:
            channel_id: The identity of the channel. ``None`` (a channel that is not
                resolved) is never muted, so a message on it always notifies.

        Returns:
            ``True`` if the channel is muted.
        """
        return channel_id is not None and channel_id in self._state.channels

    def muted(self) -> set[str]:
        """The muted channel identities, as a copy that the caller can safely keep."""
        return set(self._state.channels)

    def set_muted(self, channel_id: str, muted: bool) -> None:
        """Mute or unmute the notifications of a channel, and store only a real change.

        Args:
            channel_id: The intrinsic identity of the channel.
            muted: ``True`` to mute, ``False`` to restore notifications.
        """
        if muted == (channel_id in self._state.channels):
            return  # already in the requested state, so there is nothing to write
        if muted:
            self._state.channels.add(channel_id)
        else:
            self._state.channels.discard(channel_id)
        self._save()

    # --- nodes -------------------------------------------------------------------------

    def any_writer_muted(self) -> bool:
        """Whether any node or any name is muted at all.

        The chat recorder asks this for each message that arrives, before it does the work
        of finding out who wrote the message. On the usual install, where the user muted
        nobody, the answer is ``False`` and the message costs nothing more.
        """
        state = self._state
        return bool(state.nodes or state.names)

    def is_node_muted(self, key: str | None) -> bool:
        """Whether the node with this key is muted.

        A stored key and the given key match when either one starts with the other. Thus
        the full public key that the user muted answers for the six-byte prefix of a direct
        message, and for the four-byte prefix that a room signs a post with.

        Args:
            key: The public key of the node, or any prefix of it. ``None`` and an empty
                value are never muted: a node that MeshTerm cannot name is never silenced
                by accident.

        Returns:
            ``True`` if the node is muted.
        """
        wanted = _norm_key(key or "")
        if not wanted:
            return False
        return any(held.startswith(wanted) or wanted.startswith(held) for held in self._state.nodes)

    def muted_nodes(self) -> set[str]:
        """The muted node keys, as a copy that the caller can safely keep."""
        return set(self._state.nodes)

    def set_node_muted(self, key: str, muted: bool) -> None:
        """Mute or unmute one node, and store only a real change.

        A mute keeps the **longest** key that it is given. If the user mutes a node from a
        page that knows only its key prefix, and MeshTerm later learns the full key, the
        mute moves to the full key, because a longer key is a better identity for the same
        node. An unmute removes each stored key that matches, in either direction, so an
        unmute from a prefix also clears a mute that was stored under the full key.

        Args:
            key: The public key of the node, or a prefix of it.
            muted: ``True`` to silence the node, ``False`` to let it speak again.
        """
        wanted = _norm_key(key)
        if not wanted:
            return  # a mute needs something to address, and a blank key addresses nothing
        nodes = self._state.nodes
        matches = {held for held in nodes if held.startswith(wanted) or wanted.startswith(held)}
        if muted:
            best = max(matches | {wanted}, key=len)
            if matches == {best}:
                return  # already muted under the best key that we have
            nodes -= matches
            nodes.add(best)
        else:
            if not matches:
                return
            nodes -= matches
        self._save()

    # --- names -------------------------------------------------------------------------

    def is_name_muted(self, name: str | None) -> bool:
        """Whether a sender that writes this name is muted.

        Only the name in the sender position of a channel message is asked about (refer to
        :func:`~meshterm.core.mutes.writer_of_chat`). A mention of the same name inside the
        message of somebody else is never silenced (JP, 2026-12-03).

        Args:
            name: The name that the sender wrote, in any case. ``None`` and an empty value
                are never muted.

        Returns:
            ``True`` if that name is muted.
        """
        folded = _norm_name(name or "")
        return bool(folded) and folded in self._state.names

    def muted_names(self) -> set[str]:
        """The muted sender names as they were given, as a copy the caller can safely keep.

        These are for showing. The comparison that :meth:`is_name_muted` makes ignores case.
        """
        return set(self._state.names.values())

    def set_name_muted(self, name: str, muted: bool) -> None:
        """Mute or unmute a sender name, and store only a real change.

        Use this only for a node that MeshTerm cannot place by key. A name mute is the
        weaker of the two: the node escapes it when it writes another name, and another
        node that writes this name is caught by it.

        Args:
            name: The name that the sender writes, in any case.
            muted: ``True`` to silence that name, ``False`` to let it speak again.
        """
        folded = _norm_name(name)
        if not folded:
            return  # the same reason as a blank key: there is nothing to address
        held = self._state.names.get(folded)
        if muted == (held is not None) and (not muted or held == name.strip()):
            return  # already in the requested state, under the same spelling
        if muted:
            self._state.names[folded] = name.strip()
        else:
            del self._state.names[folded]
        self._save()

    # --- storage -----------------------------------------------------------------------

    def _save(self) -> None:
        """Store the whole file atomically (a crash during the write keeps the old file)."""
        state = self._state
        data = {
            "muted": sorted(state.channels),
            "muted_nodes": sorted(state.nodes),
            "muted_names": sorted(state.names.values(), key=str.casefold),
        }
        write_atomically(self._path, json.dumps(data, indent=2))
