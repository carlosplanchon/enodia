"""Tests for keeping the laptop awake. A script stands in for systemd, so nothing is asked of it."""

import os
import subprocess
import sys
import time

import pytest

from enodia import awake
from enodia.awake import desktop_may_suspend, kept_awake

# Says yes, as the real one does, by running what it is given. And writes down how it was
# asked, who it is, and that what it ran has ended.
YES = 'echo "$@" > asked; echo $$ > holder; cat; echo done > ended'
NO = 'echo "Failed to inhibit: Access denied" >&2; exit 1'


@pytest.fixture
def systemd(tmp_path, monkeypatch):
    """Have one of systemd's commands do what a test says, wherever the real one may be."""

    def does(script, command="systemd-inhibit", shell="/bin/sh"):
        programs = tmp_path / "bin"
        programs.mkdir(exist_ok=True)
        (programs / command).write_text(f"#!{shell}\ncd {tmp_path}\n{script}\n")
        (programs / command).chmod(0o755)
        monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
        return tmp_path

    return does


def came(path, within=10.0):
    """Whether a file turns up in a while, which what a process leaves on ending does."""
    until = time.monotonic() + within
    while not path.exists() and time.monotonic() < until:
        time.sleep(0.01)
    return path.exists()


def test_the_laptop_is_kept_awake_until_the_block_is_left(systemd):
    where = systemd(YES)
    with kept_awake() as refused:
        assert refused is None
        # In a session of its own, where the Ctrl+C of the terminal does not reach it.
        holder = int((where / "holder").read_text())
        assert os.getsid(holder) == holder != os.getsid(0)
        assert not (where / "ended").exists()
    assert (where / "ended").exists()
    asked = (where / "asked").read_text()
    assert asked.startswith("--what=handle-lid-switch:sleep --who=Enodia --why=")
    assert asked.endswith(" --mode=block cat\n")


def test_a_ctrl_c_lets_go_of_it(systemd):
    where = systemd(YES)
    with pytest.raises(KeyboardInterrupt), kept_awake():
        raise KeyboardInterrupt
    assert came(where / "ended")


def test_it_goes_with_an_enodia_that_is_killed(systemd):
    # Which closes nothing and runs no `finally`. A laptop that then stayed awake in its
    # bag would do it until the battery ran out.
    where = systemd(YES)
    walk = "import time\nfrom enodia.awake import kept_awake\n"
    walk += "with kept_awake() as refused:\n    print(refused, flush=True)\n    time.sleep(60)"
    with subprocess.Popen([sys.executable, "-c", walk], stdout=subprocess.PIPE, text=True) as going:
        assert going.stdout.readline() == "None\n"
        assert not (where / "ended").exists()
        going.kill()
    assert came(where / "ended")


@pytest.mark.parametrize(
    ("script", "why"),
    [
        (NO, "Access denied"),
        # What it says to somebody who came in over SSH, but for the part about programs.
        (
            (
                'echo "Failed to inhibit: Access denied as the requested operation requires '
                "interactive authentication. However, interactive authentication has not been "
                'enabled by the calling program." >&2; exit 1'
            ),
            "Access denied as the requested operation requires interactive authentication",
        ),
        ("exit 1", "systemd-inhibit ended and did not say why"),
        # What it says is one line of the preflight, however many it says it in.
        ("echo one >&2; echo two >&2; exit 1", "one two"),
    ],
)
def test_a_no_comes_with_what_systemd_said(systemd, script, why):
    systemd(script)
    with kept_awake() as refused:
        assert refused == why


def test_with_no_systemd_there_is_nobody_to_ask(systemd, monkeypatch, tmp_path):
    systemd(YES, shell=tmp_path / "no-such-shell")
    with kept_awake() as refused:
        assert "No such file" in refused
    monkeypatch.setenv("PATH", str(tmp_path))
    with kept_awake() as refused:
        assert refused == "no systemd-inhibit to ask it with"
    assert desktop_may_suspend()


def test_a_systemd_that_does_not_answer_is_not_waited_for(systemd, monkeypatch):
    monkeypatch.setattr(awake, "ANSWER_S", 0.2)
    for command in ("systemd-inhibit", "busctl"):
        systemd("exec sleep 60", command)
    started = time.monotonic()
    with kept_awake() as refused:
        assert refused.startswith("no answer in")
        assert desktop_may_suspend()
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(
    ("script", "may"),
    [
        # A systemd from 257 on, and one before, which let the user who had the lock suspend.
        ("""echo 's "inhibited"'""", False),
        ("""echo 's "challenge"'""", False),
        ("""echo 's "yes"'""", True),
        ("exit 1", True),
    ],
)
def test_whether_a_desktop_can_suspend_is_what_logind_would_answer_it(systemd, script, may):
    systemd(script, "busctl")
    assert desktop_may_suspend() is may
