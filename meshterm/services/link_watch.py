# SPDX-License-Identifier: Apache-2.0
"""The watch on the link to the device: find that it dropped, and wait for it to come back.

A lost link is not a failed command. After a serial cable is disconnected, the ``meshcore``
client continues to give cached data and raises no error (this was confirmed on hardware).
Thus a front end that keeps a connection open must ask, again and again, whether the link
is still there. This module holds that question and its answer, with no screen and no
dialog, so that each front end that keeps a connection uses the same code:

* The menu runs :func:`wait_for_disconnect` beside its screens, and shows a dialog while
  :func:`reconnect_when_present` waits (refer to :mod:`meshterm.ui.menu`).
* A session of :mod:`meshterm.api` runs :func:`poll_for_disconnect` for as long as it is
  open, and calls :func:`reconnect_when_present` when its program asks for the device
  again.

One run of the command line needs neither function. It opens the link, sends one command,
and closes the link.

The constants are attributes of this module, and each function reads them at each use.
Thus a test can make a wait short.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..context import AppContext

#: How often (seconds) the watch checks that the link of the connected device is still
#: present. The ``meshcore`` client gives cached data and never raises an error when the
#: cable is disconnected. Thus this poll, and not a failed command, is what finds a
#: disconnected cable (refer to :func:`~meshterm.core.connection.serial_port_present`).
LIVENESS_POLL_S = 2.0

#: Debounce (seconds): when the link first seems to be gone, wait this long and check
#: again before the watch says that the link is lost. Thus a short gap in the enumeration
#: (driver changes while the cable is connected again) cannot cause a false disconnect.
LIVENESS_CONFIRM_S = 0.4

#: How long (seconds) each round of :func:`reconnect_when_present` listens for the BLE
#: advertisement of a Bluetooth companion that disconnected. The scan stops immediately
#: when it hears the address. Thus this value is a limit for a miss, not a cost for a
#: success. It is long enough for several advertising intervals of a companion that has
#: just started.
BLE_PRESENCE_SCAN_S = 8.0

#: The pause (seconds) between BLE presence scans. The scan window is the real wait. This
#: pause only stops a fast loop when the scan fails immediately (no adapter, or Bluetooth
#: is off).
BLE_RESCAN_PAUSE_S = 1.0

#: After a reboot that MeshTerm sent, how long (seconds) to wait before the first try to
#: connect again. The wait starts immediately after the command goes out, and at that time
#: the board possibly did not start its restart. Without this wait, a port that stays
#: through the reboot is opened again against the old session, and that session stops a
#: moment later.
REBOOT_SETTLE_S = 1.5


async def cancel_and_wait(task: asyncio.Future) -> None:
    """Cancel ``task`` and await its unwind, and ignore the cancellation and each error.

    A front end uses this function to stop the other task of a pair (the work or the
    watch). When this function awaits the cancelled task, the ``finally`` blocks of that
    task run before the caller continues. The error of the task is no longer important
    (the link is gone), so this function ignores it intentionally. The await also gets the
    result of a task that is already finished, so asyncio does not log an unwanted
    "exception never retrieved" warning.
    """
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:  # noqa: BLE001 - the error of a cancelled task is not important
        pass


async def wait_for_disconnect(ctx: AppContext) -> None:
    """Resolve when the transport link of the connected companion is lost.

    This function polls a fast liveness check that has no side effects
    (:meth:`AppContext.link_alive`), and does not wait for a failed command. The check
    reads the connection flag of the ``meshcore`` client, which changes immediately when
    the transport closes. For Bluetooth, that flag is the only signal (the peripheral
    disconnects or goes out of range). For serial, the check also finds a port that left
    the list of the OS, and a port that stays listed after its link is dead (a laptop that
    wakes from sleep can hang up the port). The function never resolves for the simulator
    (it cannot be disconnected), or before a real device opens.

    A reboot that MeshTerm announced (:meth:`AppContext.announce_reboot`) also resolves
    it, at once.

    Args:
        ctx: The shared application context (read for the connection state and liveness).
    """
    if ctx.mock:
        await asyncio.Event().wait()  # the simulator is never "unplugged": wait forever
        return
    # A reboot that we sent is a disconnect that we already know about. Race it against
    # the poll, so that the caller acts when the command goes out. Without the race, the
    # caller acts only when a poll occurs during the reboot, if a poll does.
    announced = asyncio.ensure_future(ctx.link_going_down())
    polled = asyncio.ensure_future(poll_for_disconnect(ctx))
    try:
        await asyncio.wait({announced, polled}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        await cancel_and_wait(announced)
        await cancel_and_wait(polled)


async def poll_for_disconnect(ctx: AppContext) -> None:
    """Resolve when the liveness check finds the link gone, debounced against a short gap."""
    while True:
        await asyncio.sleep(LIVENESS_POLL_S)
        if not ctx.is_connected:
            continue  # nothing connected to watch yet (a deferred connect, or no device)
        if await ctx.link_alive():
            continue
        await asyncio.sleep(LIVENESS_CONFIRM_S)  # debounce a short enumeration or link gap
        if not await ctx.link_alive():
            return


async def reconnect_when_present(
    ctx: AppContext,
    *,
    settle_s: float = 0.0,
    absent: Callable[[], None] | None = None,
    refused: Callable[[Exception], None] | None = None,
) -> None:
    """Wait for the device to return, connect to it again, and return when the link is open.

    First, this function releases the dead link
    (:meth:`~meshterm.context.AppContext.release_link`), so that the peripheral can send
    its BLE advertisement while we wait for it. Then each transport waits for its own
    proof that the device is reachable, before it uses the device. Thus each try is made
    only against a device that is present:

    - Serial waits for the OS to enumerate again the port on which the connection opened.
    - Bluetooth listens for the BLE advertisement of the companion
      (:func:`~meshterm.core.discovery.find_ble_device`). This is the same question, asked
      of the only registry that BLE has. Then it gives the live handle that it found to
      :meth:`~meshterm.context.AppContext.reconnect`. After a power cycle, the peripheral
      is a new one for the OS. Thus the scan is how we find that it came back, and also
      how we get a handle that can open it. Before, MeshTerm tried again without a scan,
      and that was wrong in two ways. It sent the internal address lookup of bleak to a
      device that sent no BLE advertisement (a slow failure, which overlapped the time
      window in which the device came back). And when a try finally succeeded, it used
      the dead handle from the startup scan.
    - TCP has no such probe, and only tries the connect again. The connect fails quickly
      when the endpoint is absent.

    A failed try (the device is back but the board is not ready yet, or the device was
    lost again) loops and tries again. The function runs until it succeeds or its task is
    cancelled. It decides nothing about what the user sees: the two callbacks tell the
    caller what occurs, and the caller shows it or keeps it.

    Args:
        ctx: The shared application context.
        settle_s: How long to wait after the release of the link, before the first try.
            It is not zero only for a reboot that MeshTerm sent (refer to
            :data:`REBOOT_SETTLE_S`).
        absent: Called each time the function looks for the device and does not find it.
        refused: Called with the error each time the device is present and the connection
            fails.
    """
    from ..core.connection import serial_port_present
    from ..core.discovery import find_ble_device

    # Release the dead link before you look for the device. A Bluetooth companion to which
    # we are still connected in name sends no BLE advertisement. Without the release, the
    # scan below waits for a peripheral that is on and silent only because we did not
    # release it.
    await ctx.release_link()
    if settle_s:
        await asyncio.sleep(settle_s)

    while True:
        ble_device: object | None = None
        transport = ctx.active_transport
        if transport == "serial":
            port = ctx.active_port
            # Outside the event loop: the probe enumerates ports, and this blocks for long
            # enough to stop a spinner that the caller shows while it waits.
            if port is not None and not await asyncio.to_thread(serial_port_present, port):
                if absent is not None:
                    absent()
                await asyncio.sleep(LIVENESS_POLL_S)
                continue
        elif transport == "ble":
            address = ctx.active_address
            if address is not None:
                ble_device = await find_ble_device(address, timeout=BLE_PRESENCE_SCAN_S)
                if ble_device is None:
                    # The scan window is itself the wait (it listened for several seconds),
                    # so only a short pause is necessary. The pause stops a fast loop when a
                    # scan fails immediately (Bluetooth switched off during the session).
                    if absent is not None:
                        absent()
                    await asyncio.sleep(BLE_RESCAN_PAUSE_S)
                    continue
        try:
            await ctx.reconnect(ble_device=ble_device)
        except Exception as exc:  # noqa: BLE001 - not reachable yet: tell the caller, try again
            # A board can refuse one time while it boots, so the function only tries again.
            # The caller decides when a failure that continues is worth a word to the user
            # (for example, another program holds the port, or a pairing is old).
            if refused is not None:
                refused(exc)
            await asyncio.sleep(LIVENESS_POLL_S)
            continue
        return
