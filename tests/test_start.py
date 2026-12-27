"""`--tui` with nothing to show: choosing it on the terminal."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import test_tui
from test_geotag import gps, jsonl, route
from test_tui import LEGS, WENT, Someone, cycle_of, known, spot

from enodia import cli, start
from enodia.assistant import Session
from enodia.fingerprint import write_map
from enodia.netlog import read_log
from enodia.start import FOLLOW, Start, choose, draw, press
from enodia.streets import Street, StreetMap, write_streets
from enodia.system import data_dir, map_path
from enodia.terminal import ENTER, LEAVE

# The terminal of a test, and a radio that hears the walk, as the screen it starts has them.
desk, follow = test_tui.desk, test_tui.follow


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Where the walks go, with a walk in it, its GPS, the streets, and the map where maps go."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    walks = data_dir()
    walks.mkdir(parents=True)
    jsonl(walks / "paseo.jsonl", [cycle_of(one) for one in range(1, len(WENT) + 1)])
    gps(walks, route(LEGS, skip=range(170, 190)))
    map_path().parent.mkdir()
    write_map(map_path(), known())
    line = (spot(-50, 100), spot(1600, 100))
    write_streets(walks / "calles.jsonl", StreetMap(streets=(Street("Sur", line),)))
    return walks


def starting(*flags):
    args = cli.build_parser().parse_args(["--tui", *flags])
    session = Session(
        args=args,
        ask=lambda _: "",
        say=lambda _: None,
        where=str(data_dir()),
        map_file=Path(args.map) if args.map else map_path(),
        streets=Path(args.streets) if args.streets else None,
    )
    return Start(session)


def pressing(at, *keys):
    for key in keys:
        press(key, at)
    return at


def text(at, width=100, height=30):
    return [line.rstrip() for line in draw(at, width, height).text()]


def test_what_there_is_is_found_and_said_as_a_command(home):
    at = starting()
    assert [one.name for one in at.lines] == ["Show", "Map", "Walk", "GPS", "Streets"]
    assert at.map.value == map_path() and at.walk.value.token == "o1"
    assert at.streets.value == home / "calles.jsonl"
    # The GPS of a walk takes a while to find, and is not looked for until somebody stays.
    assert at.pending and at.gps.value is None
    at.look()
    assert not at.pending and at.gps.value.log == home / "gps.jsonl"
    assert "on for 100% of the walk" in at.gps.word
    assert at.as_command() == (
        f"enodia --locate {home / 'paseo.jsonl'} --gps {home / 'gps.jsonl'} "
        f"--streets {home / 'calles.jsonl'} --tui"
    )
    lines = text(at)
    assert "E N O D I A  /  START" in lines[1] and lines[-1].split()[-2:] == ["q", "quit"]
    assert lines[4].split()[:3] == [">", "Show", "<"] and lines[4].endswith("1 of 2")
    assert "~/xdg/enodia/map/map.jsonl" in lines[5] and "28 scans  o1" in lines[6]
    # All of it, however long, since it is there to be copied.
    said = " ".join(line.strip() for line in lines[lines.index("") + 1 : -1] if line.strip())
    assert f"As a command: {at.as_command()}" in said


def test_a_walk_of_several_is_named_by_the_first_digits_of_its_name(home):
    # The whole of thirty-two made the line of the walk, and the command, twice as long.
    name = "3f9a2c1d5b7e80461c2d3e4f5a6b7c8d"
    log = home / "paseo.jsonl"
    with log.open("a", encoding="utf-8") as more:
        for line in log.read_text(encoding="utf-8").splitlines():
            more.write(json.dumps({**json.loads(line), "outing": name}) + "\n")
    at = starting()
    if at.walk.value.token != name:
        pressing(at, "down", "down", "right")
    assert at.walk.value.token == name
    assert at.as_command().startswith(f"enodia --locate {log} --outing 3f9a2c1d --")
    shown = "\n".join(text(at))
    assert "28 scans  3f9a2c1d" in shown and name not in shown
    # What is run is run on the walk of that name and no other.
    pressing(at, "enter")
    assert at.wanted[0].outing == name


def test_the_arrows_go_from_one_line_to_another_and_change_it(home):
    at = pressing(starting(), "down", "down", "down")
    at.look()
    assert at.lines[at.chosen] is at.gps
    assert pressing(at, "right").gps.value is None and "--gps" not in at.as_command()
    assert pressing(at, "right").gps.value is not None
    assert pressing(at, "down", "down").chosen == 0 and pressing(at, "up").chosen == 4
    assert pressing(at, "left").streets.value is None and "--streets" not in at.as_command()
    # What is said of the line that somebody is at.
    assert "What OpenStreetMap draws" in "".join(text(at))
    pressing(at, "up", "up", "up")
    assert "320 fingerprints" in "".join(text(at))
    # Followed, a walk has other things to choose, and they are as the command line had them.
    live = pressing(starting("--travel", "car"), "right")
    assert live.what.value == FOLLOW
    assert [one.name for one in live.lines] == ["Show", "Map", "Going", "Log", "GPS", "Streets"]
    assert live.travel.value == "car" and live.keep.value and live.beside.value is None
    assert live.as_command().startswith("enodia --locate --watch --log FILE --travel car ")
    pressing(live, "down", "down", "right", "down", "right")
    assert (live.travel.value, live.keep.value) == ("auto", False)
    assert live.as_command() == (
        f"enodia --locate --watch --travel auto --streets {home / 'calles.jsonl'} --tui"
    )


def test_enter_asks_for_what_the_command_would(home):
    at = pressing(starting("--along", "matches"), "enter")
    asked, chart = at.wanted
    assert chart == map_path() and not at.pending
    assert (asked.locate, asked.outing, asked.tui, asked.watch) == (
        str(home / "paseo.jsonl"),
        "o1",
        True,
        False,
    )
    assert (asked.gps, asked.streets) == (str(home / "gps.jsonl"), str(home / "calles.jsonl"))
    # What the command line said and this does not choose is kept.
    assert asked.along == "matches"
    live = pressing(starting("--cycles", "3"), "right", "enter")
    asked, _ = live.wanted
    assert (asked.locate, asked.watch, asked.tui, asked.gps) == ("", True, True, None)
    assert (asked.travel, asked.cycles) == ("foot", 3)
    # In a directory of its own, and not among the walks, which `--resume` carries on.
    assert Path(asked.log).parent == home / "watch" and not Path(asked.log).exists()
    kept = pressing(starting(), "right", "down", "down", "down", "right", "enter")
    assert kept.wanted[0].log is None


def test_what_is_named_on_the_command_line_is_what_is_chosen(home, tmp_path):
    other = gps(tmp_path, route(LEGS), "otro.jsonl")
    streets = tmp_path / "otras.jsonl"
    write_streets(streets, StreetMap(streets=(Street("Norte", (spot(0, -90), spot(9, -90))),)))
    at = starting("--gps", str(other), "--streets", str(streets))
    at.look()
    # The one that was asked for is the only GPS, and the first of the streets.
    assert [track and track.log for _, track in at.gps.values] == [other, None]
    assert [path for _, path in at.streets.values] == [streets, home / "calles.jsonl", None]
    # A map that is not there is said not to be when it is asked for, and not left out.
    missing = starting("--map", str(tmp_path / "no.jsonl"))
    assert missing.map.value == tmp_path / "no.jsonl"
    pressing(missing, "down").look()
    assert "There is no such file." in "".join(text(missing))
    assert f"--map {tmp_path / 'no.jsonl'}" in missing.as_command()


def test_with_nothing_to_show_it_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    at = starting()
    assert at.map.value is None and at.walk.value is None
    lines = "\n".join(text(at))
    assert "none found. --map-add builds one" in lines and "--dir says where they are" in lines
    assert "As a command: enodia --locate LOG" in lines
    assert (
        pressing(at, "enter").wanted is None
        and at.said == "There is no map to look anything up in."
    )
    assert at.said in "\n".join(text(at))
    # Any other key takes it away.
    assert pressing(at, "down").said == ""
    write_map(tmp_path / "mapa.jsonl", known())
    with_map = pressing(starting(), "enter")
    assert with_map.map.value == Path.cwd() / "mapa.jsonl"
    assert with_map.wanted is None and with_map.said == "There is no walk to go through."
    # And a walk can be followed with no walk kept.
    assert pressing(starting(), "right", "enter").wanted is not None


def test_it_is_drawn_in_whatever_there_is(home):
    at = starting("--streets", str(home / ("calle-" * 30 + ".jsonl")))
    at.look()
    for width in (44, 66, 100, 200):
        for height in (12, 20, 24, 50):
            for chosen in range(5):
                at.chosen = chosen
                lines = draw(at, width, height).text()
                assert len(lines) == height and {len(line) for line in lines} == {width}
                assert lines[-1].split()[:3] == ["↑", "↓", "choose"]
    # A path is cut at its beginning, which says the least of it.
    at.chosen = 4
    assert "…" in text(at, 66, 20)[6] and "calle-.jsonl >" in text(at, 66, 20)[6]
    assert text(at, 43, 30)[0] == "Choosing takes 44 by 12. q leaves"


def test_somebody_chooses_and_is_not_kept_waiting_for_a_gps(home, monkeypatch):
    looked = []
    tracks_of = start.tracks_of
    monkeypatch.setattr(start, "tracks_of", lambda *said: looked.append(1) or tracks_of(*said))
    someone = Someone((0.05, "down", "down"), (0.1, "down"), (1.0, "enter"))
    at = starting()
    choose(at, someone)
    # It was looked for once, when no key had come for a while, and said meanwhile.
    assert looked == [1] and at.wanted is not None and not at.left
    waiting, found = ["".join(lines) for _, lines in (someone.seen[-2], someone.seen[-1])]
    assert "Looking for a GPS that was on during this walk." in waiting and "100%" not in waiting
    assert "on for 100% of the walk" in found and "Looking" not in found
    leaving = Someone((0.5, "q"))
    gone = starting()
    choose(gone, leaving)
    assert gone.left and gone.wanted is None


def test_the_command_goes_through_a_walk_and_comes_back_for_another(desk, home):
    back = (LEAVE + ENTER).encode()
    status, sent = desk(
        ["--tui"],
        (b"on for 100%", b"\r"),
        (b" quit", b"n"),
        (b"x wrong block", b"q"),
        (back, b"\x1b[C"),
        (b"a walk as you go", b"q"),
    )
    assert status == 0 and sent.count(ENTER) == 3
    assert sent.startswith(f"Looking at the walks in {home}")
    assert f"Reading {home / 'paseo.jsonl'} and {home / 'gps.jsonl'}" in sent
    assert "FIELD REPLAY" in sent and "GPS / Asterpipe" in sent


def test_what_goes_wrong_is_said_where_it_was_asked_for(desk, home, tmp_path):
    flags = ["--tui", "--map", str(tmp_path / "no.jsonl")]
    status, sent = desk(flags, (b"Enter", b"\r"), (b"no such map", b"q"))
    assert status == 0 and "FIELD REPLAY" not in sent
    assert f"error: {tmp_path / 'no.jsonl'}: no such map." in sent


def test_the_command_follows_a_walk_from_there(desk, follow, home):
    flags = ["--tui", "--map", str(follow.map), "-t", "0", "--voice", "none", "--cycles", "3"]
    status, sent = desk(flags, (b"Enter", b"\x1b[C"), (b"a walk as you go", b"\r"))
    assert status == 0 and " live on mapa.jsonl, into " in sent and "FIELD LIVE" in sent
    (kept,) = (home / "watch").glob("*.jsonl")
    # Each of the three scans, and what the run said after it.
    assert [one.event for one in read_log(kept)] == ["scan", "answer"] * 3


def test_it_takes_a_terminal(capsys, home):
    assert cli.main(["--tui"]) == 1
    assert "--tui draws on the whole terminal, and there is none here" in capsys.readouterr().err
