# SPDX-License-Identifier: Apache-2.0
"""Tests for ``packaging/constraints.txt``, the versions that the frozen build takes.

``pyproject.toml`` names a range for each library. The constraints file names one version
of each, and the build of the installers reads it. Thus the two documents can disagree,
and the place where a disagreement shows is a release build, which is the worst moment to
find it. These tests hold them together.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - the code runs only on 3.10
    import tomli as tomllib

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONSTRAINTS = _REPO_ROOT / "packaging" / "constraints.txt"
_INSTALLERS = _REPO_ROOT / ".github" / "workflows" / "installers.yml"


def build_python() -> str:
    """The Python that `.github/workflows/installers.yml` freezes each program with.

    It is read from the workflow and never written down twice. A dependency that this
    Python does not install (``tomli``) is not pinned, and must not be, so a constant of
    our own would decide that question from a version the build had stopped using.
    """
    found = re.findall(
        r'^\s*python-version:\s*"([^"]+)"', _INSTALLERS.read_text(encoding="utf-8"), re.M
    )
    assert len(found) == 1, f"installers.yml names {len(found)} Python versions: {found}"
    return found[0]


def _pins() -> dict[str, Version]:
    """Each pinned library, by canonical name."""
    pins = {}
    for raw in _CONSTRAINTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        req = Requirement(line)
        assert str(req.specifier).startswith("=="), (
            f"{req.name} is not pinned to one version: a constraint of a frozen build "
            f"that names a range leaves the version to the day of the build"
        )
        pins[canonicalize_name(req.name)] = Version(str(req.specifier).removeprefix("=="))
    return pins


def _runtime_requirements() -> dict[str, Requirement]:
    """Each runtime dependency that the Python of the build installs, by canonical name."""
    data = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    wanted = {}
    for raw in data["project"]["dependencies"]:
        req = Requirement(raw)
        if req.marker is not None and not _applies(req.marker):
            continue
        wanted[canonicalize_name(req.name)] = req
    return wanted


def _applies(marker: Marker) -> bool:
    """Whether a marker holds for the Python of the build."""
    version = build_python()
    return marker.evaluate({"python_version": version, "python_full_version": f"{version}.0"})


def test_every_pin_is_a_library_that_meshterm_asks_for() -> None:
    """A pin of something that MeshTerm does not name does nothing, and misleads a reader."""
    extra = sorted(set(_pins()) - set(_runtime_requirements()))
    assert not extra, f"pinned but not a dependency of MeshTerm: {extra}"


def test_every_dependency_of_the_build_is_pinned() -> None:
    """A library that the build does not pin is a library that nobody tested."""
    missing = sorted(set(_runtime_requirements()) - set(_pins()))
    assert not missing, (
        f"not pinned in packaging/constraints.txt: {missing}. Install MeshTerm in an empty "
        f"environment, run `pip freeze`, and add the version that it reports."
    )


def test_every_pin_satisfies_the_range_that_pyproject_names() -> None:
    """A pin outside its range cannot be installed, and it stops a release build.

    This is the test that the break of meshcore 2.3.24 leaves behind. The range of that
    library now has a floor and a ceiling, and both are a version that answered a radio.
    A pin must sit between them.
    """
    requirements = _runtime_requirements()
    for name, version in _pins().items():
        specifier: SpecifierSet = requirements[name].specifier
        assert version in specifier, (
            f"{name}=={version} is outside the range `{specifier}` of pyproject.toml. "
            f"A build that reads the constraints file would fail to resolve."
        )


def test_the_frozen_build_reads_the_constraints_file() -> None:
    """The file protects nothing if the build stops reading it."""
    assert "-c packaging/constraints.txt" in _INSTALLERS.read_text(encoding="utf-8")
