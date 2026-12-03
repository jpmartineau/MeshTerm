# SPDX-License-Identifier: Apache-2.0
"""What a mute on a node does to a message, and how MeshTerm finds who wrote it.

:class:`~meshterm.core.mute_store.MuteStore` keeps *which* nodes the user silenced. This
module holds the two questions that the rest of the app asks about one message:

* :func:`silenced`: does this message notify? A muted node makes no sound and adds
  nothing to the unread count, wherever it writes.
* :func:`hidden`: does a conversation draw this message? A muted node is left out of a
  conversation that it **shares with others**: a channel, and the board of a room. A direct
  chat keeps every message, because there is nobody else in it. Hiding there would leave an
  empty screen in place of a conversation, and the silence is the whole of what the user
  asked for (JP, 2026-12-03).

MeshTerm always writes what it hears to history. A mute changes the view, not the record,
so an unmute brings back every message that the node ever sent.

**Finding the writer is the hard half**, because the three kinds of message name their
writer in three ways:

* A **direct message** carries the key prefix of its sender on the wire.
* A **room post** carries the key prefix of its author, which the room signs it with. The
  room is the sender, and the author is the member that the room vouches for. Thus a mute
  on a member silences that member alone, and the other posts on the board stay.
* A **channel message carries no sender field at all.** The sender writes its own name in
  front of the text (``Name: hello``), as text that each holder of the channel secret can
  write. :func:`~meshterm.services.trace_runner.make_name_key_resolver` changes that name
  back into a key, with the same rule that gives the name its colour everywhere else: when
  two keys use one name at the same time, it resolves to neither of them.

So a writer is a key, a name, or both (:class:`Writer`). A mute matches on either, and
**only in the sender position**: a message from somebody else that mentions a muted node by
name is not silenced (JP, 2026-12-03). A key is the identity, and the UI stores a key
whenever it has one. A name is the fallback for a node that never advertised, which no key
can place.

Our own messages are never muted. The user cannot silence the user.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from .channels import split_channel_sender
from .models import ChatMessage, Message

#: Finds the key of a node from the display name of a sender, or ``None`` when no single
#: node has that name (refer to
#: :func:`~meshterm.services.trace_runner.make_name_key_resolver`).
NameKeyResolver = Callable[[str], str | None]


class Mutes(Protocol):
    """The part of :class:`~meshterm.core.mute_store.MuteStore` that a mute rule reads.

    The functions here take this instead of the store itself, so that a test can give three
    methods and no file, and so that this module does not import the store.
    """

    def any_writer_muted(self) -> bool:
        """Whether any node or name is muted at all (the guard on the hot path)."""
        ...

    def is_node_muted(self, key: str | None) -> bool:
        """Whether the node with this key, or any prefix of it, is muted."""
        ...

    def is_name_muted(self, name: str | None) -> bool:
        """Whether a sender that writes this name is muted."""
        ...


@dataclass(frozen=True, slots=True)
class Writer:
    """Who wrote a message, in whichever of the two ways MeshTerm can say it.

    Attributes:
        key: The public key of the node, or a prefix of it, when MeshTerm can place the
            writer. This is the identity, and a mute uses it whenever it exists.
        name: The name that a channel sender wrote in front of its text, when the message
            has one. It is kept even where ``key`` is known, so that a name mute set before
            the node ever advertised still answers once it has a key.
    """

    key: str | None = None
    name: str | None = None

    @property
    def known(self) -> bool:
        """Whether MeshTerm can say anything at all about who wrote the message."""
        return bool(self.key or self.name)


#: A writer that MeshTerm cannot name: our own message, or an inbound message with no
#: sender on the wire and no name in front of its text.
NOBODY = Writer()


def writer_of_message(message: Message, key_of: NameKeyResolver | None = None) -> Writer:
    """Who wrote an inbound message that the hub gave us.

    Args:
        message: The message as the companion delivered it.
        key_of: Finds the key of a channel sender from its name. With ``None``, a channel
            sender has only its name.

    Returns:
        The :class:`Writer`, or :data:`NOBODY` when the message names nobody.
    """
    return _writer(
        is_channel=message.is_channel,
        text=message.text,
        author=message.author,
        peer=message.sender,
        key_of=key_of,
    )


def writer_of_chat(message: ChatMessage, key_of: NameKeyResolver | None = None) -> Writer:
    """Who wrote a stored message, the form that a transcript draws.

    Args:
        message: The stored message.
        key_of: Finds the key of a channel sender from its name. With ``None``, a channel
            sender has only its name.

    Returns:
        The :class:`Writer`, or :data:`NOBODY` for a message of ours, which is never muted.
    """
    if message.outbound:
        return NOBODY
    return _writer(
        is_channel=message.is_channel,
        text=message.text,
        author=message.author,
        peer=message.peer,
        key_of=key_of,
    )


def _writer(
    *,
    is_channel: bool,
    text: str,
    author: str | None,
    peer: str | None,
    key_of: NameKeyResolver | None,
) -> Writer:
    """The one rule that both faces of a message go through (refer to the module docstring)."""
    if author:
        return Writer(key=author)  # a room post: the room signs it with the key of its author
    if not is_channel:
        return Writer(key=peer) if peer else NOBODY  # a direct message carries its sender
    name, _body = split_channel_sender(text)
    if not name:
        return NOBODY  # a channel message with no name in front of it names nobody
    return Writer(key=key_of(name) if key_of is not None else None, name=name)


def _mutes(store: Mutes, writer: Writer) -> bool:
    """Whether the store silences this writer, by its key or by the name that it writes.

    Both are asked. A key is the identity, and the UI stores one whenever it has one. But a
    name mute that the user set while the node had no key must go on working after the node
    advertises and gains one, or the mute would stop on its own.
    """
    if not writer.known:
        return False
    if store.is_node_muted(writer.key):
        return True
    return bool(writer.name) and store.is_name_muted(writer.name)


def node_muted(store: Mutes | None, key: str | None, name: str | None = None) -> bool:
    """Whether the user silenced the node with this key, or the name that it writes.

    This is the question that a *list* asks, where there is a node and no message: the
    Contacts list and its mark, the sweep score, and the command line. A conversation asks
    :func:`silenced` and :func:`hidden` instead, which first find who wrote a message.

    Both halves are asked, for the reason in :func:`_mutes`: a name mute that the user set
    while the node had no key must go on working after the node advertises.

    Args:
        store: The :class:`Mutes` store, or ``None``. Then nothing is muted.
        key: The public key of the node, or a prefix of it.
        name: The name of the node, if it has one.

    Returns:
        ``True`` when the node is muted.
    """
    if store is None:
        return False
    return store.is_node_muted(key) or (bool(name) and store.is_name_muted(name))


def silenced(
    message: Message | ChatMessage, store: Mutes | None, key_of: NameKeyResolver | None = None
) -> bool:
    """Whether a muted node wrote this message, so that it makes no sound and no badge.

    Args:
        message: An inbound :class:`~meshterm.core.models.Message` or a stored
            :class:`~meshterm.core.models.ChatMessage`.
        store: The :class:`~meshterm.core.mute_store.MuteStore`, or ``None`` where there is
            none. Then nothing is muted.
        key_of: Finds the key of a channel sender from its name.

    Returns:
        ``True`` when the writer of the message is muted.
    """
    if store is None or not store.any_writer_muted():
        return False  # the usual install: nobody is muted, so nothing is looked up
    writer = (
        writer_of_chat(message, key_of)
        if isinstance(message, ChatMessage)
        else writer_of_message(message, key_of)
    )
    return _mutes(store, writer)


def hidden(
    message: ChatMessage, store: Mutes | None, key_of: NameKeyResolver | None = None
) -> bool:
    """Whether a conversation leaves this message out, because a muted node wrote it.

    Only a conversation with **many voices** hides anything: a channel, and the board of a
    room. A direct chat has one other party, so there is nothing to take out of it, and it
    keeps its full transcript (refer to the module docstring).

    Args:
        message: The stored message that the transcript would draw.
        store: The :class:`~meshterm.core.mute_store.MuteStore`, or ``None``.
        key_of: Finds the key of a channel sender from its name.

    Returns:
        ``True`` when the transcript leaves the message out.
    """
    if not (message.is_channel or message.is_post):
        return False
    return silenced(message, store, key_of)


def shown(
    messages: Iterable[ChatMessage],
    store: Mutes | None,
    key_of: NameKeyResolver | None = None,
) -> list[ChatMessage]:
    """The messages of a transcript that a conversation draws, in the order given.

    Args:
        messages: The stored transcript, the oldest first.
        store: The :class:`~meshterm.core.mute_store.MuteStore`, or ``None``.
        key_of: Finds the key of a channel sender from its name.

    Returns:
        A new list with each message of a muted node left out.
    """
    return [message for message in messages if not hidden(message, store, key_of)]
