# SPDX-License-Identifier: Apache-2.0
"""The contact budget: keep a few free slots on the radio, and say when there are none.

A companion holds a fixed number of contacts, and a busy mesh fills it. A full table is
not only untidy. It costs two things, and both are silent:

* The radio cannot add a contact that it has no room for. With auto-add on, the advert of
  a new neighbour is simply lost.
* A contact that the radio does not hold **cannot send you a direct message at all**. The
  firmware decrypts an inbound direct message through the shared secret of a contact row:
  it matches the sender by hash, and it drops the packet when nothing matches. There is no
  error, and no record, because a packet that cannot be decrypted cannot be read.

Thus the aim is to keep a few slots free, and not to fill the table and then empty it.
This service measures the room that is left at each connection and acts on
:attr:`~meshterm.core.preferences.Preferences.contact_sweep_mode`:

* ``off``: nothing. It does not even measure.
* ``propose`` (the default): it measures and reports. The Contacts screen shows what it
  found, and the log says it once for each connection. Nothing is archived, because an
  archive is a decision about who can still reach you, and the preview of the sweep is
  where the user makes that decision.
* ``auto``: it archives the weakest contacts itself, exactly enough of them to restore the
  headroom, and writes to the log what it took. This is for a radio that nobody watches.

**At connection, and not on a clock.** A table fills when adverts arrive, which is when
the radio is attached. A timer would wake up to measure a radio that is not there, and a
user with several radios would get the answer for whichever one was last connected. The
connection is also the one moment at which the count is certainly fresh.

**It reads the capacity, and never guesses it.** The number of slots comes from the
device-query frame (``max_contacts``). Firmware that is older than that frame reports
nothing, and then there is no budget to measure: the service says so once in the log and
does nothing. A guessed capacity would archive contacts to fit a table size that MeshTerm
invented.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..persistence.logging import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..context import AppContext
    from ..core.connection import Device


@dataclass(frozen=True)
class BudgetReport:
    """What the budget service found at one connection, and what it did about it.

    Attributes:
        capacity: How many contacts the radio holds, from the device-query frame.
        used: How many it holds now.
        wanted: The free slots that the preference asks for.
        archived: How many contacts the service archived itself (``auto`` only).
        failed: How many it could not remove.
        mode: The mode that it ran in, as the preference had it.
    """

    capacity: int
    used: int
    wanted: int
    archived: int = 0
    failed: int = 0
    mode: str = "propose"

    @property
    def free(self) -> int:
        """The free slots on the radio, after whatever this service did."""
        return max(0, self.capacity - self.used + self.archived)

    @property
    def short_by(self) -> int:
        """How many slots the radio is short of the headroom. ``0`` when there is room."""
        return max(0, self.wanted - self.free)

    @property
    def tight(self) -> bool:
        """Whether the radio has less room than the headroom asks for."""
        return self.short_by > 0


def report_notice(report: BudgetReport) -> str:
    """One line for the log, and for the Contacts screen. It names the numbers, not a verdict.

    The reader can check a count against the Contacts list. A word such as "full" cannot be
    checked, and it means something different on a table of 50 and on a table of 300.
    """
    where = f"{report.used} of {report.capacity} contacts, {report.free} free"
    if report.archived or report.failed:
        did = f"archived {report.archived}"
        if report.failed:
            did += f", {report.failed} could not be removed"
        return f"{where} ({did})"
    if report.tight:
        return f"{where}; {report.short_by} short of the {report.wanted} you asked to keep"
    return where


class ContactBudget:
    """The session service for the contact budget: measure at connection, and act once.

    The interactive session starts it with the other always-on services (:meth:`start`),
    and the context calls :meth:`on_connected` for each stable connection. A scripted CLI
    run never starts it: there the caller states its own policy, with
    ``meshterm contacts sweep`` and its flags.
    """

    def __init__(self, ctx: AppContext) -> None:
        """Make the service idle."""
        self._ctx = ctx
        self._armed = False
        self._task: asyncio.Future | None = None
        self._settled: int | None = None
        #: What the last measurement at connection found, for the Contacts screen to show.
        self.last_report: BudgetReport | None = None

    async def start(self) -> None:
        """Arm the service, and measure a device that is already connected."""
        if self._armed:
            return
        self._armed = True
        device = self._ctx._device
        if device is not None:
            self.on_connected(device)

    def on_connected(self, device: Device) -> None:
        """Measure a new stable connection in the background. Idle until :meth:`start`."""
        if not self._armed or self._settled == id(device):
            return
        self._settled = id(device)
        self._task = asyncio.ensure_future(self._settle())

    async def aclose(self) -> None:
        """Stop the service. A measurement that is running is cancelled."""
        self._armed = False
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - teardown swallows it
                pass

    async def _settle(self) -> None:
        """Run one measurement, and write what it found to the log."""
        try:
            report = await self.measure()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a best-effort action. It never breaks the session
            get_logger().warning("couldn't measure the contact budget: %s", exc)
            return
        if report is None:
            return
        self.last_report = report
        notice = report_notice(report)
        # A tight table is a warning, because it is a fact that costs the user messages
        # that nothing else reports. A table with room is information, and the log level of
        # the session keeps it out of the file by default.
        log = get_logger()
        if report.tight or report.archived or report.failed:
            log.warning("contacts: %s", notice)
        else:
            log.info("contacts: %s", notice)

    async def measure(self) -> BudgetReport | None:
        """Measure the room on the radio, and in ``auto`` mode make some.

        Returns:
            The report, or ``None`` when there is nothing to measure: the mode is ``off``,
            the headroom is zero, or the firmware does not report a capacity.
        """
        prefs = self._ctx.preferences
        mode = str(prefs.contact_sweep_mode)
        wanted = int(prefs.contact_headroom)
        if mode == "off" or wanted <= 0:
            return None
        capacity = await self._capacity()
        if capacity is None:
            get_logger().debug(
                "contacts: this firmware does not report how many contacts it holds, "
                "so there is no budget to keep"
            )
            return None
        contacts = await self._ctx.devstate.contacts()
        report = BudgetReport(capacity=capacity, used=len(contacts), wanted=wanted, mode=mode)
        if mode != "auto" or not report.tight:
            return report
        return await self._make_room(report, contacts)

    async def _capacity(self) -> int | None:
        """How many contacts the radio holds, or ``None`` when the firmware does not say.

        The device-query frame is an optional read, as everywhere else in MeshTerm. A
        failure here is not a failure of the connection: it only means that there is no
        budget to keep.
        """
        device = await self._ctx.device()
        try:
            facts = await device.get_device_info()
        except Exception as exc:  # noqa: BLE001 - an optional read. Its absence is acceptable.
            get_logger().debug("contacts: could not read the device query (%s)", exc)
            return None
        value = facts.get("max_contacts")
        if not isinstance(value, (int, float)) or int(value) <= 0:
            return None
        return int(value)

    async def _make_room(self, report: BudgetReport, contacts: list) -> BudgetReport:
        """Archive the weakest contacts, exactly enough of them to restore the headroom.

        It takes the weakest unprotected contacts, in the order of every preview, and no
        more of them than the headroom is short by. Thus ``auto`` frees the slots that were
        asked for and not one slot more, and a radio that is one contact over its headroom
        loses one contact.

        A protection holds here as it holds everywhere: a contact that the user locked,
        starred, wrote to, manages, that wrote to us, or that MeshTerm never heard is not a
        candidate. When the protections leave too few candidates, the service archives what
        it can and the report says that the radio is still short.
        """
        from dataclasses import replace

        from ..ui.sweep_screen import apply_sweep, rank_for_sweep

        info = await self._ctx.devstate.self_info()
        self_key = str(info.get("public_key") or "")
        ranked = await rank_for_sweep(self._ctx, contacts, self_key)
        weakest = [scored for scored in reversed(ranked) if not scored.protected]
        victims = weakest[: report.short_by]
        if not victims:
            get_logger().warning(
                "contacts: the table is %d short of the headroom and every contact is "
                "protected, so nothing can be archived",
                report.short_by,
            )
            return report
        outcome = await apply_sweep(self._ctx, self_key, victims)
        return replace(report, archived=outcome.archived, failed=outcome.failed)
