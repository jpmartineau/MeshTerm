#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Where the Cardputer Zero is, for the scripts that drive it over SSH.

The values come from `.dev.env` at the root of the repository, which is not in the
repository itself, and from any `DEV_*` variable already in the environment, which wins.
The keys are `DEV_CARDPUTER_HOST` (the name or the address to connect to),
`DEV_CARDPUTER_ADDRESS` (the address, for a network where the name does not resolve),
`DEV_CARDPUTER_USER` (the login), and `DEV_CARDPUTER_SSH_KEY` (the private key).

Each script keeps its own options. An option on the command line wins over all of this.
"""

from __future__ import annotations

import os
from pathlib import Path

#: The root of the repository, two folders above this one.
REPO = Path(__file__).resolve().parents[2]


def load_env() -> dict[str, str]:
    """`.dev.env`'s values, with any `DEV_*` variable in the environment on top."""
    env: dict[str, str] = {}
    path = REPO / ".dev.env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip("'\"")
    env.update({k: v for k, v in os.environ.items() if k.startswith("DEV_")})
    return env


def target(env: dict[str, str] | None = None) -> str | None:
    """The `user@host` for ssh, or `None` where the environment names no Cardputer.

    The host is `DEV_CARDPUTER_HOST`, and `DEV_CARDPUTER_ADDRESS` where there is no host.
    Both keys must have a login beside them, because ssh would otherwise try the name of
    the user on this computer, which is not the name on the device.
    """
    env = load_env() if env is None else env
    host = env.get("DEV_CARDPUTER_HOST") or env.get("DEV_CARDPUTER_ADDRESS")
    user = env.get("DEV_CARDPUTER_USER")
    return f"{user}@{host}" if host and user else None


def identity(env: dict[str, str] | None = None) -> str | None:
    """The path of the private key for ssh, or `None` where the key is not on this disk."""
    env = load_env() if env is None else env
    key = env.get("DEV_CARDPUTER_SSH_KEY")
    if not key:
        return None
    path = os.path.expanduser(key)
    return path if Path(path).exists() else None
