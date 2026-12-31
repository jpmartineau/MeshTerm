# The MeshTerm Python interface

MeshTerm has a menu for a person and a command line for a script. It also has a small
Python interface, for a program that stays connected to a companion device. Examples are
a bot, a bridge to another network, and a job that sends a message and then reads what
came back.

The interface is one module, `meshterm.api`, and one idea: **a session runs the commands
of the command line, and it keeps the connection open between them.** There is no second
set of commands to learn. If you know this command:

```bash
meshterm chat send "on my way" --to Alice
```

then you know this call:

```python
await mesh.run("chat", "send", "on my way", to="Alice")
```

The answer is the document that `--json` prints, as Python lists and dictionaries.
[The manual of the command line](../cli/README.md) describes each command and each
document, and what it says is true here.

A session can also [listen](#listening). It gives your program each message and each
packet when it arrives, and it tells your program when the connection to the device drops.

**[The Python cookbook](cookbook.md)** has five complete programs: a bot that answers, a
program that runs for days, and three shorter ones. Each of them runs on the simulator, so
you can try them with no device.

> **The interface is provisional.** It is new, and it can change in a later release. The
> changelog will name each change. The command line and its `--json` documents keep the
> promise that they made at version 1.0.0.

- [When to use it](#when-to-use-it)
- [Install](#install)
- [A first program](#a-first-program)
- [Connecting to a device](#connecting-to-a-device)
- [The session](#the-session)
- [Running a command](#running-a-command)
- [The answer](#the-answer)
- [The documents of the main commands](#the-documents-of-the-main-commands)
- [When a command fails](#when-a-command-fails)
- [Listening](#listening)
- [When the connection drops](#when-the-connection-drops)
- [What a session does in your program](#what-a-session-does-in-your-program)
- [Transmitting](#transmitting)
- [Testing your program](#testing-your-program)
- [When something goes wrong](#when-something-goes-wrong)
- [Reference](#reference)
- [What the first version does not do](#what-the-first-version-does-not-do)
- [What is stable](#what-is-stable)

---

## When to use it

**For one command, use the command line.** `meshterm contacts --json` works from each
language and from a shell script. It keeps no state, and you do not have to write Python.

**For a program that runs many commands, use a session.** Each run of the command line
opens the connection to the device and closes it again. Over USB that is fast. Over
Bluetooth it takes seconds, each time. A session opens the connection one time.

**For a program that reacts to the mesh, use a session.** Only a session can give your
program a message at the moment that it arrives, and only a session can tell your program
that the device went away.

## Install

You need Python 3.10 or newer.

```bash
pip install mesh-term
```

The name of the package is `mesh-term`, with a hyphen. The name that you import is
`meshterm`, with no hyphen. For a radio on the SPI bus of the computer, install
`'mesh-term[spi]'`.

## A first program

```python
import asyncio

from meshterm.api import Session


async def main() -> None:
    async with Session() as mesh:
        info = await mesh.run("info")
        print("connected to", info.data["name"])

        contacts = await mesh.run("contacts", sort="name")
        for contact in contacts.data:
            print(contact["node"]["name"], "-", contact["node"]["type"])

        await mesh.run("chat", "send", "Hello from Python", channel=0)


asyncio.run(main())
```

The interface is asynchronous. Each command is a coroutine that you `await`, and
`asyncio.run` starts the program.

**Do you not have a device yet?** `Session(mock=True, home="mesh-test")` uses the simulator.
The simulator invents nodes and writes them into the files of its directory. Thus give it
a directory of its own with `home`, so that the invented nodes do not go into your real
contact list. With the simulator, the program prints this:

```console
$ python first.py
connected to MockCompanion
Alice - companion
Lakeside BBS - room server
Local-Repeater - repeater
Observer-Bot - companion
Yagi-Repeater - repeater
```

## Connecting to a device

A session with no argument finds the device as a bare `meshterm` does. It uses the device
that MeshTerm used last, or the only device that is attached. A program that runs with
nobody near it must not guess, so name the device:

| The device | The session |
| --- | --- |
| On a serial port (USB) | `Session(port="COM7")` or `Session(port="/dev/ttyACM0")` |
| Over Bluetooth | `Session(ble="AA:BB:CC:DD:EE:FF")` |
| Over Bluetooth, with a pairing PIN | `Session(ble="AA:BB:CC:DD:EE:FF", ble_pin=pin)` |
| On the network | `Session(tcp="192.168.1.50:5000")` |
| A radio on the SPI bus of this computer | `Session(spi=True)` |
| A device profile from `config.toml` | `Session(profile="base")` |
| No hardware, the simulator | `Session(mock=True, home="mesh-test")` |

To find the port or the address, ask the command line one time.
[`meshterm devices`](../cli/README.md#meshterm-devices) lists each serial device that is
attached and each Bluetooth companion in range.

Two things to know:

- **The block opens no connection.** The connection opens at the first command that needs
  the device, or at the first stream. Thus a wrong port or a device that is away is an
  error of that first command (`NoDevice`), and not of the `async with` line.
- **Do not write a PIN in a program.** Read it from the environment, for example with
  `ble_pin=os.environ["MESH_PIN"]`. On Windows and Linux, MeshTerm pairs with the PIN
  itself. On macOS, the system asks for the PIN in a window of its own, and `ble_pin` has
  no effect.

### How long it takes

These times are from the hardware check of this interface: one computer with Windows 11,
and a companion device with 350 contacts. Read them as an order of size. Your times depend
on your device, and most of all on the length of its contact list, because the first
command reads the list.

| What | USB serial | Bluetooth |
| --- | --- | --- |
| The first command, which opens the connection | 1.1 s | 8 s |
| A later `info` | 0.2 s | 0.8 s |
| A later `channels list` | 0.3 s | 1 s |
| `contacts`, from the list that the session keeps | 0.02 s | 0.02 s |
| The first command after `reconnect` | 0.5 s | 5 s |

The same `info` as one run of the command line costs the first line of the table each
time. This difference is the reason for a session.

Three more times, all over Bluetooth. The first connection of a computer to a device with
a PIN also pairs the two, and it took 13 seconds in the place of 8. The session knew that
the device was gone approximately 1 second after the connection dropped. After the device
came back, `reconnect` took 4 seconds.

## The session

Use a session only in an `async with` block. The block opens the files of MeshTerm. The
connection to the device opens at the first command that needs it, and the end of the
block closes it.

The arguments are the global options of the command line. Each has the same meaning as
on the command line:

| Argument | Command line | Meaning |
| --- | --- | --- |
| `port` | `--port` | The serial port of the device. |
| `ble` | `--ble` | The Bluetooth address of the device. |
| `ble_pin` | `--ble-pin` | The pairing PIN of a Bluetooth device, if it has one. |
| `tcp` | `--tcp` | The network address of the device, `host[:port]`. |
| `spi` | `--spi` | `True` to run a node on the radio on the SPI bus of this computer. |
| `profile` | `--profile` | The name of a device profile from `config.toml`. |
| `mock` | `--mock` | `True` to use the simulator and no hardware. |
| `home` | `$MESHTERM_HOME` | The directory for the configuration and the data. |
| `db` | `--db` | The database file. The default is the database in `home`. |

Three rules apply to each session:

- **A session holds its directory.** MeshTerm keeps its lists in memory and writes each
  file again as a whole. Two programs that do this in one directory write over the work
  of each other. Thus a session refuses to open when a menu or another session uses the
  same directory. To run a program beside your own menu, give the program a directory of
  its own: `Session(home="~/.meshterm-bot")`.
- **A device talks to one program at a time.** Close the menu before you start a program
  that uses the same device.
- **One session in each process.** A second session that opens while the first is open is
  refused. Run all your commands through the one session.

### Which directory to use

A session keeps its files in one directory, as the menu does: the database with the
history, the preferences, and the lists, such as the muted nodes and the stored passwords.
The default is the directory of the menu, which is `~/.meshterm` unless `$MESHTERM_HOME`
names another one.
[Where MeshTerm keeps its state](../cli/README.md#where-meshterm-keeps-its-state) lists
each file.

- **Use the default directory** when the program works with your own device in the place
  of the menu. The program then has your history, your preferences, and your stored
  passwords. The menu shows later what the program stored. The menu and the program cannot
  run at the same time.
- **Use a directory of its own** when the program has a device of its own, or when it must
  run while your menu is open. The program starts with an empty history and with the
  default preferences. A message that the program takes from its device goes into the
  database of the program, and your menu does not show it.

## Running a command

`run` takes the words that you type on the command line.

| On the command line | In a session |
| --- | --- |
| `meshterm contacts --sort heard` | `await mesh.run("contacts", sort="heard")` |
| `meshterm trace --target Alice` | `await mesh.run("trace", target="Alice")` |
| `meshterm chat history --channel 0 --limit 20` | `await mesh.run("chat", "history", channel=0, limit=20)` |
| `meshterm chat send "on my way" --to Alice` | `await mesh.run("chat", "send", "on my way", to="Alice")` |
| `meshterm courier queue Alice "back at six" --at 18:30` | `await mesh.run("courier", "queue", "Alice", "back at six", at="18:30")` |
| `meshterm contacts sweep --keep 100 --dry-run` | `await mesh.run("contacts", "sweep", keep=100, dry_run=True)` |
| `meshterm devices --no-ble` | `await mesh.run("devices", ble=False)` |

The rules are few:

- **The positional words are the command and its arguments**, in the order in which you
  type them.
- **Each keyword is a long option**, with an underscore where the option has a dash:
  `dry_run=True` is `--dry-run`. If the name of an option is a word of Python, put an
  underscore at its end. A short option (`-s`) has no keyword, so use its long name.
- **A switch takes `True` or `False`.** `False` gives the `--no-...` form where the
  command has one. In other cases it leaves the switch out.
- **An option that you can repeat takes a list.** `contacts sweep` takes `--type` more
  than one time, so the keyword is `type=["companion", "sensor"]`.
- **`None` leaves the option out.** Thus you can pass a value that you may not have.

The options of the whole program are not keywords of `run`. `--port`, `--mock`, and the
others of that type are the arguments of the session. `--json` and `--absolute` have no
meaning here, because the answer is always the document.

To see the arguments and the options of a command, ask the command line:
`meshterm chat send --help`.

### The commands

A session runs each command of the [command reference](../cli/README.md#command-reference)
but three. `emulate`, `platform`, and `specimen` are about the terminal that they run in,
and a session has no terminal. These are the commands, in the groups of the manual:

| For | Commands | In the manual |
| --- | --- | --- |
| Your own node | `info`, and `config` with `show`, `get`, `set`, `advert`, `sync-clock`, `reboot`, `backup`, `restore`, and more | [`info`](../cli/README.md#meshterm-info), [`config`](../cli/README.md#meshterm-config) |
| The nodes around you | `contacts`, `contacts sweep`, `monitor`, `records`, `clocks`, `hashwidths` | [`contacts`](../cli/README.md#meshterm-contacts), [`monitor`](../cli/README.md#meshterm-monitor), [`records`](../cli/README.md#meshterm-records), [`clocks`](../cli/README.md#meshterm-clocks), [`hashwidths`](../cli/README.md#meshterm-hashwidths) |
| Messages | `chat` with `send`, `history`, `list`, `listen` | [`chat`](../cli/README.md#meshterm-chat) |
| Channels | `channels` with `list`, `add`, `join`, `import`, `export`, `share`, `scope`, `guide`, `clear` | [`channels`](../cli/README.md#meshterm-channels) |
| Rooms | `rooms` with `list`, `join`, `forget` | [`rooms`](../cli/README.md#meshterm-rooms) |
| Muted nodes | `mute` with `add`, `remove`, `list` | [`mute`](../cli/README.md#meshterm-mute) |
| Messages for later | `courier` with `queue`, `list`, `send`, `cancel`, `clear` | [`courier`](../cli/README.md#meshterm-courier) |
| Routes | `trace`, `trace-path`, `tx-optimize`, and `route` and `outbound` with their subcommands | [`trace`](../cli/README.md#meshterm-trace), [`trace-path`](../cli/README.md#meshterm-trace-path), [`route`](../cli/README.md#meshterm-route), [`outbound`](../cli/README.md#meshterm-outbound), [`tx-optimize`](../cli/README.md#meshterm-tx-optimize) |
| Nodes that you manage | `repeater-admin`, `regions`, `forget-admin-passwords` | [`repeater-admin`](../cli/README.md#meshterm-repeater-admin), [`regions`](../cli/README.md#meshterm-regions) |
| The devices of this computer | `devices` | [`devices`](../cli/README.md#meshterm-devices) |
| MeshTerm | `preferences` with `show`, `get`, `set`, `reset`, and `diagnostics` | [`preferences`](../cli/README.md#meshterm-preferences), [`diagnostics`](../cli/README.md#meshterm-diagnostics) |

A new command of the command line is a command of a session on the same day. The
interface has no list of its own to bring up to date.

### Text from the mesh is safe to pass

A bot repeats what it hears, and a person on the mesh can write anything. On a shell,
`meshterm chat send --help` prints the help and sends nothing. In a session, this call
sends the six characters `--help` as a message:

```python
await mesh.run("chat", "send", "--help", channel=0)
```

**A positional word is never read as an option, and the value of a keyword is never read
as an option.** You do not have to examine or quote the text that you pass.

## The answer

`run` returns an `Answer`. It has four attributes:

| Attribute | What it is |
| --- | --- |
| `data` | The document of the command. It is exactly the value that `json.loads` gives for the output of the same command with `--json`: a list for a listing, a dictionary for the facts about one thing. It is `None` for a command that has no document. |
| `nothing_to_report` | `True` when the command ran correctly and found nothing: an empty list, a conversation with no messages, a trace that got no reply. This is not an error. |
| `message` | The closing line of the command, as plain text, or `None`. |
| `notes` | The other lines that the command said while it ran, as a tuple of plain text. |

[The JSON face](../cli/README.md#the-json-face) describes the documents: which shapes
repeat, how a time is written, and how an absent value is written (`null`, which is `None`
in Python). [The documents of the main commands](#the-documents-of-the-main-commands)
shows the documents that a program uses most.

Ask about an empty result. Do not catch it:

```python
history = await mesh.run("chat", "history", to="Alice")
if history.nothing_to_report:
    print("no messages yet")
```

`message` and `notes` are the lines that the command line prints on stderr. They are for
a person or for a log. Their words can change in each release, so do not write a program
that reads them. Each fact that a program needs is in `data`.

`exit_code` is also there, for a program that already works with the
[exit statuses](../cli/README.md#exit-status) of the command line. It is `0`, or `5` for
nothing to report.

### Times and units

A time in a document is text, in UTC, in the form `2026-09-08T08:22:41Z`. The name of its
field ends in `_at`. This function changes it into a `datetime`:

```python
from datetime import datetime


def when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))
```

Python 3.11 and newer read the `Z` without the `replace`. Python 3.10 does not.

A quantity is a number, and its unit is at the end of the name of its field: `uptime_s` is
in seconds, `rtt_ms` in milliseconds, `snr_db` in decibels, and `battery_v` in volts.

### The shape of a node

Each document names a node in the same way, with the `node` shape:

```python
{
    "name": "Alice",
    "key": "d4e5f6a700000000000000000000000000000000000000000000000000000000",
    "hash": "d4",
    "type": "companion",
    "place": None,
    "self": False,
}
```

A document fills in only what its command knows, and each other field is `None`. `hash`
is a key prefix, and its length depends on the document: a list of contacts gives the
bytes that the mesh routes on, and a received message gives the longer prefix that the
message carries. Thus do not compare two values of `hash`. To know whether a `hash` and a
full `key` are the same node, ask whether the key starts with the hash:

```python
contact["node"]["key"].startswith(message["node"]["hash"])
```

### How current an answer is

A command on the command line starts with nothing, so it reads each fact from the device.
A session stays connected, and it keeps two facts for a short time, so that each command
does not wait for them again:

- The list of contacts of the device, for 90 seconds.
- The facts of your own node (its name, its radio settings, its position), for 60 seconds.

After that time, the next command that needs the fact reads the device again and waits
for the answer. A command of the session that changes a fact removes the copy at once.

Thus the document of `contacts` can be 90 seconds old: a node that the device added one
minute ago can be absent from it. A session reads each other value when the command runs.

A session also remembers the channels of the device until a command changes them. Thus
`info` gives the number of channels after a command of the session read them, for example
`channels list`. On the command line, that field is always `null`.

## The documents of the main commands

These are the documents that a program uses most, as `data` gives them. Each one came from
a session on the simulator. The manual of the command line has the table of the fields of
each one.

### `info`

The facts of your own node, and the counters of its radio.

```python
info = await mesh.run("info")
```

```python
{
    "name": "MockCompanion",
    "public_key": "0000000000000000000000000000000000000000000000000000000000000000",
    "role": "companion",
    "model": "MeshCore Simulator",
    "firmware": "mock mock",
    "protocol_version": 12,
    "place": None,
    "flood_scope": "",
    "flood_scope_key": None,
    "preset": None,
    "site": None,
    "outbound_paths": None,
    "kept_routes": None,
    "battery_v": 4.1,
    "storage_used_kb": 128,
    "storage_total_kb": 1024,
    "contacts": 5,
    "max_contacts": 300,
    "channels": None,
    "max_channels": 8,
    "clock_at": "2026-12-31T06:38:51Z",
    "clock_drift_s": -125,
    "uptime_s": 93784,
    "queue_len": 0,
    "firmware_errors": 0,
    "noise_floor_dbm": -110,
    "last_rssi_dbm": -62,
    "last_snr_db": 9.5,
    "tx_air_s": 42,
    "rx_air_s": 360,
    "packets_sent": 210,
    "packets_sent_flood": 40,
    "packets_sent_direct": 170,
    "packets_received": 1234,
    "packets_received_flood": 900,
    "packets_received_direct": 334,
    "receive_errors": 3,
    "telemetry": [
        {"channel": 0, "name": "voltage", "value": 4.1, "unit": "V"},
        # and one for each other reading of the device
    ],
    "settings": [
        {"key": "name", "value": "MockCompanion", "type": "str", "label": None, "redacted": False},
        # and one for each other setting of the radio
    ],
}
```

`clock_drift_s` is the clock of the device less the clock of the computer. A negative
number is a device clock that is behind. `config sync-clock` sets the clock of the device.
[`meshterm info`](../cli/README.md#meshterm-info) describes each field.

### `contacts`

The contacts of the device, one record for each.

```python
contacts = await mesh.run("contacts", sort="heard")
```

```python
[
    {
        "node": {
            "name": "Alice",
            "key": "d4e5f6a700000000000000000000000000000000000000000000000000000000",
            "hash": "d4",
            "type": "companion",
            "place": None,
            "self": False,
        },
        "heard_at": "2026-12-31T06:48:04Z",
        "packets": None,
        "position": None,
    },
    # and one for each other contact
]
```

`heard_at` is `None` for a contact that was never heard. `packets` is the number of
packets of the node in the history of MeshTerm, and `None` when the history has none.
`position` is `{"lat": 45.5019, "lon": -73.5674}` for a node that advertises where it is.
`type` is `"companion"`, `"repeater"`, `"room server"`, or `"sensor"`. The one option is
`sort`, which takes `heard`, `name`, `packets`, `place`, or `hash`.
[`meshterm contacts`](../cli/README.md#meshterm-contacts) describes each field.

### `chat send`

One message, to a contact or on a channel. Give exactly one of `to` and `channel`.

```python
sent = await mesh.run("chat", "send", "are you there?", to="Alice")
```

```python
{
    "kind": "direct",
    "node": {
        "name": "Alice",
        "key": "d4e5f6a700000000000000000000000000000000000000000000000000000000",
        "hash": "d4e5f6a7",
        "type": "companion",
        "place": None,
        "self": False,
    },
    "channel": None,
    "sent": True,
    "acked": True,
    "scope": None,
}
```

`to` takes the name of a contact or a key prefix. The command waits for the
acknowledgement of a direct message, and `acked` is `True` or `False`. On a channel, there
is no acknowledgement, and `acked` is `None`:

```python
sent = await mesh.run("chat", "send", "hello", channel=0)
```

```python
{
    "kind": "channel",
    "node": None,
    "channel": {"slot": 0, "name": "#0", "public": True, "hash": None},
    "sent": True,
    "acked": None,
    "scope": {"state": "unscoped", "region": None, "code": None},
}
```

**A message has a limit of length.** A direct message holds 150 bytes of UTF-8, and a
channel message holds 130. A device discards a longer message and gives no error. Thus
`chat send` refuses a longer message with a `UsageError`, and nothing is transmitted. The
count is in bytes: an accented letter is two bytes, and an emoji is four. A program that
sends text which it did not write, for example a bot, must make the text fit first:

```python
def fit(text: str, limit: int = 130) -> str:
    """Cut a text at the limit, and never in the middle of a character."""
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")
```

[`meshterm chat`](../cli/README.md#meshterm-chat) describes each field.

### `chat history`

The stored messages of one conversation, the oldest first.

```python
history = await mesh.run("chat", "history", to="Alice", limit=20)
```

```python
[
    {
        "created_at": "2026-12-31T06:48:04Z",
        "received_at": "2026-12-31T06:48:04Z",
        "clock_corrected": False,
        "direction": "in",
        "node": {"name": None, "key": None, "hash": "d4e5f6a7", "type": None, "place": None, "self": False},
        "channel": None,
        "author": None,
        "snr_db": 5.3,
        "text": "hello from Alice #3",
        "acked": None,
        "heard": None,
        "heard_by": None,
    },
    {
        "created_at": "2026-12-31T06:40:56Z",
        "received_at": None,
        "clock_corrected": False,
        "direction": "out",
        "node": {"name": "Alice", "key": None, "hash": "d4e5f6a7", "type": None, "place": None, "self": False},
        "channel": None,
        "author": None,
        "snr_db": None,
        "text": "are you there?",
        "acked": True,
        "heard": None,
        "heard_by": None,
    },
]
```

`direction` is `"in"` or `"out"`. `created_at` is the time that the sender wrote, by its
own clock, and `received_at` is the time at which your device gave the message to
MeshTerm. `clock_corrected` is `True` when the clock of the sender was wrong. For the
history of a channel, give `channel=0` in the place of `to`.

The history is what the database of the session has. It has the messages that a session
or the menu stored in the same directory. It does not read old messages from the device,
because the device keeps none after it gave them.

### `chat list`

One record for each conversation: each contact, each channel, and each room.

```python
conversations = await mesh.run("chat", "list")
```

```python
[
    {
        "kind": "direct",
        "channel": None,
        "node": {
            "name": "Yagi-Repeater",
            "key": "a1b2c3d400000000000000000000000000000000000000000000000000000000",
            "hash": "a1b2c3d4",
            "type": "repeater",
            "place": None,
            "self": False,
        },
        "unread": 0,
        "last_message_at": None,
        "last_text": None,
    },
    # and one for each other conversation
]
```

### `channels list`

The channels of the device. `slot` is the number that `chat send` takes in `channel`.

```python
channels = await mesh.run("channels", "list")
```

```python
[
    {"slot": 0, "name": "Public", "type": "public", "hash": "11", "scope": None},
    # and one for each other channel
]
```

A stream names a channel by its slot only. To show the name of the channel of a received
message, read this document one time and keep a dictionary from `slot` to `name`.
[`meshterm channels`](../cli/README.md#meshterm-channels) describes each field.

### `trace`

One walk to a node and back, with the signal of each hop.

```python
trace = await mesh.run("trace", target="Alice")
```

```python
{
    "target": "Alice",
    "path": "a1",
    "success": True,
    "hops": 2,
    "min_snr_db": 6.0,
    "rtt_ms": 122.7,
    "tx_dbm": 20,
    "hash_bytes": 1,
    "route": [
        {"name": "MockCompanion", "key": None, "hash": "00", "type": None, "place": None, "self": True},
        {"name": "Yagi-Repeater", "key": None, "hash": "a1", "type": None, "place": None, "self": False},
        {"name": "MockCompanion", "key": None, "hash": "00", "type": None, "place": None, "self": True},
    ],
    "edges": [
        {"index": 0, "from": {...}, "to": {...}, "snr_db": 6.0},
        {"index": 1, "from": {...}, "to": {...}, "snr_db": 6.0},
    ],
}
```

`route` is each node of the walk, in order, and `edges` is each hop between two of them.
The `from` and the `to` of an edge are `node` shapes. A trace that got no reply has
`success` at `False`, and its answer says `nothing_to_report`. A trace transmits, so the
session can make it wait (refer to [Transmitting](#transmitting)).
[`meshterm trace`](../cli/README.md#meshterm-trace) describes each field.

### `config get` and `config set`

One setting of the radio.

```python
setting = await mesh.run("config", "get", "radio_freq")
```

```python
{"key": "radio_freq", "value": 869.618, "type": "float", "label": None, "redacted": False}
```

`config show` gives the same record for each setting, as a list. `config set` writes one
setting to the device, and it answers with what changed:

```python
changed = await mesh.run("config", "set", "name", "Base-Camp")
```

```python
{"changes": 1, "applied": [{"key": "name", "previous": "MockCompanion", "value": "Base-Camp"}]}
```

A setting that does not exist is a `Failure`, and its message lists the settings that the
device has. [`meshterm config`](../cli/README.md#meshterm-config) describes each setting.

## When a command fails

A command that fails raises an error. There are four, and each one answers the question
"is it useful to try again?" in a different way:

| Error | Exit status | What happened | Try again? |
| --- | --- | --- | --- |
| `UsageError` | `2` | The command is not written correctly: a command or an option that does not exist, a value of the wrong type, an argument that is absent. **Nothing was transmitted.** | No. Correct the call. |
| `NoDevice` | `3` | MeshTerm found no device, or could not choose between several. **Nothing was transmitted.** | After somebody attaches a device, or after the session names one. |
| `DeviceError` | `4` | MeshTerm reached the device, and the operation failed: a command that the device refused, or an answer that did not come in time. | Yes. |
| `Failure` | `1` | The command could not do its work: a setting or a preference that does not exist, a file that cannot be read, a directory that another MeshTerm holds. | No. Change what you asked for. |

`LinkLost` is a `DeviceError` for one case: the connection to the device dropped. The
command that was running did not finish.
[When the connection drops](#when-the-connection-drops) tells what to do next.

All of them are an `Error`, and each has the `exit_code` of the same failure on the
command line.

```python
from meshterm.api import DeviceError, NoDevice, Session, UsageError


async def tell(mesh: Session, name: str, text: str) -> bool:
    """Send a direct message. Return whether the contact acknowledged it."""
    try:
        sent = await mesh.run("chat", "send", text, to=name)
    except UsageError as error:
        print("not sent:", error)  # for example, no contact has this name
        return False
    except NoDevice:
        print("no device is attached")
        return False
    except DeviceError as error:
        print("device trouble, try again later:", error)
        return False
    return sent.data["acked"] is True
```

The text of an error says what was wrong, in the words of the command line:

```python
try:
    await mesh.run("contacts", colour="red")
except UsageError as error:
    print(error)  # contacts has no option --colour
```

Two more cases:

- **A command that asks a question.** On the command line, some commands ask for a value
  that you did not give, for example a password. A session never asks. It raises
  `UsageError`, and you give the value as an option.
- **An exception that is not an `Error`** is a fault, in MeshTerm or in your program. A
  session does not hide it. A `run` outside the `async with` block is one of these: it
  raises `RuntimeError`.

A few commands fail and still have a document. An example is a sweep that could remove
none of the contacts that it selected. For these, the error has the answer in its
`answer` attribute. In each other case that attribute is `None`.

## Listening

A session can give your program what the device hears, at the moment that the device hears
it. There are two streams, and you read each one with an `async for` loop:

```python
async with Session() as mesh:
    async for message in mesh.messages():
        print(message["received_at"], message["text"])
```

The loop waits for the next message. It has no end of its own. Leave it with `break`, or
stop the task that runs it.

| Stream | What it gives |
| --- | --- |
| `mesh.messages()` | Each message that the device receives: a direct message, a channel message, and a post of a room. |
| `mesh.packets()` | Each packet that the device hears: an advert, a telemetry reading, and each packet of the packet log, if the firmware of the device has one. |

A stream transmits nothing. It gives what arrives after the loop starts, and nothing from
the history. For the history, run `chat history`.

You can run a command inside the loop. The records that arrive in that time wait for the
loop to come back.

### A message

```python
{
    "received_at": "2026-09-08T08:30:44Z",
    "node": {"name": None, "key": None, "hash": "d4e5f6a7c8b9", "type": None, "place": None, "self": False},
    "channel": None,
    "author": None,
    "snr_db": 3.9,
    "text": "are you there?",
    "direction": "in",
    "acked": None,
}
```

| Field | Type | Meaning |
| --- | --- | --- |
| `received_at` | timestamp | When the device gave the message to MeshTerm. |
| `node` | object \| null | The sender of a direct message, or the room that sent a post. It is the `node` shape, and only `hash` has a value: a key prefix of the sender. `null` for a channel message. |
| `channel` | object \| null | The channel of a channel message. `slot` is the number of the channel on the device, and `name` is `#` and that number. `null` for each other message. |
| `author` | object \| null | The writer of a post in a room, as a `node` shape with a key prefix in `hash`. `null` for each other message. |
| `snr_db` | number \| null | The signal-to-noise ratio of the reception. |
| `text` | string | The body of the message. A channel message starts with the name of its sender, as in `Alice: are you there?`, because MeshCore sends it that way. |
| `direction` | string | Always `"in"`. |
| `acked` | null | Always `null`. |

A record of `mesh.messages()` is one line of `meshterm chat listen --json`. A record says
only what the message carries, so it has a key prefix and not a name. To answer a direct
message, give the key prefix to `to`. To find the name, look for the key prefix in the
document of `contacts`.

Three types of message come from the one stream. This function tells them apart:

```python
def kind_of(message: dict) -> str:
    if message["channel"] is not None:
        return "channel"
    if message["author"] is not None:
        return "room post"
    return "direct"
```

This loop answers each direct message that says `ping`:

```python
async for message in mesh.messages():
    if kind_of(message) == "direct" and message["text"] == "ping":
        await mesh.run("chat", "send", "pong", to=message["node"]["hash"])
```

[The cookbook](cookbook.md#a-bot-that-answers) has the complete bot, with the name of each
sender and with what to do when the device goes away.

### A packet

```python
{
    "observed_at": "2026-12-31T06:48:04Z",
    "node": {
        "name": "Yagi-Repeater",
        "key": "a1b2c3d400000000000000000000000000000000000000000000000000000000",
        "hash": "a1b2c3d4",
        "type": "repeater",
        "place": None,
        "self": False,
    },
    "kind": "advert",
    "snr_db": 10.6,
    "rssi_dbm": -105.2,
    "position": {"lat": 45.5019, "lon": -73.5674},
    "scope": None,
    "path": None,
}
```

| Field | Type | Meaning |
| --- | --- | --- |
| `observed_at` | timestamp | When the packet arrived. |
| `node` | object | The node that the packet came from, as a `node` shape. `name` is `null` when MeshTerm has no name for it. |
| `kind` | string | The class of the packet: `"advert"`, `"telemetry"`, `"packet"` (a packet of the packet log), `"message"`, or `"ack"`. |
| `snr_db`, `rssi_dbm` | number \| null | The signal of the reception. |
| `position` | object \| null | The latitude and the longitude that the node advertises. |
| `scope` | object \| null | The region that a flood was sent into. |
| `path` | list \| null | The hashes of the repeaters that the packet came through, in order. `[]` is a direct reception, and `null` is a packet that has no path. |

A record of `mesh.packets()` is one line of `meshterm monitor --json`.
[The manual of the command line](../cli/README.md#meshterm-monitor) describes each field
in full.

### Listening for a limited time

A stream has no end, so give it one when you need one. `asyncio.wait_for` stops the loop
after a number of seconds:

```python
async def collect(mesh: Session, packets: list) -> None:
    async for packet in mesh.packets():
        packets.append(packet)


packets: list = []
try:
    await asyncio.wait_for(collect(mesh, packets), 60)
except asyncio.TimeoutError:
    pass  # the 60 seconds are over
```

### Records for another program

A record has only text, numbers, lists, and dictionaries. Thus `json.dumps` writes it with
no more work, and a second program can read the lines:

```python
async for packet in mesh.packets():
    print(json.dumps(packet), flush=True)
```

To read the two streams at the same time, read each one in a task of its own.
[The cookbook](cookbook.md#a-program-that-runs-for-days) shows how two tasks share one
session.

### A session that listens also stores

**From the first stream until the session closes, MeshTerm stores each message and each
packet in its database, as the menu does.** It must do this. A device keeps a message
until a program takes it, and it gives the message one time only. If a session took a
message and did not store it, the menu would never show it.

Thus these things are true for a session that opened a stream:

- `chat history` has each message that a stream gave.
- A message that arrives after you leave the loop is stored and not lost. A later loop
  does not give it. `chat history` does.
- If `mesh.messages()` is the first stream of the session, it also gives the messages
  that the device kept while nothing was connected to it. In each other case, those
  messages are stored, and `chat history` has them.
- Both types are stored, whichever stream you read.

A session that only runs commands stores nothing of what the device hears, and it takes no
message from the device. Two commands are different, because their work is to listen:
`run("monitor", seconds=10)` and `run("chat", "listen", seconds=10)`. Each one listens for
its time, stores each message and each packet that arrives in that time, and then stops.
After it, the device keeps its messages again for the next program that asks.

A stream keeps the records that your loop did not read yet, to a limit of 10,000. Past
that limit, it drops the oldest record. The database still has it.

## When the connection drops

A cable comes out, a battery is empty, a Bluetooth device goes out of range. A session
that stays open for days must know about it.

**A session checks its connection every two seconds.** When the connection is gone, these
things occur in a few seconds:

- A command that is running stops, and `run` raises `LinkLost`.
- Each stream gives the records that it holds, and then raises `LinkLost`.
- The session lets go of the dead connection.

**`await mesh.reconnect()` waits for the device and opens a new connection.** It waits for
as long as the device is away. For a serial device, it waits for the port to come back.
For a Bluetooth device, it listens for the device to advertise again. If the session was
listening, it listens again. A stream that raised `LinkLost` stays over, so start a new
loop.

A program that must not stop looks like this:

```python
import asyncio

from meshterm.api import LinkLost, Session


async def main() -> None:
    async with Session() as mesh:
        while True:
            try:
                async for message in mesh.messages():
                    print(message["text"])
            except LinkLost:
                print("the device is gone, waiting for it")
                await mesh.reconnect()


asyncio.run(main())
```

To put a limit on the wait, give `timeout` in seconds. When the time ends,
`reconnect` raises `NoDevice`:

```python
await mesh.reconnect(timeout=60)
```

Three more facts:

- **Without `reconnect`, the next `run` tries one time to open a new connection.** If the
  device is still away, it raises `NoDevice`.
- **A command that restarts the device** (`config reboot`) answers as usual. Then the
  session lets go of the connection, and each open stream raises `LinkLost`. Call
  `reconnect`, which waits for the board to start again.
- **`reconnect` holds the command channel while it waits.** A `run` from another task
  waits for the device with it, and then it runs.

`LinkLost` does not tell you how much of the command that was running reached the mesh. A
message that you sent may have gone out.

## What a session does in your program

A library that changes the program around it is a bad guest. A session keeps to these
limits:

- **It prints nothing.** The stdout and the stderr of the process are yours. This is
  also true when the cable of the device comes out.
- **It configures no logging.** MeshTerm sends its log records to the Python logger named
  `meshterm`. To see them, configure logging as you do for each other library, for example
  with `logging.basicConfig(level=logging.INFO)`. A session does not write the
  `meshterm.log` file of the menu.
- **It listens only when you ask.** A session that only runs commands hears nothing
  between them. After the first stream, it stores what the device hears (refer to
  [Listening](#a-session-that-listens-also-stores)).
- **It plays no sound.** In the menu, a message that arrives plays a sound. A session
  plays none.
- **It does not do the other work of the menu.** It does not send the queued messages of
  the courier, it sends no scheduled advert, and it sets no clock.
- **It runs one command at a time.** A device has one command channel. If two tasks call
  `run` at the same moment, the second call waits for the first. Use a session from one
  event loop.
- **It puts things back.** When the block ends, the connection is closed, each stream
  ends, and the directory is free again. This is also true when you stop the program with
  Ctrl-C.

The database grows. Each command adds a line to the history of runs, as it does on the
command line, and MeshTerm does not remove old lines. A program that runs a command each
second adds 86,400 lines in a day. A session that listens also stores each packet and
each message, as the menu does.

## Transmitting

Each transmission of your node uses air time, and each other node in range waits for it.
MeshTerm keeps 5 seconds between two transmissions of its own, and 60 seconds between two
flood adverts. In the menu, a countdown makes you wait.

**In a session, `run` does the wait.** A command that transmits too soon after another
does not fail. It waits for the time that is left, sends, and returns. Thus a loop that
sends ten messages takes approximately 45 seconds, and it does not become a burst on the
mesh.

The commands that transmit are those whose work is to send: for example `chat send`,
`trace`, and `config advert`. A command that only reads your own device, such as `info` or
`contacts`, transmits nothing and never waits. Neither does a stream.

The two times are the preferences `trace_cooldown_s` and `flood_advert_cooldown_s`. You
can change them with `meshterm preferences set`, between a tenth of a second and one
minute for the first. Before you make the time shorter, think of the other people on the
mesh.

## Testing your program

The simulator is a device that needs no hardware and no radio. It is the same simulator
that `meshterm --mock` uses, and the tests of MeshTerm run against it. Use it to test your
own program:

```python
import asyncio

from meshterm.api import Session


def test_the_program_finds_alice(tmp_path):
    async def scenario():
        async with Session(mock=True, home=tmp_path) as mesh:
            return await mesh.run("contacts")

    contacts = asyncio.run(scenario())
    assert "Alice" in [contact["node"]["name"] for contact in contacts.data]
```

`tmp_path` is the temporary directory that pytest gives to each test. A directory for each
test keeps the tests apart, and it keeps the invented nodes out of your real files.

The simulator has these things:

| What | In the simulator |
| --- | --- |
| Your own node | `MockCompanion`. |
| The contacts | `Alice` and `Observer-Bot` (companions), `Yagi-Repeater` and `Local-Repeater` (repeaters), and `Lakeside BBS` (a room server). |
| A direct message | Each contact sends `hello from <name> #<number>` in turn, a few times each second. The first one arrives when a stream starts. |
| A packet | An advert and a telemetry reading of each contact, many times each second. |
| A message that you send | The simulator sends nothing on the air. It acknowledges each direct message at once. |
| A trace | It answers each trace. |
| The channels | None, so `channels list` has nothing to report. `chat send` with `channel=0` still works. |

The session still waits 5 seconds between two transmissions, also on the simulator. A test
that sends many messages can make the time short at its start. The preference is stored in
the directory of the test, so it changes nothing for your real mesh:

```python
await mesh.run("preferences", "set", "trace_cooldown_s", "0.1")
```

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| `Failure`: another MeshTerm is using the directory | The menu, or another program, holds the directory of the session. | Close it. Or give the program a directory of its own with `home`. |
| `Failure`: a session is open in this process already | Your program opened a second session. | Run each command through the one session. |
| `RuntimeError`: the session is not open | The program called `run` or a stream outside the `async with` block. | Use the session only inside its block. |
| `NoDevice` from the first command | No device is attached, or several are attached and MeshTerm cannot choose. For Bluetooth: the device does not advertise, or the pairing failed. | Run `meshterm devices`, then name the device in `Session(...)`. Make sure that no other program is connected to it. |
| `UsageError`: the command has no option with that name | A keyword of `run` is not an option of the command. | Read the options with `meshterm <command> --help`. |
| `UsageError`: no contact matches the name | The name is not a contact of the device. A device can send only to a contact that it has. | Read the document of `contacts`. |
| `UsageError`: the message is too long | A direct message holds 150 bytes of UTF-8, and a channel message holds 130. | Make the text shorter. Count its bytes, not its characters. |
| A `run` takes 5 seconds | The command transmits, and the session waited for its turn. | Nothing. Refer to [Transmitting](#transmitting). |
| The loop of a stream prints nothing | No record arrived yet. A stream gives only what arrives after the loop starts. | Wait, or try the program on the simulator, which always has traffic. |
| The program prints nothing at all, and it shows no error | A session prints nothing and configures no logging. | Add `logging.basicConfig(level=logging.INFO)` to see the log of MeshTerm. |
| The document of `contacts` does not have a new contact | A session keeps the list of contacts for 90 seconds. | Read it again after that time. |
| The name of a channel is `#3` in a message | A stream names a channel by its slot. | Read the names one time with `channels list`. |
| The menu does not show a message that the program received | The program has a directory of its own, so the message is in its database. | Refer to [Which directory to use](#which-directory-to-use). |
| `acked` is `None` after `chat send` | The message went to a channel, and a channel has no acknowledgement. | Nothing. `sent` is the answer. |

For a fault of the device or of the connection, the manual of the command line has a
longer list: [When it goes wrong](../cli/README.md#when-it-goes-wrong).

## Reference

Import each name from `meshterm.api`. Import nothing from the other modules of the package.

### `Session`

```python
Session(
    *,
    port: str | None = None,
    ble: str | None = None,
    ble_pin: str | None = None,
    tcp: str | None = None,
    spi: bool = False,
    profile: str | None = None,
    mock: bool = False,
    home: str | os.PathLike | None = None,
    db: str | os.PathLike | None = None,
)
```

Each argument is a keyword. [The session](#the-session) has the meaning of each one. The
constructor opens nothing. Use the session as `async with Session(...) as mesh:`.

The `async with` line raises `UsageError` for arguments that contradict each other (the
simulator with a real device, or the SPI radio with another device) and for a profile that
does not exist. It raises `Failure` when another MeshTerm holds the directory, when a
session is open in the process already, and when `config.toml` cannot be read.

### `Session.run`

```python
await mesh.run(*words: str | float, **options) -> Answer
```

Runs one command and returns its answer. The words are the command and its arguments. A
number is permitted where the command takes a number. The keywords are the long options.
[Running a command](#running-a-command) has the rules.

It raises `UsageError`, `NoDevice`, `DeviceError`, `LinkLost`, or `Failure`. Two calls at
the same moment run one after the other.

### `Session.messages` and `Session.packets`

```python
mesh.messages() -> AsyncIterator[dict]
mesh.packets() -> AsyncIterator[dict]
```

Each call gives a new stream, which you read with `async for`. A stream starts when its
loop starts, and it ends when the loop ends, when the session closes, or with `LinkLost`.
Two streams that are open at the same time each get each record.
[Listening](#listening) has the fields of the records.

### `Session.reconnect`

```python
await mesh.reconnect(*, timeout: float | None = None) -> None
```

Waits for the device, and opens a new connection. With `timeout=None` it waits with no
limit. With a number of seconds, it raises `NoDevice` when the time ends. On a connection
that is alive, it closes the connection and opens a new one, and the open streams
continue.

### `Answer`

| Attribute | Type | |
| --- | --- | --- |
| `data` | list, dict, or `None` | The document of the command. |
| `exit_code` | `int` | `0`, or `5` for nothing to report. |
| `message` | `str` or `None` | The closing line of the command. |
| `notes` | `tuple[str, ...]` | The other lines that the command said. |
| `nothing_to_report` | `bool` | `True` when `exit_code` is `5`. |

An answer cannot be changed.

### The errors

```text
Exception
└── Error                  exit_code, answer
    ├── Failure            exit_code 1
    ├── UsageError         exit_code 2
    ├── NoDevice           exit_code 3
    └── DeviceError        exit_code 4
        └── LinkLost       exit_code 4
```

`str(error)` is the message, for a person. `error.exit_code` is the exit status of the same
failure on the command line. `error.answer` is the `Answer` of a command that failed and
still has a document, and `None` in each other case.

## What the first version does not do

- **It has no method for each command, and no typed result.** The documents are lists
  and dictionaries.
- **It does not do the background work of the menu.** The courier delivers its queue only
  while the menu runs. The same is true for the scheduled adverts and for the Watchtower.
- **It does not tell you when a sent message is acknowledged later.** `chat send` waits
  for the acknowledgement and reports it in `acked`. No stream gives an acknowledgement
  that comes after that wait.
- **`run("monitor", seconds=...)` and `run("chat", "listen", seconds=...)` return no
  document.** On the command line, the records of these two commands are a stream. In a
  session, those streams are `mesh.packets()` and `mesh.messages()`.
- **It has no synchronous form.** Use `asyncio.run`.

## What is stable

These things are the interface, and a release that changes one of them says so in the
changelog:

- The names that `meshterm.api` exports: `Session`, `Answer`, `Error`, `UsageError`,
  `NoDevice`, `DeviceError`, `LinkLost`, and `Failure`.
- The methods of a session: `run`, `messages`, `packets`, and `reconnect`.
- The rules of `run` on this page.
- The link between each error and its exit status.
- The documents, which are the documents of `--json`, and the record of a message on this
  page.

These things are not the interface:

- **Each other module of the package.** `meshterm.core`, `meshterm.tools`, and the rest
  are the inside of the application. They change without a notice. Import nothing but
  `meshterm.api`.
- **The words of an error, of `message`, and of `notes`.** They are for a person.
