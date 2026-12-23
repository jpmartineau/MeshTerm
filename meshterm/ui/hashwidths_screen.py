# SPDX-License-Identifier: Apache-2.0
"""The Hash widths page: how many bytes of a key each node routes on.

Every MeshCore packet header declares a path-hash width, and the node that starts a packet
writes it from its own setting (refer to :mod:`~meshterm.services.hash_widths`). A mesh
must agree about that width, and this page is where the user reads the agreement:

* **All widths** is on top, as the histogram of the Clock drift page is: one step for each
  width in use, with the count of the nodes on it and a bar. The step of our own radio is
  named, so the page says where we sit before it says anything about anybody else. One
  glance answers *what does this mesh use*, which is the question that makes any single
  node right or wrong.
* **One section for each width**, in order, narrowest first. The heading says the width and
  how it compares to ours (``1 byte · narrower than us``), because the width alone is only
  a number. Enter opens the node page of a row.

The sections are the landmarks, and the rows under them are the shared contact list
(:class:`~meshterm.ui.contactlist.ContactListScreen`): the same lanes, the same column
header with its sort cue, the same key lane at the end, and the same ←→ pan that cuts no
value. **Ctrl+←/→ sort inside each section** (JP, 2026-12-22), so a width that holds a
hundred nodes can be read by name or by how long ago we heard them, and the width that each
section is stays where the eye found it.

A node is on the page when MeshTerm holds an advert of it with a stored width. Only an
advert names its own originator, so no other class can put a node here. A node that we
never heard advertise is absent, and absent is not a fault.

When most nodes route on more bytes than our own radio, the odd node is ours. A note at the
top then says so, the same way that the Clock drift page blames the clock of this computer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from rich.text import Text

from .braillechart import meter
from .contactlist import (
    HASH_WIDTH_LANES,
    HASH_WIDTH_SORT_COLUMNS,
    HASH_WIDTH_SORT_OPENS_ASCENDING,
    YOU,
    ContactListScreen,
    ContactRow,
    ContactSection,
)
from .menus import fit_cells, section_heading
from .tui import Separator
from .widgets import ContactsSort, narrow_hash_mark, width_words

if TYPE_CHECKING:
    from ..core.models import Contact

#: The widths that the field can hold. It is two bits, and the width is the value plus one
#: (refer to :data:`~meshterm.core.device_config._PATH_HASH_CHOICES`). The histogram draws
#: a step for each of them up to the widest that something uses (refer to :func:`_steps`).
WIDTHS: tuple[int, ...] = (1, 2, 3, 4)

#: The cells of the label lane of the histogram (``3 bytes · ours``).
_STEP_LABEL_W = 16

#: The smallest number of nodes from which the page judges our own width.
_OWN_WIDTH_MIN_NODES = 5

#: The share of the nodes that must be wider than ours before the page blames our radio.
_OWN_WIDTH_SHARE = 0.6


@dataclass(frozen=True, slots=True)
class WidthRow:
    """One node on the Hash widths page.

    Attributes:
        width: How many bytes of a key the node routes on, from its newest advert.
        name: The name to show, or ``None`` when nothing names the node.
        key: The key (or key prefix) that gives the hue of the name, or ``None``.
        node_id: The stored node id (12 hex digits), which stands in for an absent name.
        node_type: The advert type of the node, if known.
        last_seen: When MeshTerm last heard the node, for the heard lane.
        contact: What Enter opens, or ``None`` when there is no page to open.
        you: Whether this is our own node. Our row wears the ``★`` and the white ``you``
            style, and it sits in the group of its width, because our width is what every
            other row on the page is measured against.
    """

    width: int
    name: str | None
    key: str | None
    node_id: str
    node_type: int | None = None
    last_seen: datetime | None = None
    contact: Contact | None = None
    you: bool = False

    @property
    def label(self) -> str:
        """The name to show, or the node id that stands in for it."""
        return self.name or self.node_id


def compare_words(width: int, ours: int) -> str:
    """How a width compares to our own, in words, or an empty string when ours is unknown.

    Args:
        width: The width of the group.
        ours: The width of our own radio, 0 when it could not be read.
    """
    if not ours:
        return ""
    if width < ours:
        return "narrower than us"
    if width > ours:
        return "wider than us"
    return "the same as us"


def counts(rows: Sequence[WidthRow]) -> list[tuple[int, int]]:
    """The number of nodes on each width of :data:`WIDTHS`, narrowest first."""
    return [(width, sum(1 for row in rows if row.width == width)) for width in WIDTHS]


def _steps(counted: Sequence[tuple[int, int]], ours: int) -> list[tuple[int, int]]:
    """The steps of the histogram: each width up to the widest that something uses.

    A step of zero is kept **under** that top, because it answers a question that the user
    came with. "Is anybody still on one byte?" is answered by ``1 byte  0``, and an absent
    step answers nothing. A step of zero **above** it answers no question: nobody has moved
    to four bytes yet, which the three steps under it already say, so the row is a line of
    the screen that states nothing. Our own width is always a step, even where no node
    carries it, because saying where we sit is one of the jobs of the page.

    Args:
        counted: The tally of each width of :data:`WIDTHS`, from :func:`counts`.
        ours: The width of our own radio, 0 when it could not be read.

    Returns:
        The steps to draw, narrowest first.
    """
    top = max([width for width, count in counted if count] + [ours, WIDTHS[0]])
    return [(width, count) for width, count in counted if width <= top]


def own_width_note(rows: Sequence[WidthRow], ours: int) -> str | None:
    """A note when most nodes route on more bytes than we do, so the odd node is ours.

    The page cannot know the convention of an area from a setting. It can see what the
    nodes around us do, and a clear majority above us is the mesh telling us to move.

    Args:
        rows: All the nodes on the page.
        ours: The width of our own radio, 0 when it could not be read.

    Returns:
        The note, or ``None`` when nothing says that our own width is behind.
    """
    others = [row.width for row in rows if not row.you]
    if not ours or len(others) < _OWN_WIDTH_MIN_NODES:
        return None
    wider = [width for width in others if width > ours]
    if len(wider) < _OWN_WIDTH_SHARE * len(others):
        return None
    most = max(set(wider), key=wider.count)
    return (
        f"{narrow_hash_mark()} most nodes route on {width_words(most)} — "
        f"this radio is on {width_words(ours)}"
    )


def _histogram_header(peak: int) -> Text:
    """The header line of the histogram: the step, and ``#`` over the counts."""
    text = Text(fit_cells("WIDTH", _STEP_LABEL_W), style="muted", no_wrap=True)
    text.append(" " + f"{'#':>{len(str(peak))}}")
    return text


def _bar_row(width: int, count: int, peak: int, ours: int, row_width: int) -> Text:
    """One line of the histogram: the width, the count, and the bar.

    The step of our own radio says ``· ours`` after the width, so the page states where we
    sit. A width under ours is a ``warn`` bar, and each other width is the ``ok`` green of
    the centre step of the Clock drift histogram.
    """
    count_w = len(str(peak))
    bar_w = max(1, row_width - _STEP_LABEL_W - 1 - count_w - 1)
    label = width_words(width) + ("  ·  ours" if ours and width == ours else "")
    text = Text(no_wrap=True, overflow="ellipsis")
    text.append(fit_cells(label, _STEP_LABEL_W), style="muted")
    text.append(" ")
    text.append(f"{count:>{count_w}}", style="muted" if count else "faint")
    text.append(" ")
    style = "warn" if ours and width < ours else "ok"
    text.append_text(meter(count / peak if count else None, bar_w, style=style))
    return text


def _contact_rows(rows: Sequence[WidthRow], ours: int) -> list[ContactRow]:
    """The rows of one width as the lane data of the shared contact list.

    A node that nothing names gives ``None`` for the name, so the list draws its muted
    ``unknown`` and leaves its key lane unlit: a bare hash that stands in for a name never
    takes a hue.

    The value of each row is the contact that Enter opens. Our own row takes
    :data:`~meshterm.ui.contactlist.YOU` instead, because there is no contact record for
    ourselves, and the page opens the node page of our node for it. A ``None`` there read
    as a cancel to the caller, and so the page closed on the row it opens highlighted
    (JP, 2026-12-23).

    Args:
        rows: The nodes of one section.
        ours: The width of our own radio, 0 when it could not be read.
    """
    return [
        ContactRow(
            value=YOU if row.you else row.contact,
            name=row.name,
            key=(row.key or row.node_id or "").lower().removeprefix("0x"),
            node_type=row.node_type,
            last_seen=row.last_seen,
            width=row.width,
            narrow=bool(ours) and not row.you and row.width < ours,
            you=row.you,
        )
        for row in rows
    ]


def hash_widths_screen(
    rows: Sequence[WidthRow], *, ours: int, sort: ContactsSort | None = None
) -> ContactListScreen:
    """Build the Hash widths page from its rows.

    Args:
        rows: One row for each node whose width MeshTerm holds, our own node included.
        ours: The width of our own radio in bytes, 0 when it could not be read.
        sort: The sort state to keep across the visit. ``None`` starts on ``NAME``, A→Z:
            the width is what the sections say, so the order inside one of them is a way to
            find a node and not a reading of its own.

    Returns:
        The screen. It resolves with the :class:`~meshterm.core.models.Contact` of the
        chosen row.
    """
    narrow = sum(1 for row in rows if ours and not row.you and row.width < ours)
    # The title says the one figure that asks for an answer, and not the total as well.
    # The borderless title bar of the PicoCalc is 53 cells, and it gives its tail to a long
    # title before it cuts one (refer to :func:`~meshterm.ui.tui.frame._title_bar`), so a
    # title of more than 35 cells there costs the ``Esc back`` that says how to leave. The
    # total is under the title in full, as the heights of the histogram.
    title = "Hash widths"
    title += f" · {narrow} narrower than us" if ours else f" · {len(rows)} nodes"
    lead: list = []
    note = own_width_note(rows, ours)
    if note is not None:
        lead.append(Separator(note, style="warn"))

    # The histogram is on top: the shape of all the widths, before the lists of single
    # nodes. It is a lead block, so it sits above the column header of the table.
    counted = counts(rows)
    steps = _steps(counted, ours)
    peak = max((count for _width, count in steps), default=0) or 1
    lead.append(section_heading("All widths"))
    lead.append(Separator(lambda _w: _histogram_header(peak)))
    for width, count in steps:
        lead.append(Separator(lambda w, b=width, c=count: _bar_row(b, c, peak, ours, w)))

    sections = []
    if not rows:
        sections.append(
            ContactSection(
                heading="Nodes",
                empty="no advert on record carries a width — nothing heard yet",
            )
        )
    for width, count in counted:
        if not count:
            continue
        note_words = compare_words(width, ours)
        sections.append(
            ContactSection(
                heading=width_words(width) + (f"  ·  {note_words}" if note_words else ""),
                rows=_contact_rows([r for r in rows if r.width == width], ours),
            )
        )
    return ContactListScreen(
        title,
        sections=sections,
        prefix_bytes=ours or 1,
        sort=sort
        or ContactsSort.from_name("name", HASH_WIDTH_SORT_COLUMNS, HASH_WIDTH_SORT_OPENS_ASCENDING),
        lead=lead,
        lanes=HASH_WIDTH_LANES,
        pan=True,
    )
