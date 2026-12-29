# SPDX-License-Identifier: Apache-2.0
"""Time MeshTerm on the PicoCalc from a key press to the display, in each display mode.

MeshTerm can draw the PicoCalc in two ways: on the display itself (the default), or
through the Linux console (`meshterm --no-own-display`). This tool measures the two with
the same instrument, so that a comparison of them is fair:

* **The key press is a real key event.** The tool writes it into the event device of the
  keyboard (`/dev/input/event0`). The kernel gives it to the console, or to MeshTerm when
  MeshTerm holds the keyboard, as it gives a key that a person pressed.
* **The end of the response is the last byte that goes to the display.** The kernel
  counts the bytes of each SPI device, and the display is an SPI device
  (`/sys/bus/spi/devices/spi0.0/statistics/bytes_tx`). The tool reads that counter more
  than one time each millisecond. The counter moves when a transfer starts, so the tool
  adds the time that the transfer takes (`SPI_RATE`).

Thus a time here is the full path: keyboard, app, the code that draws, and the SPI bus.
`drive_console.py` measures less: it stops the clock when the app wrote its bytes into a
pseudo-terminal, and it cannot run the own-display mode at all.

MeshTerm must run on the console itself (tty1), not in this SSH session. `serve.sh` does
that: it runs in the shell of the console and starts MeshTerm when this tool asks.

    python drive_display.py --serve                 # types `sh serve.sh` on the console
    python drive_display.py --mode console --script tour.txt --out a.json
    python drive_display.py --mode own --script tour.txt --out b.json
    python drive_display.py --stop                  # ends serve.sh, the prompt comes back

`--mode default` starts MeshTerm with no option, as a user does. It is the check that the
default gets the display: the tour fails if MeshTerm stays in the console.

Tour lines (a `#` starts a comment):

    label: NAME          start a new group of measurements
    KEY [N]              press KEY N times, and time each press (`down 8`, `ctrl+q`)
    text:WORD            type WORD, and time each character
    expect NEEDLE        wait until the screen shows NEEDLE
    open KEY NEEDLE      press KEY, and time the screen that shows NEEDLE
    sleep SECONDS        wait
    idle SECONDS         measure what MeshTerm does when no key is pressed
    stat NAME            record the memory and the CPU time of MeshTerm
    shot NAME            write the text of the screen to the `--shots` directory
    burst KEY N MS       press KEY N times, MS apart, and time the catch-up

**A tour is strict.** When an `expect` or an `open` does not see its needle, the tour
stops and MeshTerm gets a SIGTERM, which is a clean quit. Thus Enter is never pressed on
a row that the tour did not see under the highlight.

The screen text comes from `/dev/vcsu1` in the console mode. In the own-display mode the
console holds no text, so the tool reads the pixels of `/dev/fb0` and finds each glyph in
the font of the emulator.

Times of one key, in milliseconds after the key went down:

    first    the first byte goes to the display
    end      the end of the first run of bytes (a pause of `GAP_S` ends a run)
    settle   the end of the last run before the display was quiet
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import signal
import struct
import subprocess
import sys
import time

KEYBOARD = "/dev/input/event0"
SPI_BYTES = "/sys/bus/spi/devices/spi0.0/statistics/bytes_tx"
FRAMEBUFFER = "/dev/fb0"
CONSOLE_TEXT = "/dev/vcsu1"
CONSOLE = "/dev/tty1"

#: `struct input_event` on a 32-bit kernel: a timeval, then type, code, and value.
EVENT = struct.Struct("llHHi")
KDGETMODE = 0x4B3B

#: The display: 320 x 320 pixels in RGB565, and the grid of 6 x 12 cells at its centre.
WIDTH, HEIGHT, STRIDE = 320, 320, 640
CELL_W, CELL_H = 6, 12
COLS, ROWS = 53, 26
LEFT, TOP = (WIDTH - COLS * CELL_W) // 2, (HEIGHT - ROWS * CELL_H) // 2

#: Bytes that the SPI bus of the display moves in one second (measured: a transfer of
#: 65,534 bytes starts each 11.1 ms while a full frame goes out).
SPI_RATE = 5.9e6
#: A pause this long ends one run of bytes.
GAP_S = 0.060
#: A key is held this long. A person holds a key longer, but MeshTerm acts when the key
#: goes down. The one exception is Esc in the own-display mode, which acts when it comes up.
HOLD_S = 0.040
#: The display is quiet when no byte went to it for this long.
QUIET_S = 0.150
#: The same, for a screen that opens: it can load data between two paints.
OPEN_QUIET_S = 0.400
#: The longest wait for a key that changes nothing on the display.
KEY_TIMEOUT_S = 2.0
#: The longest wait for a needle.
NEEDLE_TIMEOUT_S = 40.0

CODES = {
    "esc": 1, "backspace": 14, "tab": 15, "enter": 28, "space": 57, "caps": 58,
    "home": 102, "up": 103, "pgup": 104, "left": 105, "right": 106, "end": 107,
    "down": 108, "pgdn": 109, "del": 111, "shift": 42, "ctrl": 29, "alt": 56,
    "-": 12, "=": 13, "[": 26, "]": 27, ";": 39, "'": 40, "`": 41, "\\": 43,
    ",": 51, ".": 52, "/": 53, " ": 57,
}  # fmt: skip
CODES.update({f"f{n + 1}": 59 + n for n in range(10)})
for _row, _first in (("1234567890", 2), ("qwertyuiop", 16), ("asdfghjkl", 30), ("zxcvbnm", 44)):
    CODES.update({char: _first + n for n, char in enumerate(_row)})
#: The characters that need Shift on a keyboard in the US layout, and the key of each.
SHIFTED = dict(zip('!@#$%^&*()_+{}:"~|<>?', "1234567890-=[];'`\\,./", strict=True))


def now() -> float:
    return time.perf_counter()


class Keyboard:
    """Key events, written into the event device of the keyboard."""

    def __init__(self) -> None:
        self._fd = os.open(KEYBOARD, os.O_WRONLY)

    def send(self, code: int, value: int) -> None:
        os.write(self._fd, EVENT.pack(0, 0, 1, code, value) + EVENT.pack(0, 0, 0, 0, 0))

    def tap(self, code: int, hold: float = HOLD_S) -> None:
        self.send(code, 1)
        time.sleep(hold)
        self.send(code, 0)

    def type(self, text: str, pause: float = 0.03) -> None:
        """Type ``text`` with no measurement (for a command at the shell)."""
        for char in text:
            mods, code = chord(f"text:{char}")
            for mod in mods:
                self.send(mod, 1)
            self.tap(code, 0.02)
            for mod in mods:
                self.send(mod, 0)
            time.sleep(pause)


def chord(name: str) -> tuple[list[int], int]:
    """The modifier codes and the key code that a tour key (`down`, `ctrl+q`, `text:A`) means."""
    if name.startswith("text:"):
        char = name[5:]
        if char in SHIFTED:
            return [CODES["shift"]], CODES[SHIFTED[char]]
        if char.isupper():
            return [CODES["shift"]], CODES[char.lower()]
        return [], CODES[char]
    *mods, key = name.split("+")
    return [CODES[mod] for mod in mods], CODES[key]


class Spi:
    """The byte counter of the display's SPI device."""

    def __init__(self) -> None:
        self._fd = os.open(SPI_BYTES, os.O_RDONLY)

    def count(self) -> int:
        return int(os.pread(self._fd, 32, 0))


class Watch:
    """Each change of the SPI counter after a start time."""

    def __init__(self, spi: Spi) -> None:
        self._spi = spi
        self._last = spi.count()
        self.t0 = now()
        self.changes: list[tuple[float, int]] = []
        #: When the last transfer ends, or ``None`` before the first transfer.
        self.end: float | None = None

    def poll(self) -> float:
        at = now()
        count = self._spi.count()
        if count != self._last:
            moved = count - self._last
            self._last = count
            self.changes.append((at - self.t0, moved))
            self.end = at + moved / SPI_RATE
        return at

    def quiet(self, at: float) -> float:
        """How long the display has been quiet (a large number before the first byte)."""
        return 1e9 if self.end is None else at - self.end


def runs(changes: list[tuple[float, int]]) -> list[list[float]]:
    """The runs of bytes in ``changes``: ``[start_ms, end_ms, bytes]`` for each."""
    out: list[list[float]] = []
    for at, moved in changes:
        end = at + moved / SPI_RATE
        if out and at - out[-1][1] / 1000 < GAP_S:
            out[-1][1] = end * 1000
            out[-1][2] += moved
        else:
            out.append([at * 1000, end * 1000, moved])
    return [[round(a, 1), round(b, 1), int(c)] for a, b, c in out]


def sample(changes: list[tuple[float, int]]) -> dict | None:
    """The times of one key press, from the changes of the counter after it."""
    found = runs(changes)
    if not found:
        return None
    largest = max(found, key=lambda run: run[2])
    return {
        "first": found[0][0],
        "end": found[0][1],
        "main": largest[1],
        "settle": found[-1][1],
        "bytes": sum(run[2] for run in found),
        "runs": found,
    }


class Screen:
    """The text on the display, in each of the two display modes."""

    def __init__(self) -> None:
        self._tty = os.open(CONSOLE, os.O_RDONLY | os.O_NOCTTY)
        self._glyphs: dict[bytes, str] | None = None
        self._cells: dict[bytes, str] = {}
        self._bands: list[bytes | None] = [None] * ROWS
        self._lines = [""] * ROWS

    def graphics(self) -> bool:
        """Whether the console is in graphics mode, which means that MeshTerm draws the display."""
        mode = bytearray(4)
        fcntl.ioctl(self._tty, KDGETMODE, mode)
        return struct.unpack("i", mode)[0] == 1

    def prepare(self) -> None:
        """Read the font now. It takes a second, which must not be in a measurement."""
        if self._glyphs is None:
            self._glyphs = self._table()

    def lines(self) -> list[str]:
        return self._pixel_lines() if self.graphics() else self._console_lines()

    def has(self, needle: str) -> bool:
        return any(needle in line for line in self.lines())

    def _console_lines(self) -> list[str]:
        with open(CONSOLE_TEXT, "rb") as handle:
            text = handle.read().decode("utf-32-le", "replace")
        return [text[at : at + COLS] for at in range(0, len(text), COLS)]

    def _table(self) -> dict[bytes, str]:
        """Each glyph of the emulator's font, and the character that it draws."""
        from meshterm.emulator import font

        faces = font.find_font()
        table: dict[bytes, str] = {}
        for face in (faces.bold, faces.regular):
            # From the highest codepoint down: of two characters with one picture, the
            # lower one stays (a Latin letter, not its Greek twin).
            for code in sorted(face, reverse=True):
                glyph = face[code]
                table[glyph[:10] + b"\xfc" + glyph[11:]] = chr(code)  # underlined
                table[glyph] = chr(code)
        table[bytes(CELL_H)] = " "
        return table

    def _cell(self, block: bytes) -> str:
        """The character of one cell, from its 12 pixel rows of 6 pixels."""
        paper = block[0:2]
        ink = None
        rows = bytearray(CELL_H)
        for y in range(CELL_H):
            for x in range(CELL_W):
                at = (y * CELL_W + x) * 2
                pixel = block[at : at + 2]
                if pixel != paper:
                    if ink is None:
                        ink = pixel
                    elif pixel != ink:
                        return "\ufffd"  # more than two colours: no glyph of the font
                    rows[y] |= 0x80 >> x
        assert self._glyphs is not None
        glyph = bytes(rows)
        found = self._glyphs.get(glyph)
        if found is None:
            # The first pixel was ink, so the picture is turned over.
            found = self._glyphs.get(bytes(row ^ 0xFC for row in glyph))
        return found or "\ufffd"

    def _pixel_lines(self) -> list[str]:
        if self._glyphs is None:
            self._glyphs = self._table()
        with open(FRAMEBUFFER, "rb", buffering=0) as handle:
            pixels = handle.read(STRIDE * HEIGHT)
        cells = self._cells
        for row in range(ROWS):
            start = (TOP + row * CELL_H) * STRIDE
            band = pixels[start : start + CELL_H * STRIDE]
            if band == self._bands[row]:
                continue
            self._bands[row] = band
            chars = []
            for col in range(COLS):
                x = (LEFT + col * CELL_W) * 2
                block = b"".join(
                    band[y * STRIDE + x : y * STRIDE + x + CELL_W * 2] for y in range(CELL_H)
                )
                char = cells.get(block)
                if char is None:
                    char = cells[block] = self._cell(block)
                chars.append(char)
            self._lines[row] = "".join(chars)
        return list(self._lines)


def process(pid: int) -> dict:
    """The CPU time and the memory of process ``pid``, and of each child of it."""

    def one(which: int) -> dict:
        with open(f"/proc/{which}/stat") as handle:
            tail = handle.read().rsplit(")", 1)[1].split()
        memory = {}
        try:
            with open(f"/proc/{which}/smaps_rollup") as handle:
                for line in handle.read().splitlines()[1:]:
                    key, value = line.split(":")
                    memory[key] = int(value.split()[0])
        except OSError:
            pass
        return {
            "pid": which,
            "ppid": int(tail[1]),
            "cpu_s": (int(tail[11]) + int(tail[12])) / os.sysconf("SC_CLK_TCK"),
            "user_s": int(tail[11]) / os.sysconf("SC_CLK_TCK"),
            "system_s": int(tail[12]) / os.sysconf("SC_CLK_TCK"),
            "major_faults": int(tail[9]),
            "threads": int(tail[17]),
            "rss_kb": memory.get("Rss"),
            "pss_kb": memory.get("Pss"),
            "private_kb": (memory.get("Private_Clean", 0) + memory.get("Private_Dirty", 0)) or None,
            "swap_kb": memory.get("Swap"),
        }

    main = one(pid)
    children = []
    for name in os.listdir("/proc"):
        if name.isdigit() and int(name) != pid:
            try:
                child = one(int(name))
            except (OSError, IndexError, ValueError):
                continue
            if child["ppid"] == pid:
                children.append(child)
    main["children"] = children
    return main


def machine_busy() -> tuple[int, int]:
    """The busy time and the total time of all the processors, in clock ticks."""
    with open("/proc/stat") as handle:
        fields = [int(word) for word in handle.readline().split()[1:]]
    idle = fields[3] + fields[4]
    return sum(fields) - idle, sum(fields)


def other_meshterm(ours: int | None) -> list[int]:
    """The processes that run MeshTerm and that this tool did not start."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in (ours, os.getpid()):
            continue
        try:
            with open(f"/proc/{name}/cmdline", "rb") as handle:
                words = handle.read().split(b"\0")
        except OSError:
            continue
        if any(word.endswith(b"/meshterm") or word == b"meshterm" for word in words[:4]):
            if b"drive_display.py" not in b" ".join(words):
                found.append(int(name))
    return found


class Tour:
    """One run of MeshTerm on the console, driven by a tour script."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.run_dir = os.path.join(args.dir, "run")
        self.keys = Keyboard()
        self.spi = Spi()
        self.screen = Screen()
        self.pid: int | None = None
        self.rows: list[dict] = []
        self.label = "start"
        self.shots = 0

    # --- MeshTerm on the console -------------------------------------------------

    def serving(self) -> bool:
        try:
            with open(os.path.join(self.run_dir, "serve.pid")) as handle:
                return os.path.exists(f"/proc/{int(handle.read())}")
        except (OSError, ValueError):
            return False

    def launch(self) -> None:
        """Ask `serve.sh` for MeshTerm, and time the start until the splash shows its needle."""
        if not self.serving():
            sys.exit("serve.sh does not run on the console: start it with --serve")
        if others := other_meshterm(None):
            sys.exit(f"MeshTerm already runs here (process {others}): this tool does not touch it")
        for name in ("pid", "exit"):
            try:
                os.remove(os.path.join(self.run_dir, name))
            except FileNotFoundError:
                pass
        if self.args.mode != "console":
            self.screen.prepare()
        mode = self.args.mode + ("-mock" if self.args.mock else "")
        request = os.path.join(self.run_dir, "request")
        with open(request + ".new", "w") as handle:
            handle.write(f"{mode} {self.args.source}\n")
        os.replace(request + ".new", request)
        pid_file = os.path.join(self.run_dir, "pid")
        deadline = now() + 10
        while not os.path.exists(pid_file):
            if now() > deadline:
                sys.exit("serve.sh did not start MeshTerm")
            time.sleep(0.02)
        time.sleep(0.05)
        with open(pid_file) as handle:
            self.pid = int(handle.read())
        started = os.stat(pid_file).st_mtime
        own = self.args.mode != "console"
        watch = Watch(self.spi)
        seen = None
        deadline = now() + 90
        while now() < deadline:
            watch.poll()
            if not self.alive():
                self.fail("MeshTerm ended before its first screen")
            # serve.sh cleared the console, so its text is the text of this start. In
            # the own-display mode, the text is in the pixels, and only after MeshTerm
            # took the display.
            if self.screen.graphics() == own and self.screen.has(self.args.splash):
                seen = time.time()
                break
            time.sleep(0.05)
        if seen is None:
            self.fail(f"the first screen never showed {self.args.splash!r}")
        self.add({"kind": "start", "key": "launch", "seconds": round(seen - started, 2)})
        print(f"{'start':<18} {'launch':<12} first screen after {seen - started:5.2f} s")

    def alive(self) -> bool:
        return self.pid is not None and os.path.exists(f"/proc/{self.pid}")

    def quit(self) -> None:
        """Leave MeshTerm with Ctrl+Q two times, as a person does, and wait for its end."""
        if not self.alive():
            return
        for _ in range(2):
            self.keys.send(CODES["ctrl"], 1)
            self.keys.tap(CODES["q"])
            self.keys.send(CODES["ctrl"], 0)
            time.sleep(0.6)
        self.wait_end("Ctrl+Q")

    def wait_end(self, how: str) -> None:
        exit_file = os.path.join(self.run_dir, "exit")
        deadline = now() + 20
        while now() < deadline:
            if os.path.exists(exit_file):
                with open(exit_file) as handle:
                    status = handle.read().strip()
                self.add({"kind": "end", "key": how, "status": status})
                print(f"{'end':<18} {how:<12} exit status {status}")
                return
            time.sleep(0.1)
        if self.alive():
            os.kill(self.pid, signal.SIGTERM)  # type: ignore[arg-type]
            print(f"MeshTerm did not end after {how}: sent SIGTERM", file=sys.stderr)
            time.sleep(3)

    def fail(self, why: str) -> None:
        """Stop the tour: write what the screen shows, end MeshTerm cleanly, and exit."""
        print(f"TOUR STOPPED at {self.label!r}: {why}", file=sys.stderr)
        for line in self.screen.lines():
            print("   |" + line.rstrip(), file=sys.stderr)
        if self.alive():
            os.kill(self.pid, signal.SIGTERM)  # type: ignore[arg-type]
            self.wait_end("SIGTERM")
        self.save()
        sys.exit(1)

    # --- measurements ------------------------------------------------------------

    def add(self, row: dict) -> None:
        self.rows.append({"label": self.label, **row})

    def settle(self, limit: float = 4.0) -> None:
        """Wait until the display is quiet, so that the next key starts from a still screen."""
        watch = Watch(self.spi)
        start = now()
        while True:
            at = watch.poll()
            if watch.quiet(at) > QUIET_S and at - start > QUIET_S:
                return
            if at - start > limit:
                return
            time.sleep(0.0004)

    def press(self, name: str, *, needle: str | None = None) -> dict | None:
        """Press one key, and record the bytes that go to the display after it."""
        mods, code = chord(name)
        self.settle()
        if not self.alive():
            self.fail("MeshTerm ended")
        for mod in mods:
            self.keys.send(mod, 1)
        if mods:
            time.sleep(0.015)
        watch = Watch(self.spi)
        self.keys.send(code, 1)
        up = False
        seen = needle is None
        checked = 0
        quiet = QUIET_S if needle is None else OPEN_QUIET_S
        limit = KEY_TIMEOUT_S if needle is None else NEEDLE_TIMEOUT_S
        while True:
            at = watch.poll()
            if not up and at - watch.t0 >= HOLD_S:
                self.keys.send(code, 0)
                for mod in mods:
                    self.keys.send(mod, 0)
                up = True
            if not seen and watch.quiet(at) > 0.08 and len(watch.changes) > checked:
                # Read the screen only when the display is quiet, so that the read does
                # not hide the start of a transfer.
                checked = len(watch.changes)
                seen = self.screen.has(needle)  # type: ignore[arg-type]
            if up and seen and watch.quiet(at) > quiet and (watch.end is not None or needle):
                break
            if at - watch.t0 > limit:
                if not seen:
                    self.fail(f"{name} did not bring {needle!r} to the screen")
                break
            time.sleep(0.0004)
        return sample(watch.changes)

    def timed(self, name: str, count: int) -> None:
        samples = [found for _ in range(count) if (found := self.press(name))]
        self.report("key", name, samples, count)

    def opened(self, name: str, needle: str) -> None:
        found = self.press(name, needle=needle)
        self.report("open", f"{name}>{needle}", [found] if found else [], 1)

    def report(self, kind: str, name: str, samples: list[dict], asked: int) -> None:
        self.add({"kind": kind, "key": name, "asked": asked, "samples": samples})
        if not samples:
            print(f"{self.label:<18} {name:<12} no byte went to the display")
            return

        def middle(field: str) -> float:
            values = sorted(one[field] for one in samples)
            return values[len(values) // 2]

        worst = max(one["end"] for one in samples)
        size = sum(one["bytes"] for one in samples) / len(samples)
        print(
            f"{self.label:<18} {name[:28]:<28} {len(samples):2d} {middle('first'):7.1f} "
            f"{middle('end'):7.1f} {worst:7.1f} {middle('main'):7.1f} {middle('settle'):7.1f} "
            f"{size:8.0f}"
        )

    def burst(self, name: str, count: int, every_ms: int) -> None:
        mods, code = chord(name)
        self.settle()
        watch = Watch(self.spi)
        for n in range(count):
            self.keys.send(code, 1)
            sent = now()
            released = False
            until = watch.t0 + (n + 1) * every_ms / 1000
            while (at := watch.poll()) < until:
                if not released and at - sent >= min(HOLD_S, every_ms / 2000):
                    self.keys.send(code, 0)
                    released = True
                time.sleep(0.0004)
            if not released:
                self.keys.send(code, 0)
        last_key = now() - watch.t0
        while True:
            at = watch.poll()
            if watch.quiet(at) > 1.5 or at - watch.t0 > 120:
                break
            time.sleep(0.0004)
        found = runs(watch.changes)
        gaps = [b[0] - a[1] for a, b in zip(found, found[1:], strict=False)]
        catch_up = (found[-1][1] - last_key * 1000) if found else 0.0
        self.add({"kind": "burst", "key": f"{name}x{count}@{every_ms}", "catch_up": catch_up,
                  "longest_gap": max(gaps, default=0.0), "runs": found})  # fmt: skip
        print(f"{self.label:<18} burst {name} x{count} each {every_ms} ms: "
              f"catch-up {catch_up:7.0f} ms, longest gap {max(gaps, default=0.0):6.0f} ms")  # fmt: skip

    def idle(self, seconds: float) -> None:
        """What goes to the display, and what MeshTerm costs, when no key is pressed."""
        self.settle()
        before = process(self.pid)  # type: ignore[arg-type]
        busy0, total0 = machine_busy()
        mine0 = sum(os.times()[:2])
        watch = Watch(self.spi)
        while (at := watch.poll()) - watch.t0 < seconds:
            time.sleep(0.0004)
        after = process(self.pid)  # type: ignore[arg-type]
        busy1, total1 = machine_busy()
        found = runs(watch.changes)
        row = {
            "kind": "idle", "key": f"{seconds:g}s", "seconds": at - watch.t0,
            "paints": len(found), "bytes": sum(run[2] for run in found),
            "cpu_s": round(after["cpu_s"] - before["cpu_s"], 2),
            "user_s": round(after["user_s"] - before["user_s"], 2),
            "system_s": round(after["system_s"] - before["system_s"], 2),
            "machine_busy": round((busy1 - busy0) / max(1, total1 - total0), 3),
            "tool_cpu_s": round(sum(os.times()[:2]) - mine0, 2),
            "runs": found[:400],
        }  # fmt: skip
        self.add(row)
        print(f"{self.label:<18} idle {seconds:g} s: {row['paints']} paints, {row['bytes']} bytes, "
              f"MeshTerm CPU {row['cpu_s']:.2f} s ({100 * row['cpu_s'] / seconds:.1f} % of a core)")  # fmt: skip

    def stat(self, name: str) -> None:
        found = process(self.pid)  # type: ignore[arg-type]
        self.add({"kind": "stat", "key": name, **found})
        extra = sum(child["pss_kb"] or 0 for child in found["children"])
        print(f"{self.label:<18} stat {name}: rss {found['rss_kb']} kB, pss {found['pss_kb']} kB, "
              f"private {found['private_kb']} kB, swap {found['swap_kb']} kB, "
              f"children pss {extra} kB, CPU {found['cpu_s']:.2f} s, threads {found['threads']}")  # fmt: skip

    def shot(self, name: str) -> None:
        if not self.args.shots:
            return
        os.makedirs(self.args.shots, exist_ok=True)
        self.shots += 1
        base = os.path.join(self.args.shots, f"{self.shots:02d}_{name}")
        with open(base + ".txt", "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(line.rstrip() for line in self.screen.lines()) + "\n")
        if self.screen.graphics():
            with open(FRAMEBUFFER, "rb", buffering=0) as source, open(base + ".raw", "wb") as out:
                out.write(source.read(STRIDE * HEIGHT))

    def expect(self, needle: str) -> None:
        deadline = now() + NEEDLE_TIMEOUT_S
        while now() < deadline:
            if self.screen.has(needle):
                return
            if not self.alive():
                self.fail("MeshTerm ended")
            time.sleep(0.1)
        self.fail(f"the screen never showed {needle!r}")

    # --- the tour ----------------------------------------------------------------

    def run(self) -> None:
        with open(self.args.script, encoding="utf-8") as handle:
            steps = [line.split("#", 1)[0].strip() for line in handle]
        self.launch()
        print(f"{'label':<18} {'key':<28} {'n':>2} {'first':>7} {'end':>7} {'worst':>7} "
              f"{'main':>7} {'settle':>7} {'bytes':>8}")  # fmt: skip
        print("-" * 98)
        for step in filter(None, steps):
            word, _, rest = step.partition(" ")
            rest = rest.strip()
            if step.startswith("label:"):
                self.label = step.split(":", 1)[1].strip()
            elif word == "sleep":
                time.sleep(float(rest))
            elif word == "expect":
                self.expect(rest)
            elif word == "open":
                key, _, needle = rest.partition(" ")
                self.opened(key, needle.strip())
            elif word == "idle":
                self.idle(float(rest))
            elif word == "stat":
                self.stat(rest)
            elif word == "shot":
                self.shot(rest or self.label)
            elif word == "burst":
                key, count, every = rest.split()
                self.burst(key, int(count), int(every))
            elif word.startswith("text:") and len(word) > 6:
                samples = [found for char in word[5:] if (found := self.press(f"text:{char}"))]
                self.report("key", word, samples, len(word) - 5)
            else:
                match = re.fullmatch(r"(\S+?)(?:\s+(\d+))?", step)
                if match is None:
                    self.fail(f"not a tour line: {step!r}")
                try:
                    chord(match.group(1))  # type: ignore[union-attr]
                except KeyError:
                    self.fail(f"not a key: {step!r}")
                self.timed(match.group(1), int(match.group(2) or 1))  # type: ignore[union-attr]
        self.quit()
        self.save()

    def save(self) -> None:
        if not self.args.out:
            return
        try:
            commit = subprocess.run(
                ["git", "-C", os.path.expanduser("~/MeshTerm"), "rev-parse", "--short", "HEAD"],
                capture_output=True, text=True, check=False,
            ).stdout.strip()  # fmt: skip
        except OSError:
            commit = ""
        document = {
            "mode": self.args.mode, "mock": self.args.mock, "source": self.args.source,
            "commit": commit, "script": os.path.basename(self.args.script),
            "at": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": self.rows,
        }  # fmt: skip
        with open(self.args.out, "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=1)


def prompt_ready(screen: Screen) -> str | None:
    """Why the console cannot take a typed command now, or ``None`` when it can."""
    if screen.graphics():
        return "the console is in graphics mode: a program draws the display"
    lines = [line.rstrip() for line in screen.lines()]
    last = next((line for line in reversed(lines) if line), "")
    if not last.endswith("$"):
        return f"the console is not at an empty shell prompt (its last line is {last!r})"
    return None


def serve(args: argparse.Namespace) -> None:
    """Type the command that starts `serve.sh` in the shell of the console."""
    tour = Tour(args)
    if tour.serving():
        print("serve.sh already runs on the console")
        return
    if others := other_meshterm(None):
        sys.exit(f"MeshTerm runs here (process {others}): this tool does not touch it")
    # A key wakes a console that went dark, and Shift types nothing.
    tour.keys.tap(CODES["shift"])
    time.sleep(1.0)
    if why := prompt_ready(tour.screen):
        sys.exit(why)
    os.makedirs(tour.run_dir, exist_ok=True)
    script = os.path.join(os.path.abspath(args.dir), "serve.sh")
    # The space at the start keeps the line out of the history of a shell that is set so.
    tour.keys.type(f" sh {script}")
    tour.keys.tap(CODES["enter"])
    deadline = now() + 10
    while now() < deadline:
        if tour.serving():
            print("serve.sh runs on the console")
            return
        time.sleep(0.1)
    sys.exit("serve.sh did not start: look at the console")


def stop(args: argparse.Namespace) -> None:
    tour = Tour(args)
    if not tour.serving():
        print("serve.sh does not run")
        return
    with open(os.path.join(tour.run_dir, "stop"), "w") as handle:
        handle.write("stop\n")
    deadline = now() + 10
    while now() < deadline:
        if not tour.serving():
            print("serve.sh ended: the console is at its prompt again")
            return
        time.sleep(0.1)
    sys.exit("serve.sh did not end: look at the console")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--serve", action="store_true", help="start serve.sh on the console")
    parser.add_argument("--stop", action="store_true", help="end serve.sh")
    parser.add_argument("--mode", choices=("console", "own", "default"), default="console")
    parser.add_argument("--mock", action="store_true", help="the simulator and a home of its own")
    parser.add_argument("--script", help="the tour to run")
    parser.add_argument("--out", default="", help="write the measurements here, as JSON")
    parser.add_argument("--shots", default="", help="write the text of `shot` steps here")
    parser.add_argument("--splash", default="Esc bye", help="text that the first screen shows")
    parser.add_argument("--source", default="", help="run MeshTerm from this source tree instead")
    parser.add_argument(
        "--dir",
        default=os.path.dirname(os.path.abspath(__file__)),
        help="where serve.sh is, and where its `run` directory goes",
    )
    args = parser.parse_args()
    if args.serve:
        serve(args)
    elif args.stop:
        stop(args)
    elif args.script:
        Tour(args).run()
    else:
        parser.error("give --serve, --stop, or --script")


if __name__ == "__main__":
    main()
