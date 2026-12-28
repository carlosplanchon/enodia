"""A run on the terminal, from its log or as it goes, by somebody who presses keys and looks."""

import hashlib
import json
import os
import re
import select
import termios
import threading
from collections import deque
from dataclasses import replace
from itertools import count, pairwise
from math import dist, inf
from pathlib import Path
from statistics import mean

import pytest
from test_geotag import START, also, at, gps, jsonl, route
from test_replay import BEFORE, changed_in, fingerprints, in_view, lived, run_log, spot

from enodia import cli, netlog, tui
from enodia.channels import Scanning
from enodia.fingerprint import (
    AUTO,
    ON_FOOT,
    TRAVELS,
    Apart,
    Fingerprint,
    InView,
    LiveRun,
    Location,
    Pace,
    Place,
    RadioBlocked,
    Side,
    read_map,
    write_map,
)
from enodia.geotag import LiveGps
from enodia.netlog import (
    LogRecord,
    NetworkLog,
    SeenNetwork,
    network_from_json,
    read_log,
    records_for_outing,
)
from enodia.replay import (
    AsRecorded,
    Blocks,
    Compared,
    LiveCheck,
    Moment,
    Rerun,
    RunCheckError,
    Ways,
    check_run,
    cycles_of,
    go_through,
    moment_of,
)
from enodia.streets import Street, StreetMap, write_streets
from enodia.terminal import COLORS_256, NO_COLOR, TRUE_COLOR, Canvas, blend, style
from enodia.track import GpsTrack
from enodia.tui import (
    AMBER,
    BARE,
    BLOCK,
    CORAL,
    CYAN,
    FRESH,
    GAP_S,
    GREY,
    GROUND,
    GROUNDS,
    GROUNDS_256,
    HELP,
    INKS,
    LEADER,
    LEAST,
    LIKE,
    LOOSE,
    MINT,
    NAME_WITHIN,
    NAMES,
    PAGE,
    PARK,
    PINNED,
    QUARTERS,
    ROAD,
    SPEEDS,
    SURE,
    TIES,
    TRAIL,
    WATER,
    WHITE,
    ZOOMS,
    Dots,
    Live,
    Name,
    Plan,
    Recorded,
    Underway,
    View,
    Watching,
    Window,
    draw,
    go_through_it,
    press,
    state_of,
)

# A walk down Calle Real at 2 m/s, a scan every ten seconds, that has each thing there is to
# see in it: what the run had to say after each scan, and what was wrong with that by a GPS
# that left the street in the end, and had no position for a while.
WENT = [
    ("not on the map", "no place given"),
    ("too weak", "no place given"),
    *[("uncertain", None)] * 3,
    *[("placed", None)] * 6,
    ("held", "wrong block"),
    *[("radio blocked", None)] * 2,
    *[("placed", None)] * 10,
    ("held", None),
    ("held", "off the map"),
    *[("not on the map", None)] * 4,
]
STRANGERS = [
    {
        "ssid": f"X{number}",
        "bssid": f"02:00:00:00:01:{number:02x}",
        "frequency": 2412,
        "signal_dbm": -60,
    }
    for number in range(12)
]
LEGS = [
    (-10, spot(-20)),
    (235, spot(470)),
    (240, spot(480, 30)),
    (250, spot(480, 80)),
    (400, spot(480, 400)),
]


def heard(cycle):
    """What each scan hears: the street, but for the ones that hear another or none of it."""
    if cycle in (1, 12) or cycle > 24:
        return STRANGERS
    if cycle == 2:
        return STRANGERS[:4] + in_view(20)
    if cycle in (22, 23):  # it is back where it was a minute and a half before
        return in_view(200)
    return in_view(20.0 * (cycle - 1))


def cycle_of(cycle):
    record = {
        "time": at(10 * (cycle - 1) + 0.25).isoformat(timespec="milliseconds"),
        "outing": "o1",
        "cycle": cycle,
    }
    if cycle in (13, 14):
        return {**record, "event": "scan_failed", "reason": "radio soft blocked (rfkill)"}
    swept = {"swept": [2412, 2437, 2462]} if cycle in (5, 6) else {}
    return {**record, **swept, "event": "scan", "networks": heard(cycle)}


def known():
    """The street, with a block of it that has no coordinates, and one of another street, three
    hundred metres south, that hears what its first one does."""
    twin = [
        Fingerprint(
            Place("Otra y 00", "Otra y 01", along / 100, *spot(along, 300.0), 100.0),
            tuple(map(network_from_json, in_view(along))),
            BEFORE,
            f"{BEFORE}#otra",
            at(along - 5 * 86400),
        )
        for along in range(0, 100, 5)
    ]
    return [*fingerprints(bare=(4,)), *twin]


@pytest.fixture
def log(tmp_path):
    return jsonl(tmp_path / "paseo.jsonl", [cycle_of(one) for one in range(1, len(WENT) + 1)])


@pytest.fixture
def track(tmp_path):
    return gps(tmp_path, route(LEGS, skip=range(170, 190)))


def rerun_of(log, track=None, fingerprints=None, **options):
    records = records_for_outing(read_log(log))
    beside = None if track is None else GpsTrack(track)
    return Rerun(known() if fingerprints is None else fingerprints, records, beside, **options)


def worked_out(rerun):
    tape = Recorded(rerun, "paseo.jsonl")
    tape.work(1.0, lambda: 0.0)
    assert tape.done
    return tape


@pytest.fixture
def tape(log, track):
    """The whole of the walk, set against its GPS."""
    return worked_out(rerun_of(log, track))


@pytest.fixture
def alone(log):
    """And with no GPS beside it."""
    return worked_out(rerun_of(log))


def canvas_of(tape, cycle, width=100, height=30, streets=None, colours=TRUE_COLOR, **view):
    blocks = tape.rerun.blocks
    plan = None if blocks is None else Plan(blocks, streets, colours)
    options = {"gps": tape.gps, **view}
    return draw(tape, plan, View(cycle - 1, **options), width, height)


def shown(tape, cycle, width=100, height=30, **view):
    """What is on the screen at a cycle, a line each."""
    return canvas_of(tape, cycle, width, height, **view).text()


def at_state(lines):
    """Which line says what the run is doing. The ones of the whole run are under it."""
    return next(y for y, line in enumerate(lines) if re.match(r"  [‖▶»] ", line))


def state_line(lines):
    return lines[at_state(lines)]


def run_line(lines):
    """The whole run on a line, without what is beside it."""
    bars = sum(len(lines) >= height for height in (28, 34, 40))
    return lines[at_state(lines) + bars + 1][8 if bars else 2 :].rstrip()


def panel(lines):
    """The lines of the panel, and what each one says."""
    titles = "BY THE WI-FI", "HOW IT IS WORKED OUT"
    side = min(line.index(one) for line in lines for one in titles if one in line)
    rows = [re.split(r" {2,}", line[side:].strip()) for line in lines[4 : at_state(lines) - 1]]
    return {row[0]: row[-1] for row in rows if len(row) > 1}


def cells(canvas, ink):
    """The cells where there is something in a colour, by column and line."""
    return {
        (x, y)
        for y, row in enumerate(canvas.rows)
        for x, cell in enumerate(row)
        if cell[1] == ink and cell[0] != " "
    }


def dotted(canvas, layer):
    """The columns of the map where there is some of what is drawn in dots."""
    return {
        x - 2
        for row in canvas.rows
        for x, (one, ink, _, _) in enumerate(row)
        if "\u2801" <= one <= "\u28ff" and ink == INKS[layer]
    }


# --- what a scan comes to ---------------------------------------------------------


def test_what_the_run_had_to_say_after_each_scan_is_in_a_word(tape):
    assert [state_of(one).word for one in tape.moments] == [word for word, _ in WENT]
    assert [one.wrong for one in tape.moments] == [wrong for _, wrong in WENT]


def test_what_is_shown_is_what_the_report_is_made_of(tape, log, track):
    report = check_run(known(), records_for_outing(read_log(log)), GpsTrack(track))
    beside = [one.compared for one in tape.moments if not one.blocked]
    assert [one for one in beside if not isinstance(one, str)] == list(report.compared)
    off = [one.off_m for one in report.compared if one.on_map and one.off_m is not None]
    assert tape.averages[-1] == pytest.approx(mean(off))
    assert tape.averages[:2] == [None, None]


def test_the_run_is_worked_out_a_little_at_a_time(log, track):
    tape, now = Recorded(rerun_of(log, track), "paseo.jsonl"), [0.0]

    def clock():
        now[0] += 1.0
        return now[0]

    assert tape.total == len(WENT) and not tape.moments
    tape.work(3.0, clock)
    assert len(tape.moments) == 3 and not tape.done
    # One at the least, however late it is, or it would never end.
    tape.work(0.0, clock)
    assert len(tape.moments) == 4
    tape.work(1e9, clock)
    assert tape.done and len(tape.moments) == len(tape.averages) == tape.total


# --- the keys ---------------------------------------------------------------------


def pressing(tape, *keys, **view):
    """Where somebody is after pressing some keys, one after another."""
    seen = View(**{"gps": tape.gps, **view})
    for key in keys:
        assert press(key, seen, tape, 0.0)
    return seen


@pytest.mark.parametrize(
    ("keys", "cycle"),
    [
        (["right"], 2),
        (["l", "right", "down"], 4),
        (["right", "right", "left"], 2),
        (["left"], 1),
        (["end"], 30),
        (["end", "right"], 30),
        (["end", "up", "h", "k"], 27),
        (["page down"], 30),
        (["page down", "page up"], 1),
        (["end", "home"], 1),
        (["x", "enter", "escape", "\x03"], 1),
    ],
)
def test_the_keys_go_from_one_scan_to_another(tape, keys, cycle):
    assert PAGE == len(WENT)
    assert pressing(tape, *keys).index == cycle - 1


def test_n_and_p_go_where_something_went_wrong(tape):
    # Each place it does, and not each scan of it.
    seen, stops = pressing(tape), []
    for key in "nnnnpppp":
        assert press(key, seen, tape, 0.0)
        stops.append((seen.index + 1, seen.said))
    last, first = "Nothing else goes wrong after this scan.", "Nothing goes wrong before this scan."
    assert stops[:4] == [(12, ""), (13, ""), (26, ""), (26, last)]
    assert stops[4:] == [(13, ""), (12, ""), (1, ""), (1, first)]


def test_without_a_gps_they_go_where_the_run_was_not_sure(tape, alone):
    # With one there are both, as `g` has it.
    for seen in (pressing(alone), pressing(tape, "g")):
        assert not seen.gps
        stops = []
        for key in "nnnnnnpppppp":
            press(key, seen, tape, 0.0)
            stops.append(seen.index + 1)
        # Uncertain, held, without a radio, held again and lost. And back the same way.
        assert stops[:6] == [3, 12, 13, 25, 27, 27]
        assert stops[6:] == [25, 13, 12, 3, 1, 1]
    assert pressing(alone, "g").gps is False and pressing(tape, "g", "g").gps is True


def test_each_doubt_is_a_kind_of_its_own(tape):
    # So that they stop where one becomes another. Lost, a scan now and then matches a little,
    # and it is as lost.
    doubts = {state_of(one).word: tui.trouble(one, False) for one in tape.moments}
    assert doubts.pop("placed") is None and doubts.pop("too weak") == "not on the map"
    assert set(doubts) == {"uncertain", "held", "not on the map", "radio blocked"}
    assert all(doubt == word for word, doubt in doubts.items())


def test_what_was_said_of_a_key_lasts_until_the_next(tape):
    seen = pressing(tape, "p")
    assert (
        seen.said and "Nothing goes wrong before this scan." in shown(tape, 1, said=seen.said)[27]
    )
    assert not pressing(tape, "p", "right").said


def test_the_other_keys_change_how_it_is_seen(tape):
    assert pressing(tape, "tab").table and pressing(tape, "t").table
    assert not pressing(tape, "tab", "t").table
    assert [pressing(tape, *["z"] * times).zoom for times in range(4)] == [1, 2, 4, 1]
    assert [pressing(tape, *["Z"] * times).zoom for times in range(4)] == [1, 0.5, 0.25, 1]
    # Each goes back from where the other went, a step at a time.
    assert pressing(tape, "z", "z", "Z").zoom == 2 and pressing(tape, "Z", "Z", "z").zoom == 0.5
    assert pressing(tape, "+").speed == pressing(tape, "=").speed == 2.0
    assert pressing(tape, "-").speed == 0.5
    assert pressing(tape, *["-"] * 9).speed == SPEEDS[0]
    assert pressing(tape, *["+"] * 9).speed == SPEEDS[-1]
    assert pressing(tape, "c").matches and not pressing(tape, "c", "c").matches
    # It is seen on the map, so from the table that is where it goes, painted before or not.
    for keys in (["tab", "c"], ["c", "tab", "c"]):
        assert (pressing(tape, *keys).matches, pressing(tape, *keys).table) == (True, False)
    assert pressing(tape).names and not pressing(tape, "s").names
    for keys in (["s", "s"], ["tab", "s"], ["s", "tab", "s"]):
        assert (pressing(tape, *keys).names, pressing(tape, *keys).table) == (True, False)
    assert not press("q", View(), tape, 0.0)


@pytest.mark.parametrize("closes", ["?", "escape", "space", "enter"])
def test_the_help_stays_until_it_is_closed_and_the_other_keys_wait(tape, closes):
    seen = pressing(tape, "space", "?")
    assert seen.help and not seen.playing
    assert press("right", seen, tape, 0.0) and seen.help and seen.index == 0
    assert press(closes, seen, tape, 0.0) and not seen.help and not seen.playing
    assert not press("q", pressing(tape, "?"), tape, 0.0)


# --- a run that is still being worked out -------------------------------------------


@pytest.fixture
def begun(log, track):
    """The first four scans of it."""
    tape, now = Recorded(rerun_of(log, track), "paseo.jsonl"), iter(range(1, 9))
    tape.work(4, lambda: next(now))
    assert len(tape.moments) == 4
    return tape


def finish(tape):
    tape.work(1.0, lambda: 0.0)


def test_somebody_who_asks_for_the_end_is_taken_there_as_it_comes(begun):
    seen = pressing(begun, "end")
    assert (seen.index, seen.goal) == (3, 29)
    lines = shown(begun, 4, goal=29)
    assert state_line(lines).startswith(
        "  » on the way to scan 30 "
    ) and "13% worked out" in state_line(lines)
    # A page back from there is a page back from the end, and not from what there is.
    assert press("page up", seen, begun, 0.0) and seen.index == 0 and seen.goal is None
    seen = pressing(begun, "end", "left")
    finish(begun)
    seen.settle(begun)
    assert (seen.index, seen.goal) == (28, None)
    assert "worked out" not in state_line(shown(begun, 29))


def test_what_goes_wrong_next_is_waited_for(begun):
    seen = pressing(begun, "n")
    assert seen.seeking and seen.index == 0
    for against, what in ((True, "mistake"), (False, "doubt")):
        looking = state_line(shown(begun, 1, seeking=True, gps=against))
        assert looking.startswith(f"  » looking for the next {what} ")
    # Another key, and nobody is taken anywhere they no longer want to go.
    given_up = pressing(begun, "n", "right")
    finish(begun)
    for one in (seen, given_up):
        one.settle(begun)
    assert (seen.index, seen.seeking) == (11, False)
    assert (given_up.index, given_up.seeking) == (1, False)


def test_what_is_to_come_is_dotted(begun):
    # Ninety cells for thirty scans, of which there are four.
    assert run_line(shown(begun, 1)) == "●xxxxx╍╍╍╍╍╍" + "┈" * 78
    finish(begun)
    assert "┈" not in run_line(shown(begun, 1))


# --- playing it -------------------------------------------------------------------


def test_played_it_goes_at_the_pace_of_the_walk_but_waits_for_nobody(tape):
    # Its scans are ten seconds apart, and no two of them are waited for that long.
    seen = pressing(tape, "space")
    assert seen.playing and seen.due == GAP_S
    for now, index in ((GAP_S - 0.1, 0), (GAP_S, 1), (2 * GAP_S - 0.1, 1), (2 * GAP_S, 2)):
        seen.play(tape, now)
        assert seen.index == index
    assert press("+", seen, tape, 2 * GAP_S) and seen.playing
    seen.play(tape, 2.5 * GAP_S)
    assert seen.index == 3


def test_late_by_a_little_it_keeps_time_and_late_by_a_lot_it_does_not_run_after_it(tape):
    seen = pressing(tape, "space")
    seen.play(tape, GAP_S + 0.25)
    assert (seen.index, seen.due) == (1, 2 * GAP_S)
    seen.play(tape, 100.0)
    assert (seen.index, seen.due) == (2, 100.0 + GAP_S)


def test_it_stops_at_the_end_and_goes_from_the_start_when_played_again(tape):
    seen = pressing(tape, "end", "left", "space")
    assert seen.playing
    seen.play(tape, GAP_S)
    assert (seen.index, seen.playing) == (29, False)
    assert press("space", seen, tape, 50.0) and (seen.index, seen.playing) == (0, True)
    assert press("space", seen, tape, 51.0) and (seen.index, seen.playing) == (0, False)
    # Any going by hand stops it.
    assert not pressing(tape, "space", "right").playing


def test_played_faster_than_it_is_worked_out_it_waits_for_the_run(begun):
    seen = pressing(begun, "end", "home", "space")
    for step in range(1, 9):
        seen.play(begun, step * GAP_S)
    assert (seen.index, seen.playing, seen.due) == (3, True, 8 * GAP_S)
    finish(begun)
    seen.play(begun, 8 * GAP_S)
    assert seen.index == 4


# --- the panel --------------------------------------------------------------------


def test_what_is_known_of_a_scan_is_beside_the_map(tape):
    lines = shown(tape, 5, 120, 40)
    assert "E N O D I A  /  FIELD REPLAY" in lines[1]
    assert lines[1].split()[-5:] == ["paseo.jsonl", "05", "SEP", "2026", "17:00:40"]
    said = [line[79:].strip() for line in lines[4:]]
    assert said[:6] == ["● UNCERTAIN", "Two possible locations", "Real", "A  00", "B  01", said[5]]
    assert said[5].startswith("A → B ─") and "80%" in said[5] and said[5].count("●") == 1
    known = panel(lines)
    assert {name: one for name, one in known.items() if name[:2] not in ("A", "B", "A ")} == {
        "BY THE GPS": "right block",
        "Distance": "0 m",
        "Average so far": "1 m",
        "GPS to the map": "0 m",
        "GPS reported ±": "4 m",
        "Match": "100%",
        "Mean of 15 s": "100%",
        "Walks that agree": "1",
        "2 in 3 within": "10 m",
        "RSSI cosine": "0.998",
        "Networks it knows": "4 of 4",
        "Channels swept": "3 of 3",
        "Going on foot": "1.7 m/s",
        "THE LAST SCANS": "5 scans",
    }


@pytest.mark.parametrize(
    ("cycle", "says"),
    [
        # What is wrong has a mark before it that is not only a colour.
        (1, {"BY THE GPS": "x no place given", "Match": "—", "Mean of 15 s": "0% < 18%"}),
        (2, {"Match": "25%", "Mean of 15 s": "12% < 18%", "Networks it knows": "3 of 7"}),
        (12, {"BY THE GPS": "x wrong block", "Distance": "20 m", "Mean of 15 s": "50%"}),
        (13, {"BY THE GPS": "no saying", "Networks it knows": "—", "Mean of 15 s": "—"}),
        (18, {"BY THE GPS": "no saying", "Distance": "—", "GPS to the map": "—"}),
        (21, {"BY THE GPS": "no saying", "GPS to the map": "5 m", "Distance": "—"}),
        (22, {"BY THE GPS": "beside the map", "GPS to the map": "25 m", "Going on foot": "—"}),
        (26, {"BY THE GPS": "x off the map", "GPS to the map": "83 m"}),
        (30, {"BY THE GPS": "off the map", "Distance": "—", "Average so far": "3 m"}),
    ],
)
def test_the_gps_says_what_is_wrong_and_when_there_is_no_saying(tape, cycle, says):
    known = panel(shown(tape, cycle, 120, 40))
    assert {name: known[name] for name in says} == says


@pytest.mark.parametrize("size", [LEAST, (100, 30)])
def test_what_is_not_of_the_scan_says_how_old_it_is(tape, size):
    # A scan every ten seconds. Under the word is how old what is held is, or for how long there
    # has been no answer, which is nothing to say before there was one.
    side = size[0] - max(round(size[0] * 0.36), 30) + 1

    def said(cycle):
        lines = [line[side:].strip() for line in shown(tape, cycle, *size)]
        at = next(y for y, line in enumerate(lines) if line.startswith("● ") and line.isupper())
        return lines[at][2:], lines[at + 1]

    assert {cycle: said(cycle) for cycle in (1, 2, 11, 12, 13, 14, 15, 25, 26, 27, 30)} == {
        1: ("NOT ON THE MAP", "No estimate"),
        2: ("TOO WEAK", "No estimate"),
        11: ("PLACED", "Fresh estimate"),
        12: ("HELD", "Last estimate 10 s ago"),
        13: ("RADIO BLOCKED", "No estimate for 20 s"),
        14: ("RADIO BLOCKED", "No estimate for 30 s"),
        15: ("PLACED", "Fresh estimate"),
        25: ("HELD", "Last estimate 10 s ago"),
        26: ("HELD", "Last estimate 20 s ago"),
        27: ("NOT ON THE MAP", "No estimate for 30 s"),
        30: ("NOT ON THE MAP", "No estimate for 60 s"),
    }
    # Of a log whose clock was set back meanwhile, which there is no telling by it.
    tape.at[11] = tape.at[10] - 3600
    assert said(12)[1] == "Last estimate 0 s ago"


def test_somebody_in_a_car_is_said_to_be_in_one_and_further_off(log, track, tape):
    # Cycle 12 is held, ten seconds after the scan that gave it.
    riding = worked_out(rerun_of(log, track, travel=TRAVELS["car"]))
    said = {
        going: [panel(shown(one, cycle))["2 in 3 within"] for cycle in (5, 12)]
        for one in (tape, riding)
        for going in panel(shown(one, 5))
        if going.startswith("Going")
    }
    assert said == {"Going on foot": ["10 m", "35 m"], "Going by car": ["20 m", "120 m"]}


def test_going_back_to_a_scan_shows_how_somebody_was_going_then(tmp_path, track):
    # Down the street at 10 m/s, a scan every five seconds. It takes half a minute of them to
    # tell, and three more minutes for what it told of somebody who then stands still.
    log = run_log(tmp_path, lambda second: min(10.0 * second, 900.0), 400, every=5)
    riding = worked_out(rerun_of(log, track, fingerprints(), travel=None))
    said = [
        next(row for row in panel(shown(riding, cycle)) if row.startswith("Going"))
        for cycle in (3, 15, 40, 79, 15, 3)
    ]
    by_car, on_foot = "Going by car", "Going on foot"
    assert said == [on_foot, by_car, by_car, on_foot, by_car, on_foot]


def test_a_figure_is_on_the_same_line_at_every_scan(tape):
    for height in (22, 30, 36, 50):
        where = set()
        for cycle in range(1, len(WENT) + 1):
            lines = [line[65:] for line in shown(tape, cycle, height=height)]
            names = ("BY THE GPS", "Distance", "BY THE WI-FI", "Match", "Going", "THE LAST")
            found = tuple(
                next((y for y, line in enumerate(lines) if f" {name}" in f" {line}"), None)
                for name in names
            )
            where.add(found)
        assert len(where) == 1


def test_what_there_is_no_room_for_is_left_out_whole(tape):
    # The bars with their title, and the last things to go are the answer and how far off it is.
    tall, middle, low = ("\n".join(shown(tape, 5, height=height)) for height in (42, 30, 20))
    assert "THE LAST SCANS" in tall and "▄███" in tall
    assert "THE LAST SCANS" not in middle and "Going on foot" in middle
    for one in ("Distance", "Match", "Mean of 15 s", "2 in 3 within", "right block"):
        assert one in low
    assert "Going on foot" not in low and "Channels swept" not in low


def test_each_bar_is_as_tall_as_its_scan_matched_and_of_its_own_colour(tape):
    # At the last scan, of the thirty there are, in the thirty-nine cells there is room for.
    def bars(**view):
        canvas = canvas_of(tape, 30, width=120, height=44, **view)
        at = next(y for y, line in enumerate(canvas.text()) if "THE LAST SCANS" in line)
        return canvas.rows[at + 1][118 - 30 : 118]

    tall = {None: "·", 0.25: "▄", 1.0: "█"}
    scores = [None if one.found is None else round(one.found.score, 2) for one in tape.moments]
    assert [bar[0] for bar in bars()] == [tall[score] for score in scores]
    assert [bars()[at][1] for at in (1, 4, 7)] == [CORAL, AMBER, MINT]
    # Without the GPS none is wrong, and each has the colour of its answer.
    assert [bars(gps=False)[at][1] for at in (1, 4, 7)] == [GREY, AMBER, MINT]


def test_without_a_gps_there_is_nothing_of_it(alone, tape):
    for lines in (shown(alone, 5, 120, 36), shown(tape, 5, 120, 36, gps=False)):
        assert not any("BY THE GPS" in line or "Distance" in line for line in lines)
        assert "◆" not in "".join(lines) and "● Enodia" in lines[3]
        at = at_state(lines)
        assert lines[at + 1].startswith("  60%") and lines[at + 2].startswith("  match")
        assert "n p doubts" in lines[-2]
    assert "g GPS" not in shown(alone, 5, 120)[-1] and "g GPS" in shown(tape, 5, 120, gps=False)[-1]


def test_the_band_is_only_said_the_way_it_was_measured(log, track):
    by_signal = worked_out(rerun_of(log, track, by_signal=True, paced=False))
    known = panel(shown(by_signal, 8))
    assert known["2 in 3 within"] == "—" and known["Going on foot"] == "—"
    # By the signal any match finds you, so there is nothing for the average to be short of.
    assert "<" not in panel(shown(by_signal, 1))["Mean of 15 s"]
    band = blend(AMBER, GROUND, 0.3)
    assert not any(cell[2] == band for row in canvas_of(by_signal, 8).rows for cell in row)


# --- the map ----------------------------------------------------------------------


def test_the_answer_is_on_its_block_and_the_gps_where_it_was(tape):
    canvas = canvas_of(tape, 26)
    lines = canvas.text()
    assert lines[2].startswith("  SURVEY MAP    15 blocks ") and "● Enodia  ◆ GPS" in lines[2]
    # Off the street by eighty metres, and the answer greyed where it last was: its own block
    # has no coordinates.
    (gps_at,) = cells(canvas, CYAN) & {(x, y) for y in range(3, 23) for x in range(63)}
    assert lines[gps_at[1]][gps_at[0]] == "◆"
    ((x, y),) = cells(canvas, GREY) & {(x, y) for y in range(3, 23) for x in range(63)}
    assert lines[y][x] == "●" and x < gps_at[0] and y < gps_at[1]
    assert "The map has no coordinates for this block" in shown(tape, 24)[27]


def test_the_other_place_it_may_be_is_drawn_too(tape):
    canvas = canvas_of(tape, 4)
    lines = canvas.text()
    ((x, y),) = {(x, y) for x, y in cells(canvas, AMBER) if lines[y][x] == "○"}
    # Three hundred metres south, as far along, and in the colour of the answer.
    ((there, up),) = {
        (x, y) for x, y in cells(canvas, AMBER) if lines[y][x] == "●" and x < 60 and 2 < y < 23
    }
    assert abs(x - there) <= 1 and y > up
    assert "it could as easily be between" in lines[27]


def test_an_answer_that_is_held_is_in_the_colour_of_doubt(tape):
    # The word is, and the one before it was not. On the map the dot and its streets keep the
    # colour of the trail, which says whose they are.
    for cycle, ink in ((11, MINT), (12, AMBER)):
        canvas = canvas_of(tape, cycle)
        dots = [cell[1] for row in canvas.rows[3:23] for cell in row[:63] if cell[0] == "●"]
        assert dots == [AMBER]
        word = next(y for y, line in enumerate(canvas.text()) if re.search("● (PLACED|HELD)", line))
        assert canvas.rows[word][66][:2] == ("●", ink)


def test_the_two_of_them_in_one_cell_are_both_seen(tape):
    canvas = canvas_of(tape, 8)
    row = next(row for row in canvas.rows[3:23] if any(cell[0] == "●" for cell in row[:60]))
    ((_, ink, paper, _),) = [cell for cell in row[:60] if cell[0] == "●"]
    assert ink == AMBER and paper == blend(CYAN, GROUND, 0.6)
    assert "◆" not in "".join(cell[0] for cell in row)


def test_the_band_is_behind_the_streets_it_may_be_on(tape):
    canvas = canvas_of(tape, 8, zoom=4)
    lit = {
        x
        for row in canvas.rows[3:23]
        for x, cell in enumerate(row[:63])
        if cell[2] == blend(AMBER, GROUND, 0.3)
    }
    # Twenty metres to each side, of some six hundred there are across it.
    assert 2 <= len(lit) <= 10


def test_the_trail_is_of_what_was_walked_and_not_of_a_jump(tape):
    # At 210 seconds it goes back from 400 metres down the street to 200. In the minute and a
    # half before that the radio was off, and it was on again from 280 metres on. What is left
    # is as far as the block with no coordinates.
    plan = Plan(tape.rerun.blocks)
    for zoom in (1, 2, 4):
        canvas = canvas_of(tape, 22, zoom=zoom)
        window = plan.window(61, 20, zoom, tape.moments[21].compared.where)
        here, begins, ends = (
            window.cell(plan.metres(tape.moments[cycle - 1].shown.place.coordinates))[0][0]
            for cycle in (22, 15, 20)
        )
        walked = dotted(canvas, TRAIL) | dotted(canvas, FRESH)
        assert here < begins < ends and walked == set(range(begins, ends + 1))


def on_the_map(canvas, ink=None):
    """The braille on the map, by column and line, and how many dots down the left half of each
    cell has: what is painted on it, or what is of one colour."""
    left = tui.Dots.MASKS[0]
    return {
        (x, y): sum(bool(ord(one) & dot) for dot in left)
        for y, row in enumerate(canvas.rows[3:23], 3)
        for x, (one, of, _, _) in enumerate(row[:63])
        if "\u2801" <= one <= "\u28ff" and (of == ink if ink else of not in INKS.values())
    }


def test_what_a_scan_is_like_is_painted_on_the_blocks(tape):
    # The first block of the street and one three hundred metres south hear the same, and the
    # scan is as like the one as the other, whichever of them it was put on.
    canvas = canvas_of(tape, 4, matches=True, names=False)
    lines = canvas.text()
    at = {
        one: (x, y)
        for y, row in enumerate(lines[3:23], 3)
        for x, one in enumerate(row[:63])
        if one in "●○"
    }
    north, south = (y for _, y in at.values())
    white, all_of_it = on_the_map(canvas, WHITE), on_the_map(canvas)
    for x, y in at.values():
        assert {(x - 1, y), (x + 1, y)} & {*white}
    assert south - north > 3 and white
    assert all(min(abs(y - north), abs(y - south)) <= 1 for _, y in all_of_it)
    # Two hundred metres down the street it hears none of what is heard there.
    plan = Plan(tape.rerun.blocks)
    (further, _), _ = plan.window(61, 20, 1).cell(plan.metres(spot(200)))
    assert max(x for x, _ in all_of_it) < further < 62
    # A block with no coordinates is as alike as any, and there is nowhere to paint it.
    bare = max(score for (ends, _), score in tape.alike(23).items() if ends[0] == "real y 04")
    assert bare > 0.35 and on_the_map(canvas_of(tape, 24, matches=True))
    # Where it has been and where it may be are not drawn with it.
    without, band = canvas_of(tape, 4), blend(AMBER, GROUND, 0.3)
    assert dotted(without, FRESH) and band in {cell[2] for row in without.rows for cell in row}
    assert not dotted(canvas, FRESH) and not dotted(canvas, TRAIL)
    assert band not in {cell[2] for row in canvas.rows for cell in row}


@pytest.mark.parametrize(
    ("score", "wide"),
    [(0.0, 1), (0.14, 1), (0.15, 2), (0.24, 2), (0.25, 3), (0.34, 3), (0.35, 4), (0.6, 4), (1, 4)],
)
def test_how_alike_is_in_the_width_and_in_the_colour(tape, monkeypatch, score, wide):
    every = dict.fromkeys(Plan(tape.rerun.blocks).tenths, score)
    monkeypatch.setattr(tape, "alike", lambda index: every)
    canvas = canvas_of(tape, 13, matches=True)
    # Down the middle of a block of the street, and of nothing else.
    plan = Plan(tape.rerun.blocks)
    (middle, _), _ = plan.window(61, 20, 1).cell(plan.metres(spot(750)))
    column = [
        cell for row in canvas.rows[3:23] if "\u2801" <= (cell := row[2 + middle])[0] <= "\u28ff"
    ]
    assert sum(sum(bool(ord(one) & dot) for dot in Dots.MASKS[0]) for one, *_ in column) == wide
    ((_, ink, _, _),) = {(None, *cell[1:]) for cell in column}
    assert (ink == INKS[BLOCK], ink == WHITE) == (wide == 1, wide == 4)
    # What is no match is left as it was, and not painted in the colour it has.
    over = Dots(61, 20, {})
    tui._paint(over, plan.window(61, 20, 1), plan, every)
    assert bool(over.cells) == (wide > 1)
    # And the line over the map says so, with a sample of each as wide and in its colour.
    said = canvas.text()[2]
    assert said.startswith("  SURVEY MAP  ⣤ 15% ⣶ 25% ⣿ 35% like this scan")
    if score in (0.15, 0.25, 0.35):
        one, of, *_ = canvas.rows[2][said.index(f" {score:.0%}") - 1]
        assert of == ink and sum(bool(ord(one) & dot) for dot in Dots.MASKS[0]) == wide


def test_the_brighter_the_more_alike():
    # In red, green and blue alike, from lighter than a block to white.
    inks = [INKS[BLOCK], *(tui._so_alike(one) for one in range(15, 36))]
    assert inks[-1] == WHITE == tui._so_alike(100)
    for part in (slice(1, 3), slice(3, 5), slice(5, 7)):
        levels = [int(ink[part], 16) for ink in inks]
        assert all(one < other for one, other in pairwise(levels))


def test_a_scan_that_is_like_nothing_paints_nothing(tape):
    # Not on the map, held, and with no radio.
    for cycle in (1, 12, 13):
        canvas = canvas_of(tape, cycle, matches=True, names=False)
        assert not on_the_map(canvas) and set(on_the_map(canvas, INKS[BLOCK]).values()) <= {0, 1}
        assert tape.alike(cycle - 1).keys() == (set() if cycle == 13 else tape.alike(3).keys())


def test_a_tenth_of_a_block_is_as_alike_as_the_place_in_it_that_is_most_so(tape):
    several = 0
    for index in (3, 7, 20):
        inside = {}
        scores = tape.run.alike(tape.moments[index].look)
        for one, score in zip(tape.run.fingerprints, scores, strict=True):
            inside.setdefault((one.place.key, int(one.place.fraction * 10)), []).append(score)
        assert tape.alike(index) == {where: max(those) for where, those in inside.items()}
        several += sum(those[-1] < max(those) for those in inside.values())
    assert several


def test_a_scan_is_compared_once_for_as_long_as_it_is_looked_at(tape, monkeypatch):
    asked, alike = [], tape.run.alike
    monkeypatch.setattr(tape.run, "alike", lambda look: asked.append(look) or alike(look))
    for cycle, times in ((4, 1), (4, 1), (5, 2), (4, 3)):
        canvas_of(tape, cycle, matches=True)
        assert len(asked) == times and asked[-1] is tape.moments[cycle - 1].look
    # And not at all for whoever has not asked for it.
    canvas_of(tape, 6)
    canvas_of(tape, 6, matches=True, table=True)
    assert len(asked) == 3


def test_a_block_is_painted_from_end_to_end_with_nothing_missing(tape):
    # One that was walked by where it bends, one with two scans on it, and a stop, where every
    # scan is in one place.
    bent = lambda metres: spot(metres, -40 if metres > 50 else 0)  # noqa: E731
    few = [
        Fingerprint(Place(*ends, fraction, *spot(100 * fraction + 300), 100.0), (), "")
        for ends, fraction in ((("A", "B"), 0.02), (("A", "B"), 0.71), (("C", "C"), 0.0))
    ]
    few.append(Fingerprint(Place("A", "B", 0.35, None, None, 100.0), (), ""))  # and one nowhere
    blocks = Blocks([*fingerprints(blocks=1, where=bent), *few])
    plan = Plan(blocks)
    for (key, tenths), line in zip(blocks.tenths.items(), plan.blocks, strict=True):
        pieces = [plan.tenths[key, one] for one in tenths]
        assert pieces[0][0] == line[0] and pieces[-1][-1] == line[-1]
        assert [middle for _, middle, _ in pieces] == line[1:-1]
        for (_, middle, ends), (starts, after, _) in pairwise(pieces):
            # Halfway from the one to the other.
            assert (
                ends
                == starts
                == pytest.approx(
                    [(one + other) / 2 for one, other in zip(middle, after, strict=True)]
                )
            )
    assert [len(one) for one in blocks.tenths.values()] == [10, 2, 1]


def test_a_map_is_drawn_on_the_streets_around_it(tape):
    blocks = tape.rerun.blocks
    line = (spot(-50, 100), spot(1600, 100))
    streets = StreetMap(
        streets=(Street("Sur", line),), roads=(Street("Norte", (spot(0, -90), spot(9, -90))),)
    )
    with_them, without = Plan(blocks, streets), Plan(blocks)
    canvas = canvas_of(tape, 5, streets=streets)
    assert len(cells(canvas, INKS[ROAD])) > 40 and len(with_them.roads) == 2
    assert "© OpenStreetMap contributors" in canvas.text()[23]
    # Nobody else is given credit for a map of nothing but the walks.
    assert not without.roads and "OpenStreetMap" not in "".join(shown(tape, 5))


def oblong(west, south, east, north):
    """The four corners of a shape, from the middle of a map in metres."""
    return [(west, south), (west, north), (east, north), (east, south)]


def quarters_of(ground, width, height):
    """What is under so many cells, a letter for each quarter of one."""
    rows = [["?"] * 2 * width for _ in range(2 * height)]
    for (x, y), (most, rest, one) in ground.items():
        for which in range(4):
            kind = rest if QUARTERS.index(one) >> which & 1 else most
            letter = {BARE: ".", WATER: "~", PARK: "#"}[kind]
            rows[2 * y + which // 2][2 * x + which % 2] = letter
    return ["".join(row) for row in rows]


def test_a_shore_is_as_fine_as_a_quarter_of_a_cell_and_an_island_is_not_water(tape):
    # Six metres by six: a quarter is half a metre across and one down. The lake goes on to the
    # west and the north of them, and a river passes under it that is drawn as a line.
    plan, window = Plan(tape.rerun.blocks), Window(6, 3, 2.0, (0.0, 0.0))
    plan.areas = [
        (WATER, [oblong(-9, -2, 1, 9), oblong(-1.5, -1, -0.5, 1)]),
        (PARK, [oblong(1.5, 0, 2.5, 2)]),
    ]
    plan.rivers = [[(-40.0, -2.4), (40.0, -2.4)]]
    ground, _ = plan.drawn(window)
    assert quarters_of(ground, 6, 3) == [
        "~~~~~~~~....",
        "~~~~~~~~.##.",
        "~~~..~~~.##.",
        "~~~..~~~....",
        "~~~~~~~~....",
        "~~~~~~~~~~~~",
    ]
    # Half and half, it is the land that is drawn over the water, so that a street which takes
    # the place of what is drawn is over the water too.
    assert ground[1, 1] == (WATER, BARE, "▐") and ground[4, 2] == (WATER, BARE, "▀")
    assert ground[4, 0] == (BARE, PARK, "▗") and ground[0, 0] == (WATER, WATER, " ")


def test_a_cell_has_two_colours_and_the_third_there_is_goes_without(tape):
    plan = Plan(tape.rerun.blocks)
    plan.areas = [(WATER, [oblong(-0.5, 0, 0, 1)]), (PARK, [oblong(0, -1, 0.5, 0)])]
    assert plan.drawn(Window(1, 1, 2.0, (0.0, 0.0)))[0] == {(0, 0): (BARE, PARK, "▗")}


def around(west, south, east, north):
    """A shape by how far down the street its sides are, and how far south of it."""
    return tuple(spot(*one) for one in ((west, south), (west, north), (east, north), (east, south)))


# A river to the south of the street, with an island in it, a street that goes over it, and a
# square on the way there.
RIVERSIDE = StreetMap(
    streets=(Street("Puente", (spot(300, -200), spot(300, 700))),),
    water=((around(-400, 600, 2000, 400), around(600, 550, 900, 450)),),
    parks=((around(1000, 250, 1200, 100),),),
)


@pytest.mark.parametrize("colours", [TRUE_COLOR, COLORS_256, NO_COLOR])
def test_the_river_and_the_square_are_under_the_streets(tape, colours):
    canvas = canvas_of(tape, 8, streets=RIVERSIDE, colours=colours, names=False)
    left, top, across, down = (2, 3, 61, 20)
    plan = Plan(tape.rerun.blocks)
    window = plan.window(across, down, 1)

    def there(metres, south):
        (x, y), arrow = window.cell(plan.metres(spot(metres, south)))
        assert arrow is None
        return canvas.rows[top + y][left + x]

    land, road = GROUND, INKS[ROAD]
    known = {
        TRUE_COLOR: GROUNDS,
        COLORS_256: GROUNDS_256,
        # With no colours there would be nothing to know them by.
        NO_COLOR: {WATER: land, PARK: land},
    }[colours]
    assert [there(*one)[2] for one in ((100, 500), (750, 500), (1100, 175), (1300, 175))] == [
        known[WATER],
        land,
        known[PARK],
        land,
    ]
    over, before = there(300, 500), there(300, 250)
    assert "\u2801" <= over[0] <= "\u28ff" and over[2] == known[WATER]
    assert before[1:3] == (road, land)
    if colours == NO_COLOR:
        streets = replace(RIVERSIDE, water=(), parks=())
        without = canvas_of(tape, 8, streets=streets, colours=colours, names=False)
        assert over[1] == road and canvas.text() == without.text()
    else:
        # As dark as it is on land, it would be lost there.
        assert over[1] == blend(WHITE, road, 0.35 if colours == COLORS_256 else 0.12)


def test_the_river_is_not_the_grey_of_the_square_on_a_terminal_of_256_colours():
    def behind(paper):
        return style(WHITE, paper, False, COLORS_256).rpartition(";48;")[2]

    assert behind(GROUNDS[WATER]) == behind(GROUNDS[PARK]) == "5;235m"
    assert [behind(GROUNDS_256[one]) for one in (WATER, PARK)] == ["5;17m", "5;22m"]


def test_whoever_drew_the_river_is_credited_with_no_street_beside_it(tape):
    streets = replace(RIVERSIDE, streets=())
    lines = canvas_of(tape, 8, streets=streets).text()
    assert "© OpenStreetMap contributors" in "".join(lines)


# --- the names of the streets -------------------------------------------------------


def walked(*blocks):
    """The blocks of a map: the corners at the two ends of each, and where these are."""
    return Blocks(
        [
            Fingerprint(
                Place(*corners, tenth / 10, *spot(*midway(*ends, tenth / 10)), 100.0),
                (),
                BEFORE,
                f"{BEFORE}#{number}",
                at(0),
            )
            for number, (corners, ends) in enumerate(blocks)
            for tenth in range(11)
        ]
    )


def midway(start, end, share):
    return tuple(one + (other - one) * share for one, other in zip(start, end, strict=True))


def straight(name, *places):
    return Street(name, tuple(spot(*place) for place in places))


# Three blocks of one street that goes east and three of one that goes south, from one corner.
CORNER = walked(
    *(
        ((f"Artigas y {one}", f"Artigas y {one + 1}"), ((100 * one, 0), (100 * one + 100, 0)))
        for one in range(3)
    ),
    *(
        ((f"Ituzaingó y {one}", f"Ituzaingó y {one + 1}"), ((0, 100 * one), (0, 100 * one + 100)))
        for one in range(3)
    ),
)


def names_of(plan, width=90, height=36, zoom=1.0, near=None):
    """Where the names are in a window of a plan, and the window."""
    window = plan.window(width, height, zoom, near)
    return {one.street: one for one in plan.names(window)}, window


def end_of(name):
    """The cell of its street that a name is at, on one side of it or the other."""
    ways = {name.x - 1 - long: long for long in (0, LEADER)}
    ways |= {name.x + len(name.text) + long: long for long in (0, LEADER)}
    assert name.at[0] in ways and name.at in name.stroke
    assert len(leader_of(name)) == (ways[name.at[0]] if name.at[1] == name.y else 0)
    return name.at


def leader_of(name):
    """The cells from the street to the name, with a line of dots in them."""
    (x, y), end = name.at, name.x if name.at[0] < name.x else name.x + len(name.text) - 1
    if y != name.y:
        return set()
    between = {(at, y) for at in range(min(x, end) + 1, max(x, end))}
    assert between <= name.stroke.keys()
    assert len({name.stroke[at] for at in between}) <= 1
    return between


def beside_the_end(name):
    """The cells of a name from its street on that no other street may go through."""
    (x, y), reach = end_of(name), (len(name.text) + 1) // 8 + 2
    return {(x + away if x < name.x else x - away, y) for away in range(reach)}


def covered(name):
    """The cells that a name is written over."""
    return {(at, name.y) for at in range(name.x, name.x + len(name.text))}


def under(plan, window, *places):
    """The cells of the map that a line goes over."""
    dots = Dots(window.width, window.height, {})
    dots.path([window.dot(plan.metres(spot(*place))) for place in places], ROAD)
    return set(dots.cells)


def beside(cells):
    """Some cells and all that are around them."""
    return {(x + right, y + down) for x, y in cells for right in (-1, 0, 1) for down in (-1, 0, 1)}


def test_each_street_has_its_name_past_the_last_of_its_blocks():
    names, window = names_of(plan := Plan(CORNER))
    east, south = (window.cell(plan.metres(spot(*end)))[0] for end in ((300, 0), (0, 300)))
    along, down = names["Artigas"], names["Ituzaingó"]
    # Each on from the end that is not the corner of the two, where it would go on.
    assert end_of(along) == (east[0] + 1, east[1])
    assert end_of(down) == (south[0], south[1] + 1)
    assert (along.text, down.text) == (" Artigas ", " Ituzaingó ")
    assert along.walked and down.walked
    # Where it is known how the street goes on it is over it, and not straight on.
    streets = StreetMap(roads=(straight("Artigas", (0, 0), (300, 0), (400, 100)),))
    names, window = names_of(plan := Plan(CORNER, streets))
    assert end_of(names["Artigas"]) in under(plan, window, (300, 0), (400, 100))


def test_the_names_are_on_the_map_until_they_are_taken_off(tape):
    streets = StreetMap(
        roads=(
            straight("Real", (-200, 0), (1700, 0)),
            straight("Colón", (700, -300), (700, 600)),
            straight("La que dobla", (300, 100), (300, 500), (600, 500)),
        )
    )
    known, other = NAMES

    def inks(cycle=8, **view):
        canvas = canvas_of(tape, cycle, 140, 40, streets, **view)
        found = {}
        for one in ("Real", "Otra", "Colón", "La que dobla"):
            for line, row in zip(canvas.text(), canvas.rows, strict=True):
                # Not in the panel, which has the name of the street the answer is on.
                at = line[:90].find(f" {one} ")
                if at >= 0:
                    found[one] = {row[at + 1][1], row[at + len(one)][1]}
        return found

    # Of the streets that the map has blocks of, and of the rest.
    # The one that the answer is on is in the colour of the answer.
    here = AMBER
    each = {"Real": {here}, "Otra": {known}, "Colón": {other}, "La que dobla": {other}}
    assert inks() == inks(matches=True) == each
    assert inks(names=False) == {}
    # Without the streets around, the map still knows the ones it has.
    streets = None
    assert inks() == {"Real": {here}, "Otra": {known}}
    # And with no answer there is none that it is on.
    lost = next(at for at, one in enumerate(tape.moments, 1) if one.shown is None)
    assert inks(lost)["Real"] == {known}


def test_a_street_is_called_as_the_notebook_calls_it():
    # The file has what the notebook calls the street and what OpenStreetMap does, over the same
    # line, and another one that only crosses it.
    line = (-200, 0), (0, 0), (200, 0), (400, 0)
    streets = StreetMap(
        streets=(straight("artigas", *line),),
        roads=(
            straight("General José Artigas", *line),
            straight("Colón", (200, -200), (200, 0), (200, 400)),
        ),
    )
    plan = Plan(CORNER, streets)
    assert [one.name for one in plan.called] == ["Artigas", "Ituzaingó", "Colón"]
    assert [(len(one.walked), len(one.whole)) for one in plan.called] == [(3, 2), (3, 0), (0, 1)]
    # One corner is where it was twice, and not a block of it. And a mark that is no corner is of
    # no street.
    marks = (("Colón y 1", "colón y 1"), ("La plaza", "El puente"))
    blocks = walked(*((one, ((0, 0), (100, 0))) for one in marks))
    assert Plan(blocks).called == [] and names_of(Plan(blocks))[0] == {}


def test_a_street_that_ends_leaves_the_next_one_its_place():
    # The same line goes on under other names, to the north and to the south.
    streets = StreetMap(
        roads=(
            straight("Ituzaingó", (0, 0), (0, 300)),
            straight("Sarandí", (0, 0), (0, -100)),
            straight("Solís", (0, 300), (0, 400)),
        )
    )
    names, window = names_of(plan := Plan(CORNER, streets))
    for one, where in {"Ituzaingó": (0, 300), "Sarandí": (0, -100), "Solís": (300, 400)}.items():
        on = under(plan, window, *((0, metres) for metres in where))
        assert end_of(names[one]) in on
    assert names["Ituzaingó"].walked and not names["Sarandí"].walked


def test_no_other_street_goes_through_the_end_of_a_name():
    # Two that end at one corner, each its own way, would go on from it under one name.
    blocks = walked(
        (("Artigas y 0", "Artigas y 1"), ((0, 0), (200, 100))),
        (
            ("Juan Zorrilla de San Martín y 0", "Juan Zorrilla de San Martín y 1"),
            ((0, 0), (60, 200)),
        ),
    )
    for width in range(50, 120, 7):
        names, window = names_of(plan := Plan(blocks), width, width // 3)
        ways = {
            "Artigas": under(plan, window, (-400, -200), (400, 200)),
            "Juan Zorrilla de San Martín": under(plan, window, (-120, -400), (120, 400)),
        }
        for one, way in ways.items():
            assert end_of(names[one]) in beside(way)
            others = set().union(*(ways[other] for other in ways if other != one))
            assert others.isdisjoint(beside_the_end(names[one]))


@pytest.mark.parametrize("to", [(300, 0), (300, -60), (300, -200), (0, 300), (300, 200), (90, 300)])
def test_the_stroke_of_a_name_is_some_of_its_street(to):
    # With the street there, at whatever slope it goes, and past the end of what there is of it.
    beyond = tuple(3 * one for one in to)
    streets = StreetMap(roads=(straight("Artigas", (0, 0), beyond),))
    for ways in (streets, None):
        plan = Plan(walked((("Artigas y 0", "Artigas y 1"), ((0, 0), to))), ways)
        names, window = names_of(plan, zoom=0.5)
        name = names["Artigas"]
        dots = Dots(window.width, window.height, {})
        back = tuple(-one for one in beyond)
        dots.path([window.dot(plan.metres(spot(*place))) for place in (back, beyond)], ROAD)
        around = beside(dots.cells)
        assert len(name.stroke) >= 2 and name.stroke.keys() - leader_of(name) <= around
        assert covered(name).isdisjoint(name.stroke)
        # Each of them is beside another one, from the name on.
        reached, left = {end_of(name)}, set(name.stroke) - {end_of(name)}
        while more := left & beside(reached):
            reached, left = reached | more, left - more
        assert not left
        # And where the map has the street they are the dots that it has.
        drawn = plan.drawn(window)[1]
        for cell in name.stroke.keys() - leader_of(name):
            mask = name.stroke[cell]
            assert cell not in drawn or mask & ~drawn[cell][1] == 0


def test_the_stroke_of_a_name_turns_with_the_street_and_leaves_the_others_whole():
    turn = (0, 0), (0, -30), (30, -60), (200, -60)
    streets = StreetMap(
        roads=(straight("Curva", *turn), straight("Colón", (-300, -90), (300, -90)))
    )
    plan = Plan(CORNER, streets)
    for zoom in (1, 2, 4):
        window = plan.window(120, 50, zoom, spot(0))
        drawn = plan.drawn(window)[1]
        for name in plan.names(window):
            for cell in name.stroke.keys() - leader_of(name):
                assert cell == name.at or not drawn.get(cell, (ROAD, 0))[1] & ~plan_dots(
                    plan, window, name.street, cell
                )
                assert name.stroke[cell]


def plan_dots(plan, window, street, cell):
    """The dots of a street in a cell, as the map has them or as it would go on."""
    way = next(one for one in plan._ways(window)[0] if one.name == street)
    return {**way.dots_ahead, **way.dots}[cell][1]


@pytest.mark.parametrize("matches", [True, False])
def test_the_stroke_of_a_name_is_taken_for_nothing_of_the_run(tape, matches):
    # Neither for a trail, which it is under and not of the colour of, nor for a match.
    plan, inks = Plan(tape.rerun.blocks), INKS
    answers = {AMBER}
    lit = led = 0
    for zoom in (1, 2, 4):
        for index in (3, 7, 20):
            bare, canvas = (
                draw(tape, plan, View(index, zoom=zoom, names=names, **how), 100, 30)
                for how in [{"matches": matches, "gps": True}]
                for names in (False, True)
            )
            for before, after in zip(bare.rows, canvas.rows, strict=True):
                for one, other in zip(before, after, strict=True):
                    if "\u2801" <= other[0] <= "\u28ff" and one != other:
                        lit += 1
                        # Of the colour of the answer only from the street to the name.
                        if other[1] not in TIES:
                            assert other[1] in answers and one[0] == " "
                            led += 1
                        assert one[0] == " " or one[1] in {
                            inks[ROAD],
                            *(() if matches else (inks[BLOCK],)),
                        }
    assert lit > led > 0


def test_a_name_is_not_at_a_corner_where_there_is_room_beside_it():
    streets = {
        **{f"Calle {at}": ((-400, at), (400, at)) for at in range(-300, 301, 150)},
        **{f"Camino {at}": ((at, -400), (at, 400)) for at in range(-300, 301, 150)},
    }
    roads = tuple(straight(name, *line) for name, line in streets.items())
    names, window = names_of(plan := Plan(CORNER, StreetMap(roads=roads)), 160, 60)
    goes = {name: under(plan, window, *line) for name, line in streets.items()}
    assert len(names.keys() & streets.keys()) > 4
    for name in names.keys() & streets.keys():
        others = set().union(*(way for other, way in goes.items() if other != name))
        assert end_of(names[name]) not in beside(others)


def test_the_names_of_two_streets_that_meet_are_not_in_one_corner():
    # Askew, as the streets of Dolores are, and with nothing but the blocks around the corner.
    blocks = walked(
        (("Río Negro y 0", "Río Negro y 1"), ((0, 0), (260, -150))),
        (("18 de Julio y 0", "18 de Julio y 1"), ((0, 0), (150, 260))),
    )
    for width in range(90, 160, 10):
        names, window = names_of(Plan(blocks), width, width // 3)
        one, other = names["Río Negro"], names["18 de Julio"]
        ends = [end_of(name) for name in (one, other)]
        corner, _ = window.cell(Plan(blocks).metres(spot(0, 0)))
        # Each is some way from the corner, and one is not over the other.
        assert all(abs(x - corner[0]) > 2 or abs(y - corner[1]) > 1 for x, y in ends)
        columns = [{x for x, _ in covered(name)} for name in (one, other)]
        assert abs(one.y - other.y) > 2 or columns[0].isdisjoint(columns[1])


def test_a_street_that_goes_along_the_line_has_its_name_above_it():
    streets = StreetMap(roads=(straight("Colón", (150, -300), (150, 300)),))
    # So near that its ends are out of view, and it goes from one side to the other.
    names, window = names_of(plan := Plan(CORNER, streets), 60, 24, 4, spot(150))
    on = under(plan, window, (0, 0), (300, 0))
    assert {(x, y + 1) for x, y in covered(names["Artigas"])} <= on
    # The one that crosses it has its own over itself, and neither is over the other.
    assert end_of(names["Colón"]) in under(plan, window, (150, -300), (150, 300))
    assert not names["Colón"].walked


def test_a_street_beside_its_blocks_is_not_written_over_either():
    # Four metres from where OpenStreetMap has it, which is where the GPS went.
    streets = StreetMap(roads=(straight("Artigas", (0, 4), (300, 4)),))
    names, window = names_of(plan := Plan(CORNER, streets), 90, 40, 2, spot(150))
    lines = [under(plan, window, (0, south), (300, south)) for south in (0, 4)]
    assert {y for _, y in lines[0]} != {y for _, y in lines[1]}
    assert covered(names["Artigas"]).isdisjoint(lines[0] | lines[1])


@pytest.mark.parametrize("name", ["Artigas", "Ituzaingó"])
def test_a_street_along_the_blocks_of_another_is_not_named_over_them(name):
    # In the very same cells, as two streets near each other are from far enough.
    line = [(at, 0) if name == "Artigas" else (0, at) for at in (-900, 300)]
    roads = tuple(straight(one, *line) for one in (name, "Pasaje Sur"))
    names, window = names_of(plan := Plan(CORNER, StreetMap(roads=roads)), 120, 36, 0.5)
    own, other = covered(names[name]), covered(names["Pasaje Sur"])
    assert other.isdisjoint(own | under(plan, window, (300, 0), (0, 0), (0, 300)))
    assert end_of(names["Pasaje Sur"]) in under(plan, window, *line)


@pytest.mark.parametrize(("apart", "written"), [(20, 2), (10, 1), (5, 0)])
def test_a_name_that_would_hide_too_much_is_left_out(apart, written):
    # Two long ones, of a street with a block and of one without, and on both sides of each some
    # that go along with it, so many metres apart.
    long = {"Juan Zorrilla de San Martín": 0, "Avenida Brigadier Lavalleja": 200}
    first, _ = long
    blocks = walked(((f"{first} y 0", f"{first} y 1"), ((0, 0), (0, 300))))
    along = {
        f"Camino {at}": at for at in range(-200, 401, apart) if abs(at) > 30 and abs(at - 200) > 30
    }
    roads = tuple(straight(name, (at, -900), (at, 900)) for name, at in (long | along).items())
    names, _ = names_of(Plan(blocks, StreetMap(roads=roads)), 120)
    assert [name for name in long if name in names] == list(long)[:written]


@pytest.mark.parametrize(("last", "written"), [(600, True), (700, False)])
def test_a_name_is_near_its_blocks_or_nowhere(last, written):
    # So many streets across it that there is room for it only past the last of them.
    across = (straight(f"Camino {at}", (-300, at), (300, at)) for at in range(-1200, last + 1, 10))
    streets = StreetMap(roads=(straight("Ituzaingó", (0, -1200), (0, 3000)), *across))
    names, window = names_of(plan := Plan(CORNER, streets), 90, 40, 0.25)
    (_, end), (_, past) = (window.cell(plan.metres(spot(0, south)))[0] for south in (300, last))
    assert past < window.height - 4 and (past - end > NAME_WITHIN) is not written
    assert ("Ituzaingó" in names) is written
    assert not written or end_of(names["Ituzaingó"])[1] == past + 2


@pytest.mark.parametrize(
    ("width", "height", "zoom"), [(40, 12, 1), (90, 36, 1), (90, 36, 0.5), (90, 36, 4)]
)
def test_the_names_leave_room_for_each_other_and_for_the_map(width, height, zoom):
    # Streets close together, more of them than there is room for the names of.
    ways = {"Artigas": ((0, 0), (300, 0)), "Ituzaingó": ((0, 0), (0, 300))}
    for one in range(-9, 14):
        ways[f"Avenida del número {one}"] = (-600, 40 * one + 9), (900, 40 * one + 29)
        ways[f"Camino {one}"] = (60 * one + 9, -600), (60 * one + 39, 900)
    roads = tuple(straight(name, *way) for name, way in list(ways.items())[2:])
    names, window = names_of(
        plan := Plan(CORNER, StreetMap(roads=roads)), width, height, zoom, spot(100, 20)
    )
    # Those that were walked are there with all of the map in view, and as many of the rest as
    # there is room for. In the smallest, with a street on every line, there is none beside the
    # one that goes down it.
    assert 2 < len(names) < len(ways)
    assert zoom > 1 or {"Artigas", *(["Ituzaingó"] if width > 40 else [])} < names.keys()
    goes = {name: under(plan, window, *way) for name, way in ways.items()}
    blocks = goes["Artigas"] | goes["Ituzaingó"]
    taken = set()
    for name, one in names.items():
        # Not on the first line nor the last, and never one over another.
        assert 0 < one.y < height - 1 and 0 <= one.x <= width - len(one.text)
        assert taken.isdisjoint(covered(one))
        taken |= covered(one)
        # Nothing but its own street through the end that is on it, and not much of the others
        # to the side.
        others = set().union(*(way for other, way in goes.items() if other != name)) - goes[name]
        assert others.isdisjoint(beside_the_end(one))
        hidden = covered(one) & others
        assert len(hidden) + 3 * len(hidden & blocks) <= (12 if one.walked else 6)


def test_a_name_there_is_no_room_for_is_left_out():
    long = "Avenida " + "de los Treinta y Tres Orientales " * 3
    blocks = walked(((f"{long}, 0", f"{long}, 1"), ((0, 0), (0, 100))))
    assert names_of(Plan(blocks))[0] == {}
    assert names_of(Plan(blocks), 240)[0].keys() == {long.strip()}


def test_blocks_that_are_all_in_one_place_say_nothing_of_where_the_street_goes():
    blocks = walked((("Artigas y 0", "Artigas y 1"), ((0, 0), (0, 0))))
    plan = Plan(blocks)
    assert plan.called[0].ahead(100.0) == []
    # And the name would hide all that there is of it.
    assert names_of(plan)[0] == {}


@pytest.mark.parametrize("zoom", [1, 2])
def test_the_name_of_the_street_somebody_is_on_is_by_the_block_and_moves_no_other(zoom):
    # A grid of blocks, so that every one of them has others around.
    lines = range(0, 601, 150)
    blocks = walked(
        *(
            ((f"{one} {at} y {other} {go}", f"{one} {at} y {other} {go + 150}"), ends)
            for at in lines
            for go in lines[:-1]
            for one, other, ends in (
                ("Calle", "Camino", ((go, at), (go + 150, at))),
                ("Camino", "Calle", ((at, go), (at, go + 150))),
            )
        )
    )
    plan = Plan(blocks)
    window = plan.window(140, 60, zoom)
    before = {one.street: one for one in plan.names(window)}
    for name in ("Camino 300", "Calle 300"):
        other = "Calle" if name.startswith("Camino") else "Camino"
        key = next(key for key, ends in blocks.names.items() if ends[0] == f"{name} y {other} 150")
        (here, *_, last), _ = blocks.lines[key]
        on = [
            Location(Place(*blocks.names[key], share, *here, 150.0), 0.5, 1, 0.0)
            for share in (0.1, 0.9)
        ]
        names = {one.street: one for one in plan.names(window, on[0])}
        ends = [window.cell(plan.metres(place))[0] for place in (here, last)]
        (west, east), (north, south) = (sorted(each) for each in zip(*ends, strict=True))
        x, y = end_of(names[name])
        assert west - 2 <= x <= east + 2 and north - 2 <= y <= south + 2
        # All along the block it stays there, and the others where they are without it.
        assert plan.names(window, on[1]) is plan.names(window, on[0])
        assert {one: names[one] for one in names if one != name} == {
            one: before[one] for one in before if one != name
        }
        taken = [cell for one in names.values() for cell in covered(one)]
        assert len(taken) == len(set(taken))
    # And with nobody anywhere they are all as they were.
    assert {one.street: one for one in plan.names(window)} == before


def test_a_name_stays_by_the_block_when_the_answer_is_lost(tape):
    plan, asked = Plan(tape.rerun.blocks), []
    names = plan.names
    plan.names = lambda window, on: asked.append(on) or names(window, on)
    # Before the first answer there is no place, and after the last it is that of the last.
    for cycle in (1, len(tape.moments)):
        assert tape.moments[cycle - 1].shown is None
        draw(tape, plan, View(cycle - 1), 100, 30)
    shown = [one.shown for one in tape.moments if one.shown is not None]
    last = [one for one in shown if one.place.coordinates is not None][-1]
    assert asked == [None, last]


def test_the_names_are_placed_once_for_as_long_as_the_map_stays(tape, monkeypatch):
    plan, times = Plan(tape.rerun.blocks), []
    monkeypatch.setattr(Plan, "_written", lambda self, window: times.append(window) or iter(()))
    for cycle in (5, 6, 7):
        draw(tape, plan, View(cycle), 100, 30)
    assert len(times) == 1
    draw(tape, plan, View(7), 120, 30)
    draw(tape, plan, View(7, zoom=2), 120, 30)
    assert len(times) == 3


def test_the_answer_goes_over_a_name_and_a_name_over_the_trail(tape, monkeypatch):
    def around_it():
        # On the map, and not on the block that is drawn in the panel.
        lines = [line[2:63] for line in canvas_of(tape, 8, gps=False).text()[3:23]]
        return next(line[line.index("●") - 6 :][:12] for line in lines if "●" in line)

    trail = around_it()[2:6]
    assert "\u2801" <= min(trail) <= max(trail) <= "\u28ff"
    plan = Plan(tape.rerun.blocks)
    here = plan.metres(tape.moments[7].shown.place.coordinates)
    (x, y), _ = plan.window(61, 20, 1).cell(here)
    names = [Name(x - 6, y, " Calle Real ", True, "Calle Real", (x, y), {})]
    monkeypatch.setattr(Plan, "names", lambda self, window, on: names)
    assert around_it() == " Calle●Real "


# --- the access points --------------------------------------------------------------


def level_of(name, dbm):
    return SeenNetwork(name, f"02:00:00:00:00:{ord(name):02x}", None, 2412, dbm, None)


def around_a_street():
    """A block of three hundred metres and what is heard along it: one network in the middle and
    no farther than sixty metres, one that is as strong all along, and one that was heard once."""
    return Blocks(
        [
            Fingerprint(
                Place("Artigas y 0", "Artigas y 1", along / 300, *spot(along), 300.0),
                (
                    level_of("B", -70),
                    level_of("A", -40 - abs(along - 150)),
                    *([level_of("C", -80)] if along == 300 else []),
                ),
                BEFORE,
                f"{BEFORE}#0",
                at(0),
            )
            for along in range(0, 301, 10)
        ]
    )


def test_an_access_point_is_where_it_is_heard_best_and_says_whether_that_is_one_place():
    plan = Plan(around_a_street())
    middle, loose, once = (plan.access[level_of(one, -50).key] for one in "ABC")
    assert dist(middle[0], plan.metres(spot(150))) < 5 and middle[1]
    # As strong all along, it could be anywhere, and heard once it is only where that was.
    assert not loose[1] and not once[1]
    assert dist(once[0], plan.metres(spot(300))) < 1


def test_the_access_points_a_scan_hears_are_on_the_map_the_stronger_the_lighter():
    blocks = around_a_street()
    plan, window = Plan(blocks), Plan(blocks).window(60, 21, 1)
    stranger, no_level = level_of("Z", -30), level_of("A", None)
    look = InView([level_of("A", -60), level_of("C", -88), stranger])
    heard = tui._heard_at(Moment(LogRecord(event="scan"), look=look), plan, window)
    middle, end = (window.cell(plan.access[level_of(one, 0).key][0])[0] for one in "AC")
    assert heard == {middle: (-60.0, True), end: (-88.0, False)}
    # Two in one cell are the strongest of them, and one with no level is not drawn, nor is there
    # anything to draw of a cycle with no scan.
    both = InView([level_of("A", -60), level_of("B", -50)])
    cells = tui._heard_at(Moment(LogRecord(event="scan"), look=both), plan, window)
    assert cells == {middle: (-50.0, False)}
    for nothing in (InView([no_level]), None):
        assert tui._heard_at(Moment(LogRecord(event=""), look=nothing), plan, window) == {}
    # Nearer, there is only what is in view.
    near = plan.window(60, 21, 4, spot(0))
    assert tui._heard_at(Moment(LogRecord(event="scan"), look=look), plan, near) == {}
    # And every one the map has is behind its cell.
    assert plan.glow(window).total() == 3 and plan.glow(window) is plan.glow(window)


def test_the_access_points_are_there_when_they_are_asked_for(tape):
    assert not pressing(tape).access and pressing(tape, "a").access
    for keys in (("tab", "a"), ("a", "tab", "a")):
        assert (pressing(tape, *keys).access, pressing(tape, *keys).table) == (True, False)
    options = {"gps": False, "names": False}
    bare = canvas_of(tape, 9, 140, 40, **options)
    canvas = canvas_of(tape, 9, 140, 40, access=True, **options)

    def marks(canvas):
        return [
            cell for row in canvas.rows[4:32] for cell in row[:88] if cell[0] in (PINNED, LOOSE)
        ]

    assert marks(canvas) and not marks(bare)
    head = next(line for line in canvas.text()[:5] if "Enodia" in line and "MAP" in line)
    assert "▲ APs heard  ● Enodia" in head
    # What is behind them hides nothing: but for the marks, all that is written is the same.
    for before, after in zip(bare.rows[4:32], canvas.rows[4:32], strict=True):
        for one, other in zip(before[:88], after[:88], strict=True):
            assert one[:2] == other[:2] or other[0] in (PINNED, LOOSE)
    assert any(
        one[2] != other[2]
        for before, after in zip(bare.rows, canvas.rows, strict=True)
        for one, other in zip(before, after, strict=True)
    )
    # With no answer there are none that the map knows, and before the first scan none at all.
    assert not marks(canvas_of(tape, 1, 140, 40, access=True, **options))
    assert not marks(canvas_of(tape, 13, 140, 40, access=True, **options))


# --- one block or the other ---------------------------------------------------------


def test_the_other_block_is_on_the_map_and_what_says_which_is_in_the_panel(tape):
    assert not pressing(tape).other and pressing(tape, "o").other
    assert not pressing(tape, "o", "o").other
    for keys in (("tab", "o"), ("o", "tab", "o")):
        assert (pressing(tape, *keys).other, pressing(tape, *keys).table) == (True, False)
    options = {"gps": False, "names": False}
    canvas = canvas_of(tape, 9, 140, 44, other=True, **options)
    lines, apart = canvas.text(), tape.apart(8)
    assert tape.apart(8) is apart and apart.other.place.key != apart.one.place.key
    said = "\n".join(lines)
    assert "ONE BLOCK OR THE OTHER" in said and "WHAT EACH NETWORK SAYS" in said
    assert "Walks that agree" not in said
    for mark, side in (("●", apart.one), ("○", apart.other)):
        assert any(
            f"{mark} " in line[90:] and line.rstrip().endswith(f"{side.score:.0%}")
            for line in lines
        )
    first = apart.says[0]
    line = next(line for line in lines if f"…{first.key[-5:]}" in line)
    assert ("▲" if first.leans > 0 else "▼") in line
    assert line.rstrip().endswith(f"{100 * abs(first.leans):.1f}")
    # The other block is on the map in its own colour, and is not without being asked for.
    bare = canvas_of(tape, 9, 140, 44, **options)
    for one, there in ((canvas, True), (bare, False)):
        inks = {cell[1] for row in one.rows[4:36] for cell in row[:88] if cell[0] in "○▼▽"}
        assert (tui.ROSE in inks) == there


def test_with_no_scan_there_is_no_other_block_to_tell_apart(tape):
    # The radio was off at this one.
    assert tape.moments[12].look is None and tape.apart(12) is None
    said = "\n".join(shown(tape, 13, 140, 44, other=True, gps=False))
    assert "ONE BLOCK OR THE OTHER" in said and "No scan with an answer" in said


def test_what_settled_it_is_what_the_run_went_by():
    here, there = Place("A y B", "A y C", 0.5), Place("A y C", "A y D", 0.5)
    even = Apart(Side(here, 0.3), Side(there, 0.2), ())
    less = Apart(Side(here, 0.2), Side(there, 0.3), ())
    clear = Location(here, 0.4, 1, 0.0)
    torn = replace(clear, alternative=there)
    corner = replace(
        torn, place=replace(here, fraction=1.0), alternative=replace(there, fraction=0.0)
    )

    def settled(answer, apart=even, found=True):
        scan = LogRecord(event="scan")
        return tui._settled(Moment(scan, found=answer if found else None, shown=answer), apart)

    assert settled(clear) == "the match"
    assert settled(torn) == "nothing, in doubt" and settled(torn, less) == "the levels, in doubt"
    assert settled(replace(torn, settled=2)) == "the 2 scans before"
    assert settled(replace(torn, settled=1)) == "the scan before"
    assert settled(corner) == "one corner, both"
    assert settled(clear, found=False) == "an earlier scan"


# --- what the radio hears -----------------------------------------------------------


def on_channel(frequency, name, dbm):
    return replace(level_of(name, dbm), frequency=frequency)


@pytest.fixture
def listening():
    """A run of three scans four seconds apart, on a card that listens to some channels in each,
    and what is said of the radio at one of them, a line each."""
    blocks = [
        Fingerprint(
            Place("Artigas y 0", "Artigas y 1", along / 100, *spot(along), 100.0),
            (level_of("A", -50), on_channel(2437, "B", -60), on_channel(5180, "C", -70)),
            BEFORE,
            f"{BEFORE}#0",
            at(0),
        )
        for along in (0, 50, 100)
    ]
    live = Live(LiveRun(blocks), "en vivo")
    a, b, z = level_of("A", -40), on_channel(2437, "B", -70), on_channel(2462, "Z", -80)
    for second, swept, own, before in (
        (0, {2412, 2437, 2462}, [a, b, z], []),
        (4, {2412}, [a], [b, z]),
        (30, {2412, 2437}, [b], []),
    ):
        scan = LogRecord("scan", at(second), swept=frozenset(swept))
        live.add(Moment(scan, look=InView([*own, *before])), float(second))

    def said(index, width=48, height=40, **view):
        rows = tui._the_radio(live, View(index, radio=True, **view), width, height)
        return rows, ["".join(one for _, one, _ in row.cells) for row in rows]

    said.live = live
    return said


def test_the_channels_are_the_ones_of_the_map_and_the_ones_heard(listening):
    live = listening.live
    # The one that the map does not have is there since it was heard, and stays.
    assert live.channels == [2412, 2437, 2462, 5180] == live.channels
    assert live.swept_ago(1) == {2412: 0.0, 2437: 4.0, 2462: 4.0}
    # What is older than what fills in a scan is not heard any more.
    assert live.swept_ago(2) == {2412: 0.0, 2437: 0.0}


def test_what_is_heard_now_and_before_and_what_nobody_listened_to_are_told_apart(listening):
    rows, _ = listening(1)
    lines = [row for row in rows if row.cells]
    lowest = next(row for row in lines if any("-100" in one for _, one, _ in row.cells))
    first, second, third = (cell for cell in lowest.cells if "-100" not in cell[1])
    assert first[1][0] == second[1][0] == third[1][0] == "█"
    # On 1 it is of this scan, and on 6 and 11 of the one before.
    assert first[2] == AMBER != second[2] == third[2]
    high = next(row for row in lines if any("-40" in one for _, one, _ in row.cells))
    assert [cell[0] for cell in high.cells if "-40" not in cell[1]] == [first[0]]
    # Nobody listened to the one of 5 GHz.
    fives = [row for row in lines if any("-100" in one for _, one, _ in row.cells)][1]
    assert [one for _, one, _ in fives.cells if "-100" not in one] == ["?"]
    # Later, 1 was listened to with nothing on it, and 11 not for longer than counts.
    later = next(row for row in listening(2)[0] if any("-100" in one for _, one, _ in row.cells))
    marks = [one[0] for _, one, _ in later.cells if "-100" not in one]
    assert marks == ["─", "█", "?"]


def test_the_strongest_are_listed_with_what_the_map_has_and_how_old_they_are(listening):
    rows, _ = listening(1)
    top = next(at for at, row in enumerate(rows) if row.left == "THE STRONGEST")
    assert rows[top].right == "map has 2 of 3"
    a, b, z = (level_of(one, 0).key[-5:] for one in "ABZ")
    assert [(row.left, row.right) for row in rows[top + 1 :]] == [
        (f"▲ …{a}  ch 1", "-40"),
        (f"▲ …{b}  ch 6, 4 s ago", "-70"),
        (f"+ …{z}  ch 11, 4 s ago", "-80"),
    ]


def test_what_the_radio_hears_has_the_place_of_the_readings(tape):
    assert pressing(tape, "r").radio and not pressing(tape, "r", "r").radio
    # It and the other block are in the same place, so there is one of them.
    for keys, there in ((("o", "r"), (False, True)), (("r", "o"), (True, False))):
        assert (pressing(tape, *keys).other, pressing(tape, *keys).radio) == there
    assert pressing(tape, "tab", "r").radio and not pressing(tape, "tab", "r").table
    options = {"radio": True, "gps": False}
    said = "\n".join(shown(tape, 8, 140, 44, **options))
    assert "WHAT THE RADIO HEARS" in said and "2.4 GHz" in said and "THE STRONGEST" in said
    assert "Walks that agree" not in said
    # In little room there are still the bars, and nothing goes out of the panel.
    for width, height in (LEAST, (80, 24), (100, 30)):
        lines = shown(tape, 8, width, height, **options)
        assert "-100" in "\n".join(lines) and "Space" in lines[-1]
    assert "No card could scan" in "\n".join(shown(tape, 13, 140, 44, **options))


# --- how near it is seen ------------------------------------------------------------


def test_nearer_the_window_goes_after_whoever_it_follows_without_going_with_every_step(tape):
    plan = Plan(tape.rerun.blocks)
    assert plan.window(60, 21, 1, spot(700)) == plan.window(60, 21, 1)
    walked = [spot(metres) for metres in range(0, 1500, 10)]
    for zoom in (2, 4):
        windows = [plan.window(60, 21, zoom, place) for place in walked]
        assert 2 <= len(set(windows)) <= 5 * zoom
        for window, place in zip(windows, walked, strict=True):
            (x, _), arrow = window.cell(plan.metres(place))
            assert arrow is None and 14 <= x <= 45


def test_farther_out_the_map_stays_in_the_middle_with_more_around_it(tape):
    plan = Plan(tape.rerun.blocks)
    whole = plan.window(60, 21, 1)
    # Half as far again from the middle as there is room for with the whole map in view.
    out = (0.0, -1.5 * 2 * whole.height / whole.scale)
    assert whole.cell(out) == ((30, 20), "↓")
    for zoom, line in ((0.5, 18), (0.25, 14)):
        # A GPS four kilometres away does not take the view with it, or the map would be out of it.
        window = plan.window(60, 21, zoom, spot(4000))
        assert window == Window(60, 21, zoom * whole.scale, (0.0, 0.0))
        assert window.cell(out) == ((30, line), None)


@pytest.mark.parametrize("east", [480, 1200])
def test_a_gps_that_left_the_map_is_seen_from_farther_out(log, tmp_path, east):
    # By the south, where the scale is, or who the streets are from. The arrow is over them.
    away = gps(tmp_path, route([(-10, spot(-20)), (400, spot(east, 1500))]))
    tape = worked_out(rerun_of(log, away))
    streets = StreetMap(streets=(Street("Norte", (spot(0, -90), spot(900, -90))),))
    marks = {}
    for zoom in (1, 0.25):
        canvas = canvas_of(tape, 30, streets=streets, zoom=zoom)
        ((x, y),) = cells(canvas, CYAN) & {(x, y) for y in range(3, 23) for x in range(63)}
        marks[zoom] = canvas.text()[y][x], y == 22
    assert marks == {1: ("↓", True), 0.25: ("◆", False)}
    assert shown(tape, 30, zoom=0.5)[2].startswith("  SURVEY MAP    15 blocks  ")


@pytest.mark.parametrize("times", [1, 30])
def test_the_bar_is_as_long_as_it_says(log, times):
    # On a map of a kilometre and a half, and on one of forty-five that somebody drove.
    street = fingerprints(where=lambda metres: spot(times * metres))
    tape = worked_out(rerun_of(log, fingerprints=street))
    plan = Plan(tape.rerun.blocks)
    for zoom in ZOOMS:
        bar, metres, unit = shown(tape, 8, zoom=zoom)[22][:62].split()
        across = int(metres) * plan.window(61, 20, zoom).scale / 2
        assert unit == "m" and 3 <= len(bar) == pytest.approx(across, abs=0.5)


def test_what_is_further_out_is_an_arrow_at_the_edge():
    window = Window(10, 6, 2.0, (0.0, 0.0))  # ten metres by twelve
    found = {
        (east, north): window.cell((east, north))
        for east in (-90.0, 0.0, 90.0)
        for north in (-90.0, 0.0, 90.0)
    }
    assert found == {
        (-90.0, 90.0): ((0, 0), "↖"),
        (0.0, 90.0): ((5, 0), "↑"),
        (90.0, 90.0): ((9, 0), "↗"),
        (-90.0, 0.0): ((0, 3), "←"),
        (0.0, 0.0): ((5, 3), None),
        (90.0, 0.0): ((9, 3), "→"),
        (-90.0, -90.0): ((0, 5), "↙"),
        (0.0, -90.0): ((5, 5), "↓"),
        (90.0, -90.0): ((9, 5), "↘"),
    }


def test_a_street_that_goes_on_for_a_country_is_only_drawn_where_it_is_seen():
    dots = Dots(3, 1, {})
    dots.line((-(10**12), 0), (10**12, 0), ROAD)
    dots.line((2, -(10**12)), (2, 10**12), BLOCK)
    dots.line((900, 900), (901, 900), BLOCK)
    assert dots.cells == {(0, 0): (ROAD, 0x09), (1, 0): (BLOCK, 0x47), (2, 0): (ROAD, 0x09)}
    # What a scan is like is one line, whatever there is of it: it has all of its dots, in the
    # brightest of its colours, whichever of them came first.
    for layers in ((LIKE + 20, LIKE + 40), (LIKE + 40, LIKE + 20)):
        over = Dots(1, 1, {(0, 0): (BLOCK, 0x09)})
        over.line((0, 1), (1, 1), layers[0])
        over.line((0, 2), (1, 2), layers[1], 1)
        over.line((0, 0), (1, 0), FRESH)
        assert over.cells == {(0, 0): (LIKE + 40, 0x36)}
    # What is under another is not mixed with it, and does not come back over it.
    dots.line((2, 0), (3, 0), ROAD)
    assert dots.cells[1, 0] == (BLOCK, 0x47)
    dots.line((3, 0), (3, 0), BLOCK)
    assert dots.cells[1, 0] == (BLOCK, 0x4F)


def test_a_map_without_coordinates_is_a_table(log):
    bare = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in known()]
    tape = worked_out(rerun_of(log, fingerprints=bare))
    assert tape.rerun.blocks is None
    lines = shown(tape, 8)
    assert "The map has no coordinates to draw. --geocode gives them." in lines[4]
    assert "Real" in "".join(lines) and "--geocode" not in lines[27]
    assert shown(tape, 8, table=True)[2].startswith("  SCANS ")
    assert "--geocode" in "".join(shown(tape, 8, full=True))


def test_a_walk_the_map_has_is_said_to_be_left_out(log):
    mine = [
        replace(one, outing="2026-09-05T17:00:00-03:00/o1", time=at(10 * number + 0.25))
        for number, one in enumerate(fingerprints(blocks=1))
    ]
    tape = worked_out(rerun_of(log, fingerprints=[*known(), *mine]))
    assert "This walk left out" in shown(tape, 8)[23]


# --- the table --------------------------------------------------------------------


def test_the_scans_are_in_a_table_with_the_one_that_is_seen_marked(tape):
    lines = [line[1:63].rstrip() for line in shown(tape, 12, table=True)]
    assert lines[2] == " SCANS"
    assert lines[3].split() == ["TIME", "SCAN", "MATCH", "GPS"]
    rows = {int(line[3:].split()[1]): line for line in lines[4:23] if line}
    assert rows[12].split() == [">", "17:01:50", "12", "held", "x", "20", "m", "Real", "100%"]
    assert rows[8].split() == ["17:01:10", "8", "placed", "100%", "3", "m", "Real", "38%"]
    assert rows[13].split() == ["17:02:00", "13", "radio", "blocked", "—"]
    assert sum(line.startswith(" >") for line in lines) == 1
    # It is in the middle of them, or as near it as there are scans before it and after.
    assert list(rows) == list(range(3, 22))
    for cycle, first, last in ((1, 1, 19), (30, 12, 30)):
        seen = [line[1:63] for line in shown(tape, cycle, table=True)[4:23]]
        numbers = [int(line[3:].split()[1]) for line in seen if line.strip()]
        assert numbers[0] == first and numbers[-1] == last


def test_without_the_gps_the_table_has_no_column_for_it(alone, begun):
    lines = [line[1:63].rstrip() for line in shown(alone, 12, table=True)]
    assert lines[3].split() == ["TIME", "SCAN", "MATCH"]
    assert lines[4:23][0].split()[2:] and not any(" m " in line for line in lines[4:23])
    # And with four scans there are four lines.
    assert sum(bool(line[1:63].strip()) for line in shown(begun, 1, table=True)[4:23]) == 4


# --- under the map ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("cycle", "says"),
    [
        (1, ""),
        (2, "The last 15 seconds match the map by 12% on average, and it takes 18% to say where"),
        (3, 'Uncertain: it could as easily be between "Otra y 00" and "Otra y 01", 31% of the way'),
        (8, ""),
        (12, "Nothing on the map looks like this scan: the answer before stays until 3 in a row,"),
        (13, "No card could scan: radio soft blocked (rfkill)"),
        (18, "Not set against the GPS: the GPS had no position then"),
        (24, "The map has no coordinates for this block, so there is nowhere to draw it"),
    ],
)
def test_what_there_is_to_say_of_a_scan_is_said_under_the_map(tape, cycle, says):
    assert shown(tape, cycle, width=110)[27].strip().startswith(says)
    assert says or not shown(tape, cycle)[27].strip()


def test_what_does_not_fit_says_that_it_goes_on(tape):
    assert shown(tape, 12, width=80, height=24)[22].rstrip().endswith("…")


def test_a_cycle_that_does_not_say_why_no_card_could_scan(log, tmp_path):
    rows = [cycle_of(8), {**cycle_of(13), "reason": None}, cycle_of(15)]
    tape = worked_out(rerun_of(jsonl(tmp_path / "otra.jsonl", rows)))
    assert "No card could scan: the log does not say why" in shown(tape, 2)[27]


def test_the_whole_run_is_on_one_line_with_how_far_off_it_was(tape):
    canvas = canvas_of(tape, 8, width=108, height=42)
    lines = canvas.text()
    marks, at = run_line(lines), at_state(lines)
    assert len(marks) == 98 and marks.count("●") == 1
    # In the order of the walk: what was wrong at the start, unsure, and so on to the end,
    # where an answer is held before it is wrong.
    assert re.fullmatch(r"x{6}x?╍+━*●━+x+·+━+╍+x+─+", marks)
    # Fifty metres is the whole of the graph, and what was 220 m off is no taller.
    graph = [line[8:106] for line in lines[at + 1 : at + 4]]
    assert [line[2:7].strip() for line in lines[at + 1 : at + 4]] == ["50 m", "from", "GPS"]
    assert re.fullmatch(" +█{7} +", graph[0])
    assert "▁" in graph[2] and "▁" not in graph[0]
    red = {x - 8 for x, y in cells(canvas, CORAL) if y == at + 4}
    assert red == {at for at, mark in enumerate(marks) if mark == "x"}


def test_the_state_says_whether_it_plays_and_how_far_into_the_walk_it_is(tape):
    assert (
        state_line(shown(tape, 8)).split()
        == "‖ PAUSED 1\N{MULTIPLICATION SIGN} 1:10 of 4:50 scan 8 of 30".split()
    )
    playing = shown(tape, 8, playing=True, speed=0.5)
    assert (
        state_line(playing).startswith("  ▶ PLAYING 0.5\N{MULTIPLICATION SIGN} ")
        and " Space pause " in playing[-1]
    )


def test_the_time_is_in_the_middle_as_far_as_there_is_room_for_it(log, track):
    begun = Recorded(rerun_of(log, track), "paseo.jsonl")
    for _ in range(12):
        begun.work(0.0, lambda: 1.0)
    middle = "0:40 of 4:50, 40% worked out"
    paused, looking = (
        state_line(shown(begun, 5, width=66, height=28, seeking=one)) for one in (False, True)
    )
    assert paused.index(middle) == (66 - len(middle)) // 2
    # What the run is at is said before how long the walk was, and nothing is written over.
    assert looking.split("  ")[:2] == ["", "» looking for the next mistake"]
    assert middle not in looking and looking.endswith("  scan 5 of 30  ")
    assert middle in state_line(shown(begun, 5, width=100, seeking=True))


def test_a_scan_has_the_number_the_log_gives_it_where_that_is_another(tmp_path):
    rows = [cycle_of(cycle) for cycle in (8, 9)]
    tape = worked_out(rerun_of(jsonl(tmp_path / "otra.jsonl", rows)))
    assert state_line(shown(tape, 2)).endswith("  scan 2 of 2, 9 in the log  ")


def test_a_log_that_numbers_nothing_is_gone_through_all_the_same(tmp_path):
    rows = [
        {key: one for key, one in cycle_of(cycle).items() if key != "cycle"} for cycle in (8, 9)
    ]
    tape = worked_out(rerun_of(jsonl(tmp_path / "otra.jsonl", rows)))
    assert state_line(shown(tape, 2)).endswith("  scan 2 of 2  ")
    assert shown(tape, 2, table=True)[5].split()[:3] == [">", "17:01:20", "placed"]


def test_the_line_over_the_map_says_as_much_as_there_is_room_for(tape):
    for size, says in (
        ((100, 30), "  SURVEY MAP  ⣤ 15% ⣶ 25% ⣿ 35% like this scan"),
        ((80, 24), "  SURVEY MAP  ⣤ 15% ⣶ 25% ⣿ 35%"),
        (LEAST, "  SURVEY MAP "),
    ):
        line = next(one for one in shown(tape, 8, *size, matches=True) if "SURVEY" in one)[:63]
        assert line.startswith(says) and "● Enodia  ◆ GPS" in line
        assert "like" not in line[len(says) :] and "%" not in line[len(says) :]


def test_the_keys_that_change_the_map_say_what_comes_of_them(tape):
    said = {"width": 200}
    assert "c trails" in shown(tape, 8, matches=True, **said)[-1]
    # From the table it goes to what is painted, though it was asked for before.
    assert "c matches" in shown(tape, 8, table=True, matches=True, **said)[-1]
    assert "Tab map" in shown(tape, 8, table=True)[-1]
    for one in ("s names", "a APs", "o other", "r radio", "b bars", "f full map"):
        assert one in shown(tape, 8, **said)[-1]
    assert "f panel" in shown(tape, 8, full=True, **said)[-1]


# --- the map alone ----------------------------------------------------------------


def test_the_map_can_have_all_of_the_screen(tape):
    lines = shown(tape, 12, 120, 36, full=True)
    said = "\n".join(lines)
    assert "BY THE WI-FI" not in said and "50 m" not in said.replace("150 m", "")
    # What the panel said of the answer is over the map, and what is wrong is under it.
    assert lines[3].startswith('  ● HELD  at the corner of "Real y 02"')
    assert "● Enodia  ◆ GPS" in lines[3] and "x wrong block" in said
    canvas = canvas_of(tape, 12, 120, 36, full=True)
    assert {row[117][2] for row in canvas.rows[5:28]} == {GROUND}
    assert "No estimate for" in shown(tape, 13, 120, 36, full=True)[3] or "RADIO" in said


def test_that_it_is_wrong_is_said_once_wherever_there_is_a_place_for_it(tape):
    # In the panel, and under the map where there is no panel or it has something else.
    for how in ({}, {"full": True}, {"other": True}, {"radio": True}, {"table": True}):
        for size in ((120, 36), (70, 24)):
            assert "".join(shown(tape, 12, *size, **how)).count("x wrong block") == 1


def test_f_goes_to_the_map_alone_and_back(tape):
    assert pressing(tape, "f").full and not pressing(tape, "f", "f").full
    # What has a place in the panel, and the table, bring it back.
    for key, what in (("o", "other"), ("r", "radio"), ("tab", "table")):
        seen = pressing(tape, "f", key)
        assert getattr(seen, what) and not seen.full
        # Asked for before or not.
        again = pressing(tape, key, "f", key)
        assert getattr(again, what) and not again.full
    # From the table it is the map that is asked for, and what is drawn on it stays.
    seen = pressing(tape, "tab", "f")
    assert seen.full and not seen.table
    assert pressing(tape, "o", "f", "a").other and pressing(tape, "f", "a", "c", "s").full


def test_a_run_is_worked_out_again_in_another_way(tape):
    seen = pressing(tape, ",")
    assert seen.ways == tape.rerun.ways == Ways() and seen.wanted is None
    # The arrows are for choosing, and go round. The rest of the keys do what they did.
    seen = pressing(tape, ",", "down", "down", "right", "up", "right", "n")
    assert seen.ways == Ways(along="matches", paced=False) and seen.index == 11
    assert pressing(tape, ",", "up", "left").ways == Ways(sequence="path")
    assert pressing(tape, ",", "left").ways == Ways(travel=None)
    assert pressing(tape, ",", "right", "enter").wanted == Ways(travel=TRAVELS["bicycle"])
    # There is nothing to work out again in the way it was.
    assert pressing(tape, ",", "right", "left", "enter").wanted is None
    assert pressing(tape, ",", "right", "escape").ways is None


@pytest.mark.parametrize("key", [",", "o", "r", "i", "f", "tab"])
def test_what_has_the_place_of_the_settings_closes_them(tape, key):
    seen = pressing(tape, ",", key)
    assert seen.ways is None
    assert key == "," or any((seen.other, seen.radio, seen.rate, seen.full, seen.table))
    if key != ",":
        again = pressing(tape, key, ",")
        assert again.ways and not any((again.other, again.radio, again.full, again.table))
    # On already or not, it is what comes back.
    if key == "i":
        assert pressing(tape, "i", ",", "i").rate


def test_the_same_walk_in_two_ways_is_set_side_by_side(tape, log, track):
    ways = Ways(along="matches", by_rarity=False)
    other = tape.again(ways)
    assert other.first is tape and len(other.moments) == 1 and other.at == tape.at
    # As far as both have got, whichever of the two is behind.
    lines = shown(other, 1, 120, 40, ways=ways)
    assert panel(lines)["FIRST → NOW"] == "first 1"
    finish(other)
    # It is what the command says with those options.
    asked = worked_out(rerun_of(log, track, along="matches", by_rarity=False))
    assert as_seen(other.moments) == as_seen(asked.moments)
    assert tape.again(ways) is other and other.again(Ways()) is tape
    said = panel(shown(other, 8, 120, 40, ways=ways))
    wrong = [sum(one.wrong is not None for one in each.moments) for each in (tape, other)]
    assert said["FIRST → NOW"] == "30 scans"
    assert said["Wrong"] == f"{wrong[0]} → {wrong[1]}"
    assert said["Off by"] == " → ".join(f"{each.averages[-1]:.0f} m" for each in (tape, other))
    assert {"Given a place", "In doubt"} <= said.keys()
    # Of the first there is nothing to set it against.
    assert panel(shown(tape, 8, 120, 40, ways=Ways()))["Wrong"] == str(wrong[0])
    assert "Wrong" not in panel(shown(tape, 8, 120, 40, gps=False, ways=Ways()))


def test_the_settings_say_what_they_are_as_options(tape, log):
    under = "".join(shown(tape, 8, ways=Ways()))
    assert "As options: none, it is all as by default" in under and "Esc closes" in under
    chosen = Ways(None, False, "path", True, False, "matches")
    lines = "".join(shown(tape, 8, 160, 40, ways=chosen, chosen=2))
    assert "Enter works it out again" in lines and "< matches >" in lines
    every = (
        "--travel auto --no-walking-pace --along matches --match signal --weigh alike "
        "--sequence path"
    )
    assert f"As options: {every}" in lines
    # How fast at the most is not chosen here, and stays as it was given.
    slow = worked_out(rerun_of(log, travel=replace(TRAVELS["bicycle"], max_speed_ms=6.0)))
    seen = pressing(slow, ",")
    assert tui.as_options(slow, seen.ways) == "--travel bicycle --max-speed 6"
    assert press("right", seen, slow, 0.0) and seen.ways.travel.max_speed_ms == 6.0
    assert tui.as_options(slow, seen.ways) == "--travel car --max-speed 6"
    # In the smallest there is, all that can be chosen and what came of it.
    small = "".join(shown(tape, 8, *LEAST, ways=Ways()))
    assert all(one.name in small for one in tui.settings_of(tape))
    assert "Wrong" in small and "Off by" in small


def test_a_map_with_no_coordinates_cannot_tell_how_fast_it_was(log):
    bare = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in known()]
    tape = worked_out(rerun_of(log, fingerprints=bare))
    seen = pressing(tape, ",", "left", "enter")
    assert tui._another_way(tape, seen) is tape and seen.wanted is None
    assert seen.said.startswith("It cannot be worked out like that: the map has no coordinates")


# The walk as a run that was followed has it in its log, which went about its answers in
# another way from its eighth scan on.
BY_MATCHES = Ways(along="matches", by_rarity=False)
WENT_BY = {1: Ways(), 8: BY_MATCHES}


@pytest.fixture
def kept(tmp_path):
    return lived(tmp_path, WENT_BY, map(cycle_of, range(1, len(WENT) + 1)), known())


def test_what_the_run_said_is_there_to_be_chosen_where_its_log_has_it(kept, track):
    tape = worked_out(rerun_of(kept, track))
    seen, wide = View(3, gps=True), {"width": 160, "height": 40}

    def pressed(*keys):
        for key in keys:
            assert press(key, seen, tape, 0.0)
        return canvas_of(tape, seen.index + 1, **wide, ways=seen.ways, chosen=seen.chosen).text()

    lines = pressed(",")
    assert "/  FIELD REPLAY" in lines[1] and "< worked out >" in panel(lines)["> Answers"]
    lines = pressed("right")
    assert seen.ways == AsRecorded() and panel(lines)["> Answers"] == "< as recorded >"
    assert "As options: --as-recorded" in "".join(lines)
    assert "Enter shows what the run said" in "".join(lines)
    # With how the run went about it at the scan that is looked at, and since when.
    ways = panel(lines)
    assert (ways["Along"], ways["Weigh"], ways["Like this from scan"]) == ("levels", "rarity", "1")
    ways = panel(pressed("l", "l", "l", "l"))
    assert seen.index == 7 and seen.ways == AsRecorded()
    assert (ways["Along"], ways["Weigh"], ways["Like this from scan"]) == ("matches", "alike", "8")
    # It is another of the ways to go through it, and set against the first as any other.
    pressed("enter")
    other = tui._another_way(tape, seen)
    assert seen.index == 0 and seen.goal == 7
    finish(other)
    seen.settle(other)
    assert other.ways == AsRecorded() and tape.again(AsRecorded()) is other and seen.index == 7
    said = panel(shown(other, 8, 160, 40, ways=AsRecorded()))
    doubts = [
        sum(state_of(one).word in ("uncertain", "held") for one in each.moments)
        for each in (tape, other)
    ]
    assert said["In doubt"] == f"{doubts[0]} → {doubts[1]}"
    assert as_seen(other.moments) != as_seen(tape.moments)
    lines = shown(other, 8, 160, 40)
    assert "/  AS RECORDED" in lines[1]
    went = "From this scan on the run went about it with --along matches --weigh alike"
    assert went in "".join(lines[-6:])
    for cycle in (1, 7, 9):
        assert "From this scan on" not in "".join(shown(other, cycle, 160, 40))
    # Each scan is asked of the run that answered at it.
    assert [other.run_of(at_).weigh is False for at_ in (6, 7)] == [False, True]


def test_from_what_the_run_said_any_other_way_is_one_to_work_it_out_in(kept):
    tape = worked_out(rerun_of(kept, as_recorded=True))
    # By how it went about it at the scan that is looked at, but for what is changed.
    assert pressing(tape, ",", "right").ways == Ways()
    assert pressing(tape, ",", "left", index=9).ways == BY_MATCHES
    seen = pressing(tape, ",", "down", "right", index=9)
    assert seen.ways == replace(BY_MATCHES, travel=TRAVELS["bicycle"])
    lines = shown(tape, 10, 160, 40, ways=seen.ways, chosen=1)
    assert panel(lines)["Answers"] == "worked out" and "Like this from scan" not in panel(lines)
    assert "Enter works it out again" in "".join(lines)
    assert pressing(tape, ",", "right", "right", index=9).ways == AsRecorded()
    # And as it is there is nothing to do.
    assert "Esc closes" in "".join(shown(tape, 10, ways=AsRecorded()))
    assert pressing(tape, ",", "enter").wanted is None


def test_a_walk_has_nothing_that_a_run_said_to_choose(tape, alone):
    for one in (tape, alone):
        assert [each.name for each in tui.settings_of(one)][:2] == ["Travel", "Walking pace"]
        assert tape.rerun.unrecorded is not None


def test_how_fast_at_the_most_is_as_the_log_has_it(tmp_path):
    slow = replace(TRAVELS["bicycle"], max_speed_ms=6.0)
    log = lived(tmp_path, {1: Ways(slow), 8: Ways()}, map(cycle_of, range(1, 31)), known())
    tape = worked_out(rerun_of(log, as_recorded=True))
    lines = shown(tape, 2, 160, 40, ways=AsRecorded())
    assert panel(lines)["Travel"] == "bicycle"
    seen = pressing(tape, ",", "down", "right")
    assert seen.ways == Ways(replace(TRAVELS["car"], max_speed_ms=6.0))
    assert tui.as_options(tape, seen.ways) == "--travel car --max-speed 6"
    assert panel(shown(tape, 2, 160, 40, ways=seen.ways))["Travel"] == "car"
    # Where it had none of its own there is none to keep to, however it was opened.
    opened = worked_out(rerun_of(log, travel=replace(TRAVELS["car"], max_speed_ms=4.0)))
    for one in (tape, opened):
        keys = (",", "down", "right") if one is tape else (",", "right", "down", "right")
        assert pressing(one, *keys, index=9).ways == Ways(TRAVELS["bicycle"])
        assert pressing(one, *keys).ways == Ways(replace(TRAVELS["car"], max_speed_ms=6.0))
    # The one it was opened with is kept to over a way of going that has none.
    seen = pressing(opened, ",", "down", "right", "right")
    assert seen.ways == Ways(replace(ON_FOOT, max_speed_ms=4.0))


def test_how_far_off_it_was_is_there_with_one_more_thing_to_choose(kept, track):
    tape = worked_out(rerun_of(kept, track, as_recorded=True))
    for ways in (AsRecorded(), Ways()):
        assert "Off by" in "".join(shown(tape, 8, *LEAST, ways=ways))


def test_what_the_log_does_not_have_is_not_what_the_run_did(kept, track):
    changed_in(kept, 9, lambda said: None)
    changed_in(
        kept, 10, lambda said: {**said, "shown": {**said["shown"], "fraction": 0.3, "score": 0.5}}
    )
    changed_in(kept, 12, lambda said: {**said, "shown": {**said["shown"], "score": 0.5}})
    tape = worked_out(rerun_of(kept, track, as_recorded=True))
    lines = shown(tape, 9, 120, 40)
    assert "● NOT IN THE LOG" in "".join(lines) and "Nobody knows what it said" in "".join(lines)
    assert "The log has no answer for this scan" in "".join(lines[-6:])
    readings = panel(lines)
    for one in ("Match", "Mean of 15 s", "Walks that agree", "2 in 3 within", "Going on foot"):
        assert readings[one] == "—"
    assert readings["BY THE GPS"] == "no saying" and readings["Networks it knows"] == "4 of 4"
    # It is one of the things to go and look at, with a GPS or with none.
    assert tape.next_trouble(7, True) == tape.next_trouble(7, False) == 8
    assert state_of(tape.moments[8]) == tui.UNSAID and tui.trouble(tape.moments[8], True)
    # Where it is worked out again as another answer, what is beside it is not of this one.
    lines = shown(tape, 10, 120, 40)
    readings = panel(lines)
    assert re.search(r"A → B .* 30%", "".join(lines)) and readings["Match"] == "100%"
    for one in ("Mean of 15 s", "Walks that agree", "RSSI cosine", "Going on foot"):
        assert readings[one] == "—"
    said = " ".join("".join(lines[-6:]).split())
    assert "Worked out again it comes out otherwise: " in said and "with a match of" in said
    assert re.search(r"Settled by +—", "".join(shown(tape, 10, 120, 40, other=True)))
    # One that was held is, without what comes of working it out.
    assert state_of(tape.moments[11]) == tui.HELD and tape.moments[11].why is None
    readings = panel(shown(tape, 8, 120, 40))
    assert readings["Walks that agree"] == "1" and "%" in readings["Mean of 15 s"]


def test_what_was_done_to_the_map_is_under_it(kept, track):
    later = fingerprints(blocks=2, outing="2026-09-09T10:00:00-03:00/later", days=-4)
    mine = fingerprints(blocks=2, outing="2026-09-05T17:00:00-03:00/o1", days=0)
    for more, says in (
        ([], "The map has changed since"),
        (mine, "This walk left out"),
        (later, "Later walks left out"),
        ([*later, *mine], "This walk and later left out"),
    ):
        rerun = rerun_of(kept, None, [*known(), *more], as_recorded=True, sealed="ab" * 32)
        lines = "".join(shown(Recorded(rerun, "paseo.jsonl").again(rerun.ways), 1))
        assert says in lines
        # Worked out by default it is on the map there is, and nothing is said of that.
        now = rerun_of(kept, None, [*known(), *more], sealed="ab" * 32)
        lines = "".join(shown(Recorded(now, "paseo.jsonl").again(now.ways), 1))
        assert ("This walk left out" in lines) == (mine[0] in more)
        assert "Later" not in lines and "changed since" not in lines


def test_the_map_is_the_one_it_was_opened_on_whatever_was_looked_at_before(kept):
    later = fingerprints(blocks=2, outing="2026-09-09T10:00:00-03:00/later", days=-4)
    whole = [*known(), *later]
    by_car = Ways(TRAVELS["car"])
    for as_recorded, there in ((False, len(whole)), (True, len(known()))):
        tape = worked_out(rerun_of(kept, None, whole, as_recorded=as_recorded))
        said = tape.again(AsRecorded())
        assert len(said.run.fingerprints) == len(known()) and said.rerun.since
        # What the run said is on the map there was. What is worked out from there is not.
        other = said.again(by_car)
        assert len(other.run.fingerprints) == there and bool(other.rerun.since) == as_recorded
        assert other is tape.again(by_car)


def test_a_map_from_after_the_run_has_none_to_show_what_it_said_on(tmp_path):
    later = fingerprints(outing="2026-09-09T10:00:00-03:00/later", days=-4)
    log = lived(tmp_path, {1: Ways()}, known=later)
    tape = worked_out(rerun_of(log, None, later))
    seen = pressing(tape, ",", "right", "enter")
    assert tui._another_way(tape, seen) is tape and seen.wanted is None
    assert seen.said.startswith("It cannot be shown as recorded: all that the map has was walked")


def test_how_a_run_scans_is_chosen_while_it_goes_on(going):
    asked = []

    def change(to):
        asked.append(to)
        return "It is so."

    live = going(62.0, scanning=Scanning(interval=4.0), change=change)
    view = View(playing=True, gps=True)

    def pressed(*keys):
        for key in keys:
            assert press(key, view, live, 62.0)
        return "".join(looking(live, view).text())

    text = pressed(",")
    assert view.ways == Underway(interval=4.0) and view.playing
    assert ", settings" in looking(live, view, width=160).text()[-1]
    assert "HOW IT SCANS" in text and "As options: --interval 4" in text
    assert "< busy >" in text and "WHAT COMES OF IT" in text and "A scan every" in text
    # Nothing is asked for until Enter, and then all of it at once.
    text = pressed("right", "down", "right", "down", "right")
    assert view.ways == Underway("all", 5.0, False) and not asked
    assert "As options: --sweep all --interval 5 --voice none" in text
    assert "Enter has it scan like that" in text
    text = pressed("enter")
    assert asked == [Scanning("all", 5.0, False)] and "It is so." in text
    assert live.ways.scanning == asked[0] and "Enter has it" not in text and view.wanted is None
    # It is all there is to choose of this one, with nothing to say where the rest is.
    assert live.groups == (tui.SCANS,) and "HOW IT IS WORKED OUT" not in text and "↓" not in text
    # In the smallest there is, all of it is there.
    small = "".join(looking(live, view, width=LEAST[0], height=LEAST[1]).text())
    for one in ("Sweep", "Interval, seconds", "Voice", "Channels swept", "A scan every"):
        assert one in small
    # As it is already there is nothing to ask for, and what was not asked for is left.
    pressed("enter", "left", "escape")
    assert len(asked) == 1 and view.ways is None and live.ways.scanning == asked[0]
    # With no voice there is none to put on.
    mute = going(62.0, scanning=Scanning(voice=False), change=change)
    (voice,) = [one for one in tui.settings_of(mute) if one.name == "Voice"]
    assert voice.values == [("none", False)]
    assert tui.as_options(mute, mute.ways) == "--voice none"


def followed(going, ways=None, refused="", now=62.0, takes=lambda: None, **scanning):
    """A run that is going on, of which how it scans and how it is worked out can be chosen, and
    what was asked of it. What it is had to go by is gone by, unless that is `refused`, and
    `takes` is called while it is seen to."""
    asked = []

    def change(to):
        asked.append(to)
        return "It scans so."

    def go_by(to):
        asked.append(to)
        takes()
        if refused:
            raise RunCheckError(refused)
        return LiveRun(known(), by_rarity=to.by_rarity)

    ways = Ways() if ways is None else ways
    live = going(now, scanning=Scanning(**scanning), change=change, ways=ways, go_by=go_by)
    return live, asked


def pressed_at(live, view, *keys, **size):
    """What is on the screen once somebody has pressed some keys, a line each."""
    for key in keys:
        assert press(key, view, live, live.now)
    return looking(live, view, **size).text()


TO_TRAVEL = (",", "down", "down", "down")


def test_how_a_run_is_worked_out_is_chosen_while_it_goes_on(going):
    live, asked = followed(going)
    first, view = live.run, View(playing=True, gps=True)
    lines = pressed_at(live, view, ",")
    assert view.ways == Underway() == live.ways and live.groups == (tui.SCANS, tui.WORKED_OUT)
    assert [one.name for one in tui.settings_of(live)] == [
        "Sweep",
        "Interval, seconds",
        "Voice",
        "Travel",
        "Max speed, m/s",
        "Walking pace",
        "Along",
        "Weigh",
        "Sequence",
    ]
    said = panel(lines)
    assert said["> Sweep"] == "< busy >" and said["HOW IT IS WORKED OUT"] == "↓"
    assert (said["Travel"], said["Max speed, m/s"], said["Sequence"]) == ("foot", "2.5", "tie")
    assert "As options: none, it is all as by default" in "".join(lines)
    # Another way of going has its own most, which is chosen from there.
    said = panel(pressed_at(live, view, "down", "down", "down", "right"))
    assert view.ways == Underway(travel="bicycle") and said["> Travel"] == "< bicycle >"
    assert said["Max speed, m/s"] == "8" and said["HOW IT SCANS"] == "↑"
    lines = pressed_at(live, view, "down", "right")
    assert view.ways == Underway(travel="bicycle", most=12.0) and not asked
    assert panel(lines)["> Max speed, m/s"] == "< 12 >"
    assert "As options: --travel bicycle --max-speed 12" in "".join(lines)
    assert "Enter works it out like that" in "".join(lines)
    # Enter has another run take over, and the scans from the next one on are asked of it.
    lines = pressed_at(live, view, "enter")
    assert asked == [Ways(replace(TRAVELS["bicycle"], max_speed_ms=12.0))]
    assert "It is worked out like that from the next scan on." in "".join(lines)
    assert live.ways == view.ways and "Enter" not in "".join(lines)
    assert live.run is not first and live.since == live.total == 7
    assert [live.run_of(at) for at in (0, 6, 7, 20)] == [first, first, live.run, live.run]
    assert panel(lines)["Like this from scan"] == "8"
    # As it is, there is nothing to ask for.
    pressed_at(live, view, "enter", "left", "right", "enter")
    assert len(asked) == 1


def test_what_was_worked_out_before_a_change_is_asked_of_the_run_that_did(going):
    live, _ = followed(going)
    first, view = live.run, View(playing=True, gps=True)
    # Networks that weigh alike, from the scan after this one.
    pressed_at(live, view, *TO_TRAVEL, "down", "down", "down", "down", "right", "enter")
    assert view.ways == Underway(by_rarity=False) and live.run.weigh is False
    last = live.moments[-1]
    look = InView(last.look.networks, last.look.swept)
    live.add(replace(last, look=look), 70.0)
    assert live.run_of(7) is live.run is not first
    assert live.alike(6) == dict(tui.Tape.alike(going(62.0), 6))
    by_the_other = {}
    for one, score in zip(known(), live.run.alike(look), strict=True):
        where = one.place.key, tui.tenth(one.place.fraction)
        by_the_other[where] = max(by_the_other.get(where, 0.0), score)
    assert live.alike(7) == by_the_other != live.alike(6)
    # And so is what tells one block from another.
    before, after = live.apart(6), live.apart(7)
    assert before == going(62.0).apart(6) != after
    named = last.shown.alternative or last.shown.alone
    other = None if named is None else named.key
    assert after.says == live.run.tell_apart(look, last.shown.place.key, other).says


def test_how_fast_at_the_most_is_chosen_where_there_is_a_most(going):
    live, asked = followed(going, Ways(replace(TRAVELS["foot"], max_speed_ms=3.3)))
    view = View(playing=True, gps=True)
    lines = pressed_at(live, view, *TO_TRAVEL, "down")
    # What it was given is among what there is to choose, and is said as an option.
    assert live.fastest == 3.3 and view.ways == Underway(most=3.3)
    assert panel(lines)["> Max speed, m/s"] == "< 3.3 >"
    assert "As options: --max-speed 3.3" in "".join(lines)
    (most,) = [one for one in tui.settings_of(live) if one.field == "most"]
    assert " ".join(word for word, _ in most.values) == "1.5 2.5 3.3 4 6 8 12 17 25"
    # Its own is no option, and is where it is from another way of going.
    lines = pressed_at(live, view, "left")
    assert view.ways == Underway() and "As options: none" in "".join(lines)
    pressed_at(live, view, "right", "right")
    assert view.ways == Underway(most=4.0)
    pressed_at(live, view, "up", "right", "right")
    assert view.ways == Underway(travel="car") and view.ways.at_most == 17.0
    # A run that works out how somebody goes has none to choose, and says so.
    lines = pressed_at(live, view, "right", "down", "right")
    assert view.ways == Underway(travel=AUTO) and panel(lines)["> Max speed, m/s"] == "—"
    assert "It works out how you go, and how fast at the most with that." in "".join(lines)
    assert tui.as_options(live, view.ways) == "--travel auto"
    # Nor does one that keeps to no pace, whatever most it had.
    pressed_at(live, view, "up", "right", "down", "right", "right", "right")
    assert view.ways == Underway(most=6.0)
    lines = pressed_at(live, view, "down", "right", "up", "left")
    assert view.ways == Underway(paced=False) and panel(lines)["> Max speed, m/s"] == "—"
    assert "It keeps to no pace, so there is no speed to keep it under." in "".join(lines)
    assert tui.as_options(live, view.ways) == "--no-walking-pace"
    pressed_at(live, view, "enter")
    assert asked == [Ways(paced=False)] and live.ways == Underway(paced=False)


def test_what_is_chosen_of_a_run_that_goes_on_is_how_it_scans_and_its_ways():
    scanning, slow = Scanning("all", 3.0, False), replace(TRAVELS["bicycle"], max_speed_ms=6.0)
    for ways in (
        Ways(),
        Ways(None),
        Ways(slow),
        Ways(TRAVELS["car"], False, "path", True, False, "matches"),
    ):
        chosen = Underway.of(scanning, ways)
        assert (chosen.scanning, chosen.ways) == (scanning, ways)
    assert Underway.of(scanning, Ways(slow)) == Underway("all", 3.0, False, "bicycle", 6.0)
    # A most that there is no pace to keep under is none.
    assert Underway.of(scanning, Ways(slow, paced=False)).ways == Ways(TRAVELS["bicycle"], False)
    fast = Underway(travel="bicycle", most=6.0)
    assert (fast.at_most, Underway().at_most, Underway(travel="car").at_most) == (6.0, 2.5, 17.0)
    assert fast.having("along", "matches") == Underway(travel="bicycle", most=6.0, along="matches")
    assert fast.having("travel", "car") == Underway(travel="car")
    assert fast.having("most", 8.0) == Underway(travel="bicycle")
    for field, value in (("travel", AUTO), ("paced", False)):
        without = fast.having(field, value)
        assert without.most is None and without.at_most is None


def test_whether_it_matches_by_the_signal_is_as_the_run_began(going):
    live, asked = followed(going, Ways(by_signal=True, sequence="path"))
    view = View(playing=True, gps=True)
    lines = pressed_at(live, view, *TO_TRAVEL)
    assert "Match" not in [one.name for one in tui.settings_of(live)]
    assert "As options: --sequence path --match signal" in "".join(lines)
    pressed_at(live, view, "down", "down", "down", "right", "enter")
    assert asked == [Ways(by_signal=True, sequence="path", along="matches")]
    assert live.ways.by_signal


def test_a_run_that_cannot_be_worked_out_some_way_says_why_and_goes_on_as_it_was(going):
    why = "the map has no coordinates to tell how fast you go by"
    live, asked = followed(going, refused=why)
    first, view = live.run, View(playing=True, gps=True)
    lines = pressed_at(live, view, *TO_TRAVEL, "left", "enter")
    assert asked == [Ways(None)] and f"It cannot be worked out like that: {why}." in "".join(lines)
    assert live.ways == Underway() and live.run is first and live.since == 0
    # What was chosen is still there, to choose again. How it scans is asked for all the same.
    assert view.ways == Underway(travel=AUTO) and "Enter works it out" in "".join(lines)
    lines = pressed_at(live, view, "up", "up", "up", "right")
    assert "Enter has it go on like that" in "".join(lines)
    lines = pressed_at(live, view, "enter")
    assert asked == [Ways(None), Ways(None), Scanning("all")]
    assert view.said == f"It cannot be worked out like that: {why}. It scans so."
    assert live.ways == Underway("all") and "Enter works it out like that" in "".join(lines)


def test_how_it_scans_and_how_it_is_worked_out_are_asked_for_together(going):
    live, asked = followed(going, interval=4.0)
    view = View(playing=True, gps=True)
    lines = pressed_at(live, view, ",", "right")
    assert "Enter has it scan like that" in "".join(lines)
    lines = pressed_at(live, view, "up", "right", "up", "right")
    assert view.ways == Underway("all", 4.0, True, sequence="path", by_rarity=False)
    assert "Enter has it go on like that" in "".join(lines)
    assert "As options: --sweep all --interval 4 --weigh alike --sequence path" in "".join(lines)
    lines = pressed_at(live, view, "enter")
    assert asked == [Ways(sequence="path", by_rarity=False), Scanning("all", 4.0)]
    said = "It is worked out like that from the next scan on. It scans so."
    assert said in "".join(lines) and live.ways == view.ways


def test_where_there_is_no_room_for_both_what_is_being_chosen_stays(going):
    live, _ = followed(going)
    scans = {"> Sweep", "Interval, seconds", "Voice"}
    works = {"Travel", "Max speed, m/s", "Walking pace", "Along", "Weigh", "Sequence"}
    comes_of_scanning = {"Channels swept", "A scan every"}
    comes_of_working = {"Like this from scan", "Match", "2 in 3 within", "Going on foot"}

    def said(view, *keys, width=LEAST[0], height=LEAST[1]):
        lines = pressed_at(live, view, *keys, width=width, height=height)
        return panel(lines).keys(), "".join(lines)

    # In the smallest there is, the one that is not being chosen is left with its title.
    view = View(playing=True, gps=True)
    rows, text = said(view, ",")
    assert scans | comes_of_scanning <= rows and not works & rows
    assert "HOW IT IS WORKED OUT" in text and "← → change it, Esc closes" in text
    rows, text = said(view, "down", "down", "down")
    assert works - {"Travel"} | {"> Travel"} <= rows and "HOW IT SCANS" in text
    assert not (scans | {"Sweep"} | comes_of_scanning | comes_of_working) & rows
    # With a little more, what comes of what is being chosen is there before the other.
    rows, _ = said(view, width=100, height=30)
    assert works - {"Travel"} | comes_of_working <= rows and not {"Sweep", "Voice"} & rows
    rows, _ = said(view, "up", "up", "up", width=80, height=24)
    assert scans | works | comes_of_scanning <= rows
    # And with room for it, all of it.
    rows, _ = said(view, "down", "down", "down", width=120, height=36)
    assert {"Sweep", "Interval, seconds", "Voice", "> Travel"} | comes_of_working <= rows


def test_a_way_of_going_the_command_has_no_word_for_is_not_chosen_here(going):
    scooter = replace(TRAVELS["bicycle"], said="by scooter")
    live, _ = followed(going, Ways(scooter))
    assert live.groups == (tui.SCANS,) and live.ways == Underway()
    assert [one.name for one in tui.settings_of(live)] == ["Sweep", "Interval, seconds", "Voice"]
    # And one of which only how it is worked out is chosen has only that.
    alone = going(62.0, ways=Ways(None), go_by=lambda to: LiveRun(known()))
    assert alone.groups == (tui.WORKED_OUT,) and alone.ways == Underway(travel=AUTO)
    view = View(playing=True, gps=True)
    lines = pressed_at(alone, view, ",", "right", "enter")
    assert alone.ways == Underway() and "HOW IT SCANS" not in "".join(lines)
    assert "It is worked out like that from the next scan on." in "".join(lines)


def test_a_run_that_cannot_change_how_it_scans_has_no_settings(going):
    live, seen = going(62.0), View(playing=True, gps=True)
    assert press(",", seen, live, 62.0) and seen.ways is None
    assert "before it starts" in seen.said and seen.playing
    assert ", settings" not in "".join(looking(live, seen).text())


def test_i_says_how_often_there_is_a_scan(tape):
    # Ten seconds apart, and it has a line in the smallest there is.
    for size in ((120, 40), (80, 24), LEAST):
        for how in ({}, {"gps": False}):
            lines = shown(tape, 8, *size, rate=True, **how)
            assert "10.0 s" in next(line for line in lines if "A scan every" in line)
            assert "A scan every" not in "".join(shown(tape, 8, *size, **how))
    # Of the first there is nothing to say, nor of a radio that was blocked, and the next one
    # that scans comes after all of the time that it was.
    said = {at: panel(shown(tape, at, 120, 40, rate=True))["A scan every"] for at in (1, 13, 15)}
    assert said == {1: "—", 13: "—", 15: "30.0 s > 10.0 s"}
    canvas = canvas_of(tape, 15, 120, 40, rate=True)
    line = next(y for y, one in enumerate(canvas.text()) if "A scan every" in one)
    assert canvas.rows[line][canvas.text()[line].index("30.0 s")][1] == AMBER


def test_how_often_is_of_the_last_seconds_and_not_of_the_whole_run(tape):
    # A second apart up to the tenth, and four from there.
    tape.at[:12] = [*range(10), 13, 17]
    assert tape.every(9) == (1.0, 1.0)
    assert tape.every(11) == pytest.approx(((4 + 4 + 7) / 9, (15 / 9 + 1) / 2))
    # Two in each second of a log that has whole ones, and the second of them is a scan too.
    tape.at[:12] = [at // 2 for at in range(12)]
    assert tape.every(11) == pytest.approx((5 / 11, 5 / 11))
    assert tape.every(10) == (0.5, 0.5) and tape.every(1) is None
    # A clock that is set back says nothing of the scan it was set back at.
    tape.at[11] = 2
    assert tape.every(11) is None


def test_i_goes_to_the_readings_from_whatever_is_in_their_place(tape):
    assert pressing(tape, "i").rate and not pressing(tape, "i", "i").rate
    for key in ("f", "tab", "o", "r"):
        for keys in ((key, "i"), ("i", key, "i")):
            seen = pressing(tape, *keys)
            assert seen.rate and not (seen.full or seen.table or seen.other or seen.radio)
    assert "i interval" in shown(tape, 8, 200)[-1]


def test_b_takes_the_bars_off_the_line_of_the_run_and_puts_them_back(tape):
    assert not pressing(tape, "b").bars and pressing(tape, "b", "b").bars
    for size, lines_of_bars in (((120, 44), 3), ((120, 36), 2), ((100, 30), 1)):
        with_them, without = (shown(tape, 8, *size, bars=one) for one in (True, False))
        assert "50 m" in with_them[at_state(with_them) + 1]
        # The line is the one there was, from one side to the other, and the map has their place.
        line = without[at_state(without) + 1]
        assert line[2] != " " and line.count("●") == 1 and "50 m" not in "".join(without)
        assert at_state(without) == at_state(with_them) + lines_of_bars
    # Where there is no room for them the key is not said, and changes nothing.
    assert "b bars" in shown(tape, 8, 200, 28)[-1] and "b bars" not in shown(tape, 8, 200, 27)[-1]
    assert shown(tape, 8, 80, 24) == shown(tape, 8, 80, 24, bars=False)
    # From the map alone it is the bars that are asked for.
    for keys in (("f", "b"), ("b", "f", "b")):
        seen = pressing(tape, *keys)
        assert seen.bars and not seen.full


# --- all of it --------------------------------------------------------------------


def test_the_help_says_the_keys_and_the_marks(tape, alone):
    said = "\n".join(shown(tape, 8, help=True))
    for one in ("THE KEYS, AND THE MARKS", "Play, or stop", "With the GPS, or without it"):
        assert one in said
    assert "Nearer, or farther: twice, four times, and back" in said
    assert "What this scan by itself is like, or the trails" in said
    assert "Where it had you, grey once lost" in said
    assert "Street names, APs, the other block and why, the radio" in said and "│ q  " in said
    # With no scan flagged there is no key to go to one. With one, the least there is loses the
    # key to leave, which is on the line under it.
    for flags, lost in ((set(), "m M"), ({3}, "q")):
        tape.flags = flags
        least = canvas_of(tape, 8, *LEAST, help=True).text()
        assert [key for key, does in HELP if f"│ {key}  " not in "\n".join(least)] == [lost]
    assert "grey once lost " in "\n".join(least) and "q quit" in least[-1]
    assert "Where the GPS was. It has no part in the answers" in said
    assert "Wrong by the GPS, as the report counts it" in said
    without = "\n".join(shown(alone, 8, help=True))
    assert "THE KEYS" in without and "GPS" not in without


def test_a_terminal_too_small_for_a_map_says_what_it_can(tape):
    lines = [line.rstrip() for line in shown(tape, 12, width=60, height=12)]
    assert lines[:5] == [
        "17:01:50  held",
        'at the corner of "Real y 02"',
        "20 m from the GPS",
        "‖ PAUSED 1\N{MULTIPLICATION SIGN}  scan 12 of 30",
        "The map takes 66 by 20. q leaves",
    ]
    lines = [line.rstrip() for line in shown(tape, 13, width=200, height=19)]
    assert lines[:4] == [
        "17:02:00  radio blocked",
        "",
        "",
        "‖ PAUSED 1\N{MULTIPLICATION SIGN}  scan 13 of 30",
    ]
    assert shown(tape, 12, width=3, height=1) == ["17…"]


def test_it_is_drawn_in_whatever_there_is(tape):
    for width, height in (LEAST, (67, 21), (80, 24), (120, 27), (120, 28), (133, 34), (250, 70)):
        for cycle in (1, 5, 12, 13, 26):
            for how in (
                {},
                {"zoom": 4},
                {"zoom": 0.25},
                {"matches": True},
                {"matches": True, "zoom": 4},
                {"table": True},
                {"help": True},
                {"full": True},
                {"full": True, "zoom": 4, "matches": True},
            ):
                lines, keys = shown(tape, cycle, width, height, **how), -1 - (height >= 34)
                assert len(lines) == height and {len(line) for line in lines} == {width}
                assert "Space" in lines[keys] and lines[keys].rstrip().endswith("q quit")
                assert how == {"help": True} or "scan" in state_line(lines)


def test_a_scan_with_no_fit_never_has_that_of_the_one_before(tape, log):
    for cycle in (1, 12, 13, 30):
        assert panel(shown(tape, cycle, 120, 36))["RSSI cosine"] == "—"
    legacy = worked_out(rerun_of(log, along="matches"))
    lines = shown(legacy, 8, 120, 36)
    assert panel(lines)["RSSI cosine"] == "—" and "GPS" not in "".join(lines)


def test_a_jump_accepts_a_scan_number_or_cancel_and_can_wait_for_more(tape, begun):
    assert pressing(tape, "j", "1", "6", "\x7f", "2", "enter").index == 11
    assert pressing(tape, "J", "3", "0", "enter").index == 29
    assert pressing(tape, "j", "8", "escape") == View(gps=True)
    assert pressing(tape, "j", "0", "enter").said == "Enter a scan from 1 to 30."
    assert pressing(tape, "j", "3", "1", "enter").index == 0
    view = pressing(begun, "space", "j", "x", "1", "7")
    assert not view.playing and "Jump to scan  17" in draw(begun, None, view, 80, 24).text()[-1]
    assert press("enter", view, begun, 0.0) and view.goal == 16
    assert "on the way to scan 17" in state_line(draw(begun, None, view, 100, 30).text())
    finish(begun)
    view.settle(begun)
    assert view.goal is None and view.index == 16


def test_the_layout_fits_and_keeps_the_keys_at_different_sizes(tape):
    tape.title = "Árboles \x1b[2J" + "道" * 60
    tape.itself = True
    for width, height in (LEAST, (80, 24), (100, 30), (120, 36), (172, 52)):
        for options in ({}, {"matches": True}, {"table": True}, {"help": True}, {"gps": False}):
            canvas = canvas_of(tape, 8, width, height, **options)
            lines = canvas.text()
            assert len(lines) == height and all(len(row) == width for row in canvas.rows)
            assert "\x1b" not in "".join(lines)
            assert "Space" in lines[-1 - (height >= 34)]
            assert "quit" in lines[-1 - (height >= 34)]
            if options.get("help"):
                assert "Jump to a scan" in "".join(lines) and "the map alone" in "".join(lines)
            if options.get("table"):
                assert "SCANS" in "".join(lines) and "MATCH" in "".join(lines)
            if options.get("gps") is False:
                assert "reference only" not in "".join(lines)


def test_the_panel_keeps_the_time_of_a_delayed_gps_and_warns_when_live_scans_stop(going):
    def screen(live):
        view = View(live.total - 1, playing=True, gps=True)
        return draw(live, Plan(Blocks(known())), view, 120, 36).text()

    assert "WAITING" in screen(going(-1.0))[4]
    assert "Distance at 17:01:40" in "".join(screen(going(110.9)))
    assert "no position yet" in "".join(screen(going(62.0, reports=[])))
    live = going(62.0, late_s=lambda: 15.0)
    live.catch_up(75.3)
    lines = screen(live)
    assert "FIELD LIVE" in lines[1] and "STALE" in lines[4] and "No scan for 15 s" in lines[5]
    assert state_line(lines).startswith("  ▶ LIVE") and state_line(lines).endswith("scan 7  ")
    assert "speed" not in lines[34] and "Space hold" in lines[34]


def test_the_keys_that_matter_least_go_first_where_there_is_no_room(tape):
    sizes = (130, 120, 100, 80, 66)
    lines = {width: shown(tape, 8, width=width)[-1] for width in sizes}
    for key in ("Space play", "← → step", "n p mistakes", "Tab scans", "? help", "q quit"):
        assert all(key in line for line in lines.values())
    # The way to the map alone is the last of the others to go.
    others = {"j 8": 130, ", settings": 120, "- + speed": 120, "g GPS": 100, "f full map": 80}
    for key, least in others.items():
        assert {width for width in sizes if key in lines[width]} == {
            width for width in sizes if width >= least
        }
    assert "n p doubts" in shown(tape, 8, gps=False)[-1]
    # A scan with one figure more leaves the keys after it where they were.
    later = shown(tape, 12, width=130)[-1]
    assert "j 12" in later and later.index("Tab") == lines[130].index("Tab")


def test_the_heading_is_one_strip_down_to_its_line_and_the_map_has_a_ground_of_its_own(tape):
    for height, top in ((36, 3), (28, 2), (24, 1)):
        canvas = canvas_of(tape, 8, 120, height)
        assert [row[30][2] for row in canvas.rows[: top + 2]] == [
            *[tui.STRIP] * top,
            tui.PAPER,
            tui.GROUND,
        ]
        assert ("─" * 120 in canvas.text()[top - 1]) == (top > 1)
    # A table is not on the ground of a map.
    assert tui.GROUND not in {
        paper for row in canvas_of(tape, 8, 120, 36, table=True).rows for _, _, paper, _ in row
    }


def test_the_line_under_the_map_names_all_of_the_other_block_where_there_are_two_lines_for_it(tape):
    said = 'Uncertain: it could as easily be between "Otra y 00" and "Otra y 01", 82% of the way'
    lines = shown(tape, 5, 66, 28)
    assert " ".join(row.strip() for row in lines[-3:-1]) == said
    # In fewer lines than that there is one, over the line of the run.
    lines = shown(tape, 5, 66, 26)
    assert lines[-2].rstrip().endswith("…") and "PAUSED" in lines[-3]


def test_the_title_of_a_run_that_goes_on(desk, follow):
    title = "--tui-title", "Dolores, Uruguay"
    status, sent = desk([*follow.command, *follow.kept, *title, "--cycles", "2"])
    drawn = on_screen(sent)[1]
    assert status == 0 and " Dolores, Uruguay " in drawn and "live on" not in drawn


def test_a_title_and_jump_at_the_terminal(desk, command):
    status, sent = desk(
        [*command, "--tui-title", "Dolores, Uruguay"],
        (b" quit", b"j15\r"),
        (b"scan 15 of 30", b"f"),
        (b" panel", b"q"),
    )
    assert status == 0 and "Dolores, Uruguay" in sent and "scan 15 of 30" in sent


def test_a_tui_title_needs_the_terminal_view(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--tui-title", "Dolores"])
    assert "--tui-title: only meaningful together with --tui" in capsys.readouterr().err


# --- somebody at it ---------------------------------------------------------------


class Someone:
    """Somebody at a terminal: what they press and when, and what they get to see.

    Time only goes by while a key is waited for, and by `tick` every time it is asked.
    """

    ready = True

    def __init__(self, *presses, size=(100, 30), tick=0.0):
        self.presses = deque(presses)
        self.size, self.tick = size, tick
        self.now = 0.0
        self.seen, self.forgot = [], 0

    def clock(self):
        self.now += self.tick
        return self.now

    def show(self, canvas):
        assert isinstance(canvas, Canvas)
        self.seen.append((self.now, canvas.text()))

    def forget(self):
        self.forgot += 1

    def keys(self, wait_s, until=None):
        assert 0 <= wait_s <= 0.25
        when, *keys = self.presses[0]
        if self.now + wait_s < when:
            self.now += wait_s
            return []
        self.now = max(self.now, when)
        self.presses.popleft()
        for one in keys:
            if callable(one):
                one(self)
        return [one for one in keys if not callable(one)]


def looked_at(rerun, *presses, **how):
    someone, tape = Someone(*presses, **how), Recorded(rerun, "paseo.jsonl")
    plan = None if rerun.blocks is None else Plan(rerun.blocks)
    go_through_it(tape, plan, someone, someone.clock)
    assert not someone.presses
    return someone


def scan_shown(lines):
    return int(re.search(r"scan (\d+) of", state_line(lines))[1])


def test_somebody_goes_through_a_run(log, track):
    someone = looked_at(rerun_of(log, track), (0.5, "right", "right"), (1.0, "n"), (2.0, "q"))
    assert [scan_shown(lines) for _, lines in someone.seen] == [1, 3, 12]


def test_a_run_opens_at_the_scan_it_is_asked_to(log, track):
    # Which takes having worked out the ones before it, and it is on its way there until then.
    someone = Someone((9.0, "right"), (9.5, "q"), tick=0.02)
    rerun = rerun_of(log, track)
    go_through_it(Recorded(rerun, "paseo.jsonl"), Plan(rerun.blocks), someone, someone.clock, at=11)
    seen = [scan_shown(lines) for _, lines in someone.seen]
    assert seen == sorted(seen) and seen[0] < 12 and seen[-2:] == [12, 13]


def test_somebody_works_it_out_in_another_way_and_stays_at_the_scan(log, track):
    # Before the first way has been worked out to its end, which is seen to after the other.
    presses = (0.05, "j", "8", "enter"), (0.3, ",", "down", "down", "right", "enter")
    someone = looked_at(rerun_of(log, track), *presses, (30.0, "q"), tick=0.02)
    last = someone.seen[-1][1]
    assert scan_shown(last) == 8 and "worked out" not in state_line(last)
    assert "FIRST → NOW" in "".join(last) and "30 scans" in "".join(last)
    assert "As options: --along matches" in "".join(last)


def test_that_the_run_went_about_it_otherwise_is_the_first_thing_said(kept, track):
    says = (
        "The run itself went about it as by default, from scan 8 on with --along matches --weigh "
        "alike. For what it said, press , and have Answers as recorded"
    )

    def said(rerun, *presses):
        seen = looked_at(rerun, *presses, (9.0, "q")).seen
        return [says in " ".join("".join(lines[-4:]).split()) for _, lines in seen]

    # Until a key is pressed.
    assert said(rerun_of(kept, track), (1.0, "right")) == [True, False]
    # Not where it was asked for in some way, nor as the log has it.
    assert said(rerun_of(kept, track, along="matches")) == [False]
    assert said(rerun_of(kept, track, as_recorded=True)) == [False]


def test_nothing_is_drawn_again_until_there_is_something_to_see(log, track):
    # A key that does nothing, and a minute of nobody pressing any.
    someone = looked_at(rerun_of(log, track), (1.0, "x"), (60.0, "q"))
    assert len(someone.seen) == 1


def test_the_first_scan_is_seen_while_the_rest_are_worked_out(log, track):
    someone = looked_at(rerun_of(log, track), (0.0,), (9.0, "q"), tick=0.02)
    first, last = someone.seen[0][1], someone.seen[-1][1]
    assert "% worked out" in state_line(first) and "┈" in run_line(first)
    assert "worked out" not in state_line(last) and "┈" not in run_line(last)
    # What comes of it is drawn ten times a second at the most.
    assert 3 <= len(someone.seen) <= 12
    times = [when for when, _ in someone.seen[:-1]]
    assert min(two - one for one, two in pairwise(times)) >= 0.1


def test_played_each_scan_is_seen_when_it_is_due(log, track):
    someone = looked_at(rerun_of(log, track), (0.0, "space"), (4 * GAP_S + 0.1, "q"))
    assert [(round(when), scan_shown(lines)) for when, lines in someone.seen] == [
        (0, 1),
        (0, 1),
        *((step * GAP_S, step + 1) for step in range(1, 5)),
    ]


def test_a_terminal_of_another_size_is_drawn_again(log, track):
    def smaller(someone):
        someone.size = (80, 24)

    someone = looked_at(rerun_of(log, track), (0.0, smaller), (1.0, "q"))
    assert [(len(lines[0]), len(lines)) for _, lines in someone.seen] == [(100, 30), (80, 24)]


def test_ctrl_l_draws_all_of_it_again(log, track):
    someone = looked_at(rerun_of(log, track), (1.0, "\x0c"), (2.0, "q"))
    assert someone.forgot == 1 and len(someone.seen) == 2


def test_a_map_with_nothing_to_draw_opens_on_the_table(log):
    bare = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in known()]
    someone = looked_at(rerun_of(log, fingerprints=bare), (1.0, "q"))
    assert someone.seen[0][1][2].startswith("  SCANS ")


# --- the command ------------------------------------------------------------------


@pytest.fixture
def command(tmp_path, log, track):
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, known())
    return ["--locate", str(log), "--map", str(mapa), "--tui"]


@pytest.fixture
def desk(monkeypatch):
    """A terminal the command runs on, and somebody at it who types each key once they have
    seen something: two keys typed too soon after each other are read together, and what the
    first one brings is never drawn.

    What it was sent is read as it comes, or there would be nothing to wait for. And whoever
    is at it does not wait for ever: a test that never sees what it waits for fails, and does
    not hang the suite.
    """
    there, here = os.openpty()
    termios.tcsetwinsize(here, (30, 100))
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("NO_COLOR", "1")
    sent, typed, over = bytearray(), deque(), threading.Event()

    def reads():
        waited = 0
        while not over.is_set():
            waited += 1
            if select.select([there], [], [], 0.02)[0]:
                sent.extend(os.read(there, 65536))
            elif typed and typed[0][0] in sent:
                os.write(there, typed.popleft()[1])
                waited = 0
            elif waited > 1000:
                os.write(there, b"qq")
                waited = 0

    somebody = threading.Thread(target=reads, daemon=True)
    somebody.start()

    def run(command, *keys, reading=None):
        sent.clear()
        typed.extend(keys)
        # Only while it runs: what is printed by a test is for whoever runs the suite.
        with (
            open(reading or os.dup(here), encoding="utf-8") as stdin,
            open(os.dup(here), "w", encoding="utf-8") as stdout,
            monkeypatch.context() as standing_in,
        ):
            standing_in.setattr("sys.stdin", stdin)
            standing_in.setattr("sys.stdout", stdout)
            status = cli.main(command)
        # When this comes, so has all there was before it.
        os.write(here, b"<done>")
        for _ in range(1000):
            if sent.endswith(b"<done>") or over.wait(0.01):
                break
        # What the terminal had no room for of the last picture goes when the command does, on a
        # machine with a lot to do, and that can be from the middle of a character on.
        return status, bytes(sent).decode(errors="replace").removesuffix("<done>")

    run.here, run.sent = here, sent
    yield run
    over.set()
    somebody.join(5.0)
    for one in (there, here):
        os.close(one)


def test_the_command_goes_through_a_log_on_the_terminal(desk, command, log, track):
    before = termios.tcgetattr(desk.here)
    keys = (b" quit", b"n"), (b"x wrong block", b"\x1b[C"), (b"No card could scan", b"q")
    status, sent = desk([*command, "--gps", str(track)], *keys)
    assert status == 0
    told, _, rest = sent.partition("\x1b[?1049h")
    assert told.strip() == f"Reading {log} and {track}"
    assert "x wrong block" in rest and "No card could scan" in rest
    assert "scan 13 of 30" in rest
    assert rest.endswith("\x1b[?1049l") and termios.tcgetattr(desk.here) == before


def test_the_command_goes_through_what_the_run_said(desk, command, kept, capsys):
    command[1] = str(kept)
    keys = (b"From this scan on the run went about it with --along matches", b"q")
    status, sent = desk([*command, "--as-recorded", "--at", "8"], keys)
    assert status == 0 and "AS RECORDED" in sent and "FIELD REPLAY" not in sent
    # And from the other way of looking at it, by its settings.
    keys = (b"The run itself went about it as by default", b","), (b"worked out", b"\x1b[C")
    keys = *keys, (b"Enter shows what the run said", b"\r"), (b"AS RECORDED", b"q")
    status, sent = desk([*command, "--at", "8"], *keys)
    assert status == 0 and "FIRST" in sent.partition("AS RECORDED")[2]
    # What is said on the terminal is not said beside it.
    assert not capsys.readouterr().err
    status, sent = desk(
        [*command[:1], str(kept.with_name("escaneos.jsonl")), *command[2:], "--as-recorded"]
    )
    assert status == 1 and "error: the log does not have what a run said" in capsys.readouterr().err


def test_the_command_opens_at_the_scan_it_is_asked_to(desk, command, capsys):
    for at_scan in ("17", "17:02:41"):
        status, sent = desk([*command, "--at", at_scan], (b"scan 17 of 30", b"q"))
        assert status == 0 and "scan 17 of 30" in sent
    status, sent = desk([*command, "--at", "31"])
    assert status == 1 and "\x1b[?1049h" not in sent
    assert capsys.readouterr().err == "error: 31: the walk has scans 1 to 30\n"


def test_the_command_draws_the_streets_it_is_given(desk, command, tmp_path):
    streets = tmp_path / "calles.jsonl"
    write_streets(streets, StreetMap(streets=(Street("Sur", (spot(-50, 100), spot(1600, 100))),)))
    status, sent = desk([*command, "--streets", str(streets)], (b" quit", b"q"))
    assert status == 0 and "© OpenStreetMap contributors" in sent


RIVER_IN = {"truecolor": "48;2;13;43;69m", "": "48;5;17m"}


@pytest.mark.parametrize("terminal", RIVER_IN)
def test_the_command_draws_the_river_in_the_colours_the_terminal_has(
    desk, command, tmp_path, monkeypatch, terminal
):
    streets = tmp_path / "calles.jsonl"
    write_streets(streets, RIVERSIDE)
    monkeypatch.setenv("NO_COLOR", "")
    monkeypatch.setenv("COLORTERM", terminal)
    status, sent = desk([*command, "--streets", str(streets)], (b"quit", b"q"))
    assert status == 0
    assert [one in sent for one in RIVER_IN.values()] == [one == terminal for one in RIVER_IN]


@pytest.mark.parametrize(("terminal", "reading"), [("dumb", None), ("xterm", os.devnull)])
def test_there_has_to_be_a_terminal_to_draw_on(
    desk, command, monkeypatch, capsys, terminal, reading
):
    monkeypatch.setenv("TERM", terminal)
    status, sent = desk(command, reading=reading)
    assert status == 1 and not sent
    assert "error: --tui draws on the whole terminal, and there is none here" in (
        capsys.readouterr().err
    )


def test_the_run_goes_the_way_it_is_told_to(desk, command, track, monkeypatch, capsys):
    asked = []

    def stands_in(known, records, beside, **options):
        asked.append((beside is not None, options))
        raise RunCheckError("hasta acá")

    monkeypatch.setattr(cli, "Rerun", stands_in)
    ways = {"sequence": "tie", "by_signal": False, "by_rarity": True, "along": "levels"}
    ways |= {"travel": ON_FOOT, "paced": True, "as_recorded": False}
    ways["sealed"] = hashlib.sha256(Path(command[3]).read_bytes()).hexdigest()
    for flags, options in (
        ([], {}),
        (
            ["--max-speed", "7", "--along", "matches"],
            {"travel": replace(ON_FOOT, max_speed_ms=7.0), "along": "matches"},
        ),
        (["--no-walking-pace", "--weigh", "alike"], {"paced": False, "by_rarity": False}),
        (["--travel", "car"], {"travel": TRAVELS["car"]}),
        (["--travel", "auto"], {"travel": None}),
        (["--as-recorded"], {"as_recorded": True}),
    ):
        for beside in ([], ["--gps", str(track)]):
            assert desk([*command, *flags, *beside])[0] == 1
            assert asked.pop() == (bool(beside), {**ways, **options})
            # Against a GPS a relegated way is being measured, and that is what it is for.
            told = capsys.readouterr().err
            relegated = "--along" in flags or "--weigh" in flags
            assert ("note: " in told) == (relegated and not beside)


def test_what_cannot_be_read_is_said_and_nothing_is_drawn(desk, command, tmp_path, capsys):
    missing = str(tmp_path / "no-está.jsonl")
    status, sent = desk([*command, "--streets", missing])
    assert status == 1 and "\x1b[?1049h" not in sent
    assert f"error: {missing}: no such streets file." in capsys.readouterr().err
    status, sent = desk([*command[:3], missing, "--tui"])
    assert status == 1 and "\x1b[?1049h" not in sent and "no such map" in capsys.readouterr().err


def test_ctrl_c_leaves_whether_it_was_drawn_yet_or_not(desk, command, monkeypatch):
    def pressed(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("enodia.tui.go_through_it", pressed)
    status, sent = desk(command)
    assert status == 0 and sent.endswith("\x1b[?1049l")
    monkeypatch.setattr(cli, "Rerun", pressed)
    status, sent = desk(command)
    assert status == 130 and sent.endswith("Stopped.\r\n")


def test_it_takes_a_log_or_a_run_to_follow(capsys):
    for flags in (
        ["--locate", "--tui"],
        ["--reconcile", "a", "b", "--tui"],
        ["--tui", "--assistant"],
    ):
        with pytest.raises(SystemExit) as stopped:
            cli.main(flags)
        assert stopped.value.code == 2
        said = "--tui: only meaningful together with --locate LOG, to go through it, with "
        assert said + "--locate --watch, to follow the run, or with" in capsys.readouterr().err


# --- a run that goes on -----------------------------------------------------------


@pytest.fixture
def going(log, tmp_path):
    """The walk while it goes on, as whoever follows it has it so many seconds into it.

    The log of the GPS grows meanwhile, and a position is in it 0.3 s after its time.
    """

    def until(now, against=True, reports=None, **options):
        path = gps(tmp_path, [{"class": "VERSION", "release": "3.28"}], "ahora.jsonl")
        waiting = deque(route(LEGS, skip=range(170, 190)) if reports is None else reports)
        run = LiveRun(known(), Pace.of(known()))
        beside = LiveCheck(Blocks(known()), LiveGps(path), 0.0) if against else None
        live = Live(run, "en vivo", beside, **options)
        cycles = cycles_of(records_for_outing(read_log(log)))

        def goes_on(to):
            while waiting and waiting[0]["received"] <= at(to).isoformat(timespec="milliseconds"):
                also(path, waiting.popleft())

        for one, step in zip(cycles, go_through(run, cycles), strict=True):
            second = (one.time - START).total_seconds()
            if second > now:
                break
            goes_on(second)
            if beside is not None:
                beside.add(one, None if step is None else step.shown, second)
            live.add(moment_of(run, one, step), second)
        goes_on(now)
        live.catch_up(now)
        until.goes_on = goes_on
        return live

    def later(live, now):
        """A while after, with no other scan."""
        until.goes_on(now)
        live.catch_up(now)

    until.later = later
    return until


def looking(live, view=None, width=100, height=30, streets=None):
    """What is on the screen of whoever follows it, or looks back at it, drawn whole."""
    view = View(playing=True, gps=live.gps) if view is None else view
    view.play(live, live.now)
    return draw(live, Plan(Blocks(known()), streets), view, width, height)


def test_what_is_seen_of_a_run_as_it_goes_is_what_is_seen_of_its_log(going, tape, alone):
    live = going(295.0)
    assert live.moments == tape.moments and live.averages == tape.averages
    unmeasured = going(295.0, against=False)
    assert unmeasured.moments == alone.moments and unmeasured.averages == []
    # And so is what is drawn of it, but for the time and the keys, which are other ones.
    for how in ({}, {"matches": True}):
        seen, logged = looking(live, View(4, gps=True, **how)), canvas_of(tape, 5, **how)
        assert seen.rows[2:-6] == logged.rows[2:-6]


def test_the_map_is_there_before_the_first_scan(going):
    live = going(-1.0)
    live.catch_up(4.0)
    lines = looking(live).text()
    assert "FIELD LIVE" in lines[0] and lines[0].rstrip().endswith("en vivo")
    assert "● WAITING" in "".join(lines) and panel(lines)["BY THE GPS"] == "to come"
    assert " The first scan is of every channel, which takes a card about five seconds" in lines[27]
    assert state_line(lines).startswith("  ▶ LIVE  ")
    assert "waiting for the first scan, 4 s" in state_line(lines)
    assert dotted(looking(live), BLOCK)
    # There is nothing yet to say what it is like.
    assert not on_the_map(looking(live, View(playing=True, gps=True, matches=True, names=False)))
    # Whoever holds it at once has the first one there when it comes, and no other.
    view = View(playing=True, gps=True)
    assert press("space", view, live, 4.0) and not view.playing
    assert state_line(looking(live, view).text()).startswith("  ‖ HELD ")
    # Nothing can go wrong in none.
    assert press("n", view, live, 4.0) and view.said.startswith("Nothing else goes wrong")


def test_it_goes_with_the_run_until_it_is_held(going):
    live, seen = going(62.0), View(playing=True, gps=True)
    later = going(82.0).moments[7:]
    seen.play(live, 62.0)
    assert (live.total, seen.index) == (7, 6)
    live.add(later[0], 70.25)
    seen.play(live, 71.0)
    assert seen.index == 7
    assert press("space", seen, live, 71.0) and not seen.playing
    live.add(later[1], 80.25)
    seen.play(live, 81.0)
    assert seen.index == 7
    # And from there it goes back to where the run is by now, and not on from where it was.
    assert press("space", seen, live, 81.0) and (seen.index, seen.playing) == (8, True)


def test_going_back_holds_it_and_getting_to_the_last_scan_follows_it_again(going):
    live, seen = going(112.0), View(playing=True, gps=True)
    seen.play(live, 112.0)
    for key, index, playing in [
        ("left", 10, False),
        ("right", 11, True),
        ("home", 0, False),
        ("end", 11, True),
        ("page up", 0, False),
        ("page down", 11, True),
        ("p", 0, False),
        ("n", 11, True),
    ]:
        assert press(key, seen, live, 112.0)
        assert (seen.index, seen.playing) == (index, playing), key


def test_a_run_goes_at_its_own_pace(going):
    live, seen = going(62.0), View(playing=True, gps=True)
    for key in ("+", "=", "-"):
        assert press(key, seen, live, 62.0)
    assert seen == View(playing=True, gps=True)
    keys = looking(live).text()[-1]
    assert keys.startswith("  Space hold  ") and "speed" not in keys and "q end" in keys
    assert looking(live, View(2, gps=True)).text()[-1].startswith("  Space live  ")
    helped = "\n".join(looking(live, View(playing=True, gps=True, help=True)).text())
    assert "Stay at this scan, or go back to the run as it goes" in helped
    assert "End the run. It asks before it does" in helped and "Slower" not in helped


def test_the_run_goes_on_behind_the_help(going, tape):
    seen = View(playing=True, gps=True)
    assert press("?", seen, going(62.0), 62.0) and (seen.help, seen.playing) == (True, True)
    assert not pressing(tape, "space", "?").playing


def test_q_asks_before_it_ends_a_run(going):
    live, seen = going(62.0), View(playing=True, gps=True, help=True)
    assert press("q", seen, live, 62.0) and not seen.help
    assert SURE in looking(live, seen).text()[27]
    assert not press("q", seen, live, 63.0)
    # Any other key, or a while without one, and it has to be asked again.
    assert press("x", seen, live, 64.0) and seen.said == ""
    assert press("q", seen, live, 65.0)
    seen.play(live, 74.9)
    assert seen.said == SURE
    seen.play(live, 75.0)
    assert seen.said == ""
    assert press("q", seen, live, 76.0) and seen.said == SURE


@pytest.mark.parametrize(
    ("now", "back", "says"),
    [
        (62.0, None, [" ▶ LIVE", "1:02 so far, the last scan 2 s ago", "scan 7 "]),
        (122.9, None, [" ▶ LIVE", "2:02 so far, tried 3 s ago", "scan 13 "]),
        (62.0, 6, [" ‖ HELD", "1:00 of 1:02", "scan 7 of 7 "]),
        (62.0, 5, [" ‖ HELD, 1 scan behind", "0:50 of 1:02", "scan 6 of 7 "]),
        (62.0, 2, [" ‖ HELD, 4 scans behind", "0:20 of 1:02", "scan 3 of 7 "]),
    ],
)
def test_the_state_says_whether_it_is_followed_and_when_the_last_scan_was(going, now, back, says):
    live = going(now)
    view = None if back is None else View(back, gps=True)
    assert re.split(r" {3,}", state_line(looking(live, view).text())[1:-1]) == says


def test_followed_it_says_how_old_an_answer_is_as_it_does_from_its_log(going):
    for now, word, note in (
        (101.0, "● PLACED", "Fresh estimate"),
        (110.9, "● HELD", "Last estimate 10 s ago"),
        (122.9, "● RADIO BLOCKED", "No estimate for 20 s"),
    ):
        lines = [line[65:].strip() for line in looking(going(now)).text()]
        assert lines[lines.index(word) + 1] == note


def test_a_run_whose_scans_stop_coming_says_so(going):
    live = going(62.0, late_s=lambda: 15.0)
    for now, says, ink in ((75.0, "the last scan 15 s ago", tui.MUTED), (75.3, "", CORAL)):
        live.catch_up(now)
        canvas = looking(live)
        assert (says or "no scan for 15 s") in state_line(canvas.text())
        middle = state_line(canvas.text()).index("15 s")
        assert canvas.rows[at_state(canvas.text())][middle][1] == ink
    # Of a scan that is looked back at there is nothing late.
    assert "no scan" not in state_line(looking(live, View(2, gps=True)).text())


def test_the_line_of_the_run_is_filled_a_cell_at_a_time_and_then_starts_again_at_half(going):
    live = going(112.0)
    lines = looking(live).text()
    assert run_line(lines) == "xx╍╍╍━━━━━━●" + "┈" * 78
    assert [live.spread(width) for width in (92, 12, 11, 5)] == [92, 12, 22, 15]
    # Held, the mark is on the cell of its scan.
    held = View(3, gps=True)
    assert run_line(looking(live, held).text()).index("●") == 3
    # What a cell says is what there is to say by then of its scan, and of no other.
    live = going(110.9)
    assert run_line(looking(live, held).text())[:13] == "xx╍●╍━━━━━━╍┈"
    going.later(live, 111.4)
    assert run_line(looking(live, held).text())[:13] == "xx╍●╍━━━━━━x┈"
    first = going(-1.0, against=False)
    assert run_line(looking(first, View()).text())[:2] == "●┈"
    for one in live.moments[2:4]:
        first.add(one, 20.0)
    assert run_line(looking(first, View(1)).text())[:3] == "╍●┈"


# --- and the GPS that goes along ----------------------------------------------------


def diamond(canvas):
    """The cell of the map the GPS is in, if it is in any: a diamond, or its colour behind a dot."""
    behind = blend(CYAN, GROUND, 0.6)
    found = [
        (x, y)
        for y, row in enumerate(canvas.rows[3:23], 3)
        for x, cell in enumerate(row[:63])
        if cell[0] == "◆" or cell[2] == behind
    ]
    assert len(found) <= 1
    return found[0] if found else None


def test_the_gps_is_where_it_is_now_and_not_where_it_was_at_the_last_scan(going):
    # Seven seconds after the last scan it is some fourteen metres on.
    at_once, later = going(101.5), going(107.5)
    assert at_once.total == later.total == 11
    (first, _), (second, _) = diamond(looking(at_once)), diamond(looking(later))
    assert second > first
    for live, second in ((at_once, 101), (later, 107)):
        (*_, (when, where)) = live.by_gps(10, now=True)
        assert when == live.now and where == pytest.approx(spot(2 * second), abs=1e-6)
    # Held, it is where it was at the scan that is looked at.
    held = View(10, gps=True)
    assert diamond(looking(later, held)) == diamond(looking(at_once, held))
    assert later.by_gps(10, now=False)[-1] == (100.25, later.moments[10].compared.where)


def test_its_trail_goes_as_far_as_it_has_got(going):
    # The last scan waits for a position from after it, and is no hole in the trail.
    live = going(110.9)
    assert (live.total, len(live.averages)) == (12, 11)
    went = live.by_gps(11, now=True)
    assert [when for when, _ in went] == [20.25 + 10 * step for step in range(9)] + [110.9]
    assert None not in [where for _, where in went]
    # Eighty metres off the street, where the trail of the run is not drawn over it.
    beside = going(110.9, reports=route([(-10, spot(-20, 80)), (400, spot(800, 80))]))
    drawn = looking(beside)
    assert max(dotted(drawn, tui.GPS_TRAIL)) + 2 >= diamond(drawn)[0] - 1
    # And there is nothing of it with the GPS left out.
    without = looking(beside, View(playing=True))
    assert not dotted(without, tui.GPS_TRAIL) and diamond(without) is None


def test_what_the_gps_says_is_of_the_last_scan_it_can_say_it_of(going):
    # The scan at 1:50 is on the wrong block, which is known a second later.
    waits, said = going(110.9), going(111.4)
    names = panel(looking(waits).text())
    assert names["Distance at 17:01:40"] == "0 m" and names["BY THE GPS"] == "right block"
    names = panel(looking(said).text())
    assert names["Distance"] == "20 m" and names["BY THE GPS"] == "x wrong block"
    # Somebody who goes back to the scan that waits is told that it is to come.
    names = panel(looking(waits, View(11, gps=True)).text())
    assert names["Distance"] == "—" and names["BY THE GPS"] == "to come"
    # The average is of what there is.
    assert names["Average so far"] == "1 m"


def test_a_gps_that_has_nothing_to_say_yet(going):
    # A scan, and no position from after it: it is where it is, and says nothing of the scan.
    live = going(0.9)
    names = panel(looking(live).text())
    assert (names["BY THE GPS"], names["Distance"], names["Average so far"]) == (
        "to come",
        "—",
        "—",
    )
    assert diamond(looking(live)) is not None


@pytest.mark.parametrize(
    ("now", "reports", "says"),
    [(62.0, [], "no position yet"), (180.0, None, "quiet for 10 s"), (191.0, None, "no saying")],
)
def test_a_gps_that_says_nothing_is_said_to(going, now, reports, says):
    live = going(now, reports=reports)
    canvas = looking(live)
    assert panel(canvas.text())["BY THE GPS"] == says
    assert (diamond(canvas) is None) == (live.silence is not None)
    if live.silence is not None:
        # And there is no figure of a scan from before that.
        assert panel(canvas.text())["Distance"] == "—"
        line = next(y for y, one in enumerate(canvas.text()) if "BY THE GPS" in one)
        assert canvas.rows[line][canvas.text()[line].index(says)][1] == AMBER
        assert says not in panel(looking(live, View(2, gps=True)).text())["BY THE GPS"]


def test_why_the_gps_can_say_nothing_is_said_with_the_scan_it_is_of(going):
    # Its own error is of forty metres, and the scan after waits for a position.
    live = going(60.9, reports=route(LEGS, eph=40.0))
    why = "set against the GPS: the GPS put its own error over 25 m"
    assert (live.total, len(live.averages)) == (7, 6)
    assert f" The scan of 17:00:50 is not {why}" in looking(live).text()[27]
    assert f" Not {why}" in looking(live, View(5, gps=True)).text()[27]
    # Nothing is said of it where the GPS is left out, nor of the one it is to come of.
    for view in (View(playing=True), View(6, gps=True)):
        assert why not in looking(live, view).text()[-7]


# --- and what it says for itself -----------------------------------------------------


def test_what_the_run_prints_is_said_for_a_while(going):
    told = ["De antes."]
    live = going(62.0, told=told)
    assert live.notice == "De antes."
    live.catch_up(72.0)
    assert live.notice == ""
    # Two that come together are said one after the other.
    told += ["Una.", "Otra."]
    live.catch_up(80.0)
    assert "  Una. " in looking(live).text()[27]
    # What answers a key is said before it.
    assert SURE in looking(live, View(playing=True, gps=True, said=SURE, until=99.0)).text()[27]
    for now, says in ((89.9, "Una."), (90.0, "Otra."), (99.9, "Otra."), (100.0, "")):
        live.catch_up(now)
        assert live.notice == says


def test_there_is_something_new_when_something_on_the_screen_is(going):
    told = []
    live = going(101.5, told=told)
    before = live.news
    live.catch_up(101.6)
    assert live.news == before
    told.append("Una.")
    live.catch_up(101.7)
    assert live.news != before
    before = live.news
    live.catch_up(102.3)  # another second since the last scan, and no position in it
    assert live.news != before
    before = live.news
    live.add(live.moments[-1], 102.3)
    assert live.news != before
    # A position is news by itself, within a second and with no scan it says anything of.
    live = going(101.5)
    going.later(live, 102.26)
    before = live.news
    going.later(live, 102.4)
    assert live.news != before and int(live.ago_s) == 2 and live.total == len(live.averages)


def test_a_run_in_a_terminal_too_small_for_a_map(going):
    def lines(live, view=None):
        return [one.rstrip() for one in looking(live, view, width=60, height=8).text()]

    live = going(112.0)
    assert lines(live)[:5] == [
        "17:01:50  held",
        'at the corner of "Real y 02"',
        "20 m from the GPS",
        "▶ LIVE  scan 12",
        "The map takes 66 by 20. q ends the run",
    ]
    assert lines(live, View(playing=True, said=SURE, until=999.0))[4] == SURE
    assert lines(going(-1.0))[:4] == ["first scan", "", "", "▶ LIVE"]


# --- looking at it while the radio is waited for ------------------------------------


def watched(live, *presses, **how):
    """Somebody who follows a run, in whose time nothing else goes by."""
    someone = Someone(*presses, (inf,), **how)
    someone.now = live.now
    return Watching(live, Plan(Blocks(known()), None), someone, someone.clock), someone


def test_the_screen_is_seen_to_while_the_radio_is_waited_for(going):
    heard_it = threading.Event()

    def scans():
        assert heard_it.wait(20.0)
        return "lo que se oye"

    presses = (63.0, "left"), (64.5, "end"), (66.0, lambda _: heard_it.set())
    watching, someone = watched(going(62.0), *presses)
    assert watching.during(scans) == "lo que se oye"
    seen = [(round(when, 2), scan_shown_live(lines)) for when, lines in someone.seen]
    # At once, at each key, and every second, which is when what it says of the time changes.
    assert seen[:6] == [(62.0, 7), (62.25, 7), (63.0, 6), (63.25, 6), (64.25, 6), (64.5, 7)]


def scan_shown_live(lines):
    return int(re.search(r"scan (\d+)(?: of \d+)? +$", state_line(lines))[1])


def test_what_goes_wrong_with_a_scan_is_raised_where_it_was_asked_for(going):
    def scans():
        raise RadioBlocked("no hay radio")

    watching, someone = watched(going(62.0))
    with pytest.raises(RadioBlocked, match="no hay radio"):
        watching.during(scans)
    assert someone.seen


def test_whoever_leaves_does_not_wait_for_the_scan(going):
    let_go, threads = threading.Event(), threading.active_count()
    watching, _ = watched(going(62.0), (63.0, "q"), (64.0, "q"))
    with pytest.raises(KeyboardInterrupt):
        watching.during(lambda: let_go.wait(20.0))
    assert threading.active_count() == threads + 1
    let_go.set()  # it ends by itself, and nobody hears of it
    for one in threading.enumerate():
        if one.name == "enodia-scan":
            one.join(5.0)
    assert threading.active_count() == threads


def test_between_two_scans_it_is_seen_to_for_as_long_as_there_is(going):
    watching, someone = watched(going(62.0), (63.0, "space"))
    watching.rest(3.0)
    assert someone.now == 65.0 and not watching.view.playing
    # Held, only the time of the run goes by on it.
    assert [round(when, 2) for when, _ in someone.seen] == [62.0, 62.25, 63.0, 63.25, 64.25]
    watching.rest(-1.0)
    assert someone.now == 65.0
    watching.rest(0.1)
    assert someone.now == pytest.approx(65.1)


def test_a_terminal_that_takes_nothing_does_not_hold_the_run(going):
    def takes(someone):
        someone.ready = True

    watching, someone = watched(going(62.0), (64.0, takes))
    someone.ready = False
    watching.rest(3.0)
    assert someone.now == 65.0
    # What it gets then is what there is by then, once.
    assert [round(when, 2) for when, _ in someone.seen] == [64.0, 64.25]
    assert "the last scan 4 s ago" in state_line(someone.seen[0][1])


def test_what_comes_of_a_change_is_said_however_long_it_took(going):
    # With thirty thousand fingerprints on the map and a scan a second it takes nine and a half,
    # and with more of either longer than anything is said for, which was from the key on.
    def takes():
        someone.now += 12.0

    live, _ = followed(going, takes=takes)
    keys = (62.5, *TO_TRAVEL, "right"), (63.0, "enter")
    watching, someone = watched(live, *keys)
    watching.rest(30.0)
    said = "It is worked out like that from the next scan on."
    seen = [when for when, lines in someone.seen if said in "".join(lines)]
    assert seen[0] == 75.0 and 84.0 <= seen[-1] < 85.0


def test_ctrl_l_draws_a_run_that_goes_on_again_too(going):
    watching, someone = watched(going(62.0), (62.1, "\x0c"))
    watching.rest(0.2)
    assert someone.forgot == 1 and len(someone.seen) == 2


# --- the run on the terminal ---------------------------------------------------------


@pytest.fixture
def tapes(monkeypatch):
    """The runs that somebody has followed on the terminal."""
    followed = []

    def watching(tape, *rest):
        followed.append(tape)
        return Watching(tape, *rest)

    monkeypatch.setattr(tui, "Watching", watching)
    return followed


@pytest.fixture
def follow(monkeypatch, tmp_path):
    """The command that follows the walk, on a radio that hears it, with the clock and the GPS
    that go with it: each scan takes no time, and is made when it was.

    `ends` is a scan that never comes, for whoever is to end the run, and `before` is called
    with the number of each one before it is made.
    """
    path = gps(tmp_path, [{"class": "VERSION", "release": "3.28"}], "ahora.jsonl")
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, known())
    waiting = deque(route(LEGS, skip=range(170, 190)))
    now, cycles, over, clock = [0.0], count(1), threading.Event(), cli.time.monotonic

    def told(ago=0.0):
        return at(now[0] - ago).isoformat(timespec="milliseconds")

    def scan_now(interfaces, planner):
        cycle = next(cycles)
        follow.planners.append(planner)
        follow.before(cycle)
        if cycle == follow.ends:
            over.wait(60.0)
        now[0] = 10 * (cycle - 1) + 0.25
        while waiting and waiting[0]["received"] <= told():
            also(path, waiting.popleft())
        one = cycle_of(cycle)
        if one["event"] != "scan":
            raise RadioBlocked(one["reason"])
        swept = one.get("swept")
        networks = [network_from_json(network) for network in one["networks"]]
        return InView(networks, None if swept is None else frozenset(swept))

    monkeypatch.setattr(cli, "scan_now", scan_now)
    monkeypatch.setattr(cli.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(netlog, "now_iso", told)

    class follow:
        ends, before, planners = None, staticmethod(lambda cycle: None), []
        gps, map, log = str(path), mapa, tmp_path / "corrida.jsonl"
        waits, real_clock = waiting, staticmethod(clock)
        command = ("--locate", "--watch", "--tui", "--map", str(mapa), "-t", "0")
        kept = ("--voice", "none", "--log", str(log), "--gps", str(path))

    yield follow
    over.set()


def as_seen(moments):
    """What there is to see of some scans, which is not how fast the GPS was going: it takes
    more positions from after a scan than there are when it is set against them as it goes."""
    return [
        replace(one, compared=replace(one.compared, going_ms=None, behind_m=None))
        if isinstance(one.compared, Compared)
        else one
        for one in moments
    ]


def on_screen(sent):
    """What was printed before the terminal was taken, what was drawn on it, and what after."""
    before, _, rest = sent.partition("\x1b[?1049h")
    drawn, _, after = rest.partition("\x1b[?1049l")
    return before, drawn, after


LID = "Lid: Enodia keeps the laptop awake while it runs, with its lid shut too"


def test_the_command_follows_a_run_on_the_terminal(desk, follow, tapes):
    before = termios.tcgetattr(desk.here)
    status, sent = desk([*follow.command, *follow.kept, "--cycles", "30"])
    assert status == 0 and termios.tcgetattr(desk.here) == before
    first, drawn, after = on_screen(sent)
    beside, key, *rest = first.splitlines()
    assert [beside, *rest] == [
        f"Setting each answer against the GPS in {follow.gps}",
        f"Recording scans to {follow.log}",
        LID,
    ]
    # The first log of a machine makes the key of its cards, and says so before the screen.
    assert key.startswith("A new key for naming the Wi-Fi cards was made in ")
    assert " live on mapa.jsonl, into corrida.jsonl " in drawn
    # Not a line for each scan, nor for each thing that is said, is written over it.
    assert "Say (" not in sent and "Cannot scan" not in sent and "not on the map\r\n" not in sent
    # The report comes when there is no screen, and is the one of the log.
    assert "Map: 320 fingerprints" in after.splitlines()[1] and "27 scans from" in after
    # What was seen is what its log gives, but for the last scan or two, that no position
    # had come after.
    (live,) = tapes
    again = worked_out(rerun_of(follow.log, follow.gps, read_map(follow.map)))
    many = len(live.averages)
    assert many in (28, 29) and live.averages == again.averages[:many]
    unsaid = [replace(one, compared=None) for one in again.moments[many:]]
    assert as_seen(live.moments) == as_seen([*again.moments[:many], *unsaid])


def third_waits_for(desk, follow, words):
    """Have the third scan not end until something is on the terminal, which is what is said of
    a change that was asked for while it was made.

    The clock goes ten seconds on from each scan to the next here, which is as long as anything
    is said for. The scan used to end as soon as the change was made, and wherever that was
    before it was drawn it never was: once in some hundreds of times, on a machine with a lot
    to do.
    """

    def waits(cycle):
        until = follow.real_clock() + 15.0
        while cycle == 3 and words not in desk.sent and follow.real_clock() < until:
            threading.Event().wait(0.01)

    follow.before = staticmethod(waits)


def test_how_it_scans_is_changed_while_it_goes_on(desk, follow):
    # The third scan is as it was, and the next is the first that is made the other way.
    third_waits_for(desk, follow, b"It scans like that from the next scan on.")
    keys = (b"scan 2", b","), (b"HOW IT SCANS", b"\x1b[C"), (b"Enter has it", b"\r")
    made_with = ("--equipment", "antenna out of the backpack")
    status, sent = desk([*follow.command, *follow.kept, *made_with, "--cycles", "5"], *keys)
    assert status == 0 and "It scans like that from the next scan on." in sent
    assert "As options: --sweep all --interval 0" in sent
    busy = follow.planners[0]
    assert busy is not None and follow.planners == [busy] * 3 + [None] * 2
    # The log says from which scan it is so, as of any that a recording starts with.
    scans = [one for one in read_log(follow.log) if one.is_scan]
    said = {one.cycle: one.capture["sweep"] for one in scans if one.capture}
    assert said == {1: "busy", 4: "all"}
    # With what it is made with, which nobody changed.
    assert [one.capture["equipment"] for one in scans if one.capture] == [made_with[1]] * 2
    # And how it goes about its answers is said once, since it scans otherwise and
    # answers as it did, after each of its scans.
    assert [one.cycle for one in scans if one.ways] == [1]
    assert scans[0].ways["map"]["file"] == "mapa.jsonl"
    assert [one.cycle for one in read_log(follow.log) if one.event == "answer"] == [1, 2, 3, 4, 5]


def test_how_it_is_worked_out_is_changed_while_it_goes_on(desk, follow, tapes):
    # The third scan is the first that is worked out that way.
    third_waits_for(desk, follow, b"It is worked out like that from the next scan on.")
    keys = (
        (b"scan 2", b","),
        (b"HOW IT IS WORKED OUT", b"\x1b[B\x1b[B\x1b[B\x1b[C"),
        (b"Enter works it out", b"\r"),
    )
    status, sent = desk([*follow.command, *follow.kept, "--cycles", "8"], *keys)
    assert status == 0 and "It is worked out like that from the next scan on." in sent
    assert "As options: --interval 0" in sent and " --travel bicycle" in sent
    # Somebody who said how they go is not told how they seem to be going.
    assert "You seem to be going" not in sent
    (live,) = tapes
    assert live.ways == Underway(interval=0.0, voice=False, travel="bicycle") and live.since == 2
    assert [one.travel.said for one in live.moments] == ["on foot"] * 2 + ["by bicycle"] * 6
    # The log says from which scan it is so, on the same map, and how it scans once, since it
    # scans as it did. Every scan has its answer still.
    records = read_log(follow.log)
    scans = [one for one in records if one.is_scan]
    assert {one.cycle: one.ways["travel"] for one in scans if one.ways} == {1: "foot", 3: "bicycle"}
    first, changed = (one.ways for one in scans if one.ways)
    assert changed == {**first, "travel": "bicycle"} and first["map"]["file"] == "mapa.jsonl"
    assert [one.cycle for one in scans if one.capture] == [1]
    assert [one.cycle for one in records if one.event == "answer"] == list(range(1, 9))
    # What it said from there on is what a run says that went by bicycle from the first scan,
    # and what it had said until then is what it said on foot.
    known, rerun = read_map(follow.map), {}
    for name in ("foot", "bicycle"):
        again = worked_out(rerun_of(follow.log, None, known, travel=TRAVELS[name]))
        rerun[name] = [(one.found, one.shown) for one in again.moments]
    assert rerun["foot"][2:] != rerun["bicycle"][2:]
    assert [(one.found, one.shown) for one in live.moments] == [
        *rerun["foot"][:2],
        *rerun["bicycle"][2:],
    ]


def test_how_somebody_goes_is_left_to_the_run_while_it_goes_on(desk, follow, tapes):
    third_waits_for(desk, follow, b"It is worked out like that from the next scan on.")
    keys = (
        (b"scan 2", b","),
        (b"HOW IT IS WORKED OUT", b"\x1b[B\x1b[B\x1b[B\x1b[D"),
        (b"Enter works it out", b"\r"),
    )
    status, sent = desk([*follow.command, *follow.kept, "--cycles", "6"], *keys)
    assert status == 0 and "It is worked out like that from the next scan on." in sent
    (live,) = tapes
    assert live.ways == Underway(interval=0.0, voice=False, travel=AUTO) and live.since == 2
    # From there on the log has how the run took somebody to be going, which is as a run that
    # works it out begins: on foot, and with nothing to say of it.
    records = read_log(follow.log)
    assert {one.cycle: one.ways["travel"] for one in records if one.ways} == {1: "foot", 3: "auto"}
    said = [one.said for one in records if one.event == "answer"]
    assert [one.get("going") for one in said] == [None] * 2 + ["foot"] * 4
    assert "You seem to be going" not in sent


def test_what_a_map_cannot_tell_is_not_asked_of_it_as_the_run_goes_on(desk, follow, tapes):
    bare = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in known()]
    follow.map.unlink()
    write_map(follow.map, bare)
    follow.ends = 4
    keys = (
        (b"scan 2", b","),
        (b"HOW IT IS WORKED OUT", b"\x1b[B\x1b[B\x1b[B\x1b[D"),
        (b"Enter works it out", b"\r"),
        (b"how fast you go by", b"qq"),
    )
    log = ["--voice", "none", "--log", str(follow.log)]
    status, sent = desk([*follow.command, *log], *keys)
    assert status == 0 and "It cannot be worked out like that: the map has no coordinates" in sent
    (live,) = tapes
    assert live.ways == Underway(interval=0.0, voice=False) and live.since == 0
    assert [one.cycle for one in read_log(follow.log) if one.ways] == [1]


def test_the_same_of_a_run_that_keeps_nothing(desk, follow, tapes):
    status, sent = desk([*follow.command, "--voice", "none", "--cycles", "14"])
    before, drawn, after = on_screen(sent)
    assert (status, before, after) == (0, f"{LID}\r\n", "") and " live on mapa.jsonl " in drawn
    (live,) = tapes
    assert [state_of(one).word for one in live.moments] == [word for word, _ in WENT[:14]]
    assert live.moments[-1].scan.reason == "radio soft blocked (rfkill)" and not live.gps


@pytest.mark.parametrize(("interval", "late"), [("0", 30.0), ("20", 60.0)])
def test_a_scan_is_late_after_three_that_there_should_have_been(
    desk, follow, tapes, interval, late
):
    flags = ["--voice", "none", "-t", interval, "--cycles", "1"]
    assert desk([*follow.command, *flags])[0] == 0
    (live,) = tapes
    for after, says in ((late - 0.1, False), (late, True)):
        live.catch_up(0.25 + after)
        assert live.late == says


def test_a_run_keeps_its_interval_with_somebody_looking(desk, follow, monkeypatch):
    monkeypatch.setattr(cli.time, "monotonic", follow.real_clock)
    began = follow.real_clock()
    flags = ["--voice", "none", "-t", "0.3", "--cycles", "3"]
    status, sent = desk([*follow.command, *flags])
    # Two of them, since there is nothing to wait for after the last scan.
    assert status == 0 and follow.real_clock() - began >= 0.6
    assert " scan 2 " in on_screen(sent)[1]


def test_it_is_ended_by_who_is_at_it(desk, follow):
    follow.ends = 4
    keys = (b"scan 3 ", b"q"), (b"q again ends the run", b"q")
    status, sent = desk([*follow.command, "--voice", "none"], *keys)
    assert status == 0 and on_screen(sent)[2] == "\r\nStopped.\r\n"


def test_a_scan_flagged_as_the_run_goes_is_found_again_in_its_log(desk, follow):
    follow.ends = 4
    keys = (b"scan 3 ", b"m"), (b"Scan 3 is flagged in the log", b"qq")
    status, _ = desk([*follow.command, *follow.kept], *keys)
    assert status == 0
    records = read_log(follow.log)
    assert [(one.event, one.cycle) for one in records][-3:] == [
        ("scan", 3),
        ("answer", 3),
        ("flag", 3),
    ]
    assert rerun_of(follow.log).flagged == {2}


def test_without_a_log_there_is_nothing_to_flag_a_scan_in(going):
    live = going(75.0)
    view = pressing(live, "m")
    assert view.said.startswith("There is no log") and not live.flags
    assert " m flag" not in looking(live, width=160).text()[-1]


def test_a_flag_is_of_the_scan_that_is_looked_at_and_is_written_once(going):
    kept = []
    live = going(75.0, keep=kept.append)
    assert "m flag" in looking(live, width=160).text()[-1]
    view = View(playing=True, gps=live.gps, index=live.total - 1)
    assert press("m", view, live, 75.0) and view.playing
    assert kept == [live.moments[-1].scan.cycle] and view.said.startswith(f"Scan {live.total} is")
    # Gone back to another, it is that one, and it stays there.
    for key in ("left", "left", "m", "m"):
        press(key, view, live, 75.0)
    assert kept == [live.moments[at].scan.cycle for at in (-1, -3)]
    assert view.said == f"Scan {live.total - 2} is flagged already." and not view.playing
    assert "■ scan" in "\n".join(looking(live, view).text())
    # And back to the one before, of which there is none more.
    press("end", view, live, 75.0)
    press("M", view, live, 75.0)
    assert view.index == live.total - 3
    press("M", view, live, 75.0)
    assert view.said == "No scan before this one is flagged."
    # Before the first scan there is none to flag.
    nothing = Live(live.run, "en vivo", keep=kept.append)
    assert nothing.flag(0) == "There is no scan to flag yet." and len(kept) == 2


def test_the_flags_of_a_log_are_on_its_line_and_are_gone_through(log):
    with log.open("a", encoding="utf-8") as f:
        # One of a cycle no card could scan in, one asked for twice, and one of no cycle there is.
        for cycle in (20, 13, 20, 900):
            record = {"time": at(400).isoformat(), "event": "flag", "cycle": cycle}
            f.write(json.dumps(record) + "\n")
    rerun = rerun_of(log)
    assert [rerun.cycles[at].cycle for at in sorted(rerun.flagged)] == [13, 20]
    # They are known before the run is worked out that far, and gone to when it is.
    fresh = Recorded(rerun_of(log), "paseo.jsonl")
    fresh.work(0.0, lambda: 1.0)
    assert pressing(fresh, "m").goal == 12
    tape = worked_out(rerun)
    assert [pressing(tape, *keys).index for keys in ("m", "mm", "mmM")] == [12, 19, 12]
    assert pressing(tape, "m", "m", "m").said == "No scan after this one is flagged."
    options = {"gps": False}
    lines = shown(tape, 13, 160, 40, **options)
    assert sum(line.count("■") for line in lines) == 2 and "m M flags" in lines[-2]
    away = shown(tape, 5, 160, 40, **options)
    assert sum(line.count("■") for line in away) == 2
    table = shown(tape, 13, 160, 40, table=True, **options)
    assert sum(line.count("■") for line in table) == 4


def test_a_log_with_no_flags_says_nothing_of_them(alone):
    assert "flags" not in shown(alone, 8, width=200)[-1]
    assert "flagged" not in "\n".join(shown(alone, 8, help=True))
    assert pressing(alone, "m").said == "No scan after this one is flagged."


def test_what_a_run_prints_is_on_the_screen_and_then_on_the_terminal(desk, follow):
    # The GPS is not writing, and the planner has something to say of a card, twice.
    follow.waits.clear()
    follow.before = lambda cycle: print("wlan0: barre todo.") if cycle in (2, 3) else None
    keys = (b"No position from the GPS yet: is it", b"x"), (b"barre todo", b"qq")
    follow.ends = 4
    status, sent = desk([*follow.command, *follow.kept], *keys)
    _, drawn, after = on_screen(sent)
    assert status == 0 and "wlan0: barre todo." in drawn
    lines = [one for one in after.splitlines() if one]
    assert lines[:3] == [
        f"No position from the GPS yet: is it writing to {follow.gps}?",
        "wlan0: barre todo.",
        "Stopped.",
    ]


def test_what_the_voice_complains_of_is_not_written_over_the_map(
    desk, follow, tmp_path, monkeypatch
):
    # espeak-ng says it on the terminal it was started from, each time it speaks.
    spoke = tmp_path / "hablo"
    programs = tmp_path / "bin"
    programs.mkdir()
    fake = programs / "espeak-ng"
    fake.write_text(f"#!/bin/sh\necho ALSA: no hay placa >&2\ncat >> {spoke}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")

    def spoken(cycle):
        for _ in range(1000 if cycle == 4 else 0):
            if spoke.exists() and spoke.read_text().count("\n") >= 2:
                break
            threading.Event().wait(0.01)

    follow.before = spoken
    errors = os.dup(2)
    os.dup2(desk.here, 2)
    try:
        status, sent = desk([*follow.command, "--voice", "espeak", "--cycles", "5"])
    finally:
        os.dup2(errors, 2)
        os.close(errors)
    _, drawn, after = on_screen(sent)
    assert status == 0 and "ALSA" not in drawn and "ALSA: no hay placa\r\n" in after
    assert "Not on the map" in spoke.read_text() and "Say (" not in sent


def test_a_page_can_be_kept_of_a_run_that_is_on_the_terminal(desk, follow, tmp_path):
    page = tmp_path / "vivo.html"
    flags = ["--live-map", str(page), "--cycles", "5"]
    status, sent = desk([*follow.command, *follow.kept, *flags])
    assert status == 0 and f"Live map at {page}: open it in a browser" in on_screen(sent)[0]
    drawn = page.read_text(encoding="utf-8")
    assert "Real y 00" in drawn and '<path class="gps"' in drawn


def test_a_run_on_the_terminal_has_the_streets_it_is_given(desk, follow, tmp_path, capsys):
    streets = tmp_path / "calles.jsonl"
    write_streets(streets, StreetMap(streets=(Street("Sur", (spot(-50, 100), spot(1600, 100))),)))
    flags = ["--voice", "none", "--cycles", "2"]
    status, sent = desk([*follow.command, *flags, "--streets", str(streets)])
    assert status == 0 and "OpenStreetMap" in on_screen(sent)[1]
    status, sent = desk([*follow.command, *flags])
    assert status == 0 and "OpenStreetMap" not in sent
    status, sent = desk([*follow.command, *flags, "--streets", str(tmp_path / "ninguna.jsonl")])
    assert (status, sent) == (1, "") and "no such streets file" in capsys.readouterr().err


@pytest.mark.parametrize("terminal", RIVER_IN)
def test_a_run_on_the_terminal_has_the_river_in_the_colours_the_terminal_has(
    desk, follow, tmp_path, monkeypatch, terminal
):
    streets = tmp_path / "calles.jsonl"
    write_streets(streets, RIVERSIDE)
    monkeypatch.setenv("NO_COLOR", "")
    monkeypatch.setenv("COLORTERM", terminal)
    flags = ["--voice", "none", "--cycles", "2", "--streets", str(streets)]
    status, sent = desk([*follow.command, *flags])
    assert status == 0
    assert [one in sent for one in RIVER_IN.values()] == [one == terminal for one in RIVER_IN]


def test_a_map_with_nothing_to_draw_is_followed_on_the_table(desk, follow, tmp_path):
    bare = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in known()]
    follow.map.unlink()
    write_map(follow.map, bare)
    follow.ends = 7
    keys = (b"UNCERTAIN", b"\t"), (b"The map has no coordinates to draw", b"qq")
    status, sent = desk([*follow.command, "--voice", "none"], *keys)
    assert status == 0 and "SCANS" in on_screen(sent)[1]


def test_a_log_that_cannot_be_written_ends_the_run_and_says_why(desk, follow, monkeypatch, capsys):
    def full(self, *args, **more):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(NetworkLog, "record_scan", full)
    status, sent = desk([*follow.command, *follow.kept])
    assert status == 1 and on_screen(sent)[2] == ""
    assert "error: [Errno 28] No space left on device" in capsys.readouterr().err


def test_a_run_whose_terminal_is_gone_ends_with_nobody_to_tell(desk, follow, monkeypatch):
    def gone(self, work):
        raise EOFError("the terminal is gone")

    monkeypatch.setattr(tui.Watching, "during", gone)
    status, sent = desk([*follow.command, *follow.kept])
    assert status == 1 and on_screen(sent)[2] == ""
