"""Tests for the command line."""

import errno
import hashlib
import importlib.metadata
import inspect
import io
import json
import os
import re
import sys
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import no_room_past
from ifpeek import AccessPoint, WifiScan

import enodia
from enodia import cli, repair
from enodia import voice as voice_module
from enodia.channels import INTERVAL, SHARE
from enodia.draw import BLOCK
from enodia.fingerprint import (
    CALIBRATION_PAIRS,
    ON_FOOT,
    TRAVELS,
    Calibration,
    LiveRun,
    Location,
    OnTheMap,
    Pace,
    Place,
    add_to_map,
    check_map,
    follow,
    format_map_check,
    how_sure,
    locate_sequence,
    otherwise,
    read_map,
)
from enodia.netlog import SeenNetwork, read_log
from enodia.preflight import OK, WARN, Check, Step
from enodia.reconcile import check_passes, reconcile
from enodia.replay import Rerun, check_run, ways_from_json, ways_to_json
from enodia.system import config_dir
from enodia.voice import ESpeak


def test_version(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(["--version"])
    assert info.value.code == 0
    assert capsys.readouterr().out.strip() == f"enodia {enodia.__version__}"


def test_the_version_the_module_says_is_the_version_the_package_declares():
    # It is written twice, in `pyproject.toml` and in `enodia/__init__.py`, and
    # nothing kept the two together. A release where they disagree ships a
    # package that answers one number to `--version` and another to pip, and
    # the one that is wrong is whichever the person bumping forgot.
    assert importlib.metadata.version("enodia") == enodia.__version__


def test_open_networks(tmp_path, capsys):
    log = tmp_path / "networks.jsonl"
    log.write_text(
        '{"time": "2026-09-05T00:14:03-03:00", "event": "scan", "networks": ['
        '{"ssid": "Cafe", "bssid": "11:22:33:44:55:66", "security": "open",'
        ' "channel": 6, "signal_dbm": -60, "signal_percent": 50},'
        '{"ssid": "Home", "bssid": "aa:bb:cc:dd:ee:ff", "security": "wpa2",'
        ' "channel": 1, "signal_dbm": -40, "signal_percent": 70}]}\n'
    )
    assert cli.main(["--open-networks", str(log)]) == 0
    out = capsys.readouterr().out
    assert out == "2026-09-05T00:14:03-03:00\t-60 dBm\t11:22:33:44:55:66\tCafe\n"


def test_open_networks_shows_a_hostile_name_instead_of_obeying_it(tmp_path, capsys):
    # A name is thirty-two bytes somebody else chose. These used to reach the
    # terminal as they came: one cleared the screen, the other added a row of
    # its own to the listing, with an address and a strength of its choosing.
    log = tmp_path / "networks.jsonl"
    rows = [
        {"ssid": "\x1b[2J\x1b[31mgone", "bssid": "11:22:33:44:55:66", "signal_dbm": -60},
        {
            "ssid": "x\n2026-09-05T00:00:00-03:00\t-1 dBm\tde:ad:be:ef:00:00\tTrusted",
            "bssid": "11:22:33:44:55:67",
            "signal_dbm": -70,
        },
    ]
    log.write_text(
        json.dumps(
            {
                "time": "2026-09-05T00:14:03-03:00",
                "event": "scan",
                "networks": [{**row, "security": "open"} for row in rows],
            }
        )
        + "\n"
    )
    assert cli.main(["--open-networks", str(log)]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert out.splitlines() == [
        "2026-09-05T00:14:03-03:00\t-60 dBm\t11:22:33:44:55:66\t\\x1b[2J\\x1b[31mgone",
        (
            "2026-09-05T00:14:03-03:00\t-70 dBm\t11:22:33:44:55:67\t"
            "x\\n2026-09-05T00:00:00-03:00\\t-1 dBm\\tde:ad:be:ef:00:00\\tTrusted"
        ),
    ]


def test_voice_defaults_to_auto():
    assert cli.build_parser().parse_args([]).voice == "auto"


def test_make_voice(monkeypatch, capsys):
    assert not cli.make_voice("none").available
    assert isinstance(cli.make_voice("espeak").controller.selected_voice, ESpeak)

    monkeypatch.setattr(voice_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert isinstance(cli.make_voice("auto").controller.selected_voice, ESpeak)

    monkeypatch.setattr(voice_module.shutil, "which", lambda name: None)
    assert not cli.make_voice("auto").available
    assert "No speech engine found" in capsys.readouterr().out


def test_main_runs_the_monitor(monkeypatch, tmp_path):
    created = {}

    class FakeMonitor:
        marks = 0

        def resume_from_log(self):
            return 0

        def __init__(self, **kwargs):
            created.update(kwargs)

        def close(self, timeout=5.0):
            self.closed = True

        def scan_networks_loop(self, cycles=0):
            created["cycles"] = cycles

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert (
        cli.main(
            [
                "--voice",
                "none",
                "--button",
                "off",
                "--interval",
                "2",
                "--cycles",
                "3",
                "--log",
                str(tmp_path / "n.txt"),
                "-i",
                "wlan0",
                "-i",
                "wlan1",
                "--lang",
                "en-GB",
                "--ssid-lang",
                "es-ES",
                "--no-log-every-scan",
            ]
        )
        == 0
    )
    assert created["cycles"] == 3
    assert created["time_between_scans"] == 2
    assert created["interfaces"] == ["wlan0", "wlan1"]
    assert created["lang"] == "en-GB"
    assert created["ssid_lang"] == "es-ES"
    assert created["log_every_scan"] is False
    assert created["speak_status"] is False
    assert created["speak_signal"] is False
    assert created["fresh_scan"] is True
    assert created["sweep"] == "busy" and created["sweep_asked_for"] is False
    assert created["log"].path == tmp_path / "n.txt"
    assert not created["voice"].available


def test_say_status_flag(monkeypatch):
    created = {}

    class FakeMonitor:
        marks = 0

        def resume_from_log(self):
            return 0

        def __init__(self, **kwargs):
            created.update(kwargs)

        def close(self, timeout=5.0):
            self.closed = True

        def scan_networks_loop(self, cycles=0):
            pass

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert (
        cli.main(
            ["--voice", "none", "--button", "off", "--say-status", "--say-signal", "--no-fresh"]
        )
        == 0
    )
    assert created["speak_status"] is True
    assert created["speak_signal"] is True
    assert created["say_time_every"] == 0
    assert created["quiet"] is False
    assert created["speak_time"] is True
    assert created["fresh_scan"] is False
    # A walk that reads the daemon's view asks for no sweep, so none is planned.
    assert created["sweep"] == "all"


def test_sweep_busy_reaches_the_monitor(monkeypatch):
    created = {}

    class FakeMonitor:
        marks = 0

        def __init__(self, **kwargs):
            created.update(kwargs)

        def close(self, timeout=5.0):
            pass

        def scan_networks_loop(self, cycles=0):
            pass

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off", "--sweep", "busy", "-t", "1"]) == 0
    assert created["sweep"] == "busy" and created["sweep_asked_for"] is True
    assert created["fresh_scan"] is True
    assert created["time_between_scans"] == 1
    # And with no --interval the monitor is asked for none: the ones its planner
    # chooses, or with --sweep all five seconds of its own.
    assert cli.main(["--voice", "none", "--button", "off", "--sweep", "busy"]) == 0
    assert created["sweep"] == "busy" and created["time_between_scans"] is None
    assert cli.main(["--voice", "none", "--button", "off", "--sweep", "all"]) == 0
    assert created["sweep"] == "all" and created["time_between_scans"] is None
    # Left out, it is busy all the same, only not asked for: a daemon that sweeps every
    # channel whatever it is asked is then the preflight's to say, and not the walk's.
    assert cli.main(["--voice", "none", "--button", "off"]) == 0
    assert created["sweep"] == "busy" and created["sweep_asked_for"] is False
    assert created["time_between_scans"] is None


ONLY_SWEEPS = "--sweep busy: only meaningful for the walk, --locate --watch or --preflight"


@pytest.mark.parametrize(
    ("flags", "says"),
    [
        (["--no-fresh"], "--sweep busy and --no-fresh contradict each other"),
        (["--preflight", "--no-fresh"], "--sweep busy and --no-fresh contradict each other"),
        (
            ["--locate", "--watch", "--no-fresh"],
            "--sweep busy and --no-fresh contradict each other",
        ),
        # One scan is one round of each card, and a card's first round sweeps every channel.
        (["--locate"], f"{ONLY_SWEEPS}, not with --locate"),
        (["--locate", "walk.jsonl"], f"{ONLY_SWEEPS}, not with --locate"),
        (["--reconcile", "walk.jsonl", "notebook.txt"], f"{ONLY_SWEEPS}, not with --reconcile"),
    ],
)
def test_sweep_busy_is_refused_where_it_cannot_choose_anything(flags, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--sweep", "busy", *flags])
    assert stopped.value.code == 2
    assert says in capsys.readouterr().err


@pytest.mark.parametrize(
    "flags",
    [
        ["--preflight", "--no-fresh"],
        ["--locate", "--watch", "--no-fresh"],
        ["--locate"],
        ["--reconcile", "walk.jsonl", "notebook.txt"],
    ],
)
def test_sweep_left_out_is_refused_nowhere(flags, monkeypatch):
    # Busy is the default only for the runs that plan, and all under --no-fresh, so
    # the refusals above are for --sweep busy given in so many words.
    ran = []
    for name in ("run_preflight_command", "run_reconcile", "run_map"):
        monkeypatch.setattr(cli, name, lambda *args, name=name: ran.append(name) or 0)
    assert cli.main(["--voice", "none", "--button", "off", *flags]) == 0
    assert len(ran) == 1


class OneScan:
    """A walk of a single scan, with nothing in it."""

    marks = 0

    def __init__(self, **kwargs):
        self.log = kwargs["log"]

    def close(self, timeout=5.0):
        pass

    def scan_networks_loop(self, cycles=0):
        self.log.record_scan([])


def test_a_walk_starts_whatever_becomes_of_the_key_its_cards_are_named_by(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "WifiMonitor", OneScan)
    log, kept = tmp_path / "walk.jsonl", config_dir() / "cards.key"
    kept.parent.mkdir(parents=True)

    def said():
        assert cli.main(["--voice", "none", "--button", "off", "--log", str(log)]) == 0
        return capsys.readouterr().out.splitlines()

    kept.write_bytes(b"short")
    assert (
        f"The Wi-Fi cards have no name in this log. {kept} holds 5 bytes and a key is 32. "
        "Delete it to have a new one made."
    ) in said()
    kept.unlink()
    made = f"A new key for naming the Wi-Fi cards was made in {kept}. Keep it: "
    assert sum(line.startswith(made) for line in said()) == 1
    assert not any("cards" in line for line in said())  # once made there is no more to say
    assert [one.is_scan for one in read_log(log)] == [True] * 3


def test_what_a_walk_is_made_with_is_written_with_what_recorded_it(tmp_path, monkeypatch):
    # On one line, whatever it was typed on, in the first scan of the log.
    monkeypatch.setattr(cli, "WifiMonitor", OneScan)
    walk = ["--voice", "none", "--button", "off", "--log", str(tmp_path / "walk.jsonl")]
    said = "  antenna of 5 dBi,\n on the strap\tof the backpack "
    assert cli.main([*walk, "--equipment", said]) == 0
    (scan,) = read_log(tmp_path / "walk.jsonl")
    assert scan.capture["equipment"] == "antenna of 5 dBi, on the strap of the backpack"
    # Nothing said of it is nothing, and so is nothing but spaces.
    for nothing in ([], ["--equipment", "  "]):
        (tmp_path / "walk.jsonl").unlink()
        assert cli.main([*walk, *nothing]) == 0
        (scan,) = read_log(tmp_path / "walk.jsonl")
        assert scan.capture["equipment"] is None


def test_who_walks_is_written_with_what_recorded_it_and_said_as_the_walk_begins(
    tmp_path, monkeypatch, capsys
):
    # Said, since the laptop may be in other hands than it was the last time.
    monkeypatch.setattr(cli, "WifiMonitor", OneScan)
    log = tmp_path / "walk.jsonl"
    walk = ["--voice", "none", "--button", "off", "--log", str(log)]
    assert cli.main([*walk, "--walker", "  María\n José "]) == 0
    assert capsys.readouterr().out.startswith("Walked by María José.\n")
    (scan,) = read_log(log)
    assert scan.capture["walker"] == "María José"
    # With the folder of the walks too, and what no file takes is said as it is written.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    assert cli.main([*walk[:-2], "--walker", "Bego\udcf1a"]) == 0
    assert "\nWalked by Bego\ufffda.\n" in capsys.readouterr().out
    # Nobody named is nobody, and so is a name with nothing in it. It is not the one from before
    # either: on a laptop that several people carry that would be a wrong one, and nobody would see.
    for nothing in ([], ["--walker", "  "]):
        log.unlink()
        assert cli.main([*walk, *nothing]) == 0
        assert "Walked by" not in capsys.readouterr().out
        (scan,) = read_log(log)
        assert scan.capture["walker"] is None


def test_a_map_says_who_walked_what_goes_in_it(tmp_path, monkeypatch, capsys):
    # As whoever set out said it, whoever gives the walk afterwards. And one whose laptop was
    # turned on again has as many recordings, any of which may say it.
    log, note, mapa = (tmp_path / name for name in ("w.jsonl", "w.txt", "mapa.jsonl"))
    rows = [
        {
            "time": f"2026-09-05T17:{minute:02d}:00-03:00",
            "event": "scan",
            "outing": "o" * 32,
            "networks": [{"ssid": "Casa", "bssid": "00:00:5e:00:53:01", "signal_dbm": -50}],
        }
        for minute in range(5)
    ]
    rows[0]["capture"], rows[2]["capture"] = {"walker": None}, {"walker": "María"}
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    note.write_text("17:00 Real y Uno\n17:04 Real y Dos\n", encoding="utf-8")
    command = ["--map-add", str(log), str(note), "--map", str(mapa), "--from", "Laura"]
    assert cli.main(command) == 0
    capsys.readouterr()
    assert cli.main(["--map-blame", "--map", str(mapa)]) == 0
    assert "\n    walked by María, given by Laura\n" in capsys.readouterr().out


def test_what_a_followed_run_is_made_with_is_written_in_the_log_it_keeps(
    monkeypatch, tmp_path, capsys
):
    mapa, log = two_streets(tmp_path), tmp_path / "watch.jsonl"
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa", "Pan")])
    kept = ["--map", str(mapa), "--cycles", "2", "--log", str(log)]
    assert cli.main([*WATCH, *kept, "--equipment", "card on a cable", "--walker", "Ana"]) == 0
    capsys.readouterr()
    first, second = cycles_in(log)
    assert first.capture["equipment"] == "card on a cable" and second.capture is None
    assert first.capture["walker"] == "Ana"


def test_words_that_no_file_takes_do_not_keep_the_scans_out_of_the_log(tmp_path):
    # Typed in another encoding than the terminal's, they reach Python as text that cannot
    # be written. The scan that says them is written all the same, with a mark where the
    # letter was, and so is every scan after it.
    args = cli.build_parser().parse_args(["--equipment", "antena, se\udcf1al"])
    log = cli.recording_log(tmp_path / "walk.jsonl", args)
    log.record_scan([])
    log.record_scan([])
    first, second = read_log(log.path)
    assert first.capture["equipment"] == "antena, se\ufffdal" and second.capture is None


ONLY_RECORDS = "only meaningful for the walk, --locate --watch or --preflight"


@pytest.mark.parametrize("flag", ["--equipment", "--walker"])
@pytest.mark.parametrize(
    ("flags", "says"),
    [
        (["--locate", "walk.jsonl"], f"{ONLY_RECORDS}, not with --locate"),
        (["--locate"], f"{ONLY_RECORDS}, not with --locate"),
        (["--reconcile", "walk.jsonl", "notebook.txt"], f"{ONLY_RECORDS}, not with --reconcile"),
        # A run that is followed and not kept has no log to write it in.
        (["--locate", "--watch"], "with --locate --watch it takes --log"),
        (["--no-log-every-scan"], "not meaningful with --no-log-every-scan"),
        (["--preflight", "--no-log-every-scan"], "not meaningful with --no-log-every-scan"),
    ],
)
def test_what_a_scan_would_say_is_refused_where_none_is_written(flag, flags, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", flag, "card on a cable", *flags])
    assert stopped.value.code == 2
    assert f"{flag}: {says}" in capsys.readouterr().err


def test_a_run_that_is_followed_takes_the_equipment_whatever_a_walk_would_leave_out(
    monkeypatch, tmp_path, capsys
):
    # --no-log-every-scan is the walk's. A run that is followed writes every scan it
    # keeps, the first of them with what it is made with, and the screen --tui opens on
    # takes it for the run it starts.
    from enodia import start

    mapa, log = two_streets(tmp_path), tmp_path / "watch.jsonl"
    watching(monkeypatch, [heard("Casa", "Kiosco")])
    said = ["--equipment", "card on a cable", "--no-log-every-scan"]
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "1", "--log", str(log), *said]) == 0
    capsys.readouterr()
    (scan,) = cycles_in(log)
    assert scan.capture["equipment"] == "card on a cable"
    ran = []
    monkeypatch.setattr(cli, "on_a_terminal", lambda: True)
    monkeypatch.setattr(start, "run_start", lambda args: ran.append(args.equipment) or 0)
    assert cli.main(["--tui", *said]) == 0
    assert ran == ["card on a cable"]


def test_the_equipment_is_taken_with_the_preflight_of_the_walk_it_is_for(monkeypatch):
    # The command of the walk with --preflight before it is the way to check for that walk.
    ran = []
    said = ["--equipment", "card on a cable", "--walker", "Ana"]
    monkeypatch.setattr(
        cli, "run_preflight_command", lambda args: ran.append((args.equipment, args.walker)) or 0
    )
    assert cli.main(["--preflight", *said]) == 0
    assert ran == [("card on a cable", "Ana")]


def test_sweep_busy_reaches_the_walks_the_assistant_starts(monkeypatch):
    from enodia import assistant

    seen = []
    monkeypatch.setattr(assistant, "run_assistant", lambda args: seen.append(args) or 0)
    assert cli.main(["--assistant", "--sweep", "busy", "-t", "1"]) == 0
    assert seen[0].sweep == "busy"


def test_main_handles_keyboard_interrupt(monkeypatch, capsys):
    class FakeMonitor:
        marks = 0

        def resume_from_log(self):
            return 0

        def __init__(self, **kwargs):
            pass

        def close(self, timeout=5.0):
            self.closed = True

        def scan_networks_loop(self, cycles=0):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off", "--log", "walk.jsonl"]) == 0
    assert capsys.readouterr().out.endswith("\nStopped.\nLog: walk.jsonl\n")


def test_resume_reports_what_it_carried_over(monkeypatch, capsys, tmp_path):
    calls = []

    class FakeMonitor:
        marks = 0

        def __init__(self, **kwargs):
            pass

        def resume_from_log(self):
            calls.append("resumed")
            return 7

        def close(self, timeout=5.0):
            self.closed = True

        def scan_networks_loop(self, cycles=0):
            pass

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    log = str(tmp_path / "n.txt")
    assert cli.main(["--voice", "none", "--button", "off", "--log", log, "--resume"]) == 0
    assert calls == ["resumed"]
    assert (
        f"Carrying on from {log}: 7 networks already seen, 0 marks made." in capsys.readouterr().out
    )

    calls.clear()
    assert cli.main(["--voice", "none", "--button", "off", "--log", log]) == 0
    assert calls == []  # by default nothing is carried over, not even with --log


def reconcilable(tmp_path):
    log = tmp_path / "networks.jsonl"
    log.write_text(
        "".join(
            f'{{"time": "2026-09-05T17:0{minute}:00-03:00", "event": "scan", "networks": '
            f'[{{"ssid": "{name}", "bssid": "aa:bb:cc:dd:ee:0{index}", "signal_dbm": -50}}]}}\n'
            for index, (minute, name) in enumerate([(2, "A"), (4, "A"), (8, "B")])
        )
    )
    nb = tmp_path / "libreta.txt"
    nb.write_text(
        "17:00 Start @ -34.90, -56.190\n"
        "17:05 Middle @ -34.90, -56.186\n"
        "17:10 End @ -34.90, -56.170\n"
    )
    return log, nb


def test_pace_is_the_clock_unless_asked_otherwise(tmp_path, capsys):
    # Three scans, two minutes and four apart, and no network in two of them: by movement
    # the two steps are as long as each other.
    log, nb = reconcilable(tmp_path)
    nb.write_text("17:00 A\n17:10 B\n")
    said, kept = {}, {}
    for pace in (None, "clock", "movement"):
        flags = [] if pace is None else ["--pace", pace]
        assert cli.main(["--reconcile", str(log), str(nb), "--scans", *flags]) == 0
        said[pace] = capsys.readouterr().out
        mapa = tmp_path / f"{pace}.jsonl"
        assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa), *flags]) == 0
        capsys.readouterr()
        kept[pace] = [one.place.fraction for one in read_map(mapa)]
    assert said[None] == said["clock"] != said["movement"]
    assert kept[None] == kept["clock"] == pytest.approx([0.2, 0.4, 0.8])
    assert kept["movement"] == pytest.approx([0.2, 0.5, 0.8])


def test_the_path_loss_exponent_is_a_flag_and_the_report_says_when_it_is_not_the_default(
    tmp_path, capsys
):
    log, nb = reconcilable(tmp_path)
    assert cli.main(["--reconcile", str(log), str(nb)]) == 0
    assert "path loss exponent" not in capsys.readouterr().out
    assert cli.main(["--reconcile", str(log), str(nb), "--path-loss", "2"]) == 0
    out = capsys.readouterr().out
    assert "Signal weighed with a path loss exponent of 2, not the default 3" in out
    assert cli.main(["--reconcile", str(log), str(nb), "--check-passes", "--path-loss", "2"]) == 0
    assert cli.build_parser().parse_args([]).path_loss == 3.0


@pytest.mark.parametrize("exponent", ["0", "-1", "nan", "inf"])
def test_a_path_loss_exponent_that_cannot_weigh_anything_is_a_bad_command_line(
    tmp_path, capsys, exponent
):
    # `--path-loss 0` read the log, read the notebook, placed every scan and
    # then ended in a ZeroDivisionError from inside the weighing.
    log, nb = reconcilable(tmp_path)
    for more in ([], ["--check-passes"]):
        with pytest.raises(SystemExit) as stopped:
            cli.main(["--reconcile", str(log), str(nb), "--path-loss", exponent, *more])
        assert stopped.value.code == 2
        err = capsys.readouterr().err
        assert "--path-loss: a path loss exponent is a number greater than zero, not" in err


NO_SPEED = "--max-speed: the most you move at is a finite number of metres a second, above nought"


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (
            ["--interval", "inf"],
            "--interval: the seconds between scans are a finite number, not inf",
        ),
        (
            ["--interval", "nan"],
            "--interval: the seconds between scans are a finite number, not nan",
        ),
        (
            ["--locate", "--watch", "--interval", "inf"],
            "--interval: the seconds between scans are a finite number, not inf",
        ),
        (
            ["--check-map", "--card-offset", "nan"],
            "--card-offset: a card's offset is a finite number of decibels, not nan",
        ),
        (
            ["--check-map", "--card-offset", "inf"],
            "--card-offset: a card's offset is a finite number of decibels, not inf",
        ),
        (
            ["--check-map", "--card-offset=-inf"],
            "--card-offset: a card's offset is a finite number of decibels, not -inf",
        ),
        *(
            ([*flags, f"--max-speed={speed}"], f"{NO_SPEED}, not {said}")
            for flags in (["--locate", "--watch"], ["--geocode", "libreta.txt"])
            for speed, said in [
                ("inf", "inf"),
                ("nan", "nan"),
                ("1e400", "inf"),
                ("0", "0"),
                ("-3", "-3"),
            ]
        ),
    ],
)
def test_a_number_that_is_not_finite_is_a_bad_command_line(flags, said, capsys, monkeypatch):
    # `--interval inf` scanned once and then ended in an OverflowError from
    # inside the wait, and `--check-map --card-offset nan` read the whole map
    # and ended in a ValueError from inside the rounding of the first level.
    # Both are refused where `--path-loss 0` is, before anything is built or read.
    # So is a `--max-speed` that is no speed. With `inf` a run that keeps to a pace
    # had every answer after its first at the far end of its stretch, and its log
    # said `Infinity` on the first scan, which no reader of a log takes.
    def built(*args, **kwargs):  # pragma: no cover - the point is that it is never called
        raise AssertionError("something ran before the command line was refused")

    monkeypatch.setattr(cli, "WifiMonitor", built)
    monkeypatch.setattr(cli, "read_map", built)
    monkeypatch.setattr(cli, "map_as_read", built)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    assert said in capsys.readouterr().err


def test_a_path_loss_exponent_too_small_for_floating_point_still_gives_a_report(tmp_path, capsys):
    # Every weight is nought to a float at a thousandth, and the estimate along
    # the route divided by their sum.
    log, nb = reconcilable(tmp_path)
    assert cli.main(["--reconcile", str(log), str(nb), "--path-loss", "0.001"]) == 0
    out = capsys.readouterr().out
    assert "Signal weighed with a path loss exponent of 0.001, not the default 3" in out
    assert "Networks along the route" in out


def test_check_pace_from_the_command_line(tmp_path, capsys):
    log, nb = reconcilable(tmp_path)
    assert cli.main(["--reconcile", str(log), str(nb), "--check-pace"]) == 0
    out = capsys.readouterr().out
    assert "Middle" in out and "by movement" in out and "mean error" in out


def test_check_passes_from_the_command_line(tmp_path, capsys):
    log = tmp_path / "networks.jsonl"
    log.write_text(
        "".join(
            f'{{"time": "2026-09-05T17:0{minute}:00-03:00", "event": "scan", "networks": '
            f'[{{"ssid": "Mid", "bssid": "aa:bb:cc:dd:ee:aa", "signal_dbm": {dbm}}}]}}\n'
            for minute, dbm in [(1, -70), (2, -40), (4, -70), (5, -40)]
        )
    )
    nb = tmp_path / "libreta.txt"
    nb.write_text("17:00 A\n17:03 B\n17:06 A\n")  # one block and back
    assert cli.main(["--reconcile", str(log), str(nb), "--check-passes"]) == 0
    out = capsys.readouterr().out
    assert '"A" to "B"' in out and "walked there" in out and "walked back" in out
    assert "the passes disagree by" in out and "shift in the direction of travel" in out

    # With --check-pace both reports are printed, one after the other.
    assert cli.main(["--reconcile", str(log), str(nb), "--check-passes", "--check-pace"]) == 0
    both = capsys.readouterr().out
    assert "Nothing to check: this needs coordinates" in both and "walked back" in both


def test_check_pace_reports_errors_like_reconcile(tmp_path, capsys):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    nb = tmp_path / "libreta.txt"
    nb.write_text("17:00 A\n17:10 B\n")
    assert cli.main(["--reconcile", str(empty), str(nb), "--check-pace"]) == 1


@pytest.mark.parametrize(
    ("flags", "why"),
    [
        (["--check-pace", "--csv", "out"], "--csv: not meaningful with --check-pace. A check is"),
        (["--check-passes", "--geojson", "out"], "--geojson: not meaningful with --check-passes."),
        (["--check-passes", "--svg", "out"], "--svg: not meaningful with --check-passes. A check"),
        (["--check-corners", "--scans"], "--scans: not meaningful with --check-corners. A check"),
        (
            ["--check-passes", "--check-pace", "--scans", "--csv", "out"],
            "--csv, --scans: not meaningful with --check-pace or --check-passes. A check is",
        ),
        (
            ["--check-pace", "--check-corners", "--path-loss", "2"],
            "--path-loss: not meaningful with --check-pace or --check-corners. Of the checks, ",
        ),
        (["--check-corners", "--pace", "clock"], "--pace: not meaningful with --check-corners,"),
    ],
)
def test_a_check_takes_nothing_that_it_would_drop(flags, why, tmp_path, capsys):
    # The two that there were first took all of these. `--csv` with one of them ended with 0,
    # and there was no file and not a word of it.
    log, nb = reconcilable(tmp_path)
    flags = [str(tmp_path / one) if one == "out" else one for one in flags]
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--reconcile", str(log), str(nb), *flags])
    assert stopped.value.code == 2
    said = capsys.readouterr()
    assert why in " ".join(said.err.split()) and said.out == ""
    assert not (tmp_path / "out").exists()


def test_the_passes_are_checked_with_the_path_loss_they_are_given(tmp_path, capsys):
    log, nb = reconcilable(tmp_path)
    for others in ([], ["--check-pace", "--pace", "movement"], ["--check-corners"]):
        command = ["--reconcile", str(log), str(nb), "--check-passes", *others]
        assert cli.main([*command, "--path-loss", "2"]) == 0
        assert "walked more than once" in capsys.readouterr().out


@pytest.mark.parametrize(
    "flags",
    [
        ["--pace", "clock"],
        ["--check-pace"],
        ["--check-passes"],
        ["--path-loss", "2"],
        ["--csv", "out.csv"],
        ["--scans"],
        ["--scans", "--csv", "out.csv"],
        ["--geojson", "out.geojson"],
    ],
)
def test_reconcile_flags_without_reconcile_are_an_error(flags, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert "only meaningful together with --reconcile" in err
    for flag in (f for f in flags if f.startswith("--")):
        assert flag in err


# --- what is kept and is not the one to use ---------------------------------------


@pytest.mark.parametrize("one", cli.RELEGATED, ids=lambda one: one.value)
def test_a_relegated_option_says_so_when_it_is_used_and_not_when_it_is_compared(
    one, tmp_path, capsys
):
    log, nb, mapa = mapped(tmp_path)
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    chosen = [one.flag, one.value]
    if one.flag == "--pace":
        use = ["--reconcile", str(log), str(nb)]
        comparisons = [[*use, "--check-pace"], [*use, "--check-passes"]]
    else:
        use = ["--locate", str(log), "--map", str(mapa), "--voice", "none"]
        comparisons = [["--check-map", "--map", str(mapa)]]
    capsys.readouterr()
    assert cli.main(use) == 0
    assert capsys.readouterr().err == ""  # the default has nothing to say
    assert cli.main([*use, *chosen]) == 0
    heard = capsys.readouterr()
    # Beside the report and never in it, so that one sent to a file is the same report.
    assert heard.err == f"note: {one.flag} {one.value} is {one.kind}: {one.why}\n"
    assert "note:" not in heard.out
    for comparison in comparisons:
        assert cli.main([*comparison, *chosen]) == 0
        assert capsys.readouterr().err == ""


@pytest.mark.parametrize("one", cli.RELEGATED, ids=lambda one: one.value)
def test_a_relegated_option_is_labelled_wherever_it_is_offered(one):
    # The help, the README and the manual were three places to forget one of them in.
    (offered,) = [
        action for action in cli.build_parser()._actions if one.flag in action.option_strings
    ]
    default, other = offered.choices
    assert other == one.value and one.kind in ("legacy", "experimental")
    assert f"'{one.value}' ({one.kind})" in offered.help
    assert f"(default: {default})" in offered.help
    for page in ("README.md", "docs/cli.md"):
        rows = (Path(__file__).parents[1] / page).read_text(encoding="utf-8").splitlines()
        labelled = f"| `{one.flag} {one.value}` | {one.kind} | `{default}` |"
        assert sum(row.startswith(labelled) for row in rows) == 1, page


def test_the_library_does_by_default_what_the_command_does():
    # `--along levels` became the command's default in 0.12.0, and `check_map` went on
    # measuring the way it had taken the place of.
    asked = cli.build_parser().parse_args([])
    for functions, name, default in (
        ((reconcile, add_to_map, check_passes), "by_movement", asked.pace == "movement"),
        ((check_map, format_map_check, LiveRun, Rerun, check_run), "along", asked.along),
        (
            (check_map, format_map_check, locate_sequence, follow, LiveRun, Rerun, check_run),
            "by_rarity",
            asked.weigh != "alike",
        ),
        (
            (check_map, locate_sequence, follow, LiveRun, Rerun, check_run),
            "by_signal",
            asked.match == "signal",
        ),
        ((locate_sequence, follow, LiveRun, Rerun, check_run), "sequence", asked.sequence),
        ((LiveRun, Rerun, check_run), "travel", cli.travel_of(asked)),
        ((Rerun, check_run), "paced", asked.walking_pace),
    ):
        for function in functions:
            assert inspect.signature(function).parameters[name].default == default, function


def test_the_assistant_says_it_before_its_menu(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main(["--assistant", "--along", "matches", "--no-log-every-scan"]) == 2
    first, second = capsys.readouterr().err.splitlines()
    assert first.startswith("note: --along matches is legacy")
    assert second.startswith("note: --no-log-every-scan leaves the scans out")


@pytest.mark.parametrize("command", [[], ["--preflight"], ["--button", "list"]])
def test_a_walk_with_no_scans_in_its_log_is_said_before_it_is_walked(command, monkeypatch, capsys):
    # A log like that gives `--reconcile` and `--map-add` nothing to place, and it was
    # found out at home.
    for run in ("run_walk", "run_preflight_command"):
        monkeypatch.setattr(cli, run, lambda args: 0)
    monkeypatch.setattr(cli, "list_input_devices", list)
    assert cli.main(command) == 0
    assert capsys.readouterr().err == ""
    assert cli.main([*command, "--no-log-every-scan"]) == 0
    walking = command != ["--button", "list"]
    assert ("cannot be reconciled or added to a map" in capsys.readouterr().err) is walking


# --- the headset button -----------------------------------------------------------


class ButtonFakeMonitor:
    marks = 0
    used = None

    def __init__(self, **kwargs):
        self.voice = kwargs["voice"]

    def resume_from_log(self):
        return 0

    def use_button(self, marker):
        ButtonFakeMonitor.used = marker

    def close(self, timeout=5.0):
        self.closed = True

    def scan_networks_loop(self, cycles=0):
        pass


def spoken(voice):
    """What a BackgroundVoice with no engine was asked to say: it prints instead."""
    return voice


def test_button_list_prints_the_devices_and_exits(monkeypatch, capsys):
    from pathlib import Path

    from enodia.button import InputDevice

    monkeypatch.setattr(
        cli,
        "list_input_devices",
        lambda: [
            InputDevice(
                Path("/dev/input/event0"), "AT Translated Set 2 keyboard", frozenset({30, 164})
            ),
            InputDevice(Path("/dev/input/event5"), "Some Mouse", frozenset({272})),
        ],
    )
    assert cli.main(["--button", "list"]) == 0
    out = capsys.readouterr().out
    assert "/dev/input/event0\tAT Translated Set 2 keyboard\tmedia keys" in out
    assert "/dev/input/event5\tSome Mouse\t\n" in out


def test_button_off_means_no_marker(monkeypatch):
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off"]) == 0
    assert ButtonFakeMonitor.used is None
    assert cli.make_button("off") is None


def test_button_auto_with_nothing_found_says_so(monkeypatch, capsys):
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    monkeypatch.setattr(cli, "find_button_devices", list)
    assert cli.main(["--voice", "none"]) == 0
    out = capsys.readouterr().out
    assert "Button: no input device with media keys. Without one, crossings go in the" in out
    assert "> No headset button\n" in out and ButtonFakeMonitor.used is None


def test_button_auto_listens_to_what_it_finds(monkeypatch, capsys, tmp_path):
    import os

    from enodia.button import InputDevice

    fifo = tmp_path / "event7"
    os.mkfifo(fifo)
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    monkeypatch.setattr(
        cli, "find_button_devices", lambda: [InputDevice(fifo, "Headset", frozenset({164}))]
    )
    assert cli.main(["--voice", "none"]) == 0
    out = capsys.readouterr().out
    assert f"Button: {fifo}" in out and "Button ready" in out
    assert ButtonFakeMonitor.used is not None and ButtonFakeMonitor.used.paths == [fifo]
    ButtonFakeMonitor.used.close()


@pytest.mark.parametrize(
    ("found", "refused", "said", "printed"),
    [
        ("keyboard", "", "No headset button", "no headset button, only keyboard keys: "),
        # Not for want of a permission, which nobody needs for the keyboard.
        ("keyboard", "keyboard", "No headset button", "no headset button, only keyboard keys: "),
        ("keyboard headset", "headset", "Button unavailable", "no permission to read "),
        ("keyboard headset", "keyboard headset", "Button unavailable", "no permission to read "),
        ("keyboard headset", "keyboard", "Button ready", ""),
        ("keyboard headset", "", "Button ready", ""),
    ],
)
def test_the_button_a_walk_says_is_ready_is_a_headsets(
    monkeypatch, capsys, tmp_path, found, refused, said, printed
):
    import os

    from enodia.button import LETTER_KEYS, InputDevice

    devices = {
        "keyboard": InputDevice(tmp_path / "event3", "Keys", LETTER_KEYS | {164}, 0x11),
        "headset": InputDevice(tmp_path / "event13", "Buds (AVRCP)", frozenset({164}), 0x05),
    }
    for one in devices.values():
        os.mkfifo(one.path)
    closed = [devices[name].path for name in refused.split()]
    really_open = os.open

    def open_the_rest(path, flags, *more, **others):
        if path in closed:
            raise PermissionError(13, "Permission denied")
        return really_open(path, flags, *more, **others)

    monkeypatch.setattr(os, "open", open_the_rest)
    monkeypatch.setattr(cli, "find_button_devices", lambda: [devices[n] for n in found.split()])
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    ButtonFakeMonitor.used = None
    assert cli.main(["--voice", "none", "--log", str(tmp_path / "walk.jsonl")]) == 0
    out = capsys.readouterr().out
    phrases = ("Button ready", "Button unavailable", "No headset button")
    assert [one for one in phrases if f"> {one}\n" in out] == [said]
    (line,) = [one for one in out.splitlines() if one.startswith("Button: ")]
    assert line.startswith(f"Button: {printed}{tmp_path}")
    # What is to be read by a command is followed by the command, and nothing else is.
    assert ("enodia --preflight --fix" in out) == (said == "Button unavailable")
    # The keyboard's play key marks a crossing all the same, where it can be read.
    assert (ButtonFakeMonitor.used is None) == (set(found.split()) == set(refused.split()))
    if ButtonFakeMonitor.used is not None:
        ButtonFakeMonitor.used.close()


def test_button_path_takes_any_key(monkeypatch, capsys, tmp_path):
    import os

    fifo = tmp_path / "event3"
    os.mkfifo(fifo)
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    monkeypatch.setattr(cli, "list_input_devices", list)
    assert cli.main(["--voice", "none", "--button", str(fifo)]) == 0
    assert ButtonFakeMonitor.used.keys is None
    ButtonFakeMonitor.used.close()


def test_button_without_permission_is_announced(monkeypatch, capsys, tmp_path):
    really_open = os.open

    def refuse(path, *how, **more):
        if str(path) == str(tmp_path / "event0"):
            raise PermissionError(13, "Permission denied")
        return really_open(path, *how, **more)

    monkeypatch.setattr(os, "open", refuse)
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    monkeypatch.setattr(cli, "list_input_devices", list)
    assert cli.main(["--voice", "none", "--button", str(tmp_path / "event0")]) == 0
    out = capsys.readouterr().out
    assert f"Button: no permission to read {tmp_path / 'event0'}. Without it, crossings" in out
    assert "> Button unavailable\n" in out and ButtonFakeMonitor.used is None


def test_button_path_that_does_not_exist_is_announced(monkeypatch, capsys, tmp_path):
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    monkeypatch.setattr(cli, "list_input_devices", list)
    assert cli.main(["--voice", "none", "--button", str(tmp_path / "nope")]) == 0
    out = capsys.readouterr().out
    assert "Could not open" in out and "> Button unavailable\n" in out


def test_a_button_named_by_its_path_is_known_for_what_it_is(monkeypatch, tmp_path):
    from enodia.button import InputDevice

    # As the preflight goes by, which never has the keyboard read, whoever names it.
    device = InputDevice(tmp_path / "event13", "JBL TUNE760NC (AVRCP)", frozenset({164}), 5)
    device.path.touch()
    (tmp_path / "headset").symlink_to(device.path)
    monkeypatch.setattr(cli, "list_input_devices", lambda: [device])
    for name in ("event13", "headset"):
        button = cli.make_button(str(tmp_path / name))
        assert button.described == {device.path: device} and button.keys is None
    other = cli.make_button(str(tmp_path / "hidraw3"))
    assert other.paths == [tmp_path / "hidraw3"] and other.described == {}


@pytest.fixture
def went(monkeypatch):
    """What becomes of a run and of the laptop meanwhile, in the order that it does."""
    went = []

    @contextmanager
    def kept_awake():
        went.append("kept awake")
        try:
            yield
        finally:
            went.append("let go")

    monkeypatch.setattr(cli, "kept_awake", kept_awake)
    return went


def test_a_walk_keeps_the_laptop_awake_until_it_ends(monkeypatch, capsys, went):
    class Walking(ButtonFakeMonitor):
        def scan_networks_loop(self, cycles=0):
            went.append("walked")
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "WifiMonitor", Walking)
    assert cli.main(["--voice", "none", "--button", "off"]) == 0
    assert went == ["kept awake", "walked", "let go"]
    out = capsys.readouterr().out
    assert "Lid: Enodia keeps the laptop awake while it runs, with its lid shut too\n" in out
    assert "may suspend" not in out and "Stopped." in out


@pytest.mark.parametrize(("setting", "aloud"), [(None, True), ("suspend", True), ("ignore", False)])
def test_a_walk_that_cannot_keep_the_laptop_awake_says_what_its_lid_does(
    monkeypatch, capsys, setting, aloud
):
    # Over SSH it cannot, and that matters only where logind was not told to leave the lid be.
    from enodia import preflight

    monkeypatch.setattr(cli, "kept_awake", lambda: nullcontext("Access denied"))
    monkeypatch.setattr(preflight, "lid_switch_setting", lambda **kw: (setting, ()))
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off"]) == 0
    out = capsys.readouterr().out
    assert "Lid: " in out and ("(Access denied)" in out) is aloud
    assert ("> Closing the lid may suspend the laptop\n" in out) is aloud


def test_geojson_from_the_command_line(tmp_path, capsys):
    log, nb = reconcilable(tmp_path)
    out = tmp_path / "walk.geojson"
    assert cli.main(["--reconcile", str(log), str(nb), "--geojson", str(out)]) == 0
    assert f"GeoJSON written to {out}" in capsys.readouterr().out
    assert out.read_text().startswith("{")


def test_a_network_named_with_half_of_a_pair_keeps_no_walk_from_a_map_or_a_file(tmp_path, capsys):
    # A line of JSON may spell out one of a pair and not the other, and the name read
    # there was text that no file takes. The map was not added to and the GeoJSON
    # stopped at the name, and each said so in the words of Python.
    log, nb = reconcilable(tmp_path)
    log.write_text(log.read_text().replace('"ssid": "A"', '"ssid": "caf\\ud83d"'))
    assert log.read_text().count("caf\\ud83d") == 2
    out, mapa = tmp_path / "walk.geojson", tmp_path / "map.jsonl"
    assert cli.main(["--reconcile", str(log), str(nb), "--geojson", str(out)]) == 0
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    capsys.readouterr()
    assert "caf\ufffd" in out.read_text(encoding="utf-8")
    assert "caf\ufffd" in mapa.read_text(encoding="utf-8")


def test_the_default_log_is_one_file_per_outing(monkeypatch, capsys, tmp_path):
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert cli.main(["--voice", "none", "--button", "off"]) == 0
    out = capsys.readouterr().out
    assert "New outing: " in out and str(tmp_path / "xdg" / "enodia") in out
    assert cli.build_parser().parse_args([]).log is None


def test_an_explicit_log_is_used_as_given(monkeypatch, capsys, tmp_path):
    created = {}

    class Recording(ButtonFakeMonitor):
        def __init__(self, **kwargs):
            created.update(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(cli, "WifiMonitor", Recording)
    assert (
        cli.main(["--voice", "none", "--button", "off", "--log", str(tmp_path / "mine.jsonl")]) == 0
    )
    assert created["log"].path == tmp_path / "mine.jsonl"
    assert "New outing" not in capsys.readouterr().out


def test_preflight_from_the_command_line(monkeypatch, capsys, tmp_path):
    from enodia import preflight

    monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", lambda i: None)
    monkeypatch.setattr(
        preflight.ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan([1, 2], None),
    )
    monkeypatch.setattr(
        preflight.ifpeek, "wifi_daemon", lambda card: preflight.ifpeek.WifiDaemon("iwd", card, True)
    )
    monkeypatch.setattr(preflight, "battery", lambda *a: (80, "Discharging"))
    code = cli.main(
        ["--preflight", "--voice", "none", "--button", "off", "--log", str(tmp_path / "l.jsonl")]
    )
    out = capsys.readouterr().out
    assert code == 0 and "Ready to go." in out
    assert "WARN  voice" in out and "OK    button      off" in out
    # The walk sweeps the busy channels unless told otherwise, so its daemon is asked about.
    assert "wlan0: iwd in developer mode sweeps the channels it is asked for" in out

    monkeypatch.setattr(preflight, "battery", lambda *a: (5, "Discharging"))
    code = cli.main(["--preflight", "--voice", "none", "--button", "off"])
    out = capsys.readouterr().out
    assert code == 1 and "Do not go: battery." in out and "new outing: " in out


def test_color_only_on_a_terminal_and_never_with_no_color(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: False)
    assert not cli.use_color()
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: True)
    assert cli.use_color()
    monkeypatch.setenv("NO_COLOR", "1")
    assert not cli.use_color()
    monkeypatch.setenv("NO_COLOR", "")  # present but empty counts as unset
    assert cli.use_color()


def test_dir_puts_one_file_per_outing_where_asked(monkeypatch, capsys, tmp_path):
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    outings = tmp_path / "paseos"
    assert cli.main(["--voice", "none", "--button", "off", "--dir", str(outings)]) == 0
    out = capsys.readouterr().out
    assert f"New outing: {outings}/" in out and out.split("New outing: ")[1].startswith(
        str(outings)
    )
    assert outings.is_dir()


def test_log_and_dir_are_exclusive(tmp_path, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--log", str(tmp_path / "a.jsonl"), "--dir", str(tmp_path)])
    assert stopped.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_preflight_checks_the_directory_asked_for(monkeypatch, capsys, tmp_path):
    from enodia import preflight

    monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", lambda i: None)
    monkeypatch.setattr(
        preflight.ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan([1], None),
    )
    monkeypatch.setattr(
        preflight.ifpeek, "wifi_daemon", lambda card: preflight.ifpeek.WifiDaemon("iwd", card, True)
    )
    monkeypatch.setattr(preflight, "battery", lambda *a: (80, "Discharging"))
    outings = tmp_path / "paseos"
    assert (
        cli.main(["--preflight", "--voice", "none", "--button", "off", "--dir", str(outings)]) == 0
    )
    assert f"new outing: {outings}/" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("flags", "every"),
    [
        (["--say-time-every", "30"], 30.0),
        # With no number, every five minutes, and the flag after it is still a flag.
        (["--say-time-every"], 300.0),
        # Without the flag, no beat: the time is the per-cycle status.
        ([], 0),
    ],
)
def test_say_time_every_is_passed_in_seconds(monkeypatch, flags, every):
    created = {}

    class FakeMonitor(ButtonFakeMonitor):
        def __init__(self, **kwargs):
            created.update(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off", *flags, "--quiet"]) == 0
    assert created["say_time_every"] == every and created["quiet"] is True


def test_no_hour_is_passed_and_contradicts_a_beat(monkeypatch, capsys):
    created = {}

    class FakeMonitor(ButtonFakeMonitor):
        def __init__(self, **kwargs):
            created.update(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off", "--quiet", "--no-hour"]) == 0
    assert created["speak_time"] is False and created["quiet"] is True

    for beat in (["--say-time-every", "30"], ["--say-time-every"]):
        with pytest.raises(SystemExit) as stopped:
            cli.main(["--voice", "none", "--button", "off", "--no-hour", *beat])
        assert stopped.value.code == 2
        assert "contradict" in capsys.readouterr().err


def test_resume_continues_a_recent_log_and_the_default_does_not(monkeypatch, capsys, tmp_path):
    import os
    import time

    outings = tmp_path / "paseos"
    outings.mkdir()
    recent = outings / "2026-09-14T17-00-00.jsonl"
    recent.write_text("{}\n")
    os.utime(recent, times=(time.time() - 60,) * 2)  # written a minute ago
    ButtonFakeMonitor.used = None
    monkeypatch.setattr(cli, "WifiMonitor", ButtonFakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off", "--dir", str(outings)]) == 0
    out = capsys.readouterr().out
    assert "New outing: " in out and str(recent) not in out
    assert cli.main(["--voice", "none", "--button", "off", "--dir", str(outings), "--resume"]) == 0
    assert f"Continuing {recent}" in capsys.readouterr().out


# --- the fingerprint map ------------------------------------------------------


def mapped(tmp_path):
    """A log walked down a block and back, its notebook, and where the map goes."""
    log = tmp_path / "paseo.jsonl"
    log.write_text(
        "".join(
            f'{{"time": "2026-09-05T17:0{minute}:00-03:00", "event": "scan", "networks": ['
            f'{{"ssid": "Casa", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": {dbm}}}, '
            f'{{"ssid": "Bar", "bssid": "aa:bb:cc:dd:ee:02", "signal_dbm": -70}}]}}\n'
            for minute, dbm in [(1, -40), (3, -70), (5, -70), (7, -40)]
        )
    )
    nb = tmp_path / "libreta.txt"
    nb.write_text("17:00 Alfa @ -34.90, -56.200\n17:04 Bravo @ -34.90, -56.198\n17:08 Alfa\n")
    return log, nb, tmp_path / "mapa.jsonl"


def test_map_add_says_how_many_it_added_and_refuses_the_same_outing_twice(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    assert "4 fingerprints from the outing of 2026-09-05T17:01:00-03:00 added" in (
        capsys.readouterr().out
    )
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    assert "is already in" in capsys.readouterr().out


def test_map_add_refuses_an_outing_again_after_its_first_crossing_moved(tmp_path, capsys):
    # The same walk reconciled against a notebook whose first crossing was put
    # right. Its name in the map begins with when the first placed scan was
    # taken, so it came out with another name and went in a second time.
    log, nb, mapa = mapped(tmp_path)
    log.write_text(
        "".join(
            json.dumps({**json.loads(line), "outing": "3f9a2b10"}) + "\n"
            for line in log.read_text().splitlines()
        )
    )
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    assert "4 fingerprints from the outing of 2026-09-05T17:01:00-03:00/3f9a2b10 added" in (
        capsys.readouterr().out
    )
    nb.write_text("17:02 Alfa @ -34.90, -56.200\n17:04 Bravo @ -34.90, -56.198\n17:08 Alfa\n")
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    assert (
        f"The outing of 2026-09-05T17:01:00-03:00/3f9a2b10 is already in {mapa}: nothing added."
    ) in capsys.readouterr().out
    assert len(read_map(mapa)) == 4


def test_map_add_says_when_no_scan_fell_between_two_crossings(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    nb.write_text("19:00 Alfa\n19:10 Bravo\n")  # another hour altogether
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)]) == 0
    assert "no scan of that log fell between two crossings" in capsys.readouterr().out


def test_map_add_reports_errors_like_reconcile(tmp_path, capsys):
    _, nb, mapa = mapped(tmp_path)
    code = cli.main(["--map-add", str(tmp_path / "no-existe.jsonl"), str(nb), "--map", str(mapa)])
    assert code == 1 and "error:" in capsys.readouterr().err


def test_map_add_takes_the_pace_flag_reconcile_takes(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    assert cli.main(["--map-add", str(log), str(nb), "--map", str(mapa), "--pace", "clock"]) == 0
    assert "fingerprints from the outing" in capsys.readouterr().out


def test_locate_from_a_log_prints_and_speaks_where_you_are(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    capsys.readouterr()
    assert cli.main(["--locate", str(log), "--map", str(mapa), "--voice", "none"]) == 0
    out = capsys.readouterr().out
    assert "You are " in out and "2 walks agree, best similarity" in out
    assert "Say (Silent: False) > Alfa to Bravo" in out or "Say (Silent: False) > Alfa" in out


@pytest.mark.parametrize(
    "how", [["--locate"], ["--locate", "--watch", "-t", "0", "--cycles", "1"], ["--locate", "LOG"]]
)
def test_locate_refuses_a_map_that_does_not_exist_before_touching_the_radio(how, tmp_path, capsys):
    # "Not on the map" is a sentence about the street. A path with a typo in it
    # used to get that answer, every cycle of a --watch, for ever. The radio is
    # never asked: the conftest would refuse it, and the refusal would be a
    # traceback rather than this error.
    log, _, _ = mapped(tmp_path)
    flags = [str(log) if flag == "LOG" else flag for flag in how]
    code = cli.main([*flags, "--map", str(tmp_path / "dolores-mpa.jsonl"), "--voice", "none"])
    assert code == 1
    out, err = capsys.readouterr()
    assert "no such map" in err and "--map-add" in err and "dolores-mpa.jsonl" in err
    assert "Not on the map" not in out


def test_locate_says_plainly_when_you_are_not_on_the_map(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    capsys.readouterr()
    elsewhere = tmp_path / "otra-ciudad.jsonl"
    elsewhere.write_text(
        '{"time": "2026-09-05T17:01:00-03:00", "event": "scan", "networks": '
        '[{"ssid": "Lejos", "bssid": "ff:ee:dd:cc:bb:aa", "signal_dbm": -50}]}\n'
    )
    assert cli.main(["--locate", str(elsewhere), "--map", str(mapa), "--voice", "none"]) == 0
    out = capsys.readouterr().out
    assert "Not on the map" in out and "Say (Silent: False) > Not on the map" in out


def test_locate_reports_a_log_it_cannot_read(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])  # the map has to exist first
    capsys.readouterr()
    code = cli.main(["--locate", str(tmp_path / "no-existe.jsonl"), "--map", str(mapa)])
    err = capsys.readouterr().err
    assert code == 1 and "error:" in err and "no-existe.jsonl" in err and "no such map" not in err


def test_locate_scans_live_when_given_no_log(monkeypatch, tmp_path, capsys):
    from enodia import fingerprint

    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    capsys.readouterr()
    monkeypatch.setattr(fingerprint.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    in_view = [
        AccessPoint("Casa", "aa:bb:cc:dd:ee:01", 2412, -40, 80, "psk", False),
        AccessPoint("Bar", "aa:bb:cc:dd:ee:02", 2412, -70, 40, "psk", False),
    ]
    monkeypatch.setattr(
        fingerprint.ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan(in_view, frozenset({2412})),
    )
    assert cli.main(["--locate", "--map", str(mapa), "--voice", "none", "-i", "wlan0"]) == 0
    assert "You are " in capsys.readouterr().out


def two_streets(tmp_path):
    """A map of two stretches that hear different networks, written as a map file is."""
    rows = [
        (
            "Alfa",
            "Bravo",
            0.2,
            "a#0",
            [("Casa", "aa:bb:cc:dd:ee:01"), ("Kiosco", "aa:bb:cc:dd:ee:03")],
        ),
        (
            "Alfa",
            "Bravo",
            0.8,
            "a#0",
            [("Casa", "aa:bb:cc:dd:ee:01"), ("Pan", "aa:bb:cc:dd:ee:04")],
        ),
        ("Charlie", "Delta", 0.5, "c#0", [("Bar", "aa:bb:cc:dd:ee:02")]),
    ]
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_text(
        "".join(
            json.dumps(
                {
                    "outing": walk.split("#")[0],
                    "walk": walk,
                    "from": name_from,
                    "to": name_to,
                    "fraction": fraction,
                    "length_m": 100.0,
                    "networks": [
                        {"ssid": ssid, "bssid": bssid, "signal_dbm": -60} for ssid, bssid in nets
                    ],
                }
            )
            + "\n"
            for name_from, name_to, fraction, walk, nets in rows
        )
    )
    return mapa


def cycles_in(log):
    """The cycles of a run that was followed, as its log has them: the scan of each, or what
    says that none could be taken. What the run said after each scan is beside them."""
    return [one for one in read_log(log) if one.event != "answer"]


def heard(*names):
    """What a fake radio hears: access points by the names two_streets uses."""
    addresses = {
        "Casa": "aa:bb:cc:dd:ee:01",
        "Bar": "aa:bb:cc:dd:ee:02",
        "Kiosco": "aa:bb:cc:dd:ee:03",
        "Pan": "aa:bb:cc:dd:ee:04",
    }
    return [AccessPoint(name, addresses[name], 2412, -60, 60, "psk", False) for name in names]


def watching(monkeypatch, views, switches=None, swept=None, every=None):
    """A radio that answers each cycle with the next view, and a switch that may be off.

    `swept` is what every one of its scans says it swept, and None a radio that cannot say.
    `every` is how many seconds each scan takes by the run's clock, and None the clock left
    alone, by which these runs are over in an instant.
    """
    from enodia import fingerprint

    answers = iter(views)
    flips = iter(switches or [])
    now = [0.0]

    def scan(interface=None, fresh=False, frequencies=None):
        now[0] += every or 0.0
        return WifiScan(next(answers), swept)

    monkeypatch.setattr(fingerprint.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: next(flips, None))
    monkeypatch.setattr(fingerprint.ifpeek, "wifi_scan", scan)
    # A view with nothing in it is a street gone quiet: the daemon has the card it scans with.
    if every is not None:
        monkeypatch.setattr(cli.time, "monotonic", lambda: now[0])


# Each scan's answer as it comes: what these tests say is what the run prints
# and speaks, and keeping it to a walking pace has tests of its own. And every
# channel each scan, which is what the fakes of these tests sweep: the rounds of
# the default, --sweep busy, have tests of their own too, further down.
WATCH = [
    "--locate",
    "--watch",
    "--voice",
    "none",
    "-i",
    "wlan0",
    "-t",
    "0",
    "--no-walking-pace",
    "--sweep",
    "all",
]


def test_locate_watch_prints_every_scan_and_speaks_what_changes(monkeypatch, tmp_path, capsys):
    # Along Alfa-Bravo, then off the map for three scans, then onto
    # Charlie-Delta. A new stretch and the map losing or finding you are said
    # in full; another tenth of the way along the same stretch is said as a
    # status line.
    mapa = two_streets(tmp_path)
    views = [heard("Casa", "Kiosco"), heard("Casa", "Pan"), [], [], [], heard("Bar")]
    watching(monkeypatch, views, every=5.0)
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "6"]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    assert [line[10:] for line in lines] == [
        'between "Alfa" and "Bravo", 20% of the way',
        'between "Alfa" and "Bravo", 80% of the way',
        "not on the map",
        "not on the map",
        "not on the map",
        'between "Charlie" and "Delta", 50% of the way',
    ]
    said = [line.split("> ", 1)[1] for line in out.splitlines() if line.startswith("Say ")]
    assert said == [
        "Alfa to Bravo",
        "20 percent",
        "80 percent",
        "Not on the map",
        "Charlie to Delta",
        "50 percent",
    ]
    assert "Stopped." not in out


def test_a_watch_keeps_the_laptop_awake_until_it_ends(monkeypatch, tmp_path, capsys, went):
    from enodia import fingerprint

    watching(monkeypatch, [heard("Casa")] * 2)
    scan = fingerprint.ifpeek.wifi_scan
    monkeypatch.setattr(
        fingerprint.ifpeek, "wifi_scan", lambda *a, **kw: went.append("scanned") or scan(*a, **kw)
    )
    mapa = ["--map", str(two_streets(tmp_path))]
    assert cli.main([*WATCH, *mapa, "--cycles", "1"]) == 0
    assert went == ["kept awake", "scanned", "let go"]
    assert "Lid: Enodia keeps the laptop awake" in capsys.readouterr().out
    # A single scan is over before anybody could shut the lid.
    assert cli.main(["--locate", "--voice", "none", "-i", "wlan0", *mapa]) == 0
    assert went[3:] == ["scanned"] and "Lid:" not in capsys.readouterr().out


def test_a_watch_holds_its_answer_over_a_scan_or_two_that_match_nothing(
    monkeypatch, tmp_path, capsys
):
    # A round of a few channels can match nothing between two that match, and
    # the run said "Not on the map" and named the street again a second later.
    # Two such scans say nothing, the third in a row says you are lost, and a
    # run that has not placed you yet has nothing to hold. Every line printed
    # still says what its own scan found.
    mapa = two_streets(tmp_path)
    alfa = heard("Casa", "Kiosco")
    watching(monkeypatch, [[], alfa, [], [], alfa, [], [], [], heard("Bar")], every=5.0)
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "9"]) == 0
    out = capsys.readouterr().out
    lines = [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    here = 'between "Alfa" and "Bravo", 20% of the way'
    lost = "not on the map"
    charlie = 'between "Charlie" and "Delta", 50% of the way'
    assert lines == [lost, here, lost, lost, here, lost, lost, lost, charlie]
    said = [line.split("> ", 1)[1] for line in out.splitlines() if line.startswith("Say ")]
    assert said == [
        "Not on the map",
        "Alfa to Bravo",
        "20 percent",
        "Not on the map",
        "Charlie to Delta",
        "50 percent",
    ]


def test_at_a_scan_a_second_the_answer_is_held_for_five(monkeypatch, tmp_path, capsys):
    # Three scans in a row are over in no time there, so it takes five seconds of
    # them too. And the scans before a gap count: the first after it that matches
    # finds you again.
    mapa = two_streets(tmp_path)
    alfa = heard("Casa", "Kiosco")
    for misses, lost in ((4, 0), (5, 1)):
        watching(monkeypatch, [alfa, *[[]] * misses, alfa], every=1.0)
        flags = ["--map", str(mapa), "--cycles", str(misses + 2)]
        assert cli.main([*WATCH, *flags]) == 0
        out = capsys.readouterr().out
        assert out.count("> Not on the map") == lost
        assert out.count("> Alfa to Bravo") == 1 + lost


def test_a_watch_off_the_map_does_not_go_by_a_scan_that_matches_now_and_then(
    monkeypatch, tmp_path, capsys
):
    # A block past the last one of the map, a scan now and then still hears
    # enough of its routers for a place on it, and the page drew it there. One
    # scan in fifteen seconds is not enough to go by, and nor are two: the line
    # says what it found and that it is not, nothing is said, and the panel says
    # how far short it is. Back on the map, a third is.
    mapa = placed_streets(tmp_path)
    bar = heard("Bar")
    watching(monkeypatch, [*[[]] * 14, bar, [], bar, [], bar], every=1.0)
    drawn = []
    real = cli.live_map
    monkeypatch.setattr(
        cli, "live_map", lambda *a, **k: drawn.append((a[1], a[3], k["notes"])) or real(*a, **k)
    )
    flags = ["--map", str(mapa), "--cycles", "19", "--live-map", str(tmp_path / "vivo.html")]
    assert cli.main([*WATCH, *flags]) == 0
    out = capsys.readouterr().out
    lines = [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    charlie = 'between "Charlie" and "Delta", 50% of the way'
    lost = "not on the map"
    weak = f"{charlie}, not enough to go by"
    assert lines == [*[lost] * 14, weak, lost, weak, lost, charlie]
    said = [line.split("> ", 1)[1] for line in out.splitlines() if line.startswith("Say ")]
    assert said == ["Not on the map", "Charlie to Delta", "50 percent"]
    assert [found is None for found, *_ in drawn] == [True] * 18 + [False]
    assert all(headline.endswith(f"  {lost}") for _, headline, _ in drawn[:18])
    short = "The last 15 seconds match the map by {} on average, and it takes 18% to say where"
    assert drawn[13][2] == ["Scan 14: no networks heard"]
    assert drawn[14][2][1:] == [short.format("6%")]
    assert drawn[16][2][1:] == drawn[17][2][1:] == [short.format("13%")]


def test_a_blocked_radio_ends_the_hold_on_the_answer_before_it(monkeypatch, tmp_path, capsys):
    # The page greyed the answer while the radio was blocked, as the last place
    # known and not the current one. A scan after it that matches nothing does
    # not show it as current again: the map losing you is said at once.
    mapa = placed_streets(tmp_path)
    watching(monkeypatch, [heard("Casa", "Kiosco"), []], [None, "soft", None])
    drawn = []
    real = cli.live_map
    monkeypatch.setattr(cli, "live_map", lambda *a, **k: drawn.append(a[1]) or real(*a, **k))
    flags = ["--map", str(mapa), "--cycles", "3", "--live-map", str(tmp_path / "vivo.html")]
    assert cli.main([*WATCH, *flags]) == 0
    assert [found is None for found in drawn] == [False, True, True]
    out = capsys.readouterr().out
    said = [line.split("> ", 1)[1] for line in out.splitlines() if line.startswith("Say ")]
    assert said == [
        "Alfa to Bravo",
        "20 percent",
        "Radio blocked",
        "Scanning again",
        "Not on the map",
    ]


def test_locate_watch_says_a_corner_once_however_many_stretches_meet_there(
    monkeypatch, tmp_path, capsys
):
    # Down Rivera to Brito del Pino, five metres short of it, then five metres
    # past it on the next block, then halfway down that block. The corner is
    # said once, walking through it says nothing, and the block is said when
    # the walk is on it.
    brito, soca, bolivar = "Rivera y Brito del Pino", "Rivera y Soca", "Rivera y Bolívar"
    rows = [
        (soca, brito, 0.95, "s#0", "Casa"),
        (brito, bolivar, 0.05, "b#0", "Bar"),
        (brito, bolivar, 0.5, "b#1", "Pan"),
    ]
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_text(
        "".join(
            json.dumps(
                {
                    "outing": walk.split("#")[0],
                    "walk": walk,
                    "from": name_from,
                    "to": name_to,
                    "fraction": fraction,
                    "length_m": 100.0,
                    "networks": [{"ssid": ssid, "bssid": heard(ssid)[0].bssid, "signal_dbm": -60}],
                }
            )
            + "\n"
            for name_from, name_to, fraction, walk, ssid in rows
        )
    )
    watching(monkeypatch, [heard("Casa"), heard("Bar"), heard("Pan")])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "3"]) == 0
    out = capsys.readouterr().out
    lines = [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    assert lines == [
        f'at the corner of "{brito}"',
        f'at the corner of "{brito}"',
        f'between "{brito}" and "{bolivar}", 50% of the way',
    ]
    said = [line.split("> ", 1)[1] for line in out.splitlines() if line.startswith("Say ")]
    assert said == [brito, f"{brito} to {bolivar}", "50 percent"]


def test_locate_watch_keeps_the_run_through_a_blocked_radio(monkeypatch, tmp_path, capsys):
    # The second cycle finds the switch off. It costs that cycle and nothing
    # else: "Radio blocked" once, "Scanning again" when it comes back, and the
    # third scan is placed as the second scan of the run, not the first.
    mapa = two_streets(tmp_path)
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa", "Kiosco")], [None, "soft", None])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "3"]) == 0
    out = capsys.readouterr().out
    assert "Cannot scan: wlan0: radio soft blocked (rfkill)" in out
    assert out.count("Say (Silent: False) > Radio blocked") == 1
    assert out.count("Say (Silent: False) > Scanning again") == 1
    assert out.count('between "Alfa" and "Bravo", 20% of the way') == 2
    assert out.count("Say (Silent: False) > Alfa to Bravo") == 1  # the same place is not repeated


def test_locate_watch_records_every_cycle_to_the_log_it_is_given(monkeypatch, tmp_path, capsys):
    # One scan record per cycle, in the walk's format, and a scan_failed where
    # the radio was blocked, so the file can be located again afterwards and
    # says the same thing the run said as it happened. After each scan is what
    # the run said of it, and after a cycle with none there is nothing said.
    mapa = two_streets(tmp_path)
    log = tmp_path / "watch.jsonl"
    views = [heard("Casa", "Kiosco"), heard("Casa", "Pan")]
    watching(monkeypatch, views, [None, "soft", None], swept=frozenset({2412, 5180}))
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "3", "--log", str(log)]) == 0
    out = capsys.readouterr().out
    assert f"Recording scans to {log}" in out
    assert [(record.event, record.cycle) for record in read_log(log)] == [
        ("scan", 1),
        ("answer", 1),
        ("scan_failed", 2),
        ("scan", 3),
        ("answer", 3),
    ]
    records = cycles_in(log)
    assert records[1].reason == "wlan0: radio soft blocked (rfkill)"
    assert len({record.outing for record in records}) == 1
    assert [sorted(one.ssid for one in record.networks) for record in records] == [
        ["Casa", "Kiosco"],
        [],
        ["Casa", "Pan"],
    ]
    # And what each scan swept, as the walk's own log has it.
    assert [record.swept for record in records] == [{2412, 5180}, None, {2412, 5180}]
    live = [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    assert cli.main(["--locate", str(log), "--map", str(mapa), "--voice", "none"]) == 0
    assert live[-1] in capsys.readouterr().out


def test_the_log_of_a_run_says_which_map_it_had_and_how_it_went_about_it(
    monkeypatch, tmp_path, capsys
):
    # On its first scan, in the words of the command, so that the run can be gone through
    # again as it was. The map by its name and by the bytes it was read out of, since it
    # is another map, under the same name, once an outing is added to it.
    mapa, log = two_streets(tmp_path), tmp_path / "watch.jsonl"
    as_it_was = hashlib.sha256(mapa.read_bytes()).hexdigest()
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa", "Pan")])
    how = ["--travel", "bicycle", "--sequence", "path", "--weigh", "alike"]
    kept = ["--map", str(mapa), "--cycles", "2", "--log", str(log)]
    assert cli.main([*WATCH, *kept, *how]) == 0
    first, second = cycles_in(log)
    assert first.ways == {
        "map": {"file": "mapa.jsonl", "sha256": as_it_was},
        "travel": "bicycle",
        "max_speed": None,
        "walking_pace": False,
        "along": "levels",
        "match": "networks",
        "weigh": "alike",
        "sequence": "path",
    }
    assert second.ways is None
    # A map that has been added to since is said to be another.
    with mapa.open("a") as more:
        more.write(mapa.read_text().splitlines(True)[0])
    watching(monkeypatch, [heard("Casa", "Kiosco")])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "1", "--log", str(log)]) == 0
    capsys.readouterr()
    later = cycles_in(log)[2].ways
    assert later["map"] == {
        "file": "mapa.jsonl",
        "sha256": hashlib.sha256(mapa.read_bytes()).hexdigest(),
    }
    assert later["map"]["sha256"] != as_it_was and later["travel"] == "foot"


def test_every_word_the_command_takes_for_a_way_is_the_word_its_log_says():
    parser = cli.build_parser()
    words = {
        "--travel": ["foot", "bicycle", "car", "auto"],
        "--along": ["levels", "matches"],
        "--match": ["networks", "signal"],
        "--weigh": ["rarity", "alike"],
        "--sequence": ["tie", "path"],
    }
    # Every one the command knows, and no other.
    takes = {one.option_strings[0]: list(one.choices) for one in parser._actions if one.choices}
    assert {flag: takes[flag] for flag in words} == words
    for flag, known in words.items():
        for word in known:
            said = ways_to_json(cli.ways_of(parser.parse_args([flag, word])))
            assert said[flag.lstrip("-")] == word
            assert ways_from_json(said) == cli.ways_of(parser.parse_args([flag, word]))
    slower = ways_to_json(cli.ways_of(parser.parse_args(["--travel", "car", "--max-speed", "9"])))
    assert (slower["travel"], slower["max_speed"]) == ("car", 9.0)
    assert (
        ways_to_json(cli.ways_of(parser.parse_args(["--no-walking-pace"])))["walking_pace"] is False
    )


def test_what_a_run_said_after_each_scan_is_in_its_log(monkeypatch, tmp_path, capsys):
    # On the map, held over four scans that match nothing with the answer further off at
    # each, lost, twice a match that is not enough to go by, and on the map again: what
    # each scan matched, and where the run had somebody after it.
    mapa, log = placed_streets(tmp_path), tmp_path / "watch.jsonl"
    alfa, bar = heard("Casa", "Kiosco"), heard("Bar")
    watching(monkeypatch, [alfa, *[[]] * 15, bar, [], bar, [], bar], every=1.0)
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "21", "--log", str(log)]) == 0
    out = capsys.readouterr().out
    answers = [one for one in read_log(log) if one.event == "answer"]
    assert [one.cycle for one in answers] == list(range(1, 22))
    said = [one.said for one in answers]
    here = {
        "from": "Alfa",
        "to": "Bravo",
        "fraction": 0.2,
        "lat": -34.906,
        "lon": -56.19,
        "length_m": 100.0,
        "score": 1.0,
        "within_m": 10.0,
        "uncertain": False,
    }
    there = {**here, "from": "Charlie", "to": "Delta", "fraction": 0.5, "lon": -56.1892}
    nowhere = {"found": None, "shown": None}
    assert said[0] == {"found": here, "shown": here}
    assert said[1:5] == [
        {"found": None, "shown": {**here, "within_m": off}} for off in (12.5, 15.0, 17.5, 20.0)
    ]
    assert said[5:16] == [nowhere] * 11
    assert said[16:] == [
        {"found": there, "shown": None},
        nowhere,
        {"found": there, "shown": None},
        nowhere,
        {"found": there, "shown": there},
    ]
    # Which is what each line of the run said, in its own words.
    lines = [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    charlie = 'between "Charlie" and "Delta", 50% of the way'
    assert lines[16:] == [
        f"{charlie}, not enough to go by",
        "not on the map",
        f"{charlie}, not enough to go by",
        "not on the map",
        charlie,
    ]
    # An answer is given when it is worked out, which is after its scan was written.
    scans = cycles_in(log)
    assert all(scan.time <= answer.time for scan, answer in zip(scans, answers, strict=True))


def test_a_scan_is_in_the_log_before_anything_is_made_of_it(monkeypatch, tmp_path, capsys):
    # Which is what an answer is a record of its own for. A run that stops while it
    # works out an answer leaves the scan it was working on, to be gone through again.
    mapa, log = two_streets(tmp_path), tmp_path / "watch.jsonl"
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa", "Pan"), heard("Casa")])
    there, real = [], LiveRun._heard

    def taken_in(self, scan):
        # The first thing a run does with a scan.
        there.append([(one.event, one.cycle) for one in read_log(log)])
        if len(there) == 2:
            raise KeyboardInterrupt
        return real(self, scan)

    monkeypatch.setattr(LiveRun, "_heard", taken_in)
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "3", "--log", str(log)]) == 0
    assert "Stopped." in capsys.readouterr().out
    assert there == [[("scan", 1)], [("scan", 1), ("answer", 1), ("scan", 2)]]
    assert [(one.event, one.cycle) for one in read_log(log)] == there[-1]


def test_a_map_whose_name_no_file_takes_does_not_keep_the_scans_out_of_the_log(
    monkeypatch, tmp_path, capsys
):
    # Named in another encoding than the terminal's, which is a name all the same. The
    # scan that says which map it was is written, with a mark where the letter was.
    mapa, log = tmp_path / "ma\udcf1ana.jsonl", tmp_path / "watch.jsonl"
    two_streets(tmp_path).rename(mapa)
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa", "Pan")])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "2", "--log", str(log)]) == 0
    capsys.readouterr()
    first, second = cycles_in(log)
    assert first.ways["map"]["file"] == "ma\ufffdana.jsonl" and second.ways is None
    assert first.ways["map"]["sha256"] == hashlib.sha256(mapa.read_bytes()).hexdigest()


def test_locate_watch_writes_nothing_without_a_log(monkeypatch, tmp_path, capsys):
    mapa = two_streets(tmp_path)
    watching(monkeypatch, [heard("Bar")])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "1"]) == 0
    assert "Recording" not in capsys.readouterr().out
    assert sorted(path.name for path in tmp_path.rglob("*.jsonl")) == ["mapa.jsonl"]


def test_locate_watch_stops_when_it_cannot_write_its_log(monkeypatch, tmp_path, capsys):
    mapa = two_streets(tmp_path)
    watching(monkeypatch, [heard("Bar")])
    log = tmp_path / "missing" / "watch.jsonl"
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "1", "--log", str(log)]) == 1
    assert "error:" in capsys.readouterr().err


def test_locate_watch_refuses_a_log_directory(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main([*WATCH, "--dir", "somewhere"])
    assert stopped.value.code == 2
    assert "--dir: not meaningful with --locate --watch" in capsys.readouterr().err


def placed_streets(tmp_path):
    """The map of two_streets, with every fingerprint where it was taken."""
    mapa = two_streets(tmp_path)
    rows = [json.loads(line) for line in mapa.read_text().splitlines()]
    for index, row in enumerate(rows):
        row["lat"], row["lon"] = -34.906, -56.190 + index * 0.0004
    mapa.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return mapa


def test_locate_watch_draws_every_cycle_onto_a_live_map(monkeypatch, tmp_path, capsys):
    from enodia.streets import Street, StreetMap, write_streets

    mapa = placed_streets(tmp_path)
    calles = tmp_path / "calles.jsonl"
    rivera = Street("Rivera", ((-34.906, -56.19), (-34.906, -56.188)))
    write_streets(calles, StreetMap(roads=(rivera,)))
    live = tmp_path / "vivo.html"
    watching(monkeypatch, [heard("Casa", "Kiosco"), [], [], [], heard("Bar")], every=5.0)
    flags = ["--map", str(mapa), "--cycles", "5", "--live-map", str(live), "--streets", str(calles)]
    seen = []
    real = cli.live_map
    # The trail is one deque kept for the run, so each cycle's is copied as it was.
    monkeypatch.setattr(
        cli, "live_map", lambda *a, **k: seen.append((a[1], list(a[2]))) or real(*a, **k)
    )
    assert cli.main([*WATCH, *flags]) == 0
    assert f"Live map at {live}: open it in a browser" in capsys.readouterr().out
    # Held over two scans that matched nothing, then lost at the third.
    assert [None if one[0] is None else one[0].place.name_from for one in seen] == [
        "Alfa",
        "Alfa",
        "Alfa",
        None,
        "Charlie",
    ]
    # Held, the answer is not a step of the walk; lost, the trail keeps what it knew.
    assert [len(one[1]) for one in seen] == [1, 1, 1, 1, 2]
    page = live.read_text(encoding="utf-8")
    assert '<meta http-equiv="refresh" content="1">' in page and ">Rivera</text>" in page
    assert "}, 1000);" in page  # the script's reload, at the same interval
    assert 'between "Charlie" and "Delta", 50% of the way' in page
    assert "<div>Scan 5: 1 network heard, which the map knows</div>" in page
    assert 'id="beat"' in page  # and when it was written, for the page to count from
    left = sorted(path.name for path in tmp_path.iterdir())
    assert left == ["calles.jsonl", "mapa.jsonl", "vivo.html"]  # nothing half-written behind


def test_a_place_or_a_street_spelled_with_half_of_a_pair_ends_no_run(monkeypatch, tmp_path, capsys):
    # JSON spells a character beyond the first 65,536 as a pair, and a map or a streets
    # file made by another program may spell one of a pair and not the other in a name.
    # Read as it stood, the name was text that no file takes: the run ended in a
    # traceback at the first page it drew the place on, and at the first one with the
    # street. Each is read with the mark of a character that could not be read.
    mapa = placed_streets(tmp_path)
    mapa.write_text(mapa.read_text().replace('"Alfa"', '"Al\\ud83dfa"'))
    calles = tmp_path / "calles.jsonl"
    calles.write_text(
        '{"road": "Riv\\udc00era", "line": [[-34.906, -56.19], [-34.906, -56.188]]}\n'
    )
    assert "\\ud83d" in mapa.read_text() and "\\udc00" in calles.read_text()
    live = tmp_path / "vivo.html"
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Bar")], every=5.0)
    flags = ["--map", str(mapa), "--cycles", "2", "--live-map", str(live), "--streets", str(calles)]
    assert cli.main([*WATCH, *flags]) == 0
    assert 'between "Al\ufffdfa" and "Bravo"' in capsys.readouterr().out
    page = live.read_text(encoding="utf-8")
    assert ">Riv\ufffdera</text>" in page and 'between "Charlie" and "Delta"' in page
    assert sorted(one.name for one in tmp_path.iterdir()) == [
        "calles.jsonl",
        "mapa.jsonl",
        "vivo.html",
    ]


def test_the_live_map_is_shown_once_and_only_when_there_is_a_page(monkeypatch, tmp_path):
    # The menu opens it in the browser, and there is nothing to open until the
    # first scan has been placed and drawn.
    mapa, live = placed_streets(tmp_path), tmp_path / "vivo.html"
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa")])
    flags = ["--map", str(mapa), "--cycles", "2", "--live-map", str(live)]
    shown = []
    args = cli.build_parser().parse_args([*WATCH, *flags])
    assert cli.run_map(args, mapa, lambda page: shown.append((page, page.exists()))) == 0
    assert shown == [(live, True)]


def test_a_blocked_radio_is_drawn_on_the_live_map_instead_of_left_looking_current(
    monkeypatch, tmp_path, capsys
):
    # Left alone, the page went on showing the last answer as the current one.
    # Drawn, the last place is greyed, the line on top says why, and the panel
    # since when. The terminal and the voice say what they said before.
    mapa = placed_streets(tmp_path)
    live = tmp_path / "vivo.html"
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Bar")], [None, "soft", "soft", None])
    stamps = iter(["12:00:00", "12:00:05", "12:00:10", "12:00:15"])
    monkeypatch.setattr(cli.time, "strftime", lambda fmt, *rest: next(stamps))
    drawn = []
    real = cli.live_map
    monkeypatch.setattr(
        cli,
        "live_map",
        lambda *a, **k: (
            drawn.append((a[1], a[3], len(a[2]), k["notes"], real(*a, **k))) or drawn[-1][-1]
        ),
    )
    flags = ["--map", str(mapa), "--cycles", "4", "--live-map", str(live)]
    assert cli.main([*WATCH, *flags]) == 0
    blocked = "Cannot scan: wlan0: radio soft blocked (rfkill)"
    assert [said for _, said, _, _, _ in drawn] == [
        '12:00:00  between "Alfa" and "Bravo", 20% of the way',
        f"12:00:05  {blocked}",
        f"12:00:10  {blocked}",
        '12:00:15  between "Charlie" and "Delta", 50% of the way',
    ]
    assert [found is None for found, *_ in drawn] == [False, True, True, False]
    assert [trail for _, _, trail, _, _ in drawn] == [1, 1, 1, 2]  # blocked, it stays put
    grey = "The grey dot is the last place known, 0 s ago"  # the clock of this run stands still
    assert drawn[1][3] == drawn[2][3] == ["Radio blocked since 12:00:05", grey]
    assert drawn[3][3][0] == "Scan 4: 1 network heard, which the map knows"
    page = drawn[1][4]
    assert f'<p class="lost">12:00:05  {blocked}</p>' in page
    assert '<circle class="you lost"' in page  # the last place it knew, greyed
    out = capsys.readouterr().out
    assert out.count(blocked) == 2
    assert out.count("Say (Silent: False) > Radio blocked") == 1
    assert out.count("Say (Silent: False) > Scanning again") == 1
    assert sorted(path.name for path in tmp_path.iterdir()) == ["mapa.jsonl", "vivo.html"]


def test_the_live_map_keeps_the_answer_it_holds_and_says_why(monkeypatch, tmp_path, capsys):
    # The line on top stays the answer's, with its own time, the dot is in doubt and
    # not greyed, and the panel says what the scan found before it says the answer.
    # Once it is lost, the panel says how old the dot is, which its colour does not.
    mapa = placed_streets(tmp_path)
    live = tmp_path / "vivo.html"
    watching(monkeypatch, [heard("Casa", "Kiosco"), [], [], []], every=5.0)
    stamps = iter(["12:00:00", "12:00:05", "12:00:10", "12:00:15"])
    monkeypatch.setattr(cli.time, "strftime", lambda fmt, *rest: next(stamps))
    drawn = []
    real = cli.live_map
    monkeypatch.setattr(
        cli,
        "live_map",
        lambda *a, **k: drawn.append((a[1], a[3], k["notes"], real(*a, **k))) or drawn[-1][-1],
    )
    flags = ["--map", str(mapa), "--cycles", "4", "--live-map", str(live)]
    assert cli.main([*WATCH, *flags]) == 0
    answer = '12:00:00  between "Alfa" and "Bravo", 20% of the way'
    lost = "12:00:15  not on the map"
    assert [said for _, said, _, _ in drawn] == [answer, answer, answer, lost]
    assert [found and found.place.name_from for found, *_ in drawn] == [
        "Alfa",
        "Alfa",
        "Alfa",
        None,
    ]
    holding = "the answer before stays until 3 in a row, over 5 seconds, match nothing"
    assert drawn[1][2][:2] == [
        "Scan 2: no networks heard",
        f"Nothing on the map looks like this scan: {holding}",
    ]
    assert drawn[2][2][1] == f"Nothing on the map looks like the last 2 scans: {holding}"
    assert drawn[2][2][2] == drawn[0][2][1]  # and then how sure that answer was
    states = [re.findall(r'<circle class="you (\w+)"', page) for *_, page in drawn]
    assert states == [["here"], ["unsure"], ["unsure"], ["lost"]]
    grey = "The grey dot is the last place known, 15 s ago"
    assert [grey in notes for _, _, notes, _ in drawn] == [False, False, False, True]
    assert not any("grey dot" in note for _, _, notes, _ in drawn[:3] for note in notes)
    assert capsys.readouterr().out.count("> Not on the map") == 1


def test_by_the_signal_three_misses_lose_you_and_any_match_finds_you(monkeypatch, tmp_path, capsys):
    # Its similarities are on a scale of their own, and the average the networks
    # have to reach is out of the reach of most of them.
    mapa = placed_streets(tmp_path)
    alfa = heard("Casa", "Kiosco")
    watching(monkeypatch, [*[[]] * 14, alfa, [], [], [], alfa], every=1.0)
    drawn = []
    real = cli.live_map
    monkeypatch.setattr(
        cli, "live_map", lambda *a, **k: drawn.append((a[1], k["notes"])) or real(*a, **k)
    )
    flags = ["--map", str(mapa), "--cycles", "19", "--live-map", str(tmp_path / "vivo.html")]
    assert cli.main([*WATCH, "--match", "signal", *flags]) == 0
    assert [found is None for found, _ in drawn[14:]] == [False, False, False, True, False]
    holding = "the answer before stays until 3 in a row match nothing"
    assert drawn[15][1][1] == f"Nothing on the map looks like this scan: {holding}"
    assert drawn[16][1][1] == f"Nothing on the map looks like the last 2 scans: {holding}"
    assert not any("to say where" in note for _, notes in drawn for note in notes)
    # There is a grey dot once there has been an answer, and not before.
    grey = [note for _, notes in drawn for note in notes if "grey dot" in note]
    assert grey == ["The grey dot is the last place known, 3 s ago"]
    assert capsys.readouterr().out.count("> Not on the map") == 2


def banded(monkeypatch, views, *flags, tmp_path):
    """What each cycle of a live map was drawn with: the answer, its band and its panel."""
    mapa = placed_streets(tmp_path)
    watching(monkeypatch, views)
    drawn = []
    real = cli.live_map

    def recorded(*a, **k):
        drawn.append((a[1], k["band"], k["notes"]))
        return real(*a, **k)

    monkeypatch.setattr(cli, "live_map", recorded)
    live = tmp_path / "vivo.html"
    places = ["--map", str(mapa), "--cycles", str(len(views)), "--live-map", str(live)]
    assert cli.main([*flags, *places]) == 0
    return drawn, live.read_text(encoding="utf-8")


def test_the_live_map_draws_how_far_off_the_answer_may_be_and_the_panel_says_it(
    monkeypatch, tmp_path, capsys
):
    # On the stretches' lines, the pace's own or the map's without it, and in the
    # panel rounded to five metres.
    paced = [flag for flag in WATCH if flag != "--no-walking-pace"]
    for flags, travel in (
        (WATCH, ON_FOOT),
        (paced, ON_FOOT),
        ([*paced, "--travel", "car"], TRAVELS["car"]),
        ([*WATCH, "--travel", "bicycle"], TRAVELS["bicycle"]),
    ):
        drawn, page = banded(monkeypatch, [heard("Casa", "Kiosco")], *flags, tmp_path=tmp_path)
        ((found, band, notes),) = drawn
        off = travel.band_m(found.score)
        assert band is not None and band.radius_m == off and band.pieces
        assert f"Within about {5 * round(off / 5)} m, 2 times in 3" in notes
        assert '<path class="band here"' in page
        capsys.readouterr()


def test_the_band_of_an_answer_that_is_held_grows_as_it_gets_old(monkeypatch, tmp_path, capsys):
    # Two seconds from one scan to the next, and by car as far as one goes in them.
    mapa = placed_streets(tmp_path)
    watching(monkeypatch, [heard("Casa", "Kiosco"), [], []], every=2.0)
    drawn, real = [], cli.live_map
    monkeypatch.setattr(
        cli, "live_map", lambda *a, **k: drawn.append((k["band"], k["held"])) or real(*a, **k)
    )
    flags = ["--map", str(mapa), "--cycles", "3", "--live-map", str(tmp_path / "vivo.html")]
    assert cli.main([*WATCH, *flags, "--travel", "car"]) == 0
    assert [held for _, held in drawn] == [False, True, True]
    first, *later = [band.radius_m for band, _ in drawn]
    assert [one - first for one in later] == pytest.approx([20.0, 40.0], abs=1.0)
    capsys.readouterr()


def test_no_band_is_drawn_or_promised_under_match_signal_or_weigh_alike(
    monkeypatch, tmp_path, capsys
):
    # It was measured matching by networks weighed by rarity, and on nothing else.
    for other in (["--match", "signal"], ["--weigh", "alike"]):
        views = [heard("Casa", "Kiosco")]
        drawn, page = banded(monkeypatch, views, *WATCH, *other, tmp_path=tmp_path)
        ((found, band, notes),) = drawn
        assert found is not None and band is None
        assert not any(note.startswith("Within about") for note in notes)
        assert '<path class="band' not in page
        capsys.readouterr()


def test_a_stretch_with_no_line_gets_no_band_but_the_panel_still_says_how_far_off(
    monkeypatch, tmp_path, capsys
):
    # Charlie-Delta has one fingerprint, which is no line to draw the band on,
    # and the answer still has a place to be that far off from.
    drawn, _ = banded(monkeypatch, [heard("Bar")], *WATCH, tmp_path=tmp_path)
    ((found, band, notes),) = drawn
    assert found is not None and found.place.name_from == "Charlie" and band is None
    assert any(note.startswith("Within about") for note in notes)
    capsys.readouterr()


def test_a_page_that_cannot_be_written_while_the_radio_is_blocked_stops_the_run(
    monkeypatch, tmp_path, capsys
):
    mapa = placed_streets(tmp_path)
    watching(monkeypatch, [], ["soft"])
    flags = ["--map", str(mapa), "--cycles", "2", "--live-map", str(tmp_path / "no" / "vivo.html")]
    assert cli.main([*WATCH, *flags]) == 1
    assert "error:" in capsys.readouterr().err


def test_the_live_map_carries_the_run_in_its_panel(monkeypatch, tmp_path, capsys):
    # Kept to a walking pace, which the second answer has measured, recording
    # to a log, and written at a moment the page can count from.
    mapa = placed_streets(tmp_path)
    live, log = tmp_path / "vivo.html", tmp_path / "watch.jsonl"
    clock = iter(range(0, 100, 5))
    monkeypatch.setattr(cli.time, "monotonic", lambda: float(next(clock)))
    monkeypatch.setattr(cli.time, "time", lambda: 1_700_000_000.0)
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Casa", "Pan")])
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "-t", "0", "--cycles", "2"]
    flags += ["--sweep", "all"]  # every channel, which is what `watching` sweeps
    places = ["--map", str(mapa), "--live-map", str(live), "--log", str(log)]
    assert cli.main([*flags, *places]) == 0
    page = live.read_text(encoding="utf-8")
    assert 'data-written="1700000000000"' in page
    assert "<div>Scan 2: 2 networks heard, 2 of them in the map</div>" in page
    assert "best similarity" in page and "<div>Going on foot at " in page
    assert f"<div>Recording scans to {log}</div>" in page
    capsys.readouterr()


# --- what the panel says ------------------------------------------------------------


def radio(name, bssid):
    return SeenNetwork(name, bssid, "psk", 2412, -60, None)


def test_the_panel_counts_what_the_scan_heard_and_what_of_it_the_map_knows():
    # By address, each once, and never an anonymous one: the only networks a
    # map can know.
    casa, bar = radio("Casa", "aa:bb:cc:dd:ee:01"), radio("Bar", "AA:BB:CC:DD:EE:02")
    hidden = radio("", None)
    mapped = frozenset({"aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"})

    def scan(*heard, known=mapped):
        return cli.telemetry(7, heard, known, None)

    assert scan(casa, bar, hidden, casa) == ["Scan 7: 2 networks heard, 2 of them in the map"]
    one_known = frozenset({"aa:bb:cc:dd:ee:01"})
    assert scan(casa, bar, known=one_known) == ["Scan 7: 2 networks heard, 1 of them in the map"]
    none = frozenset()
    assert scan(casa, bar, known=none) == ["Scan 7: 2 networks heard, none of them in the map"]
    assert scan(casa, hidden) == ["Scan 7: 1 network heard, which the map knows"]
    assert scan(casa, known=none) == ["Scan 7: 1 network heard, which the map does not know"]
    assert scan(hidden) == scan() == ["Scan 7: no networks heard"]


def test_the_panel_gives_the_evidence_in_the_reports_own_words():
    here = Place("Alfa", "Bravo", 0.5, length_m=100.0)
    torn = Location(here, 0.8, 2, 0.1, alternative=Place("Charlie", "Delta", 0.5))
    assert cli.telemetry(3, [], frozenset(), torn)[1:] == [how_sure(torn), otherwise(torn)]
    plain = Location(here, 0.8, 2, 0.1)
    assert cli.telemetry(3, [], frozenset(), plain)[1:] == [how_sure(plain)]
    assert cli.telemetry(3, [], frozenset(), None) == ["Scan 3: no networks heard"]


def test_the_panel_says_how_far_short_of_the_map_the_last_scans_are():
    # Rounded down, or 17.5% would read as the 18% it takes. With nothing
    # matched there is no figure to give, and none once it is enough, when the
    # run is waiting for a scan that says where.
    def said(*scans):
        standing = OnTheMap()
        for when, score in scans:
            standing.keep(None if score is None else replace(here, score=score), when)
        return cli.telemetry(1, [], frozenset(), None, standing=standing)[1:]

    here = Location(Place("Alfa", "Bravo", 0.5, length_m=100.0), 0.35, 1, 0.0)
    short = "The last 15 seconds match the map by 17% on average, and it takes 18% to say where"
    assert said((0.0, None)) == []
    assert said((0.0, None), (1.0, 0.35)) == [short]
    lost = [(float(when), None) for when in range(9, 14)]
    assert said(*((float(when), 0.9) for when in range(9)), *lost) == []


def test_the_panel_gives_the_pace_only_once_it_has_measured_one():
    # A walk started again stands still, which is an assumption and not a pace,
    # and a speed back towards the first mark is a pace all the same.
    def at(fraction):
        return Location(Place("Alfa", "Bravo", fraction, length_m=100.0), 0.9, 1, 0.0)

    def paced(found, pace, **how):
        said = cli.telemetry(1, [], frozenset(), found, pace, **how)
        return [line for line in said if "m/s" in line]

    pace = Pace({})
    first = pace.keep(at(0.5), 0.0)
    assert paced(first, pace) == []
    back = pace.keep(at(0.4), 5.0)
    assert pace.walking is not None and pace.walking.speed < 0
    speed = f"{-pace.walking.speed:.1f} m/s"
    assert paced(back, pace) == [f"Going on foot at {speed}"]
    # And how somebody is taken to be going, which nothing else on the page says.
    assert paced(back, pace, travel=TRAVELS["car"]) == [f"Going by car at {speed}"]
    # Lost, the walk is kept for when it is found again, and there is no pace.
    assert pace.keep(None, 10.0) is None and pace.carried
    assert paced(None, pace) == []
    assert paced(back, None) == []


def test_the_panel_says_where_the_cards_calibration_stands():
    learning = Calibration()
    assert cli.card_state(learning) == (
        f"Calibrating the card: 0 of {CALIBRATION_PAIRS} readings compared"
    )
    learning.pairs.extend([-6.0] * CALIBRATION_PAIRS)
    assert cli.card_state(learning) == cli.card_reads(-6.0)
    assert cli.telemetry(1, [], frozenset(), None, calibration=learning)[-1] == cli.card_reads(-6)
    refused = Calibration()
    refused.pairs.extend([27.0] * CALIBRATION_PAIRS)
    assert (
        cli.card_state(refused)
        == cli.card_refused(27.0)
        == ("This card reads 27 dB off the map's card, too far to be a card: not corrected")
    )


def test_a_live_map_needs_a_map_that_knows_where_it_was_taken(tmp_path, capsys):
    # two_streets has no coordinates, so there is nothing to draw on, and it
    # is said before the radio is asked anything.
    mapa = two_streets(tmp_path)
    live = str(tmp_path / "vivo.html")
    assert cli.main([*WATCH, "--map", str(mapa), "--live-map", live]) == 1
    assert f"error: {mapa}: no coordinates to draw" in capsys.readouterr().err


def test_a_live_map_refuses_a_streets_file_that_is_not_there_before_touching_the_radio(
    tmp_path, capsys
):
    # Drawn with no streets, and no word about why, was what a typo in the path
    # or a file never copied to the machine gave. The radio is never asked: the
    # suite refuses it, so reaching it would fail this test another way.
    mapa = placed_streets(tmp_path)
    missing = tmp_path / "calles.jsonl"
    flags = ["--map", str(mapa), "--live-map", str(tmp_path / "vivo.html")]
    assert cli.main([*WATCH, *flags, "--streets", str(missing)]) == 1
    err = capsys.readouterr().err
    assert f"error: {missing}: no such streets file" in err
    assert not (tmp_path / "vivo.html").exists()


def test_a_live_map_stops_on_streets_it_cannot_read_or_a_page_it_cannot_write(
    monkeypatch, tmp_path, capsys
):
    mapa = placed_streets(tmp_path)
    folder = tmp_path / "carpeta"
    folder.mkdir()
    flags = ["--map", str(mapa), "--cycles", "1", "--live-map"]
    assert cli.main([*WATCH, *flags, str(tmp_path / "vivo.html"), "--streets", str(folder)]) == 1
    assert "error:" in capsys.readouterr().err
    watching(monkeypatch, [heard("Bar")])
    assert cli.main([*WATCH, *flags, str(tmp_path / "no" / "vivo.html")]) == 1
    assert "error:" in capsys.readouterr().err
    # A page that cannot be moved into place is not left lying beside it either.
    watching(monkeypatch, [heard("Bar")])
    assert cli.main([*WATCH, *flags, str(folder)]) == 1
    assert "error:" in capsys.readouterr().err
    assert not [path.name for path in tmp_path.iterdir() if path.name.endswith(".part")]


def test_the_live_map_is_not_written_through_a_link_left_where_its_temporary_was(
    monkeypatch, tmp_path, capsys
):
    # The page used to be written to a fixed name beside itself and renamed, so
    # anybody who could write in that directory could leave a link under the
    # name: the page went through it into the file the link pointed at, and the
    # live map itself became that link. The same hole the map's own temporary
    # had, and closed the same way, with a name nobody can guess and O_EXCL.
    mapa = placed_streets(tmp_path)
    live = tmp_path / "vivo.html"
    victim = tmp_path / "victima.txt"
    victim.write_text("lo que había\n", encoding="utf-8")
    (tmp_path / ".vivo.html.part").symlink_to(victim)
    watching(monkeypatch, [heard("Casa", "Kiosco"), heard("Bar")])
    flags = ["--map", str(mapa), "--cycles", "2", "--live-map", str(live)]
    assert cli.main([*WATCH, *flags]) == 0
    assert victim.read_text(encoding="utf-8") == "lo que había\n"
    assert live.is_file() and not live.is_symlink()
    assert "<svg" in live.read_text(encoding="utf-8")
    left = sorted(path.name for path in tmp_path.iterdir())
    assert left == [".vivo.html.part", "mapa.jsonl", "victima.txt", "vivo.html"]


def test_locate_watch_keeps_the_answers_to_a_walking_pace(monkeypatch, tmp_path, capsys):
    # Alfa-Bravo at 20% and then at 80%, five seconds apart on a block of 100 m:
    # sixty metres nobody walks in five seconds. Kept to a pace, the second
    # answer moves part of the way; taken as it comes, all of it.
    mapa = two_streets(tmp_path)
    clock = iter(range(0, 100, 5))
    monkeypatch.setattr(cli.time, "monotonic", lambda: float(next(clock)))
    views = [heard("Casa", "Kiosco"), heard("Casa", "Pan")]
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "-t", "0", "--cycles", "2"]
    flags += ["--sweep", "all"]  # every channel, which is what `watching` sweeps

    def answers(*extra):
        watching(monkeypatch, list(views))
        assert cli.main([*flags, "--map", str(mapa), *extra]) == 0
        out = capsys.readouterr().out
        return [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]

    kept = answers()
    assert kept[0] == 'between "Alfa" and "Bravo", 20% of the way'
    second = int(kept[1].split(", ")[1].removesuffix("% of the way"))
    assert 20 < second < 80
    assert answers("--no-walking-pace")[1] == 'between "Alfa" and "Bravo", 80% of the way'


def test_the_pace_the_answers_are_kept_to_is_that_of_how_somebody_goes(
    monkeypatch, tmp_path, capsys
):
    # On a bicycle the answers are kept to a bicycle's pace, not a walk's, and no faster
    # than somebody says they go.
    mapa = placed_streets(tmp_path)
    paces = []
    real = cli.Pace.of
    monkeypatch.setattr(cli.Pace, "of", lambda known, *how: paces.append(how) or real(known, *how))
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "-t", "0", "--cycles", "1"]
    flags += ["--sweep", "all"]  # every channel, which is what `watching` sweeps
    for how in (
        [],
        ["--max-speed", "7"],
        ["--travel", "bicycle"],
        ["--travel", "car"],
        ["--travel", "car", "--max-speed", "30"],
        ["--travel", "auto"],  # which is on foot until the answers say otherwise
    ):
        watching(monkeypatch, [heard("Bar")])
        assert cli.main([*flags, "--map", str(mapa), *how]) == 0
    assert paces == [(2.5, 1.0), (7.0, 1.0), (8.0, 3.0), (17.0, 5.0), (30.0, 5.0), (2.5, 1.0)]


def test_a_run_against_a_map_without_coordinates_cannot_tell_how_you_go(tmp_path, capsys):
    mapa = two_streets(tmp_path)
    assert cli.main([*WATCH, "--map", str(mapa), "--travel", "auto"]) == 1
    said = f"error: {mapa}: no coordinates to tell how fast you go by\n"
    assert capsys.readouterr().err == said


@pytest.mark.parametrize(
    ("flags", "says"),
    [
        (
            ["--max-speed", "7"],
            (
                "together with --geocode, --locate --watch, --locate LOG with --gps, --tui or "
                "--at, or --compare with --map"
            ),
        ),
        (["--locate", "--max-speed", "7"], "--max-speed: only meaningful together with --geocode"),
        (
            ["--locate", "--watch", "--max-speed", "7", "--no-walking-pace"],
            "--max-speed and --no-walking-pace contradict each other",
        ),
        (
            ["--travel", "car"],
            "--travel: only meaningful together with --locate --watch, --locate LOG with --gps",
        ),
        (["--locate", "--travel", "bicycle"], "--travel: only meaningful together with"),
        (["--check-map", "--travel", "auto"], "--travel: only meaningful together with"),
        (
            ["--locate", "--watch", "--max-speed", "7", "--travel", "auto"],
            "--max-speed and --travel auto contradict each other",
        ),
        (["--check-map", "--travel", "car"], "--tui or --at, --compare with --map, or --assist"),
    ],
)
def test_a_speed_or_a_way_of_going_needs_something_to_keep_to_it(flags, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    assert says in capsys.readouterr().err


def test_walking_pace_is_only_meaningful_with_watch(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--locate", "--no-walking-pace"])
    assert stopped.value.code == 2
    assert (
        "--no-walking-pace: only meaningful together with --locate --watch, --locate LOG "
        "with --gps, --tui or --at, or --compare with --map"
    ) in capsys.readouterr().err


def ten_strong(tmp_path):
    """A map of one place with ten networks heard at -60 dBm, and those networks by name."""
    names = [f"Red{index}" for index in range(10)]
    mapa = tmp_path / "mapa.jsonl"
    row = {
        "outing": "a",
        "walk": "a#0",
        "from": "Alfa",
        "to": "Bravo",
        "fraction": 0.5,
        "length_m": 100.0,
        "networks": [
            {"ssid": name, "bssid": f"aa:bb:cc:dd:ee:{index:02x}", "signal_dbm": -60}
            for index, name in enumerate(names)
        ],
    }
    mapa.write_text(json.dumps(row) + "\n")
    return mapa, names


def read_at(names, dbm):
    """What a card reading every one of them at `dbm` hears."""
    return [
        AccessPoint(name, f"aa:bb:cc:dd:ee:{index:02x}", 2412, dbm, None, "psk", False)
        for index, name in enumerate(names)
    ]


@pytest.mark.parametrize(
    ("dbm", "match", "says"),
    [
        (-66, "signal", "Calibrated against the map: this card reads 6 dB below the map's card"),
        (-87, "signal", "This card reads 27 dB off the map's card, too far to be a card"),
        (-66, "networks", None),
    ],
)
def test_locate_watch_calibrates_the_card_against_the_map_when_levels_are_compared(
    dbm, match, says, monkeypatch, tmp_path, capsys
):
    # Ten networks a scan, so three scans make the thirty pairs it needs. It is
    # said once, when it starts correcting, and not again while it holds.
    mapa, names = ten_strong(tmp_path)
    watching(monkeypatch, [read_at(names, dbm) for _ in range(5)])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "5", "--match", match]) == 0
    out = capsys.readouterr().out
    if says is None:
        assert "card" not in out
    else:
        assert out.count(says) == 1


def test_what_the_card_reads_is_said_plainly():
    same = "Calibrated against the map: this card reads as the map's card did"
    assert cli.card_reads(0.4) == same
    assert cli.card_reads(4.6) == (
        "Calibrated against the map: this card reads 5 dB above the map's card, "
        "and is corrected for that"
    )


def test_the_map_check_can_hear_the_map_as_another_card_would(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    capsys.readouterr()
    assert cli.main(["--check-map", "--map", str(mapa), "--card-offset", "-6"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "heard as a card reading 6 dB lower would hear them" in out
    assert "signal, calibrated" in out
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--card-offset", "-6"])
    assert stopped.value.code == 2
    assert "--card-offset: only meaningful together with --check-map" in capsys.readouterr().err


def graded(tmp_path):
    """A map of one block with a fingerprint every tenth of it, two networks across it.

    One fades from Alfa and the other rises towards Bravo, and each fingerprint
    also hears the whole street's own router, the same everywhere, which is
    what makes every one of them match a scan about as well.
    """
    mapa = tmp_path / "mapa.jsonl"
    rows = [
        {
            "outing": "a",
            "walk": f"a#{step}",
            "from": "Alfa",
            "to": "Bravo",
            "fraction": step / 10,
            "length_m": 100.0,
            "networks": [
                {"ssid": "Calle", "bssid": "aa:bb:cc:dd:ee:10", "signal_dbm": -60},
                {"ssid": "Alfa-side", "bssid": "aa:bb:cc:dd:ee:11", "signal_dbm": -50 - 4 * step},
                {"ssid": "Bravo-side", "bssid": "aa:bb:cc:dd:ee:12", "signal_dbm": -90 + 4 * step},
            ],
        }
        for step in range(11)
    ]
    mapa.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return mapa


def at_alfa():
    """What a card five metres from Alfa hears on the graded block."""
    return [
        AccessPoint("Calle", "aa:bb:cc:dd:ee:10", 2412, -60, None, "psk", False),
        AccessPoint("Alfa-side", "aa:bb:cc:dd:ee:11", 2412, -52, None, "psk", False),
        AccessPoint("Bravo-side", "aa:bb:cc:dd:ee:12", 2412, -88, None, "psk", False),
    ]


def test_locate_along_the_levels_puts_a_scan_by_a_corner_at_it(monkeypatch, tmp_path, capsys):
    # Every fingerprint hears the same three networks, so the matching alone
    # finds the block and cannot tell where along it; the levels can.
    from enodia import fingerprint

    mapa = graded(tmp_path)
    monkeypatch.setattr(fingerprint.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    monkeypatch.setattr(
        fingerprint.ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan(at_alfa(), None),
    )
    flags = ["--locate", "--voice", "none", "-i", "wlan0", "--map", str(mapa)]
    assert cli.main([*flags, "--along", "matches"]) == 0
    matched = capsys.readouterr().out
    assert cli.main([*flags, "--along", "levels"]) == 0
    levelled = capsys.readouterr().out
    # And the levels are what is asked for by asking for nothing.
    assert cli.main(flags) == 0
    assert capsys.readouterr().out == levelled
    assert 'You are at "Alfa"' in levelled and 'You are at "Alfa"' not in matched
    watching(monkeypatch, [at_alfa(), at_alfa()])
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "2"]) == 0
    assert 'at "Alfa"' in capsys.readouterr().out


def test_along_needs_a_command_that_uses_the_map(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--along", "matches"])
    assert stopped.value.code == 2
    assert "--along" in capsys.readouterr().err


def test_locate_watch_stops_on_ctrl_c_and_keeps_the_cadence(monkeypatch, tmp_path, capsys):
    from enodia import fingerprint

    mapa = two_streets(tmp_path)
    naps = []
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: naps.append(seconds))
    answers = iter([heard("Bar")])

    def scan(interface=None, fresh=False, frequencies=None):
        try:
            return WifiScan(next(answers), None)
        except StopIteration:
            raise KeyboardInterrupt from None

    watching(monkeypatch, [])
    monkeypatch.setattr(fingerprint.ifpeek, "wifi_scan", scan)
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "-t", "5"]
    flags += ["--sweep", "all"]  # every channel, which is what `scan` sweeps
    assert cli.main([*flags, "--map", str(mapa)]) == 0
    out = capsys.readouterr().out
    assert 'between "Charlie" and "Delta", 50% of the way' in out and "Stopped." in out
    # Slept once, what was left of the five seconds after the first cycle's work.
    assert len(naps) == 1 and 0 < naps[0] <= 5


def test_locate_watch_says_when_the_map_cannot_be_read(tmp_path, capsys):
    folder = tmp_path / "mapa"
    folder.mkdir()
    assert cli.main([*WATCH, "--map", str(folder)]) == 1
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize("flags", [["--watch"], ["--locate", "walk.jsonl", "--watch"]])
def test_watch_needs_a_live_locate(flags, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert (
        "--watch: only meaningful together with --locate and a live scan, not --locate LOG" in err
    )


# --- --locate --watch --sweep busy ----------------------------------------------------

# Where each network of the crowded block is heard from near Alfa, and on which
# channel: Kiosco far off, on a channel of its own.
NEAR_ALFA = {
    "Casa": ("aa:bb:cc:dd:ee:01", 2412, -50),
    "Uno": ("aa:bb:cc:dd:ee:05", 2437, -50),
    "Dos": ("aa:bb:cc:dd:ee:06", 5180, -50),
    "Kiosco": ("aa:bb:cc:dd:ee:03", 5220, -85),
}
# A card of eight channels, at an eighth of a second each: a round of every one
# takes a second, and half a second has room for three.
EIGHT = frozenset({2412, 2437, 2462, 5180, 5200, 5220, 5240, 5745})


def crowded(tmp_path):
    """A block that hears Casa and Uno from end to end, Dos and Kiosco too near Alfa, and
    Pan near Bravo: Casa and Uno alone are nearer Bravo. With coordinates, to be drawn."""
    rows = [
        ("Alfa", "Bravo", 0.2, ["Casa", "Uno", "Dos", "Kiosco"]),
        ("Alfa", "Bravo", 0.8, ["Casa", "Uno", "Pan"]),
        ("Charlie", "Delta", 0.5, ["Bar"]),
    ]
    addresses = {name: bssid for name, (bssid, _, _) in NEAR_ALFA.items()}
    addresses |= {"Pan": "aa:bb:cc:dd:ee:04", "Bar": "aa:bb:cc:dd:ee:02"}
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_text(
        "".join(
            json.dumps(
                {
                    "outing": "a",
                    "walk": f"a#{index}" if name_from == "Charlie" else "a#0",
                    "from": name_from,
                    "to": name_to,
                    "fraction": fraction,
                    "length_m": 100.0,
                    "lat": -34.906,
                    "lon": -56.190 + index * 0.0004,
                    "networks": [
                        {"ssid": one, "bssid": addresses[one], "signal_dbm": -60} for one in names
                    ],
                }
            )
            + "\n"
            for index, (name_from, name_to, fraction, names) in enumerate(rows)
        )
    )
    return mapa


def busy_card(monkeypatch, told=True):
    """wlan0, a card of EIGHT near Alfa that sweeps what it is asked for, or every channel
    whatever it is asked under a daemon that cannot be `told`, on the run's own clock, and
    lists every network of NEAR_ALFA: heard on the channels it swept, and with no reading of
    when on the others, as iwd lists them. Returns what it was asked for."""
    from enodia import fingerprint

    now = [0.0]
    asked = []

    def scan(interface=None, fresh=False, frequencies=None):
        asked.append(frequencies)
        swept = EIGHT if frequencies is None or not told else frequencies
        now[0] += 0.125 * len(swept)
        listed = [
            AccessPoint(
                name, bssid, frequency, dbm, 70, "psk", False, 50 if frequency in swept else None
            )
            for name, (bssid, frequency, dbm) in NEAR_ALFA.items()
        ]
        return WifiScan(listed, swept)

    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    monkeypatch.setattr(fingerprint.ifpeek, "wifi_scan", scan)
    monkeypatch.setattr(cli.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    return asked


def handed_to_follow(monkeypatch):
    """The networks of every scan the run hands to `follow`, by name, as they go in."""
    from enodia import fingerprint

    handed = []
    real = fingerprint.follow

    def spying(known, scans, *rest):
        def watched():
            for scan in scans:
                handed.append(sorted(network.ssid for network in scan))
                yield scan

        return real(known, watched(), *rest)

    monkeypatch.setattr(fingerprint, "follow", spying)
    return handed


BUSY = [*WATCH, "-t", "0.5", "--sweep", "busy"]


def test_a_busy_watch_plans_its_rounds_and_locates_each_one_filled_in(
    monkeypatch, tmp_path, capsys
):
    # The first round sweeps every channel, and the second the three that fit in
    # half a second, which leave Dos and Kiosco out. The log keeps what the round
    # heard, as a walk's does, and what is located is that with the channels it
    # left out filled in from the round before. Casa and Uno alone would put the
    # second answer near Bravo; filled in, it stays where the walk is. By the middle
    # of what matched, since every network here is as loud from end to end.
    mapa, log, live = crowded(tmp_path), tmp_path / "watch.jsonl", tmp_path / "vivo.html"
    asked = busy_card(monkeypatch)
    handed = handed_to_follow(monkeypatch)
    places = ["--map", str(mapa), "--along", "matches"]
    written = ["--log", str(log), "--live-map", str(live)]
    assert cli.main([*BUSY, "--cycles", "2", *places, *written]) == 0
    out = capsys.readouterr().out
    first, chosen = asked
    assert first is None and chosen is not None and len(chosen) == 3
    assert not chosen & {5180, 5220}
    records = cycles_in(log)
    assert [record.swept for record in records] == [EIGHT, chosen]
    assert [sorted(one.ssid for one in record.networks) for record in records] == [
        ["Casa", "Dos", "Kiosco", "Uno"],
        ["Casa", "Uno"],
    ]
    assert handed == [["Casa", "Dos", "Kiosco", "Uno"]] * 2
    live_lines = [line[10:] for line in out.splitlines() if line[:2].isdigit() and line[2] == ":"]
    assert live_lines == ['between "Alfa" and "Bravo", 20% of the way'] * 2
    page = live.read_text(encoding="utf-8")
    swept = "It swept 3 of the 8 channels, and the rest are as the scans before heard them"
    assert f"<div>{swept}</div>" in page
    # The log, read back and filled in the same way, says what the run said.
    assert cli.main(["--locate", str(log), *places, "--voice", "none"]) == 0
    assert live_lines[-1] in capsys.readouterr().out


def test_a_busy_watch_writes_what_each_round_asked_for_and_how_long_it_took(
    monkeypatch, tmp_path, capsys
):
    # As a walk's log has them: every channel the first time, which is no list of them, at
    # an eighth of a second each, and then the three that were planned.
    mapa, log = crowded(tmp_path), tmp_path / "watch.jsonl"
    asked = busy_card(monkeypatch)
    assert cli.main([*BUSY, "--cycles", "2", "--map", str(mapa), "--log", str(log)]) == 0
    first, second = cycles_in(log)
    assert (first.asked, first.swept, first.took_ms) == (None, EIGHT, 1000)
    assert (second.asked, second.swept, second.took_ms) == (asked[1], asked[1], 375)
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    rows = [row for row in rows if row["event"] == "scan"]
    assert "asked" not in rows[0] and rows[1]["asked"] == sorted(asked[1])
    capsys.readouterr()


def test_a_daemon_that_cannot_be_told_what_to_sweep_is_in_the_log_of_a_watch_as_one(
    monkeypatch, tmp_path, capsys
):
    # Three channels asked for and eight swept, in the second it takes to sweep them all.
    mapa, log = crowded(tmp_path), tmp_path / "watch.jsonl"
    asked = busy_card(monkeypatch, told=False)
    assert cli.main([*BUSY, "--cycles", "2", "--map", str(mapa), "--log", str(log)]) == 0
    second = cycles_in(log)[1]
    assert second.asked == asked[1] and len(second.asked) == 3
    assert (second.swept, second.took_ms) == (EIGHT, 1000)
    capsys.readouterr()


def test_a_watch_of_every_channel_writes_how_long_each_scan_took(monkeypatch, tmp_path, capsys):
    from enodia import fingerprint

    # By a timer that is not the clock the run goes by. And the record of a run that
    # keeps no log is the one it would keep.
    mapa, log = two_streets(tmp_path), tmp_path / "watch.jsonl"
    ticks = iter([10.0, 12.5, 20.0, 20.25])
    timed = partial(fingerprint.scan_now, timer=lambda: next(ticks))
    monkeypatch.setattr(cli, "scan_now", timed)
    watching(monkeypatch, [heard("Casa", "Kiosco")], swept=frozenset({2412, 5180}))
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "1", "--log", str(log)]) == 0
    (kept,) = cycles_in(log)
    assert (kept.asked, kept.took_ms) == (None, 2500)
    made, real = [], cli.record_now
    monkeypatch.setattr(
        cli, "record_now", lambda *a, **fields: made.append(fields) or real(*a, **fields)
    )
    watching(monkeypatch, [heard("Casa", "Kiosco")], swept=frozenset({2412, 5180}))
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "1"]) == 0
    assert [(one.get("asked"), one["took_ms"]) for one in made] == [(None, 250)]
    capsys.readouterr()


@pytest.mark.parametrize("sweep", ["all", "busy"])
def test_a_card_plugged_in_while_a_run_is_followed_is_described_in_its_log(
    sweep, monkeypatch, tmp_path, capsys
):
    # Its cards scan as one, and the log went on saying that the run was made with the
    # ones there were at the start.
    from enodia import fingerprint, provenance

    # The second card at each cycle: none, then one that misses a scan, then another.
    second = [None, "3:4", "3:4", None, "3:4", None, "5:6"]
    now = {"cycle": 0}

    def there():
        return ["wlan0"] + ["wlan1"] * (second[max(now["cycle"] - 1, 0)] is not None)

    def every_card():  # asked once at the start of each cycle
        now["cycle"] += 1
        return there()

    def described(interfaces):
        ids = {"wlan0": "1:2", "wlan1": second[max(now["cycle"] - 1, 0)]}
        return [{"interface": name, "id": ids[name]} for name in there()]

    mapa, log = two_streets(tmp_path), tmp_path / "watch.jsonl"
    watching(monkeypatch, [heard("Casa", "Kiosco")] * 14, swept=frozenset({2412}))
    monkeypatch.setattr(fingerprint.ifpeek, "get_wifi_interfaces", every_card)
    monkeypatch.setattr(provenance, "radios", described)
    flags = ["--locate", "--watch", "--voice", "none", "--sweep", sweep, "-t", "0.001"]
    assert cli.main([*flags, "--map", str(mapa), "--cycles", "7", "--log", str(log)]) == 0
    said = {
        at: [radio["id"] for radio in one.capture["radios"]]
        for at, one in enumerate(cycles_in(log), 1)
        if one.capture is not None
    }
    assert said == {1: ["1:2"], 2: ["1:2", "3:4"], 7: ["1:2", "5:6"]}
    capsys.readouterr()


def test_a_busy_watch_asked_for_no_interval_keeps_the_one_its_planner_chooses(
    monkeypatch, tmp_path, capsys
):
    # The first round sweeps every channel, a second of it, at the interval of a watch
    # that sweeps them all. Then three of the eight a round, a third of them, as often as
    # such rounds leave it: the 0.375 seconds one takes are four fifths of the interval.
    mapa, live = crowded(tmp_path), tmp_path / "vivo.html"
    asked = busy_card(monkeypatch)
    slept, sleep = [], cli.time.sleep
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: (slept.append(seconds), sleep(seconds)))
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "--no-walking-pace"]
    places = ["--map", str(mapa), "--live-map", str(live)]
    assert cli.main([*flags, "--sweep", "busy", "--cycles", "4", *places]) == 0
    assert asked[0] is None and [len(chosen) for chosen in asked[1:]] == [3, 3, 3]
    chosen = 0.375 / SHARE
    assert slept == pytest.approx([INTERVAL - 1.0, chosen - 0.375, chosen - 0.375])
    # And the page comes back for the next answer as often as there is one.
    assert '<meta http-equiv="refresh" content="1">' in live.read_text(encoding="utf-8")
    capsys.readouterr()


def test_a_watch_asked_for_nothing_plans_its_rounds_as_sweep_busy_does(
    monkeypatch, tmp_path, capsys
):
    # --sweep busy is the default: a third of the channels a round, as often as they come.
    mapa, live = crowded(tmp_path), tmp_path / "vivo.html"
    asked = busy_card(monkeypatch)
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "--no-walking-pace"]
    assert cli.main([*flags, "--cycles", "3", "--map", str(mapa), "--live-map", str(live)]) == 0
    assert asked[0] is None and [len(chosen) for chosen in asked[1:]] == [3, 3]
    assert '<meta http-equiv="refresh" content="1">' in live.read_text(encoding="utf-8")
    capsys.readouterr()


@pytest.mark.parametrize(("sweep", "named"), [([], False), (["--sweep", "busy"], True)])
def test_a_daemon_that_sweeps_every_channel_is_named_to_whoever_asked_for_busy(
    sweep, named, monkeypatch, tmp_path, capsys
):
    # By default such a daemon makes a watch that sweeps every channel, and the
    # preflight is where that is said. Asked for in so many words, the run says it too.
    mapa = crowded(tmp_path)
    asked = busy_card(monkeypatch, told=False)
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "--no-walking-pace"]
    places = ["--map", str(mapa), "--along", "matches"]
    assert cli.main([*flags, *sweep, "--cycles", "3", *places]) == 0
    out = capsys.readouterr().out
    assert asked[0] is None and all(chosen is not None for chosen in asked[1:])
    assert ("asked to sweep 3 channels, the Wi-Fi daemon swept 8." in out) is named
    assert 'between "Alfa" and "Bravo", 20% of the way' in out


def test_a_watch_sweeping_every_channel_asked_for_no_interval_scans_every_five_seconds(
    monkeypatch, tmp_path, capsys
):
    mapa, live = crowded(tmp_path), tmp_path / "vivo.html"
    asked = busy_card(monkeypatch)
    slept, sleep = [], cli.time.sleep
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: (slept.append(seconds), sleep(seconds)))
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "--no-walking-pace"]
    places = ["--map", str(mapa), "--live-map", str(live)]
    assert cli.main([*flags, "--sweep", "all", "--cycles", "3", *places]) == 0
    assert asked == [None] * 3 and slept == pytest.approx([INTERVAL - 1.0] * 2)
    assert '<meta http-equiv="refresh" content="5">' in live.read_text(encoding="utf-8")
    capsys.readouterr()


def test_a_watch_fills_in_whatever_it_sweeps_as_its_log_is_filled_in_when_read_back(
    monkeypatch, tmp_path, capsys
):
    # Without --sweep busy as well. A scan that says it swept the 2.4 GHz channels
    # only, which a sweep cut short or a card that refused can leave a cycle with,
    # is located with what the scan before heard on the others, as --locate LOG
    # fills in the same scans. A scan of every channel has nothing to fill in.
    from enodia import fingerprint

    mapa, live = crowded(tmp_path), tmp_path / "vivo.html"
    sweeps = iter([EIGHT, frozenset({2412, 2437})])

    def scan(interface=None, fresh=False, frequencies=None):
        swept = next(sweeps)
        return WifiScan(
            [
                AccessPoint(name, bssid, frequency, dbm, 70, "psk", False, 50)
                for name, (bssid, frequency, dbm) in NEAR_ALFA.items()
                if frequency in swept
            ],
            swept,
        )

    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    monkeypatch.setattr(fingerprint.ifpeek, "wifi_scan", scan)
    handed = handed_to_follow(monkeypatch)
    assert cli.main([*WATCH, "--map", str(mapa), "--cycles", "2", "--live-map", str(live)]) == 0
    assert handed == [["Casa", "Dos", "Kiosco", "Uno"]] * 2
    assert "It swept 2 of the 8 channels" in live.read_text(encoding="utf-8")
    capsys.readouterr()


def test_the_panel_says_how_much_of_a_filled_in_scan_it_swept_itself():
    # Its networks are the look's, some of them heard by the scans before, and
    # the panel says so rather than call every one of them heard by this scan.
    casa = radio("Casa", "aa:bb:cc:dd:ee:01")
    mapped = frozenset({"aa:bb:cc:dd:ee:01"})
    lines = cli.telemetry(5, [casa], mapped, None, filled=(3, 38))
    assert lines == [
        "Scan 5: 1 network heard, which the map knows",
        "It swept 3 of the 38 channels, and the rest are as the scans before heard them",
    ]
    nothing = cli.telemetry(5, [casa], mapped, None, filled=(0, 38))[1]
    assert nothing.startswith("It swept none of the 38 channels")
    assert cli.telemetry(5, [casa], mapped, None) == lines[:1]


def test_locate_says_when_the_radio_is_switched_off(monkeypatch, tmp_path, capsys):
    from enodia import fingerprint

    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])  # the map has to exist first
    capsys.readouterr()
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: "hard")
    code = cli.main(["--locate", "--map", str(mapa), "--voice", "none", "-i", "wlan0"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Cannot scan: wlan0: radio hard blocked" in out
    assert "Say (Silent: False) > Radio blocked" in out


def test_check_map_from_the_command_line_reports_both_methods(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    capsys.readouterr()
    assert cli.main(["--check-map", "--map", str(mapa)]) == 0
    out = capsys.readouterr().out
    assert "Map: 4 fingerprints" in out
    assert "by networks" in out and "and by signal" in out
    assert "settling ties" in out and "choosing the path" in out


def test_locate_from_a_log_can_take_the_path_the_scans_before_it_make_likeliest(tmp_path, capsys):
    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    capsys.readouterr()
    command = ["--locate", str(log), "--map", str(mapa), "--sequence", "path", "--voice", "none"]
    assert cli.main(command) == 0
    assert "You are " in capsys.readouterr().out
    assert cli.build_parser().parse_args([]).sequence == "tie"


def test_weighing_every_network_alike_reaches_the_check_and_the_lookup(
    tmp_path, capsys, monkeypatch
):
    from enodia import fingerprint

    log, nb, mapa = mapped(tmp_path)
    cli.main(["--map-add", str(log), str(nb), "--map", str(mapa)])
    checked = []

    def counted(fingerprints, **kwargs):
        checked.append(kwargs.get("by_rarity"))
        return fingerprint.check_map(fingerprints, **kwargs)

    monkeypatch.setattr(cli, "check_map", counted)
    assert cli.main(["--check-map", "--map", str(mapa), "--weigh", "alike"]) == 0
    out = capsys.readouterr().out
    assert checked == [False] * 6 and "by networks" in out
    # The band was measured weighing by rarity, and is not judged here.
    (band,) = [line for line in out.splitlines() if "within the band" in line]
    assert band.split()[3:] == ["-"] * 6
    weighed = []

    def placed(*args, by_rarity, **kwargs):
        weighed.append(by_rarity)
        return located(*args, by_rarity=by_rarity, **kwargs)

    located = fingerprint.locate_sequence
    monkeypatch.setattr(fingerprint, "locate_sequence", placed)
    flags = ["--locate", str(log), "--map", str(mapa), "--weigh", "alike", "--voice", "none"]
    assert cli.main(flags) == 0
    assert weighed == [False] and "You are " in capsys.readouterr().out
    assert cli.build_parser().parse_args([]).weigh == "rarity"


def test_the_map_defaults_to_its_own_directory_under_the_data_directory(tmp_path, capsys):
    from enodia.system import map_path

    assert cli.main(["--check-map"]) == 0
    assert "Nothing to check" in capsys.readouterr().out
    assert map_path().parent.name == "map"  # never beside the logs


@pytest.mark.parametrize(
    "flags",
    [
        ["--map", "m.jsonl"],
        ["--match", "signal"],
        ["--weigh", "alike"],
        ["--sequence", "path"],
        ["--map", "m.jsonl", "--match", "signal"],
    ],
)
def test_map_flags_without_a_map_command_are_an_error(flags, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert "only meaningful together with --map-add, --map-merge, --map-split, --map-diff, " in err
    for flag in (f for f in flags if f.startswith("--")):
        assert flag in err


def test_pace_needs_reconcile_or_map_add(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--pace", "clock"])
    assert stopped.value.code == 2
    assert "only meaningful together with --reconcile or --map-add" in capsys.readouterr().err


def test_saying_a_location_names_the_crossing_when_you_are_on_top_of_it():
    from enodia.fingerprint import Location, Place

    said = []

    class Voice:
        def say(self, text, lang=None, **kw):
            said.append((text, lang))

    cli.say_location(Voice(), Location(Place("Alfa", "Bravo", 1.0), 1.0, 1, 0.0), "en-US", "es-ES")
    assert said == [("Bravo", "es-ES")]
    said.clear()
    cli.say_location(Voice(), Location(Place("Alfa", "Bravo", 0.0), 1.0, 1, 0.0), "en-US", "es-ES")
    assert said == [("Alfa", "es-ES")]
    # Which of two towns with that corner it is, is for whoever reads it and not for who is there.
    said.clear()
    here = Place("Alfa @ -33.50, -58.20", "Bravo @ -33.50, -58.20", 0.5)
    for fraction in (0.0, 0.5):
        found = Location(replace(here, fraction=fraction), 1.0, 1, 0.0)
        cli.say_location(Voice(), found, "en-US", "es-ES")
    assert said == [("Alfa", "es-ES"), ("Alfa to Bravo", "es-ES"), ("50 percent", "en-US")]


def test_saying_a_location_warns_when_two_streets_matched_alike():
    from enodia.fingerprint import Location, Place

    said = []

    class Voice:
        def say(self, text, lang=None, **kw):
            said.append(text)

    found = Location(
        Place("Alfa", "Bravo", 0.4), 0.5, 2, 0.1, alternative=Place("Charlie", "Delta", 0.8)
    )
    cli.say_location(Voice(), found, "en-US", "es-ES")
    assert said == ["Alfa to Bravo", "40 percent", "Uncertain"]


# --- putting the notebook on the map ------------------------------------------


def geocodable(tmp_path):
    """A notebook of corners, and a stand-in for the one network call."""
    nb = tmp_path / "libreta.txt"
    nb.write_text(
        "17:00:00 Agraciada y Freire\n17:02:00 Agraciada y Solari\n17:04:00 Plaza Independencia\n",
        encoding="utf-8",
    )
    answer = {
        "elements": [
            {"type": "way", "id": 1, "tags": {"name": "Agraciada"}, "nodes": [10, 12]},
            {"type": "way", "id": 2, "tags": {"name": "Freire"}, "nodes": [10]},
            {"type": "way", "id": 3, "tags": {"name": "Solari"}, "nodes": [12]},
            {"type": "node", "id": 10, "lat": -34.9000, "lon": -56.2000},
            {"type": "node", "id": 12, "lat": -34.9010, "lon": -56.1990},
        ]
    }
    return nb, lambda query, url=None, proxy=None: answer


def test_geocode_writes_a_second_notebook_and_leaves_the_first(monkeypatch, capsys, tmp_path):
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    before = nb.read_text(encoding="utf-8")
    monkeypatch.setattr(geocode, "post_overpass", answer)
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo"]) == 0
    out = capsys.readouterr().out
    assert "2 lines gained coordinates" in out
    assert "line 3, Plaza Independencia: not a corner" in out
    assert nb.read_text(encoding="utf-8") == before
    assert "@ -34.900000, -56.200000" in (tmp_path / "libreta.geo.txt").read_text(encoding="utf-8")


def test_geocode_writes_where_out_says(monkeypatch, capsys, tmp_path):
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    monkeypatch.setattr(geocode, "post_overpass", answer)
    mine = tmp_path / "mia.txt"
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo", "--out", str(mine)]) == 0
    assert mine.exists() and str(mine) in capsys.readouterr().out


def test_geocode_beside_an_earlier_result_asks_nothing_and_says_why(monkeypatch, capsys, tmp_path):
    # The run after one that worked, this time for the streets as well. It used
    # to send both requests, find the notebook of the first run in its way, and
    # exit 1 with nothing kept: not the corners, and not the streets either.
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    asked = []
    monkeypatch.setattr(
        geocode, "post_overpass", lambda query, **kwargs: asked.append(query) or answer(query)
    )
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo"]) == 0
    first = (tmp_path / "libreta.geo.txt").read_text(encoding="utf-8")
    assert len(asked) == 1
    capsys.readouterr()

    calles = tmp_path / "calles.jsonl"
    flags = ["--geocode", str(nb), "--area", "Montevideo", "--streets", str(calles)]
    assert cli.main([*flags, "--surroundings"]) == 1
    err = capsys.readouterr().err
    assert f"error: {tmp_path / 'libreta.geo.txt'} is already there and was left alone." in err
    assert "Nothing was asked of OpenStreetMap." in err
    assert len(asked) == 1  # still only the first run's
    assert not calles.exists()
    assert (tmp_path / "libreta.geo.txt").read_text(encoding="utf-8") == first

    # Named somewhere else, the same run goes through.
    other = tmp_path / "otra.txt"
    assert cli.main([*flags, "--surroundings", "--out", str(other)]) == 0
    assert other.exists() and calles.exists() and len(asked) == 3


def test_geocode_that_resolves_nothing_writes_nothing_and_exits_one(monkeypatch, capsys, tmp_path):
    from enodia import geocode

    nb = tmp_path / "libreta.txt"
    nb.write_text("17:00:00 Plaza Independencia\n17:02:00 Plaza Cagancha\n", encoding="utf-8")
    monkeypatch.setattr(geocode, "post_overpass", lambda *a, **k: {"elements": []})
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo"]) == 1
    assert "No line gained coordinates, so no notebook was written." in capsys.readouterr().out
    assert not (tmp_path / "libreta.geo.txt").exists()


def test_geocode_never_empties_a_streets_file_it_had_nothing_to_ask_for(
    monkeypatch, capsys, tmp_path
):
    # Every line placed, and none a corner of two streets: there is no street to
    # ask about, no request goes out, and the file that held a whole
    # neighbourhood used to be written again with nothing in it.
    from enodia import geocode

    nb = tmp_path / "libreta.geo.txt"
    nb.write_text("#1 Plaza Independencia @ -34.906, -56.199\n", encoding="utf-8")
    asked = []
    monkeypatch.setattr(geocode, "post_overpass", lambda *a, **k: asked.append(a) or {})
    calles = tmp_path / "calles.jsonl"
    calles.write_text('{"street": "Rivera", "line": [[-34.9, -56.2], [-34.9, -56.19]]}\n')
    before = calles.read_text()
    flags = ["--geocode", str(nb), "--area", "Montevideo", "--streets", str(calles)]
    assert cli.main([*flags, "--surroundings"]) == 0
    out = capsys.readouterr().out
    assert "1 crossing, nothing to ask OpenStreetMap." in out
    assert "Every line already carries coordinates, so none was looked up again." in out
    assert f"No street was asked for, so {calles} was left as it was." in out
    assert calles.read_text() == before
    assert len(asked) == 1  # the neighbourhood around the one place it knows, and only that
    assert "way[building]" in asked[0][0]
    assert not (tmp_path / "libreta.geo.geo.txt").exists()


def test_geocode_takes_its_times_from_a_marks_log(monkeypatch, capsys, tmp_path):
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    nb.write_text("#1 Agraciada y Freire\n#2 Agraciada y Solari\n", encoding="utf-8")
    log = tmp_path / "paseo.jsonl"
    log.write_text(
        '{"time": "2026-09-05T17:00:00-03:00", "event": "mark", "number": 1}\n'
        '{"time": "2026-09-05T17:02:00-03:00", "event": "mark", "number": 2}\n'
    )
    monkeypatch.setattr(geocode, "post_overpass", answer)
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo", "--marks", str(log)]) == 0
    assert "1 stretch checked against the pace" in capsys.readouterr().out


def test_geocode_takes_a_faster_pace_for_an_outing_on_a_bicycle(monkeypatch, capsys, tmp_path):
    # Two corners 140 m apart and twenty seconds between them: 7 m/s, which no
    # walk does, so the default ceiling drops both. On a bicycle it is a pace,
    # and --max-speed says so.
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    nb.write_text("17:00:00 Agraciada y Freire\n17:00:20 Agraciada y Solari\n", encoding="utf-8")
    monkeypatch.setattr(geocode, "post_overpass", answer)
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo"]) == 1  # nothing resolved
    out = capsys.readouterr().out
    assert "walking at 7." in out and "neither is written" in out
    assert not (tmp_path / "libreta.geo.txt").exists()
    flags = ["--geocode", str(nb), "--area", "Montevideo", "--max-speed", "8"]
    assert cli.main(flags) == 0
    out = capsys.readouterr().out
    assert "2 lines gained coordinates" in out and "neither is written" not in out


def test_geocode_sends_the_request_through_the_proxy_it_was_given(monkeypatch, tmp_path):
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    seen = {}

    def fetch(query, url=None, proxy=None):
        seen.update(url=url, proxy=proxy)
        return answer(query)

    monkeypatch.setattr(geocode, "post_overpass", fetch)
    assert (
        cli.main(
            [
                "--geocode",
                str(nb),
                "--area",
                "Montevideo",
                "--proxy",
                "socks5://127.0.0.1:9050",
                "--overpass-url",
                "https://overpass.example/api/interpreter",
            ]
        )
        == 0
    )
    assert seen["proxy"] == geocode.Proxy("127.0.0.1", 9050)
    assert seen["url"] == "https://overpass.example/api/interpreter"


def test_geocode_reports_a_bad_proxy_without_a_traceback(capsys, tmp_path):
    nb, _ = geocodable(tmp_path)
    code = cli.main(["--geocode", str(nb), "--area", "Montevideo", "--proxy", "http://x:3128"])
    assert code == 1 and "only socks5" in capsys.readouterr().err


def test_geocode_without_an_area_is_an_error(capsys, tmp_path):
    nb, _ = geocodable(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--geocode", str(nb)])
    assert stopped.value.code == 2
    assert "--area is needed" in capsys.readouterr().err


@pytest.mark.parametrize(
    "flags",
    [
        ["--area", "Montevideo"],
        ["--out", "x.txt"],
        ["--marks", "p.jsonl"],
        ["--proxy", "socks5://127.0.0.1:9050"],
        ["--overpass-url", "https://elsewhere.example/"],
        ["--max-speed", "6"],
        ["--area", "Montevideo", "--proxy", "socks5://127.0.0.1:9050"],
    ],
)
def test_geocode_flags_without_geocode_are_an_error(flags, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert "only meaningful together with --geocode" in err
    for flag in (f for f in flags if f.startswith("--")):
        assert flag in err


def geotaggable(tmp_path):
    """A walk's log, its notebook, and a GPS log of the same two minutes, heading south."""
    start = datetime(2026, 9, 5, 17, 0, tzinfo=timezone(timedelta(hours=-3)))
    log = tmp_path / "paseo.jsonl"
    log.write_text(
        "".join(
            json.dumps(
                {
                    "time": (start + timedelta(seconds=second)).isoformat(),
                    "event": "scan",
                    "outing": "o1",
                    "cycle": cycle,
                    "networks": [],
                }
            )
            + "\n"
            for cycle, second in enumerate(range(0, 300, 5), 1)
        ),
        encoding="utf-8",
    )
    nb = tmp_path / "libreta.txt"
    nb.write_text(
        "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n17:04 Plaza Independencia\n",
        encoding="utf-8",
    )
    gps = tmp_path / "gps.jsonl"
    gps.write_text(
        "".join(
            json.dumps(
                {
                    "class": "TPV",
                    "mode": 3,
                    "time": (start + timedelta(seconds=second))
                    .astimezone(UTC)
                    .strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "lat": -34.9 - second * 1e-5,
                    "lon": -56.2,
                }
            )
            + "\n"
            for second in range(120)
        ),
        encoding="utf-8",
    )
    return log, nb, gps


def test_geotag_writes_a_second_notebook_and_leaves_the_first(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    before = nb.read_text(encoding="utf-8")
    assert cli.main(["--geotag", str(log), str(nb), str(gps)]) == 0
    out = capsys.readouterr().out
    assert "2 lines gained coordinates" in out
    assert "line 3, Plaza Independencia: 17:04 has no seconds" in out
    assert nb.read_text(encoding="utf-8") == before
    written = (tmp_path / "libreta.gps.txt").read_text(encoding="utf-8")
    # Ten and a half seconds in: a crossing at 17:00:10 is the middle of that second.
    assert "17:00:10 Agraciada y Freire @ -34.900105, -56.200000\n" in written


def test_geotag_trusts_a_clock_that_was_off_only_when_told(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    reports = [json.loads(line) for line in gps.read_text().splitlines()]
    for one in reports:
        late = datetime.fromisoformat(one["time"]) + timedelta(seconds=9)
        one["received"] = late.isoformat()
    gps.write_text("".join(json.dumps(one) + "\n" for one in reports))
    assert cli.main(["--geotag", str(log), str(nb), str(gps)]) == 1
    assert "the laptop's clock was off, as said above" in capsys.readouterr().out
    assert cli.main(["--geotag", str(log), str(nb), str(gps), "--trust-clock"]) == 0
    with pytest.raises(SystemExit):
        cli.main(["--trust-clock"])
    assert (
        "--trust-clock: only meaningful together with --geotag, --notebook"
        in capsys.readouterr().err
    )


def test_geotag_writes_where_out_says(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    mine = tmp_path / "mia.txt"
    assert cli.main(["--geotag", str(log), str(nb), str(gps), "--out", str(mine)]) == 0
    assert mine.exists() and str(mine) in capsys.readouterr().out
    assert not (tmp_path / "libreta.gps.txt").exists()


def test_geotag_that_places_nothing_writes_nothing_and_exits_one(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    nb.write_text("17:04 Agraciada y Freire\n17:05 Agraciada y Solari\n", encoding="utf-8")
    assert cli.main(["--geotag", str(log), str(nb), str(gps)]) == 1
    assert "No line gained coordinates, so no notebook was written." in capsys.readouterr().out
    assert not (tmp_path / "libreta.gps.txt").exists()


def test_geotag_beside_an_earlier_result_leaves_it_and_says_why(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    assert cli.main(["--geotag", str(log), str(nb), str(gps)]) == 0
    first = (tmp_path / "libreta.gps.txt").read_text(encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["--geotag", str(log), str(nb), str(gps)]) == 1
    assert "already there and was left alone" in capsys.readouterr().err
    assert (tmp_path / "libreta.gps.txt").read_text(encoding="utf-8") == first


def test_geotag_reports_a_gps_log_it_cannot_open_without_a_traceback(capsys, tmp_path):
    log, nb, _ = geotaggable(tmp_path)
    assert cli.main(["--geotag", str(log), str(nb), str(tmp_path / "no.jsonl")]) == 1
    assert capsys.readouterr().err.startswith("error: ")


def test_geotag_reads_the_walk_outing_names(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    assert cli.main(["--geotag", str(log), str(nb), str(gps), "--outing", "o1"]) == 0
    assert cli.main(["--geotag", str(log), str(nb), str(gps), "--outing", "o9"]) == 1
    assert "no walk called 'o9'" in capsys.readouterr().err


def test_geotag_is_a_command_of_its_own(capsys, tmp_path):
    log, nb, gps = geotaggable(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        cli.main(
            ["--geotag", str(log), str(nb), str(gps), "--geocode", str(nb), "--area", "Montevideo"]
        )
    assert stopped.value.code == 2
    assert "--geocode, --geotag: each of these is a command of its own" in capsys.readouterr().err


def test_geocode_writes_the_drawn_streets_when_asked(monkeypatch, capsys, tmp_path):
    from enodia import geocode
    from enodia.streets import read_streets

    nb, answer = geocodable(tmp_path)
    monkeypatch.setattr(geocode, "post_overpass", answer)
    calles = tmp_path / "calles.jsonl"
    assert not calles.exists()
    assert cli.main(["--geocode", str(nb), "--area", "Montevideo"]) == 0
    assert not calles.exists()  # without the flag it writes nothing

    (tmp_path / "libreta.geo.txt").unlink()
    code = cli.main(["--geocode", str(nb), "--area", "Montevideo", "--streets", str(calles)])
    assert code == 0 and f"1 shape into {calles}:" in capsys.readouterr().out
    assert len(read_streets(calles)) == 1  # Agraciada, the only one with two nodes


def test_geocode_says_what_of_the_neighbourhood_it_brought(monkeypatch, capsys, tmp_path):
    from enodia import geocode
    from enodia.streets import read_streets

    nb, answer = geocodable(tmp_path)
    shore = [
        {"lat": -34.9, "lon": -56.2},
        {"lat": -34.9, "lon": -56.19},
        {"lat": -34.89, "lon": -56.19},
    ]
    around = {
        "elements": [
            {"type": "way", "tags": {"building": "yes"}, "geometry": shore},
            {"type": "way", "tags": {"natural": "water"}, "geometry": shore},
            {"type": "way", "tags": {"natural": "water"}, "geometry": shore},
            {"type": "way", "tags": {"leisure": "park"}, "geometry": shore},
            {"type": "way", "tags": {"place": "square"}, "geometry": shore},
            {"type": "way", "tags": {"highway": "primary", "name": "Rambla"}, "geometry": shore},
        ]
    }
    monkeypatch.setattr(
        geocode,
        "post_overpass",
        lambda query, url=None, proxy=None: around if "out geom" in query else answer(query),
    )
    calles = tmp_path / "calles.jsonl"
    flags = ["--geocode", str(nb), "--area", "Montevideo", "--streets", str(calles)]
    assert cli.main([*flags, "--surroundings"]) == 0
    assert (
        f"7 shapes into {calles}: the streets it asked about, 1 building, "
        "2 stretches of water, 2 parks and squares, 1 named street"
    ) in capsys.readouterr().out
    back = read_streets(calles)
    assert len(back) == 1 and len(back.water) == 2 and back.roads[0].name == "Rambla"


def test_reconcile_places_scans_along_the_street_when_given_one(capsys, tmp_path):
    from enodia.streets import Street, StreetMap, write_streets

    log, nb = reconcilable(tmp_path)
    # Through the three crossings of `reconcilable`, bulging north between them.
    bend = (
        (-34.90, -56.190),
        (-34.8995, -56.188),
        (-34.90, -56.186),
        (-34.8995, -56.178),
        (-34.90, -56.170),
    )
    calles = tmp_path / "calles.jsonl"
    write_streets(calles, StreetMap((Street("Curva", bend),)))
    assert cli.main(["--reconcile", str(log), str(nb), "--scans"]) == 0
    plain = capsys.readouterr().out
    assert cli.main(["--reconcile", str(log), str(nb), "--scans", "--streets", str(calles)]) == 0
    assert capsys.readouterr().out != plain  # the street moved the scans


def test_map_add_takes_the_streets_too(capsys, tmp_path):
    from enodia.streets import Street, StreetMap, write_streets

    log, nb = reconcilable(tmp_path)
    calles = tmp_path / "calles.jsonl"
    write_streets(calles, StreetMap((Street("Curva", ((-34.90, -56.190), (-34.90, -56.170))),)))
    mapa = tmp_path / "mapa.jsonl"
    code = cli.main(["--map-add", str(log), str(nb), "--map", str(mapa), "--streets", str(calles)])
    assert code == 0 and "fingerprints from the outing" in capsys.readouterr().out


def test_streets_without_a_command_that_uses_them_is_an_error(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--streets", "calles.jsonl"])
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert (
        "--streets: only meaningful together with --geocode, --reconcile, --map-add, "
        "--notebook-from-gps, --shape --corners, --live-map, --tui or --assistant" in err
    )


def test_reconcile_draws_the_walk_as_a_plan(capsys, tmp_path, monkeypatch):
    from enodia.streets import Street, StreetMap, write_streets

    log, nb = reconcilable(tmp_path)
    calles = tmp_path / "calles.jsonl"
    corner = (-34.8998, -56.189)
    write_streets(
        calles,
        StreetMap(
            streets=(Street("Curva", ((-34.90, -56.190), (-34.90, -56.186), (-34.90, -56.170))),),
            buildings=((corner, (-34.8998, -56.187), (-34.8996, -56.187), corner),),
        ),
    )
    plan = tmp_path / "plano.svg"
    code = cli.main(
        ["--reconcile", str(log), str(nb), "--streets", str(calles), "--svg", str(plan)]
    )
    assert code == 0 and f"Plan drawn into {plan}" in capsys.readouterr().out
    drawn = plan.read_text(encoding="utf-8")
    assert drawn.startswith("<svg xmlns=") and ">Middle<" in drawn
    assert f'fill="{BLOCK}"' in drawn  # the block
    assert 'font-size="6"' not in drawn
    # The names are asked for through the flag. This walk pins no network
    # down, so there is none to write; that the drawing writes them when there
    # is one is the drawing's own test.
    asked = {}
    real = cli.svg_map

    def recording(result, streets=None, **kwargs):
        asked.update(kwargs)
        return real(result, streets, **kwargs)

    monkeypatch.setattr(cli, "svg_map", recording)
    named = tmp_path / "con-nombres.svg"
    code = cli.main(["--reconcile", str(log), str(nb), "--svg", str(named), "--svg-names"])
    assert code == 0 and asked == {"names": True} and named.exists()


def test_a_notebook_of_bare_names_has_no_plan_to_draw(capsys, tmp_path):
    log, _ = reconcilable(tmp_path)
    nb = tmp_path / "sin-coordenadas.txt"
    nb.write_text("17:00 Start\n17:05 Middle\n17:10 End\n")
    plan = tmp_path / "plano.svg"
    assert cli.main(["--reconcile", str(log), str(nb), "--svg", str(plan)]) == 0
    assert "Nothing to draw: a plan needs coordinates" in capsys.readouterr().out
    assert not plan.exists()


@pytest.mark.parametrize(
    ("flags", "says"),
    [
        (
            ["--surroundings"],
            "--surroundings: only meaningful together with --geocode and --streets",
        ),
        (["--buildings"], "unrecognized arguments: --buildings"),
        (["--live-map", "m.html"], "--live-map: only meaningful together with --locate --watch"),
        (
            ["--locate", "--live-map", "m.html"],
            "--live-map: only meaningful together with --locate --watch",
        ),
        (["--svg", "p.svg"], "--svg: only meaningful together with --reconcile"),
        (["--svg-names"], "--svg-names: only meaningful together with --svg"),
        (
            ["--reconcile", "a.jsonl", "b.txt", "--svg-names"],
            "--svg-names: only meaningful together with --svg",
        ),
    ],
)
def test_drawing_flags_without_what_they_need_are_an_error(flags, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    assert says in capsys.readouterr().err


def test_locate_asks_every_radio_the_walk_would_use(monkeypatch, tmp_path, capsys):
    # The capture path and the reconciliation both work on the union of a
    # cycle's radios. Looking yourself up with one card's half is training on
    # the whole and querying with a fraction.
    from enodia import fingerprint

    asked = []
    monkeypatch.setattr(
        fingerprint.ifpeek, "get_wifi_interfaces", lambda: ["wlan0", "wlan1", "wlan2"]
    )
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda card: None)
    monkeypatch.setattr(
        fingerprint.ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: (
            asked.append(interface) or WifiScan([], None)
        ),
    )
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_text("")
    cli.main(["--locate", "--map", str(mapa), "--voice", "none", "-i", "wlan0", "-i", "wlan1"])
    assert asked == ["wlan0", "wlan1"]  # both of the ones asked for, not only the first


def test_locate_with_a_card_the_daemon_does_not_have_is_no_look_at_an_empty_street(
    monkeypatch, tmp_path, capsys
):
    # It was answered, up to ifpeek 1.7.2, as a street with no Wi-Fi on it is. A name typed
    # wrong after -i was a place off the map, and not a card that is not there.
    from enodia import fingerprint

    mapa = two_streets(tmp_path)

    def wifi_scan(interface=None, fresh=False, frequencies=None):
        if interface != "wlan0":
            raise fingerprint.ifpeek.NoWifiInterface("iwd", interface)
        return WifiScan(heard("Bar"), None)

    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda card: None)
    monkeypatch.setattr(fingerprint.ifpeek, "wifi_scan", wifi_scan)
    flags = ["--locate", "--map", str(mapa), "--voice", "none"]
    assert cli.main([*flags, "-i", "wlan9"]) == 1
    out = capsys.readouterr().out
    assert "Cannot scan: wlan9: iwd has no such interface to scan with" in out
    assert "Charlie" not in out and "not on the map" not in out.lower()
    # Beside a card that is there, it is one card that refused, as any other does.
    assert cli.main([*flags, "-i", "wlan9", "-i", "wlan0"]) == 0
    assert 'between "Charlie" and "Delta"' in capsys.readouterr().out


def test_a_card_named_with_a_byte_that_is_no_text_is_refused_at_the_door(tmp_path, capsys):
    # What the shell hands over that is no UTF-8 comes in as half of a pair. A card is
    # asked for by its name and over D-Bus, which takes text and nothing else, so there
    # is no scanning with such a name. The walk began all the same, and ended at its
    # first scan in a traceback, where the name could not be written to the log: a log
    # of no bytes, and a walk that never was.
    for mode in ([], ["--locate"], ["--locate", "--watch"], ["--preflight"]):
        with pytest.raises(SystemExit) as stopped:
            cli.main([*mode, "-i", "wlan0", "-i", "wl\udcf1", "--voice", "none"])
        assert stopped.value.code == 2
        said = capsys.readouterr()
        assert "-i: wl\\udcf1 holds a byte that is no UTF-8" in said.err and said.out == ""
    assert not (tmp_path / "xdg").exists()
    # Text that is not ASCII is text, and a card may well be called by it.
    assert not cli.UNWRITABLE.search("wlan\u00f1\U0001f4e1")


def refusing(monkeypatch, encoding="utf-8", errors="strict"):
    """A standard output that refuses what it cannot write, as that of a terminal may.

    What pytest has in its place while a test runs is its own, and how that one is made
    is nothing for a test to hang on.
    """
    out = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors=errors, newline="\n")
    monkeypatch.setattr(sys, "stdout", out)
    return out


def printed(out):
    """What was printed on it, by the bytes that went out."""
    out.flush()
    return out.buffer.getvalue().decode(out.encoding)


def test_a_log_named_with_a_byte_that_is_no_text_ends_no_walk_where_it_is_named(
    monkeypatch, tmp_path
):
    # What the shell hands over that is no UTF-8 comes in as half of a pair, the name of
    # a file as any other word, and the standard output of a Python before 3.15 refuses
    # to write it. The walk went well and ended in a traceback, at its last line, the
    # one that says where the log is.
    class FakeMonitor:
        marks = 0

        def __init__(self, **kwargs):
            pass

        def resume_from_log(self):
            return 0

        def close(self, timeout=5.0):
            pass

        def scan_networks_loop(self, cycles=0):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    out = refusing(monkeypatch)
    log = tmp_path / "wa\udcf1lk.jsonl"
    assert cli.main(["--voice", "none", "--button", "off", "--log", str(log)]) == 0
    # Spelled as the error stream of every Python spells it, so that a name is the same
    # in what a command prints and in what it complains of.
    assert printed(out).endswith(f"\nStopped.\nLog: {tmp_path}/wa\\udcf1lk.jsonl\n")
    assert out.errors == "strict"  # and the stream is as it was found


def test_a_name_the_terminal_has_no_letter_for_is_spelled_out(monkeypatch, tmp_path):
    # Nor is it only what is no text. A terminal that is not UTF-8 has no letter for a
    # network named in Japanese, and the list of the open ones ended in a traceback at
    # the first of them, on every Python.
    log = tmp_path / "networks.jsonl"
    log.write_text(
        '{"time": "2026-09-05T00:14:03-03:00", "event": "scan", "networks": ['
        '{"ssid": "\\u30c6\\u30b9\\u30c8", "bssid": "11:22:33:44:55:66", "security": "open",'
        ' "signal_dbm": -60},'
        '{"ssid": "Caf\\u00e9", "bssid": "11:22:33:44:55:77", "security": "open",'
        ' "signal_dbm": -70}]}\n'
    )
    out = refusing(monkeypatch, encoding="latin-1")
    assert cli.main(["--open-networks", str(log)]) == 0
    assert printed(out).splitlines() == [
        "2026-09-05T00:14:03-03:00\t-60 dBm\t11:22:33:44:55:66\t\\u30c6\\u30b9\\u30c8",
        "2026-09-05T00:14:03-03:00\t-70 dBm\t11:22:33:44:55:77\tCaf\u00e9",  # which it has
    ]


def test_what_cannot_be_written_is_spelled_out_whatever_the_stream_did_with_it(monkeypatch):
    # Python 3.15 writes a byte that was no UTF-8 as the byte it was, where the ones
    # before it refuse. Half of a pair that is none of those it refuses as they do, and
    # a map made by another program spelled one in the name of a place: `--locate` ended
    # in a traceback at the line that says where you are. Now nothing is refused, and
    # the same is printed by all of them.
    for errors in ("strict", "surrogateescape"):
        out = refusing(monkeypatch, errors=errors)
        with cli.refusing_nothing():
            print("Sta\ud83drt, wa\udcf1lk")
        assert printed(out) == "Sta\\ud83drt, wa\\udcf1lk\n"
        assert out.errors == errors


def test_a_stream_set_to_refuse_nothing_some_other_way_is_left_to(monkeypatch):
    # Python sets its own streams to none of these, so one found so was set so: by
    # PYTHONIOENCODING, or by a program that calls `main`. It writes everything already,
    # or reads it, and the way it does is the one that was chosen.
    for chosen, written in (
        ("replace", b"wa?lk ?\n"),
        ("ignore", b"walk \n"),
        ("xmlcharrefreplace", b"wa&#56561;lk &#12486;\n"),
        ("namereplace", b"wa\\udcf1lk \\N{KATAKANA LETTER TE}\n"),
        ("backslashreplace", b"wa\\udcf1lk \\u30c6\n"),
    ):
        out = refusing(monkeypatch, encoding="ascii", errors=chosen)
        with cli.refusing_nothing():
            assert out.errors == chosen
            print("wa\udcf1lk \u30c6")
        assert printed(out).encode("ascii") == written
    for chosen, read in (
        ("replace", "wa\ufffdlk\n"),
        ("ignore", "walk\n"),
        ("backslashreplace", "wa\\xf1lk\n"),
        ("surrogateescape", "wa\udcf1lk\n"),
    ):
        typed = io.TextIOWrapper(io.BytesIO(b"wa\xf1lk\n"), encoding="utf-8", errors=chosen)
        monkeypatch.setattr(sys, "stdin", typed)
        with cli.refusing_nothing():
            assert typed.errors == chosen and sys.stdin.readline() == read
    # One that only writes all of it, and reads none, is no way to be left reading.
    for chosen in ("xmlcharrefreplace", "namereplace", "strict", "surrogatepass"):
        typed = io.TextIOWrapper(io.BytesIO(b"wa\xf1lk\n"), encoding="utf-8", errors=chosen)
        monkeypatch.setattr(sys, "stdin", typed)
        with cli.refusing_nothing():
            assert sys.stdin.readline() == "wa\udcf1lk\n"
    # Nor is one that writes half of a pair and not what the terminal has no letter for.
    for chosen in ("strict", "surrogateescape", "surrogatepass"):
        out = refusing(monkeypatch, encoding="ascii", errors=chosen)
        with cli.refusing_nothing():
            print("wa\udcf1lk \u30c6")
        assert printed(out) == "wa\\udcf1lk \\u30c6\n" and out.errors == chosen


def test_standard_output_is_as_it_was_found_however_a_command_ends(monkeypatch, capsys):
    # It may be the stream of a program that called `main`, and prints of its own after.
    out = refusing(monkeypatch)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--no-such-flag"])
    assert stopped.value.code == 2 and "--no-such-flag" in capsys.readouterr().err
    assert out.errors == "strict"
    with pytest.raises(RuntimeError), cli.refusing_nothing():
        assert out.errors == "backslashreplace"
        raise RuntimeError("whatever a command ends in")
    assert out.errors == "strict"


def test_what_stands_in_for_standard_output_is_left_as_it_is(monkeypatch):
    # What a test, or a program that calls `main`, has put in its place and is no stream
    # of bytes takes any text as it is.
    kept = io.StringIO()
    monkeypatch.setattr(sys, "stdout", kept)
    with cli.refusing_nothing():
        print("wa\udcf1lk")
    assert kept.getvalue() == "wa\udcf1lk\n"
    # A program may have none, or have closed the one it had: there is nothing to print on.
    monkeypatch.setattr(sys, "stdout", None)
    with cli.refusing_nothing():
        print("to nobody")
    closed = refusing(monkeypatch)
    closed.close()
    with cli.refusing_nothing():
        assert closed.errors == "strict"
    # And one that spells out already is not asked to.
    spelling = refusing(monkeypatch, errors="backslashreplace")
    spelling.reconfigure = lambda **how: pytest.fail(f"asked for {how}")
    with cli.refusing_nothing():
        print("wa\udcf1lk")
    assert printed(spelling) == "wa\\udcf1lk\n" and spelling.errors == "backslashreplace"


SAMPLES = Path(__file__).parent.parent / "samples"


@pytest.fixture
def had_enough(monkeypatch):
    """Standard output is a pipe that whoever was reading has closed, as `head` does.

    What is printed goes into it a line at a time, or waits to be sent as it does as a rule.
    """
    opened = []

    def closed(line_buffering=True):
        reads, writes = os.pipe()
        os.close(reads)
        opened.append(os.fdopen(writes, "w", encoding="utf-8"))
        opened[-1].reconfigure(line_buffering=line_buffering)
        monkeypatch.setattr(sys, "stdout", opened[-1])
        return opened[-1]

    yield closed
    for stream in opened:
        stream.close()  # which raises for what is left in it, as Python's own does at the end


@pytest.mark.parametrize(
    "words",
    [
        ["--open-networks", "LOG"],
        ["--dataset-list", str(SAMPLES)],
        ["--dataset-info", str(SAMPLES / "dolores")],
        ["--reconcile", "LOG", "NOTEBOOK"],
        ["--reconcile", "LOG", "NOTEBOOK", "--check-pace"],
        ["--locate", "WALK", "--map", "MAP", "--gps", "GPS"],
    ],
)
def test_a_reader_that_has_had_enough_ends_what_only_prints_without_a_word(
    words, had_enough, capsys
):
    # `enodia --open-networks LOG | head -1` was its line and a traceback after it. The
    # ones that say what is wrong with a file said "Broken pipe" of it.
    given = {
        "LOG": str(SAMPLES / "dolores" / "dolores-outing.jsonl"),
        "NOTEBOOK": str(SAMPLES / "dolores" / "dolores-notebook.txt"),
        "MAP": str(SAMPLES / "dolores" / "dolores-map.jsonl"),
        "WALK": str(SAMPLES / "dolores_gps" / "dolores-gps-outing.jsonl"),
        "GPS": str(SAMPLES / "dolores_gps" / "dolores-gps-track.jsonl"),
    }
    had_enough()
    assert cli.main([given.get(word, word) for word in words]) == 1
    assert capsys.readouterr().err == ""


def test_a_command_that_had_more_to_do_than_print_says_that_it_was_not_done(
    had_enough, tmp_path, capsys
):
    # The report comes before the file, so ending without a word would leave somebody
    # looking for one that was never written.
    asked = ["--reconcile", str(SAMPLES / "dolores" / "dolores-outing.jsonl")]
    asked += [str(SAMPLES / "dolores" / "dolores-notebook.txt"), "--csv", str(tmp_path / "x.csv")]
    had_enough()
    assert cli.main(asked) == 1
    assert capsys.readouterr().err == f"{cli.NOBODY_READS}\n"
    assert not (tmp_path / "x.csv").exists()


def test_what_was_done_before_anybody_noticed_is_done(had_enough, capsys):
    # What a command prints waits to be sent, and little of it waits until the end: Python
    # found the pipe closed after everything else, and ended with a complaint and 120.
    stream = had_enough(line_buffering=False)
    assert cli.main(["--dataset-list", str(SAMPLES)]) == 0
    assert capsys.readouterr().err == ""
    stream.flush()  # to nobody, and without a word


def test_a_pipe_of_something_else_is_no_matter_of_who_reads(monkeypatch, capsys):
    def broken(parser, args):
        raise BrokenPipeError(errno.EPIPE, "Broken pipe")

    monkeypatch.setattr(cli, "carry_out", broken)
    with pytest.raises(BrokenPipeError):
        cli.main(["--check-map"])


def test_a_byte_that_is_no_text_is_read_as_it_was_typed(monkeypatch):
    # The same the other way round. The standard input of a Python before 3.15 refuses
    # to read a byte that is no UTF-8. It is read as 3.15 reads it, and as a word of the
    # command line is: half of a pair, by which the name of a file that is typed is
    # still the name of that file.
    def typed(sent):
        stream = io.TextIOWrapper(io.BytesIO(sent), encoding="utf-8", errors="strict")
        monkeypatch.setattr(sys, "stdin", stream)
        return stream

    typed(b"wa\xf1lk.jsonl\n")
    with pytest.raises(UnicodeDecodeError):
        sys.stdin.readline()
    stream = typed(b"wa\xf1lk.jsonl\nsecond\n")
    with cli.refusing_nothing():
        answer = sys.stdin.readline().rstrip("\n")
    assert answer == "wa\udcf1lk.jsonl" and os.fsencode(answer) == b"wa\xf1lk.jsonl"
    # A stream that has been read from, and is not at its end, cannot be changed again,
    # and goes on reading whatever comes. One that was not read from is as it was found,
    # and so is one read to its end.
    assert stream.errors == "surrogateescape" and stream.readline() == "second\n"
    untouched = typed(b"")
    with cli.refusing_nothing():
        assert untouched.errors == "surrogateescape"
    assert untouched.errors == "strict"
    ended = typed(b"wa\xf1lk\n")
    with cli.refusing_nothing():
        assert ended.read() == "wa\udcf1lk\n"
    assert ended.errors == "strict"
    # And nothing is asked of what stands in for one, or of none at all.
    for stand_in in (io.StringIO("typed\n"), None):
        monkeypatch.setattr(sys, "stdin", stand_in)
        with cli.refusing_nothing():
            pass


def test_preflight_checks_the_radio_the_walk_will_actually_use(monkeypatch, capsys, tmp_path):
    from enodia import preflight

    monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", lambda: ["wlan0", "wlan1"])
    monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", lambda i: None)
    asked = []

    def scan(interface=None, fresh=False, frequencies=None):
        asked.append(interface)
        return WifiScan([1, 2], None)

    def daemon(card):
        asked.append(card)
        return preflight.ifpeek.WifiDaemon("iwd", card, True)

    monkeypatch.setattr(preflight.ifpeek, "wifi_scan", scan)
    monkeypatch.setattr(preflight.ifpeek, "wifi_daemon", daemon)
    monkeypatch.setattr(preflight, "battery", lambda *a: (80, "Discharging"))
    cli.main(
        [
            "--preflight",
            "--voice",
            "none",
            "--button",
            "off",
            "-i",
            "wlan1",
            "--log",
            str(tmp_path / "l.jsonl"),
        ]
    )
    # Not wlan0, which is the one the kernel lists first: for the scan, for which
    # daemon it goes out through, and for whether that one can be told what to sweep.
    assert asked == ["wlan1", "wlan1", "wlan1"]
    assert "wlan1 (radio on)" in capsys.readouterr().out


def test_a_map_that_cannot_be_read_is_an_error_and_not_a_traceback(capsys, tmp_path):
    # read_map only calls a missing file empty. Everything else has to reach the
    # operator as a sentence about the file, the way --map-add already did.
    directory = tmp_path / "no-es-un-archivo"
    directory.mkdir()
    log, _ = reconcilable(tmp_path)
    for command in (["--check-map"], ["--locate", str(log), "--voice", "none"]):
        assert cli.main([*command, "--map", str(directory)]) == 1
        assert "error:" in capsys.readouterr().err


def test_streets_that_cannot_be_read_stop_the_command_instead_of_being_ignored(capsys, tmp_path):
    # Asked for the geometry and not given it, the answer is an error and not a
    # reconciliation quietly done on the straight lines it was told to stop using.
    log, nb = reconcilable(tmp_path)
    folder = tmp_path / "calles.jsonl"
    folder.mkdir()
    assert cli.main(["--reconcile", str(log), str(nb), "--streets", str(folder)]) == 1
    assert "error:" in capsys.readouterr().err
    assert cli.main(["--map-add", str(log), str(nb), "--streets", str(folder)]) == 1
    assert "error:" in capsys.readouterr().err


def two_walk_log(tmp_path):
    """One file, two walks, each with its own notebook line."""
    log = tmp_path / "walk.jsonl"
    log.write_text(
        "\n".join(
            json.dumps(
                {
                    "time": f"2026-09-{day}T{hour}:0{minute}:00-03:00",
                    "event": "scan",
                    "cycle": 1 + minute,
                    "outing": walk,
                    "networks": [{"ssid": ssid, "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -50}],
                }
            )
            for day, hour, walk, ssid in (
                ("17", 17, "aaaa1111", "Casa"),
                ("18", 18, "bbbb2222", "Bar"),
            )
            for minute in (1, 5)
        )
        + "\n"
    )
    first = tmp_path / "primera.txt"
    first.write_text("date 2026-09-17\n17:00 A\n17:10 B\n")
    second = tmp_path / "segunda.txt"
    second.write_text("date 2026-09-18\n18:00 A\n18:10 B\n")
    return log, first, second


def test_reconcile_says_which_walk_of_the_file_it_read(capsys, tmp_path):
    log, first, second = two_walk_log(tmp_path)
    assert cli.main(["--reconcile", str(log), str(second)]) == 0
    out = capsys.readouterr().out
    assert "holds 2 walks. Reading bbbb2222, not aaaa1111." in out
    assert "Bar" in out and "Casa" not in out

    assert cli.main(["--reconcile", str(log), str(first), "--outing", "aaaa1111"]) == 0
    out = capsys.readouterr().out
    assert "Reading aaaa1111, not bbbb2222." in out
    assert "Casa" in out and "Bar" not in out


def test_the_walk_can_be_given_by_the_beginning_of_its_name(capsys, tmp_path):
    # Thirty-two digits are named by eight, which is what is said of them and what is taken.
    log, first, _ = two_walk_log(tmp_path)
    whole = {"aaaa1111": "aaaa1111" + "2c" * 12, "bbbb2222": "bbbb2222" + "3d" * 12}
    text = log.read_text(encoding="utf-8")
    for short, name in whole.items():
        text = text.replace(short, name)
    log.write_text(text, encoding="utf-8")
    for wanted in ("aaaa1111", "a", whole["aaaa1111"]):
        assert cli.main(["--reconcile", str(log), str(first), "--outing", wanted]) == 0
        out = capsys.readouterr().out
        assert "holds 2 walks. Reading aaaa1111, not bbbb2222." in out and "Casa" in out
    mapa = tmp_path / "mapa.jsonl"
    add = ["--map-add", str(log), str(first), "--map", str(mapa), "--outing", "aaaa"]
    assert cli.main(add) == 0
    assert "/aaaa1111 added to" in capsys.readouterr().out
    assert cli.main(add) == 0
    assert "/aaaa1111 is already in" in capsys.readouterr().out
    assert {one.outing for one in read_map(mapa)} == {
        f"2026-09-17T17:01:00-03:00/{whole['aaaa1111']}"
    }


def test_a_walk_the_file_does_not_hold_is_an_error_not_an_empty_report(capsys, tmp_path):
    log, first, _ = two_walk_log(tmp_path)
    assert cli.main(["--reconcile", str(log), str(first), "--outing", "cccc3333"]) == 1
    assert "no walk called 'cccc3333'" in capsys.readouterr().err


def test_a_log_of_one_walk_says_nothing_about_choosing_it(capsys, tmp_path):
    log, nb = reconcilable(tmp_path)
    assert cli.main(["--reconcile", str(log), str(nb)]) == 0
    assert "walks. Reading" not in capsys.readouterr().out


def test_map_add_takes_the_walk_too(capsys, tmp_path):
    log, first, _ = two_walk_log(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    code = cli.main(["--map-add", str(log), str(first), "--map", str(mapa), "--outing", "aaaa1111"])
    assert code == 0
    out = capsys.readouterr().out
    assert "Reading aaaa1111" in out and "/aaaa1111 added to" in out


def test_outing_without_a_command_that_reads_a_log_is_an_error(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--outing", "aaaa1111"])
    assert stopped.value.code == 2
    assert (
        "--outing: only meaningful together with --reconcile, --map-add, --map-split, "
        "--export-public, --geotag, --notebook-from-gps, --shape, --locate LOG or --geocode "
        "--marks" in capsys.readouterr().err
    )


def test_a_log_that_cannot_be_read_is_left_to_the_command_to_report(capsys, tmp_path):
    # say_which_walk opens the file first, and a failure there is not its news
    # to break: the command that follows reports it with its own message.
    missing = tmp_path / "no-esta.jsonl"
    nb = tmp_path / "libreta.txt"
    nb.write_text("17:00 A\n17:10 B\n")
    assert cli.main(["--reconcile", str(missing), str(nb)]) == 1
    captured = capsys.readouterr()
    assert "walks. Reading" not in captured.out
    assert "error:" in captured.err


def test_a_destination_that_cannot_be_written_to_is_an_error_not_a_traceback(capsys, tmp_path):
    # The report has already printed by then, which makes a traceback after it
    # the worst of both: an answer on the screen and a crash under it.
    log, nb = reconcilable(tmp_path)
    folder = tmp_path / "un-directorio"
    folder.mkdir()
    for flag in ("--csv", "--geojson", "--svg"):
        assert cli.main(["--reconcile", str(log), str(nb), flag, str(folder)]) == 1
        assert "error:" in capsys.readouterr().err


def test_a_file_that_could_not_all_be_written_is_the_one_from_before(capsys, tmp_path):
    # Written into the name itself, a file is empty before its first line goes in: a disk
    # that filled half way left a table that stops in the middle where the whole one of
    # the walk before had been. Half a table reads like the table of a shorter walk, and
    # half a GeoJSON or half a plan is a file that nothing opens.
    log, nb = reconcilable(tmp_path)
    for flag in ("--csv", "--geojson", "--svg"):
        out = tmp_path / f"walk.{flag.strip('-')}"
        assert cli.main(["--reconcile", str(log), str(nb), flag, str(out)]) == 0
        whole = out.read_bytes()
        assert len(whole) > 500
        capsys.readouterr()
        with no_room_past(100):
            code = cli.main(["--reconcile", str(log), str(nb), flag, str(out)])
        assert code == 1 and "error:" in capsys.readouterr().err
        assert out.read_bytes() == whole
        # Nor is one made that was not there, with the first hundred bytes of it.
        new = tmp_path / f"new.{flag.strip('-')}"
        with no_room_past(100):
            assert cli.main(["--reconcile", str(log), str(nb), flag, str(new)]) == 1
        capsys.readouterr()
        assert not new.exists()
    # And nothing is left beside them, of what was being written.
    assert sorted(one.name for one in tmp_path.iterdir()) == [
        "libreta.txt",
        "networks.jsonl",
        "walk.csv",
        "walk.geojson",
        "walk.svg",
    ]


def test_geocode_reports_a_streets_file_it_cannot_write(monkeypatch, capsys, tmp_path):
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    monkeypatch.setattr(geocode, "post_overpass", answer)
    folder = tmp_path / "un-directorio"
    folder.mkdir()
    code = cli.main(["--geocode", str(nb), "--area", "Montevideo", "--streets", str(folder)])
    assert code == 1
    assert "error:" in capsys.readouterr().err


def test_geocode_takes_the_marks_of_one_walk_of_the_log(monkeypatch, capsys, tmp_path):
    # The same bug as the reconciliation's, hidden one subsystem over: an old
    # notebook geocoded against a file of two walks came back with the times of
    # the other one.
    from enodia import geocode

    nb, answer = geocodable(tmp_path)
    nb.write_text("#1 Agraciada y Freire\n#2 Agraciada y Solari\n", encoding="utf-8")
    monkeypatch.setattr(geocode, "post_overpass", answer)
    marks = tmp_path / "walk.jsonl"
    marks.write_text(
        "\n".join(
            json.dumps(
                {
                    "time": f"2026-09-{day}T{hour}:{minute:02d}:00-03:00",
                    "event": "mark",
                    "number": number,
                    "outing": walk,
                }
            )
            for day, hour, walk in (("17", 17, "aaaa1111"), ("18", 18, "bbbb2222"))
            for number, minute in ((1, 0), (2, 10))
        )
        + "\n"
    )
    code = cli.main(
        [
            "--geocode",
            str(nb),
            "--area",
            "Montevideo",
            "--marks",
            str(marks),
            "--outing",
            "aaaa1111",
        ]
    )
    assert code == 0
    assert "holds 2 walks. Reading aaaa1111, not bbbb2222." in capsys.readouterr().out


def test_the_preflight_closes_the_voice_it_opened(monkeypatch, tmp_path):
    # It builds one only so that `check_voice` has something to speak through,
    # and that voice queues its speech on a thread of its own. Leaving the
    # thread behind is invisible in a command that exits straight afterwards,
    # and is not in one that comes back to a menu and runs the check again.
    from enodia import preflight

    closed = []
    real = cli.make_voice

    def watched(name):
        made = real(name)
        monkeypatch.setattr(made, "close", lambda: closed.append(name))
        return made

    monkeypatch.setattr(cli, "make_voice", watched)
    monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", lambda: ["wlan0"])
    monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", lambda i: None)
    monkeypatch.setattr(
        preflight.ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan([1], None),
    )
    monkeypatch.setattr(
        preflight.ifpeek, "wifi_daemon", lambda card: preflight.ifpeek.WifiDaemon("iwd", card, True)
    )
    monkeypatch.setattr(preflight, "battery", lambda *a: (80, "Discharging"))
    monkeypatch.setattr(voice_module.shutil, "which", lambda name: None)
    cli.main(["--preflight", "--voice", "espeak", "--button", "off", "--log", str(tmp_path / "l")])
    assert closed == ["espeak"]


def test_the_preflight_tries_the_voice_in_both_languages_of_the_walk(monkeypatch):
    seen = {}

    def run_preflight(voice, *args, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(cli, "run_preflight", run_preflight)
    argv = ["--preflight", "--voice", "none", "--button", "off"]
    assert cli.main([*argv, "--lang", "en-GB", "--ssid-lang", "de-DE"]) == 0
    assert seen["langs"] == ("en-GB", "de-DE")
    assert seen["aloud"] is False
    assert cli.main([*argv, "--aloud"]) == 0
    assert seen["aloud"] is True


def test_aloud_without_a_preflight_is_an_error(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--aloud"])
    assert stopped.value.code == 2
    assert "--aloud: only meaningful together with --preflight" in capsys.readouterr().err


@pytest.fixture
def looks(monkeypatch):
    """How each look of the preflight was made. The clock is adrift until it has been set."""
    looks = SimpleNamespace(aloud=[], ran=[])

    def run_preflight(voice, *args, **kwargs):
        looks.aloud.append(kwargs["aloud"])
        voice = Check("voice", OK, "spoke" if kwargs["aloud"] else "can speak. To hear it: --aloud")
        if looks.ran:
            return [voice, Check("clock", OK, "right")]
        return [voice, Check("clock", WARN, "adrift", Step("Set it:", ("set clock",), fixes=True))]

    def run_line(line):
        looks.ran.append(line)
        return 0

    monkeypatch.setattr(cli, "run_preflight", run_preflight)
    monkeypatch.setattr(repair, "run_line", run_line)
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    return looks


FIXING = ["--preflight", "--fix", "--voice", "none", "--button", "off"]


def test_fix_asks_runs_and_checks_again_without_speaking_twice(monkeypatch, capsys, looks):
    asked = []
    monkeypatch.setattr(cli, "input", lambda prompt: asked.append(prompt) or "y", raising=False)
    assert cli.main([*FIXING, "--aloud"]) == 0
    assert len(asked) == 1 and looks.ran == ["set clock"] and looks.aloud == [True, False]
    out = capsys.readouterr().out
    assert out.startswith("OK    voice       spoke\nWARN  clock       adrift\n")
    # It was heard, so the second list does not say how to hear it.
    assert out.endswith("OK    voice       spoke\nOK    clock       right\n\nReady to go.\n")


def test_a_headset_connected_while_fix_asks_is_there_for_the_second_look(monkeypatch, capsys):
    from enodia.button import InputDevice

    connected = []
    seen = []

    def run_preflight(voice, button, *args, **kwargs):
        seen.append(button if button is None else [one.name for one in button.described.values()])
        return [Check("clock", WARN, "adrift", Step("Set it:", ("set clock",), fixes=True))]

    def connect_it(prompt):
        connected.append(InputDevice(Path("/dev/input/event13"), "Buds", frozenset({164}), 5))
        return "y"

    monkeypatch.setattr(cli, "run_preflight", run_preflight)
    monkeypatch.setattr(repair, "run_line", lambda line: 0)
    monkeypatch.setattr(repair, "PATIENCE_S", 0.0)
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(cli, "find_button_devices", lambda: list(connected))
    monkeypatch.setattr(cli, "input", connect_it, raising=False)
    assert cli.main(["--preflight", "--fix", "--voice", "none"]) == 0
    assert seen == [None, ["Buds"]]
    # The preflight has a line of its own to say that there is none.
    assert "No headset button found" not in capsys.readouterr().out


def test_without_fix_nothing_is_asked_and_the_way_to_ask_is_said(capsys, looks):
    assert cli.main([one for one in FIXING if one != "--fix"]) == 0
    assert "With --fix, Enodia asks about 1, and runs what you say yes to." in (
        capsys.readouterr().out
    )
    assert looks.ran == []


def test_fix_needs_somebody_to_ask(monkeypatch, capsys, looks):
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    assert cli.main(FIXING) == 2
    assert "there is no terminal here to ask on" in capsys.readouterr().err
    assert looks.aloud == []


def test_ctrl_c_leaves_the_preflight_with_nothing_more_run(monkeypatch, capsys, looks):
    def leave(prompt):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "input", leave, raising=False)
    assert cli.main(FIXING) == 130
    assert capsys.readouterr().out.endswith("\nStopped.\n") and looks.ran == []


def test_fix_without_a_preflight_is_an_error(capsys):
    for argv in (["--fix"], ["--fix", "--assistant"]):
        with pytest.raises(SystemExit) as stopped:
            cli.main(argv)
        assert stopped.value.code == 2
        assert "--fix: only meaningful together with --preflight" in capsys.readouterr().err


def test_the_preflight_checks_the_channels_of_a_walk_that_chooses_them(monkeypatch):
    seen = {}

    def run_preflight(voice, *args, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(cli, "run_preflight", run_preflight)
    argv = ["--preflight", "--voice", "none", "--button", "off"]
    assert cli.main(argv) == 0
    assert seen["sweep"] == "busy"
    assert cli.main([*argv, "--sweep", "busy"]) == 0
    assert seen["sweep"] == "busy"
    # A walk that sweeps every channel, or reads the daemon's view, chooses none.
    assert cli.main([*argv, "--sweep", "all"]) == 0
    assert seen["sweep"] == "all"
    assert cli.main([*argv, "--no-fresh"]) == 0
    assert seen["sweep"] == "all"


def test_ctrl_c_while_the_outing_is_starting_does_not_end_in_a_traceback(monkeypatch, capsys):
    # The handler used to cover only the scan loop, so Ctrl+C while the speech
    # engine was starting, while the log was read back, or while a headset was
    # opened came out as a traceback. Harmless for a process that was ending
    # anyway, and the end of an assistant that expected control back.
    def refuse(**kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "WifiMonitor", refuse)
    assert cli.main(["--voice", "none", "--button", "off", "--log", "walk.jsonl"]) == 0
    assert capsys.readouterr().out.endswith("\nStopped.\nLog: walk.jsonl\n")


def test_a_monitor_that_was_never_built_still_closes_the_voice_it_was_given(monkeypatch, capsys):
    closed = []
    real = cli.make_voice

    def watched(name):
        made = real(name)
        monkeypatch.setattr(made, "close", lambda: closed.append(name))
        return made

    def refuse(**kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "make_voice", watched)
    monkeypatch.setattr(cli, "WifiMonitor", refuse)
    assert cli.main(["--voice", "none", "--button", "off", "--log", "walk.jsonl"]) == 0
    assert closed == ["none"]


def test_an_interrupted_outing_closes_the_monitor_it_built(monkeypatch, capsys):
    # The monitor closes the voice it holds, the button it was given, and waits
    # for its own thread. A second outing started from the same run needs all
    # three to have happened.
    class FakeMonitor:
        marks = 0
        closed = False

        def __init__(self, **kwargs):
            pass

        def resume_from_log(self):
            return 0

        def scan_networks_loop(self, cycles=0):
            raise KeyboardInterrupt

        def close(self, timeout=5.0):
            FakeMonitor.closed = True

    monkeypatch.setattr(cli, "WifiMonitor", FakeMonitor)
    assert cli.main(["--voice", "none", "--button", "off", "--log", "walk.jsonl"]) == 0
    assert FakeMonitor.closed
    assert capsys.readouterr().out.endswith("\nStopped.\nLog: walk.jsonl\n")


def test_bare_enodia_still_walks_and_the_menu_needs_its_own_flag(monkeypatch, capsys):
    # Nothing that already works changes behaviour. Somebody who types `enodia`
    # expecting to scan is not handed a menu.
    walked = []
    monkeypatch.setattr(cli, "run_walk", lambda args: walked.append(args) or 0)
    assert cli.main(["--voice", "none", "--button", "off", "--log", "walk.jsonl"]) == 0
    assert len(walked) == 1

    from enodia import assistant

    asked = []
    monkeypatch.setattr(assistant, "run_assistant", lambda args: asked.append(args) or 0)
    assert cli.main(["--assistant", "--voice", "none", "--button", "off"]) == 0
    assert len(asked) == 1 and len(walked) == 1


@pytest.mark.parametrize(
    "flags",
    [
        ["--preflight"],
        ["--button", "list"],
        ["--open-networks", "walk.jsonl"],
        ["--reconcile", "walk.jsonl", "libreta.txt"],
        ["--map-add", "walk.jsonl", "libreta.txt"],
        ["--locate"],
        ["--check-map"],
        ["--geocode", "libreta.txt", "--area", "Montevideo"],
    ],
)
def test_the_assistant_refuses_the_commands_it_is_the_menu_for(flags, capsys):
    # Two instructions at once. Running the command instead of the menu would
    # be answering a question nobody asked.
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--assistant", *flags])
    assert stopped.value.code == 2
    assert "is a command of its own, and the assistant is the menu that runs them" in (
        capsys.readouterr().err
    )


@pytest.mark.parametrize(
    "flags",
    [
        ["--reconcile", "walk.jsonl", "libreta.txt", "--map-add", "walk.jsonl", "libreta.txt"],
        ["--map-add", "walk.jsonl", "libreta.txt", "--check-map"],
        ["--locate", "--check-map"],
        ["--preflight", "--button", "list"],
        ["--open-networks", "walk.jsonl", "--export-public", "walk.jsonl", "libreta.txt"],
        ["--geocode", "libreta.txt", "--area", "Montevideo", "--reconcile", "w.jsonl", "l.txt"],
    ],
)
def test_two_commands_on_one_line_are_refused_and_neither_is_run(
    flags, capsys, tmp_path, monkeypatch
):
    # One of the two used to run and the other was dropped without a word:
    # `--reconcile ... --map-add ...` printed a report, exited 0, and the map
    # nobody had added anything to was left for somebody to find out about later.
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        cli.main(flags)
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert "each of these is a command of its own, so give them one at a time" in err
    assert all(flag in err for flag in flags if flag.startswith("--") and flag != "--area")
    assert list(tmp_path.iterdir()) == []


def test_the_assistant_may_be_told_which_files_to_use(monkeypatch):
    # It reaches the map, the logs, the GPS, the streets and the live map, so
    # naming any is meaningful with it, where naming one without a command that
    # uses it is still an error.
    from enodia import assistant

    seen = []
    monkeypatch.setattr(assistant, "run_assistant", lambda args: seen.append(args) or 0)
    assert cli.main(["--assistant", "--map", "otro.jsonl", "--dir", "~/paseos"]) == 0
    assert seen[0].map == "otro.jsonl" and seen[0].dir == "~/paseos"
    files = ["--gps", "gps.jsonl", "--streets", "calles.jsonl", "--live-map", "vivo.html"]
    assert cli.main(["--assistant", *files, "--trust-clock"]) == 0
    assert (seen[1].gps, seen[1].streets, seen[1].live_map) == (files[1], files[3], files[5])
    assert seen[1].trust_clock

    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", "--map", "otro.jsonl"])
    assert stopped.value.code == 2
