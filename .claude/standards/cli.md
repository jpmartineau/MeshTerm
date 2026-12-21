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
  grows a `report()` method and `TuiUi` never sees one.
- **Streaming is a second, narrower seam** and deliberately not the general path:
  `monitor` and `chat listen` run until a window closes, so their answer cannot be a value
  handed back at the end. They open `renderers.stream(...)` and emit one typed row per
  record. Two commands use it; anything that can build a whole report builds one.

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
