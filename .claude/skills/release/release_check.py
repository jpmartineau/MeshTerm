#!/usr/bin/env python3
"""Preflight for a MeshTerm release, and the answer to "what's in the next one?".

Reports the things worth knowing before a version number is written down, and says
nothing else: the current version and the tag it belongs to, the commits since, whether
there is an `[Unreleased]` section to rename, which changelog link refs are missing,
whether the working tree is clean and level with `origin/main`, whether CI is green on
what `origin/main` holds, and the state of the site checkout beside it, where the
release's demo video goes (the `website-media` skill).

It changes nothing. Every finding is a line a person acts on, not a gate that blocks.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INIT = ROOT / "meshterm" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"
PYPROJECT = ROOT / "pyproject.toml"
CONSTRAINTS = ROOT / "packaging" / "constraints.txt"
SITE = ROOT.parent / "meshterm.net"

OK, WARN, INFO = "ok  ", "warn", "    "

#: The CI run for one commit, and the jobs of a run that failed. jq, not Python.
JQ_RUN = r'.workflow_runs[] | select(.name == "CI") | "\(.id)|\(.status)|\(.conclusion)"'
JQ_JOBS = r'.jobs[] | select(.conclusion == "failure") | .name'


def git(*args: str, repo: Path = ROOT) -> str:
    """Run a git command in ``repo``, returning stripped stdout ('' on failure)."""
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def gh(*args: str) -> str:
    """Ask GitHub through the `gh` CLI, returning stripped stdout ('' on any failure).

    An empty answer covers every way this can be unavailable: no `gh` on the PATH, no
    login, no network, a repository GitHub does not know. The caller says so and moves
    on, because a preflight reports and never blocks.
    """
    try:
        done = subprocess.run(
            ["gh", *args], capture_output=True, text=True, cwd=str(ROOT), timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def say(mark: str, line: str) -> None:
    """Print one finding, indented under its heading; a blank mark is a plain note."""
    print(f"  {mark}  {line}" if mark.strip() else f"      {line}")


def current_version() -> str:
    """The version `meshterm/__init__.py` declares - the only place one is written."""
    found = re.search(r'^__version__\s*=\s*"([^"]+)"', INIT.read_text(encoding="utf-8"), re.M)
    return found.group(1) if found else "?"


def latest_tag() -> str:
    """The highest v-tag by version order, not by date — a re-tag must not reorder this."""
    tags = [t for t in git("tag", "-l", "v*").splitlines() if t]
    if not tags:
        return ""
    return sorted(tags, key=lambda t: [int(p) for p in re.findall(r"\d+", t)])[-1]


def next_patch(version: str) -> str:
    """The default bump. Any other part is JP's call, and he says which."""
    parts = version.split(".")
    if len(parts) != 3 or not parts[2].isdigit():
        return "?"
    return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"


def report_ci() -> None:
    """Say whether CI passed on what `origin/main` holds, and on the commits to be tagged.

    1.0.3 was tagged on a `main` whose CI was already red, and the break it carried (a
    name that only Python 3.11 and later versions have) stopped MeshTerm on every
    Python 3.10 install. A red CI is the one finding here that is worth stopping for.

    The run is found by the commit and not by the branch, so a run from an earlier push
    is never read as this one's answer.
    """
    remote = git("rev-parse", "origin/main")
    if not remote:
        say(WARN, "no origin/main to read a run from")
        return

    runs = gh(
        "api",
        f"repos/{{owner}}/{{repo}}/actions/runs?head_sha={remote}&per_page=20",
        "--jq",
        JQ_RUN,
    )
    if not runs:
        say(INFO, "gh gave no answer - is it installed, logged in, and online?")
    else:
        run_id, status, conclusion = runs.splitlines()[0].split("|")
        if status != "completed":
            say(WARN, f"CI is {status} on {remote[:8]} - wait for it")
        elif conclusion == "success":
            say(OK, f"CI passed on {remote[:8]}")
        else:
            say(WARN, f"CI {conclusion} on {remote[:8]} - do not tag on this")
            failed = gh(
                "api",
                f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page=50",
                "--jq",
                JQ_JOBS,
            )
            for name in failed.splitlines():
                say(INFO, f"failed: {name}")

    # The tag goes on the local commit, and CI only ever saw what was pushed. Being
    # *behind* is the Tree section's news, not this one's, so only count what is ahead.
    unseen = [ln for ln in git("log", "--oneline", "origin/main..HEAD").splitlines() if ln]
    if unseen:
        say(WARN, f"{len(unseen)} commit(s) here that CI has not run - push, or run the gates")


def pypi_versions(name: str) -> list[str]:
    """Every published version of one library, in the order that PyPI gives them.

    An empty answer covers each way this can be unavailable: no network, a name PyPI does
    not know, an answer that is not JSON. The caller says so and moves on, because a
    preflight reports and never blocks.
    """
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=15) as answer:
            data = json.load(answer)
    except (OSError, urllib.error.URLError, ValueError):
        return []
    return [version for version, files in data.get("releases", {}).items() if files]


def project_ranges() -> dict:
    """The range that ``pyproject.toml`` names for each runtime dependency, by name."""
    try:
        import tomllib
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
    except ImportError:  # pragma: no cover - a Python or an environment without either
        return {}
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    found = {}
    for raw in data.get("project", {}).get("dependencies", []):
        req = Requirement(raw)
        found[canonicalize_name(req.name)] = req.specifier
    return found


def report_pins() -> None:
    """Say whether the pinned libraries of the frozen build are behind PyPI.

    It raises no pin and changes no file. A new version of a library reaches a download
    only after somebody has connected to a radio with it, because a Bluetooth break is
    invisible to the tests: meshcore 2.3.24 killed every Bluetooth connect while the whole
    suite stayed green (issue #51). Thus this is a report, and a radio is the gate.

    Each line says what can be done with the news. A newer version **inside** the range of
    ``pyproject.toml`` can be pinned once a radio has answered it. A newer version outside
    that range needs the range moved first, which is the same hardware test and a change to
    ``pyproject.toml`` as well.
    """
    if not CONSTRAINTS.exists():
        say(WARN, "no packaging/constraints.txt: a build takes whatever pip resolves that day")
        return
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name
        from packaging.version import InvalidVersion, Version
    except ImportError:  # pragma: no cover - an environment without the library
        say(INFO, "the packaging library is absent, so the pins cannot be compared")
        return

    ranges = project_ranges()
    for raw in CONSTRAINTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        req = Requirement(line)
        pinned = Version(str(req.specifier).removeprefix("=="))
        published = []
        for version in pypi_versions(req.name):
            try:
                published.append(Version(version))
            except InvalidVersion:
                continue
        if not published:
            say(INFO, f"{req.name} {pinned}: PyPI did not answer")
            continue
        newer = sorted(v for v in published if v > pinned and not v.is_prerelease)
        allowed = ranges.get(canonicalize_name(req.name))
        inside = [v for v in newer if allowed is None or allowed.contains(v)]
        if not newer:
            say(OK, f"{req.name} {pinned} is the newest there is")
        elif inside:
            say(WARN, f"{req.name} {pinned} -> {inside[-1]} is newer and inside the range")
        else:
            say(INFO, f"{req.name} {pinned}: {newer[-1]} is newer, and outside the range")


def main() -> int:
    """Print the report. Nothing here blocks; every line is for a person to act on."""
    version, tag = current_version(), latest_tag()
    text = CHANGELOG.read_text(encoding="utf-8")

    print(f"\nMeshTerm {version}  |  last tag {tag or '(none)'}\n")

    print("Version")
    if tag and tag != f"v{version}":
        say(WARN, f"__version__ is {version} but the last tag is {tag} - already bumped?")
    else:
        say(OK, f"__version__ {version} matches the last tag")
    say(INFO, f"next patch would be {next_patch(version)}  (JP names anything else)")

    print("\nCommits since the tag")
    log = git("log", "--oneline", f"{tag}..HEAD") if tag else git("log", "--oneline")
    lines = [ln for ln in log.splitlines() if ln]
    if not lines:
        say(WARN, "none - there is nothing to release")
    else:
        say(INFO, f"{len(lines)} commit(s):")
        for ln in lines:
            print(f"        {ln}")

    print("\nChangelog")
    if re.search(r"^## \[Unreleased\]", text, re.M):
        body = text.split("## [Unreleased]", 1)[1].split("\n## [", 1)[0].strip()
        if body:
            say(OK, "an [Unreleased] section with entries - rename it to the new version")
        else:
            say(WARN, "an [Unreleased] heading with nothing under it - the entry is unwritten")
    else:
        say(WARN, "no [Unreleased] heading - write the section from the commits above")

    versions = set(re.findall(r"^## \[(\d[^\]]*)\]", text, re.M))
    refs = set(re.findall(r"^\[(\d[^\]]*)\]:", text, re.M))
    missing = sorted(versions - refs, key=lambda v: [int(p) for p in re.findall(r"\d+", v)])
    if missing:
        # Cosmetic only: the heading renders as literal brackets instead of a link. The
        # release notes come from the section body, so a published release is unaffected.
        say(WARN, f"link refs missing at the bottom for: {', '.join(missing)}")
        say(INFO, "(cosmetic - the heading loses its link; release notes are unaffected)")
    else:
        say(OK, "every version heading has its link ref")

    print("\nTree")
    dirty = git("status", "--porcelain")
    say(
        OK if not dirty else WARN,
        "clean" if not dirty else f"{len(dirty.splitlines())} uncommitted change(s)",
    )
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    say(OK if branch == "main" else WARN, f"on {branch}")
    git("fetch", "--quiet", "origin")
    counts = git("rev-list", "--left-right", "--count", "origin/main...HEAD")
    if counts:
        behind, ahead = counts.split()
        say(OK if behind == "0" else WARN, f"{ahead} ahead / {behind} behind origin/main")

    print("\nCI (what origin/main holds)")
    report_ci()

    print(f"\nSite ({SITE.name}, where the demo video goes)")
    if not (SITE / ".git").exists():
        say(WARN, f"no checkout at {SITE}: the video cannot be made")
    else:
        dirty = git("status", "--porcelain", "--", "src", repo=SITE)
        count = len(dirty.splitlines())
        say(OK if not dirty else WARN, "src/ clean" if not dirty else f"src/: {count} change(s)")
        git("fetch", "--quiet", "origin", repo=SITE)
        counts = git("rev-list", "--left-right", "--count", "origin/main...HEAD", repo=SITE)
        if counts:
            behind, ahead = counts.split()
            say(OK if behind == "0" else WARN, f"{ahead} ahead / {behind} behind origin/main")
            if behind != "0":
                say(INFO, "pull --ff-only before making the video")
            # These go out with the release's site push, before the tag.
            for subject in git("log", "--format=%s", "origin/main..HEAD", repo=SITE).splitlines():
                say(INFO, f"ahead: {subject}")

    print("\nPinned libraries (packaging/constraints.txt, what each download is built with)")
    report_pins()

    print("\nRun the gates before tagging:")
    print("      python -m pytest -q && ruff check . && ruff format --check .\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
