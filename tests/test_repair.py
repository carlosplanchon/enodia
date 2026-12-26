"""What `--preflight --fix` asks, runs and leaves alone."""

from types import SimpleNamespace

import pytest

from enodia import repair
from enodia.preflight import FAIL, OK, WARN, Check, Step
from enodia.repair import put_right, run_line

BUTTON = Step("Let it be read:", ("give one", "give two"), "Until it restarts.", fixes=True)
CLOCK = Step("Set the clock:", ("set clock",), fixes=True)
DAEMON = Step("Start it again:", ("restart",), fixes=True, drops=True)
CHARGE = Step("Charge the battery.")
FOUND = [
    Check("scan", OK, "fine"),
    Check("channels", WARN, "every one", DAEMON),
    Check("button", WARN, "denied", BUTTON),
    Check("clock", WARN, "adrift", CLOCK),
    Check("battery", FAIL, "3%", CHARGE),
]


@pytest.fixture
def ran(monkeypatch):
    """The commands that were run, and the status of the ones that are to end badly."""
    ran = SimpleNamespace(lines=[], ends={})

    def run(line):
        ran.lines.append(line)
        return ran.ends.get(line, 0)

    monkeypatch.setattr(repair, "run_line", run)
    return ran


@pytest.fixture
def clock(monkeypatch):
    """A time that only passes when somebody waits, and how long each wait was."""
    waits = []
    monkeypatch.setattr(repair.time, "monotonic", lambda: sum(waits))
    monkeypatch.setattr(repair.time, "sleep", waits.append)
    return waits


def answering(*answers):
    """An `ask` that gives these answers in turn, and that nobody may ask once more."""
    left = list(answers)

    def ask(prompt):
        assert prompt == "     Do it? [y/N] "
        answer = left.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    ask.left = left
    return ask


def never():
    raise AssertionError("nothing was run, so there is nothing to check again")


def test_only_a_yes_is_a_yes(ran, capsys):
    ask = answering("", "n", EOFError())
    assert put_right(FOUND, never, ask) == FOUND
    assert ran.lines == [] and ask.left == []
    for typed, yes in (("y", True), (" YES ", True), ("yep", False), ("s", False)):
        assert repair.agreed(answering(typed)) is yes


def test_what_runs_is_what_was_shown_and_then_everything_is_checked_again(ran, clock, capsys):
    ready = [Check("button", OK, "read"), Check("clock", OK, "right")]
    assert put_right(FOUND, lambda: ready, answering("y", "n", "y")) == ready
    # The one that drops the connection comes last, since the clock may need it.
    assert ran.lines == ["give one", "give two", "restart"] and clock == []
    out = capsys.readouterr().out
    before, after = out.split("\nChecking everything again, which may take some seconds.\n\n")
    assert before.startswith("OK    scan        fine\nWARN  channels    every one\n")
    assert (
        "\n  1. Let it be read:\n       give one\n       give two\n     Until it restarts.\n"
        "     Done.\n\n  2. Set the clock:\n       set clock\n\n  3. Start it again:\n"
    ) in before
    # The verdict waits for the checks that count.
    assert "go" not in before and "Charge" not in before
    assert after == "OK    button      read\nOK    clock       right\n\nReady to go.\n"


def test_what_is_not_for_it_to_run_is_left_to_whoever_reads_it(ran, capsys):
    put_right(FOUND, never, answering("n", "n", "n"))
    assert capsys.readouterr().out.endswith(
        "\n\nFor you to do:\n  1. Charge the battery.\n\nDo not go: battery.\n"
    )
    # And with nothing to ask about it asks nothing.
    put_right(FOUND[:1], never, answering())
    assert capsys.readouterr().out == "OK    scan        fine\n\nReady to go.\n"


def test_a_step_stops_at_the_command_that_fails_and_the_next_step_is_still_asked_about(
    ran, clock, capsys
):
    ran.ends["give one"] = 1
    # It may have done a part of it, so everything is looked at again, and not waited for.
    put_right(FOUND, lambda: FOUND, answering("y", "n", "n"))
    assert ran.lines == ["give one"] and clock == []
    said = capsys.readouterr().out
    assert "     This ended with status 1, and nothing after it was run: give one\n" in said
    assert "Done." not in said


def test_over_ssh_the_way_in_is_not_offered_to_be_cut(ran, monkeypatch, capsys):
    monkeypatch.setenv("SSH_CONNECTION", "192.0.2.7 50000 192.0.2.8 22")
    put_right(FOUND, never, answering("n", "n"))
    assert "For you to do:\n  1. Charge the battery.\n  2. Start it again:" in (
        capsys.readouterr().out
    )


def seen_in_turn(*looks):
    """A `look` that finds each of these in turn, and the last one from then on."""
    left = list(looks)
    return lambda: left.pop(0) if left[1:] else left[0]


def test_what_was_done_is_given_some_seconds_to_show(ran, clock):
    gone = [Check("interfaces", FAIL, "no Wi-Fi interface found")]
    before = [Check("interfaces", OK, "wlan0"), Check("channels", WARN, "every one", DAEMON)]
    back = [Check("interfaces", OK, "wlan0"), Check("channels", OK, "the ones it is asked for")]
    look = seen_in_turn(gone, before, back)
    assert put_right(before, look, answering("y")) == back
    assert clock == [repair.PAUSE_S] * 2


@pytest.mark.parametrize("status", [WARN, FAIL])
def test_a_radio_switched_on_is_given_until_it_scans(ran, clock, status):
    # With the radio off the scan was no better, and so is that no reason to be content with it.
    switch = Step("Switch it on:", ("unblock",), fixes=True)
    off = [Check("interfaces", FAIL, "no radio on", switch), Check("scan", status, "nothing")]
    coming = [Check("interfaces", OK, "radio on"), Check("scan", status, "nothing")]
    back = [Check("interfaces", OK, "radio on"), Check("scan", OK, "12 networks")]
    assert put_right(off, seen_in_turn(coming, coming, back), answering("y")) == back
    assert clock == [repair.PAUSE_S] * 2


def test_a_scan_that_was_no_good_for_a_reason_of_its_own_is_not_waited_for(ran, clock):
    quiet = Check("scan", WARN, "found no networks")
    assert put_right(
        [quiet, Check("clock", WARN, "adrift", CLOCK)],
        lambda: [quiet, Check("clock", OK, "right")],
        answering("y"),
    )
    assert clock == []


def test_what_did_not_work_is_not_waited_for_for_ever(ran, clock):
    adrift = [Check("clock", WARN, "adrift", CLOCK), Check("voice", WARN, "off")]
    assert put_right(adrift, lambda: adrift, answering("y")) == adrift
    assert repair.PATIENCE_S <= sum(clock) < repair.PATIENCE_S + repair.PAUSE_S


def test_a_command_is_for_the_shell_and_only_what_goes_wrong_is_seen(capfd):
    assert run_line("printf 'as tee repeats it\\n' | cat; echo wrong >&2") == 0
    assert run_line("true | sh -c 'exit 3'") == 3
    assert capfd.readouterr() == ("", "wrong\n")
