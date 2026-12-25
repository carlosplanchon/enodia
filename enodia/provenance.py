"""Record the software and radio at acquisition time, once per run.

A log can change hands before anyone builds a dataset. Asking the machine
that packages it which card heard a network would describe the wrong machine.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
from collections.abc import Sequence
from contextlib import suppress
from importlib import metadata
from pathlib import Path
from typing import Any

from enodia import __version__

ROOT = Path(__file__).resolve().parents[1]
NET = Path("/sys/class/net")


def _revision() -> tuple[str | None, bool | None]:
    """The checkout containing this code, never the current working directory."""
    if not (ROOT / ".git").exists() or not (ROOT / "pyproject.toml").is_file():
        return None, None

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "--no-optional-locks", *args],
            cwd=ROOT,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            stderr=subprocess.DEVNULL,
            timeout=1,
            text=True,
            errors="replace",
        ).strip()

    commit = None
    with suppress(OSError, subprocess.SubprocessError):
        head = git("rev-parse", "--verify", "HEAD")
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
            commit = head
            changed = git("status", "--porcelain", "--", "enodia", "pyproject.toml")
            return commit, bool(changed)
    return commit, None


def software() -> dict[str, Any]:
    """A wheel can give a version without being a Git checkout."""
    commit, dirty = _revision()
    try:
        ifpeek = metadata.version("ifpeek")
    except metadata.PackageNotFoundError:
        ifpeek = None
    return {
        "enodia_version": __version__,
        "git_commit": commit,
        "git_dirty": dirty,
        "ifpeek_version": ifpeek,
    }


def _cards(interfaces: Sequence[str] | None) -> list[str]:
    """Driver and PCI or USB product IDs, with no MAC, serial or interface name."""
    result = []
    with suppress(OSError):
        for interface in sorted(NET.iterdir()):
            if interfaces and interface.name not in interfaces:
                continue
            if not (interface / "wireless").exists() and not (interface / "phy80211").exists():
                continue
            device = interface / "device"
            parts = []
            with suppress(OSError):
                parts.append((device / "driver").readlink().name)
            for base, vendor, product in (
                (device, "vendor", "device"),
                (device / "..", "idVendor", "idProduct"),
            ):
                with suppress(OSError, UnicodeError):
                    ids = [(base / part).read_text("ascii").strip() for part in (vendor, product)]
                    parts.append(":".join(item.removeprefix("0x") for item in ids))
                    break
            if parts:
                result.append(" ".join(parts))
    return result


def capture_settings(
    interfaces: Sequence[str] | None, sweep: str, interval: float | None, fresh: bool
) -> dict[str, Any]:
    """What was requested. The frequencies actually swept remain on each scan."""
    system = platform.system()
    with suppress(OSError, UnicodeError):
        system = platform.freedesktop_os_release().get("PRETTY_NAME", system)
    return {
        **software(),
        "os": system,
        "kernel": platform.release(),
        "wifi_cards": _cards(interfaces) or None,
        "sweep": sweep,
        "requested_interval_s": interval,
        "fresh": fresh,
    }
