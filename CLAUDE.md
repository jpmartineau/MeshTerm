# MeshTerm — working notes for Claude

MeshTerm is a full-featured TUI MeshCore client for your terminal. The UI is a
prompt_toolkit session rendering Rich content (`meshterm/ui/`), tools register into a
menu (`meshterm/tools/`), services run in the background (`meshterm/services/`), and
everything heard is recorded to SQLite (`meshterm/persistence/`).

Run the tests with `python -m pytest -q`. Screens must stay readable at each platform's
`readable_cols` — 72 regular, 53 PicoCalc (see **Platforms** below); the dual-platform
gallery test (`tests/test_gallery.py`) is the enforcement point, and every picocalc-lyra case
is a hard gate.

## Git workflow

Commit directly on `main` — do not create topic branches unless explicitly asked (this
is a solo repo; branches just create divergence to merge back later). Commit freely, but
never `git push` unless explicitly asked in that moment.

## Writing standard: ASD-STE100

Docstrings, code comments, documents, guides, and the changelog are written in ASD-STE100
Simplified Technical English (STE), with Canadian spelling. The rules, the bends that we
permit, and the glossary are in `docs/development/writing-style.md`. Read that file
before you write or change such text, and keep all new text in this style. The glossary
adds to the lexicon below. If a concept has no word in the glossary, choose one word, use
it each time, and add it to the glossary. `tests/test_writing_style.py` finds the marks
that STE does not use (dashes, semicolons, contractions, Latin abbreviations).

These texts are not in STE: the legal text, the written pages in `meshterm/assets/pages/`,
the code of conduct, the fixed description of MeshTerm, the UX strings (they follow the UX
standards below), and this file. This file stays dense on purpose, because it loads in
every session. It keeps some older words that the glossary replaced: in code text and
documents, "the reader" is **the user**, "popup" is **dialog**, "a frame on the stack" is
**a screen on the stack**, and a truncated key is a **key prefix**, never a hash.

## Licensing — what every file and every build carries

- **Every Python file opens with `# SPDX-License-Identifier: Apache-2.0`** (line 2 after a
  shebang). `tests/test_spdx.py` is the gate. Anything under another licence lives beside
  its own text and says so in its header — the GPL-2.0-only console-font script, the
  MeshCore MIT notice beside the XIAO patch — and never enters the distributed package.
- **The map credits OpenStreetMap in the map's own bottom-right corner**
  (`ui/attribution.py`): the full OpenFreeMap line on arrival, `© OpenStreetMap` after the
  first keystroke, `muted`, on both platforms and in the same words. *Which* corner is the
  frame's, not the drawing's, wherever the frame has one — **regular** sets the credit into
  the panel's **bottom border rule**, right-justified, one rule cell before the corner, the
  way a title sits in the top rule (`Screen.bottom_caption` → `frame._panel_box`), so the
  map's cells are untouched; **picocalc-lyra**, whose frame has no bottom rule at all, stamps it
  over the right end of the drawing's last row instead, overprinting what it covers. The
  minimap always stamps. The split is bound once via `platforms.on_platform`, never asked
  per frame. Never a title atom, never a footer character, never a key. The licence and URL
  live on the About page.
- The name and the wordmark are trademarks reserved in `NOTICE`, which Apache §4(d) makes
  every fork carry; `NOTICE` holds only what must travel with a redistribution.

## UX standards

These are binding. Every new screen, dialog, row, or hint follows them; when you touch an
old one that doesn't, bring it along. The enforcement points live in code — build through
them instead of hand-rolling:

- `ui/menus.py` — `exit_rows`, `menu_rows`, `lane_row`, `section_heading`,
  `confirm_discard`, `fit_cells`.
- `ui/markdown.py` — `render_markdown` (THE prose renderer: a page of writing, drawn in
  the language below).
- `ui/widgets.py` — `highlighted_hash` (THE key widget — shows a key, lights its hash),
  `format_ago` (prose ages),
  `format_age` (column ages), `channel_glyph`, `NODE_GLYPHS`, heard-age heat colouring.
- `ui/theme.py` — `name_style`/`node_style` (per-node hues, hash-derived), `snr_style`,
  the `you` white.

### Lexicon — one term per concept

| Term | Meaning |
|---|---|
| node | any device on the mesh — a radio broadcasting packets; roles: companion, repeater, room server, sensor. The umbrella term |
| managed node | a node whose admin password MeshTerm stores (`admin_store`) — the user can log in to it without a prompt. Marked `🔑` (`marks.MANAGED_ICON`, `*` on the PicoCalc) beside the type mark in the Contacts list, the admin picker, and the node page header; the first list on the Clock drift page, under its histogram. The menu section of the admin tools is **Managed nodes** (JP, 2026-11-03; it was "Other nodes") |
| contact | a node your device knows: **discovered** (heard broadcasting, not yet added) or **added** (in the contact list, messageable). Every contact is a node; not every node is a contact |
| archived | a contact a sweep took off the *device*, kept here in full with its key, history and transcripts (`contact_store`, the Archived contacts list). The radio cannot address it, so a chat marks its sender chip `💾` (`marks.ARCHIVED_ICON`, `⌂` on the PicoCalc) where a live contact wears its padlock — the two never meet on a chip: a lock exists to keep a contact *out* of the archive, and where the two can still coincide (a **lock is global**, keyed by the node, while an archive stamp is the device's, so a contact archived on one radio can be locked on a radio that holds it) the archive wins here, since it is what says what *this* radio can do (`ContactPages.locked_keys` subtracts `archived_keys`). A radio can also hand a contact back on its own (an advert, with auto-add on): a device read that reports an archived contact keeps its `archived_at` and adds `returned_at`, so it is live again and the store still knows a sweep took it (the log warns once, the node page carries the `archive` row, and the Archived list no longer holds it). The reverse move is **unarchive** (JP, 2026-11-25), never "restore": that word is MeshTerm's for settings, channels, device routes and the map viewport, and a word that names five things names none |
| stranger | a node that wrote something and that this device holds as **no contact** — a room author whose key prefix matches nothing added, or a channel sender that only ever named itself. The third subject the node page opens on, beside a contact and our own node (`node_detail_screen.Stranger`): the same page, less every row that needs a contact record (no lock, no archive, no delete), since all the rest is read from what MeshTerm overheard and is keyed by node id. Wears `○` and the `not a contact` header note, never a type mark, which would claim to identify what nothing here identified. A stranger with no key at all is the one page whose only row is the mute |
| heard | received from ("last heard", "first heard") — never "seen" in UX text |
| muted | a node the user silenced (`mute_store`, `core/mutes.py`, `mutes.json`). It makes no sound and adds nothing to the unread count **wherever** it writes, and a conversation it shares with others (a channel, a room board) leaves its messages out — a direct chat keeps its transcript, since there is nobody else in it to take a voice out of. The record never changes: an unmute brings every message back. Marked `🙊` (`marks.MUTED_ICON`, `·` on both handhelds, the dot `🔕` already folds to, since no surface mixes the two and an em dash is what a column lane draws for an absent value) in the Contacts list and on the node page's row, never the channel's `🔕`, which is one notification switch and not this. Set on the node page, which `^O` opens for **every** author, contact or **stranger** (`ContactPages.show_writer`), so a channel bot that the device never added is reached from the message it wrote. Never a key of the chat's own (JP, 2026-12-03). Undone on **Muted nodes** (`ui/muted_screen.py`), the third maintenance row of Contacts, where Enter unmutes and the lane adds no chip, Enter being a key both handhelds have. It is the one screen that can show a mute on a non-contact or on a name, since neither has a row or a page anywhere else, and a mute nobody can find is a mute nobody can undo. `core.mutes.muted_entries` resolves the list for both faces, so the menu and `mute list` cannot drift. Addressed **by key**, and by the name a channel sender writes only where no key can place it (JP, 2026-12-03): a name mute matches the sender position alone, never a mention of that name in somebody else's message. A muted contact can still be locked, and an unlocked one is the sweep's best candidate (`ScoreWeights.muted_penalty`, and it forfeits the newcomer grace) |
| key | the full fixed-length value — a node's public key, a channel secret |
| hash | the short derived id — a key's first path-hash-mode bytes (the slice `highlighted_hash` lights), a channel hash, a path hop |
| path | an ordered hop spec you compose or force (`a1,3d,…`) |
| route | the concrete node sequence a trace walked or will walk |
| via | prefix for a packet/message's relay chain |
| location | the coordinates a node advertises (latitude, longitude) — `Set location`, the location preview, ^L locate |
| place | the named area nearest a node's location: a neighbourhood, a village, a peak (`core/places.py`, `services/places.py`). Read as *fine, coarse* (`Villeray, Montréal`); a village, town, city or peak stands alone; a path chip shows the fine part. Found from the map tiles, then Nominatim (`place_source`); a place the user typed wins. Never "location name" |
| region | a named area a repeater relays floods for (`region put yul`); shown bare, never `#yul` — the `#` belongs to key derivation only |
| scope | the region a flood is limited to — a packet's, a channel's send scope, the device's default scope. A direct packet has none. MeshCore's sense and the only one: the menu's This node / Managed nodes / This app sections name *whose* a setting is, never a "scope" |
| unscoped | a plain flood, relayed by any repeater that allows the wildcard `*` |
| room | a room server's message board — what you *join*, read, and *post* to. The node is the *room server*; the people let in are its *members*, at an *access* of member, admin, or read-only. Its two passwords are the *room password* and the *admin password* |
| post | a message on a room's board, filed under its *author*: the key prefix the room signs it with, named by whatever names that key. A room's other traffic (its command replies) shares its key and is never a post |
| Back | leave the current screen/list — Esc's word, and a row's only where leaving is a *choice* (see below) |
| Quit | leave the app (main menu, device splash) — nowhere else |

Node vs contact — the boundary: **node** is the hardware/participant sense — the map,
mesh walk, heard-nodes, relay hops, graph vertices, and node *types* (companion/repeater/room server/
sensor) all speak "node". **Contact** is the saved-identity sense — the Contacts screen,
the courier recipient, anything you *address*. The reception/persistence layer
(`observations.node`, `HeardNode`, `heard_nodes()`, `trace_hops.node`) stays "node"; the
sortable list you pick from is `contactlist.py` (`ContactListScreen`/`ContactRow`/
`ContactsSort`/`contacts_table`). The `contacts` tool lists the device's added contacts.
**Any page that is a table of nodes is that list**, not a hand-drawn one — the Contacts
screen, the Archived/Locked/Muted lists, the Time Machine picker, the courier recipient,
the repeater's neighbours, Clock drift, Hash widths — so a lane, the sort ring, the key lane
at the end and the ←→ pan are declared once (`ContactLane`, one `kind` per vocabulary;
`flag` names the row boolean that turns a value amber, `self_value` the lanes our own node
has a real answer for). A page that **groups** its rows under headings gives them as
`ContactSection`s and keeps the grouping: the sections are the page's landmarks, the sort
works *inside* each one (JP, 2026-12-22), one column header is drawn above the first and
`pinned` for the page, and a section whose rows name no node MeshTerm can open sets
`selectable=False` rather than being drawn in lanes of its own. The exception is a block
whose column is of another kind entirely (Clock drift's `Adverts refused`, whose `UNTIL` is
a date in the future where every other lane measures the past): it keeps its own small
table, in `tail`. **A row with no name sorts after every named row, in both directions**
(JP, 2026-12-22) — the muted `unknown` it draws is the *absence* of a name, never a name
filed under "u", so the unidentified nodes make one block at the end that the eye skips,
ordered by key; the name is also every column's tiebreak, so they sit last in a tie too
(`_ordered`, `widgets.ordered_contacts`, which the static table and the `contacts` CLI
share).

Setting vs preference — the other boundary, three-way and never blurred: a **setting** is
the *radio's* (`core/device_config.py`, read live from the companion, edited on Device
config); a **preference** is *MeshTerm's own behaviour* (`core/preferences.py`, defaults in
code, overrides in `preferences.toml`, edited on the Preferences page — `ctx.preferences`,
or `preferences.current()` where there is no context to reach through); and **config** is
machine setup — paths and device profiles (`core/config.py`, `config.toml`, a text editor
only). A behaviour value belongs in the preference registry, not as a module constant and
not in `config.toml`: a code constant a reader can't reach is a preference nobody has.

What MeshTerm writes, it writes from what it knows: a store reads its file into typed
records and writes back out of *them*, never the raw document it read, so a field no
record knows (retired, or invented by a hand edit) is gone at the next write — every
`*_store.py` and `preferences.toml` work this way, and the settings store keeps only
keys `device_config` still registers, since it offers them back to the radio. And
**a name that leaves is retired for good**, never reused with another meaning, because a
value can outlive its key in a file nobody saved since, and an old `30` that passes a new
spec means something else undetectably. A preference key goes in `preferences.RETIRED`
(loading refuses it; `report_dropped` logs what the next save will drop); a stored field
goes in its record dataclass's own `RETIRED` set — the record is the path, not the leaf.
`tests/test_retired.py` fails any live name found in either. Units live in the name
(`_s`, `_hours`, `_db`), so a changed unit is a new name by construction.

Relative ages: `format_ago` for prose ("now", "5m ago", "never" — never "now ago"),
`format_age` for aligned columns ("now", "5m").

### Navigation — the stack

Navigation is a **strict stack**: entering a screen or a dialog pushes one frame, Esc pops
exactly one, and the frame you land back on is the one you left — same object, so its
cursor, sort, scroll and typed filter are simply still there. Exceptions are added
deliberately, one at a time, and say why in the code.

- A screen that **owns a loop** is a hub, and a hub *stays pushed* for the whole visit:
  `async with session.stay(screen) as visit:` / `while True: x = await visit.result()`.
  One push, one pop, however many rounds. Never pop-and-re-push a screen to give a dialog
  a backdrop — a screen that never left the stack already is one. `run_screen` remains the
  one-shot form: push, await, pop, for a dialog or a prompt.
- A **sub-view nests**; nothing flattens the stack to spare the reader a climb. Two peers
  may open each other (trace ↔ trophy case) and that cycle is fine — ^W is the climb.
- A list whose **content is data** (an editor's staged values, a queue that lost a row)
  refreshes in place with `SelectScreen.replace_items`, which follows the highlighted row
  by value and keeps the filter. Rebuilding the screen is for when the rows it was holding
  a place in are genuinely gone (a purge, a delete) — and then say so.
- **A popup is not a place.** The stack is for *places* — full-frame screens the reader
  is *in* (a menu, a map, a list that is the tool's own page, an editor). A popup
  *informs, confirms, or asks*, and then it is gone: it is never kept pushed as a hub
  under the screen it was gathering for, so Esc from that screen lands where the tool
  was launched from, not on a picker. The test is whether the reader is in it or being
  asked something — a `SelectScreen` can be either (Channels is a place; "node to
  manage" is a question). A question **draws as a box** even when it is the only frame
  on the stack (the main menu is popped while a tool runs, and a lone floating screen
  would otherwise be painted full-frame): `session.select(floating=True)`,
  `session.text(floating=True)`, `session.stay(screen, dialog=True)` — all through
  `TuiSession._floated`, which puts a blank base under it.
- **An entry chain is a stack too.** A flow that asks two or more things in a row runs
  through `menus.run_steps`: each step gets the answers so far (to label itself, and to
  offer its own previous answer as its default) and returns `None` to step back, so Esc
  undoes one step instead of the whole flow. A trailing Cancel/verb confirm is still a
  decision, not a step — its Cancel abandons. Where the steps are *lists to pick from*,
  the chain is **one popup that turns its page** — `menus.run_wizard` over `WizardPage`s
  (`SelectScreen.turn_page`; title `Feature — subject · step 1 of 2`), never two popups
  stacked. Esc on a later page turns back one, with that page's previous answer
  highlighted; the box is popped before whatever the answers were for opens.
- **Esc peels before it leaves.** A screen carrying a find-as-you-type filter treats the
  typed query as the most recent thing the reader entered: the first Esc clears it and the
  screen stays, the second leaves. One rule on all four (`SelectScreen` and everything
  built on it, the path composer, the map, the mesh walk), and the footer says `Esc clear`
  for as long as it is true. Chat is the same shape with a different peelable thing — its
  first Esc unpicks a selected message. It used to be a 2–2 split, which put opposite
  outcomes behind the same keystroke on the same affordance.
- **^W** unwinds every frame back to the main menu, **^Q** asks to quit from anywhere: it
  floats the same confirm the menu's Quit row opens, detached over whatever is up so
  nothing under it stops, and a second ^Q while it asks leaves at once
  (`TuiSession.request_quit`; ^Q sits one key from ^W). Both are answered in
  `TuiSession._dispatch`, and neither is advertised — a global verb has no screen to
  belong to, and the F-key lane has only three free slots per screen — except `^Q quit?`
  on the main menu's own hint, where Esc is inert and the reader looks for the way out.
  On picocalc-lyra that atom rides the title bar's tail (`frame._way_out`), and the menu's lane
  puts the way out on F3: `Quit?` asks, its Shift half F8 `Quit!` leaves without asking
  (`quit_now`, the one door that skips the confirm, and only on the menu). The confirm
  keeps the chip that asked: its F3 reads `Quit!` and sends the same `quit`, which with
  the question up is the leaving — one key pressed twice, as ^Q is.
  `test_navigation` walks every string literal in the package to keep them out of the rest
  of the UI. **^S** is the third global verb (JP, 2026-11-20): it mutes or unmutes the
  sounds (`sound_muted`, `services/sound.py`), answered in `_dispatch` through
  `set_sound_toggle`, shown by the header's 🔊/🔇 and the menu's Sound row above Quit, never
  a chip. The PIN reveal moved from ^S to ^E for it. "No sound" is a *theme*, not the mute.
- **Holding Esc quits**, from anywhere, wherever MeshTerm can tell a key is held
  (`services/hold_to_quit.py`): a front end that reads its own keys (the emulator, both
  devices), or a probe that asks the keyboard whether a terminal's Esc is still down
  (`esc_probe`: `GetAsyncKeyState` on Windows, `EVIOCGKEY` on a readable Linux keyboard).
  There Esc acts on its *release*; a 1 s hold floats `holdquit.HoldQuitDialog`, whose bar
  runs out at 3 s, and engages the app's quiesce (`TuiSession.set_quiesce`: the menu holds
  the transmit lock), given back if the reader lets go. `TuiSession.leave` is the one exit
  that asks nothing: the hold running out and SIGTERM (`leave_on_sigterm`, the menu's on
  every platform) both take it, and a second joins it. macOS and SSH can't see a release,
  so there Esc is unchanged.
- **Esc at the main menu does nothing** but peel a typed filter: the menu is the bottom of
  the stack, so Esc-mashing up to it settles there. Leaving is the Quit row or ^Q, both
  behind the confirm. ^W arms **every frame on the stack**, not just the
  top (`request_pop_all`), stopping at anything modal: a screen opened from a key handler
  — the packet viewer, the chat's delivery paths, a trace path flow — runs in a task no
  navigation frame awaits, so an unwind sent only to the top died there while the hub
  below sat on a `visit.result()` nothing would resolve. Such a flow is launched through
  `session.run_detached`, which absorbs the duplicate `PopToMenu` its task cannot carry;
  the stack is what the unwind actually travels down.
- `modal` is *owning the keyboard* (a prompt, progress, a busy splash); `floating` is only
  *drawn as a box*. They are not the same flag: a select list floats and is not modal, the
  busy splash is modal and does not float. ^W declines to unwind past anything modal.
- A caller tests one thing for "the user left": `CANCEL` (or the `None` that `ui.select`
  folds it to). `POP_ALL` never reaches a caller — the navigation boundary turns it into
  `PopToMenu`, which derives from `BaseException` so it crosses the app's `except Exception`
  tool guards; only the menu loop catches it.

### Screens and lists

- **No screen carries an exit row.** Esc leaves — it is on both platforms' keyboards and
  every footer hint says so — so a row that only repeated it was two lines out of every
  screen (a row in thirteen on the PicoCalc's 26) buying nothing. Lists end on their last
  content row; a hand-drawn action list ends on its last verb. The gallery enforces it:
  no rendered line may be the bare word **Back**.
- The exception is where leaving is a **choice** rather than an exit, which is the same
  rule that keeps a dialog's Cancel button. `exit_rows(staged, …)` draws nothing while
  clean and, once changes are staged, one blank `Separator(" ")` line then
  `✓ Apply n staged changes` over `✗ Back — discard staged changes` — Apply has no key of
  its own, so it needs a visible counterpart naming what the other way out costs. Same
  shape in `ReorderScreen`. A **Quit** row is likewise kept (main menu, device splash):
  it *initiates* the app's terminal action behind a confirm, and on the splash it is the
  only statement that the app can be left at all.
- **An editor has one of two shapes, chosen by who holds the change.** Where MeshTerm
  holds it until told (Device config, Preferences, Repeater admin's settings), edits are
  *staged* and nothing reaches the device until Apply — the `exit_rows` shape above.
  Where the **device** holds each edit live in RAM until its own save command (a
  repeater's region table: every edit takes effect at once, and a reboot undoes whatever
  `region save` did not persist), edits apply immediately and the page is *live, then
  save*: the title counts unsaved edits (`· 2 unsaved`), the page ends on the same
  shape reworded — `✓ Save n changes to the …` over `✗ Back — a reboot undoes them` —
  and Esc with unsaved edits asks first (amber). Never stage what the device already
  holds live: the edits depend on each other there (a region must exist before it can be
  allowed), and a stage would have to re-implement the firmware's rules to order them.
  `ui/region_editor.py` is the reference.
- **A filter never hides what a page does** (JP, 2026-11-22). Find-as-you-type searches a
  list's **data** — the contacts, the settings, the channel slots, the queued messages, the
  records, the alerts, the regions, the paths — and a row that *acts on the page* is not
  data: the `✓ Apply`/`✗ Back` pair, a live page's Save pair, an **Actions** section, an Add
  or New row, a bulk action, a maintenance row (Contacts' `Archive contacts…`,
  `View archived contacts` and `Muted nodes`), a way out of a result list. Those rows carry
  `Choice.always_shown` (`menus.menu_rows(…, always_shown=True)` for a whole section), and
  `SelectScreen._rows` keeps them exactly as it keeps a separator. A filter that hid them
  left Apply, which has no key of its own, reachable only by an Esc that nothing on the
  screen named. The other side of the rule: a list that **is** a menu — the main menu, one
  room's actions, a path's actions, the startup offer — filters every row, because there the
  verbs are the content and the query is how the reader finds one.
- **A cursor clamps at both ends — nothing in the app rolls over.** ↓ off the last row
  and ↑ off the first stay put, in a select list, a hand-drawn action list, a reorder
  list, a dialog's button row, everywhere. The window follows the highlight, so a roll
  hauls the whole list back to the other end and flips its edge markers: the one move
  that reads as the screen changing under you rather than as one step, and held-down
  arrows should settle at an end rather than loop. The exception is a **forward-only key
  with no reverse of its own**, which cycles or it dead-ends — Tab on a button row, and
  the picocalc-lyra F-lane's single-chip advancers (`Sort →`, the node page's tab chip, the
  Time Machine's window chip). Those state it in the code.
- **Edge scroll** — what a clamped arrow does instead, on every page with a highlight,
  screen or dialog. With the highlight on the first selectable row, ↑ scrolls the page up
  a line, and on the last, ↓ scrolls it down, until the page's real top or bottom is in
  view: whatever sits above the first row or below the last (a node's vitals, a list's
  lead-in, a closing note) can always be reached. Home and End go to the page's very top
  and bottom with the highlight. The frame stops following the highlight while a page is
  edge-scrolled, so it may leave the screen — deliberately. **The snap-back** brings it
  home: while it is out of view, a key that would move it toward the window or act on it
  (the arrow pointing at it, Enter, Delete) only brings it back into view, jumping if it
  must, and does nothing else — nothing runs that can't be seen. Any other key ends the
  edge scroll. **No screen says where its edges are**: it lives in `Screen` and the frame,
  and an arrow goes to `handle` like any key — the next paint reads the answer off the
  page (`Screen.note_highlight`), where a highlight on the same line, drawn the same,
  moved nothing, so the page takes the line instead. All a screen supplies is its
  highlight's line in `cursor_line`, which keeping it in view asks of it anyway; with no
  rows, a list's empty state stands in. A page with no highlight (the map, which pans; a
  plain page, whose ↑↓ already scroll) has nothing to edge, and one whose kept line is
  not a highlight the arrows walk — the remote CLI's prompt, ↑↓ recalling history — sets
  `edge_scrolls = False`. **What no arrow walks is page, never a private window.** A
  `ListWindow` is for a list the highlight walks (`fit` takes the highlight, with no
  default), since every row it hides must be one an arrow reaches by walking onto it.
  A log or a results table goes on the page, where the frame scrolls it. The trace
  screen's results were once windowed under its actions: the page came out exactly the
  screen's height, so ↓ on the last action did nothing while `↓ n more` sat under it.
- Grouped-list section headings use `section_heading("Label")` → `── Label ──` in the
  bold `heading` style — the frame title's colour, `title.border` (JP, 2026-10-15) —
  never the `border` grey: a rule in the border's colour reads as
  part of the frame. A heading is words only, never an icon — icons live in rows (JP,
  2026-10-15: Chat's `📡 Channels` and the trophy case's marks came off for a cleaner
  look). A chat's day divider wears the same dress. That is also what makes a heading *sticky* (it pins to the top row while its section
  scrolls, and the ^PgUp/^PgDn jumps step by it), so build them through it — a hand-rolled
  `Separator` is no landmark. Prose written *directly under* a heading (a description of
  what the section holds) is its preamble and pins with it, in order, as each row scrolls
  off; prose after the section's first row labels nothing and never pins.
  A heading is also *spaced*: a blank line goes before it wherever the terminal is at
  least `section_spacing_min_rows` tall (one preference, read through
  `Screen.section_spacing`, which the chat's author and day breaks read too) — never at
  the top, after a blank line, or under another heading or a column header. So don't
  hand-place a `Separator(" ")` before a heading for space: it would show where the
  preference says no. A blank separator there is only ever the seam between two
  *different* lists, each with its own icon column (the region editor's table and its
  actions); the heading then adds no second line.
- Label + description command rows go through `menu_rows` (two cell-aligned lanes,
  description muted). Editor rows (setting/value/description) go through `lane_row`.
- A row that opens further prompts ends with `…`; a row that acts immediately doesn't.
- **A bare-letter shortcut only where nothing is typed.** A screen that filters, finds or
  composes as you type has no free letters, so its verbs are Ctrl chords — one table,
  `session._CTRL_LETTER_CHORDS`, each letter the mnemonic of its action where it can be
  (`^P` paths, `^U` URL, `^L` locate, `^O` open the author's page, `^K` toggle the lock of
  the author or of the Contacts list's highlighted contact, `Lock` on Shift+F2 in both —
  JP, 2026-10-19 — and on an **archived** author, where there is no lock to turn, that
  same `^K` unarchives the contact instead (`Unarch` on the chip, `^K unarchive` in the
  hint; JP, 2026-11-25): two verbs on one key is honest only because the two states are
  mutually exclusive by construction, so the key is never ambiguous; `^G` logs in to a room,
  JP's pick, 2026-10-11). One verb per letter across screens is the preference, not the
  rule (JP, 2026-10-10): a screen that has no use for a letter's verb may give the
  letter a verb of its own, so long as nothing between the keyboard and the app takes it —
  `^A`/`^B` are screen's and tmux's prefixes, and `^M`/`^I`/`^H`/`^J` *are* Enter, Tab,
  Backspace and LF. A screen that takes no typing may spend a bare letter instead (the
  Time Machine's `w`, the dashboard's `s`, the device splash's `h`). Either way the key
  is named where it acts: in the hint, and on the PicoCalc's lane.
- Empty states are lowercase muted, optionally `— explanation`, never parenthesized.
- Body section headings inside screens: accent title, optional muted `  ·  note`.
- A find-as-you-type screen echoes its live query as `/query` in `warn`, on its own body
  line **directly above whatever the query narrows** — `render.query_line` is the one
  definition (select list, path composer, map, mesh walk). A screen that *also* carries
  the query in its footer hint draws the body line only where the footer isn't drawn
  (`Platform.footer_fkeys`), never both: the query must be visible on every platform, and
  twice on none.
- **A QR code is white on black, and when it is the answer it is the whole screen** — the
  bare frame, the code that fits itself to the frame every paint, a pixel image, a chat's
  link codes, and where the font draws braille solid are all in
  [`.claude/standards/screens.md`](.claude/standards/screens.md). Read it before you draw
  one.

### Written pages

A screen that is *prose* (the three About pages) is **markdown**, not composed rows: the
text lives in `meshterm/assets/pages/*.md` and `ui/markdown.py` draws it. Filling a page in
is editing its `.md`; no Python follows. The language it is drawn in, the standfirst and
the colophon, and the live `{version}` placeholders are in
[`.claude/standards/screens.md`](.claude/standards/screens.md).
### Titles

- Sentence case, always ("Trace — Lakeside", "Nodes", "Path width", "Admin login").
- **No emoji in any screen or dialog title** — icons live in menu/list rows. (A terminal
  that draws an emoji narrower than Rich measures leaves a content-sized dialog's border
  short.)
- `—` (em dash) introduces the subject/qualifier: `Feature — subject`. `·` chains status
  atoms: `Map · z12 · 34 nodes · 2.1 km across`.

### Footer hints

- ≤72 cells. Sentence shape: navigation keys, then action keys, **Esc last**.
- Esc verb by surface: `Esc back` leaves a screen · `Esc close` dismisses a read-only
  floating view · `Esc cancel` abandons a prompt/dialog · `Esc keep` leaves a value
  picker unchanged · no Esc atom at the main menu, which ends on `^Q quit?` instead ·
  `Esc bye` only on the device
  splash, which is the door rather than a screen — nothing has been started there to
  quit out of. While a find-as-you-type filter is standing the verb becomes `Esc clear`,
  because that is what the press does then.
- A hint that outgrows the surface drawing it **sheds atoms rather than being cut off**,
  because the cut takes the end and the end is Esc (`frame.fit_hint`, the chromeless
  splash). They go from the right, in front of Esc; a screen may name the ones it can
  spare first (`spare_hint_atoms`) — a key the reader would find anyway, like the ←→ its
  move atom already named, before one that is unguessable and advertised nowhere else.
- Enter verb by action: `Enter open` when the row pushes a screen or dialog ·
  `Enter select` when it picks a value or action row · `Enter set` in a value picker.
  A more specific committing verb (`Enter adopt path`, `Enter add`) is fine; a synonym
  of the generic three (`pick`, `choose`, `commit`) is not. The filter atom is always
  `type to filter`. A **button row** is the one place the specific verb is barred: Enter
  commits whichever chip is highlighted, so the hint stays `←→ choose · Enter select ·
  Esc cancel` — `Enter quit` on the quit confirm was true only until ←→ moved, and hid
  the key that moves it. A lone-button acknowledgement names its verb (`Enter OK`) and
  offers no `←→`, having nothing to choose between.
- A hint is drawn **once per frame**, and which surface draws it is the footer's call.
  Where the footer is the hint line (regular) it carries the *top* screen's hint, so a
  floating dialog's border stays silent — the same sentence in the border and at the
  bottom of the terminal was one of them wasted — and its clip arrows fall back to the
  base frame's `↑↓ more`. Where the footer is the F-key lane (picocalc-lyra) there is no hint
  line, so the border is the only place Enter/Esc/the arrows can be named and it keeps
  the hint, less every atom whose keys are all chips on the lane one row below
  (`fkeys.strip_lane_atoms` via `frame._dialog_hint`, resolved **per paint** — a screen
  rewrites its hint as its content changes and reads its lane fresh every frame). The
  chromeless splash has no footer row of any kind and keeps its hint in its own border on
  both platforms.
- Key notation: `↑↓ move` (include the verb), `^R`/`^End` for Ctrl chords, `⌫` for
  backspace, `⇧` for shift.
- An **arrow atom** leads the hint and names only the arrows: what they do (`↑↓ move`,
  `←→ choose`, `↑↓ newer/older`) or what they move (`←→ slot`). Several keys share one
  atom only when they do the same thing — `↑↓ PgUp/PgDn scroll`, `Home/End ends`; a key
  that does something *else* gets its own, which is what `←→/Y/N choose` and `↑↓ Tab
  complete` had wrong (Y/N answers, Tab completes, neither is what those arrows do). The
  subject must be the right one, too: *cursor* is the row `❯` points at, so the composer's
  ←→ moves its `slot`. Every button dialog carries the same hint,
  `←→ choose · Enter select · Esc cancel` — a yes/no prompt is a button row like any
  other, so its y/n accelerators ride its `Yes`/`No` labels rather than the line.

### Dialogs

- Modal popups over the pushed backdrop (never full-screen replacements).
- Buttons are reverse-video chips (`  Label  `, `selected` style): safe way out on the
  left, the committing verb on the right **and default**, so Enter commits and Esc backs
  out. A plain border is the `border` grey (`title.border`/`hint.border` its title and
  hint) — never a hue: a border is chrome (JP, 2026-10-14; it was the indigo `accent`).
  Two escalating caution tiers theme the frame: `danger=True` (amber) for a
  disruptive choice — discard edits, reboot, show private key — and `destructive=True`
  (the reserved red) for irreversible **data loss**, so a delete confirm reads red like
  its `typed_confirm` sibling. Bulk or irreversible deletions gate behind `typed_confirm`
  (also red); a single-record delete is a red Cancel/Delete confirm.
- Confirms are Cancel/Verb button dialogs, not Yes/No. Prompt lines that ask for input
  end with a colon.
- Dialog `title` is short; the question/instruction goes in `prompt`.

### Marks and icons — one glyph per concept

- Status marks (single-width, themed): `✓` ok · `✗` err · `⚠`/`?` warn · `●` unread/
  unacked (err) · `○` acked/empty (muted). Never `✔`, `✖`, `✅`, `❌` as status.
- **A corrected time wears `?`** (warn), in the cell after it (JP, 2026-11-02). A
  received message keeps two times: the *sender time* (the sender's clock, a claim) and
  the *arrival time* (ours, `received_at`). Past `clock_tolerance_s` apart the sender
  time is wrong, and the line shows the arrival time instead, `12:31?` — never a guess at
  the real send. A room post or a message from the companion's queue (`waited`) arrived
  at an unknown time, so only a sender time in the future convicts it. On the picked
  message a line under the body says what the sender's clock wrote and how far off it is
  (`? its clock: 2024-01-01 03:12 · 1y 44w behind`). Everything about *our* side —
  heard times, list order, activity, the packet-log search — reads the arrival time
  (`ChatMessage.arrived_at`, SQL `_ARRIVED_AT`), never `created_at` alone. The CLI's
  plain `TIME` carries the same `?`; its JSON gives `created_at`, `received_at`, and
  `clock_corrected`. Channel rows from before schema 21 get their arrival once from the
  packet log (`services/arrival_backfill.py`: a stored GRP_TXT with the same text *and*
  sender time is the message, its first copy the arrival); a DM has no such proof.
- **A narrow hash says how narrow: `(⚠ 1 byte)`** (JP, 2026-12-22). Every MeshCore header declares a path-hash width in the top two bits of its
  path byte, and the node that *starts* a packet writes it from its own `path_hash_mode`,
  so the field says how many bytes of a key that node routes on. A mesh must agree about
  it: a node left on one byte while its neighbours moved to two or three is the node whose
  routes go ambiguous, and nothing on its own screen says so. MeshTerm compares each chat
  author against **our own** width (`devstate.routing_prefix_bytes`), which stands in for
  the local convention, our radio having to agree with the mesh to hear it at all. Only an
  **advert** names its own originator, so only an advert attributes a width to a node
  (`observations.hash_size`, schema 25; `services/hash_widths.py`, which drops a prefix two
  nodes of different widths share) — and absent is never narrow. **A zero-hop packet
  declares no width**: `Mesh::sendZeroHop` zeroes the whole path byte, so a local advert
  reads as one byte whatever its sender uses, and the recorder stores NULL for a direct
  packet with no hop and a width of 1 (schema 27 forgot the ones 25 and 26 kept). The width is the *node's*,
  not the message's, so it is stated once per author rather than each time. **The bare
  `⚠` is only ever a fallback**: a mark that says something is wrong without saying what
  sent the reader to the node page for one number, so each surface with the cells writes
  `widgets.narrow_hash_note` instead, in the words `width_words` gives it everywhere
  (`1 byte`, `3 bytes`). **The mark is never drawn in colour**: a font with no `⚠` of its own
  sends the terminal to the emoji font, and an amber icon among the plain marks is wrong, so
  the mark goes out with `marks.TEXT_PRESENTATION` (`U+FE0E`, zero cells, folded away before
  a handheld's console; JP, 2026-12-22). A chat's group header gives it the **last field
  of the sender chip** (`Name │ ⚠ 1 byte`, `chip_fields` below); arrow mode, with no chip, writes the
  note on the page after the name, in `warn`. In a chip (a field of `chip_fields`), the mark keeps that same
  `warn` amber on the chip's fill (`pathline._WARN_MARKS`), and a selection does not whiten
  it: a warning sign is yellow on dark wherever a reader meets one (JP, 2026-12-22), and
  the Nerd shape cuts its exclamation out, so the fill gives the dark half of the pair. A contact list puts it **after the name** (`_name_note`), the `(you)`
  tag's shape, and gives up its mark column for it; the **words** of that note stay
  uncoloured, because a second colour on them would read as part of the name, while the
  sign keeps its amber (`_name_text`, JP, 2026-12-22) — the same amber the mark column
  gives it on a list too narrow for the note, so one contact wears one sign. Two
  surfaces keep the bare mark, each because the words have nowhere to go: a **one-line
  preview**, whose row is shared with a message body (`author_chip(narrow=…)`), and **any
  list too narrow for the notes** — the handhelds' 53 cells — where the whole list falls
  back together (`_fits_width_notes`), so one column of the eye never mixes the two. The
  Hash widths page keeps the mark too, its `BYTES` lane having said the number already. The
  node page's `hashes` row says both widths. **Which `⚠` is drawn follows the font**
  (`widgets.narrow_hash_mark`, the one resolver every surface calls): a terminal draws
  U+26A0's *text* presentation, which a coder font makes a faint hollow outline, so where
  `termfont.has_nerd_glyph` says the reader has a patched Nerd Font it is the filled
  `marks.NARROW_HASH_MARK_NERD` (U+F071 `nf-fa-warning`) instead. Both are one cell, so no
  lane measures differently. The U+FE0F emoji presentation is barred: it is **two** cells,
  and a status mark of this app never is. The PUA glyph can't reach a handheld — its font
  is ours and its inventory has no U+F071, and the inventory is what `has_nerd_glyph` asks
  there, never `powerline_full`: the emulator's font is `full` for its two caps alone.
- Node types (shared with the map): `★` you (white) · `●` companion · `▲` repeater ·
  `■` room server · `◉` sensor · `○` unknown. **Every type mark is white** (JP,
  2026-10-14; they were pink, violet, white, orange): the shape is the type. Each keeps its
  own `type.*` style so one can regain a colour in one place. `○` keeps `node.unknown`
  grey, which says "unidentified". On the map a crowd in one cell no longer glows — a white
  marker has nowhere brighter to go, and JP chose to drop the signal. **An absent type
  resolves by surface, and never by one table lookup** (JP, 2026-12-23): a **list**
  (`widgets.node_glyph` — Contacts, Hash widths, Clock drift, the sweep, the watchtower, the
  node page header, the packet viewer's `from` row) spends its mark column on the type
  alone, since the name has a column of its own, so a type no advert reported is the `○`
  the CLI also prints; a **drawing** (`widgets.graph_glyph` — the route graph everywhere it
  is drawn, the mesh walk's fan, the map, a record's area plot) gives one cell to the whole
  node and has already spent the `○` on *this one has no name*, so a node it just named
  keeps the plain `●`. One ring per surface, one meaning each.
- **Our `★` is white, everywhere** (JP, 2026-10-14): map, routes, lists, legends, chat.
  `marks.SELF_MARK` carries the theme name `you` — the white of our name — so the console
  picks its own white, and a raster resolves it through `mark_rgb`. It was the map's
  yellow, then briefly our key's hue (set from the self-info at run time), and both were
  dropped. A star something *mutes* keeps its grey — a faded hop, a dimmed return leg.
- Path cuts: a path line drawn as **chips** that gets cut — a lane that ran out, a row
  scrolled past its edge — breaks the chip off on a half block in that chip's own fill
  (`▐` ends a line, `▌` opens one; `pathline.cut_mark`/`cut_to`), so half the cell is
  segment and half is bare page. An ellipsis would say a *word* was shortened; the crack
  says the segment continues. Arrow-drawn paths keep the `…` — nothing to shear. Distinct
  from `⋯`, which marks whole hops *elided* out of the middle (`PathLine.ellipsized`).
- Path endpoints: a path line runs between the nodes it actually went between — the true
  origin and destination, never the first and last *relay*. Our own end is always the
  app-wide `★` (`pathline.SELF_GLYPH`, taken straight from `marks.SELF_MARK`), never our
  name: the one node the reader never has to be told, and the cells belong to the hops
  that differ from row to row. As a chip it is the map's white star on neutral dark
  grey, padded like every other chip — **unless a name follows it**: a chip that opens on
  one of the marks MeshTerm writes *in front of* a name (our `★`, a padlock, an archive
  stamp, and the forms a handheld folds those to — `pathline._LEADING_MARKS`) drops its
  left pad, because a mark carries space of its own and a second space read as a gap
  between the chip's edge and its contents (JP, 2026-12-23). A lone `★` keeps both pads,
  which are its shape: there the mark is in front of nothing, and a bare glyph against a
  notch reads as wedged into the seam rather than as a segment of the route. Arrow mode,
  with no chip, is unchanged.
- **A path chip is the node's name colour on a darker ground of itself.** The label is the
  hue `node_style` gives the name on every other surface, so a node is one colour in a
  list, in arrows and in a chip; the fill is that hue at `pathline.CHIP_LIGHTNESS` of its
  OKLab lightness, chroma lowered only as far as sRGB needs (`oklab.fitted`; a clip there
  merged neighbouring greens). The PicoCalc is the same rule at its resolution: the fill
  is the bright slot's dim twin (`theme.DIM_TWIN`). A hash label and an annotation are
  the label colour throughout, never a grey; on a truecolor terminal the lit bytes are
  bold. A keyless chip is the same pair in grey; our `★` and a faded hop keep their dark
  greys; the composer's slot keeps the white chip (on the PicoCalc, a white `+` in a
  break of the ribbon).
- Chip seams are **one** interlocked chevron (previous fill on next). Two chips of the
  same fill are the exception the interlock can't draw — and so are two fills the eye
  can't tell apart: under `pathline.SEAM_BLUR` apart in OKLab (`ui/oklab.py`, THE
  perceptual colour distance — never a hue gap, never sRGB, both of which mis-size the
  greens against the cyans). There the seam is the **thin** chevron (`POWERLINE_THIN`)
  halfway between the previous chip's label and fill (OKLab, `oklab.midpoint`; JP,
  2026-10-29 — it was the label itself), drawn on the next, so the ribbon runs on
  unbroken and the join is a line the chip draws on itself out of its own pair, never a
  wedge of page cut out of the route. The PicoCalc keeps the label: it has no slot
  between a bright hue and its dim twin (`pathline._slot_seam`). An
  elision breaks the ribbon rather than joining it — bare `⋯`
  on the page between a closing point and the next chip's notch, no fill, no padding.
- The ribbon's **outer ends**: the chevron means *the route continues*, so an end that is
  the route's own never wears one. It ends **square** — nothing appended, the last chip's
  own pad is the edge — and opens square the same way; a full Nerd Font rounds such ends
  into a lozenge instead (`POWERLINE_ROUND_*`, drawn only where `termfont.powerline_full`).
  **Every display the emulator draws rounds them too** (JP, 2026-12-29): the Cardputer and
  the PicoCalc in full colour, from two half circles MeshTerm draws itself over Terminus
  (`emulator.font.CAPS`, in `fontset.CARDPUTER_ZERO_CODEPOINTS`, so the verdict there is
  `full`). The PicoCalc's **console** keeps the square ends: its 512 glyphs are spent, and
  JP's word is to leave it as it is.
  Two things put the chevron back, and either is enough. A *wrapped* line the path outruns
  closes on the point: there the route really does go on. And a line drawing only the
  **middle** of a route — a packet's `via` chain, the TX sweep's composed relays: hops that
  are neither the node the frame came from nor the one it reached — opens on the notch and
  closes on the point, because a square end is the promise that the chip beside it is
  where the route began or ended (`PathLine(from_origin=…, to_destination=…)`, defaulting
  to a whole route). Arrow mode spells the same claim with the separator alone, a leading
  or trailing `→` with no hop on the far side of it.
- **A lone chip can stand at one end of a route it doesn't draw** (`widgets.hop_chip` /
  `name_chip(role=…)`). A message goes from its author toward the nodes it names, so a
  sender is an `ORIGIN` — square (or round) on the left, the point on the right — and an
  `@mention` is a `DESTINATION` chip (`widgets.mention_chip`), opening on the notch and
  ending square, its `@` dropped because the chip already says "mention" (JP, 2026-10-13;
  arrow mode, with no chip, keeps `@Name`). No
  role is a node alone, square at both ends. Where it applies: the chat's sender chip and
  mentions, the Messages list's preview (author chip, no colon; mentions), the packet
  viewer's `from` (origin) and `to` (destination) rows around the `via` chain, the live
  feed's addressed subject (`widgets.route_ends`: origin chip, one cell of page,
  destination chip — never a seam, which would claim the two are neighbours), and the
  courier's recipient. Arrow mode ignores the role: a lone name with a stray `→` reads as
  a cut route, so there everything reads exactly as before (`Name: `, `you: `, `@Name`,
  `sender → recipient`), and a lone hop carries no `PATH_INK`, so a cursor row whitens it
  like any name. A chip in prose never breaks across lines (`render_hanging` holds every
  `whole` run together, spaces and all).
- **A chip gives each fact a field, fenced by a vertical bar** (`widgets.chip_fields`,
  JP, 2026-12-22). A sender chip can carry more than a name: the `★` of our node or the
  padlock/archive mark before it, and how many bytes of a key the node routes on after it.
  Those are different kinds of fact about one node, so the chip fences them —
  `🔒 │ Olivier.T │ ⚠ 1 byte` — the way a powerline status bar divides its segments. The
  fence is `marks.FIELD_MARK`, `│`, and **never a chevron**: a chevron is how this app says
  *the route goes on to the next node*, so one inside a chip would claim its fields are two
  nodes, and they are facts about one. Of the bars it is the one that nearly fills the cell
  (94% of the line, where `|` reaches 74% and leaves a gap at each end, measured in MesloLGM
  Nerd Font), and being box-drawing it needs no patched font and is in both console fonts.
  It is part of the label but **not in the label's ink**: a chip draws it in the colour of a
  thin seam, halfway between the chip's colour and its fill (`pathline._seam_line`, the same
  line two chips of one colour draw between themselves), so it stands a step back from the
  words it divides. **No line on a chip is built from a white label** (JP, 2026-12-22):
  where the label is white — our own chip in a chat, a message the reader picked — the fence
  and the thin seam read the chip's hue instead (`_ChipColours.line`, `pathline._rule_of`),
  so a selection lights the words and never the lines between them. A field with room says the width in words (`narrow_hash_words`); a **one-line
  preview**, whose row is shared with a message body, holds the bare mark in the same field.
  **Arrow mode draws no fence at all** (`★ Name`, `🔒 Name`, the width in words on the page),
  having no chip to divide.
- **In a chat, we go by our name** (channel, DM, room, and the Messages list's preview —
  nowhere else; JP, 2026-10-13). A route's bare `★` says "you already know who this is",
  but a chat is a conversation between names, so our sender chip and every mention of our
  name wear our name **in white on the normal fill of our key's hue** — the fill every
  known sender gets, with white where they have their hue (`PathHop.white_ink`; JP,
  2026-10-14, after a turned-over light chip read wrong). The PicoCalc draws the same
  pair, white on the hue's dim twin. Our **sender** chip is `★ Name`
  (`widgets.self_chip`), the star in the white label; the star on the page right of the
  chip was tried and put back (JP, 2026-10-13). A **locked** sender's chip carries the
  padlock in the same place, `🔒 Name` (`author_chip(locked=…)`, `marks.LOCK_ICON`, `⚿` on
  the PicoCalc; JP, 2026-10-19). A **mention** of us is the same chip
  with no star (`mention_chip(you=True)`); the message carrying it gets **our white
  `★`** left of its time instead (`widgets.mention_mark`, the same on every platform and
  in arrow mode). The map's yellow star, the chip's notch-and-point pair, its point alone
  and a star in our hue were all tried there and dropped (JP, 2026-10-13/14). Every time sits two cells right to
  keep the column (`❯`, a space, the star, a space, then `12:34  body`), and the Messages
  list puts the star left of the row's age. Arrow mode draws the chip as a padded block
  in the same pair. With no name or key from the device, the bare `★` chip stays. Path
  lines (delivery paths, the packet viewer, routes) keep `★`.
- **The compose line draws a mention as its chip** (`ui/compose.py`, `MentionEditor`): the
  moment `]` completes an `@[Name]` token it renders as the same chip the transcript will
  show, and from then on it is an **atom** — ←/→ step over it, ^←/^→ never stop inside
  it, Backspace at its end and Delete at its start remove all of it. The cursor on a chip
  turns it into the composer's white slot chip; a chip past the byte limit goes red. The
  text underneath is unchanged (`@[Name]` is what is sent and counted). Enter on a picked
  message inserts its mention **at the cursor**, so one message can name several nodes.
  The `›` wears `cursor` white and the typed text the `compose` white (JP, 2026-10-13).
- Concept icons: 📡 advert · 🕒 clock/sync · 🔄 reboot · 💾 backup/archive (the sweep row, `Archive contact`, and an archived contact's chip) · 📂 restore/unarchive ·
  🔑 channel/credential key · 🔐 identity/auth secret ·
  🔒 lock (a locked contact, a private channel) · 🔓 unlock · 🗑 clear/delete · ✎ compose/edit ·
  ⚙ parameter · 📏 hash width (the Hash widths page) · `#` count · ▶ run · ⚡ explore/probe · ★ best/winner · ⭐ watch ·
  📤 send now · 📨 courier/queue · 💬 chat · 🔔 notify · 🔕 mute (a *channel's*
  notifications off) · 🙊 a muted *node* (Contacts mark, node page row) ·
  🔊 sounds on · 🔇 sounds muted (header, menu row) ·
  📱 QR · 🔗 link · ↻ re-read · ↕ reorder · ⇄ reverse (flip a path's direction) ·
  🔖 region/scope · 📌 rooms · 🏆 trophy case/record · ⌨ command line · 📖 read/about · 💰 support/donate ·
  🎨 pixel image (an MCOimg picture in a message) · 🚪 quit. Packet-class icons (feed/viewer
  lane): 📢 advert · 📊 telemetry · 📦 packet · 💬 message · ✅ ack. Raw payload
  classes (`PAYLOAD_ICONS`): 📻 channel text · 💽 channel data · 📩 direct message
  (overheard) · 📥 request · 📮 response · 🎭 anon request · 🧭 path · 🎯 trace ·
  🧩 multipart · 🧰 control · ❔ unknown — raw advert/ack reuse 📢/✅.

### Colour

- **A grey is neutral: r = g = b** (JP, 2026-10-14). Every grey MeshTerm defines — chrome,
  a keyless chip, a minor road, the emulator's window — has no tint, warm or cold; the
  Tailwind slates were each re-made at their own OKLab lightness (`#94a3b8` → `#a2a2a2`,
  `#64748b` → `#737373`, `#334155` → `#404040`), so every contrast stayed put. A colour
  that has a meaning gets real chroma instead. `tests/test_neutral_greys.py` fails any
  `#rrggbb` literal under OKLab chroma 0.045 that isn't r=g=b. Part of a wider pass: a
  colour that carries no meaning is on its way out.
- Node names are always coloured: `name_style(name, key)` palette hue, derived from the
  node's key (its first byte — any known prefix agrees) so a rename keeps the colour.
  The truecolor wheel keeps the old HSV wheel's hue angles at **one OKLab lightness**
  (`theme._NODE_LIGHTNESS` 0.72, JP on a ladder, 2026-10-29): HSV ran blue names at L 0.55
  and yellow at 0.93, so chip contrast ran APCA 19–64; now every name reads equally light
  and every chip ~34–41. `_NODE_SPECTRUM` is the written-out table (import cost on the
  handhelds); `tests/test_node_spectrum.py` holds it to `_spectrum_hex`.
  One rule on **every** platform; only the resolution changes (see **Platforms**).
  A surface holding only a name resolves it first (`make_name_key_resolver`); a node no
  key can place — an unresolved sender, a name two keys used within `name_overlap_days`
  of each other (a name is a claim anyone can make, so MeshTerm never picks between two
  live claimants; outside that window the newest key wins, because a reflash makes a new
  key routinely; JP, 2026-10-11), a bare hash standing in as a name, an `○` ring — takes
  `node.unknown`, THE light grey for an unidentified node, everywhere and on both
  platforms. One exception, a chat's **chips** (`PathHop.quiet`, via `widgets.author_chip`
  and `mention_hop`): an unknown sender or mention there is **black** on a grey fill
  (`#cccccc`, the grey of plain text, at `CHIP_LIGHTNESS`), so it stands back among the
  coloured senders (JP, 2026-10-14; a plain-text grey label read as still lit); routes
  keep the keyless chip, arrow mode keeps `node.unknown`, and the PicoCalc draws black on
  its keyless light grey.
  Colour is reserved for keyed identities, never seeded from a name's
  characters. `node.unknown` is deliberately not `muted`: muted is chrome and may sit a
  step darker, while an unidentified node is content you can still act on. Our own node
  is the pure-white `you` style; a context colouring (chart quality) may still win.
- **White is what "you picked this" looks like**, and nothing else in the app is allowed
  to say it — beside the `you` white and the white node-type marks, whose shape carries
  their meaning. The cursor row — the row `❯` points at, in a select list or in a screen
  drawing its own rows — wears `cursor` (white), never `brand`: the wordmark's teal is the
  app's identity, not a selection, and teal/cyan is itself a node hue, so a cyan-keyed
  node used to vanish into its own highlight. White is outside the node spectrum, so it
  can never collide with an identity. The same white lights the **active sort column's**
  heading and triangle (`contactlist._SORT_ACTIVE`, `widgets._sort_header`) — the same
  claim one axis over — and the path composer's insertion-slot chip, so the row you pick
  and the slot it lands in read as one gesture. It rides *under* the row's spans, so every
  lane keeps the colour it set — an age's heat, an SNR reading, a red badge — with the one
  exception the highlight exists for: **a node's key-derived hue folds to the cursor white
  on the cursor row** (`theme.is_identity_style` → `render._whiten_identities`, applied
  once at the render boundary for any Text whose *base* style is `cursor`), so the
  highlighted row reads as one thing instead of as a name arguing with its own selection.
  Only a keyed hue folds: `node.unknown`'s grey stays grey, because the highlight must not
  claim to know a node we can't place. A **path line is spared** wherever it sits on the
  row — there a hue is not decoration on a name, it is what tells one hop from the next and
  what a route graph's one-byte labels are matched by — so `pathline` stamps its own extent
  (`PATH_INK`, a style that draws nothing) and the fold skips what lies inside it. That is
  what makes the arrow form say what the chip form always said, its fills having never been
  in the fold's vocabulary. The one exception is a chat's **selected message**: its mention
  chips and its group's author chip go white with its text (JP, 2026-10-19) — the label
  only, the fill kept (`widgets.picked_hop`: `white_ink` on a chip, `cursor` in arrow mode).
  An unknown node goes white too: its grey fill already says it is unknown, and white reads
  better on it than its black label. A mention or an author is a name in a conversation,
  not a hop of a route. Reverse-video chips — a dialog's committing button,
  a running action's Abort, the arrow-mode composer slot, the editor cursor — are the
  `selected` fill, a **grey** block (`muted`'s grey; light grey slot 7 on the VT, the one
  grey a reverse can put behind text there, and the same fill the F-key lane uses). A chip
  marks where a press lands; it is chrome, and it does not get a hue.
  Recency heat colours heard/first-heard ages, never names — seven steps on plain human
  boundaries (`widgets._HEAT_STEPS`), each `heat.*` style named for how old the node it
  colours is: white under 5 minutes, then yellow, light red, brown, red, light grey, and
  one cold grey shared by "over a year" and "never heard". A key lane (via
  `highlighted_hash`) lights its hash in the same key-derived hue; the rest of the key,
  and any key standing in as a name, stays muted. UX text says "key" for the lane and
  "hash" only for the short derived id — never "hash" for a truncated key.
- SNR always through `snr_style`; timelines oldest→now left-to-right, grey baseline = 0,
  drawn via `ui/braillechart` only.

### Layout

- Wrapped labelled rows hang under their value block (two-column grid), never column 0.
  The one exception is a **URL, which is never cut where the screen can hold it**: one too
  long for its hanging lane steps out to the gutter on a line of its own
  (`render_hanging(whole=…, gutter=…)`), since a terminal opens a link, and a reader
  copies one, only while it sits on one line. Only a URL wider than the screen folds.
  **A link is what `core/links.py` finds**, and nothing guesses beside it: a scheme
  (`scheme://…`), or a host written without one where nothing else could be meant —
  starting `www.`, or ending in a TLD IANA has delegated (`assets/tlds.txt`, the registry
  verbatim; refreshing it is downloading it again). So `meshterm.net` is a link and
  `file.txt` is not. A scheme-less link opens, and encodes, as `https://…`.
- **A chart that is a row's last column shortens to fit**, on every platform: drawn in
  whatever cells the lanes before it leave, its oldest buckets dropped so now stays on the
  right, never cut by the row's ellipsis — and left out when no cell is left. The row
  title takes the render width to know it (`Choice.title` as a one-argument callable;
  `channels._slot_text` is the reference), and the header's label gives way the same way
  (`("ACTIVITY", "ACT", "")`, gone with the chart).
- Dialogs anchor slightly above true centre, sized for their populated state.
- Radio traffic: single transmissions or a user-chosen sample count with cooldown pacing
  — never bursts.
- **A channel message goes out through `Device.send_channel_in_scope`**, never
  `send_channel_message` directly. The firmware has no per-channel scope, only one
  session scope that every flood uses, so a channel's scope is a window: set it, send,
  restore, under the transmit lock (`Device.transmitting()`) so no other flood slips out
  inside it. A direct send skips that window without an error and the message floods
  everywhere; a refused scope raises `FloodScopeError` and sends nothing, never a quiet
  unscoped send. Any new command that can transmit a flood holds `transmitting()` too.
- **A message is counted before it is sent**, in UTF-8 bytes: 150 for a direct message or a
  room post, 130 on a channel (`core/message_limits.py`). Past that the companion discards
  the packet and gives no error, so a send that skips the count reports success for a
  message nobody got. The compose bars block (`byte_limit=`); `chat send` and
  `courier queue` refuse at parse time, exit 2, before a device opens
  (`message_limits.refusal`, the one sentence both faces and a session print). A new way
  to write a message calls it too.

### The command line — one answer, two faces

Everything above describes the **menu**, which is read by a person sitting in front of it.
The command line has two readers and it no longer pretends they are the same one: the
**plain face** is for somebody at a prompt who typed a command to find something out, and
the **JSON face** (`--json`) is for a program, often on another machine and often later.

The seam that makes two faces possible is the rule everything else here hangs off:

> **A tool states its answer as data. A renderer turns data into bytes. The CLI boundary
> picks the renderer.**
Both faces in full — `ui/report.py`'s `Listing` and `Facts` and their typed rows,
`ui/fields.py`'s shared shapes, `ui/renderers.py` and `ctx.output`, the plain vocabulary in
`ui/script.py`, the JSON contract, and the two commands that stream — are in
[`.claude/standards/cli.md`](.claude/standards/cli.md). Read it before you add a command, a
column, or an output format.
#### The exit status is the report

`core/exitcodes.py`, and the `--help` epilog: 0 ok · 1 failure · 2 usage · 3 no device ·
4 device failed · 5 nothing to report. A tool that ran fine and found nothing returns
`NO_RESULT`; a failure is *raised*, never returned. Two classifications worth restating
because both were wrong somewhere: **nothing transmitted is not a device failure** (a bad
argument is exit 2), and **a rendering flag never moves the status**.

`tests/test_report.py` is the enforcement point for the seam, `tests/test_script_output.py`
for the plain vocabulary, and `tests/test_cli_contract.py` for the commands — including a
derived sweep that runs **every** registered command twice, once plain and once under
`--json`, and pins that the two agree about the exit status.

#### Python is a third reader, not a third vocabulary

`meshterm/api.py` (JP, 2026-12-30) is **the whole public Python surface**, labelled
provisional: `async with Session(...) as mesh: await mesh.run("chat", "send", text,
channel=0)`. A session adds no command and no renderer. `run` hands the CLI's own words to
the CLI's own subcommand (positional words are the command and its arguments, keywords the
long options), so a new command, option or check is in the API the day it is in the CLI,
and **nothing is ever added to `api.py` per command**. The answer is `renderers.as_data`,
the `--json` document read back from its own text, never built a second time; a failure is
one of four errors carrying exit statuses 1 to 4. A session prints nothing, asks nothing,
plays nothing (`QuietUi`, whose `audible = False` the sound service asks), holds the
instance lock, and waits its turn to transmit (`transmit_gate.paced`). Its two streams,
`packets()` and `messages()`, are the CLI's two streams: one record builder each
(`tools.monitor.packet_record`, `tools.chat.message_record`), read back through
`renderers.record_as_data`. **A session that listens stores** (chat and monitor services
both, from the first stream to the close), because the hub's message pump empties the
companion's queue and a message nothing stored is gone for the menu too. The link watch
is `services/link_watch.py`, shared with the menu and never copied: a drop is `LinkLost`
from the running command and from every open stream, and `reconnect()` waits for the
device. `tests/test_api_contract.py` runs every registered command on both and compares
status and document. The cookbook's complete programs are the files of `examples/`, which
`tests/test_api_examples.py` runs on the simulator. The rules are in the standard, under
**The session**.

### Platforms

One codebase, three flavours: **regular** (desktop/ssh, 72 cols, truecolor, emoji),
**picocalc-lyra** (the PicoCalc's 53×26 panel, which MeshTerm paints itself by default,
truecolor, in the emulator's font — or, where it can't or the reader said no, its
53×26/53×40 framebuffer console, 16 palette slots, a 512-glyph font, no emoji), and
**cardputer-zero** (M5Stack's Cardputer Zero, both the
standard model and the Lite, 53×14 in 6×12 cells on a 320×170 panel MeshTerm paints
itself, truecolor, no emoji — chosen by flag only: its device-tree model is the CM0's
generic string, so MeshTerm's own console passes the flag). Never hot-swap a Cap on it,
the LoRa one included: M5Stack says it may make the device malfunction, so the docs say
to power off first.
A frozen `Platform` spec (`meshterm/platforms.py`) resolves
once at boot; consumers bind at platform-switch time via `platforms.on_platform` — never
branch on the platform per frame, and never `from meshterm.platforms import PLATFORM`.

- The borderless title bar (`frame._title_bar`) is this platform's whole panel border:
  `↑↓ ──── Title ─────── Esc back`. The **clip arrows lead the row and are always both
  drawn** — colour reads the scroll (lit like the title, `title.border`, where that
  direction has more, `faint` where it doesn't; a `border`-grey arrow once sat too close
  to `faint` to say it), the same live/dim language the lane draws one row below. A
  pair that appeared and vanished, half of it a blank cell, asked the reader to compare
  the row against a memory of itself; fixed furniture means the bar never changes width
  as the body scrolls either.
- **The Cardputer has no header row** (`Platform.header_row`): the header's badges and
  battery ride the title bar's right end, after the way out —
  `↑↓ ── Title ──── Esc back ● 3 ⣷ 87%`, the top-right corner they always had, one row
  up — and the wordmark is the main menu's title (`menu._menu_title`). The status never
  gives way: the way out sheds first, then the title is cut on an ellipsis. A tall dialog
  draws over the bar (`dialog_row_margin` 1) but never over the lane, which is the
  dialog's own; the bar's ends either side of the box are blanked
  (`frame.composite_float`), since a stray `7%` would read as the battery.
- **Never emit a raw emoji or bare hex colour into picocalc-lyra output.** Icons go through
  `theme.glyph()` (the compact map); everything else is caught by the render-boundary
  fold (`theme.fold_text`, applied in `tui/render.render_to_ansi` and
  `MapCanvas.to_ansi_lines`) — but the fold is the safety net, not the design.
- **The Cardputer draws emoji from tiles** (`Platform.emoji_tiles`; Hao Liu's proof,
  2026-12-28). Where the emulator finds `emoji-12.bin` beside its font (`emulator/emoji.py`:
  12×12 RGBA, one tile per glyph, built by `scripts/cardputer-zero/build-emoji-tiles.py`,
  not shipped), `cli` sets the flag once at start (`drawn_platform`), and every emoji that
  has a tile is drawn as its picture: one a person wrote (a node name, a message, a
  reaction) **and MeshTerm's own icons** (JP, 2026-12-28, on seeing the padlock still `⚿`
  beside messages in colour; for a few hours the icons had stayed marks). `theme.glyph()`
  gives the emoji where it has a tile *and* measures two cells (`_glyph_tiled`), else the
  compact glyph — so a partial file never draws `?` for an icon, and the one-cell text
  marks (`APP_TEXT_MARKS`: 🗑 ⌨ 🕸 🛣) and the non-emoji (`✎`, `＃`, `＋`) stay marks: 63 of
  the 70 icons are pictures with the Noto file. `Platform.emoji` stays off (the compact
  table is still the fallback), and so does `menu_icons`: a command row gets no decorative
  icon back. The fold lets a tile's codepoints pass, the reserve-two measurement is
  installed, and the raster pastes the tile over the wide cell. Pins stay off: MeshTerm's
  own `vt` widens a cell by the rule the app measures by (`emoji_width.continues` — the one
  glyph rule, never a private copy), so the two cannot disagree. A reaction shows its emoji
  only where it has a tile (`has_tile`), else its stand-in. The gallery's `-tiles` cases
  give every icon a tile, which is the widest case: each icon two cells at 53 columns.
  `MESHTERM_EMOJI=0` switches the tiles off; a damaged file is one warning, written once
  the log exists (`report_damage`).
- The glyph contract is `ui/fontset.py` — the installed console font's exact codepoint
  inventory, device-verified. A character outside it is a test failure, not a tofu box
  found on-device. The font itself is built by `scripts/picocalc-lyra/calculinux-console-font-6x12.sh`;
  the two files move in the same commit.
- The 16-slot palette is `theme._VT_SLOTS` (programmed via `/etc/vtrgb`; same script).
  `MESH_THEME_16` speaks `color(0..15)` only; backgrounds stop at slot 7. Both themes
  define identical style names.
- **Bold is brightness on the VT**: `bold` on a 0–7 foreground *is* slot N+8, so a
  dim-slot style must state its intent — `not bold` (keep the declared colour) or `bold`
  (the promotion is the point, only `title.muted`), never silent. Rich merges a row's
  base style into every span, so a silent one changes colour inside a selected row. Same
  trap outside the theme: `MapCanvas` drops emphasis entirely where bold is brightness,
  since its colours arrive quantized and it can't know which bank they landed in, and the
  fold's quantizer (`theme._nearest_slot_params`) states intent for it — a dim slot leaves as
  `22;3N`, never a bare `3N`, because `9N` is *how* the console spells bright and adjacent
  art spans (the wordmark's bevels, a raster's neighbouring cells) reset nothing between
  them, so a bare one inherits the intensity bit and lands a bank too high mid-row.
- On picocalc-lyra the node hue and the heat gradient **quantize** — same rule, coarser
  resolution — and the footer hint is replaced by the **F-key lane** (`ui/tui/fkeys.py`),
  which each handheld deals from its own `LaneDeck` (`Platform.lane_deck`). **A chip names
  an action, never a key.** The lane is the only affordance advertisement there, so anything
  the desktop reaches by a chord or a bare letter earns a slot, or it is undiscoverable on
  the device. The slots and their Shift bank, the pairing rules and `lane_up_side`, the
  three conversations' shared lane, the Cardputer's bare-key navigation, the pixels it draws
  itself (`meshterm/emulator/`), and its exit budget are all in
  [`.claude/standards/platforms.md`](.claude/standards/platforms.md). Read it before you
  touch any of them.
- **The PicoCalc is two displays under one name** (JP, 2026-12-28: full colour "should
  become the default"; the console stays as the fallback). A bare `meshterm` on the
  handheld's console borrows the keyboard and the display from Linux and runs the menu in
  the emulator on `/dev/fb0` as `platforms.in_full_colour(PICOCALC_LYRA)`: same name, grid,
  header and lane, with `truecolor`, the emulator's font and `own_display`. So **every rule
  here that says "on the PicoCalc" about colour or glyphs — 16 slots, bold is brightness,
  the compact glyph map, the 512-glyph contract, a chip's square ends — is the console's**,
  and code reads it off
  `Platform.truecolor` / `font` / `emoji_tiles`, never off the name. The switch is the
  `own_display` preference (**Full colour**, next launch) with `--own-display` /
  `--no-own-display` over it; the default never fails — an SSH session or a handheld with
  no emulator font runs in the terminal as before and the log says why — while the flag is
  a request and errors. `meshterm platform` says who draws and what is in the way. 26 rows
  only in full colour; the 6x8 font's 40 rows are the console's. Every screen must hold on
  **both**, and the gallery gates both. The borrowing, the watchdog, why the display
  never sleeps and the measured cost are in [`.claude/standards/platforms.md`](.claude/standards/platforms.md).
- `meshterm specimen` prints the whole visual language through the real funnels — the
  acceptance card on-device, a preview under `--platform picocalc-lyra` on the desktop.
- Dev loop: `meshterm --mock --platform picocalc-lyra` in a 53×40 window (the console's
  limits), or `--platform cardputer-zero` in a 53×14 one — or `meshterm emulate <device>
  --mock` for the panel's own pixels (`picocalc-lyra --console` for its console's); the
  gallery and `tests/test_theme16.py` carry the contracts.
