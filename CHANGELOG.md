# Changelog

This page lists the notable changes to MeshTerm. The newest version is first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The
version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The
releases below 1.0.0 used one more rule: while the major version is `0`, a **minor** bump
can change how things behave. From 1.0.0, a change that breaks the command line, the
`--json` answers, the configuration keys, or the preference names waits for the next major
version.

## [Unreleased]

### Added

- **A program in Python can keep one connection to the device open, and run the commands
  of the command line on it.** `meshterm.api` is a new module. Its `Session` runs the same
  commands as `meshterm`, with the same options, and it answers with the document that
  `--json` prints: `await mesh.run("chat", "send", "on my way", to="Alice")` is
  `meshterm chat send "on my way" --to Alice`. Each run of the command line opens the
  connection and closes it again, and over Bluetooth that takes seconds. A session
  connects one time, which is what a bot or a bridge needs. A command that fails raises
  one of four errors, which match the exit statuses 1 to 4. A session prints nothing and
  never asks a question. It also waits between two transmissions, as the menu does, so a
  loop of commands cannot become a burst on the mesh. A session can also listen:
  `async for message in mesh.messages()` gives each message when it arrives, and
  `mesh.packets()` gives each packet that the device hears. A session that listens stores
  what it hears, as the menu does, so a message that a program took is not lost for the
  menu. A session checks its connection. When the device is gone, the command that runs
  and each stream raise `LinkLost`, and `await mesh.reconnect()` waits for the device to
  come back. The interface is **provisional**: it is new, it can change in a later
  release, and the promise of version 1.0.0 does not cover it yet.
  [The Python interface](docs/api/README.md) is the guide, and
  [the Python cookbook](docs/api/cookbook.md) has five complete programs, which are also
  files in `examples/`.
- **Homebrew installs MeshTerm**, on a Mac with Apple silicon and on Linux:
  `brew install jpmartineau/meshterm/meshterm`. Homebrew installs Python and the libraries
  for you, and macOS shows no warning, because you do not download a binary. After that,
  `brew upgrade meshterm` gets each new release. Type the full name, with its two slashes,
  because it tells Homebrew that you trust this formula. On an Intel Mac, the download
  stays the better way, because Homebrew must build Python from the source there
  ([#48](https://github.com/jpmartineau/MeshTerm/issues/48)).

### Changed

- The guides to the uConsole and to the Cardputer Zero now install the package from PyPI:
  `pip install 'mesh-term[spi]'` gets MeshTerm and the library for a radio on the SPI bus.

### Fixed

- **`meshterm monitor` no longer loses the messages that arrive while it runs.** A device
  gives its waiting messages to a program that listens, and then it deletes them. A
  capture listened, and it stored the packets but not the messages. Thus a message that
  arrived during a capture was in no history, and the menu never showed it. A capture now
  stores each message, and `chat history` has it.
- **`meshterm chat send` refuses a message that is too long.** A direct message holds 150
  bytes of UTF-8, and a channel message holds 130. A device discards a longer message and
  gives no error. The menu always stopped such a message, but the command did not count
  the bytes. It answered that the message was sent, with exit status `0`, and nobody
  received it. The command now refuses the message before it connects, as a usage error
  with exit status `2`, and it tells you the length and the limit. `meshterm courier queue`
  does the same, because the courier sends its entry as a direct message.
- **`meshterm chat listen` is a command again.** It prints each message when it arrives,
  and `--json` gives one record for each message. The command left the command line by
  accident in an earlier version, although the manual still described it.

## [1.0.7] - 2026-12-29

**MeshTerm is now on PyPI.** `pip install mesh-term` installs it, and you do not have to
give the address of the repository. The app itself is the same as in 1.0.6.

### Added

- **`pip install mesh-term` installs MeshTerm.** Until now, an install with `pip` or with
  `pipx` took the address of the repository on GitHub. It got the code of that moment, and
  not a release. MeshTerm is now a package on [PyPI](https://pypi.org/project/mesh-term/).
  Thus `pip install mesh-term` and `pipx install mesh-term` get the newest release, and
  `pip install --upgrade mesh-term` gets each later one.

  The name of the package has a hyphen, because PyPI does not permit the name `meshterm`.
  The command stays `meshterm`, with no hyphen. The install from the repository still
  works. It is now the way to get a change before its release. The
  [README](README.md#or-install-with-pip) has the commands.

### Changed

- The guide to the PicoCalc now recommends two batteries. It also says what the PicoCalc
  uses the network for: its clock, the map, the place names, and the updates.

## [1.0.6] - 2026-12-29

**The PicoCalc now shows MeshTerm in full colour, and the Cardputer Zero can draw colour
emoji.** On the PicoCalc, MeshTerm now draws the display itself, as it does on the Cardputer
Zero, so it has each colour that a desktop terminal shows. A file of small pictures, which a
new script builds, gives colour emoji to node names, to messages, and to the icons of
MeshTerm on the two handhelds. Hao Liu (@TheRealHaoLiu) wrote the emoji work. The display
that MeshTerm draws is also faster, a path has rounded ends there, and Esc acts as soon as
you release the key.

### Added

- **The Cardputer Zero can draw colour emoji.** Its font has no emoji, so until now each
  emoji in a node name or in a message became a `?`, and each icon of MeshTerm was a small
  mark of the font. But MeshTerm draws that display itself, in full colour. Now it can draw
  each emoji from a small picture of 12×12 pixels, in the two cells that an emoji occupies.
  Flags, skin tones, and emoji that are joined from several parts are each one picture. A
  reaction to a message shows its emoji too, where it was `<3` or `+1` before. The icons
  of MeshTerm become emoji also: the padlock of a locked contact is now a padlock, where it
  was the mark `⚿`.

  The pictures are one file, `emoji-12.bin`, in the folder that has the font of the display.
  MeshTerm does not ship that file yet. A new script,
  `scripts/cardputer-zero/build-emoji-tiles.py`, builds it from a folder of emoji pictures,
  for example those of Noto Emoji. Without the file, the display is the same as before. If
  the file is damaged, the log says so. The
  [guide to the Cardputer Zero](docs/devices/cardputer-zero.md#colour-emoji) has the steps.
  The emulator on the desktop draws them too. Thank you to **Hao Liu** (@TheRealHaoLiu),
  who wrote it.

- **The PicoCalc shows MeshTerm in full colour.** Until now, the Linux console of the
  PicoCalc drew MeshTerm. Thus MeshTerm had the 16 colours and the 512 characters of that
  console. Now MeshTerm draws the display itself, as it does on the Cardputer Zero. The
  screen is the same screen of the PicoCalc, with each colour that a desktop terminal
  shows, and with the font of the Cardputer Zero, which has more characters. With a file
  of emoji pictures, it draws emoji too, as the Cardputer Zero does. And Esc acts as soon
  as you release the key.

  It needs one thing: the font in which MeshTerm draws the display. Run
  `meshterm emulate --fetch-fonts` one time on the PicoCalc. The setup script of the
  guide does this for a new install. Without the font, MeshTerm runs in the console as
  before, and its log says why. It also runs as before in an SSH session, which has no
  display to draw on. `meshterm platform` now says who draws the menu, and what is in
  the way.

  The console is still there. Set the new **Full colour** preference to off to keep it,
  or start MeshTerm with `--no-own-display` for one run. One thing is only in the console:
  its 6x8 font and the 40 rows of that font. In full colour, the screen has 26 rows. When
  MeshTerm ends, in any way, the console comes back as it was. The display stays on, so
  you always see a new message when it arrives. In the console, the display stops after
  five minutes with no key press: it keeps its last picture until you press a key.

  The emulator on the desktop shows the PicoCalc in full colour too.
  `meshterm emulate picocalc-lyra --console` shows it as the console draws it. The
  [guide to the PicoCalc](docs/devices/picocalc-lyra.md#full-colour) has the details.

### Changed

- **The Cardputer Zero paints its display faster.** MeshTerm draws that display itself,
  one cell at a time. Two steps are now several times faster: the step that reads the text
  of a frame, and the step that paints the pixels. So a change of screen has less delay.
  Each pixel is the same as before. The emulator on the desktop is faster in the same way.

- **A path has rounded ends on the handhelds.** MeshTerm shows a path as a row of
  coloured chips, one for each node. In a terminal with a Nerd Font, the first chip and
  the last chip of a path have a rounded end. The font of the handhelds has no such
  shape, so the ends were square there. Now MeshTerm draws the two rounded ends itself
  on the Cardputer Zero and on the PicoCalc in full colour. The name of a sender and a
  mention in a chat are chips too, so they get the same end. The console of the PicoCalc
  keeps the square ends, because its font has no free place for a new shape. The
  emulator on the desktop shows the rounded ends too.

- **Esc acts at once on the Cardputer Zero.** Until now, a press of Esc had its effect
  half a second after you released the key. MeshTerm waited for more characters, because
  a terminal can send an arrow key as an Esc and then the rest. But where MeshTerm draws
  the display itself, each key arrives whole, so that wait gave nothing. Now a screen
  closes as soon as you release Esc. The emulator on the desktop and the PicoCalc in
  full colour have the same change. A hold of Esc still quits.

## [1.0.5] - 2026-12-27

**MeshTerm now shows which nodes route on fewer bytes of a key than your radio.** That is
the new Hash widths page. MeshTerm also counts the free contact slots of your radio, and a
sweep keeps more of the contacts that you need. A GPS on your computer can set the location
of your radio. A route graph has far fewer crossings, and a channel message shows on the
routes of its sender. This release also fixes Bluetooth with the newest MeshCore library,
the older Cap LoRa868 of the Cardputer Zero, and a radio on the SPI bus that dropped its
connection.

### Added

- **A GPS on your computer can set the location of your radio.** Most MeshCore companions
  have no GPS. Their location is whatever somebody typed, and it is wrong as soon as you
  carry the radio to another place. If the computer that runs MeshTerm has a GPS receiver,
  MeshTerm now reads it and sets the location of your node from each fix. Your node then
  tells the mesh where you are, as a radio with its own GPS does.

  Switch it on with the **Set location from a GPS** preference. It is off until you ask,
  because MeshTerm never reads the hardware of your machine, and never writes to your
  radio, without your word. Two more preferences hold back how often MeshTerm writes:
  **GPS interval** is the shortest time between two writes, and **GPS move** is how far
  you must travel before the next one. The first fix is always written, because it is the
  one that corrects a location from last week.

  Any receiver with a serial port works, and none of them needs a driver. Name the port in
  a `[gps]` table in `config.toml`. MeshTerm also knows the side port of M5Stack's
  Cardputer Zero, which needs no configuration: it powers that port, sets it to carry a
  serial line, and reads a unit such as M5Stack's **Unit GPS v1.1** that you plug into it.
  It puts the port back as it found it when you quit.

  On the Cardputer Zero, a GPS unit on the side port and a Cap LoRa cannot both work. The
  side port and the header that a Cap goes on are the same serial port, and each Cap
  carries a GPS of its own. A Cap is driven by a small node that MeshTerm runs beside the
  app, and that node reads the GPS of the Cap. MeshTerm never opens a port that such a node
  already reads. So while a Cap drives your radio, MeshTerm leaves the side port alone and
  uses the GPS of the Cap. Connect to a companion instead, and the side port is yours, also
  with the Cap still fitted. If you then connect to the Cap again, MeshTerm gives the port
  back to it at once.

  MeshTerm also says in the log what the port gave, twenty seconds after it opens it: that
  nothing answered, that something answered which is not a GPS at that speed, or that the
  receiver works and has no fix yet. A port that opens proves nothing by itself, and
  without those lines a receiver that is absent and one at the wrong speed look the same.

  This needs Linux or macOS. Refer to
  [Configuring MeshTerm](docs/guide/configuration.md#a-gps-on-this-computer) and
  [the Cardputer Zero manual](docs/devices/cardputer-zero.md#a-gps-on-the-side-port).

- **A Powerline preference, for path chips over SSH.** Over SSH, MeshTerm cannot read the
  font of your terminal, so it drew plain arrows also when your font is a Nerd Font. Now you
  can tell MeshTerm. Go to Preferences → Display → Powerline, and set `full` or `off`. `auto`
  is the default, and it reads the font as before. The `MESHTERM_POWERLINE` environment
  variable still has priority, for one run. Diagnostics shows the source of the decision, for
  example `powerline full (preference)`. The row is not on the PicoCalc or the Cardputer
  Zero. MeshTerm draws the console of those two with a font of its own, so it already knows
  what they can draw. ([#46](https://github.com/jpmartineau/MeshTerm/issues/46))

- **The Hash widths page shows which nodes route on fewer bytes of a key than your radio.**
  Each packet says how many bytes of a public key its sender uses to name the repeaters of
  a route: one, two, or three. A mesh must agree about that number. With one byte, two
  nodes near each other often share a hash, and a repeater then cannot tell which of them
  a route means. So a busy area moves to two or three bytes, and a node that stays on one
  byte is the node whose routes go wrong. Nothing on its own screen tells its owner.

  The new page is in the Watch section of the menu, and on the command line it is
  `meshterm hashwidths`. A histogram of the widths comes first, with your own width named.
  Then the nodes follow, in one section for each width, the narrowest first. Ctrl with the
  arrow keys sorts the nodes inside each section, and Enter opens the page of a node, your
  own included. MeshTerm learns the width of a node only from its adverts, because only an
  advert names the node that wrote it. A local advert, which no repeater carries farther,
  does not say the width, so MeshTerm reads it from an advert that floods. It also reads
  the width from the adverts that are already in your history, so the page knows most of
  the nodes that you heard before.

  A node under your width now carries a warning sign wherever MeshTerm names it: in a chat,
  in the Messages list, and in Contacts. Where there is room, the sign comes with the
  number. In a chat, the width is the last field of the sender chip
  (`Olivier.T │ ⚠ 1 byte`). Where your terminal draws arrows and not chips, the width
  follows the name as `(⚠ 1 byte)`, and Contacts writes the same note after the name. The
  Messages list, and a list on a handheld, have room for the sign only. The node page says
  both widths, the width of the node and yours.

  MeshTerm draws the plain form of the sign, and not the one of your emoji font, so the
  sign has the amber of every other warning in the app. A patched Nerd Font gives a filled
  triangle instead. On a chip, the sign stays amber on the dark fill, also when you select
  the message.

- **MeshTerm counts the free contact slots of your radio each time that it connects.** A
  radio holds a fixed number of contacts. When its table is full, it cannot add a node that
  it hears. Worse, a direct message from a node that has no contact on the radio is lost,
  and no error says so. Now, when there are fewer free slots than you want, the **Archive
  contacts…** row of the Contacts list shows how many are left, in amber.

  Two preferences in the Nodes group control this. **Contact headroom** is how many free
  slots you want: 10 by default, and 0 switches the count off. **When it fills up** says
  what MeshTerm does then: offer a sweep (the default), sweep on its own, or nothing. A sweep
  on its own archives only as many contacts as it needs, and never a protected one. MeshTerm
  does not count a radio whose firmware does not report the size of its table, because a
  guessed size could archive contacts for no reason.

- **`meshterm contacts sweep` archives the weakest contacts from a script.** Until now, the
  menu was the only way to make room on a full radio, and it asks one question at a time.
  The command takes the whole policy at once: how many contacts to keep (`--keep` or
  `--keep-percent`), how long a contact must be silent (`--older-than-days`), which roles
  (`--type`), and a maximum (`--max`). Each limit that you add can only make the sweep
  smaller. `--dry-run` shows what it would take, and `--yes` takes it. With neither, or with
  no limit, the command archives nothing. The menu and the command rank the contacts in the
  same way, and a protected contact is safe from both. If MeshTerm cannot keep the archived
  record of a contact, the sweep leaves that contact on the radio and reports it as failed.
  Refer to [the command line manual](docs/cli/README.md#meshterm-contacts-sweep).

- **The Locked contacts list shows each lock, when you set it, and which locks do nothing.**
  The last row of the Contacts list opens it, while something is locked. A lock keeps a
  contact out of each sweep. But MeshTerm already keeps a contact that you wrote to, that
  you manage, that you starred, or that wrote to you, so a lock on such a contact adds
  nothing. The list names the rule that already keeps each one, and puts those locks first.
  Enter takes one lock off. One row takes off each lock that a rule covers, and it asks
  first. A lock from before this version has no date, because MeshTerm cannot know when you
  set it. The list also shows the locks that you set on your other radios.

- **A node page names the repeaters that bring the node to you.** The Info tab has a new
  **via** row. It names the repeaters that carried the packets of this node to you, the
  busiest first, with how many packets came each way. It names three of them and counts the
  rest. A repeater that no contact names shows its key prefix in grey. A node that you only
  heard direct has no such row.

### Changed

- **A lock now holds on each of your radios.** Each radio kept its own locks, so a contact
  that you locked on one companion could be swept from the next one. A lock is your
  decision about a node, so it now holds wherever you connect. The first time that you run
  this version, MeshTerm joins the locks of all your radios into one set. An archive stays
  with the radio that the contact came off.

- **The sweep keeps more of the contacts that you need.**

  - A contact with a message waiting in the outbox is never swept, because the courier
    must be able to deliver it.
  - A companion that wrote to you is never swept. A radio drops a direct message from a node
    that it does not hold, with no error, so an archived friend could write to you and you
    would never know.
  - A repeater that carries your own traffic gets a better score. MeshTerm counts the
    repeaters of your traces and of your path discoveries. Before, the sweep could offer to
    archive the repeater that each of your messages goes through.

- **Clock drift sorts the nodes inside each of its sections.** Ctrl with the arrow keys
  chooses the column and the direction, and the sort applies to each section at the same
  time. No node moves to another section. The key of each node is now the last column, and
  ← and → scroll a row that is wider than the screen.

- **A node with no name now sorts after every named node.** A list draws such a node as
  `unknown`, and it sorted the node by that word, among the names that start with "u". Now
  these nodes come last in a sort by name, in both directions, and last in a tie in each
  other sort. This applies to each list of nodes and to `meshterm contacts`.

- **A sender chip now divides what it says into fields.** Where your terminal draws the
  rounded chips, the star of your own node, the padlock of a locked contact, and the name
  each get a field of their own, with a thin line between them: `★ │ johnputer`. The line
  is nearly as tall as the row, and it is drawn in a colour halfway between the name and
  the chip behind it, so it divides the fields without competing with them. A message you
  pick turns its name white, and the lines between the fields stay as they were: the
  selection lights the words, and not the chrome around them.

- **A node that never said what kind it is now shows a ring in the lists.** A node states
  its kind in an advert: a companion, a repeater, a room server, or a sensor. A node you
  only overheard has never said, and a node you kept from a sweep may not have said since.
  Every list drew those as the filled dot of a companion, which is a claim nothing made. On
  one test radio that was 68 nodes out of 107. The Contacts list, the Hash widths page,
  Clock drift, the sweep, the watchtower, and the header of a node page now show the grey
  `○` of an unidentified node there. It is the same answer the command line already
  printed for the same row.

  The drawings keep the dot. On a route graph, on the fan of the mesh walk, on the map, and
  on the area plot of a record, a node is one cell with its name in a label beside it, and
  the ring already means a node the drawing cannot name at all. A node whose name is on the
  screen must not take the mark that says it has none, so a missing kind leaves the plain
  `●` there.

- **A name chip that opens on a mark sits a little tighter.** Our own star, the padlock of
  a locked contact, and the stamp of an archived one all stand in front of the name on the
  chip. Each of those marks carries space of its own, so the pad in front of it read as a
  gap between the edge of the chip and what is in it. That pad is gone. A chip that opens
  on a name is unchanged, and so is the chip that is nothing but the star, which is your own
  end of a route.

- **A route graph now draws its paths with far fewer crossings.** A route graph shows each
  path between two nodes as a line through the repeaters that carried it. MeshTerm draws
  one on the Routes tab of the node page, on Message paths, in the packet viewer, and on a
  record of the trophy case. On a node with many routes, the lines crossed each other again
  and again, and a line often ran through a repeater that its path did not use. A path was
  then hard to follow from one end to the other.

  MeshTerm now looks for the order of the paths, from top to bottom, that makes the lines
  cross least. A repeater is free to sit higher, lower, more to the left, or more to the
  right when that gives the lines room. A line that passes a repeater of another path goes
  around it, and it holds a place of its own beside that repeater to do so. No path must be
  a straight line across the middle, but the path with the best evidence still bends least.
  On the route graphs of one real mesh, approximately three crossings in four are gone.

  The lines are also more level, and a graph needs fewer rows. Where a repeater can be in
  more than one position from left to right, MeshTerm puts it where its path bends least
  and where the repeaters spread evenly across the graph. Two lines that leave the same
  repeater, or that arrive at the same repeater, draw as one line near that repeater, and
  they divide farther along.

  Where two lines draw as one, a tall graph can also be less tall, so it leaves more of the
  page for the text under it. The path with the best evidence then steps up or down one
  time. It never goes up and then comes back down, and a small graph keeps that path
  straight.

  A place where the lines divide is also easier to read. Where the graph has room, a
  repeater no longer sends two lines upward together, or two lines downward together. One
  of the two lines stays with another line a little longer, and it leaves that line farther
  along. A repeater can also move one position along its own line when that makes a fork
  simpler. And two lines no longer go far from each other around a large empty space: they
  come together earlier, or they divide later.

  A repeater with four lines on one side was the hardest place to read. MeshTerm now draws
  two of those lines as one line near the repeater, and the two divide one position
  farther along. To make room for that, a repeater can push its neighbours one position
  along, and a graph can get one more position from left to right. The graph gets no new
  crossing and no new row for it.

  A graph on a small screen keeps the same order and puts its lines nearer to each other,
  so it also fits the two handhelds. Only on the smallest screens can a line still touch a
  repeater that it passes. And the graph still does not move when you select another route:
  only the colours change.

- The packet viewer shows the `from` row above the `to` row, because a route starts at its
  sender. It also shows the `scope` row above the `route` row, so the word of the route is
  directly above the chain of repeaters that it describes.

### Fixed

- **A channel message now shows on the Routes tab of its sender.** A channel packet does
  not say who sent it on the air. MeshTerm stored it with no sender, so the repeater that
  first heard the sender was lost, and a message that came to you through that repeater was
  on no route of the sender's node page. MeshTerm holds the key of each of your channels,
  so it now reads the name of the sender in the message and finds the node. The Routes tab
  shows the chain of repeaters that the packet went through as a route marked "as heard",
  with how long ago. Each such route leaves through a repeater that no other row of the tab
  names. MeshTerm also does this for the channel packets that are already in your history.
  A name that two nodes use gives no sender, because a guess would draw a false route.

- **MeshTerm no longer invents direct neighbours from direct-routed packets.** A flooded
  packet lists the repeaters that it went through. A direct-routed packet lists the
  opposite: the repeaters that it must still go through. MeshTerm read both lists in the
  same way, so it took the far end of a direct route for a neighbour of your node, and gave
  that false link the signal strength of the reception. On one radio, 39 of its 97 direct
  neighbours came from this error. Now a direct-routed packet adds only the links between
  the hops that it names, as a route that its sender wrote.

- **The courier delivers to a contact that a sweep archived.** A radio can only send to a
  contact that it holds. The courier waited for an archived recipient to come back, nothing
  brought it back, and the message never left. Now the courier adds the contact back to the
  radio and delivers, and it says so in the log and in a Watchtower alert. If the radio
  refuses to take the contact back, for example because its table is full, the message stays
  queued, and the log says so one time. When you archive a contact from its node page while
  a message waits for it, the confirm says that the courier will add the contact back.

- **A contact that your radio adds back after a sweep no longer loses its archive.** When
  auto-add is on, a radio adds a contact again when it hears an advert. MeshTerm then forgot
  that a sweep had taken the contact, and the Archived list became shorter with no word.
  Now the contact is live again, and its node page has an **archive** row, for example
  `came back 2026-12-11 · archived 2026-11-20`. The log also says it one time.

- **The Archived list shows the newest name and position of each node.** MeshTerm wrote an
  archived record one time, on the day of the sweep. It kept hearing the node, but the
  record kept the old name and the old position. Now the Archived list reads your history
  each time that you open it, so a node that changed its name is in the list under its new
  name. Only a reception that is newer than the record can change it, so an old name never
  comes back. On one real store, 6 of 761 archived records had a new name, and 11 had a new
  position.

- **A node named with a symbol no longer pushes a name off the route graph.** The route
  graph, the map and the fan of the mesh walk draw on a grid of fixed cells, and each of
  them gives one cell to each letter of a name. A name arrives over the radio, and anybody
  can put anything in one, so these drawings first take out every character that does not
  fit a single cell. That test asked the wrong question. It used the Unicode table of East
  Asian width, which calls a sign such as `☣` or `✌` narrow, while your terminal draws it
  from its emoji font and gives it two cells. One such sign in one name made the whole row
  one cell wider than the drawing had room for, and the frame around it wrapped the last
  name of the row onto the next line, at the far left, far away from the node it belongs
  to. On a node whose route graph ran from `🐀River Rat ☣` on the left to our own node on
  the right, our name came out under the contact rather than under our star.

  The drawings now measure a name exactly as the part of MeshTerm that paints it does, so
  the two can no longer disagree. A sign that your terminal would draw in two cells is
  taken out of the drawing, the same as an emoji always was, and the names that are left
  stay where the markers they name are. Nothing changes in a list, in a chat or on the
  node page, where a name keeps every character it came with.

- **A radio on the SPI bus no longer drops its connection again and again.** On a machine
  that drives the radio itself, such as M5Stack's Cardputer Zero or a uConsole, MeshTerm
  starts a small node beside the app and talks to it over a local socket. The client
  library counts the frames that go each way on such a socket, and it calls the link dead
  when the sent count goes five ahead of the received count. Those are the counts of the
  whole run, and nothing puts them back, so every group of commands that MeshTerm sent
  together used up part of the budget. When the budget ran out, the connection dropped, the
  app offered to connect again, and the next run ran out in its turn. MeshTerm now keeps
  the counts level on that socket. A real break is still caught, by the socket itself and
  by the node beside the app, which MeshTerm watches.

- **The log now says what the client library saw.** Setting the **Log level** preference to
  DEBUG asked for everything, but the library stayed at INFO, so the line that says why a
  link was declared dead never reached the file. The library now follows the level you set.

- **Page Up and Page Down now move by one page.** They moved by more, and sometimes by
  much more. A page is a screen of lines, but MeshTerm counted rows, and a row is not
  always one line. A section heading takes a line, the blank line before it takes another,
  and a message in a chat takes as many lines as its text needs. Every one of those was
  added to the jump. So one press of Page Up in a list of six groups moved 23 lines where
  a page was 19, and in a chat it could pass several screens at once. Both now move by
  exactly one screen of lines, they always move at least one row, and they stop at the
  first row and at the last.

- **The Clock drift page says how to leave on the PicoCalc.** Its title gave the number of
  nodes and the number of clocks that are out of sync. On the small screen of the PicoCalc,
  a title that long left room for `Esc` and not for `Esc back`. The title now gives only
  the number of clocks that are out of sync. The histogram under it still gives the total.

- **Bluetooth works again with the newest MeshCore library.** Version 2.3.24 of that
  library changed how it writes to a radio, and MeshTerm did not follow the change. The
  link opened, no command ever left your computer, and MeshTerm reported that your
  companion is not a MeshCore companion at all. Anybody who installed MeshTerm from source
  or with `pip` after 2026-12-09 met this on every Bluetooth radio. The downloaded
  programs of version 1.0.4 were built before that library came out, so they never had it.
  MeshTerm now also names the oldest and the newest version of that library that a radio
  has answered. Each downloaded program is built with the exact version that was tested.
  Thus a new version of the library cannot reach you before somebody has tried it on a
  radio. Thank you to **maxlover55**, who found this and who named the version that works.
  ([#51](https://github.com/jpmartineau/MeshTerm/issues/51))

- **The older Cap LoRa868 of the Cardputer Zero connects without a profile of your own.**
  Version 1.0.0 taught MeshTerm to drive that Cap, which has no antenna switch and no
  switch chip at I2C address `0x43`. It was not enough. MeshTerm asked that address what
  was there, and accepted only some of the answers that mean "nobody is at this address".
  The Cardputer Zero gives another one, an input/output error, which MeshTerm read as a
  broken bus. So an owner of the older Cap read "0x43 on /dev/i2c-1 could not be read" and
  still could not connect, and the only way through was to write a profile by hand.

  Now each failure to read that address means the Cap with no switch chip, and MeshTerm
  goes on to ask the radio itself what it is. Nothing is lost by this, because the radio
  is what proves that a Cap is attached. A Cardputer Zero with no Cap at all still says
  that no radio answered. MeshTerm also gives a slow power rail its full second before it
  calls any bus broken, instead of stopping at the first error.

  If you wrote a profile to work around this, you can delete it and let MeshTerm find the
  Cap. Reported on the M5Stack store by MiljanArt, who found the workaround as well.
  ([#47](https://github.com/jpmartineau/MeshTerm/issues/47))

## [1.0.4] - 2026-12-08

### Fixed

- **MeshTerm starts again on Python 3.10.** Every command stopped at once, `--help`
  included, with a message about a name that it could not import. The cause was one line of
  the new reactions code, which asked for a part of the Python library that only Python 3.11
  and later versions have. MeshTerm says that it needs Python 3.10 or later, so that line
  made the two disagree.

  This touched you only if you installed MeshTerm with `pip`, or if you run it from the
  source, on Python 3.10. Each download on the release page carries its own Python, so none
  of them was affected, and the Cardputer Zero package was not either.

## [1.0.3] - 2026-12-07

### Added

- **You can mute a node, and not only a channel.** A mesh has automatic nodes on it, and
  one of them can fill a public channel on its own. Until now the only switch was on the
  channel, which quietened everybody on it. Now the switch is on the node.

  Open the node from your Contacts list and choose **Mute node**. From a conversation, press
  `^O` on one of its messages to reach the same page. That works for **everybody who
  writes**, and not only for the nodes your radio added: a bot you never added gets a page
  of what MeshTerm overheard, with the mute on it. A channel writer that nothing can
  identify gets a page too, with the mute as its only row.

  **To see what you muted, and to undo it, open Muted nodes** at the end of your Contacts
  list. Enter on a row lets that node speak again. This list is the only place that can show
  everything: a node you never added, and a name, are in no other list. On
  the command line:

  ```
  meshterm mute add "Weather Bot"    # silence it
  meshterm mute list                 # who is silenced
  meshterm mute remove "Weather Bot" # let it speak again
  ```

  A muted node makes no sound and adds nothing to your unread count, wherever it writes.
  A channel and a room board also stop showing its messages, because there are other
  people in those conversations and you asked for this one voice to go. A direct chat
  keeps its whole transcript: there is nobody else in it, and an empty screen is no
  answer. Your Contacts list marks a muted node with `🙊`.

  **Nothing is lost.** MeshTerm still writes down every message that it hears. An unmute
  brings all of them back, in their places, including the ones that arrived while the node
  was muted. The node is never told, and your radio goes on receiving it.

  A mute follows the node and not its name, so a node that renames itself stays muted. The
  one exception is a channel sender that MeshTerm cannot place. A channel packet carries no
  sender field, so a sender writes its own name in front of its text, and a node that never
  advertised is only that name. MeshTerm then mutes the name, and says so when you set it.
  That mute is the weaker of the two: the node leaves it behind by writing another name,
  and another node that writes the same name is caught by it. Such a mute is also the one
  that nothing else can show you, which is why the Muted nodes list exists. Either way, a
  message that only *mentions* a muted node is never silenced, because the name is matched
  where the sender writes it and nowhere else.

  A muted contact that you have not locked is also the first thing the contact sweep offers
  to archive, since a node you silenced is a poor use of a slot in your radio's contact
  table. A lock still wins: a locked contact is never swept, muted or not.

  Thank you to **Dxa** on Discord, who asked for this.
  ([#45](https://github.com/jpmartineau/MeshTerm/issues/45))

- **A reaction from another app shows under the message that it answers.** When somebody
  taps a heart or a thumbs up on one of your messages, their app does not send a special
  kind of packet, because MeshCore has none. It sends an ordinary message with a code in
  it, like `r:6801:02`. Until now that code arrived in your chat as a line of noise.
  MeshTerm now reads it and puts it where it belongs, under the message it answers, with
  the people who sent it:

  ```
  Alice
      10:04  the relay is back up
             👍 Carol, Erin
             🔥 Frank
  ```

  Each emoji takes one line, so you see how many and who without counting marks. A
  reaction takes no row of its own, so a busy channel does not fill your screen with
  them. MeshTerm reads the three codes that are in use, from MeshCore Open, Offband,
  meshcore-web, MeshCore One, and PocketMesh.

  Where MeshTerm never heard the message that a reaction answers, there is nothing to put
  it under, so it keeps a row of its own and reads `👍 reacted`.

  On the PicoCalc and the Cardputer Zero, whose small fonts hold no emoji, a reaction
  shows in ASCII instead: a heart is `<3`, a thumbs up is `+1`, and a trophy is
  `(trophy)`. MeshTerm does not send reactions.

### Changed

- The subject of a row in the live feed is cut only where the screen cannot hold it.
  The lane had one fixed width of 18 cells, so a longer node name was cut on every
  screen, and a wide terminal left the cells beside it empty.

- MeshTerm says **Goodbye** when it closes. It said `bye 73!`, and `73` is ham radio's
  way to send best regards. Only some of the people on a mesh are ham operators.

### Fixed

- **A message that you send now carries the time that it went out.** Before, it carried
  the time when the wait for its acknowledgement ended, which can be seconds later.
  A reaction to one of your own messages is matched by that time, so the old stamp made
  those reactions hard to place.

- **`db_path` in your config file now understands `~`.** A line such as
  `db_path = "~/.meshterm/meshterm.db"` made a folder *named* `~` and put the database in
  it. That is more than untidy: the person who wrote the line then clears what they believe
  is that folder, with a command that removes their real home directory instead. A `~` at
  the start of the path now means your home directory, as it does everywhere else.

  A **relative** `db_path` is also read against your MeshTerm folder now, and no longer
  against the folder you happen to start MeshTerm from. One install was writing a database
  under each folder it was started from, and each one held a different history. If you were
  relying on the old behaviour, write the path out in full. An absolute path is untouched,
  and `--db` on the command line still means the folder you are in, because that is where
  you typed it.

  Thank you to **daouda40**, who reported it.
  ([#40](https://github.com/jpmartineau/MeshTerm/issues/40))

## [1.0.2] - 2026-11-28

### Added

- **You choose which F-key scrolls up on the handhelds.** On the PicoCalc and the Cardputer
  Zero, two neighbouring chips are often the two ends of one move: paging up and down, or
  zooming the map out and in. MeshTerm put the up end on the key nearer the edge of the row,
  so the pager read `Page down, Page up` on the right of the lane while the section jumps
  read `Sect up, Sect down` on the left. That suits two thumbs resting on the two edges of
  the keyboard, and it is still what you get. But it means one pair goes up on the left and
  another goes up on the right, and a user told us that reading the whole row left to right
  makes the two look like a mistake. **Preferences → Keyboard → Up and down** now takes four
  answers: up on the **outside** key of each pair (what MeshTerm always did), up on the
  **inside** key, up on the **left** key of every pair, or up on the **right** key. The
  change applies to every screen at once, and to the Shift bank with it, so the jump to the
  top of a page stays on the same key as paging up. Thanks to **unclelit** for saying so.

- **The Cardputer Zero can navigate without the Fn key.** On that handheld, each arrow and
  each F-key is Fn and one more key. Fn+F is up. Fn+Z, Fn+X, and Fn+C are left, down, and
  right. Fn+4 to Fn+8 press the five chips along the bottom of the display. Thus one step
  through a list needs two fingers. But most pages write nothing with the plain letters and
  digits, so those keys can do what the legends on them already promise.
  **Preferences → Keyboard → Navigation keys** takes three answers. **Always, no filters**
  is the new default: it turns the find off wherever a page works without it, and gives the
  plain keys to the navigation there. We used all three on the handheld, and this one is the
  best to hold in one hand. **Where nothing filters** keeps each find, and gives the plain
  keys to the navigation only where no page finds as you type. **Hold Fn** is the keyboard
  of yesterday, for a user who wants each plain key to stay what it is. A page that must
  take your text, such as a chat, always keeps its keyboard. Fn continues to work with each
  answer. The title bar says which keys are live: its scroll arrows take the orange of
  the F-key chips while the plain keys navigate. With **hold Fn**, they take that orange
  while you hold Fn. Thanks to **unclelit** for the report.

### Changed

- **The Preferences page has sections that say what they hold.** **Display** had become the
  place for everything that was not clearly somewhere else: the colours and the console sat
  beside the keyboard of a handheld, the rule for a node with a wrong clock, and the window
  that the Clock drift page reads. Three sections now take that work. **Nodes** holds what
  MeshTerm makes of a node it hears: which key owns a shared name, and where the place of a
  node comes from. **Time** holds the two clock rules and the time format of the command
  line. **Keyboard** holds the two handheld keyboard answers, up and down on the F-keys and
  the navigation keys. Display keeps what MeshTerm paints on your terminal. No preference
  changed its name, its value, or what it does, so your `preferences.toml` and your scripts
  read the same as before.

- On the Cardputer Zero, MeshTerm writes a warning to its log when the keypad leaves the
  I2C bus that it shares with the battery gauge and the clock. Until now, a keyboard that
  went away looked exactly the same as a frozen app.

## [1.0.1] - 2026-11-25

### Added

- **A chat says which of its senders is archived, and ^K brings one back.** A sweep takes a
  contact off the device and MeshTerm keeps the whole record, but the radio can no longer
  address that node. Until now a conversation gave no sign of it: the sender looked exactly
  like a live contact. Its chip now carries `💾` before the name, in the place where a locked
  contact carries its padlock. The two marks never meet, because only a live contact can be
  locked. Select such a message and press ^K: the contact goes back on the device, the mark
  goes away, and the key is the lock again. A full contact table is the one thing that can
  refuse the write, and it says so. ^O opens the node page of an archived author too, which
  it could not do before.

### Changed

- **One word for the reverse of an archive: unarchive.** The node page row reads
  `Unarchive contact` under `Archive contact`, and the Archived contacts list, the sweep
  confirm, and the delete confirm say the same word. It was "restore", which MeshTerm also
  says about settings, channels, device routes, and the map, so the word said less each
  time it was used.

## [1.0.0] - 2026-11-23

**MeshTerm reaches 1.0.** The command line, its `--json` answers, the configuration keys,
and the preference names are promises from now on. A change that breaks one of them waits
for 2.0. This release also gives MeshTerm sounds for the messages that you want to know
about, a device page that reports everything the companion knows, the neighbours that a
repeater hears, a relay mark on each channel message that you send, and the older LoRa Cap
of the Cardputer Zero.

### Added

- **Device info says everything that the companion reports.** The status panel grew from
  nine rows to twenty-six, in four groups. **What the node is**: its role, its public key
  with the routed bytes lit, its model, its firmware with the companion protocol version,
  and the place where it says it is. **What MeshTerm does with it**: the default flood
  scope and the transport key of that scope, the active site with the outbound paths and
  the kept device routes that apply here, and the name of the radio preset that the four
  radio settings match. **How it is doing**: the battery, the storage, the sensor readings
  of the node itself, the clock with its drift as a readable duration, the uptime, the
  contacts and the channels against the capacities of the device, the packets that wait to
  go out, and the firmware error count. **What it heard and sent**: the noise floor with
  the last RSSI and SNR, the airtime, and the packet counts, now split into flood and
  direct for both directions. A node with no scope says that its floods reach everyone. A
  node that stores a scope key that its own scope name does not give says so, which
  nothing else in MeshTerm could show. Each value wraps under its own column, so a long
  reading never goes back to the left edge, and a 64-digit key stays whole.
- **`meshterm info` answers with the settings too.** It gives three parts: the status, the
  sensor readings as a listing, and every setting of the device. The settings come from
  the one definition that `config show` answers with, under the keys that `config get` and
  `config set` take. Thus the scripted face says the same about a device as the page does,
  and no setting is spelled two ways. `--json` gives the status at the top level, the
  readings under `telemetry`, and the settings under `settings`.
- **A channel message that you send shows whether a repeater relayed it.** A channel has
  no acknowledgement, but your radio hears each repeater that relays your message. The
  end of your message shows a spinner, then `✓` and the number of repeaters that sent a
  copy back, or `✗` when none did. A copy that comes late changes the mark, the same as a
  late acknowledgement of a direct message. Select the message to see the names of the
  repeaters. The wait is the new *Relay wait* preference (`heard_wait_s`, 30 s). MeshTerm
  sees only the repeaters that your radio hears, and only while it is connected.
  `meshterm chat history --channel` shows the same count in a `HEARD` column, and
  `--json` gives `heard` and `heard_by` (#38).
- **MeshTerm plays sounds for the messages that you want to know about.** A DM, a mention
  of your node, a channel message, a room post, and a low battery each have their own
  sound, from Android's set (the Android Open Source Project, under the same licence as
  MeshTerm). Each event has its own switch, all on except the packet tick, and a muted
  channel is silent. A mention plays *always* by default, also on a muted channel. It can
  also follow the rules of other messages, or count as a regular message. A mention in a
  DM plays the DM sound. *On-screen chat* (on by default) decides whether the open
  conversation plays its sounds.
  Ctrl+S mutes or unmutes the sounds from any screen, and the header shows 🔊 or 🔇. The
  new *Sound* group of preferences has the theme (Android, terminal bell, or no sound), a
  volume slider of ten steps that plays each step, a short tick for each packet heard (off
  by default), and a flash of the title for a notification that plays no sound. The
  PicoCalc has no sound, so there each notification flashes. The idea came from the
  MeshTerm Discord.
  ([#41](https://github.com/jpmartineau/MeshTerm/issues/41))

- **MeshTerm drives the older LoRa Cap of the Cardputer Zero.** M5Stack made two LoRa
  Caps. The newer Cap LoRa-1262 has an antenna switch, and a small chip that turns the
  switch on. The older Cap LoRa868 has the same SX1262 radio on the same pins, and no such
  chip, because it has no switch. MeshTerm asked for that chip on every Cardputer Zero, so
  an owner of the older Cap read "nothing answers at 0x43 on /dev/i2c-1" and could not
  connect at all. Now MeshTerm looks for the chip, and where none answers it asks the radio
  what it is. An SX1262 that gives its name is the older Cap. The device screen calls the
  row **Cap LoRa** before you connect, because nothing can know which Cap is attached until
  the node runs, and after that it names the Cap that answered. A Cardputer Zero with no Cap
  at all still says that no radio answered. Found on the MeshTerm Discord.
- **A repeater's admin page lists the neighbours that it hears.** A repeater keeps a table
  of the nodes that it receives directly. Until now the only way to that table was three
  steps into the trace path composer, and the answer dissolved into the evidence of a route.
  The admin page has a **Neighbours** row, and the list it opens is a full screen with the
  lanes, the sort, and the type-to-filter of the Contacts list. Two of its lanes belong to
  the remote node: SNR is what that node measured, and HEARD is how long ago that node
  received from the neighbour. Enter opens the node page of a neighbour, also one that
  nothing can name, which then shows what the stored history knows about a node that your
  own radio never heard.
- **A radio with no channel gets the standard Public channel at startup.** A radio that
  arrives with no channel cannot send anywhere, because each send needs a slot. The empty
  Chat picker read as "nobody is here". MeshTerm now writes the Public channel that MeshCore
  itself ships, on slot 0, and says so on the splash. The new *Public on empty device*
  preference (`public_on_empty_device`) turns it off.

### Changed

- **Ctrl+E shows or hides the pairing PIN.** It was Ctrl+S, which now mutes the sounds.

### Fixed

- **A filter never hides what a page does.** Find-as-you-type searches the data of a list:
  the contacts, the settings, the channel slots, the queued messages, the records. A row
  that acts on the page is not data. A typed query used to take the Apply and Back pair of
  an editor, the Actions sections of Device config and of the repeater admin, the Add rows
  of Channels and Outbound paths, the archive rows of the Contacts list, and the actions of
  eight other pages. Apply has no key of its own, so a filter that hid it left it reachable
  only by an Esc that nothing on the screen named. Those rows now stay while you type.
- **The name "Public" no longer makes a channel that nobody hears.** `#Public` is not the
  standard Public channel. Its key comes from its name, so its hash is different and no
  other node is on it. The two add rows sit side by side, and Public is the obvious word to
  type into "Public channel name:". The name now asks again and offers the standard channel,
  without refusing the name.
- **Two channel messages with the same text no longer share their copies.** The paths
  dialog matched a copy of your channel message by its text in a window of 15 minutes. Two
  "test" messages a few minutes apart then showed the copies of both. Now a copy of your
  own message must also carry the time of that send.

## [0.13.0] - 2026-11-20

**MeshTerm shows the pixel images that other MeshCore apps send.** A channel message can
carry a very small picture in the MCOimg format, as `im3:` and a line of characters. Before,
MeshTerm showed those characters as noise. Now the chat draws the picture. Also, Chat no
longer opens a Public channel that is not on your device.

### Added

- **The chat draws MCOimg pixel images.** A message that is an MCOimg image (version 3,
  `im3:`) shows a line with its size and its number of colours, and the picture under it.
  Each pixel is one cell wide, so the picture keeps its own size. A tall picture scrolls
  with the transcript. The Messages list shows the same line in its preview. An image of
  version 1 or 2 (`im:`) shows the line, but not the picture: MeshTerm does not decode
  these older versions. Before, the characters of an image could also look like a mention
  or a link. Now they do not.
- **^U shows the picked image on the full screen.** The picture is as large as the screen
  permits, by a whole number, so each pixel stays square. It never becomes smaller than its
  own size. Under it are its size, its colours, and the text of the message itself. On the
  PicoCalc and the Cardputer Zero, the F-key chip reads `Image`.
- **The Show MCOimg preference turns the pictures in the chat off.** It is in the Display
  group, and it is on by default. When it is off, the chat shows only the line about each
  image, and ^U shows the picture.

### Fixed

- **Chat no longer opens a Public channel that is not on your device.** When slot 0 of the
  device was empty, the Chat picker showed a Public row that looked like a real channel.
  Each message that you sent there failed with "the device has no contact with that key".
  Now the row offers to add Public to slot 0, and the chat opens after the device has the
  channel. The command line lists only the channels on the device, and a refused send
  names the empty slot.

## [0.12.0] - 2026-11-11

**MeshTerm finds wrong clocks, names the place of each node, and lets you choose the route
of your radio to each contact.** A message from a node with a wrong clock shows the time
that it arrived, with a `?` mark. The new Clock drift page lists the wrong clocks, and it
can set the clocks of your managed nodes. Each node that advertises a location gets a
place, such as `Villeray, Montréal`, and ^N shows the places on a path. Outbound paths name
the ways out of your node at each site. On the node page, you can set, keep, or forget the
route that the radio holds to a contact. A stored admin password that gets no reply now
offers a new one.

### Added

- **A message from a node with a wrong clock shows its arrival time, with a `?` mark.** A
  message carries the time of its sender's clock. When that clock was wrong, the message
  showed a wrong time, and a clock one year ahead kept its contact at "heard now". Now
  MeshTerm also keeps the time when the message arrived. When the two times are farther
  apart than the **Clock tolerance** preference, the chat shows the arrival time as
  `12:31?`. A selected message says what the sender's clock wrote, and how far off it is.
  Heard times, the order of the Messages list, and the activity of a channel use the
  arrival time. For old channel messages, MeshTerm finds the arrival time in the packet log.
  `meshterm chat history` shows the same mark, and its JSON gives both times.
- **The Clock drift page shows which nodes have wrong clocks.** It is in the Watch section
  of the menu, and on the command line it is `meshterm clocks`. Each advert and each
  message gives a sample of its node's clock. A histogram of all the clocks is at the top.
  Then come your managed nodes, the nodes whose clocks are out of sync, and the senders
  with no key. Enter opens the page of a node. When most clocks are off in the same
  direction, a note says that your own clock can be wrong. The **Clock report** preference
  sets how many days the page reads. The node page also shows the clock offset of its node.
- **"Sync their clocks…" sets the clock of each managed repeater and room server.** The row
  is on the Clock drift page. After one confirm, a dialog lists each node and shows its
  progress: the wait for the transmit cooldown, the login, and the clock command. Then each
  node gets ✓ and its reply, or ✗ and the reason. Esc stops the run after the node in
  progress. On the node page, "Sync its clock…" does the same for one node.
- **The node page repairs two problems that a wrong clock causes.** When the device holds a
  time in the future for a contact, the firmware refuses each new advert from it. The node
  page says so, and "Accept its adverts again…" repairs it. The Clock drift page lists
  these contacts. A room server whose clock went back sends no new posts, because each new
  post seems older than the posts that you have. The node page says that its posts are
  blocked, and "Ask for all its posts again…" repairs it.
- **Managed nodes have a 🔑 mark.** A managed node is a node whose admin password MeshTerm
  stores. The mark is next to the type mark in the Contacts list, in the admin picker, and
  on the node page. The "Other nodes" section of the menu is now "Managed nodes".
- **Each node that advertises a location gets a place.** A place is the named area nearest
  the node: a neighbourhood and its city (`Villeray, Montréal`), a village, or a peak.
  MeshTerm finds it in the map tiles first, with no network. When MeshTerm is online,
  Nominatim corrects it. The **Place names** preference sets the source. The node page
  shows the place, and "Set place…" lets you type your own. Your place wins over the place
  that MeshTerm found.
- **^N shows the place of each node on a path.** Press ^N again to show the names. It works
  on Message paths, on the Routes tab of the node page, in the packet viewer, the live
  feed, Trace, the Trophy case, the TX sweep, the mesh walk, and the path composer. On the
  handhelds, the chip is `Places`.
- **The Contacts list has a PLACE column, before KEY.** The columns now take the width of
  their content, and they cut no value. When the table is wider than the screen, ←→ pan it,
  and the mark and the name stay. You can sort on the place, and typing finds a place too.
  The Archived list has the same column. The archive preview shows PLACE instead of MSGS
  and HOPS, which were almost always empty. The find filter of the map also finds a place.
  The `contacts` command has a PLACE column and `--sort place` and `--sort hash`, and each
  node in its JSON has a `place` key.
- **Outbound paths name the ways out of your node.** Open Explore, then Outbound paths. For
  each site where you use your computer (`Home`, `Work`), write the paths that start at
  your node, in order. One site is active. A fixed device, which is a companion that never
  moves, keeps its own paths. Each path shows how well its first hop hears you, and how
  well you hear it. Measure sends one trace along the path and back. The suggested routes
  of Explore paths, of the node page, and of Trace now start on an outbound path, and the
  path composer shows your outbound paths first. When the radio hears the first hop of
  another site three times, the main menu offers to change to that site. The **Suggest a
  site** preference turns this off. On the command line, it is `meshterm outbound`.
  ([#35](https://github.com/jpmartineau/MeshTerm/issues/35))
- **You can set, keep, or forget the route that the radio holds to a contact.** The radio
  holds one route to each contact, and replaces it with each new route that it learns,
  good or bad. The Routes tab of the node page now ends on a "Device route" row, which says
  what the radio holds. Enter opens a dialog with "Set the route…", "Keep this route",
  "Forget the route", and "Discover routes…". Set the route offers the suggested route, the
  routes heard, no relays, or a route that you compose. Discover routes sends one path
  discovery and shows the route in each direction. MeshTerm writes a kept route back each
  time that the radio replaces it. When you change site, MeshTerm saves the routes that the
  radio learned at the old site, and writes back the routes of the new site. The new
  **Auto route** preference (off) sets the suggested route before a direct message when
  the radio has none. On the command line, it is `meshterm route`.
  ([#34](https://github.com/jpmartineau/MeshTerm/issues/34))
- **A trace that comes home offers its route to the radio.** Trace target has a "Device
  route" row. When a trace comes home on a route that is not the radio's route, the row
  turns green and offers that route for direct messages and admin. A route that you adopt
  from Probe all on Explore paths starts with the traces that measured it, so it needs no
  second transmission. ([#34](https://github.com/jpmartineau/MeshTerm/issues/34))
- **Enter on Message paths traces the route of a message.** In a chat, press ^P, then
  Enter on an arrival. The trace screen opens on the route that the row draws, and it
  transmits nothing until you start the trace. A received message is traced back to its
  sender, and a sent direct message is traced to its recipient. A sent channel message is
  traced on the full route on which it came back. Esc goes back to the same row of Message
  paths. ([#34](https://github.com/jpmartineau/MeshTerm/issues/34))
- **A direct message or an admin login that gets no reply can try again by flood.** The
  radio never forgets a route that stopped working, so each retry on that route was lost.
  Now ^R on a direct message that went on a route asks: Cancel, On route, or By flood. By
  flood forgets the route and sends the message one time. An admin login that gets no
  reply offers "Try by flood" in the same way. Nothing floods unless you choose it.
  ([#34](https://github.com/jpmartineau/MeshTerm/issues/34))
- **You can make MeshTerm forget stored admin passwords.** In the admin picker, Del on a
  managed node forgets its password, after an amber confirm. The new "Forget passwords"
  row in the Managed nodes section of the menu forgets all of them, after you type
  `FORGET`. It also forgets the passwords of nodes that are no longer contacts. On the
  command line, it is `meshterm forget-admin-passwords --yes`.
  ([#28](https://github.com/jpmartineau/MeshTerm/issues/28))
- **Your own node page has the This node tools.** Device info, Device config, and Send
  advert are on the page that opens from your row in the Contacts list. When Device config
  changes your name or location, the page shows the new values.

### Changed

- **All node names have the same lightness.** On a terminal with full colour, the hues of
  the names came from a colour wheel on which blue was dark and yellow was very light. Now
  each hue keeps its angle, at one lightness. Thus each name is equally easy to read, and
  each chip has approximately the same contrast. The thin line between two chips of the
  same colour is softer. It is halfway between the label and the fill of the chip.
- In Trace path with no path, the highlight starts on Compose path, because Trace cannot
  act there. When you adopt a route in Explore paths, the highlight goes to Trace. In the
  path composer, "Use this path" is the last row.
  ([#29](https://github.com/jpmartineau/MeshTerm/issues/29))

### Fixed

- **A stored admin password that gets no reply offers a new one.** A repeater or a room
  server does not answer a wrong password. Thus, after its owner changed the password,
  MeshTerm got no reply, as from a node that is down. MeshTerm kept the old password and
  tried it again at each visit, and you could not type the new one. Now the dialog says
  that the password may have changed, and offers "New password…". The new password
  replaces the stored one only when the node accepts it. On the command line,
  `repeater-admin` and `tx-optimize` say that a new run with `--password` repairs it.
  ([#28](https://github.com/jpmartineau/MeshTerm/issues/28))
- **A trace to a companion comes home.** With the default firmware settings, a companion,
  a room server, or a sensor does not relay a trace. Thus a trace that turned at such a
  node never came back. Now the trace turns at the last relay of the route, and a line
  under the route names that relay. The route that comes home is still the route to the
  node, so the Device route row can offer it. When the route has no relay, Trace is dim.
  `meshterm trace -t NAME` with no `--path` does the same, and says on stderr where it
  turns.
- **A channel sender or a mention can have a name of up to 32 characters.** MeshCore
  permits a name of 32 bytes, but MeshTerm stopped at 20 characters. A sender with a
  longer name showed with no name and no key.

## [0.11.5] - 2026-10-22

**The Courier outbox is a table, and Enter opens the message of an entry.** Each section of
the outbox has column headers, and each row shows its full message. A table that is wider
than the screen pans with ←→, and does not cut its rows. A footer hint that is too wide
keeps its Esc.

### Changed

- **The Courier outbox is a table with column headers.** A waiting entry shows TARGET,
  TRIGGER, and MESSAGE. A finished entry shows TARGET, OUTCOME, and MESSAGE. Nothing is
  shortened to fit. When the table is wider than the screen, ←→ pan the rows and their
  headers together, and the footer says so. The column headers stay at the top with their
  section heading while the section scrolls. Typing still narrows the outbox.
- **Enter on a Courier entry opens its message.** On a waiting entry, Enter opens the
  message so that you can edit it. The courier holds the entry while the prompt is open, so
  the old text cannot go out while you edit. On a finished entry, Enter shows the message.
  The menu of an entry is gone: ^R sends a waiting entry now, and Del deletes an entry after
  a red confirm. On the PicoCalc and the Cardputer Zero, `Send` is on F3, with `Delete`
  behind it on Shift+F3.
- The message field of the Courier has the colours of the chat's compose line: a white
  prompt mark and white text.

### Fixed

- **A footer hint that is too wide keeps its Esc.** The footer line cut a hint that was too
  wide at the right edge, and Esc, the last atom of each hint, went with the cut. Now the
  footer removes atoms in front of Esc, as the splash already did.
- **A cut in the text next to a chip ends on an ellipsis.** When a row had a chip and then
  text, and the text ran past the screen, the cut drew a half block in the colour of the
  chip at the right edge. Now the half block is only for a cut inside a path, and a cut in
  plain text ends on `…`.

## [0.11.4] - 2026-10-20

**You can lock a contact from more places, and a serial radio that stops when your laptop
wakes from sleep opens the reconnect dialog.** In the archive preview, ⇧Del keeps a contact
out of each sweep that follows. In a conversation and on the Contacts list, ^K locks a
contact or unlocks it, and a locked sender has a padlock on its chip. The battery gauge of
the Cardputer Zero stays on with the Cap.

### Added

- **In the archive preview, Shift+Delete keeps a contact out of the sweep and locks it.**
  Delete keeps a contact out of this sweep only. ⇧Del also locks the contact, so that no
  sweep that follows can take it. MeshTerm writes the lock when you select Apply, with the
  archive. Esc and Back ask before they discard a lock that is not written yet. If you lock
  each contact in the preview, Apply only writes the locks. On the PicoCalc and the
  Cardputer Zero, `Lock` is on Shift+F3, behind `Delete`.
- **^K locks the author of a message in a channel, a direct chat, and a room.** Select a
  message and press ^K. Press it again to unlock the author. The status line tells you what
  the key did. On the PicoCalc and the Cardputer Zero, `Lock` is on Shift+F2 in a channel
  and in a direct chat. In a room, Shift+F2 is `Log in`, so there the page of the author
  (Shift+F3) has `Lock contact` or `Unlock contact`.
- **^K on the Contacts list locks the highlighted contact or unlocks it.** The padlock of
  the row changes at once. On the handhelds, `Lock` is on Shift+F2.
- **A locked sender has a padlock on its chip in a chat.** The chip reads `🔒 Name`
  (`⚿ Name` on the PicoCalc), in the place where our own chip has its `★`.

### Changed

- **The selected message of a chat makes its chips white.** The text of the selected
  message was already white. Now the mention chips in it, and the chip of its author, have
  a white label too. Each chip keeps its fill, so you can still tell the nodes apart. A
  mention of an unknown node is white on its grey fill.
- In the archive preview, the footer says `Enter open` on a contact, because Enter opens
  its node page.

### Fixed

- **A serial radio that stops when your laptop wakes from sleep opens the reconnect
  dialog.** When a laptop wakes, the kernel can reset the USB device and close the open
  port, but keep the same device file. MeshTerm still saw the port in the list of ports, so
  it thought that the link was up. No reconnect dialog opened, and each command failed with
  `no_event_received` (issue #32). Now the check also reads the connection flag of the
  client, as the Bluetooth and TCP checks already did.
- **The battery gauge of the Cardputer Zero stays on with the Cap.** On battery with the
  Cap, most reads of the gauge failed, sometimes for almost two minutes. The gauge read
  three times in 11 seconds and then waited 20 seconds, so it missed the good periods.
  After seven failed reads, the gauge went away. Now MeshTerm tries again 5.5 seconds after
  a failed read, and the last good reading stays for 10 minutes. A change between charging
  and discharging must be read two times, because a bad read said "Charging" while the
  battery discharged.

## [0.11.3] - 2026-10-18

**No log keeps a password or a secret, and a bug report can hide your home folder and the
address of your radio.** Passwords, channel secrets, and pairing PINs went into the log and
the run log as plain text, and this release removes them, also from the old records. The new
**Anonymize** preference masks your personal details in the log and in the diagnostics. The
demo mesh now looks more like a real one.

### Added

- **The Anonymize preference masks your personal details in the log and in the
  diagnostics.** It is in the Diagnostics group of the Preferences page, and it is off by
  default. When it is on, MeshTerm masks the account name in your home folder, the
  Bluetooth address of your radio, IP addresses, and the name of a network companion. Each
  masked value keeps a few characters, in the way that a card number prints as
  `51xx xxxx xxxx 4571`: `C:\Users\j*********u`, `00:xx:xx:xx:44:55`, `192.xxx.x.50`, and
  `m******e.local`. Thus a maintainer can still tell two radios apart. The log masks each
  line as MeshTerm writes it, and a change applies at once. A line that MeshTerm wrote
  before you turned the preference on stays as it is.
- **The diagnostics can be anonymized for one report.** `meshterm diagnostics --anonymize`
  masks the report, and `--no-anonymize` shows it in full when the preference is on. On the
  Diagnostics page, press `a` (Shift+F3 on the PicoCalc) to change between the two forms,
  and `s` saves the form that you see. A new fact, `anonymized`, says which form a report
  is.

### Changed

- **The demo mesh uses the regions of the real mesh.** The regions are `na`, `can`,
  `onqc`, `qc`, and `yul`, each one inside the one before it. The `#montreal` channel sends
  in `yul`. The invented regions are gone.
- **In the demo, messages arrive as they do on a real mesh.** Most messages arrive two
  times, through the two repeaters that our node hears, and most paths use three bytes for
  each hop. A node that our node mentions in a channel answers a few seconds later. TX
  optimize now has something to find: the power of a repeater changes how well the next
  node hears it.

### Fixed

- **The log and the run log no longer keep passwords or secrets.** At the DEBUG level, the
  log file showed the parameters of each command as you typed them, and the run log in the
  database kept them at each level. Thus they held room and admin passwords, channel
  secrets, channel links, and the pairing PIN of `config set device_pin`. Each chat run also
  stored the secret of its channel. Now MeshTerm writes `<secret>` in the place of each
  one, in the log file, on the console, and in the run log, always. The rule finds a secret
  by its name, by its form (a remote `password` command, or `secret=` in a link), and by
  its value, when MeshTerm has read or sent that secret before. The first start of this
  version removes the secrets that earlier versions stored in the run log.
- **The remote command line no longer stores a new password in its history.** The history
  keeps `password` and `set guest.password` without the value, so ↑ still recalls the
  start of the command.
- An error about the device PIN no longer repeats the PIN that you typed.

## [0.11.2] - 2026-10-16

**In a chat, your messages show your name, MeshTerm has a demo mesh, and the colours are
calmer.** Your messages and each mention of you are now easy to find in a chat.
`meshterm --demo` runs a whole mesh over Montréal with no radio. The greys have no blue in
them, the borders are grey, and the node marks are white.

### Added

- **`meshterm --demo` runs MeshTerm in a demo mesh over Montréal.** No radio is
  necessary. The demo has approximately forty invented nodes: repeaters on the high points
  of the city, room servers, sensors, and the people of the mesh. It has a week of traffic,
  conversations on the channels, in a room, and in direct messages, and traces with their
  records in the trophy case. Each run starts from the same state, in a directory of its
  own, so your history never gets a node of the demo. The screenshots in the README and on
  the website come from it.

### Changed

- **In a chat, your messages show your name.** A channel, a direct chat, and a room put
  your messages under `★` and your node's name, and the Messages list shows them in the
  same way. Your name is white, on the same colour of box that your key gives each chip,
  where each other sender has the colour of its key as the text. A mention of your name
  has the same white text, and the message that has it gets a white `★` at the left of
  its time. Thus the messages that name you are easy to find down the left side of the
  chat. Before, your messages showed only the `★`.
- **Your node's star is white.** The `★` that marks your node on the map, in routes, in
  lists, and in a chat is white, the same white as your name in the lists. Before, it was
  yellow. A star in a faded part of a route stays grey.
- **The greys are neutral, and the borders are grey.** Each grey of MeshTerm is now a
  neutral grey, with no blue in it, at the same lightness as before. A plain border is
  grey, where it was indigo. The amber and red borders of a caution keep their colours.
- **Each node mark is white.** The marks of a companion, a repeater, a room server, and a
  sensor (`●`, `▲`, `■`, `◉`) are white, because the shape already shows the type. Before,
  they had four colours. The mark of an unknown node (`○`) stays grey.
- A section heading has the colour of the title of its frame, and it has no icon.
- **In a chat, a name that MeshTerm cannot match to a node is black on grey.** The box
  around a sender or a mention with no known node has black text on a grey box. Thus it
  does not stand out among the coloured names. Before, it was light blue on slate.
- **A mention has no `@` in front of it.** The coloured box around the name already says
  that it is a mention. On a terminal that cannot draw the boxes, a mention keeps its `@`.
- **The line where you write a message shows each mention as a box.** When you type the
  `]` of `@[Name]`, or reply to a message, the mention changes into the same coloured box
  that the chat shows after you send it. The arrow keys move over the box in one step, and
  one Backspace removes all of it. A reply now puts its mention where the cursor is, so you
  can name more than one person in one message. The text that you type is white.
- **On the uConsole and the Cardputer Zero, an imported seed stays a seed.** MeshTerm saves
  a 32-byte seed in the node's `identity.key` as you give it. This is the same form that
  the node uses when it makes its own key. A firmware companion still gets the full 64-byte
  key, because it accepts only that form.
- **A blank line comes before each section.** In each list that has sections (the main
  menu, the Messages list, the Preferences page, Device config, and the others), the line
  comes before each section heading. In a chat, it comes after the messages of each author
  and before each new day. Thus the parts of a screen are easier to find, and a
  conversation is easier to follow when many people write. By default, the line shows on a
  terminal of 24 rows or more. A smaller terminal, and the 14 rows of the Cardputer Zero,
  keep each row for content. The new **Section spacing** preference in the Display group
  sets the smallest terminal that gets the line: any height, 20, 24, 30, or 40 rows, or
  never.
- The About page has a section on the Cardputer Zero. It says that MeshTerm runs on the
  Cardputer Zero and on the Cardputer Zero Lite.

## [0.11.1] - 2026-10-13

**Show private key shows the key again, and the uConsole and the Cardputer Zero can import
an identity key.** On each device, the menu showed the warning of Show private key and no
key. On the handhelds that MeshTerm drives over SPI, an import of a key failed. An import
now also reads a file and accepts a 32-byte seed. MeshTerm no longer keeps the private key
in its history of commands.

### Added

- **You can import an identity key from a file.** On Device config, **Identity key…** has
  a new row, **Import from a file…**. On the command line, `config import-key --from PATH`
  does the same. The file can hold the key as hex text, as `export-key --out` writes it, or
  as raw bytes, as the `identity.key` of a node keeps it.
- **An import accepts a 32-byte seed.** The node that MeshTerm runs on an SPI radio keeps
  its key as a seed. A firmware companion accepts only the full 64-byte key. Thus MeshTerm
  makes the full key from the seed, in the same way as the firmware, before it sends it.
  A key of the wrong length now stops at the prompt, before you confirm the import.

### Fixed

- **Show private key shows the key again.** On Device config, **Identity key…** → **Show
  private key** showed its warning and no key. This occurred on each device since 0.10.0.
  On the command line, `meshterm config export-key` always printed the key.
  ([#26](https://github.com/jpmartineau/MeshTerm/issues/26))
- **You can import a key on the uConsole and on the Cardputer Zero.** On these handhelds,
  MeshTerm runs the node itself, and that node refused each import. Now MeshTerm writes
  the key into the node's `identity.key`, and then restarts the node to use it.
  ([#26](https://github.com/jpmartineau/MeshTerm/issues/26))
- **A firmware that does not accept an imported key says so.** Some firmware builds turn
  the import off. MeshTerm waited until the command timed out, and then showed a refusal
  with no cause.
- **The private key no longer stays in MeshTerm's history.** MeshTerm stores the arguments
  of each command that it runs. The key that you gave to `config import-key` was stored
  there as plain text. Now MeshTerm stores `<secret>` in its place, and when this version
  opens your database for the first time, it removes the keys that earlier versions
  stored.
- **Only you can read an exported key file.** `config export-key --out` and **Export to a
  file…** now write the file with mode 0600, as MeshTerm writes each other file that holds
  a secret. Before, the other users of the computer could read it.

## [0.11.0] - 2026-10-12

**MeshTerm supports the Cardputer Zero, and from a message you can open its author on the
map or on a node page.** Each release now has a package for the Cardputer Zero, and the
release sends it to M5Stack's app store. In a chat or on the board of a room, ^L opens the
map on the author of a message, and ^O opens the page of that node. A name that two nodes
use at the same time is now grey, because MeshTerm cannot tell which node wrote the
message. On the handhelds, a channel, a direct chat, and a room have the same F-key chips.

### Added

- **MeshTerm supports the Cardputer Zero.** Each release has a Debian package for the
  handheld, `meshterm_<version>-1_arm64.deb`, and the release also sends it to M5Stack's
  app store. The package has all that MeshTerm needs, which includes the radio library for
  the Cap LoRa-1262 and the font of the display. Install it from the store on the
  handheld, or from the release page. The store shows a new app after M5Stack examines
  it. The [Cardputer Zero
  page](https://github.com/jpmartineau/MeshTerm/blob/main/docs/devices/cardputer-zero.md)
  has the details.
- **^L shows a node on the map from a chat and from Contacts.** In a chat or on the board
  of a room, select a message and press ^L. The map opens on the node that wrote it. On
  the Contacts page, ^L opens the map on the highlighted contact. The key works only when
  MeshTerm knows where the node is, and the hint at the bottom of the screen names it only
  then. On the handhelds, the chip is `Map`, on F3.
- **^O opens the page of the node that wrote a message.** In a chat or on the board of a
  room, select a message and press ^O. The node page opens, the same page that the
  Contacts list opens. For a message of yours, the page of your own node opens. The key
  works only when the author is one of your contacts. On the handhelds, the chip is
  `Author`, on Shift+F3.

### Changed

- **^L is now the map key, and ^G logs in to a room.** On the map and in the mesh walk, ^L
  goes back to your own node. That key was ^Y. On the board of a room, ^G logs in. That
  key was ^L.
- **A channel, a direct chat, and a room have the same F-key chips.** On the handhelds,
  F1, F2, and F3 are `Paths`, `URL→QR`, and `Map` on the three screens. With Shift, these
  keys hold what only one screen has: `Retry` or `Resend`, and `Log in` on a room. The
  `Day ↑` and `Day ↓` chips are gone. On the desktop, ^PgUp and ^PgDn still move from one
  day to the next.
- **A name that two nodes use at the same time is grey.** A channel message names its
  sender only by the name that the sender typed, and any node can use any name. When two
  nodes used the same name within a week, MeshTerm cannot know which one wrote the
  message. Thus the name is grey, as an unknown node is, and ^L and ^O do not open
  anything for it. When the old node has been quiet for longer than that, the name goes
  to the node heard most recently, because a radio that is flashed again gets a new
  identity. Before, MeshTerm chose one of the two nodes, often the old one. The new
  **Shared names** preference on the Preferences page sets the week.
- **Chips show where a route starts and where it ends.** Where your terminal draws path
  chips, the author of a message has a point on the right of its chip. A mention is a chip
  with a notch on its left. The packet viewer, the live feed, the Messages list, and the
  courier show the sender and the recipient in the same way.
- **Enter on the live feed keeps it on the newest packet.** When the live feed follows new
  packets (the pin at the top), Enter opens the packet viewer, and the viewer also follows
  new packets. The feed stays on the pin. Before, Enter stopped the feed on one packet.
  Enter on a packet that you selected still opens that packet and holds it.

### Fixed

- **The page of a contact shows its map preview again.** On a terminal of 24 rows, the
  action rows left too little space, and the preview was gone. Now the preview keeps its
  size and the page scrolls. Only the short display of the Cardputer Zero leaves it out.
- **The PicoCalc's radio recovers when a byte is lost on its serial line.** One lost or
  damaged byte could make the XIAO wait for data that never came. Then each start of
  MeshTerm said "No response from meshcore node". The firmware that the PicoCalc guide
  builds now drops an incomplete command after 200 ms of silence. To get this repair, build
  and flash the firmware again, as the guide says. The steps of the guide that install
  PlatformIO and flash the XIAO are also correct now.

## [0.10.3] - 2026-10-07

**You can join room servers, move your channels to a new device, and find the public
channels that MeshTerm heard. On the handhelds, paths are chips, QR codes are braille, and
the map no longer freezes.** MeshTerm now logs in to a room server, reads its board, and
posts to it. The Channels page exports and imports all your channels, and its channel guide
adds a public channel that MeshTerm heard on the mesh. You can hold Esc to quit. The
Cardputer Zero runs MeshTerm for the first time, but it is not supported yet.

### Added

- **You can join a room server, read its board, and post to it.** A room server is a message
  board on a radio. The new **Rooms** page, next to Channels, lists each room server that
  your radio knows, with the rooms that you joined first. Each room has a page: join, log in
  again, change the password, open the board, forget the room, or delete its stored posts.
  MeshTerm asks for the room password one time and remembers it. On the board, each post
  shows under the member who wrote it. Joined rooms are in Chat, and their new posts count
  toward the unread badge. A read-only member sees why the room drops their posts, instead
  of a compose line. A room does not answer a wrong password. Thus, when a login gets no
  answer, MeshTerm says what it knows and offers one next step: try by flood, try again, or
  add the room as a contact first. ^L logs in again (F6 on the handhelds). The new
  preference `room_relogin_minutes` (30 by default) sets how long a room can be quiet before
  MeshTerm logs in again by itself. On the command line, use `meshterm rooms list`,
  `rooms join`, and `rooms forget`. `chat send --to` posts to a room, and `chat history`
  names the author of each post. To try it with no radio, `meshterm --mock` has a room,
  Lakeside BBS, with the password `hello`.
  ([#24](https://github.com/jpmartineau/MeshTerm/issues/24))
- **You can export your channels to a file, and import them on another device.** A new
  device has only Public. On the Channels page, the new section "Export and import" has two
  rows. **Export channels** writes each channel to one file, with its key, its send scope,
  and its mute. **Import channels** reads the file on the new device. It shows its plan
  first, then it adds the channels in the order of the file. It never removes a channel.
  The file holds the keys of your private channels, so keep it private. A file from
  `config backup` also imports. On the command line, use `meshterm channels export FILE` and
  `meshterm channels import --file FILE`.
  ([#25](https://github.com/jpmartineau/MeshTerm/issues/25))
- **The channel guide lists the public channels that MeshTerm heard, and adds one with
  Enter.** It is the first row of "Add a channel" on the Channels page. The channels that are
  not on your device come first. Each row shows the number of messages heard, the age of the
  last one, and seven days of activity. A packet gives its channel only as a hash, so
  MeshTerm tries names: the channels of your device, each `#name` in a stored message, and
  each region that it knows. A guessed name must match two messages or more. A private
  channel never shows. On the command line, use `meshterm channels guide`.
  ([#25](https://github.com/jpmartineau/MeshTerm/issues/25))
- **You can hold Esc to quit.** Where MeshTerm can see that the Esc key is held, a hold of one
  second shows a dialog, and a hold of three seconds quits. This works in a Windows terminal,
  on a Linux console where MeshTerm can read the keyboard (the PicoCalc and the uConsole), in
  the emulator, and on the Cardputer Zero. A tap of Esc still goes back one screen. On macOS
  and over SSH, Esc does not change. MeshTerm also quits cleanly when the system sends it
  SIGTERM, for example at shutdown.
- **`meshterm emulate` shows the display of a handheld in a window on your desktop.**
  `meshterm emulate picocalc-lyra --mock` and `meshterm emulate cardputer-zero --mock` draw
  MeshTerm as that handheld draws it, with its font, its colours, and its F-key lane. Run
  `meshterm emulate --fetch-fonts` one time first. It copies the limits of the display and
  of the keyboard. It does not run the processor or the system of the handheld.
- **On the PicoCalc, each link in a chat message has a QR code under the message.** Point a
  phone at the code to open the link. On the desktop and on the Cardputer Zero, select a
  message and press ^U to show its links as QR codes, one at a time. ←→ go to the next code.
- **A link with no `https://` is a link too.** `meshterm.net/map` and `www.example.org` now
  open and get a QR code, but `file.txt` stays text. MeshTerm knows the real top-level
  domains from the list of IANA.
- **On a page that is taller than the screen, the arrows reach its top and its bottom.** With
  the highlight on the first row, ↑ scrolls the page up one line. With the highlight on the
  last row, ↓ scrolls it down. Thus the text above the first row and below the last row is
  always available. Home and End go to the ends of the page. This applies to each screen
  with a highlight. On the trace screen, ↓ now goes on into the results.
- **MeshTerm runs on the M5Stack Cardputer Zero, but it is not supported yet.** It draws on
  the display itself, opens from the app launcher of the device, and reads its battery. The
  Cap LoRa-1262 works with `--spi` and no setup. When you set the custom variable `gps` to
  `1`, the GPS of the Cap moves your node. For now, you must install MeshTerm from the source
  code. Read [the Cardputer Zero page](https://github.com/jpmartineau/MeshTerm/blob/main/docs/devices/cardputer-zero.md)
  before you try it.

### Changed

- **A path chip shows the colour of its node on a darker ground of the same colour.** Before,
  a chip had dark text on the colour of the node. Thus the colour moved from the name to the
  ground. Now a node has one colour in a list, in an arrow path, and in a chip.
- **The PicoCalc and the Cardputer Zero draw paths as chips.** Before, they drew arrows. On
  the PicoCalc, run the console font script again to get the two new glyphs (refer to
  [the PicoCalc page](https://github.com/jpmartineau/MeshTerm/blob/main/docs/devices/picocalc-lyra.md)).
- **On the PicoCalc and the Cardputer Zero, each QR code is drawn in braille.** A code is half
  the size, so a contact card and its link fit on one screen. On the handhelds, the braille
  dots now fill their cell, so the charts and the map draw solid lines.
- **The handhelds have new platform names: `picocalc-lyra` and `cardputer-zero`.** If you use
  `--platform picocalc` or `MESHTERM_PLATFORM=picocalc`, change it to `picocalc-lyra`.
  MeshTerm refuses the old name. MeshTerm finds the PicoCalc by itself, so most users have
  nothing to change.
- **^Y finds your own node on the map and in the mesh walk.** It was ^U, which now shows the
  QR codes of a chat message.
- **The trace screen draws the link of each hop as a path line.** A long name no longer
  pushes the table past the edge of the screen.
- **The device screen shows each field whole.** A long address no longer cuts the name. The
  address is last, and ←→ scroll a wide row.
- **The documents are in ASD-STE100 Simplified Technical English**, with Canadian spelling.
  Short sentences and one word for each concept make them easier to read, also when English
  is not your first language. The documents are now in folders: `docs/guide`, `docs/cli`,
  `docs/devices`, and `docs/development`.
- Section headings are dark grey, not the colour of the frame.
- The chat list reads CONVERSATION, NEW, LAST, and MESSAGE. The Channels list reads NEW over
  the unread count.
- On the desktop, the map uses the full width between the side borders.
- The legend of the node types says "room" instead of "room server". Thus it fits on one
  line on a handheld.
- On the PicoCalc, F3 in the quit dialog quits, because F3 on the main menu opened it.
- On the F-key lane, the scope chip and the window chip show only the name, so a region name
  gets all six cells.
- A chart keeps a fixed width for its axis labels. Thus it no longer moves sideways when the
  peak grows.
- The Support page sends bug reports to the Discord server.
- On the uConsole, the radio of the AIO shows as "uConsole AIO".

### Fixed

- **A full battery shows 100% on Linux and macOS.** A full T1000-E showed 9 or 10%. The
  battery was correct, but MeshTerm drew one column past the right edge of the terminal, and
  the last digit was lost. Only the Windows console needs that extra column.
- **More direct messages and room posts show as delivered.** MeshTerm waited approximately
  6 s for the acknowledgement of a flood, but a flood from some hops away takes 10 s. Also,
  an acknowledgement that came late was lost. Now MeshTerm waits approximately 15 s for a
  flood, and a late acknowledgement still marks the message as delivered. The Courier no
  longer sends a message again when its acknowledgement only came late.
- **The map no longer freezes the PicoCalc when you pan or zoom quickly.** The decoded tiles
  filled the memory of the device, and the device then used its swap on the SD card. Now
  the map keeps its tiles in a memory budget, fills large areas faster, and checks the
  serial port away from the screen. In a test on the device, the longest stop went from
  11.6 s to 0.6 s. A zoom also no longer shows a black screen between the two views.
- **The device list on the PicoCalc responds at once.** Each key press read the logo from the
  disk again.
- **A connection that does not open says why.** The reconnect dialog shows the reason after a
  second failure. A device that you name on the command line shows its error before the
  menu opens. A TCP failure names its cause: no such host, nothing on the port, no route, no
  answer, or the companion closed the connection. A Linux Bluetooth error keeps its full
  text.
- **On Linux, a companion with a PIN that closes the link asks for its PIN in seconds.**
  Before, the connection waited 60 s and did not ask. A link that drops while MeshTerm reads
  its services is tried again.
- **An SPI radio finds its GPIO chip by its label.** The number of the chip changes with the
  Compute Module and the kernel. Thus the uConsole AIO failed on some CM5 kernels.
- **A command in Repeater admin no longer takes a room post as its answer.** Before, any
  direct message that arrived during the command was read as the answer of the node.
- Repeater admin calls the guest password of a room server "Room password".
- The Trophy case draws each hop at the position of its contact, as the scoring does. One hop
  was drawn 38 km from its real place.

## [0.10.2] - 2026-09-29

**It is harder to leave the app by accident. The dashboard and the Time Machine have a scope
picker. A T-Deck can pair over Bluetooth.** Esc no longer takes you to the quit dialog. ^Q
asks before it quits. Both traffic screens can show one region only. A T-Deck that runs
MeshOS or wadamesh pairs like any other companion.

### Added

- **The dashboard and the Time Machine can show one scope at a time.** Press `s` to step
  through these views: all traffic, unscoped floods, each region heard, and floods of an
  unknown scope. On the PicoCalc, press F3 on the dashboard or F2 on the Time Machine. The
  charts, the counts, and the signal figures show only that scope. The title says which
  scope you look at. A direct packet has no scope, so it counts only under all traffic.
- The Channels list now starts each row with the slot number of the channel.
- The Contacts title now counts archived contacts too. On a narrow screen, the title
  becomes shorter.

### Changed

- **Esc at the main menu no longer opens the quit dialog.** Many users press Esc again and
  again to go back to the menu. The presses that came after they arrived used to ask if
  they wanted to quit. Now Esc stops at the menu. It still clears a typed filter. To leave
  the app, use the Quit row or ^Q.
- **^Q asks before it quits, from any screen.** The ^Q key is next to ^W, which goes back to
  the menu. Before, one wrong key press closed the app, and a capture or a queued message
  was lost. Now ^Q opens the same dialog as the Quit row. Your work continues behind the
  dialog, and Esc takes you back. A second ^Q quits at once. The main menu shows this
  key. The hint line says `^Q quit?`. On the PicoCalc, the title bar says it, F3 is
  **Quit?**, and Shift+F3 is **Quit!** (it quits with no question).
- **The dashboard counts each packet one time.** Before, its traffic list counted an advert
  two times: one time as the device reported it, and one time as the packet that carried it.
  Now it counts the packets that MeshTerm hears on the air. It uses the same names and
  colours as the live feed.
- The splash screen has new art, and its white letters are no longer grey.
- The Patreon link on the Support page is shorter, and its QR code is shorter too.

### Fixed

- **A T-Deck that runs MeshOS or wadamesh pairs over Bluetooth.** These firmwares refuse the
  first message until the device is paired. MeshTerm took the silence to mean that this is
  not a MeshCore companion, so the PIN prompt did not come. Now MeshTerm knows this refusal
  and pairs the same way as with any other companion. On Windows, a wrong PIN no longer
  leaves a half-made pairing. Before, that pairing made the next correct try fail.
- **When you reboot from Device config, the reconnect dialog shows at once.** A board behind
  a USB serial adapter could restart without MeshTerm knowing. MeshTerm then sent commands
  to a board that was in the middle of a restart. Over Bluetooth, the reboot also no longer
  waits for one second or more for a reply that the restarting board never sends.

## [0.10.1] - 2026-09-27

**Three small fixes to the command line.** A wrong `records --width` now gives an error
instead of an empty result. The row of the simulator in `devices` no longer shows a stray
`()`. Two help pages now read like the other help pages.

### Fixed

- **`meshterm records --width` refuses a width that does not exist.** The hash widths are 1,
  2, or 4. Before, any other number gave what looked like an empty result. A typo and an empty
  database gave the same answer. Also, `--width 0` had no effect and listed every width. Now
  a wrong width is a usage error that names the three choices, like `--category`.
- **The row of the simulator in `meshterm --mock devices` no longer ends in an empty `()`.**
  The brackets hold a serial port, and the simulator has no serial port.
- **`meshterm platform --help` and `meshterm specimen --help` read like the other help
  pages.** Before, they printed notes for a person who reads the source code, with the
  markup. They also cut their summaries short in `meshterm --help`. Now each command has one
  plain line.

## [0.10.0] - 2026-09-25

**Regions, a uConsole with no bridge, and Bluetooth that works on Linux.** MeshTerm now
speaks the regions of MeshCore. It reads and edits the regions of a repeater. It keeps the
messages of a channel inside one region. It also tells you which region each heard flood
was sent into. MeshTerm drives the LoRa radio of the uConsole itself. A connection is also
much easier to understand. A companion with a PIN pairs on Linux. When a connection fails,
MeshTerm says which step failed and what to do.

### Added

- **MeshTerm drives the LoRa radio of the uConsole itself, with no bridge service.** A
  radio on the SPI bus of this machine is now a connection, like USB, Bluetooth, or TCP.
  To use it, select **SPI radio** on the device screen, or run `meshterm --spi`. The
  command `meshterm devices` lists it with the other connections. MeshTerm starts the node
  when it connects and stops the node when it quits. Thus the radio is free for other
  programs each time MeshTerm is closed, also after a crash. The node keeps its identity,
  name, radio settings, channels, and contacts in `~/.meshterm/radio/`. The first time that
  the node runs, it takes the identity and the contacts of the bridge. Thus it stays the
  node that everyone already knows. It needs the radio library
  (`pipx inject mesh-term 'openhop-core[hardware]'`). A board that has different wiring than
  the AIO v1 gives its pins in the `spi` table of a profile. The bridge is still there for a
  node that must stay on the mesh while MeshTerm is closed.
  ([#21](https://github.com/jpmartineau/MeshTerm/issues/21))
- **You can read and edit the regions of a repeater.** The node page of a repeater shows the
  regions for which it relays floods. It also shows if it relays unscoped floods. Select
  **Ask which regions it carries** to ask it one time. A repeater answers only a neighbour,
  or a request over a known route. Repeater admin has a new **Regions** page for the whole
  tree. On this page, you can do these tasks:
  - Allow or deny floods for each region, and for unscoped traffic.
  - Set the home scope and the default scope.
  - Add and remove regions.
  - Save the changes.

  Each edit takes effect on the repeater at once. A reboot cancels the edits that you did
  not save. Thus the page counts your unsaved edits, and it asks before you leave with
  unsaved edits. Sometimes the tree is too big for one reply. Then the page says that the
  tree is cut, and it gets the rest from the lists of the repeater. On the command line,
  `meshterm regions NODE` asks the same question.
- **You can keep a channel to one region.** Give a channel a **Send scope** on its page.
  MeshTerm then floods its messages into that region only, and only the repeaters that carry
  the region relay them. The title of the chat names the scope. Press **^R** to send again
  the message that you selected (or your last message) as unscoped. Use this when the region
  does not deliver the message. If the radio cannot send under the scope, it refuses before
  it sends anything. Before, the message could go out everywhere with no warning. On the
  command line, `channels scope INDEX [REGION]` reads or sets the scope. `channels list` has
  a new `SCOPE` column. For one message, `chat send --channel N --scope REGION` changes the
  scope. Use `--scope '*'` to send it unscoped. Scoped sending needs firmware 1.10, and `*`
  needs firmware 1.16.
- **Each flood now shows the region that it was sent into.** The packet viewer has a `scope`
  row, and the live feed has a `SCOPE` lane. The card of a received channel message also
  names its region. If no region that MeshTerm knows matches, it shows the code. The code
  changes to a name when a repeater or a channel gives MeshTerm that name. `monitor` has the
  same `SCOPE` column, and a `scope` field under `--json`. A packet that MeshTerm stored
  before this version has no scope.
- **A message that you sent shows the scope that it used.** Its message paths dialog names
  the scope. If no repeater relayed the message, and no repeater that MeshTerm knows carries
  that region, the dialog says this. This is often the answer to the question "why did nobody
  hear that?"

### Changed

- **MeshTerm sends one automatic advert each week at most, and none unless you ask.** A
  MeshCore companion never sends an advert by itself. Thus the hourly zero-hop advert and
  the daily flood advert, which MeshTerm sent by default, were the only automatic adverts on
  the air. A companion does not need so many, and they used a shared channel. They are now
  removed from Device config, with `config advert-cadence`. A new preference replaces them:
  **Weekly advert**. It is off by default. When it is on, MeshTerm floods one advert after a
  device has gone one week with no flood advert. MeshTerm first hears the mesh. Then it
  waits for **Advert quiet** seconds of silence (5, 15, 30, or 60, with 30 as the default),
  and for a random time of 0 to 5 s more. The random time stops two waiting radios from
  colliding. A line under the setting shows where the week stands. When you switch the
  preference on, it starts the week. It does not send an advert. A flood advert that you
  send by hand starts the week again. Each device has its own week. If the week ends while
  MeshTerm is closed, the advert goes out the next time that the device connects. MeshTerm
  removes the two old cadence preferences from `preferences.toml` the next time that it
  saves the file.
- The packet classes of the live feed have shorter names, in a narrower column that never
  cuts them off. The SNR and RSSI labels now line up with their lanes. On the PicoCalc, the
  class has no icon, to make room.
- The Channels list now shows **LAST** before **MSGS**. It shows a **SCOPE** column only when
  a channel has a scope.

### Fixed

- **Bluetooth on Linux works with a companion that has a PIN.** Before, the PIN did not
  reach the radio. The pairing changed to a ceremony with no PIN, which the firmware
  refuses. Thus a correct PIN was reported as wrong, again and again. Now MeshTerm does the
  pairing itself and answers with the PIN. It works over SSH, and on machines with no
  desktop. A companion that was paired before it had a PIN is now paired again correctly.
  When a companion is not paired and you gave no PIN, MeshTerm now reports this in seconds.
  Before, it took 30 seconds. **Unpair & quit** also works on Linux.
- **A Bluetooth connection on Linux no longer loses its own link.** Sometimes the radio
  needs a few tries to open a link. This is normal on a Raspberry Pi. Before, MeshTerm lost
  the link that finally opened. The companion was still connected, so it stopped sending
  advertisements. The next try could not find it, and MeshTerm reported that it was out of
  range.
- **A connection that fails says which step failed.** Bluetooth now shows the difference
  between these cases:
  - A link that never opened.
  - A saved pairing that is no longer good.
  - A wrong PIN.
  - A companion that refused to pair.
  - A connection that timed out.

  The PIN dialog shows the reason. Before, it called each refusal a wrong PIN. A USB port
  now says if it is missing, if another program uses it (ModemManager, on Linux), or if you
  do not have the right to open it (the `dialout` group). Each message, and what to do about
  it, is in
  [When a companion does not connect](https://github.com/jpmartineau/MeshTerm/blob/main/docs/guide/connecting.md).
- **Clock sync explains a radio that has a clock that is ahead.** Before, it called this
  "malformed". MeshCore firmware never sets its clock back. Thus, when the clock of a radio
  was ahead of the clock of the computer (because of a GPS fix, another app, or drift),
  the radio refused each sync. MeshTerm logged this as "the device rejected the request as
  malformed". Now MeshTerm reads the clock of the radio first. If the radio is a few seconds
  ahead, MeshTerm counts it as in sync. If the radio is more ahead, MeshTerm says by how
  much, and that a reboot of the radio resets the clock.
- **The Channels page no longer loses channels when it connects.** Sometimes the radio
  refused one more command while MeshTerm read the channel slots. MeshTerm took the refusal
  to mean "no such slot". Thus each channel after that slot was missing for the rest of the
  session.
- **The radio of the uConsole hears the whole mesh.** Its SPI node, and the bridge, listened
  for a preamble that was shorter than the preamble that MeshCore sends. Thus the chip gave
  up on most packets before the end. It decoded a packet only when it caught the end by
  chance. Now it expects the preamble that the mesh uses for the spreading factor that is in
  use.
- **MeshTerm stores the default flood scope in the same way as the firmware and the MeshCore
  app.** Before, it stored `#name` where they store `name`. It refused a name of 30
  characters, which the firmware accepts. It also built a wrong protocol frame for a name
  with an accent. Device config now also refuses a name that no repeater can list back. These names
  have spaces, commas, or a private `$` region.
- **The SPI bridge remembers its channels when it restarts.** Before, it kept the channels
  only in memory. Thus the Channels page was empty after each reboot. For this fix and the
  preamble fix, run the setup menu of the bridge again and select **2) Install as a
  service**.

## [0.9.0] - 2026-09-22

**The first public release.** Everything in MeshTerm is new today. Thus this entry does not
list changes. It says what MeshTerm does.

MeshTerm is a program that you run in a terminal to work with a **MeshCore** radio. This is
one of the small LoRa boards that people use to build long-range mesh networks. Such a mesh
needs no internet, no phone signal, and no node in the middle. The radios pass the messages
from one to the next until they arrive. Connect one radio to your computer and start
MeshTerm. It shows you what the mesh does.

### What you can do with it

- **Run it in two ways. It behaves the same in both ways.** Type `meshterm` alone to get a
  full-screen menu that you use with the arrow keys. Or type a command, for example
  `meshterm contacts` or `meshterm info`. MeshTerm prints an answer and exits. This is good
  for a script. Add `--json` to nearly all commands, and the answer comes as data that
  another program can read.

- **It listens all the time, and it stores what it hears.** The radios on a mesh announce
  themselves. When your radio is connected, MeshTerm notes each announcement that it hears.
  It notes which radio sent it, how strong the signal was, and where the radio said that it
  was. MeshTerm stores all of this on your own computer. Thus the lists and the charts can
  show what happens now, and also what happened last Tuesday.

- **You can see where everyone is.** MeshTerm draws a street map in the terminal, with the
  radios on it. You can pan the map, zoom it, and search it. There is also a Time Machine.
  It has charts of everything that you ever heard. You can see when a radio usually talks,
  and how well you heard it. You can see one day, one week, one month, or all of the time.

- **You can talk to people.** MeshTerm has group channels and one-to-one messages, and both
  are live. If a person is out of range now, the courier holds your message. It delivers the
  message when the person comes back. You can share a channel as a QR code that another
  person scans, or as a link.

- **You can measure the mesh. You do not need to guess.** Trace the route of a message, and
  see which hop is the weak one. Sweep your transmit power from coarse to fine, to find the
  lowest setting that still gets through. Walk a map of how the whole mesh is really
  connected. Often, it is not connected in the way that you thought.

- **It talks to your radio in the way that your radio talks.** MeshTerm uses a USB cable,
  Bluetooth, or the network. It finds the radios that it can find by itself, and asks you to
  select one. If a connection drops, MeshTerm connects again by itself. If you have no
  radio yet, `meshterm --mock` runs the whole program against a simulated mesh. It stores
  what it hears in a history database of its own, apart from your real database.

- **It runs on the small machines too.** The PicoCalc has a layout of its own, for its
  screen of 53 columns. It also has its own fonts, colours, and on-screen key labels. The
  uConsole has room for the full desktop layout, and it runs that layout.

- **It works with no internet.** MeshTerm keeps the map tiles on disk after it downloads
  them. When there is no network at all, the map changes to a plain grid. MeshTerm never
  needs to contact a server to work.

- **When something goes wrong, MeshTerm can describe itself.** Run `meshterm diagnostics`,
  or open the Diagnostics page in the menu. It puts everything that a bug report starts
  with in one block. The block shows which build this is and how it was installed. It shows
  the operating system, the terminal and its size, and if the radio answered. It names
  nothing private. It has no keys, no passwords, no positions, and no contacts. It shows
  your mesh as counts, not as names. One key press saves it to a file that you can attach to
  an issue.

### Getting it

You download one file, and you install nothing else. The files are for Windows, macOS
(Intel and Apple silicon), and Linux (also 64-bit ARM, which covers the uConsole). If you
prefer Python, `pipx install` also works, on Python 3.10 to 3.14. The README has the exact
commands.

MeshTerm is free and open source, under the Apache 2.0 licence. The licence does not cover
the name and the logo (refer to `NOTICE`). A fork is welcome under its own name.

[Unreleased]: https://github.com/jpmartineau/MeshTerm/compare/v1.0.7...HEAD
[1.0.7]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.7
[1.0.6]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.6
[1.0.5]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.5
[1.0.4]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.4
[1.0.3]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.3
[1.0.2]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.2
[1.0.1]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.1
[1.0.0]: https://github.com/jpmartineau/MeshTerm/releases/tag/v1.0.0
[0.13.0]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.13.0
[0.12.0]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.12.0
[0.11.5]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.11.5
[0.11.4]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.11.4
[0.11.3]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.11.3
[0.11.2]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.11.2
[0.11.1]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.11.1
[0.11.0]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.11.0
[0.10.3]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.10.3
[0.10.2]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.10.2
[0.10.1]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.10.1
[0.10.0]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.10.0
[0.9.0]: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.9.0
