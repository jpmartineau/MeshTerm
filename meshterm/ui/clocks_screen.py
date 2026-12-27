# SPDX-License-Identifier: Apache-2.0
"""The Clock drift page: how far the clock of each node is from ours.

The page reads the clock samples of the last ``clock_report_days`` (refer to
:mod:`~meshterm.services.clock_offsets`) and shows them in these sections:

* **All clocks** is on top (JP, 2026-11-03): a histogram of the offsets, in log steps on
  two sides. The clocks behind ours are at the top, the clocks in sync in the centre, and
  the clocks ahead at the bottom (JP, 2026-11-02). A clock can be wrong by seconds or by
  years, so one linear axis cannot show the two. The centre row is as wide as the
  ``clock_tolerance_s`` preference. Each bar is a
  :func:`~meshterm.ui.braillechart.meter`, the only bar of the app.
* **Managed nodes** (the nodes whose admin password MeshTerm stores) are the first list,
  each one always, also when its clock is correct, because these are the clocks that the
  user can set (JP, 2026-11-03). A managed node with no sample in the window shows its
  newest offset from all the history, or ``no sample``. A repeater sends no message, so
  its adverts are its only samples, and a new install has none yet.
  When a managed node is a repeater or a room server, the section ends on ``Sync their
  clocks…``, whatever the offsets: one confirm, then each clock in turn, with the transmit
  cooldown between the nodes (refer to :func:`~meshterm.ui.repeater_admin.sync_clocks`).
* **Out of sync**: each other node past the tolerance, the largest offset first. Enter
  opens the node page.
* **Senders with no key**: the channel senders whose name resolves to no single key. Their
  samples count in the histogram, and their names are page text in the grey of an unknown
  node. There is no node page to open for a name.
* **Adverts refused**, last (JP, 2026-11-03): the contacts whose adverts the device drops,
  because their clocks were once ahead (refer to
  :attr:`~meshterm.core.models.Contact.adverts_refused_until`), with the date until which
  it drops them. The node page of each one has the repair.

The three lists of nodes are the shared contact list
(:class:`~meshterm.ui.contactlist.ContactListScreen`): the same lanes, one column header
pinned at the top of the page, the key lane at the end, and the ←→ pan that cuts no value.
**Ctrl+←/→ sort inside each section** (JP, 2026-12-22): the sections are the landmarks of
the page, and the columns are how the user reads one of them. ``Adverts refused`` keeps a
table of its own, because its ``UNTIL`` is a date in the future and no other row has one.

When most clocks are off in the same direction, the fault is probably ours. A note at the
top then says that the clock of this computer can be wrong.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.text import Text

from ..core.models import NODE_TYPE_REPEATER, NODE_TYPE_ROOM
from ..services.clock_offsets import ClockOffset
from .braillechart import meter
from .contactlist import (
    CLOCK_LANES,
    CLOCK_SORT_COLUMNS,
    CLOCK_SORT_OPENS_ASCENDING,
    ContactListScreen,
    ContactRow,
    ContactSection,
)
from .menus import fit_cells, marked_label, section_heading
from .theme import name_style
from .tui import Choice, Separator
from .widgets import (
    ContactsSort,
    format_age,
    format_offset,
    node_glyph,
)

if TYPE_CHECKING:
    from ..core.models import Contact

#: The edges of the histogram steps past the tolerance, in seconds: an hour, a day, a year.
#: An edge at or under the tolerance is dropped, so a large tolerance gives fewer steps.
_EDGES_S = (3600, 86400, 365 * 86400)

#: The cells of the label lane of the histogram (``1d-1y behind``).
_BUCKET_LABEL_W = 14

#: The cells of the offset lane and the age lane of the ``Adverts refused`` table, which
#: draws its own lanes (refer to :func:`_refused_header`). Each list of nodes draws the
#: lanes of the shared contact list instead (:data:`~meshterm.ui.contactlist.CLOCK_LANES`),
#: and these two values keep the ``UNTIL`` column over the same cells as its ``OFFSET`` and
#: ``HEARD`` columns.
_OFFSET_W = 15
_AGE_W = 4

#: The cells of the pointer column of a row, and of its type mark with its gap.
_POINTER_W = 2
_MARK_W = 2

#: The widest that a name lane gets. The filter measures a row at an unbounded width.
_NAME_MAX_W = 24

#: The smallest number of keyed nodes from which the page judges our own clock.
_OWN_CLOCK_MIN_NODES = 5

#: The share of the keyed nodes that must be off in one direction to blame our clock.
_OWN_CLOCK_SHARE = 0.6

#: The value of the bulk ``Sync their clocks…`` row of the Managed nodes section. Each
#: other row resolves with its contact.
SYNC_ALL = "sync-all"


@dataclass(frozen=True, slots=True)
class ClockRow:
    """One sender on the Clock drift page.

    Attributes:
        offset: Its clock offset (refer to :class:`~meshterm.services.clock_offsets.ClockOffset`),
            or ``None`` for a managed node that never sent a sample.
        name: The name to show, or ``None`` when nothing names the node.
        key: The key (or key prefix) that gives the hue of the name, or ``None``.
        node_type: The advert type of the node, if known.
        managed: Whether MeshTerm stores the admin password of the node.
        contact: What Enter opens, or ``None`` for a sender with no key.
        current: Whether the offset comes from a sample in the window. Only these count in
            the histogram and in the title. A managed node with no recent sample shows an
            older offset, which is not current.
    """

    offset: ClockOffset | None
    name: str | None
    key: str | None
    node_type: int | None
    managed: bool
    contact: Contact | None
    current: bool = True

    @property
    def label(self) -> str:
        """The name to show, or the id that stands in for it."""
        if self.name:
            return self.name
        return self.offset.who if self.offset is not None else "unknown"

    def out_of_sync(self, tolerance_s: float) -> bool:
        """Whether the clock is past the tolerance. A node with no offset is not."""
        return self.offset is not None and self.offset.out_of_sync(tolerance_s)


@dataclass(frozen=True, slots=True)
class Bucket:
    """One step of the histogram.

    Attributes:
        label: The words of the step (``1h-1d behind``, ``in sync ≤5m``).
        low: The smallest offset in the step, in seconds (``None`` for no limit).
        high: The largest offset in the step, in seconds (``None`` for no limit).
        in_sync: Whether this is the centre step.
    """

    label: str
    low: float | None
    high: float | None
    in_sync: bool = False

    def holds(self, offset_s: float) -> bool:
        """Whether ``offset_s`` falls in this step. A step includes its edge farthest from zero."""
        if self.in_sync:
            assert self.low is not None and self.high is not None
            return self.low <= offset_s <= self.high
        if offset_s < 0:
            return (self.low is None or offset_s >= self.low) and (
                self.high is None or offset_s < self.high
            )
        return (self.low is None or offset_s > self.low) and (
            self.high is None or offset_s <= self.high
        )


def _span(seconds: float) -> str:
    """A step edge in the compact age form, with years: ``5m``, ``1h``, ``1d``, ``1y``."""
    return "1y" if seconds >= 365 * 86400 else format_age(seconds)


def buckets(tolerance_s: float) -> list[Bucket]:
    """The steps of the histogram, the clocks most behind first.

    Args:
        tolerance_s: The ``clock_tolerance_s`` preference: the half width of the centre.

    Returns:
        The steps, from the farthest behind, through "in sync", to the farthest ahead.
    """
    edges = [float(tolerance_s)] + [float(e) for e in _EDGES_S if e > tolerance_s]
    ahead: list[Bucket] = []
    for low, high in zip(edges, [*edges[1:], None], strict=True):
        # A plain hyphen, not an en dash: the console font of the PicoCalc has no en dash.
        words = f"{_span(low)}-{_span(high)}" if high is not None else f"> {_span(low)}"
        ahead.append(Bucket(f"{words} ahead", low, high))
    behind = [
        Bucket(
            b.label.replace("ahead", "behind"),
            -b.high if b.high is not None else None,
            -b.low if b.low is not None else None,
        )
        for b in reversed(ahead)
    ]
    # ``≤`` and not ``±``: the console font of the PicoCalc has no ``±``, and its fold to
    # ``?`` would read as the mark of a corrected time.
    centre = Bucket(f"in sync ≤{_span(tolerance_s)}", -tolerance_s, tolerance_s, in_sync=True)
    return [*behind, centre, *ahead]


def _current(rows: Sequence[ClockRow]) -> list[ClockRow]:
    """The rows whose offset comes from a sample in the window."""
    return [r for r in rows if r.current and r.offset is not None]


def histogram(rows: Sequence[ClockRow], tolerance_s: float) -> list[tuple[Bucket, int]]:
    """Count the senders with a current offset in each step of :func:`buckets`."""
    steps = buckets(tolerance_s)
    counts = [0] * len(steps)
    for row in _current(rows):
        assert row.offset is not None
        for i, step in enumerate(steps):
            if step.holds(row.offset.offset_s):
                counts[i] += 1
                break
    return list(zip(steps, counts, strict=True))


def own_clock_note(rows: Sequence[ClockRow], tolerance_s: float) -> str | None:
    """A note when most clocks are off in one direction, so that the fault is probably ours.

    Args:
        rows: All the senders on the page.
        tolerance_s: The ``clock_tolerance_s`` preference.

    Returns:
        The note, or ``None`` when the clocks do not agree against ours.
    """
    keyed = [r.offset.offset_s for r in _current(rows) if r.offset and r.offset.keyed]
    if len(keyed) < _OWN_CLOCK_MIN_NODES:
        return None
    median = statistics.median(keyed)
    if abs(median) <= tolerance_s:
        return None
    same_way = sum(1 for o in keyed if abs(o) > tolerance_s and (o > 0) == (median > 0))
    if same_way < _OWN_CLOCK_SHARE * len(keyed):
        return None
    direction = "ahead of" if median > 0 else "behind"
    size = format_offset(median).rsplit(" ", 1)[0]
    return f"⚠ most clocks are {size} {direction} this computer — its own clock may be wrong"


def _name_w(row_width: int) -> int:
    """The width of the name lane, for a row of ``row_width`` cells (after the pointer)."""
    return max(4, min(_NAME_MAX_W, row_width - _MARK_W - 2 - _OFFSET_W - 2 - _AGE_W))


def _histogram_header(peak: int) -> Text:
    """The header line of the histogram: the step, and ``#`` over the counts."""
    text = Text(fit_cells("OFFSET", _BUCKET_LABEL_W), style="muted", no_wrap=True)
    text.append(" " + f"{'#':>{len(str(peak))}}")
    return text


def _bar_row(step: Bucket, count: int, peak: int, width: int) -> Text:
    """One line of the histogram: the label, the count, and the bar.

    The count is between the label and the bar, in a lane as wide as the largest count.
    Thus each count is next to its label, also when its bar is short or absent.
    """
    count_w = len(str(peak))
    bar_w = max(1, width - _BUCKET_LABEL_W - 1 - count_w - 1)
    text = Text(no_wrap=True, overflow="ellipsis")
    text.append(fit_cells(step.label, _BUCKET_LABEL_W), style="muted")
    text.append(" ")
    text.append(f"{count:>{count_w}}", style="muted" if count else "faint")
    text.append(" ")
    style = "ok" if step.in_sync else "warn"
    text.append_text(meter(count / peak if count else None, bar_w, style=style))
    return text


def _refused_header(width: int) -> Text:
    """The header line of the refused adverts: ``NAME`` and ``UNTIL``."""
    text = Text(" " * (_POINTER_W + _MARK_W), style="muted", no_wrap=True, overflow="ellipsis")
    text.append(fit_cells("NAME", _name_w(width - _POINTER_W)))
    text.append("  " + fit_cells("UNTIL", _OFFSET_W + 2 + _AGE_W, align="right"))
    return text


def _refused_text(row: ClockRow, width: int) -> Text:
    """One contact whose adverts the device refuses: its name, and the date in warn."""
    assert row.contact is not None and row.contact.adverts_refused_until is not None
    glyph, glyph_style = node_glyph(row.node_type)
    text = Text(no_wrap=True, overflow="ellipsis")
    text.append(f"{glyph} ", style=glyph_style)
    hue = name_style(row.name, row.key) if row.name else "node.unknown"
    text.append(fit_cells(row.label, _name_w(width)), style=hue)
    until = f"{row.contact.adverts_refused_until.astimezone():%Y-%m-%d}"
    text.append("  " + fit_cells(until, _OFFSET_W + 2 + _AGE_W, align="right"), style="warn")
    return text


def _by_size(rows: Sequence[ClockRow]) -> list[ClockRow]:
    """The largest offset first, then the nodes with no offset, by name."""
    return sorted(
        rows,
        key=lambda r: (r.offset is None, -abs(r.offset.offset_s) if r.offset else 0, r.label),
    )


def _contact_rows(rows: Sequence[ClockRow], tolerance_s: float) -> list[ContactRow]:
    """The rows of one section as the lane data of the shared contact list.

    A node that nothing names gives ``None`` for the name, so the list draws its muted
    ``unknown`` and leaves its key lane unlit: a bare id that stands in for a name never
    takes a hue. The ``off_sync`` flag is what puts the offset in amber, and it is the same
    answer that the title of the page counts.

    Args:
        rows: The senders of one section.
        tolerance_s: The ``clock_tolerance_s`` preference.
    """
    return [
        ContactRow(
            value=row.contact if row.contact is not None else row.label,
            name=row.name,
            key=(row.key or "").lower().removeprefix("0x"),
            node_type=row.node_type,
            last_seen=row.offset.last_at if row.offset is not None else None,
            offset_s=row.offset.offset_s if row.offset is not None else None,
            off_sync=row.out_of_sync(tolerance_s),
            managed=row.managed,
            unknown=not row.key,
        )
        for row in rows
    ]


def clock_drift_screen(
    rows: Sequence[ClockRow],
    *,
    tolerance_s: float,
    prefix_bytes: int = 1,
    sort: ContactsSort | None = None,
) -> ContactListScreen:
    """Build the Clock drift page from its rows.

    Args:
        rows: Each sender with a clock sample in the window, keyed or not, and each managed
            node.
        tolerance_s: The ``clock_tolerance_s`` preference.
        prefix_bytes: The width of the hash in bytes, to light at the start of each key.
        sort: The sort state to keep across the visit. ``None`` starts on ``OFFSET``, the
            worst clock first, which is the order that the page had before it could be
            sorted.

    Returns:
        The screen. It resolves with the :class:`~meshterm.core.models.Contact` of the
        chosen row.
    """
    current = _current(rows)
    off = [r for r in current if r.out_of_sync(tolerance_s)]
    # The title says the one figure that asks for an answer, and leaves the total to the
    # histogram under it, as the Hash widths page does. The borderless title bar of the
    # PicoCalc is 53 cells, and it gives its tail away before it cuts a title (refer to
    # :func:`~meshterm.ui.tui.frame._title_bar`). With the total in it, the title of a real
    # mesh (``144 nodes · 35 out of sync``) left only ``Esc`` of the ``Esc back`` that says
    # how to leave.
    title = f"Clock drift · {len(off)} out of sync"
    lead: list = []
    note = own_clock_note(rows, tolerance_s)
    if note is not None:
        lead.append(Separator(note, style="warn"))

    # The histogram is on top: the shape of all the clocks, before the lists of single
    # nodes (JP, 2026-11-03). It is a lead block, so it sits above the column header.
    counted = histogram(rows, tolerance_s)
    peak = max((count for _step, count in counted), default=0) or 1
    lead.append(section_heading("All clocks"))
    lead.append(Separator(lambda _w: _histogram_header(peak)))
    for step, count in counted:
        lead.append(Separator(lambda w, s=step, c=count: _bar_row(s, c, peak, w)))

    sections: list[ContactSection] = []
    managed = [r for r in rows if r.managed and r.contact is not None]
    if managed:
        # The bulk action ends the section, as the maintenance rows end the Contacts list.
        # It shows for each page with a managed repeater or room server, whatever the
        # offsets, because an offset can be old. A blank seam goes on each side of it: it is
        # a list of its own, with its own icon column, and the heading that follows adds no
        # second blank line under a blank one.
        extra: list = []
        due = clocks_to_sync(rows)
        if due:
            label = marked_label("🕒", "Sync their clocks…", "")
            label.append(f"  ·  {len(due)} {'node' if len(due) == 1 else 'nodes'}", "muted")
            extra = [
                Separator(" "),
                Choice(title=label, value=SYNC_ALL, always_shown=True),
                Separator(" "),
            ]
        sections.append(
            ContactSection(
                heading="Managed nodes",
                rows=_contact_rows(managed, tolerance_s),
                extra=extra,
            )
        )

    others = [r for r in off if not r.managed and r.contact is not None]
    sections.append(
        ContactSection(
            heading="Out of sync",
            rows=_contact_rows(others, tolerance_s),
            empty="no other clock is out of sync",
        )
    )

    nameless = [r for r in off if r.offset is not None and not r.offset.keyed]
    if nameless:
        # A name is not a node, so there is no node page to open. The rows draw in the same
        # lanes as every other row, and the highlight goes past them.
        sections.append(
            ContactSection(
                heading="Senders with no key",
                rows=_contact_rows(nameless, tolerance_s),
                selectable=False,
            )
        )

    # The contacts whose adverts the device refuses, because their clocks were once ahead
    # (refer to Contact.adverts_refused_until). Their node page has the repair. Last on the
    # page (JP, 2026-11-03): a rare state of the device, not a reading of the clocks. It
    # keeps a table of its own, because its UNTIL is a date in the future: the recency heat
    # of the shared lanes measures the past, and no other row on the page has such a value.
    tail: list = []
    refused = sorted(
        (r for r in rows if r.contact is not None and r.contact.adverts_refused_until),
        key=lambda r: r.label.casefold(),
    )
    if refused:
        tail.append(section_heading("Adverts refused"))
        tail.append(Separator(_refused_header))
        tail += [Choice(lambda w, r=r: _refused_text(r, w), r.contact) for r in refused]
    return ContactListScreen(
        title,
        sections=sections,
        prefix_bytes=max(1, prefix_bytes),
        sort=sort
        or ContactsSort.from_name("offset", CLOCK_SORT_COLUMNS, CLOCK_SORT_OPENS_ASCENDING),
        lead=lead,
        tail=tail,
        lanes=CLOCK_LANES,
        pan=True,
    )


def clocks_to_sync(rows: Sequence[ClockRow]) -> list[Contact]:
    """The managed nodes whose clocks the bulk ``Sync their clocks…`` sets.

    Each managed repeater and room server, whatever its offset (JP, 2026-11-03): only these
    have the ``clock sync`` command. An offset that looks correct can be old. A repeater
    with no battery and no clock source starts again from its build date at each power
    cycle, and the page knows only when its next advert arrives.

    Args:
        rows: The rows of the page.

    Returns:
        The contacts, in the order of the page.
    """
    return [
        r.contact
        for r in _by_size(rows)
        if r.managed
        and r.contact is not None
        and r.node_type in (NODE_TYPE_REPEATER, NODE_TYPE_ROOM)
    ]
