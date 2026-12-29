# SPDX-License-Identifier: Apache-2.0
"""Run MeshTerm on its own display, and record each stage between a key press and the pixels.

`drive_display.py` tells how long a key press takes. This tool tells where the time goes
in the own-display mode: it wraps the stages that a key passes through, and writes one
line for each event to `$MESHTERM_TRACE` (default `run/trace.jsonl` beside this file).

    key        the keyboard thread types a key into the TUI
    dispatch   the session handles the key
    redraw     prompt_toolkit paints: compose, render, and the write to the terminal
    compose    MeshTerm builds the frame (inside a redraw)
    rta        Rich text becomes ANSI text (inside a redraw, the sum of the calls)
    feed       the emulator's terminal reads that ANSI text (inside a redraw)
    paint      the drawing thread: `update` makes the pixels, `write` sends them

Start it through `serve.sh` (a request whose source is this file), with the arguments of
MeshTerm:

    python drive_display.py --mode own --source /path/trace_display.py --script tour.txt

Then read the record:

    python trace_display.py --report run/trace.jsonl

It also keeps the text that MeshTerm wrote to its terminal, in `stream.json` beside the
record: each key, and each piece of text with its time. `replay_display.py` feeds that
text to the parser and the painter again, with a clock, so a change to one of them is
measured with the frames of a real session. The stream holds what the display showed
(names, messages), so keep it on the handheld or in a scratch folder.

A copy of this file at the root of a source tree runs that tree, because Python looks
for `meshterm` beside the program first. The report names the package that ran.

It also runs the console mode (a request with the mode `console`). There the kernel
draws, so the record has no key, no feed, and no paint. The report then has one line for
each key that the session handled, with the redraw, the compose, and the Rich render:
the part of a key press that the two modes share. Compare it with the same columns of an
own-display record to see what the full-colour theme costs in the app itself.
"""

from __future__ import annotations

import atexit
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TRACE = os.environ.get("MESHTERM_TRACE") or os.path.join(HERE, "run", "trace.jsonl")

STREAM = os.path.join(os.path.dirname(TRACE), "stream.json")

_events: list[tuple] = []
_stream: list[tuple[float, str]] = []
_grid: list[int] = []
_sums = {"rta": 0.0, "rta_n": 0, "compose": 0.0}
clock = time.perf_counter


def _save() -> None:
    os.makedirs(os.path.dirname(TRACE), exist_ok=True)
    with open(TRACE, "w", encoding="utf-8") as handle:
        for event in _events:
            handle.write(json.dumps(event) + "\n")
    keys = [(event[1], event[3]) for event in _events if event[0] == "key"]
    with open(STREAM, "w", encoding="utf-8") as handle:
        json.dump({"grid": _grid, "keys": keys, "chunks": _stream}, handle)


def install() -> None:
    """Wrap each stage. Each wrapper adds one tuple to a list, so it costs microseconds."""
    from prompt_toolkit.application import Application

    import meshterm
    from meshterm.emulator import framebuffer, raster, vt
    from meshterm.ui.tui import frame as frame_mod
    from meshterm.ui.tui import render as render_mod
    from meshterm.ui.tui.session import TuiSession

    add = _events.append
    add(("source", 0.0, 0.0, os.path.dirname(os.path.abspath(meshterm.__file__))))

    device_init = framebuffer.Device.__init__

    def init(self, terminal, lock, type_text, **kwargs):
        def typed(text: str) -> None:
            add(("key", clock(), 0.0, repr(text)))
            type_text(text)

        device_init(self, terminal, lock, typed, **kwargs)

    framebuffer.Device.__init__ = init

    dispatch = TuiSession._dispatch

    def timed_dispatch(self, action, data=""):
        start = clock()
        try:
            return dispatch(self, action, data)
        finally:
            add(("dispatch", start, clock() - start, action))

    TuiSession._dispatch = timed_dispatch

    compose_base = frame_mod.compose_base

    def timed_compose(*args, **kwargs):
        start = clock()
        try:
            return compose_base(*args, **kwargs)
        finally:
            _sums["compose"] += clock() - start

    frame_mod.compose_base = timed_compose

    render_to_ansi = render_mod.render_to_ansi

    def timed_rta(renderable, width, *, no_wrap=False):
        start = clock()
        try:
            return render_to_ansi(renderable, width, no_wrap=no_wrap)
        finally:
            _sums["rta"] += clock() - start
            _sums["rta_n"] += 1

    # A module that imported the function by name keeps the old one. Change each of them.
    import importlib
    import pkgutil

    for module in pkgutil.walk_packages(meshterm.__path__, "meshterm."):
        try:
            importlib.import_module(module.name)
        except Exception:  # noqa: BLE001, S112 - a module that does not load has no stage
            continue
    for module in list(sys.modules.values()):
        if getattr(module, "__name__", "").startswith("meshterm"):
            if getattr(module, "render_to_ansi", None) is render_to_ansi:
                module.render_to_ansi = timed_rta

    redraw = Application._redraw

    def timed_redraw(self, render_as_done=False):
        _sums.update(rta=0.0, rta_n=0, compose=0.0)
        start = clock()
        try:
            return redraw(self, render_as_done)
        finally:
            took = clock() - start
            add(("redraw", start, took, ""))
            add(("compose", start, _sums["compose"], ""))
            add(("rta", start, _sums["rta"], _sums["rta_n"]))

    Application._redraw = timed_redraw

    feed = vt.Terminal.feed

    def timed_feed(self, data):
        if not _grid:
            _grid.extend((self.cols, self.rows))
        start = clock()
        feed(self, data)
        add(("feed", start, clock() - start, len(data)))
        _stream.append((start, data))

    vt.Terminal.feed = timed_feed

    update = raster.Raster.update

    def timed_update(self):
        start = clock()
        bands = update(self)
        add(("update", start, clock() - start, sum(last - first for first, last in bands)))
        return bands

    raster.Raster.update = timed_update

    paint = framebuffer.Device._paint

    def timed_paint(self):
        start = clock()
        paint(self)
        add(("paint", start, clock() - start, ""))

    framebuffer.Device._paint = timed_paint


def report(path: str) -> None:
    """Print, for each key, how long each stage took."""
    with open(path, encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle]
    for event in events:
        if event[0] == "source":
            print(f"the package that ran: {event[3]}")
    events.sort(key=lambda event: event[1])
    keys = [event for event in events if event[0] == "key"]
    console = not keys
    if console:
        # No front end typed the keys. Each key that the session handled stands for one.
        keys = [["key", e[1], 0.0, repr(e[3])] for e in events if e[0] == "dispatch"]
        print("the console mode: no key event, so the wait is 0 and the paint is the kernel's")
    print(f"{'key':<12} {'wait':>6} {'handle':>7} {'idle':>6} {'redraw':>7} {'compose':>8} "
          f"{'rta':>6} {'feed':>6} {'gap':>6} {'update':>7} {'send':>6} {'total':>7}  rows")  # fmt: skip
    for index, key in enumerate(keys):
        start = key[1]
        stop = keys[index + 1][1] if index + 1 < len(keys) else start + 5.0
        mine = [event for event in events if start <= event[1] < stop]
        dispatches = [event for event in mine if event[0] == "dispatch"]
        if not dispatches:
            continue
        first = dispatches[0]
        redraws = [event for event in mine if event[0] == "redraw" and event[1] >= first[1]]
        if not redraws:
            continue
        redraw = redraws[0]
        inside = [event for event in mine if redraw[1] <= event[1] <= redraw[1] + redraw[2]]
        compose = sum(event[2] for event in inside if event[0] == "compose")
        rta = sum(event[2] for event in inside if event[0] == "rta")
        feed = sum(event[2] for event in inside if event[0] == "feed")
        feed_end = max((e[1] + e[2] for e in inside if e[0] == "feed"), default=redraw[1])
        paints = [event for event in mine if event[0] == "paint" and event[1] + event[2] > feed_end]
        if console:
            end = redraw[1] + redraw[2]
            paints = [["paint", end, 0.0, ""]]
        if not paints:
            continue
        paint = paints[0]
        updates = [e for e in mine if e[0] == "update" and paint[1] <= e[1] <= paint[1] + paint[2]]
        update = sum(event[2] for event in updates)
        rows = sum(event[3] for event in updates) // 12

        def ms(seconds: float) -> str:
            return f"{seconds * 1000:.1f}"

        print(f"{key[3][:12]:<12} {ms(first[1] - start):>6} {ms(first[2]):>7} "
              f"{ms(redraw[1] - first[1] - first[2]):>6} {ms(redraw[2]):>7} {ms(compose):>8} "
              f"{ms(rta):>6} {ms(feed):>6} {ms(max(0.0, paint[1] - feed_end)):>6} {ms(update):>7} "
              f"{ms(paint[2] - update):>6} {ms(paint[1] + paint[2] - start):>7}  {rows}")  # fmt: skip


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--report":
        report(sys.argv[2])
        return
    install()
    atexit.register(_save)
    from meshterm.cli import main as cli_main

    sys.argv = ["meshterm", *sys.argv[1:]]
    try:
        cli_main()
    finally:
        _save()


if __name__ == "__main__":
    main()
