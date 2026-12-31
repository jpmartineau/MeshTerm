# SPDX-License-Identifier: Apache-2.0
"""The length limits of an outgoing message, and the one sentence that refuses a long one.

The LoRa payload of MeshCore limits a direct message to 150 UTF-8 bytes, and an (unscoped)
channel broadcast to 130 bytes. Past the limit, the companion discards the packet and gives
no error. Thus the radio accepts the message, MeshTerm reports that it was sent, and
nobody receives it.

Each way to write a message counts the bytes first. The compose bars of the menu (the chat
input, the message entry of the courier) show the count and block the send. The command
line refuses the command before it opens a device (``chat send``, ``courier queue``), and
a session of :mod:`meshterm.api` gets the same refusal, because it runs the same
subcommand.

The limits are here and not in the TUI, so that a command can read them and not load the
TUI.
"""

from __future__ import annotations

#: The most UTF-8 bytes that a direct message holds. A post to a room is a direct message.
DM_BYTE_LIMIT = 150

#: The most UTF-8 bytes that a channel message holds.
CHANNEL_BYTE_LIMIT = 130


def refusal(text: str, *, channel: bool) -> str | None:
    """Say why ``text`` cannot go out as one message, or return ``None`` when it fits.

    The count is in bytes and not in characters, because the limit is on the packet. An
    accented letter is two bytes, and an emoji is four.

    Args:
        text: The body of the message, as the user wrote it.
        channel: Whether the message goes to a channel. In each other case it is a direct
            message.

    Returns:
        One sentence with the length and the limit in bytes, or ``None``.
    """
    limit = CHANNEL_BYTE_LIMIT if channel else DM_BYTE_LIMIT
    used = len(text.encode("utf-8"))
    if used <= limit:
        return None
    kind = "channel" if channel else "direct"
    return f"the message is {used} bytes long, and a {kind} message holds {limit}"
