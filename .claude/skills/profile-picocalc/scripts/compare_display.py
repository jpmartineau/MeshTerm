# SPDX-License-Identifier: Apache-2.0
"""Compare two sets of measurements from drive_display.py, as one table.

    python compare_display.py console1.json console2.json --vs own1.json own2.json

Each side can be more than one run of the same tour. The samples of a step are put
together, and the table shows the median of each side:

    a key press     the end of the first run of bytes (`end`)
    a screen open   the end of the largest run of bytes (`main`), which is the paint of
                    the new screen. A small paint before it or after it does not count.

`--gate MS` marks each step where the second side is slower than the first by more than
MS milliseconds, and the exit status is 1 when a step has the mark. Steps that are named
with `--free` are shown but never marked (a first open, which loads code and data).
"""

from __future__ import annotations

import argparse
import json
import sys


def load(paths: list[str]) -> dict:
    """The samples of each step in ``paths``, by (label, key), in the order of the tour."""
    steps: dict[tuple[str, str], dict] = {}
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            document = json.load(handle)
        for row in document["rows"]:
            step = steps.setdefault((row["label"], row["key"]), {"kind": row["kind"], "rows": []})
            step["rows"].append(row)
    return steps


def median(values: list[float]) -> float | None:
    values = sorted(values)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def value(step: dict) -> tuple[float | None, int, str]:
    """The number that stands for one step, how many samples it has, and its unit."""
    kind, rows = step["kind"], step["rows"]
    if kind in ("key", "open"):
        field = "end" if kind == "key" else "main"
        samples = [sample[field] for row in rows for sample in row["samples"]]
        return median(samples), len(samples), "ms"
    if kind == "burst":
        return median([row["catch_up"] for row in rows]), len(rows), "ms"
    if kind == "start":
        return median([row["seconds"] * 1000 for row in rows]), len(rows), "ms"
    if kind == "idle":
        return median([100 * row["cpu_s"] / row["seconds"] for row in rows]), len(rows), "% CPU"
    if kind == "stat":
        return median([row["pss_kb"] / 1024 for row in rows]), len(rows), "MB"
    return None, len(rows), ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("first", nargs="+", help="the runs of the first side")
    parser.add_argument("--vs", nargs="+", required=True, help="the runs of the second side")
    parser.add_argument("--names", nargs=2, default=("first", "second"))
    parser.add_argument("--gate", type=float, default=None, help="the most that a step can lose")
    parser.add_argument("--free", nargs="*", default=(), help="text in a label that has no gate")
    args = parser.parse_args()
    # A needle of a tour can hold a mark that the code page of a Windows console has not.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    one, two = load(args.first), load(args.vs)
    print(f"{'step':<20} {'key':<26} {args.names[0]:>9} {args.names[1]:>9} {'change':>8}  ")
    print("-" * 80)
    failed = 0
    for name, step in one.items():
        if name not in two:
            continue
        a, count_a, unit = value(step)
        b, count_b, _ = value(two[name])
        if a is None or b is None:
            continue
        mark = ""
        if args.gate is not None and unit == "ms" and step["kind"] in ("key", "open", "burst"):
            if b - a > args.gate and not any(word in name[0] for word in args.free):
                mark = "  OVER"
                failed += 1
        digits = 1 if unit != "ms" else 0
        print(f"{name[0]:<20} {name[1][:26]:<26} {a:9.{digits}f} {b:9.{digits}f} "
              f"{b - a:+8.{digits}f}  {unit} (n {count_a}/{count_b}){mark}")  # fmt: skip
    if args.gate is not None:
        print(f"\n{failed} step(s) over the gate of {args.gate:g} ms")
        sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
