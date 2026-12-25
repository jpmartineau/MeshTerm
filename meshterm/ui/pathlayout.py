# SPDX-License-Identifier: Apache-2.0
"""The layout of the route graph: where each marker goes, and where each line bends.

:mod:`~meshterm.ui.pathgraph` draws the route graph. This module decides the geometry that
it draws: a position for each node, and the points through which each long edge goes. It
draws nothing, and it knows nothing about colours, glyphs, or labels. Its input is the
walks (one sequence of node ids for each path, from the origin to our node) and the layout
priority of each path. Thus the same input always gives the same picture, and a change of
the selected path never moves a marker.

Readability is the aim, and the count of **crossings** is its first measure. A fan of
routes that share relays is a small layered graph, and the layout does the four steps of a
layered drawing:

1. **Columns.** Each node gets an integer column. The column is the *balanced rank* of the
   node: its distance from the origin, divided by the sum of that distance and the
   remaining distance to our node. The rank is rounded, and then moved so that each edge
   goes at least one column forward. Then a node slides to an emptier column when that
   makes the fullest column smaller, because the fullest column sets the height of the
   graph. A node also slides when that spreads the markers more evenly over the columns,
   so that a column does not stack three markers beside a column with one (refer to
   :func:`_tune_columns`). The columns are evenly spaced across the canvas.
2. **Track points.** An edge that crosses more than one column gets a *track point* in each
   column that it crosses. A track point holds a place in its column exactly as a marker
   does. Thus a long edge never goes through a marker that it does not visit. It bends
   around the marker, on a graph lane of its own.
3. **Order.** The order of the markers and track points in each column is chosen to give
   the fewest crossings. The search starts from the vertical order of the *routes* (each
   order of the routes, while they are few), because a good order of the routes untangles
   the full graph at one time. Then it solves one column at a time exactly against its two
   neighbours, in sweeps (refer to :func:`_ordered`).
4. **Rows.** With the order fixed, a dynamic program over the columns gives each marker
   and each track point a graph lane. It makes the vertical travel of the edges as small
   as possible: a long edge stays level, and the path with the highest priority bends least
   (refer to :func:`_assign_rows`).

The layout does not keep a straight path through the middle of the graph. The path with
the highest priority only weighs more than the other paths in step 4, so it is usually the
most level line, on whichever graph lane makes the full picture clean.

**Joins.** Each marker has a place of its own. Two track points usually have a place each
too, but two long edges that come from one node, or that go on to one node, are one line
near that node. Thus, in the column next to that node, their two track points can share a
place: a *join*. The two edges draw as one line between the node and the shared place, and
they divide there. A join has a small price in step 4, so the layout joins two lines only
when that makes the picture more level or lets it use fewer graph lanes (refer to
:func:`_joins`). A line never joins a line with which it has no common node.

**The height.** A graph that is less tall leaves more of the page for the text under it,
so a graph lane has a price in step 4. The fullest column gives the most lanes that a graph
can need, and joins let it use fewer. The layout seats the graph on each smaller number of
lanes that joins permit, and it keeps the number with the lowest sum of the row cost and
the price of the lanes (refer to :func:`_seat_rows`). That price grows with the square of
the number of lanes, so a tall graph gives up a lane sooner than a short graph. The path
with the highest priority can then leave its level line, but it never turns back: it goes
up or it goes down, and a graph keeps a lane when that path must do both without it.

**Slides.** Step 1 comes before the order is known, so it cannot know which lines are
neighbours. When the order is known, a relay can slide along its own lines to another
column. A slide changes no edge, and the layout keeps it only when it adds no crossing and
no graph lane (refer to :func:`_slid`). A slide can remove a fork of three lines: the relay
moves into the column of its neighbour, and one of the three lines then leaves later, at a
join.

**Forks.** A relay that sends two lines up, or two lines down, is hard to read, because
the two lines share their first cells. Thus a line that leaves a relay on the same side as
another line has a price in step 4, and so has a third line in one join (refer to
:func:`_fan`). Two lines are free. Three lines that go up, level, and down are free also,
because each line has a direction of its own. The origin and our node have no such price:
each path starts at one and ends at the other. The price at a relay moves lines inside the
height that the graph has, and it never adds a graph lane. A third line in one join can
add a graph lane.

**Wide fans.** A relay with four lines or more on one side is the hardest fork to read, and
the price of a crowded line does not remove it: the relay has only three directions. Two of
those lines become one line when each has a track point next to the relay, because the two
track points can then join. Thus, after the slides, the layout looks for each such fan. It
moves the marker at the end of a line one column away from the relay, or it moves the relay
one column away from the fan. A marker that moves pushes the markers in its way, and the
graph gets one more column when it has no room. The layout keeps such a move only when it
adds no crossing and no graph lane, and when the path with the highest priority bends no
more (refer to :func:`_narrowed`). The fan of four is then a fork of two or three lines,
and one of those lines divides in two a column later.

**Empty space.** A large empty space between two lines is hard to read, because the eye
must go far to follow them. Thus the empty graph lanes between two neighbours of a column
have a price in step 4, and a long edge pays little more than a short edge to change its
lane. The result is that two lines come together earlier, or divide later, and that a long
edge bends in its middle when the other choice is to go around an empty space.

**Two forms of the rows.** While the row budget can hold a label row between each two
graph lanes, each graph lane is ``lane_pitch`` text rows from the next graph lane (or two
text rows, when that pitch is too tall). A graph can need more graph lanes than a short
budget holds in that way. Then the layout first tries to keep the label rows:
it gives the graph only the lanes that the budget holds, so some track points must join.
It keeps that picture when each column fits, and when the path with the highest priority
bends no more than it does with no limit on the lanes. If not, the rows change to the
*tight form*: the markers and track points go on text rows directly, one text row apart.
There, a column that has more markers and track points than the budget has text rows lets
two of them share a text row, at a price, and the least bad share comes first (refer to
:func:`_row_states`). Thus a graph always fits its row budget, on a desktop and on a
handheld.

**Large graphs.** The exact steps are exponential in the number of routes and in the
height of a column. The real graphs are small (a few routes, three to five graph lanes), so
the exact steps take a few milliseconds. A graph past those sizes uses a cheaper form of
each step instead: a beam of route orders, swaps of neighbours in a column, and rows by
sweeps (refer to :func:`_sweep_rows`). Its picture can have more crossings than necessary,
but the layout always returns quickly.

**The cache.** The order depends only on the walks and the priorities. The rows depend
also on the row budget. The module keeps both results in a small cache, so a new paint of
the same graph (a change of selection, a scroll, a return to the page) costs almost
nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache, partial
from itertools import combinations, pairwise, permutations
from math import ceil

from .marks import DST_NODE, SRC_NODE

#: The text rows between the markers of two graph lanes that are next to each other: the
#: pitch of one lane. At the default, two blank rows pad each gap (space for the label of a
#: lane and the label of its neighbour). A graph that is too tall for the row budget at this
#: pitch goes to a pitch of two rows, and then to the tight form (refer to :func:`_seated`).
#: A graph with few lanes never makes the pitch larger than this value, because more
#: distance between the lanes only brings back the empty space that the layout must
#: prevent. Thus a sparse graph draws compact, not spread out.
LANE_PITCH_ROWS = 3

#: The dots that are kept free past the outermost lane at each end of the graph: a label
#: row for the markers of that lane, plus a small space.
GRAPH_END_DOTS = 8

#: The dot row in a character cell at which a horizontal edge line aims: the upper middle
#: of the 2×4 pixel grid of the cell (rows 0..3 from the top). There, a line one dot thick
#: looks like it goes through the glyph, not along its bottom edge. The y of each lane snaps
#: onto this row (refer to :func:`_mid_row`), so that a level run stays level and the
#: markers in the same column align.
_CELL_MID_DOT = 2

#: The margin, in dots, between the endpoint markers and the edges of the canvas.
GRAPH_PAD_DOTS = 6

#: The text rows that the end padding takes from the row budget (the two ends together).
_PAD_ROWS = 2 * GRAPH_END_DOTS // 4

#: The cost of one lane of vertical travel on an edge segment, by the kind of the segment.
#: A segment of the path with the highest priority costs most, so that path bends least. A
#: segment between two track points costs a little more than a plain segment. Thus a long
#: edge bends next to a node when nothing else decides, but it can bend in its middle to
#: come near another line earlier. A segment between two track points of the path with
#: the highest priority keeps the higher cost of that path.
_W_PLAIN = 2
_W_BEST = 9
_W_TRACK = 3

#: The cost of one lane between an endpoint and the middle lane. It keeps the origin and
#: our node near the vertical centre of the graph when nothing else decides.
_W_CENTRE = 3

#: The cost of one lane of error in the distance between the two members of a pair that is
#: walked in both directions. The pair must stay a tidy vertical pair, so the cost is high.
_W_PAIR = 50.0

#: The price of a *join*: two track points on one lane, where their two edges go on to the
#: same node in the next column, or come from the same node in the column before. The two
#: lines are one line between that node and the shared place. A join costs less than two
#: lanes of travel on a plain segment, so the layout joins two lines when that lets a node
#: sit two lanes nearer to its neighbours, and not only to move a bend.
_W_JOIN = 3

#: The price of the height of a graph, in the form of the rows that has label rows: this
#: value times the square of the number of graph lanes. Thus one lane less is worth more in
#: a tall graph than in a short graph. A graph of five lanes gives up a lane when that adds
#: no more than 18 to the row cost, a graph of four lanes no more than 14, and a graph of
#: three lanes no more than 10. One lane of travel on the path with the highest priority
#: costs 9, and the join that removes a lane costs 3. Thus a graph of three lanes usually
#: keeps that path level, and a taller graph can bend it one time to lose a lane (refer to
#: :func:`_seat_rows`).
_W_LANE = 2

#: The price of one *crowded line* at a relay: a line that leaves the marker above it, or
#: below it, together with another line (refer to :func:`_fan`). A third track point in one
#: shared place has the same price, because that place then divides into three lines. The
#: price is that of three lanes of travel on a plain segment. Thus a relay sends two lines
#: to the same side only when the other pictures bend the lines much more. A slide can
#: also make the row cost higher by this value at most (refer to :func:`_slid`).
_W_FAN = 6

#: The price of empty space in a column, in the form of the rows that has label rows: this
#: value times the square of the number of empty graph lanes between two neighbours of the
#: column. One empty lane costs almost nothing. An empty space of two lanes or more costs
#: enough to move a line into it.
_W_SPACE = 1

#: The prices of a column that is too full, in the tight form of the rows (refer to
#: :func:`_row_states`). ``_W_STARVED``: a marker with a line directly above it and directly
#: below it, so its label has no free cell. ``_W_FORK``: two track points of edges with a
#: common end on one text row, which reads as one line that divides. ``_W_MERGE``: two
#: track points of edges with no common end on one text row, so two lines touch.
#: ``_W_OVER``: a track point on the text row of a marker, so a line goes through a marker
#: that it does not visit. ``_W_FULL``: a column that fits in no other way.
_W_STARVED = 8
_W_FORK = 12
_W_MERGE = 45
_W_OVER = 90
_W_FULL = 400.0

#: Up to this number of routes, the search tries each vertical order of the routes. Past
#: it, the routes go in one at a time, the strongest first, and the search keeps only the
#: best partial orders (a beam).
_EXACT_ROUTES = 6

#: The partial route orders that the beam keeps, at most.
_BEAM = 10

#: The limits of the beam. ``_BEAM_SCORES`` is the number of route orders that it can
#: measure in total. ``_START_WORK`` is the number of pairs of segments that it can test in
#: total (each measurement tests each pair). The beam becomes narrower when the routes or
#: the segments are many, so that the search stays inside the two limits. A graph that is
#: too large for the narrowest beam starts from the order of the priorities alone.
_BEAM_SCORES = 360
_START_WORK = 40_000

#: The number of the best route orders that go on to the sweeps and to the rows.
_KEEP = 12

#: The sweeps over the columns that one start gets, at most.
_SWEEPS = 6

#: The limit of the sweeps: the number of starts, times the sum of the squares of the
#: heights of the columns. A graph with tall columns sweeps from fewer starts, and a graph
#: past the limit sweeps two times from one start.
_ORDER_WORK = 3_000

#: Up to this number of markers and track points, a column is ordered exactly. Past it, the
#: column is ordered by swaps of neighbours.
_EXACT_ORDER = 7

#: The limits of the exact row program. ``_STATE_CAP`` is the largest number of placements
#: of one column, and ``_STATE_WORK`` is the largest number of steps to find them.
#: ``_ROW_WORK`` is the largest amount of work for one graph (the placements of a column,
#: times the placements of the next column, times the segments between them, summed). Past
#: a limit, the rows come from sweeps instead (refer to :func:`_sweep_rows`).
_STATE_CAP = 80
_STATE_WORK = 1_000
_ROW_WORK = 25_000

#: The limit of the swaps that make the lines straighter (refer to :func:`_refine`): the
#: same work as ``_ROW_WORK``, times the number of pairs of neighbours that can change
#: places. Each swap runs a part of the row program again.
_REFINE_WORK = 400_000

#: The sweeps that the row sweeps do after the first pass, at most.
_ROW_SWEEPS = 4


@dataclass(frozen=True)
class GraphLayout:
    """The geometry of one route graph, in the dot coordinates of the canvas.

    The layout is shared with the cache, so a caller must not change it.

    Attributes:
        rows: The text rows of the canvas.
        pos: The position of each node, as ``(x, y)`` in dots.
        vias: The track points of each long edge, from left to right, as ``(x, y)`` in
            dots. The key is the unordered pair of the two nodes of the edge. An edge with
            no track point has no entry.
        lane: The graph lane of each node, from the top (in the tight form, its text row).
            The label placement uses it to work from the top of the graph down.
        crossings: The number of crossings between the edges of the picture.
    """

    rows: int
    pos: dict[str, tuple[int, int]]
    vias: dict[frozenset[str], tuple[tuple[float, float], ...]]
    lane: dict[str, float]
    crossings: int


def layout_graph(
    seqs: tuple[tuple[str, ...], ...],
    priorities: tuple[int, ...],
    width: int,
    *,
    min_rows: int,
    max_rows: int,
    lane_pitch: int = LANE_PITCH_ROWS,
) -> GraphLayout:
    """Lay out the walks of a route graph on a canvas of ``width`` cells.

    Args:
        seqs: One walk for each path: the node ids from :data:`SRC_NODE` to
            :data:`DST_NODE`, with the two endpoints.
        priorities: The layout priority of each path, in the order of ``seqs``. The path
            with the highest priority bends least, and it keeps its direction where the
            walks make a cycle.
        width: The width of the canvas, in cells.
        min_rows: The minimum number of canvas rows.
        max_rows: The maximum number of canvas rows (the row budget).
        lane_pitch: The text rows between two graph lanes that are next to each other,
            while the row budget can hold that.

    Returns:
        The positions of the nodes and the track points of the long edges.
    """
    seat = _seated(seqs, priorities, max_rows, lane_pitch)
    net = seat.net
    rows, row_y = _sizing(seat.lanes, seat.gap, min_rows, max_rows)
    span = width * 2 - 2 * GRAPH_PAD_DOTS
    xs = [GRAPH_PAD_DOTS + round(c / net.last * span) for c in range(net.last + 1)]
    pos = {node: (xs[net.col_of[item]], row_y(seat.lane[item])) for item, node in net.nodes.items()}
    vias = {
        key: tuple((float(xs[net.col_of[p]]), float(row_y(seat.lane[p]))) for p in chain)
        for key, chain in net.tracks.items()
    }
    lane = {node: float(seat.lane[item]) for item, node in net.nodes.items()}
    return GraphLayout(rows, pos, vias, lane, seat.crossings)


def _mid_row(y_dot: float) -> int:
    """Snap a dot row onto the upper-middle dot of its character cell.

    A braille cell is four dot rows tall. A horizontal line on the top row or on the bottom
    row is at the edge of the glyph, and looks too high or too low. When the y of each lane
    snaps to :data:`_CELL_MID_DOT`, the markers (and the level runs along a lane) stay
    centred in the pixel space of the cell.
    """
    return round((y_dot - _CELL_MID_DOT) / 4) * 4 + _CELL_MID_DOT


def _sizing(
    lanes: int, gap: int, min_rows: int, max_rows: int
) -> tuple[int, Callable[[float], int]]:
    """The rows of the canvas, and the dot row of each lane: ``(rows, lane -> y)``.

    The lanes are ``gap`` text rows apart. The band of lanes is at the vertical centre of
    the canvas, with its anchor on the middle dot row of a cell, so that each lane is
    exactly on a text row. One lane alone goes on the middle row of the smallest canvas.
    """
    pad = 2 * GRAPH_END_DOTS
    if lanes <= 1:
        mid = _mid_row((min_rows * 4) / 2)
        return min_rows, (lambda _lane: mid)
    span_rows = (lanes - 1) * gap
    rows = max(min_rows, min(max_rows, ceil((span_rows * 4 + pad) / 4)))
    # A budget of less than five rows cannot hold the padding. Then the lanes move nearer
    # to each other, and the picture does not go off the canvas.
    scale = max(0.0, min(1.0, (rows * 4 - pad) / (span_rows * 4)))
    top = float(_mid_row((rows * 4 - span_rows * 4 * scale) / 2))

    def row_y(lane: float) -> int:
        return _mid_row(top + lane * gap * 4 * scale)

    return rows, row_y


# --------------------------------------------------------------------------------- columns


def merge_bidir_pairs(ordered_nodes: list[str], edges: set[tuple[str, str]]) -> dict[str, str]:
    """Map each node to a representative, and unite each two nodes that a two-way edge joins.

    Two nodes walked in both directions make a 2-cycle. The function unites them
    transitively, so a chain of such pairs folds into one group. Thus the column rank can
    treat the flow as the run without cycles that it is in all other respects. A node in no
    such pair maps to itself. It is not important which member is the representative: each
    member gets the one column of the group, and the rank of the group is structural.
    """
    parent = {node: node for node in ordered_nodes}

    def find(node: str) -> str:
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:  # compress the path
            parent[node], node = root, parent[node]
        return root

    for u, v in edges:
        if (v, u) in edges:
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
    return {node: find(node) for node in ordered_nodes}


def _longest_paths(ordered_nodes: list[str], edges: list[tuple[str, str]]) -> dict[str, int]:
    """The longest-path depth of each node over ``edges`` (relaxed to a fixed point).

    The number of passes has the node count as its limit, so that a cycle in the id set
    cannot make it loop forever. The edges that the layout gives it have no cycle, so it
    settles in a few passes.
    """
    depth = {node: 0 for node in ordered_nodes}
    for _ in range(len(ordered_nodes)):
        changed = False
        for u, v in edges:
            if depth[v] < depth[u] + 1:
                depth[v] = depth[u] + 1
                changed = True
        if not changed:
            break
    return depth


def _forward_edges(
    seqs: tuple[tuple[str, ...], ...], priorities: tuple[int, ...], rep: dict[str, str]
) -> list[tuple[str, str]]:
    """The edges between the groups of ``rep``, each turned so that the set has no cycle.

    A pair walked in both directions shares one column, so its two nodes are one group
    here, and the edge between them is not in the result. An edge that closes a longer
    cycle is turned around. The walks of the strongest paths come first, so those paths
    keep their direction, and the weaker walk gets the edge that goes back.
    """
    src, dst = rep[SRC_NODE], rep[DST_NODE]
    out: dict[str, list[str]] = {}
    kept: list[tuple[str, str]] = []
    have: set[tuple[str, str]] = set()

    def reaches(a: str, b: str) -> bool:
        stack, seen = [a], {a}
        while stack:
            n = stack.pop()
            if n == b:
                return True
            for m in out.get(n, ()):
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        return False

    for i in sorted(range(len(seqs)), key=lambda i: -priorities[i]):
        for u, v in pairwise(seqs[i]):
            a, b = rep[u], rep[v]
            if a == b or (a, b) in have or (b, a) in have:
                continue
            if b == src or a == dst or reaches(b, a):
                a, b = b, a
            kept.append((a, b))
            have.add((a, b))
            out.setdefault(a, []).append(b)
    return kept


def _columns(
    nodes: list[str],
    seqs: tuple[tuple[str, ...], ...],
    priorities: tuple[int, ...],
    rep: dict[str, str],
    tune: bool,
) -> tuple[dict[str, int], int]:
    """The integer column of each node, and the last column: ``(column, last)``.

    The column of a node is its balanced rank across the columns: its longest distance
    from the origin, divided by the sum of that distance and its longest remaining distance
    to our node. Thus the relays of a path spread evenly between the two ends, however long
    the other paths are, and a relay that paths of different lengths share is in one place.
    The rank is rounded to a column, and then moved as far as necessary for each edge to go
    at least one column forward.

    Only the origin is in the first column, and only our node is in the last column. A
    node whose edges all point back (it closes a cycle) counts as one step before our node,
    so it never shares the column of an endpoint.
    """
    edges = _forward_edges(seqs, priorities, rep)
    reps = list(dict.fromkeys(rep[n] for n in nodes))
    src, dst = rep[SRC_NODE], rep[DST_NODE]
    has_out = {a for a, _b in edges}
    has_in = {b for _a, b in edges}
    ranked = [
        *edges,
        *((r, dst) for r in reps if r != dst and r not in has_out),
        *((src, r) for r in reps if r != src and r not in has_in),
    ]
    up = _longest_paths(reps, ranked)
    down = _longest_paths(reps, [(v, u) for u, v in ranked])
    last = max(up.values(), default=1) or 1
    preds: dict[str, list[str]] = {r: [] for r in reps}
    for u, v in edges:
        preds[v].append(u)
    col: dict[str, int] = {}
    for r in sorted(reps, key=lambda r: up[r]):
        total = up[r] + down[r]
        want = round(up[r] / total * last) if total else 0
        low = max((col[p] + 1 for p in preds[r]), default=0)
        col[r] = min(max(want, low, up[r]), last - down[r])
    if tune:
        col = _tune_columns(col, last, edges, rep)
    return {n: col[rep[n]] for n in nodes}, last


def _tune_columns(
    col: dict[str, int], last: int, edges: list[tuple[str, str]], rep: dict[str, str]
) -> dict[str, int]:
    """Slide nodes between columns, so that no column holds more than it must.

    The height of the graph is its fullest column: the markers in it, plus one track point
    for each edge that goes across it. A node often has more than one column that keeps all
    its edges forward. This pass moves one node at a time to the column that makes the
    fullest column emptier, until no move helps. Between two moves that leave the fullest
    column equally full, these measures decide, in this order: the columns hold more equal
    numbers of markers and track points, then more equal numbers of markers alone, then the
    edges are shorter. The markers alone count because a marker has a label and a track
    point has none: a column of three markers beside a column of track points is harder to
    read than two columns that share the markers. A node that gains nothing stays on its
    balanced column.
    """
    ends = {rep[SRC_NODE], rep[DST_NODE]}
    size: dict[str, int] = {}
    for r in rep.values():
        size[r] = size.get(r, 0) + 1
    ins: dict[str, list[str]] = {r: [] for r in col}
    outs: dict[str, list[str]] = {r: [] for r in col}
    for u, v in edges:
        outs[u].append(v)
        ins[v].append(u)
    col = dict(col)
    counts = [0] * (last + 1)
    marks = [0] * (last + 1)
    span = 0
    for r, at in col.items():
        counts[at] += size[r]
        marks[at] += size[r]
    for u, v in edges:
        span += col[v] - col[u]
        for at in range(col[u] + 1, col[v]):
            counts[at] += 1

    def even(r: str, to: int) -> int:
        """How unevenly the markers spread over the columns, with ``r`` in column ``to``."""
        was = col[r]
        return sum(
            (n - size[r] if at == was else n + size[r] if at == to else n) ** 2
            for at, n in enumerate(marks)
        )

    def moved(r: str, to: int) -> tuple[list[int], int]:
        """The counts and the span with ``r`` in column ``to``."""
        trial = list(counts)
        was = col[r]
        trial[was] -= size[r]
        trial[to] += size[r]
        for u in ins[r]:
            for at in range(col[u] + 1, was):
                trial[at] -= 1
            for at in range(col[u] + 1, to):
                trial[at] += 1
        for v in outs[r]:
            for at in range(was + 1, col[v]):
                trial[at] -= 1
            for at in range(to + 1, col[v]):
                trial[at] += 1
        return trial, span + (to - was) * (len(ins[r]) - len(outs[r]))

    best = (max(counts), sum(n * n for n in counts), sum(n * n for n in marks), span)
    for _ in range(4 * len(col)):
        move: tuple[str, int, list[int], int] | None = None
        for r in col:
            if r in ends:
                continue
            lo = max((col[u] + 1 for u in ins[r]), default=1)
            hi = min((col[v] - 1 for v in outs[r]), default=last - 1)
            for to in range(lo, hi + 1):
                if to == col[r]:
                    continue
                trial, trial_span = moved(r, to)
                got = (max(trial), sum(n * n for n in trial), even(r, to), trial_span)
                if got < best:
                    best, move = got, (r, to, trial, trial_span)
        if move is None:
            break
        r, to, counts, span = move
        marks[col[r]] -= size[r]
        marks[to] += size[r]
        col[r] = to
    return col


# ------------------------------------------------------------------------------------- net


class _Net:
    """The columns of one graph: their items, and the segments between them.

    An *item* is a marker or a track point. Each item has an integer id, and the ids count
    down the columns from the first column to the last. A *segment* is the part of an edge
    between two columns that are next to each other: a short edge is one segment, and a
    long edge is a chain of segments through its track points.

    Attributes:
        last: The index of the last column.
        cols: The ids of the items of each column, in their first order.
        col_of: The column of each item.
        nodes: The node id of each marker item.
        ends: The two nodes of the edge of each track point item.
        segs: The segments from each column to the next column, as ``(left, right, weight)``.
        left: The items in the column to the left to which a segment joins each item.
        right: The same for the column to the right.
        tracks: The track points of each long edge, from left to right.
        things: What each item is: the node id of a marker, or ``(edge, column)`` for a
            track point.
        forks: For each gap between two columns, the relays of the left column that have
            more than two lines across the gap, each as ``(marker, items at the far ends)``.
        merges: The same for the relays of the right column.
        bonds: The nodes next to each track point, as keys. A track point has a key for
            the node at the left end of its edge when that node is in the column before,
            and a key for the node at the right end when that node is in the next column.
            Two track points with a common key can share a place (a *join*).
        group: The number of the two-way group of each marker that is in one.
        routes: The paths that go through each item.
    """

    def __init__(
        self,
        nodes: list[str],
        seqs: tuple[tuple[str, ...], ...],
        best: int,
        col: dict[str, int],
        last: int,
        rep: dict[str, str],
    ) -> None:
        best_edges = {frozenset(p) for p in pairwise(seqs[best])}
        columns: list[list[object]] = [[] for _ in range(last + 1)]
        for node in nodes:
            columns[col[node]].append(node)
        raw: list[list[tuple[object, object, int]]] = [[] for _ in range(last)]
        chains: dict[frozenset[str], list[object]] = {}
        spans: dict[frozenset[str], tuple[str, str]] = {}
        seen: set[frozenset[str]] = set()
        for seq in seqs:
            for u, v in pairwise(seq):
                key = frozenset((u, v))
                if key in seen or col[u] == col[v]:
                    continue
                seen.add(key)
                a, b = (u, v) if col[u] < col[v] else (v, u)
                weight = _W_BEST if key in best_edges else _W_PLAIN
                chain: list[object] = [a]
                for c in range(col[a] + 1, col[b]):
                    point = (key, c)
                    columns[c].append(point)
                    chain.append(point)
                chain.append(b)
                chains[key] = chain[1:-1]
                spans[key] = (a, b)
                for at, (left, right) in enumerate(pairwise(chain)):
                    on_node = isinstance(left, str) or isinstance(right, str)
                    raw[col[a] + at].append(
                        (left, right, weight if on_node else max(weight, _W_TRACK))
                    )

        index: dict[object, int] = {}
        for column in columns:
            for thing in column:
                index[thing] = len(index)
        self.last = last
        self.cols = tuple(tuple(index[thing] for thing in column) for column in columns)
        self.col_of = [c for c, column in enumerate(columns) for _thing in column]
        self.nodes = {i: thing for thing, i in index.items() if isinstance(thing, str)}
        self.ends = {i: thing[0] for thing, i in index.items() if isinstance(thing, tuple)}
        self.segs = tuple(tuple((index[a], index[b], w) for a, b, w in gap) for gap in raw)
        self.left: list[list[int]] = [[] for _ in index]
        self.right: list[list[int]] = [[] for _ in index]
        for gap in self.segs:
            for a, b, _w in gap:
                self.right[a].append(b)
                self.left[b].append(a)
        self.tracks = {
            key: tuple(index[p] for p in chain) for key, chain in chains.items() if chain
        }
        self.things = list(index)
        self.forks: list[list[tuple[int, tuple[int, ...]]]] = [[] for _ in raw]
        self.merges: list[list[tuple[int, tuple[int, ...]]]] = [[] for _ in raw]
        for item, node in self.nodes.items():
            if node in (SRC_NODE, DST_NODE):
                continue
            c = self.col_of[item]
            if len(self.right[item]) > 2:
                self.forks[c].append((item, tuple(self.right[item])))
            if len(self.left[item]) > 2:
                self.merges[c - 1].append((item, tuple(self.left[item])))
        self.bonds: dict[int, frozenset[int]] = {}
        for key, chain in chains.items():
            a, b = spans[key]
            for point in chain:
                c = point[1]  # type: ignore[index]
                keys = []
                if c == col[a] + 1:
                    keys.append(2 * index[a])
                if c == col[b] - 1:
                    keys.append(2 * index[b] + 1)
                self.bonds[index[point]] = frozenset(keys)
        members: dict[str, list[int]] = {}
        for node in nodes:
            members.setdefault(rep[node], []).append(index[node])
        self.group = {
            item: number
            for number, group in enumerate(g for g in members.values() if len(g) > 1)
            for item in group
        }
        self.routes: list[list[int]] = [[] for _ in index]
        for i, seq in enumerate(seqs):
            for node in seq:
                self.routes[index[node]].append(i)
            for u, v in pairwise(seq):
                for point in chains.get(frozenset((u, v)), ()):
                    self.routes[index[point]].append(i)
        #: The memos of the steps that the search repeats on the same input.
        self.solved: dict[tuple, tuple[int, ...]] = {}
        self.placements: dict[tuple, list[tuple[tuple[int, ...], float]] | None] = {}
        self.roomy: tuple[list[int], int, float | None] | None = None
        self.one_way: dict[tuple[int, bool], tuple[float, list[int], int] | None] = {}


# ----------------------------------------------------------------------------------- order

#: The columns of a graph, each as the ids of its items from the top down.
_Order = tuple[tuple[int, ...], ...]


def _crossings(net: _Net, order: _Order) -> int:
    """The number of pairs of segments that cross, with the columns in ``order``."""
    rank = [0] * len(net.col_of)
    for column in order:
        for at, item in enumerate(column):
            rank[item] = at
    total = 0
    for gap in net.segs:
        ends = sorted((rank[a], rank[b]) for a, b, _w in gap)
        for i, (l1, r1) in enumerate(ends):
            for l2, r2 in ends[i + 1 :]:
                if l1 < l2 and r1 > r2:
                    total += 1
    return total


def _solve_column(net: _Net, c: int, order: list[tuple[int, ...]]) -> tuple[int, ...]:
    """The best order of column ``c`` against its two neighbours, which stay as they are.

    The fewest crossings come first. Among the orders with equally few, each item goes as
    near as possible to where its neighbours are. The members of a two-way group stay next
    to each other. A column of up to :data:`_EXACT_ORDER` items gets the exact answer (a
    dynamic program over the subsets of its items). A larger column is sorted by where its
    neighbours are, and then two items that are next to each other change places while
    that removes a crossing.
    """
    items = order[c]
    n = len(items)
    if n < 2:
        return items
    before = order[c - 1] if c > 0 else ()
    after = order[c + 1] if c < net.last else ()
    memo_key = (c, before, items, after)
    known = net.solved.get(memo_key)
    if known is not None:
        return known

    # Where the neighbours of each item are: their ranks (for the crossings), and the mean
    # of their places as a fraction of their column (for the tie).
    sides: list[list[list[int]]] = []
    fractions: list[list[float]] = [[] for _ in items]
    for column, links in ((before, net.left), (after, net.right)):
        if not column:
            continue
        rank = {item: at for at, item in enumerate(column)}
        sides.append([sorted(rank[x] for x in links[item]) for item in items])
        for at, item in enumerate(items):
            fractions[at] += [(rank[x] + 0.5) / len(column) for x in links[item]]
    bary = [sum(vals) / len(vals) if vals else 0.5 for vals in fractions]
    # cost[a][b]: the crossings that the pair makes when item a is above item b.
    cost = [[0] * n for _ in range(n)]
    for side in sides:
        for a in range(n):
            for b in range(n):
                if a != b:
                    cost[a][b] += sum(1 for ra in side[a] for rb in side[b] if ra > rb)

    if n > _EXACT_ORDER:
        cur = sorted(range(n), key=lambda i: bary[i])
        improved = True
        while improved:
            improved = False
            for i in range(n - 1):
                a, b = cur[i], cur[i + 1]
                if cost[a][b] > cost[b][a]:
                    cur[i], cur[i + 1] = b, a
                    improved = True
        solved = tuple(items[i] for i in cur)
        net.solved[memo_key] = solved
        return solved

    # The exact form. total[mask] is the lowest cost that fills the first places with the
    # items of ``mask``. One crossing costs more than all the ties together.
    group_mask = [0] * n
    for a in range(n):
        number = net.group.get(items[a])
        if number is not None:
            group_mask[a] = sum(1 << b for b in range(n) if net.group.get(items[b]) == number)
    full = (1 << n) - 1
    adds: list[list[int]] = [[0] * n] * (full + 1)
    for mask in range(1, full + 1):
        low = mask & -mask
        row = cost[low.bit_length() - 1]
        prev = adds[mask ^ low]
        adds[mask] = [prev[i] + row[i] for i in range(n)]
    total: list[float | None] = [None] * (full + 1)
    came = [-1] * (full + 1)
    total[0] = 0.0
    for mask in range(full):
        base = total[mask]
        if base is None:
            continue
        place = (mask.bit_count() + 0.5) / n
        # A group stays together: after one of its members, its next free member follows.
        must = group_mask[came[mask]] & ~mask if came[mask] >= 0 else 0
        add = adds[mask]
        for i in range(n):
            bit = 1 << i
            if mask & bit or (must and not must & bit):
                continue
            value = base + add[i] * 1000.0 + abs(place - bary[i])
            nxt = mask | bit
            known_value = total[nxt]
            if known_value is None or value < known_value:
                total[nxt] = value
                came[nxt] = i
    seq: list[int] = []
    mask = full
    while mask:
        i = came[mask]
        seq.append(items[i])
        mask ^= 1 << i
    solved = tuple(reversed(seq))
    net.solved[memo_key] = solved
    return solved


def _route_starts(
    net: _Net, seqs: tuple[tuple[str, ...], ...], priorities: tuple[int, ...]
) -> list[_Order]:
    """The first orders of the columns, from the vertical order of the *routes*.

    Give each route a rank from the top down. An item (a marker or a track point) then goes
    to the mean rank of the routes through it, and each column is sorted by that value. A
    good order of the routes untangles the full graph at one time, which a sweep that
    changes one column at a time cannot do.

    While the routes are few (:data:`_EXACT_ROUTES`), the function measures each order of
    the routes. Past that, it adds the routes one at a time, the strongest first, and keeps
    only the best partial orders (:data:`_BEAM`). The result is the orders with the fewest
    crossings (:data:`_KEEP` of them at most), the most level first.
    """
    k = len(seqs)
    count_items = len(net.col_of)
    members = net.routes
    share = [1.0 / len(m) for m in members]
    nudge = [n * 1e-7 for n in range(count_items)]
    # Each pair of segments in one gap that has no common end: it crosses or it does not.
    pairs: list[tuple[int, int, int, int]] = []
    weights: list[tuple[int, int, int]] = []
    for gap in net.segs:
        weights.extend(gap)
        for i, (a, b, _w) in enumerate(gap):
            for a2, b2, _w2 in gap[i + 1 :]:
                if a != a2 and b != b2:
                    pairs.append((a, a2, b, b2))

    # Most items are on one route or on two routes, and those get their sum directly.
    spec = [
        (m[0], m[-1], m, len(m), sh, nd) for m, sh, nd in zip(members, share, nudge, strict=True)
    ]

    def keys_of(rank: tuple[float, ...]) -> list[float]:
        return [
            (
                rank[r0]
                if n == 1
                else rank[r0] + rank[r1]
                if n == 2
                else sum(map(rank.__getitem__, m))
            )
            * sh
            + nd
            for r0, r1, m, n, sh, nd in spec
        ]

    def crossed(key: list[float], limit: int) -> int:
        """The crossings of the order that ``key`` gives (it stops past ``limit``)."""
        count = 0
        for a, a2, b, b2 in pairs:
            if (key[a] - key[a2]) * (key[b] - key[b2]) < 0:
                count += 1
                if count > limit:
                    break
        return count

    def pull_of(key: list[float]) -> float:
        pull = 0.0
        for a, b, w in weights:
            d = key[a] - key[b]
            pull += w * (d if d > 0 else -d)
        return pull

    scored: list[tuple[int, float, list[float]]] = []
    if k <= _EXACT_ROUTES:
        fewest = len(pairs)
        for perm in permutations(range(k)):
            if k > 1 and perm[0] > perm[1]:
                continue  # the mirror image of an order that the loop also tries
            key = keys_of(perm)
            count = crossed(key, fewest)
            if count > fewest:
                continue  # an order with more crossings than the best order never starts
            fewest = count
            scored.append((count, pull_of(key), key))
    else:
        by_strength = sorted(range(k), key=lambda i: -priorities[i])
        measured = k * (k + 1) // 2
        width = min(_BEAM, _BEAM_SCORES // measured, _START_WORK // (measured * max(1, len(pairs))))
        beam: list[list[int]] = [[]]
        if width < 1:
            # Too large for a search: the routes go from the top down in priority order.
            rank = [0.0] * k
            for n, route in enumerate(by_strength):
                rank[route] = float(n)
            scored = [(0, 0.0, keys_of(tuple(rank)))]
            by_strength = []
        for r in by_strength:
            grown = []
            for placed in beam:
                for at in range(len(placed) + 1):
                    trial = [*placed[:at], r, *placed[at:]]
                    rank = [len(trial) / 2.0] * k
                    for n, route in enumerate(trial):
                        rank[route] = float(n)
                    key = keys_of(tuple(rank))
                    count, pull = crossed(key, len(pairs)), pull_of(key)
                    grown.append((count, round(pull, 6), trial, (count, pull, key)))
            grown.sort(key=lambda g: g[:3])
            beam = []
            for g in grown:
                if g[2] not in beam and g[2][::-1] not in beam:
                    beam.append(g[2])
                if len(beam) >= width:
                    break
            scored = [g[3] for g in grown if g[2] in beam]
    scored.sort(key=lambda sc: (sc[0], round(sc[1], 6)))
    fewest = scored[0][0]
    starts: list[_Order] = []
    for count, _pull, key in scored:
        if count > fewest or len(starts) >= _KEEP:
            break
        order = tuple(tuple(sorted(column, key=lambda item: key[item])) for column in net.cols)
        if order not in starts:
            starts.append(order)
    return starts


def _best_orders(
    net: _Net, seqs: tuple[tuple[str, ...], ...], priorities: tuple[int, ...]
) -> list[tuple[int, _Order]]:
    """The orders that the sweeps settle on from each start, as ``(crossings, order)``.

    One sweep solves each column in turn against its neighbours, from left to right and
    then from right to left. A start keeps sweeping while a sweep removes a crossing. The
    result has the fewest crossings first.
    """
    effort = sum(len(column) ** 2 for column in net.cols)
    starts = _route_starts(net, seqs, priorities)[: max(1, _ORDER_WORK // effort)]
    sweeps = _SWEEPS if effort <= _ORDER_WORK else 2
    found: list[tuple[int, _Order]] = []
    for start in starts:
        order = list(start)
        count = _crossings(net, start)
        kept = start
        for sweep in range(sweeps):
            cols = range(1, net.last) if sweep % 2 == 0 else range(net.last - 1, 0, -1)
            for c in cols:
                order[c] = _solve_column(net, c, order)
            now = _crossings(net, tuple(order))
            if now >= count and sweep:
                break
            if now <= count:
                count, kept = now, tuple(order)
        if all(kept != other for _n, other in found):
            found.append((count, kept))
    found.sort(key=lambda f: f[0])
    return found


@lru_cache(maxsize=48)
def _ordered(
    seqs: tuple[tuple[str, ...], ...], priorities: tuple[int, ...]
) -> tuple[_Net, tuple[tuple[int, _Order], ...]]:
    """The net of a graph and its best orders: ``(net, ((crossings, order), …))``.

    The columns come from :func:`_columns` with the slide that makes the fullest column
    smaller. That slide can cost a crossing. Thus, when the best order still has a
    crossing, the function also orders the graph on its plain balanced columns, and keeps
    whichever has fewer crossings. Then the markers slide along their own lines where that
    makes the picture easier to read (refer to :func:`_slid`).
    """
    nodes = list(dict.fromkeys(node for seq in seqs for node in seq))
    rep = merge_bidir_pairs(nodes, {pair for seq in seqs for pair in pairwise(seq)})
    best = max(range(len(seqs)), key=lambda i: priorities[i])
    col, last = _columns(nodes, seqs, priorities, rep, tune=True)
    net = _Net(nodes, seqs, best, col, last, rep)
    found = _best_orders(net, seqs, priorities)
    if found[0][0]:
        plain_col, plain_last = _columns(nodes, seqs, priorities, rep, tune=False)
        if plain_col != col:
            plain = _Net(nodes, seqs, best, plain_col, plain_last, rep)
            plain_found = _best_orders(plain, seqs, priorities)
            if plain_found[0][0] < found[0][0]:
                net, found, col, last = plain, plain_found, plain_col, plain_last
    net, found = _slid(net, found, nodes, seqs, best, col, last, rep)
    return net, tuple(found)


def _slid(
    net: _Net,
    found: list[tuple[int, _Order]],
    nodes: list[str],
    seqs: tuple[tuple[str, ...], ...],
    best: int,
    col: dict[str, int],
    last: int,
    rep: dict[str, str],
) -> tuple[_Net, list[tuple[int, _Order]]]:
    """Slide markers along their own lines, where that makes the picture easier to read.

    A relay can be in each column between its nearest neighbour on the left and its
    nearest neighbour on the right. A slide between those columns changes no edge: it only
    moves the marker along lines that the graph already has. The function ranks each such
    slide by a quick measure of the columns (refer to ``measure`` below). It tries the
    slides that make the measure smaller, the best slide first, and it keeps a slide when
    these four conditions are true:

    - The orders, moved to the new columns, have no more crossings than before (refer to
      :func:`_moved_orders`).
    - The graph is not taller than before.
    - No relay gets a fourth line on one side (refer to :func:`_wide_fans`).
    - The price of the rows is not higher than before by more than one crowded line
      (:data:`_W_FAN`). The measure counts a benefit that the rows do not price, so a
      slide can cost that much.

    Then the function starts again from the new columns, until no slide passes. Each slide
    that it keeps makes the measure smaller, so the loop always ends. The two endpoints
    and the members of a two-way group do not slide. A graph that is too large for the
    exact row program has no row price, so it keeps its columns.

    Last, the function makes narrower each fan of four lines or more that the graph still
    has (refer to :func:`_narrowed`). That step can add a column to the graph.
    """
    links: dict[str, set[str]] = {n: set() for n in nodes}
    for seq in seqs:
        for u, v in pairwise(seq):
            if rep[u] != rep[v]:
                links[u].add(v)
                links[v].add(u)
    grouped = {n for n in nodes if sum(1 for m in nodes if rep[m] == rep[n]) > 1}
    fixed = {SRC_NODE, DST_NODE} | grouped
    col = dict(col)

    def spare(node: str) -> tuple[int, int]:
        """The lines past the second that leave ``node``, and that arrive at it.

        The long edges of one side count as one line, because they can join next to the
        node. The two endpoints have no such count.
        """
        if node in (SRC_NODE, DST_NODE):
            return 0, 0
        at = col[node]
        short = [0, 0]
        far = [0, 0]
        for other in links[node]:
            d = col[other] - at
            if abs(d) == 1:
                short[d > 0] += 1
            else:
                far[d > 0] = 1
        return max(0, short[1] + far[1] - 2), max(0, short[0] + far[0] - 2)

    def measure() -> tuple[int, int, int, int, int, int]:
        """How hard the columns are to read: a smaller value is better.

        In order: the items of the fullest column (it sets the height), the lines past the
        second that leave a relay, the lines past the second that arrive at a relay, how
        unevenly the markers spread over the columns, how unevenly the markers and the
        track points together do, and the sum of the lengths of the edges in columns.
        """
        counts = [0] * (last + 1)
        marks = [0] * (last + 1)
        for n in nodes:
            counts[col[n]] += 1
            marks[col[n]] += 1
        length = 0
        seen = set()
        for n in nodes:
            for other in links[n]:
                key = frozenset((n, other))
                if key in seen:
                    continue
                seen.add(key)
                lo, hi = sorted((col[n], col[other]))
                length += hi - lo
                for at in range(lo + 1, hi):
                    counts[at] += 1
        forks = merges = 0
        for n in nodes:
            out, into = spare(n)
            forks += out
            merges += into
        return (
            max(counts),
            forks,
            merges,
            sum(n * n for n in marks),
            sum(n * n for n in counts),
            length,
        )

    def room(n: str) -> range:
        """The columns in which ``n`` can be: between its neighbours on the two sides."""
        was = col[n]
        lo = max((col[o] + 1 for o in links[n] if col[o] < was), default=1)
        hi = min((col[o] - 1 for o in links[n] if col[o] > was), default=last - 1)
        return range(max(lo, 1), min(hi, last - 1) + 1)

    def tried(n: str, to: int):  # noqa: ANN202
        """The graph with ``n`` in column ``to``: its net, orders, columns, wide lines, price.

        Returns ``None`` when the slide adds a crossing or a lane, or has no row price.
        """
        trial_col = {**col, n: to}
        trial = _Net(nodes, seqs, best, trial_col, last, rep)
        moved = _moved_orders(net, trial, found, n, col[n], to, links[n], col)
        if moved[0][0] > found[0][0]:
            return None
        trial_lane, _count, trial_price = _roomy(trial, tuple(moved))
        if trial_price is None or len(set(trial_lane)) > height:
            return None
        return trial, moved, trial_col, _wide(trial, trial_lane), trial_price

    for _ in range(2 * len(nodes)):
        lane, _count, price = _roomy(net, tuple(found))
        if price is None:
            return net, found
        height = len(set(lane))
        wide = _wide(net, lane)
        now = measure()
        moves = []
        for n in nodes:
            if n in fixed:
                continue
            was = col[n]
            for to in room(n):
                if to == was:
                    continue
                col[n] = to
                got = measure()
                col[n] = was
                if got < now:
                    moves.append((got, n, to))
        moves.sort()
        for _got, n, to in moves:
            trial = tried(n, to)
            if trial is not None and trial[3] <= wide and trial[4] <= price + _W_FAN:
                net, found, col = trial[:3]
                break
        else:
            break

    return _narrowed(net, found, col, last, links, fixed, partial(_Net, nodes, seqs, best, rep=rep))


#: A graph in the search for its columns: the net, its orders, the column of each node, and
#: the last column.
_Columns = tuple[_Net, list[tuple[int, _Order]], dict[str, int], int]


def _narrowed(
    net: _Net,
    found: list[tuple[int, _Order]],
    col: dict[str, int],
    last: int,
    links: dict[str, set[str]],
    fixed: set[str],
    build: Callable[[dict[str, int], int], _Net],
) -> tuple[_Net, list[tuple[int, _Order]]]:
    """Make each fan of four lines or more at a relay narrower, where the columns permit it.

    Two lines of a fan become one line when the two are track points next to each other,
    because track points next to their common node can share a place. Thus, for each fan,
    the function makes these plans:

    - For each two lines that are next to each other in the fan, each line that ends on a
      marker gets a track point: the marker moves one column away from the relay.
    - The relay moves one column away from the fan, so that all its lines get a track
      point.

    A marker that moves pushes the markers in its way, and the graph gets one more column
    when it has no room (refer to :func:`_pushed`). A plan passes when it adds no crossing
    and no lane, when the path with the highest priority does not bend more, and when the
    graph has fewer lines past the third. The plans that add no column come first, because
    a new column makes each other column narrower. Among those, the function takes the plan
    with the fewest lines past the third, and then with the lowest row cost.

    One row program on the lanes that the graph has ranks the plans. The rows with no row
    budget then decide if the best plan passes (refer to :func:`_roomy`), because those are
    the rows that the layout starts from. The function starts again from the new columns
    until no plan passes. Each plan that it keeps removes a line, so the loop always ends.
    """
    state: _Columns = (net, found, col, last)
    while True:
        net, found, col, last = state
        lane, _count, price = _roomy(net, tuple(found))
        fans = _wide_fans(net, lane) if price is not None else []
        if not fans:
            break
        limits = (len(set(lane)), _bends(net, lane), _wide(net, lane))
        plans: list[list[tuple[str, int]]] = []
        for item, way, ends, _extra in fans:
            lines: dict[int, list[int]] = {}
            for end in ends:
                lines.setdefault(lane[end], []).append(end)
            for a, b in pairwise(sorted(lines)):
                plans.append([(net.nodes[e], way) for e in lines[a] + lines[b] if e in net.nodes])
            plans.append([(net.nodes[item], -way)])
        # Two plans can give the same columns. Then the first plan stands for the two.
        trials: dict[tuple[tuple[str, int], ...], _Columns] = {}
        for plan in plans:
            trial: _Columns | None = state
            for node, step in plan:
                trial = trial and _pushed(trial, node, step, links, fixed, build)
            if trial is not None and trial is not state:
                trials.setdefault(tuple(sorted(trial[2].items())), trial)
        kept = None
        for wider in (False, True):
            ranked = []
            for trial in trials.values():
                if (trial[3] > last) != wider:
                    continue
                got = _one_way_rows(trial[0], tuple(trial[1]), limits[0], fans=True)
                if got is not None and _narrower(trial[0], got[1], limits):
                    ranked.append((_wide(trial[0], got[1]), got[0], len(ranked), trial))
            ranked.sort(key=lambda plan: plan[:3])
            for _lines, _cost, _at, trial in ranked:
                rows, _count, cost = _roomy(trial[0], tuple(trial[1]))
                if cost is not None and _narrower(trial[0], rows, limits):
                    kept = trial
                    break
            if kept is not None:
                break
        if kept is None:
            break
        state = kept
    return state[0], state[1]


def _narrower(net: _Net, lane: list[int], limits: tuple[int, int, int]) -> bool:
    """Whether a seated graph passes ``limits``: the lanes, the bends, and the wide lines.

    The graph can have as many lanes as the first limit, and its path with the highest
    priority can bend as much as the second limit. It must have fewer lines past the third
    than the last limit (refer to :func:`_wide`).
    """
    lanes, bends, wide = limits
    return len(set(lane)) <= lanes and _bends(net, lane) <= bends and _wide(net, lane) < wide


def _pushed(
    state: _Columns,
    node: str,
    way: int,
    links: dict[str, set[str]],
    fixed: set[str],
    build: Callable[[dict[str, int], int], _Net],
) -> _Columns | None:
    """``state`` with ``node`` one column to the left (``way`` -1) or to the right (1).

    A neighbour that is in that column moves one column the same way first, and so does
    each neighbour that is in its way. A marker cannot go into the column of an endpoint.
    Thus, when the column is that of an endpoint, the graph gets one more column first
    (refer to :func:`_widened`). Returns ``None`` when a marker that must move is in a
    two-way group, or when a move adds a crossing.
    """
    if node in fixed:
        return None
    for other in sorted(links[node]):
        if other not in (SRC_NODE, DST_NODE) and state[2][other] == state[2][node] + way:
            pushed = _pushed(state, other, way, links, fixed, build)
            if pushed is None:
                return None
            state = pushed
    if not 0 < state[2][node] + way < state[3]:
        state = _widened(state, 1 if way < 0 else state[3], build)
    net, found, col, last = state
    to = col[node] + way
    trial_col = {**col, node: to}
    trial = build(trial_col, last)
    moved = _moved_orders(net, trial, found, node, col[node], to, links[node], col)
    if moved[0][0] > found[0][0]:
        return None
    return trial, moved, trial_col, last


def _widened(state: _Columns, cut: int, build: Callable[[dict[str, int], int], _Net]) -> _Columns:
    """``state`` with one more column: each node in column ``cut`` or after it moves right.

    The new column ``cut`` holds one track point for each segment that went into the old
    column ``cut``. Those track points take the order of the items at the right end of their
    segments, and then of the items at the left end. Thus each order keeps its crossings.
    """
    net, found, col, last = state
    trial_col = {node: c + (c >= cut) for node, c in col.items()}
    trial = build(trial_col, last + 1)
    index = {thing: item for item, thing in enumerate(trial.things)}

    def edge(a: int, b: int) -> frozenset[str]:
        """The edge of the segment from item ``a`` to item ``b``."""
        if b in net.ends:
            return net.ends[b]
        if a in net.ends:
            return net.ends[a]
        return frozenset((net.nodes[a], net.nodes[b]))

    def moved(order: _Order) -> _Order:
        left = {item: at for at, item in enumerate(order[cut - 1])}
        right = {item: at for at, item in enumerate(order[cut])}
        gap = sorted(net.segs[cut - 1], key=lambda seg: (right[seg[1]], left[seg[0]]))
        columns = []
        for c, column in enumerate(order):
            if c == cut:
                columns.append(tuple(index[(edge(a, b), cut)] for a, b, _w in gap))
            columns.append(
                tuple(
                    index[thing if isinstance(thing, str) or c < cut else (thing[0], c + 1)]
                    for thing in (net.things[item] for item in column)
                )
            )
        return tuple(columns)

    return trial, [(count, moved(order)) for count, order in found], trial_col, last + 1


def _wide_fans(net: _Net, lane: list[int]) -> list[tuple[int, int, tuple[int, ...], int]]:
    """The fans of four lines or more at the relays of a seated graph.

    A fan is the lines that leave a marker to one side. Lines that end in one place are
    one line. Each fan is ``(marker, side, items at the far ends, lines past the third)``,
    and the side is -1 for the left and 1 for the right. The two endpoints have no fan:
    each path starts at one and ends at the other, so their lines are the paths themselves.
    """
    fans = []
    for item, node in net.nodes.items():
        if node in (SRC_NODE, DST_NODE):
            continue
        for way, ends in ((-1, net.left[item]), (1, net.right[item])):
            lines = len({lane[end] for end in ends})
            if lines > 3:
                fans.append((item, way, tuple(ends), lines - 3))
    return fans


def _wide(net: _Net, lane: list[int]) -> int:
    """The lines past the third in the fans of a seated graph (refer to :func:`_wide_fans`)."""
    return sum(extra for _item, _way, _ends, extra in _wide_fans(net, lane))


def _moved_orders(
    net: _Net,
    trial: _Net,
    found: list[tuple[int, _Order]],
    node: str,
    was: int,
    to: int,
    linked: set[str],
    col: dict[str, int],
) -> list[tuple[int, _Order]]:
    """The orders of ``found`` on the net ``trial``, in which ``node`` is in column ``to``.

    Each marker and each track point that the two nets have in common keeps its place in
    its column. The marker of ``node`` takes the place of the track points of its own
    edges in column ``to``, and the new track points of its other edges take the place
    that it leaves. A marker with no edge on the side to which it moves has no track point
    in column ``to``. It keeps the place that it had in its column.
    """
    step = 1 if to > was else -1
    # The edges that get shorter are on the side to which the node moves.
    short = [o for o in linked if (col[o] - was) * step > 0]

    def moved(order: _Order) -> _Order:
        rank: dict[object, float] = {}
        for column in order:
            for at, item in enumerate(column):
                rank[net.things[item]] = float(at)

        def line(c: int) -> float:
            """The mean place in column ``c`` of the lines that get shorter."""
            if c == was or not short:
                return rank[node]
            places = [rank[(frozenset((node, o)), c)] for o in short]
            return sum(places) / len(places)

        def key(thing: object, c: int) -> tuple[float, float]:
            if thing == node:
                return line(to), -1.0
            if thing in rank:
                return rank[thing], 0.0
            edge, _c = thing  # type: ignore[misc]
            (other,) = edge - {node}
            # The first hop of this edge away from the node, as it was before the move.
            far = other if col[other] == was - step else (edge, was - step)
            return line(c), 1.0 + rank[far]

        return tuple(
            tuple(sorted(column, key=lambda item, c=c: key(trial.things[item], c)))
            for c, column in enumerate(trial.cols)
        )

    out = [(_crossings(trial, order), order) for order in (moved(o) for _n, o in found)]
    out.sort(key=lambda f: f[0])
    return out


# ------------------------------------------------------------------------------------ rows

#: The placements of one column: the lane of each item from the top down, and the price.
_States = list[tuple[tuple[int, ...], float]]


class _TooManyStates(Exception):
    """A column has more placements than :data:`_STATE_CAP`."""


def _joins(net: _Net, column: tuple[int, ...]) -> list[bool]:
    """Whether each item of a column can share a place with the item before it (a join).

    Two track points can, when their edges go on to the same node in the next column, or
    come from the same node in the column before. The first entry is always ``False``.
    """
    bonds = [net.bonds.get(item) for item in column]
    return [False] + [bool(a and b and a & b) for a, b in pairwise(bonds)]


def _lane_states(net: _Net, column: tuple[int, ...], lanes: int) -> _States | None:
    """Each way to put the ordered items of a column on lanes, with its price.

    Each item has a lane of its own, in the order of the column. The exception is a join:
    track points that are next to each other, and whose edges all go on to one node or all
    come from one node, can be on one lane, at the price of :data:`_W_JOIN` for each track
    point after the first. Returns ``None`` when the placements are more than
    :data:`_STATE_CAP`.
    """
    n = len(column)
    can = _joins(net, column)
    states: _States = []
    if not any(can):
        for state in combinations(range(lanes), n):
            if len(states) >= _STATE_CAP:
                return None
            states.append((state, 0.0))
        return states
    bonds = [net.bonds.get(item, frozenset()) for item in column]
    # The least number of lanes that the items after each item still need.
    need = [0] * n
    for i in range(n - 2, -1, -1):
        need[i] = need[i + 1] + (0 if can[i + 1] else 1)

    def grow(i: int, acc: tuple[int, ...], keys: frozenset[int], cost: float) -> None:
        if i == n:
            if len(states) >= _STATE_CAP:
                raise _TooManyStates
            states.append((acc, cost))
            return
        first = acc[-1] if acc else 0
        for row in range(first, lanes - need[i]):
            if acc and row == first:
                shared = keys & bonds[i]
                if shared:
                    grow(i + 1, (*acc, row), shared, cost + _W_JOIN)
            else:
                grow(i + 1, (*acc, row), bonds[i], cost)

    try:
        grow(0, (), frozenset(), 0.0)
    except _TooManyStates:
        return None
    return states


def _row_states(net: _Net, column: tuple[int, ...], rows: int) -> _States | None:
    """Each way to put the ordered items of a column on text rows, with its price.

    This is the tight form, for a row budget that cannot give each lane a label row. A
    track point needs one row. Two markers need a row between them. A marker with a line
    directly above it and directly below it has no free cell for its label, at a price.
    Only a column that still does not fit lets two items share a row: first two lines that
    divide from one marker, then two lines with no common end, and last a line through a
    marker. A column that fits in none of these ways spreads its items evenly, and some of
    its markers then print over each other. Returns ``None`` when the placements are more
    than :data:`_STATE_CAP`.

    A join is not such a share. Two track points that can join (refer to :func:`_joins`)
    can always be on one row, at the small price of :data:`_W_JOIN`, as in the other form.
    """
    n = len(column)
    marks = [item in net.nodes for item in column]
    ends = [net.ends.get(item, frozenset()) for item in column]
    can = _joins(net, column)
    steps = 0

    def build(share: bool, squeeze: bool) -> _States:
        out: _States = []
        need = _rows_needed(marks, can, share, squeeze)

        def grow(i: int, acc: tuple[int, ...], cost: float) -> None:
            nonlocal steps
            steps += 1
            if steps > _STATE_WORK:
                raise _TooManyStates
            if i == n:
                taken = set(acc)
                for k in range(n):
                    if marks[k] and acc[k] - 1 in taken and acc[k] + 1 in taken:
                        cost += _W_STARVED
                if len(out) >= _STATE_CAP:
                    raise _TooManyStates
                out.append((acc, cost))
                return
            first = acc[-1] if acc else 0
            # Stop where the rows that are left cannot hold the items that are left.
            for row in range(first, rows - need[i]):
                step = row - first if acc else 9
                price = 0.0
                if step == 0:
                    if i > 1 and acc[-2] == row:
                        continue  # never three on one row
                    if can[i]:
                        price = _W_JOIN
                    elif not share or (marks[i] and marks[i - 1]):
                        continue
                    elif marks[i] or marks[i - 1]:
                        price = _W_OVER
                    else:
                        price = _W_FORK if ends[i] & ends[i - 1] else _W_MERGE
                elif step == 1 and marks[i] and marks[i - 1]:
                    if not squeeze:
                        continue
                    price = 2 * _W_STARVED
                grow(i + 1, (*acc, row), cost + price)

        grow(0, (), 0.0)
        return out

    try:
        states = build(False, False) or build(True, False) or build(True, True)
    except _TooManyStates:
        return None
    if not states:
        spread = tuple(round(i * (rows - 1) / max(1, n - 1)) for i in range(n))
        states = [(spread, _W_FULL)]
    return states


def _rows_needed(marks: list[bool], can: list[bool], share: bool, squeeze: bool) -> list[int]:
    """The least number of rows below each item of a column that the items after it need.

    Two markers need a row between them, unless ``squeeze`` lets them be on rows that are
    next to each other. Each other item needs one row, unless it can join the item before
    it (``can``) or ``share`` lets it be on the row of that item. One row never holds more
    than two items.
    """
    n = len(marks)
    need = [0] * n
    for i in range(n - 2, -1, -1):
        both = marks[i] and marks[i + 1]
        free = share or can[i + 1]
        need[i] = need[i + 1] + ((1 if squeeze else 2) if both else (0 if free else 1))
        need[i] = max(need[i], (n - 1 - i) // 2)
    return need


def _priced(states: _States, tight: bool) -> _States:
    """Add the prices of a crowded place and of empty space to the placements of a column.

    A place that three or more track points share divides into three lines or more, so
    each track point past the second costs :data:`_W_FAN`. In the form of the rows that has
    label rows, each empty space between two neighbours of the column costs
    :data:`_W_SPACE` times the square of its empty lanes.
    """
    out: _States = []
    for state, cost in states:
        run = 1
        for a, b in pairwise(state):
            if a == b:
                run += 1
                if run > 2:
                    cost += _W_FAN
            else:
                run = 1
                if not tight and b - a > 1:
                    cost += _W_SPACE * (b - a - 1) ** 2
        out.append((state, cost))
    return out


def _states(net: _Net, column: tuple[int, ...], size: int, tight: bool) -> _States | None:
    """The placements of one column on ``size`` lanes (or text rows, in the tight form)."""
    key = (column, size, tight)
    if key not in net.placements:
        states = _row_states(net, column, size) if tight else _lane_states(net, column, size)
        net.placements[key] = _priced(states, tight) if states else states
    return net.placements[key]


def _row_work(net: _Net, order: _Order, size: int, tight: bool) -> int | None:
    """The work of the exact row program on ``order``, or ``None`` if a column does not fit.

    A column does not fit when it has more placements than the program can hold, or when
    it has no placement on ``size`` lanes.

    The work is the number of segment measurements: the placements of a column, times the
    placements of the next column, times the segments between them, for each gap.
    """
    counts = []
    for column in order:
        states = _states(net, column, size, tight)
        if not states:
            return None
        counts.append(len(states))
    return sum(a * b * len(gap) for a, b, gap in zip(counts, counts[1:], net.segs, strict=False))


#: One run of the row program: the total cost, then the cost of each placement of each
#: column, then the placement of the column before from which each placement came.
_RowRun = tuple[float, list[list[float]], list[list[int]]]


def _assign_rows(
    net: _Net,
    order: _Order,
    size: int,
    tight: bool,
    *,
    limit: float | None = None,
    base: _RowRun | None = None,
    start: int = 1,
    way: int = 0,
    fans: bool = True,
) -> _RowRun | None:
    """Find the least total cost of the lanes (the text rows in the tight form) of ``order``.

    The cost is the vertical travel of each segment times its weight, plus the prices of
    the placements, plus the price of the crowded lines of each relay (refer to
    :func:`_fan`), plus the distance of each endpoint from the middle lane. A dynamic
    program over the columns finds the exact minimum: the state of a column is the lanes
    that its items take, in order, and the cost of a state adds the best state of the
    column before it. :func:`_lanes` reads the lanes from the result.

    Args:
        net: The net of the graph.
        order: The order of each column.
        size: The number of lanes (of text rows in the tight form).
        tight: Whether the rows are in the tight form.
        limit: Stop when the cost cannot be below this value. Each column only adds to the
            cost, so the lowest cost at a column is a floor for the result.
        base: An earlier run on an order that is the same up to column ``start``. The
            columns before ``start`` come from it, and only the others are done again.
        start: The first column that is not the same as in ``base``.
        way: ``1`` if the path with the highest priority must never go up from left to
            right, ``-1`` if it must never go down, and ``0`` if it is free.
        fans: Whether the crowded lines of a relay have a price.

    Returns:
        The run, or ``None`` when the cost cannot be below ``limit``, or when ``way``
        permits no placement.
    """
    middle = (size - 1) / 2
    near = 2 if tight else 1
    if base is None:
        first = _states(net, order[0], size, tight) or []
        costs = [
            [
                own + (_W_CENTRE * abs(state[0] - middle) if len(state) == 1 else 0.0)
                for state, own in first
            ]
        ]
        backs: list[list[int]] = [[]]
        start = 1
    else:
        costs, backs = base[1][:start], base[2][:start]
    for c in range(start, len(order)):
        rank_l = {item: at for at, item in enumerate(order[c - 1])}
        rank_r = {item: at for at, item in enumerate(order[c])}
        segs = [(rank_l[a], rank_r[b], w) for a, b, w in net.segs[c - 1]]
        forks = [(rank_l[m], [rank_r[x] for x in xs]) for m, xs in net.forks[c - 1]]
        merges = [(rank_r[m], [rank_l[x] for x in xs]) for m, xs in net.merges[c - 1]]
        fanned = fans and bool(forks or merges)
        held = [(li, ri) for li, ri, w in segs if w == _W_BEST] if way else []
        # The members of a pair that is walked in both directions stay next to each other.
        stuck = [
            at
            for at, (a, b) in enumerate(pairwise(order[c]))
            if a in net.group and net.group[a] == net.group.get(b)
        ]
        prev_states = _states(net, order[c - 1], size, tight) or []
        prev_cost = costs[c - 1]
        # The cheapest states of the column before come first. A state there that already
        # costs more than the best total ends the search, and so do all the states after it.
        cheapest_first = sorted(range(len(prev_cost)), key=prev_cost.__getitem__)
        here: list[float] = []
        back: list[int] = []
        for state, own in _states(net, order[c], size, tight) or []:
            for at in stuck:
                own += _W_PAIR * abs(state[at + 1] - state[at] - near)
            if c == net.last and len(state) == 1:
                own += _W_CENTRE * abs(state[0] - middle)
            best_cost = float("inf")
            best_prev = -1
            for p in cheapest_first:
                total = prev_cost[p]
                if total > best_cost:
                    break
                prev_state = prev_states[p][0]
                if held and any((prev_state[li] - state[ri]) * way > 0 for li, ri in held):
                    continue
                for li, ri, w in segs:
                    d = prev_state[li] - state[ri]
                    total += w * (d if d >= 0 else -d)
                    if total > best_cost:
                        break
                else:
                    if fanned:
                        for at, xs in forks:
                            total += _W_FAN * _fan(prev_state[at], [state[x] for x in xs])
                        for at, xs in merges:
                            total += _W_FAN * _fan(state[at], [prev_state[x] for x in xs])
                        if total > best_cost:
                            continue
                    # On equal cost, the first state in the order of the placements wins.
                    if total < best_cost or p < best_prev:
                        best_cost, best_prev = total, p
            here.append(best_cost + own)
            back.append(best_prev)
        if min(here) >= (float("inf") if limit is None else limit):
            return None
        costs.append(here)
        backs.append(back)
    return min(costs[-1]), costs, backs


def _fan(lane: int, ends: list[int]) -> int:
    """The lines of a marker that crowd each other on one side of it.

    ``ends`` gives the lanes at which the lines of one side of the marker end, in the next
    column. Lines that end on one lane are one line. Two lines are free, and so are three
    lines that go up, level, and down, because each one leaves the marker in a direction
    of its own. Each other line counts: it leaves above the marker or below it together
    with another line, and the two lines share their first cells.
    """
    places = set(ends)
    if len(places) < 3:
        return 0
    up = sum(1 for at in places if at < lane)
    down = len(places) - up - (lane in places)
    crowd = max(0, up - 1) + max(0, down - 1)
    if lane not in places and not (up and down):
        crowd -= 1  # with no level line, the nearest line is the level line
    return crowd


def _lanes(net: _Net, order: _Order, size: int, tight: bool, run: _RowRun) -> list[int]:
    """The lane of each item, from the run of :func:`_assign_rows` on ``order``."""
    _cost, costs, backs = run
    final = costs[-1]
    at = min(range(len(final)), key=final.__getitem__)
    lane = [0] * len(net.col_of)
    for c in range(len(order) - 1, -1, -1):
        states = _states(net, order[c], size, tight) or []
        for item, row in zip(order[c], states[at][0], strict=True):
            lane[item] = row
        if c:
            at = backs[c][at]
    return lane


def _swap_delta(net: _Net, order: _Order, c: int, at: int) -> int:
    """The change of the crossings when two neighbours of column ``c`` change places.

    The two neighbours are the items at ``at`` and ``at + 1``.
    """
    a, b = order[c][at], order[c][at + 1]
    delta = 0
    for column, links in ((order[c - 1], net.left), (order[c + 1], net.right)):
        rank = {item: i for i, item in enumerate(column)}
        for xa in links[a]:
            for xb in links[b]:
                if rank[xa] != rank[xb]:
                    delta += 1 if rank[xa] < rank[xb] else -1
    return delta


def _refine(
    net: _Net,
    order: _Order,
    run: _RowRun,
    count: int,
    size: int,
    tight: bool,
    way: int = 0,
    fans: bool = True,
) -> tuple[_Order, _RowRun]:
    """Swap two neighbours of a column while that lowers the row cost and adds no crossing.

    The order search counts only crossings, and it breaks a tie from the ranks of the
    neighbours. The row cost is the real measure of how level the lines are, so this step
    asks the row program directly. The members of a two-way group stay together.
    """
    now = count
    for _pass in range(3):
        better = False
        for c in range(1, net.last):
            for at in range(len(order[c]) - 1):
                a, b = order[c][at], order[c][at + 1]
                if (a in net.group) != (b in net.group):
                    continue
                delta = _swap_delta(net, order, c, at)
                if now + delta > count:
                    continue
                swapped = (*order[c][:at], b, a, *order[c][at + 2 :])
                if not _states(net, swapped, size, tight):
                    continue  # this order of the column has too many placements, or none
                trial = (*order[:c], swapped, *order[c + 1 :])
                limit = run[0] - 1e-9
                got = _assign_rows(
                    net, trial, size, tight, limit=limit, base=run, start=c, way=way, fans=fans
                )
                if got is not None and got[0] < limit:
                    order, run, now, better = trial, got, now + delta, True
        if not better:
            break
    return order, run


def _sweep_rows(net: _Net, order: _Order, size: int, tight: bool) -> list[int]:
    """Give each item a lane by sweeps: the row step for a graph that is too large.

    The exact program of :func:`_assign_rows` looks at each pair of placements of two
    columns, and those are too many when the columns are tall. This form seats one column
    at a time instead, exactly, against the lanes that its neighbours have at that moment
    (refer to :func:`_seat_column`). The first pass goes from left to right, and each
    column sees only the column before it. Then the sweeps go back and forth with both
    neighbours, until no item moves. The rules and the prices are those of the exact
    program, so the picture has the same style. The result is a good seat for each column,
    not the best seat for the full graph.
    """
    middle = (size - 1) / 2
    lane: list[int | None] = [None] * len(net.col_of)
    pulls: list[list[tuple[int, int]]] = [[] for _ in net.col_of]
    for gap in net.segs:
        for a, b, w in gap:
            pulls[a].append((b, w))
            pulls[b].append((a, w))

    def seat(c: int) -> bool:
        column = order[c]
        costs = []
        for item in column:
            terms = [(lane[x], w) for x, w in pulls[item] if lane[x] is not None]
            line = [float(sum(w * abs(row - at) for at, w in terms)) for row in range(size)]
            if len(column) == 1 and c in (0, net.last):
                line = [v + _W_CENTRE * abs(row - middle) for row, v in enumerate(line)]
            costs.append(line)
        rows = _seat_column(net, column, costs, size, tight)
        moved = any(lane[item] != row for item, row in zip(column, rows, strict=True))
        for item, row in zip(column, rows, strict=True):
            lane[item] = row
        return moved

    for c in range(net.last + 1):
        seat(c)
    for sweep in range(_ROW_SWEEPS):
        cols = range(net.last, -1, -1) if sweep % 2 == 0 else range(net.last + 1)
        if not any([seat(c) for c in cols]):
            break
    return [row or 0 for row in lane]


def _seat_column(
    net: _Net, column: tuple[int, ...], costs: list[list[float]], size: int, tight: bool
) -> list[int]:
    """The best lanes for the ordered items of one column, when each lane has a known cost.

    ``costs[i][row]`` is the cost of item ``i`` on ``row``. The items keep their order. A
    dynamic program goes down the column: its state is the row of an item and the step
    that came into that item (the same row, the next row, or further), which is all that
    the rules of :func:`_row_states` read. Those rules apply in the same order: first no
    shared row, then shared rows, then two markers on rows that are next to each other.
    """
    n = len(column)
    marks = [item in net.nodes for item in column]
    ends = [net.ends.get(item, frozenset()) for item in column]
    paired = [a in net.group and net.group[a] == net.group.get(b) for a, b in pairwise(column)]
    can = _joins(net, column)
    near = 2 if tight else 1
    never = float("inf")
    modes = ((False, False), (True, False), (True, True)) if tight else ((False, True),)
    for share, squeeze in modes:
        if _rows_needed(marks, can, share, squeeze)[0] >= size:
            continue  # the column cannot fit in this way
        best = [[never, never, costs[0][row]] for row in range(size)]
        backs: list[list[list[tuple[int, int]]]] = []
        for i in range(1, n):
            both = marks[i] and marks[i - 1]
            grown = [[never] * 3 for _ in range(size)]
            back = [[(0, 0)] * 3 for _ in range(size)]
            for row0 in range(size):
                for kind in range(3):
                    base = best[row0][kind]
                    if base == never:
                        continue
                    for row in range(row0, size):
                        step = row - row0
                        price = 0.0
                        if step == 0:
                            if kind == 0:
                                continue  # never three on one row
                            if can[i]:
                                price = _W_JOIN
                            elif not share or both:
                                continue  # no shared row
                            elif marks[i] or marks[i - 1]:
                                price = _W_OVER
                            else:
                                price = _W_FORK if ends[i] & ends[i - 1] else _W_MERGE
                        elif step == 1 and tight:
                            if both:
                                if not squeeze:
                                    continue
                                price = 2 * _W_STARVED
                            if marks[i - 1] and kind == 1:
                                price += _W_STARVED  # a line directly above and directly below
                        if paired[i - 1]:
                            price += _W_PAIR * abs(step - near)
                        value = base + price + costs[i][row]
                        into = min(step, 2)
                        if value < grown[row][into]:
                            grown[row][into] = value
                            back[row][into] = (row0, kind)
            best = grown
            backs.append(back)
        row, kind = min(
            ((row, kind) for row in range(size) for kind in range(3)),
            key=lambda at: best[at[0]][at[1]],
        )
        if best[row][kind] == never:
            continue
        rows = [row]
        for back in reversed(backs):
            row, kind = back[row][kind]
            rows.append(row)
        return rows[::-1]
    return [round(i * (size - 1) / max(1, n - 1)) for i in range(n)]


@dataclass(frozen=True)
class _Seat:
    """The seated graph: the net, the lane of each item, and how the lanes are spaced."""

    net: _Net
    lane: tuple[int, ...]
    lanes: int
    gap: int
    crossings: int


def _exact_rows(
    net: _Net,
    found: tuple[tuple[int, _Order], ...],
    size: int,
    tight: bool,
    way: int = 0,
    fans: bool = True,
) -> tuple[float, list[int], int] | None:
    """The rows of the exact program on ``size`` lanes: ``(cost, lanes, crossings)``.

    Each order with the fewest crossings gets its rows, and the order with the lowest row
    cost wins. Thus, among the pictures that are equally clean, the layout takes the one
    with the most level lines. ``way`` limits the path with the highest priority to one
    direction, and ``fans`` says whether the crowded lines of a relay have a price (refer to
    :func:`_assign_rows`). Returns ``None`` when no such order fits on ``size`` lanes, or
    when ``way`` permits no rows.
    """
    fewest = found[0][0]
    best: tuple[_RowRun, _Order, int] | None = None
    work = 0
    for count, order in found:
        if count > fewest:
            break
        order_work = _row_work(net, order, size, tight)
        if order_work is None or order_work > _ROW_WORK:
            continue
        limit = best[0][0] if best is not None else None
        run = _assign_rows(net, order, size, tight, limit=limit, way=way, fans=fans)
        if run is not None and (best is None or run[0] < best[0][0]):
            best = (run, order, count)
            work = order_work
    if best is None:
        return None
    run, order, count = best
    swaps = sum(len(column) - 1 for column in order[1:-1])
    if work * swaps <= _REFINE_WORK:
        order, run = _refine(net, order, run, count, size, tight, way, fans)
        count = _crossings(net, order)
    lane = _lanes(net, order, size, tight, run)
    # Joins can leave a lane with nothing on it. Then the same order is seated again on
    # the lanes in use, so that the two ends are at the centre of the real picture.
    while not tight and len(set(lane)) < size:
        size = len(set(lane))
        again = _assign_rows(net, order, size, tight, way=way, fans=fans)
        if again is None:
            break
        run = again
        lane = _lanes(net, order, size, tight, again)
    return run[0], lane, count


def _seat_rows(
    net: _Net, found: tuple[tuple[int, _Order], ...], size: int, tight: bool
) -> tuple[list[int], int, float | None]:
    """The lane of each item on ``size`` lanes at most, the crossings, and the price.

    A graph that is too large for the exact row program gets its rows from sweeps, and
    those rows have no price. Each other graph gets the exact rows (refer to
    :func:`_exact_rows`). The rows of the tight form have no price also.

    In the form with label rows, the height has a price (:data:`_W_LANE`). The function
    seats the graph on ``size`` lanes, and then on each smaller number of lanes that joins
    permit. It keeps the number with the lowest sum of the row cost and the price of the
    lanes. On equal sums, the smaller number wins. On each number of lanes, the path with
    the highest priority never turns back (refer to :func:`_one_way_rows`).

    The crowded lines of a relay (:data:`_W_FAN`) have no price while the function chooses
    the number of lanes, because a clean fork is not worth a taller graph. If the rows that
    it chose have a crowded line, the function seats the graph one more time on the same
    number of lanes, with that price. Thus the fork rule moves lines inside the height
    that the graph already has.
    """
    fewest, first = found[0]
    work = _row_work(net, first, size, tight)
    if work is None or work > _ROW_WORK:
        return _sweep_rows(net, first, size, tight), fewest, None
    if tight:
        got = _exact_rows(net, found, size, True)
        assert got is not None  # the first order passed the same test above
        return got[1], got[2], None
    got = _one_way_rows(net, found, size, fans=False)
    if got is None:
        got = _exact_rows(net, found, size, False, fans=False)
    assert got is not None  # the first order passed the same test above
    cost, lane, count = got
    used = len(set(lane))
    total = cost + _W_LANE * used * used
    size = used - 1
    while size >= 1:
        fewer = _one_way_rows(net, found, size, fans=False)
        if fewer is None:
            break
        size = len(set(fewer[1]))
        fewer_total = fewer[0] + _W_LANE * size * size
        if fewer_total <= total:
            total, used, (cost, lane, count) = fewer_total, size, fewer
        size -= 1
    if _fans(net, lane):
        fanned = _one_way_rows(net, found, used, fans=True)
        if fanned is not None:
            cost, lane, count = fanned
            total = cost + _W_LANE * len(set(lane)) ** 2
    return lane, count, total


def _fans(net: _Net, lane: list[int]) -> int:
    """The crowded lines of all the fans of a seated graph (refer to :func:`_fan`)."""
    crowd = 0
    for forks, merges in zip(net.forks, net.merges, strict=True):
        for item, linked in forks:
            crowd += _fan(lane[item], [lane[x] for x in linked])
        for item, linked in merges:
            crowd += _fan(lane[item], [lane[x] for x in linked])
    return crowd


def _roomy(net: _Net, found: tuple[tuple[int, _Order], ...]) -> tuple[list[int], int, float | None]:
    """The rows of a graph when the row budget has no limit: ``(lanes, crossings, price)``.

    The price is ``None`` for a graph that is too large for the exact row program.
    """
    if net.roomy is None:
        net.roomy = _seat_rows(net, found, max(len(column) for column in net.cols), False)
    return net.roomy


def _one_way_rows(
    net: _Net, found: tuple[tuple[int, _Order], ...], size: int, *, fans: bool
) -> tuple[float, list[int], int] | None:
    """The exact rows on ``size`` lanes, where the strongest path never turns back.

    The path with the highest priority can go up from left to right, or it can go down,
    but it does not do both. A path that goes up and then comes back down reads as a
    detour, and that is too much to pay for one lane. The rows with no such limit come
    first, because they are the answer when that path does not turn back in them. If it
    does, the function takes the better of the two directions. ``fans`` says whether the
    crowded lines of a relay have a price (refer to :func:`_assign_rows`). Returns ``None``
    when ``size`` lanes permit no such rows. The net keeps each result, because the search
    for the columns asks for the same rows two times (refer to :func:`_narrowed`).
    """
    key = (size, fans)
    if key not in net.one_way:
        rows = _exact_rows(net, found, size, False, fans=fans)
        if rows is not None and _turns(net, rows[1]):
            ways = (_exact_rows(net, found, size, False, way, fans) for way in (1, -1))
            rows = min((got for got in ways if got), key=lambda got: got[0], default=None)
        net.one_way[key] = rows
    return net.one_way[key]


def _turns(net: _Net, lane: list[int]) -> bool:
    """Whether the path with the highest priority goes up and also goes down."""
    steps = [lane[a] - lane[b] for gap in net.segs for a, b, w in gap if w == _W_BEST]
    return min(steps, default=0) < 0 < max(steps, default=0)


def _bends(net: _Net, lane: list[int]) -> int:
    """The lanes of vertical travel on the path with the highest priority."""
    return sum(abs(lane[a] - lane[b]) for gap in net.segs for a, b, w in gap if w == _W_BEST)


@lru_cache(maxsize=96)
def _seated(
    seqs: tuple[tuple[str, ...], ...], priorities: tuple[int, ...], max_rows: int, lane_pitch: int
) -> _Seat:
    """Order the graph and give each item a lane, inside a budget of ``max_rows`` rows.

    The graph first gets the lanes that it takes when the budget has no limit (refer to
    :func:`_seat_rows`). While the row budget holds those lanes with a label row between
    them, the lanes are ``lane_pitch`` rows apart, or two rows when that is too tall. If
    the budget holds fewer such lanes, the lanes keep their label rows when joins let each
    column fit on the lanes of the budget, and when that does not bend the path with the
    highest priority more than a budget with no limit does. If not, the rows change to the
    tight form: the items go on text rows directly, one row apart.
    """
    net, found = _ordered(seqs, priorities)
    tallest = max(len(column) for column in net.cols)
    # The lanes that the budget holds with a label row between them.
    fit = max(1, (max_rows - _PAD_ROWS) // 2 + 1)
    lane, count, _price = _roomy(net, found)
    tight = len(set(lane)) > fit and tallest > 1
    if tight:
        roomy = lane
        if _row_work(net, found[0][1], fit, False) is not None:
            lane, count, _price = _seat_rows(net, found, fit, False)
            tight = _bends(net, lane) > _bends(net, roomy)
        if tight:
            lane, count, _price = _seat_rows(net, found, max(2, max_rows - _PAD_ROWS + 1), True)
    if tight:
        low = min(lane)
        return _Seat(net, tuple(row - low for row in lane), max(lane) - low + 1, 1, count)
    dense = {row: at for at, row in enumerate(sorted(set(lane)))}
    lanes = len(dense)
    gap = lane_pitch if (lanes - 1) * lane_pitch + _PAD_ROWS <= max_rows else 2
    return _Seat(net, tuple(dense[row] for row in lane), lanes, gap, count)
