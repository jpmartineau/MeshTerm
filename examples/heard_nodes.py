# SPDX-License-Identifier: Apache-2.0
"""Listen for one minute, then print each node that the device heard.

Run it with ``python heard_nodes.py``. It transmits nothing.
"""

import asyncio

from meshterm.api import Session

LISTEN_S = 60.0


async def collect(mesh: Session, heard: dict[str, list[float]]) -> None:
    """Add the signal of each advert to the list of the node that sent it."""
    async for packet in mesh.packets():
        if packet["kind"] != "advert" or packet["snr_db"] is None:
            continue
        name = packet["node"]["name"] or packet["node"]["hash"]
        heard.setdefault(name, []).append(packet["snr_db"])


async def main() -> None:
    """Listen for the time, then print the nodes, the strongest signal first."""
    heard: dict[str, list[float]] = {}
    async with Session() as mesh:
        try:
            await asyncio.wait_for(collect(mesh, heard), LISTEN_S)
        except asyncio.TimeoutError:
            pass  # the time is over, which is the normal end of this program

    if not heard:
        print("no advert arrived in this time")
    for name, signals in sorted(heard.items(), key=lambda item: max(item[1]), reverse=True):
        print(f"{name:<24} {len(signals):>3} adverts, best SNR {max(signals):5.1f} dB")


if __name__ == "__main__":
    asyncio.run(main())
