# SPDX-License-Identifier: Apache-2.0
"""Replay a recorded session through the parser and the painter of the emulator, with a clock.

`trace_display.py` keeps the text that MeshTerm wrote to its terminal (`stream.json`).
This tool feeds that text again to `meshterm.emulator.vt.Terminal`, and draws it with
`meshterm.emulator.raster.Raster`, as the front end of a handheld does. It needs no
radio, no display, and no keyboard, so it runs in seconds, and it measures only the two
stages that the own-display mode adds to a key press.

Run it one time for each source tree. Python looks for `meshterm` in the current
directory first, so `cd` to the tree:

    cd /path/tree-a && python /path/replay_display.py stream.json --out a.json
    cd /path/tree-b && python /path/replay_display.py stream.json --out b.json
    python replay_display.py --compare a.json b.json --names before after

Each run keeps a checksum of the pixels after each key. `--compare` refuses two runs
whose pixels differ, so a faster painter that draws something else cannot pass.

The first pass is the session as it was: the painter packs each glyph the first time
that it sees it (`cold`). The other passes draw the same frames with all of that packed
(`warm`). A real session is between the two.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import zlib


def replay(path: str, passes: int, handheld: str) -> dict:
    import os

    sys.path.insert(0, os.getcwd())
    import meshterm
    from meshterm.emulator import framebuffer
    from meshterm.emulator.font import find_font
    from meshterm.emulator.raster import Raster, rgb565
    from meshterm.emulator.run import DEFAULT_BG, DEFAULT_FG, _palette
    from meshterm.emulator.vt import Terminal

    with open(path, encoding="utf-8") as handle:
        record = json.load(handle)
    cols, rows = record["grid"]
    keys = record["keys"]
    width, height = getattr(framebuffer, handheld.upper()).size
    font = find_font()
    palette = _palette()
    clock = time.perf_counter

    # The chunks of each key: all the text between that key and the next one.
    groups: list[tuple[str, list[str]]] = [("(start)", [])]
    at = 0
    for stamp, data in record["chunks"]:
        while at < len(keys) and keys[at][0] <= stamp:
            groups.append((keys[at][1], []))
            at += 1
        groups[-1][1].append(data)

    def terminal() -> Terminal:
        return Terminal(cols, rows, palette=palette, reply=lambda text: None)

    raster = Raster(
        terminal(), font, pack=rgb565, default_fg=DEFAULT_FG, default_bg=DEFAULT_BG,
        width=width, height=height,
    )  # fmt: skip
    results: list[list[dict]] = []
    for _ in range(passes):
        term = raster.terminal = terminal()
        raster.redraw()
        steps = []
        for key, chunks in groups:
            parse = paint = 0.0
            text_rows = 0
            for chunk in chunks:
                start = clock()
                term.feed(chunk)
                fed = clock()
                bands = raster.update()
                parse += fed - start
                paint += clock() - fed
                text_rows += sum(last - first for first, last in bands) // 12
            steps.append({
                "key": key, "chunks": len(chunks), "rows": text_rows,
                "parse": parse * 1000, "paint": paint * 1000,
                "pixels": zlib.crc32(raster.pixels),
            })  # fmt: skip
        results.append(steps)
    return {
        "package": os.path.dirname(os.path.abspath(meshterm.__file__)),
        "stream": path, "grid": [cols, rows], "passes": results,
    }  # fmt: skip


def summary(run: dict) -> list[dict]:
    """For each key: the cold time of the first pass, and the median of the other passes."""
    cold, warm = run["passes"][0], run["passes"][1:] or run["passes"]
    rows = []
    for at, step in enumerate(cold):
        rows.append({
            "key": step["key"], "rows": step["rows"], "pixels": step["pixels"],
            "parse": statistics.median(one[at]["parse"] for one in warm),
            "cold": step["paint"],
            "warm": statistics.median(one[at]["paint"] for one in warm),
        })  # fmt: skip
    return rows


def show(run: dict) -> None:
    print(f"the package that ran: {run['package']}")
    print(f"{'key':<12} {'rows':>5} {'parse':>7} {'paint cold':>11} {'paint warm':>11}")
    rows = summary(run)
    for row in rows:
        if row["rows"]:
            print(f"{row['key'][:12]:<12} {row['rows']:5d} {row['parse']:7.1f} "
                  f"{row['cold']:11.1f} {row['warm']:11.1f}")  # fmt: skip
    print(f"{'all keys':<12} {sum(r['rows'] for r in rows):5d} "
          f"{sum(r['parse'] for r in rows):7.1f} {sum(r['cold'] for r in rows):11.1f} "
          f"{sum(r['warm'] for r in rows):11.1f}")  # fmt: skip


def compare(first: str, second: str, names: list[str]) -> int:
    runs = []
    for path in (first, second):
        with open(path, encoding="utf-8") as handle:
            runs.append(json.load(handle))
    a, b = (summary(run) for run in runs)
    for name, run in zip(names, runs, strict=True):
        print(f"{name}: {run['package']}")
    if [row["key"] for row in a] != [row["key"] for row in b]:
        print("The two runs replayed different streams.")
        return 2
    wrong = [row["key"] for row, other in zip(a, b, strict=True) if row["pixels"] != other["pixels"]]
    if wrong:
        print(f"The pixels differ after {len(wrong)} keys. The first one: {wrong[0]}")
        return 1
    print(f"equal pixels after each of {len(a)} keys")
    head = f"{'key':<12} {'rows':>5}"
    for stage in ("parse", "paint cold", "paint warm"):
        head += f" | {stage + ' ' + names[0]:>18} {names[1]:>8}"
    print(head)
    for row, other in zip(a, b, strict=True):
        if not row["rows"]:
            continue
        line = f"{row['key'][:12]:<12} {row['rows']:5d}"
        for stage in ("parse", "cold", "warm"):
            line += f" | {row[stage]:18.1f} {other[stage]:8.1f}"
        print(line)
    line = f"{'all keys':<12} {sum(r['rows'] for r in a):5d}"
    for stage in ("parse", "cold", "warm"):
        line += f" | {sum(r[stage] for r in a):18.1f} {sum(r[stage] for r in b):8.1f}"
    print(line)
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("stream", nargs="?", help="the stream.json of trace_display.py")
    parser.add_argument("--out", help="where to keep the result of this run")
    parser.add_argument("--passes", type=int, default=5)
    parser.add_argument("--handheld", default="picocalc", choices=["picocalc", "cardputer"])
    parser.add_argument("--compare", nargs=2, metavar=("A", "B"))
    parser.add_argument("--names", nargs=2, default=["a", "b"])
    args = parser.parse_args()
    if args.compare:
        return compare(*args.compare, args.names)
    if not args.stream:
        parser.error("give a stream, or --compare with two results")
    run = replay(args.stream, max(2, args.passes), args.handheld)
    show(run)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(run, handle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
