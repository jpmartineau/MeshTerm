# SPDX-License-Identifier: Apache-2.0
"""The Hash widths page: how many bytes of a key each node routes on.

Every MeshCore packet header declares a path-hash width, and the node that starts a packet
writes it from its own setting (refer to :mod:`~meshterm.services.hash_widths`). A mesh
must agree about that width, and this page is where the user reads the agreement:

* **All widths** is on top, as the histogram of the Clock drift page is: one step for each
  of the four widths that the two-bit field can hold, with the count of the nodes on it and
  a bar. The step of our own radio is named, so the page says where we sit before it says
  anything about anybody else. One glance answers *what does this mesh use*, which is the
  question that makes any single node right or wrong.
* **One section for each width**, in order, narrowest first. The heading says the width and
  how it compares to ours (``1 byte · narrower than us``), because the width alone is only
  a number. Enter opens the node page of a row.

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
from .marks import NARROW_HASH_MARK, SELF_MARK
from .menus import fit_cells, section_heading
from .theme import name_style
from .tui import Choice, Separator
from .tui.select import SelectScreen
from .widgets import DEFAULT_GLYPH, NODE_GLYPHS, _recency_style, age_seconds, format_age

if TYPE_CHECKING:
    from ..core.models import Contact

#: The widths that the field can hold. It is two bits, and the width is the value plus one
#: (refer to :data:`~meshterm.core.device_config._PATH_HASH_CHOICES`). The page lists each
#: one, also a width that no node uses: a step with no bar is the answer to "is anybody
#: still on one byte?", and an absent step is not.
WIDTHS: tuple[int, ...] = (1, 2, 3, 4)

#: The cells of the label lane of the histogram (``3 bytes · ours``).
_STEP_LABEL_W = 16

#: The cells of the width lane of a row and of its heard lane (``52w``). The lane holds the
#: byte count alone, under a ``BYTES`` header: the heading of the section already says the
#: width in words, and it pins to the top row while the section scrolls, so the row would
#: be repeating a landmark that is always in view. The cells go to the name instead.
_WIDTH_W = 5
_AGE_W = 5

#: The cells of the pointer column of a row, and of its type mark with its gap.
_POINTER_W = 2
_MARK_W = 2

#: The widest that a name lane gets. The filter measures a row at an unbounded width.
_NAME_MAX_W = 24

#: The smallest number of nodes from which the page judges our own width.
_OWN_WIDTH_MIN_NODES = 5

#: The share of the nodes that must be wider than ours before the page blames our radio.
_OWN_WIDTH_SHARE = 0.6

#: The footer hint. Enter opens the node page of the highlighted row.
_HINT = "↑↓ move · Enter open · type to filter · Esc back"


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


def width_words(width: int) -> str:
    """The width in words: ``1 byte``, ``3 bytes``."""
    return f"{width} byte{'s' if width != 1 else ''}"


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
        f"{NARROW_HASH_MARK} most nodes route on {width_words(most)} — "
        f"this radio is on {width_words(ours)}"
    )


def _name_w(row_width: int) -> int:
    """The width of the name lane, for a row of ``row_width`` cells (after the pointer)."""
    return max(4, min(_NAME_MAX_W, row_width - _MARK_W - 2 - _WIDTH_W - 2 - _AGE_W))


def _node_header(width: int) -> Text:
    """The header line of a list of nodes: ``NAME``, ``BYTES``, and ``HEARD``."""
    text = Text(" " * (_POINTER_W + _MARK_W), style="muted", no_wrap=True, overflow="ellipsis")
    text.append(fit_cells("NAME", _name_w(width - _POINTER_W)))
    text.append("  " + fit_cells("BYTES", _WIDTH_W, align="right"))
    text.append("  " + fit_cells("HEARD", _AGE_W, align="right"))
    return text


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


def _row_text(row: WidthRow, ours: int, width: int) -> Text:
    """One node: its type mark, its name in its hue, its width, and how long ago we heard it."""
    mark, mark_style = (
        SELF_MARK if row.you else NODE_GLYPHS.get(row.node_type, DEFAULT_GLYPH)
    )
    text = Text(no_wrap=True, overflow="ellipsis")
    text.append(f"{mark} ", style=mark_style)
    # A node that nothing names shows its id in the grey of an unknown node: a bare hash
    # that stands in for a name never takes a hue.
    hue = "you" if row.you else (name_style(row.name, row.key) if row.name else "node.unknown")
    text.append(fit_cells(row.label, _name_w(width)), style=hue)
    narrow = bool(ours) and row.width < ours
    text.append("  ")
    text.append(
        fit_cells(str(row.width), _WIDTH_W, align="right"),
        style="warn" if narrow else None,
    )
    secs = age_seconds(row.last_seen)
    age = "—" if row.you else format_age(secs)
    text.append(
        "  " + fit_cells(age, _AGE_W, align="right"),
        style="faint" if row.you else _recency_style(secs),
    )
    return text


def _by_name(rows: Sequence[WidthRow]) -> list[WidthRow]:
    """Our own node first in its group, then the others by name."""
    return sorted(rows, key=lambda row: (not row.you, row.label.casefold()))


def hash_widths_screen(rows: Sequence[WidthRow], *, ours: int) -> SelectScreen:
    """Build the Hash widths page from its rows.

    Args:
        rows: One row for each node whose width MeshTerm holds, our own node included.
        ours: The width of our own radio in bytes, 0 when it could not be read.

    Returns:
        The screen. It resolves with the :class:`~meshterm.core.models.Contact` of the
        chosen row.
    """
    narrow = sum(1 for row in rows if ours and not row.you and row.width < ours)
    title = f"Hash widths · {len(rows)} nodes"
    if ours:
        title += f" · {narrow} narrower than us"
    items: list = []
    note = own_width_note(rows, ours)
    if note is not None:
        items.append(Separator(note, style="warn"))

    counted = counts(rows)
    peak = max((count for _width, count in counted), default=0) or 1
    items.append(section_heading("All widths"))
    items.append(Separator(lambda _w: _histogram_header(peak)))
    for width, count in counted:
        items.append(Separator(lambda w, b=width, c=count: _bar_row(b, c, peak, ours, w)))

    if not rows:
        items.append(section_heading("Nodes"))
        items.append(
            Separator("no advert on record carries a width — nothing heard yet", style="muted")
        )
        return SelectScreen(title, items, footer_hint=_HINT)

    for width, count in counted:
        if not count:
            continue
        group = _by_name([row for row in rows if row.width == width])
        note_words = compare_words(width, ours)
        heading = width_words(width) + (f"  ·  {note_words}" if note_words else "")
        items.append(section_heading(heading))
        items.append(Separator(_node_header))
        items += [
            Choice(lambda w, r=row: _row_text(r, ours, w), row.contact) for row in group
        ]
    return SelectScreen(title, items, footer_hint=_HINT)
