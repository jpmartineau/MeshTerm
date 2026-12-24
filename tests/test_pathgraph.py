# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the shared route-graph widget.

The widget is the braille renderer for routes that diverge and converge.
"""

from __future__ import annotations

import re

from meshterm.ui.pathgraph import (
    _OCCURRENCE_SEP,
    DST_NODE,
    SRC_NODE,
    PathLayer,
    _base_node,
    _coalesce_prefixes,
    _route,
    _split_revisits,
    render_path_graph,
    revisited_hops,
)
from meshterm.ui.pathgraph import (
    _OFF_ROUTE as OFF_ROUTE,
)
from meshterm.ui.pathlayout import LANE_PITCH_ROWS

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

WHITE = (255, 255, 255)
GREEN = (74, 222, 128)
YELLOW = (250, 204, 21)
GREY = (120, 120, 120)


def _glyph(node: str) -> tuple[str, str]:
    # The marker colours are deliberately not in the palette. Thus a colour assertion about
    # edges can never match the escape sequence of a marker by accident.
    if node in (SRC_NODE, DST_NODE):
        return ("★", "#123456")
    return ("●", "#654321")


def _render(layers, label_of=None):  # noqa: ANN001
    return render_path_graph(
        layers,
        60,
        glyph_of=_glyph,
        label_of=label_of or (lambda node: "you" if node in (SRC_NODE, DST_NODE) else node[:2]),
        label_rgb_of=lambda _node: WHITE,
    )


def _sgr(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"38;2;{r};{g};{b}m"


def test_no_layers_render_nothing() -> None:
    """If there is nothing to draw, the renderer returns no rows, not a blank canvas."""
    assert (
        render_path_graph(
            [], 60, glyph_of=_glyph, label_of=lambda n: None, label_rgb_of=lambda n: WHITE
        )
        == []
    )


def test_identical_paths_collapse_to_the_top_layer() -> None:
    """The same route in two layers draws one time, in the colour of the higher priority."""
    layers = [
        PathLayer(("aa", "bb"), YELLOW, 2),
        PathLayer(("aa", "bb"), WHITE, 4),
    ]
    joined = "\n".join(_render(layers))
    assert _sgr(WHITE) in joined
    assert _sgr(YELLOW) not in joined


def test_emphasis_moves_the_highlight_not_the_layout() -> None:
    """Emphasis moves the highlight, never the layout.

    Emphasis changes the colours of the drawn fan on a fixed geometry. The layout is the
    same and only the colours differ. Thus a caller can light another route and the layout
    does not change.
    """

    # A fan of two routes. The priority is fixed, with route 0 the strongest. Only the
    # emphasis is different between the two renders. If emphasis changed the geometry (as a
    # higher priority does), route 1 would become the level line when it becomes the
    # highlight, and the markers would move.
    def fan(emph: int):
        return [
            PathLayer(("aa",), WHITE if emph == 0 else GREY, 2, emphasis=1 if emph == 0 else 0),
            PathLayer(("bb",), WHITE if emph == 1 else GREY, 1, emphasis=1 if emph == 1 else 0),
        ]

    lit_best = _render(fan(0))
    lit_alt = _render(fan(1))
    # The geometry is the same. If you remove the colour, the two renders are the same picture.
    assert _ANSI.sub("", "\n".join(lit_best)) == _ANSI.sub("", "\n".join(lit_alt))
    # But the colouring changed: each render still lights one route white, and the renders
    # are different.
    assert _sgr(WHITE) in "\n".join(lit_best) and _sgr(WHITE) in "\n".join(lit_alt)
    assert lit_best != lit_alt


def test_bidir_clusters_finds_knots_not_pairs() -> None:
    """Bidirectional clustering finds knots, not pairs.

    Three or more nodes that are each bidirectional with the others are a cluster to
    contract. A tidy two-way pair is not a cluster, and a lone node is not a cluster.
    """
    from meshterm.ui.pathgraph import bidir_clusters

    # A single two-way pair draws correctly by itself. It is not a cluster.
    pair = [(SRC_NODE, "aa", "bb", DST_NODE), (SRC_NODE, "bb", "aa", DST_NODE)]
    assert bidir_clusters(pair) == []
    # aa<->bb and bb<->cc in both directions make {aa, bb, cc} one strongly connected knot.
    knot = [(SRC_NODE, "aa", "bb", "cc", DST_NODE), (SRC_NODE, "cc", "bb", "aa", DST_NODE)]
    groups = bidir_clusters(knot)
    assert len(groups) == 1 and set(groups[0]) == {"aa", "bb", "cc"}
    # An endpoint is never a member of a cluster.
    assert SRC_NODE not in groups[0] and DST_NODE not in groups[0]


def test_emphasis_wins_a_shared_edge_over_a_higher_priority_route() -> None:
    """On a shared edge, emphasis beats a route with a higher priority.

    A highlighted alternative paints its whole run, with the edge that it shares. It does
    not stop at the edge where the stronger route would own the colour.
    """
    # Both routes leave SRC through the same first relay (aa), so they share the SRC-aa edge.
    # The stronger route (priority 2, grey) would win that shared edge by priority. But the
    # emphasised alternative (priority 1, white) must win it by draw rank, so that its
    # highlight has no break.
    layers = [
        PathLayer(("aa", "bb"), GREY, 2),
        PathLayer(("aa", "cc"), WHITE, 1, emphasis=1),
    ]
    joined = "\n".join(_render(layers))
    assert _sgr(WHITE) in joined  # the emphasised route drew, with the shared edge


def test_distinct_layers_draw_in_their_own_colours() -> None:
    """Three different routes keep their three edge colours on one canvas."""
    layers = [
        PathLayer(("aa", "bb"), YELLOW, 2),
        PathLayer(("cc",), GREEN, 3),
        PathLayer(("dd", "ee", "ff"), WHITE, 4),
    ]
    joined = "\n".join(_render(layers))
    for rgb in (YELLOW, GREEN, WHITE):
        assert _sgr(rgb) in joined


def test_labels_follow_the_callback_only_self_named() -> None:
    """A ``None`` label leaves the marker bare. A caller uses this for a relay with no name."""
    layers = [PathLayer(("ab", "cd"), WHITE, 4)]
    lines = _render(
        layers,
        label_of=lambda node: "Base" if node in (SRC_NODE, DST_NODE) else None,
    )
    plain = _ANSI.sub("", "\n".join(lines))
    assert "Base" in plain
    assert "ab" not in plain and "cd" not in plain


def test_endpoint_labels_may_leave_the_marker_row() -> None:
    """An endpoint label is placed like a relay label.

    A long name stays whole, also when it is not on the centre row.
    """
    layers = [PathLayer(tuple(f"{i:02x}" for i in range(6)), WHITE, 4)]
    lines = _render(
        layers,
        label_of=lambda node: "VeryLongStationName" if node in (SRC_NODE, DST_NODE) else None,
    )
    plain = _ANSI.sub("", "\n".join(lines))
    # The name fits the canvas of 60 cells, so it stays whole. No fixed label budget cuts it.
    assert "VeryLongStationName" in plain
    assert "…" not in plain


def test_revisited_hops_names_only_within_path_repeats() -> None:
    """The detector reports a hop that one path touches two times.

    The hops are in the order of first appearance.
    """
    assert revisited_hops(("7f", "c1", "8e", "da", "ee", "c1", "27")) == ("c1",)
    assert revisited_hops(("aa", "bb", "aa", "cc", "bb")) == ("aa", "bb")
    assert revisited_hops(("aa", "bb", "cc")) == ()
    assert revisited_hops(()) == ()


def test_a_folded_revisit_draws_its_loop_with_one_marker_for_each_hop() -> None:
    """A folded revisit makes a cycle, and the graph still seats each hop one time.

    ``c1`` two times closes a loop over ``8e``/``da``/``ee``. With no split, the layout
    turns one edge of the loop around, so each hop keeps one marker in a column of its own
    kind (no pile of markers in one place). The picture cannot show the order of the walk
    there, and that is why the flag exists.
    """
    hops = ("7f", "c1", "8e", "da", "ee", "c1", "27")
    plain = _ANSI.sub("", "\n".join(_render([PathLayer(hops, WHITE, 3)])))
    for hop in set(hops):
        assert plain.count(hop) == 1
    assert plain.count("●") == len(set(hops))  # six markers, and none printed over another


def test_allow_duplicate_nodes_draws_the_walk_as_one_level_line() -> None:
    """If the revisit is split, the walk has no cycle, and it draws straight across.

    Each visit has its own marker, and all the markers are on one row: a walk alone has
    nothing to go around.
    """
    hops = ("7f", "c1", "8e", "da", "ee", "c1", "27")
    lines = render_path_graph(
        [PathLayer(hops, WHITE, 3)],
        60,
        glyph_of=_glyph,
        label_of=lambda _node: None,
        label_rgb_of=lambda _node: WHITE,
        allow_duplicate_nodes=True,
    )
    (row,) = _marker_rows(lines, "●")
    assert _marker_rows(lines, "★") == [row]
    assert _ANSI.sub("", lines[row]).count("●") == len(hops)  # seven markers for seven visits


def test_allow_duplicate_nodes_spreads_a_revisited_path_evenly() -> None:
    """If the revisit is split, the same walk is an acyclic run again.

    Each hop has its own column, and the columns are evenly spaced.
    """
    hops = ("7f", "c1", "8e", "da", "ee", "c1", "27")
    layers = [PathLayer(hops, WHITE, 3)]
    plain = _ANSI.sub("", "\n".join(_render(layers)))
    split = _ANSI.sub(
        "",
        "\n".join(
            render_path_graph(
                layers,
                60,
                glyph_of=_glyph,
                label_of=lambda node: "you" if node in (SRC_NODE, DST_NODE) else node[:2],
                label_rgb_of=lambda _node: WHITE,
                allow_duplicate_nodes=True,
            )
        ),
    )
    # Both visits of c1 draw their own marker, with the same label: the node, two times.
    assert split.count("c1") == 2
    # Each other hop keeps exactly one marker. Only the real revisit split.
    for hop in ("7f", "8e", "da", "ee", "27"):
        assert split.count(hop) == 1
    # When the revisit is folded, the second marker does not exist. The pile is also so tight
    # that the label placer sometimes cannot seat the first marker. Thus the test checks for
    # at most one marker, not for exactly one.
    assert plain.count("c1") <= 1


def test_allow_duplicate_nodes_still_merges_a_relay_two_paths_share() -> None:
    """A split is only inside one path. The diverge and converge behaviour does not change.

    Two routes that use one relay are the merge for which the widget exists. The flag must
    not break this merge. ``zz`` stays one marker, and both lanes go through it.
    """
    layers = [PathLayer(("aa", "zz"), WHITE, 4), PathLayer(("bb", "zz"), GREY, 2)]
    plain = _ANSI.sub(
        "",
        "\n".join(
            render_path_graph(
                layers,
                60,
                glyph_of=_glyph,
                label_of=lambda node: node[:2],
                label_rgb_of=lambda _node: WHITE,
                allow_duplicate_nodes=True,
            )
        ),
    )
    assert plain.count("zz") == 1


def test_split_revisits_qualifies_only_the_later_visits() -> None:
    """The first visit keeps the bare id of the caller. Later visits get a private qualifier."""
    [layer] = _split_revisits([PathLayer(("aa", "bb", "aa", "bb", "aa"), WHITE, 3)])
    assert layer.hops == (
        "aa",
        "bb",
        f"aa{_OCCURRENCE_SEP}1",
        f"bb{_OCCURRENCE_SEP}1",
        f"aa{_OCCURRENCE_SEP}2",
    )
    assert layer.color == WHITE and layer.priority == 3
    # Each qualified id maps back to the node that the caller named.
    assert [_base_node(hop) for hop in layer.hops] == ["aa", "bb", "aa", "bb", "aa"]


def test_prefix_dupe_relay_folds_onto_its_only_wide_match() -> None:
    """A 1-byte hop and the wide id of the same node, in different layers, become one node."""
    layers = [
        PathLayer(("e9043958308d", "be"), WHITE, 3),
        PathLayer(("3d63c6429436", "be1d1c1dbc4b"), GREY, 2),
    ]
    out = _coalesce_prefixes(layers)
    assert out[0].hops == ("e9043958308d", "be1d1c1dbc4b")  # "be" is rewritten to the wide id
    assert out[1].hops == ("3d63c6429436", "be1d1c1dbc4b")


def test_ambiguous_prefix_relay_is_left_alone() -> None:
    """A short hop that is the prefix of two different nodes is not assigned to either node."""
    layers = [
        PathLayer(("be",), WHITE, 3),
        PathLayer(("be1d1c1dbc4b",), GREY, 2),
        PathLayer(("bedd2bff0011",), GREY, 2),
    ]
    out = _coalesce_prefixes(layers)
    assert out[0].hops == ("be",)  # it fits two nodes, so it stays a short hop


def test_a_shared_relay_draws_a_single_marker() -> None:
    """A relay that two paths go through is one vertex. It has one label, never two."""
    layers = [PathLayer(("aa", "bb"), WHITE, 3), PathLayer(("cc", "bb"), YELLOW, 2)]
    plain = _ANSI.sub("", "\n".join(_render(layers)))
    assert plain.count("bb") == 1  # the shared relay is seated one time
    assert plain.count("aa") == 1 and plain.count("cc") == 1


def _marker_rows(lines, glyph):  # noqa: ANN001, ANN202
    """The canvas rows on which a marker glyph is drawn (endpoints ``★``, relays ``●``)."""
    plain = _ANSI.sub("", "\n".join(lines)).splitlines()
    return sorted({i for i, ln in enumerate(plain) if glyph in ln})


def _shapes(node: str) -> tuple[str, str]:
    """A marker for each node that a test can find again: its own letter."""
    if node in (SRC_NODE, DST_NODE):
        return ("★", "#123456")
    return (node[0].upper(), "#654321")


def _render_shapes(layers, max_rows: int = 15):  # noqa: ANN001, ANN202
    return render_path_graph(
        layers,
        60,
        glyph_of=_shapes,
        label_of=lambda _node: None,  # markers only, so no label row interferes
        label_rgb_of=lambda _node: WHITE,
        max_rows=max_rows,
    )


def test_two_routes_draw_on_two_lanes_a_full_pitch_apart() -> None:
    """Two separate routes make two lanes, and the endpoints are on the lane of the best route.

    The route with the highest priority bends least. Here it does not bend: the origin, its
    relay, and our node share one row. The other route leaves that row and comes back.
    """
    layers = [PathLayer(("aa",), WHITE, 4), PathLayer(("bb",), GREY, 2)]
    lines = _render_shapes(layers)
    (star,) = _marker_rows(lines, "★")  # the two endpoints share one row
    (best,) = _marker_rows(lines, "A")
    (other,) = _marker_rows(lines, "B")
    assert star == best
    assert abs(other - best) == LANE_PITCH_ROWS


def test_three_routes_draw_on_three_lanes_with_equal_spacing() -> None:
    """Three separate routes make three lanes, the same distance apart."""
    layers = [
        PathLayer(("mm",), WHITE, 4),
        PathLayer(("aa",), GREY, 2),
        PathLayer(("bb",), GREY, 1),
    ]
    lines = _render_shapes(layers)
    (star,) = _marker_rows(lines, "★")
    (best,) = _marker_rows(lines, "M")
    rows = sorted([best, *_marker_rows(lines, "A"), *_marker_rows(lines, "B")])
    assert star == best  # the best route is the level line through the endpoints
    assert rows[1] - rows[0] == rows[2] - rows[1] == LANE_PITCH_ROWS


def test_a_short_canvas_still_gives_each_relay_of_a_column_its_own_row() -> None:
    """Five routes in eight rows: the lanes go on rows that are next to each other."""
    layers = [PathLayer((name,), GREY, 5 - i) for i, name in enumerate("abcde")]
    lines = _render_shapes(layers, max_rows=8)
    assert len(lines) == 8
    rows = [row for letter in "ABCDE" for row in _marker_rows(lines, letter)]
    assert len(rows) == 5 and len(set(rows)) == 5


def test_a_route_that_skips_a_relay_goes_around_its_marker() -> None:
    """A shorter route next to ``aa → bb → cc`` that skips ``bb`` goes around the marker.

    The shortcut crosses the column of ``bb`` on a row of its own. Thus the picture has a
    line in that column on a second row, and the shortcut does not look like a walk
    through ``bb``.
    """
    layers = [
        PathLayer(("aa", "bb", "cc"), GREY, 4),
        PathLayer(("aa", "cc"), GREY, 2),
    ]
    plain = [_ANSI.sub("", line) for line in _render_shapes(layers)]
    (skipped,) = [i for i, line in enumerate(plain) if "B" in line]
    column = plain[skipped].index("B")
    around = [
        i for i, line in enumerate(plain) if i != skipped and line[column : column + 1].strip()
    ]
    assert len(around) == 1  # one line passes the column of bb, on its own row


def test_every_label_shows_on_a_busy_graph() -> None:
    """Four different routes make separate lanes. Each relay label is placed, none is lost."""
    names = {
        "aa": "Alpha",
        "bb": "Bravo",
        "cc": "Charlie",
        "dd": "Delta",
        "ee": "Echo",
        "ff": "Foxtrot",
        "gg": "Golf",
    }
    layers = [
        PathLayer(("aa", "bb"), WHITE, 4),
        PathLayer(("cc", "dd"), GREY, 2),
        PathLayer(("ee", "ff"), GREY, 2),
        PathLayer(("gg",), GREY, 2),
    ]
    plain = _ANSI.sub("", "\n".join(_render(layers, label_of=lambda n: names.get(n[:2]))))
    for name in names.values():
        assert name in plain, f"{name} was dropped from the graph"


def test_edge_pinned_relay_labels_are_not_dropped() -> None:
    """A relay in a column near the edge of the canvas still shows its whole name.

    A long chain after ``cc`` puts it in the column next to the origin. It also puts the
    shared ``bb`` in the column next to us. Thus both are near an edge, where a centred long
    label goes over the edge of the canvas. These anchors must slide inward, as the anchor of an
    endpoint does. They must not place nothing and leave the marker with no label and no
    warning.
    """
    names = {"aa": "UpperStation", "bb": "RightEdgeStation", "cc": "LeftEdgeStation"}
    tail = tuple(f"g{i}" for i in range(1, 13))
    layers = [
        PathLayer(("bb",), WHITE, 3),
        PathLayer(("aa", "bb"), GREY, 2),
        PathLayer(("cc", *tail, "bb"), GREY, 1),
    ]
    plain = _ANSI.sub("", "\n".join(_render(layers, label_of=lambda n: names.get(n))))
    for name in names.values():
        assert name in plain, f"{name} was dropped near a canvas edge"


def test_route_goes_level_through_each_track_point() -> None:
    """A long edge leaves level, is level at its track point, and arrives level.

    It has no corners.
    """
    pts = _route("u", "v", {"u": (0, 9), "v": (80, 9)}, bidir=False, vias=[(40, 1)])
    assert pts[0] == (0, 9) and pts[-1] == (80, 9)  # the markers are still the anchors of the ends
    assert (40, 1) in pts  # the track point is an anchor that the edge does go through
    near_peak = [y for x, y in pts if 36 <= x <= 44]
    assert near_peak and all(y <= 2.0 for y in near_peak)  # level over the skipped marker
    assert pts[0][1] == pts[1][1] and pts[-1][1] == pts[-2][1]  # level at both ends


def test_a_route_around_a_relay_keeps_every_label() -> None:
    """The lines that go around a skipped relay never push a name off the canvas."""
    names = {"c1": "C14903", "c2": "Cartier", "x1": "Poly", "y2": "Upper"}
    layers = [
        PathLayer(("c1", "c2"), GREY, 4),
        PathLayer(("x1", "c2"), GREY, 3),
        PathLayer(("c1", "y2"), GREY, 2),
        PathLayer(("c2",), WHITE, 1, emphasis=1),  # the subset is selected, as on the node page
    ]
    plain = _ANSI.sub("", "\n".join(_render(layers, label_of=lambda n: names.get(n))))
    for name in names.values():
        assert name in plain, f"{name} was dropped from the graph"


def test_a_subsumed_route_adds_no_duplicate_markers() -> None:
    """A route with only hops that a stronger route has draws through them, with no new marker."""
    layers = [
        PathLayer(("aa", "bb", "cc"), WHITE, 4),  # the backbone owns aa, bb, cc
        PathLayer(("aa", "cc"), GREY, 2),  # a shortcut over the same relays, with no new node
    ]
    plain = _ANSI.sub("", "\n".join(_render(layers)))
    for hop in ("aa", "bb", "cc"):
        assert plain.count(hop) == 1  # each relay is seated exactly one time


def test_route_seats_each_node_on_a_level_platform() -> None:
    """An edge that changes lane leaves level and arrives level, so no node is a pointed apex."""
    pts = _route("u", "v", {"u": (0, 1), "v": (40, 9)}, bidir=False)
    assert pts[0] == (0, 1) and pts[-1] == (40, 9)  # the two markers are the ends
    assert pts[0][1] == pts[1][1]  # level out of u, so u is flat
    assert pts[-1][1] == pts[-2][1]  # level into v, so v is flat


def test_route_same_lane_is_one_level_run() -> None:
    """Two nodes on the same lane join with a single straight horizontal segment."""
    assert _route("u", "v", {"u": (0, 5), "v": (40, 5)}, bidir=False) == [(0, 5), (40, 5)]


def test_route_orients_left_to_right() -> None:
    """A node pair from right to left is flipped, so the trapezium always shows forward flow."""
    forward = _route("u", "v", {"u": (0, 1), "v": (40, 9)}, bidir=False)
    reverse = _route("u", "v", {"u": (40, 9), "v": (0, 1)}, bidir=False)
    assert reverse == forward  # the same picture, in whichever order the pair is given


def test_route_bidirectional_is_a_single_straight_segment() -> None:
    """A two-way pair is the only straight (almost vertical) edge. It is never a trapezium."""
    assert _route("u", "v", {"u": (20, 1), "v": (24, 30)}, bidir=True) == [(20, 1), (24, 30)]


def test_labels_ellipsize_only_when_wider_than_the_canvas() -> None:
    """A name is shortened only when it cannot fit: when it is wider than the whole canvas."""
    name = "x" * 30
    lines = render_path_graph(
        [PathLayer(("aa",), WHITE, 4)],
        20,
        glyph_of=_glyph,
        label_of=lambda node: name if node in (SRC_NODE, DST_NODE) else None,
        label_rgb_of=lambda _node: WHITE,
    )
    plain = _ANSI.sub("", "\n".join(lines))
    assert name not in plain  # the full name of 30 cells cannot fit a canvas of 20 cells
    assert "…" in plain  # so it is cut with an ellipsis to the size that fits
    assert all(len(_ANSI.sub("", ln)) <= 20 for ln in lines)  # never goes over the width


def test_the_emphasised_path_is_the_only_one_drawn_in_colour() -> None:
    """Each marker and label that is not on the highlighted path changes to the off-route grey.

    The fan shows which route it is about only if all that is not on the route is dim. The
    lines that are not used already draw grey, and a marker in full hue on one of them is the
    loudest item in the picture. The endpoints are on each path, so they keep their colour.
    """
    layers = [
        PathLayer(hops=("aa",), color=WHITE, priority=2, emphasis=1),
        PathLayer(hops=("bb", "cc"), color=GREY, priority=1),
    ]
    body = "\n".join(
        render_path_graph(
            layers,
            60,
            glyph_of=_glyph,
            label_of=lambda node: "you" if node in (SRC_NODE, DST_NODE) else node,
            label_rgb_of=lambda _node: GREEN,
        )
    )
    lit = [ln for ln in body.split("\n") if "aa" in _ANSI.sub("", ln)]
    dim = [ln for ln in body.split("\n") if "bb" in _ANSI.sub("", ln)]
    assert lit and _sgr(GREEN) in lit[0], "the selected route's label keeps its hue"
    assert dim and _sgr(GREEN) not in dim[0]
    assert _sgr(OFF_ROUTE) in dim[0], "an off-route label draws in the off-route grey"
    # The marker dims with the label. The colour of the relay glyph is drawn for the on-route
    # node and never for the off-route node. The off-route node draws grey two times (the
    # mark and the label).
    assert _sgr((0x65, 0x43, 0x21)) in body, "an on-route relay keeps its marker colour"
    assert body.count(_sgr(OFF_ROUTE)) > 1


def test_a_fan_with_nothing_emphasised_fades_nothing() -> None:
    """A fan with no emphasised route does not fade anything.

    No emphasis means no selection. If all the layers are equal, no route dims, and the
    renderer uses the colours of the caller exactly as the caller gives them.
    """
    layers = [
        PathLayer(hops=("aa",), color=WHITE, priority=2),
        PathLayer(hops=("bb",), color=GREY, priority=1),
    ]
    body = "\n".join(
        render_path_graph(
            layers,
            60,
            glyph_of=_glyph,
            label_of=lambda node: "you" if node in (SRC_NODE, DST_NODE) else node,
            label_rgb_of=lambda _node: GREEN,
        )
    )
    assert _sgr(OFF_ROUTE) not in body
    assert body.count(_sgr(GREEN)) >= 2  # the labels of both relays keep the hue that they got


def test_a_lone_path_is_never_faded() -> None:
    """One path has no other path to compare with, with or without emphasis."""
    body = "\n".join(
        render_path_graph(
            [PathLayer(hops=("aa",), color=WHITE, priority=1, emphasis=1)],
            60,
            glyph_of=_glyph,
            label_of=lambda node: node[:2],
            label_rgb_of=lambda _node: GREEN,
        )
    )
    assert _sgr(OFF_ROUTE) not in body


def test_the_highlight_lights_a_relay_reached_by_a_short_hash() -> None:
    """The highlight lights a relay that a route reaches by a short hash.

    The graph finds the membership in its own id space, after the prefix coalesce. Thus a
    route that names a relay ``3d`` still lights the wide marker into which its hop folded.
    """
    layers = [
        PathLayer(hops=("3d63c6429436",), color=GREY, priority=2),
        PathLayer(hops=("3d",), color=WHITE, priority=1, emphasis=1),
    ]
    body = "\n".join(
        render_path_graph(
            layers,
            60,
            glyph_of=_glyph,
            label_of=lambda node: "you" if node in (SRC_NODE, DST_NODE) else node[:2],
            label_rgb_of=lambda _node: GREEN,
        )
    )
    assert _sgr(OFF_ROUTE) not in body, "the one relay drawn is on the selected route"
    assert _sgr(GREEN) in body


def test_the_name_of_an_endpoint_never_cuts_a_leg_that_arrives_at_it() -> None:
    """Two routes that come together at our node leave no clear row beside its marker.

    Each route ends at our node, so the rows directly above and below it hold the legs
    that converge there. A long name does not fit between them and the edge of the
    canvas, and it was drawn over the last cells of the lower leg, which then stopped
    under the name as a line that goes nowhere. The name moves one row further out
    instead, where it is still the only name at that end.
    """
    common = ("96", "da", "f2", "e5", "cc")
    layers = [
        PathLayer(hops=(*common, "3d"), color=WHITE, priority=2, emphasis=1),
        PathLayer(hops=(*common, "27"), color=GREY, priority=1, emphasis=0),
    ]
    names = {SRC_NODE: "River Rat", DST_NODE: "Johnputer"}

    def drawn(with_name: bool) -> list[str]:
        lines = render_path_graph(
            layers,
            113,
            max_rows=10,
            glyph_of=_glyph,
            label_of=lambda node: (
                None if (node == DST_NODE and not with_name) else names.get(node) or node[:2]
            ),
            label_rgb_of=lambda _node: WHITE,
            allow_duplicate_nodes=True,
        )
        return [_ANSI.sub("", line) for line in lines]

    with_name, without = drawn(True), drawn(False)
    assert "Johnputer" in "\n".join(with_name)  # the name is drawn in full
    # Not one cell that the graph drew is lost to it.
    for named, bare in zip(with_name, without, strict=True):
        taken = [i for i, cell in enumerate(bare) if cell != " " and named[i] != cell]
        assert taken == []
