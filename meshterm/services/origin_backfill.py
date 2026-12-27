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
longer on a handheld, and the screen must stay quick during that time. A part is a length
of time and not a number of messages (refer to :data:`_TURN_S`), because the same number
of messages costs much more on a handheld than on a desktop.
:mod:`~meshterm.services.arrival_backfill` reads the same rows for the other value that
they still hold.

A name that MeshTerm cannot give to exactly one node leaves its packets as they are. The
same rule applies here as at record time: a false origin would put a link into the
evidence graph that the route graph then draws as a fact.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..core.channels import channel_hash, effective_secret
from .channel_origin import channel_origin

if TYPE_CHECKING:
    from ..core.models import NameKeyResolver
    from ..persistence.repository import Repository

#: The longest time, in seconds, that the backfill works before it gives the event loop a
#: turn. A count of messages is the wrong measure, because its cost changes with the
#: machine. Parts of 200 messages took 0.3 s to 0.5 s each on the PicoCalc, and each key
#: then waited approximately 0.9 s while the backfill ran.
_TURN_S = 0.02

#: The number of rows of the packet log, by id, that one query reads. A part this size
#: reads in a few milliseconds on a desktop, so the event loop never waits long for it.
_ROWS = 5000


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

    # The log is read in parts of its id range, and each part is written before the next
    # part is read. One query and one write over the whole log stopped the event loop for
    # seconds on a desktop (600 000 rows: 2 s to read and 3 s to write), and for much longer
    # on a handheld. The copies of one message can fall into two parts. Then the second part
    # decrypts that message again, and nothing else changes.
    #
    # Inside a part, the work stops each time that its turn is up: it writes what it found
    # and gives the event loop a turn. Thus a write is as small as a turn is short.
    changed = 0
    last = repo.last_observation_id()
    turn_ends = time.monotonic() + _TURN_S
    for after in range(0, last, _ROWS):
        packets = repo.channel_packets_without_origin(after_id=after, through_id=after + _ROWS)
        found: list[tuple[int, str]] = []
        for chan_hash, cipher_mac, crypted, ids in packets:
            candidates = by_hash.get(str(chan_hash).lower())
            if candidates:
                node = channel_origin(chan_hash, cipher_mac, crypted, candidates, key_of)
                if node:
                    found.extend((row_id, node) for row_id in ids)
            if time.monotonic() >= turn_ends:
                if found:
                    changed += repo.set_packet_origins(found)
                    found = []
                await asyncio.sleep(0)
                turn_ends = time.monotonic() + _TURN_S
        if found:
            changed += repo.set_packet_origins(found)
        await asyncio.sleep(0)
        turn_ends = time.monotonic() + _TURN_S

    repo.mark_origin_backfill_done(done | set(todo))
    return changed
