# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the layout of the route graph.

The layout gives each node a column and a lane, and each long edge its track points. These
tests use the geometry directly, without the drawing.
"""

from __future__ import annotations

import random
from functools import partial
from itertools import pairwise, permutations, product

import pytest

from meshterm.ui import pathlayout
from meshterm.ui.pathgraph import DST_NODE, SRC_NODE
from meshterm.ui.pathlayout import (
    _STATE_CAP as STATE_CAP,
)
from meshterm.ui.pathlayout import (
    GRAPH_PAD_DOTS,
    LANE_PITCH_ROWS,
    GraphLayout,
    layout_graph,
)
from meshterm.ui.pathlayout import (
    _bends as bends,
)
from meshterm.ui.pathlayout import (
    _crossings as crossings,
)
from meshterm.ui.pathlayout import (
    _fan as fan,
)
from meshterm.ui.pathlayout import (
    _fans as fans,
)
from meshterm.ui.pathlayout import (
    _joins as joins,
)
from meshterm.ui.pathlayout import (
    _ordered as ordered,
)
from meshterm.ui.pathlayout import (
    _priced as priced,
)
from meshterm.ui.pathlayout import (
    _row_states as row_states,
)
from meshterm.ui.pathlayout import (
    _seated as seated,
)
from meshterm.ui.pathlayout import (
    _sweep_rows as sweep_rows,
)
from meshterm.ui.pathlayout import (
    _turns as turns,
)
from meshterm.ui.pathlayout import (
    _wide as wide,
)
from meshterm.ui.pathlayout import (
    _wide_fans as wide_fans,
)
from meshterm.ui.pathlayout import (
    _widened as widened,
)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    """Each test starts with an empty layout cache, so one test cannot answer for another."""
    ordered.cache_clear()
    seated.cache_clear()


def _walks(paths) -> tuple[tuple[str, ...], ...]:  # noqa: ANN001
    return tuple((SRC_NODE, *path, DST_NODE) for path in paths)


def _layout(paths, width: int = 60, max_rows: int = 15, priorities=None) -> GraphLayout:  # noqa: ANN001
    """Lay out ``paths``, the first path the strongest unless ``priorities`` says otherwise."""
    walks = _walks(paths)
    ranks = tuple(priorities) if priorities else tuple(range(len(walks), 0, -1))
    return layout_graph(walks, ranks, width, min_rows=5, max_rows=max_rows)


def _text_row(y_dot: int) -> int:
    return y_dot // 4


def test_a_lone_path_is_one_level_line_across_even_columns() -> None:
    """One path alone draws straight through the middle row, with its relays evenly spaced."""
    layout = _layout([("aa", "bb", "cc")])
    walk = (SRC_NODE, "aa", "bb", "cc", DST_NODE)
    assert layout.rows == 5  # the minimum, because one lane needs no more
    assert {layout.pos[node][1] for node in walk} == {10}  # the middle dot row of row 2
    xs = [layout.pos[node][0] for node in walk]
    assert xs[0] == GRAPH_PAD_DOTS and xs[-1] == 60 * 2 - GRAPH_PAD_DOTS
    gaps = [b - a for a, b in pairwise(xs)]
    assert max(gaps) - min(gaps) <= 1  # even columns, to the nearest dot
    assert layout.vias == {} and layout.crossings == 0


def test_each_edge_goes_forward() -> None:
    """Each hop of each walk is to the right of the hop before it."""
    paths = [("aa", "bb"), ("cc", "bb"), ("aa", "dd", "ee"), ("ff",), ()]
    layout = _layout(paths)
    for walk in _walks(paths):
        xs = [layout.pos[node][0] for node in walk]
        assert xs == sorted(xs) and len(set(xs)) == len(xs)


def test_a_shared_relay_has_one_column_however_long_its_walks_are() -> None:
    """A relay that two walks of different lengths share is in one place."""
    layout = _layout([("aa", "zz"), ("bb", "cc", "dd", "zz")])
    # ``zz`` is after the three relays of the long walk, so the short walk waits for it.
    assert layout.pos["zz"][0] > layout.pos["dd"][0]
    assert layout.pos["aa"][0] < layout.pos["zz"][0]


def test_a_long_edge_holds_a_place_in_each_column_that_it_crosses() -> None:
    """A walk that skips a relay bends around the marker of that relay.

    ``aa → cc`` crosses the column of ``bb``. It gets a track point there, at the x of the
    marker, on a text row of its own. Thus the line never looks like a walk through ``bb``.
    """
    layout = _layout([("aa", "bb", "cc"), ("aa", "cc")])
    (track,) = layout.vias[frozenset(("aa", "cc"))]
    assert track[0] == layout.pos["bb"][0]
    assert _text_row(int(track[1])) != _text_row(layout.pos["bb"][1])
    # The edges of one column apart have no track point.
    assert frozenset(("aa", "bb")) not in layout.vias


def test_a_direct_walk_goes_around_the_relays_of_the_other_walks() -> None:
    """A walk with no relay is a long edge too: it holds a lane across each column."""
    layout = _layout([("aa", "bb"), ()])
    track = layout.vias[frozenset((SRC_NODE, DST_NODE))]
    assert [x for x, _y in track] == [layout.pos["aa"][0], layout.pos["bb"][0]]
    assert {y for _x, y in track}.isdisjoint({layout.pos["aa"][1], layout.pos["bb"][1]})
    assert len({y for _x, y in track}) == 1  # and it stays level between them


def test_the_strongest_path_is_level() -> None:
    """The path with the highest priority bends least: in an open fan, it does not bend."""
    layout = _layout([("aa", "bb"), ("cc",), ("dd", "ee"), ("ff",)])
    best = (SRC_NODE, "aa", "bb", DST_NODE)
    assert len({layout.pos[node][1] for node in best}) == 1


def test_the_priority_decides_which_path_is_level_not_the_order_of_the_paths() -> None:
    """The same walks with another priority give the level line to another path."""
    paths = [("aa", "bb"), ("cc",), ("dd", "ee")]
    layout = _layout(paths, priorities=(1, 2, 9))
    best = (SRC_NODE, "dd", "ee", DST_NODE)
    assert len({layout.pos[node][1] for node in best}) == 1


def _fewest_by_brute_force(paths) -> tuple[int, int]:  # noqa: ANN001
    """The crossings that the search found, and the true minimum for the same columns."""
    walks = _walks(paths)
    net, found = ordered(walks, tuple(range(len(walks), 0, -1)))
    inner = [permutations(column) for column in net.cols[1:-1]]
    best = min(crossings(net, (net.cols[0], *middle, net.cols[-1])) for middle in product(*inner))
    return found[0][0], best


@pytest.mark.parametrize(
    "paths",
    [
        # Two walks that change sides: one crossing is necessary.
        [("a1", "b1"), ("a2", "b2"), ("a3", "b3"), ("a1", "b3"), ("a3", "b1")],
        # A ladder that the order of arrival draws with crossings, and a good order with none.
        [("a1", "b2"), ("a2", "b1"), ("a1", "b1"), ("a2", "b2")],
        # Walks of different lengths, so that long edges cross columns.
        [("a1", "b1", "c1"), ("a2", "c1"), ("a1", "c2"), ("a3", "b2", "c2"), ("b1",)],
        # A fan through one shared relay, then apart again.
        [("a1", "hub", "c1"), ("a2", "hub", "c2"), ("a3", "hub", "c1"), ("a1", "c2")],
    ],
)
def test_the_order_search_finds_the_fewest_crossings(paths) -> None:  # noqa: ANN001
    """On a small graph, the search finds the true minimum for its columns."""
    found, best = _fewest_by_brute_force(paths)
    assert found == best


def test_the_layout_reports_its_crossings() -> None:
    """Two pairs of walks that must change sides cross one time, and the layout says so."""
    layout = _layout([("a1", "b1"), ("a3", "b3"), ("a1", "b3"), ("a3", "b1")])
    assert layout.crossings == 1


def test_two_lanes_are_a_full_pitch_apart_while_the_rows_allow() -> None:
    """With rows to spare, each lane is the default pitch from the next lane."""
    layout = _layout([("aa",), ("bb",)])
    rows = sorted(_text_row(layout.pos[node][1]) for node in ("aa", "bb"))
    assert rows[1] - rows[0] == LANE_PITCH_ROWS
    assert layout.rows == LANE_PITCH_ROWS + 4  # the two lanes, and two rows of space at each end


def test_a_shorter_budget_brings_the_lanes_nearer() -> None:
    """A budget that is too short for the default pitch uses two rows for each lane."""
    paths = [("aa",), ("bb",), ("cc",), ("dd",)]
    assert _layout(paths, max_rows=13).rows == 13  # three gaps of three rows, plus four
    tighter = _layout(paths, max_rows=11)
    rows = sorted(_text_row(tighter.pos[node][1]) for node in ("aa", "bb", "cc", "dd"))
    assert [b - a for a, b in pairwise(rows)] == [2, 2, 2]
    assert tighter.rows == 10


@pytest.mark.parametrize("max_rows", [5, 6, 7, 8, 9, 10, 12, 15, 22])
def test_the_layout_stays_inside_its_row_budget(max_rows: int) -> None:
    """Whatever the budget, the canvas is no taller, and each marker is on the canvas."""
    paths = [("aa", "bb"), ("cc", "bb"), ("aa", "dd", "ee"), ("ff",), ("gg", "ee"), ()]
    layout = _layout(paths, max_rows=max_rows)
    assert layout.rows <= max_rows
    for _x, y in layout.pos.values():
        assert 0 <= y < layout.rows * 4
    for track in layout.vias.values():
        for _x, y in track:
            assert 0 <= y < layout.rows * 4


def test_the_tight_form_keeps_the_markers_of_a_column_on_their_own_rows() -> None:
    """A short canvas puts the lanes on text rows that are next to each other.

    Four relays in one column need ten rows at the smallest pitch. In eight rows they go on
    text rows directly, and no marker prints over another marker.
    """
    paths = [("aa",), ("bb",), ("cc",), ("dd",)]
    layout = _layout(paths, max_rows=8)
    rows = [_text_row(layout.pos[node][1]) for node in ("aa", "bb", "cc", "dd")]
    assert layout.rows == 8
    assert len(set(rows)) == 4


def test_a_column_that_cannot_fit_still_gets_a_place() -> None:
    """More relays in one column than the canvas has rows: the layout still returns.

    Some markers must print over each other there. The picture stays on the canvas, and
    the relays keep their order from the top down.
    """
    paths = [(f"n{i}",) for i in range(9)]
    layout = _layout(paths, max_rows=8)
    assert layout.rows == 8
    ys = [layout.pos[f"n{i}"][1] for i in range(9)]
    assert all(0 <= y < 8 * 4 for y in ys)
    assert len({layout.pos[f"n{i}"][0] for i in range(9)}) == 1  # all in one column


def test_a_two_way_pair_shares_a_column_one_above_the_other() -> None:
    """Two relays that the walks join in both directions make one vertical pair."""
    layout = _layout([("aa", "bb"), ("bb", "aa")])
    assert layout.pos["aa"][0] == layout.pos["bb"][0]
    assert abs(layout.lane["aa"] - layout.lane["bb"]) == 1  # on lanes next to each other
    assert frozenset(("aa", "bb")) not in layout.vias  # one straight line joins them


def test_a_two_way_pair_does_not_push_another_relay_to_the_edge() -> None:
    """The cycle of a two-way pair must not move the relays around it.

    ``aa`` and ``bb`` are walked in both directions. ``cc`` is a plain relay one hop from
    the origin that feeds ``bb``. It stays at its natural place, one third of the way
    across, to the left of the pair.
    """
    layout = _layout([("bb",), ("aa", "bb"), ("bb", "aa"), ("cc", "bb")], width=66)
    span = 66 * 2 - 2 * GRAPH_PAD_DOTS
    assert layout.pos["aa"][0] == layout.pos["bb"][0]
    assert layout.pos["cc"][0] == GRAPH_PAD_DOTS + span // 3
    assert layout.pos["cc"][0] < layout.pos["aa"][0]


def test_a_cycle_keeps_the_direction_of_the_stronger_walk() -> None:
    """Where the walks make a cycle, the weaker walk gets the edge that goes back."""
    layout = _layout([("aa", "bb", "cc"), ("cc", "aa")])
    x = {node: layout.pos[node][0] for node in ("aa", "bb", "cc")}
    assert x["aa"] < x["bb"] < x["cc"]  # the strong walk still goes from left to right


def test_only_the_endpoints_are_in_the_end_columns() -> None:
    """A relay never shares the column of the origin or of our node.

    ``cc`` closes a cycle here, so all its edges point back. It is still one column before
    our node, not in the column of our marker.
    """
    layout = _layout([("aa", "bb", "cc", "aa", "dd")])
    xs = {node: x for node, (x, _y) in layout.pos.items()}
    relays = [x for node, x in xs.items() if node not in (SRC_NODE, DST_NODE)]
    assert xs[SRC_NODE] < min(relays) and max(relays) < xs[DST_NODE]


def test_the_same_graph_is_laid_out_one_time() -> None:
    """A second layout of the same graph comes from the cache, also at another width."""
    paths = [("aa", "bb"), ("cc", "bb"), ("dd",)]
    first = _layout(paths)
    before = seated.cache_info().hits
    again = _layout(paths)
    wider = _layout(paths, width=100)
    assert seated.cache_info().hits == before + 2  # the width is not a part of the search
    assert again == first
    assert wider.lane == first.lane and wider.rows == first.rows


def test_a_column_with_too_many_placements_is_refused() -> None:
    """The exact row program does not list the placements of a very tall column."""
    walks = _walks([()] * 1 + [(f"n{i}",) for i in range(3)])
    net, _found = ordered(walks, tuple(range(len(walks), 0, -1)))
    column = max(net.cols, key=len)
    assert row_states(net, column, 6) is not None  # a small column on a few rows is listed
    assert len(row_states(net, column, 6) or []) <= STATE_CAP
    assert row_states(net, column, 40) is None  # the same column on forty rows is too many


def _random_fan(seed: int, routes: int, pool: int, longest: int) -> list[tuple[str, ...]]:
    rng = random.Random(seed)
    ids = [f"r{i:02d}" for i in range(pool)]
    paths: list[tuple[str, ...]] = []
    while len(paths) < routes:
        path = tuple(rng.sample(ids, rng.randint(1, longest)))
        if path not in paths:
            paths.append(path)
    return paths


@pytest.mark.parametrize("max_rows", [8, 14, 22])
def test_a_large_graph_uses_the_sweeps_and_keeps_its_order(max_rows: int) -> None:
    """A graph past the exact limits still gets a seat for each marker and track point.

    Twenty walks over a small pool of relays make columns that are far too tall for the
    exact steps. The layout must return, stay inside the budget, and keep the order that
    the order search chose in each column.
    """
    paths = _random_fan(3, routes=20, pool=16, longest=5)
    walks = _walks(paths)
    ranks = tuple(range(len(walks), 0, -1))
    layout = layout_graph(walks, ranks, 100, min_rows=5, max_rows=max_rows)
    assert layout.rows <= max_rows
    assert set(layout.pos) == {node for walk in walks for node in walk}
    for _x, y in layout.pos.values():
        assert 0 <= y < layout.rows * 4
    # The row sweeps never change the order of a column.
    net, found = ordered(walks, ranks)
    order = found[0][1]
    lanes = max(len(column) for column in net.cols)
    lane = sweep_rows(net, order, lanes, tight=False)
    for column in order:
        rows = [lane[item] for item in column]
        assert rows == sorted(rows)
        # Two items are on one lane only where the two are track points that can join.
        can = joins(net, column)
        assert all(a < b or can[at + 1] for at, (a, b) in enumerate(pairwise(rows)))


#: A fan with the shape of a real graph from the node page. Three walks leave the origin
#: through ``hub`` and ``mid``, and ``alt`` is a second way from ``hub`` to ``low``.
_REAL_FAN = [
    ("hub", "mid", "gate"),
    ("hub", "mid", "side", "gate"),
    ("far", "near", "hub", "mid", "low"),
    ("hub", "alt", "low"),
    ("spur", "hub", "mid", "low"),
    ("hub", "mid", "low"),
    ("hub", "wide", "gate"),
]

#: A fan in which three long lines leave the origin: to our node, to ``hub``, and to ``cc``.
_JOIN_FAN = [(), ("hub",), ("aa", "hub"), ("bb", "hub"), ("cc",)]

#: A fan with the shape of a real graph from the node page. Its fullest column holds the
#: relays ``ii`` and ``ff`` and three long lines, and the lines from ``bb`` and from ``hh``
#: both go on to ``hub``.
_TALL_FAN = [
    ("aa", "bb", "hub", "gate"),
    ("aa", "cc", "dd", "gate"),
    ("ee", "cc", "ff", "hub", "gg"),
    ("aa", "hh", "hub", "gg"),
    ("cc", "ii", "hub", "gg", "gate"),
    ("cc", "dd", "gate"),
    ("cc", "dd", "gg"),
]

#: A fan of three lanes, also from a real graph. Two long lines leave ``hub``, so joins
#: permit two lanes, but only if the strongest walk steps off its level line.
_SMALL_FAN = [
    ("hub", "gate"),
    ("hub", "aa", "gate"),
    ("hub", "bb"),
    ("hub", "bb", "gate"),
    ("hub", "gate", "bb"),
]

#: A fan that fits on three lanes only if its strongest walk goes up and comes back down.
_BUMP_FAN = [
    ("aa", "bb", "gate"),
    ("cc", "dd", "gate"),
    ("ee", "aa", "bb", "ff"),
    ("gate",),
    ("gate", "ff"),
]

#: A fan with the shape of a real graph from the node page. Three lines leave ``hub``: to
#: ``aa`` on the strongest walk, to ``ee``, and a long line to ``cc``. ``aa`` can be in the
#: column next to ``hub``, or in the column of ``cc``.
_STEP_FAN = [
    ("hub", "aa", "bb", "gate"),
    ("hub", "cc", "dd", "gate"),
    ("hub", "ee", "ff", "gg", "side"),
    ("hub", "cc", "gate"),
    ("hub", "cc", "dd", "side"),
]

#: A fan with the shape of a real graph from the node page. Three lines leave ``hub``: to
#: ``ee``, and two long lines, to ``aa`` and to ``bb``.
_LATE_FAN = [
    ("hub", "aa", "bb", "gate"),
    ("hub", "aa", "cc", "dd", "gate"),
    ("hub", "ee", "ff", "gg", "hh", "side"),
    ("hub", "aa", "bb", "side"),
    ("hub", "bb", "side"),
]

#: A fan with the shape of a real graph from the node page. Four lines arrive at ``gate``:
#: from ``cc``, from ``hub`` on the strongest walk, from ``aa``, and from ``ee``. ``aa`` can
#: be in the column next to ``gate``, or one column nearer to ``hub``.
_MERGE_FAN = [
    ("hub", "gate"),
    ("hub", "aa", "gate"),
    ("hub", "bb", "cc"),
    ("dd", "ee", "gate"),
    ("hub", "cc"),
    ("hub", "cc", "gate"),
]

#: A fan with the shape of a real graph from the node page. Four lines arrive at ``gate``
#: here too. Two of them come from ``bb`` and from ``gg``, which are next to each other in
#: the column before ``gate``, and each of the two has a free column on its other side.
_PAIR_FAN = [
    ("hub", "aa", "gate"),
    ("hub", "bb", "gate"),
    ("hub", "aa", "cc", "dd"),
    ("ee", "ff", "cc", "gate"),
    ("hub", "aa", "dd"),
    ("hub", "gg", "gate"),
]

#: A fan with the shape of a real graph from the node page. Four lines leave ``hub``: to
#: ``aa``, to ``bb``, to ``dd``, and a long line to ``cc``. The three relays are between
#: ``hub`` and ``gate``, and those two are two columns apart, so no relay has a free column.
_WIDE_FAN = [
    ("hub", "aa", "gate"),
    ("hub", "bb", "gate"),
    ("hub", "cc"),
    ("hub", "dd", "gate"),
    ("hub", "dd", "cc"),
]

#: A fan with the shape of a real graph from the node page. Four lines arrive at ``gate``,
#: and each way to make two of them one line costs a graph lane.
_STAY_FAN = [
    ("hub", "gate"),
    ("hub", "aa", "gate"),
    ("bb", "cc", "dd", "ee", "gate"),
    ("ff", "hub", "gg"),
    ("hub", "hh", "gate"),
    ("hub", "gg"),
    ("hub", "gg", "gate"),
]


def _seat_at_price(paths, price: float, monkeypatch, max_rows: int = 40):  # noqa: ANN001, ANN202
    """The seat of ``paths`` with ``price`` as the price of the height (0 is no price)."""
    walks = _walks(paths)
    monkeypatch.setattr(pathlayout, "_W_LANE", price)
    ordered.cache_clear()
    seated.cache_clear()
    seat = seated(walks, tuple(range(len(walks), 0, -1)), max_rows, LANE_PITCH_ROWS)
    monkeypatch.undo()
    ordered.cache_clear()
    seated.cache_clear()
    return seat


def test_a_node_slides_to_spread_the_markers_over_the_columns() -> None:
    """Two columns share four relays two and two, not three and one.

    ``aa`` and ``bb`` are each the only relay of a walk, so each can be in the column of
    ``cc`` or in the column of ``dd``. The fullest column is equally full each way. The
    layout then puts one of them in each column, so no column stacks three markers.
    """
    layout = _layout([("aa",), ("bb",), ("cc", "dd")])
    columns: dict[int, list[str]] = {}
    for node in ("aa", "bb", "cc", "dd"):
        columns.setdefault(layout.pos[node][0], []).append(node)
    assert sorted(len(nodes) for nodes in columns.values()) == [2, 2]
    assert layout.pos["aa"][0] != layout.pos["bb"][0]


def test_a_relay_takes_the_column_and_the_lane_that_make_its_path_level() -> None:
    """A second way between two relays sits in the free column, level with its next relay.

    ``alt`` can be in the column of ``mid`` or in the column of ``low``. In the column of
    ``mid`` it is level with ``low``, so the walk through it has one bend less, and the
    graph needs three lanes.
    """
    layout = _layout(_REAL_FAN, width=137, max_rows=22)
    assert layout.pos["alt"][0] == layout.pos["mid"][0]
    assert layout.pos["alt"][1] == layout.pos["low"][1]
    assert len(set(layout.lane.values())) == 3
    assert layout.rows == 2 * LANE_PITCH_ROWS + 4
    assert layout.crossings == 0


def test_two_lines_from_one_node_join_and_a_third_line_keeps_its_place() -> None:
    """Two long lines that leave the origin share one track point, and a third does not.

    A lane for each line needs five lanes in the column of ``aa`` and ``bb``. With a join,
    the direct line and the line to ``hub`` are one line as far as that column. The line
    to ``cc`` can join them too, but a place that divides into three lines is hard to
    read. Thus that line keeps a place of its own, and the graph needs four lanes.
    """
    layout = _layout(_JOIN_FAN, width=100, max_rows=22)
    direct = layout.vias[frozenset((SRC_NODE, DST_NODE))]
    (to_hub,) = layout.vias[frozenset((SRC_NODE, "hub"))]
    (to_cc,) = layout.vias[frozenset((SRC_NODE, "cc"))]
    assert direct[0] == to_hub  # one place, in the column next to the origin
    assert to_cc != to_hub
    assert to_hub[0] == to_cc[0] == layout.pos["aa"][0]
    assert layout.rows == 3 * LANE_PITCH_ROWS + 4
    assert layout.crossings == 0


def test_a_tall_graph_joins_two_lines_to_lose_a_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two long lines that arrive at one relay share a place, and the graph loses a lane.

    The fullest column has five items, and the graph takes five lanes when the height has
    no price. The lines from ``bb`` and from ``hh`` both go on to ``hub``, so the layout
    joins them instead. The graph then needs four lanes, the strongest walk steps one
    lane, one time, and no line crosses that did not cross before.
    """
    roomy = _seat_at_price(_TALL_FAN, 0, monkeypatch)
    assert roomy.lanes == 5
    layout = _layout(_TALL_FAN, width=137, max_rows=22)
    assert layout.vias[frozenset(("bb", "hub"))] == layout.vias[frozenset(("hh", "hub"))]
    assert layout.rows == 3 * LANE_PITCH_ROWS + 4
    best = [layout.lane[node] for node in (SRC_NODE, "aa", "bb", "hub", "gate", DST_NODE)]
    assert sum(abs(b - a) for a, b in pairwise(best)) == 1
    assert layout.crossings == roomy.crossings


def test_a_graph_of_three_lanes_keeps_its_strongest_path_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A short graph does not bend its strongest walk to lose a lane.

    Joins permit two lanes here, as a very high price of the height shows. But a lane is
    worth less in a short graph than in a tall graph, so this graph keeps its three lanes
    and its level walk.
    """
    assert _seat_at_price(_SMALL_FAN, 1000, monkeypatch).lanes == 2
    layout = _layout(_SMALL_FAN, width=137, max_rows=22)
    assert len(set(layout.lane.values())) == 3
    assert len({layout.pos[node][1] for node in (SRC_NODE, "hub", "gate", DST_NODE)}) == 1


def test_the_strongest_path_never_turns_back_to_lose_a_lane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A graph keeps a lane when its strongest walk must go up and come back down without it.

    This fan fits on three lanes only with such a detour. Thus it keeps four lanes and a
    level walk, however high the price of the height is.
    """
    for price in (2, 1000):
        seat = _seat_at_price(_BUMP_FAN, price, monkeypatch)
        assert seat.lanes == 4
        assert bends(seat.net, list(seat.lane)) == 0


def test_a_lane_never_costs_a_crossing_or_a_path_that_turns_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The price of the height removes lanes, and it adds no crossing and no detour."""
    fewer = 0
    for seed in range(60):
        paths = _random_fan(seed, routes=5, pool=7, longest=4)
        roomy = _seat_at_price(paths, 0, monkeypatch)
        lean = _seat_at_price(paths, pathlayout._W_LANE, monkeypatch)
        assert lean.lanes <= roomy.lanes
        assert lean.crossings == roomy.crossings
        if lean.lanes < roomy.lanes:
            fewer += 1
            assert not turns(lean.net, list(lean.lane))
    assert fewer  # some fans do lose a lane, so the test examined some


def _no_slide(net, found, *_rest):  # noqa: ANN001, ANN002, ANN202
    """A stand-in for the slides that keeps each marker in its column."""
    return net, found


def _node_columns(seat) -> dict[str, int]:  # noqa: ANN001
    """The column of each node of a seated graph."""
    return {node: seat.net.col_of[item] for item, node in seat.net.nodes.items()}


def test_a_relay_slides_along_its_own_line_and_a_fork_of_three_goes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A relay moves one column along its own line, and its neighbour has one fork less.

    In the column next to ``hub``, ``aa`` makes ``hub`` send two lines to the same side.
    In the column of ``cc``, the lines to ``aa`` and to ``cc`` are one line as far as the
    column next to ``hub``, and they divide there. The slide adds no crossing and no lane.
    """
    monkeypatch.setattr(pathlayout, "_slid", _no_slide)
    before = _seat_at_price(_STEP_FAN, pathlayout._W_LANE, monkeypatch)
    assert fans(before.net, list(before.lane)) == 1
    layout = _layout(_STEP_FAN, width=137, max_rows=22)
    assert layout.pos["aa"][0] == layout.pos["cc"][0]
    assert layout.vias[frozenset(("hub", "aa"))] == layout.vias[frozenset(("hub", "cc"))]
    after = _seat_at_price(_STEP_FAN, pathlayout._W_LANE, monkeypatch)
    assert fans(after.net, list(after.lane)) == 0
    assert after.crossings == before.crossings
    assert after.lanes == before.lanes


def test_a_slide_never_costs_a_crossing_or_a_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    """The slides tidy the columns, and they add no crossing and no lane."""
    slid = 0
    for seed in range(60):
        paths = _random_fan(seed, routes=5, pool=7, longest=4)
        monkeypatch.setattr(pathlayout, "_slid", _no_slide)
        before = _seat_at_price(paths, pathlayout._W_LANE, monkeypatch)
        after = _seat_at_price(paths, pathlayout._W_LANE, monkeypatch)
        assert after.crossings <= before.crossings
        assert after.lanes <= before.lanes
        slid += _node_columns(after) != _node_columns(before)
    assert slid  # some fans do slide a relay, so the test examined some


def test_a_relay_does_not_send_two_lines_to_the_same_side(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three lines leave a relay as two: the two long lines join, and they divide later.

    ``hub`` has a line to ``ee`` and two long lines, to ``aa`` and to ``bb``. With no
    price for a crowded line, the lines to ``ee`` and to ``bb`` both leave ``hub`` upward,
    and they share their first cells. With the price, the line to ``bb`` stays on the line
    to ``aa`` as far as the next column, and it leaves that line there. The graph does not
    get taller.
    """
    monkeypatch.setattr(pathlayout, "_W_FAN", 0)
    free = _seat_at_price(_LATE_FAN, pathlayout._W_LANE, monkeypatch)
    assert fans(free.net, list(free.lane)) == 1
    layout = _layout(_LATE_FAN, width=137, max_rows=22)
    assert layout.vias[frozenset(("hub", "bb"))][0] == layout.vias[frozenset(("hub", "aa"))][0]
    seat = _seat_at_price(_LATE_FAN, pathlayout._W_LANE, monkeypatch)
    assert fans(seat.net, list(seat.lane)) == 0
    assert seat.lanes == free.lanes


def _wide_and_narrow(paths, monkeypatch):  # noqa: ANN001, ANN202
    """Two seats of ``paths``: with its fans of four as the slides leave them, and the real seat."""
    monkeypatch.setattr(pathlayout, "_narrowed", _no_slide)
    before = _seat_at_price(paths, pathlayout._W_LANE, monkeypatch)
    return before, _seat_at_price(paths, pathlayout._W_LANE, monkeypatch)


def test_a_fan_of_four_loses_a_line_when_a_relay_moves_one_column(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A line of a fan of four joins the strongest walk one column before the relay.

    Four lines arrive at ``gate``. ``aa`` moves one column nearer to ``hub``, so its line
    to ``gate`` gets a track point next to ``gate``. That track point shares the place of
    the strongest walk, and three lines arrive at ``gate``. The graph gets no crossing, no
    lane, and no column, and the strongest walk stays level.
    """
    before, after = _wide_and_narrow(_MERGE_FAN, monkeypatch)
    ((item, side, _ends, extra),) = wide_fans(before.net, list(before.lane))
    assert (before.net.nodes[item], side, extra) == ("gate", -1, 1)
    assert wide(after.net, list(after.lane)) == 0
    assert _node_columns(after)["aa"] == _node_columns(before)["aa"] - 1
    assert {n: c for n, c in _node_columns(after).items() if n != "aa"} == {
        n: c for n, c in _node_columns(before).items() if n != "aa"
    }
    layout = _layout(_MERGE_FAN, width=137, max_rows=22)
    assert layout.vias[frozenset(("aa", "gate"))][-1] == layout.vias[frozenset(("hub", "gate"))][-1]
    assert (after.crossings, after.lanes) == (before.crossings, before.lanes)
    assert bends(after.net, list(after.lane)) == bends(before.net, list(before.lane)) == 0


def test_two_lines_of_a_fan_of_four_join_before_the_relay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two relays move one column, and their two lines arrive at the next relay as one line.

    ``bb`` and ``gg`` are next to each other in the column before ``gate``. Each moves one
    column nearer to ``hub``. The two lines to ``gate`` then share a track point next to
    ``gate``, and three lines arrive there.
    """
    before, after = _wide_and_narrow(_PAIR_FAN, monkeypatch)
    assert wide(before.net, list(before.lane)) == 1
    assert wide(after.net, list(after.lane)) == 0
    for node in ("bb", "gg"):
        assert _node_columns(after)[node] == _node_columns(before)[node] - 1
    layout = _layout(_PAIR_FAN, width=137, max_rows=22)
    assert layout.vias[frozenset(("bb", "gate"))] == layout.vias[frozenset(("gg", "gate"))]
    assert (after.crossings, after.lanes) == (before.crossings, before.lanes)
    assert after.net.last == before.net.last


def test_a_graph_gets_a_column_when_a_fan_of_four_has_no_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two relays push ``gate`` one column along, and two lines of the fan become one.

    No relay of the fan has a free column, so the graph gets one more column. ``aa`` and
    ``dd`` move into it. Their lines from ``hub`` then share a track point next to ``hub``,
    and they divide one column later. The graph gets no crossing and no lane.
    """
    before, after = _wide_and_narrow(_WIDE_FAN, monkeypatch)
    assert wide(before.net, list(before.lane)) == 1
    assert wide(after.net, list(after.lane)) == 0
    assert after.net.last == before.net.last + 1
    was, now = _node_columns(before), _node_columns(after)
    assert {node: now[node] - was[node] for node in was if now[node] != was[node]} == {
        "aa": 1,
        "dd": 1,
        "gate": 1,
        "cc": 1,
        DST_NODE: 1,
    }
    layout = _layout(_WIDE_FAN, width=137, max_rows=22)
    assert layout.vias[frozenset(("hub", "aa"))] == layout.vias[frozenset(("hub", "dd"))]
    xs = sorted({x for x, _y in layout.pos.values()})
    assert len(xs) == after.net.last + 1
    assert (after.crossings, after.lanes) == (before.crossings, before.lanes)


def test_a_fan_of_four_stays_when_each_plan_costs_a_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fan that no plan makes narrower inside the height of the graph keeps its columns."""
    before, after = _wide_and_narrow(_STAY_FAN, monkeypatch)
    assert wide(before.net, list(before.lane)) == wide(after.net, list(after.lane)) == 1
    assert _node_columns(after) == _node_columns(before)
    assert after.lane == before.lane


def test_a_narrower_fan_never_costs_a_crossing_a_lane_or_a_bend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The step that makes a fan of four narrower changes a graph only for the better."""
    narrowed = 0
    for seed in range(60):
        paths = _random_fan(seed, routes=7, pool=7, longest=3)
        before, after = _wide_and_narrow(paths, monkeypatch)
        if _node_columns(after) == _node_columns(before):
            assert after.lane == before.lane
            continue
        narrowed += 1
        assert wide(after.net, list(after.lane)) < wide(before.net, list(before.lane))
        assert after.crossings <= before.crossings
        assert after.lanes <= before.lanes
        assert bends(after.net, list(after.lane)) <= bends(before.net, list(before.lane))
    assert narrowed  # some fans do get narrower, so the test examined some


def test_the_origin_and_our_node_have_no_wide_fan() -> None:
    """Each path starts at the origin and ends at our node, so their lines are not a fan."""
    walks = _walks(_JOIN_FAN)
    seat = seated(walks, tuple(range(len(walks), 0, -1)), 40, LANE_PITCH_ROWS)
    (origin,) = (item for item, node in seat.net.nodes.items() if node == SRC_NODE)
    assert len({seat.lane[end] for end in seat.net.right[origin]}) >= 4
    assert wide_fans(seat.net, list(seat.lane)) == []


@pytest.mark.parametrize("paths", [_PAIR_FAN, _TALL_FAN, _WIDE_FAN])
def test_a_new_column_keeps_the_crossings_of_each_order(paths) -> None:  # noqa: ANN001
    """A graph that gets a column keeps its orders, and the new column holds track points."""
    walks = _walks(paths)
    nodes = list(dict.fromkeys(node for walk in walks for node in walk))
    rep = pathlayout.merge_bidir_pairs(nodes, {pair for walk in walks for pair in pairwise(walk)})
    build = partial(pathlayout._Net, nodes, walks, 0, rep=rep)
    net, found = ordered(walks, tuple(range(len(walks), 0, -1)))
    col = {node: net.col_of[item] for item, node in net.nodes.items()}
    for cut in range(1, net.last + 1):
        wider, orders, wider_col, last = widened((net, list(found), col, net.last), cut, build)
        assert last == net.last + 1
        assert wider_col == {node: at + (at >= cut) for node, at in col.items()}
        assert not any(item in wider.nodes for item in wider.cols[cut])
        assert len(wider.cols[cut]) == len(net.segs[cut - 1])
        assert [count for count, _order in orders] == [count for count, _order in found]
        assert all(crossings(wider, order) == count for count, order in orders)


@pytest.mark.parametrize(
    ("lane", "ends", "crowded"),
    [
        (1, [0, 2], 0),  # two lines
        (1, [0, 1, 2], 0),  # one line up, one level, and one down
        (1, [1, 2, 3], 1),  # two lines down
        (1, [2, 3, 4], 1),  # three lines down: the nearest line counts as the level line
        (2, [0, 1, 3, 4], 2),  # two lines up and two lines down
        (1, [2, 2, 3], 0),  # two lines that end in one place are one line
    ],
)
def test_a_line_is_crowded_when_it_leaves_on_the_side_of_another_line(
    lane: int, ends: list[int], crowded: int
) -> None:
    """A relay has one free direction up, one level, and one down."""
    assert fan(lane, ends) == crowded


def test_a_column_pays_for_empty_space_and_for_a_third_line_in_one_place() -> None:
    """The price of a placement grows with its empty lanes, and with a crowded place."""
    space, crowd = pathlayout._W_SPACE, pathlayout._W_FAN
    assert priced([((0, 1, 2), 0.0)], False) == [((0, 1, 2), 0.0)]
    assert priced([((0, 2), 0.0)], False) == [((0, 2), space)]
    assert priced([((0, 3), 0.0)], False) == [((0, 3), 4 * space)]
    assert priced([((0, 3), 0.0)], True) == [((0, 3), 0.0)]  # not in the tight form
    assert priced([((1, 1), 0.0)], False) == [((1, 1), 0.0)]  # a join of two lines
    assert priced([((1, 1, 1), 0.0)], False) == [((1, 1, 1), crowd)]


def _shared_places(seat) -> list[list[int]]:  # noqa: ANN001
    """The groups of items of one column that are on one lane."""
    shared = []
    for column in seat.net.cols:
        by_lane: dict[int, list[int]] = {}
        for item in column:
            by_lane.setdefault(seat.lane[item], []).append(item)
        shared += [items for items in by_lane.values() if len(items) > 1]
    return shared


def test_only_track_points_with_a_common_node_share_a_place() -> None:
    """With label rows between the lanes, a shared place is always a join.

    Each group of items on one lane of one column must be track points, and their edges
    must all leave one node in the column before or all arrive at one node in the next
    column. A marker never shares a place.
    """
    groups = 0
    for seed in range(40):
        walks = _walks(_random_fan(seed, routes=5, pool=7, longest=4))
        seat = seated(walks, tuple(range(len(walks), 0, -1)), 22, LANE_PITCH_ROWS)
        assert seat.gap > 1  # the form with label rows
        for items in _shared_places(seat):
            groups += 1
            assert all(item not in seat.net.nodes for item in items)
            assert frozenset.intersection(*(seat.net.bonds[item] for item in items))
    assert groups  # the fans do have joins, so the test examined some


def test_a_short_budget_keeps_its_label_rows_when_joins_let_each_column_fit() -> None:
    """Five items in one column, on a budget of three lanes, still get label rows.

    The three long lines from the origin join in the column of ``aa`` and ``bb``. Thus
    the column fits on three lanes that are two text rows apart, and the direct line (the
    strongest path) stays level.
    """
    layout = _layout(_JOIN_FAN, width=76, max_rows=9)
    rows = sorted({_text_row(y) for _x, y in layout.pos.values()})
    assert [b - a for a, b in pairwise(rows)] == [2, 2]
    direct = layout.vias[frozenset((SRC_NODE, DST_NODE))]
    level = {layout.pos[SRC_NODE][1], layout.pos[DST_NODE][1], *(y for _x, y in direct)}
    assert len(level) == 1


def test_a_short_budget_goes_tight_before_it_bends_the_strongest_path() -> None:
    """Joins that fit a column but bend the strongest path are refused.

    On three lanes, this fan fits only if the walk through ``aa`` and ``bb`` goes up and
    comes back down. With no limit on the lanes, that walk is level. Thus the layout uses
    the tight form, where the markers are on text rows directly, and the walk stays level.
    """
    walks = _walks(_BUMP_FAN)
    seat = seated(walks, (5, 4, 3, 2, 1), 9, LANE_PITCH_ROWS)
    assert seat.gap == 1  # the tight form
    layout = _layout(_BUMP_FAN, width=76, max_rows=9)
    best = (SRC_NODE, "aa", "bb", "gate", DST_NODE)
    assert len({layout.pos[node][1] for node in best}) == 1


@pytest.mark.parametrize("max_rows", [8, 9, 10, 12])
def test_label_rows_on_a_short_budget_never_cost_the_strongest_path_a_bend(max_rows: int) -> None:
    """A short budget with label rows bends the strongest path no more than a tall budget."""
    kept = 0
    for seed in range(40):
        walks = _walks(_random_fan(seed, routes=5, pool=7, longest=4))
        ranks = tuple(range(len(walks), 0, -1))
        short = seated(walks, ranks, max_rows, LANE_PITCH_ROWS)
        tall = seated(walks, ranks, 40, LANE_PITCH_ROWS)
        if short.gap == 1:
            continue  # the tight form
        kept += 1
        assert bends(short.net, list(short.lane)) <= bends(tall.net, list(tall.lane))
    assert kept  # some fans do keep their label rows at this budget


def test_the_limits_leave_an_ordinary_graph_exact() -> None:
    """A fan of the size that the node page draws stays inside each exact limit."""
    paths = [("aa", "bb", "cc"), ("dd", "bb", "ee"), ("aa", "ff"), ("gg", "cc"), ("hh",)]
    walks = _walks(paths)
    net, found = ordered(walks, tuple(range(len(walks), 0, -1)))
    lanes = max(len(column) for column in net.cols)
    work = pathlayout._row_work(net, found[0][1], lanes, False)
    assert work is not None and work <= pathlayout._ROW_WORK
    assert sum(len(column) ** 2 for column in net.cols) * pathlayout._KEEP <= pathlayout._ORDER_WORK
