# The QR share screen, and written pages

Moved out of [CLAUDE.md](../../CLAUDE.md) so it does not load in every session. Same
voice, same authority: this file is the standard, and CLAUDE.md carries a pointer to
it. Read it before you draw a QR code or fill in an About page.

- **A QR code is white on black, and when it is the answer it is the whole screen.**
  Modules are pure white ink on a pure black field whatever theme the terminal runs
  (`qr._STYLE`, both ends named) — a camera reads contrast, light-on-dark is what a
  scanner expects of a screen — and never black on white. A share screen
  (`qr.share_screen` → `qr.QrScreen`: the channel share, the contact card, the CLI's
  share commands in the menu) is a **bare frame**: `Screen.bare` / `frame.compose_bare`
  draw the body alone on blank rows — no header, no footer, no title bar, no box, no
  hint, no F-key lane, no instruction — with nothing on it but the code and the URL it
  encodes, sat a little above centre; Esc leaves, as everywhere. The code **fits itself
  to the frame every paint**, width and rows both: a lighter error level, then a
  narrower quiet zone, before it would ever be cut (a contact card is 57 cells and 29
  rows at the standard fit in half blocks; a regular terminal is 24 tall), and when code
  and URL can't share the frame the code is whole at the top and the URL a page down.
  A picked message that is a pixel image (MCOimg, `ui/pixelart.py`) opens its image on the
  same bare frame instead, grown by a whole number to fill it (`ImageScreen`; the chip
  reads `Image`, the hint `^U image`); with `show_mcoimg` off, that is the only view.
  **A pixel image is never shrunk** (JP, 2026-11-20): one pixel is one cell wide in the
  transcript and on that frame, and a tall one scrolls; only a width the screen can't
  hold makes it smaller.
  A chat message's links open there too, on every platform: ^U on the picked message,
  and with several, one code at a time that ←→ step through, clamped. That screen's URL
  line is flanked `←`/`→`, lit toward another code and dim at an end — the one mark the
  bare frame carries beyond the code and its URL, because nothing else could say the
  others are there. On the Cardputer it is the *only* way to a link's code, as on the
  desktop: its 14 rows have none to spare under every message that carries one, and its
  braille code is small enough that a link and its code share the panel.
  Two codes sit inline instead: a ` ```qr ` fence in a written page, where the code is an
  illustration drawn in the prose where the fence is, and — on the PicoCalc alone
  (`Platform.url_codes`) — a chat message's URLs, each drawn as a code under the message
  at its body's indent, side by side, wrapping onto a new band when the line is full
  (`qr.qr_strip`). A picked message keeps the codes under it in view. Where the font
  draws braille solid (`Platform.solid_braille`: the PicoCalc's built fonts, the
  Cardputer's emulator, `emulator/font.BRAILLE`) every code — share screen, page fence
  and chat alike — is drawn in
  **braille**, one module a dot, eight a cell (`qr._GRID`), so the contact card is 29
  cells by 15 rows there and shares the 53×26 panel with its URL at the standard fit.

### Written pages

A screen that is *prose* (the three About pages) is **markdown**, not composed rows: the
text lives in `meshterm/assets/pages/*.md` and `ui/markdown.py` draws it in the language
above — `#` the page's own name in brand, `##` a section in the body accent (`## Title ·
note` gives it the muted aside), `###` a sub-heading indented with its prose, paragraphs
and lists hanging as blocks, quotes and fences behind a rail that survives wrapping,
links showing where they go (nothing is clickable on a framebuffer console). Two
paragraphs are page frame rather than body and sit flush and muted: the **standfirst**
under the `#` title and the **colophon**, the last paragraph under a closing `---`. Live
package facts arrive as `{version}` / `{author}` / `{copyright}` placeholders, filled as
the page opens. The `##` headings are the page's landmarks — they pin and the section
jumps step by them — so a written page earns `Sect ↑`/`Sect ↓` on the F-key lane exactly
as a grouped list does. Filling a page in is editing its `.md`; no Python follows.
