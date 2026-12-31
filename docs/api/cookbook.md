# The Python cookbook

Complete programs for [the Python interface](README.md). Each program is short, and each
one is a file in the [`examples`](../../examples) directory of the repository. A test of
MeshTerm runs each file against the simulator. Thus a program on this page is a program
that works.

| Program | What it does | What it transmits |
| --- | --- | --- |
| [`heard_nodes.py`](#who-is-on-the-air) | It listens for one minute, then prints each node that the device heard. | Nothing. |
| [`trace_route.py`](#the-route-to-a-node) | It traces the route to one node, and prints the signal of each hop. | One packet. |
| [`roll_call.py`](#a-message-to-several-contacts) | It sends a direct message to each contact that you name. | One message for each name. |
| [`ping_bot.py`](#a-bot-that-answers) | It answers each direct message that says `ping`. | One message for each `ping`. |
| [`station.py`](#a-program-that-runs-for-days) | It logs each message, and it logs the state of the device on a timer. | Nothing. |

The first three programs do their work and end. The last two run until you stop them.

---

## Before you run one

Install the package:

```bash
pip install mesh-term
```

Then copy a program from this page into a file, or get the file from the `examples`
directory.

Each program opens its session with `Session()`. A session with no argument finds your
device as a bare `meshterm` does. Three things can be in the way:

- **The menu is open.** A device talks to one program at a time. Close the menu first.
- **MeshTerm cannot choose a device.** Name the device in the program:
  `Session(port="COM7")` for a serial port, or `Session(ble="AA:BB:CC:DD:EE:FF")` for a
  Bluetooth device. `meshterm devices` lists what is attached.
- **You have no device.** Change the line to `Session(mock=True, home="mesh-test")`. Each
  program on this page runs on the simulator, and each output on this page came from the
  simulator.

[Connecting to a device](README.md#connecting-to-a-device) has the details.

## Who is on the air

`heard_nodes.py` listens for one minute. It counts the adverts of each node, and it keeps
the signal-to-noise ratio of each one. An advert is the packet with which a node tells the
mesh that it is there.

```python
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
```

The simulator sends the adverts of its five nodes many times each second, so the numbers
are large. A real mesh is much quieter:

```console
$ python heard_nodes.py
Observer-Bot             724 adverts, best SNR  15.5 dB
Lakeside BBS             725 adverts, best SNR  14.7 dB
Yagi-Repeater            725 adverts, best SNR  14.6 dB
Local-Repeater           725 adverts, best SNR  14.5 dB
Alice                    724 adverts, best SNR  14.3 dB
```

What to see in it:

- **A stream has no end, so the program gives it one.** `asyncio.wait_for` stops `collect`
  after `LISTEN_S` seconds. When the time is over, the stream closes correctly, and
  `asyncio.TimeoutError` is the normal end.
- **A record is a dictionary.** `packet["node"]["name"]` is `None` when the device has no
  name for the node. Then the program uses the hash of the node.
- **The stream gives each type of packet.** It also gives telemetry readings and the
  packets of the packet log. The program reads `kind` and keeps the adverts.
- **The session stored what it heard.** From the first stream, a session stores each packet
  and each message in its database, as the menu does. After this program, the history of
  MeshTerm has them, and the menu shows them.
- **The results are printed after the block.** The `async with` block closes the
  connection. The program needs the device only while it listens.

The file is [`examples/heard_nodes.py`](../../examples/heard_nodes.py).

## The route to a node

`trace_route.py` runs one command, `trace`. It prints the signal of each hop, and it ends
with the exit status of the command line. Thus a shell script can use it as it uses
`meshterm trace`.

```python
"""Trace the route to one node, and print the signal of each hop.

Run it with ``python trace_route.py Alice``. A trace transmits one packet. The program
ends with the exit status that ``meshterm trace`` gives for the same result.
"""

import asyncio
import sys

from meshterm.api import Error, Session


def label(node: dict) -> str:
    """Return the name of a node, or its hash when it has no name."""
    return node["name"] or node["hash"]


async def main(target: str) -> int:
    """Trace the route to ``target``, print it, and return the exit status."""
    async with Session() as mesh:
        trace = await mesh.run("trace", target=target)
    if trace.nothing_to_report:
        print(f"{target} did not answer")
        return trace.exit_code
    for edge in trace.data["edges"]:
        print(f"{label(edge['from'])} -> {label(edge['to'])}: {edge['snr_db']} dB")
    print(f"{trace.data['hops']} hops in {trace.data['rtt_ms']} ms")
    for note in trace.notes:
        print(note)
    return trace.exit_code


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python trace_route.py NAME")
    try:
        sys.exit(asyncio.run(main(sys.argv[1])))
    except Error as error:
        print(error, file=sys.stderr)
        sys.exit(error.exit_code)
```

```console
$ python trace_route.py Alice
MockCompanion -> Yagi-Repeater: 6.0 dB
Yagi-Repeater -> MockCompanion: 6.0 dB
2 hops in 122.7 ms
Alice can't relay a trace, so the trace turns at Yagi-Repeater (device route)
$ echo $?
0
```

What to see in it:

- **`trace.data` is the document of `meshterm trace --json`.** `edges` has one record for
  each hop, out and back. [The manual](../cli/README.md#meshterm-trace) describes each
  field.
- **A trace that got no reply is not an error.** The radio transmitted, and nothing came
  back. `nothing_to_report` is `True`, and `exit_code` is `5`.
- **`notes` are for a person.** The program prints them and does not read them. Here the
  note tells why the trace turned at the repeater: a companion does not relay a trace.
- **`Error` is the parent of the four errors.** Each error has the exit status of the same
  failure on the command line in `exit_code`: `2` for a command that is not written
  correctly, `3` for no device, `4` for a device that failed.

The file is [`examples/trace_route.py`](../../examples/trace_route.py).

## A message to several contacts

`roll_call.py` sends the same direct message to each contact that you name, one after the
other. It prints which contacts acknowledged the message.

```python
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
```

```console
$ python roll_call.py Alice Nobody-Here Observer-Bot
Alice: acknowledged, 0 s after the start
Nobody-Here: not sent (Invalid value: no contact matches 'Nobody-Here')
Observer-Bot: acknowledged, 5 s after the start
```

What to see in it:

- **The program has no `sleep`, and it is not a burst.** A session keeps 5 seconds between
  two transmissions. The second `run` waited for the time that was left, and then it sent.
- **A `UsageError` costs no air time.** No contact has the name `Nobody-Here`, so nothing
  was transmitted for it, and the next message owed no wait for it.
- **`acked` is the answer of the contact.** `chat send` waits for the acknowledgement of a
  direct message. `False` means that none came in that time. It does not mean that the
  message is lost.
- **A `DeviceError` does not stop the loop.** The program tells you, and it goes to the next
  name. If the connection dropped, the next `run` tries one time to open a new one.

The file is [`examples/roll_call.py`](../../examples/roll_call.py).

## A bot that answers

`ping_bot.py` prints each direct message that the device receives. When a message says
`ping`, the bot answers `pong` and the signal at which it heard the message.

```python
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
```

The simulator sends a direct message from one of its nodes a few times each second, and
none of them says `ping`:

```console
$ python ping_bot.py
Yagi-Repeater: hello from Yagi-Repeater #0
Local-Repeater: hello from Local-Repeater #1
Observer-Bot: hello from Observer-Bot #2
Alice: hello from Alice #3
```

When the contact Alice sends `ping`, the bot adds these two lines:

```console
Alice: ping
  answered
```

What to see in it:

- **One stream gives three types of message.** A channel message has a `channel`. A post
  of a room has an `author`. A direct message has neither, and its `node` is the sender.
- **A message has a key prefix and not a name.** `name_of` looks for the key prefix in the
  document of `contacts`. A session keeps the list of contacts for 90 seconds, so this
  lookup does not read the device for each message.
- **The answer goes to the key prefix.** `to=` takes a name or a key prefix. A device can
  send only to a contact that it has. For a sender that is not a contact, `run` raises
  `UsageError`, and nothing is transmitted.
- **`LinkLost` is a `DeviceError`.** The program lets `LinkLost` go up to `main` before it
  catches the other errors of the device. `main` waits for the device with `reconnect`.
- **A stream that raised `LinkLost` is over.** After `reconnect`, the `while` loop starts
  a new stream.
- **Ctrl-C closes the session.** The `async with` block ends, and the connection closes.
  The last lines of the program only keep the traceback off the terminal.

Two things to know before you leave a bot like this one alone:

- When the bot starts, the device gives it the messages that it kept while no program was
  connected. The bot answers a `ping` that is among them, and that `ping` can be hours old.
- The session keeps 5 seconds between two answers. Ten messages that say `ping` at the
  same moment get their ten answers in approximately 45 seconds.

The file is [`examples/ping_bot.py`](../../examples/ping_bot.py).

## A program that runs for days

`station.py` does two things in one session. One task logs each message that arrives. The
other task reads the state of the device every ten minutes and logs the battery voltage
and the noise floor. When the device goes away, the program waits for it.

```python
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
```

Here `EVERY_S` was one second, to show the two tasks together:

```console
$ python station.py
2026-12-31 01:52:47,706 meshterm: passive monitor recording
2026-12-31 01:52:47,717 meshterm: event hub started
2026-12-31 01:52:47,718 meshterm: chat recording (run 1)
2026-12-31 01:52:47,719 station: message: hello from Yagi-Repeater #0
2026-12-31 01:52:48,037 station: battery 4.1 V, noise floor -110 dBm
2026-12-31 01:52:48,462 station: message: hello from Local-Repeater #1
2026-12-31 01:52:48,959 station: message: hello from Observer-Bot #2
2026-12-31 01:52:49,054 station: battery 4.1 V, noise floor -110 dBm
```

What to see in it:

- **Two tasks share one session.** A device has one command channel, so a session runs
  one command at a time. A `run` that starts while another one runs waits for its turn.
- **One task brings the connection back.** `listen` calls `reconnect`. `report` does not.
  When its command fails because the device is away, it logs the fact, and it tries again
  after the interval.
- **`logging.basicConfig` also shows the log of MeshTerm.** The lines of the logger
  `meshterm` are the log of the session. To see only the warnings of MeshTerm, add
  `logging.getLogger("meshterm").setLevel(logging.WARNING)`.
- **If one task fails, the other one stops.** `asyncio.gather` gives the failure to `main`,
  and the `finally` block cancels the task that still runs.
- **The database grows.** Each command adds one line to the history of runs, and a session
  that listens stores each packet and each message. One `info` every ten minutes is 144
  lines in a day.

A program like this one usually has a device of its own. Then give it a directory of its
own also, for example `Session(home="~/.meshterm-station")`, so that your menu can run
at the same time with another device.
[Which directory to use](README.md#which-directory-to-use) tells what that changes.

The file is [`examples/station.py`](../../examples/station.py).
