"""Tests for the guided menu: the screens, the keys, and what it refuses to claim."""

import builtins
import io
import json
import os
import sys
from dataclasses import replace
from datetime import timedelta, timezone
from pathlib import Path

import pytest
import test_same
from conftest import as_root
from test_crossings import ALONG, EAST, NORTH, TOWN, WEST
from test_geotag import at, gps, jsonl, route, walk_records

from enodia import assistant, cli, preflight, repair
from enodia.assistant import (
    Outing,
    count,
    files_of,
    map_tokens,
    notebook_candidates,
    notebooks_for,
    outing_summaries,
    run_assistant,
    with_flags,
)
from enodia.fingerprint import read_map, write_map
from enodia.preflight import NO_GPS, Check, Step
from enodia.sources import FileRead, Source, source_to_json
from enodia.streets import Street, StreetMap, write_streets

TZ = timezone(timedelta(hours=-3))
READY = [Check("interfaces", "OK", "wlan0 (radio on)"), Check("battery", "OK", "84%, discharging")]


def scripted(*keys):
    """An `ask` that reads from a script and ends the way a terminal does.

    Running out raises EOFError, which is what `input` does at the end of stdin,
    so a test that forgets to quit ends instead of spinning forever.
    """
    answers = iter(keys)

    def ask(prompt):
        try:
            return next(answers)
        except StopIteration:
            raise EOFError from None

    return ask


def walked(tmp_path, token="8d91f3ac", marks=2, notebook=True, scans=4):
    """A directory with one outing's log in it, and a notebook beside it."""
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    rows = [
        json.dumps(
            {
                "time": f"2026-09-17T17:{45 + minute}:00-03:00",
                "event": "scan",
                "cycle": minute,
                "outing": token,
                "networks": [
                    {
                        "ssid": f"Casa {minute}",
                        "bssid": f"aa:bb:cc:dd:ee:0{minute}",
                        "signal_dbm": -50 - minute,
                    }
                ],
            }
        )
        for minute in range(scans)
    ]
    rows += [
        json.dumps(
            {
                "time": f"2026-09-17T17:{46 + number}:30-03:00",
                "event": "mark",
                "number": number + 1,
                "outing": token,
            }
        )
        for number in range(marks)
    ]
    (logs / f"2026-09-17T17-45-0{len(token) % 10}.jsonl").write_text("\n".join(rows) + "\n")
    if notebook:
        (logs / "libreta.txt").write_text(
            "17:45:00 Agraciada y Freire\n17:48:00 Agraciada y Solari\n"
        )
    return logs


def records(token="new22222", marks=2, scans=3):
    """One walk's worth of records, as a log holds them."""
    rows = [
        json.dumps(
            {
                "time": f"2026-09-18T11:{minute:02d}:00-03:00",
                "event": "scan",
                "cycle": minute,
                "outing": token,
                "networks": [
                    {"ssid": "Casa", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -50 - minute}
                ],
            }
        )
        for minute in range(scans)
    ]
    rows += [
        json.dumps(
            {
                "time": f"2026-09-18T11:{30 + number}:00-03:00",
                "event": "mark",
                "number": number + 1,
                "outing": token,
            }
        )
        for number in range(marks)
    ]
    return "\n".join(rows) + "\n"


def walks_into_the_log(monkeypatch, token="new22222", marks=2):
    """A walk that writes what a walk writes, into the path it was handed."""

    def fake(args, log=None):
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(records(token, marks))
        print("(walked)")
        return 0

    monkeypatch.setattr(cli, "run_walk", fake)


def started(tmp_path, *keys, extra=(), machine=None, monkeypatch=None, say=None):
    """Run the assistant over a temporary directory, with those keys typed."""
    if monkeypatch is not None:
        monkeypatch.setattr(assistant, "machine_checks", lambda args: machine or READY)
    args = cli.build_parser().parse_args(
        [
            "--assistant",
            "--voice",
            "none",
            "--button",
            "off",
            "--dir",
            str(tmp_path / "logs"),
            "--map",
            str(tmp_path / "mapa.jsonl"),
            *extra,
        ]
    )
    return run_assistant(args, ask=scripted(*keys), say=say or print, isatty=lambda: True)


# --- getting in and out --------------------------------------------------------


def test_the_assistant_refuses_a_pipe_because_it_has_nothing_to_ask_on(capsys, tmp_path):
    # Reading the pipe anyway would make the menu's numbering an interface
    # nobody could ever change, and answering EOF with a clean exit 0 would make
    # a cron job that did nothing look exactly like one that worked.
    args = cli.build_parser().parse_args(["--assistant"])
    assert run_assistant(args, ask=scripted(), isatty=lambda: False) == 2
    out = capsys.readouterr().out
    assert "no terminal here to ask on" in out and "enodia --help" in out


def test_a_byte_that_is_no_text_typed_at_the_menu_ends_no_assistant(capsys, tmp_path, monkeypatch):
    # The standard input of a Python before 3.15 refuses to read a byte that is no
    # UTF-8, and one typed at the menu ended the assistant in a traceback. A terminal
    # that is not UTF-8 sends one for every letter with an accent. So it is the real
    # `input` that asks here, of a stream that refuses as that one does.
    class Typed(io.TextIOWrapper):
        def isatty(self):
            return True

    typed = Typed(io.BytesIO(b"\xf1\nq\n"), encoding="utf-8", errors="strict")
    monkeypatch.setattr(sys, "stdin", typed)
    monkeypatch.setattr(assistant, "input", builtins.input, raising=False)
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    where = ["--dir", str(tmp_path / "logs"), "--map", str(tmp_path / "mapa.jsonl")]
    assert cli.main(["--assistant", "--voice", "none", "--button", "off", *where]) == 0
    # Read as the half of a pair that a word of the command line is, and said back so.
    assert "'\\udcf1' is not one of these." in capsys.readouterr().out


def test_quitting_the_main_menu_leaves_with_nothing_done(capsys, tmp_path, monkeypatch):
    assert started(tmp_path, "q", monkeypatch=monkeypatch) == 0
    assert "ENODIA" in capsys.readouterr().out


def test_running_out_of_answers_ends_it_the_way_ctrl_d_does(capsys, tmp_path, monkeypatch):
    # Ctrl+D, or the input running out. Nothing more will be typed, so looping
    # on it would spin forever.
    assert started(tmp_path, monkeypatch=monkeypatch) == 0


def test_ctrl_c_at_a_prompt_returns_to_the_menu_and_does_not_end_the_program(
    capsys, tmp_path, monkeypatch
):
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    interrupted = {"once": False}

    def ask(prompt):
        if not interrupted["once"]:
            interrupted["once"] = True
            raise KeyboardInterrupt
        return "q"

    args = cli.build_parser().parse_args(
        ["--assistant", "--voice", "none", "--button", "off", "--dir", str(tmp_path / "logs")]
    )
    assert run_assistant(args, ask=ask, isatty=lambda: True) == 0
    assert capsys.readouterr().out.count("ENODIA") == 2  # drawn again


def test_an_unknown_key_asks_again_instead_of_guessing(capsys, tmp_path, monkeypatch):
    # Guessing is the one thing the rest of Enodia refuses to do, and a menu
    # that took the nearest key would be the same mistake with a keyboard.
    monkeypatch.setattr(assistant, "suggestion", lambda session: None)
    assert started(tmp_path, "zzz", "", "q", monkeypatch=monkeypatch) == 0
    out = capsys.readouterr().out
    assert "'zzz' is not one of these." in out
    assert "Nothing chosen." in out  # and Enter with nothing suggested chooses nothing either


# --- what it can say about an outing -------------------------------------------


def test_an_outing_is_described_by_what_its_log_actually_holds(tmp_path):
    logs = walked(tmp_path)
    (one,) = outing_summaries(sorted(logs.glob("*.jsonl")), set())
    assert one.token == "8d91f3ac" and one.scans == 4 and one.marks == 2
    assert "4 scans" in one.describe() and "2 marks" in one.describe()
    assert "on the map" not in one.describe()

    (also,) = outing_summaries(sorted(logs.glob("*.jsonl")), {"8d91f3ac"})
    assert also.on_map and "on the map" in also.describe()


@as_root
def test_a_log_that_cannot_be_read_is_listed_as_unreadable_and_not_skipped(tmp_path):
    # A file that is there and silent is worth seeing on the list. Dropping it
    # would be the menu deciding on its own that it is not yours.
    logs = walked(tmp_path)
    broken = logs / "roto.jsonl"
    broken.write_text("{}\n")
    broken.chmod(0o000)
    try:
        found = outing_summaries(sorted(logs.glob("*.jsonl")), set())
    finally:
        broken.chmod(0o600)
    assert any(one.unreadable and "cannot be read" in one.describe() for one in found)


def test_an_outing_with_no_time_in_it_says_so_rather_than_inventing_one(tmp_path):
    one = Outing(Path("x.jsonl"), "", None, None, 0, 0, False)
    assert "no time in it" in one.describe()
    assert one.name == "x"  # with no token, the file's name


@as_root
def test_the_map_is_read_by_the_token_after_the_slash_and_never_by_reconciling(tmp_path):
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_text(
        json.dumps(
            {
                "from": "Alfa",
                "to": "Bravo",
                "fraction": 0.5,
                "outing": "2026-09-17T17:45:00-03:00/8d91f3ac",
                "networks": [],
            }
        )
        + "\n"
    )
    assert map_tokens(mapa) == {"8d91f3ac"}
    assert map_tokens(tmp_path / "no-esta.jsonl") == set()

    # A map that is there and shut is not a map with nothing in it, and every
    # rule that asks whether an outing is on it has to be told the difference.
    unreadable = tmp_path / "cerrado.jsonl"
    unreadable.write_text("{}\n")
    unreadable.chmod(0o000)
    try:
        assert map_tokens(unreadable) is None
    finally:
        unreadable.chmod(0o600)


def test_the_outings_screen_never_says_whether_an_outing_was_reconciled(
    capsys, tmp_path, monkeypatch
):
    # Nothing in Enodia records it. The honest neighbour is whether the outing
    # is on the map, and that is what the screen shows.
    walked(tmp_path)
    started(tmp_path, "7", "", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "is not written down anywhere" in out
    assert "reconciled" not in out.replace("has been reconciled is not written down", "")


# --- the notebook --------------------------------------------------------------


def test_a_notebook_is_offered_and_never_assumed(tmp_path):
    logs = walked(tmp_path)
    found = notebook_candidates(logs, tmp_path)
    assert [path.name for path, _ in found] == ["libreta.txt"]
    assert found[0][1] == 2  # two crossings

    # A text file that is not a notebook is not offered, and the log never is.
    (logs / "vacio.txt").write_text("\n\n# solo comentarios\n")
    assert [path.name for path, _ in notebook_candidates(logs, tmp_path)] == ["libreta.txt"]


def test_a_pipe_near_a_log_is_not_opened_to_see_what_it_is(tmp_path, no_pipe_is_opened):
    # The menu is drawn from what there is in two folders, and it waited for ever at a pipe.
    logs = walked(tmp_path)
    streets = tmp_path / "calles.jsonl"
    streets.write_text('{"road": "Rivera", "line": [[-34.9, -56.1], [-34.9, -56.2]]}\n')
    for folder in (logs, tmp_path):
        for name in ("tubo.txt", "tubo.jsonl"):
            os.mkfifo(folder / name)
    assert [path.name for path, _ in notebook_candidates(logs, tmp_path)] == ["libreta.txt"]
    assert files_of("streets", logs, tmp_path) == [streets]


@as_root
def test_both_of_the_logs_of_a_walk_are_on_the_map(tmp_path):
    # Two laptops went along, and the map has them for one walk. Neither is to be offered again.
    mapa = tmp_path / "mapa.jsonl"
    corners = test_same.ALONG
    write_map(mapa, [*test_same.walk(corners), *test_same.walk(corners, **test_same.LAPTOP)])
    assert len({one.outing for one in read_map(mapa)}) == 1
    assert map_tokens(mapa) == {"aaaa", "zzzz"}


def test_a_directory_that_cannot_be_read_holds_no_notebooks(tmp_path):
    logs = walked(tmp_path)
    shut = tmp_path / "cerrado"
    shut.mkdir()
    shut.chmod(0o000)
    try:
        assert [path.name for path, _ in notebook_candidates(logs, shut)] == ["libreta.txt"]
    finally:
        shut.chmod(0o700)


def test_a_file_that_cannot_be_read_as_a_notebook_is_passed_over(tmp_path, monkeypatch):
    logs = walked(tmp_path)

    def refuse(path):
        raise ValueError("no es texto")

    monkeypatch.setattr(assistant, "read_crossings", refuse)
    assert notebook_candidates(logs, tmp_path) == []


# --- the flags a screen builds -------------------------------------------------


def test_the_assistant_keeps_the_flags_it_was_started_with():
    args = cli.build_parser().parse_args(["--assistant", "-i", "wlan0", "--voice", "espeak"])
    built = with_flags(args, reconcile=["a", "b"])
    assert built.interface == ["wlan0"] and built.voice == "espeak"
    assert built.reconcile == ["a", "b"]


def test_an_override_the_parser_does_not_define_is_refused_rather_than_added():
    # Python will hang an attribute nobody reads on a namespace, and `ty` cannot
    # see through the keywords, so a typo would be a screen that silently does
    # the default thing forever.
    args = cli.build_parser().parse_args(["--assistant"])
    with pytest.raises(KeyError, match="not a flag the parser defines: recncile"):
        with_flags(args, recncile=["a", "b"])


def test_one_mark_is_not_one_marks():
    assert count(1, "mark") == "1 mark"
    assert count(4, "mark") == "4 marks"
    assert count(2, "crossing") == "2 crossings"


# --- the screens ---------------------------------------------------------------


def taken(monkeypatch, name):
    """Stand a runner in, and record the arguments the screen built for it."""
    seen = []

    def fake(args, *rest):
        seen.append(args)
        print(f"({name} ran)")
        return 0

    monkeypatch.setattr(cli, name, fake)
    return seen


def test_reconciling_from_the_menu_runs_the_same_function_as_the_flag(
    capsys, tmp_path, monkeypatch
):
    # One implementation of each command, and the menu is a way of filling it
    # in. A second code path here would go out of step with the flag's.
    logs = walked(tmp_path)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "1", "1", "", "m", "q", monkeypatch=monkeypatch)
    (built,) = seen
    assert built.reconcile == [
        str(next(logs.glob("*.jsonl"))),
        str(logs / "libreta.txt"),
    ]
    assert built.scans is False and built.check_pace is False


def test_each_reconcile_choice_asks_for_a_different_report(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "1", "1", "1", "2", "3", "5", "m", "q", monkeypatch=monkeypatch)
    assert [one.scans for one in seen] == [True, False, False, False]
    assert [one.check_pace for one in seen] == [False, True, False, False]
    assert [one.check_passes for one in seen] == [False, False, True, False]
    assert [one.check_corners for one in seen] == [False, False, False, True]


def test_adding_to_the_map_turns_off_every_command_it_is_not(capsys, tmp_path, monkeypatch):
    # `run_map` asks about --map-add before --locate, so a locate that left
    # map_add standing would quietly add to the map instead.
    logs = walked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "4", "1", "1", "m", "q", monkeypatch=monkeypatch)
    (built,) = seen
    assert built.map_add == [str(next(logs.glob("*.jsonl"))), str(logs / "libreta.txt")]
    assert built.locate is None and built.check_map is False


def test_locating_scans_now_or_reads_a_walk_and_never_adds_to_the_map(
    capsys, tmp_path, monkeypatch
):
    logs = walked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "5", "", "1", "1", "2", "m", "q", monkeypatch=monkeypatch)
    assert [one.locate for one in seen] == ["", str(next(logs.glob("*.jsonl"))), ""]
    assert [one.watch for one in seen] == [False, False, True]  # "2" follows along
    assert all(one.map_add is None and one.check_map is False for one in seen)


def test_following_along_plans_its_scans_when_the_session_sweeps_the_busy_channels(
    capsys, tmp_path, monkeypatch
):
    # --sweep busy is the session's, so the walk plans with it, and following
    # along does too, at the same interval.
    walked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    busy = ("--sweep", "busy", "-t", "1")
    started(tmp_path, "5", "2", "m", "q", extra=busy, monkeypatch=monkeypatch)
    (built,) = seen
    assert built.watch is True and built.sweep == "busy" and built.interval == 1


def test_locating_from_a_file_of_several_walks_reads_the_one_you_picked(
    capsys, tmp_path, monkeypatch
):
    # The same picker the other commands use. "The last scan of that log" would
    # quietly mean the last walk in it rather than the one you meant.
    walk = two_walks_in_one_file(tmp_path)
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    seen = taken(monkeypatch, "run_map")
    args = cli.build_parser().parse_args(
        ["--assistant", "--voice", "none", "--button", "off", "--log", str(walk)]
    )
    run_assistant(args, ask=scripted("5", "1", "2", "m", "q"), isatty=lambda: True)
    assert seen[0].locate == str(walk) and seen[0].outing == "old11111"


def test_going_back_from_the_walk_picker_returns_to_the_locate_screen(
    capsys, tmp_path, monkeypatch
):
    walked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "5", "1", "b", "m", "q", monkeypatch=monkeypatch)
    assert seen == []


def test_locating_with_no_outings_to_pick_from_says_so(capsys, tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "5", "1", "b", "m", "q", monkeypatch=monkeypatch)
    assert seen == []
    assert "NO OUTINGS" in capsys.readouterr().out


def test_a_map_of_one_outing_is_told_to_walk_again_rather_than_measured(
    capsys, tmp_path, monkeypatch
):
    # The same argument the README makes: a map of one walk recognises that
    # walk. There is nothing to hold out, so there is nothing to measure.
    walked(tmp_path)
    (tmp_path / "mapa.jsonl").write_text(
        json.dumps(
            {
                "from": "Alfa",
                "to": "Bravo",
                "fraction": 0.5,
                "outing": "2026-09-17T17:45:00-03:00/8d91f3ac",
                "networks": [],
            }
        )
        + "\n"
    )
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "6", "", "q", monkeypatch=monkeypatch)
    assert seen == []
    out = capsys.readouterr().out
    assert "NOTHING TO MEASURE YET" in out and "again on another day" in out


def test_a_map_of_two_outings_is_measured(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    (tmp_path / "mapa.jsonl").write_text(
        "\n".join(
            json.dumps(
                {
                    "from": "Alfa",
                    "to": "Bravo",
                    "fraction": 0.5,
                    "outing": f"2026-09-1{day}T17:45:00-03:00/{token}",
                    "networks": [],
                }
            )
            for day, token in ((7, "8d91f3ac"), (8, "c41d77e2"))
        )
        + "\n"
    )
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "6", "", "q", monkeypatch=monkeypatch)
    assert len(seen) == 1 and seen[0].check_map is True


def test_the_preflight_screen_runs_all_eight_checks(capsys, tmp_path, monkeypatch):
    seen = taken(monkeypatch, "run_preflight_command")
    started(tmp_path, "8", "", "q", monkeypatch=monkeypatch)
    assert len(seen) == 1


def test_the_preflight_screen_puts_right_what_can_be_asking_here(capsys, tmp_path, monkeypatch):
    ran = []
    adrift = Check("clock", "WARN", "adrift", Step("Set it:", ("set clock",), fixes=True))
    right = Check("clock", "OK", "right")
    monkeypatch.setattr(cli, "run_preflight", lambda *a, **kw: [right] if ran else [adrift])
    monkeypatch.setattr(repair, "run_line", lambda line: ran.append(line) or 0)
    started(tmp_path, "8", "f", "y", "", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert ran == ["set clock"] and "OK    clock       right\n\nReady to go.\n" in out
    # Here it is one of the options, and not something else to type.
    assert "  f      Put right what can be from here" in out and "--fix" not in out


def test_picking_an_outing_where_there_are_none_says_so(capsys, tmp_path, monkeypatch):
    started(tmp_path, "3", "b", "q", monkeypatch=monkeypatch)
    assert "NO OUTINGS" in capsys.readouterr().out


def test_back_from_a_screen_returns_to_the_one_above(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "b", "q", monkeypatch=monkeypatch)
    assert seen == []
    assert capsys.readouterr().out.count("ENODIA") == 2


def test_a_notebook_path_can_always_be_typed_in(capsys, tmp_path, monkeypatch):
    logs = walked(tmp_path, notebook=False)
    mine = tmp_path / "mia.txt"
    mine.write_text("17:45:00 A y B\n17:48:00 C y D\n")
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "1", "p", str(mine), "", "m", "q", monkeypatch=monkeypatch)
    assert seen[0].reconcile == [str(next(logs.glob("*.jsonl"))), str(mine)]


def test_a_notebook_path_left_empty_asks_again(capsys, tmp_path, monkeypatch):
    walked(tmp_path, notebook=False)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "1", "p", "", "b", "q", monkeypatch=monkeypatch)
    assert seen == []


def test_going_back_from_the_notebook_screen_leaves_the_flow(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "1", "b", "q", monkeypatch=monkeypatch)
    assert seen == []


# --- walking from the menu, and what the walk leaves behind ---------------------


def test_a_walk_that_ends_offers_the_outing_it_just_recorded(capsys, tmp_path, monkeypatch):
    # The whole reason the walk runs under the menu: Ctrl+C ends the outing and
    # hands control back, with the log it just wrote already chosen.
    logs = walked(tmp_path)
    walks_into_the_log(monkeypatch)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "1", "", "1", "", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "OUTING COMPLETE" in out and "(walked)" in out
    assert "Write the 2 crossings down" in out
    assert seen[0].reconcile[1] == str(logs / "libreta.txt")
    assert seen[0].reconcile[0] != str(
        next(logs.glob("2026-09-17*.jsonl"))
    )  # the new one, not the old
    assert seen[0].outing == "new22222"


def test_carrying_on_asks_the_walk_to_resume(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    seen = []
    monkeypatch.setattr(cli, "run_walk", lambda args, log=None: seen.append(args))
    started(tmp_path, "2", "m", "q", monkeypatch=monkeypatch)
    assert seen[0].resume is True and seen[0].cycles == 0


def test_a_walk_that_wrote_nothing_goes_back_to_the_menu(capsys, tmp_path, monkeypatch):
    # Interrupted before its first record, or pointed at a directory it could
    # not write. There is no outing to offer, and inventing one would be worse.
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(cli, "run_walk", lambda args, log=None: None)
    started(tmp_path, "1", "q", monkeypatch=monkeypatch)
    assert "OUTING COMPLETE" not in capsys.readouterr().out


def test_the_outing_just_walked_can_go_straight_onto_the_map(capsys, tmp_path, monkeypatch):
    logs = walked(tmp_path)
    walks_into_the_log(monkeypatch)
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "1", "1", "1", "m", "q", monkeypatch=monkeypatch)
    assert seen[0].map_add[1] == str(logs / "libreta.txt")
    assert seen[0].outing == "new22222"


def test_leaving_the_outing_screen_goes_to_the_menu(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    walks_into_the_log(monkeypatch)
    started(tmp_path, "1", "m", "q", monkeypatch=monkeypatch)
    assert capsys.readouterr().out.count("ENODIA") == 2


def test_the_reconcile_screen_can_hand_straight_over_to_the_map(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "3", "1", "1", "4", "m", "q", monkeypatch=monkeypatch)
    assert len(seen) == 1 and seen[0].map_add is not None


def test_leaving_the_reconcile_screen_goes_to_the_menu(capsys, tmp_path, monkeypatch):
    # At this depth back and the main menu are the same place, so the screen
    # offers one key for it and not two that mean the same thing.
    walked(tmp_path)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "3", "1", "1", "b", "m", "q", monkeypatch=monkeypatch)
    assert seen == []
    assert "'b' is not one of these." in capsys.readouterr().out


# --- the rules -----------------------------------------------------------------


def test_with_nothing_walked_yet_the_suggestion_is_to_walk(capsys, tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(cli, "run_walk", lambda args, log=None: print("(walked)"))
    started(tmp_path, "", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "the rest of this has something to work on" in out and "(walked)" in out


def test_an_outing_with_marks_and_no_notebook_is_suggested_for_transcribing(
    capsys, tmp_path, monkeypatch
):
    walked(tmp_path, notebook=False)
    started(tmp_path, "q", monkeypatch=monkeypatch)
    assert "Transcribe the notebook for 8d91f3ac: it has 2 marks" in capsys.readouterr().out


def test_an_outing_that_is_not_on_the_map_is_suggested_for_adding(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    started(tmp_path, "q", monkeypatch=monkeypatch)
    assert "Add 8d91f3ac to the map. It is not on it yet." in capsys.readouterr().out


def test_a_map_of_one_outing_suggests_walking_the_same_blocks_again(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    (tmp_path / "mapa.jsonl").write_text(
        json.dumps(
            {
                "from": "Alfa",
                "to": "Bravo",
                "fraction": 0.5,
                "outing": "2026-09-17T17:45:00-03:00/8d91f3ac",
                "networks": [],
            }
        )
        + "\n"
    )
    started(tmp_path, "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "finds that outing and proves nothing" in out


def test_a_map_of_two_outings_suggests_measuring_it(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    (tmp_path / "mapa.jsonl").write_text(
        "\n".join(
            json.dumps(
                {
                    "from": "Alfa",
                    "to": "Bravo",
                    "fraction": 0.5,
                    "outing": f"2026-09-1{day}T17:45:00-03:00/{token}",
                    "networks": [],
                }
            )
            for day, token in ((7, "8d91f3ac"), (8, "c41d77e2"))
        )
        + "\n"
    )
    started(tmp_path, "q", monkeypatch=monkeypatch)
    assert "Measure the map" in capsys.readouterr().out


@as_root
def test_a_map_that_cannot_be_read_is_not_a_map_with_nothing_in_it(tmp_path):
    shut = tmp_path / "mapa.jsonl"
    shut.write_text("{}\n")
    shut.chmod(0o000)
    try:
        assert assistant.read_map_quietly(shut) is None
    finally:
        shut.chmod(0o600)
    assert assistant.read_map_quietly(tmp_path / "no-esta.jsonl") == []
    # Nor one in a directory that cannot be looked into, which is not there as
    # far as asking whether it exists can tell.
    (tmp_path / "cerrada").mkdir()
    (tmp_path / "cerrada" / "mapa.jsonl").write_text("{}\n")
    (tmp_path / "cerrada").chmod(0o000)
    try:
        assert assistant.read_map_quietly(tmp_path / "cerrada" / "mapa.jsonl") is None
    finally:
        (tmp_path / "cerrada").chmod(0o700)


def test_a_notebook_in_both_places_looked_in_is_offered_once(tmp_path):
    logs = walked(tmp_path)
    assert len(notebook_candidates(logs, logs)) == 1


def test_the_menu_header_runs_only_the_checks_that_cost_nothing(monkeypatch):
    # A scan takes seconds, speaking is loud, opening the button touches
    # devices, and the log check creates a directory. None of those belong in a
    # header drawn every time the menu comes back.
    from enodia import preflight

    monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(assistant, "scanning_daemon", lambda cards: "iwd")
    monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", lambda i: None)
    monkeypatch.setattr(preflight, "battery", lambda *a: (80, "Discharging"))
    from enodia.system import ScanMac

    monkeypatch.setattr(preflight, "scan_mac_setting", lambda **kw: ScanMac({}, {}, {}, None, ()))
    args = cli.build_parser().parse_args(["--assistant"])
    named = [check.name for check in assistant.machine_checks(args)]
    assert named == ["interfaces", "lid", "scan mac", "battery"]
    assert "scan" not in named and "voice" not in named and "button" not in named


def test_a_state_no_rule_speaks_to_suggests_nothing(capsys, tmp_path, monkeypatch):
    # A log that names no walk, with no marks and no notebook beside it, and an
    # empty map. Every rule looks and passes, and the honest answer is silence
    # rather than a step made up to fill the space.
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "2026-09-17T17-45-03.jsonl").write_text(
        json.dumps(
            {
                "time": "2026-09-17T17:45:00-03:00",
                "event": "scan",
                "networks": [{"ssid": "X", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -50}],
            }
        )
        + "\n"
    )
    started(tmp_path, "q", monkeypatch=monkeypatch)
    assert "Suggested next step" not in capsys.readouterr().out


def test_a_question_the_test_did_not_script_is_refused_rather_than_waited_on(tmp_path, monkeypatch):
    # A suite that reached the real keyboard would not fail. It would sit
    # waiting for a key that is never coming, with nobody watching.
    from conftest import RealRadioCall

    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    args = cli.build_parser().parse_args(["--assistant", "--dir", str(tmp_path / "logs")])
    with pytest.raises(RealRadioCall, match="asked the real keyboard"):
        run_assistant(args, isatty=lambda: True)


# --- which outings the assistant is working over -------------------------------


def two_walks_in_one_file(tmp_path):
    """`--log walk.jsonl` reused: two outings on the same pages."""
    walk = tmp_path / "walk.jsonl"
    walk.write_text(
        "\n".join(
            json.dumps(
                {
                    "time": f"2026-09-{day}T{hour}:00:00-03:00",
                    "event": "scan",
                    "cycle": 1,
                    "outing": token,
                    "networks": [{"ssid": ssid, "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -50}],
                }
            )
            for day, hour, token, ssid in (
                (17, 10, "old11111", "Vieja"),
                (18, 11, "new22222", "Nueva"),
            )
        )
        + "\n"
    )
    (tmp_path / "libreta.txt").write_text("10:00:00 A y B\n10:10:00 C y D\n")
    return walk


def test_a_log_named_on_the_command_line_is_the_one_the_menu_works_over(
    capsys, tmp_path, monkeypatch
):
    # The walk writes where --log says, so a menu reading the default directory
    # instead was offering a set of outings that had nothing to do with the one
    # it had just recorded, and could miss that outing entirely.
    walk = two_walks_in_one_file(tmp_path)
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    args = cli.build_parser().parse_args(
        ["--assistant", "--voice", "none", "--button", "off", "--log", str(walk)]
    )
    assert assistant.known_logs(args) == [walk]
    run_assistant(args, ask=scripted("7", "", "q"), isatty=lambda: True)
    out = capsys.readouterr().out
    assert str(walk) in out


def test_every_walk_of_a_file_is_offered_and_not_only_the_last(capsys, tmp_path, monkeypatch):
    # A file can hold several, which is what `--outing TOKEN` exists for on the
    # command line. Listing only the last one hid every earlier outing from a
    # menu whose whole job is to let you pick one.
    walk = two_walks_in_one_file(tmp_path)
    found = outing_summaries([walk], set())
    assert [one.token for one in found] == ["new22222", "old11111"]  # newest first

    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    seen = taken(monkeypatch, "run_reconcile")
    args = cli.build_parser().parse_args(
        ["--assistant", "--voice", "none", "--button", "off", "--log", str(walk)]
    )
    run_assistant(args, ask=scripted("3", "2", "1", "", "m", "q"), isatty=lambda: True)
    out = capsys.readouterr().out
    assert "old11111" in out and "new22222" in out
    assert seen[0].outing == "old11111"  # and the command reads the one that was chosen


def test_a_walk_that_recorded_nothing_does_not_end_somebody_elses_outing(
    capsys, tmp_path, monkeypatch
):
    # The radio was gone before the first scan, or the directory could not be
    # written. Offering the previous outing on an OUTING COMPLETE screen is
    # reporting a walk that nobody took.
    walked(tmp_path, token="oldwalk1")
    monkeypatch.setattr(cli, "run_walk", lambda args, log=None: 1)
    started(tmp_path, "1", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "Nothing was recorded in" in out
    assert "OUTING COMPLETE" not in out  # and least of all with the earlier outing in it


@as_root
def test_a_map_that_cannot_be_read_suspends_the_rules_that_depend_on_it(
    capsys, tmp_path, monkeypatch
):
    # Suggesting from a map nobody managed to open is advice worked out from a
    # file that was never read.
    walked(tmp_path)
    shut = tmp_path / "mapa.jsonl"
    shut.write_text("{}\n")
    shut.chmod(0o000)
    try:
        started(tmp_path, "q", monkeypatch=monkeypatch)
    finally:
        shut.chmod(0o600)
    out = capsys.readouterr().out
    assert "Suggested next step" not in out
    assert "to the map. It is not on it yet." not in out
    assert "Measure the map: hold a walk out" not in out


def test_an_outing_whose_map_cannot_be_read_is_claimed_neither_on_it_nor_off_it(tmp_path):
    logs = walked(tmp_path)
    (one,) = outing_summaries(sorted(logs.glob("*.jsonl")), None)
    assert one.on_map is None
    assert "on the map" not in one.describe()


@as_root
def test_the_screens_that_count_the_map_say_when_they_could_not_read_it(
    capsys, tmp_path, monkeypatch
):
    # Counting a map nobody opened as an empty one is an invented result rather
    # than a missing one, and both screens turn on that count.
    walked(tmp_path)
    shut = tmp_path / "mapa.jsonl"
    shut.write_text("{}\n")
    shut.chmod(0o000)
    seen = taken(monkeypatch, "run_map")
    try:
        started(tmp_path, "5", "m", "6", "", "q", monkeypatch=monkeypatch)
    finally:
        shut.chmod(0o600)
    out = capsys.readouterr().out
    assert "is there and cannot be read, so what it holds is not known" in out
    assert "THE MAP CANNOT BE READ" in out
    assert seen == []  # and nothing is measured


def test_an_empty_map_says_it_places_nothing(capsys, tmp_path, monkeypatch):
    walked(tmp_path)
    (tmp_path / "mapa.jsonl").write_text("")
    started(tmp_path, "5", "m", "q", monkeypatch=monkeypatch)
    assert "An empty map places nothing" in capsys.readouterr().out


def test_the_offer_to_walk_again_actually_walks(capsys, tmp_path, monkeypatch):
    # The option was rendered, numbered and perfectly pressable, and nothing was
    # wired behind it: whichever key you chose, the screen went back to the menu.
    walked(tmp_path)
    (tmp_path / "mapa.jsonl").write_text(
        json.dumps(
            {
                "from": "Alfa",
                "to": "Bravo",
                "fraction": 0.5,
                "outing": "2026-09-17T17:45:00-03:00/8d91f3ac",
                "networks": [],
            }
        )
        + "\n"
    )
    walks_into_the_log(monkeypatch)
    started(tmp_path, "6", "1", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "NOTHING TO MEASURE YET" in out and "(walked)" in out


def test_an_outing_that_recorded_only_failures_is_not_somebody_elses_outing(
    capsys, tmp_path, monkeypatch
):
    # `--log FILE` reused means the file can be full of history, so "the newest
    # walk in it" is not the same question as "the walk this run just made".
    walk = tmp_path / "walk.jsonl"
    walk.write_text(records("old11111", marks=0, scans=2))

    def only_failures(args, log=None):
        with log.open("a", encoding="utf-8") as out:
            out.write(
                json.dumps(
                    {
                        "time": "2026-09-19T11:00:00-03:00",
                        "event": "scan_failed",
                        "outing": "new22222",
                        "reason": "radio soft blocked (rfkill)",
                    }
                )
                + "\n"
            )

    monkeypatch.setattr(cli, "run_walk", only_failures)
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    args = cli.build_parser().parse_args(
        ["--assistant", "--voice", "none", "--button", "off", "--log", str(walk)]
    )
    run_assistant(args, ask=scripted("1", "q"), isatty=lambda: True)
    out = capsys.readouterr().out
    assert "Nothing usable was recorded for new22222." in out
    assert "OUTING COMPLETE" not in out and "old11111  2 scans" not in out


def test_carrying_an_outing_on_offers_the_one_it_carried_on(capsys, tmp_path, monkeypatch):
    # A resumed walk writes no new token, so "the walk this run made" is the one
    # that was already there and was continued.
    walk = tmp_path / "walk.jsonl"
    walk.write_text(records("old11111", marks=1, scans=2))

    def carries_on(args, log=None):
        with log.open("a", encoding="utf-8") as out:
            out.write(records("old11111", marks=0, scans=1))

    monkeypatch.setattr(cli, "run_walk", carries_on)
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    args = cli.build_parser().parse_args(
        ["--assistant", "--voice", "none", "--button", "off", "--log", str(walk)]
    )
    run_assistant(args, ask=scripted("2", "m", "q"), isatty=lambda: True)
    out = capsys.readouterr().out
    assert "OUTING COMPLETE" in out and "old11111" in out


# --- a GPS beside the walk -----------------------------------------------------


def tracked(tmp_path, legs=ALONG, marks=(), streets=True):
    """A walk of five minutes in the logs, the log of the GPS that went along, and the streets.

    The outing is "o1", in paseo.jsonl, and the GPS went past three corners.
    """
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    jsonl(logs / "paseo.jsonl", walk_records(marks))
    gps(logs, route(legs))
    if streets:
        write_streets(logs / "calles.jsonl", TOWN)
    return logs


CROSSINGS = ["17:00:10 Agraciada y Freire", "17:01:10 Agraciada y Solari"]
CROSSINGS += ["17:02:10 Agraciada, Treinta y Tres"]


def crossed(notebook):
    """The lines of a notebook as somebody would have written them, without the coordinates."""
    return [line.split(" @ ")[0] for line in notebook.read_text().splitlines()[1:]]


def on_the_map(
    tmp_path, outing="o1", corners=("Agraciada y Freire", "Agraciada y Solari"), more=False, **row
):
    """A map with one outing on it, between two corners, or one `more` fingerprint of it."""
    row = {"from": corners[0], "to": corners[1], "fraction": 0.5, "networks": [], **row}
    mapa = tmp_path / "mapa.jsonl"
    before = mapa.read_text() if more else ""
    jsonl(mapa, [{**row, "outing": f"2026-09-05T17:00:00-03:00/{outing}"}])
    mapa.write_text(before + mapa.read_text())


def test_a_walk_with_a_gps_beside_it_is_suggested_for_its_notebook_and_gets_it(
    capsys, tmp_path, monkeypatch
):
    # Three Enters from the menu to the report: the suggestion, the one streets
    # file there is, and the report. Which GPS log is not asked, since the
    # suggestion named it, and what the map calls the corners neither, since
    # there is no map.
    logs = tracked(tmp_path)
    seen = taken(monkeypatch, "run_reconcile")
    started(tmp_path, "", "", "", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "Write the notebook for o1 from gps.jsonl, the log of a GPS that was on during" in out
    assert "GPS FOR" not in out and "WHAT TO CALL" not in out
    written = logs / "paseo.notebook.txt"
    assert crossed(written) == CROSSINGS
    # And from there on the walk is read with all three.
    (built,) = seen
    assert built.reconcile == [str(logs / "paseo.jsonl"), str(written)]
    assert built.gps == str(logs / "gps.jsonl") and built.streets == str(logs / "calles.jsonl")
    assert f"  GPS       {logs / 'gps.jsonl'}" in out
    # The menu it came back to has something else to suggest.
    assert "Add o1 to the map. It is not on it yet." in out


@pytest.mark.parametrize(
    ("legs", "why"),
    [
        ([(0, (NORTH, WEST)), (100, (NORTH, EAST))], "on for less than half of the walk"),
        ([(0, (NORTH, WEST)), (300, (NORTH, WEST + 0.0002))], "lying on a table all along"),
        ([(4000, (NORTH, WEST)), (4300, (NORTH, EAST))], "on for somebody else's walk"),
    ],
)
def test_a_gps_that_did_not_go_along_suggests_no_notebook(legs, why, capsys, tmp_path, monkeypatch):
    tracked(tmp_path, legs)
    started(tmp_path, "q", monkeypatch=monkeypatch)
    assert "Suggested next step" not in capsys.readouterr().out, why


def test_the_notebook_of_a_walk_somebody_wrote_down_is_not_suggested_again(
    capsys, tmp_path, monkeypatch
):
    # The button was pressed and there is a notebook beside the log that is
    # nobody else's. That is a walk written down by hand, and the GPS is asked
    # about on the way to the map.
    logs = tracked(tmp_path, marks=[(1, 10), (2, 70)])
    (logs / "libreta.txt").write_text("\n".join(CROSSINGS))
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "", "", "", "", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "Add o1 to the map" in out and "Write the notebook" not in out
    assert "  g      Write it from gps.jsonl, which was on during this walk" in out
    (built,) = seen
    assert built.map_add == [str(logs / "paseo.jsonl"), str(logs / "libreta.txt")]
    assert built.gps == str(logs / "gps.jsonl") and built.streets == str(logs / "calles.jsonl")


def test_marks_with_a_gps_and_no_notebook_need_nobody_to_transcribe_them(
    capsys, tmp_path, monkeypatch
):
    tracked(tmp_path, marks=[(1, 10), (2, 70)])
    started(tmp_path, "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "Write the notebook for o1 from gps.jsonl" in out and "Transcribe" not in out


def test_only_the_outings_are_outings(capsys, tmp_path, monkeypatch):
    # The log of the GPS, a map and the streets are all called something.jsonl,
    # and each was one more walk of no scans on this list.
    logs = tracked(tmp_path)
    on_the_map(tmp_path)
    (logs / "mapa.jsonl").write_text((tmp_path / "mapa.jsonl").read_text())
    started(tmp_path, "7", "m", "q", monkeypatch=monkeypatch)
    listed = capsys.readouterr().out.partition("OUTINGS")[2].partition("Whether")[0]
    assert "2026-09-05 17:00  o1  60 scans  0 marks  5 min  on the map" in listed
    assert listed.count("scans") == 1


def test_a_walk_offers_its_own_notebook_first_and_no_other_walks(tmp_path):
    # Named after its log, which is the one link between the two there is. A
    # notebook somebody wrote has no such name, and could be any walk's.
    logs = tracked(tmp_path)
    for name in ("a.txt", "paseo.notebook.txt", "otro.notebook.txt", "de-nadie.notebook.txt"):
        (logs / name).write_text("\n".join(CROSSINGS))
    jsonl(logs / "otro.jsonl", walk_records(outing="o2"))
    walks = {one.token: one for one in outing_summaries([logs / "paseo.jsonl"], None)}
    assert [path.name for path, _ in notebooks_for(walks["o1"])] == [
        "paseo.notebook.txt",
        "a.txt",
        "de-nadie.notebook.txt",
    ]


def test_each_walk_of_one_log_gets_a_notebook_of_its_own(capsys, tmp_path, monkeypatch):
    # The name `--notebook-from-gps` gives goes by the log, and two walks of one
    # log cannot both have it.
    logs = tracked(tmp_path)
    second = walk_records(outing="otra vez/2", start=4000)
    jsonl(logs / "paseo.jsonl", [*walk_records(), *second])
    later = [(second + 4000, place) for second, place in ALONG]
    gps(logs, [*route(ALONG), *route(later)])
    taken(monkeypatch, "run_reconcile")
    started(tmp_path, "", "", "m", "3", "2", "", "m", "q", monkeypatch=monkeypatch)
    assert crossed(logs / "paseo.otra-vez-2.notebook.txt")[0] == "18:06:50 Agraciada y Freire"
    assert crossed(logs / "paseo.o1.notebook.txt") == CROSSINGS
    walks = outing_summaries([logs / "paseo.jsonl"], None)
    offered = {one.token: [path.name for path, _ in notebooks_for(one)] for one in walks}
    assert offered == {
        "otra vez/2": ["paseo.otra-vez-2.notebook.txt"],
        "o1": ["paseo.o1.notebook.txt"],
    }
    nameless = Outing(logs / "paseo.jsonl", "", None, None, 0, 0, None, alone=False)
    assert nameless.notebook.name == "paseo.unnamed.notebook.txt"
    # A name is thirty-two digits now, and a file and a line of a menu have the first eight.
    long = replace(nameless, token="3f9a2c1d5b7e80461c2d3e4f5a6b7c8d")
    assert long.notebook.name == "paseo.3f9a2c1d.notebook.txt"
    assert "  3f9a2c1d  " in long.describe()


def test_the_gps_can_be_chosen_typed_in_or_left_out(capsys, tmp_path, monkeypatch):
    logs = tracked(tmp_path, streets=False)
    (logs / "paseo.notebook.txt").write_text("\n".join(CROSSINGS))
    elsewhere = gps(tmp_path, route(ALONG), "otro.jsonl")
    seen = taken(monkeypatch, "run_reconcile")

    def reconciled(*keys):
        started(tmp_path, "3", "1", "1", *keys, "m", "q", monkeypatch=monkeypatch)
        return seen[-1].gps, capsys.readouterr().out

    used, out = reconciled("", "")
    assert used == str(logs / "gps.jsonl")
    assert f"  Enter  {logs / 'gps.jsonl'}  on for 100% of the walk" in out
    assert reconciled("n", "")[0] is None
    # Typed in: nothing, something that is not one, and then one that is.
    used, out = reconciled("p", "", "p", str(logs / "paseo.jsonl"), "p", str(elsewhere), "")
    assert used == str(elsewhere) and f"{logs / 'paseo.jsonl'}: not the log of a GPS" in out
    # Back is back to the notebook, and the pace is a question about the clock.
    assert reconciled("b", "1", "", "2")[0] is None and seen[-1].check_pace


def test_a_gps_named_on_the_command_line_is_the_one_and_is_not_asked_about(
    capsys, tmp_path, monkeypatch
):
    logs = tracked(tmp_path, streets=False)
    (logs / "paseo.notebook.txt").write_text("\n".join(CROSSINGS))
    # Further from the walk than the other, and still the one that was asked for.
    named = gps(tmp_path, route(ALONG[:3]), "este.jsonl")
    seen = taken(monkeypatch, "run_reconcile")
    keys = ("3", "1", "1", "", "m", "q")
    started(tmp_path, *keys, extra=("--gps", str(named)), monkeypatch=monkeypatch)
    assert seen[0].gps == str(named) and "GPS FOR" not in capsys.readouterr().out
    # One that was not on during this walk is not used for having been named,
    # and one that is not there is not either.
    for other in (gps(tmp_path, route([(9000, (NORTH, WEST))]), "tarde.jsonl"), tmp_path / "no"):
        flags = ("--gps", str(other))
        started(tmp_path, *keys[:3], "", *keys[3:], extra=flags, monkeypatch=monkeypatch)
        assert seen[-1].gps == str(logs / "gps.jsonl")


def test_a_notebook_can_be_asked_for_where_no_gps_is_known_of(capsys, tmp_path, monkeypatch):
    # The log of the GPS is somewhere the menu does not look, and is typed in.
    logs = tracked(tmp_path)
    elsewhere = tmp_path / "aparte"
    elsewhere.mkdir()
    (logs / "gps.jsonl").rename(elsewhere / "gps.jsonl")
    taken(monkeypatch, "run_reconcile")
    keys = ("3", "1", "g", "p", "", "g", "b", "g", "", str(elsewhere / "gps.jsonl"), "")
    started(tmp_path, *keys, "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "No file near it looks like one." in out and "None that was on during this walk" in out
    assert "  g      Write it from the log of a GPS" in out
    assert crossed(logs / "paseo.notebook.txt") == CROSSINGS


def test_two_gps_logs_are_a_question_and_the_one_on_for_longer_comes_first(
    capsys, tmp_path, monkeypatch
):
    logs = tracked(tmp_path)
    gps(logs, route([(60, (NORTH, WEST)), (299, (NORTH, EAST))]), "a.jsonl")
    seen = taken(monkeypatch, "run_reconcile")
    keys = ("3", "1", "", "p", "", "b", "", "2", "", "", "m", "q")
    started(tmp_path, *keys, monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "  Enter  Write it from the log of a GPS: 2 were on during this walk" in out
    assert f"  Enter  {logs / 'gps.jsonl'}  on for 100% of the walk" in out
    assert f"  2      {logs / 'a.jsonl'}  on for 80% of the walk" in out
    assert seen[0].gps == str(logs / "a.jsonl")


def test_the_log_asterpipe_was_writing_is_found_wherever_it_is(capsys, tmp_path, monkeypatch):
    # It says where while it runs, which is on the way out, and may well have
    # been stopped by the time the walk is.
    logs, elsewhere = tmp_path / "logs", tmp_path / "aparte"
    elsewhere.mkdir()
    track = gps(elsewhere, route(ALONG))
    running = [track]
    monkeypatch.setattr(assistant, "asterpipe_log", lambda: running.pop() if running else None)

    def walks(args, log=None):
        jsonl(log, walk_records())
        print("(walked)")
        return 0

    monkeypatch.setattr(cli, "run_walk", walks)
    started(tmp_path, "1", "", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    # What the GPS is doing is said on the way out, when there is still
    # something to be done about it.
    before, _, after = out.partition("(walked)")
    assert before.index(f"  [ok]   gps         {NO_GPS}") < before.index("Close the laptop")
    assert "  Enter  Write it from gps.jsonl, which was on during this walk" in after
    # And gone since is not an error, but one log less.
    assert not list(logs.glob("*.notebook.txt"))
    session = session_of(tmp_path)
    session.asterpipe += [track, tmp_path / "se-fue.jsonl"]
    (walk,) = outing_summaries(list(logs.glob("*.jsonl")), None)
    assert [one.log for one in assistant.tracks_of(session, walk)] == [track]


def session_of(tmp_path, *flags):
    """The assistant's memory, for asking one of its functions by itself."""
    args = cli.build_parser().parse_args(["--assistant", "--dir", str(tmp_path / "logs"), *flags])
    return assistant.Session(args, scripted(), print, "aquí", tmp_path / "mapa.jsonl")


def test_a_walk_of_one_instant_or_of_no_time_has_no_gps_beside_it(tmp_path):
    tracked(tmp_path)
    session, log = session_of(tmp_path), tmp_path / "logs" / "paseo.jsonl"
    for began, ended in ((None, None), (at(10), at(10))):
        assert not assistant.tracks_of(session, Outing(log, "o1", began, ended, 1, 0, None))


# --- the streets, and what to call the corners ---------------------------------


def test_the_streets_are_asked_for_once(capsys, tmp_path, monkeypatch):
    # They are of a place and not of a walk, so one answer does for every outing
    # of the session, and none is an answer too.
    logs = tracked(tmp_path)
    (logs / "gps.jsonl").unlink()
    (logs / "libreta.txt").write_text("\n".join(CROSSINGS))
    seen = taken(monkeypatch, "run_reconcile")
    again = ("m", "3", "1", "1", "", "m", "q")
    for answer, used in (("", str(logs / "calles.jsonl")), ("n", None)):
        started(tmp_path, "3", "1", "1", answer, "", *again, monkeypatch=monkeypatch)
        assert capsys.readouterr().out.count("THE STREETS") == 1
        assert [one.streets for one in seen] == [used, used]
        seen.clear()


def test_the_streets_can_be_typed_in_or_named_on_the_command_line(capsys, tmp_path, monkeypatch):
    logs = tracked(tmp_path)
    (logs / "gps.jsonl").unlink()
    (logs / "libreta.txt").write_text("\n".join(CROSSINGS))
    mine = tmp_path / "aparte"
    mine.mkdir()
    write_streets(mine / "barrio.jsonl", TOWN)
    seen = taken(monkeypatch, "run_reconcile")
    typed = ("p", "", "p", str(logs / "libreta.txt"), "b", "1", "p", str(mine / "barrio.jsonl"))
    started(tmp_path, "3", "1", "1", *typed, "", "m", "q", monkeypatch=monkeypatch)
    assert f"{logs / 'libreta.txt'}: not a streets file" in capsys.readouterr().out
    named = ("--streets", str(mine / "barrio.jsonl"))
    started(tmp_path, "3", "1", "1", "", "m", "q", extra=named, monkeypatch=monkeypatch)
    assert "THE STREETS" not in capsys.readouterr().out
    assert [one.streets for one in seen] == [named[1], named[1]]


def test_without_a_streets_file_the_notebook_says_where_one_comes_from(
    capsys, tmp_path, monkeypatch
):
    # The corners are the streets', so there is no going on without them, and the
    # menu does not go online for anybody.
    logs = tracked(tmp_path, streets=False)
    (tmp_path / "aparte").mkdir()
    write_streets(tmp_path / "aparte" / "calles.jsonl", TOWN)
    taken(monkeypatch, "run_reconcile")
    # Back out of it, in again, nothing typed, and then where it is.
    keys = ("", "b", "", "", "", "", str(tmp_path / "aparte" / "calles.jsonl"), "m", "q")
    started(tmp_path, *keys, monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "None was found. --geocode --streets --surroundings writes one" in out
    assert crossed(logs / "paseo.notebook.txt") == CROSSINGS


def test_a_notebook_that_cannot_be_written_asks_for_the_streets_again(
    capsys, tmp_path, monkeypatch
):
    # Another neighbourhood's have none of the corners the GPS went past, and
    # keeping them for the session would have refused every notebook in it.
    logs = tracked(tmp_path, streets=False)
    crossing = (Street("Lejos", ((-31.0, -55.0), (-31.0, -55.1))),)
    crossing += (Street("Allá", ((-31.0, -55.0), (-31.1, -55.0))),)
    write_streets(logs / "ajenas.jsonl", StreetMap(roads=crossing))
    write_streets(logs / "calles.jsonl", TOWN)
    taken(monkeypatch, "run_reconcile")
    started(tmp_path, "", "1", "", "2", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "went past 0 corners of the streets file" in out and out.count("THE STREETS") == 2
    assert crossed(logs / "paseo.notebook.txt") == CROSSINGS


def test_the_corners_are_called_what_the_map_calls_them(capsys, tmp_path, monkeypatch):
    # A walk is on a block of the map only when its ends are the same two, and with no
    # coordinates for them that is by their names, which a notebook written by hand has in
    # whatever order they were written.
    logs = tracked(tmp_path)
    corners = ("Freire y Agraciada", "Agraciada y Solari")
    on_the_map(tmp_path, "otra", corners)
    mine = "10:00 Freire y Agraciada @ -34.9, -56.2\n10:01 Agraciada y Solari @ -34.9, -56.199\n"
    (logs / "septiembre.txt").write_text(mine)
    taken(monkeypatch, "run_reconcile")
    notebook = logs / "paseo.notebook.txt"

    def called(*keys):
        notebook.unlink(missing_ok=True)
        started(tmp_path, "", "", *keys, "m", "q", monkeypatch=monkeypatch)
        return crossed(notebook)[0], capsys.readouterr().out

    first, out = called("")
    assert first == "17:00:10 Freire y Agraciada"
    said = " ".join(out.split())
    assert (
        "The map has 2 corners here with no coordinates, where two walks meet only if both call it "
        "the same, and the streets file has 1 of the 2 by another name or not at all."
    ) in said
    assert f"  Enter  As {logs / 'septiembre.txt'} does, which has 2 of the map's" in out
    assert called("s")[0] == "17:00:10 Agraciada y Freire"
    typed = ("p", "", "p", str(logs / "septiembre.txt"))
    assert called(*typed)[0] == "17:00:10 Freire y Agraciada"
    # Back out of it, to the menu the suggestion was taken from, and in again.
    assert called("b", "", "s")[0] == "17:00:10 Agraciada y Freire"
    # With coordinates it is where they are that says it, whatever they are called.
    (tmp_path / "mapa.jsonl").write_text("")
    for share in (0.0, 1.0):
        spot = {"lat": NORTH, "lon": WEST + 0.001 * share, "fraction": share}
        on_the_map(tmp_path, "otra", corners, more=True, **spot)
    first, out = called()
    assert first == "17:00:10 Agraciada y Freire" and "WHAT TO CALL" not in out


def test_the_corners_of_a_block_with_one_scan_are_called_what_the_map_calls_them(
    capsys, tmp_path, monkeypatch
):
    # It says where neither of them is. Nor does the map, which has two of the name when another
    # town has a corner called so, and calls the ones here by where they are.
    logs = tracked(tmp_path)
    corners = ("Freire y Agraciada", "Agraciada y Solari")
    for share in (0.0, 1.0):
        spot = {"lat": -31.0, "lon": -55.0 + 0.001 * share, "fraction": share}
        on_the_map(tmp_path, "antes", corners, more=share > 0, **spot)
    on_the_map(tmp_path, "otra", corners, more=True, lat=NORTH, lon=WEST + 0.0005, fraction=0.5)
    taken(monkeypatch, "run_reconcile")
    mine = "10:00 Freire y Agraciada @ -34.9, -56.2\n10:01 Agraciada y Solari @ -34.9, -56.199\n"
    (logs / "septiembre.txt").write_text(mine)
    started(tmp_path, "", "", "", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "the streets file has\n  1 of the 2 by another name or not at all." in out
    assert f"  Enter  As {logs / 'septiembre.txt'} does, which has 2 of the map's" in out
    assert crossed(logs / "paseo.notebook.txt")[0] == "17:00:10 Freire y Agraciada"
    # And where somebody gave the walk of the other town, which has the ones here go by the name.
    mapa = tmp_path / "mapa.jsonl"
    given = source_to_json(Source("0a", "", FileRead(), given_by=("Ana",)))
    rows = [json.loads(line) for line in mapa.read_text().splitlines()]
    jsonl(mapa, [given, *({**row, "source": "0a"} for row in rows[:2]), *rows[2:]])
    (logs / "paseo.notebook.txt").unlink()
    started(tmp_path, "", "", "", "m", "q", monkeypatch=monkeypatch)
    assert crossed(logs / "paseo.notebook.txt")[0] == "17:00:10 Freire y Agraciada"


def test_the_corners_of_another_neighbourhood_are_not_misnamed_here(capsys, tmp_path, monkeypatch):
    logs = tracked(tmp_path)
    on_the_map(tmp_path, "otra", ("Sarandí y Rincón", "Sarandí y Misiones"), lat=-31.0, lon=-55.0)
    taken(monkeypatch, "run_reconcile")
    started(tmp_path, "", "", "m", "q", monkeypatch=monkeypatch)
    assert "WHAT TO CALL" not in capsys.readouterr().out
    # Without coordinates there is no telling which are here, so they are asked
    # about, and with no notebook that has them there is only its path to type.
    (logs / "paseo.notebook.txt").unlink()
    on_the_map(tmp_path, "otra", ("Sarandí y Rincón", "Sarandí y Misiones"))
    started(tmp_path, "", "", "", "", "s", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "  Enter  As another notebook: type its path" in out
    assert crossed(logs / "paseo.notebook.txt") == CROSSINGS


@as_root
def test_streets_that_cannot_be_read_are_the_commands_to_complain_about(
    capsys, tmp_path, monkeypatch
):
    logs = tracked(tmp_path)
    on_the_map(tmp_path, "otra", ("Freire y Agraciada", "Agraciada y Solari"))
    shut = logs / "calles.jsonl"
    named = ("--streets", str(shut))
    shut.chmod(0o000)
    try:
        started(tmp_path, "", "q", extra=named, monkeypatch=monkeypatch)
    finally:
        shut.chmod(0o600)
    told = capsys.readouterr()
    assert "Permission denied" in told.err and "WHAT TO CALL" not in told.out
    assert not (logs / "paseo.notebook.txt").exists()


# --- following along -----------------------------------------------------------


def follows(monkeypatch):
    """Stand `run_map` in, and record the arguments it was given and what was to open the page."""
    seen = []

    def fake(args, map_file, shown=None):
        seen.append((args, shown))
        if args.log:
            Path(args.log).write_text(records())
        return 0

    monkeypatch.setattr(cli, "run_map", fake)
    return seen


def test_following_along_draws_a_page_and_keeps_a_log_of_its_own(capsys, tmp_path, monkeypatch):
    logs = tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    seen = follows(monkeypatch)
    every = [("", True, True), ("1", True, False), ("2", False, True), ("3", False, False)]
    every += [("4", False, True)]
    keys = [key for answer, *_ in every for key in ("2", answer)]
    # The streets are asked for the first time only.
    keys.insert(1, "")
    started(tmp_path, "5", *keys, "2", "b", "m", "q", monkeypatch=monkeypatch)
    assert len(seen) == len(every)
    for (key, page, log), (built, shown) in zip(every, seen, strict=True):
        assert built.watch and built.locate == "" and built.map_add is None
        assert built.live_map == (str(logs / "watch" / "live.html") if page else None)
        assert built.tui == (key == "4")
        assert built.streets == (str(logs / "calles.jsonl") if page or built.tui else None)
        # Apart from the outings, or the next one to be carried on would be this.
        assert (Path(built.log).parent if built.log else None) == (logs / "watch" if log else None)
        assert shown is assistant.open_page
    out = capsys.readouterr().out
    assert f"The scans are in {seen[0][0].log}" in out and out.count("The scans are in") == 3
    said = "There is a line here for each scan, until Ctrl+C, or with 4 the map, until q."
    assert out.count(said) == len(every) + 1
    assert "  4      On the whole terminal, scan by scan, and keep a log of them\n" in out


def test_how_you_are_going_is_said_once_and_holds_for_the_session(capsys, tmp_path, monkeypatch):
    tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    seen = follows(monkeypatch)
    # On foot, then by car, twice, then by whichever the speed says, and round to on foot.
    keys = ("2", "", "", "2", "t", "t", "1", "2", "1", "2", "t", "1", "2", "t", "1")
    started(tmp_path, "5", *keys, "m", "q", monkeypatch=monkeypatch)
    assert [built.travel for built, _ in seen] == ["foot", "car", "car", "auto", "foot"]
    out = capsys.readouterr().out
    for going, after in (
        ("on foot", "by bicycle"),
        ("by bicycle", "by car"),
        ("on foot, by bicycle or by car, as your speed says", "on foot"),
    ):
        assert f"  Going    {going}\n" in out and f"  t      Follow me {after}\n" in out
    assert "  Going    by car\n" in out and "  t      Work out how I go by my speed\n" in out
    # Or on the command line, for all of it.
    started(
        tmp_path, "5", "2", "", "1", "m", "q", extra=("--travel", "car"), monkeypatch=monkeypatch
    )
    assert seen[-1][0].travel == "car"


def test_a_gps_that_is_on_measures_the_run_unless_it_is_left_out(capsys, tmp_path, monkeypatch):
    tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    now = gps(tmp_path, route(ALONG), "ahora.jsonl")
    monkeypatch.setattr(assistant, "asterpipe_log", lambda: now)
    seen = follows(monkeypatch)
    # With it, then left out, which holds until it is put back. A run with it ends in a
    # report, and the menu waits for a key before drawing itself under it.
    with_it, without, again = ("2", "", "", ""), ("2", "g", "1", "2", "3"), ("2", "g", "2", "")
    drawn = ("2", "4", "")
    keys = (*with_it, *without, *again, *drawn)
    started(tmp_path, "5", *keys, "m", "q", monkeypatch=monkeypatch)
    assert [built.gps for built, _ in seen] == [str(now), None, None, str(now), str(now)]
    assert [built.tui for built, _ in seen] == [False] * 4 + [True]
    out = capsys.readouterr().out
    assert f"  GPS      {now}\n\n  The GPS has no part in the answers." in out
    assert "  g      Leave the GPS out of it" in out
    assert f"  GPS      left out: {now}\n" in out
    assert "  g      Say how far off it is by the GPS" in out


def test_a_gps_named_on_the_command_line_measures_a_run_only_while_it_is_written(
    capsys, tmp_path, monkeypatch
):
    # `--gps` names the log of a walk as well, and last week's says nothing of a run of now.
    tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    named = gps(tmp_path, route(ALONG), "este.jsonl")
    seen = follows(monkeypatch)
    extra = ("--gps", str(named))
    os.utime(named, (1_700_000_000, 1_700_000_000))
    started(tmp_path, "5", "2", "", "3", "m", "q", extra=extra, monkeypatch=monkeypatch)
    assert seen[-1][0].gps is None and "  GPS  " not in capsys.readouterr().out
    os.utime(named)
    started(tmp_path, "5", "2", "", "3", "", "m", "q", extra=extra, monkeypatch=monkeypatch)
    assert seen[-1][0].gps == str(named) and f"  GPS      {named}\n" in capsys.readouterr().out


def test_a_gps_that_keeps_no_log_says_so_before_the_run_that_it_could_measure(
    capsys, tmp_path, monkeypatch
):
    tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    running = {"fix": {"mode": 3, "eph": 4.0}, "positions": {"last_age_s": 0.5}, "log": None}
    monkeypatch.setattr(preflight, "asterpipe_status", lambda: running)
    seen = follows(monkeypatch)
    started(tmp_path, "5", "2", "", "3", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "  GPS      asterpipe is not keeping its positions: it was started without --log" in out
    assert "Leave the GPS out" not in out and seen[0][0].gps is None


def test_the_last_scan_of_an_outing_is_located_whatever_gps_the_menu_was_started_with(
    tmp_path, monkeypatch
):
    # With a log to locate, `--gps` asks for the whole run to be set against it.
    walked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    extra = ("--gps", str(tmp_path / "gps.jsonl"))
    started(tmp_path, "5", "1", "1", "m", "q", extra=extra, monkeypatch=monkeypatch)
    (built,) = seen
    assert built.locate and built.gps is None


def test_a_run_measured_by_a_gps_can_be_gone_through_right_after_its_report(
    capsys, tmp_path, monkeypatch
):
    logs = tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    now = gps(tmp_path, route(ALONG), "ahora.jsonl")
    monkeypatch.setattr(assistant, "asterpipe_log", lambda: now)
    seen = follows(monkeypatch)
    # And a run that kept no log has nothing to go through.
    started(tmp_path, "5", "2", "", "", "1", "2", "3", "", "m", "q", monkeypatch=monkeypatch)
    (lived, _), (again, _), (unkept, _) = seen
    assert lived.watch and not lived.tui and Path(lived.log).parent == logs / "watch"
    assert again.tui and again.locate == lived.log and again.outing == "new22222"
    assert not again.watch and again.map_add is None and again.check_map is False
    assert again.gps == lived.gps == str(now)
    assert again.streets == lived.streets == str(logs / "calles.jsonl")
    assert unkept.watch and unkept.log is None
    out = capsys.readouterr().out
    assert out.count("RUN COMPLETE\n\n  Enter  Back to the menu\n") == 2
    assert out.count("  1      Go through it again, scan by scan") == 1


# --- going through a walk again ------------------------------------------------


def test_a_walk_is_gone_through_again_with_the_gps_and_the_streets_there_are(
    capsys, tmp_path, monkeypatch
):
    logs = tracked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "5", "3", "", "", "", "3", "1", "n", "m", "q", monkeypatch=monkeypatch)
    with_it, without = seen
    for built in seen:
        assert built.tui and built.locate == str(logs / "paseo.jsonl") and built.outing == "o1"
        assert not built.watch and built.map_add is None and built.check_map is False
        # The streets are asked for once.
        assert built.streets == str(logs / "calles.jsonl")
    assert with_it.gps == str(logs / "gps.jsonl") and without.gps is None
    out = capsys.readouterr().out
    assert "  3      Go through a walk again, scan by scan" in out
    # What the GPS is for is not what it is for in a notebook.
    assert out.count("  With one, each answer is set against where the GPS was.") == 2
    assert "  n      None\n" in out and "go by the clock" not in out
    # And it comes back to where it was asked for.
    assert out.rindex("(run_map ran)") < out.rindex("LOCATE")


def test_the_runs_followed_on_the_map_can_be_gone_through_as_well(capsys, tmp_path, monkeypatch):
    logs = walked(tmp_path)
    (logs / "watch").mkdir()
    kept = logs / "watch" / "2026-09-18T11-00-00.jsonl"
    kept.write_text(records())
    seen = taken(monkeypatch, "run_map")
    started(tmp_path, "5", "3", "1", "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    # The newest first, wherever it is, and said to be what it is.
    (first, second) = (line for line in out.splitlines() if " scans  " in line)
    assert "new22222" in first and first.endswith("  followed")
    assert "8d91f3ac" in second and "followed" not in second
    (built,) = seen
    assert built.locate == str(kept) and built.outing == "new22222" and built.gps is None
    # They are no outings to any other screen, and `--log` names the one log there is.
    started(tmp_path, "3", "b", "q", monkeypatch=monkeypatch)
    assert "new22222" not in capsys.readouterr().out
    (named,) = logs.glob("*.jsonl")
    args = cli.build_parser().parse_args(["--assistant", "--log", str(named)])
    assert assistant.walks_kept(args) == [named]


def test_back_from_going_through_a_walk_is_back_to_where_it_was_asked_for(
    capsys, tmp_path, monkeypatch
):
    tracked(tmp_path)
    seen = taken(monkeypatch, "run_map")
    # From the streets and from the GPS to the walks, and from the walks to the screen.
    keys = ("5", "3", "1", "1", "b", "1", "b", "b", "m", "q")
    started(tmp_path, *keys, monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert seen == [] and out.count("WHICH OUTING") == 3 and out.count("LOCATE") == 2


def test_following_along_never_writes_into_the_log_of_the_walk(tmp_path, monkeypatch):
    # `--log` names the file the walk goes in, and it was handed on as it was to
    # the run on the map, which wrote its scans at the end of the walk.
    logs = tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    seen = follows(monkeypatch)
    before = (logs / "paseo.jsonl").read_text()
    monkeypatch.setattr(assistant, "machine_checks", lambda args: READY)
    flags = [
        "--assistant",
        "--log",
        str(logs / "paseo.jsonl"),
        "--map",
        str(tmp_path / "mapa.jsonl"),
    ]
    args = cli.build_parser().parse_args([*flags, "--live-map", str(tmp_path / "vivo.html")])
    keys = scripted("5", "2", "n", "", "2", "3", "m", "q")
    assert run_assistant(args, ask=keys, isatty=lambda: True) == 0
    first, second = (built for built, _ in seen)
    assert first.live_map == str(tmp_path / "vivo.html") and first.streets is None
    assert Path(first.log).parent == logs / "watch" and second.log is None
    assert (logs / "paseo.jsonl").read_text() == before


def test_a_map_without_coordinates_is_followed_without_a_page(capsys, tmp_path, monkeypatch):
    logs = tracked(tmp_path)
    on_the_map(tmp_path)
    seen = follows(monkeypatch)
    keys = ("2", "b", "2", "", "2", "1", "2", "2")
    started(tmp_path, "5", *keys, "m", "q", monkeypatch=monkeypatch)
    out = capsys.readouterr().out
    assert "so there is no page to draw" in out and "or with 2 a table of them, until q." in out
    assert [(built.live_map, built.streets) for built, _ in seen] == [(None, None)] * 3
    kept, none, drawn = (built for built, _ in seen)
    assert Path(kept.log).parent == Path(drawn.log).parent == logs / "watch" and none.log is None
    assert [kept.tui, none.tui, drawn.tui] == [False, False, True]


def test_a_page_with_nowhere_to_go_is_said_and_nothing_is_run(capsys, tmp_path, monkeypatch):
    logs = tracked(tmp_path)
    on_the_map(tmp_path, lat=NORTH, lon=WEST)
    (logs / "watch").write_text("no es una carpeta\n")
    seen = follows(monkeypatch)
    started(tmp_path, "5", "2", "n", "", "m", "q", monkeypatch=monkeypatch)
    assert "error: " in capsys.readouterr().out and seen == []


# --- reading each file once ----------------------------------------------------


def test_a_log_is_read_again_only_when_it_has_been_written_to(tmp_path, monkeypatch):
    # Every screen that comes back to the menu draws it from the files, and the
    # log of half an hour is most of a second.
    logs = tracked(tmp_path)
    log, read = logs / "paseo.jsonl", []
    real = assistant.read_log
    monkeypatch.setattr(assistant, "read_log", lambda path: read.append(path) or real(path))
    for _ in range(3):
        (walk,) = outing_summaries([log], None)
    assert read == [log] and walk.scans == 60
    jsonl(log, walk_records()[:-1])
    os.utime(log, (1_800_000_000, 1_800_000_000))
    (walk,) = outing_summaries([log], None)
    assert read == [log, log] and walk.scans == 59
