# What MeshTerm does

This page lists each screen that the menu has, and the command that does the same job
without the menu. It is the catalogue. [The command line](../cli/README.md) is the manual
for the scripted half.

The main menu asks one question: "What would you like to do?" It has six sections. The first
three sections name an action: Message, Watch, and Explore. The last three sections name
whose setting it is. "This node" is the radio in your hand. "Managed nodes" are the radios
that you administer over the mesh. "This app" is the program in front of you.

This page lists each interactive screen with its scripted equivalent, where one exists.

## 💬 Message: the people on the other end

| Feature | What it does | Scripted |
| --- | --- | --- |
| **💬 Chat** | Live full-screen messages on channels and to contacts. The transcript scrolls, the input line stays at the bottom, and sent and received messages appear together. The rooms that you joined are also here. Each post shows under the name of its author. MeshTerm stores each message. Unread counts show in the menu header. To see each path on which a message reached your node, select the message and press ^P. Your own channel message shows whether a repeater relayed it: a spinner, then `✓` and the number of repeaters that sent a copy back, or `✗` when none did. Enter on a path opens a trace of that route: back to the sender of a received message, or out to the contact of a sent direct message. When the trace comes home, the Device route row can make that route the radio's route to the contact. | `meshterm chat send / history / list / listen` |
| **📻 Channels** | Create, join, reorder, mute, and share mesh channels. You can share a channel with a QR code or a `meshcore://` link. If you give a channel a **send scope**, its messages are flooded into one region. Only the repeaters that carry that region relay them. When you change to a new device, export all the channels to a file, then import the file on the new device. The **channel guide** lists the public channels that MeshTerm heard, also the channels that are not on your device, and adds one with Enter. | `meshterm channels list / add / join / import / share / clear / scope / export / guide` |
| **📌 Rooms** | Each room server that your radio knows. A room server is a message board on a radio. It keeps the latest posts and sends you the posts that you missed. Join a room with its password. If a room does not answer, MeshTerm tells you what it knows and offers the next step to try. For example, it can send again by flood when the route that your radio learned is no longer good. When the clock of a room goes back (often after a reboot), the room sends you no new post, because each new post looks older than the ones that you have. The node page of the room then says so and offers to ask for all its posts again. | `meshterm rooms list / join / forget` |
| **📨 Courier** | A store-and-forward outbox for contacts that you cannot reach yet. Queue a message. MeshTerm sends it when the contact is next heard, or at a time that you set. It tracks the acks, and it waits longer between each try (exponential backoff). A radio can only address a contact that it holds, so if a sweep archived your recipient, the courier writes the contact back to the radio and delivers, and it tells you in the Watchtower that it did. If the radio refuses the contact, for example because its table is full, the message stays queued. A contact with a message waiting is never swept. | `meshterm courier queue / list / send / cancel / clear` |
| **🙊 Mute** | Silence one node wherever it writes. A muted node makes no sound and adds nothing to your unread count, and a channel or a room board stops showing its messages. A direct chat keeps its whole transcript, because there is nobody else in it. MeshTerm still records every message that it hears, so an unmute brings all of them back. Mute a node from its node page, which the Contacts list opens with Enter and a conversation opens with ^O. ^O opens a page for everybody who writes, so a bot that your radio never added is muted from the message it wrote. **Muted nodes**, at the end of the Contacts list, shows everything you muted, and Enter on a row lets that node speak again. | `meshterm mute list / add / remove` |
| **👥 Contacts** | This node and its known contacts. The screen shows a heat map of how recently each contact was heard, the counts of overheard packets, and the full public keys. The hash of each key is highlighted. Enter opens the node page of a contact. Its Info tab says how the node was heard, and a `via` row names the repeaters that carry its packets to you, the busiest first. Its Routes tab lists the routes to the node. A chain of repeaters that a packet of the node went through is one of them, marked `as heard`. The scripted listing shows only the contacts. For this node, run `meshterm info`, which gives much more detail. **Archive contacts** makes room on a full radio: it rates each contact on what you do with it and what it does on the mesh, offers you a limit, and shows you every contact that the limit takes before it takes any. MeshTerm keeps each one, with its key, its history, and its messages, and you can bring it back. A contact that you locked, starred, wrote to, manage, that wrote to you, or that has a message waiting in the outbox is never offered. MeshTerm keeps hearing an archived node, so the Archived list reads its name and its position again each time that you open it: a node that renamed is in the list under the name that it uses now. MeshTerm also counts the free slots each time that your radio connects. When there are fewer than you asked to keep, the **Archive contacts** row says how many are left. Two preferences set this: **Contact headroom** is how many free slots you want, and **When it fills up** says whether MeshTerm tells you, archives on its own, or does nothing. **Locked contacts**, the last row of the list, shows every lock that you set, when you set it, and which of them MeshTerm does not need: a contact that you wrote to, manage, starred, or that wrote to you is kept anyway, so the lock on it adds nothing. Enter takes one lock off, and one row takes off all the locks that repeat a rule. A lock holds on each of your radios, so this is also the only place that shows a lock from another one. | `meshterm contacts`, `meshterm contacts sweep` |

## 📊 Watch: what the mesh is doing, and what it did

| Feature | What it does | Scripted |
| --- | --- | --- |
| **📊 Dashboard** | The live overview of the mesh. It has a two-hour chart of the activity of all packets with a pulse line, the traffic counts of the session for each packet class, and window RF health next to the live numbers of the radio. The screen updates each second. | none |
| **📰 Live feed** | Each packet as it arrives, newest first. A row shows the time, the type of the packet (its parsed payload class), and what the packet is about. For an advert, that is the node. For a channel text, it is the channel. For a direct message or a request, it is sender → recipient. For a trace, it is the tag. The row also shows the reception quality and, for a scoped flood, the region of the flood. Press Enter to open a row in the packet viewer, with its route graph. | none |
| **🚨 Watchtower** | A passive watcher of the nodes that you star. It gives a silence alarm when a watched node goes quiet. It warns you when the SNR of a node gets worse, and it tells you when the node returns. It also tells you when a node is heard for the first time. It runs in the background during the whole session. Alerts that you did not acknowledge show as a badge in the header. | none |
| **🕒 Clock drift** | How far the clock of each node is from yours. A node with a wrong clock puts wrong times on what it sends, and only its owner can set it. The page starts with a histogram of all the offsets, from the clocks behind yours, through the clocks in sync, to the clocks ahead. Then it lists your managed nodes (the nodes whose admin password MeshTerm stores), each one always, because you can set these clocks yourself. `Sync their clocks…` sets the clock of each managed repeater and room server in turn, with a pause between them, in a dialog that shows the result of each one, also when its clock looks correct: a repeater with no battery loses its time at each power cycle. Then each other node whose clock is out of sync, the largest offset first. Each list has the same columns, and Ctrl with the arrow keys sorts all the lists at the same time: Ctrl and ← or → pick the column, Ctrl and ↑ or ↓ pick the direction. No node moves to another list. The key of each node is the last column, and ← or → scroll the table when a row is wider than the screen. Press Enter to open the node page. In a chat, a message from a wrong clock shows the time when it arrived, with a `?` mark. | `meshterm clocks` |
| **📏 Hash widths** | How many bytes of a key each node routes on. The relays of a mesh address each other by the first bytes of a key, and every packet says how many bytes its sender uses. A mesh must agree about that number. One byte gives 256 values for every node that can hear you, so two of them often share a hash, and a relay then cannot tell which of them a route means. Areas that grew past that limit moved to two bytes or three. A node that stayed behind is the node whose routes go wrong, and nothing on its own screen says so. The page starts with a histogram of the widths, with your own width named, so one glance says what this mesh uses and where you sit. Then it lists the nodes under each width, narrowest first. Ctrl with the arrow keys sorts the nodes inside each width at the same time: Ctrl and ← or → pick the column, Ctrl and ↑ or ↓ pick the direction. The key of each node is the last column, and ← or → scroll the table when a row is wider than the screen. Press Enter to open the node page. A node under your width has a ⚠ wherever MeshTerm names it: in a chat, in the Messages list, and in Contacts. Where there is room, the width comes with it, as in `⚠ 1 byte`. The node page says both widths, the width of the node and yours. | `meshterm hashwidths` |
| **⏳ Time machine** | Everything that the recorder ever heard, as braille charts: reception volume, the median-SNR band, the rhythm of the hours of the day, packets and nodes for each day, and first-ever arrivals. You can switch the time window between 24h, 7d, 30d, and all time. On the PicoCalc, the windows stop at 30d. You can look at one node or at the whole mesh. | none |
| **🎧 Monitor** | The app always records passively. On the command line, this command captures a window of a fixed length in the foreground. It shows each overheard packet as it arrives, and it gives a summary at the end. It transmits nothing. It only listens. | `meshterm monitor --seconds 60` |

## 🧭 Explore: where the nodes are and how they reach each other

| Feature | What it does | Scripted |
| --- | --- | --- |
| **🌍 Map** | The nodes that have a position, plotted on a real OpenStreetMap street map. The map is drawn as Unicode braille (streets, rivers, and place names). You can pan and zoom. Repeaters are highlighted and drawn on top. When you are offline, the map shows a blank grid. | none (a map is a picture, but `meshterm contacts` lists the same nodes) |
| **🌐 Mesh walk** | The observed shape of the mesh, which you walk one node at a time. It is a graph of evidence from trace walks, firmware routes, overheard relay chains, and the neighbour tables of repeaters. It has braille edges that are coloured by SNR, and quality bars. Press Enter to walk to a node. Press ⌫ to go back. Type to find any node. The map shows where the nodes are. The walk shows how the nodes connect. | none |
| **🎯 Trace target** | A live trace screen. Select a target, and each trace streams in, hop by hop. The screen shows the running median and the reliability of each hop. You can compose a route through specific repeaters, or force one. A trace transmits **exactly once**, because repeaters can blacklist nodes that send bursts. To get more samples, run the trace again. A trace that came home proves its route out and back. Thus, when the radio uses another route to the target, the Device route row turns green and offers the traced route for direct messages and admin. A route that Explore paths measured with a probe counts too: when you adopt it, the row offers it at once, with no second transmission. A companion, a room server, or a sensor does not relay a trace, so a trace to it turns at the last repeater on its route. A line under the route names that repeater. The route that comes home is still the full route to the node, so the row can offer it. A neighbour with no repeater between you has nothing to trace, and the row offers no relays. | `meshterm trace --target …` |
| **👣 Trace path** | The other half of tracing. You compose the whole circuit by hand, out and back, by the way that you choose. Then you walk it. The path composer suggests each next hop from the links that MeshTerm observed, strongest first. If you have the admin password of a repeater, the composer can also get the neighbour table of that repeater over the mesh. | `meshterm trace-path --path …` |
| **🧭 Outbound paths** | The ways out of your node that you trust, in your order. A radio link is not the same in the two directions: a repeater that your node hears well can hear your node badly, and most of what MeshTerm knows comes from what your node hears. Thus you name the way out, one or more hops long. Each site where you take the computer (Home, Work) has its own list, and one site is active. A companion that never moves can keep its own list. The trace features then start their suggested routes on your paths. Each path shows how well its first hop hears you (`out`) and how well you hear it (`in`). Measure sends one trace out along a path and back. When your radio hears the way out of another site, the menu asks if you want to use that site. | `meshterm outbound …` |
| **🧭 Device route** | The route that your radio holds for each contact, on the Routes tab of the node page. The radio keeps one route for each contact and replaces it with each new one that it learns, good or bad. A route that stopped to work loses each message on it, with no error. Here you see the route and how the radio got it. You can set it (your suggested route comes first), forget it so that the next message floods, or keep it: MeshTerm then writes it back each time that the radio replaces it. A kept route belongs to the site where you are. When you change site, MeshTerm saves the routes that the radio learned at the old site, and writes them back when you return. Discover routes sends one request and shows the route in each direction. When a direct message or an admin login gets no answer on a route, its retry can go by flood. | `meshterm route …` |
| **🏆 Trophy case** | MeshTerm scores each trace that comes home on seven boards: longest distance, farthest node, longest single leg, most nodes (with and without revisits), weakest surviving link, and biggest enclosed loop. It keeps the records for each hash width. A record walk must be a trail, which means that no link is crossed twice in the same direction. | `meshterm records` |

## 🔧 This node: the radio in your hand

| Feature | What it does | Scripted |
| --- | --- | --- |
| **📋 Device info** | Everything that the connected companion knows about itself, on one screen. A status panel names the node, its key, its firmware and companion protocol version, and the place where it says it is. Then it names what MeshTerm does with the node: its flood scope and the key of that scope, the site and the outbound paths that apply here, and its radio preset. Then it names how the node is doing: the battery, the storage, its own sensor readings, the clock and its drift, the uptime, the contacts and channels against the capacities of the device, the packets that wait to go out, and the firmware errors. Last, it names what the node heard and sent, with the packet counts split into flood and direct. Under the panel is every setting of the device. The scripted face gives the same three parts: the status, the sensor readings, and every setting under the keys that `config get` and `config set` take. | `meshterm info` |
| **🔧 Device config** | Each setting that the companion firmware has: name, radio, client repeat, auto-add, telemetry, and custom variables. MeshTerm stages your changes for review and then applies them in place. The screen also has operations on the device itself: clock sync, TOML backup and restore, the identity key, reboot, and factory reset. Each operation acts when you confirm it, and the destructive operations need a confirm step. The screen has the same layout as Repeater admin. Thus you configure the radio in your hand and a radio over the mesh in the same way. | `meshterm config` / `config set <key> <value>` / `config backup` / `config reboot` / … |
| **📡 Send advert** | Announce this node to the mesh with a zero-hop advert or a flood advert. You can also share the contact card of this node as a QR code. | `meshterm config advert` / `config share` |
| **🔌 Devices** | This is not a menu screen. You select the companion on the startup splash. The splash lists the serial companions and the Bluetooth LE companions. If only one companion is present, MeshTerm selects it. You can add a network (TCP) companion with host:port. MeshTerm remembers the last good default. If the link drops, MeshTerm detects it at once and offers to reconnect. `meshterm devices` lists what discovery finds. | `meshterm devices` |

## 🗼 Managed nodes: the radios that you administer over the mesh

| Feature | What it does | Scripted |
| --- | --- | --- |
| **🗼 Repeater admin** | Set up remote repeaters and room servers over the mesh. First, log in with a remembered password or a password that MeshTerm asks for. A node does not answer a wrong password. Thus, when a remembered password gets no reply, MeshTerm offers to replace it, because the owner of the node possibly changed it. To forget a remembered password, press Del on its node in the node picker. To forget all of them, use **Forget passwords**. Then use an editor in the style of Device config, which speaks the text CLI of the node. It includes the settings that only repeaters have (TX delay, airtime factor, and advert intervals). It also has one-shot actions and a remote command line with readline. A **Regions** page edits the region tree of the repeater: the regions for which it relays floods, and whether it relays unscoped floods. It also edits the home scope and the default scope. | `meshterm repeater-admin <node> <command…>` |
| **🔖 Regions** | This is not a menu screen. The node page of a repeater lists the regions that the repeater carries. MeshTerm asks the repeater one time, without a login. The repeater answers only a neighbour, or a request over a known route. The packet viewer, the message paths, and the live feed show the region of a scoped flood. | `meshterm regions <node>` |
| **📶 TX optimize** | Sweep the transmit power of a remote node while you watch. The sweep has three steps: coarse, then refine, then verify. You see each level as it lands, and you decide whether to apply the best level. The scripted form applies the best level unless you tell it not to. | `meshterm tx-optimize --path … [--no-apply]` |
| **🗑 Forget passwords** | Forget the remembered admin password of each managed node in one step. This includes the password of a node that is not a contact any more. You cannot undo this step, so MeshTerm asks you to type FORGET first. Then the next login to each node asks for its password again. | `meshterm forget-admin-passwords --yes` |

## ⚙ This app: the program in front of you

This is the last of the three sections. Nothing on the mesh can answer for it. Preferences
is the first row because it is the only row here that changes MeshTerm. The other rows
only describe it. The written pages are at the end.

| Feature | What it does | Scripted |
| --- | --- | --- |
| **⚙ Preferences** | How MeshTerm behaves, in twelve groups: Device, Sending, TX optimize, Watchtower, Nodes, Map, History, Time, Sound, Display, Keyboard, and Diagnostics. The page stages your changes, and you save them with one action at the bottom. MeshTerm writes only the values that you changed to `preferences.toml`. [Configuring MeshTerm](configuration.md) has the detail. | `meshterm preferences show / set / reset` |
| **🩺 Diagnostics** | One block of information that each bug report starts with. It shows which build you have and how you installed it, the operating system, the terminal and its size, and the radio and its link. It also shows the verdicts from boot time that no other screen shows (icons, powerline, platform flavour, and the reasons), and how much history MeshTerm stored. It has nothing private: no keys, passwords, positions, or contact names. It describes the mesh only as counts for each table and the span of time that the tables cover. Press `a` to anonymize it: your account name in the home folder and the addresses of your radio and hosts are masked, and each keeps a tidbit (`j*********u`, `00:xx:xx:xx:44:55`). Press `s` to save the block beside the log, to attach to a report. The **Anonymize** preference opens the page anonymized, and masks the log too. | `meshterm diagnostics [--out PATH] [--anonymize]` |
| **📖 About MeshTerm** | What MeshTerm is, where it came from, and the terms of its licence. It includes the map credit, the font credit, the sound credit, and the licence URL. | `meshterm about` |
| **👤 About the author** | The person behind MeshTerm, on the mesh and away from it. | `meshterm about-author` |
| **🔗 Join Discord** | The community server. The page has one invite link and a QR code of the link, which a phone can read. | `meshterm discord` |
| **💰 Support MeshTerm** | What keeps MeshTerm going, and the ways to help it, with money and without money. | `meshterm support` |

## Sounds

MeshTerm plays a sound when something arrives that you want to know about now. Each event
has its own sound, and its own switch on the Preferences page:

| Event | When it plays | Default |
| --- | --- | --- |
| Direct message | A DM arrives | on |
| Mention | A message in a channel or a room mentions your node (`@[Your name]`). A mention in a DM plays the DM sound | always |
| Channel message | A message arrives on a channel | on |
| Room post | A room sends a new post | on |
| Battery low | The battery goes below the **Low level** (25%). It plays one time, and again only after the battery is 5 points higher or charges | on |
| Packet tick | A very short tick for each packet heard that plays no other sound, at most four times each second | off |

A channel that you muted (🔕) is silent, because the mute turns off all of its
notifications. A node that you muted (🙊) is silent in the same way, wherever it writes.
The **On-screen chat** switch (on by default) decides whether the conversation that is open
on the screen plays its sounds too.

**Mention** has three values:

- **always** (the default): the mention sound plays, also on a muted channel, with the
  **Channel message** or **Room post** switch off, and with **On-screen chat** off.
- **on**: the mention sound plays, under the same rules as other messages.
- **as a message**: a mention is a channel message or a room post, with their sound and
  their rules.

**Ctrl+S** mutes or unmutes the sounds from any screen. The header shows 🔊 while the
sounds play and 🔇 while they are muted. The **Sound** row above Quit in the main menu
does the same. To have no sound at all, select the **no sound** theme on the Preferences
page. The other themes are **Android** (the default) and **terminal bell**, which rings the
bell of your terminal, also over SSH.

**Volume** is a slider with ten steps on the Preferences page. Each step plays the
channel message sound, so that you hear the level before you apply it.

When no sound plays, the title of the screen can flash instead. The **Flash** preference
selects when: off, on, or **when silent** (the default), which flashes when the sounds are
muted or the theme is no sound. The PicoCalc has no sound, so there each notification
flashes.

MeshTerm plays the sounds through the player of your computer: MCI on Windows, `afplay` on
macOS, and `pw-play`, `paplay`, or `aplay` on Linux. Two sounds can play at the same time:
a new sound does not stop one that plays. If no player works, MeshTerm writes one line in
its log and continues with no sound.

## Leaving MeshTerm

**Quit** at the bottom of the main menu leaves MeshTerm, after it asks you to confirm.
**Ctrl+Q** asks the same question from any screen. If you press it again while the question
is open, MeshTerm leaves at once.

You can also hold **Esc**. After one second, a box shows "Hold Esc to quit". A bar in the
box fills during the next two seconds. When the bar is full, MeshTerm closes, in the same
way as with Quit. If you let go before the bar is full, you return to where you were.
While the box is open, MeshTerm does not start to send anything new over the radio. A
message that is already going out finishes first. A quick press of **Esc** still goes back
one screen, as always.

Holding Esc works only where MeshTerm can tell that a key is down. A terminal does not
tell a program when a key comes up. MeshTerm can tell on these systems:

- Windows.
- Linux, where MeshTerm can read the input device of your keyboard. This includes the
  PicoCalc, and a uConsole or other Linux computer where your user is in the `input` group.
- The Cardputer Zero, and the [emulator](../devices/cardputer-zero.md#trying-it-in-the-emulator)
  window for either handheld.

On a Mac, or over SSH, Esc works as it always did.
