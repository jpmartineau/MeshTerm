# SPDX-License-Identifier: Apache-2.0
"""Muting a node: the store, the rule, the two screens, the sweep, and the command line.

A mute silences one node wherever it writes, and takes it out of a conversation that it
shares with others. The tests here hold the parts of that promise that are easy to break:
which identity a mute is addressed by, what it hides and what it keeps, and that a message
which only *mentions* a muted node is never silenced (JP, 2026-12-03).
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console

from meshterm.context import AppContext, Settings
from meshterm.core.admin_store import AdminStore
from meshterm.core.contact_store import ContactStore
from meshterm.core.device_store import DeviceStore
from meshterm.core.models import ChatMessage, Contact, Conversation, Message
from meshterm.core.mute_store import MuteStore
from meshterm.core.mutes import NOBODY, hidden, node_muted, shown, silenced, writer_of_chat
from meshterm.persistence.repository import Repository

#: A full public key and the prefixes that the wire carries for the same node. A direct
#: message gives six bytes, and a room signs a post with four.
BOT_KEY = "c3" * 32
BOT_DM_PREFIX = BOT_KEY[:12]
BOT_POST_PREFIX = BOT_KEY[:8]

#: Another node, to prove that a mute silences one node and not the conversation.
FRIEND_KEY = "a7" * 32


def _keys(**names: str):  # noqa: ANN202 - a NameKeyResolver built from a plain mapping
    """A name-to-key resolver over a fixed mapping, as the app-wide one answers."""
    folded = {name.casefold(): key for name, key in names.items()}
    return lambda name: folded.get((name or "").casefold())


def _channel(text: str) -> ChatMessage:
    """An inbound channel message, which names its sender only in its own text."""
    return ChatMessage(text=text, is_channel=True, channel_id="chan-1")


class _MuteList:
    """The two listing methods of the store (refer to :class:`~meshterm.core.mutes.MuteList`)."""

    def __init__(self, nodes: set[str], names: set[str]) -> None:
        """Hold the two sets that a listing reads."""
        self._nodes, self._names = nodes, names

    def muted_nodes(self) -> set[str]:
        """Each muted node key."""
        return set(self._nodes)

    def muted_names(self) -> set[str]:
        """Each muted sender name."""
        return set(self._names)


class _PagesCtx:
    """The parts of the context that :class:`~meshterm.ui.node_detail_screen.ContactPages` reads.

    Both stores are real, so both verbs of ^K are reachable: a contact of the device can be
    locked, and an archived one can be put back. The mute is not one of them. It is a row of
    the node page that ^O opens.
    """

    def __init__(self, mute_store: MuteStore, contact_store: ContactStore | None = None) -> None:
        """Hold the two stores that the pages read and write."""
        self.mute_store = mute_store
        self.contact_store = contact_store


# -- the store ------------------------------------------------------------------------


def test_a_node_mute_is_stored_by_key_and_stays(tmp_path: Path) -> None:
    """A muted node is remembered after the store reads the file again, and an unmute clears it."""
    path = tmp_path / "mutes.json"
    store = MuteStore(path)
    assert store.any_writer_muted() is False
    assert store.is_node_muted(BOT_KEY) is False
    assert store.is_node_muted(None) is False  # a node that nothing names is never muted

    store.set_node_muted(BOT_KEY, True)
    assert store.is_node_muted(BOT_KEY) is True
    assert store.any_writer_muted() is True
    assert MuteStore(path).is_node_muted(BOT_KEY) is True  # it stayed on disk

    store.set_node_muted(BOT_KEY, False)
    assert MuteStore(path).muted_nodes() == set()  # the unmute was stored too


def test_a_mute_matches_a_key_against_a_prefix_in_either_direction(tmp_path: Path) -> None:
    """One mute answers for the full key and for each prefix that the wire carries.

    A direct message gives six bytes of the key and a room post gives four. A mute set on
    the full key has to silence the same node through both.
    """
    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    assert store.is_node_muted(BOT_DM_PREFIX) is True
    assert store.is_node_muted(BOT_POST_PREFIX) is True
    assert store.is_node_muted(FRIEND_KEY) is False

    # And the other way round: a mute set from a page that knew only a prefix.
    other = MuteStore(tmp_path / "other.json")
    other.set_node_muted(BOT_DM_PREFIX, True)
    assert other.is_node_muted(BOT_KEY) is True


def test_a_mute_keeps_the_longest_key_it_is_given(tmp_path: Path) -> None:
    """A later full key replaces the prefix that the mute was first stored under.

    A longer key is a better identity for the same node, and two entries for one node would
    then need two unmutes.
    """
    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_DM_PREFIX, True)
    store.set_node_muted(BOT_KEY, True)
    assert store.muted_nodes() == {BOT_KEY}

    # A shorter key never replaces a longer one that already covers the same node.
    store.set_node_muted(BOT_POST_PREFIX, True)
    assert store.muted_nodes() == {BOT_KEY}


def test_an_unmute_from_a_prefix_clears_the_full_key(tmp_path: Path) -> None:
    """The user unmuting a node must not have to know which key the mute was stored under."""
    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    store.set_node_muted(BOT_POST_PREFIX, False)
    assert store.muted_nodes() == set()


def test_a_name_mute_is_the_fallback_for_a_node_with_no_key(tmp_path: Path) -> None:
    """A sender that never advertised is muted by the name that it writes, ignoring case."""
    path = tmp_path / "mutes.json"
    store = MuteStore(path)
    store.set_name_muted("WeatherBot", True)
    assert store.is_name_muted("weatherbot") is True
    assert store.is_name_muted("WeatherBot") is True
    assert store.is_name_muted("Weather") is False  # a name matches whole, never as a prefix
    assert MuteStore(path).muted_names() == {"WeatherBot"}  # shown as the node writes it

    store.set_name_muted("WEATHERBOT", False)
    assert MuteStore(path).any_writer_muted() is False


def test_the_three_mute_lists_live_in_one_file_and_do_not_disturb_each_other(
    tmp_path: Path,
) -> None:
    """A channel mute, a node mute, and a name mute are written and read back together."""
    path = tmp_path / "mutes.json"
    store = MuteStore(path)
    store.set_muted("wardriving-id", True)
    store.set_node_muted(BOT_KEY, True)
    store.set_name_muted("WeatherBot", True)

    fresh = MuteStore(path)
    assert fresh.is_muted("wardriving-id") is True
    assert fresh.muted_nodes() == {BOT_KEY}
    assert fresh.muted_names() == {"WeatherBot"}


def test_a_blank_value_addresses_nothing_and_is_never_stored(tmp_path: Path) -> None:
    """A mute needs something to address, so a blank key or name writes no file."""
    path = tmp_path / "mutes.json"
    store = MuteStore(path)
    store.set_node_muted("", True)
    store.set_name_muted("   ", True)
    assert store.any_writer_muted() is False
    assert not path.exists()


# -- who wrote a message --------------------------------------------------------------


def test_the_writer_of_each_kind_of_message() -> None:
    """A direct message carries a key, a room post carries its author, a channel a name."""
    keys = _keys(**{"Observer-Bot": BOT_KEY})

    direct = ChatMessage(text="hello", peer=BOT_DM_PREFIX)
    assert writer_of_chat(direct, keys).key == BOT_DM_PREFIX

    post = ChatMessage(text="on the board", peer="ff" * 6, author=BOT_POST_PREFIX)
    assert writer_of_chat(post, keys).key == BOT_POST_PREFIX  # the author, never the room

    channel = _channel("Observer-Bot: rain 4mm")
    writer = writer_of_chat(channel, keys)
    assert (writer.key, writer.name) == (BOT_KEY, "Observer-Bot")

    # A channel sender that no key can place keeps its name and nothing else.
    nameless = writer_of_chat(_channel("WeatherBot: rain 4mm"), keys)
    assert (nameless.key, nameless.name) == (None, "WeatherBot")

    # Our own message, and a channel line with no name in front of it, name nobody.
    assert writer_of_chat(ChatMessage(text="mine", outbound=True, is_channel=True), keys) is NOBODY
    assert writer_of_chat(_channel("no name here"), keys) is NOBODY


def test_a_mention_of_a_muted_node_is_not_silenced(tmp_path: Path) -> None:
    """Only the sender position is matched. Somebody else talking about a muted node is read.

    JP, 2026-12-03. A channel message names its sender in its own text, so a rule that read
    the whole body would silence a neighbour for mentioning the bot.
    """
    store = MuteStore(tmp_path / "mutes.json")
    store.set_name_muted("WeatherBot", True)
    store.set_node_muted(BOT_KEY, True)
    keys = _keys(**{"Observer-Bot": BOT_KEY, "Alice": FRIEND_KEY})

    assert hidden(_channel("WeatherBot: rain 4mm"), store, keys) is True
    assert hidden(_channel("Observer-Bot: rain 4mm"), store, keys) is True
    assert hidden(_channel("Alice: WeatherBot is noisy again"), store, keys) is False
    assert hidden(_channel("Alice: @[Observer-Bot] are you awake?"), store, keys) is False


def test_a_name_mute_goes_on_working_after_the_node_gains_a_key(tmp_path: Path) -> None:
    """A node muted by name while it had none must stay muted once an advert places it."""
    store = MuteStore(tmp_path / "mutes.json")
    store.set_name_muted("WeatherBot", True)
    placed = _keys(WeatherBot=FRIEND_KEY)  # the node advertised, so the name now has a key
    assert hidden(_channel("WeatherBot: rain 4mm"), store, placed) is True


def test_nothing_is_muted_when_nobody_is_muted(tmp_path: Path) -> None:
    """The control case, and the hot path: with an empty store no message is ever touched."""
    store = MuteStore(tmp_path / "mutes.json")
    assert silenced(_channel("Observer-Bot: hi"), store, _keys()) is False
    assert hidden(_channel("Observer-Bot: hi"), store, _keys()) is False
    assert silenced(_channel("Observer-Bot: hi"), None) is False


# -- what a mute hides, and what it keeps ---------------------------------------------


def test_a_direct_chat_is_silenced_but_never_hidden(tmp_path: Path) -> None:
    """A mute takes a voice out of a conversation with many voices, and a DM has one.

    Hiding there would answer an opened direct chat with an empty screen, and the silence is
    the whole of what the user asked for.
    """
    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    direct = ChatMessage(text="hello", peer=BOT_DM_PREFIX)

    assert silenced(direct, store) is True  # no sound, no unread badge
    assert hidden(direct, store) is False  # the transcript keeps every message


def test_a_channel_and_a_board_leave_a_muted_node_out(tmp_path: Path) -> None:
    """A conversation with many voices draws the others and leaves the muted node out."""
    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    keys = _keys(**{"Observer-Bot": BOT_KEY, "Alice": FRIEND_KEY})
    transcript = [
        _channel("Alice: heading out"),
        _channel("Observer-Bot: rain 4mm"),
        ChatMessage(text="on the board", peer="ff" * 6, author=BOT_POST_PREFIX),
        _channel("Alice: see you"),
        ChatMessage(text="mine", outbound=True, is_channel=True),
    ]
    assert [m.text for m in shown(transcript, store, keys)] == [
        "Alice: heading out",
        "Alice: see you",
        "mine",  # our own message is never muted
    ]


# -- the chat screen ------------------------------------------------------------------


def test_the_transcript_opens_without_a_muted_node_and_never_takes_another_line(
    tmp_path: Path,
) -> None:
    """The screen filters its history once, and a message that arrives live is dropped too."""
    from meshterm.ui.chat import ChatScreen

    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    keys = _keys(**{"Observer-Bot": BOT_KEY, "Alice": FRIEND_KEY})

    class _Session:
        def invalidate(self) -> None:
            """The screen asks for a paint. Nothing is drawn in this test."""

    async def _send(text: str):  # noqa: ANN202 - the screen never sends here
        return None

    screen = ChatScreen(
        Conversation(label="#Public", is_channel=True, channel_idx=0, channel_id="chan-1"),
        [_channel("Alice: heading out"), _channel("Observer-Bot: rain 4mm")],
        send=_send,
        names={},
        session=_Session(),
        key_of=keys,
        mutes=store,
    )
    assert [m.text for m in screen._messages] == ["Alice: heading out"]

    screen.append(_channel("Observer-Bot: rain 5mm"))
    assert [m.text for m in screen._messages] == ["Alice: heading out"]
    screen.append(_channel("Alice: see you"))
    assert [m.text for m in screen._messages] == ["Alice: heading out", "Alice: see you"]


def test_the_chat_key_opens_a_page_for_each_author_and_never_mutes(tmp_path: Path) -> None:
    """^K keeps its one concept, and ^O reaches the author that has no contact record.

    ^K locks a contact and unarchives an archived one, which are two states that can never
    meet. It does not mute (JP, 2026-12-03: one key, one concept). The mute is a row of the
    node page, and ^O opens that page for **each** author that MeshTerm can name, so a
    channel bot that is no contact of the device is still reachable from the transcript.
    """
    from meshterm.ui.chat import ChatScreen
    from meshterm.ui.node_detail_screen import ContactPages

    store = MuteStore(tmp_path / "mutes.json")
    friend = Contact(name="Alice", public_key=FRIEND_KEY, key_prefix=FRIEND_KEY[:12])
    ctx = _PagesCtx(store, ContactStore(tmp_path / "contacts.json"))
    pages = ContactPages(ctx, [friend], self_key="ff" * 32)

    class _Session:
        def invalidate(self) -> None:
            """The screen asks for a paint. Nothing is drawn in this test."""

    screen = ChatScreen(
        Conversation(label="#Public", is_channel=True, channel_idx=0, channel_id="chan-1"),
        [_channel("Alice: morning"), _channel("weatherbot: rain 4mm")],
        send=None,
        names={},
        session=_Session(),
        key_of=_keys(Alice=FRIEND_KEY),
        mutes=store,
        pages=pages,
    )

    # Alice is a contact of the device, so ^K is her lock, and ^O opens her contact page.
    screen._selected = 0
    assert "^K lock" in screen.footer_hint
    assert screen._author_page() is not None

    # The bot named itself in its own text and no key places it. ^K has nothing to do to
    # it, and the hint says so by naming no ^K atom at all.
    screen._selected = 1
    assert "^K" not in screen.footer_hint
    # ^O still acts: the page of a stranger is what carries the mute.
    assert screen._author_page() is not None

    # The key writes nothing, whichever message is selected.
    screen._press_lock_key()
    assert store.muted_names() == set()
    assert store.muted_nodes() == set()
    assert len(screen._messages) == 2


@pytest.mark.asyncio
async def test_the_author_page_of_a_stranger_mutes_it_by_the_name_it_writes(
    tmp_path: Path,
) -> None:
    """^O on a channel sender that no key places opens a page whose one row is the mute.

    Such a sender is the hardest node in the app to address: a MeshCore channel packet
    carries no sender field, so the name that the writer puts in front of its own text is
    everything that MeshTerm has. The page says it is not a contact, it offers no lock, no
    archive, and no delete, and the mute that it writes is a name mute.
    """
    from meshterm.ui.node_detail_screen import ContactPages, Stranger, _management_rows

    store = MuteStore(tmp_path / "mutes.json")
    ctx = _PagesCtx(store, ContactStore(tmp_path / "contacts.json"))
    pages = ContactPages(ctx, [], self_key="ff" * 32)
    writer = writer_of_chat(_channel("weatherbot: rain 4mm"))
    assert writer.key is None and writer.name == "weatherbot"

    opened: list[object] = []

    async def record(subject: object) -> None:
        """Take the subject that show_writer resolved, in place of opening a screen."""
        opened.append(subject)

    pages.show = record  # type: ignore[method-assign]
    await pages.show_writer(writer)
    assert len(opened) == 1
    stranger = opened[0]
    assert isinstance(stranger, Stranger)
    assert stranger.key == "" and stranger.name == "weatherbot"

    # The page of that stranger offers the mute, and nothing else of the management group.
    rows = _management_rows(
        locked=False,
        lockable=False,
        manageable=False,
        archived=False,
        whole_key=False,
        mutable=True,
        muted=False,
    )
    assert [row.key for row in rows] == ["mute"]


def test_the_author_page_of_a_stranger_with_a_key_is_addressed_by_that_key(
    tmp_path: Path,
) -> None:
    """A room author that no contact matches still has a key, so its page mutes by key.

    A key is the identity of a node and a name is a claim that anybody can make, so the
    page writes the better of the two wherever it has it.
    """
    from meshterm.ui.node_detail_screen import Stranger, _mute_key

    stranger = Stranger(key=BOT_KEY, name="Observer-Bot")
    node_id = stranger.key.lower()[:12]
    assert _mute_key(None, node_id) == node_id

    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(node_id, True)
    assert store.is_node_muted(BOT_KEY)  # the prefix and the full key name the same node


@pytest.mark.asyncio
async def test_a_contact_author_keeps_its_own_page_and_never_becomes_a_stranger(
    tmp_path: Path,
) -> None:
    """``show_writer`` prefers the contact, because a contact page has everything.

    A stranger page is the fallback and never the first answer. An **archived** contact
    counts as well: the radio cannot address it, but MeshTerm keeps the whole record, so
    the page has as much to show as it does for a live contact.
    """
    from meshterm.core.mutes import Writer
    from meshterm.ui.node_detail_screen import ContactPages

    store = MuteStore(tmp_path / "mutes.json")
    friend = Contact(name="Alice", public_key=FRIEND_KEY, key_prefix=FRIEND_KEY[:12])
    ctx = _PagesCtx(store, ContactStore(tmp_path / "contacts.json"))
    pages = ContactPages(ctx, [friend], self_key="ff" * 32)

    opened: list[object] = []

    async def record(subject: object) -> None:
        """Take the subject that show_writer resolved."""
        opened.append(subject)

    pages.show = record  # type: ignore[method-assign]
    await pages.show_writer(Writer(key=FRIEND_KEY, name="Alice"))
    assert opened == [friend]


def test_the_chat_lane_chip_names_the_verb_that_the_key_has(tmp_path: Path) -> None:
    """The Shift chip of the lane reads ``Lock`` where ^K locks, and is empty where it does not.

    The lane is the only advertisement of a key on the handhelds, so a chip that named a
    verb the key does not have would be the whole of what the user was told.
    """
    from meshterm.ui.chat import ChatScreen
    from meshterm.ui.node_detail_screen import ContactPages

    store = MuteStore(tmp_path / "mutes.json")
    friend = Contact(name="Alice", public_key=FRIEND_KEY, key_prefix=FRIEND_KEY[:12])
    ctx = _PagesCtx(store, ContactStore(tmp_path / "contacts.json"))
    pages = ContactPages(ctx, [friend], self_key="ff" * 32)

    class _Session:
        def invalidate(self) -> None:
            """The screen asks for a paint."""

    screen = ChatScreen(
        Conversation(label="#Public", is_channel=True, channel_idx=0, channel_id="chan-1"),
        [_channel("Alice: morning"), _channel("weatherbot: rain 4mm")],
        send=None,
        names={},
        session=_Session(),
        key_of=_keys(Alice=FRIEND_KEY),
        mutes=store,
        pages=pages,
    )
    screen._selected = 0
    assert screen.picocalc_lyra_lane[1].opp_label == "Lock"
    # The bot can have no lock, so the Shift half is dim, and it never reads "Mute".
    screen._selected = 1
    assert screen.picocalc_lyra_lane[1].opp_enabled is False


# -- the muted list -------------------------------------------------------------------


def test_the_mute_list_names_each_mute_and_groups_the_two_kinds() -> None:
    """Every mute is resolved one time, for both faces of MeshTerm.

    The key mutes come first and the name mutes after, so the strong mutes and the weak
    ones are not in one run. A key that this device holds no contact for keeps its key and
    gains no name.
    """
    from meshterm.core.mutes import muted_entries

    bot = Contact(name="Observer-Bot", public_key=BOT_KEY, key_prefix=BOT_DM_PREFIX)
    store = _MuteList({BOT_DM_PREFIX, "beef1234"}, {"weatherbot", "Lux"})
    entries = muted_entries(store, [bot])

    assert [(e.key, e.name, e.by_name) for e in entries] == [
        ("beef1234", "", False),
        (BOT_DM_PREFIX, "Observer-Bot", False),
        ("", "Lux", True),
        ("", "weatherbot", True),
    ]
    assert entries[1].contact is bot
    assert entries[0].contact is None
    assert muted_entries(None) == []


def test_a_muted_row_with_no_contact_behind_it_is_drawn_as_unidentified() -> None:
    """A row that nothing places wears the ``○`` and a grey name, and never a node type.

    Both kinds of row can be in that state: a name mute, which nothing can place at all,
    and a key mute of a node that this device does not hold as a contact. A type mark there
    would be a claim about a node that nothing here identified.
    """
    from meshterm.core.mutes import muted_entries
    from meshterm.ui.contactlist import _row_marks
    from meshterm.ui.muted_screen import muted_rows

    bot = Contact(name="Observer-Bot", public_key=BOT_KEY, key_prefix=BOT_DM_PREFIX, node_type=2)
    store = _MuteList({BOT_KEY, "beef1234"}, {"weatherbot"})
    rows = muted_rows(muted_entries(store, [bot]), {})

    by_name = {row.name: row for row in rows}
    assert by_name["Observer-Bot"].unknown is False
    assert by_name["Observer-Bot"].node_type == 2
    assert by_name[None].unknown is True  # the key that no contact answers for
    assert by_name[None].key == "beef1234"
    assert by_name["weatherbot"].unknown is True
    assert by_name["weatherbot"].key == ""
    # No row carries the mark: each row of this list is muted, so a mark on all of them
    # says nothing, exactly as the Archived list draws no 💾.
    assert [_row_marks(row) for row in rows] == ["", "", ""]


def test_the_muted_list_counts_down_as_it_is_emptied() -> None:
    """The title is the acknowledgement of an unmute.

    A mute toggle elsewhere turns its row into the opposite row, and that is what tells the
    user that the press landed. A row that *goes* says less, so the count in the title says
    it instead.
    """
    from meshterm.core.mutes import muted_entries
    from meshterm.ui.contactlist import SORT_COLUMNS, SORT_OPENS_ASCENDING
    from meshterm.ui.muted_screen import MutedScreen, muted_rows
    from meshterm.ui.widgets import ContactsSort

    store = _MuteList({BOT_KEY}, {"weatherbot"})
    rows = muted_rows(muted_entries(store, []), {})
    sort = ContactsSort.from_name("name", SORT_COLUMNS, SORT_OPENS_ASCENDING)
    screen = MutedScreen(rows, 2, sort)
    assert screen.title == "Muted nodes · 2 silenced"
    assert "Enter unmute" in screen.footer_hint
    # The lane adds nothing of its own: Enter is a key of both handhelds, and the border
    # hint names it, so the list keeps the shared pager that every select list has.
    assert [slot.label if slot else "" for slot in screen.picocalc_lyra_lane] == [
        "",
        "",
        "Sort →",
        "Page ↓",
        "Page ↑",
    ]

    screen.drop(rows[:1])
    assert screen.title == "Muted nodes · 1 silenced"
    assert len(screen.render_body(72)) >= 2  # a header and the one row that is left


def test_the_contacts_list_offers_the_muted_list_only_while_something_is_muted(
    tmp_path: Path,
) -> None:
    """The row is a way into a list, so it is absent while that list is empty.

    It is the same rule that the ``View archived contacts`` row above it follows. The row
    also carries its count, so the user can see it without opening the list.
    """
    from meshterm.ui.contacts_screen import ContactsScreen
    from meshterm.ui.widgets import ContactsSort

    def rows_of(muted_count: int) -> str:
        screen = ContactsScreen(
            "Us",
            "cc" * 32,
            [Contact(name="Alice", public_key=FRIEND_KEY, key_prefix=FRIEND_KEY[:12])],
            1,
            {},
            ContactsSort.from_name("name"),
            muted_count=muted_count,
        )
        return "".join(screen.render_body(72))

    assert "Muted nodes" not in rows_of(0)
    drawn = rows_of(3)
    assert "Muted nodes" in drawn
    assert "3" in drawn


@pytest.mark.asyncio
async def test_the_muted_list_unmutes_each_kind_and_leaves_when_it_empties(
    tmp_path: Path,
) -> None:
    """Enter clears the right kind of mute, and the screen closes with the last row.

    The entry of the row says which kind holds it, so the unmute asks the store nothing. A
    name mute must clear the name and a key mute the key: the wrong call would leave the
    node silent with nothing left to show that it is.
    """
    from contextlib import asynccontextmanager

    from meshterm.ui.muted_screen import open_muted
    from meshterm.ui.surface import TuiUi

    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    store.set_name_muted("weatherbot", True)

    picks = ["weatherbot", "Observer-Bot"]

    class _Visit:
        """One round of the screen that stays: the next row that the script picks."""

        def __init__(self, screen: object) -> None:
            self._screen = screen

        async def result(self) -> object:
            """The value of the row whose name the script named next."""
            wanted = picks.pop(0)
            rows = self._screen._contact_rows  # noqa: SLF001 - the rows under test
            return next(row.value for row in rows if (row.name or row.key) == wanted)

    class _Session:
        """The part of the session that the ``stay`` loop of the list needs."""

        def __init__(self) -> None:
            self.pushed: list = []

        @asynccontextmanager
        async def stay(self, screen: object):  # noqa: ANN202 - the visit of the stub
            self.pushed.append(screen)
            yield _Visit(screen)

    class _Ctx:
        """The context that the list reads: a menu surface and the mute store."""

        def __init__(self, ui: TuiUi) -> None:
            self.ui = ui
            self.mute_store = store

    bot = Contact(name="Observer-Bot", public_key=BOT_KEY, key_prefix=BOT_DM_PREFIX)
    session = _Session()
    changed = await open_muted(_Ctx(TuiUi(session)), 2, [bot], {})

    assert changed is True
    assert store.muted_names() == set()  # the name mute was cleared by its name
    assert store.muted_nodes() == set()  # and the key mute by its key
    assert store.any_writer_muted() is False
    assert len(session.pushed) == 1  # one screen for the whole visit, drawn again in place


# -- the node page and the contacts list ----------------------------------------------


def test_the_node_page_offers_the_mute_next_to_the_lock() -> None:
    """A node with a key gets a mute row, and a muted node gets the unmute in its place.

    A muted contact can still be locked (JP, 2026-12-03), so the two rows stand together.
    """
    from meshterm.ui.node_detail_screen import _management_rows

    def keys(**state: bool) -> list[str]:
        base = {"locked": False, "lockable": True, "manageable": False, "archived": False}
        return [row.key for row in _management_rows(**{**base, **state}, whole_key=True)]

    assert keys() == ["lock"]  # nothing to mute: the page gave no key
    assert keys(mutable=True) == ["lock", "mute"]
    assert keys(mutable=True, muted=True) == ["lock", "unmute"]
    assert keys(mutable=True, muted=True, locked=True) == ["unlock", "unmute"]
    # A node that is not a contact at all can still be muted: no lock, no archive, a mute.
    assert keys(lockable=False, mutable=True) == ["mute"]
    assert keys(manageable=True, mutable=True) == ["lock", "mute", "archive", "remove"]


@pytest.mark.asyncio
async def test_the_node_page_reads_a_name_mute_and_its_unmute_clears_both_kinds(
    tmp_path: Path,
) -> None:
    """A contact that is muted by name gets the ``Unmute`` row, and the row undoes everything.

    A name mute can hold a node that *now* has a key: the user muted it before it ever
    advertised. The page has a key, so it would store a key mute and read back only that.
    Then the row would offer a mute for a node that is already silent, and the row and the
    ``🙊`` of the Contacts list would say opposite things about one node.
    """
    import asyncio
    import io

    from rich.console import Console

    from meshterm.core.config import Settings as ConfigSettings
    from meshterm.tools import load_all_tools
    from meshterm.ui.node_detail_screen import open_node_detail
    from meshterm.ui.surface import TuiUi
    from meshterm.ui.tui.screen import CANCEL
    from meshterm.ui.tui.session import TuiSession

    load_all_tools()  # the page reads the menu sections from the registry
    settings = ConfigSettings(config_dir=tmp_path, db_path=tmp_path / "history.db")
    ctx = AppContext(
        console=Console(file=io.StringIO()),
        settings=settings,
        repo=Repository(settings.db_path),
        device_store=DeviceStore(tmp_path / "devices.json"),
        admin_store=AdminStore(tmp_path / "admin.json"),
        mock=True,
    )
    ctx.ui = TuiUi(TuiSession())
    ctx.mute_store.set_name_muted("Observer-Bot", True)
    contact = Contact(name="Observer-Bot", public_key=BOT_KEY, key_prefix=BOT_DM_PREFIX)

    task = asyncio.ensure_future(open_node_detail(ctx, contact))
    try:
        page = await _next_node_page(ctx, task)
        keys = [action.key for action in page._info_actions]  # noqa: SLF001 - the rows
        assert "unmute" in keys and "mute" not in keys

        page.resolve("unmute")
        await asyncio.sleep(0)
        assert ctx.mute_store.muted_names() == set()  # the name mute it was found by
        assert ctx.mute_store.muted_nodes() == set()  # and nothing left under the key
        page.resolve(CANCEL)
        await task
    finally:
        if not task.done():
            task.cancel()
        ctx.repo.close()


async def _next_node_page(ctx: object, task: object) -> object:
    """The node page once it is on top of the session, or a failure after ten seconds.

    A page that has a location reads the map in a thread, so the wait has a time limit and
    not a count of loop turns.
    """
    import asyncio
    import time

    from meshterm.ui.node_detail_screen import NodeDetailScreen

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if isinstance(ctx.ui.session.top, NodeDetailScreen):
            return ctx.ui.session.top
        if task.done():
            task.result()
            raise AssertionError("the page closed before it showed")
        await asyncio.sleep(0.001)
    raise AssertionError("no node page showed")


def test_a_muted_contact_row_carries_the_mark_beside_its_padlock() -> None:
    """The mark column holds the padlock, the managed key, then the muted node, in that order."""
    from meshterm.ui.contactlist import ContactRow, _row_marks

    row = ContactRow(value=None, name="Observer-Bot", key=BOT_KEY, muted=True)
    assert _row_marks(row) == "🙊"
    both = ContactRow(value=None, name="Observer-Bot", key=BOT_KEY, locked=True, muted=True)
    assert _row_marks(both) == "🔒🙊"
    assert _row_marks(ContactRow(value=None, name="Alice", key=FRIEND_KEY)) == ""


def test_the_mute_mark_folds_to_the_handheld_fonts() -> None:
    """Neither handheld has emoji, so the mark has a glyph of the installed font."""
    from meshterm.ui import fontset
    from meshterm.ui.marks import MUTED_ICON
    from meshterm.ui.theme import _GLYPH_MAP

    stand_in = _GLYPH_MAP[MUTED_ICON]
    assert len(stand_in) == 1
    assert ord(stand_in) in fontset.FONT_CODEPOINTS
    assert ord(stand_in) in fontset.CARDPUTER_ZERO_CODEPOINTS


# -- the sweep ------------------------------------------------------------------------


def test_a_muted_contact_sinks_in_the_sweep_but_a_locked_one_is_still_protected() -> None:
    """A mute is the user saying that a node is not wanted, so it ranks below its twin.

    JP, 2026-12-03. The protections still win: a muted contact that the user locked is never
    a candidate, because a lock is the stronger statement about the same node.
    """
    from meshterm.core.contact_score import PROTECT_LOCKED, ContactSignals, rank_contacts

    bot = Contact(name="Observer-Bot", public_key=BOT_KEY)
    twin = Contact(name="Chatterbox", public_key=FRIEND_KEY)
    busy = {"heard_age_days": 0.5, "packets": 400, "channel_posts": 30, "channel_attributed": True}
    ranked = rank_contacts(
        [bot, twin],
        {
            BOT_KEY[:12]: ContactSignals(node=BOT_KEY[:12], known_days=200, muted=True, **busy),
            FRIEND_KEY[:12]: ContactSignals(node=FRIEND_KEY[:12], known_days=200, **busy),
        },
    )
    by_name = {s.contact.name: s for s in ranked}
    assert by_name["Observer-Bot"].score < by_name["Chatterbox"].score
    assert ranked[-1].contact.name == "Observer-Bot"  # the weakest, so the sweep takes it first
    assert by_name["Observer-Bot"].protection is None

    locked = rank_contacts(
        [bot],
        {BOT_KEY[:12]: ContactSignals(node=BOT_KEY[:12], known_days=200, muted=True, locked=True)},
    )
    assert locked[0].protection == PROTECT_LOCKED


def test_a_muted_newcomer_loses_the_grace_that_stands_in_for_evidence() -> None:
    """The bonus exists because a new node has shown nothing, and a mute has shown something."""
    from meshterm.core.contact_score import DEFAULT_WEIGHTS, ContactSignals, term_grace

    fresh = ContactSignals(node=BOT_KEY[:12], known_days=0.0)
    assert term_grace(fresh, DEFAULT_WEIGHTS) == DEFAULT_WEIGHTS.grace
    assert (
        term_grace(ContactSignals(node=BOT_KEY[:12], known_days=0.0, muted=True), DEFAULT_WEIGHTS)
        == 0.0
    )


def test_node_muted_asks_both_halves() -> None:
    """A list asks about a node, not about a message, and still reads both kinds of mute."""

    class _Store:
        def any_writer_muted(self) -> bool:
            return True

        def is_node_muted(self, key: str | None) -> bool:
            return key == FRIEND_KEY

        def is_name_muted(self, name: str | None) -> bool:
            return name == "WeatherBot"

    store = _Store()
    assert node_muted(store, FRIEND_KEY, "Alice") is True
    assert node_muted(store, BOT_KEY, "WeatherBot") is True
    assert node_muted(store, BOT_KEY, "Alice") is False
    assert node_muted(None, FRIEND_KEY, "Alice") is False


# -- the service and the command line -------------------------------------------------


@pytest.fixture()
def ctx(tmp_path: Path) -> AppContext:
    """An application context with a mock device and the plain (console) UI surface."""
    settings = Settings(config_dir=tmp_path, db_path=tmp_path / "mute.db")
    context = AppContext(
        console=Console(file=io.StringIO()),
        settings=settings,
        repo=Repository(settings.db_path),
        device_store=DeviceStore(tmp_path / "devices.json"),
        admin_store=AdminStore(tmp_path / "admin.json"),
        mock=True,
    )
    yield context
    context.repo.close()


async def test_a_muted_node_is_recorded_but_raises_no_unread_badge(ctx: AppContext) -> None:
    """A direct message from a muted node goes to history and counts nowhere."""
    from meshterm.core.events import MeshEvent

    contacts = await (await ctx.device()).get_contacts()
    bot = next(c for c in contacts if c.name == "Observer-Bot")
    ctx.mute_store.set_node_muted(bot.public_key, True)

    await ctx.chat.start()
    try:
        ctx.events.publish(MeshEvent.message_event(Message(text="rain 4mm", sender=bot.key_prefix)))
        await ctx.chat._queue.join()
        assert ctx.chat.unread_total() == 0
        stored = ctx.repo.recent_chat_messages(is_channel=False, peer=bot.key_prefix.lower())
        assert [m.text for m in stored] == ["rain 4mm"]  # the record is never changed
    finally:
        await ctx.chat.stop()


async def test_an_unmuted_node_still_raises_the_badge(ctx: AppContext) -> None:
    """The control case: the same message from a node that is not muted does count."""
    from meshterm.core.events import MeshEvent

    contacts = await (await ctx.device()).get_contacts()
    bot = next(c for c in contacts if c.name == "Observer-Bot")

    await ctx.chat.start()
    try:
        ctx.events.publish(MeshEvent.message_event(Message(text="rain 4mm", sender=bot.key_prefix)))
        await ctx.chat._queue.join()
        assert ctx.chat.unread_total() == 1
    finally:
        await ctx.chat.stop()


async def test_the_cli_mutes_a_contact_by_its_name_and_stores_its_key(ctx: AppContext) -> None:
    """``mute add`` prefers the identity: a name that places to one node is stored as its key."""
    from meshterm.core import exitcodes
    from meshterm.tools.mute import BY_KEY, MuteTool

    tool = MuteTool()
    result = await tool.run(ctx, {"cli_action": "add", "node": "Observer-Bot"})
    assert result.summary == {"node": "Observer-Bot", "muted": True, "kind": BY_KEY}
    assert result.exit_code == exitcodes.OK

    contacts = await ctx.devstate.contacts()
    bot = next(c for c in contacts if c.name == "Observer-Bot")
    assert ctx.mute_store.is_node_muted(bot.public_key) is True
    assert ctx.mute_store.muted_names() == set()  # never the weaker kind when a key is known


async def test_the_cli_falls_back_to_the_name_only_when_no_key_places_it(
    ctx: AppContext,
) -> None:
    """A sender that nothing can place is muted by the name that it writes, and says so."""
    from meshterm.tools.mute import BY_NAME, MuteTool

    result = await MuteTool().run(ctx, {"cli_action": "add", "node": "WeatherBot"})
    assert result.summary == {"node": "WeatherBot", "muted": True, "kind": BY_NAME}
    assert ctx.mute_store.muted_names() == {"WeatherBot"}
    assert ctx.mute_store.muted_nodes() == set()


async def test_the_cli_mutes_a_bare_key_that_no_contact_holds(ctx: AppContext) -> None:
    """A key is an identity on its own, so it needs no contact row to be muted."""
    from meshterm.tools.mute import BY_KEY, MuteTool

    result = await MuteTool().run(ctx, {"cli_action": "add", "node": BOT_KEY})
    assert result.summary["kind"] == BY_KEY
    assert ctx.mute_store.muted_nodes() == {BOT_KEY}


async def test_the_cli_unmute_clears_either_kind_and_reports_nothing_to_do(
    ctx: AppContext,
) -> None:
    """One ``remove`` lets a node speak again, whichever kind of mute held it.

    A ``remove`` of a node that was not muted ran fine and found nothing, so it exits 5.
    """
    from meshterm.core import exitcodes
    from meshterm.tools.mute import BY_NAME, MuteTool

    tool = MuteTool()
    ctx.mute_store.set_name_muted("WeatherBot", True)
    result = await tool.run(ctx, {"cli_action": "remove", "node": "WeatherBot"})
    assert result.summary == {"node": "WeatherBot", "muted": False, "changed": True}
    assert result.exit_code == exitcodes.OK
    assert ctx.mute_store.any_writer_muted() is False

    again = await tool.run(ctx, {"cli_action": "remove", "node": "WeatherBot"})
    assert again.exit_code == exitcodes.NO_RESULT

    # The report names the kind that really held the mute, and not the kind that an `add`
    # would choose now. A node muted by name before it advertised is placeable today.
    contacts = await ctx.devstate.contacts()
    bot = next(c for c in contacts if c.name == "Observer-Bot")
    ctx.mute_store.set_name_muted("Observer-Bot", True)  # as if set before it ever advertised
    cleared = await tool.run(ctx, {"cli_action": "remove", "node": "Observer-Bot"})
    assert cleared.report[0].values["kind"] == BY_NAME
    assert ctx.mute_store.is_name_muted("Observer-Bot") is False
    assert ctx.mute_store.is_node_muted(bot.public_key) is False


async def test_the_cli_lists_both_kinds_of_mute_and_an_empty_list(ctx: AppContext) -> None:
    """``mute list`` names each muted node, and exits 5 while nobody is muted."""
    from meshterm.core import exitcodes
    from meshterm.tools.mute import BY_KEY, BY_NAME, MuteTool

    tool = MuteTool()
    empty = await tool.run(ctx, {"cli_action": "list"})
    assert empty.exit_code == exitcodes.NO_RESULT
    assert empty.report[0].rows == []

    contacts = await ctx.devstate.contacts()
    bot = next(c for c in contacts if c.name == "Observer-Bot")
    ctx.mute_store.set_node_muted(bot.public_key, True)
    ctx.mute_store.set_name_muted("WeatherBot", True)

    listed = await tool.run(ctx, {"cli_action": "list"})
    assert listed.exit_code == exitcodes.OK
    rows = {row["node"].name: row["kind"] for row in listed.report[0].rows}
    assert rows == {"Observer-Bot": BY_KEY, "WeatherBot": BY_NAME}


async def test_the_cli_refuses_a_value_that_addresses_nothing(ctx: AppContext) -> None:
    """A mute needs a name, a key, or a key prefix, and a blank value is a usage error."""
    import typer

    from meshterm.tools.mute import MuteTool

    with pytest.raises(typer.BadParameter):
        await MuteTool().run(ctx, {"cli_action": "add", "node": "   "})


def test_the_sweep_reads_the_mute_of_a_contact_by_key(tmp_path: Path) -> None:
    """The sweep asks the store by the key of the contact, and by its name as the fallback."""
    store = MuteStore(tmp_path / "mutes.json")
    store.set_node_muted(BOT_KEY, True)
    bot = Contact(name="Observer-Bot", public_key=BOT_KEY)
    friend = Contact(name="Alice", public_key=FRIEND_KEY)
    assert node_muted(store, bot.public_key, bot.name) is True
    assert node_muted(store, friend.public_key, friend.name) is False


def test_a_corrupt_mutes_file_mutes_nobody(tmp_path: Path) -> None:
    """A file that cannot be read must never silence a node by accident."""
    path = tmp_path / "mutes.json"
    path.write_text("{ this is not json", encoding="utf-8")
    store = MuteStore(path)
    assert store.any_writer_muted() is False
    assert store.is_node_muted(BOT_KEY) is False

    path.write_text('{"muted_nodes": "not a list", "muted_names": [7, "Bot"]}', encoding="utf-8")
    other = MuteStore(path)
    assert other.muted_nodes() == set()
    assert other.muted_names() == {"Bot"}  # the one usable value is kept, the number dropped
