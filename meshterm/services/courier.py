# SPDX-License-Identifier: Apache-2.0
"""The Courier: store-and-forward delivery for the outbox.

A background loop on the :class:`~meshterm.core.courier_store.CourierStore`, which runs
for the full session. Messages wait in the queue for contacts that MeshTerm cannot reach
now. The courier listens to the hub for signs of life. It delivers when the recipient is
*fresh* (heard in the last few minutes), or when the time of a scheduled entry arrives.
Each try is one usual chat send
(:meth:`~meshterm.services.chat_service.ChatService.send_direct`). Thus the message goes
into the conversation history with its delivery state, exactly as if the user typed it.
An acknowledgement marks the entry as delivered.

On purpose, the courier transmits as little as possible, as the advert scheduler does:

* A maximum of **one** delivery try in each pass. Thus a backlog empties slowly, and it
  does not go onto a shared mesh in a burst.
* After a failed try, the wait increases exponentially (5 min, doubled up to one hour).
  After the first try, the courier also waits until it hears the contact again. Thus it
  never sends many tries to an absent contact without evidence that the contact is
  there. Only the first try of a scheduled entry goes without that evidence, because the
  schedule was an explicit instruction.
* After :data:`MAX_ATTEMPTS` tries with no acknowledgement, the courier stops and tells
  the user.

The results (delivered, given up) also become Watchtower alerts. Thus the ``▲`` badge in
the header comes on when a delivery during the night is at last complete.

**The courier can address what MeshTerm lists, and it repairs what it cannot.** A direct
message is addressed through the contact row of the *device*, so a recipient with no row
cannot be reached (refer to :class:`~meshterm.core.connection.ContactNotOnDeviceError`).
Three states look the same to a queue and are not the same at all:

* The device holds the contact. The usual case.
* MeshTerm holds the contact and the device forgot it (a radio bridge with no firmware
  that started again). The merged list of
  :meth:`~meshterm.services.device_state.DeviceState.contacts` has it, so the courier
  resolves it and the send puts the row back on its own.
* A sweep **archived** the contact. Then it is in no list on purpose, and the courier
  writes it back to the radio itself (refer to :mod:`~meshterm.core.contact_store`, which
  keeps the full key for exactly this write). The chat screen asks the user first. The
  courier has no user to ask, and the user already gave the instruction when the message
  was queued.

Before this, the courier read the contact table of the device directly. The second state
and the third both resolved to nothing, the entry stayed queued with a line at debug level,
and it waited for a contact that nothing would ever bring back. A sweep could therefore
stop a delivery with no word at all.

The sweep does not undo the repair: a contact with a message in the outbox is protected
(:data:`~meshterm.core.contact_score.PROTECT_QUEUED`). Without that protection the two
would take turns at each connection, one archiving the contact and the other adding it
back.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING

from ..core.connection import Unsubscribe
from ..core.courier_store import DELIVERED, QUEUED, QueuedMessage
from ..core.events import EventKind, MeshEvent
from ..core.models import Contact, utcnow

if TYPE_CHECKING:
    from ..context import AppContext

#: Seconds between courier passes.
POLL_S = 30.0

#: The maximum time (seconds) since MeshTerm heard a node, for the node to count as
#: reachable.
FRESH_S = 600.0

#: The number of delivery tries before the courier stops its tries for an entry.
MAX_ATTEMPTS = 5

#: The backoff after a failed try: this base, doubled for each failure, with the limit
#: below.
BACKOFF_BASE_S = 300.0
BACKOFF_CAP_S = 3600.0


def _preview(text: str, width: int = 32) -> str:
    """The message body, shortened for one-line alerts and log lines."""
    return text if len(text) <= width else text[: width - 1] + "…"


class CourierService:
    """Owns the store-and-forward loop for an interactive session.

    Use the async lifecycle methods (:meth:`start`, :meth:`stop`, :meth:`aclose`) and
    :meth:`attempt_now`. The eligibility rules are in the synchronous :meth:`eligible`, so
    that tests can call them directly.
    """

    def __init__(self, ctx: AppContext) -> None:
        """Initialize the (idle) service.

        Args:
            ctx: The shared application context (store, chat service, event hub).
        """
        self._ctx = ctx
        self._task: asyncio.Task | None = None
        self._unsubscribe: Unsubscribe | None = None
        #: The time when MeshTerm last heard each node id in this session (the freshness
        #: map).
        self._heard: dict[str, datetime] = {}
        #: Re-entry guard: only one try at a time is in progress, from a pass or forced. It
        #: is the id of the entry that the try sends, or ``None`` when no try runs.
        self._in_flight: int | None = None
        #: The ids of the entries that the user edits now. A pass does not try them.
        self._held: set[int] = set()
        #: The ids whose recipient MeshTerm could not address, and said so once. A pass
        #: runs every 30 seconds, so the line would otherwise repeat for the whole session.
        self._unaddressable: set[int] = set()
        #: The ids whose archived recipient the radio refused to take back, said once.
        self._refused: set[int] = set()

    @property
    def active(self) -> bool:
        """Whether the courier loop runs."""
        return self._task is not None and not self._task.done()

    def pending_count(self) -> int:
        """How many messages wait in the outbox."""
        return self._ctx.courier_store.pending_count()

    def in_flight(self, ident: int) -> bool:
        """Whether a delivery try of the entry ``ident`` is in progress now."""
        return self._in_flight == ident

    @contextmanager
    def holding(self, ident: int) -> Iterator[None]:
        """Keep the passes off one entry while the user edits its body.

        Without the hold, a pass can send the old body while the edit prompt is open. Then
        the edit changes the text of a message that already went out. A forced try
        (:meth:`attempt_now`) does not read the hold, because the user asks for it.
        """
        self._held.add(ident)
        try:
            yield
        finally:
            self._held.discard(ident)

    # --- lifecycle ---------------------------------------------------------------------

    async def start(self) -> None:
        """Start the loop and the freshness subscription. Idempotent, with no device use."""
        if self.active:
            return

        def on_event(event: MeshEvent) -> None:
            obs = event.observation
            if obs is not None and obs.node:
                self._heard[obs.node] = obs.observed_at or utcnow()

        self._unsubscribe = self._ctx.events.subscribe(on_event, EventKind.OBSERVATION)
        self._task = asyncio.ensure_future(self._run())
        self._ctx.log.info("courier started (%d queued)", self._ctx.courier_store.pending_count())

    async def stop(self) -> None:
        """Stop the loop and the subscription. Idempotent."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def aclose(self) -> None:
        """Stop the loop at the end of the session (an alias for :meth:`stop`)."""
        await self.stop()

    async def _run(self) -> None:
        """Loop with no end: sleep, then do one best-effort pass."""
        while True:
            await asyncio.sleep(POLL_S)
            try:
                await self._pass()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - a bad pass must not kill the loop
                self._ctx.log.debug("courier: pass failed: %s", exc)

    # --- eligibility ---------------------------------------------------------------------

    def heard_recently(self, node_key: str, now: datetime | None = None) -> bool:
        """Whether MeshTerm heard ``node_key`` in the freshness window."""
        heard = self._heard.get(node_key)
        if heard is None:
            return False
        return ((now or utcnow()) - heard).total_seconds() <= FRESH_S

    def eligible(self, message: QueuedMessage, now: datetime | None = None) -> bool:
        """Whether the courier can try one queued entry now.

        The rules, in order:

        1. Only queued entries.
        2. A schedule holds the entry until its time.
        3. After failed tries, the entry waits for the end of an exponential backoff.
        4. MeshTerm must have heard the recipient in the freshness window. The exception
           is the first try of a scheduled entry, at its explicit time.

        Args:
            message: The outbox entry.
            now: The evaluation time. The default is the current time. Tests give their
                own time.

        Returns:
            ``True`` when a try is permitted.
        """
        now = now or utcnow()
        if message.status != QUEUED:
            return False
        if message.not_before is not None and now < message.not_before:
            return False
        if message.last_attempt is not None and message.attempts > 0:
            backoff = min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (message.attempts - 1))
            if (now - message.last_attempt).total_seconds() < backoff:
                return False
        scheduled_first_shot = message.not_before is not None and message.attempts == 0
        if not scheduled_first_shot and not self.heard_recently(message.node_key, now):
            return False
        return True

    def next_retry_s(self, message: QueuedMessage, now: datetime | None = None) -> float | None:
        """The seconds until the backoff releases a failed entry, or ``None`` if it is free."""
        if message.last_attempt is None or message.attempts == 0:
            return None
        backoff = min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (message.attempts - 1))
        remaining = backoff - ((now or utcnow()) - message.last_attempt).total_seconds()
        return remaining if remaining > 0 else None

    # --- delivery ------------------------------------------------------------------------

    async def _pass(self) -> None:
        """One pass: try the oldest eligible entry, if there is one (one for each pass)."""
        if not self._ctx.is_connected or self._in_flight is not None:
            return
        now = utcnow()
        for message in self._ctx.courier_store.pending():
            if message.ident not in self._held and self.eligible(message, now):
                await self._attempt(message)
                return

    async def attempt_now(self, ident: int) -> str:
        """Force one delivery try for *Send now* on the screen, without the eligibility rules.

        Args:
            ident: The id of the outbox entry.

        Returns:
            A short result string: ``delivered``, ``no ack``, ``gave up``,
            ``unknown contact``, ``busy``, or ``gone``.
        """
        message = self._ctx.courier_store.get(ident)
        if message is None or message.status != QUEUED:
            return "gone"
        if self._in_flight is not None:
            return "busy"
        return await self._attempt(message)

    async def _attempt(self, message: QueuedMessage) -> str:
        """Run one delivery try, and set the new state of the entry."""
        store = self._ctx.courier_store
        self._in_flight = message.ident
        try:
            contact = await self._resolve(message)
            if contact is None:
                # Not addressable: no radio holds a row, MeshTerm has no record to write
                # one from, and a send is impossible. Leave the entry in the queue, and do
                # not count a try for a send that cannot occur. The first pass that finds
                # this says so at WARNING, which the log file keeps: an entry that can
                # never be delivered is a problem to read about, and the passes after it
                # would repeat the line every 30 seconds.
                if message.ident not in self._unaddressable:
                    self._unaddressable.add(message.ident)
                    self._ctx.log.warning(
                        "courier: nothing holds a contact for %s (%s); "
                        "the message waits until one does",
                        message.node_name,
                        message.node_key,
                    )
                return "unknown contact"
            store.note_attempt(message.ident)
            chat = await self._ctx.chat.send_direct(
                contact,
                message.text,
                on_late_ack=lambda _chat, ident=message.ident: self._delivered_late(ident),
            )
            if chat.acked:
                store.mark_delivered(message.ident)
                self._ctx.watch_store.add_alert(
                    "courier",
                    message.node_name,
                    f"delivered “{_preview(message.text)}” (attempt {message.attempts})",
                )
                self._ctx.log.info("courier: delivered to %s", message.node_name)
                return "delivered"
            if message.attempts >= MAX_ATTEMPTS:
                store.mark_gave_up(message.ident)
                self._ctx.watch_store.add_alert(
                    "courier",
                    message.node_name,
                    f"gave up on “{_preview(message.text)}” after {message.attempts} attempts",
                )
                return "gave up"
            self._ctx.log.debug(
                "courier: no ack from %s (attempt %d/%d)",
                message.node_name,
                message.attempts,
                MAX_ATTEMPTS,
            )
            return "no ack"
        finally:
            self._in_flight = None

    def _delivered_late(self, ident: int) -> None:
        """The ack of a try arrived after the try stopped its wait: the message was delivered.

        Without this method, the entry stayed in the queue (or the courier gave up on it),
        and the next try sent the same message to the recipient again. Each late ack was a
        duplicate message on the screen of the recipient.
        """
        store = self._ctx.courier_store
        message = store.get(ident)
        if message is None or message.status == DELIVERED:
            return
        store.mark_delivered(ident)
        self._ctx.watch_store.add_alert(
            "courier",
            message.node_name,
            f"delivered “{_preview(message.text)}” (attempt {message.attempts}, ack came late)",
        )
        self._ctx.log.info("courier: delivered to %s (late ack)", message.node_name)

    async def _resolve(self, message: QueuedMessage) -> Contact | None:
        """Find the recipient, and write an archived one back to the radio.

        The list is the **merged** list of each contact that MeshTerm lists for this device
        (refer to :meth:`~meshterm.services.device_state.DeviceState.contacts`), and not
        the contact table of the device. A radio bridge with no firmware forgets its table,
        and the contacts that MeshTerm keeps for it are exactly what makes the queue work
        there. The read is from the session cache, so a pass every 30 seconds costs no round
        trip.

        An archived contact is in no list on purpose, so it is answered by
        :meth:`_add_back`.

        Returns:
            The contact to send to, or ``None`` when nothing can address the recipient.

        Raises:
            DeviceCommandError: If the radio refused to take an archived contact back (most
                often, a full contact table).
        """
        contacts = await self._ctx.devstate.contacts()
        found = _match(contacts, message)
        return found if found is not None else await self._add_back(message)

    async def _add_back(self, message: QueuedMessage) -> Contact | None:
        """Write the archived recipient back to the radio, and return the contact it added.

        The store keeps an archived contact in full, with its public key, which is exactly
        what :meth:`~meshterm.core.connection.Device.add_contact` must have (refer to
        :mod:`~meshterm.core.contact_store`). Thus one write makes the recipient
        addressable again.

        The write is **not** silent. The chat screen asks the user before the same write,
        and the courier cannot: it runs when nobody is there. So it says what it did in the
        log and in a Watchtower alert, because the contact table of the radio changed and
        the user did not press anything.

        The store keeps the archive stamp. The next read of the contacts finds the contact
        on the device, puts a return stamp next to it, and reports the return in its own
        line (refer to
        :meth:`~meshterm.core.contact_store.ContactStore.remember_all`). Thus the whole
        story stays in the record, and the courier writes nothing to the store itself.

        Returns:
            The contact that the radio now holds, or ``None`` when the store has no
            archived record for the recipient.

        Raises:
            DeviceCommandError: If the radio refused the write.
        """
        store = getattr(self._ctx, "contact_store", None)
        if store is None:
            return None
        try:
            info = await self._ctx.devstate.self_info()
        except Exception as exc:  # noqa: BLE001 - with no device key there is no archive to read
            self._ctx.log.debug("courier: no device key for an archive lookup: %s", exc)
            return None
        dev = str(info.get("public_key") or "").lower().removeprefix("0x")
        if not dev:
            return None
        record = next(
            (r for r in store.archived(dev) if r.public_key[:12] == message.node_key), None
        )
        if record is None:
            return None
        contact = record.to_contact()
        device = await self._ctx.device()
        try:
            await device.add_contact(contact)
        except Exception:
            # Most often a full contact table. The entry stays queued, no try is counted,
            # and the caller sees the refusal (a dialog for *Send now*, the log for a pass).
            # The line is at WARNING one time for each entry, because a pass runs every 30
            # seconds and a full table stays full until somebody makes room.
            if message.ident in self._refused:
                log = self._ctx.log.debug
            else:
                self._refused.add(message.ident)
                log = self._ctx.log.warning
            log("courier: the radio refused to take %s back; the message waits", contact.name)
            raise
        # The table of the device changed under the session cache, exactly as it does when
        # the chat screen adds a contact back.
        self._ctx.devstate.invalidate_contacts()
        self._ctx.watch_store.add_alert(
            "courier",
            contact.name,
            f"added back to this radio to deliver “{_preview(message.text)}”",
        )
        self._ctx.log.info("courier: added %s back to the radio to deliver", contact.name)
        return contact


def _match(contacts: list[Contact], message: QueuedMessage) -> Contact | None:
    """The recipient of ``message`` among ``contacts``, by key and then by name."""
    for contact in contacts:
        ident = (contact.public_key or contact.key_prefix or "").lower()
        ident = ident.removeprefix("0x")[:12]
        if ident and ident == message.node_key:
            return contact
    needle = message.node_name.casefold()
    return next((c for c in contacts if c.name.casefold() == needle), None)
