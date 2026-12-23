# SPDX-License-Identifier: Apache-2.0
"""The shared mark constants: node-type glyphs, their colours, and path sentinels.

The spatial screens of the app (the map, the path graph, the braille rasters, and the
node rows) all mark nodes with the same marks in the same hues. Several of them need the
constants *without* the code around them. Before this module, ``ui.widgets`` put
``map_render``, ``mapcanvas``, and ``pathgraph`` on the boot path for a few tuples and
type aliases. This was approximately 60 ms of import time on the PicoCalc. Now the
constants are here, with no dependencies, and the large modules import *from* the
constants instead of holding them. ``map_render``, ``mapcanvas``, and ``pathgraph``
export their old names again, so the code that imports from those modules does not
change.
"""

from __future__ import annotations

from collections.abc import Callable

#: An ``(r, g, b)`` colour triple, 0 to 255 for each channel (the colour type of a raster
#: or a canvas).
RGB = tuple[int, int, int]


def parse_hex(color: str) -> RGB:
    """Convert ``"#rrggbb"`` (or ``"rrggbb"``) to an ``(r, g, b)`` tuple."""
    c = color.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))


# The palette of markers, shared in the whole app. Each marker is white, and its shape
# tells what it is (JP, 2026-10-14): a ``●`` for an ordinary node and a ``▲`` for a
# repeater, in the ``type.*`` white of the theme. They were pink and violet, the hues that
# a map never has. Our node is the star, in the white of ``you`` (JP, 2026-10-14). It was
# yellow, and then the hue of our key. A node that was heard but never identified is a
# light grey ring. Each glyph is in the PicoCalc console font.
#
# The colour of a mark is any value that :func:`~meshterm.ui.theme.mark_rgb` takes: a
# literal hex, or the name of a theme style when the platform must choose the shade. The
# unknown ring has a name (``node.unknown``), so that the ring and the grey label beside
# it can never be different. Our star has the name ``you``, the white of our node in each
# list, and the two type marks have their ``type.*`` names, so that the console chooses
# its own white.
SELF_MARK = ("★", "you")
REPEATER_MARK = ("▲", "type.repeater")
NODE_MARK = ("●", "type.node")
UNKNOWN_MARK = ("○", "node.unknown")

#: The only concealed character. One bullet replaces one character of a value that the
#: screen hides: a password that the user types (``ui/tui/prompt.py``), or the BLE pairing
#: PIN on the Device info page. The concept has one glyph, so a row of these glyphs has the
#: same meaning where it appears. It is *not* the ``●`` of an unread message or a node, on
#: purpose. Those marks have a meaning, and this one means "not shown".
MASK_MARK = "•"

#: The padlock of a locked contact: at the start of its row in the Contacts list, and before
#: its name on its sender chip in a chat. It is the private-channel ``🔒`` of the icon
#: lexicon, because it means the same thing (this item is closed to something). It goes
#: through :func:`~meshterm.ui.theme.glyph`, which gives the hand-drawn padlock ``⚿`` of the
#: font on the PicoCalc. An unlocked contact draws nothing. The mark is an exception that
#: the user must notice, and a lane of open padlocks makes the few closed padlocks hard to
#: see.
LOCK_ICON = "🔒"

#: The mark of a **managed node**: a node whose admin password MeshTerm stores (JP,
#: 2026-11-02). It is the ``🔑`` of a credential key in the icon lexicon, because the stored
#: password is what makes the node one that the user manages. It is in the same column as
#: the padlock in the Contacts list, before the type glyph, and on the node page next to
#: the type. :func:`~meshterm.ui.theme.glyph` gives the ``*`` of a masked secret on the
#: PicoCalc. A node that is not managed draws nothing, for the same reason as the padlock.
MANAGED_ICON = "🔑"

#: The mark of an **archived contact**: a contact that a sweep took off the device, and that
#: MeshTerm keeps here in full (JP, 2026-11-25). It is the ``💾`` that the archive already
#: has on the sweep row and on the node page, because the state and the move that makes it
#: are one concept. A chat puts it before the name on the sender chip, in the place of the
#: padlock of a locked contact. The two can never meet there: only a live contact can have a
#: lock (refer to :meth:`~meshterm.ui.node_detail_screen.ContactPages.lock_state`). It goes
#: through :func:`~meshterm.ui.theme.glyph`, which gives the ``⌂`` of "put it in a safe
#: place" on the PicoCalc. A live contact draws nothing, as for the padlock.
ARCHIVED_ICON = "💾"

#: The mark of a **muted node**: a node that the user silenced (JP, 2026-12-03). It is the
#: ``🙊`` of "this one says nothing here", and not the ``🔔``/``🔕`` pair of a channel. Those two
#: are a notification switch, and a mute on a node does more: the node makes no sound, it
#: adds nothing to the unread count, and a conversation that it shares with others leaves
#: its messages out (refer to :mod:`~meshterm.core.mutes`). It is in the same column as the
#: padlock in the Contacts list, and next to the type on the node page.
#: :func:`~meshterm.ui.theme.glyph` gives the ``·`` mute dot of the handhelds, which is the
#: same stand-in as the ``🔕`` of a channel, the way the padlock serves both the lock and the
#: unlock. No surface mixes the two: a Contacts row holds no channel, and a channel list holds
#: no node. An em dash was tried there first and dropped, because a column lane already uses
#: that character for a value that is absent. A node that is not muted draws nothing, as
#: for the padlock.
MUTED_ICON = "🙊"

#: The mark of a **narrow hash**: a node that routes on fewer bytes of a key than our own
#: node does (JP, 2026-12-22). It is the ``⚠`` warn mark of the app, which the font of each
#: handheld draws, and not an icon: the width is a fault to notice, not a state to switch.
#: A chat puts it at the end of the label of the sender chip, after the name, because the
#: place before the name belongs to the padlock and the archive mark. It keeps the ``warn``
#: amber there, as it does on each other surface: a warning sign is yellow on dark wherever
#: a reader meets one (JP, 2026-12-22), and the fill of a chip is dark for every hue.
#: The node page says the two widths in words (refer to
#: :mod:`~meshterm.services.hash_widths`). A node that agrees with us, and a node whose
#: width we never heard, draw nothing: the mark is the exception.
NARROW_HASH_MARK = "⚠"

#: The request **draw the character before me as text, and not as a colour emoji**
#: (``U+FE0E``, the text variation selector). It is zero cells wide, so it changes no lane.
#:
#: A terminal that has no glyph for ``⚠`` in the font the user chose takes one from the
#: emoji font instead, and the mark arrives as a filled amber triangle among the plain
#: marks around it (JP, 2026-12-22: "it shouldn't be colored"). A status mark of this app
#: carries its meaning in its shape and takes its colour from the text it sits in, so an
#: icon in colours of its own is wrong wherever it lands. This selector is the one request
#: a terminal understands. Where the chosen font has the glyph, the terminal draws it.
#:
#: It cannot help where that font has no ``⚠`` at all, because then there is nothing to
#: draw but the emoji. A patched Nerd Font is the answer there
#: (:data:`NARROW_HASH_MARK_NERD`).
#:
#: It never reaches a handheld: the fold at the render boundary removes each zero-width
#: character (:data:`~meshterm.ui.theme._FOLD_SINGLES`), as it does for ``U+FE0F``.
TEXT_PRESENTATION = "\ufe0e"

#: The same mark where the terminal has a **patched Nerd Font**: the solid warning triangle
#: of that patch (``nf-fa-warning``), chosen by :func:`~meshterm.ui.widgets.narrow_hash_mark`
#: (JP, 2026-12-22).
#:
#: The Unicode ``⚠`` has a text presentation and an emoji presentation, and a terminal
#: draws the text one unless the character carries the ``U+FE0F`` selector. A coder font
#: draws that text presentation as a small hollow outline, which is faint beside the
#: filled marks around it. The selector would give the colour emoji, and it would also make
#: the mark **two cells wide**, which a status mark of this app never is. This glyph is the
#: third answer: one cell, filled, drawn by the font the user already chose, and it takes
#: the ``warn`` amber as any text mark does.
#:
#: It lives in the Private Use Area, so only a Nerd Font has it. Nothing else may use it:
#: a terminal with the core powerline block alone, and each handheld (whose console font is
#: ours, and which reports ``core``), keep :data:`NARROW_HASH_MARK`.
NARROW_HASH_MARK_NERD = ""

#: What divides the **fields of one chip**: the padlock or the ``★`` before a name, and how
#: many bytes of a key the node routes on after it (refer to
#: :func:`~meshterm.ui.widgets.chip_fields`, JP, 2026-12-22).
#:
#: It is a vertical bar, and **never a chevron**. A chevron is how this app says *the route
#: goes on to the next node*: it is the seam between two hops of a path ribbon, and the
#: thin one is that seam where the two fills are too close to tell apart (refer to
#: :data:`~meshterm.ui.pathline.POWERLINE_THIN`). A chevron inside one chip would claim
#: that the fields are two nodes. The fields are facts about **one** node, so the mark that
#: divides them must say nothing about routes (JP, 2026-12-22).
#:
#: It is drawn **a step back from the words it divides**: a chip gives it the colour of a
#: thin seam, halfway between the label and the fill (JP, 2026-12-22). Thus it reads as a
#: fence and not as a word, in the same language as the line that two chips of one colour
#: draw between themselves.
#:
#: Of the bars, this is the one that nearly fills the cell: it reaches 94% of the line
#: height, where the plain ``|`` reaches 74% and leaves a gap at each end (measured in
#: MesloLGM Nerd Font). It is a box-drawing character, so each console font of a handheld
#: has it, and no terminal needs a patched font to draw it.
FIELD_MARK = "│"

#: Sentinels that name the endpoints of a path on the route graph. ``\x00`` never occurs
#: in a node hash, so the sentinels can share the namespace of node ids and not collide
#: with an id.
SRC_NODE = "\x00src"
DST_NODE = "\x00dst"

#: Gives the graph marker of a node id: a ``(glyph, colour)`` pair.
GlyphOf = Callable[[str], tuple[str, str]]

#: The graph label of a node, or ``None`` or ``""`` to leave the marker bare.
LabelOf = Callable[[str], str | None]

#: The colour in which the label of a node is drawn (usually the hue of the node name).
LabelRgbOf = Callable[[str], RGB]
