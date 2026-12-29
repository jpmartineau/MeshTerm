# SPDX-License-Identifier: Apache-2.0
"""Make sure that the README has no relative path on PyPI.

PyPI shows the README as the page of the project, but PyPI does not resolve a relative
path. There, each screenshot with a relative path is a broken image, and each relative link
goes nowhere. Thus the build changes each relative path of ``README.md`` into a full URL on
GitHub, at the tag of the version (refer to
``[tool.hatch.metadata.hooks.fancy-pypi-readme]`` in ``pyproject.toml``).

The demo video is a different problem with the same repair. GitHub plays the video from
the URL of an attachment, and that URL answers ``404`` to a reader who is not logged in to
GitHub. Thus the build puts the play card of the video in the place of that line, with a
link to the copy of the video on the website.

These tests apply the patterns of that table to ``README.md`` and examine the result. PyPI
accepts a version only one time, and it keeps the page of that version as the upload made
it. Thus a reference that the patterns do not find must fail here, before a release.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

import meshterm

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised only on 3.10
    import tomli as tomllib

_ROOT = Path(__file__).parent.parent
_TAG = f"v{meshterm.__version__}"
#: Where a link to a file of the repository goes: the page of that file on GitHub.
_PAGE = f"https://github.com/jpmartineau/MeshTerm/blob/{_TAG}/"
#: Where a picture comes from. A ``blob`` URL returns a web page and not the image.
_RAW = f"https://raw.githubusercontent.com/jpmartineau/MeshTerm/{_TAG}/"
#: A reference that PyPI can follow: it has a scheme, or it is an anchor in the page itself.
_ABSOLUTE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:|#")
#: A ``src`` or ``href`` attribute in raw HTML, with quotation marks or without them.
_ATTRIBUTE = re.compile(r"""\b(src|href)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
#: The tokens of the parser that hold code: a block, an indented block, and code font.
_CODE = ("fence", "code_block", "code_inline")
#: The line of the README that GitHub shows as a video player (``ATTACHMENT_LINE`` in
#: ``scripts/video.py``, which writes the line).
_VIDEO_LINE = re.compile(r"^https://github\.com/user-attachments/assets/[0-9a-f-]+$", re.M)
#: What PyPI shows in the place of that line: a link to the video on the website, around
#: the play card. ``scripts/video.py`` makes the two files, and the website serves them.
_PLAY_CARD = [
    ("link", "https://meshterm.net/assets/demo.mp4"),
    ("image", "https://meshterm.net/assets/demo-play.png"),
]


def _readme() -> str:
    """The README as the repository holds it."""
    return (_ROOT / "README.md").read_text(encoding="utf-8")


def _pypi_readme() -> str:
    """The long description that the build gives to PyPI.

    ``hatch-fancy-pypi-readme`` does the same three steps (its ``build_text`` function).
    It joins the fragments, it applies each substitution in order, and then it puts the
    version in the place of ``$HFPR_VERSION``.
    """
    with (_ROOT / "pyproject.toml").open("rb") as fh:
        hook = tomllib.load(fh)["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]
    text = "".join(
        (_ROOT / fragment["path"]).read_text(encoding="utf-8") for fragment in hook["fragments"]
    )
    for substitution in hook["substitutions"]:
        text = re.sub(substitution["pattern"], substitution["replacement"], text)
    return text.replace("$HFPR_VERSION", meshterm.__version__)


def _parts(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """The references of a Markdown text, and its code.

    A reference is its type (``"image"`` or ``"link"``) and its target. A Markdown parser
    finds the references, and not a pattern. Thus a link in reference style is a
    reference, and a link that a code block shows is code.
    """
    references: list[tuple[str, str]] = []
    code: list[str] = []
    for block in MarkdownIt("commonmark").parse(text):
        for token in (block, *(block.children or ())):
            if token.type == "link_open":
                references.append(("link", str(token.attrGet("href"))))
            elif token.type == "image":
                references.append(("image", str(token.attrGet("src"))))
            elif token.type in ("html_block", "html_inline"):
                for name, *values in _ATTRIBUTE.findall(token.content):
                    references.append(("image" if name == "src" else "link", "".join(values)))
            elif token.type in _CODE:
                code.append(token.content)
    return references, code


def test_each_relative_reference_becomes_a_url_at_the_tag_of_the_version() -> None:
    """A picture comes from the raw host, and a link opens the page of its file.

    Each URL names the tag of the version. Thus the page of a version on PyPI keeps the
    screenshots and the documents of that version. A reference that is not relative stays
    as it is. The play card of the video is new on PyPI, and it has its own test below.
    """
    before, _ = _parts(_readme())
    after = [reference for reference in _parts(_pypi_readme())[0] if reference not in _PLAY_CARD]

    # With no reference, the comparison below proves nothing.
    assert before, "the parser found no reference in README.md"
    assert len(after) == len(before)
    wrong = [
        f"  {target} -> {got}"
        for (kind, target), (_, got) in zip(before, after, strict=True)
        if got
        != (target if _ABSOLUTE.match(target) else (_RAW if kind == "image" else _PAGE) + target)
    ]
    assert not wrong, (
        "The patterns in pyproject.toml do not make these references of README.md correct "
        "for PyPI:\n" + "\n".join(wrong)
    )


def test_each_relative_reference_names_a_file_of_the_repository() -> None:
    """A URL at the tag opens only when the tag holds the file.

    The sdist does not hold all the files of the repository. Thus this test runs only in a
    checkout.
    """
    if not (_ROOT / ".git").exists():
        pytest.skip("only a checkout holds all the files that the README names")
    references, _ = _parts(_readme())
    targets = sorted(
        {target.split("#")[0] for _, target in references if not _ABSOLUTE.match(target)}
    )
    missing = [target for target in targets if not (_ROOT / target).exists()]
    assert not missing, f"README.md names files that the repository does not have: {missing}"


def test_the_video_is_a_play_card_that_each_reader_can_open() -> None:
    """On PyPI, the play card is in the place of the attachment URL, and the URL is gone.

    Only the page of the README on GitHub can play the attachment. The play card links to
    the copy of the video on the website, which each reader can open.
    """
    readme = _readme()
    pypi = _pypi_readme()

    # ``scripts/video.py`` writes this line again at each release, and it needs one line.
    assert len(_VIDEO_LINE.findall(readme)) == 1
    assert "user-attachments" not in pypi
    references, _ = _parts(pypi)
    assert [reference for reference in references if reference in _PLAY_CARD] == _PLAY_CARD


def test_the_patterns_do_not_change_code() -> None:
    """A command or an example that the README shows stays as it is written.

    A pattern reads the text and not the Markdown, so it can also find a match in a code
    block.
    """
    _, before = _parts(_readme())
    _, after = _parts(_pypi_readme())
    assert after == before
