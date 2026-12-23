# SPDX-License-Identifier: Apache-2.0
"""The shared contact list: one lane layout, with sort and filter, for each screen of contacts.

We took this module from the subject picker of the Time Machine, so that the app has exactly
one way to draw "a full-screen list of contacts". It draws aligned lanes under a column
header that shows the sort, with our node pinned first. The Ctrl+arrow keys change the sort,
so the plain arrow keys stay with the highlight, and the letters stay with type-to-filter.
The name lane has the width of its content. Thus the columns stay at the left, and the key
lane uses the width of the terminal that remains.

The Contacts screen, the Time Machine picker, the Archived list, and the courier recipient
list all build on :class:`ContactListScreen`. Each one gives its rows as :class:`ContactRow`
values, from any source (the stored history of *discovered* contacts, the table of *added*
contacts on the device, the contacts that a sweep archived). Thus the lists render, sort,
and move in the same way, but they do not share a data source.

**The name and the key are fixed. All the lanes between them are a lane set.** Each list
starts with the name and ends with the key. These two lanes are what a contact *is*, and the
flexible widths are built around them. Each list declares the middle lanes that it wants as
a tuple of :class:`ContactLane` (:data:`DEFAULT_LANES` for ``NAME · HEARD · PKTS · KEY``,
:data:`TRACE_LANES` for the extra ``TRACED`` of the Trace picker, :data:`ARCHIVED_LANES` for
the ``PLACE`` and ``ARCHIVED`` of the Archived list, :data:`LOCKED_LANES` for the ``LOCKED``
and ``COVERED`` of the Locked list).

A lane has its own sort ring id, header label, width, and the way to read its value from a
row. Thus to add a lane is a declaration, not a branch: the header, the row builder, the
sort metric, and the calculation of the lane widths all read the same tuple. The tuple
replaces a ``show_traced`` flag. That flag had already caused three of those four places to
say "and if it's the trace picker…".

**A list can show every value in full.** The Contacts list and the Archived list pass
``pan=True``. Their lanes then have the width of their content: the longest name, the
longest place, and the full key. No value is cut to fit the terminal. A row that is wider
than the terminal pans: ←→ slide the column header and all the rows by one shared shift,
with the mark column and the name held still (refer to
:attr:`~meshterm.ui.tui.select.Choice.pans`). The other lists keep the lanes that fit the
terminal. The Trace picker floats as a dialog, and the width of a dialog comes from the
width of its rows. The neighbour table of a repeater has one lane only of an unknown
width, and that lane is the key.

**A list with the** ``PLACE`` **lane reads its places from the place service.** The caller
gives the service (``places``), and the list fills the place of each row from the key of
the row. The service counts its changes. When a place arrives while the list is open, the
next paint fills the rows again, and the highlight, the sort, the filter, and the pan stay.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from rich.cells import cell_len
from rich.text import Text

from .marks import (
    LOCK_ICON,
    MANAGED_ICON,
    MUTED_ICON,
    SELF_MARK,
    UNKNOWN_MARK,
)
from .menus import fit_cells, section_heading
from .theme import glyph, name_style, snr_style
from .tui.select import Choice, SelectScreen, Separator
from .widgets import (
    ContactsSort,
    _recency_style,
    age_seconds,
    format_age,
    format_offset,
    highlighted_hash,
    narrow_hash_mark,
    narrow_hash_note,
    node_glyph,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..services.places import PlaceService

#: The minimum width of the name lane (on a very narrow terminal), so that the ``NAME``
#: label of the header and its sort triangle always have space.
_NAME_MIN = 6

#: The minimum width of the key lane in cells: three leading bytes and an ellipsis, which is
#: still a recognizable prefix on a very narrow terminal. In other cases, the lane expands to
#: fill the width that the name lane (sized to its content) leaves. Thus a longer key (the
#: 64-hex key of our node, or a full key resolved from a contact) shows as many full bytes as
#: fit, with an ellipsis after them (refer to :func:`~meshterm.ui.widgets.highlighted_hash`).
_HASH_MIN = 8

#: The number of cells between two lanes that are next to each other. The header draws the
#: sort triangle in the trailing gap of a column. This gap is wide enough that the triangle
#: has a clear space on each side and never touches the label of the next column. A gap of
#: 2 cells (only the triangle and its one leading space) let the arrow touch the text after
#: it. The header and the value lanes both use this gap, so the two stay aligned.
_GAP = 3
_GAP_S = " " * _GAP

#: All the parts of a row other than the name lane, the key lane, and the middle lanes: the
#: select pointer (2), the type glyph and its space (2), and the gap before the key. Each
#: declared :class:`ContactLane` adds its own width and gap to this (refer to
#: :meth:`ContactListScreen._lane_widths`). The name lane has the width of its content, and
#: the key lane gets the width that remains.
_LEAD = 2 + 2 + _GAP


@dataclass(frozen=True)
class ContactLane:
    """One of the fixed lanes drawn between the name and the key of a row.

    A lane is a *declaration*, not a branch. It names the column of the sort ring that it
    belongs to, the header label above it, its width in cells, and how to read its value
    from a :class:`ContactRow`. The header builder, the row builder, the sort metric, and
    the calculation of the lane widths all read the same tuple. Thus you add a new lane in
    one place.

    Attributes:
        column: The sort ring id under which this lane sorts (refer to
            :data:`SORT_COLUMNS`).
        label: The header label. It is never wider than :attr:`width`. If it is wider, the
            header goes past the value lane under it and moves each column after it.
        width: The field width of the lane in cells. The values align to the right in it.
        field: The :class:`ContactRow` attribute that holds the value of the lane.
        kind: ``"age"`` for a datetime drawn as a relative age in the colour of the
            recency heat, ``"count"`` for an integer count drawn muted (a faint ``—``
            when ``None``), ``"snr"`` for a signal reading drawn in the SNR scale of the
            app (a muted ``—`` when ``None``), ``"offset"`` for a clock offset in
            seconds drawn in words (``11h 59m behind``), or ``"text"`` for a string drawn
            on the left (a faint ``—`` when ``None``). A ``text`` lane has no fixed
            width: the list sizes it to its widest value (refer to :func:`_sized`), and
            :attr:`width` is the minimum.
        absent: What an ``age`` or an ``offset`` lane draws when it has no value.
            ``"never"`` is the usual word, and it is a *fact*: MeshTerm never heard the
            node. A lane whose source can leave the value out without that meaning says so
            in its own words. :data:`NEIGHBOUR_HEARD_LANE` draws ``"—"``, because the
            remote node hears the neighbour and did not say when, and :data:`OFFSET_LANE`
            draws ``"no sample"``, because the node never sent a time to compare.
        flag: The name of a boolean :class:`ContactRow` attribute that puts the value of
            the lane in the ``warn`` style. It is for a lane whose number alone cannot
            say whether it is a fault: a hash width is wrong only against *our* width,
            and a clock offset only against the tolerance. The row carries the answer,
            which the page already worked out for its marks, and the lane reads it. An
            empty name leaves each value in the usual style of its kind.
        self_value: Whether **our own node** has a real value in this lane. The row of our
            node draws a faint ``—`` in each middle lane by default, because MeshTerm
            never hears, traces, or archives its own radio (refer to :func:`_you_lane`). A
            lane that asks something else does have an answer for us: where we are
            (``PLACE``), how many bytes of a key we route on (``BYTES``). It is a
            declaration and not a branch, so a new such lane is one word here.
    """

    column: str
    label: str
    width: int
    field: str
    kind: str = "age"
    absent: str = "never"
    flag: str = ""
    self_value: bool = False


#: How long ago MeshTerm last heard the node: the lane that each list of *live* contacts has.
HEARD_LANE = ContactLane("heard", "HEARD", 5, "last_seen")

#: The number of transmissions from the node that MeshTerm heard.
PKTS_LANE = ContactLane("packets", "PKTS", 5, "count", kind="count")

#: How long ago the node was last traced: the extra lane of the Trace-target picker.
TRACED_LANE = ContactLane("traced", "TRACED", 6, "last_traced")

#: How long ago the contact was archived and removed from the device: the last lane of the
#: Archived list. It is drawn exactly as ``HEARD`` is, with the recency heat. It is the same
#: question (how long ago did this occur) about a different event. A visual language of its
#: own is a second grammar that the user must learn, with no benefit.
ARCHIVED_LANE = ContactLane("archived", "ARCHIVED", 8, "archived_at")

#: The place of the node: the named area nearest its location (refer to
#: :class:`~meshterm.core.places.Place`). It is text, so the list sizes it to its widest value.
#: On the Contacts screen it is the last lane, so it is immediately before the key. On the
#: Archived list it is the first lane, after the name (JP, 2026-11-03).
PLACE_LANE = ContactLane("place", "PLACE", 5, "place", kind="text", self_value=True)

#: The signal-to-noise ratio that a **remote** node measured when it received from this
#: one: the first lane of the neighbour table of a repeater. It is not our own reading, and
#: the title of that dialog names the node whose reading it is.
SNR_LANE = ContactLane("snr", "SNR", 5, "snr", kind="snr")

#: How long ago a **remote** node last heard this one: the second lane of its neighbour
#: table. It is drawn exactly as ``HEARD`` is, with the recency heat, because it is the same
#: question (how long ago did this node receive from that one) asked at the other end of the
#: link. A node that gave no age for an entry shows ``—``, which is not ``never``: it hears
#: the neighbour, and it did not say when.
NEIGHBOUR_HEARD_LANE = ContactLane("heard", "HEARD", 5, "heard_by_node", absent="—")

#: How long ago the user locked the node: the lane of the Locked list. It is drawn exactly
#: as ``HEARD`` is, with the recency heat, because it is the same question (how long ago did
#: this occur) about a different event. It draws ``—`` and not ``never`` where it has no
#: time: a lock that MeshTerm made before it stored the time is still a lock, and ``never``
#: would say that the node was never locked (refer to
#: :meth:`~meshterm.core.contact_store.ContactStore.locks`).
LOCKED_LANE = ContactLane("locked", "LOCKED", 6, "locked_at", absent="—")

#: Which other rule already keeps the contact, so that the lock adds nothing to it (refer to
#: :func:`~meshterm.core.contact_score.covering_protection`). It is text, so the list sizes it
#: to its widest value. A faint ``—`` is the usual answer, and it is the answer that means
#: *this lock is the only thing holding the contact*.
COVERED_LANE = ContactLane("covered", "COVERED", 7, "covered_by", kind="text")

#: How many bytes of a key the node routes on (refer to
#: :mod:`~meshterm.services.hash_widths`): the first lane of the Hash widths page. It is a
#: count, so a narrow node and a wide one are one keystroke apart. The ``narrow`` flag puts
#: a width under our own in ``warn``, the same amber as the ``⚠`` mark of the row.
WIDTH_LANE = ContactLane("width", "BYTES", 5, "width", kind="count", flag="narrow", self_value=True)

#: How far the clock of the node is from ours, in seconds: the first lane of the Clock drift
#: page. It is drawn in words (``11h 59m behind``), and it sorts on the *size* of the
#: offset, so the worst clock is one keystroke away in either direction. The ``off_sync``
#: flag puts an offset past the tolerance in ``warn``.
OFFSET_LANE = ContactLane(
    "offset", "OFFSET", 15, "offset_s", kind="offset", flag="off_sync", absent="no sample"
)

#: How long ago MeshTerm last heard a *time* from the node: the age of its newest clock
#: sample, on the Clock drift page. It draws ``—`` and not ``never`` where there is none,
#: because a managed node with no sample is a node that MeshTerm heard and that never sent
#: a time. ``never`` there would be a claim about the node that is not true.
SAMPLE_HEARD_LANE = ContactLane("heard", "HEARD", 5, "last_seen", absent="—")

#: The middle lanes of the usual contact list: ``NAME · HEARD · PKTS · KEY``.
DEFAULT_LANES: tuple[ContactLane, ...] = (HEARD_LANE, PKTS_LANE)

#: The middle lanes of the Contacts screen: ``NAME · HEARD · PKTS · PLACE · KEY``.
CONTACTS_LANES: tuple[ContactLane, ...] = (HEARD_LANE, PKTS_LANE, PLACE_LANE)

#: The middle lanes of the Trace-target picker, which puts ``TRACED`` before the usual two.
TRACE_LANES: tuple[ContactLane, ...] = (TRACED_LANE, HEARD_LANE, PKTS_LANE)

#: The middle lanes of the neighbour table of a repeater: ``NAME · SNR · HEARD · KEY``.
#: Both middle lanes are the readings of the *remote* node, so there is no ``PKTS`` lane:
#: our own packet count would be the one number on the row that is not its measurement.
NEIGHBOUR_LANES: tuple[ContactLane, ...] = (SNR_LANE, NEIGHBOUR_HEARD_LANE)

#: How long ago MeshTerm last heard the node, on the Muted list. It draws ``—`` and not
#: ``never`` where it has no age, because a *name* mute names no node: MeshTerm cannot say
#: that it never heard a node that it cannot find. ``never`` is a fact about one node, and
#: that row has none.
MUTED_HEARD_LANE = ContactLane("heard", "HEARD", 5, "last_seen", absent="—")

#: The middle lanes of the Muted list: ``NAME · HEARD · PKTS · KEY``, the usual two with the
#: heard lane above. The question of the screen is *who did I silence, and are they still
#: talking*, so the traffic of the node is what the lanes answer.
MUTED_LANES: tuple[ContactLane, ...] = (MUTED_HEARD_LANE, PKTS_LANE)

#: The middle lanes of the Locked list: ``NAME · HEARD · LOCKED · COVERED · KEY``. The
#: screen asks one question of each row, *should this lock stay?*, and the three lanes are
#: the three halves of the answer: whether the node still transmits, how old the claim is,
#: and whether MeshTerm keeps the contact anyway. There is no ``PKTS``: the heard age
#: already says whether the node is still there, and the ``COVERED`` lane needs the cells
#: more than a second traffic number does.
LOCKED_LANES: tuple[ContactLane, ...] = (HEARD_LANE, LOCKED_LANE, COVERED_LANE)

#: The middle lanes of the Archived list: ``NAME · PLACE · ARCHIVED · KEY``. There is no
#: ``HEARD`` and no ``PKTS``. An archived contact is not on the device, so this screen is not
#: about what the contact still transmits. It is about where the contact is, and when it
#: left. The ``PLACE`` lane is the same as on the Contacts screen.
ARCHIVED_LANES: tuple[ContactLane, ...] = (PLACE_LANE, ARCHIVED_LANE)

#: The middle lanes of the Hash widths page: ``NAME · BYTES · HEARD · KEY``. The key
#: ends the row as it does on each contact list, and here it is the subject: the width is
#: how many bytes of *that* key a route carries, and the lit hash is those bytes.
HASH_WIDTH_LANES: tuple[ContactLane, ...] = (WIDTH_LANE, HEARD_LANE)

#: The middle lanes of the Clock drift page: ``NAME · OFFSET · HEARD · KEY``. The
#: heard age is beside the offset because the two answer one question together: an offset
#: is a claim from one advert or one message, and an old claim is a weak claim.
CLOCK_LANES: tuple[ContactLane, ...] = (OFFSET_LANE, SAMPLE_HEARD_LANE)


def _width_note_list(lanes: Sequence[ContactLane]) -> bool:
    """Whether this list writes a narrow width after the name, and not in the mark column.

    A bare ``⚠`` says that something about the node is wrong, and it does not say what. So a
    list writes the width in words after the name instead, as ``(⚠ 1 byte)`` (JP,
    2026-12-22, refer to :func:`~meshterm.ui.widgets.narrow_hash_note`). The one list that
    keeps the mark is the list that has the ``BYTES`` lane: the Hash widths page states
    every width in a column of its own, and a note after each name would say it twice.

    Args:
        lanes: The middle lanes that the list declares.
    """
    return not any(lane.field == "width" for lane in lanes)


def _row_marks(row: ContactRow, *, width_note: bool = False) -> str:
    """The marks of a row before its type glyph, in one fixed order.

    The padlock of a locked contact, the key of a managed node, the ``🙊`` of a muted
    node, then the ``⚠`` of a node that routes on fewer bytes of a key than we do. The order
    never changes with the row, so the marks of a list stand in columns that the eye can
    read down. None of them excludes another (JP, 2026-12-03 for the mute, 2026-12-22 for
    the width): each says a different thing about the same node, and each is drawn.

    The width is last, because it is the one mark that the user did not set. The three
    before it are states that the user chose for this contact, and a glance down the column
    reads them as a group.

    Args:
        row: The lane data of the contact.
        width_note: Whether the list writes the width after the name (refer to
            :func:`_width_note_list`). Then the column has no width mark at all, because
            the note replaces it.
    """
    return (
        (glyph(LOCK_ICON) if row.locked else "")
        + (glyph(MANAGED_ICON) if row.managed else "")
        + (glyph(MUTED_ICON) if row.muted else "")
        + (narrow_hash_mark() if row.narrow and not width_note else "")
    )


def _name_text(note: str) -> Text:
    """The note of a row, with the warning sign in its own amber.

    The words stay plain, because they follow a name in the hue of its node and a second
    colour on them would read as part of the name. The sign is not words: a warning sign is
    yellow wherever a reader meets one (JP, 2026-12-22), and it is the amber that the mark
    column gives it on a list too narrow for the note (:func:`_lock_cell`). Thus one
    contact wears the same sign in both places.

    The highlight of a row leaves it alone. The fold to the cursor white takes the hue of a
    *name*, and never a colour that says something about a value.

    Args:
        note: The note, as :func:`_name_note` wrote it. An empty note gives empty text.

    Returns:
        The note, in at most three runs.
    """
    text = Text()
    head, mark, tail = note.partition(narrow_hash_mark())
    text.append(head)
    if mark:
        text.append(mark, style="warn")
        text.append(tail)
    return text


def _name_note(row: ContactRow, *, width_note: bool) -> str:
    """The tag after the name of a row: ``  (⚠ 1 byte)``, or an empty string.

    It is the shape of the ``(you)`` tag of our own node (:data:`_YOU_TAG`): two spaces and
    a parenthesis, inside the name lane, which is sized to hold it (refer to
    :meth:`ContactListScreen._widest_name`). The words of the note are **not coloured**,
    and its warning sign is (:func:`_name_text`).

    A narrow row whose width MeshTerm does not hold draws nothing. That cannot happen
    today, because a width under ours is how a row becomes narrow, and it keeps the note
    honest if that ever changes.

    Args:
        row: The lane data of the contact.
        width_note: Whether this list writes the note at all (refer to
            :func:`_width_note_list`).
    """
    if not width_note or not row.narrow or row.width is None:
        return ""
    return f"  {narrow_hash_note(row.width)}"


def _lock_lane_width(rows: list[ContactRow], *, width_note: bool = False) -> int:
    """The width of the mark column in cells: the widest marks of a row and a gap, or ``0``.

    The column is on the left of the type glyph. It holds the padlock of a locked contact,
    the key of a managed node, the ``🙊`` of a muted node, and the ``⚠`` of a narrow hash
    (:func:`_row_marks`). It is
    there only while a row has a mark, so a list with no marks uses no cells for it. On the
    53 cells of the PicoCalc, those cells are for a name.
    """
    widest = max((cell_len(_row_marks(row, width_note=width_note)) for row in rows), default=0)
    return widest + 1 if widest else 0


def _lock_cell(row: ContactRow, lock_w: int, *, width_note: bool = False) -> Text:
    """The mark column of a row: its marks and the gap, or else blanks.

    The three marks that the user sets are emoji, which carry their own colour. The ``⚠``
    of a narrow hash is a text mark, so the cell gives it the ``warn`` style, as each other
    surface draws that mark in. The row highlight leaves it alone: the fold to the cursor
    white takes the hue of a *name*, and never a colour that says something about a value.
    """
    if not lock_w:
        return Text()
    marks = _row_marks(row, width_note=width_note)
    mark = narrow_hash_mark()
    text = Text(marks.removesuffix(mark))
    if row.narrow and not width_note:
        text.append(mark, style="warn")
    text.append(" " * (lock_w - cell_len(marks)))
    return text


#: A stable identity for the row of **our own node** on a contact list. There is no
#: :class:`~meshterm.core.models.Contact` record for ourselves, so a page that lists our
#: node beside its contacts gives the row this value, and Enter on it opens the node page
#: of our node (``open_node_detail(ctx, None)``).
#:
#: It is shared, because more than one page lists our node: the Contacts screen and the
#: Hash widths page. A page that left the value ``None`` instead made Enter on that row
#: look like a cancel to its caller, and the page closed (JP, 2026-12-23).
YOU = ("you",)

#: The muted ``(you)`` tag on the lane of our node (refer to :func:`_lane`). Its width is part
#: of the content size of the name lane, so the tag is never cut.
_YOU_TAG = "  (you)"

#: The sort ring, and the natural first direction of each column: name A→Z, the most
#: recently heard first, the most packets first, and ``hash`` on the key of the contact
#: (ascending = ``0`` → ``f``). The ``hash`` ring id is older than the lexicon. It stays for
#: compatibility with saved sorts. Its column header shows ``KEY``, because the lane shows
#: the key with the hash lit in it. Callers build their
#: :class:`~meshterm.ui.widgets.ContactsSort` over these values. Thus the Ctrl+arrow keys go
#: through the same four columns on each contact list.
SORT_COLUMNS: tuple[str, ...] = ("name", "heard", "packets", "hash")
SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "heard": True,
    "packets": False,
    "hash": True,
}

#: The wider sort ring of the Trace-target picker. It adds a ``traced`` column (how long ago
#: the node was last traced) between name and heard. It opens on that column *ascending*,
#: which is the natural first direction of each age lane. The metric is an **age**, so
#: ascending puts the newest first. Rows that were never traced have ``+inf``, and they
#: collect at the old end in both directions: at the bottom when ascending, and at the top
#: when descending (refer to :func:`_ordered`).
#:
#: The value was ``False`` while only ``traced`` sorted on a raw timestamp. The lane spec
#: made that special case unnecessary, and now this age column sorts like the others. The
#: picker builds its :class:`~meshterm.ui.widgets.ContactsSort` over these values, so the
#: Ctrl+arrow keys go through all five columns. A list without the ``traced`` lane uses
#: :data:`SORT_COLUMNS`.
TRACE_SORT_COLUMNS: tuple[str, ...] = ("name", "traced", "heard", "packets", "hash")
TRACE_SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "traced": True,
    "heard": True,
    "packets": False,
    "hash": True,
}

#: The sort ring of the neighbour table of a repeater: ``NAME · SNR · HEARD · KEY``, the
#: same as :data:`NEIGHBOUR_LANES`. It opens on ``snr`` *descending*, so the strongest link
#: is first: the strongest neighbours say where the node sits in the mesh. An entry with no
#: reading has ``-inf``, so it collects at the weak end in both directions (refer to
#: :func:`_ordered`).
NEIGHBOUR_SORT_COLUMNS: tuple[str, ...] = ("name", "snr", "heard", "hash")
NEIGHBOUR_SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "snr": False,
    "heard": True,
    "hash": True,
}

#: The sort ring of the Locked list: ``NAME · HEARD · LOCKED · COVERED · KEY``, the same as
#: :data:`LOCKED_LANES`. It opens on ``covered`` *ascending*, so that the locks that another
#: rule already covers are at the top: those are the locks that the screen exists to find. A
#: text lane sorts a blank value after each value (refer to :func:`_ordered`), so the rows
#: that only the lock holds collect at the bottom.
LOCKED_SORT_COLUMNS: tuple[str, ...] = ("name", "heard", "locked", "covered", "hash")
LOCKED_SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "heard": True,
    "locked": True,
    "covered": True,
    "hash": True,
}

#: The sort ring of the Archived list: ``NAME · PLACE · ARCHIVED · KEY``, the same as
#: :data:`ARCHIVED_LANES`. ``archived`` opens *ascending* on the age of the lane, so the
#: most recently archived contacts come first. This screen answers the question "what did
#: that sweep just take?", and the answer must be at the top of the screen. ``place`` sorts
#: as on the Contacts screen (refer to
#: :data:`~meshterm.ui.widgets.CONTACTS_SORT_OPENS_ASCENDING`).
ARCHIVED_SORT_COLUMNS: tuple[str, ...] = ("name", "place", "archived", "hash")
ARCHIVED_SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "place": True,
    "archived": True,
    "hash": True,
}

#: The sort ring of the Hash widths page: ``NAME · HEARD · KEY``. There is no stop on
#: ``BYTES``: the page groups its nodes in a section for each width (JP, 2026-12-22), so
#: every row of a section holds the same number, and a sort on it would move nothing. The
#: lane still draws, because the width of the node is what the page is about, and the
#: ``⚠`` beside it is read against that number. A ring stop that changes nothing is
#: worse than a column with no sort cue.
HASH_WIDTH_SORT_COLUMNS: tuple[str, ...] = ("name", "heard", "hash")
HASH_WIDTH_SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "heard": True,
    "hash": True,
}

#: The sort ring of the Clock drift page: ``NAME · OFFSET · HEARD · KEY``, the same as
#: :data:`CLOCK_LANES`. It opens on ``offset`` *descending*, so the worst clock is first:
#: that is the order that the page had before it could be sorted. The metric is the *size*
#: of the offset, so a clock behind and a clock ahead by the same amount are together, and
#: a managed node with no sample at all collects at the in-sync end in both directions.
CLOCK_SORT_COLUMNS: tuple[str, ...] = ("name", "offset", "heard", "hash")
CLOCK_SORT_OPENS_ASCENDING: dict[str, bool] = {
    "name": True,
    "offset": False,
    "heard": True,
    "hash": True,
}

#: The style of the active sort column and its triangle. It is the same as in the header of
#: the static Contacts table (refer to :func:`~meshterm.ui.widgets._sort_header`), so that
#: sort cues look the same everywhere. It is the ``cursor`` white of the app, the same
#: colour as the highlighted row, because it says the same thing in a different lane:
#: *this* is the one that you selected. Before, it was a plain cyan. That colour put a
#: selection cue back on the node spectrum (and, on the console, directly on the slot of
#: the wordmark).
_SORT_ACTIVE = "cursor"

#: The default footer: navigation, the Ctrl+arrow sort, the filter, and then Esc at the end.
_HINT = "↑↓ move · ^←→↑↓ sort · type to filter · Enter open · Esc back"


@dataclass
class ContactRow:
    """The lane data of one contact, from any source that the caller used.

    Attributes:
        value: The value that the :class:`~meshterm.ui.tui.select.Choice` of the row
            resolves with. A new sort also uses it as the identity to keep the highlight
            on its contact, so it must be unique in the list.
        name: The display name, drawn in the hue of the contact. ``None`` renders a muted
            ``unknown`` (the row of our node shows a plain ``you`` instead).
        key: The hex that the key lane shows: the most complete key that the caller could
            resolve. It is also the source of the hue of the name. An empty value renders
            a muted ``?``.
        node_type: The node type of the contact, for the leading glyph (``None`` = the
            plain node ``●``). The row of our node ignores it, and always starts with the
            white ``★``.
        last_seen: When MeshTerm last heard the contact (aware UTC). It fills the heard
            lane, in the colour of the recency heat. ``None`` shows ``never`` in the cold
            style.
        count: The packet count. ``None`` renders a faint ``—`` (MeshTerm never heard the
            node).
        width: How many bytes of a key the node routes on, from its newest advert (refer to
            :mod:`~meshterm.services.hash_widths`). It fills the ``BYTES`` lane
            (:data:`WIDTH_LANE`). ``None`` renders a faint ``—``: no advert on record says
            what the node uses, and absent is never narrow. Lists without that lane ignore
            it.
        offset_s: How far the clock of the node is from ours, in seconds, positive for a
            clock ahead of ours. It fills the ``OFFSET`` lane (:data:`OFFSET_LANE`), which
            draws the size in words where :attr:`off_sync` is set and ``in sync`` where it
            is not. ``None`` renders ``no sample``: a managed node that MeshTerm heard and
            that never sent a time. Lists without that lane ignore it.
        last_traced: When this node was last traced (aware UTC). It fills the ``TRACED``
            lane (:data:`TRACE_LANES`), in the colour of the recency heat. ``None`` shows
            ``never``. Lists that do not declare the lane ignore it.
        place: The place of the node, as its full label (``Villeray, Montréal``). It fills
            the ``PLACE`` lane (:data:`PLACE_LANE`). ``None`` or blank renders a faint ``—``.
            Lists that do not declare the lane ignore it.
        archived_at: When this contact was archived and removed from the device (aware
            UTC). It fills the ``ARCHIVED`` lane (:data:`ARCHIVED_LANES`). Lists without
            that lane ignore it.
        locked_at: When the user locked this node (aware UTC). It fills the ``LOCKED``
            lane (:data:`LOCKED_LANES`). ``None`` renders ``—``, which on that lane means
            that the time of the lock is not known, and never that the node is not locked.
            Lists without that lane ignore it.
        covered_by: The label of the other rule that already keeps this contact, so that
            its lock adds nothing (refer to
            :func:`~meshterm.core.contact_score.covering_protection`). It fills the
            ``COVERED`` lane (:data:`LOCKED_LANES`). ``None`` renders a faint ``—``. Lists
            without that lane ignore it.
        snr: The signal reading that a remote node measured for this one, in dB. It fills
            the ``SNR`` lane (:data:`NEIGHBOUR_LANES`). ``None`` renders a muted ``—``.
            Lists that do not declare the lane ignore it.
        heard_by_node: When a remote node last heard this one (aware UTC). It fills the
            ``HEARD`` lane of a neighbour table (:data:`NEIGHBOUR_LANES`), in the colour of
            the recency heat. ``None`` renders a muted ``—``. Lists that do not declare the
            lane ignore it.
        locked: Whether the contact is locked, so that it cannot be archived. A padlock
            then starts the row, on the left of the type glyph. ``False`` draws nothing
            there.
        managed: Whether the contact is a managed node: MeshTerm stores its admin
            password. The ``🔑`` then goes in the same column, after a padlock.
        muted: Whether the user silenced the node (refer to
            :class:`~meshterm.core.mute_store.MuteStore`). The ``🙊`` then goes in the same
            column, after the two marks above. A muted node can be locked as well, so the
            row can carry both.
        narrow: Whether the node routes on fewer bytes of a key than our own node does
            (refer to :mod:`~meshterm.services.hash_widths`). The ``⚠`` then goes last in
            the same column. It is not exclusive with any mark above it: a locked, managed,
            muted node can route narrow as well. It also puts the ``BYTES`` lane in
            ``warn`` (:attr:`ContactLane.flag`).
        off_sync: Whether the clock of the node is past the ``clock_tolerance_s``
            preference. It puts the ``OFFSET`` lane in ``warn``
            (:attr:`ContactLane.flag`). Lists without that lane ignore it.
        unknown: Whether nothing can place this node: it is not a contact of the device,
            and no stored advert names it. The row then starts with the ``○`` unknown mark
            in place of a type mark, because a type mark would be a claim about a node
            that nobody identified. ``False`` keeps the mark of :attr:`node_type`.
        you: Whether this is our node. Our node gets the ``★`` marker, the pure-white
            ``you`` name style with a muted ``(you)`` tag, and faint ``—`` heard and packet
            lanes (MeshTerm never hears our node). Its row is pinned above the sorted
            block, whatever the sort.
    """

    value: object
    name: str | None
    key: str = ""
    node_type: int | None = None
    last_seen: datetime | None = None
    count: int | None = None
    last_traced: datetime | None = None
    archived_at: datetime | None = None
    locked_at: datetime | None = None
    covered_by: str | None = None
    snr: float | None = None
    heard_by_node: datetime | None = None
    place: str | None = None
    width: int | None = None
    offset_s: float | None = None
    locked: bool = False
    managed: bool = False
    muted: bool = False
    narrow: bool = False
    off_sync: bool = False
    unknown: bool = False
    you: bool = False


@dataclass(frozen=True)
class ContactSection:
    """One named block of rows in a contact list, with its own heading.

    A list is one block of rows by default. A *page* that groups its nodes by what it is
    reporting (the widths of the Hash widths page, the managed and the drifting clocks of
    the Clock drift page) gives its blocks as sections instead. The sort then works **inside
    each section** (JP, 2026-12-22): the sections are the landmarks of the page, and the
    columns are how the user reads one of them.

    Each section keeps one thing that the whole list shares: the lanes, their widths, the
    column header, the sort state, and the pan. Thus the columns of the page stand in one
    set of lines down each section, the header above them is drawn one time and stays
    pinned, and one Ctrl+arrow press sorts every section at the same time.

    Attributes:
        heading: The words of the section heading (:func:`~meshterm.ui.menus.section_heading`).
            An empty string draws no heading, which is the one anonymous section of a plain
            list.
        rows: The lane data of the contacts of the section. The :attr:`ContactRow.you` rows
            are pinned first inside the section, and the rest are sorted by the active sort.
        empty: The muted line to draw where the section has no rows (``no other clock is out
            of sync``). An empty string leaves the whole section out instead, heading and
            all, which is what a page wants for a group that nothing fell into.
        extra: Rows (choices and separators) drawn after the contacts of the section: the
            bulk ``Sync their clocks…`` of the managed clocks. They stay after the rows of
            their own section, whatever the sort.
        selectable: Whether Enter acts on the rows of the section. ``False`` draws them in
            the same lanes, and the highlight goes past them: it is for a block that the
            page reports but cannot open, the channel senders of the Clock drift page whose
            name resolves to no single key. A name is not a node, so there is no node page
            to go to. The lanes are still the lanes of the list, so the values of such a row
            stand in the same columns as every other row, and the key lane says what the row
            is: a muted ``?``.
    """

    heading: str = ""
    rows: list[ContactRow] = dataclasses.field(default_factory=list)
    empty: str = ""
    extra: list = dataclasses.field(default_factory=list)
    selectable: bool = True


def _header(
    name_w: int,
    sort: ContactsSort,
    lanes: tuple[ContactLane, ...] = DEFAULT_LANES,
    lock_w: int = 0,
) -> Text:
    """The column labels above the contact lanes (refer to :func:`_lane`).

    The lanes show ``NAME``, then each declared :class:`ContactLane` in order, then
    ``KEY``. This is the same order as in the row builder, which goes through the same
    tuple. The four leading spaces are for the pointer column of the select screen (2
    cells), and for the one-cell type glyph and its gap. Thus each label is above its lane.

    Each column can sort, so any column can be the active sort. The label of the active
    column *and* its direction triangle (``▲`` ascending, ``▼`` descending) both get the
    ``cursor`` white of the app. :func:`~meshterm.ui.widgets._sort_header` of the static
    Contacts table uses the same cue. The triangle is in the trailing :data:`_GAP` of the
    column, with a space on each side, so that it never touches the label of the next
    column. Each column keeps that same gap, also when it has no triangle. Thus a change of
    the sort never makes a lane wider or moves the rest of the row.

    The function returns a :class:`~rich.text.Text` (not a plain string), so that only the
    active column has the colour, and the other columns stay muted.
    """

    def column(header: Text, label: str, key: str, field_w: int, *, last: bool = False) -> None:
        """Add one column: its label, the sort triangle if active, then the lane gap.

        The label fills ``field_w`` cells (the width of its value lane). The two-cell
        triangle mark and the clear space after it are in the trailing :data:`_GAP`, so
        that the arrow has a space on each side. The last column (KEY) has no trailing gap.
        """
        active = key == sort.column
        mark = (" " + ("▲" if sort.ascending else "▼")) if active else "  "
        # The label and the mark are one span, so that the colour of the active lane
        # covers both.
        header.append(label + mark, style=_SORT_ACTIVE if active else "muted")
        # Pad the label to the width of its lane (the flexible name lane must have this).
        # Then add the gap between columns, minus the two cells that the mark already used.
        header.append(" " * max(0, field_w - cell_len(label)), style="muted")
        if not last:
            header.append(" " * (_GAP - 2), style="muted")

    # The pointer (2), the lock column if the list has one, and the type glyph and its gap (2).
    header = Text(" " * (4 + lock_w), style="muted")
    column(header, "NAME", "name", name_w)
    for lane in lanes:
        # A label aligned to the right, above a value aligned to the right. Thus the header
        # of a narrow field is where its digits will be (``PKTS`` above a 5-cell count), not
        # to the left of them. A text lane is the other way: on the left, as its values are.
        # Its label is not padded, so the triangle comes directly after the word, as for
        # ``NAME``. A padded label put the triangle at the far end of a wide lane, where the
        # user did not see it, or past the edge of the screen.
        if lane.kind == "text":
            column(header, lane.label, lane.column, lane.width)
        else:
            column(header, f"{lane.label:>{lane.width}}", lane.column, lane.width)
    column(header, "KEY", "hash", 3, last=True)
    return header


def _pad_cells(text: str, width: int) -> str:
    """Return ``text`` padded on the right with spaces to ``width`` cells (a wide glyph is two)."""
    return text + " " * max(0, width - cell_len(text))


def _sized(lanes: tuple[ContactLane, ...], rows: list[ContactRow]) -> tuple[ContactLane, ...]:
    """Return ``lanes`` with each ``text`` lane as wide as its widest value.

    A text lane cannot have a fixed width, because no width fits every place name. The list
    measures its rows, so that no value is cut. A lane is never narrower than its label. The
    other lanes are the same objects.
    """
    sized = []
    for lane in lanes:
        if lane.kind == "text":
            widest = max(
                (cell_len(str(getattr(row, lane.field, None) or "")) for row in rows),
                default=0,
            )
            lane = dataclasses.replace(lane, width=max(lane.width, cell_len(lane.label), widest))
        sized.append(lane)
    return tuple(sized)


def _lane_cell(row: ContactRow, lane: ContactLane) -> Text:
    """The value of one row in one lane: aligned to the right, with the style of its kind.

    An ``age`` lane draws the relative age in the column form (:func:`format_age`), in the
    colour of the recency heat. Thus a new value is bright and an old value is grey, the
    same for each event that the lane measures. An age lane with no value draws the word of
    its :attr:`~ContactLane.absent`. A ``count`` lane draws the count muted, or
    a faint ``—`` where there is nothing to count. It clamps the count, so that a very
    large count cannot make the column wider. An ``snr`` lane draws the reading signed, to
    one decimal, in the SNR scale that each other surface of the app uses. A ``text`` lane
    draws its string on the left, padded to the lane, or a faint ``—`` where there is none.
    An ``offset`` lane draws a clock offset in words (:func:`format_offset`), or a faint
    the word of its :attr:`~ContactLane.absent` where there is no sample at all.

    A lane with a :attr:`~ContactLane.flag` reads that boolean from the row, and draws its
    value in ``warn`` where it is set. A number alone cannot say whether it is a fault: the
    page works that out (against our own width, against the clock tolerance) for the marks
    of the row, and the lane says the same thing in the same amber.
    """
    value = getattr(row, lane.field, None)
    warn = bool(lane.flag) and bool(getattr(row, lane.flag, False))
    if lane.kind == "text":
        if not value:
            return Text(_pad_cells("—", lane.width), style="faint")
        return Text(_pad_cells(str(value), lane.width))
    if lane.kind == "count":
        if value is None:
            return Text(f"{'—':>{lane.width}}", style="faint")
        return Text(f"{min(value, 99999):>{lane.width}}", style="warn" if warn else "muted")
    if lane.kind == "offset":
        if value is None:
            return Text(f"{lane.absent:>{lane.width}}", style="muted")
        # Inside the tolerance the exact number is noise, and the words are the answer that
        # the user came for. Past it, the size is the whole point, and the lane is amber.
        words = format_offset(float(value)) if warn else "in sync"
        return Text(f"{words:>{lane.width}}", style="warn" if warn else None)
    if lane.kind == "snr":
        if value is None:
            return Text(f"{'—':>{lane.width}}", style="muted")
        return Text(f"{value:+.1f}".rjust(lane.width), style=snr_style(float(value)))
    secs = age_seconds(value)
    if secs is None:
        return Text(f"{lane.absent:>{lane.width}}", style=_recency_style(None))
    return Text(f"{format_age(secs):>{lane.width}}", style=_recency_style(secs))


def _you_lane(
    row: ContactRow,
    name_w: int,
    prefix_bytes: int,
    hash_w: int,
    lanes: tuple[ContactLane, ...] = DEFAULT_LANES,
    lock_w: int = 0,
) -> Text:
    """The lane of our node, with the same layout as the usual rows of :func:`_lane`.

    It is drawn as the map and the static table draw our node: the ``★`` self marker
    (white), the name in the pure-white ``you`` style with a muted ``(you)`` tag, and our
    key with its hash lit at the routing width, in the flexible key lane. Our 64-hex key is
    longer than any lane, so it shows as many digits as fit, and then an ellipsis. **Each
    middle lane shows a faint ``—``**, whatever lanes the list declares. MeshTerm never
    hears, traces, or archives our node, so no middle lane has a value to show, and
    each lane says so in the same way. The exception is a lane that declares
    :attr:`~ContactLane.self_value`, which our node has a real answer for (where we are, how
    many bytes of a key we route on). Such a lane draws its value as any other row does.
    """
    text = Text(" " * lock_w, no_wrap=True, overflow="ellipsis")  # our node is never locked
    text.append(SELF_MARK[0], style=SELF_MARK[1])
    text.append(" ")
    # The name lane, exactly name_w cells. It has the name (white) with a muted "(you)" tag
    # close after it, padded to fill the lane. If the name alone leaves no space for the
    # tag, the name is fitted to the lane and the tag is removed. The lane is sized to hold
    # the tag (refer to ContactListScreen._widest_name), so the removal is only a guard for
    # a very long name.
    used = cell_len(row.name) + cell_len(_YOU_TAG) if row.name else 0
    if row.name and used <= name_w:
        text.append(row.name, style="you")
        text.append(_YOU_TAG, style="muted")
        text.append(" " * (name_w - used))
    else:
        text.append(fit_cells(row.name or "you", name_w), style="you")
    for lane in lanes:
        text.append(_GAP_S)
        if lane.self_value:
            # A fact that MeshTerm can know about its own radio, not a measurement of what
            # it heard from it.
            text.append_text(_lane_cell(row, lane))
        else:
            text.append(f"{'—':>{lane.width}}", style="faint")
    text.append(_GAP_S)  # the same gap as before KEY in the header (refer to _header)
    if row.key:
        text.append_text(highlighted_hash(row.key, prefix_bytes, width=hash_w))
    else:
        text.append("?", style="muted")
    return text


def _lane(
    row: ContactRow,
    name_w: int,
    prefix_bytes: int,
    hash_w: int,
    lanes: tuple[ContactLane, ...] = DEFAULT_LANES,
    lock_w: int = 0,
    *,
    width_note: bool | None = None,
) -> Text:
    """One contact as fixed lanes with colour codes, under the columns of :func:`_header`.

    The padlock of a locked contact comes first, in a column of its own (``lock_w`` cells,
    zero when no row in the list is locked). The type glyph follows (from the shared marker
    palette of the app). Thus the mark is ``▲`` for a repeater, ``■`` for a room server,
    ``◉`` for a sensor, and ``●`` for a plain node. The name gets the hue of the contact and
    the flexible name lane (``name_w`` cells). The ``unknown`` placeholder of a contact
    without a name stays muted, because colour marks a name, and the key lane already shows
    the identity.

    Each declared lane follows in order, drawn by :func:`_lane_cell`. The key ends the row
    in the shared key widget, with its hash lit at the routing width of the device. When no
    key is known at all, the row ends with a muted ``?``. The row of our node
    (:attr:`ContactRow.you`) has its own drawing (refer to :func:`_you_lane`).

    Args:
        row: The lane data of the contact.
        name_w: The width of the name lane in cells (sized to the content of the full
            list).
        prefix_bytes: The width of the hash in bytes, to light at the start of the key.
        hash_w: The width of the flexible key lane in cells
            (:func:`~meshterm.ui.widgets.highlighted_hash` pads a short key to this width).
        lanes: The middle lanes to draw between the name and the key.
        lock_w: The width of the lock column in cells (refer to :func:`_lock_lane_width`).
        width_note: Whether to write a narrow width after the name. ``None`` reads the
            lanes (refer to :func:`_width_note_list`). A list that is drawn on a terminal
            too narrow for the notes passes ``False``, and then the mark column carries the
            warning instead (refer to :meth:`ContactListScreen._fits_width_notes`).
    """
    width_note = _width_note_list(lanes) if width_note is None else width_note
    if row.you:
        return _you_lane(row, name_w, prefix_bytes, hash_w, lanes, lock_w)
    mark, mark_style = UNKNOWN_MARK if row.unknown else node_glyph(row.node_type)
    text = Text(no_wrap=True, overflow="ellipsis")
    text.append_text(_lock_cell(row, lock_w, width_note=width_note))
    text.append(mark, style=mark_style)
    text.append(" ")
    name = row.name or "unknown"
    name_hue = name_style(row.name, row.key) if row.name else "muted"
    # The name, then the width note where the node routes narrow, in the lane that the list
    # sized to hold both (refer to :func:`_name_note`). A name long enough to leave no room
    # for the note takes the whole lane, and the note is dropped: the name is what the row
    # is for. The lane is sized to the pair, so that is a guard and not a usual row.
    note = _name_note(row, width_note=width_note)
    used = cell_len(name) + cell_len(note)
    if note and used <= name_w:
        text.append(name, style=name_hue)
        text.append_text(_name_text(note))
        text.append(" " * (name_w - used))
    else:
        text.append(fit_cells(name, name_w), style=name_hue)
    for lane in lanes:
        text.append(_GAP_S)
        text.append_text(_lane_cell(row, lane))
    text.append(_GAP_S)  # the same gap as before KEY in the header (refer to _header)
    if row.key:
        # A row without a name is an unidentified node. All of its key lane is grey (the
        # prefix is not lit), like each hash of an unknown node in the app. The muted
        # ``unknown`` in the name lane next to it says the same thing.
        text.append_text(
            highlighted_hash(row.key, prefix_bytes, width=hash_w, known=bool(row.name))
        )
    else:
        text.append("?", style="muted")
    return text


def _ordered(
    rows: list[ContactRow],
    sort: ContactsSort,
    lanes: tuple[ContactLane, ...] = DEFAULT_LANES,
) -> list[ContactRow]:
    """Order the sortable rows by the active sort (our node is pinned in a different place).

    The two fixed columns sort on their own values: name A→Z, and ``hash`` by the displayed
    key (ascending = ``0`` → ``f``). Each other column is a declared :class:`ContactLane`,
    and sorts by the metric of the lane. A ``count`` lane sorts by its count, an ``snr``
    lane by its reading, an ``offset`` lane by the *size* of the offset, and an ``age``
    lane by *age in seconds*. Thus ascending puts the
    newest first, and a row with no value at all collects at the old end in both
    directions. Because of this property, ``heard``, ``traced``, and ``archived`` behave
    the same, and no line of code names any of them.

    A pre-sort by name, ascending, is the stable tiebreak. Thus two contacts with the same
    metric keep an A→Z order in both directions, and do not change places with the primary
    key.

    **A row with no name sorts after every named row** (JP, 2026-12-22), and it stays there
    whichever way the name column runs. The muted ``unknown`` that such a row draws is not
    its name: it is the *absence* of one, so it must never sort among the names that start
    with "u". A reader who goes to the name column is looking for a name, and the
    unidentified nodes make one block at the end that the eye can skip. Inside that block
    the key gives the order, so it is the same order each time.
    """
    by_column = {lane.column: lane for lane in lanes}

    def key_name(row: ContactRow) -> tuple[int, str]:
        return (0, row.name.casefold()) if row.name else (1, row.key.lower())

    def metric(row: ContactRow):  # noqa: ANN202 - the same type for each sort
        if sort.column == "name":
            return key_name(row)
        if sort.column == "hash":
            return row.key
        lane = by_column.get(sort.column)
        if lane is None:
            # A sort ring that is wider than the lanes on the screen (a saved sort from a
            # different list). There is nothing to sort by, so the stable pre-sort by name
            # stays.
            return 0
        value = getattr(row, lane.field, None)
        if lane.kind == "text":
            # A blank value sorts after each text (its first key is larger), like the nodes
            # that were never heard in an age column.
            return (0, str(value).casefold()) if value else (1, "")
        if lane.kind == "count":
            return value or 0
        if lane.kind == "offset":
            # The *size* of the offset, so a clock behind and a clock ahead by the same
            # amount sort together: how far a clock is wrong is the question, and which
            # side of ours it is wrong on is a separate reading. A node with no sample has
            # the smallest value there is, so it collects at the in-sync end in both
            # directions, and it makes no claim in either.
            return abs(float(value)) if value is not None else float("-inf")
        if lane.kind == "snr":
            # A reading that the node did not give is the weakest value there is, so it
            # collects at the weak end in both directions, as a node that was never heard
            # does in an age column.
            return value if value is not None else float("-inf")
        secs = age_seconds(value)
        return secs if secs is not None else float("inf")

    ordered = sorted(rows, key=key_name)
    ordered.sort(key=metric, reverse=not sort.ascending)
    if sort.column == "name":
        # The last pass, after the reverse: a nameless row goes to the end of the list in
        # both directions. It is stable, so each block keeps the order that it just got.
        ordered.sort(key=lambda row: not row.name)
    return ordered


class ContactListScreen(SelectScreen):
    """A full-screen contact list, with sort and filter, in the shared lane layout.

    The rows are in aligned lanes: the name (in the hue of the contact), then the middle
    lanes that the list declared, then the key. The rows of our node are first, then the
    other rows in the active sort order. ``lanes`` selects the set: :data:`DEFAULT_LANES`
    for the usual ``NAME · HEARD · PKTS · KEY``, :data:`TRACE_LANES` for the extra
    ``TRACED`` of the Trace picker, and :data:`ARCHIVED_LANES` for the
    ``NAME · PLACE · ARCHIVED · KEY`` of the Archived list. Give the set a ``sort`` whose
    ring covers it.

    The lanes stay at the left. The name lane has the width of its widest name (not of the
    terminal). Thus the columns do not move when the window becomes wider, and the free
    width goes to the key lane, which shows each key as fully as it fits (refer to
    :meth:`_lane_widths`). By default, it is a full-screen list, that is, a place. The only
    instance that is a *question* (the trace target picker) sets ``floating`` on itself,
    and it is drawn as a dialog over the menu.

    The sort uses the Ctrl+arrow keys, so the plain arrow keys stay with the highlight and
    the letters stay with type-to-filter. **Ctrl+←/→** select the column (each column
    starts in its natural direction), and **Ctrl+↑/↓** force ascending or descending. Each
    change sorts the contact block again in place. The lead rows and the headers stay
    pinned, the highlight stays on its contact, and an active filter stays.

    This is the same :class:`~meshterm.ui.widgets.ContactsSort` model and white column cue
    that the static Contacts table uses. Only the keyboard keys are different, because a
    list with a filter already uses the plain arrow keys.

    With ``pan=True`` the list cuts no value (refer to the module docstring). Its rows and
    its column header are one table that ←→ pan, with the marks and the name held still.

    With ``sections`` the rows are **grouped under headings**, and the sort works inside
    each group (refer to :class:`ContactSection`). The sections stay as the landmarks of the
    page, and the columns are how the user reads one of them.
    """

    floating = False

    #: The hint sheds this atom first when it is too wide (refer to
    #: :func:`~meshterm.ui.tui.frame.fit_hint`). The ``Left`` and ``Right`` keys are the
    #: first thing that a user tries on a row that runs past the edge, and the other atoms
    #: name keys that nothing else shows. Only a list that pans has the atom.
    spare_hint_atoms = ("←→ scroll",)

    @property
    def picocalc_lyra_lane(self):
        """The F-key lane of the select list, with the full sort added on F3/F8.

        Four columns is a short ring. To go through it backward saves a maximum of two key
        presses, so it is not worth the Shift companion. Thus that slot gets the *other*
        half of the sort instead: the direction. F3 moves to the next column (each column
        opens in its natural direction), and F8 reverses the direction that is in force.

        The reverse chip names the direction that it *gives* you, not the direction
        already in force (``Sort ▼`` while the list is ascending). It uses the same
        triangle that the header shows above the active column. Thus the chip and the
        column cue can never seem to say the same thing.

        The lane is built on the lane of ``super()``, not on the plain default. Thus a
        contact list that has section headings (the whole-mesh lead of the Time Machine,
        the archive tail of the Contacts screen) keeps the section jumps that the select
        list puts on F1/F2.
        """
        from .tui.fkeys import FPair

        lane = list(super().picocalc_lyra_lane)
        descend = self._sort.ascending  # ascending now, so the reverse makes it descending
        lane[2] = FPair(
            "Sort →",
            "ctrl_right",
            "Sort ▼" if descend else "Sort ▲",
            "ctrl_down" if descend else "ctrl_up",
        )
        return lane

    def __init__(
        self,
        title: str,
        *,
        rows: list[ContactRow] | None = None,
        sections: Sequence[ContactSection] | None = None,
        prefix_bytes: int,
        sort: ContactsSort,
        prompt: str = "",
        lead: list | None = None,
        tail: list | None = None,
        footer_hint: str = _HINT,
        lanes: tuple[ContactLane, ...] = DEFAULT_LANES,
        key_hint: Callable[[Any], str] | None = None,
        pan: bool = False,
        places: PlaceService | None = None,
    ) -> None:
        """Build the list over rows that are already resolved.

        Args:
            title: The short heading in the border.
            rows: The lane data of each contact, as one block. The
                :attr:`ContactRow.you` rows are pinned first (in the given order), and this
                method sorts the other rows by ``sort``. Give this or ``sections``, not
                both.
            sections: The named blocks of a list that groups its rows (refer to
                :class:`ContactSection`). The sort works inside each section, and every
                section shares the lanes, the column header, and the pan of the list. With
                ``None``, ``rows`` is the one anonymous section.
            prefix_bytes: The width of the hash in bytes, to light at the start of each key.
            sort: The sort state. The Ctrl+arrow keys change it in place. Give the same
                instance each time that the list opens again, so that the chosen order
                stays. Its ring must cover the ring that matches ``lanes``
                (:data:`SORT_COLUMNS`, :data:`TRACE_SORT_COLUMNS`, or
                :data:`ARCHIVED_SORT_COLUMNS`). Thus the user can get to each column on the
                screen, and to no column that is not on the screen.
            prompt: An optional instruction above the list.
            lead: Rows (choices and separators) drawn above the column header: the
                whole-mesh row of the Time Machine and its section heading. ``None`` for no
                rows.
            tail: Rows (choices and separators) drawn *below* the sorted contacts: the
                maintenance actions of the Contacts screen. They are after all the
                contacts, whatever the sort. They are usual choices, so they are not
                visible while type-to-filter makes the list shorter, exactly like the
                delete rows of the Trophy case. ``None`` for a list that is only for
                selection.
            footer_hint: The key hint of the footer. The default shows the full grammar.
            lanes: The fixed lanes drawn between the name and the key of each row. Refer
                to :data:`DEFAULT_LANES`, :data:`TRACE_LANES`, and :data:`ARCHIVED_LANES`.
            key_hint: The hint atoms for the shortcut keys that act on the highlighted row
                (refer to :class:`~meshterm.ui.tui.select.SelectScreen`). ``None`` for a list
                with no such keys.
            pan: Whether the list shows each value in full. The lanes then have the width
                of their content, and ←→ pan the table when it is wider than the terminal
                (refer to the module docstring). It is off for a list that can float as a
                dialog, because the width of a dialog comes from the width of its rows.
            places: The places of the nodes, for a list whose ``lanes`` have the ``PLACE``
                lane. The list fills the place of each row from its key, and fills them
                again when the service counts a change (refer to :meth:`render_body`).
                With ``None``, each row keeps the place that the caller gave it.
        """
        assert rows is None or sections is None, "give rows or sections, not both"
        self._places = places if PLACE_LANE in lanes else None
        self._place_rev = self._places.revision if self._places is not None else 0
        self._set_rows(list(rows or []) if sections is None else sections)
        self._prefix_bytes = prefix_bytes
        self._sort = sort
        self._declared_lanes = tuple(lanes)
        self._lanes = _sized(self._declared_lanes, self._contact_rows)
        self._pan_table = pan
        #: Whether the rows write a narrow width after the name instead of a mark in the
        #: column (refer to :meth:`_fits_width_notes`). The first paint finds the real
        #: answer, which needs the width of the terminal.
        self._width_note = _width_note_list(self._declared_lanes)
        #: The cells of the mark column, the type glyph, and the name: the head that stays
        #: still while the table pans. The first paint finds the real value (refer to
        #: :meth:`_pinned_head`).
        self._anchor = 0
        self._lead = list(lead) if lead else []
        self._tail = list(tail) if tail else []
        # Temporary values until the first render finds the true width (refer to
        # render_body).
        self._name_w = _NAME_MIN
        self._hash_w = _HASH_MIN
        if pan:
            # A list that cuts nothing knows its lanes before the first paint.
            self._name_w, self._hash_w = self._lane_widths(0)
        super().__init__(
            title,
            self._compose_items(),
            prompt=prompt,
            footer_hint=footer_hint,
            key_hint=key_hint,
        )

    def _set_rows(self, source: list[ContactRow] | Sequence[ContactSection]) -> None:
        """Store the rows as sections, with the place of each node filled in.

        A plain list of rows becomes the one anonymous section, so that everything below
        reads sections only and no line of code asks which shape the caller gave.

        Args:
            source: The rows of a plain list, or the sections of a grouped one.
        """
        sections = (
            [ContactSection(rows=source)]
            if source and isinstance(source[0], ContactRow)
            else [ContactSection()]
            if not source
            else list(source)  # type: ignore[arg-type]
        )
        self._sections = [
            dataclasses.replace(sec, rows=self._with_places(list(sec.rows))) for sec in sections
        ]
        #: Every row of every section, for the measurements that the whole list shares: the
        #: width of the name lane, the width of the lock column, and the width of a text
        #: lane. The columns must stand in one set of lines down the page, so each one is
        #: measured against every row and not against the section that holds it.
        self._contact_rows = [row for sec in self._sections for row in sec.rows]

    def _compose_items(self) -> list:
        """The lead rows, the column header with the sort, the sections, the tail rows.

        The header is drawn one time, above the first section, and it stays pinned at the
        top of the list: its lane names mean the same thing in each section. The heading of
        a section pins under it while that section scrolls. Thus the user can always read
        both which block a row is in and which column each cell is.

        Inside a section, the rows of our node are first and stay first, whatever the sort.
        Only the block below them changes order (refer to :func:`_ordered`). The ``extra``
        rows of a section follow its contacts, and the tail rows (the archive actions of the
        Contacts screen) end the whole list, after every section.
        """
        items: list = list(self._lead)
        # The text lanes are as wide as the widest value that the rows have now. A change of
        # the rows (a place that was found) can make a lane wider.
        self._lanes = _sized(self._declared_lanes, self._contact_rows)
        lock_w = _lock_lane_width(self._contact_rows, width_note=self._width_note)
        grouped = any(sec.heading for sec in self._sections)
        # In a list that pans, the header pans with the rows, and it holds the same head
        # still. A grouped list pins it for the full page, because the headings below it are
        # the landmarks. A plain list has no other landmark, so there the header is one.
        items.append(
            Separator(
                _header(self._name_w, self._sort, self._lanes, lock_w),
                heading=not grouped,
                pinned=grouped,
                pans=self._pan_table,
                hscroll_from=self._anchor,
            )
        )
        for section in self._sections:
            if not section.rows and not section.empty and not section.extra:
                continue
            if section.heading:
                items.append(section_heading(section.heading))
            if not section.rows and section.empty:
                items.append(Separator(section.empty, style="muted"))
            pinned = [row for row in section.rows if row.you]
            rest = [row for row in section.rows if not row.you]
            for row in (*pinned, *_ordered(rest, self._sort, self._lanes)):
                text = _lane(
                    row,
                    self._name_w,
                    self._prefix_bytes,
                    self._hash_w,
                    self._lanes,
                    lock_w,
                    width_note=self._width_note,
                )
                if section.selectable:
                    items.append(
                        Choice(
                            text,
                            row.value,
                            pans=self._pan_table,
                            hscroll_from=self._anchor,
                        )
                    )
                else:
                    # A separator gets the full width, and a choice gets it less the
                    # pointer column. The pad puts the row in the lanes of the rows that
                    # the highlight walks, and the pan holds the same two cells still.
                    padded = Text("  ", no_wrap=True, overflow="ellipsis")
                    padded.append_text(text)
                    items.append(Separator(padded, pans=self._pan_table, hscroll_from=self._anchor))
            items.extend(section.extra)
        items.extend(self._tail)
        return items

    def update_rows(self, rows: list[ContactRow] | Sequence[ContactSection]) -> None:
        """Replace the contact lanes in place, and keep the position of the user.

        This is the counterpart of
        :meth:`~meshterm.ui.tui.select.SelectScreen.replace_items` for a list whose *lanes*
        are data. The ``TRACED`` column of the Trace-target picker changes its age when a
        trace that the picker started comes back, and the list is sorted by that column.
        This method composes and sorts the rows again, and puts the highlight back on the
        same contact, wherever the new order put it. Thus the node that was traced last
        goes to the top, and the highlight goes with it. The typed filter and the sort do
        not change.

        Use it for a lane that changed. A contact that is *gone* is the case for a rebuild
        (refer to :func:`~meshterm.ui.contacts_screen.open_contacts`), because the row that
        the list kept a position in no longer exists.

        Args:
            rows: The lane data of each contact, as :meth:`__init__` accepts it: one block
                of rows, or the sections of a grouped list.
        """
        self._set_rows(rows)
        self._rebuild()

    def _with_places(self, rows: list[ContactRow]) -> list[ContactRow]:
        """The rows with the place of each node from the place service, if the list has one.

        The key of the row finds the place. A row without a full key uses the key prefix of
        its contact. A node with no known place gets ``None``, and its lane shows a faint
        ``—``.
        """
        if self._places is None:
            return rows
        filled = []
        for row in rows:
            key = row.key or getattr(row.value, "key_prefix", None)
            place = self._places.get(key) if key else None
            label = (place.label or None) if place is not None else None
            filled.append(dataclasses.replace(row, place=label))
        return filled

    def _rebuild(self) -> None:
        """Rebuild the rows for the current sort and width, with the highlight on its contact."""
        current = self._current_choice()
        keep = current.value if current is not None else None
        self._items = self._compose_items()
        self._reselect(keep)

    def _reselect(self, value: object) -> None:
        """Move the highlight back to the choice with ``value`` (or else clamp it in range)."""
        choices = self._choices()
        for i, choice in enumerate(choices):
            if choice.value == value:
                self._index = i
                return
        self._index = max(0, min(self._index, len(choices) - 1)) if choices else 0

    def _widest_name(self, width_note: bool | None = None) -> int:
        """The width in cells of the widest rendered name, in all the lanes of the list.

        The name lane has the width of its content, not of the terminal. Thus the columns
        stay at the left, and do not move apart when the window becomes wider. The
        measurement includes the usual rows (``unknown`` for a row without a name, as the
        row renders it), the name of each row of our node with its ``(you)`` tag, and the
        name of each narrow node with its ``(⚠ 1 byte)`` note, so that each tag always fits.
        """
        width_note = self._width_note if width_note is None else width_note
        widths = [cell_len("unknown")]
        for row in self._contact_rows:
            if row.you:
                widths.append(
                    cell_len(row.name) + cell_len(_YOU_TAG) if row.name else cell_len("you")
                )
            else:
                widths.append(
                    cell_len(row.name or "unknown")
                    + cell_len(_name_note(row, width_note=width_note))
                )
        return max(widths)

    def _lane_widths(self, width: int) -> tuple[int, int]:
        """The widths of the name lane and the key lane, for a terminal ``width`` cells wide.

        The name lane has the width of its content (refer to :meth:`_widest_name`), so it
        does not move when the window becomes wider. It becomes narrower only when a very
        long name makes the key lane narrower than its :data:`_HASH_MIN` minimum. The key
        lane then gets all the width that the fixed lanes and the name lane leave. Thus
        keys show as fully as they fit: the 12 hex digits of a key prefix from stored
        history with free space, and a 64-hex key cut with an ellipsis to fit the lane.

        Each declared lane adds its width and gap to the fixed lead. Thus a list without
        two of the lanes (the Archived list) gives both widths back to the key.

        A list that pans cuts nothing. Its name lane is the widest name, and its key lane is
        the longest key, whatever the width of the terminal.
        """
        if self._pan_table:
            keys = (len(row.key.lower().removeprefix("0x")) for row in self._contact_rows)
            return self._widest_name(), max(_HASH_MIN, *keys, 0)
        lead = (
            _LEAD
            + _lock_lane_width(self._contact_rows, width_note=self._width_note)
            + sum(_GAP + lane.width for lane in _sized(self._declared_lanes, self._contact_rows))
        )
        name_cap = max(_NAME_MIN, width - lead - _HASH_MIN)
        name_w = max(_NAME_MIN, min(self._widest_name(), name_cap))
        hash_w = max(_HASH_MIN, width - lead - name_w)
        return name_w, hash_w

    def _fits_width_notes(self, width: int) -> bool:
        """Whether the name lane can hold the ``(⚠ 1 byte)`` notes on a terminal this wide.

        The note says in words what the bare ``⚠`` only pointed at, and it costs about
        twelve cells of the name lane. A wide terminal has them. The 53 cells of a handheld
        do not, and there the lane would drop the note and the row would say nothing at all
        about the width. So the list falls back to the mark in its column, which is what the
        column is for: the reader keeps the warning, and the words are on the page of the
        node either way.

        The question is asked of the **list**, and not of one row, so that the rows of one
        paint agree. A row drawn with the note beside two rows drawn with the mark would
        put the same fact in two places in one column of the eye.

        Args:
            width: The width of the terminal in cells.
        """
        if not _width_note_list(self._declared_lanes):
            return False
        if self._pan_table:
            return True  # a list that pans cuts nothing, so the note always fits
        if not any(_name_note(row, width_note=True) for row in self._contact_rows):
            return True  # nothing is narrow: the answer changes no row
        lead = (
            _LEAD
            + _lock_lane_width(self._contact_rows, width_note=True)
            + sum(_GAP + lane.width for lane in _sized(self._declared_lanes, self._contact_rows))
        )
        return self._widest_name(width_note=True) <= max(_NAME_MIN, width - lead - _HASH_MIN)

    def _pinned_head(self, name_w: int, width: int) -> int:
        """The cells of a row that stay still while the table pans, for a terminal ``width`` wide.

        The head is the mark column, the type glyph with its space, and the name. They tell
        the user which contact a row is, so they must not slide away. But a very long name
        could leave no room for the lanes that slide. The head is never more than half of
        the row area. The rest of such a name slides with the lanes, and no cell is lost.
        """
        if not self._pan_table:
            return 0
        head = _lock_lane_width(self._contact_rows, width_note=self._width_note) + 2 + name_w
        return min(head, max(0, (width - 2) // 2))

    def render_body(self, width: int) -> list[str]:
        """Size the name lane to its content and adjust the key lane, then render the list.

        First, read the places again if the finder or the user changed one. The finder
        works in the background, and a place can arrive while this screen is open. The
        service counts its changes, so the list reads again only after a change. The
        highlight, the sort, the filter, and the pan stay (refer to :meth:`update_rows`).
        """
        if self._places is not None and self._places.revision != self._place_rev:
            # The sections, not the flat rows: a grouped list must keep its groups.
            self.update_rows(self._sections)
        # The width notes first: they take cells from the name lane, so the lane is sized
        # after the list knows whether it draws them (refer to :meth:`_fits_width_notes`).
        note = self._fits_width_notes(width)
        was, self._width_note = self._width_note, note
        name_w, hash_w = self._lane_widths(width)
        anchor = self._pinned_head(name_w, width)
        if (name_w, hash_w, anchor, note) != (self._name_w, self._hash_w, self._anchor, was):
            self._name_w, self._hash_w, self._anchor = name_w, hash_w, anchor
            self._rebuild()
        return super().render_body(width)

    def handle(self, action: str, data: str = "") -> None:
        """Change the sort with the Ctrl+arrow keys. The base list handles all other actions."""
        if action == "ctrl_left":
            self._sort.move(-1)
            self._rebuild()
        elif action == "ctrl_right":
            self._sort.move(1)
            self._rebuild()
        elif action == "ctrl_up":
            if not self._sort.ascending:
                self._sort.ascending = True
                self._rebuild()
        elif action == "ctrl_down":
            if self._sort.ascending:
                self._sort.ascending = False
                self._rebuild()
        else:
            super().handle(action, data)
