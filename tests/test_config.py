# SPDX-License-Identifier: Apache-2.0
"""Tests for the load of the machine setup: where files are, and which device to use.

The values of MeshTerm's own behaviour are preferences. Their tests are in
``tests/test_preferences.py``. This file has only the tests for what ``config.toml`` still
holds.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from meshterm.core.config import (
    CONFIG_DIR_ENV,
    DB_FILENAME,
    MOCK_DB_FILENAME,
    Settings,
    configured_path,
    default_config_dir,
)


def test_connect_on_start_defaults_true() -> None:
    """MeshTerm connects when it starts, if the config does not say otherwise."""
    assert Settings().connect_on_start is True


def test_connect_on_start_loads_from_toml(tmp_path: Path) -> None:
    """The value that tells the session to open the radio link at start loads from the config."""
    config = tmp_path / "config.toml"
    config.write_text("connect_on_start = false\n", encoding="utf-8")
    assert Settings.load(config).connect_on_start is False


def test_tcp_profile_inferred_and_loaded(tmp_path: Path) -> None:
    """A profile with a ``host`` loads as a TCP profile and gives its host:port endpoint."""
    config = tmp_path / "config.toml"
    config.write_text(
        '[profiles.wifi]\nhost = "192.168.1.50"\ntcp_port = 6000\n',
        encoding="utf-8",
    )
    profile = Settings.load(config).profiles["wifi"]
    assert profile.is_tcp and profile.transport == "tcp"
    assert profile.host == "192.168.1.50" and profile.tcp_port == 6000
    assert profile.tcp_endpoint == "192.168.1.50:6000"


def test_tcp_profile_defaults_port(tmp_path: Path) -> None:
    """A TCP profile that has only a host gets the default port in its endpoint."""
    config = tmp_path / "config.toml"
    config.write_text('[profiles.wifi]\nhost = "meshcore.local"\n', encoding="utf-8")
    profile = Settings.load(config).profiles["wifi"]
    assert profile.is_tcp and profile.tcp_endpoint == "meshcore.local:5000"


def test_config_dir_defaults_to_the_home_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    """If no override is set, the config and the data are in ``.meshterm`` in the home directory."""
    monkeypatch.delenv(CONFIG_DIR_ENV, raising=False)
    assert default_config_dir() == Path.home() / ".meshterm"


def test_config_dir_follows_the_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """``$MESHTERM_HOME`` moves the whole directory, so a build can run beside a real one.

    Thus a downloaded binary does not open the same database as the checkout that it was
    built from. The history is the most valuable part of an install. Before this override,
    a second copy could not use another directory.
    """
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "elsewhere"))
    assert default_config_dir() == tmp_path / "elsewhere"


def test_config_dir_ignores_an_empty_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty or whitespace value uses the default directory. It does not resolve to nowhere.

    A shell often exports the variable with an empty value. If MeshTerm used "" to mean "put
    the data in the current directory", the history of a user would be in many directories.
    """
    monkeypatch.setenv(CONFIG_DIR_ENV, "   ")
    assert default_config_dir() == Path.home() / ".meshterm"


def test_db_path_opens_out_a_home_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``db_path = "~/..."`` goes to the home directory, and not to a directory named ``~``.

    A TOML file holds text, so nothing opens the ``~`` out before MeshTerm reads it. MeshTerm
    made a directory of that name and put the database in it. The person then removed their
    own home directory with the command that they believed cleared that folder.
    """
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "home"))
    # Both names, because ``expanduser`` reads ``$HOME`` on Unix and ``%USERPROFILE%`` on
    # Windows. ``Path.home`` is not the one to patch: it is not what ``expanduser`` calls.
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "person"))
    config = tmp_path / "config.toml"
    config.write_text('db_path = "~/.meshterm/meshterm.db"\n', encoding="utf-8")
    assert Settings.load(config).db_path == tmp_path / "person" / ".meshterm" / "meshterm.db"


def test_db_path_relative_to_the_config_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A relative ``db_path`` is read against the config directory, not the working directory.

    The config file says where this machine keeps its history. That answer must not change
    with the folder that MeshTerm starts in, or one install writes a database under each
    folder it was started from, and each one holds a different history.
    """
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "home"))
    config = tmp_path / "config.toml"
    config.write_text('db_path = "history/meshterm.db"\n', encoding="utf-8")
    assert Settings.load(config).db_path == tmp_path / "home" / "history" / "meshterm.db"


def test_db_path_keeps_an_absolute_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An absolute ``db_path`` is used as it is written."""
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "home"))
    wanted = tmp_path / "elsewhere" / "meshterm.db"
    config = tmp_path / "config.toml"
    config.write_text(f'db_path = "{wanted.as_posix()}"\n', encoding="utf-8")
    assert Settings.load(config).db_path == wanted


def test_configured_path_answers_an_absolute_path(tmp_path: Path) -> None:
    """The helper gives back an absolute path without reading it against the base."""
    wanted = tmp_path / "db" / "meshterm.db"
    assert configured_path(str(wanted), tmp_path / "other") == wanted


def test_a_named_config_directory_wins_over_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A caller that names the directory itself gets it, whatever ``$MESHTERM_HOME`` says.

    A session of :mod:`meshterm.api` takes the directory as an argument. A program must not
    have to change the environment of its own process to say where its data is.
    """
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "from-the-environment"))
    named = tmp_path / "named"
    named.mkdir()
    (named / "config.toml").write_text("connect_on_start = false\n", encoding="utf-8")

    settings = Settings.load(config_dir=named)

    assert settings.config_dir == named
    assert settings.connect_on_start is False  # read from the config of that directory
    assert settings.db_path == named / DB_FILENAME


def test_the_simulator_gets_a_database_of_its_own(tmp_path: Path) -> None:
    """A ``--mock`` run that names no database stores next to the real history, not in it."""
    settings = Settings(config_dir=tmp_path)
    settings.place_database(mock=True)
    assert settings.db_path == tmp_path / MOCK_DB_FILENAME


def test_a_named_database_wins_over_the_simulator_database(tmp_path: Path) -> None:
    """To name a database is a deliberate claim, so it wins, also for the simulator."""
    settings = Settings(config_dir=tmp_path)
    settings.place_database(db_path=tmp_path / "mine.db", mock=True)
    assert settings.db_path == tmp_path / "mine.db"


def test_a_real_run_keeps_the_database_that_the_config_gave(tmp_path: Path) -> None:
    """With no named file and no simulator, the database stays where the settings put it."""
    settings = Settings(config_dir=tmp_path, db_path=tmp_path / "from-config.db")
    settings.place_database()
    assert settings.db_path == tmp_path / "from-config.db"
