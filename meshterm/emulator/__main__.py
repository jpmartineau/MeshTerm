# SPDX-License-Identifier: Apache-2.0
"""``python -m meshterm.emulator``: run MeshTerm as it runs on a handheld.

    python -m meshterm.emulator DEVICE [--scale N] [--console] [MESHTERM ARGS...]
    python -m meshterm.emulator [DEVICE] --framebuffer [MESHTERM ARGS...]

``DEVICE`` (``cardputer-zero``, ``picocalc-lyra``) opens a window that shows the display of
that handheld. This is the same as ``meshterm emulate DEVICE``, which is the command that
the user runs. ``--console`` shows the PicoCalc as its Linux console draws it, in 16
colours. On the Cardputer Zero itself, the launcher names a framebuffer
(``APPLAUNCH_LINUX_FBDEV_DEVICE``). There, the emulator draws to that framebuffer and reads
the keyboard instead. ``--framebuffer`` asks for that behaviour on any machine. With
``picocalc-lyra`` as the ``DEVICE``, the framebuffer is the display of a PicoCalc, which
MeshTerm takes from the Linux console of that handheld (a plain ``meshterm`` on that
console is the command that the user runs for it). All the other arguments go to
MeshTerm as on a command line: ``--mock`` for the simulated mesh, and
``--ble``/``--port``/``--tcp`` for a companion. The emulator supplies ``--platform``.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .devices import EmulatedDevice
    from .run import FrontEndFactory


def prepare(
    name: str | None,
    *,
    scale: int = 3,
    framebuffer: bool | None = None,
    console: bool = False,
) -> tuple[FrontEndFactory, EmulatedDevice]:
    """Get the display and the keyboard that MeshTerm will run on: a window, or the real ones.

    This is the first half of :func:`start`. It is a function of its own for a caller
    that has something else to do when the emulator cannot start (the menu of the
    PicoCalc, which then runs in the console).

    Args:
        name: The id of the handheld to emulate in a window. On the framebuffer, it
            says whose framebuffer that is: ``picocalc-lyra`` is the PicoCalc, and
            each other value (also none) is the Cardputer Zero, whose launcher gives
            no name.
        scale: The zoom of the window, in whole pixels.
        framebuffer: Draw to the framebuffer of the handheld (``True``) or to a window
            (``False``). ``None`` decides from whether the launcher named a framebuffer.
        console: In a window, show the handheld as its Linux console draws it. Only
            the PicoCalc has such a console. On the framebuffer it has no meaning: the
            real console is there, and MeshTerm draws in place of it.

    Returns:
        The front end to give to :func:`~.run.run`, and the device that it shows.

    Raises:
        ValueError: ``name`` is missing, or it names no handheld that the emulator offers.
        FileNotFoundError: The font of the emulator is not installed.
        RuntimeError: The emulator cannot start here. The message says why.
    """
    from .devices import CARDPUTER_ZERO_DEVICE, PICOCALC_LYRA_DEVICE, device
    from .framebuffer import FB_ENV

    on_panel = bool(os.environ.get(FB_ENV)) if framebuffer is None else framebuffer
    if on_panel:
        from . import framebuffer as panel

        if name and name.strip().lower() == PICOCALC_LYRA_DEVICE.id:
            return panel.picocalc_front_end(), PICOCALC_LYRA_DEVICE
        return panel.front_end(), CARDPUTER_ZERO_DEVICE
    if not name:
        raise ValueError("name the device to emulate - cardputer-zero or picocalc-lyra")
    emulated = device(name, console=console)
    from .window import front_end as window_front_end

    return window_front_end(emulated, scale), emulated


def start(
    name: str | None,
    argv: list[str],
    *,
    scale: int = 3,
    framebuffer: bool | None = None,
    console: bool = False,
    complain: Callable[[str], None] | None = None,
) -> int:
    """Run MeshTerm in the emulator: the display of ``name`` in a window, or the real display.

    Args:
        name: The handheld, as :func:`prepare` reads it.
        argv: The arguments of MeshTerm itself, passed on as a shell passes them.
        scale: The zoom of the window, in whole pixels.
        framebuffer: The framebuffer or a window, as :func:`prepare` reads it.
        console: The handheld as its Linux console draws it, as :func:`prepare` reads it.
        complain: Where the sentence goes that says why the emulator cannot start (stderr
            by default).

    Returns:
        The exit status of MeshTerm, or ``1`` when the emulator could not start.

    Raises:
        ValueError: ``name`` is missing, it names no handheld that the emulator offers,
            or no console draws that handheld.
    """
    from .run import run

    say = complain or (lambda line: print(f"meshterm emulate: {line}", file=sys.stderr))
    try:
        build, emulated = prepare(name, scale=scale, framebuffer=framebuffer, console=console)
    except (FileNotFoundError, RuntimeError) as why:
        say(str(why))
        return 1
    return run(argv, build, emulated)


def main(argv: list[str]) -> int:
    """Parse the emulator's own flags, pass the rest to MeshTerm, and run it."""
    name: str | None = None
    framebuffer: bool | None = None
    console = False
    scale = 3
    rest: list[str] = []
    args = iter(argv)
    for arg in args:
        if arg == "--framebuffer":
            framebuffer = True
        elif arg == "--window":
            framebuffer = False
        elif arg == "--console":
            console = True
        elif arg == "--scale":
            scale = max(1, int(next(args, "3")))
        elif name is None and not arg.startswith("-") and not rest:
            name = arg
        else:
            rest.append(arg)
    try:
        return start(name, rest, scale=scale, framebuffer=framebuffer, console=console)
    except ValueError as why:
        print(f"meshterm emulate: {why}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
