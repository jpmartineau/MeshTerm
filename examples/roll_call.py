# SPDX-License-Identifier: Apache-2.0
"""Send one direct message to each contact that you name, and print who acknowledged it.

Run it with ``python roll_call.py Alice Bob``. Each name is one transmission. The session
keeps 5 seconds between two transmissions, so ten names take approximately 45 seconds.
"""

import asyncio
import sys
import time

from meshterm.api import DeviceError, Session, UsageError

TEXT = "roll call, no answer needed"


async def main(names: list[str]) -> None:
    """Send the message to each name in turn, and print what became of it."""
    started = time.monotonic()
    async with Session() as mesh:
        for name in names:
            try:
                sent = await mesh.run("chat", "send", TEXT, to=name)
            except UsageError as error:
                print(f"{name}: not sent ({error})")
                continue
            except DeviceError as error:
                print(f"{name}: the device failed ({error})")
                continue
            state = "acknowledged" if sent.data["acked"] else "no acknowledgement"
            print(f"{name}: {state}, {time.monotonic() - started:.0f} s after the start")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
