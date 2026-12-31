# SPDX-License-Identifier: Apache-2.0
"""Answer each direct message that says "ping".

Run it with ``python ping_bot.py``, and stop it with Ctrl-C. Each answer is one
transmission.
"""

import asyncio

from meshterm.api import DeviceError, LinkLost, Session, UsageError


async def name_of(mesh: Session, key_prefix: str) -> str:
    """Return the name of the contact that has this key prefix, or the prefix itself."""
    contacts = await mesh.run("contacts")
    for contact in contacts.data:
        if contact["node"]["key"].startswith(key_prefix):
            return contact["node"]["name"]
    return key_prefix


async def answer(mesh: Session, message: dict) -> None:
    """Print one direct message, and answer it if it says "ping"."""
    if message["channel"] is not None or message["author"] is not None:
        return  # a channel message, or a post of a room
    sender = message["node"]["hash"]
    print(f"{await name_of(mesh, sender)}: {message['text']}")
    if message["text"].strip().lower() != "ping":
        return

    signal = message["snr_db"]
    reply = "pong" if signal is None else f"pong, I heard you at {signal} dB"
    try:
        sent = await mesh.run("chat", "send", reply, to=sender)
    except UsageError as error:
        print(f"  not answered: {error}")  # the sender is not a contact of the device
    except LinkLost:
        raise  # the loop of main waits for the device
    except DeviceError as error:
        print(f"  not answered: {error}")
    else:
        print("  answered" if sent.data["acked"] else "  answered, with no acknowledgement")


async def main() -> None:
    """Listen for as long as the program runs, also after the device was away."""
    async with Session() as mesh:
        while True:
            try:
                async for message in mesh.messages():
                    await answer(mesh, message)
            except LinkLost:
                print("the device is gone, waiting for it")
                await mesh.reconnect()
                print("the device is back")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
