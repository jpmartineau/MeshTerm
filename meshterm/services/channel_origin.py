# SPDX-License-Identifier: Apache-2.0
"""Find who sent an overheard channel packet, so that its path keeps its first link.

A ``GRP_TXT`` packet names no sender on the wire. The library reads no origin from it, and
:func:`~meshterm.core.connection.observation_from_raw_packet` takes its origin from
``adv_key``, which only an advert carries. Thus a channel packet is stored with an empty
``node`` column. Its relay path is stored in full, but nothing says at which node that path
began. Then :func:`~meshterm.services.topology.build_topology` starts the walk at the first
relay, and the first link of the path is lost: the link that says which repeater heard the
sender.

The encryption is not the obstacle. MeshTerm holds the key of each channel that the device
is in, so it does the same decode that the firmware does
(:func:`~meshterm.core.channels.decrypt_channel_text`), and the MAC proves the channel. The
plaintext opens with the ``Name: `` prefix that each sender writes
(:func:`~meshterm.core.channels.split_channel_sender`).

The last step has the one real limit. That prefix is a **name**, not a key, and a name is a
claim that each holder of the channel secret can write. Thus the name must resolve to
exactly one node before MeshTerm writes an origin. The resolver of the whole app does that
(:func:`~meshterm.services.trace_runner.make_name_key_resolver`): it gives ``None`` for a
name that two keys used inside the ``name_overlap_days`` window. A guess there would put a
false link into the evidence graph, and the route graph would then draw it as a fact.

The origin goes only into the ``node`` column of the packet row. Each identity query of the
app reads ``kind != 'packet'``, so a stamped row changes no name, no last-heard time, and
no node type. It feeds the two readers of packet origins: the evidence graph
(:func:`~meshterm.services.topology.build_topology`) and the median hop count of a node.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..core.channels import decrypt_channel_text, split_channel_sender

if TYPE_CHECKING:
    from ..core.models import NameKeyResolver

#: The width of a canonical node id, in hex digits. The ``node`` column of an observation
#: holds the first 6 bytes of a public key, the same width that an advert writes there
#: (refer to :func:`~meshterm.core.connection.observation_from_raw_packet`). A stamped
#: channel packet must use that same width, or the two never match as one node.
_NODE_CHARS = 12


def channel_sender_name(
    chan_hash: str | None,
    cipher_mac: str | None,
    crypted: str | None,
    channels: Sequence[tuple[str, bytes]],
) -> str | None:
    """Decrypt an overheard channel packet and read the name that its sender wrote.

    Args:
        chan_hash: The channel-hash fingerprint of the packet (2 hex characters).
        cipher_mac: The MAC of the packet, as hex.
        crypted: The ciphertext of the packet, as hex.
        channels: The channels to try, as ``(name, secret)`` pairs. Only the key whose MAC
            matches is trusted to decrypt (refer to
            :func:`~meshterm.core.channels.decrypt_channel_text`).

    Returns:
        The name that the sender wrote, or ``None`` when no known channel matches, when
        the ciphertext is malformed, or when the text has no ``Name: `` prefix.
    """
    if not chan_hash or not cipher_mac or not crypted or not channels:
        return None
    decrypted = decrypt_channel_text(str(chan_hash), str(cipher_mac), str(crypted), channels)
    if decrypted is None:
        return None
    name, _body = split_channel_sender(decrypted.text)
    return name or None


def channel_origin(
    chan_hash: str | None,
    cipher_mac: str | None,
    crypted: str | None,
    channels: Sequence[tuple[str, bytes]],
    key_of: NameKeyResolver,
) -> str | None:
    """Find the canonical node id of the sender of an overheard channel packet.

    The module header has the full reasoning. In short: decrypt with a key that the device
    holds, read the name that the sender wrote, and resolve that name to one key. A name
    that no node has, or that two live keys share, gives ``None``, and the packet keeps no
    origin.

    Args:
        chan_hash: The channel-hash fingerprint of the packet (2 hex characters).
        cipher_mac: The MAC of the packet, as hex.
        crypted: The ciphertext of the packet, as hex.
        channels: The channels to try, as ``(name, secret)`` pairs.
        key_of: The name resolver of the app (refer to
            :func:`~meshterm.services.trace_runner.make_name_key_resolver`). It gives
            ``None`` for a name that MeshTerm cannot give to one node.

    Returns:
        The first 6 bytes of the public key of the sender, as 12 hex digits, or ``None``.
    """
    name = channel_sender_name(chan_hash, cipher_mac, crypted, channels)
    if name is None:
        return None
    key = key_of(name)
    if not key:
        return None
    node = key.lower().removeprefix("0x")[:_NODE_CHARS]
    return node or None
