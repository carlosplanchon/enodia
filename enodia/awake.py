"""Keep the laptop awake for as long as Enodia runs, with its lid shut too.

Closing the lid suspends most laptops, and this one is walked about with its lid
closed. What stopped it used to be a line in logind's configuration: root's to
write, there in every bag from then on or gone at the next restart, and one more
thing to see to before going out. But systemd has a way for a program to ask for
it, an inhibitor lock, which whoever is at the laptop may take with no password,
which changes nothing on it, and which is over when the program is.

It is asked for in two parts. `handle-lid-switch` has logind do nothing about the
lid, whatever it was told to do. `sleep` has it refuse a suspend that somebody
else asks for, as a desktop environment does that sees to the lid by itself, or
that suspends a laptop nobody has touched for a while. Before systemd 257 that
second part did not count against the user who had taken the lock, which is the
desktop's own, and `desktop_may_suspend` is how to know.
"""

from __future__ import annotations

import select
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager, suppress

LOCK = "systemd-inhibit"
# Who has the lock and what for is what `systemd-inhibit --list` says of it, and what a
# desktop environment shows to whoever asks it for a suspend meanwhile.
ASKED = (
    "--what=handle-lid-switch:sleep",
    "--who=Enodia",
    "--why=A walk is going on",
    "--mode=block",
)
CAN_SUSPEND = (
    "busctl",
    "call",
    "org.freedesktop.login1",
    "/org/freedesktop/login1",
    "org.freedesktop.login1.Manager",
    "CanSuspend",
)
ANSWER_S = 10.0  # it takes a few hundredths of one, so past this nobody is going to answer


@contextmanager
def kept_awake() -> Iterator[str | None]:
    """The laptop awake until the block is left: None inside it, or why systemd said no.

    The lock is a `systemd-inhibit`'s that runs `cat`, which ends when there is nobody
    left at the other end of its pipe. So it goes when the block is left, and also when
    Enodia is killed and has no time to let go of anything. And `systemd-inhibit` runs
    nothing until it has the lock, so a line that comes back through `cat` is how to
    know that it does.

    In a session of its own, because the Ctrl+C that ends a walk goes to everything the
    terminal is running, and the lock is to last until Enodia is done.
    """
    command = shutil.which(LOCK)
    if command is None:
        yield f"no {LOCK} to ask it with"
        return
    try:
        holder = subprocess.Popen(
            [command, *ASKED, "cat"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            start_new_session=True,
        )
    except OSError as exc:
        yield str(exc)
        return
    with holder:
        yield _refusal(holder)


def _refusal(holder: subprocess.Popen[bytes]) -> str | None:
    """Wait for the lock to be held: None once it is, or what was said instead."""
    assert holder.stdin is not None and holder.stdout is not None and holder.stderr is not None
    with suppress(BrokenPipeError):  # it has been told no already, and is gone
        holder.stdin.write(b"\n")
    if not select.select([holder.stdout], [], [], ANSWER_S)[0]:
        holder.kill()
        return f"no answer in {ANSWER_S:.0f} seconds"
    if holder.stdout.read(1):
        return None
    said = " ".join(holder.stderr.read().decode(errors="replace").split())
    # Its first sentence. To somebody over SSH it adds one about programs, which is no help.
    reason = said.removeprefix("Failed to inhibit: ").partition(". ")[0].rstrip(".")
    return reason or f"{LOCK} ended and did not say why"


def desktop_may_suspend() -> bool:
    """Whether what this user runs, the desktop included, can suspend the laptop all the same.

    To be asked while the lock is held, since it is logind's answer to anybody who would.
    With no answer it is taken that it can, which is a warning about nothing at the worst.
    """
    try:
        asked = subprocess.run(
            CAN_SUSPEND, capture_output=True, text=True, timeout=ANSWER_S, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return asked.returncode != 0 or '"yes"' in asked.stdout
