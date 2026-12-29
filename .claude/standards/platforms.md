# Platforms — the handheld interior

Moved out of [CLAUDE.md](../../CLAUDE.md) so it does not load in every session. Same
voice, same authority: this file is the standard, and CLAUDE.md carries a pointer to
it. Read it before you touch the F-key lane, a handheld's keyboard, or the emulator.

- On picocalc-lyra, the node hue and the heat gradient **quantize** — same rule, coarser
  resolution: `node_style` snaps the key's hue to its sixth of the wheel
  (`theme._NODE_SLOT_HEXES`, the six chromatic bright slots) and heat to the `heat.*`
  steps. Nothing loses its colour for being on the console. Marks whose hue is *fixed*
  rather than derived go through a theme name so the slot is chosen deliberately (the
  node types' `type.*`; a raster resolves the same entry via `theme.mark_rgb`) — a naive
  downsample greys a dim violet. Footer hints are replaced by the **F-key lane**
  (`ui/tui/fkeys.py`): five `FPair` slots per screen, F1–F5 primary and F6–F10 each
  slot's *opposite number* (physical Shift+F1..F5), labels ≤6 cells. `DEFAULT_LANE` claims
  only **F4/F5 — the pager**, which has no physical key at all; **the jump to either end
  rides the Shift half of the very pager heading for it** (F10 Top behind F5 Page ↑, F9
  Bottom behind F4 Page ↓), because Home and End *are* on this keyboard and only ever
  wanted a chip for consistency. That leaves **F1–F3 free on every screen** for its own
  verbs, and `EMPTY_LANE` for a screen with none at all (every dialog but the quit
  confirm, whose F3 is the chip that asked, pressed again). **A chip names an
  action, never a key** — `Page ↑`, not `PgUp`; `Latest` on a transcript; `Region` on the
  map, whose Home reframes and whose paging zooms. **A directional pair rises toward its
  outer key**: where two adjacent chips are opposite ends of one axis, the *up · in ·
  more* end takes the slot nearer the lane's edge — F5 on the right-hand pair (F4/F5's
  paging, the map's zoom: `Zoom -` then `Zoom +`, a rocker), F1 on a left-hand pair (a
  select list's `Sect ↑` then `Sect ↓`) — and a slot's Shift companion follows its own
  slot's direction. That is now the **canonical order a screen writes and the default a
  reader gets**, not the only one: the `lane_up_side` preference (JP, 2026-11-28, from a
  Cardputer user who reads the row left to right) also offers up *inner*, up *left* and up
  *right*, and `fkeys.arrange` turns the pairs round once, in `Screen.fkey_lane`, where the
  lane resolves. A pair is two adjacent slots whose plain actions are the two ends of one
  axis (`fkeys._AXES`) — so a lone `home` (the map's `Region`) never moves, and a screen
  never asks: it writes `DEFAULT_LANE`'s order and the fold places it. A Shift companion
  that is itself directional travels with its slot (`Top` behind `Page ↑`); one that isn't
  (`Map`, `Lock`, `Log in`) stays on its key, because the reader looks for a verb where the
  lane last drew it. The lane *is* the footer here, so it obeys the hint line's rule
  — never advertise a key that would do nothing. Empty and dim are different claims: leave
  the slot **empty** when the action isn't a thing on this screen (Retry in a channel), and
  clear `enabled`/`opp_enabled` to draw it **dim** (label kept, fill dropped) when it's a
  thing that just isn't available this paint. Dimming is presentational — `handle` stays
  the authority and no-ops. The lane is also the *only* affordance advertisement here, so
  anything the desktop reaches by a chord or a bare letter (a list's `^PgUp/^PgDn` section
  jumps, the Time Machine's `w`, the map's `^L`, a row's `Del`) earns a slot — otherwise
  it is undiscoverable on the device. One exception, by JP's choice (2026-10-10): the
  chat's day jump (`^PgUp/^PgDn`) has no chip; `Day ↑`/`Day ↓` were taken off F1/F2.
- **The three conversations share one lane** (channel, DM, room; JP, 2026-10-10): what
  they share sits on F1–F3 plain, in the hint's order — `Paths` (^P), `URL→QR` (^U), `Map`
  (^L, empty without a locator) — and each screen's own verbs ride the Shift bank: ^R on
  Shift+F1 (`Retry` in a DM and a room, `Resend` in a channel), the room's `Log in` (^G)
  on Shift+F2. F4/F5 stay the pager, with `Latest`/`Oldest` behind Shift. A verb new to
  one of them goes on the Shift bank; one all three gain goes on the plain bank — and once
  that is full, on Shift+F3: `Author` (^O, the author's node page, `ContactPages`) rides
  there behind `Map`, its twin about the same author. `Lock` (^K, a toggle that reads
  `Unlock` on a locked author and `Unarch` on an archived one: two verbs, one key, the two
  states unable to meet) is
  the one exception, by JP's choice (2026-10-19): it sits on
  Shift+F2 where that is free (channel, DM), and in a room, where `Log in` holds it, the
  `Author` page carries it — a conversation opens that page with its lock row, its mute row
  and no other management verb. ^K does **not** mute (JP, 2026-12-03: "same shortcut for
  mute and lock is def not a good idea"): a mute is a row of the node page, and `^O` opens
  that page for *every* author, so the chat spends no key on it. On an archived author that same chip reads `Unarch`, the six cells its
  key has (`Unarchive` does not fit a chip, and the hint says the whole word). Its hint
  atom goes in only where the hint has room without dropping another atom.
- **Each handheld deals its own lane.** Everything about the lane that belongs to one
  keyboard is a `LaneDeck` (`fkeys.PICOCALC_LYRA_DECK`, `fkeys.CARDPUTER_ZERO_DECK`), named by
  `Platform.lane_deck`: which keycodes drive the slots, where the chips sit on the row, how
  they are drawn, and which of a screen's definitions it reads. A screen defines
  `picocalc_lyra_lane`, and `cardputer_zero_lane` follows it until that screen overrides it (JP,
  2026-09-30: same entries for now, Fn+L/M being an awkward reach for paging). Override
  the per-deck property, never `fkey_lane`, which only resolves the active deck; resolve a
  key or draw a row through the deck (`deck.action_for`, `deck.lane_text`), never by
  assuming F1–F5. Both decks having five slots is a coincidence, not a rule. The
  Cardputer's lane is **Fn+4…8** (F4–F8); Shift with them arrives as F16–F20 (xterm's
  encoding, which the emulator copies). Its chips are laid out exactly as the PicoCalc's —
  key caption, 9-cell chip, 2-cell gaps — captioned F4–F8 in both banks, white on the fn
  key's orange-red (a step darker than the print, same hue, so the white holds 4:1), and
  white on dark blue while Shift is held.
- **On the Cardputer, a plain key may be a navigation key** (`ui/tui/barenav.py`, from a
  user of the handheld, 2026-11-28): every arrow, page key and F-key there is Fn and one
  more key, so one step through a list is two fingers. A digit must stay a digit *where the
  app takes typing* — and most pages take none, so there the keys of the Fn layer do what
  their own legends promise (`f`↑ `z`←`x`↓`c`→, `k`/`n` ends, `l`/`m` pages, `4`–`8` the
  lane; Shift gives the fine step and the Shift bank, read off `modifier_watch`). Each
  screen declares `Screen.typed` — `TEXT` (a chat, a field, a path, the CLI: never given
  up), `FILTER` (a find, which the reader may give up), `NOTHING` (the default) — and the
  `bare_nav` preference picks how far it goes: `fn` (the keyboard the driver gives),
  `unfiltered` (where nothing filters), `always` (the find goes off wherever a page works
  without it, which makes it a `NOTHING` page; that is the whole of what `always` does, so
  one rule covers both). **`always` is the default** — JP ran all three on the handheld and
  picked it (2026-11-28): on this keyboard a list one finger walks beats a find the same
  keys do. A screen's own bare letter wins through `Screen.claims_key`, never through
  a list of letters to leave alone. Which keyboards have the problem is **one field**,
  `Platform.fn_layer`: it names the layer `barenav` deals and derives the preference's
  platform gate, so a future handheld that needs Fn gets both by filling it in. The translation is in `_dispatch`, before the F-key
  resolves, so a plain `4` and Fn+4 reach the lane by the same path. **The title bar's live
  clip arrows turn the chips' orange** while the keys are live, which with `fn` is while Fn
  is held (`title.barenav`, `modifier_watch.report_fn` from the front end — the kernel
  makes the layer, so nothing else can see that key). Fn never stops working.
- **The Cardputer draws its own pixels** (`meshterm/emulator/`): the stock image leaves an app
  no text console, only the framebuffer and the keyboard's event device. The emulator
  runs the ordinary TUI in-process — prompt_toolkit's app session pointed at a fixed 53×14
  output whose bytes feed the host's own VT parser (`emulator/vt.py`), and a pipe the host
  types into (`emulator/keys.py`, xterm's spelling, so Shift+F4–F8 parse as F16–F20) — then
  draws the cells in Terminus 6×12 with MeshTerm's marks over it (`emulator/font.py`). The
  front end is the only part that differs: the framebuffer and evdev on the device
  (`emulator/framebuffer.py`, written ahead of the hardware), a Tk window on the desktop
  (`emulator/window.py`). The window is the **emulator** for both handhelds —
  `meshterm emulate cardputer-zero|picocalc-lyra --mock`, after `meshterm emulate
  --fetch-fonts` once (Terminus is OFL, so it is fetched and digest-checked, never in the
  repo or the wheel; the store `.deb`, `scripts/cardputer-zero/build-deb.sh`, carries it
  beside `OFL.TXT`, since a launcher app has no terminal to fetch it from — JP,
  2026-10-07: "minimize potential problems"). An `EmulatedDevice` (`emulator/devices.py`) is everything that differs per
  handheld: the panel, a Linux console's top-left grid and bold-as-bright 4-bit palette
  (the PicoCalc under `--console`), the lane keys drawn under the panel (the Cardputer's 4–8), and how its
  keyboard spells Shift+F-keys. It is **not a strict emulator** — it mimics the display's
  and keyboard's constraints, never the CPU or the OS — and the docs say so wherever they
  offer it. Inside it the resolved platform carries `own_display`
  (`platforms.drawn_by_meshterm`), so nothing offers to move to another terminal. Its glyph contract is
  `fontset.CARDPUTER_ZERO_CODEPOINTS`, named by `Platform.font` as the PicoCalc's is; the fold
  derives everything from the platform's font (accents, emoji, the `?` net) and quantizes
  colour only where `truecolor` is off. The path line's chips-or-arrows verdict reads the
  same font (`termfont`, after `MESHTERM_POWERLINE` and before any terminal probe), and both
  handhelds have the chevrons: Terminus natively, the PicoCalc's font in two donor slots.
  The emulator's font has the two **rounded caps** as well (`emulator.font.CAPS`, half
  circles MeshTerm draws itself, since Terminus stops at U+E0B3; JP, 2026-12-29), so its
  verdict is `full` and a route's own ends are rounded wherever the emulator draws — the
  Cardputer, the PicoCalc in full colour, the desktop emulator. `full` there promises the
  two caps and nothing else of a Nerd Font: any other patch glyph asks the inventory
  (`termfont.has_nerd_glyph`). The PicoCalc's console font has no cap and stays `core`. On
  the PicoCalc a chip can only be filled from the eight background slots, so a node's chip
  is the dim twin of its hue with the label in the hue itself (`theme.DIM_TWIN`), every chip
  span says `not bold` (bold is brightness), and our `★`, a faded hop and the composer's
  slot stand on the page, because there is no dark-grey background (`pathline._slot_colours`).
- **The PicoCalc draws its own pixels too, by default** (JP, 2026-12-28: "since it will be
  better, it should become the default"; the console mode is kept as the fallback, and
  retiring it is JP's call). Its stock image *does* give an app a text console, so here
  MeshTerm has to borrow the display and give it back (`emulator/console.py`): `take()`
  checks everything that can fail, waits for every key to be up, and grabs the keyboard
  (`EVIOCGRAB`); the display is taken only when the front end is built (`KD_GRAPHICS`, after
  an unblank), so the shell stays visible while MeshTerm starts. `give_back()` is reached
  three ways — the front end's `close`, `atexit`, and a **watchdog** child holding a pipe,
  which wakes the display and restores text mode after a SIGKILL or an OOM kill — because no
  key repairs a display the console no longer draws. Stdout/stderr that are the console are
  held in a file meanwhile and their tail replayed at the give-back (a console in graphics
  mode accepts text but does not scroll it). The pixels go to `/dev/fb0` with `write()`
  (`WrittenFramebuffer`: the driver flushes a write at once and a mapping 50 ms later). The
  session is `platforms.in_full_colour(PICOCALC_LYRA)` — same name, grid, header and lane,
  with `truecolor`, the emulator's font and `own_display` set — so every colour rule in this
  file that says "on the PicoCalc" (16 slots, bold-is-brightness, the dim twin, the
  512-glyph contract) is the **console's**, read off `Platform.truecolor`/`font`, never off
  the name; in full colour the PicoCalc gets the Cardputer's theme, chips and emoji tiles
  unchanged. **Who draws is one decision** (`cli._menu_on_own_display`): `--own-display` /
  `--no-own-display` (`MESHTERM_OWN_DISPLAY`) over the `own_display` preference (**Full
  colour**, on, next launch). The default **never fails**: `emulator.__main__.prepare`
  raises where the display can't be had — `console.NotTheConsole` for an SSH session or a
  desktop wearing the platform (no fault, logged at debug), anything else (no emulator font,
  no keyboard, no `video` group) a warning that names the fix — and the menu then runs in
  the terminal exactly as before. The explicit flag is a request, and errors. The cheap
  checks run first (`font.installed_font`, then the console, and only then the 0.64 s font
  parse), so an SSH start pays almost nothing for asking. `meshterm platform` reports
  `display` / `display_source` / `display_problem` through `framebuffer.picocalc_problem`,
  which asks every question and takes nothing. **26 rows only** there (JP): the 6x8 console
  font and its 40 rows belong to the console, and the **Console font** row is offered only
  while the console draws (`PrefSpec.console`, `by_group(…, own_display=…)`). **The display
  never sleeps there** (JP, 2026-12-29: "remove the display sleep"; one was built that
  morning and taken out the same day). A console in graphics mode does not blank, and
  MeshTerm doesn't either, for two measured reasons. The real backlight
  (`picocalc-mfd-bkl@05`) is root's, so dark could only be a black frame with the light on:
  no power saved, and a message that arrives hidden. And the console is no model: at its
  `consoleblank` (300 s) it sends no byte to the display, which keeps its last picture,
  lit, and draws nothing new until a key, so a MeshTerm left in the *console* looks alive
  and is stale. Never add a sleep back for "parity". Proven on the handheld (2026-12-29):
  the default, `MESHTERM_OWN_DISPLAY=0`, the preference off and a missing font each landed
  where they should, and SIGTERM and SIGKILL gave back a lit console in text mode. And the
  display stays live with no key: eight minutes in the Live feed under the simulator, past
  the 300 s of `consoleblank`, read by instrument and not by eye — the console stayed in
  graphics mode, the light stayed on, and 420–432 paints (56 MB) went to the display in
  every one of the eight minutes, the frame read back different each time, and the Esc
  after it answered in 108 ms (the kernel's `do_blank_screen` skips a console that is not
  in text mode). Measured against the console on the handheld
  (2026-12-28, `drive_display.py`): Esc 590–638 → 161–205 ms, a repeated ↓ 10–45 ms slower,
  start +1.3 s, idle and memory level. `meshterm emulate picocalc-lyra` shows the full-colour
  PicoCalc (`devices.PICOCALC_LYRA_DEVICE`), `--console` the console's look
  (`PICOCALC_LYRA_CONSOLE`, in `CONSOLES`, not `DEVICES`); the gallery gates the console at
  53×26 and 53×40 and `in_full_colour` at 53×26, with and without tiles.
- **The Cardputer's exit must fit its launcher's grace.** A held Esc there is the
  launcher's own way out (SIGTERM at 3 s, SIGKILL 3 s later, letting go or not), which is
  where hold-to-quit's timing comes from (see **Navigation**). MeshTerm's whole exit was
  measured at 1.3 s with the Cap (2026-10-06), so don't add a slow step to teardown.
