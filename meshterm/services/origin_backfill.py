# SPDX-License-Identifier: Apache-2.0
"""Give the stored channel packets the sender that the log can still prove.

The recorder now writes the origin of an overheard channel packet as it stores it (refer
to :mod:`~meshterm.services.channel_origin` and
:meth:`~meshterm.services.monitor_service.MonitorService._stamp_channel_origin`). Each
``GRP_TXT`` row that MeshTerm stored before that change has an empty ``node``, and the
evidence graph therefore begins each of those relay paths at the first relay. The link
that says which repeater heard the sender is missing from the history.

Nothing is lost that cannot be found again. The row keeps the channel fingerprint, the
MAC, and the full ciphertext, so the same decode works later: decrypt with a key that the
device holds, read the ``Name: `` prefix, and resolve that name to one node. The copies of
one message share a ciphertext, so the query groups them and the backfill decrypts each
message one time.

This runs one time for each channel. It records each channel that it searched
(:meth:`~meshterm.persistence.repository.Repository.origin_backfill_done`), so a later
start does not decrypt the log again. The work is cut into small parts, with a yield to
the event loop between them, because a large log costs seconds on a desktop and much
longer on a handheld, and the screen must stay quick during that time. This is the same
shape as :mod:`~meshterm.services.arrival_backfill`, which reads the same rows for the
other value that they still hold.

A name that MeshTerm cannot give to exactly one node leaves its packets as they are. The
same rule applies here as at record time: a false origin would put a link into the
evidence graph that the route graph then draws as a fact.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..core.channels import channel_hash, effective_secret
from .channel_origin import channel_origin

if TYPE_CHECKING:
    from ..core.models import NameKeyResolver
    from ..persistence.repository import Repository

#: The number of stored messages to decrypt before each yield to the event loop. The same
#: size as the arrival backfill, which walks the same rows.
_CHUNK = 200


async def backfill_origins(
    repo: Repository,
    channels: Mapping[str, tuple[str, bytes]],
    key_of: NameKeyResolver,
) -> int:
    """Give the stored channel packets of these channels the origin that they can prove.

    Args:
        repo: The repository that holds the packet log.
        channels: The channels on the device: identity to ``(name, secret)``.
        key_of: The name resolver of the app (refer to
            :func:`~meshterm.services.trace_runner.make_name_key_resolver`). It gives
            ``None`` for a name that MeshTerm cannot give to one node.

    Returns:
        The number of packet rows that got an origin.
    """
    done = repo.origin_backfill_done()
    todo = {cid: pair for cid, pair in channels.items() if cid not in done}
    if not todo:
        return 0

    # A packet names its channel only by a one-byte hash. Thus each packet is tried only
    # with the channels whose hash it carries, and the MAC check in the decryption is the
    # proof that the key is the right one.
    by_hash: dict[str, list[tuple[str, bytes]]] = {}
    for name, secret in todo.values():
        fingerprint = channel_hash(effective_secret(name, secret))
        by_hash.setdefault(fingerprint.lower(), []).append((name, secret))

    found: list[tuple[int, str]] = []
    packets = repo.channel_packets_without_origin()
    for start in range(0, len(packets), _CHUNK):
        for chan_hash, cipher_mac, crypted, ids in packets[start : start + _CHUNK]:
            candidates = by_hash.get(str(chan_hash).lower())
            if not candidates:
                continue
            node = channel_origin(chan_hash, cipher_mac, crypted, candidates, key_of)
            if node:
                found.extend((row_id, node) for row_id in ids)
        await asyncio.sleep(0)

    changed = repo.set_packet_origins(found) if found else 0
    repo.mark_origin_backfill_done(done | set(todo))
    return changed
