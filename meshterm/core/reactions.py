# SPDX-License-Identifier: Apache-2.0
"""Recognize a reaction to a message, which MeshCore apps send as plain text.

MeshCore has no reaction packet. The firmware knows ``TXT_MSG`` and ``GRP_TXT``, and it
has no text type for a reaction. Thus a reaction travels as an ordinary message, and an
app that does not know the convention shows its raw text in the transcript. There are
three conventions on the air, and this module reads all three:

* **MeshCore Open, version 3**: ``r:<hash>:<index>``. The hash is 4 lowercase hex
  characters, and the index is 2 hex characters into a table of 184 emoji
  (:data:`_TABLE`). Offband and meshcore-web send this form too.
* **MeshCore Open, version 1**: ``r:<milliseconds>_<numbers>:<emoji>``. MeshTerm only
  recognizes this old form, so that it never shows as raw text. It carries no hash that
  MeshTerm can compare, so it never names its target.
* **MeshCore One** (also PocketMesh): ``<emoji>@[<name>]`` and then a newline and 8
  characters, on a channel, or ``<emoji>`` and then a newline and 8 characters in a direct
  message. An older build of that app puts the name before the emoji. The 8 characters are
  a hash in Crockford Base32.

Neither hash is a message id. Each one is a fingerprint of the *content* of the target
message and of the time that the target carries (refer to :func:`open_hash` and
:func:`mc1_hash`). So MeshTerm finds the target by hashing the messages that it stored for
the conversation and comparing (refer to :func:`find_target`). A reaction whose target
MeshTerm cannot find still shows, without a target.

This module only *reads* a reaction. MeshTerm does not send one.

The references for the two hashes and the three formats:

* ``lib/helpers/reaction_helper.dart`` and ``lib/widgets/emoji_picker.dart`` in
  zjs81/meshcore-open (MIT). The emoji table and the hash of version 3 come from there.
* ``docs/Reactions.md`` in Avi0n/MeshCoreOne (GPL-3.0), for the MeshCore One hash.
* The known answers of both hashes, and of the digest of the emoji table, are in
  ``tests/test_reactions.py``. Two other projects agree about each one.
"""

from __future__ import annotations

import hashlib
import re
import struct
import unicodedata
from dataclasses import dataclass
from datetime import timezone
from enum import Enum
from typing import TYPE_CHECKING

from .channels import split_channel_sender

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .models import ChatMessage


class Dialect(Enum):
    """The convention that a reaction is written in (refer to the module docstring)."""

    #: MeshCore Open version 3, ``r:<hash>:<index>``. Offband and meshcore-web too.
    OPEN_V3 = "open-v3"
    #: MeshCore Open version 1, the old form. MeshTerm cannot find its target.
    OPEN_V1 = "open-v1"
    #: MeshCore One on a channel: the emoji, the name of the target sender, and the hash.
    MC1_CHANNEL = "mc1-channel"
    #: MeshCore One in a direct message: the emoji and the hash.
    MC1_DM = "mc1-dm"


@dataclass(frozen=True, slots=True)
class Reaction:
    """A reaction that MeshTerm read out of the text of a message.

    Attributes:
        emoji: The emoji that the sender picked.
        plain: The stand-in for :attr:`emoji` in ASCII, for a screen that draws no emoji
            (refer to :data:`_TABLE`). It is :data:`UNKNOWN_PLAIN` for an emoji that is
            not in the table.
        dialect: Which convention the text was written in.
        target_hash: The fingerprint of the message that the reaction answers, or ``None``
            for :attr:`Dialect.OPEN_V1`, which carries none that MeshTerm can compare.
        target_sender: The name of the node that wrote the target message, where the
            reaction names it. Only MeshCore One does, and only on a channel.
    """

    emoji: str
    plain: str
    dialect: Dialect
    target_hash: str | None = None
    target_sender: str | None = None


#: The stand-in for an emoji that is not in :data:`_TABLE`. MeshCore One sends the emoji
#: itself, so it can send one that the table does not hold. A screen that draws no emoji
#: then says that there is a reaction, and does not pretend to know which.
UNKNOWN_PLAIN = "(?)"

#: Every emoji that a MeshCore Open index can name, in the order of the index, each with
#: its stand-in in ASCII for a screen that draws no emoji (the PicoCalc, the Cardputer
#: Zero, and a terminal that cannot draw emoji). The order is the wire format, so nothing
#: may move: index ``02`` is the third row. The emoji are written as escapes, because many
#: of them end with a variation selector or hold a joiner, and such a character is
#: invisible in an editor.
#:
#: The stand-in is a classic emoticon where one exists, and a short word in parentheses
#: where none does, because no ASCII reads as a trophy. Several faces share one emoticon
#: (a grin and a wide smile are both ``:-D``). That is the rule of the handhelds for
#: colour, applied to a face: the meaning stays, and only the resolution becomes coarser.
#: The table holds 184 rows and 178 different emoji, because the six quick picks are in
#: their categories again. A repeated emoji has the same stand-in in both rows, and
#: ``tests/test_reactions.py`` holds it to that.
# fmt: off
_TABLE: tuple[tuple[str, str], ...] = (
    # -- quick picks ---------------------------------------------------
    ("\U0001f44d", "+1"),                   # 00 thumbs up sign
    ("\u2764\ufe0f", "<3"),                 # 01 heavy black heart
    ("\U0001f602", ":'D"),                  # 02 face with tears of joy
    ("\U0001f389", "(party)"),              # 03 party popper
    ("\U0001f44f", "(clap)"),               # 04 clapping hands sign
    ("\U0001f525", "(fire)"),               # 05 fire
    # -- smileys ---------------------------------------------------
    ("\U0001f600", ":-D"),                  # 06 grinning face
    ("\U0001f603", ":-D"),                  # 07 smiling face with open mouth
    ("\U0001f604", ":-D"),                  # 08 smiling face with open mouth and smiling eyes
    ("\U0001f601", "^_^"),                  # 09 grinning face with smiling eyes
    ("\U0001f605", "^_^;"),                 # 0a smiling face with open mouth and cold sweat
    ("\U0001f602", ":'D"),                  # 0b face with tears of joy
    ("\U0001f923", "xD"),                   # 0c rolling on the floor laughing
    ("\U0001f60a", "^_^"),                  # 0d smiling face with smiling eyes
    ("\U0001f607", "O:-)"),                 # 0e smiling face with halo
    ("\U0001f642", ":-)"),                  # 0f slightly smiling face
    ("\U0001f643", "(:"),                   # 10 upside-down face
    ("\U0001f609", ";-)"),                  # 11 winking face
    ("\U0001f60c", ":-}"),                  # 12 relieved face
    ("\U0001f60d", "*_*"),                  # 13 smiling face with heart-shaped eyes
    ("\U0001f970", "^_^<3"),                # 14 smiling face with smiling eyes and three hearts
    ("\U0001f618", ":-*"),                  # 15 face throwing a kiss
    ("\U0001f617", ":-*"),                  # 16 kissing face
    ("\U0001f619", ":-*"),                  # 17 kissing face with smiling eyes
    ("\U0001f61a", ":-*"),                  # 18 kissing face with closed eyes
    ("\U0001f60b", ":-P"),                  # 19 face savouring delicious food
    ("\U0001f61b", ":-P"),                  # 1a face with stuck-out tongue
    ("\U0001f61d", "xP"),                   # 1b face with stuck-out tongue and tightly-closed eyes
    ("\U0001f61c", ";-P"),                  # 1c face with stuck-out tongue and winking eye
    ("\U0001f92a", "%-)"),                  # 1d grinning face with one large and one small eye
    ("\U0001f928", "o_O"),                  # 1e face with one eyebrow raised
    ("\U0001f9d0", "O_o"),                  # 1f face with monocle
    ("\U0001f913", "B-)"),                  # 20 nerd face
    ("\U0001f60e", "8-)"),                  # 21 smiling face with sunglasses
    ("\U0001f978", ":-{)"),                 # 22 disguised face
    ("\U0001f929", "*-*"),                  # 23 grinning face with star eyes
    ("\U0001f973", "<:-D"),                 # 24 face with party horn and party hat
    ("\U0001f60f", ":-]"),                  # 25 smirking face
    ("\U0001f612", "-_-"),                  # 26 unamused face
    ("\U0001f61e", ":-("),                  # 27 disappointed face
    ("\U0001f614", "._."),                  # 28 pensive face
    ("\U0001f61f", ":-/"),                  # 29 worried face
    ("\U0001f615", ":-/"),                  # 2a confused face
    ("\U0001f641", ":-("),                  # 2b slightly frowning face
    ("\U0001f623", ">_<"),                  # 2c persevering face
    ("\U0001f616", ">_<"),                  # 2d confounded face
    ("\U0001f62b", "x_x"),                  # 2e tired face
    ("\U0001f629", "=_="),                  # 2f weary face
    ("\U0001f97a", ";_;"),                  # 30 face with pleading eyes
    ("\U0001f622", ":'("),                  # 31 crying face
    ("\U0001f62d", "T_T"),                  # 32 loudly crying face
    ("\U0001f624", ">:-]"),                 # 33 face with look of triumph
    ("\U0001f620", ">:-("),                 # 34 angry face
    ("\U0001f621", ">:-["),                 # 35 pouting face
    ("\U0001f92c", ">:-#"),                 # 36 serious face with symbols covering mouth
    ("\U0001f92f", ":-O!"),                 # 37 shocked face with exploding head
    ("\U0001f633", ":-$"),                  # 38 flushed face
    ("\U0001f975", ":-(~"),                 # 39 overheated face
    ("\U0001f976", ":-(*"),                 # 3a freezing face
    ("\U0001f631", "D-:"),                  # 3b face screaming in fear
    ("\U0001f628", ":-O"),                  # 3c fearful face
    ("\U0001f630", ":-O;"),                 # 3d face with open mouth and cold sweat
    ("\U0001f625", ":-(;"),                 # 3e disappointed but relieved face
    ("\U0001f613", ":-|;"),                 # 3f face with cold sweat
    ("\U0001f917", "(hug)"),                # 40 hugging face
    ("\U0001f914", ":-?"),                  # 41 thinking face
    ("\U0001f92d", "*^_^*"),                # 42 smiling face with smiling eyes and hand covering
    ("\U0001f92b", "(shh)"),                # 43 face with finger covering closed lips
    ("\U0001f925", "(lie)"),                # 44 lying face
    ("\U0001f636", ":-|"),                  # 45 face without mouth
    # -- gestures ---------------------------------------------------
    ("\U0001f44d", "+1"),                   # 46 thumbs up sign
    ("\U0001f44e", "-1"),                   # 47 thumbs down sign
    ("\U0001f44a", "(bump)"),               # 48 fisted hand sign
    ("\u270a", "(fist)"),                   # 49 raised fist
    ("\U0001f91b", "(fist)"),               # 4a left-facing fist
    ("\U0001f91c", "(fist)"),               # 4b right-facing fist
    ("\U0001f91e", "(luck)"),               # 4c hand with index and middle fingers crossed
    ("\u270c\ufe0f", "(v)"),                # 4d victory hand
    ("\U0001f91f", "(ily)"),                # 4e i love you hand sign
    ("\U0001f918", "(rock)"),               # 4f sign of the horns
    ("\U0001f44c", "(ok)"),                 # 50 ok hand sign
    ("\U0001f90c", "(pinch)"),              # 51 pinched fingers
    ("\U0001f90f", "(pinch)"),              # 52 pinching hand
    ("\U0001f448", "(left)"),               # 53 white left pointing backhand index
    ("\U0001f449", "(right)"),              # 54 white right pointing backhand index
    ("\U0001f446", "(up)"),                 # 55 white up pointing backhand index
    ("\U0001f447", "(down)"),               # 56 white down pointing backhand index
    ("\u261d\ufe0f", "(this)"),             # 57 white up pointing index
    ("\U0001f44b", "(wave)"),               # 58 waving hand sign
    ("\U0001f91a", "(hand)"),               # 59 raised back of hand
    ("\U0001f590\ufe0f", "(hand)"),         # 5a raised hand with fingers splayed
    ("\u270b", "(hand)"),                   # 5b raised hand
    ("\U0001f596", "(vulcan)"),             # 5c raised hand with part between middle and ring
    ("\U0001f44f", "(clap)"),               # 5d clapping hands sign
    ("\U0001f64c", "\\o/"),                 # 5e person raising both hands in celebration
    ("\U0001f450", "(hands)"),              # 5f open hands sign
    ("\U0001f932", "(hands)"),              # 60 palms up together
    ("\U0001f91d", "(shake)"),              # 61 handshake
    ("\U0001f64f", "(pray)"),               # 62 person with folded hands
    ("\u270d\ufe0f", "(write)"),            # 63 writing hand
    ("\U0001f485", "(nails)"),              # 64 nail polish
    ("\U0001f933", "(selfie)"),             # 65 selfie
    ("\U0001f4aa", "(flex)"),               # 66 flexed biceps
    # -- hearts ---------------------------------------------------
    ("\u2764\ufe0f", "<3"),                 # 67 heavy black heart
    ("\U0001f9e1", "<3"),                   # 68 orange heart
    ("\U0001f49b", "<3"),                   # 69 yellow heart
    ("\U0001f49a", "<3"),                   # 6a green heart
    ("\U0001f499", "<3"),                   # 6b blue heart
    ("\U0001f49c", "<3"),                   # 6c purple heart
    ("\U0001f5a4", "<3"),                   # 6d black heart
    ("\U0001f90d", "<3"),                   # 6e white heart
    ("\U0001f90e", "<3"),                   # 6f brown heart
    ("\U0001f494", "</3"),                  # 70 broken heart
    ("\u2764\ufe0f\u200d\U0001f525", "<3"), # 71 heavy black heart + fire
    ("\u2764\ufe0f\u200d\U0001fa79", "<3"), # 72 heavy black heart + adhesive bandage
    ("\U0001f495", "<3<3"),                 # 73 two hearts
    ("\U0001f49e", "<3<3"),                 # 74 revolving hearts
    ("\U0001f493", "<3"),                   # 75 beating heart
    ("\U0001f497", "<3"),                   # 76 growing heart
    ("\U0001f496", "<3"),                   # 77 sparkling heart
    ("\U0001f498", "<3"),                   # 78 heart with arrow
    ("\U0001f49d", "<3"),                   # 79 heart with ribbon
    ("\U0001f49f", "<3"),                   # 7a heart decoration
    ("\U0001f48c", "(letter)"),             # 7b love letter
    ("\U0001f4a2", "(anger)"),              # 7c anger symbol
    ("\U0001f4a5", "(boom)"),               # 7d collision symbol
    ("\U0001f4ab", "(dizzy)"),              # 7e dizzy symbol
    ("\U0001f4a6", "(sweat)"),              # 7f splashing sweat symbol
    ("\U0001f4a8", "(dash)"),               # 80 dash symbol
    ("\U0001f573\ufe0f", "(hole)"),         # 81 hole
    ("\U0001f4ac", "(says)"),               # 82 speech balloon
    ("\U0001f441\ufe0f\u200d\U0001f5e8\ufe0f", "(eye)"),# 83 eye + left speech bubble
    ("\U0001f5e8\ufe0f", "(says)"),         # 84 left speech bubble
    ("\U0001f5ef\ufe0f", "(shout)"),        # 85 right anger bubble
    ("\U0001f4ad", "(thinks)"),             # 86 thought balloon
    # -- objects ---------------------------------------------------
    ("\U0001f389", "(party)"),              # 87 party popper
    ("\U0001f38a", "(party)"),              # 88 confetti ball
    ("\U0001f388", "(balloon)"),            # 89 balloon
    ("\U0001f381", "(gift)"),               # 8a wrapped present
    ("\U0001f380", "(ribbon)"),             # 8b ribbon
    ("\U0001fa85", "(pinata)"),             # 8c pinata
    ("\U0001fa86", "(dolls)"),              # 8d nesting dolls
    ("\U0001f3c6", "(trophy)"),             # 8e trophy
    ("\U0001f947", "(1st)"),                # 8f first place medal
    ("\U0001f948", "(2nd)"),                # 90 second place medal
    ("\U0001f949", "(3rd)"),                # 91 third place medal
    ("\u26bd", "(soccer)"),                 # 92 soccer ball
    ("\u26be", "(baseball)"),               # 93 baseball
    ("\U0001f94e", "(softball)"),           # 94 softball
    ("\U0001f3c0", "(basketball)"),         # 95 basketball and hoop
    ("\U0001f3d0", "(volleyball)"),         # 96 volleyball
    ("\U0001f3c8", "(football)"),           # 97 american football
    ("\U0001f3c9", "(rugby)"),              # 98 rugby football
    ("\U0001f3be", "(tennis)"),             # 99 tennis racquet and ball
    ("\U0001f94f", "(frisbee)"),            # 9a flying disc
    ("\U0001f3b3", "(bowling)"),            # 9b bowling
    ("\U0001f3cf", "(cricket)"),            # 9c cricket bat and ball
    ("\U0001f3d1", "(hockey)"),             # 9d field hockey stick and ball
    ("\U0001f3d2", "(ice hockey)"),         # 9e ice hockey stick and puck
    ("\U0001f94d", "(lacrosse)"),           # 9f lacrosse stick and ball
    ("\U0001f3d3", "(ping pong)"),          # a0 table tennis paddle and ball
    ("\U0001f3f8", "(badminton)"),          # a1 badminton racquet and shuttlecock
    ("\U0001f94a", "(boxing)"),             # a2 boxing glove
    ("\U0001f94b", "(karate)"),             # a3 martial arts uniform
    ("\U0001f945", "(goal)"),               # a4 goal net
    ("\u26f3", "(golf)"),                   # a5 flag in hole
    ("\U0001f525", "(fire)"),               # a6 fire
    ("\u2b50", "(star)"),                   # a7 white medium star
    ("\U0001f31f", "(star)"),               # a8 glowing star
    ("\u2728", "(sparkle)"),                # a9 sparkles
    ("\u26a1", "(zap)"),                    # aa high voltage sign
    ("\U0001f4a1", "(idea)"),               # ab electric light bulb
    ("\U0001f526", "(torch)"),              # ac electric torch
    ("\U0001f3ee", "(lantern)"),            # ad izakaya lantern
    ("\U0001fa94", "(lamp)"),               # ae diya lamp
    ("\U0001f4f1", "(phone)"),              # af mobile phone
    ("\U0001f4bb", "(laptop)"),             # b0 personal computer
    ("\u231a", "(watch)"),                  # b1 watch
    ("\U0001f4f7", "(camera)"),             # b2 camera
    ("\U0001f4fa", "(tv)"),                 # b3 television
    ("\U0001f4fb", "(radio)"),              # b4 radio
    ("\U0001f3b5", "(note)"),               # b5 musical note
    ("\U0001f3b6", "(music)"),              # b6 multiple musical notes
    ("\U0001f680", "(rocket)"),             # b7 rocket
)
# fmt: on

#: The emoji of each index, for :func:`emoji_at`.
_EMOJI: tuple[str, ...] = tuple(emoji for emoji, _ in _TABLE)

#: The stand-in of each emoji, for :func:`plain_mark`.
_PLAIN: dict[str, str] = {emoji: plain for emoji, plain in _TABLE}

#: The number of emoji that an index can name.
EMOJI_COUNT = len(_TABLE)


# -- the table -------------------------------------------------------------------------


def emoji_at(index: int) -> str | None:
    """The emoji that a MeshCore Open index names, or ``None`` when no row has that index."""
    return _EMOJI[index] if 0 <= index < EMOJI_COUNT else None


def plain_mark(emoji: str) -> str:
    """The stand-in for ``emoji`` in ASCII, or :data:`UNKNOWN_PLAIN` when the table has none."""
    return _PLAIN.get(emoji, UNKNOWN_PLAIN)


# -- the hash of MeshCore Open ---------------------------------------------------------

#: The mask that keeps a value inside 32 bits, which the hash of Dart works in.
_MASK32 = 0xFFFFFFFF


def _code_units(text: str) -> tuple[int, ...]:
    """The UTF-16 code units of ``text``.

    The hash of MeshCore Open runs over the code units of a string, because the app that
    made the format is written in Dart. A character outside the Basic Multilingual Plane
    is one character in Python and two units there. An unpaired half survives this
    function, because the cut in :func:`open_hash` can make one.
    """
    raw = text.encode("utf-16-le", "surrogatepass")
    return struct.unpack(f"<{len(raw) // 2}H", raw)


def _hash_units(units: tuple[int, ...]) -> int:
    """The hash of Dart over the code units in ``units`` (refer to :func:`dart_string_hash`)."""
    value = 0
    for unit in units:
        value = (value + unit) & _MASK32
        value = (value + ((value << 10) & _MASK32)) & _MASK32
        value ^= value >> 6
    value = (value + ((value << 3) & _MASK32)) & _MASK32
    value ^= value >> 11
    value = (value + ((value << 15) & _MASK32)) & _MASK32
    return (value & 0x3FFFFFFF) or 1


def dart_string_hash(text: str) -> int:
    """The number that Dart gives ``String.hashCode``, which MeshCore Open hashes with.

    It is the one-at-a-time hash of Jenkins over the UTF-16 code units, cut to 30 bits at
    the end, and a result of zero becomes one. MeshTerm must get the same number as the
    app, so this function keeps the arithmetic of the app exactly. The known answers are
    in ``tests/test_reactions.py``.
    """
    return _hash_units(_code_units(text))


def open_hash(timestamp: int, sender_name: str | None, text: str) -> str:
    """The fingerprint of a message in MeshCore Open version 3: 4 lowercase hex characters.

    The input is the time in seconds as decimal digits, then the name of the sender, then
    the first five UTF-16 code units of the body. On a channel the name is part of the
    hash. A direct message has only one other party, so there ``sender_name`` is ``None``
    and the name is left out. The result is the low 16 bits of :func:`dart_string_hash`.

    The cut at five code units can fall inside one character, because an emoji is two code
    units. Thus a body of four letters and then an emoji gives the same hash as the same
    four letters and the first half of that emoji. The app does this, and MeshTerm must
    agree with the app.

    Args:
        timestamp: The time that the target message carries, in whole seconds.
        sender_name: The name of the node that wrote the target message, or ``None`` for a
            direct message.
        text: The body of the target message, without the ``Name: `` prefix of a channel.

    Returns:
        The fingerprint, as it is written on the air.
    """
    units = _code_units(str(timestamp))
    if sender_name is not None:
        units += _code_units(sender_name)
    units += _code_units(text)[:5]
    return f"{_hash_units(units) & 0xFFFF:04x}"


# -- the hash of MeshCore One ----------------------------------------------------------

#: The alphabet of Crockford Base32, which MeshCore One writes its hash in. It has no
#: ``i``, ``l``, ``o``, or ``u``, so that no character can be read as another one.
_CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"

#: What a reader of Crockford Base32 takes in place of a character of the alphabet.
_CROCKFORD_FOLD = {"o": "0", "i": "1", "l": "1"}

#: The number of characters in a hash of MeshCore One. Five bytes are 40 bits, and each
#: character carries five of them.
_MC1_CHARS = 8


def _utf8(text: str) -> bytes:
    """``text`` in UTF-8, with each unpaired surrogate half changed to U+FFFD.

    Dart and Swift both write U+FFFD for a half that has no pair, and Python refuses to
    encode one at all. A body that came from the device is always correct UTF-8, so this
    only stops a stored oddity from breaking a match.
    """
    if text.isascii():
        return text.encode()
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode()


def mc1_hash(text: str, timestamp: int) -> str:
    """The fingerprint of a message in MeshCore One: 8 characters of Crockford Base32.

    It is the first five bytes of the SHA-256 of the body in UTF-8 and then the time as a
    32-bit little-endian number. The name of the sender is not in this hash. A channel
    reaction names that sender beside the hash instead.

    Args:
        text: The body of the target message, without the ``Name: `` prefix of a channel.
        timestamp: The time that the target message carries, in whole seconds. It must fit
            in 32 bits and it cannot be negative.

    Returns:
        The fingerprint, in lowercase, as it is written on the air.
    """
    raw = hashlib.sha256(_utf8(text) + struct.pack("<I", timestamp)).digest()[:5]
    bits = int.from_bytes(raw, "big")
    return "".join(_CROCKFORD[(bits >> (35 - 5 * step)) & 0x1F] for step in range(_MC1_CHARS))


def normalize_mc1_hash(token: str) -> str | None:
    """``token`` as a hash of MeshCore One, or ``None`` when it cannot be one.

    Crockford Base32 lets a reader take the characters that look like one of its own, so
    ``O`` is a zero, and ``I`` and ``L`` are a one. MeshTerm compares a hash in lowercase.
    A hash is exactly eight letters and digits of ASCII, and it never holds a ``u``.
    """
    if len(token) != _MC1_CHARS or not token.isascii() or not token.isalnum():
        return None
    folded = "".join(_CROCKFORD_FOLD.get(char, char) for char in token.lower())
    return folded if all(char in _CROCKFORD for char in folded) else None


# -- what counts as an emoji -----------------------------------------------------------

#: The joiner that builds one emoji out of several, as in the eye in a speech bubble.
_ZWJ = "\u200d"

#: The mark that turns the character before it into a key cap.
_KEYCAP = "\u20e3"

#: The two selectors that ask for the text form or the emoji form of a character.
_VARIATION = ("\ufe0e", "\ufe0f")

#: The five skin tones that can follow a hand or a face.
_SKIN_TONES = range(0x1F3FB, 0x1F400)

#: The tag characters that spell out the region of a flag.
_TAG_CHARS = range(0xE0020, 0xE0080)

#: The letters that build a flag in pairs.
_REGIONAL = range(0x1F1E6, 0x1F200)

#: Under this codepoint a character is prose and not an emoji, unless it carries a
#: variation selector or a key cap. Thus ``1`` is not an emoji, and ``1`` with a key cap
#: is one.
_EMOJI_FLOOR = 0x2000

#: The Unicode category of a symbol that stands for a thing rather than for a sound: every
#: emoji has it, and a letter of any writing system does not.
_SYMBOL = "So"


def _one_grapheme(text: str) -> bool:
    """Whether ``text`` is one emoji, and not two of them or an emoji with prose after it.

    The first character is the base. Each character after it must join that base: a
    joiner, whatever follows a joiner, a variation selector, a key cap, a skin tone, a tag
    character, a combining mark, or the second letter of a flag. Anything else starts a
    second grapheme, and then the text is not one emoji.
    """
    if not text:
        return False
    after_joiner = False
    for position, char in enumerate(text):
        if position == 0:
            continue
        if after_joiner:
            after_joiner = False
            continue
        if char == _ZWJ:
            after_joiner = True
            continue
        code = ord(char)
        if char in _VARIATION or char == _KEYCAP or code in _SKIN_TONES or code in _TAG_CHARS:
            continue
        if unicodedata.category(char) in ("Mn", "Me"):
            continue
        if code in _REGIONAL and ord(text[0]) in _REGIONAL:
            continue
        return False
    return not after_joiner


def is_reaction_emoji(text: str) -> bool:
    """Whether ``text`` is one emoji, so that it can be the emoji of a reaction.

    This test only keeps prose out. A reaction of MeshCore One carries the emoji itself,
    and the line under it is a hash of eight characters. Thus two lines of prose whose
    second line has eight letters could look like a reaction, and this test refuses them.

    The rule is one grapheme, and then one of two things. Either the text carries a
    variation selector or a key cap, which both ask for the emoji form of whatever is in
    front of them, so ``1`` with a key cap passes and a bare ``1`` does not. Or the first
    character is a symbol (:data:`_SYMBOL`) at U+2000 or above.

    That second test is a little stricter than the app that sends the format, which takes
    any character at U+2000 or above. A Chinese character is above it, so there a line of
    Chinese with eight letters under it reads as a reaction. No emoji picker offers a
    letter, so nothing is lost by refusing one.
    """
    if not _one_grapheme(text):
        return False
    if any(char in _VARIATION or char == _KEYCAP for char in text):
        return True
    base = text[0]
    return ord(base) >= _EMOJI_FLOOR and unicodedata.category(base) == _SYMBOL


# -- reading a reaction off the air ----------------------------------------------------

#: MeshCore Open version 3: ``r:`` and then the hash of the target and the index of the
#: emoji.
_OPEN_V3 = re.compile(r"^r:([0-9a-f]{4}):([0-9a-f]{2})\Z")

#: MeshCore Open version 1: ``r:`` and then the time in milliseconds, one or two hashes of
#: its own, and the emoji itself. MeshTerm only recognizes this old form.
_OPEN_V1 = re.compile(r"^r:\d+_[0-9A-Za-z]+(?:_[0-9A-Za-z]+)?:(.+)\Z")

#: MeshCore One on a channel: the name of the target sender, the emoji, and the hash.
_MC1_CHANNEL = re.compile(r"^@\[(.*)\](.+?)[\n ]([0-9A-Za-z]{8})\Z")

#: MeshCore One on a channel, from an older build, which puts the emoji first.
_MC1_CHANNEL_OLD = re.compile(r"^(.+?)@\[(.*)\][\n ]([0-9A-Za-z]{8})\Z")

#: MeshCore One in a direct message: the emoji and the hash, with no name.
_MC1_DM = re.compile(r"^(.+?)\n([0-9A-Za-z]{8})\Z")


def recognize(text: str, *, is_channel: bool) -> Reaction | None:
    """Read ``text`` as a reaction, or return ``None`` when it is an ordinary message.

    A channel reaction and a direct reaction of MeshCore One are written differently, and
    only the channel form names the target sender. Thus this function must know which
    conversation the message arrived in. MeshTerm never reads a channel form in a direct
    message, or the other way round.

    Args:
        text: The body of the message. On a channel it is the body alone, without the
            ``Name: `` prefix of the node that sent it (refer to
            :func:`~meshterm.core.channels.split_channel_sender`).
        is_channel: Whether the message came in on a channel.

    Returns:
        The reaction, or ``None`` when the text is an ordinary message.
    """
    match = _OPEN_V3.match(text)
    if match is not None:
        emoji = emoji_at(int(match.group(2), 16))
        if emoji is None:
            return None
        return Reaction(emoji, plain_mark(emoji), Dialect.OPEN_V3, match.group(1))
    match = _OPEN_V1.match(text)
    if match is not None:
        emoji = match.group(1)
        if not is_reaction_emoji(emoji):
            return None
        return Reaction(emoji, plain_mark(emoji), Dialect.OPEN_V1)
    return _read_mc1_channel(text) if is_channel else _read_mc1_dm(text)


def _read_mc1_channel(text: str) -> Reaction | None:
    """Read a channel reaction of MeshCore One, in either order of its two parts."""
    match = _MC1_CHANNEL.match(text)
    if match is not None:
        sender, emoji, token = match.group(1), match.group(2), match.group(3)
    else:
        match = _MC1_CHANNEL_OLD.match(text)
        if match is None:
            return None
        emoji, sender, token = match.group(1), match.group(2), match.group(3)
    if not is_reaction_emoji(emoji):
        return None
    target = normalize_mc1_hash(token)
    if target is None:
        return None
    return Reaction(emoji, plain_mark(emoji), Dialect.MC1_CHANNEL, target, sender)


def _read_mc1_dm(text: str) -> Reaction | None:
    """Read a direct reaction of MeshCore One: the emoji, a newline, and the hash."""
    match = _MC1_DM.match(text)
    if match is None:
        return None
    emoji = match.group(1)
    if not is_reaction_emoji(emoji):
        return None
    target = normalize_mc1_hash(match.group(2))
    if target is None:
        return None
    return Reaction(emoji, plain_mark(emoji), Dialect.MC1_DM, target)


# -- finding the message that a reaction answers ---------------------------------------

#: How many of the newest messages of the conversation MeshTerm hashes to find a target. A
#: reaction follows the message that it answers closely, so an older message is not a
#: candidate, and a bound keeps the work small on a handheld.
_SCAN_LIMIT = 200

#: The seconds to try around the time that MeshTerm stored for one of *our own* messages,
#: in the order of how likely each one is. MeshTerm stamps a message that it sends from
#: our own clock, a moment before the radio transmits it. The sender time that the other
#: app hashed came from the clock of the companion, at the moment of the transmission. So
#: the two are a second or two apart, in either direction, because they are two clocks. A
#: message that we received needs none of this: MeshTerm stored exactly the sender time
#: that the other app hashed, so only offset zero applies to it.
_OWN_OFFSETS_S = (0, 1, 2, -1, -2)

#: The largest time that fits the 32-bit field of a hash of MeshCore One.
_MAX_TIMESTAMP = 0xFFFFFFFF


def _seconds_to_try(message: ChatMessage) -> tuple[int, ...]:
    """The times in whole seconds to hash for ``message`` (refer to :data:`_OWN_OFFSETS_S`)."""
    stamp = message.created_at
    if stamp.tzinfo is None:  # every stored time is UTC (refer to the writing standard)
        stamp = stamp.replace(tzinfo=timezone.utc)
    base = int(stamp.timestamp())
    offsets = _OWN_OFFSETS_S if message.outbound else (0,)
    return tuple(base + offset for offset in offsets if 0 <= base + offset <= _MAX_TIMESTAMP)


def _target_pairs(
    message: ChatMessage, *, is_channel: bool, self_name: str | None
) -> tuple[tuple[str | None, str], ...]:
    """The ``(sender name, body)`` pairs to hash for ``message``.

    Both hashes run over the body of the target message without the ``Name: `` prefix of a
    channel, and the hash of MeshCore Open also takes the name of the sender. A direct
    message has no prefix and no name in its hash.

    A channel message that we received carries the prefix, and MeshTerm and MeshCore One
    do not cut it off in exactly the same way. MeshTerm refuses a name that is only digits
    or a body that starts a URL (refer to
    :func:`~meshterm.core.channels.split_channel_sender`), and MeshCore One cuts at the
    first colon and removes the spaces and tabs around the body. Where the two disagree,
    this function offers both readings, so that one odd name cannot lose the target.
    """
    if not is_channel:
        return ((None, message.text),)
    if message.outbound:
        return ((self_name, message.text),)
    name, body = split_channel_sender(message.text)
    pairs = [(name, body)]
    head, colon, tail = message.text.partition(":")
    if colon:
        other = (head.strip(" \t") or None, tail.strip(" \t"))
        if other != (name, body):
            pairs.append(other)
    return tuple(pairs)


def _hash_matches(
    reaction: Reaction, seconds: int, name: str | None, body: str, *, is_channel: bool
) -> bool:
    """Whether the target hash of ``reaction`` is the hash of this time, name, and body."""
    if reaction.dialect is Dialect.OPEN_V3:
        return open_hash(seconds, name if is_channel else None, body) == reaction.target_hash
    return mc1_hash(body, seconds) == reaction.target_hash


def matches(
    reaction: Reaction,
    message: ChatMessage,
    *,
    is_channel: bool,
    self_name: str | None = None,
) -> bool:
    """Whether ``message`` is the message that ``reaction`` answers.

    A channel reaction of MeshCore One names the sender of its target beside the hash, so
    that name must agree as well. The hash of MeshCore Open already holds the name.
    """
    if reaction.target_hash is None:
        return False
    pairs = _target_pairs(message, is_channel=is_channel, self_name=self_name)
    times = _seconds_to_try(message)
    for name, body in pairs:
        if reaction.dialect is Dialect.MC1_CHANNEL and (reaction.target_sender or "") != (
            name or ""
        ):
            continue
        for seconds in times:
            if _hash_matches(reaction, seconds, name, body, is_channel=is_channel):
                return True
    return False


def find_target(
    reaction: Reaction,
    messages: Sequence[ChatMessage],
    *,
    is_channel: bool,
    self_name: str | None = None,
    before: int | None = None,
) -> int | None:
    """The index in ``messages`` of the message that ``reaction`` answers, or ``None``.

    Neither hash is a message id, so MeshTerm cannot look a target up. It hashes the
    messages that it stored for the conversation and compares. The search starts at the
    message in front of the reaction and goes back from there, because a reaction always
    answers a message that came first. It stops at the first message that matches, and it
    reads at most :data:`_SCAN_LIMIT` messages.

    ``before`` is what makes the search start in the right place. Without it the search
    starts at the newest message of the whole conversation, which is wrong in two ways: it
    can match a message that arrived *after* the reaction, which no reaction can answer,
    and in a conversation longer than :data:`_SCAN_LIMIT` it never reads as far back as
    the reaction itself, so an older reaction finds nothing.

    The answer is ``None`` in three cases, and the transcript then shows the reaction with
    no target named. The reaction is an old MeshCore Open version 1, which carries no hash
    to compare. Or the target is a message that MeshTerm never stored, because MeshTerm
    was not listening when it went out. Or the target is one of our own messages whose
    stored time is further from the time of the companion than
    :data:`_OWN_OFFSETS_S` allows.

    Args:
        reaction: The reaction that MeshTerm read (refer to :func:`recognize`).
        messages: The messages of the conversation, oldest first.
        is_channel: Whether the conversation is a channel.
        self_name: Our own name, which the hash of one of our own channel messages holds.
        before: The index in ``messages`` of the message that carries the reaction. The
            search starts at the message in front of it. ``None`` starts at the newest
            message, which is only right when the reaction is the newest message.

    Returns:
        The index of the target in ``messages``, or ``None``.
    """
    if reaction.target_hash is None:
        return None
    start = len(messages) if before is None else min(before, len(messages))
    for index in range(start - 1, max(0, start - _SCAN_LIMIT) - 1, -1):
        if matches(reaction, messages[index], is_channel=is_channel, self_name=self_name):
            return index
    return None
