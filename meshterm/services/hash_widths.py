# SPDX-License-Identifier: Apache-2.0
"""How many bytes of a key each node routes on, and who routes on fewer than we do.

Every MeshCore packet header declares a **path-hash width**: the number of bytes of a
public key that the relays of the mesh address each other by. It is the top two bits of
the path byte of the header, so it holds the widths 1 to 4. The node that starts a packet
writes the field from its own ``path_hash_mode`` setting. Thus a flood says what its
sender uses, and it says it whether the packet went through relays or came to us direct.

A **zero-hop** packet is the exception, and a local advert is one. The firmware sends it
as a direct packet and sets its whole path byte to 0 (``Mesh::sendZeroHop``), so its top
two bits read as 1 byte whatever the sender uses. Such a packet declares no width, and the
recorder stores none for it (refer to
:meth:`~meshterm.persistence.repository.Repository.record_observation`).

The width must agree across a mesh. One byte gives 256 values for all the nodes in radio
range of each other, so two nodes in one area share a hash often, and then a relay cannot
tell which of them a route means. Areas that grew past that limit moved to two bytes or
three, and some radio presets name the width next to the frequency (refer to
:attr:`~meshterm.core.device_config.RadioPreset.path_hash_size`). A node that stayed on
one byte while its neighbours moved is the node whose routes go wrong, and nothing on its
own screen tells it so.

MeshTerm compares each author of a chat against **our own** width
(:meth:`~meshterm.services.device_state.DeviceState.routing_prefix_bytes`). Our setting
stands in for the local convention, because our radio must already agree with the mesh to
hear it at all. An author that routes on fewer bytes than we do gets the ``⚠`` of the app
on its chip, and its node page says the two widths in words.

Only an **advert** names its own originator, so only an advert attributes a width to a
node with certainty. Each other class is relayed by nodes that did not write the field,
and the row cannot say who did. For this reason this read model is built from the adverts
alone, and a node that MeshTerm never heard advertise has no width here. Absent is not
narrow: the mark goes on what we know, never on what we are missing.

Nothing in this module transmits. It is a read-model over the repository.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..context import AppContext
    from ..persistence.repository import Repository

#: The shortest key prefix that may claim a width, in hex digits (4 bytes). A chat names
#: an author by a key of its own length: a full key, the 12-hex stored id, or the 4-byte
#: prefix with which a room signs a post. A prefix shorter than this names too many nodes
#: to answer for one of them, and a mark on the wrong node is worse than no mark.
MIN_PREFIX_CHARS = 8


@dataclass(frozen=True, slots=True)
class HashWidths:
    """The path-hash width of our node and of each node that we heard advertise.

    Attributes:
        ours: The width that our own radio uses, in bytes, or 0 when it could not be read
            (no device, or a firmware that does not report the mode). With 0, nothing is
            narrow: MeshTerm has nothing to compare against, so it makes no claim.
        by_prefix: The width of each node, keyed by the first :data:`MIN_PREFIX_CHARS` hex
            digits of its key. A prefix that two nodes with different widths share is left
            out, because a name is a claim that MeshTerm never picks a winner for.
    """

    ours: int = 0
    by_prefix: Mapping[str, int] = field(default_factory=dict)

    def width_of(self, key: str | None) -> int | None:
        """The width that this node routes on, in bytes, or ``None`` when it is not known.

        Args:
            key: Any prefix of the public key of the node, of
                :data:`MIN_PREFIX_CHARS` hex digits or more.
        """
        if not key:
            return None
        prefix = key.strip().lower()[:MIN_PREFIX_CHARS]
        if len(prefix) < MIN_PREFIX_CHARS:
            return None
        return self.by_prefix.get(prefix)

    def narrow(self, key: str | None) -> bool:
        """Whether this node routes on fewer bytes of a key than our own node does.

        Args:
            key: Any prefix of the public key of the node (refer to :meth:`width_of`).

        Returns:
            True only when both widths are known and theirs is the smaller one.
        """
        width = self.width_of(key)
        return bool(self.ours) and width is not None and width < self.ours


def from_repo(repo: Repository, ours: int) -> HashWidths:
    """Build the read model from the stored adverts.

    Args:
        repo: The repository that holds the packet log.
        ours: The width of our own radio in bytes, 0 when it is not known.

    Returns:
        The widths, with an ambiguous prefix left out (refer to
        :attr:`HashWidths.by_prefix`).
    """
    by_prefix: dict[str, int] = {}
    shared: set[str] = set()
    for node, width in repo.node_hash_sizes().items():
        prefix = node.strip().lower()[:MIN_PREFIX_CHARS]
        if len(prefix) < MIN_PREFIX_CHARS:
            continue
        seen = by_prefix.get(prefix)
        if seen is not None and seen != width:
            # Two nodes whose keys start alike, each declaring its own width. Neither can
            # answer for the other, so the prefix answers for nobody.
            shared.add(prefix)
        by_prefix[prefix] = width
    for prefix in shared:
        by_prefix.pop(prefix, None)
    return HashWidths(ours=ours, by_prefix=by_prefix)


async def load(ctx: AppContext) -> HashWidths:
    """Read our own width from the device, and the widths of the mesh from the log.

    The read is best effort, as each read of the device in a screen is: with no device, or
    with a firmware that does not report the mode, our width is 0, and then nothing is
    marked. The mark is an extra that a screen carries, and no screen may fail to open
    because MeshTerm could not read it.

    Args:
        ctx: The application context.
    """
    try:
        ours = int(await ctx.devstate.routing_prefix_bytes())
    except Exception:  # noqa: BLE001 - an optional read. With no width, nothing is narrow.
        ours = 0
    try:
        return from_repo(ctx.repo, ours)
    except Exception:  # noqa: BLE001 - the same for the log: an empty answer, never a failure.
        return HashWidths(ours=ours)
