# SPDX-License-Identifier: Apache-2.0
"""The only route-graph widget: hop sequences drawn as a flow of paths from left to right.

This widget was extracted from the Message paths dialog, so that each screen that draws
walked (or planned) routes draws them the same way. A *layer* is one path: its relay hops,
an edge colour, and a draw priority. The widget puts each distinct path between a shared
left endpoint marker and a shared right endpoint marker.

All paths share their two endpoints (an origin on the left, our node on the right), and
each path is walked from left to right. Thus the picture is a *flow*: routes **diverge**
from the origin, go on their own course, and **converge** back into our node. They share a
relay where their walks agree.

The work has two parts. :mod:`~meshterm.ui.pathlayout` decides the geometry: a column and a
lane for each node, and the points through which each long line goes. This module draws
that geometry: the lines, the markers, the labels, and the colours. In detail:

* **Columns and lanes**: a node is in a *column* by how far along its routes it is, and on
  the *lane* that the layout gives it. The layout has one aim, a picture that is easy to
  read, and its first measure is the number of places where two lines cross. Thus it puts
  the routes in the vertical order that crosses least, and no route owns the middle of the
  graph. The path with the highest *priority* (for example the route with the best
  evidence) is only the path that bends least. The priority sets the geometry. A separate
  *emphasis* rank selects which route is drawn emphasized (on top, so it wins any shared
  cell), and it moves no marker. Thus a caller can give the emphasis to a different route,
  and the layout of the picture does not change.
* **Track points**: a line that crosses a column in which its route visits no node does
  not go through the markers of that column. It holds a place of its own there (a *track
  point*), and it bends around them. Thus a line through a marker always means that the
  route goes through that node, and a route that skips a relay looks like a skip. Two long
  lines that leave one node, or that arrive at one node, can share a track point next to
  that node (a *join*). They then draw as one line from the node to the shared place, and
  they divide there.
* **Level seating**: the line enters and leaves each node on a *level tangent*. Thus a
  relay that is off the lane of its neighbours looks like a gentle rise and settle, never a
  pointed peak or valley. Between two nodes on different lanes, the shift leaves the first
  node level, moves across, and arrives level at the second node. The only bends are the
  soft level→curve→level eases, never a bare right angle in open canvas. The curve spans the
  full gap, not a centred part with flat platforms on its two sides, because a corner
  between a platform and the curve draws a heavy braille *knee*. Thus the stroke goes
  continuously from node to node and stays an even, thin arc (refer to :data:`_CURVE_SPAN`).
* **Shared relays** draw as one marker (a route that uses a hop again is not a new node).
  Each route that goes through the relay bends to that marker, and then goes back to its
  own lane. This shape shows the alternative as a branch through the shared node, which is
  exactly what the evidence tells.
* **Revisits**: that merge is correct across paths (two routes went through one relay), but
  it is wrong in one path. When one walk touches the same hop two times, that hop is not a
  node that two routes share. It is a **cycle**, and a flow from left to right has no place
  for a cycle. The layout must turn one edge of the cycle around to seat it. Then the line
  of the walk goes forward, back, and forward again, and the order of the walk is lost.

  Instead, ``allow_duplicate_nodes`` gives each revisit its own marker (refer to
  :func:`_split_revisits`). This keeps the flow without cycles, and draws the walk in its
  true order. The cost is that one node can show two times, so a caller that turns it on
  must tell the user so on the surface (:func:`~meshterm.ui.widgets.revisit_note`). It is
  opt-in, because the caller must make this choice. A path that MeshTerm *composed* (the
  scored walk of the Trophy case) collapses a revisit on purpose. But an **observed** via
  chain must be drawn as heard: its hops are named by a one-byte hash, so a repeat is as
  probably two nodes with the same hash byte as a real loop.
* **Two-way pairs**: two nodes that the walks join in both directions share one column,
  one directly above the other, and one straight vertical line joins them. That is a real
  two-way hop, and the only place where a straight vertical line is true. Three or more
  nodes that are joined in that way are a knot, which a caller contracts to one marker
  before it draws (refer to :func:`bidir_clusters`).
* **Diverge and converge**: the fan at each end is a flow, not a switchboard. Routes leave
  the origin on one line while their walks agree, and then go off one at a time to their
  lanes (the divergence). On the right, they do the opposite into our node (the
  convergence). Each edge draws exactly one time, however many routes share it.
* **A short canvas**: while the row budget can hold it, a label row separates each two
  lanes. A budget that is too short puts the lanes on text rows that are next to each
  other instead, so the graph still fits a handheld. Only a column with more markers and
  lines than the budget has rows lets two of them share a row.
* **Emphasis dims the rest**: when one layer has more emphasis than the others, it is the
  only path in colour. Each node that it does not go through draws its marker and its
  label in one dark grey (:data:`_OFF_ROUTE`), the same dim colour as its unused lines. A
  fan is one route that the user compares with its alternatives, and markers in full hue
  along the grey lines contradicted what the emphasis told. The endpoints are never dimmed
  (all paths go through them), and the glyphs keep their shapes: a repeater off the route
  is still ``▲``, and only its colour is dim. When there is no emphasis to compare (one
  path, or a fan with all layers equal), nothing is dim, and the colours of the caller
  stay as they are.
* **Labels** are directly above or below their marker, on the side away from the middle of
  the graph, and a place with no drawn lines is preferred. An endpoint moves its label
  inward from the edge of the canvas, so that a long name is still next to its marker. A
  caller that wants a node without a label returns ``None`` for it.

All the drawing renders onto a :class:`~meshterm.ui.mapcanvas.MapCanvas`. The caller
supplies the callbacks for the glyph, the label, and the colour of each node. Thus the
widget does not have to know about the contact list or the theme.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from ..services.topology import is_path_hash
from .mapcanvas import MapCanvas
from .marks import (  # noqa: F401 - the canonical home, re-exported for existing importers
    DST_NODE,
    RGB,
    SRC_NODE,
    GlyphOf,
    LabelOf,
    LabelRgbOf,
    parse_hex,
)
from .pathlayout import LANE_PITCH_ROWS, layout_graph, merge_bidir_pairs
from .theme import mark_rgb

#: Joins a hop id to its occurrence index when ``allow_duplicate_nodes`` gives each revisit
#: of a path its own marker. It uses the same guarantee as the endpoint sentinels (NUL never
#: occurs in a hex hop id). Thus a qualified id can never be the same as a real id, and
#: :func:`_base_node` changes it back before any callback of the caller sees it.
_OCCURRENCE_SEP = "\x00#"

#: The part of the horizontal column gap of a lane change that the eased curve uses. If the
#: value is smaller, the rest splits into two flat platforms, one on each side of the curve.
#: The value is the full gap: the curve goes continuously from one node to the next, with
#: no separate flat segment. A shorter curve leaves flat platforms, but it brings back a
#: **corner** where a platform (slope 0) meets the rising curve. That corner makes a heavy
#: braille *knee* (a cell with 3 or 4 dots filled) that looks thick, and more so when the
#: end tangent of the curve is shallower. When the curve spans the full gap, there is no
#: corner, so the stroke stays an even, thin arc from end to end. The nodes are still
#: level, because the end tangents of the curve stay horizontal (refer to :data:`_BEND_K`).
#: Thus each marker has a flat point, without a platform run. (In a very narrow column, a
#: shift of a full lane is necessarily steep up to the node, so its marker is on a gentle
#: slope, not fully level. That is the true cost of a thin stroke there.)
_CURVE_SPAN = 1.0

#: The shortest horizontal run that a lane change gets, also for a hop of one lane. Thus a
#: narrow column gap still bends across some dots, and does not jump in one abrupt step.
_MIN_SHIFT_DOTS = 4

#: The distance of the bezier control points in from each end, as a fraction of the
#: horizontal span of the shift. Each control point is level with its own end, so the curve
#: leaves and enters each node horizontally. Now that the curve spans the full gap
#: (:data:`_CURVE_SPAN`) with no separate platform, this flat end tangent is what keeps a
#: node level. The value is a balance with thinness. A higher value keeps the tangent flat
#: for longer (a better-seated node), but makes the middle of the curve steeper to
#: compensate (a thicker centre). A lower value spreads the drop more evenly (thinner), but
#: tilts the tangent at the node (a marker on a slope). The value is tuned to keep the
#: marker almost level while the stroke stays an even, thin arc between nodes.
_BEND_K = 0.4

#: The distance in dots from the flow arrow to our marker, on its left: one cell. Thus the
#: arrow is part of the trunk as ``▶★``, and it shows the direction node → our node with
#: enough space for the endpoint.
_ARROW_GAP_DOTS = 2

#: The dim colour of each node off the emphasized path, for its marker and for its label,
#: in the two encodings that the callbacks use. The purpose of a fan is to compare one route
#: with its alternatives. The picture shows which route that is only if all the rest is
#: dim. The unused lines already draw grey, and a marker in full hue with a label in full
#: hue on such a line is the most visible thing in the frame (JP, 2026-09-04). Each value in
#: this range folds to the dark-grey slot of the console, so the rule stays the same after
#: the 16-colour quantizer.
_OFF_ROUTE: RGB = (110, 110, 110)
_OFF_ROUTE_HEX = "#{:02x}{:02x}{:02x}".format(*_OFF_ROUTE)

#: The glyph of the flow arrow in the trunk directly before our node, so that the full flow
#: reads better as a directed run (node → our node), not as a map with no direction.
# _ARROW_GLYPH = "▶"
_ARROW_GLYPH = ""

#: How much the emphasis of a layer outranks its layout priority when edges compete for a
#: cell. The emphasis applies at draw time: the selected path draws on top and wins any
#: shared cell. It must be larger than any range of priority values, so it is scaled far
#: past the small priorities that the widget gets. The layout geometry ignores the emphasis
#: fully. Only the colour and the z-order of the drawn edges follow it (refer to
#: :func:`_draw_rank`). Thus when a different path gets the emphasis, the same picture is
#: drawn again in new colours, and its layout does not change.
_EMPHASIS_BOOST = 1_000_000


@dataclass(frozen=True)
class PathLayer:
    """One path drawn on the route graph.

    Attributes:
        hops: The relay node ids between the endpoints, in walk order. If it is empty, the
            path goes straight across from endpoint to endpoint.
        color: The colour of the edges of the path.
        priority: The **layout** rank. The path with the highest priority bends least, and
            it keeps its direction where the walks make a cycle. The geometry depends only
            on the walks and on this value, never on :attr:`emphasis`. A caller that wants
            the drawn picture to stay the same while it moves the emphasis keeps the
            priority of each path constant.
        emphasis: The **draw** rank: the emphasis, on top of the fixed geometry. Where edges
            share a cell (or cross), the path with more emphasis gets the colour and draws
            on top. It moves no marker. The default is ``0`` (all paths are equal, so the
            colour comes from :attr:`priority` as before). A caller that shows the selection
            by emphasis changes this value, not the priority. Thus the layout stays the
            same, and only the colours change.
    """

    hops: tuple[str, ...]
    color: RGB
    priority: int
    emphasis: int = 0


def _collapse(layers: Sequence[PathLayer]) -> list[PathLayer]:
    """Fold layers with identical hop sequences onto one drawn path.

    When a known route is walked again, the route gets the emphasis, and it does not draw
    two times. The geometry keeps the strongest ``priority`` of the folded copies (so a
    shared route is where its best copy would be). The emphasis (the drawn colour and the
    order on top) follows the copy with the most emphasis, and that emphasis goes to the
    folded path. Thus two routes that are different only in an order inside a cluster,
    which the caller removed, are on one line. A selection of either route gives that line
    the emphasis, also when a copy with a higher priority owns the layout.
    """
    drawn: list[PathLayer] = []
    by_hops: dict[tuple[str, ...], int] = {}
    for layer in layers:
        at = by_hops.get(layer.hops)
        if at is None:
            by_hops[layer.hops] = len(drawn)
            drawn.append(layer)
        else:
            cur = drawn[at]
            top = layer if _draw_rank(layer) > _draw_rank(cur) else cur
            drawn[at] = PathLayer(
                cur.hops,
                top.color,
                max(layer.priority, cur.priority),
                max(layer.emphasis, cur.emphasis),
            )
    return drawn


def _coalesce_prefixes(layers: Sequence[PathLayer]) -> list[PathLayer]:
    """Fold a hop with too few bytes into the only longer id that it can be, across the layers.

    A relay can come into the graph at different hash widths in different paths: a 1-byte
    trace hop (``be``) next to a wider id of the same node (``be1d1c1dbc4b``). If they are
    drawn as they are, the node shows two times: two markers a column apart, often with the
    same resolved name. The graph of the observed topology coalesces what it can, but only
    where a hash has one meaning in the full contact list. A hash that starts two contacts
    (``be`` also starts ``bedd2b``) comes through to this point, although in these paths it
    can only be the one wide node that is present.

    Thus the widget closes the gap locally, with only the ids that the layers hold. It
    rewrites a short id to the longer id of which it is a strict prefix, when exactly one
    such id is present (and it follows a chain to its longest end). A short id that is a
    prefix of two distinct nodes that are present is really ambiguous, and stays as it is.
    Then the callbacks for each node see one id for each node, and any paths that the
    rewrite made identical collapse together later.
    """
    ids = {hop for layer in layers for hop in layer.hops}
    remap: dict[str, str] = {}
    remaining = set(ids)
    while True:
        pair = _prefix_merge(remaining)
        if pair is None:
            break
        short, long = pair
        remap[short] = long
        remaining.discard(short)
    if not remap:
        return list(layers)

    def resolved(hop: str) -> str:
        for _ in range(len(remap) + 1):  # follow a rewrite chain, with a guard against cycles
            if hop not in remap:
                break
            hop = remap[hop]
        return hop

    return [
        PathLayer(
            tuple(resolved(hop) for hop in layer.hops),
            layer.color,
            layer.priority,
            layer.emphasis,
        )
        for layer in layers
    ]


def _prefix_merge(nodes: set[str]) -> tuple[str, str] | None:
    """The next ``(short, long)`` id pair to fold among ``nodes``, else ``None``.

    A short hex id (less than the full width of 6 bytes) folds when all the longer present
    ids that extend it are on one prefix chain (the longest id starts with each of the
    others). Then the short id can only name that one node. The shortest ids come first, so
    that a chain collapses from its end.
    """
    for short in sorted(nodes, key=len):
        if len(short) >= 12 or not is_path_hash(short):
            continue
        exts = [
            other
            for other in nodes
            if other != short
            and len(other) > len(short)
            and is_path_hash(other)
            and other.startswith(short)
        ]
        if not exts:
            continue
        longest = max(exts, key=len)
        if all(longest.startswith(ext) for ext in exts):
            return short, longest
    return None


def revisited_hops(hops: Sequence[str]) -> tuple[str, ...]:
    """The hops that one path touches more than one time, in the order of first appearance.

    A caller applies this test before it decides to draw with ``allow_duplicate_nodes``.
    Then the caller names these hops in its warning (:func:`~meshterm.ui.widgets.revisit_note`),
    because a graph that draws one node two times must tell the user at least that. The test
    uses the ids as given. An observed via chain addresses its hops with one byte. At that
    width, a repeat is as probably two different nodes with the same hash byte as a packet
    that really walked a loop. Neither the path nor this widget can tell them apart, and
    that is exactly what the warning says.
    """
    counts: dict[str, int] = {}
    for hop in hops:
        if hop:
            counts[hop] = counts.get(hop, 0) + 1
    return tuple(hop for hop, seen in counts.items() if seen > 1)


def _split_revisits(layers: Sequence[PathLayer]) -> list[PathLayer]:
    r"""Give each revisit in a path its own node id, so that no walk folds into a cycle.

    The k-th occurrence of a hop in one layer becomes ``hop\\x00#k`` (the first occurrence
    keeps the bare id). Thus the flow has no cycle, and the layout can spread the walk
    evenly across its columns. The count is done for each layer, but the qualifier is
    positional. Thus occurrence *k* of a hop is the same id in each layer that goes that
    far. Two routes that go through one relay one time still merge on the bare id. The
    diverge and converge picture, which is the purpose of the widget, does not change, and
    only a real repeat in one path splits.
    """
    split: list[PathLayer] = []
    for layer in layers:
        seen: dict[str, int] = {}
        hops: list[str] = []
        for hop in layer.hops:
            nth = seen.get(hop, 0)
            seen[hop] = nth + 1
            hops.append(hop if nth == 0 else f"{hop}{_OCCURRENCE_SEP}{nth}")
        split.append(PathLayer(tuple(hops), layer.color, layer.priority, layer.emphasis))
    return split


def _base_node(node: str) -> str:
    """Change an internal id with an occurrence qualifier back to the node id of the caller.

    An id without a qualifier does not change.
    """
    return node.split(_OCCURRENCE_SEP, 1)[0]


def _unqualified(
    glyph_of: GlyphOf, label_of: LabelOf, label_rgb_of: LabelRgbOf
) -> tuple[GlyphOf, LabelOf, LabelRgbOf]:
    """Wrap the callbacks for each node, so that they get a split revisit as its real node.

    The occurrence qualifiers are private data of the widget. A caller supplies callbacks
    keyed on its own hop ids, and gets a marker, a label, and a hue for each node. Thus the
    two markers of a revisited hop draw identically (the same glyph, the same name, the same
    colour). The picture says "here twice", and does not make up a second identity.
    """

    def glyph(node: str) -> tuple[str, str]:
        return glyph_of(_base_node(node))

    def label(node: str) -> str | None:
        return label_of(_base_node(node))

    def label_rgb(node: str) -> RGB:
        return label_rgb_of(_base_node(node))

    return glyph, label, label_rgb


def _draw_rank(layer: PathLayer) -> int:
    """The draw rank for the edges of a layer: first the emphasis, then the layout priority.

    It controls only which colour wins a shared cell and which edge draws on top, never the
    placement of a node (only :attr:`PathLayer.priority` sets that). Thus a caller can give
    the emphasis to a different path (it increases its :attr:`~PathLayer.emphasis`). Then the
    graph is drawn again in new colours over the same layout, and no marker moves.
    """
    return layer.priority + layer.emphasis * _EMPHASIS_BOOST


def _highlighted(drawn: Sequence[PathLayer], seqs: Sequence[tuple[str, ...]]) -> set[str] | None:
    """The nodes on the one emphasized path, or ``None`` when no single path has the emphasis.

    An emphasis is a *comparison*, so at least two paths and exactly one winner are
    necessary. One path alone has nothing to compare with. A fan whose layers all have the
    same emphasis (the default: a picture with no selection) has no single route, so nothing
    is dimmed. In both cases, the function returns ``None``, and then the colours of the
    caller are used exactly as given.

    The returned set has the endpoints, because all paths go through them. A selection never
    makes the origin or our node different.
    """
    if len(drawn) < 2:
        return None
    top = max(layer.emphasis for layer in drawn)
    lit = [i for i, layer in enumerate(drawn) if layer.emphasis == top]
    return set(seqs[lit[0]]) if len(lit) == 1 else None


def _dim_off_route(
    glyph_of: GlyphOf, label_rgb_of: LabelRgbOf, lit: set[str]
) -> tuple[GlyphOf, LabelRgbOf]:
    """Wrap the marker and label colour callbacks to draw all nodes outside ``lit`` grey.

    The callbacks of the caller are still asked about each node on the emphasized path, so a
    node there keeps the hue that its screen gives it. Off the path, ``label_rgb_of`` is not
    called, and the colour that ``glyph_of`` returns is not used. The glyph does not change:
    a repeater off the route is still ``▲``, and only its colour is dim.
    """

    def glyph(node: str) -> tuple[str, str]:
        mark, colour = glyph_of(node)
        return mark, (colour if node in lit else _OFF_ROUTE_HEX)

    def rgb(node: str) -> RGB:
        return label_rgb_of(node) if node in lit else _OFF_ROUTE

    return glyph, rgb


def render_path_graph(
    layers: Sequence[PathLayer],
    width: int,
    *,
    glyph_of: GlyphOf,
    label_of: LabelOf,
    label_rgb_of: LabelRgbOf,
    min_rows: int = 5,
    max_rows: int = 15,
    lane_pitch: int = LANE_PITCH_ROWS,
    allow_duplicate_nodes: bool = False,
) -> list[str]:
    """Draw the diverge/converge route-flow graph and return its ANSI lines.

    Args:
        layers: The paths to draw. The walks and the ``priority`` of each path set the
            geometry, and the path with the highest priority bends least. A separate
            ``emphasis`` (default ``0``) decides which path is drawn with emphasis (on top,
            so it wins any shared cell), and it moves no marker. Thus when a different path
            gets the emphasis, the same layout is drawn again in new colours. Layers with
            identical hop sequences collapse to one drawn path, which the highest priority
            among them owns.
        width: The width of the canvas, in cells.
        glyph_of: The marker glyph and its colour for each node id (the endpoints use the
            keys :data:`SRC_NODE` and :data:`DST_NODE`). The colour is any value that
            :func:`~meshterm.ui.theme.mark_rgb` accepts: a literal ``#rrggbb`` or the name of
            a theme style.
        label_of: The label text for each node id (``None`` or ``""`` gives a bare marker).
            A label stays complete, but if it is wider than the canvas, it is ellipsized to
            fit.
        label_rgb_of: The label colour for each node id.
        min_rows: The minimum number of canvas rows to draw, however few lanes there are.
        max_rows: The maximum number of canvas rows to use. A graph with more lanes than can
            fit puts its lanes nearer to each other, instead of growing past this number.
        lane_pitch: The text rows between the markers of lanes that are next to each other
            (thus ``lane_pitch - 1`` blank rows pad each gap). The row budget makes the
            pitch smaller when there are many lanes, and never makes it larger when there
            are few. The default is :data:`~meshterm.ui.pathlayout.LANE_PITCH_ROWS`.
        allow_duplicate_nodes: Draw a hop that a path touches two times as two markers,
            instead of one folded marker. It is off by default, because the fold is correct
            for a path that the caller composed. Turn it on for an **observed** walk. For
            such a walk, the fold makes a cycle, and the flow from left to right cannot
            show the order of a cycle (refer to the module docstring). With this argument,
            the walk draws in its true order. The cost is that one node can show
            two times, and the caller must tell the user so on the surface
            (:func:`~meshterm.ui.widgets.revisit_note`, with the result of
            :func:`revisited_hops`). Relays that two paths share merge in both cases.

    Returns:
        One ANSI string for each canvas row (an empty list when there are no layers to
        draw).
    """
    if not layers:
        return []

    drawn = _collapse(_coalesce_prefixes(layers))
    if allow_duplicate_nodes:
        # After the prefix fold and the identical-path fold, so that the count of revisits uses
        # the ids that are drawn. A hop that only looks repeated at two hash widths first
        # coalesces to one id, and then it is correctly counted as one visit.
        drawn = _split_revisits(drawn)
        glyph_of, label_of, label_rgb_of = _unqualified(glyph_of, label_of, label_rgb_of)
    seqs = [(SRC_NODE, *layer.hops, DST_NODE) for layer in drawn]

    # When one path has more emphasis than the rest, all that is not on it is dim. The nodes
    # of the emphasized path keep their hue, and each other marker and label draws in the
    # :data:`_OFF_ROUTE` grey. The membership test uses the graph's own id space (after
    # the prefix coalesce, the identical-path collapse, and the revisit split). Thus a relay
    # that the selected route reaches by a short hash still counts as on the route, after it
    # is folded into the wide marker that is drawn for it.
    lit = _highlighted(drawn, seqs)
    if lit is not None:
        glyph_of, label_rgb_of = _dim_off_route(glyph_of, label_rgb_of, lit)

    # The order of first appearance for each node, so that the layout is identical at each
    # paint. A set of string ids with a hash seed iterates in an order that changes from run
    # to run. Then the labels compete in a different order each time, and the graph jumps
    # between frames.
    ordered_nodes: list[str] = []
    seen: set[str] = set()
    edges: set[tuple[str, str]] = set()
    for seq in seqs:
        for node in seq:
            if node not in seen:
                seen.add(node)
                ordered_nodes.append(node)
        edges.update(pairwise(seq))

    # The geometry reads only the walks and the layout priority of each path, never its
    # colour or its emphasis. Thus when a different path gets the emphasis, the same layout
    # is drawn again in new colours. The layout also keeps its results, so a new paint of the
    # same graph does not search again (refer to :mod:`~meshterm.ui.pathlayout`).
    layout = layout_graph(
        tuple(seqs),
        tuple(layer.priority for layer in drawn),
        width,
        min_rows=min_rows,
        max_rows=max_rows,
        lane_pitch=lane_pitch,
    )
    pos = layout.pos
    canvas = MapCanvas(width, layout.rows)

    # A pair walked in both directions draws as the one true vertical line (the edge pass
    # below). The layout seats its two markers in one column, one directly above the other.
    bidir = {frozenset((u, v)) for (u, v) in edges if (v, u) in edges}

    # -- Edges. Collect each edge one time, keyed by its unordered node pair. An edge that two
    # routes share (or a pair walked in both directions) must draw only one time. If not, it
    # becomes a double line, one dot off itself (the Bresenham runs of two routes never go on
    # exactly the same dots). Each pair keeps the colour and the draw rank of the strongest
    # route through it. The strength is the draw rank, so that the emphasized route wins a
    # shared edge over a route that only has a higher priority. Thus the emphasis colours the
    # full selected route, and does not stop where it overlaps another route. A long edge
    # goes through its track points (``layout.vias``), which keep it off the markers of the
    # columns that it crosses.
    edge_style: dict[frozenset[str], tuple[int, RGB]] = {}
    for layer, seq in sorted(zip(drawn, seqs, strict=True), key=lambda ls: _draw_rank(ls[0])):
        rank = _draw_rank(layer)
        for u, v in pairwise(seq):
            key = frozenset((u, v))
            prev = edge_style.get(key)
            if prev is None or rank > prev[0]:
                edge_style[key] = (rank, layer.color)
    # Draw in ascending order of draw rank, so that the colour of the strongest route (or the
    # route with the most emphasis) wins any cell that two edges share, and is on top.
    for key, (rank, color) in sorted(edge_style.items(), key=lambda kv: kv[1][0]):
        u, v = tuple(key)
        canvas.draw_line(_route(u, v, pos, key in bidir, layout.vias.get(key, ())), color, rank)

    # -- An arrow in the trunk directly before our node, so that the full flow reads as a
    # directed run (node → our node), not as a map with no direction. It is one glyph in the
    # colour of the path with the highest priority. It reserves its cell, so the endpoint
    # label goes around it and does not collide with stray dots.
    best = max(range(len(drawn)), key=lambda j: drawn[j].priority)
    ax, ay = pos[DST_NODE]
    canvas.marker(ax - _ARROW_GAP_DOTS, ay, _ARROW_GLYPH, drawn[best].color)

    # -- Markers for each node (each endpoint and each relay draws one time).
    for node in ordered_nodes:
        glyph, colour = glyph_of(node)
        canvas.marker(*pos[node], glyph, mark_rgb(colour))

    _place_labels(
        canvas, ordered_nodes, pos, layout.lane, width, layout.rows * 2, label_of, label_rgb_of
    )
    return canvas.to_ansi_lines()


def _route(
    u: str,
    v: str,
    pos: dict[str, tuple[int, int]],
    bidir: bool,
    vias: Sequence[tuple[float, float]] = (),
) -> list[tuple[float, float]]:
    """The point chain for one edge (in dot coordinates), drawn as a multilane-highway flow.

    Two nodes on the same lane join with a level run. Two nodes on different lanes join with
    one smooth **shift**: a bezier S that leaves the first marker level, moves across the
    lanes between them, and arrives level at the second marker (refer to :func:`_sbend`).
    Thus there is no corner, only the eased level→curve→level of the shift.

    The shift spans the full column gap (:data:`_CURVE_SPAN`), not a centred part with flat
    platforms on its two sides. A platform meets the rising curve at a corner, and that
    corner draws a heavy braille *knee*. Thus the curve goes continuously from node to node,
    and the marker is on the level end tangent of the curve. The endpoints are markers on a
    lane like each other node, so the branches that diverge from the origin and the merges
    that converge into our node come from this one rule, with no special case for the
    endpoints.

    ``vias`` are the track points of a long edge (refer to :mod:`~meshterm.ui.pathlayout`),
    between the two markers in x order. The run applies the same level-or-shift rule from
    anchor to anchor (marker to track point to track point to marker). Thus a long edge
    eases onto its own lane, stays level across each column that it only crosses, and eases
    back in. It never cuts through a marker that its route does not visit. The only
    exception is ``bidir``: a pair walked in both directions draws as one straight segment
    between the markers (vertical, because the layout stacks them in one column). That is
    the only place where a vertical line is the true picture, and it is never bent.
    """
    (xu, yu), (xv, yv) = pos[u], pos[v]
    if bidir:
        return [(xu, yu), (xv, yv)]
    if xu > xv:  # orient the run from left to right
        (xu, yu), (xv, yv) = (xv, yv), (xu, yu)
    anchors: list[tuple[float, float]] = [(xu, yu), *sorted(vias), (xv, yv)]
    pts: list[tuple[float, float]] = [anchors[0]]
    for (xa, ya), (xb, yb) in pairwise(anchors):
        if ya == yb:
            pts.append((xb, yb))
            continue
        dx = xb - xa
        shift = min(dx, max(_MIN_SHIFT_DOTS, round(dx * _CURVE_SPAN)))
        stub = (dx - shift) // 2
        # A bezier S across the full gap. It has level tangents at the two ends, so it eases
        # out of and back into each anchor with no corner, and with no platform corner that
        # makes a heavy knee.
        pts.extend([*_sbend(xa + stub, ya, xb - stub, yb), (xb, yb)])
    return pts


def _sbend(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    """Sample a cubic-bezier S-curve from ``(x0, y0)`` to ``(x1, y1)``, level at the two ends.

    Each control point is level with its own endpoint (:data:`_BEND_K` of the span in from
    each side). Thus the tangent of the curve is horizontal where it meets the platforms: a
    smooth lane change that moves across and settles, instead of a hard diagonal. The samples
    are dense enough that the polyline rasterizes as a continuous curve. The convex hull
    keeps the curve inside the ``(x0, y0)–(x1, y1)`` box, so it never goes past its lane or
    column.
    """
    cx0 = x0 + _BEND_K * (x1 - x0)
    cx1 = x1 - _BEND_K * (x1 - x0)
    samples = max(4, int(abs(x1 - x0) + abs(y1 - y0)))
    pts: list[tuple[float, float]] = []
    for i in range(samples + 1):
        t = i / samples
        mt = 1.0 - t
        a, b, c, d = mt * mt * mt, 3 * mt * mt * t, 3 * mt * t * t, t * t * t
        pts.append((a * x0 + b * cx0 + c * cx1 + d * x1, a * y0 + b * y0 + c * y1 + d * y1))
    return pts


def bidir_clusters(sequences: Sequence[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """The groups of three or more nodes that make a bidirectional cluster (a flow SCC).

    Two nodes walked in both directions are a 2-cycle, which the graph draws as one tidy
    vertical pair. That is good by itself. Three or more nodes linked to each other in that
    way are a strongly connected knot that the flow from left to right cannot put in order.
    The layout can only stack them all in one column, where the lines between them go over
    each other and nobody can read the walk. A caller can give its path sequences (with the
    endpoints) to this function, to find those knots and contract each knot to one
    super-node before it draws. Thus the cluster shows as one marker, not as a jam. This is
    the only true way to seat a cycle in a DAG layout.

    Returns the member ids of each cluster in the order of first appearance (without the
    endpoints). One node alone, or the tidy pair of two nodes, is not a cluster, and the
    function does not return it.
    """
    edges = {pair for seq in sequences for pair in pairwise(seq)}
    ordered = list(dict.fromkeys(node for seq in sequences for node in seq))
    rep = merge_bidir_pairs(ordered, edges)
    groups: dict[str, list[str]] = {}
    for node in ordered:
        if node in (SRC_NODE, DST_NODE):
            continue
        groups.setdefault(rep[node], []).append(node)
    return [tuple(members) for members in groups.values() if len(members) >= 3]


def _place_labels(
    canvas: MapCanvas,
    ordered_nodes: list[str],
    pos: dict[str, tuple[int, int]],
    node_lane: dict[str, float],
    width: int,
    mid_y: int,
    label_of: LabelOf,
    label_rgb_of: LabelRgbOf,
) -> None:
    """Write the label of each node above or below its marker, away from the lines if possible.

    The endpoints come first, then the relays down the lanes, so that the named ends win any
    contest for a cell. The function tries each label first on the side away from the middle
    of the graph (to spread the text outward, off the busy centre). It prefers a row that the
    drawn lines do not already use. A node at a canvas edge moves its centre anchor inward
    far enough for the full name to fit. Such a node is an endpoint by construction, or a
    relay in a column near the origin or our node.

    A centred label that goes past the edge places nothing, and then the marker has no
    label, with no warning. When the two stacked rows are blocked, the label goes next to
    its marker instead. A name is shortened only when it is wider than the full canvas.

    **An endpoint searches two rows further out**, and only an endpoint. Each route ends
    at our node and starts at the other end, so the rows directly above and below an
    endpoint marker are exactly the cells in which the graph lanes converge on it. A name
    as long as ``Johnputer`` does not fit between those legs and the edge of the canvas,
    and the overprint below then drew it over the last cells of a leg: the lower route
    stopped under the name, as a line that goes nowhere. One row further out the name
    stands clear, and it is still the only name at that end of the graph, so it can name
    no other marker. A relay keeps the two near rows: its label is one hash byte among
    many, in a band of other relays, and two rows from its marker it would name the wrong
    one.
    """
    endpoints = [n for n in (DST_NODE, SRC_NODE) if n in pos]
    relays = sorted(
        (n for n in ordered_nodes if n not in (SRC_NODE, DST_NODE)),
        key=lambda n: (node_lane[n], pos[n][0]),
    )
    for node in [*endpoints, *relays]:
        label = label_of(node)
        if not label:
            continue
        if len(label) > width:
            label = label[: max(1, width - 1)] + "…"
        rgb = label_rgb_of(node)
        x, y = pos[node]
        # Clamp the centre cell so that the full label fits between the canvas edges. Without
        # the clamp, a marker near an edge centres its name off the canvas, places nothing,
        # and loses its label. A marker with enough space keeps its true centre (there, the
        # clamp does nothing).
        half = len(label) // 2
        cx = min(max(x >> 1, half), max(half, width - (len(label) - half)))
        anchor_x = cx * 2
        near = (y - 4, y + 4) if y <= mid_y else (y + 4, y - 4)
        far = (y - 8, y + 8) if y <= mid_y else (y + 8, y - 8)
        rows_out = (*near, *far) if node in (SRC_NODE, DST_NODE) else near
        if any(
            canvas.place_label(anchor_x, sy, label, rgb, bold=True, avoid_dots=True)
            for sy in rows_out
        ):
            continue
        # Nothing is clear. Then the name goes back to a near row and draws over the lines:
        # a label two rows out that overprints names nothing that the reader can find.
        if any(canvas.place_label(anchor_x, sy, label, rgb, bold=True) for sy in near):
            continue
        # The two rows are blocked: put the label next to the marker (away from the drawn lines
        # if possible, else over them), instead of no label.
        if not canvas.marker_label(x, y, label, rgb, avoid_dots=True):
            canvas.marker_label(x, y, label, rgb)
