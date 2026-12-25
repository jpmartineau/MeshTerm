# SPDX-License-Identifier: Apache-2.0
"""The ``hashwidths`` tool: how many bytes of a key each node routes on.

Every MeshCore packet header declares a path-hash width, and the node that starts a packet
writes it from its own ``path_hash_mode`` setting. A mesh must agree about that width: one
byte gives 256 values for all the nodes in radio range of each other, so two of them share
a hash often, and then a relay cannot tell which of them a route means. Areas that grew
past that limit moved to two bytes or three.

A node that stayed behind is the node whose routes go wrong, and nothing on its own screen
says so. This tool is where the user reads the agreement of the mesh: which width the nodes
around us use, which nodes are under it, and where our own radio sits.

The menu opens the Hash widths page (refer to :mod:`meshterm.ui.hashwidths_screen`): a
histogram of the widths, then one section for each width, narrowest first. Enter opens the
node page. The CLI prints one row for each node, narrowest first.

Only an advert attributes a width to a node. An advert names its own originator
(``adv_key``), and each other class is relayed by nodes that did not write the field, so
the row cannot say who did (refer to :mod:`meshterm.services.hash_widths`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import typer

from ..context import AppContext
from ..core import exitcodes
from ..core.models import NODE_TYPE_LABELS, Contact
from .base import Tool, ToolResult, register

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..ui.hashwidths_screen import WidthRow
    from ..ui.report import Facts, Listing


@register
class HashWidthsTool(Tool):
    """Show the path-hash width of each node, and which nodes are under our own."""

    name = "hashwidths"
    title = "Hash widths"
    icon = "📏"
    help = "How many bytes of a key each node routes on"
    category = "Watch"
    order = 37  # beside the Clock drift page: the other report on what the mesh agrees about

    async def run(self, ctx: AppContext, params: dict[str, Any]) -> ToolResult:
        """Read the widths of the mesh, and show them.

        Args:
            ctx: The shared application context.
            params: Not used.

        Returns:
            A :class:`ToolResult` with the counts, and the listing for the CLI.
        """
        from ..ui.surface import TuiUi

        rows, ours = await width_rows(ctx)
        # Our own node is a row of the page and not of the table (refer to _facts). Thus
        # the count of nodes, and the answer to "is there something to report", leave it
        # out: a table with no rows is nothing to report, also when our radio gave its width.
        heard = sum(1 for row in rows if not row.you)
        narrow = sum(1 for row in rows if ours and not row.you and row.width < ours)
        summary = {"nodes": heard, "ours": ours, "narrower": narrow}
        if isinstance(ctx.ui, TuiUi):
            await _open_page(ctx, rows, ours)
            return ToolResult(summary=summary)
        return ToolResult(
            summary=summary,
            report=(_facts(rows, ours), _listing(rows, ours)),
            exit_code=exitcodes.OK if heard else exitcodes.NO_RESULT,
        )

    def register_cli(self, app: typer.Typer) -> None:
        """Register the ``hashwidths`` subcommand.

        Args:
            app: The Typer application.
        """
        from ..cli import run_tool_command

        @app.command(name=self.name, help=self.help)
        def _hashwidths() -> None:
            run_tool_command(self, {})


async def width_rows(ctx: AppContext) -> tuple[list[WidthRow], int]:
    """One row for each node whose width MeshTerm holds, and the width of our own radio.

    A row gets the contact of the device when there is one, and else a contact made from
    the stored history, so that Enter can open its node page. Our own node is a row as
    well, in the group of its own width: our width is what every other row is measured
    against, and the page must say where we sit.

    Args:
        ctx: The shared application context.

    Returns:
        The rows in no specific order, and our own width in bytes (0 when it could not be
        read).
    """
    from ..ui.hashwidths_screen import WidthRow

    try:
        contacts = await ctx.devstate.contacts()
    except Exception:  # noqa: BLE001 - the stored history still names the nodes
        contacts = []
    try:
        ours = int(await ctx.devstate.routing_prefix_bytes())
    except Exception:  # noqa: BLE001 - an optional read. With no width, the page compares nothing.
        ours = 0
    try:
        info = await ctx.devstate.self_info()
    except Exception:  # noqa: BLE001 - without our key, our own node is not on the page
        info = {}
    self_key = str(info.get("public_key") or "").lower().removeprefix("0x")
    self_id = self_key[:12]
    stored_names = ctx.repo.node_names()
    by_id = {
        (c.public_key or c.key_prefix or "").lower().removeprefix("0x")[:12]: c for c in contacts
    }
    heard = {n.node: n for n in ctx.repo.heard_nodes() if n.node}

    rows: list[WidthRow] = []
    for node_id, width in ctx.repo.node_hash_sizes().items():
        if self_id and node_id == self_id:
            # Our own node goes in below, from the width that the radio reports now. Its
            # adverts say what it used when it sent them, which a change leaves behind.
            continue
        contact = by_id.get(node_id)
        hn = heard.get(node_id)
        name = (contact.name if contact else None) or stored_names.get(node_id)
        name = name or (hn.name if hn else None)
        if contact is None:
            contact = Contact(
                name=name or node_id,
                public_key=(hn.public_key or "") if hn else "",
                key_prefix=node_id,
                last_seen=hn.last_seen if hn else None,
                node_type=hn.node_type if hn else None,
                lat=hn.lat if hn else None,
                lon=hn.lon if hn else None,
            )
        rows.append(
            WidthRow(
                width=width,
                name=name,
                key=contact.public_key or contact.key_prefix,
                node_id=node_id,
                node_type=contact.node_type,
                last_seen=contact.last_seen,
                contact=contact,
            )
        )
    if ours and self_id:
        rows.append(
            WidthRow(
                width=ours,
                name=str(info.get("name") or "") or None,
                key=self_key or None,
                node_id=self_id,
                you=True,
            )
        )
    return rows, ours


async def _open_page(ctx: AppContext, rows: list[WidthRow], ours: int) -> None:
    """Run the Hash widths page. Enter opens the node page, and Esc comes back to the row.

    Only ``CANCEL`` means that the user left. A row with nothing to open resolves ``None``,
    and the page stays: a key that opens nothing must do nothing, and never close the page
    under the reader (JP, 2026-12-23). Our own row carries
    :data:`~meshterm.ui.contactlist.YOU`, which opens the node page of our node.
    """
    from ..ui.contactlist import YOU
    from ..ui.hashwidths_screen import hash_widths_screen
    from ..ui.node_detail_screen import open_node_detail
    from ..ui.surface import TuiUi
    from ..ui.tui.screen import CANCEL

    assert isinstance(ctx.ui, TuiUi)
    session = ctx.ui.session
    screen = hash_widths_screen(rows, ours=ours)
    async with session.stay(screen) as visit:
        while True:
            chosen = await visit.result()
            if chosen is CANCEL:
                return
            if chosen is None:
                continue  # a row with no node page: the key opens nothing
            # The page opens to look. The verbs that manage a contact belong to the
            # Contacts list, and this page is not that list.
            await open_node_detail(ctx, None if chosen == YOU else chosen, manage=False)


def _facts(rows: list[WidthRow], ours: int) -> Facts:
    """What our own radio uses, and how many nodes are under it.

    The width of our own node is not a row of the table: the table says when each node was
    heard, and a radio never hears itself. It is a fact about this device, and the number
    that makes ``narrower`` mean anything, so each face states it before the rows.

    Args:
        rows: The nodes of the page, our own node included.
        ours: The width of our own radio in bytes, 0 when it could not be read.
    """
    from ..ui import fields
    from ..ui.report import Facts

    return Facts(
        key="widths",
        fields=(
            fields.integer("ours_bytes", "ours"),
            fields.integer("nodes", "nodes"),
            fields.integer("narrower", "narrower"),
        ),
        values={
            "ours_bytes": ours or None,
            "nodes": sum(1 for row in rows if not row.you),
            "narrower": sum(1 for row in rows if ours and not row.you and row.width < ours),
        },
    )


def _listing(rows: list[WidthRow], ours: int) -> Listing:
    """The nodes, the narrowest first, stated one time for the two faces.

    ``BYTES`` is how many bytes of a key the node routes on. ``NARROW`` says whether it is
    under our own width, which :func:`_facts` states above the table. Our own node is not a
    row here (refer to :func:`_facts`).

    Args:
        rows: The nodes, our own node included. It is left out of the table.
        ours: The width of our own radio in bytes, 0 when it could not be read.
    """
    from ..ui import fields
    from ..ui.report import Column, Lane, Listing

    def order(row: WidthRow) -> tuple:
        # A node with no name sorts after each named node of its width, and its key orders
        # that block, as on the page (refer to :func:`~meshterm.ui.contactlist._ordered`).
        # Its id is not a name, so it must not sort among the names.
        return (row.width, not row.name, (row.name or "").casefold(), row.node_id)

    table = []
    for row in sorted((r for r in rows if not r.you), key=order):
        key = (row.key or "").lower().removeprefix("0x")
        table.append(
            {
                "node": fields.NodeRef(
                    name=row.name,
                    key=key or None,
                    hash=key[: ours * 2] if ours else None,
                    type=NODE_TYPE_LABELS.get(row.node_type),
                ),
                "width_bytes": row.width,
                "narrower": bool(ours) and row.width < ours,
                "last_seen": row.last_seen,
            }
        )
    return Listing(
        key="hashwidths",
        columns=(
            fields.node("node", lanes=(("name", "NAME"), ("type", "TYPE"), ("hash", "HASH"))),
            Column(
                key="width_bytes",
                lanes=(Lane(header="BYTES", render=str, align="right"),),
                json=lambda v: v,
            ),
            fields.flag("narrower", "NARROW"),
            fields.when("last_seen", "HEARD", absent="never"),
        ),
        rows=table,
    )
