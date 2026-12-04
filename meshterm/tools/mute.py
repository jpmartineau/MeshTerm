# SPDX-License-Identifier: Apache-2.0
"""The ``mute`` tool: the nodes that you silenced, and the two ways to change the list.

A mute silences one node wherever it writes. It makes no sound, it adds nothing to the
unread count, and a conversation that it shares with others (a channel, the board of a
room) leaves its messages out. MeshTerm still records every message that it hears, so an
unmute brings all of them back. The rule itself is in :mod:`~meshterm.core.mutes`, and the
list is in :class:`~meshterm.core.mute_store.MuteStore`.

This tool has only a command-line face. In the menu, the mute is a row on the node page of
the node (``Mute node``), next to Lock and Archive. A conversation opens that page with ^O,
for each author and not only for the contacts of the device (refer to
:class:`~meshterm.ui.node_detail_screen.Stranger`). The Contacts list marks a muted row with
``🙊``, and its ``Muted nodes`` row opens the whole list (refer to
:mod:`~meshterm.ui.muted_screen`), where Enter unmutes.
Thus the menu has no row for this tool.

**A mute is addressed by key, and by name only when there is no key.** MeshTerm identifies
a node by its key, so ``mute add`` resolves what you typed to a key and stores that. Some
senders cannot be resolved: a channel packet carries no sender field, so a sender that never
advertised is only the name that it writes in front of its text. Such a node is muted by
that name (JP, 2026-12-03), and the report says which of the two kinds it stored, because a
name mute is the weaker one: the node escapes it when it writes another name, and another
node that writes the same name is caught by it.

The exit status, by the rules of the CLI:

- ``0`` when the list has the state that you asked for.
- ``5`` for ``list`` with nothing muted, and for ``remove`` of a node that was not muted.
- ``2`` for a value that addresses nothing (an empty name).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import typer

from ..context import AppContext
from ..core import exitcodes
from ..core.models import NODE_TYPE_LABELS, Contact
from ..core.mutes import muted_entries
from .base import Tool, ToolResult, register

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..ui.fields import NodeRef
    from ..ui.report import Facts, Listing

#: The two kinds of mute, in the words that both faces use. A key is the identity of a
#: node. A name is the fallback for a node that no key can place.
BY_KEY = "key"
BY_NAME = "name"

#: The shortest value that ``mute add`` reads as a key instead of a name. A key prefix of
#: two bytes is four hex digits, and a node name of four hex digits is possible but very
#: unusual. Below this, a hex-looking value is taken as the name that it looks like.
_KEY_DIGITS = 4


def _is_key(value: str) -> bool:
    """Whether this value is hex long enough to be the key of a node, or a prefix of one."""
    folded = value.strip().lower().removeprefix("0x")
    return len(folded) >= _KEY_DIGITS and all(c in "0123456789abcdef" for c in folded)


@register
class MuteTool(Tool):
    """Silence a node wherever it writes (command line only)."""

    name = "mute"
    title = "Mute"
    icon = "🙊"
    help = "Silence a node wherever it writes, and list who is silenced"
    category = "Message"
    order = 30  # after Channels and Rooms: the third thing that changes what Chat shows
    menu_visible = False  # the menu mutes from the node page of the node

    async def run(self, ctx: AppContext, params: dict[str, Any]) -> ToolResult:
        """Run one scripted action on the mute list.

        Args:
            ctx: The shared application context.
            params: A ``cli_action`` (``list``, ``add``, or ``remove``) and its arguments.

        Returns:
            What the list holds, or what changed.
        """
        action = params.get("cli_action")
        if action == "add":
            return await self._cli_set(ctx, str(params["node"]), muted=True)
        if action == "remove":
            return await self._cli_set(ctx, str(params["node"]), muted=False)
        return await self._cli_list(ctx)

    # -- CLI ------------------------------------------------------------------------

    async def _cli_list(self, ctx: AppContext) -> ToolResult:
        """List every muted node: the name that MeshTerm has for it, its key, and the kind.

        A key mute shows the name of its contact, and nothing where this device holds no
        contact for that key. A name mute shows the name itself and no key, which is
        exactly what it holds.
        """
        store = ctx.mute_store
        contacts = await self._contacts(ctx)
        # The resolved list is shared with the muted list of the menu (refer to
        # :func:`~meshterm.core.mutes.muted_entries`), so the two faces cannot disagree
        # about which mutes the file holds, or about the order that they come in.
        records = [
            {
                "node": _ref(name=entry.name or None, key=entry.key or None, contacts=contacts),
                "kind": BY_NAME if entry.by_name else BY_KEY,
            }
            for entry in muted_entries(store, contacts)
        ]
        return ToolResult(
            summary={"muted": len(records)},
            report=(_listing(records),),
            exit_code=exitcodes.OK if records else exitcodes.NO_RESULT,
        )

    async def _cli_set(self, ctx: AppContext, needle: str, *, muted: bool) -> ToolResult:
        """Mute or unmute one node, and report which kind of mute it changed.

        The value is a key, a key prefix, or a name. A name is resolved to a key with the
        app-wide rule (refer to
        :func:`~meshterm.services.trace_runner.make_name_key_resolver`), so a mute lands on
        the identity of the node whenever MeshTerm can find it. Only a name that resolves to
        no single node is kept as a name.

        An unmute clears both kinds for the value given, because the user asking for a node
        to speak again must not have to know which kind of mute silenced it.

        Raises:
            typer.BadParameter: For a value that addresses nothing.
        """
        value = needle.strip()
        if not value:
            raise typer.BadParameter("a mute needs a name, a key, or a key prefix")
        store = ctx.mute_store
        contacts = await self._contacts(ctx)
        key = value if _is_key(value) else await self._key_of(ctx, contacts, value)

        if not muted:
            # Clear the two kinds together. A node is muted once, in the view of the user,
            # whichever kind of mute MeshTerm had to store for it. The report then names the
            # kind that really held it, and not the kind that an `add` would have used now:
            # a node muted by name before it ever advertised is placeable today.
            had_key = bool(key) and store.is_node_muted(key)
            had_name = store.is_name_muted(value)
            was = had_key or had_name
            if key:
                store.set_node_muted(key, False)
            store.set_name_muted(value, False)
            if was:
                kind = BY_KEY if had_key else BY_NAME
            else:
                kind = BY_KEY if key else BY_NAME  # nothing held it, so say how it is addressed
            return ToolResult(
                summary={"node": value, "muted": False, "changed": was},
                report=(_changed(_ref(name=value, key=key, contacts=contacts), kind, False, was),),
                exit_code=exitcodes.OK if was else exitcodes.NO_RESULT,
            )

        if key:
            store.set_node_muted(key, True)
            kind = BY_KEY
            name = _namer(contacts)(key) or (None if _is_key(value) else value)
        else:
            store.set_name_muted(value, True)
            kind = BY_NAME
            name = value
        return ToolResult(
            summary={"node": name or value, "muted": True, "kind": kind},
            report=(_changed(_ref(name=name, key=key, contacts=contacts), kind, True, True),),
        )

    def register_cli(self, app: typer.Typer) -> None:
        """Register the ``mute`` subcommand group.

        Args:
            app: The Typer application.
        """
        from ..cli import run_tool_command

        mute_app = typer.Typer(help=self.help, no_args_is_help=True, rich_markup_mode=None)

        @mute_app.command("list", help="Every node that you silenced")
        def _list_cmd() -> None:
            run_tool_command(self, {"cli_action": "list"})

        @mute_app.command("add", help="Silence a node wherever it writes")
        def _add_cmd(
            node: str = typer.Argument(..., help="The node's name, key, or key prefix"),
        ) -> None:
            run_tool_command(self, {"cli_action": "add", "node": node})

        @mute_app.command("remove", help="Let a muted node speak again")
        def _remove_cmd(
            node: str = typer.Argument(..., help="The node's name, key, or key prefix"),
        ) -> None:
            run_tool_command(self, {"cli_action": "remove", "node": node})

        app.add_typer(mute_app, name=self.name)

    async def _contacts(self, ctx: AppContext) -> list[Contact]:
        """The contacts of the device, or none at all where no device answers.

        A mute needs no radio: the list is on this machine. Thus a device that is absent
        costs only the names that it would have given, and ``mute remove`` still works
        where nothing can be read.
        """
        try:
            await ctx.device()
            return list(await ctx.devstate.contacts())
        except Exception as exc:  # noqa: BLE001 - a mute is local state, so this is not fatal
            ctx.log.debug("mute: no contacts to resolve names against (%s)", exc)
            return []

    async def _key_of(self, ctx: AppContext, contacts: list[Contact], name: str) -> str:
        """The key of the node with this name, or ``""`` when no single node has it."""
        from ..services.trace_runner import make_name_key_resolver

        stored_names, named_at = ctx.repo.node_names_with_times()
        resolve = make_name_key_resolver(contacts, stored_names, heard=named_at)
        return resolve(name) or ""


# -- the reports ----------------------------------------------------------------------


def _namer(contacts: list[Contact]) -> Callable[[str], str | None]:
    """A lookup from a key, or any prefix of one, to the name of that contact."""

    def name_of(key: str) -> str | None:
        folded = (key or "").lower().removeprefix("0x")
        for contact in contacts:
            pub = (contact.public_key or "").lower().removeprefix("0x")
            short = (contact.key_prefix or "").lower().removeprefix("0x")
            for held in (pub, short):
                if held and (held.startswith(folded) or folded.startswith(held)):
                    return contact.name or None
        return None

    return name_of


def _ref(*, name: str | None, key: str | None, contacts: list[Contact]) -> NodeRef:
    """The node of a record: its name, its key, and its type where a contact gives one."""
    from ..ui.fields import NodeRef

    folded = (key or "").lower().removeprefix("0x")
    found = None
    for contact in contacts:
        pub = (contact.public_key or "").lower().removeprefix("0x")
        if folded and pub and (pub.startswith(folded) or folded.startswith(pub)):
            found = contact
            break
    whole = (found.public_key or "").lower() if found is not None else ""
    # A key is never truncated in a document, so only a full 32-byte key goes in `key`.
    # Anything shorter is what it is: a hash.
    return NodeRef(
        name=name,
        key=(whole or folded if len(whole or folded) == 64 else None),
        hash=(folded[:12] or None),
        type=NODE_TYPE_LABELS.get(found.node_type) if found is not None else None,
    )


def _columns() -> tuple:
    """The two concepts of a mute record: which node, and how it is addressed."""
    from ..ui import fields

    return (
        fields.node("node", lanes=(("name", "NAME"), ("hash", "HASH"))),
        fields.word("kind", "BY"),
    )


def _listing(records: list[dict[str, Any]]) -> Listing:
    """Every mute, one record each. The empty list is an empty document, not a sentence."""
    from ..ui.report import Listing

    return Listing(key="muted", columns=_columns(), rows=records)


def _changed(node: NodeRef, kind: str, muted: bool, changed: bool) -> Facts:
    """What one ``add`` or ``remove`` did: the node, the kind of mute, and the new state.

    ``changed`` is its own fact and not a silence. A caller that mutes a node twice gets
    ``false`` and the same exit status, because the list holds what the caller asked for.
    """
    from ..ui import fields
    from ..ui.report import Facts

    return Facts(
        key="mute",
        fields=(
            fields.node("node", lanes=(("name", "node"),)),
            fields.word("kind", "by"),
            fields.flag("muted", "muted"),
            fields.flag("changed", "changed"),
        ),
        values={"node": node, "kind": kind, "muted": muted, "changed": changed},
    )
