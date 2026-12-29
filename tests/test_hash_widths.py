# SPDX-License-Identifier: Apache-2.0
"""Tests for the path-hash width of a node: how many bytes of a key it routes on.

The width is the top two bits of the path byte of a MeshCore header, and the node that
starts a packet writes it from its own setting. These tests cover the three layers that
carry it: the packet log that stores it, the read model that compares a node against our
own radio, and the two places that show the answer (the sender chip of a chat and the
``hashes`` row of the node page).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from meshterm.core.models import Observation, utcnow
from meshterm.persistence.repository import Repository
from meshterm.services.hash_widths import HashWidths, from_repo
from tests.conftest import plain as _strip_ansi  # the only strip-and-join screen reader

EARLY = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
LATE = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def repo(tmp_path: Path) -> Repository:
    """A Repository on a temporary database. It closes when the test ends."""
    r = Repository(tmp_path / "test.db")
    yield r
    r.close()


def _advert(node: str, width: int, when: datetime, *, typename: str = "ADVERT") -> Observation:
    """One stored packet of ``node``, whose header declares ``width`` bytes of hash."""
    return Observation(
        node=node,
        kind="packet",
        observed_at=when,
        path="",
        raw={"payload_typename": typename, "path_hash_size": width},
    )


def test_the_newest_advert_of_a_node_gives_the_width_that_it_routes_on(
    repo: Repository,
) -> None:
    """A node can change the setting, so the answer is what its newest advert declares."""
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("aa11bb22cc33", 1, EARLY))
    repo.record_observation(run, _advert("aa11bb22cc33", 3, LATE))
    repo.record_observation(run, _advert("dd44ee55ff66", 2, EARLY))

    assert repo.node_hash_sizes() == {"aa11bb22cc33": 3, "dd44ee55ff66": 2}
    assert repo.node_hash_sizes(node="dd44ee55ff66") == {"dd44ee55ff66": 2}


def test_only_an_advert_attributes_a_width_to_a_node(repo: Repository) -> None:
    """Each other class is relayed by nodes that did not write the field.

    An advert names its own originator (``adv_key``), so the width on it is that node's.
    A channel packet names nobody, and its width belongs to whoever started it.
    """
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("aa11bb22cc33", 1, EARLY, typename="GRP_TXT"))

    assert repo.node_hash_sizes() == {}


def test_a_width_outside_the_two_bit_field_is_not_stored(repo: Repository) -> None:
    """The field holds 1 to 4. Anything else is noise, and noise must not read as a fault."""
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("aa11bb22cc33", 9, LATE))

    assert repo.node_hash_sizes() == {}


def test_a_replayed_packet_reads_its_width_like_a_live_one(repo: Repository) -> None:
    """The stored row puts the width back under the key that the library uses."""
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("aa11bb22cc33", 2, LATE))

    stored = repo.recent_observations(since=EARLY)
    assert [o.raw and o.raw.get("path_hash_size") for o in stored] == [2]


def test_a_node_under_our_own_width_is_narrow() -> None:
    """Our setting stands in for the local convention: our radio already agrees with the mesh."""
    widths = HashWidths(ours=3, by_prefix={"aa11bb22": 1, "dd44ee55": 3, "bb22cc33": 4})

    assert widths.narrow("aa11bb22cc33") is True
    assert widths.narrow("dd44ee55ff66") is False  # the same as ours
    assert widths.narrow("bb22cc33dd44") is False  # wider than ours: we are the narrow one


def test_nothing_is_narrow_without_both_widths() -> None:
    """A width that MeshTerm never heard is absent, and absent is not narrow."""
    widths = HashWidths(ours=3, by_prefix={"aa11bb22": 1})

    assert widths.narrow(None) is False
    assert widths.narrow("ff99ff99ff99") is False  # never heard it advertise
    assert widths.narrow("aa11") is False  # too short to answer for one node
    assert HashWidths(ours=0, by_prefix={"aa11bb22": 1}).narrow("aa11bb22cc33") is False


def test_a_prefix_that_two_nodes_of_different_widths_share_answers_for_nobody(
    repo: Repository,
) -> None:
    """MeshTerm never picks between two claimants, and a mark on the wrong node is worse."""
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("aa11bb22ccff", 1, LATE))
    repo.record_observation(run, _advert("aa11bb22cc00", 3, LATE))

    widths = from_repo(repo, ours=3)
    assert widths.width_of("aa11bb22ccff") is None
    assert widths.narrow("aa11bb22ccff") is False


def test_the_preview_chip_wears_the_warn_mark_after_the_name(powerline) -> None:
    """The place before the name belongs to the padlock and the archive mark.

    A one-line preview shares its row with the body of the newest message, so there the
    chip keeps the bare mark. A transcript has the whole row, and it writes the width in
    words instead (refer to
    :func:`test_the_chat_writes_the_width_right_of_the_author_chip`).
    """
    from meshterm.ui.marks import LOCK_ICON
    from meshterm.ui.widgets import author_chip, chip_fields, narrow_hash_mark

    powerline(True)
    mark = narrow_hash_mark()
    plain = author_chip("Lakeside", "a1b2c3d4").plain
    narrow = author_chip("Lakeside", "a1b2c3d4", narrow=True).plain
    both = author_chip("Lakeside", "a1b2c3d4", locked=True, narrow=True).plain

    assert mark not in plain
    assert chip_fields("Lakeside", mark) in narrow
    # A lock and a narrow hash are not exclusive, so the chip carries the two at once.
    assert chip_fields(LOCK_ICON, "Lakeside", mark) in both
    # With a width, the field says the number, because the field has room for the words.
    wide = author_chip("Lakeside", "a1b2c3d4", narrow=True, width=1).plain
    assert chip_fields("Lakeside", f"{mark} 1 byte") in wide


def test_the_mark_takes_the_colour_of_the_label(powerline) -> None:
    """An annotation in a chip is the label colour throughout, so the shape carries the warning."""
    from meshterm.ui.marks import NARROW_HASH_MARK
    from meshterm.ui.widgets import author_chip

    powerline(True)
    chip = author_chip("Lakeside", "a1b2c3d4", narrow=True)
    styles = {
        str(span.style)
        for span in chip.spans
        if NARROW_HASH_MARK in chip.plain[span.start : span.end]
    }

    assert all("warn" not in style for style in styles)


def test_the_node_page_row_names_the_two_widths() -> None:
    """The row is the page that the mark on a sender chip points at."""
    from meshterm.ui.node_detail_screen import _hash_width_text
    from meshterm.ui.widgets import narrow_hash_mark

    assert _hash_width_text(1, 3).plain == f"{narrow_hash_mark()} 1 byte  ·  we route on 3"
    assert _hash_width_text(3, 3).plain == "3 bytes"
    assert _hash_width_text(4, 3).plain == "4 bytes  ·  we route on 3"
    assert _hash_width_text(2, 0).plain == "2 bytes"  # no device: state it, compare nothing


def test_the_chat_writes_the_width_right_of_the_author_chip(powerline) -> None:
    """The transcript says the width one time for the group, not after each time.

    The bare mark says that something is wrong without saying what, so the header of the
    group states the number in words (JP, 2026-12-22). It is on the page to the right of
    the chip, and never inside it: the chip is the author, and the width is a reading about
    the author.
    """
    from meshterm.core.models import ChatMessage, Conversation
    from meshterm.ui.chat import ChatScreen
    from meshterm.ui.marks import FIELD_MARK
    from meshterm.ui.oklab import midpoint
    from meshterm.ui.widgets import (
        chip_fields,
        narrow_hash_mark,
        narrow_hash_note,
        narrow_hash_words,
    )

    powerline(True)

    class _Session:
        def invalidate(self) -> None:
            """A paint request that goes nowhere: the test renders the screen itself."""

    conversation = Conversation(label="#public", is_channel=True, channel_idx=0)
    messages = [
        ChatMessage(text="Olivier.T: first", is_channel=True, channel_idx=0),
        ChatMessage(text="Olivier.T: second", is_channel=True, channel_idx=0),
    ]
    screen = ChatScreen(
        conversation,
        messages,
        send=None,
        names={},
        session=_Session(),
        key_of=lambda name: "a1b2c3d4" if name == "Olivier.T" else None,
        widths=HashWidths(ours=3, by_prefix={"a1b2c3d4": 1}),
    )
    text = _strip_ansi("\n".join(screen._render_grouped(72)))

    assert text.count(narrow_hash_mark()) == 1
    assert chip_fields("Olivier.T", narrow_hash_words(1)) in text

    # The width is a field of the chip, with a vertical bar between it and the name. The bar
    # is never a chevron, which this app keeps for the step to the next node.
    header = screen._group_header("Olivier.T", messages[0])
    assert narrow_hash_note(1) not in header.plain  # no parentheses: the fence brackets it
    assert FIELD_MARK in header.plain

    # The fence stands a step back from the words: a chip draws it in the colour of a thin
    # seam, halfway between the label and the fill, and not in the ink of the label.
    fence = next(s for s in header.spans if header.plain[s.start] == FIELD_MARK)
    label = next(s for s in header.spans if header.plain[s.start : s.end].strip() == "Olivier.T")
    ink, fill = label.style.removeprefix("bold ").split(" on ")
    assert fence.style == f"{midpoint(ink, fill)} on {fill}"


def test_the_messages_list_marks_the_author_of_its_preview(powerline) -> None:
    """The list and the chat name the same authors, so the mark cannot be on one alone."""
    from meshterm.core.models import ChatMessage
    from meshterm.tools.chat import _preview_text
    from meshterm.ui.widgets import narrow_hash_mark

    widths = HashWidths(ours=3, by_prefix={"a1b2c3d4": 1, "d4e5f6a7": 3})
    narrow = ChatMessage(text="Olivier.T: hello", is_channel=True, channel_idx=0)
    wide = ChatMessage(text="Mathilde: hello", is_channel=True, channel_idx=0)
    key_of = {"Olivier.T": "a1b2c3d4", "Mathilde": "d4e5f6a7"}.get

    for draws_chips in (True, False):
        powerline(draws_chips)
        mark = narrow_hash_mark()
        assert mark in _preview_text(narrow, key_of, widths=widths).plain
        assert mark not in _preview_text(wide, key_of, widths=widths).plain
        # With no widths at hand (no device), the list reads exactly as it did before.
        assert mark not in _preview_text(narrow, key_of).plain


def test_the_hash_widths_page_marks_a_narrow_contact_last_in_its_column() -> None:
    """None of the four marks excludes another: each says a different thing about one node.

    The page with the ``BYTES`` lane is the one list that keeps the mark in the column. Each
    other list writes the width after the name instead (refer to
    :func:`test_the_contacts_list_writes_the_width_after_the_name`).
    """
    from meshterm.ui.contactlist import ContactRow, _row_marks
    from meshterm.ui.marks import LOCK_ICON, MANAGED_ICON, MUTED_ICON
    from meshterm.ui.widgets import narrow_hash_mark

    plain_row = ContactRow(value=1, name="Mathilde")
    narrow_row = ContactRow(value=2, name="Olivier.T", narrow=True)
    every = ContactRow(value=3, name="Steve K.", locked=True, managed=True, muted=True, narrow=True)

    assert _row_marks(plain_row) == ""
    assert _row_marks(narrow_row) == narrow_hash_mark()
    assert _row_marks(every).endswith(narrow_hash_mark())
    assert [c in _row_marks(every) for c in (LOCK_ICON, MANAGED_ICON, MUTED_ICON)] == [True] * 3


def test_the_mark_column_draws_the_narrow_mark_in_warn() -> None:
    """The three marks that the user sets are emoji. The warn mark is text, so it needs a style."""
    from meshterm.ui.contactlist import ContactRow, _lock_cell, _lock_lane_width
    from meshterm.ui.marks import NARROW_HASH_MARK

    row = ContactRow(value=1, name="Olivier.T", narrow=True)
    cell = _lock_cell(row, _lock_lane_width([row]))
    styles = [str(span.style) for span in cell.spans if cell.plain[span.start : span.end].strip()]

    assert NARROW_HASH_MARK in cell.plain
    assert styles == ["warn"]


def test_the_contacts_list_writes_the_width_after_the_name() -> None:
    """A list with no ``BYTES`` lane says the number, and gives the mark column up for it.

    The note is **not coloured** (JP, 2026-12-22): it follows a name in the hue of its node,
    so a second colour on the same lane would read as part of the name.
    """
    from meshterm.ui.contactlist import (
        CONTACTS_LANES,
        HASH_WIDTH_LANES,
        ContactRow,
        _lane,
        _lock_lane_width,
        _row_marks,
    )
    from meshterm.ui.marks import NARROW_HASH_MARK
    from meshterm.ui.widgets import narrow_hash_mark, narrow_hash_note

    row = ContactRow(value=1, name="Olivier.T", key="a1b2c3d4", narrow=True, width=1)
    text = _lane(row, 30, 1, 12, CONTACTS_LANES, _lock_lane_width([row], width_note=True))

    assert f"Olivier.T  {narrow_hash_note(1)}" in text.plain
    assert text.plain.count(NARROW_HASH_MARK) == 1
    # The mark column gives the mark up, so the note never says the same thing twice.
    assert _row_marks(row, width_note=True) == ""
    assert _lock_lane_width([row], width_note=True) == 0
    # The sign keeps its amber, and the words of the note stay plain: a second colour on
    # them would read as part of the name (JP, 2026-12-22).
    mark = narrow_hash_mark()
    assert {str(s.style) for s in text.spans if text.plain[s.start : s.end] == mark} == {"warn"}
    words = [s for s in text.spans if "byte" in text.plain[s.start : s.end]]
    assert all(str(s.style) in {"none", ""} for s in words)

    # The page that has the lane states the width there, so it writes no note at all.
    page = _lane(row, 30, 1, 12, HASH_WIDTH_LANES, _lock_lane_width([row]))
    assert narrow_hash_note(1) not in page.plain
    assert page.plain.count(NARROW_HASH_MARK) == 1


def test_a_narrow_row_with_no_width_writes_no_note() -> None:
    """The note is the number. With no number there is nothing to write, and no mark either."""
    from meshterm.ui.contactlist import CONTACTS_LANES, ContactRow, _lane, _lock_lane_width
    from meshterm.ui.marks import NARROW_HASH_MARK

    row = ContactRow(value=1, name="Olivier.T", key="a1b2c3d4", narrow=True)
    text = _lane(row, 30, 1, 12, CONTACTS_LANES, _lock_lane_width([row], width_note=True))

    assert NARROW_HASH_MARK not in text.plain


def _width_row(name: str, width: int, **kw):
    """One row of the Hash widths page, with a key that gives the name its hue."""
    from meshterm.ui.hashwidths_screen import WidthRow

    node_id = f"{abs(hash(name)) % (16**12):012x}"
    return WidthRow(width=width, name=name, key=node_id, node_id=node_id, **kw)


def test_the_hash_widths_page_groups_the_nodes_by_width() -> None:
    """The heading says the width and how it compares to ours: a number alone says nothing."""
    from meshterm.ui.hashwidths_screen import hash_widths_screen

    rows = [
        _width_row("Olivier.T", 1),
        _width_row("Steve K.", 2),
        _width_row("Mathilde", 3),
        _width_row("Alex Base", 3, you=True),
        _width_row("Future", 4),
    ]
    text = _strip_ansi(hash_widths_screen(rows, ours=3).render_body(72))

    assert "1 byte  ·  narrower than us" in text
    assert "2 bytes  ·  narrower than us" in text
    assert "3 bytes  ·  the same as us" in text
    assert "4 bytes  ·  wider than us" in text
    # Our own node leads the group of its own width: it is what the others are measured by.
    assert text.index("Alex Base") < text.index("Mathilde")


def test_the_histogram_names_the_step_of_our_own_radio() -> None:
    """The page says where we sit before it says anything about anybody else."""
    from meshterm.ui.hashwidths_screen import hash_widths_screen

    text = _strip_ansi(hash_widths_screen([_width_row("Mathilde", 3)], ours=3).render_body(72))

    assert "3 bytes  ·  ours" in text
    # A width under the widest in use has a step even where no node uses it: an absent step
    # cannot answer the question "is anybody still on one byte?". A width above it has none
    # (refer to :func:`~meshterm.ui.hashwidths_screen._steps`).
    for words in ("1 byte", "2 bytes"):
        assert words in text
    assert "4 bytes" not in text


def test_a_mesh_above_our_width_blames_our_own_radio() -> None:
    """A clear majority above us is the mesh telling us that the odd node is ours."""
    from meshterm.ui.hashwidths_screen import own_width_note
    from meshterm.ui.widgets import narrow_hash_mark

    mesh = [_width_row(f"n{i}", 3) for i in range(6)]
    assert own_width_note(mesh, ours=1) == (
        f"{narrow_hash_mark()} most nodes route on 3 bytes — this radio is on 1 byte"
    )
    assert own_width_note(mesh, ours=3) is None
    assert own_width_note(mesh[:2], ours=1) is None  # too few nodes to judge
    assert own_width_note(mesh, ours=0) is None  # no width of our own to compare


def test_the_page_opens_with_nothing_on_record() -> None:
    """A screen must open and say why it is empty, never fail to open."""
    from meshterm.ui.hashwidths_screen import hash_widths_screen

    text = _strip_ansi(hash_widths_screen([], ours=3).render_body(72))

    assert "nothing heard yet" in text


def test_the_cli_states_our_own_width_outside_the_table() -> None:
    """A radio never hears itself, so our node is a fact about this device, not a row."""
    from meshterm.tools.hashwidths import _facts, _listing

    rows = [_width_row("Olivier.T", 1), _width_row("Mathilde", 3), _width_row("Us", 3, you=True)]
    facts, listing = _facts(rows, 3), _listing(rows, 3)

    assert facts.values == {"ours_bytes": 3, "nodes": 2, "narrower": 1}
    assert [r["node"].name for r in listing.rows] == ["Olivier.T", "Mathilde"]
    assert [r["narrower"] for r in listing.rows] == [True, False]


def test_the_history_gives_back_the_width_of_a_relayed_advert(tmp_path: Path) -> None:
    """Each hop of a stored path is the width in bytes, so a relayed advert never lost it.

    Version 25 started keeping the width, and its first build read only the adverts heard
    after the upgrade. The relay paths of five months of history were already on disk.
    """
    import sqlite3

    repo = Repository(tmp_path / "old.db")
    run = repo.start_run("monitor", {})
    # Three adverts as version 24 stored them: the hops, and no width of their own.
    repo.record_observation(run, _advert("aa11bb22cc33", 1, EARLY))  # one hop of 1 byte
    repo.record_observation(run, _advert("dd44ee55ff66", 3, EARLY))  # one hop of 3 bytes
    repo.record_observation(run, _advert("bb22cc33dd44", 2, LATE))  # heard direct: no hops
    with sqlite3.connect(tmp_path / "old.db") as conn:
        conn.execute("UPDATE observations SET path = 'a1' WHERE node = 'aa11bb22cc33'")
        conn.execute("UPDATE observations SET path = 'a1b2c3,d4e5f6' WHERE node = 'dd44ee55ff66'")
        conn.execute("UPDATE observations SET path = '' WHERE node = 'bb22cc33dd44'")
        conn.execute("UPDATE observations SET hash_size = NULL")
        conn.execute("UPDATE schema_meta SET value = '25' WHERE key = 'version'")
    repo.close()

    repo = Repository(tmp_path / "old.db")
    try:
        # The two relayed adverts come back. The one we heard direct cannot: its header was
        # the only place that carried the width, and nothing stored it.
        assert repo.node_hash_sizes() == {"aa11bb22cc33": 1, "dd44ee55ff66": 3}
    finally:
        repo.close()


def test_the_history_recovers_no_width_from_another_payload_class(tmp_path: Path) -> None:
    """A relayed channel packet carries the width of whoever started it, and names nobody."""
    import sqlite3

    repo = Repository(tmp_path / "old.db")
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("aa11bb22cc33", 1, EARLY, typename="GRP_TXT"))
    with sqlite3.connect(tmp_path / "old.db") as conn:
        conn.execute("UPDATE observations SET path = 'a1b2c3'")
        conn.execute("UPDATE observations SET hash_size = NULL")
        conn.execute("UPDATE schema_meta SET value = '25' WHERE key = 'version'")
    repo.close()

    repo = Repository(tmp_path / "old.db")
    try:
        assert repo.node_hash_sizes() == {}
    finally:
        repo.close()


def test_the_sort_works_inside_each_width_section() -> None:
    """The sections are the landmarks, and the columns order the rows inside one of them.

    The page groups the nodes by width (JP, 2026-12-22), so a sort can never move a node
    into another group. It changes the order inside each group at the same time, because one
    sort state and one column header serve the whole page.
    """
    from datetime import timedelta

    from meshterm.ui.hashwidths_screen import hash_widths_screen

    now = utcnow()
    rows = [
        _width_row("Anne", 1, last_seen=now - timedelta(hours=9)),
        _width_row("Zoe", 1, last_seen=now - timedelta(minutes=2)),
        _width_row("Bob", 3, last_seen=now - timedelta(hours=9)),
        _width_row("Yanis", 3, last_seen=now - timedelta(minutes=2)),
    ]
    screen = hash_widths_screen(rows, ours=3)

    by_name = _strip_ansi(screen.render_body(72))
    assert by_name.index("Anne") < by_name.index("Zoe")
    assert by_name.index("Bob") < by_name.index("Yanis")

    screen.handle("ctrl_right")  # NAME -> HEARD, the most recently heard first
    by_heard = _strip_ansi(screen.render_body(72))
    assert by_heard.index("Zoe") < by_heard.index("Anne")
    assert by_heard.index("Yanis") < by_heard.index("Bob")
    # Each node is still under the heading of its own width.
    one, three = by_heard.index("1 byte  ·  narrower"), by_heard.index("3 bytes  ·  the same")
    assert one < by_heard.index("Zoe") < by_heard.index("Anne") < three
    assert three < by_heard.index("Yanis") < by_heard.index("Bob")


def test_the_page_ends_each_row_on_the_key() -> None:
    """The key is the last column, and our own row states the width that we route on.

    A radio never hears itself, so the row of our node draws a faint ``—`` in each lane that
    measures what MeshTerm received. Its width is not such a lane: it is a fact about this
    device that MeshTerm reads from the radio, so the lane draws it
    (:attr:`~meshterm.ui.contactlist.ContactLane.self_value`).
    """
    from meshterm.ui.hashwidths_screen import hash_widths_screen

    rows = [_width_row("Mathilde", 1), _width_row("Alex Base", 3, you=True)]
    rendered = hash_widths_screen(rows, ours=3).render_body(200)
    lines = [_strip_ansi([line]) for line in rendered]

    header = next(line for line in lines if "NAME" in line)
    assert header.split()[-1] == "KEY"
    ours = next(line for line in lines if "Alex Base" in line)
    assert ours.split()[-3:-1] == ["3", "—"]  # our width, then no heard age


def test_the_title_leaves_room_for_the_way_out_on_the_picocalc() -> None:
    """The title bar of the handheld keeps ``Esc back`` beside the title of the page.

    That bar is the whole frame of the PicoCalc, and there is no footer hint under it, so
    the tail of the bar is the one place that says how to leave. A long title takes those
    cells: the bar gives its tail away before it cuts a title
    (:func:`~meshterm.ui.tui.frame._title_bar`), so a title of more than 35 cells leaves
    the reader with no statement that Esc leaves. The title therefore says how many nodes
    are narrower than us, and leaves the total to the histogram under it.
    """
    from rich.text import Text

    from meshterm.platforms import PICOCALC_LYRA, REGULAR, set_platform
    from meshterm.ui.hashwidths_screen import hash_widths_screen
    from meshterm.ui.tui import frame

    set_platform(PICOCALC_LYRA)
    try:
        # Four digits in each count, which is more nodes than a mesh of radios ever holds.
        rows = [_width_row(f"N{i}", 1) for i in range(1000)]
        rows += [_width_row(f"W{i}", 3) for i in range(1000)]
        screen = hash_widths_screen(rows, ours=3)
        screen.note_viewport(22)

        assert len(screen.title) <= 35, f"the title is {len(screen.title)} cells: {screen.title!r}"
        bar = frame.compose_base(Text(""), screen, screen.footer_hint, 53, 26).split("\n")[0]
        assert _strip_ansi([bar]).endswith("Esc back"), f"the way out was lost: {bar!r}"
    finally:
        set_platform(REGULAR)


def test_the_histogram_drops_a_width_above_the_widest_in_use() -> None:
    """A step of zero under the top answers a question. One above it answers nothing.

    ``1 byte  0`` says that nobody is behind any more, which is what the reader came to
    find out, so the step stays. ``4 bytes  0`` says that nobody has moved to four bytes,
    which the steps under it already say, so the row is a line of the screen that states
    nothing and it goes.
    """
    from meshterm.ui.hashwidths_screen import hash_widths_screen

    on_three = [_width_row("Mathilde", 3), _width_row("Olivier.T", 3)]
    text = _strip_ansi(hash_widths_screen(on_three, ours=3).render_body(72))
    assert "1 byte" in text  # nobody is behind, and that is worth a step
    assert "2 bytes" in text
    assert "3 bytes" in text
    assert "4 bytes" not in text

    # One node on four bytes brings the step back, with each width under it.
    text = _strip_ansi(
        hash_widths_screen([*on_three, _width_row("Ahead", 4)], ours=3).render_body(72)
    )
    assert "4 bytes" in text


def test_our_own_width_is_always_a_step_of_the_histogram() -> None:
    """The page says where we sit, so our width is a step even where no node carries it."""
    from meshterm.ui.hashwidths_screen import hash_widths_screen

    rows = [_width_row("Mathilde", 1), _width_row("Olivier.T", 1)]
    text = _strip_ansi(hash_widths_screen(rows, ours=4).render_body(72))
    assert "4 bytes  ·  ours" in text


def test_a_narrow_terminal_keeps_the_mark_in_the_column() -> None:
    """The note costs about twelve cells of the name lane, and 53 cells do not have them.

    The handheld would drop the note and say nothing at all about the width, so the list
    falls back to the mark that its column is for. Every row of one paint agrees, so the
    same fact is never in two places in one column of the eye.
    """
    import re

    from meshterm.ui.contactlist import (
        CONTACTS_LANES,
        SORT_COLUMNS,
        ContactListScreen,
        ContactRow,
        ContactSection,
    )
    from meshterm.ui.marks import NARROW_HASH_MARK
    from meshterm.ui.widgets import ContactsSort, narrow_hash_note

    rows = [
        ContactRow(value=1, name="Olivier.T", key="a1b2c3d4e5f6", narrow=True, width=1),
        ContactRow(value=2, name="Mathilde", key="d4e5f6a7b8c9"),
    ]

    def _plain(width: int) -> str:
        screen = ContactListScreen(
            "Contacts",
            sections=[ContactSection(rows=rows)],
            prefix_bytes=1,
            lanes=CONTACTS_LANES,
            sort=ContactsSort.from_name("name", SORT_COLUMNS),
        )
        return re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(screen.render_body(width)))

    wide = _plain(72)
    assert narrow_hash_note(1) in wide

    handheld = _plain(53)
    assert narrow_hash_note(1) not in handheld
    assert handheld.count(NARROW_HASH_MARK) == 1


def test_the_warn_mark_follows_the_font_of_the_terminal(monkeypatch) -> None:
    """A patched Nerd Font draws a filled triangle. A coder font draws a hollow outline.

    The Unicode ``⚠`` has a text presentation and an emoji presentation, and a terminal
    draws the text one. A coder font makes that a small hollow outline, which is faint
    beside the filled marks around it (JP, 2026-12-22). The selector ``U+FE0F`` would give
    the colour emoji, and would also make the mark two cells wide, which a status mark of
    this app never is. So the mark follows the font instead.
    """
    from rich.cells import cell_len

    from meshterm.ui import widgets
    from meshterm.ui.marks import NARROW_HASH_MARK, NARROW_HASH_MARK_NERD, TEXT_PRESENTATION

    monkeypatch.setattr(widgets, "has_nerd_glyph", lambda char: True)
    assert widgets.narrow_hash_mark() == NARROW_HASH_MARK_NERD
    assert widgets.narrow_hash_note(1) == f"({NARROW_HASH_MARK_NERD} 1 byte)"

    # Without that patch the mark carries the text selector: a font with no "warn" of its
    # own sends the terminal to the emoji font, and a coloured icon is wrong (JP).
    monkeypatch.setattr(widgets, "has_nerd_glyph", lambda char: False)
    plain = NARROW_HASH_MARK + TEXT_PRESENTATION
    assert widgets.narrow_hash_mark() == plain
    assert widgets.narrow_hash_note(1) == f"({plain} 1 byte)"

    # Each mark is one cell, so a lane measures the same whichever font the reader has.
    # The selector is zero cells, so it adds nothing to the one the mark takes.
    assert cell_len(NARROW_HASH_MARK) == cell_len(NARROW_HASH_MARK_NERD) == cell_len(plain) == 1


def test_a_handheld_never_draws_the_nerd_font_mark() -> None:
    """The font of a handheld is the one this app installs or draws, with no Nerd glyph.

    The font that the emulator draws has the two rounded caps of a path, so it reports
    ``full`` powerline coverage. But ``full`` there says nothing about the other glyphs
    of a Nerd Font patch. Thus the mark asks the inventory of the font for its own
    glyph, and the gate that picks the Nerd glyph cannot open on a handheld. The font
    inventory test (``tests/test_theme16.py``) is the second net under this one.

    The text selector that the mark carries never reaches the console either: the fold at
    the render boundary removes each zero-width character, so the font needs no glyph
    for it.
    """
    from meshterm import platforms
    from meshterm.ui import termfont
    from meshterm.ui.marks import NARROW_HASH_MARK, NARROW_HASH_MARK_NERD, TEXT_PRESENTATION
    from meshterm.ui.theme import fold_text
    from meshterm.ui.widgets import narrow_hash_mark

    handhelds = [platform for platform in platforms.ALL_PLATFORMS if platform.font]
    # A terminal owns its own font, and the user chooses it. A handheld has one font for
    # each way that its display is drawn.
    for platform in [*handhelds, *(platforms.in_full_colour(each) for each in handhelds)]:
        platforms.set_platform(platform)
        assert termfont.has_nerd_glyph(NARROW_HASH_MARK_NERD) is False
        assert NARROW_HASH_MARK_NERD not in narrow_hash_mark()
        assert fold_text(narrow_hash_mark()) == NARROW_HASH_MARK
        assert TEXT_PRESENTATION not in fold_text(narrow_hash_mark())


def test_our_own_row_opens_our_node_page_and_never_closes_the_list() -> None:
    """Enter on our own row must open the node page of our node, not leave the page.

    Our radio has no contact record, so the row once carried ``None``. The caller reads
    ``None`` as "the user left", and so the page closed as soon as it opened: our row is
    pinned first, and on a radio that routes narrow it is also in the first section (JP,
    2026-12-23, on the PicoCalc, where our node routes on one byte).
    """
    from meshterm.core.models import Contact
    from meshterm.ui.contactlist import YOU
    from meshterm.ui.hashwidths_screen import WidthRow, hash_widths_screen

    hers = Contact(name="Mathilde", public_key="cd" * 32, key_prefix="cd" * 6)
    rows = [
        WidthRow(width=1, name="us", key="ab" * 32, node_id="ab" * 6, you=True),
        WidthRow(width=3, name="Mathilde", key="cd" * 32, node_id="cd" * 6, contact=hers),
    ]
    screen = hash_widths_screen(rows, ours=1)
    choices = [row for row in screen._rows() if hasattr(row, "value")]

    assert choices[0].value == YOU  # pinned first, in the section of its own width
    assert choices[1].value == hers
    # No row of a page built from real data resolves None, which the caller cannot tell
    # from a cancel. A row that still does leaves the page standing (refer to _open_page).
    assert all(row.value is not None for row in choices)


def _heard(node: str, width: int, route: str, path_len: int, when: datetime = LATE) -> Observation:
    """One stored advert of ``node``, with the route type and the hop count of its header."""
    return Observation(
        node=node,
        kind="packet",
        observed_at=when,
        path="",
        raw={
            "payload_typename": "ADVERT",
            "route_typename": route,
            "path_len": path_len,
            "path_hash_size": width,
        },
    )


def test_a_zero_hop_advert_declares_no_width(repo: Repository) -> None:
    """A zero-hop packet has a path byte of 0, so it reads as 1 byte from any sender.

    MeshCore's ``Mesh::sendZeroHop`` sends a direct packet with the whole path byte at 0,
    and ``Mesh::sendFlood`` writes the width with a count of 0. Thus only the zero-hop 1 is
    unknown. When MeshTerm stored it, a neighbour on 3 bytes whose newest advert was local
    showed as narrow.
    """
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _heard("aa11bb22cc33", 1, "DIRECT", 0))
    repo.record_observation(run, _heard("bb22cc33dd44", 1, "TC_DIRECT", 0))
    repo.record_observation(run, _heard("cc33dd44ee55", 1, "FLOOD", 0))  # a flood heard direct
    repo.record_observation(run, _heard("dd44ee55ff66", 3, "DIRECT", 0))  # not a zero-hop byte

    assert repo.node_hash_sizes() == {"cc33dd44ee55": 1, "dd44ee55ff66": 3}


def test_a_zero_hop_advert_leaves_the_older_width_standing(repo: Repository) -> None:
    """The newest advert with a width wins, so a later local advert hides nothing."""
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _heard("aa11bb22cc33", 3, "FLOOD", 2, EARLY))
    repo.record_observation(run, _heard("aa11bb22cc33", 1, "DIRECT", 0, LATE))

    assert from_repo(repo, ours=3).narrow("aa11bb22cc33") is False
    assert repo.node_hash_sizes() == {"aa11bb22cc33": 3}


def test_the_upgrade_forgets_the_width_of_each_stored_zero_hop_packet(tmp_path: Path) -> None:
    """Versions 25 and 26 stored the 1 of a zero-hop packet. Version 27 clears it, one time."""
    import sqlite3

    repo = Repository(tmp_path / "old.db")
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _heard("aa11bb22cc33", 1, "FLOOD", 0))
    repo.record_observation(run, _heard("bb22cc33dd44", 1, "FLOOD", 0))
    with sqlite3.connect(tmp_path / "old.db") as conn:
        # As version 26 stored them: a local advert at 1 byte, and a flood heard direct.
        conn.execute("UPDATE observations SET route = 'DIRECT' WHERE node = 'aa11bb22cc33'")
        conn.execute("UPDATE schema_meta SET value = '26' WHERE key = 'version'")
    repo.close()

    for _ in range(2):  # a second start finds nothing more to do
        repo = Repository(tmp_path / "old.db")
        try:
            assert repo.node_hash_sizes() == {"bb22cc33dd44": 1}
        finally:
            repo.close()


def test_the_cli_sorts_a_node_with_no_name_after_the_named_nodes() -> None:
    """The id of a node that nothing names is not a name, so it never sorts among them.

    The page draws such a row as ``unknown`` and puts it last in its section. The CLI must
    give the same order, and an id that starts with a digit once sorted before each name.
    """
    from meshterm.tools.hashwidths import _listing
    from meshterm.ui.hashwidths_screen import WidthRow

    rows = [
        WidthRow(width=1, name=None, key="0a" * 6, node_id="0a" * 6),
        _width_row("Zoe", 1),
        _width_row("anne", 1),
        _width_row("Bob", 3),
    ]
    names = [r["node"].name for r in _listing(rows, 3).rows]

    assert names == ["anne", "Zoe", None, "Bob"]


class _WidthDevState:
    """The three device reads of :func:`~meshterm.tools.hashwidths.width_rows`."""

    def __init__(self, contacts, ours: int, self_key: str) -> None:
        self._contacts, self._ours, self._self_key = contacts, ours, self_key

    async def contacts(self):  # noqa: ANN201 - the shape of DeviceState
        return self._contacts

    async def routing_prefix_bytes(self) -> int:
        if not self._ours:
            raise RuntimeError("no device")
        return self._ours

    async def self_info(self) -> dict:
        return {"public_key": self._self_key, "name": "Alex Base"} if self._self_key else {}


async def test_the_rows_put_our_own_node_at_the_width_of_the_radio(repo: Repository) -> None:
    """Our adverts say what we used when we sent them, so the radio gives our row.

    A node that the device holds gets its contact record, and a node that only the log
    names gets a record made from the log, so that Enter opens a node page for each row.
    """
    from types import SimpleNamespace

    from meshterm.core.models import Contact
    from meshterm.tools.hashwidths import width_rows

    ours_key = "ab" * 32
    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert(ours_key[:12], 1, EARLY))  # sent before a change
    repo.record_observation(run, _advert("cd" * 6, 3, LATE))
    repo.record_observation(run, _advert("ef" * 6, 1, LATE))
    hers = Contact(name="Mathilde", public_key="cd" * 32, key_prefix="cd" * 6)
    ctx = SimpleNamespace(repo=repo, devstate=_WidthDevState([hers], 3, ours_key))

    rows, ours = await width_rows(ctx)
    by_id = {row.node_id: row for row in rows}

    assert ours == 3
    assert by_id["ab" * 6].you and by_id["ab" * 6].width == 3
    assert by_id["cd" * 6].contact is hers
    assert by_id["ef" * 6].contact is not None and by_id["ef" * 6].name is None
    assert len(rows) == 3

    # Before the device answers, nothing gives our width, so our node is not a row.
    ctx = SimpleNamespace(repo=repo, devstate=_WidthDevState([], 0, ""))
    rows, ours = await width_rows(ctx)
    assert ours == 0
    assert not any(row.you for row in rows)


async def test_the_cli_has_nothing_to_report_when_only_our_own_width_is_known(
    repo: Repository,
) -> None:
    """Our own node is not a row of the table, so it is not something to report.

    With a radio connected and no stored advert, the table is empty. The exit status once
    counted our own node and said that the command found something.
    """
    from types import SimpleNamespace

    from meshterm.core import exitcodes
    from meshterm.tools.hashwidths import HashWidthsTool

    ctx = SimpleNamespace(repo=repo, ui=None, devstate=_WidthDevState([], 3, "ab" * 32))
    result = await HashWidthsTool().run(ctx, {})

    assert result.summary == {"nodes": 0, "ours": 3, "narrower": 0}
    assert result.exit_code == exitcodes.NO_RESULT

    run = repo.start_run("monitor", {})
    repo.record_observation(run, _advert("cd" * 6, 1, LATE))
    result = await HashWidthsTool().run(ctx, {})

    assert result.summary == {"nodes": 1, "ours": 3, "narrower": 1}
    assert result.exit_code == exitcodes.OK
