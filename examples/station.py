# SPDX-License-Identifier: Apache-2.0
"""Stay connected for days: log each message, and log the state of the device on a timer.

Run it with ``python station.py``, and stop it with Ctrl-C. It transmits nothing.
"""

import asyncio
import logging

from meshterm.api import DeviceError, LinkLost, NoDevice, Session

EVERY_S = 600.0
log = logging.getLogger("station")


async def listen(mesh: Session) -> None:
    """Log each message. This task is also the one that brings the connection back."""
    while True:
        try:
            async for message in mesh.messages():
                log.info("message: %s", message["text"])
        except LinkLost:
            log.warning("the device is gone, waiting for it")
            await mesh.reconnect()
            log.info("the device is back")


async def report(mesh: Session) -> None:
    """Log the battery and the noise floor of the device, one time in each interval."""
    while True:
        try:
            info = (await mesh.run("info")).data
        except (NoDevice, DeviceError) as error:
            log.warning("no report this time: %s", error)
        else:
            log.info("battery %s V, noise floor %s dBm", info["battery_v"], info["noise_floor_dbm"])
        await asyncio.sleep(EVERY_S)


async def main() -> None:
    """Run the two tasks in one session until one of them stops."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    async with Session() as mesh:
        tasks = [asyncio.create_task(listen(mesh)), asyncio.create_task(report(mesh))]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()  # if one task failed, the other must not run without it


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
