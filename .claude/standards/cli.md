# The command line — the two faces in full

Moved out of [CLAUDE.md](../../CLAUDE.md) so it does not load in every session. Same
voice, same authority: this file is the standard, and CLAUDE.md carries a pointer to
it. Read it before you add a command, a column, or an output format.


`exit_code` already worked this way — the tool states it, the boundary turns it into a
process status, no tool calls `sys.exit`. The answer travels the same way now. A tool that
*prints* its answer has given it away: it is rendered and gone by the time anything could
offer it in another format, which is why `--json` reached two commands out of twenty and
stopped, each one growing an `if ctx.json_output:` branch above the rendering that restated
the whole answer in a dialect nobody else could reuse.

- `ui/report.py` — `Listing` (records) and `Facts` (one thing, key by key). **A row holds
  the typed value** (`6.0`, `None`, a `datetime`), never a formatted cell; each `Column`
  carries both projections, a plain `Lane` and a JSON function. A `Facts` block also covers
  the one-scalar answer, through `shape=BARE` (`config get` prints its value alone because
  the caller named the key) and the acknowledgement, through `shape=SILENT`.
- `ui/fields.py` — **the shared shapes, one constructor per concept**: `node`, `channel`,
  `position`, `route`, `spec`, `when`, `instant`, `snr`, `flag`, `free`. A listing that
  mentions a node asks for `fields.node`, so every document speaks the same six-key object
  and every listing names its lanes the same way — by construction, not by review.
  `fields.node` is the one that earns the design: **one machine key expands to as many
  plain columns as the surface has room for**, four in `contacts` and one in a hop table.
- `ui/renderers.py` — `PlainRenderer` and `JsonRenderer`, chosen by `ctx.output`.
  **A third format is a new renderer and nothing else**: no tool is touched, no report
  changes. `ctx.output` is an `OutputFormat`, never a boolean, because the boolean was
  already being asked questions it could not answer.
- `ToolResult.report` is `None` for the menu path and for a feature with no scripted face
  (the map, the dashboard). It is **not** `summary`: that is the run log's record of what an
  invocation did, written to the `runs` table on every execution, and folding a five-hour
  `monitor` capture into it would be the price of one field fewer.
- **`ui/surface.py` is untouched by all of this.** `PlainUi`/`TuiUi` is the *menu-vs-terminal*
  split and stays exactly what it is; a report is **returned**, not shown, so `ctx.ui` never
  grows a `report()` method and `TuiUi` never sees one. (`QuietUi` is the third surface,
  for a session: see **The session** at the end.)
- **Streaming is a second, narrower seam** and deliberately not the general path:
  `monitor` and `chat listen` run until a window closes, so their answer cannot be a value
  handed back at the end. They open `renderers.stream(...)` and emit one typed row per
  record. Two commands use it; anything that can build a whole report builds one.
  **A command that listens runs its window inside `async with ctx.listening():`** — the
  one block that starts `ctx.monitor` and `ctx.chat` together (whichever the command
  prints), stops only what it started, and lets each service `settle` (store what the hub
  already gave) before it stops it. Never `ctx.events.start()` alone: once the hub runs,
  its pump drains the companion's queue, the companion gives a message once, and a message
  nothing stored is gone for the menu too. `monitor` did exactly that until 2026-12-31.
  The command subscribes to the hub **before** it enters the block, so it prints what
  arrives with the start (the companion's backlog).

#### The plain face — for a person at a prompt

It is still a Unix utility's output — one record per line, no colour, no frames, stdout is
the answer, the exit status is half the report — but every rule that existed *only* to make
splitting safe has gone, because splitting is the machine face's job now.
`meshterm/ui/script.py` is the whole vocabulary and carries the reasoning; the rules:

- **Alignment is the delimiter.** A name is bare (`script.name`). The *escaping* under the
  quoting stays and always will (`script._escaped`): a node broadcasts its own name and a
  stranger fills in a message body, and neither may end the record it sits in.
- **A time is an age** — `now`, `5m`, `3h`, `never` (`script.age`, delegating to
  `widgets.format_age` so the two faces cannot drift). An absolute instant survives where
  the instant *is* the fact (`script.stamp`, `fields.instant`): the device clock, an
  appointment set with `--at`, a live capture's own `TIME`, every column under `--absolute`.
  `--absolute` is an override of the `cli_time_format` **preference**, not a switch beside
  it — behaviour belongs in the registry.
- **A route is drawn and a path is typed.** `script.route` joins hops with ` → `; a hop is
  `Name (hash)`, or whichever half is known, never an empty `()`. `script.spec` is the
  comma-joined hex `--path` takes back, and it is the one line on either face that
  round-trips, so nothing creeps into it. **Our own node is a hop like any other** — the
  menu's `★` says "you already know who this is", which is true of the reader and false of
  whoever opens the file afterwards.
- **`unknown` is a word and `-` is an absence.** `script.NONE` is the one token for absent;
  `never` is a *value* (a node not yet heard is a fact). A node type stays the word
  `repeater` — a monochrome `▲` would need a legend and the CLI has no legends.
- **A live stream pins its lanes** (`script.stream`), because a capture cannot measure
  columns it has not seen. A value wider than its lane overruns and pushes the row right;
  nothing is elided, and the one unbounded field goes **last** so it can push nothing.
- **A value that round-trips is untouchable.** `config show` prints what `config set` takes
  — an enum's number, `""` for an empty string — and gains nothing cosmetic. `fields.rendered`
  carries the typed value beside the text its own spec produced, so neither face parses the
  other's output.
- **No wrapping, with one exception**: the four written pages (`about`, `about-author`,
  `discord`, `support`) draw on a `script.PAGE_WIDTH` console. The no-wrap rule exists so a
  *record* is never split with its fields under the wrong headings; a paragraph has no
  fields, and unwrapped it is a 600-cell line no terminal can read. **Never wrap a listing.**
- **stdout is the answer; everything else is stderr** — errors (`meshterm: what went
  wrong`), progress bars, log records, `ui.ack`, and a `ToolResult.message`. The last two
  used to be dropped; stderr keeps the promise the dropping was made to keep (a redirect
  catches only the answer) while giving the person at the prompt back their ✓ and their
  count. `script.stderr_console()` stops wrapping off a terminal, because a sentence folded
  at 80 columns is a sentence `grep` cannot find.

#### The JSON face — the machine contract

`--json` prints **the answer itself**, and the report a caller needs is still `$?`.

- **No envelope.** An array for a listing, an object for a set of facts, so
  `contacts --json | jq '.[].node.name'` reads what it looks like. A multi-block report is
  one object: each `Listing` under its own key, each `Facts` merged at the top level.
- **One compact line, `\n`-terminated**, UTF-8 with no ASCII escaping, keys in the order the
  report declares them. A stream is one document per record, **all the same shape** — no
  discriminator, because every reader would pay for it and only a stream would use it.
- **Absent is `null`, never an omitted key**, and typed values throughout: `9` not `"9"`,
  `false` not `"false"`, a body raw and unescaped. `unknown` becomes `null`; a consumer
  already has one spelling for "nothing here".
- **Timestamps are UTC, RFC 3339, `Z`, to the second** — twenty characters, so string
  comparison is time comparison. `--absolute` does not touch this: a local offset is a fact
  about the machine that ran the command, not about the event.
- **A numeric field carries its unit in its key** (`snr_db`, `uptime_s`, `rtt_ms`), never in
  its value, and a key/hash is lowercase hex. **A key is never truncated** — a truncated key
  cannot go back into `--to` or `--path`, so a short id is a `hash`.
- **`--json` changes the rendering, never the report.** Same exit status, same records. An
  empty result prints its empty document (`[]`, or the object with its `null`s) **and still
  exits 5**; a failure prints **nothing on stdout** and keeps its sentence on stderr.
- **"Prints nothing" is never a legitimate JSON answer.** A command whose plain face is
  silent (`config advert`, `channels join`, `courier cancel`) still emits what it did.
- **A command with no data face refuses, loudly.** `--json specimen` is a usage error (exit
  2): its output *is* the colour, and a document of it would be a lie or an empty gesture.
  So is `--json` with no subcommand. The map, the dashboard, the live feed, the watchtower
  and the mesh walk have no subcommand to refuse from, and that stays the honest answer
  rather than a degraded one.

#### The session — a third reader, no third vocabulary

`meshterm/api.py` is for a program in the same process that stays connected: a bot, a
bridge. It is deliberately not a second API beside the command line. **It is the command
line, held open**, and every rule below exists so the two cannot drift.

- **`Session.run(*words, **options)` takes the CLI's own words.** Positional words are the
  command path and its arguments; a keyword is a long option (`dry_run=True` →
  `--dry-run`, a trailing `_` for a Python keyword, `False` → the `--no-…` form where one
  exists, a list for a repeatable option, `None` omitted). The words go to **the
  subcommand's own Click command** (`typer.main.get_command(cli.app)`, walked to the leaf,
  `main(standalone_mode=False)`), inside `cli.parsed_commands()`, where
  `run_tool_command` records `(tool, params)` instead of running them. So the option
  checks, the defaults and the "pass exactly one of" refusals are the CLI's, by
  construction. **Never add a method, a wrapper or a table to `api.py` for one command**:
  a command that is awkward to call from Python is a command whose CLI is awkward.
- **Remote text can never become an option.** Options are emitted first and joined to
  their value (`--to=value`), then `--`, then the arguments. A bot repeats what the mesh
  said; `run("chat", "send", "--help", channel=0)` sends `--help`. `test_api` pins three
  inventory facts that keep this true — every option has a long name, takes one value,
  and a switch that is on by default has an off form. A new option that breaks one fails
  there, before a caller finds it.
- **The answer is `renderers.as_data(report)`**: the document `--json` prints, read back
  with `json.loads` from the text `renderers.encoded` wrote — not built a second time, so
  times are the same strings and absent is the same `None`. `Answer` adds `exit_code` (0
  or 5; `nothing_to_report`), the closing `message`, and the `notes` a tool said through
  `ctx.ui`, all plain text and all for people. Typed results (a `datetime`, a dataclass
  per command) are deliberately out: they would be a second contract to keep.
- **A failure is one of four errors** — `Failure` 1, `UsageError` 2, `NoDevice` 3,
  `DeviceError` 4 — mapped exactly as `run_tool_command` maps them, and "nothing to
  report" is an answer, never an error. `LinkLost` is a `DeviceError`; the session calls
  `ctx.release_link()` on it so the next `run` reconnects instead of talking to a dead
  device. A tool that *returns* a failing status with a document (the sweep) raises with
  `error.answer` set. Anything else propagates untouched: a bug must look like a bug.
- **A session is a guest in somebody else's process.** It prints nothing (`QuietUi` keeps
  notes, disables progress, and raises `PromptRefused` for any question; the context's
  console writes to nowhere), never calls `configure_logging` (a `NullHandler` on the
  `meshterm` logger and nothing else), and undoes what it set at close: the instance
  lock, the installed preferences, `transmit_gate.paced`. A tool that writes to
  `sys.stdout`/`sys.stderr` directly, rather than through `ctx.console` or `ctx.ui`,
  breaks this for every caller — `test_a_session_prints_nothing` is the gate.
  **A library under us that reports to the event loop is ours to catch**: a serial port
  that disappears is reported by its transport to `loop.call_exception_handler`, never to
  a caller, and the default handler ends on stderr in a program with no logging (found on
  hardware, 2026-12-30). `connection._own_serial_errors` takes the reports about a port
  MeshTerm holds, logs one line, and passes every other report to the handler that was
  there; the menu's log loses a traceback for the same event. Never a `NullHandler` on
  the `asyncio` logger: that would also swallow the host's own errors.
- **A session waits for a fact rather than answer with an old one.** The device-state
  cache is stale-while-revalidate for the menu (a screen never waits); held open for days,
  that makes `contacts` as old as the call before it. A session sets
  `ctx.devstate.stale_while_revalidate = False`: past its TTL (contacts 90 s, self-info
  60 s) a read waits for the device, and nothing reads in the background outside the
  session's turn. The TTLs stay — a fresh read per command would cost a BLE session
  seconds each time — so "the `--json` document" means that document, at most one TTL old,
  and the guide says so. Facts only a write changes stay cached, which is why a session's
  `info` can count the channels where the one-shot CLI answers `null`.
- **One per process, one caller at a time.** Preferences, the platform and the transmit
  clock are process globals, so a second open session is refused. Everything a session
  does with its device takes the same turn (`Session._turn`, one `asyncio.Lock`): a
  command, the start of a stream, a reconnect, and the watch when it lets go of a dead
  link. No courier, no advert schedule, no Watchtower: those stay the menu's.
- **It holds the directory like the menu does** (`hold_instance_lock`), because it is
  long-lived and the JSON stores are rewritten whole. One-shot CLI commands still do not.
- **It paces itself.** With `paced` on, every send method waits out the cooldown in
  `transmit_gate.turn()` before it transmits, where the menu shows a countdown. A loop of
  ten sends takes forty-five seconds on purpose.
- **Commands the CLI module defines itself are refused** (`emulate`, `platform`,
  `specimen`): they are about a terminal, state no report, and read `cli._state`. The
  session finds them by rule (the callback's module), and `test_api` pins the three.
- **The two streams are the CLI's two streams, as methods.** `packets()` is `monitor`'s
  record and `messages()` is `chat listen`'s, each an async generator of plain dicts.
  The row is built by the tool's own function (`tools.monitor.packet_record`,
  `tools.chat.message_record`) against the tool's own `Listing` (`live_packets`,
  `live_messages`) and read back through `renderers.record_as_data`, which is `as_data`
  for the stream seam. A third stream is a third `Listing` and a record builder in its
  tool, never a dict assembled in `api.py`. A stream subscribes to the hub **before** the
  session starts to listen, so it gets what arrives with the start.
- **A session that listens stores, and it listens until it closes.** The first stream
  starts `ctx.monitor` and `ctx.chat` (which starts the hub) — both, whichever stream
  asked. The reason is the message pump: once the hub runs, it drains the companion's
  queue, and the companion gives a message once. A message a session took and did not
  store would be gone for the menu. For the same reason the services are not stopped when
  the last stream closes, and `run` re-asserts them after every command
  (`_keep_listening`: a command that opened a new connection after a drop finds them
  stopped). A session that never opened a stream starts no service and takes no message,
  except for the window of a command that listens (`monitor`, `chat listen`), whose block
  puts back what it found: in a session that listens it stops nothing, and in one that
  does not it stops the hub again, so the companion goes back to keeping its messages.
- **A stream's backlog is bounded** (`_STREAM_BACKLOG`, drop-oldest, one log warning): the
  database has every record, so the bound loses nothing, and an abandoned generator
  cannot grow without limit.
- **A session never plays a sound.** `QuietUi.audible` is `False`, and
  `SoundService.available` asks the context's backend before the platform's answer counts.
  The chat service runs unchanged; the backend is what says nobody is there to hear.
- **The link watch is `services/link_watch.py`, shared with the menu.** The session runs
  `poll_for_disconnect` for its whole life. On a drop: a running command is cancelled and
  raises `LinkLost` (`_watched` races the tool against the drop, and forwards a caller's
  cancellation to the tool's task), every open stream delivers what it holds and then
  raises `LinkLost`, and the context releases the link. `reconnect(timeout=None)` is
  `link_watch.reconnect_when_present` — the presence wait per transport, the fresh BLE
  handle, the retries — and ends with the listening restored; a timeout is `NoDevice`
  with the last refusal. A reboot a command announced (`ctx.announce_reboot`) is consumed
  in `run`: the command answers, the link is released, and the next reconnect settles
  first. **Never write a second poll or a second reconnect loop**: the menu's dialog and
  the session differ only in the two callbacks they pass.

`tests/test_api.py` holds each promise; `tests/test_api_contract.py` is the derived sweep:
every registered one-shot command, once as `--mock --json` and once through a session,
same status and same document shape, and each stream against a line of its command
(`monitor --json`, `chat listen --json`). `docs/api/README.md` is the reader's guide, and
`docs/api/cookbook.md` its complete programs. **A complete program in the cookbook is a
file in `examples/`**, shown verbatim less its SPDX line, and `tests/test_api_examples.py`
runs each one on the simulator (its `Session()` is swapped for a mock session, nothing
else) and fails a file the cookbook does not show as it is, or one no test runs. A
fragment in the guide is checked by hand on the simulator before it goes in: a draft
said `contacts` took `--type`, which it never did, and that `chat send` refused an
over-long message, which it did not do yet.
