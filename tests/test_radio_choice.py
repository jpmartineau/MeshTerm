# SPDX-License-Identifier: Apache-2.0
"""Tests for what a caller says about the device of a run, before MeshTerm looks for one.

The command line and a session of :mod:`meshterm.api` take the same options. These tests
cover the code that both use: the check for two options that contradict each other, and
the function that builds the context.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from rich.console import Console

from meshterm.context import build_context
from meshterm.core.config import DeviceProfile, Settings
from meshterm.core.preferences import Preferences
from meshterm.core.selection import ConflictingRadios, RadioChoice, UnknownProfile
from meshterm.ui.renderers import OutputFormat


@pytest.mark.parametrize(
    "options,first,second",
    [
        ({"mock": True, "port": "COM7"}, "mock", "port"),
        ({"mock": True, "ble": "AA:BB:CC:DD:EE:FF"}, "mock", "ble"),
        ({"mock": True, "tcp": "192.0.2.1"}, "mock", "tcp"),
        ({"mock": True, "spi": True}, "mock", "spi"),
        ({"demo": True, "port": "COM7"}, "demo", "port"),
        ({"spi": True, "port": "COM7"}, "spi", "port"),
        ({"spi": True, "ble": "AA:BB:CC:DD:EE:FF"}, "spi", "ble"),
    ],
)
def test_two_options_that_name_two_devices_are_refused(options, first, second) -> None:  # noqa: ANN001
    """A pretend radio and a named radio, or two named radios, are a bad request."""
    with pytest.raises(ConflictingRadios) as caught:
        RadioChoice(**options).check()
    assert (caught.value.first, caught.value.second) == (first, second)
    assert str(caught.value) == f"{first} and {second} name different devices; pass one"


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"mock": True},
        {"demo": True},
        {"port": "COM7"},
        {"spi": True},
        {"profile": "yagi"},
        # A PIN names no radio. It goes with the Bluetooth address.
        {"ble": "AA:BB:CC:DD:EE:FF", "ble_pin": "123456"},
        # Two addresses of a radio that is not on this machine are a question of precedence,
        # as they always were. Only the SPI radio and the simulator contradict a named radio.
        {"port": "COM7", "tcp": "192.0.2.1"},
    ],
)
def test_options_that_agree_pass_the_check(options) -> None:  # noqa: ANN001
    """One option, or none, contradicts nothing."""
    RadioChoice(**options).check()


def test_a_named_radio_or_profile_is_an_explicit_choice() -> None:
    """An explicit choice turns off the interactive picker and auto-discovery."""
    assert not RadioChoice().explicit
    assert not RadioChoice(mock=True).explicit
    assert RadioChoice(port="COM7").explicit
    assert RadioChoice(ble="AA:BB:CC:DD:EE:FF").explicit
    assert RadioChoice(tcp="192.0.2.1").explicit
    assert RadioChoice(spi=True).explicit
    assert RadioChoice(profile="yagi").explicit


def _context(tmp_path: Path, choice: RadioChoice, **profiles: DeviceProfile):  # noqa: ANN202
    """Build a context in a directory of its own, with the given device profiles."""
    settings = Settings(config_dir=tmp_path, profiles=dict(profiles))
    return build_context(
        console=Console(file=io.StringIO()),
        settings=settings,
        preferences=Preferences.load(tmp_path / "preferences.toml"),
        choice=choice,
        output=OutputFormat.JSON,
        interactive=False,
    )


def test_the_context_carries_the_choice_of_device(tmp_path: Path) -> None:
    """Each option arrives in the context under the name that the tools read."""
    ctx = _context(tmp_path, RadioChoice(ble="AA:BB:CC:DD:EE:FF", ble_pin="123456"))
    try:
        assert ctx.ble_override == "AA:BB:CC:DD:EE:FF"
        assert ctx.ble_pin == "123456"
        assert ctx.explicit_selection is True
        assert ctx.mock is False
        assert ctx.output is OutputFormat.JSON
        assert ctx.interactive is False
        # The stores are in the config directory, next to the database.
        assert ctx.settings.db_path.parent == tmp_path
    finally:
        ctx.repo.close()


def test_the_demo_world_is_a_simulator(tmp_path: Path) -> None:
    """``demo`` implies ``mock``, so a caller does not have to pass both."""
    ctx = _context(tmp_path, RadioChoice(demo=True))
    try:
        assert ctx.mock is True
        assert ctx.demo is True
    finally:
        ctx.repo.close()


def test_a_profile_that_exists_is_resolved(tmp_path: Path) -> None:
    """A named profile becomes the profile of the context."""
    yagi = DeviceProfile(name="yagi", port="COM9")
    ctx = _context(tmp_path, RadioChoice(profile="yagi"), yagi=yagi)
    try:
        assert ctx.profile is yagi
    finally:
        ctx.repo.close()


def test_a_profile_that_does_not_exist_is_refused_before_the_database_opens(
    tmp_path: Path,
) -> None:
    """A wrong profile name must not continue to the radio that is attached.

    The error lists the profiles that do exist. It comes before the database opens, so a
    refused run leaves no file.
    """
    with pytest.raises(UnknownProfile) as caught:
        _context(tmp_path, RadioChoice(profile="yaggi"), yagi=DeviceProfile(name="yagi"))
    assert caught.value.known == ["yagi"]
    assert str(caught.value) == "no device profile named 'yaggi' (known: yagi)"
    assert not list(tmp_path.glob("*.db"))


def test_an_unknown_profile_says_when_no_profile_is_defined(tmp_path: Path) -> None:
    """With no profile at all, the message says so and does not print an empty list."""
    with pytest.raises(UnknownProfile) as caught:
        _context(tmp_path, RadioChoice(profile="yagi"))
    assert str(caught.value) == "no device profile named 'yagi' (known: none are defined)"
