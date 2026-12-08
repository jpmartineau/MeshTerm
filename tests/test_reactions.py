# SPDX-License-Identifier: Apache-2.0
"""Tests for the reactions that MeshCore apps send as plain text.

The known answers come from two projects that read the same formats, and the two agree
about every one of them: ``lib/helpers/reaction_helper.dart`` in zjs81/meshcore-open (MIT)
and ``src/utils/meshcoreReactions.test.ts`` in Yeraze/meshmonitor. The digest of the emoji
table is the strongest of these tests. It proves that the 184 rows of
:mod:`meshterm.core.reactions` are the rows of the app, in the order of the wire format,
without a copy of the file of the app.

Every emoji in this file is written as an escape, because a variation selector and a
joiner are invisible in an editor.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pytest

from meshterm.core import reactions
from meshterm.core.models import ChatMessage
from meshterm.core.reactions import (
    Dialect,
    Reaction,
    dart_string_hash,
    emoji_at,
    find_target,
    is_reaction_emoji,
    mc1_hash,
    normalize_mc1_hash,
    open_hash,
    plain_mark,
    recognize,
)
from meshterm.ui.fontset import FONTS

#: The thumbs up, the red heart, and the face with tears of joy: the first three rows.
_THUMB = "\U0001f44d"
_HEART = "\u2764\ufe0f"
_JOY = "\U0001f602"


# -- the emoji table -------------------------------------------------------------------


def test_the_emoji_table_has_the_shape_of_the_wire_format() -> None:
    """The table holds 184 rows and 178 different emoji, because six of them repeat."""
    assert reactions.EMOJI_COUNT == 184
    assert len({emoji for emoji, _ in reactions._TABLE}) == 178


@pytest.mark.parametrize(
    ("index", "emoji"),
    [
        (0x00, _THUMB),
        (0x01, _HEART),
        (0x66, "\U0001f4aa"),
        (0x83, "\U0001f441\ufe0f\u200d\U0001f5e8\ufe0f"),
        (0xB1, "\u231a"),
        (0xB7, "\U0001f680"),
    ],
)
def test_an_index_names_the_emoji_of_the_wire_format(index: int, emoji: str) -> None:
    """These six indexes anchor the table, so a row that moves breaks one of them."""
    assert emoji_at(index) == emoji


def test_the_emoji_table_matches_the_digest_of_the_reference() -> None:
    """The rows and their order are the rows and the order of the app that sends them.

    The digest is over every emoji of the table, joined by newlines, in UTF-8. The same
    digest is in the codec tests of Yeraze/meshmonitor, which read the table out of
    MeshCore Open separately.
    """
    joined = "\n".join(emoji for emoji, _ in reactions._TABLE)
    digest = hashlib.sha256(joined.encode()).hexdigest()
    assert digest == "7150024d68867be0191c8e1cec6fea1ba76c8bf656fd5327fe16658d04c134ee"


def test_an_index_outside_the_table_names_nothing() -> None:
    """A reaction can carry an index that no row has, and then MeshTerm shows nothing."""
    assert emoji_at(reactions.EMOJI_COUNT) is None
    assert emoji_at(-1) is None


# -- the stand-in in ASCII -------------------------------------------------------------


def test_every_stand_in_is_ascii_and_says_something() -> None:
    """A screen that draws no emoji must get characters that it can draw."""
    for emoji, plain in reactions._TABLE:
        assert plain, f"no stand-in for {emoji.encode('unicode_escape')!r}"
        assert plain.isascii(), f"the stand-in {plain!r} is not ASCII"


def test_a_repeated_emoji_has_one_stand_in() -> None:
    """The six quick picks are in their categories again, and both rows must agree."""
    seen: dict[str, str] = {}
    for emoji, plain in reactions._TABLE:
        assert seen.setdefault(emoji, plain) == plain


@pytest.mark.parametrize("font", sorted(FONTS))
def test_both_handhelds_can_draw_every_stand_in(font: str) -> None:
    """The stand-in exists for the handhelds, so each of their fonts must hold its characters.

    This test is the point of the whole table. An emoji that reached one of these consoles
    would fold to a ``?`` at the render boundary, which says nothing about the reaction.
    """
    inventory = FONTS[font]
    for _, plain in reactions._TABLE:
        missing = [char for char in plain if ord(char) not in inventory]
        assert not missing, f"{font} cannot draw {missing!r} of the stand-in {plain!r}"


@pytest.mark.parametrize(
    ("index", "plain"),
    [(0x00, "+1"), (0x01, "<3"), (0x47, "-1"), (0x70, "</3"), (0x5E, "\\o/"), (0xB7, "(rocket)")],
)
def test_a_stand_in_reads_as_the_emoji_it_replaces(index: int, plain: str) -> None:
    """A heart is ``<3`` on a handheld, which is what JP asked for (2026-11-28)."""
    assert plain_mark(emoji_at(index) or "") == plain


def test_an_emoji_outside_the_table_has_no_stand_in_to_show() -> None:
    """MeshCore One sends the emoji itself, so it can send one that the table has not."""
    assert plain_mark("\U0001f984") == reactions.UNKNOWN_PLAIN


# -- the hash of Dart ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("", 1),
        ("\u0000", 1),
        ("a", 170824770),
        ("1700000000Bobhello", 542107513),
        ("1700000000hi", 963884477),
        ("Bob", 124362681),
        ("hello", 150804507),
        ("Alice", 210078619),
        ("Hello world", 780881625),
    ],
)
def test_the_hash_of_dart_gives_the_number_of_the_reference(text: str, number: int) -> None:
    """MeshTerm must get the number that the app gets, or no reaction ever finds a target."""
    assert dart_string_hash(text) == number


def test_the_hash_of_dart_stays_inside_thirty_bits() -> None:
    """The hash is cut to 30 bits, and a result of zero becomes one."""
    for step in range(500):
        value = dart_string_hash(f"s{step}{'x' * (step % 17)}")
        assert 1 <= value <= 0x3FFFFFFF


# -- the hash of MeshCore Open ---------------------------------------------------------


@pytest.mark.parametrize(
    ("timestamp", "name", "text", "digest"),
    [
        (1700000000, "Bob", "hello", "e779"),
        (1700000000, None, "hi", "b5bd"),
        (1700000000, "\u041f\u0440\u0438\u0432\u0435\u0442\U0001f600", "x", "7fee"),
        (1234567890, "Alice", "Hello world", "a51e"),
        (1704067200, "AlphaNode", "Hello", "6df6"),
        (1704067200, None, "Hello", "92c7"),
        (0, "A", "", "4bd9"),
        (4294967295, "A", "", "fd84"),
        (1704067200, "a]b:c", "hey", "f04f"),
        (1704067200, "", "hey", "0be1"),
    ],
)
def test_the_hash_of_meshcore_open_gives_the_reference_answer(
    timestamp: int, name: str | None, text: str, digest: str
) -> None:
    """A name of ``None`` is the form of a direct message, which leaves the name out."""
    assert open_hash(timestamp, name, text) == digest


@pytest.mark.parametrize(
    ("text", "digest"),
    [("abcd\U0001f600", "917f"), ("abcd\ud83d", "917f"), ("abcdefgh", "39f3"), ("abcde", "39f3")],
)
def test_the_hash_of_meshcore_open_cuts_at_five_code_units(text: str, digest: str) -> None:
    """The cut can fall inside one emoji, and the app hashes the half that is left."""
    assert open_hash(1704067200, "A", text) == digest


# -- the hash of MeshCore One ----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "timestamp", "digest"),
    [
        ("Hello", 1704067200, "b45pc4ek"),
        ("Hello world", 1704067200, "7a6r3xy1"),
        ("Hello", 1704067201, "3wh8x8z5"),
        ("World", 1704067200, "vp1vxnf4"),
        ("Message 0", 0, "7mt5pe1m"),
        ("caf\u00e9 \U0001f44d ok", 1760000000, "8b5qzwf6"),
        ("", 4294967295, "npah66y0"),
        ("Hello world!", 1234567890, "tyvbkb33"),
        ("", 0, "vwzp3604"),
        ("Hello", 4294967295, "vs4bnq2w"),
        ("line1\r\nline2", 1704067200, "ynzeazsh"),
        ("\U0001f44d", 1704067200, "z5kxjbn0"),
        ("a\ud800b", 1, "29htgvj2"),
        ("a\ufffdb", 1, "29htgvj2"),
    ],
)
def test_the_hash_of_meshcore_one_gives_the_reference_answer(
    text: str, timestamp: int, digest: str
) -> None:
    """An unpaired surrogate half hashes as U+FFFD, which is what Dart and Swift write."""
    assert mc1_hash(text, timestamp) == digest


def test_the_hash_of_meshcore_one_always_has_eight_characters_of_its_alphabet() -> None:
    """Five bytes are 40 bits, and each character of Crockford Base32 carries five."""
    for step in range(200):
        digest = mc1_hash(f"msg {step}", step * 7919)
        assert len(digest) == 8
        assert all(char in reactions._CROCKFORD for char in digest)


@pytest.mark.parametrize(
    ("token", "folded"),
    [
        ("b45pc4ek", "b45pc4ek"),
        ("B45PC4EK", "b45pc4ek"),
        ("ABCDEFG1", "abcdefg1"),
        ("OOOOOOOO", "00000000"),
        ("iiiiiiii", "11111111"),
        ("LLLLLLLL", "11111111"),
        ("oIlLiO0o", "01111000"),
        ("received", "rece1ved"),
        ("password", "passw0rd"),
    ],
)
def test_a_hash_of_meshcore_one_folds_the_characters_that_look_alike(
    token: str, folded: str
) -> None:
    """Crockford Base32 reads ``O`` as a zero, and ``I`` and ``L`` as a one."""
    assert normalize_mc1_hash(token) == folded


@pytest.mark.parametrize(
    "token",
    [
        "uuuuuuuu",
        "b45pc4eU",
        "abc",
        "abcd12345",
        "",
        "abcd-123",
        "abcdefg\u00e9",
        " b45pc4e",
        "\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18",
    ],
)
def test_a_token_that_cannot_be_a_hash_is_refused(token: str) -> None:
    """The alphabet has no ``u``, and a hash is exactly eight letters and digits of ASCII."""
    assert normalize_mc1_hash(token) is None


# -- what counts as an emoji -----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        _THUMB,
        _HEART,
        "\u2764",
        "\U0001f44d\U0001f3fd",
        "\U0001f468\u200d\U0001f469\u200d\U0001f467",
        "\U0001f1fa\U0001f1f8",
        "\u00a9\ufe0f",
        "1\ufe0f\u20e3",
        "#\u20e3",
        "\u231a",
        "\u23e9",
        "\u263a",
        "\u270a",
    ],
)
def test_one_emoji_can_be_the_emoji_of_a_reaction(text: str) -> None:
    """A skin tone, a joiner, a flag, a key cap, and a variation selector all stay one emoji."""
    assert is_reaction_emoji(text) is True


def test_every_emoji_of_the_table_can_be_the_emoji_of_a_reaction() -> None:
    """MeshCore One sends the emoji itself, so each one must pass the test for an emoji."""
    for index, (emoji, _) in enumerate(reactions._TABLE):
        assert is_reaction_emoji(emoji) is True, f"index {index:02x}"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1",
        "#",
        "A",
        "\u00e9",
        "\u4e2d",
        "\u00a9",
        "\u200d",
        f"{_THUMB}{_THUMB}",
        f"{_THUMB} ",
        f" {_THUMB}",
        f"{_THUMB}\r",
        "\U0001f389 on my way",
    ],
)
def test_prose_is_not_the_emoji_of_a_reaction(text: str) -> None:
    """Two emoji, an emoji with prose after it, and ordinary text are all refused."""
    assert is_reaction_emoji(text) is False


# -- reading a reaction off the air ----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "emoji", "digest"),
    [
        ("r:a1b2:00", _THUMB, "a1b2"),
        ("r:e779:01", _HEART, "e779"),
        ("r:a1b2:0b", _JOY, "a1b2"),
        ("r:a1b2:46", _THUMB, "a1b2"),
        ("r:0000:b7", "\U0001f680", "0000"),
    ],
)
def test_a_reaction_of_meshcore_open_version_3_reads_as_its_emoji_and_hash(
    text: str, emoji: str, digest: str
) -> None:
    """``r:<hash>:<index>`` is the form that Offband and meshcore-web send as well."""
    assert recognize(text, is_channel=True) == Reaction(
        emoji, plain_mark(emoji), Dialect.OPEN_V3, digest
    )


@pytest.mark.parametrize(
    "text",
    [
        "r:ffff:b8",
        "r:ffff:ff",
        "r:A1B2:00",
        "r:a1b2:0B",
        "r:zzzz:00",
        "r:a1b2:0",
        "r:a1b2:000",
        "r:a1b2:00\n",
        " r:a1b2:00",
        "R:a1b2:00",
        "r:hello:x",
        "r: see me",
        "r:1700000000000_12345_67890:ok",
        f"r:1700000000000_12345_67890:{_THUMB}{_THUMB}",
        f"r:1700000000000:{_THUMB}",
        f"r:abc_def_ghi:{_THUMB}",
    ],
)
def test_text_that_only_looks_like_a_reaction_stays_an_ordinary_message(text: str) -> None:
    """An index that no row has, the wrong case, and stray characters are all refused."""
    assert recognize(text, is_channel=True) is None
    assert recognize(text, is_channel=False) is None


@pytest.mark.parametrize(
    "text",
    [
        f"r:1700000000000_12345_67890:{_THUMB}",
        f"r:1700000000000_a1b2c3d4:{_HEART}",
        f"r:1700000000000_12345678:{_THUMB}",
    ],
)
def test_the_old_form_of_meshcore_open_is_recognized_but_names_no_target(text: str) -> None:
    """Version 1 carries hashes of its own that MeshTerm cannot compare, so it shows alone."""
    found = recognize(text, is_channel=False)
    assert found is not None
    assert found.dialect is Dialect.OPEN_V1
    assert found.target_hash is None


@pytest.mark.parametrize(
    "text",
    [
        f"@[AlphaNode]{_THUMB}\n7f3a9c12",
        f"{_THUMB}@[AlphaNode]\n7f3a9c12",
        f"@[AlphaNode]{_THUMB} 7f3a9c12",
    ],
)
def test_a_channel_reaction_of_meshcore_one_names_its_target_sender(text: str) -> None:
    """Both orders are in the wild, and a transport can turn the newline into a space."""
    assert recognize(text, is_channel=True) == Reaction(
        _THUMB, "+1", Dialect.MC1_CHANNEL, "7f3a9c12", "AlphaNode"
    )


def test_a_channel_reaction_keeps_the_name_of_its_target_sender_exactly() -> None:
    """A node names itself, so the name can hold brackets, spaces, and punctuation."""
    found = recognize(f"@[ERA-3 (SI)]{_THUMB}\n7f3a9c12", is_channel=True)
    assert found is not None
    assert found.target_sender == "ERA-3 (SI)"


def test_a_direct_reaction_of_meshcore_one_has_no_name() -> None:
    """A direct message has one other party, so the form carries the emoji and the hash."""
    assert recognize(f"{_THUMB}\n7f3a9c12", is_channel=False) == Reaction(
        _THUMB, "+1", Dialect.MC1_DM, "7f3a9c12"
    )


def test_a_reaction_of_meshcore_one_is_read_only_in_its_own_conversation() -> None:
    """The channel form and the direct form are different, and neither crosses over."""
    assert recognize(f"@[AlphaNode]{_THUMB}\n7f3a9c12", is_channel=False) is None
    assert recognize(f"{_THUMB}\n7f3a9c12", is_channel=True) is None


@pytest.mark.parametrize(
    "text",
    [
        f"@[Node]{_THUMB}\nabc",
        f"@[Node]{_THUMB}\nuuuuuuuu",
        f"@[Node]{_THUMB}",
        "ok\nreceived",
        f"{_THUMB}\n\n7f3a9c12",
        "Just a normal message",
        "",
        "\n",
    ],
)
def test_a_message_that_is_not_a_reaction_of_meshcore_one_is_refused(text: str) -> None:
    """A hash of the wrong length, a token with a ``u``, and prose are all ordinary text."""
    assert recognize(text, is_channel=True) is None
    assert recognize(text, is_channel=False) is None


@pytest.mark.parametrize(
    ("token", "digest"),
    [("ABCDEF12", "abcdef12"), ("OOOOOOOO", "00000000"), ("received", "rece1ved")],
)
def test_a_reaction_folds_the_hash_that_it_carries(token: str, digest: str) -> None:
    """MeshTerm compares a hash in one spelling, so it folds the look-alike characters."""
    found = recognize(f"@[Node]{_THUMB}\n{token}", is_channel=True)
    assert found is not None
    assert found.target_hash == digest


# -- finding the message that a reaction answers ---------------------------------------


def _at(timestamp: int) -> datetime:
    """The moment of a time in whole seconds, in UTC, as a stored message carries it."""
    return datetime.fromtimestamp(timestamp, timezone.utc)


def _received(text: str, timestamp: int, *, is_channel: bool = False) -> ChatMessage:
    """A message that MeshTerm received and stored with the sender time of ``timestamp``."""
    return ChatMessage(text=text, is_channel=is_channel, created_at=_at(timestamp))


def test_a_direct_reaction_of_meshcore_open_finds_the_message_that_it_answers() -> None:
    """The hash of a direct message leaves the name out, so the body and the time find it."""
    messages = [_received("Hello", 1704067100), _received("Hello", 1704067200)]
    wire = f"r:{open_hash(1704067200, None, 'Hello')}:00"
    found = recognize(wire, is_channel=False)
    assert found is not None
    assert find_target(found, messages, is_channel=False) == 1


def test_a_channel_reaction_of_meshcore_open_finds_the_message_by_its_sender_and_body() -> None:
    """A channel message names its sender with a prefix, and the hash holds that name."""
    messages = [_received("Bob: hello", 1700000000, is_channel=True)]
    found = recognize(f"r:{open_hash(1700000000, 'Bob', 'hello')}:00", is_channel=True)
    assert found is not None
    assert find_target(found, messages, is_channel=True) == 0


def test_a_channel_reaction_of_meshcore_one_needs_the_name_of_the_target_sender() -> None:
    """The hash of MeshCore One has no name in it, so the name beside it must agree."""
    messages = [_received("Bob: hello", 1700000000, is_channel=True)]
    digest = mc1_hash("hello", 1700000000)
    right = recognize(f"@[Bob]{_THUMB}\n{digest}", is_channel=True)
    wrong = recognize(f"@[Carol]{_THUMB}\n{digest}", is_channel=True)
    assert right is not None and wrong is not None
    assert find_target(right, messages, is_channel=True) == 0
    assert find_target(wrong, messages, is_channel=True) is None


def test_a_reaction_to_one_of_our_own_messages_finds_it_near_our_stored_time() -> None:
    """Our clock stamps a message that we send, and the companion stamps the packet.

    The two are a second or two apart, so the search tries a few seconds around ours.
    """
    sent = ChatMessage(text="Hello", outbound=True, created_at=_at(1704067200))
    for offset in (0, 1, 2, -1, -2):
        found = recognize(f"r:{open_hash(1704067200 + offset, None, 'Hello')}:00", is_channel=False)
        assert found is not None
        assert find_target(found, [sent], is_channel=False) == 0, offset


def test_a_reaction_to_one_of_our_own_channel_messages_uses_our_own_name() -> None:
    """The hash of a channel message holds the name of its sender, which is ours here."""
    sent = ChatMessage(text="hello", outbound=True, is_channel=True, created_at=_at(1700000000))
    found = recognize(f"r:{open_hash(1700000000, 'Lakeside', 'hello')}:00", is_channel=True)
    assert found is not None
    assert find_target(found, [sent], is_channel=True, self_name="Lakeside") == 0


def test_a_reaction_to_a_message_that_we_received_is_matched_on_the_exact_second() -> None:
    """MeshTerm stored the sender time that the other app hashed, so no window is needed."""
    messages = [_received("Hello", 1704067200)]
    found = recognize(f"r:{open_hash(1704067201, None, 'Hello')}:00", is_channel=False)
    assert found is not None
    assert find_target(found, messages, is_channel=False) is None


def test_a_reaction_whose_target_is_not_stored_names_no_message() -> None:
    """MeshTerm was not listening when the target went out, so it shows the reaction alone."""
    found = recognize(f"{_THUMB}\n7f3a9c12", is_channel=False)
    assert found is not None
    assert find_target(found, [_received("Hello", 1704067200)], is_channel=False) is None


def test_the_newest_message_wins_when_two_of_them_are_the_same() -> None:
    """The same body at the same second hashes the same, and a reaction answers the newest."""
    messages = [_received("Hello", 1704067200), _received("Hello", 1704067200)]
    found = recognize(f"r:{open_hash(1704067200, None, 'Hello')}:00", is_channel=False)
    assert found is not None
    assert find_target(found, messages, is_channel=False) == 1


def test_the_old_form_of_meshcore_open_never_matches_a_message() -> None:
    """It carries no hash that MeshTerm can compare, so there is nothing to search with."""
    found = recognize(f"r:1700000000000_12345_67890:{_THUMB}", is_channel=False)
    assert found is not None
    assert find_target(found, [_received("Hello", 1704067200)], is_channel=False) is None


def test_the_search_reads_only_the_newest_messages() -> None:
    """A bound keeps the work small on a handheld, and a reaction answers a recent message."""
    old = _received("Hello", 1704067200)
    messages = [old] + [_received(f"filler {step}", 1704067300 + step) for step in range(300)]
    found = recognize(f"r:{open_hash(1704067200, None, 'Hello')}:00", is_channel=False)
    assert found is not None
    assert find_target(found, messages, is_channel=False) is None


def test_a_channel_sender_that_meshterm_reads_differently_still_finds_its_target() -> None:
    """MeshTerm refuses a name of only digits, and MeshCore One cuts at the first colon."""
    messages = [_received("2026: hello", 1700000000, is_channel=True)]
    digest = mc1_hash("hello", 1700000000)
    found = recognize(f"@[2026]{_THUMB}\n{digest}", is_channel=True)
    assert found is not None
    assert find_target(found, messages, is_channel=True) == 0


def test_the_search_starts_at_the_reaction_and_goes_back() -> None:
    """A reaction answers a message that came first, so a later message is never its target.

    Without ``before``, the search starts at the newest message of the conversation. Then
    an identical message that arrives *after* the reaction wins, although no reaction can
    answer a message that did not exist yet.
    """
    reaction = recognize(f"r:{open_hash(1704067200, None, 'Hello')}:00", is_channel=False)
    assert reaction is not None
    messages = [
        _received("Hello", 1704067200),
        _received("x", 1704067300),
        _received("Hello", 1704067200),
    ]
    assert find_target(reaction, messages, is_channel=False, before=1) == 0


def test_a_reaction_far_back_in_a_long_thread_still_finds_its_target() -> None:
    """The search reads the messages before the reaction, and not the newest of the thread.

    This is what a busy channel looks like. The search used to start at the newest message
    and read only :data:`~meshterm.core.reactions._SCAN_LIMIT` messages, so it never came
    near a reaction that far back, and that reaction found nothing. Measured against the
    stored history of a real mesh, this one change took the reactions that find their
    target from 7 of 108 to 86 of 108.
    """
    target = _received("Hello", 1704067200)
    wire = f"r:{open_hash(1704067200, None, 'Hello')}:00"
    reaction = recognize(wire, is_channel=False)
    assert reaction is not None
    messages = [target, ChatMessage(text=wire, created_at=_at(1704067210))]
    messages += [_received(f"filler {step}", 1704067300 + step) for step in range(500)]

    assert find_target(reaction, messages, is_channel=False, before=1) == 0
