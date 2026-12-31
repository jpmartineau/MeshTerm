---
name: release
description: Cut a MeshTerm release — pick the version, write the changelog entry from the commits since the last tag, bump `__version__`, commit, tag, push so the GitHub release builds, and hand JP a Discord announcement to post and a message for the Public channel of his mesh to send. Use when JP says to release, cut a release, ship a version, tag a version, or bump the version, and when asked what would go into the next release.
---

# Cutting a MeshTerm release

A release is a **rename and a tag**, not a week of git archaeology — that is the whole
point of keeping an `[Unreleased]` section. The one part that takes real work is writing
the entry, because the changelog is prose someone reads, not a list of commit subjects.

Pushing the tag fires [github-release.yml](../../../.github/workflows/github-release.yml),
which calls `installers.yml`, builds all five platforms and the Cardputer Zero's `.deb`,
attaches them with a combined `SHA256SUMS`, sends the `.deb` to M5Stack's app store (the
`store` job), and takes the release notes **from that version's changelog section**. So the
changelog is not documentation of the release; it *is* the release notes. An empty section
publishes "No changelog entry for X.Y.Z."

## Two things this skill never does

- **Never runs `release.yml`.** That is the **PyPI** publish, and it is deliberately hard
  to fire: no automatic trigger, a typed version that must match the build, a commit that
  must be that version's tag (the PyPI page's links and screenshots point at the tag), and
  a `pypi` environment gate. PyPI has no rename and no true delete. It runs only when JP says so in
  that moment, from the Actions tab, by hand. The name `meshterm` is on PyPI's prohibited
  list anyway — the project publishes as `mesh-term`.
- **Never picks the version silently when it isn't a patch.** Default is a **patch** bump
  (`0.3.0` → `0.3.1`). Anything else — minor, major — is JP's call, and he says which part.
  Bumping one part zeroes the ones after it. While the major is `0`, a **minor** bump is
  allowed to change behaviour, not just add to it.

## 1. Preflight

```
python .claude/skills/release/release_check.py
```

It prints the current version, the last tag, every commit since it, the state of the
`[Unreleased]` section, any changelog link refs that are missing, whether the tree is
clean and in sync with `origin/main`, and **whether CI is green on what `origin/main`
holds**. Read it before touching anything — it is also the answer to "what would go into
the next release?" on its own.

**A red CI stops the release.** The preflight names the run's failing jobs; read them and
fix them first. It also says when the commits you are about to tag have never been pushed,
because CI can only have run on what origin holds. 1.0.3 went out on a `main` whose CI was
already red, and it carried a break that stopped MeshTerm on every Python 3.10 install. The
local gates below would not have caught it either, because they run on one Python.

Then the gates `CONTRIBUTING.md` asks contributors to pass:

```
python -m pytest -q && ruff check . && ruff format --check .
```

A release does not go out on a red suite. If something fails, stop and say so.

### The libraries that each download is built with

The preflight ends with the pins of `packaging/constraints.txt`, the exact version of each
library that the build of the downloadable programs takes (`-c` in
`.github/workflows/installers.yml`). Each line says what can be done with the news:

- `ok` — the pin is the newest version there is, so there is nothing to do.
- `warn` — a newer version sits inside the range that `pyproject.toml` names. It can be
  pinned, **after** a radio has answered it.
- no mark — a newer version is outside that range. To take it, the range in
  `pyproject.toml` has to move as well, which needs the same hardware test.

**A pin never moves without a Bluetooth connect, and a `warn` line never stops a release.**
A library that breaks the radio does not break the tests. meshcore 2.3.24 killed every
Bluetooth connect while the whole suite stayed green (issue #51), which is why these pins
exist at all. A release that goes out on pins a few weeks behind is the safe direction.

To raise a pin, when JP asks for it:

1. Install MeshTerm in an empty environment **with no constraints file**, then `pip freeze`.
2. Write the new version in `packaging/constraints.txt`. Move the range in
   `pyproject.toml` as well if the new version sits outside it.
3. Run `python -m pytest -q`. It includes `tests/test_constraints.py`, the gate that holds
   the two documents together: a pin outside its range would otherwise appear as a failed
   resolve in the middle of a release build.
4. Connect to a radio over Bluetooth: `meshterm --ble <address> --ble-pin <pin> info`. The
   device must answer, and the log must carry no "BLE write failed" line. The addresses and
   PINs are in the session memory, never in the repository.
5. Commit both files, with the old and the new version in the message.

Never raise a pin as a tidy-up. It is a change that only a radio can approve.

## 2. Decide the version

**Always ask, as a multiple choice**, whenever JP asks for a release — even when his
request names a bump, because words like "minor" have meant "a small one" before (he
asked to "bump minor" and meant the patch). One AskUserQuestion, three choices, each
showing the actual number it produces:

- **Patch — X.Y.(Z+1)** (Recommended)
- **Minor — X.(Y+1).0**
- **Major — (X+1).0.0**

**Major asks twice.** If he picks it, ask a second, separate question before writing the
number anywhere — "Release (X+1).0.0? A major version is a promise about compatibility
that can't be taken back." — with *Yes, (X+1).0.0* and *No, go back to patch* as its
choices. Only a second yes makes it major.

Then say the number you arrived at before you write it anywhere, so a wrong assumption
costs a sentence instead of a tag.

**Don't recommend a bigger bump**, however many features or changed defaults the release
carries — not even on the strength of the changelog's SemVer note. 0.10.0 went out that way
on a recommendation, and JP would have preferred 0.9.1. A minor or major bump happens only
when he names it.

## 3. Write the entry

This is the work. Read the commits since the last tag (`git log --stat v<last>..HEAD`) and
write **what changed for someone using MeshTerm**, in the changelog's existing voice:

- **Categories are Keep a Changelog's** — `### Added`, `### Changed`, `### Fixed`,
  `### Removed` — in that order, and only the ones that have entries.
- **A bullet opens with a bolded sentence stating the user-visible fact**, then a paragraph
  saying what was actually wrong and what it now does. Read the `0.2.6` and `0.2.8` entries
  for the register: the failure is described from the reader's side first, the mechanism
  second, and the lesson last if there is one.
- **Small entries are one line and no bold.** Not every commit earns a paragraph, and
  several commits often collapse into one bullet — group by what the reader experienced,
  not by what the diff touched.
- **A commit that changes nothing a user can see does not appear.** Refactors that move
  code behind an unchanged surface, test-only commits, skill and tooling commits: leave
  them out. The changelog is not a shadow git log.
- **Write it in ASD-STE100**, as the rest of the changelog is (since 2026-10-06): short
  sentences, simple verb tenses, no dashes or semicolons, and the words of the glossary in
  `docs/development/writing-style.md`. Wrap at the file's width (~95 columns).

Insert the section directly under the HTML comment at the top of `CHANGELOG.md`:

```markdown
## [Unreleased]

## [X.Y.Z] - YYYY-MM-DD
```

A fresh empty `[Unreleased]` heading goes back in above it — that is what makes the *next*
release a rename. Then add the link refs at the bottom, repointing `[Unreleased]` at the
new tag:

```
[Unreleased]: https://github.com/jpmartineau/MeshTerm/compare/vX.Y.Z...HEAD
[X.Y.Z]: https://github.com/jpmartineau/MeshTerm/releases/tag/vX.Y.Z
```

The date is the real date — check it rather than copying the one above.

## 4. Bump the version

`__version__` in [meshterm/__init__.py](../../../meshterm/__init__.py) is **the only place a
version is written**. `[project] version` in `pyproject.toml` is `dynamic` and hatchling
reads the attribute, so the number in a built wheel cannot drift from the number in the
source. Do not add a second one.

### The README needs nothing — deliberately

It used to. `installers.yml` names each asset `meshterm-${version}-<label><ext>`, so every
download command in the README named a version, and every release meant grepping the old
number out of five of them. That step failed quietly when it was missed: a README naming
last release's file still reads perfectly well, and only breaks for the one person who
types it.

`github-release.yml` now attaches a **version-less copy of every binary** beside the
stamped one, so `releases/latest/download/meshterm-macos-arm64` is a URL that never moves —
which is what the README and `docs/devices/uconsole.md` use. Nothing in either names a version.
Leave them alone, and if you find yourself adding a version to an install command, add an
alias to the gather step instead.

What *does* still carry the number: `docs/cli/README.md` has a sample document with a `"version"`
field, which is the live `{version}` placeholder and must show the new one.

### The screenshots and the video — made again, after the bump

Every release refreshes the screenshots (JP, 2026-10-16: "make it so the images are
automatically updated when we release") and the website's demo video (JP, 2026-10-17).
Both show the version in their header, so they run **after** `__version__` changes and
before the commit: follow the **`website-media` skill in release mode**. It runs
`scripts/screenshots.py` (~1 min) then `scripts/video.py` (~4 min), and says what to look
at before anything is committed.

The two land in different repositories:

- The screenshots (`docs/screenshots/`) ride in the release commit, so the tag carries
  them and the `website` job builds meshterm.net from them. So does `README.md`, whose
  video line `scripts/video.py --readme` points at the new upload.
- The video, its poster, and its play card go to the site checkout beside this one
  (`../meshterm.net/src/`) and get a commit there ("The demo video of MeshTerm X.Y.Z"). The
  `website` job builds from the site's `main`, so that commit is **pushed before the tag**
  (step 5).

If either fails, stop and fix it, or ask JP whether to release with last release's
images and video — don't commit a half-written set.

## 5. Commit, tag, push

Stage by name, not with `-a`: other sessions work in the same tree, and `-a` would sweep
their unfinished edits into the release.

```
git add CHANGELOG.md meshterm/__init__.py docs/cli/README.md docs/screenshots README.md
git commit -m "MeshTerm X.Y.Z" -m "Co-Authored-By: <the model running this skill> <noreply@anthropic.com>"
git tag -a vX.Y.Z -m "MeshTerm X.Y.Z"
```

The trailer is not optional: the changelog entry in this commit is prose you wrote, and
CONTRIBUTING.md asks every contributor to say when an AI tool wrote part of a change —
the project's own commits say it first. Name the model actually running, not a
hardcoded one. Seven release commits (0.3.1 through 0.10.0) went out without it because
this line used to omit it.

Commit on `main` — never a topic branch. Then **confirm with JP before pushing**, because
the push is the act that builds and publishes the release. The site goes first, so the
`website` job finds the new video on its `main`:

```
git -C ../meshterm.net push origin main
git push origin main && git push origin vX.Y.Z
```

The one confirmation covers both pushes: say that the site push carries the new video
(and any other site commits that are ahead of origin, by subject) when you ask.

This is the one workflow where pushing is expected. It is still asked for, once, in that
moment — the standing rule against unasked pushes is not suspended by the skill, it is
satisfied by the answer.

## 6. Watch it land

```
gh run watch --exit-status
gh release view vX.Y.Z
```

Five platform builds, the release job, and `website` — which rebuilds meshterm.net from the
tag so the site shows the new version, the screenshots, and the video of step 4 — so it
takes a few minutes. Once `website` has pushed its "MeshTerm X.Y.Z" commit, bring the
local site up to date: `git -C ../meshterm.net pull --ff-only`. `website` runs the site repo's own `build.py`, so a change to the site's sources
must be pushed to `meshterm.net` before the tag, or the job builds with the old ones. If only `website` fails,
the release itself is fine (it runs after publishing); the usual cause is the
`SITE_DEPLOY_KEY` secret, and once that is fixed `gh run rerun <run-id> --failed` finishes
it.

`store` also runs after publishing, so its failure leaves the release fine too. It opens a
pull request on `CardputerZero/packages` (from JP's fork), and the store merges an update
by itself once its own check passes — no video after the first release. **The store is
part of every release** (JP, 2026-10-14: "when we release, include the Cardputer Zero App
Store"), so a release is not done until that PR is merged. Confirm the PR exists, its
check passed, and it merged:

```
gh pr list -R CardputerZero/packages --author jpmartineau --state all --limit 3
```

If it is still open, wait for the store's check (`gh pr checks <n> -R
CardputerZero/packages --watch`). A failed check is a release problem to fix, not a note
to leave for later.

If `store` failed, the usual causes are the `CARDPUTER_STORE_TOKEN` secret (missing, or the
token revoked) or a change in czdev: the job pins AppBuilder to one commit because
`scripts/cardputer-zero/store-publish.py` corrects two of its functions, and the script
refuses a czdev without them. The script also fast-forwards JP's fork of the store before
czdev branches from it; it stops if that fails (the fork has commits of its own), because
a stale fork makes the store's check fail on every file the store has removed since. A
rerun is safe — the script publishes nothing when the store
already has the version or a PR for it is open. While a PR for an **earlier** version is
still open (a first release waits for a maintainer and a video), the job only warns: a
second PR would add the same files and conflict. The release itself is not held back. Once
that PR is merged, rerun this release's store job and it publishes:
`gh run rerun <run-id> --job <store-job-id>` (the job id is in `gh run view <run-id>
--json jobs`). The manifest's email must be
`johnputer@meshterm.net`; the script sets it, so check it once on the PR's files.

The notes open with an install block the workflow writes from the tag — the same commands
as the README, but pinned to *this* release's own assets — and the changelog follows under
`## What changed`. **Check that second half actually came out of the changelog**, because a
green run is not proof: the fallback is a successful step.

```
gh release view vX.Y.Z --json body --jq .body | sed -n '/## What changed/,$p' | head -5
```

If that reads "No changelog entry for X.Y.Z.", the extraction failed rather than the
changelog being empty. Fix the workflow, then repair the published notes in place with
`gh release edit vX.Y.Z --notes-file` — the binaries are fine and the tag does not move.

Fifteen assets is the right count — five version-stamped binaries, five version-less
copies of them, the Cardputer Zero's `meshterm_X.Y.Z-1_arm64.deb`, `SHA256SUMS`, and the
three licence files:

```
gh release view vX.Y.Z --json assets --jq '.assets | length'
```

If a *build* fails, the tag is already public: fix forward with a new patch version rather
than deleting and re-pushing a tag people may have fetched.

### Give the release to Homebrew

MeshTerm also installs with Homebrew (`brew install jpmartineau/meshterm/meshterm`), from
the repository `jpmartineau/homebrew-meshterm`. Its checkout is beside this one, at
`../homebrew-meshterm`. The `Bump` workflow of that repository looks for a new release each
day. It writes the release into the formula, installs it on a Mac and on Linux, runs the
test of the formula, and only then commits. Do not wait for the daily run. Start it when
the release is published:

```
gh workflow run bump.yml -R jpmartineau/homebrew-meshterm
gh run watch -R jpmartineau/homebrew-meshterm --exit-status
git -C ../homebrew-meshterm pull --ff-only
grep '^  url' ../homebrew-meshterm/Formula/meshterm.rb
```

The last line must name the new tag. Three things to know:

- The workflow follows the newest **published** release, not the newest tag. It does
  nothing before the `create the release` job is done.
- The formula installs the libraries from PyPI, each at the version in
  `packaging/constraints.txt` of the tag, with Homebrew's `python@3.14`. If the install
  fails there, the formula keeps the previous release, and nobody gets a broken one. Read
  the run. The usual cause is a library that has no wheel for that Python on one system.
- GitHub turns off a scheduled workflow after 60 days with no activity in its repository.
  If `gh workflow run` says that the workflow is disabled, run
  `gh workflow enable bump.yml -R jpmartineau/homebrew-meshterm` first.

A missing macOS runner can cancel a job there, as it can here. `gh run rerun <id> --failed
-R jpmartineau/homebrew-meshterm` repairs it.

### Tell each fixed issue which release has its fix

An issue is closed when its fix is pushed (JP, 2026-11-16), so the reporter does not yet
have a version to install. Once the release has landed, comment on each issue whose fix is
in this release: the issues that commits since the previous tag name, and the issues closed
since then. Read each one first, and skip one whose fix is not in the range.

```
git log vPREV..vX.Y.Z --format='%s%n%b' | grep -oE '#[0-9]+' | sort -u
gh issue comment N --body "The fix is in MeshTerm X.Y.Z: https://github.com/jpmartineau/MeshTerm/releases/tag/vX.Y.Z"
```

If a fix did not work, say so on the issue and reopen it instead.

## 7. The Discord announcement — for JP to post

Once the release has landed and checked out, end by showing JP a short announcement for
the Discord server's `#announcements` channel, in a code block he can copy as-is. **He
posts it himself** — never post it, never hand it to a bot. Write it for the people on
the server, in plain words (they use MeshTerm; they don't read the diff):

- one bolded opening line naming the version and what it is, in a few words;
- two to five short bullets of what changed *for them*, from the changelog entry —
  the headline items only, not every line;
- the release link, and one line on how to get it (the download page, or the README's
  install line for someone who installed that way);
- one line for Cardputer Zero owners: the update is in M5Stack's app store on the device.
  Say so only once the store PR has merged; while it is open, say it reaches the store
  soon;
- right under the download link, a kind ask for a star on GitHub, opening on ⭐, with
  the reason in a few words: stars give the project credibility and visibility, so more
  MeshCore users find it;
- Discord markdown only (`**bold**`, `- ` bullets, bare links); no headings, no tables,
  no emoji beyond one at the start if it fits and the star line's ⭐. Well under
  Discord's 2000 characters — it should fit on a phone screen.

```
**MeshTerm 0.10.1 is out**: three small command-line fixes.

- `records --width` now tells you when a width doesn't exist, instead of looking empty
- The simulator's row in `devices` lost a stray `()`
- `platform --help` and `specimen --help` read like the rest

Download: https://github.com/jpmartineau/MeshTerm/releases/tag/v0.10.1
Cardputer Zero: update MeshTerm from the app store on the device.
⭐ If you enjoy MeshTerm, please star it on GitHub: https://github.com/jpmartineau/MeshTerm. Every star gives the project more credibility and helps other MeshCore users find it. Thank you!
```

Say who it was written for, then show it at the end of the reply, with the mesh message of
step 8 directly after it, so the two are the easiest things to copy.

## 8. The mesh message, for JP to send

Always give JP a second text with the Discord announcement: one message for the Public
channel of his local mesh (JP, 2026-12-29: "Always provide that snippet when releasing,
alongside the discord snippet."). **He sends it himself**, from his own radio. Never
transmit it, and never queue it in the courier.

The people who read it are on the mesh, and many of them do not use MeshTerm yet. A channel
message also has a hard limit. So its rules are not those of the Discord text:

- **One message of 130 UTF-8 bytes at most** (`CHANNEL_BYTE_LIMIT` in
  `meshterm/core/message_limits.py`). Past that limit, the companion drops the packet and gives
  no error. Count the bytes with Python, never by eye, and tell JP the count.
- ASCII only. An emoji costs four bytes and an accented letter costs two, and not each
  client draws them.
- Plain text on one line: no markdown, no mention, and no line break. A mesh client shows
  the text as it is.
- The version, one or two headline changes, and `https://meshterm.net`. The site is short,
  and it has the download. A link to the GitHub release is too long.

Show it in a code block of its own, after the Discord announcement:

```
MeshTerm 1.0.6 is out: full colour on the PicoCalc and colour emoji on the Cardputer Zero. https://meshterm.net
```

## At 0.9.0 the changelog resets

The first public release collapses everything below it into a single entry reading "first
public release" with the headline features under it. Every version under 0.9.0 was released
nowhere, and its entries are notes to ourselves about getting ready — nobody arriving on
launch day wants a changelog of the fortnight before it. **Keep the dates and the tags;
replace the prose.** The same note is an HTML comment at the top of `CHANGELOG.md`, where
whoever cuts it will be looking.
