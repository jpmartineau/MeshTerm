# SPDX-License-Identifier: Apache-2.0
"""The ``contacts`` tool: list the contacts that this node knows, and sweep the weakest away.

The menu opens the Contacts screen, which you can sort and which starts with our node.
The CLI prints only the contact list, because our node is not a contact.
``meshterm info`` reports our node, with much more detail than a row can hold.

``contacts sweep`` is the scripted face of the Archive contacts flow
(:mod:`~meshterm.ui.sweep_screen`). The menu asks a person one question at a time: it
ranks, it offers a ladder of rungs, it previews, and it confirms. A script cannot be
asked, so the rungs become flags and the confirm becomes ``--yes``. Everything under
them is the same code: the same six scans of the history, the same ranking, the same
protections, and the same write. A sweep that scored a contact one way on a screen and
another way in a cron job would be a sweep that nobody can check.

Three rules keep the scripted face safe, because nobody is watching it:

* **It sweeps nothing until it is told what to keep.** There is no default rung. A run
  with no selector is a usage error, not a sweep of everything.
* **It archives nothing until it is told to.** ``--dry-run`` reports what it would take.
  ``--yes`` takes it. One of the two is needed, and both together are a usage error,
  because that command line states two different intentions.
* **A protection always holds**, and so does a lock. A flag can only ever select from
  the contacts that the menu would also offer.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import typer

from ..context import AppContext
from ..core import exitcodes
from ..core.models import (
    NODE_TYPE_CHAT,
    NODE_TYPE_LABELS,
    NODE_TYPE_REPEATER,
    NODE_TYPE_ROOM,
    NODE_TYPE_SENSOR,
)
from .base import Tool, ToolResult, register

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..core.contact_score import ScoredContact
    from ..core.models import Contact
    from ..core.places import Place
    from ..ui.report import Listing, Report
    from ..ui.sweep_screen import SweepOutcome


@register
class ContactsTool(Tool):
    """List this node and its known contacts, each with its hash."""

    name = "contacts"
    title = "Contacts"
    icon = "👥"
    help = "Known contacts — last heard, packets, type"
    category = "Message"
    order = 40  # the address book from which the three tools above select a recipient

    async def run(self, ctx: AppContext, params: dict[str, Any]) -> ToolResult:
        """Run the action that the caller asked for: the list, or the sweep.

        Args:
            ctx: The shared application context.
            params: ``action`` names what to do (``list``, the default, or ``sweep``). The
                rest belongs to that action.

        Returns:
            A :class:`ToolResult` for the action.
        """
        if params.get("action") == "sweep":
            return await self._sweep(ctx, params)
        return await self._list(ctx, params)

    async def _list(self, ctx: AppContext, params: dict[str, Any]) -> ToolResult:
        """Query the device and render the contact list.

        Args:
            ctx: The shared application context.
            params: ``sort`` names the order of the scripted listing.

        Returns:
            A :class:`ToolResult` with a summary of the number of known contacts.
        """
        from ..ui.surface import TuiUi
        from ..ui.widgets import (
            CONTACTS_SORT_COLUMNS,
            CONTACTS_SORT_OPENS_ASCENDING,
            ContactsSort,
            ordered_contacts,
        )

        # Read through the session cache. On a busy node, the contacts table is a slow
        # round trip. If MeshTerm reads it again (and the self info) at each visit to the
        # menu, that is a main cause of slow navigation. The cache keeps them for the session
        # and reads the contacts again in the background (refer to
        # :class:`~meshterm.services.device_state.DeviceState`).
        info = await ctx.devstate.self_info()
        contacts = await ctx.devstate.contacts()

        # The hash (the first part of a key, which a forced path uses as the address) is
        # ``mode + 1`` bytes wide. Light it in each key. The mode is an optional read. Thus
        # if the firmware does not report it, light nothing.
        try:
            mode = await ctx.devstate.path_hash_mode()
        except Exception:  # noqa: BLE001 - an optional read. If it is absent, nothing is lit.
            mode = None
        prefix_bytes = (mode + 1) if isinstance(mode, int) and 0 <= mode <= 3 else 0

        # The counts of overheard packets from the background monitor, keyed by node hash.
        # A contact that we never overheard passively has no entry.
        counts = {n.node: n.count for n in ctx.repo.heard_nodes() if n.node}

        self_name = str(info.get("name") or "this node")
        self_key = str(info.get("public_key") or "")
        # The list opens with the most recently heard node first. The list must answer "who
        # is out there now", and an order with the newest first answers that immediately.
        # A list from A to Z does not. Then the Ctrl+arrows sort the list again (and
        # ``--sort`` sets the order of the CLI).
        sort_name = str(params.get("sort") or "heard")
        # The two faces use the same ring: the five columns of the Contacts list (also the
        # place and the hash).
        sort = ContactsSort.from_name(
            sort_name, CONTACTS_SORT_COLUMNS, CONTACTS_SORT_OPENS_ASCENDING
        )

        # In the menu, give the list to the interactive screen, so that the Ctrl+arrows sort
        # it again while it is open. On the scripted CLI, print the plain listing one time,
        # in the requested order.
        if isinstance(ctx.ui, TuiUi):
            from ..ui.contacts_screen import open_contacts

            await open_contacts(ctx, self_name, self_key, contacts, prefix_bytes, counts, sort)
            return ToolResult(summary={"contacts": len(contacts)})

        # The CLI reads the stored places only. It never starts the job that finds them.
        places = getattr(ctx, "places", None)
        place_of = _place_lookup(places.get) if places is not None else None
        listing = _listing(
            ordered_contacts(
                contacts,
                counts,
                sort,
                (lambda c: _place_label(place_of(c))) if place_of else None,
            ),
            counts,
            prefix_bytes,
            place_of,
        )
        return ToolResult(
            summary={"contacts": len(contacts)},
            report=(listing,),
            exit_code=exitcodes.OK if contacts else exitcodes.NO_RESULT,
        )

    async def _sweep(self, ctx: AppContext, params: dict[str, Any]) -> ToolResult:
        """Rank the contacts, select the weakest by the given limits, and archive them.

        The selectors **intersect**. The menu offers one rung at a time, because a person
        answers one question and reads the preview. A script states a policy, and two limits
        together are a narrower policy than either alone: "the weakest of them, and only
        those that have been silent for three months" takes fewer contacts than each half.
        Thus a second flag can only ever make a sweep smaller, which is the safe direction
        for a command that nobody watches.

        Args:
            ctx: The shared application context.
            params: ``keep``, ``keep_percent``, ``older_than_days``, ``types``, ``max``,
                ``dry_run``, and ``yes``, as the CLI validated them.

        Returns:
            A :class:`ToolResult` whose report is the contacts that it took (or would
            take), weakest first, and the counts.
        """
        from ..core.contact_score import sweep_candidates
        from ..ui.sweep_screen import SweepOutcome, apply_sweep, rank_for_sweep, victims_for

        info = await ctx.devstate.self_info()
        contacts = await ctx.devstate.contacts()
        self_key = str(info.get("public_key") or "")
        ranked = await rank_for_sweep(ctx, contacts, self_key)
        # The same two optional reads as the listing, so a record of a swept contact says
        # what a record of a live one says. The hash is what --path takes, and the place
        # tells where a node is whose name says nothing (it is one of the three evidence
        # lanes of the preview of the menu, for that reason).
        try:
            mode = await ctx.devstate.path_hash_mode()
        except Exception:  # noqa: BLE001 - an optional read. If it is absent, nothing is lit.
            mode = None
        prefix_bytes = (mode + 1) if isinstance(mode, int) and 0 <= mode <= 3 else 0
        places = getattr(ctx, "places", None)
        place_of = _place_lookup(places.get) if places is not None else None
        sweepable = [scored for scored in ranked if not scored.protected]

        # Weakest first, which is the order of every preview, so the first row of either
        # face is the contact that the sweep is most sure about.
        chosen = list(reversed(sweepable))
        keep, percent = params.get("keep"), params.get("keep_percent")
        days = params.get("older_than_days")
        if keep is not None:
            chosen = _intersect(chosen, sweep_candidates(ranked, keep=int(keep)))
        if percent is not None:
            chosen = _intersect(chosen, victims_for(ranked, sweepable, ("keep", int(percent))))
        if days is not None:
            seconds = timedelta(days=float(days)).total_seconds()
            chosen = _intersect(chosen, victims_for(ranked, sweepable, ("age", seconds)))
        types = params.get("types") or ()
        if types:
            chosen = [s for s in chosen if _type_token(s.contact.node_type) in types]
        cap = params.get("max")
        if cap is not None:
            chosen = chosen[: int(cap)]

        # Nothing is archived without an explicit ``yes``. The CLI refuses a command line
        # that states neither intention, and this is the same rule one layer down, so a
        # caller that reaches the tool another way cannot archive by leaving a flag out.
        # Thus ``dry_run`` in the report is what occurred, and not what was asked for.
        writing = bool(params.get("yes")) and not params.get("dry_run")
        dry_run = not writing
        outcome = (
            SweepOutcome() if dry_run or not chosen else await apply_sweep(ctx, self_key, chosen)
        )
        kept = len(contacts) - outcome.archived
        return ToolResult(
            summary={
                "selected": len(chosen),
                "archived": outcome.archived,
                "failed": outcome.failed,
                "dry_run": dry_run,
            },
            message=_sweep_message(len(chosen), outcome, dry_run),
            report=_sweep_report(
                chosen,
                outcome,
                dry_run=dry_run,
                kept=kept,
                prefix_bytes=prefix_bytes,
                place_of=place_of,
            ),
            exit_code=_sweep_exit(len(chosen), outcome),
        )

    def register_cli(self, app: typer.Typer) -> None:
        """Register the ``contacts`` subcommand group: the bare listing, and ``sweep``.

        ``meshterm contacts`` with no subcommand is the listing, which is what it always
        was, so ``--sort`` stays on the group itself and no caller has to change.

        Args:
            app: The Typer application.
        """
        from ..cli import run_tool_command
        from ..ui.widgets import CONTACTS_SORT_COLUMNS, ContactsSort

        contacts_app = typer.Typer(help=self.help, no_args_is_help=False, rich_markup_mode=None)

        @contacts_app.callback(invoke_without_command=True)
        def _root(
            ctx: typer.Context,
            sort: str = typer.Option(
                "heard",
                "--sort",
                "-s",
                help="Order contacts by: heard, name, packets, place, hash",
            ),
        ) -> None:
            """List the contacts when no subcommand is given."""
            if ctx.invoked_subcommand is not None:
                return
            # For an unknown name, `ContactsSort.from_name` uses the first column. This is
            # on purpose, so that a saved preference from an older build cannot block the
            # list of the menu. On the command line, the same silence hides a typing error:
            # the caller asked for one order and got another, and nothing said so.
            if sort not in ContactsSort.names(CONTACTS_SORT_COLUMNS):
                choices = ", ".join(ContactsSort.names(CONTACTS_SORT_COLUMNS))
                raise typer.BadParameter(f"--sort must be one of: {choices} (got {sort!r})")
            run_tool_command(self, {"action": "list", "sort": sort})

        @contacts_app.command("sweep", help="Archive the weakest contacts to free device slots")
        def _sweep_cmd(
            keep: int | None = typer.Option(
                None,
                "--keep",
                help="Keep this many of the sweepable contacts, the strongest first",
            ),
            keep_percent: int | None = typer.Option(
                None,
                "--keep-percent",
                help="Keep this share of them instead (1-100), as the menu's ladder does",
            ),
            older_than_days: float | None = typer.Option(
                None,
                "--older-than-days",
                help="Take only contacts not heard for this many days",
            ),
            types: list[str] = typer.Option(
                [],
                "--type",
                help=_TYPE_HELP,
            ),
            max_count: int | None = typer.Option(
                None, "--max", help="Take at most this many, the weakest first"
            ),
            dry_run: bool = typer.Option(
                False, "--dry-run", help="Report what it would take, and archive nothing"
            ),
            yes: bool = typer.Option(False, "--yes", help="Archive them, with no question"),
        ) -> None:
            if keep is None and keep_percent is None and older_than_days is None:
                raise typer.BadParameter(
                    "a sweep needs a limit: pass --keep, --keep-percent, or --older-than-days"
                )
            if keep is not None and keep_percent is not None:
                raise typer.BadParameter(
                    "--keep and --keep-percent are two units of one limit; pass one of them"
                )
            if dry_run == yes:
                raise typer.BadParameter(
                    "pass --dry-run to see what a sweep would take, or --yes to archive it"
                )
            if keep is not None and keep < 0:
                raise typer.BadParameter("--keep cannot be negative")
            if keep_percent is not None and not 1 <= keep_percent <= 100:
                raise typer.BadParameter("--keep-percent must be from 1 to 100")
            if older_than_days is not None and older_than_days <= 0:
                raise typer.BadParameter("--older-than-days must be more than zero")
            if max_count is not None and max_count < 1:
                raise typer.BadParameter("--max must be at least 1")
            wanted = {"room server": "room"}
            tokens = {wanted.get(t.strip().casefold(), t.strip().casefold()) for t in types}
            unknown = sorted(tokens - set(_TYPE_TOKENS.values()))
            if unknown:
                choices = ", ".join(_TYPE_CHOICES)
                raise typer.BadParameter(f"--type must be one of: {choices} (got {unknown[0]!r})")
            run_tool_command(
                self,
                {
                    "action": "sweep",
                    "keep": keep,
                    "keep_percent": keep_percent,
                    "older_than_days": older_than_days,
                    "types": tuple(sorted(tokens)),
                    "max": max_count,
                    "dry_run": dry_run,
                    "yes": yes,
                },
            )

        app.add_typer(contacts_app, name=self.name)


#: The token of each advert type on the command line, for ``--type``. A room server is
#: ``room``, because a flag value with a space in it is a flag value that every caller
#: has to quote. The *output* keeps the full role in words
#: (:data:`~meshterm.core.models.NODE_TYPE_LABELS`), which is what the node is, and
#: ``room server`` is accepted here too so that a caller can pass back what it read.
_TYPE_TOKENS: dict[int, str] = {
    NODE_TYPE_CHAT: "companion",
    NODE_TYPE_REPEATER: "repeater",
    NODE_TYPE_ROOM: "room",
    NODE_TYPE_SENSOR: "sensor",
}

#: What ``--type`` accepts, including the two spellings of a room server.
_TYPE_CHOICES: tuple[str, ...] = (*sorted(set(_TYPE_TOKENS.values())), "room server")

#: The help of ``--type``, built one time. Typer reads a default at the moment that the
#: function is declared, so a call in the signature would run at import.
_TYPE_HELP = f"Take only these roles ({', '.join(_TYPE_CHOICES)}); repeatable"


def _type_token(node_type: int | None) -> str | None:
    """The ``--type`` token of an advert type, or ``None`` when the node never advertised one.

    A contact with no type matches no ``--type`` value. A filter narrows a destructive
    operation, so a node whose role MeshTerm never learned stays out of it. The protections
    read a missing type the other way (they give it the benefit of the doubt), and that is
    the same intention: when the type is unknown, do less.
    """
    return _TYPE_TOKENS.get(node_type) if node_type is not None else None


def _intersect(chosen: list[ScoredContact], allowed: list[ScoredContact]) -> list[ScoredContact]:
    """The contacts in ``chosen`` that ``allowed`` also holds, in the order of ``chosen``.

    The order is kept from ``chosen``, which is weakest first, so a second selector narrows
    the list without reordering it. The match is by public key, because the two lists come
    from the same ranking and a key is what identifies a node everywhere else.
    """
    keys = {(scored.contact.public_key or "").lower() for scored in allowed}
    return [s for s in chosen if (s.contact.public_key or "").lower() in keys]


def _sweep_exit(selected: int, outcome: SweepOutcome) -> int:
    """The exit status of one sweep: the report that a script reads first.

    Nothing selected is :data:`~meshterm.core.exitcodes.NO_RESULT`: the command ran, the
    limits held, and no contact was weak enough. That is not a failure, and a caller that
    sweeps on a schedule gets it most of the time. A selection that could not be removed at
    all is a device failure, because the removal is a local command to the companion. One
    that was partly removed is a success with a count: the document says which rows failed,
    and the caller can run the command again.
    """
    if not selected:
        return exitcodes.NO_RESULT
    if outcome.failed and not outcome.archived:
        return exitcodes.DEVICE
    return exitcodes.OK


def _sweep_message(selected: int, outcome: SweepOutcome, dry_run: bool) -> str | None:
    """The closing line for the person who typed the command. It goes to stderr.

    A redirect catches the answer on stdout, so this sentence does not get in the way of a
    script. Without it, somebody at a prompt who archived forty contacts saw a table and no
    acknowledgement at all.
    """
    if not selected:
        return "[muted]no contact matches those limits — nothing to archive[/muted]"
    plural = "" if selected == 1 else "s"
    if dry_run:
        return f"[warn]⚠[/warn] would archive [brand]{selected}[/brand] contact{plural}"
    if outcome.failed:
        return (
            f"[warn]archived [brand]{outcome.archived}[/brand] of {selected}; "
            f"{outcome.failed} could not be removed[/warn]"
        )
    return f"[ok]✓[/ok] archived [brand]{outcome.archived}[/brand] contact{plural}"


def _sweep_report(
    chosen: list[ScoredContact],
    outcome: SweepOutcome,
    *,
    dry_run: bool,
    kept: int,
    prefix_bytes: int = 0,
    place_of: Callable[[Contact], Place | None] | None = None,
) -> Report:
    """The answer of a sweep: the counts, then one record for each contact it took.

    The counts are a :class:`~meshterm.ui.report.Facts` block that prints nothing
    (:data:`~meshterm.ui.report.SILENT`). The plain face already has them, in the table that
    follows and in the sentence on stderr, and a key/value block above a table would say
    everything two times. A machine has no table to count, and a caller that stores what a
    nightly sweep did needs the numbers without parsing rows.

    Each record says whether the contact went, so one document answers the two questions
    that a caller has: what was selected, and what is still on the device. In a dry run,
    every record says ``no``, which is exactly what occurred.

    Args:
        chosen: The selected contacts, weakest first.
        outcome: What the write did.
        dry_run: Whether the run archived nothing on purpose.
        kept: How many contacts the device holds after the sweep.
        prefix_bytes: The path hash width of the device, for the ``hash`` of each node.
        place_of: Gives the stored place of a contact, or ``None``.

    Returns:
        The two blocks, counts first.
    """
    from ..ui import fields
    from ..ui.report import SILENT, Facts, Listing

    counts = Facts(
        key="sweep",
        fields=(
            fields.integer("selected", "selected"),
            fields.integer("archived", "archived"),
            fields.integer("failed", "failed"),
            fields.integer("kept", "kept"),
            fields.flag("dry_run", "dry run"),
        ),
        values={
            "selected": len(chosen),
            "archived": outcome.archived,
            "failed": outcome.failed,
            "kept": kept,
            "dry_run": dry_run,
        },
        shape=SILENT,
    )
    failed = set(outcome.failures)
    rows = []
    for scored in chosen:
        contact = scored.contact
        key = (contact.public_key or "").lower()
        rows.append(
            {
                "node": fields.NodeRef(
                    name=contact.name,
                    key=key or None,
                    hash=(key or contact.key_prefix.lower())[: prefix_bytes * 2] or None,
                    type=NODE_TYPE_LABELS.get(contact.node_type),
                    place=_place_label(place_of(contact)) if place_of else None,
                ),
                "heard_at": contact.last_seen,
                "packets": scored.signals.packets,
                "percentile": scored.percentile,
                "archived": not dry_run and key not in failed,
            }
        )
    listing = Listing(
        key="contacts",
        columns=(
            fields.node(
                "node",
                lanes=(
                    ("name", "NAME"),
                    ("type", "TYPE"),
                    ("place", "PLACE"),
                    ("key", "KEY"),
                ),
            ),
            fields.when("heard_at", "HEARD", absent="never"),
            fields.integer("packets", "PKTS"),
            fields.flag("archived", "ARCHIVED"),
            # The rank is the score's own reading of itself, so it repeats the order of the
            # rows and earns no column (the preview of the menu dropped the same lane for
            # the same reason). A caller that sets its own threshold needs the number, and
            # has no table to read an order from.
            fields.hidden("percentile"),
        ),
        rows=rows,
        # The evidence first, in the order of the preview of the menu, then what the sweep
        # did, then the key. The key is last and whole, so it goes off the right side with
        # no harm: a truncated key cannot go back into --to or --path.
        order=("NAME", "TYPE", "HEARD", "PKTS", "ARCHIVED", "PLACE", "KEY"),
    )
    return (counts, listing)


def _place_lookup(get: Callable[[str], Place | None]) -> Callable[[Contact], Place | None]:
    """Give the stored place of a contact, from a lookup by key (or key prefix)."""

    def place_of(contact: Contact) -> Place | None:
        return get((contact.public_key or contact.key_prefix).lower())

    return place_of


def _place_label(place: Place | None) -> str | None:
    """The full label of a place (``Villeray, Montréal``), or ``None`` for no place."""
    return (place.label or None) if place else None


def _listing(
    contacts: list[Contact],
    counts: dict[str, int],
    prefix_bytes: int,
    place_of: Callable[[Contact], Place | None] | None = None,
) -> Listing:
    """The contact list, stated one time for the two faces.

    ``TYPE`` is the advertised role of the node, in words. The menu draws a coloured glyph
    there, but a monochrome ``▲`` must have a legend, and the CLI has no legends.
    ``HEARD`` is a relative age, because the user opens this listing to ask "recently?".
    ``PLACE`` is the named area nearest the location of the node. It is just before ``KEY``.
    ``HASH`` is the token that ``--path`` and ``--to`` accept. Before, the user had to cut
    it out of ``KEY`` by hand. ``LOCATION`` is a fact that the model always had, but no
    column had space for it. ``KEY`` stays full and last. Thus it goes off the right side
    with no harm and is never cut: a caller cannot give a truncated key back to a command.

    Args:
        contacts: The contacts, already in the requested order.
        counts: The counts of overheard packets, keyed by node id (from the passive
            monitor).
        prefix_bytes: The path hash width of the device. Because of it, ``HASH`` is the
            token by which a forced path addresses this node, not a random part of the
            key.
        place_of: Gives the stored place of a contact, or ``None``. ``PLACE`` is the label
            of that place, and it is ``null`` in the document when there is none.

    Returns:
        The listing.
    """
    from ..ui import fields
    from ..ui.report import Listing
    from ..ui.widgets import contact_packets

    rows = []
    for contact in contacts:
        key = (contact.public_key or "").lower()
        place = place_of(contact) if place_of else None
        rows.append(
            {
                "node": fields.NodeRef(
                    name=contact.name,
                    key=key or None,
                    hash=(key or contact.key_prefix.lower())[: prefix_bytes * 2] or None,
                    type=NODE_TYPE_LABELS.get(contact.node_type),
                    place=_place_label(place),
                ),
                "heard_at": contact.last_seen,
                "packets": contact_packets(contact, counts),
                "position": (
                    fields.Position(contact.lat, contact.lon) if contact.has_location else None
                ),
            }
        )
    return Listing(
        key="contacts",
        columns=(
            fields.node(
                "node",
                lanes=(
                    ("name", "NAME"),
                    ("type", "TYPE"),
                    ("hash", "HASH"),
                    ("place", "PLACE"),
                    ("key", "KEY"),
                ),
            ),
            fields.when("heard_at", "HEARD", absent="never"),
            fields.integer("packets", "PKTS"),
            fields.position(),
        ),
        rows=rows,
        # The five lanes of the node are not together. What the user looks for (who, what,
        # how recently, how much) comes first, and the long fields go to the right. PLACE is
        # just before KEY, the same as in the menu.
        order=("NAME", "TYPE", "HEARD", "PKTS", "HASH", "LOCATION", "PLACE", "KEY"),
    )
