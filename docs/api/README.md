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

> **The interface is provisional.** It is new, and it can change in a later release. The
> changelog will name each change. The command line and its `--json` documents keep the
> promise that they made at version 1.0.0.

- [When to use it](#when-to-use-it)
- [Install](#install)
- [A first program](#a-first-program)
- [The session](#the-session)
- [Running a command](#running-a-command)
- [The answer](#the-answer)
- [When a command fails](#when-a-command-fails)
- [Listening](#listening)
- [When the connection drops](#when-the-connection-drops)
- [What a session does in your program](#what-a-session-does-in-your-program)
- [Transmitting](#transmitting)
- [What the first version does not do](#what-the-first-version-does-not-do)
- [What is stable](#what-is-stable)

---

## When to use it

**For one command, use the command line.** `meshterm contacts --json` works from each
language and from a shell script. It keeps no state, and you do not have to write Python.

**For a program that runs many commands, use a session.** Each run of the command line
opens the connection to the device and closes it again. Over USB that is fast. Over
Bluetooth it takes seconds, each time. A session opens the connection one time.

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

        contacts = await mesh.run("contacts", sort="heard")
        for contact in contacts.data:
            print(contact["node"]["name"], contact["heard_at"])

        await mesh.run("chat", "send", "Hello from Python", channel=0)


asyncio.run(main())
```

The interface is asynchronous. Each command is a coroutine that you `await`, and
`asyncio.run` starts the program.

**Do you not have a device yet?** `Session(mock=True, home="mesh-test")` uses the simulator.
The simulator invents nodes and writes them into the files of its directory. Thus give it
a directory of its own with `home`, so that the invented nodes do not go into your real
contact list.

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

With no argument, a session finds the device as a bare `meshterm` does. It uses the
device that MeshTerm used last, or the only device that is attached.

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
- **An option that you can repeat takes a list**: `type=["companion", "repeater"]`.
- **`None` leaves the option out.** Thus you can pass a value that you may not have.

The options of the whole program are not keywords of `run`. `--port`, `--mock`, and the
others of that type are the arguments of the session. `--json` and `--absolute` have no
meaning here, because the answer is always the document.

A session runs each command of the [command reference](../cli/README.md#command-reference)
but three. `emulate`, `platform`, and `specimen` are about the terminal that they run in,
and a session has no terminal.

### Text from the mesh is safe to pass

A bot repeats what it hears, and a person on the mesh can write anything. On a shell,
`meshterm chat send --help` prints the help and sends nothing. In a session, this call
sends the five characters `--help` as a message:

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
repeat, how a time is written (text, in UTC), and how an absent value is written (`null`,
which is `None` in Python). A contact looks like this:

```python
{
    "node": {
        "name": "Alice",
        "key": "d4e5f6a700000000000000000000000000000000000000000000000000000000",
        "hash": "d4",
        "type": "companion",
        "place": None,
        "self": False,
    },
    "heard_at": "2026-09-08T08:22:41Z",
    "packets": 12,
    "position": None,
}
```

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

Two more cases:

- **A command that asks a question.** On the command line, some commands ask for a value
  that you did not give, for example a password. A session never asks. It raises
  `UsageError`, and you give the value as an option.
- **An exception that is not an `Error`** is a fault, in MeshTerm or in your program. A
  session does not hide it.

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
only what the message carries, so it has a key prefix and not a name. To
answer a direct message, give the key prefix to `--to`. To find the name, look for the key
prefix in the document of `contacts`.

```python
async for message in mesh.messages():
    direct = message["node"] is not None and message["author"] is None
    if direct and message["text"] == "ping":
        await mesh.run("chat", "send", "pong", to=message["node"]["hash"])
```

### A packet

A record of `mesh.packets()` is one line of `meshterm monitor --json`.
[The manual of the command line](../cli/README.md#meshterm-monitor) describes each field.

```python
async for packet in mesh.packets():
    print(packet["node"]["name"], packet["kind"], packet["snr_db"])
```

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

Two more facts:

- **Without `reconnect`, the next `run` tries one time to open a new connection.** If the
  device is still away, it raises `NoDevice`.
- **A command that restarts the device** (`config reboot`) answers as usual. Then the
  session lets go of the connection, and each open stream raises `LinkLost`. Call
  `reconnect`, which waits for the board to start again.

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
  ends, and the directory is free again.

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

The two times are the preferences `trace_cooldown_s` and `flood_advert_cooldown_s`. You
can change them with `meshterm preferences set`, between a tenth of a second and one
minute for the first. Before you make the time shorter, think of the other people on the
mesh.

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
