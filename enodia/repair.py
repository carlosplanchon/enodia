"""Put right what the preflight found wrong, asking before each thing.

The preflight shows the commands and runs none of them, since they change the
machine, and that is for whoever owns it to decide. `--fix` asks for the decision,
one thing at a time and with its commands in view, and runs what gets a yes exactly
as it was shown. Before one outing there were twenty-three minutes between the first
preflight and the one that said to go, over two things, the lid and the headset, with
their commands looked up and pasted by hand.

What it offers is what the steps say of themselves (`Step.fixes`). None of it
installs anything or puts anybody in a group, and all of it is gone when the laptop
restarts, but for a clock that is kept right and a radio that is left on. The
password that sudo asks for goes from the terminal to sudo, and nothing here sees it.

Then every check is made again, because a command that ended well is not the same as
a laptop that is ready.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Sequence

from enodia.preflight import (
    FAIL,
    OK,
    WARN,
    Check,
    Step,
    check_lines,
    for_fix,
    format_preflight,
    next_steps,
    step_lines,
    verdict,
)

# A card is some seconds coming back when its daemon starts again, and a clock some
# seconds being set. Past this it is not late, it did not work.
PATIENCE_S = 20.0
PAUSE_S = 2.0
WORSE = (OK, WARN, FAIL)


def put_right(
    checks: Sequence[Check],
    look: Callable[[], list[Check]],
    ask: Callable[[str], str],
    color: bool = False,
) -> list[Check]:
    """Print the checks, offer to put right what can be, and give them as they are at the end.

    `look` makes every check again. It is not called when nothing was run, since then
    nothing has changed.
    """
    print("\n".join(check_lines(checks, color)))
    steps = next_steps(checks)
    offered = for_fix(steps)
    tried, done = False, []
    for place, step in enumerate(offered, 1):
        print("\n" + "\n".join(step_lines(place, step, color)), flush=True)
        if agreed(ask):
            tried = True
            if carry_out(step):
                done.append(step)
    if tried:
        print("\nChecking everything again, which may take some seconds.\n", flush=True)
        now = look_again(checks, done, look)
        print(format_preflight(now, color))
        return now
    left = [step for step in steps if step not in offered]
    if left:
        print("\nFor you to do:")
    for place, step in enumerate(left, 1):
        print("\n".join(step_lines(place, step, color)))
    print("\n" + verdict(checks, color))
    return list(checks)


def agreed(ask: Callable[[str], str]) -> bool:
    """Whether a step may be run. Only a yes is one: Enter is a no, and so is no answer at all."""
    try:
        return ask("     Do it? [y/N] ").strip().casefold() in ("y", "yes")
    except EOFError:
        print()
        return False


def carry_out(step: Step) -> bool:
    """Run a step's commands in their order, up to one that fails, and say how it went."""
    for line in step.run:
        status = run_line(line)
        if status:
            print(f"     This ended with status {status}, and nothing after it was run: {line}")
            return False
    print("     Done.")
    return True


def run_line(line: str) -> int:
    """Run one command by the shell it is written for, on this terminal, and give its status.

    Without its output, which is only what `tee` repeats of what it wrote. What goes wrong is
    said elsewhere and is seen, and so is sudo asking for the password.
    """
    return subprocess.run(["sh", "-c", line], stdout=subprocess.DEVNULL, check=False).returncode


def look_again(
    before: Sequence[Check], done: Sequence[Step], look: Callable[[], list[Check]]
) -> list[Check]:
    """Make every check again, and for a while if what was done does not show yet."""
    until = time.monotonic() + PATIENCE_S
    while not settled(before, now := look(), done) and time.monotonic() < until:
        time.sleep(PAUSE_S)
    return now


def settled(before: Sequence[Check], now: Sequence[Check], done: Sequence[Step]) -> bool:
    """Whether nothing asks for what was done already, and nothing is worse than it was.

    Except for a scan whose radio has just been switched on, that has to be good. It was no
    good with the radio off, and it is no better for as long as the card takes to be back.
    """
    was = {one.name: WORSE.index(one.status) for one in before}
    if any(one.name == "interfaces" and one.step in done for one in before):
        was["scan"] = WORSE.index(OK)
    return all(
        one.status == OK or (one.step not in done and WORSE.index(one.status) <= was[one.name])
        for one in now
    )
