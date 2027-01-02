"""What a map says something from, down to the lines of the files that it is written in."""

import json
import os
import re
import shutil
from collections import Counter
from dataclasses import replace
from math import isclose
from pathlib import Path
from random import Random

import pytest
from test_geotag import at, gps, jsonl, route
from test_replay import (
    EAST_ALONG_IT,
    SOUTH_OF_IT,
    changed_in,
    fingerprints,
    hearing_of,
    in_view,
    lived,
    run_log,
    spot,
)
from test_same import days
from test_samples import shown_in_the_manual
from test_sources import NAME, digest, scans
from test_sources import files as files_of_a_walk
from test_upgrade import said_by

from enodia import cli, dataset
from enodia.blame import (
    MapPass,
    RunAnswer,
    Written,
    answer_in_run,
    away_m,
    blame_answer,
    blame_map,
    blame_stretches,
    called,
    called_short,
    format_answer,
    format_map_blame,
    format_run_answer,
    format_stretches,
    kept_in,
    lines_of_scans,
    stretch_called,
)
from enodia.dataset import Datasets, Revision, numbers
from enodia.fingerprint import (
    TRAVELS,
    InView,
    Levels,
    Place,
    add_to_map,
    located,
    looks_at,
    map_as_read,
    read_map,
    read_sources,
    untold,
    write_map,
)
from enodia.netlog import network_from_json, read_log, records_for_outing
from enodia.reconcile import folded
from enodia.replay import Rerun, RunCheckError, Ways
from enodia.same import as_one
from enodia.sources import FileRead, Replaced
from enodia.streets import read_streets
from enodia.track import GpsTrack
from enodia.upgrade import Files

# Three walks down Calle Real, by the names that they gave themselves.
FIRST, SECOND, THIRD = "aaaa1111" * 4, "bbbb2222" * 4, "cccc3333" * 4
CARD = {"interface": "wlan0", "driver": "iwlwifi", "id": "1234:5678", "firmware": "fw-77"}


def heard(metres, frequencies):
    """What a scan of these frequencies hears that far down the street: a router every
    twenty-three metres, every other one of them at 5 GHz."""
    return [
        {**one, "frequency": 5180 if int(one["ssid"][1:]) % 2 else 2412}
        for one in in_view(metres)
        if (5180 if int(one["ssid"][1:]) % 2 else 2412) in frequencies
    ]


def walked(folder, name, day, corners, *, cards=1, late=0, **capture):
    """A walk down Calle Real, from corner to corner in that order, fifty seconds to a block: its
    log, with a scan of each card every five seconds, and its notebook.

    With one card, what it sweeps at 5 GHz it sweeps every third time, and the other scans are
    filled in with what that one heard. The first line of the log is empty and a mark of the
    button follows each corner, and the notebook begins with a remark: nothing is on the line of
    its own number. In the notebook the corners are `late` seconds after they were.
    """
    folder.mkdir(exist_ok=True)
    start, written = 86400 * day, [""]
    many = len(corners) - 1
    for cycle, second in enumerate(range(0, 50 * many + 1, 5), 1):
        leg = min(second // 50, many - 1)
        metres = 100 * corners[leg] + 2 * (second - 50 * leg) * (corners[leg + 1] - corners[leg])
        for card in range(cards):
            swept = [2412, 5180] if cycle % 3 == 1 else [2412]
            if cards == 2:
                swept = [5180] if card else [2412]
            one = {
                "time": at(start + second + 0.25 * card).isoformat(timespec="milliseconds"),
                "event": "scan",
                "interface": f"wlan{card}",
                "outing": name,
                "cycle": cycle,
                "swept": swept,
                "networks": heard(metres, swept),
            }
            if capture and cycle == 1 and card == 0:
                one["capture"] = capture
            written.append(json.dumps(one))
        if second % 50 == 0:
            mark = {"time": at(start + second + 1).isoformat(), "event": "mark", "outing": name}
            written.append(json.dumps({**mark, "number": second // 50 + 1}))
    log, note = folder / f"{name[:4]}.jsonl", folder / f"{name[:4]}.txt"
    log.write_text("\n".join(written) + "\n", encoding="utf-8")
    rows = ["# Calle Real, a pie", ""]
    for number, corner in enumerate(corners):
        lat, lon = spot(100 * corner)
        clock = at(start + 50 * number + late)
        rows.append(f"{clock:%H:%M:%S} Real y {corner:02d} @ {lat:.6f}, {lon:.6f}")
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return log, note


@pytest.fixture
def three(tmp_path):
    """A map of three walks and the folder of their files. The first went down two blocks, the
    second came back up them with two cards, and the last went down them and a third one."""
    folder, mapa = tmp_path / "paseos", tmp_path / "mapa.jsonl"
    for walk in (
        walked(folder, FIRST, 0, [0, 1, 2], radios=[CARD], equipment="en la mochila", walker="Ana"),
        walked(folder, SECOND, 30, [2, 1, 0], cards=2),
        walked(folder, THIRD, 60, [0, 1, 2, 3]),
    ):
        add_to_map(mapa, *walk)
    return mapa, folder


def of(mapa, *folders):
    """What a map has and what it says each came from, with the files there are to read."""
    return read_map(mapa), read_sources(mapa), Files(folders)


def view(metres):
    """A scan of every channel, that far down the street."""
    frequencies = frozenset({2412, 5180})
    return InView(list(map(network_from_json, heard(metres, frequencies))), frequencies)


def unwrapped(report):
    return " ".join(report.split())


# --- where a walk is written ---------------------------------------------------------


def test_every_line_that_a_pass_is_said_to_be_on_has_it(three):
    # Of all three, and against the files as they are: with a card that sweeps by turns, with
    # two cards, and with lines between them that are no scans.
    mapa, folder = three
    blame = blame_stretches(*of(mapa)[:2], "real", Files([folder]))
    told = 0
    for one in (each for stretch in blame.stretches for each in stretch.passes):
        written = one.written.log.read_text(encoding="utf-8").split("\n")
        first, last = one.lines
        for each in one.fingerprints:
            low, high = one.written.line_of(each)
            assert first <= low <= high <= last
            rows = [json.loads(line) for line in written[low - 1 : high]]
            assert {row["cycle"] for row in rows} == {each.cycle}
            assert rows[0]["time"] == each.time.isoformat(timespec="milliseconds")
            there = {network["bssid"] for row in rows for network in row["networks"]}
            own = {network.bssid for network in each.networks if network.cycle is None}
            assert own == there
            # What that scan did not listen for is said to be of the lines that heard it.
            others = {network.bssid for network in each.networks} - own
            earlier = one.written.filled_from(each)
            assert (earlier is None) == (not others)
            if earlier is not None:
                many, (above, below) = earlier
                rows = [json.loads(line) for line in written[above - 1 : below]]
                before = {n["bssid"] for row in rows for n in row.get("networks", [])}
                assert many == len(others) and others <= before and below < low
                told += 1
        # And of the notebook, the lines of the two corners it was between, as it was walked.
        book = one.written.notebook.read_text(encoding="utf-8").split("\n")
        left, reached = (book[number - 1] for number in one.between)
        assert f"{one.began:%H:%M:%S} {one.came_from} @" in left
        assert one.came_from in one.place.stretch and one.came_from not in reached
        assert any(name in reached for name in one.place.stretch)
    assert told > 20


def test_a_scan_from_before_cycles_were_counted_is_found_by_its_time(tmp_path):
    log = jsonl(
        tmp_path / "vieja.jsonl",
        [
            {"time": at(second).isoformat(), "event": event, "networks": in_view(second)}
            for second, event in enumerate(("scan", "scan", "mark", "scan"))
        ],
    )
    assert lines_of_scans(read_log(log)) == {(None, at(n)): (n + 1, n + 1) for n in (0, 1, 3)}


def test_what_was_heard_earlier_is_on_the_lines_of_every_scan_that_heard_it():
    # A card that takes three scans to go through its channels, and another beside it.
    one = fingerprints(blocks=1)[8]
    turns = [
        replace(each, cycle=cycle)
        for each, cycle in zip(one.networks, (1, 2, 1, None), strict=True)
    ]
    third = replace(one, cycle=3, networks=turns)
    lines = {(cycle, at(40 * cycle - 160)): (3 * cycle, 3 * cycle + 1) for cycle in (1, 2)}
    written = Written(scans={**lines, (3, one.time): (9, 9)})
    assert written.filled_from(third) == (3, (3, 7))


def test_a_scan_of_the_same_number_in_another_log_is_another_scan(three):
    # The log that is there by that name says something else now, and has a scan of every
    # number that the map has, at another time.
    mapa, folder = three
    walked(folder, FIRST, 1, [0, 1, 2])
    blame = blame_stretches(*of(mapa)[:2], "real", Files([folder]))
    (one,) = [each for each in blame.stretches[0].passes if FIRST in each.outing]
    assert not one.written.same_log and one.written.scans
    assert one.lines is None and one.written.filled_from(one.fingerprints[1]) is None


@pytest.mark.parametrize(
    "written",
    [
        "17:00:00 Real y 00\n17:00:50 Otra y 01\n17:01:40 Real y 02\n",  # another corner
        "17:00:00 Real y 00\n",  # and none after it
        "\x00\xff",  # and no notebook at all
    ],
)
def test_a_notebook_that_has_other_corners_now_has_no_line_for_these(three, written):
    mapa, folder = three
    note = folder / "aaaa.txt"
    note.write_text(written, encoding="latin-1")
    blame = blame_stretches(*of(mapa)[:2], "real", Files([folder]))
    (one,) = [each for each in blame.stretches[0].passes if FIRST in each.outing]
    assert one.written.notebook == note and not one.written.same_notebook
    assert one.between is None
    # Which way it went is then told by where its scans are.
    assert one.came_from == "Real y 00"
    said = format_stretches(blame)
    assert "aaaa.txt, which has changed since" in said


def test_the_way_of_a_pass_is_not_made_up():
    one = fingerprints(blocks=1)
    assert MapPass(tuple(one)).came_from == "Real y 00"
    assert MapPass(tuple(reversed(one))).came_from == "Real y 01"
    assert MapPass(tuple(one[:1])).came_from is None  # a scan by itself
    stop = replace(one[0], place=Place("Real y 00", "real y 00", 0.0))
    assert MapPass((stop, stop)).came_from is None
    assert Written().line_of(one[0]) is Written().between(one[0]) is None


# --- a whole map ---------------------------------------------------------------------


def test_a_map_says_which_of_its_stretches_rest_on_one_outing(three):
    mapa, _ = three
    known, sources, _ = of(mapa)
    blame = blame_map(known, sources)
    assert [(one.passes, one.stretches, one.alone) for one in blame.outings] == [
        (2, 2, 0),
        (2, 2, 0),
        (3, 3, 1),
    ]
    assert sum(one.fingerprints for one in blame.outings) == len(known)
    assert [one.last for one in blame.stretches] == [at(86400 * 60 + s) for s in (150, 45, 95)]
    assert (
        format_map_blame("mapa.jsonl", blame)
        == """\
mapa.jsonl: 73 fingerprints, 7 passes over 3 stretches, 3 outings.
  aaaa1111, 2026-09-05 17:00:00 to 17:01:40
    21 fingerprints, 2 passes over 2 stretches
    walked by Ana
    log       aaaa.jsonl
    notebook  aaaa.txt
    placed by the clock
    recorded with iwlwifi 1234:5678 with firmware fw-77, en la mochila
  bbbb2222, 2026-10-05 17:00:00 to 17:01:40
    21 fingerprints, 2 passes over 2 stretches
    log       bbbb.jsonl
    notebook  bbbb.txt
    placed by the clock
  cccc3333, 2026-11-04 17:00:00 to 17:02:30
    31 fingerprints, 3 passes over 3 stretches, 1 of which no other outing has been down
    log       cccc.jsonl
    notebook  cccc.txt
    placed by the clock

Its stretches, the ones that the fewest outings have been down first, and of those the
ones where that was longest ago:
  outings  passes  scans  last walked  stretch
        1       1     11  2026-11-04   Real, 02 to 03
        3       3     31  2026-11-04   Real, 00 to 01
        3       3     31  2026-11-04   Real, 01 to 02"""
    )


def test_the_stretches_that_it_would_do_the_most_for_to_be_walked_again_come_first():
    # Of the ones that one outing alone has been down, the oldest, and of the ones of one day
    # those that it went down fewer times, which is all there is to tell them apart by in a
    # map of one outing.
    old, new = "2026-09-01T10:00:00-03:00/vieja", "2026-09-04T10:00:00-03:00/nueva"
    known = [
        *fingerprints(blocks=4, outing=new, days=1),
        *(
            one
            for one in fingerprints(blocks=3, outing=old, days=4)
            if one.place.name_from[-1] > "0"
        ),
        *(  # the third block once more, later on that day
            replace(one, walk="again", time=one.time.replace(hour=20))
            for one in fingerprints(blocks=2, outing=old, days=4)
            if one.place.name_from == "Real y 01"
        ),
    ]
    only_old = [one for one in known if one.outing == old]
    said = [one.place.name_from[-1] for one in blame_map(known, {}).stretches]
    assert said == ["0", "3", "2", "1"]
    alone = blame_map(only_old, {})
    assert [(one.place.name_from[-1], len(one.passes)) for one in alone.stretches] == [
        ("2", 1),
        ("1", 2),
    ]
    report = format_map_blame("mapa.jsonl", alone)
    assert "Its stretches, the ones that it went down the fewest times first:" in report
    # With one outing there is nothing to say of what the others have been down.
    assert "outings  passes" not in report and "no other outing" not in report
    assert "passes  scans  last walked  stretch" in report


def test_a_wait_is_no_stretch_to_walk_again(tmp_path):
    folder, mapa = tmp_path / "paseos", tmp_path / "mapa.jsonl"
    log, note = walked(folder, FIRST, 0, [0, 1, 2])
    waited = note.read_text(encoding="utf-8").replace("17:01:40 Real y 02", "17:01:20 Real y 01")
    note.write_text(waited, encoding="utf-8")
    add_to_map(mapa, log, note)
    blame = blame_map(*of(mapa)[:2])
    (outing,) = blame.outings
    assert (outing.passes, outing.stretches, outing.fingerprints) == (1, 1, 17)
    assert [one.place.name_from for one in blame.stretches] == ["Real y 00"]
    # It is there to be asked about, by its own name.
    stop = blame_stretches(*of(mapa)[:2], "real 01", Files([folder])).stretches[-1]
    assert stretch_called(stop.place) == 'a stop at "Real y 01"'
    assert stop.passes[0].came_from is None and stop.passes[0].between == (4, 5)
    # And of a map with nothing else in it there is no stretch to say anything of.
    waits = blame_map([one for one in read_map(mapa) if one.place.name_from == "Real y 01"], {})
    said = format_map_blame("mapa.jsonl", waits)
    assert said.startswith("mapa.jsonl: 7 fingerprints, 0 passes over 0 stretches, 1 outing.\n")
    assert "Its stretches" not in said


def test_a_map_that_does_not_say_where_it_came_from_says_that(tmp_path):
    blame = blame_map(fingerprints(blocks=1), {})
    said = format_map_blame("mapa.jsonl", blame)
    assert "    the map does not say where it came from, which --map-upgrade finds out\n" in said
    assert format_map_blame("mapa.jsonl", blame_map([], {})) == "There is nothing in mapa.jsonl."
    # Nor is there anything to say of when, in one that says that of nothing.
    timeless = [replace(one, time=None) for one in fingerprints(blocks=1)]
    said = format_map_blame("mapa.jsonl", blame_map(timeless, {}))
    assert "before, nobody knows when" in said and "last walked" not in said


def test_a_map_that_says_which_log_and_not_how_it_was_placed_says_so(three):
    # Which is what `--map-upgrade` leaves of a walk whose notebook is not to be found.
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    sources = {name: replace(one, placed=None) for name, one in sources.items()}
    log = "\n    log       cccc.jsonl\n    how it was placed is not known"
    assert format_map_blame("mapa.jsonl", blame_map(known, sources)).count(log) == 1
    # The lines of its log are known all the same, and which way it went is by its scans.
    blame = blame_stretches(known, sources, "03", files)
    (one,) = blame.stretches[0].passes
    assert (one.lines, one.between, one.came_from) == ((24, 35), None, "Real y 02")
    said = format_stretches(blame)
    assert re.search(r" to 17:02:30  02 +11  24-35 *\n", said) and "  notebook" not in said


def test_a_map_says_who_a_walk_is_from_and_how_many_times_it_was_put_right(three):
    mapa, folder = three
    known, sources, _ = of(mapa, folder)
    first, second, third = sources
    sources[first] = replace(sources[first], given_by=("Ana", "Zoë"), replaced=Replaced(1))
    sources[second] = replace(
        sources[second], given_by=("Berta",), replaced=Replaced(3), pseudonyms="key-0123456789ab"
    )
    said = format_map_blame("mapa.jsonl", blame_map(known, sources))
    assert (
        "\n    placed by the clock\n    put right once since a map first had it\n    recorded with "
    ) in said
    assert (
        "\n    placed by the clock\n    put right 3 times since a map first had it\n"
        "    its access points go by names made with key-0123456789ab\n"
    ) in said
    assert "\n    walked by Ana, given by Ana and Zoë\n    log       aaaa.jsonl\n" in said
    assert (
        "\n    given by Berta\n    log       bbbb.jsonl\n" in said and said.count("given by") == 2
    )
    # What a file says is what somebody wrote in it.
    sources[third] = replace(sources[third], given_by=("\x1b[31mAna\u202e",))
    said = format_map_blame("mapa.jsonl", blame_map(known, sources))
    assert "\x1b" not in said and "\u202e" not in said and "[31mAna" in said


def test_a_walk_that_a_map_has_by_two_notebooks_is_one_outing(three):
    # The half of it from the second corner on goes by when its own first scan was. Taken for
    # another outing it was named twice, with a share of the answer each time, and what there
    # would be without it was with the other half of it still in the map.
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    own = [one for one in known if THIRD in one.outing]
    when = next(one.time for one in own if one.place.name_from == "Real y 01")
    name = f"{when.isoformat()}/{THIRD}"
    halves = [
        replace(one, outing=name, walk=one.walk.replace(one.outing, name))
        if THIRD in one.outing and one.time >= when
        else one
        for one in known
    ]
    assert len({one.outing for one in halves}) == 4
    halves = as_one(halves)
    assert len({one.outing for one in halves}) == 3
    one_way, other_way = (
        [
            format_map_blame("mapa.jsonl", blame_map(some, sources)),
            format_stretches(blame_stretches(some, sources, "real", files)),
            format_answer(blame_answer(some, sources, [view(98)], files)),
        ]
        for some in (known, halves)
    )
    assert one_way == other_way and "3 outings." in unwrapped(one_way[0])


def test_a_pass_that_a_map_has_by_two_notebooks_is_one_witness(three, tmp_path):
    # The other notebook has the last block alone, which is its first and the third of the one
    # that has them all. What each had of it was a pass of its own, so the block was said to have
    # been gone down twice, and an answer there to rest on two passes.
    mapa, folder = three
    *_, left, reached = (folder / "cccc.txt").read_text(encoding="utf-8").splitlines()
    again, other = folder / "otra.txt", tmp_path / "otro.jsonl"
    again.write_text(f"# El último tramo, otra vez\n{left}\n{reached}\n", encoding="utf-8")
    add_to_map(other, folder / "cccc.jsonl", again)
    known, sources, files = of(mapa, folder)
    theirs, sources_of_it, _ = of(other, folder)
    when = theirs[2].time  # from here on it is by the other
    first = [one.as_written for one in known if THIRD not in one.outing or one.time < when]
    both = as_one([*first, *(one for one in theirs if one.time >= when)])
    assert len(both) == len(known) and len({one.source for one in both}) == 4
    sources |= sources_of_it
    (block,) = blame_stretches(both, sources, "02 03", files).stretches
    assert block.times == 1 and [one.lines for one in block.passes] == [(24, 26), (27, 35)]
    assert [one.between for one in block.passes] == [(5, 6), (2, 3)]
    # An answer there is told as it is with one notebook: with two more of those scans by the
    # other, the four that are most like it are still of one pass, on lines 24 to 28.
    mine, now = (
        format_answer(blame_answer(some, sources, [view(230)], files)).partition("\n\nThose out")
        for some in (known, both)
    )
    assert mine[0] == now[0] and " 4  24-28  5-6\n" in now[0]
    assert all(f"{name}.txt\n    placed by the clock" in now[2] for name in ("cccc", "otra"))


def test_a_source_that_says_nothing_but_who_gave_the_walk_is_none_to_look_for(tmp_path, three):
    # As a merge leaves one of a map from before there were sources, with somebody's name on it.
    known = fingerprints(blocks=1)
    source = replace(untold("", known), given_by=("Ana",), replaced=None)
    known = [replace(one, source=source.name) for one in known]
    said = format_map_blame("mapa.jsonl", blame_map(known, {source.name: source}))
    assert (
        "    given by Ana\n"
        "    the map does not say where it came from, which --map-upgrade finds out\n"
    ) in said
    assert "how it was placed" not in said and "\n    log " not in said
    # Nor is any log that has the walk said to be the one, though one is at hand.
    mapa, folder = three
    known, _, files = of(mapa, folder)
    own = [one for one in known if THIRD in one.outing]
    source = untold(THIRD, own)
    own = [replace(one, source=source.name) for one in own]
    for some in ({}, {source.name: source}):
        blame = blame_stretches(own, some, "03", files)
        assert [one.lines for one in blame.stretches[0].passes] == [None]


# --- a street of it ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "street", "stretch"),
    [
        ("Carlos María Solari", True, True),
        ("SOLARI", True, True),
        ("maria sol", True, True),  # as it is said, and cut short
        ("solari, carlos", True, True),
        ("olari", False, False),  # a word is told by how it begins
        ("puig", False, True),
        ("solari puig", False, True),
        ("puig varela", False, True),
        ("puig rivera", False, False),
        ("...", False, False),
        ("", False, False),
    ],
)
def test_a_street_is_called_by_the_words_that_begin_its_name(words, street, stretch):
    place = Place("Carlos P. Puig y Carlos María Solari", "Carlos María Solari y Varela", 0.5)
    assert called(place, words) == (street, stretch)


def test_marks_that_are_no_corners_of_one_street_are_called_by_their_names():
    place = Place("Plaza", "Kiosco de\x1b[2J Ana", 0.5)
    assert called(place, "plaza") == (False, True)
    assert stretch_called(place) == '"Plaza" to "Kiosco de\\x1b[2J Ana"'


@pytest.mark.parametrize("way", ["east", "north", "nowhere"])
def test_the_blocks_of_a_street_come_in_the_order_that_somebody_going_down_it_would(way):
    # They are walked in another order, and the map has them in that one. With no coordinates
    # it is the only one there is. And no street is so straight that it is not a little further
    # to one side at each block, which is not the way that it goes.
    def where(metres):
        aside = 2 * (metres // 100 % 2)
        return {
            "east": spot(metres, aside),
            "north": (-34.9 + metres * SOUTH_OF_IT, -56.2 - aside * EAST_ALONG_IT),
            "nowhere": None,
        }[way]

    bare = range(9) if way == "nowhere" else ()
    known = fingerprints(blocks=9, where=where, bare=bare)
    order = [4, 0, 8, 2, 6, 1, 3, 7, 5]
    known.sort(key=lambda one: order.index(int(one.place.name_from[-1])))
    walked_so = [replace(one, time=at(number)) for number, one in enumerate(known)]
    blame = blame_stretches(walked_so, {}, "real", Files([]))
    said = [int(one.place.name_from[-1]) for one in blame.stretches]
    assert said == (order if way == "nowhere" else sorted(order))


def test_a_street_is_told_from_the_ones_that_cross_it():
    # A block of another that begins at it has its name as well, in the one of its corner.
    def down(name_from, name_to):
        return [
            replace(
                one, walk=name_from, place=replace(one.place, name_from=name_from, name_to=name_to)
            )
            for one in fingerprints(blocks=1)
        ]

    known = [*down("Rivera y 07", "Rivera y 08"), *down("01 y Real", "01 y Otra"), *fingerprints(2)]

    def asked(words):
        blame = blame_stretches(known, {}, words, Files([]))
        return [stretch_called(one.place) for one in blame.stretches]

    assert asked("real") == ["Real, 00 to 01", "Real, 01 to 02"]
    assert asked("01") == ["01, Real to Otra"]
    # No street in it is called this one, and it is the block that begins or ends there.
    assert asked("otra") == ["01, Real to Otra"]
    # Of more than one, each after the other, and not as they were walked.
    assert asked("r") == ["Real, 00 to 01", "Real, 01 to 02", "Rivera, 07 to 08"]


def test_a_corner_is_the_stretches_that_begin_or_end_at_it(three):
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    blame = blame_stretches(known, sources, "real 01", files)
    assert [one.place.name_from for one in blame.stretches] == ["Real y 00", "Real y 01"]
    assert len(blame.outings) == 3
    # Only the outings that have been there are said.
    blame = blame_stretches(known, sources, "03", files)
    assert [one.place.name_from for one in blame.stretches] == ["Real y 02"]
    assert [THIRD in one.name for one in blame.outings] == [True]
    assert blame_stretches(known, sources, "rivera", files).stretches == ()


def test_every_pass_down_a_street_is_told_with_its_lines(three, monkeypatch):
    mapa, folder = three
    monkeypatch.chdir(folder.parent)
    said = format_stretches(blame_stretches(*of(mapa)[:2], "real", Files([folder])))
    assert (
        said
        == """\
Real, 00 to 01, 100 m:
  outing    when                             from  scans  log    notebook
  aaaa1111  2026-09-05 17:00:00 to 17:00:45  00       10  2-12   3-4
  bbbb2222  2026-10-05 17:00:50 to 17:01:40  01       11  23-45  4-5
  cccc3333  2026-11-04 17:00:00 to 17:00:45  00       10  2-12   3-4

Real, 01 to 02, 100 m:
  outing    when                             from  scans  log    notebook
  aaaa1111  2026-09-05 17:00:50 to 17:01:40  01       11  13-24  4-5
  bbbb2222  2026-10-05 17:00:00 to 17:00:45  02       10  2-22   3-4
  cccc3333  2026-11-04 17:00:50 to 17:01:35  01       10  13-23  4-5

Real, 02 to 03, 100 m:
  outing    when                             from  scans  log    notebook
  cccc3333  2026-11-04 17:01:40 to 17:02:30  02       11  24-35  5-6

Those outings:
  aaaa1111, 2026-09-05 17:00:00 to 17:01:40
    walked by Ana
    log       paseos/aaaa.jsonl
    notebook  paseos/aaaa.txt
    placed by the clock
    recorded with iwlwifi 1234:5678 with firmware fw-77, en la mochila
  bbbb2222, 2026-10-05 17:00:00 to 17:01:40
    log       paseos/bbbb.jsonl
    notebook  paseos/bbbb.txt
    placed by the clock
  cccc3333, 2026-11-04 17:00:00 to 17:02:30
    log       paseos/cccc.jsonl
    notebook  paseos/cccc.txt
    placed by the clock"""
    )


def test_each_scan_of_a_pass_is_told_with_its_line_and_what_others_heard_for_it(three):
    mapa, folder = three
    said = format_stretches(blame_stretches(*of(mapa)[:2], "00", Files([folder])), scans=True)
    assert (
        """\
  aaaa1111  2026-09-05 17:00:00 to 17:00:45  00       10  2-12   3-4
      time      along  line  networks  heard earlier
      17:00:00     0%  2            2
      17:00:05    10%  4            3  1, on 2
      17:00:10    20%  5            3  1, on 2
      17:00:15    30%  6            4
      17:00:20    40%  7            4  2, on 6
"""
        in said
    )
    # Of two cards, a line to each, and nothing that either had not listened for.
    assert (
        """\
      time      along  line   networks
      17:00:50   100%  23-24         4
      17:00:55    90%  26-27         4
"""
        in said
    )
    assert "The ones heard earlier are those of its networks that are on a channel" in said
    two_cards = blame_stretches(
        [one for one in read_map(mapa) if SECOND in one.outing],
        read_sources(mapa),
        "real",
        Files([folder]),
    )
    # And where nothing was heard earlier there is nothing to explain of it.
    assert "earlier" not in format_stretches(two_cards, scans=True)


def test_a_stretch_is_as_long_as_its_notebooks_have_it_between_them():
    # Each says it once. It was as long as it is to the one that went down it first.
    mine, theirs = fingerprints(blocks=1), fingerprints(blocks=1, outing="otra", days=3)[:2]
    theirs = [replace(one, place=replace(one.place, length_m=120.0)) for one in theirs]
    for known in ([*mine, *theirs], [*theirs, *mine]):
        report = format_stretches(blame_stretches(known, {}, "real", Files([])))
        assert report.startswith("Real, 00 to 01, 110 m:\n")
    # Nothing is said of one that no notebook says it of, nor of a stop, which goes nowhere.
    unsaid = [replace(one, place=replace(one.place, length_m=None)) for one in mine]
    stop = replace(mine[0], place=Place("Real y 00", "Real y 00", 0.0, *spot(0), 0.0))
    for known, title in ((unsaid, "Real, 00 to 01:"), ([stop], 'a stop at "Real y 00":')):
        report = format_stretches(blame_stretches(known, {}, "real", Files([])))
        assert report.startswith(f"{title}\n")


def test_how_far_apart_two_places_are():
    here = Place("Real y 00", "Real y 01", 0.2, *spot(20), 100.0)
    there = replace(here, fraction=0.5, lat=spot(50)[0], lon=spot(50)[1])
    assert away_m(here, there) == pytest.approx(30, abs=0.1)
    # Along the stretch where the map has no coordinates for them, if it says how long it is.
    bare = replace(here, lat=None, lon=None)
    assert away_m(bare, there) == pytest.approx(30)
    # Whichever of the two says it: one map had two places where the other had one.
    unsaid = replace(bare, length_m=None)
    assert away_m(unsaid, there) == away_m(there, unsaid) == pytest.approx(30)
    assert away_m(unsaid, replace(unsaid, fraction=0.5)) is None
    assert away_m(bare, replace(there, name_to="Real y 02")) is None


def test_a_pass_between_marks_that_are_no_corners_is_told_from_the_one_it_left():
    # Past midnight, and a scan by itself after that, which went nobody knows which way.
    marks = Place("Plaza", "Kiosco de\x1b[2J Ana", 0.5)
    known = [
        replace(one, time=at(7 * 3600 - 30 + second), place=replace(marks, fraction=second / 60))
        for second, one in zip(range(0, 60, 15), fingerprints(blocks=1), strict=False)
    ]
    known.append(replace(known[0], walk="otra", time=at(7 * 3600 + 90)))
    report = format_stretches(blame_stretches(known, {}, "ana", Files([])))
    title, _, first, second, *_ = report.splitlines()
    assert title == '"Plaza" to "Kiosco de\\x1b[2J Ana":'
    assert unwrapped(first) == "before 2026-09-05 23:59:30 to 09-06 00:00:15 Plaza 4"
    assert unwrapped(second) == "before 2026-09-06 00:01:30 1"
    back = [replace(one, place=replace(marks, fraction=1 - one.place.fraction)) for one in known]
    report = format_stretches(blame_stretches(back, {}, "ana", Files([])))
    assert "00:00:15  Kiosco de\\x1b[2J Ana  " in report


# --- an answer -----------------------------------------------------------------------

WAYS = [
    {},
    {"sequence": "path"},
    {"by_signal": True},
    {"by_rarity": False},
    {"along": "matches"},
    {"sequence": "path", "by_signal": True, "by_rarity": False, "along": "matches"},
]


@pytest.mark.parametrize("ways", WAYS, ids=lambda ways: "+".join(ways) or "as it comes")
def test_the_answer_that_is_explained_is_the_one_that_was_given(three, ways):
    # And what it is explained by is what gave it: the looks that chose the stretch, and the
    # answer there is once an outing is taken out of the map.
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    by = {key: ways[key] for key in ("by_signal", "by_rarity") if key in ways}
    for metres in (8, 95, 130, 205, 260):
        scans = [view(metres - back) for back in (20, 10, 0)]
        blame = blame_answer(known, sources, scans, files, **ways)
        assert blame.found == located(known, scans, **ways) and blame.found is not None
        looks = looks_at(known, scans[-1], **by)
        witnesses = [*blame.there, *blame.elsewhere]
        assert sorted((one.alike, one.part.lines) for one in witnesses) == sorted(
            (look.score, one.part.lines)
            for look in looks
            for one in witnesses
            if one.part.fingerprints == tuple(each for _, each in look.scans)
        )
        assert len(witnesses) == len(looks)
        assert {one.part.place.key for one in blame.there} == {blame.found.place.key}
        assert blame.found.place.key not in {one.part.place.key for one in blame.elsewhere}
        assert blame.by_levels == (ways.get("along") != "matches")
        # And the part of it that each outing has, of the fit at that very point or of the looks.
        parts: Counter[str] = Counter()
        if blame.by_levels:
            levels = Levels.of(known, by.get("by_rarity", True))
            for part, one in levels.shares(blame.found.place, scans[-1]):
                parts[one.outing] += part
        else:
            for one in blame.there:
                parts[one.part.outing] += one.alike
        whole = sum(part for part in parts.values() if part > 0)
        own = {who: part / whole for who, part in parts.items() if part > 0}
        assert dict(blame.shares) == pytest.approx(own) and isclose(sum(own.values()), 1.0)
        assert [share for _, share in blame.shares] == sorted(own.values(), reverse=True)
        assert {one.outing for one in blame.without} >= {one.part.outing for one in blame.there}
        for one in blame.without:
            rest = [each for each in known if each.outing != one.outing]
            assert one.found == located(rest, scans, **ways)


def test_what_an_answer_rests_on_is_told_with_the_lines_of_it(three, monkeypatch):
    mapa, folder = three
    monkeypatch.chdir(folder)
    known, sources, files = of(mapa, folder)
    answer = blame_answer(known, sources, [view(230)], files)
    there, elsewhere, rest = format_answer(answer).split("\n\n", 2)
    whole = """\
The passes most like the scan, down that stretch:
  alike  best  outing    when                             from  scans  log    notebook
    76%  100%  cccc3333  2026-11-04 17:01:40 to 17:01:55  02        4  24-28  5-6"""
    assert there == whole
    title, heads, *rows = elsewhere.splitlines()
    assert title == "The ones down others:"
    # Those say of which stretch they are, and the ones before are of the one of the answer.
    assert heads == f"{whole.splitlines()[1]}  stretch"
    assert [row.split() for row in rows] == [
        "30% 42% bbbb2222 2026-10-05 17:00:00 to 17:00:15 02 4 2-10 3-4 Real, 01 to 02".split(),
        "25% 42% aaaa1111 2026-09-05 17:01:25 to 17:01:40 01 4 21-24 4-5 Real, 01 to 02".split(),
    ]
    whole = """\
A pass is told by the few seconds of it that are the most like the scan, which are the
scans counted here. Alike is how alike those are on average, which is what the stretch is
chosen by, and best the most alike of them.

How far along it is comes from cccc3333 alone.
Without cccc3333 it would be at the corner of "Real y 02", 34 m away.

Those outings:
  aaaa1111, 2026-09-05 17:00:00 to 17:01:40
    walked by Ana
    log       aaaa.jsonl
    notebook  aaaa.txt
    placed by the clock
    recorded with iwlwifi 1234:5678 with firmware fw-77, en la mochila
  bbbb2222, 2026-10-05 17:00:00 to 17:01:40
    log       bbbb.jsonl
    notebook  bbbb.txt
    placed by the clock
  cccc3333, 2026-11-04 17:00:00 to 17:02:30
    log       cccc.jsonl
    notebook  cccc.txt
    placed by the clock"""
    assert rest == whole
    said = format_answer(answer, scans=True)
    assert (
        """\
      time      along  alike  line  networks  heard earlier
      17:01:40     0%    42%  24           4  2, on 22
      17:01:45    10%    80%  26           4
"""
        in said
    )
    # Asked for by the matches, that is what it says it goes by.
    said = format_answer(blame_answer(known, sources, [view(130)], files, along="matches"))
    assert re.search(r"How far .* and 3\d% from \w{8}, by how alike each was\. ", unwrapped(said))


def test_an_outing_that_says_the_same_as_another_can_go(three):
    # Half of the answer is of each, and it is the same without either. How much of an answer
    # is of an outing is not how much would change without it.
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    twice = [one for one in known if FIRST in one.outing or THIRD in one.outing]
    twice = [one for one in twice if one.place.name_from != "Real y 02"]
    third = [one for one in twice if THIRD in one.outing]
    same = [replace(one, outing="otra", walk=f"otra{one.walk[-2:]}", source="") for one in third]
    blame = blame_answer([*third, *same], sources, [view(60)], files)
    assert [round(share, 2) for _, share in blame.shares] == [0.5, 0.5]
    assert [one.away_m for one in blame.without] == [pytest.approx(0, abs=1e-6)] * 2
    # Without either of them, that is, and not without the two.
    first, second = (called_short(one.outing) for one in blame.without)
    assert {first, second} == {"cccc3333", "otra"}
    report = format_answer(blame)
    assert f"\nWithout {first}, or without {second} it would be the same.\n\nThose" in report


def every_day(days):
    """What is said of an answer on a street that somebody went down once a day for so many
    days, and heard the same every time."""
    known = [one for day in range(days) for one in fingerprints(2, f"dia-{day:03d}")]
    return blame_answer(known, {}, [view(130)], Files([]))


def how_far_along(blame):
    """The sentence of a report that says how much of where an answer is comes from each."""
    report = unwrapped(format_answer(blame))
    return re.search(r"How far along it is comes (.*?)\. ", report)[1]


@pytest.mark.parametrize(
    ("days", "each", "others"),
    [
        (5, "20%", None),
        (6, "17%", "17% from 1 other"),
        (40, "2%", "88% from 35 others"),
    ],
)
def test_the_outings_with_the_most_of_an_answer_are_the_ones_named(days, each, others):
    # And it is only those that the map is asked again without, with the ones that heard it the
    # most like the scan: each time is as long as the answer took.
    blame = every_day(days)
    assert len(blame.shares) == days
    said = [f"{each} from dia-{day:03d}" for day in range(5)] + ([] if others is None else [others])
    *most, last = said
    assert how_far_along(blame) == f"{', '.join(most)} and {last}, by the levels they heard there"
    assert [one.outing for one in blame.without] == [f"dia-{day:03d}" for day in range(5)]
    assert [one.name for one in blame.outings] == [one.outing for one in blame.without]


def test_with_no_outing_that_has_enough_of_an_answer_one_is_named_all_the_same():
    # Of a hundred and thirty none has a hundredth of it, and it was the end of the report.
    blame = every_day(130)
    said = "1% from dia-000 and 99% from 129 others, by the levels they heard there"
    assert how_far_along(blame) == said
    assert unwrapped(format_answer(blame)).count("ithout dia-") == len(blame.without) == 5


def test_too_little_of_an_answer_is_not_worth_a_word():
    blame = replace(every_day(3), without=())
    alone = replace(blame, shares=(("a", 0.995), ("b", 0.005)))
    assert how_far_along(alone) == "from a alone"
    # Neither of the last two is worth one by itself, and the two of them together are.
    both = replace(blame, shares=(("a", 0.985), ("b", 0.009), ("c", 0.006)))
    said = "98% from a and 2% from 2 others, by the levels they heard there"
    assert how_far_along(both) == said


def test_an_outing_that_heard_nothing_of_a_scan_has_no_part_in_its_answer():
    # It went down the same block, and what it heard there is gone, or was of another band.
    other = [
        replace(
            one,
            outing="otra",
            walk="otra",
            networks=[
                replace(each, ssid="S", bssid=f"06{each.bssid[2:]}") for each in one.networks
            ],
        )
        for one in fingerprints(blocks=2)
    ]
    known = [one for day in range(6) for one in fingerprints(2, f"dia-{day:03d}")]
    blame = blame_answer([*other, *known], {}, [view(130)], Files([]))
    assert len(blame.shares) == 6 and "otra" not in dict(blame.shares)
    assert how_far_along(blame).endswith(" and 17% from 1 other, by the levels they heard there")


def test_an_answer_that_moves_by_less_than_can_be_told_is_the_same():
    blame = every_day(2)
    first, second = blame.without
    here, there = replace(first, away_m=0.4), replace(second, away_m=0.6)
    report = unwrapped(format_answer(replace(blame, without=(here, there))))
    assert "% of the way, 1 m away. Without dia-000 it would be the same. Those" in report
    # And so is one that the pace of a run moves by less than that.
    place = blame.found.place
    for metres, said in ((0.4, False), (0.6, True)):
        kept = replace(blame.found, place=replace(place, lat=place.lat + metres * SOUTH_OF_IT))
        assert ("then moved the answer 1 m." in format_answer(blame, kept=kept)) is said


def test_the_name_of_an_outing_is_told_in_one_piece_however_long_it_is():
    long = "una-vuelta-por-el-barrio-" * 5
    blame = replace(every_day(2), shares=((long, 1.0),), without=())
    assert len(long) > 90 and f"\n{long}\nalone." in format_answer(blame)


def test_how_many_metres_is_on_the_line_that_says_metres():
    # Wherever the end of the line comes, which is by how long the names before it are.
    blame = every_day(2)
    for long in range(1, 90):
        there = replace(blame.without[0], outing="x" * long, away_m=8.0)
        report = format_answer(replace(blame, without=(there,)))
        assert re.search(r"[ \n]8 m[ \n]away\.\n", report), long


def test_what_changes_without_an_outing_is_told_before_what_does_not():
    blame = every_day(3)
    first, second, third = blame.without
    gone = replace(second, found=None, away_m=None)
    report = unwrapped(format_answer(replace(blame, without=(first, gone, third))))
    assert (
        " Without dia-001 nothing on the map would be like the scan. "
        "Without dia-000, or without dia-002 it would be the same. Those outings: "
    ) in report


def test_without_the_only_outing_there_is_no_map_to_ask(three):
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    only = [one for one in known if THIRD in one.outing]
    blame = blame_answer(only, sources, [view(130)], files)
    assert blame.without == ()
    said = format_answer(blame)
    assert "How far along it is comes from cccc3333 alone.\n\nThose outings:" in said


def test_an_answer_that_rests_on_one_outing_is_nothing_without_it():
    # The other has been somewhere else, and has no network in common with this.
    known = fingerprints(blocks=1)
    far = [
        replace(one, outing="lejos", walk=f"lejos#{one.place.name_from[-2:]}")
        for one in fingerprints(blocks=12)
        if one.place.name_from == "Real y 11"
    ]
    scan = InView(list(map(network_from_json, in_view(50))))
    blame = blame_answer([*known, *far], {}, [scan], Files([]))
    (one,) = blame.without
    assert one.found is None is one.away_m
    assert "Without before nothing on the map would be like the scan." in format_answer(blame)


def test_an_answer_without_a_walk_is_of_the_map_that_never_had_it():
    # Of the one that has no coordinates nobody knows where it was without the other, and that went
    # on saying it once it was out. So the answer was told to be the same without either.
    silent, placed = fingerprints(2, "antes", bare=range(2)), fingerprints(2, "otra", days=2)
    blame = blame_answer(as_one([*silent, *placed]), {}, [view(130)], Files([]))
    without = {one.outing: one for one in blame.without}
    assert without["antes"].found.place.coordinates is not None
    assert without["otra"].found.place == replace(blame.found.place, lat=None, lon=None)
    assert all(one.away_m == pytest.approx(0, abs=1e-6) for one in without.values())
    # With somebody else who has one corner more, and calls the rest otherwise, it is still told in
    # the words of the map: without either of them, by the names and the corners that the two give.
    longer = [
        replace(
            one,
            outing="otra",
            walk="otra",
            place=replace(
                one.place,
                name_from="01 y Real",
                name_to="03 y Real",
                fraction=(one.place.fraction + (one.place.name_from == "Real y 02")) / 2,
                length_m=200.0,
            ),
        )
        for one in fingerprints(3, days=2)
        if one.place.name_from != "Real y 00"
    ]
    known = as_one([*fingerprints(3, "antes"), *longer])
    blame = blame_answer(known, {}, [view(130)], Files([]))
    assert blame.found.place.stretch == ("Real y 01", "Real y 02")
    assert [one.found.place.stretch for one in blame.without] == [blame.found.place.stretch] * 2
    assert all(one.away_m < 15 for one in blame.without)
    said = unwrapped(format_answer(blame))
    assert "y Real" not in said and "otra" in said
    # And of the fingerprints of a map that somebody has in a list of their own the same is said.
    assert blame_answer([*known], {}, [view(130)], Files([])) == blame


def test_with_no_answer_the_nearest_to_one_are_told(three):
    # Half of what is in view is of this place and the other half of none: enough to be told
    # what it is like, and not to say where.
    mapa, folder = three
    known, sources, files = of(mapa, folder)
    strange = [
        replace(one, bssid=f"0a:00:00:00:{number:02x}:{one.bssid[-2:]}")
        for number in range(8)
        for one in view(130)
    ]
    scan = InView([*view(130), *strange], frozenset({2412, 5180}))
    assert located(known, [scan]) is None
    blame = blame_answer(known, sources, [scan], files)
    assert blame.found is None and blame.there == blame.without == blame.shares == ()
    assert len(blame.elsewhere) == 5 and blame.elsewhere[0].part.lines == (13, 17)
    said = format_answer(blame)
    assert said.startswith("The passes most like the scan, none of them enough to go by:\n  alike")
    assert "Real, 01 to 02" in said and "How far along" not in said
    # And one with nothing of the map in it is like none of it.
    blame = blame_answer(known, sources, [InView(strange)], files)
    assert blame.elsewhere == blame.outings == ()
    assert format_answer(blame) == "Nothing on the map heard any network that is in view."


# --- an answer of a run ----------------------------------------------------------------


def gone_through(tmp_path, hearing=lambda second: 2.0 * second, seconds=60, every=5, **options):
    """A walk that heard what there is `hearing(second)` metres down the street, on a map of
    that street from some days before, and its records."""
    records = records_for_outing(read_log(run_log(tmp_path, hearing, seconds, every=every)))
    return Rerun(fingerprints(), records, **options), records


def test_the_answer_of_a_run_is_explained_by_the_scans_it_was_worked_out_of(tmp_path):
    # At every scan of it. That is the answer before it was kept to the pace, which is no
    # doing of the map, and the last scan is one that nobody could have walked to by then.
    def hearing(second):
        return 2.0 * second if second < 55 else 2.0 * second + 60

    rerun, _ = gone_through(tmp_path, hearing)
    alone, _ = gone_through(tmp_path, hearing, paced=False)
    for at_scan, moment in enumerate(alone.moments()):
        said = answer_in_run(rerun.again(rerun.ways), at_scan)
        assert (said.at, said.gave) == (at_scan, at_scan) and len(said.scans) == min(at_scan + 1, 4)
        blame = blame_answer(rerun.run.fingerprints, {}, said.scans, Files([]))
        assert blame.found == replace(moment.found, within_m=None)
    kept = said.moment.shown
    moved = away_m(kept.place, blame.found.place)
    assert moved > 1
    report = format_answer(blame, kept=kept)
    assert f"The pace of the run then moved the answer {moved:.0f} m.\n" in report
    assert "The pace" not in format_answer(blame, kept=blame.found)
    with pytest.raises(RunCheckError, match="the run has no scan 13"):
        answer_in_run(rerun.again(rerun.ways), 12)


def test_an_answer_that_is_held_is_explained_by_the_scan_that_gave_it(tmp_path):
    # From the second 30 on nothing is in view, and the answer of before is kept for a while.
    rerun, records = gone_through(tmp_path, lambda second: 2.0 * second if second < 30 else -900)
    held = answer_in_run(rerun, 7)
    assert held.moment.found is None and held.moment.shown is not None
    assert (held.at, held.gave) == (7, 5) and len(held.scans) == 4
    known = rerun.run.fingerprints
    assert blame_answer(known, {}, held.scans, Files([])).found.place.key == (
        held.moment.shown.place.key
    )
    said = format_run_answer(held, records, "corrida.jsonl", "mapa.jsonl").splitlines()
    assert said[0] == "Scan 8 of corrida.jsonl, 2026-09-05 17:00:35, on its line 8:"
    assert said[1].startswith("You are ")
    assert "Nothing on the map looks like the last 2 scans: the answer before stays" in " ".join(
        said
    )
    # And once it is held no more there is none, and the scan itself is what there is to ask of.
    lost = answer_in_run(rerun.again(rerun.ways), 10)
    assert lost.moment.shown is None and lost.gave == 10
    said = format_run_answer(lost, records, "corrida.jsonl", "mapa.jsonl")
    assert "Not on the map: nothing in mapa.jsonl looks like what is in view." in said


def test_an_answer_that_is_not_enough_to_go_by_is_told_as_one(tmp_path):
    # The first scan that matches, after half a minute of ones that do not, finds nobody yet.
    rerun, records = gone_through(
        tmp_path, lambda second: -900 if second < 30 else 2.0 * second, every=2
    )
    said = answer_in_run(rerun, 15)
    assert said.moment.shown is None and said.moment.found is not None and said.gave == 15
    report = format_run_answer(said, records, "corrida.jsonl", "mapa.jsonl")
    assert re.search(
        r"\nNot on the map: .*, not enough to go by\n  The last 15 seconds match", report
    )


def test_a_scan_that_no_card_could_make_has_no_answer_to_explain(tmp_path):
    log = run_log(tmp_path, lambda second: 2.0 * second, 30, every=5)
    rows = log.read_text(encoding="utf-8").splitlines()
    failed = {"time": at(12).isoformat(), "event": "scan_failed", "outing": "o1", "cycle": 9}
    rows[3:3] = ["", json.dumps({**failed, "reason": "Wi-Fi is \x1b[2J off"})]
    log.write_text("\n".join(rows) + "\n", encoding="utf-8")
    records = records_for_outing(read_log(log))
    said = answer_in_run(Rerun(fingerprints(), records), 3)
    assert said == RunAnswer(3, 3, said.moment, ()) and said.moment.blocked
    assert format_run_answer(said, records, "corrida.jsonl", "mapa.jsonl").splitlines() == [
        "Scan 4 of corrida.jsonl, 2026-09-05 17:00:12, on its line 5:",
        "No card could scan: Wi-Fi is \\x1b[2J off",
    ]
    # The scan after it was made with the ones before it all the same.
    assert len(answer_in_run(Rerun(fingerprints(), records), 4).scans) == 4


# --- which datasets have it ----------------------------------------------------------


@pytest.fixture
def packaged(tmp_path, monkeypatch):
    """A map of one walk by its notebook, along the streets of a file and where a GPS was, those
    four files, and a way to put them in a dataset in the folder that somebody is in."""
    monkeypatch.chdir(tmp_path)
    log, note, streets, track = files_of_a_walk(tmp_path / "paseo")
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note, streets=read_streets(streets), gps=GpsTrack(track, True))
    given = {"notebook": note, "streets": streets, "gps": track}

    def package(folder, *what, source=log, **said):
        dataset.create(source, Path(folder), **{one: given[one] for one in what}, **said)
        return Path(folder)

    return mapa, (log, note, streets, track), package


def datasets_said(mapa, *folders):
    """What a report on a whole map says of the datasets there are in some folders."""
    blame = blame_map(read_map(mapa), read_sources(mapa), Datasets(folders or ["."]))
    said = format_map_blame("mapa.jsonl", blame).splitlines()
    return [row.removeprefix("    dataset   ") for row in said if row.startswith("    dataset ")]


CALLED = "walk.jsonl", "corners.txt"  # the files of the walk, in the guide


def put_right(note, second=40):
    """The notebook of that walk with its middle corner at another second."""
    copy = note.with_name(f"bien-{second}.txt")
    said = note.read_text(encoding="utf-8")
    assert "17:01:50 " in said
    copy.write_text(said.replace("17:01:50 ", f"17:01:{second} "), encoding="utf-8")
    return copy


def test_each_file_that_a_walk_came_from_is_told_with_the_dataset_that_has_it(packaged):
    mapa, _, package = packaged
    before = mapa.read_bytes()
    assert datasets_said(mapa) == []
    package("datasets/uno", "notebook", "streets", "gps", dataset_id="paseo-1")
    row = "paseo-1 1.0.0: log, notebook, streets and GPS track, in datasets/uno"
    assert datasets_said(mapa) == [row]
    # Under the files that it has, and before how each scan was placed by them.
    known, sources, files = of(mapa, Path())
    rows = f"    notebook  libreta.txt\n    dataset   {row}\n    placed by the clock, along the "
    said = format_map_blame("mapa.jsonl", blame_map(known, sources, files.datasets))
    assert f"\n    log       paseo.jsonl\n{rows}" in said
    # And in the reports on a street and on an answer. There is no other copy of the two files
    # here, so it is in the dataset that they are read.
    street = blame_stretches(known, sources, "a", files)
    answer = blame_answer(known, sources, [known[9].networks], files)
    rows = rows.replace("libreta.txt", "datasets/uno/notebook.txt")
    for said in (format_stretches(street), format_answer(answer)):
        assert f"\n    log       datasets/uno/outing.jsonl\n{rows}" in said
    first, *_ = street.stretches[0].passes
    assert first.lines == (3, 22) and first.between == (1, 2)
    # Which dataset it is, is not in the map, and whoever is given that is not told.
    assert mapa.read_bytes() == before and b"paseo-1" not in before


def test_of_a_dataset_it_is_told_which_versions_have_a_walk_and_what_the_last_one_has(packaged):
    mapa, (log, note, *_), package = packaged
    first = package("datasets/v1.0", "notebook", dataset_id="paseo-1")
    second = package("datasets/v1.2", "streets", source=first, version="1.2.0")
    third = package("datasets/v1.9", source=second, version="1.9.0")
    # Of two that have the same of it both are told, since the map may be of either. Of the one
    # from before, which has less of it, nothing is.
    both = (
        "paseo-1 1.2.0 and 1.9.0: log, notebook and streets, in datasets/v1.2 and in datasets/v1.9"
    )
    assert datasets_said(mapa) == [both]
    # A corner is put right in a later version, and the map has the walk as it was. By their
    # letters 1.10 would be before 1.9.
    dataset.create(third, Path("datasets/v1.10"), notebook=put_right(note), version="1.10.0")
    late = "paseo-1 1.10.0: log, streets and another notebook, in datasets/v1.10"
    assert datasets_said(mapa) == [both, late]
    # Once the map has the walk by that one, the versions from before are nothing to it.
    add_to_map(mapa, log, put_right(note), instead=True)
    assert datasets_said(mapa) == ["paseo-1 1.10.0: log and notebook, in datasets/v1.10"]


def test_what_two_versions_have_between_them_is_told_of_the_two(packaged):
    # The notebook of the first and the streets of the last, since no version has both.
    mapa, (_, note, *_), package = packaged
    first = package("v1", "notebook", dataset_id="paseo-1")
    dataset.create(first, Path("v2"), notebook=put_right(note), version="2.0.0")
    package("v3", "streets", source=Path("v2"), version="3.0.0")
    assert datasets_said(mapa) == [
        "paseo-1 1.0.0: log and notebook, in v1",
        "paseo-1 3.0.0: log, streets and another notebook, in v3",
    ]
    # And of the last as well, where that has none of the two.
    crooked = note.with_name("otras.jsonl")
    crooked.write_text('{"street": "Z", "points": [[-34.9, -56.2], [-34.9, -56.1]]}\n')
    dataset.create(
        Path("v3"), Path("v4"), notebook=put_right(note, 30), streets=crooked, version="4.0.0"
    )
    assert datasets_said(mapa) == [
        "paseo-1 1.0.0: log and notebook, in v1",
        "paseo-1 3.0.0: log, streets and another notebook, in v3",
        "paseo-1 4.0.0: log, another notebook and other streets, in v4",
    ]


def test_every_dataset_of_a_walk_is_told_and_one_of_those_that_share_a_file_with_it(packaged):
    # Every walk of a town is placed along the same streets, and each dataset has a copy of them.
    mapa, (log, note, streets, _), package = packaged
    other = jsonl(log.with_name("otro.jsonl"), scans("bbbb2222" * 4))
    for name in ("otro-b", "otro-a"):
        dataset.create(
            other, Path(name), notebook=put_right(note), streets=streets, dataset_id=name
        )
    # That the notebook of another walk is another one is no news.
    assert datasets_said(mapa) == ["otro-a 1.0.0: streets, in otro-a"]
    package("zeta", "notebook", dataset_id="zeta")
    package("suelto")
    alone = f"outing-{digest(log)[:16]} 1.0.0: log, in suelto"
    assert datasets_said(mapa) == [
        "zeta 1.0.0: log and notebook, in zeta",
        alone,
        "otro-a 1.0.0: streets, in otro-a",
    ]
    # With the streets in one that is of the walk, nothing is left to look for in the others.
    package("zeta-2", "streets", source=Path("zeta"), version="1.0.1")
    assert datasets_said(mapa) == ["zeta 1.0.1: log, notebook and streets, in zeta-2", alone]


def test_a_dataset_is_known_by_what_is_in_it_and_by_no_name(packaged):
    # Every log that is packaged is called the same, and so is every notebook.
    mapa, (log, note, *_), package = packaged
    other = jsonl(log.with_name("otro.jsonl"), scans("bbbb2222" * 4))
    dataset.create(other, Path("otro"), notebook=put_right(note), dataset_id="otro", build=True)
    assert (Path("otro") / "outing.jsonl").is_file() and datasets_said(mapa) == []
    assert datasets_said(Path("otro/map.jsonl")) == ["otro 1.0.0: log and notebook, in otro"]
    # The log of this one went on after its map was made: of the dataset it is the notebook only.
    jsonl(log, [*scans(sweep="busy", os="Linux"), *scans(start=600)])
    package("mio", "notebook", dataset_id="mio")
    assert datasets_said(mapa) == ["mio 1.0.0: notebook, in mio"]


def test_a_walk_packaged_out_of_a_log_of_several_is_known_by_its_own_lines(packaged):
    # Which is how the map has it too, and not by the file, which goes on with the next walk.
    _, (log, note, *_), package = packaged
    jsonl(log, [*scans(), *scans("bbbb2222" * 4, start=600)])
    add_to_map("dos.jsonl", log, note, outing=NAME)
    package("uno", "notebook", dataset_id="paseo-1", outing=NAME)
    jsonl(log, [*scans(), *scans("bbbb2222" * 4, start=600), *scans("cccc3333" * 4, start=1200)])
    assert datasets_said(Path("dos.jsonl")) == ["paseo-1 1.0.0: log and notebook, in uno"]


def test_no_notebook_is_another_than_one_that_is_not_known(packaged):
    mapa, _, package = packaged
    package("uno", "notebook", "streets", dataset_id="paseo-1")
    known, sources, files = of(mapa, Path())
    ((name, source),) = sources.items()
    for placed, has in (
        (None, "log"),  # how it was placed is not known
        (replace(source.placed, notebook=FileRead()), "log and streets"),  # or by what notebook
    ):
        sources = {name: replace(source, placed=placed)}
        said = format_map_blame("mapa.jsonl", blame_map(known, sources, files.datasets))
        assert f"\n    dataset   paseo-1 1.0.0: {has}, in uno\n" in said


def test_a_map_that_is_that_of_a_dataset_says_so(packaged, monkeypatch):
    mapa, *_, package = packaged
    first = package("v1", "notebook", dataset_id="paseo-1", build=True)
    package("v2", source=first, version="1.1.0")  # with no map of its own
    known, sealed = map_as_read(first / "map.jsonl")
    sources = read_sources(first / "map.jsonl")

    def said(*about):
        """What comes between how much the map has and its first outing, on however many lines."""
        report = format_map_blame("map.jsonl", blame_map(known, sources, *about))
        before, outing, _ = report.partition("\n  3f9a2c1d, ")
        assert outing
        return " ".join(before.splitlines()[1:])

    assert said(Datasets(["."]), sealed) == "It is the map of dataset paseo-1 1.0.0, in v1."
    # As it is there, and nothing is said of one that has been added to since.
    for about in ((Datasets(["."]), map_as_read(mapa)[1]), (Datasets(["."]),), (Datasets(),)):
        assert said(*about) == ""
    # A copy of it is that version too, and whoever is in its folder is told that it is here.
    shutil.copytree(first, "copia")
    twice = "It is the map of dataset paseo-1 1.0.0, in copia and in v1."
    assert said(Datasets(["."]), sealed) == twice
    copy = Path("copia").resolve()
    monkeypatch.chdir(first)
    here = f"It is the map of dataset paseo-1 1.0.0, here and in {copy}."
    assert said(Datasets(["."]), sealed) == here


def test_the_guide_to_datasets_shows_what_is_said_of_two_versions_of_one(packaged, capsys):
    log, note = (Path(one).rename(name) for one, name in zip(packaged[1], CALLED, strict=False))
    add_to_map("map.jsonl", log, note)
    first, second = Path("datasets/survey-v1"), Path("datasets/survey-v1.1")
    dataset.create(log, first, notebook=note, dataset_id="survey")
    dataset.create(first, second, notebook=put_right(note), version="1.1.0")
    section = "From a map to its datasets", "datasets.md"
    (shown,) = shown_in_the_manual(*section)
    asked, put_in = shown_in_the_manual(*section, "sh")
    here = ["--map", "map.jsonl"]
    assert said_by(capsys, *here, *asked.split()[1:]).startswith(shown)
    # And what it says to do about it is what there is to do.
    said_by(capsys, *here, *put_in.split()[1:])
    assert datasets_said(Path("map.jsonl")) == [f"survey 1.1.0: log and notebook, in {second}"]


def fake(name, version, **files):
    """A version of a dataset with those files, each of them told by a word."""
    inventory = {f"{role}.x": {"role": role, "sha256": word} for role, word in files.items()}
    said = {"dataset_id": name, "dataset_version": version, "files": inventory}
    return Revision(Path(name) / version, said)


def test_whatever_datasets_there_are_no_file_is_left_out_and_nothing_untrue_is_said():
    # Against going through all of them. Every version of a dataset has the log of its walk, of
    # two that there are, and each of the other files is dealt out to it at random.
    random, rows_of_one = Random(7), Counter()
    rest = ("notebook", "streets", "gps")
    for _ in range(1500):
        at_hand, logs = Datasets(), {name: f"log-{random.randrange(2)}" for name in "abc"}
        for name, version in random.sample([(n, v) for n in "abc" for v in range(8, 12)], 7):
            has = {role: f"{role}-{random.randrange(3)}" for role in rest if random.random() < 0.7}
            at_hand.found.append(fake(name, f"1.{version}.0", log=logs[name], **has))
        wanted = {role: f"{role}-0" for role in ("log", *rest) if random.random() < 0.8}
        told = kept_in(wanted, at_hand)
        having = {
            (one.dataset, one.version): {what for what in wanted if one.file_of(wanted[what])}
            for one in at_hand.found
        }
        # Each row is true of each of its versions, and none of them is in two rows.
        for one in told:
            for each in one.versions:
                assert having[each.dataset, each.version] == set(one.files) != set()
                others = {what for what in wanted if what not in one.files and each.has_a(what)}
                assert set(one.others) == (others if "log" in one.files else set())
        every = [(each.dataset, each.version) for one in told for each in one.versions]
        assert len(every) == len(set(every))
        # What any of them has is told of one, and what a dataset of the walk has of that.
        found = {what for one in told for what in one.files}
        assert found == set().union(*having.values())
        own = {name for (name, _), has in having.items() if "log" in has}
        assert {one.dataset for one in told if "log" in one.files} == own
        for name in own:
            versions = {v: has for (n, v), has in having.items() if n == name and "log" in has}
            rows = [one for one in told if one.dataset == name and "log" in one.files]
            assert rows == sorted(rows, key=lambda one: one.newest)
            told_of = {each.version for one in rows for each in one.versions}
            most = max(map(len, versions.values()))
            assert (
                max((v for v, has in versions.items() if len(has) == most), key=numbers) in told_of
            )
            assert max(versions, key=numbers) in told_of
            rows_of_one[len(rows)] += 1
        # No dataset of another walk is told but for what those of this one do not have.
        ours = {what for one in told if "log" in one.files for what in one.files}
        assert all(set(one.files) - ours for one in told if "log" not in one.files)
    assert all(rows_of_one[many] > 50 for many in (1, 2, 3)), rows_of_one


def test_the_command_says_which_datasets_have_it_and_which_are_not_right(
    packaged, tmp_path, capsys, monkeypatch
):
    mapa, (_, note, *_), package = packaged
    kept = package("samples/uno", "notebook", "streets", "gps", dataset_id="paseo-1", build=True)
    asked = ["--map", mapa, "--dir", tmp_path / "paseo", "--map-blame"]
    row = "\n    dataset   paseo-1 1.0.0: log, notebook, streets and GPS track, in samples/uno\n"
    for words in ([], ["a"]):
        assert row in said_by(capsys, *asked, *words)
    here = InView(list(read_map(mapa)[9].networks), frozenset({2412, 5180}))
    monkeypatch.setattr(cli, "scan_now", lambda interfaces: here)
    assert row in said_by(capsys, "--voice", "none", "--locate", *asked)
    own = said_by(capsys, "--map", kept / "map.jsonl", "--map-blame")
    assert own.splitlines()[1] == "It is the map of dataset paseo-1 1.0.0, in samples/uno."
    # With the files of the walk nowhere else they are read there, and how many datasets were
    # looked in is said where a file is in none.
    note.unlink()
    out = said_by(capsys, *asked, "a")
    assert "    notebook  samples/uno/notebook.txt\n" in out and "Looked in" not in out
    (kept / "notebook.txt").write_text("17:00:10 A y B\n", encoding="utf-8")
    assert cli.main([str(one) for one in (*asked, "a")]) == 0
    out, err = capsys.readouterr()
    assert "    notebook  libreta.txt, not found\n" in out and row in out
    assert out.endswith(
        f"/paseo, {tmp_path} and the dataset there. --dir takes the folder of the logs.\n"
    )
    assert err == "note: samples/uno/notebook.txt: not the file that the manifest beside it says\n"
    # A manifest that is not right is that of no dataset, and is told, whatever is asked.
    for name in ("dos", "tres"):
        package(f"samples/{name}", dataset_id=name)
    manifest = kept / "manifest.json"
    manifest.write_text(manifest.read_text().replace("paseo-1", "paseo-9"))
    for flags in (asked, [*asked, "a"], ["--voice", "none", "--locate", *asked]):
        assert cli.main([str(one) for one in flags]) == 0
        out, err = capsys.readouterr()
        assert "\n    dataset   dos 1.0.0: log, in samples/dos\n    dataset   tres " in out
        assert (" and the 2 datasets there. --dir takes" in out) == (flags != asked)
        assert "paseo-9" not in out + err and err == (
            "note: samples/uno/manifest.json: manifest SHA-256 mismatch. So nothing is said to be "
            "of that dataset\n"
        )


# --- the command ---------------------------------------------------------------------


def test_the_command_says_what_a_map_is_made_of(three, capsys, monkeypatch):
    mapa, folder = three
    monkeypatch.chdir(folder)
    known, sources, files = of(mapa, folder)
    whole = format_map_blame(str(mapa), blame_map(known, sources))
    # Of the files that it is of it needs none: what they were is in the map.
    assert said_by(capsys, "--map", mapa, "--map-blame") == f"{whole}\n"
    street = blame_stretches(known, sources, "real 02", files)
    for words in (["real", "02"], ["REAL 02"]):
        out = said_by(capsys, "--map", mapa, "--map-blame", *words)
        assert out == f"{format_stretches(street)}\n"
    out = said_by(capsys, "--map", mapa, "--scans", "--map-blame", "real", "02")
    assert out == f"{format_stretches(street, scans=True)}\n"


def test_the_command_looks_for_the_files_where_they_are_kept(three, tmp_path, capsys, monkeypatch):
    mapa, folder = three
    empty = tmp_path / "vacia"
    empty.mkdir()
    monkeypatch.chdir(empty)
    blamed = ["--map", mapa, "--map-blame", "03"]
    out = said_by(capsys, *blamed, "--dir", empty)
    assert "    log       cccc.jsonl, not found\n    notebook  cccc.txt, not found\n" in out
    looked = f"\n\nLooked in {empty.resolve()}, {tmp_path.resolve()}. "
    assert out.endswith(f"{looked}--dir takes the folder of the logs.\n")
    out = said_by(capsys, *blamed, "--dir", folder)
    assert f"    log       {folder}/cccc.jsonl\n" in out and "Looked in" not in out
    # Beside the map is one of the places. And with only one of the two found, there is one
    # that is still to be looked for.
    (folder / "cccc.txt").rename(tmp_path / "libreta.txt")
    out = said_by(capsys, *blamed, "--dir", empty)
    assert "cccc.jsonl, not found\n" in out and f"    notebook  {tmp_path}/libreta.txt\n" in out
    assert "\n\nLooked in " in out
    (folder / "cccc.jsonl").rename(tmp_path / "otro nombre.jsonl")
    out = said_by(capsys, *blamed, "--dir", empty)
    assert f"    log       {tmp_path}/otro nombre.jsonl\n" in out and "Looked in" not in out


def test_the_command_says_what_it_cannot_do(three, tmp_path, capsys):
    mapa, _ = three
    err = said_by(capsys, "--map", tmp_path / "nada.jsonl", "--map-blame", status=1)
    assert "nada.jsonl: no such map. --map-add builds one" in err
    err = said_by(capsys, "--map", tmp_path, "--map-blame", status=1)
    assert err.startswith("error: ") and str(tmp_path) in err  # it is a folder
    err = said_by(capsys, "--map", mapa, "--map-blame", "rivera\x1b[2J", status=1)
    assert err == (
        f'error: {mapa} has no street called "rivera\\x1b[2J", and no corner. --map-blame by '
        "itself says which it has\n"
    )
    # The map is the one of --map, and somebody will give it here.
    err = said_by(capsys, "--map-blame", mapa, status=1)
    assert err.startswith(f"error: {mapa}: that is a map, and the one to ask about is given with")


def test_a_word_that_something_here_is_called_by_is_still_a_word(
    three,
    tmp_path,
    capsys,
    monkeypatch,
    no_pipe_is_opened,
):
    # It is only looked at to see whether somebody gave the map where the words go.
    mapa, folder = three
    monkeypatch.chdir(tmp_path)
    os.mkfifo(tmp_path / "Real")
    (tmp_path / "02").mkdir()
    (tmp_path / "y").write_text("nada\n", encoding="utf-8")
    out = said_by(capsys, "--map", mapa, "--dir", folder, "--map-blame", "Real", "y", "02")
    assert out.count("Real, 0") == 2 and "Looked in" not in out
    err = said_by(capsys, "--map", mapa, "--map-blame", mapa.name, "Real", status=1)
    assert 'has no street called "mapa.jsonl Real"' in err


def test_the_command_explains_the_answer_that_it_gives(three, capsys, monkeypatch):
    mapa, folder = three
    monkeypatch.chdir(folder)
    walked(folder, "dddd4444" * 4, 90, [0, 1, 2])
    located_so = ["--voice", "none", "--map", mapa, "--locate", "dddd.jsonl"]
    plain = said_by(capsys, *located_so)
    out = said_by(capsys, *located_so, "--map-blame")
    assert out.startswith(plain) and plain.startswith("You are ")
    assert "How far along it is comes " in unwrapped(out) and "found itself" not in out
    assert "Those outings:\n  aaaa1111, " in out and "dddd4444" not in out
    # In the ways that the answer was asked for in, and with the scans that it rests on.
    out = said_by(capsys, *located_so, "--along", "matches", "--scans", "--map-blame")
    assert "by how alike each was." in unwrapped(out) and "\n      time      along  alike  " in out
    # A walk that is in the map finds itself, and every number of it is of that.
    out = said_by(capsys, *located_so[:-1], "cccc.jsonl", "--map-blame")
    assert (
        "\n  Its walk is in the map, so it found itself. With --at it is left out of it.\n" in out
    )
    assert " 100%  cccc3333  " in out


def test_a_scan_of_now_is_explained_as_well(three, capsys, monkeypatch):
    mapa, folder = three
    monkeypatch.chdir(folder)
    monkeypatch.setattr(cli, "scan_now", lambda interfaces: view(230))
    out = said_by(capsys, "--voice", "none", "--map", mapa, "--locate", "--map-blame")
    known, sources, files = of(mapa, folder)
    assert out.endswith(f"\n\n{format_answer(blame_answer(known, sources, [view(230)], files))}\n")
    assert out.startswith("You are between ") and "found itself" not in out


def test_the_command_says_what_a_run_said_after_a_scan_of_it(three, capsys, monkeypatch):
    # The walk is in the map, and is left out of it as it is for a run gone through again.
    mapa, folder = three
    monkeypatch.chdir(folder)
    asked = ["--voice", "none", "--map", mapa, "--locate", "cccc.jsonl", "--at"]
    known, sources, files = of(mapa, folder)
    records = read_log("cccc.jsonl")
    for said, at_scan in (("5", 4), ("17:00:20", 4), ("17:00:23", 4), ("31", 30)):
        answer = answer_in_run(Rerun(known, records), at_scan)
        plain = format_run_answer(answer, records, "cccc.jsonl", mapa)
        assert said_by(capsys, *asked, said) == f"{plain}\n"
    assert plain.startswith("Scan 31 of cccc.jsonl, 2026-11-04 17:02:30, on its line 35:\n")
    answer = answer_in_run(Rerun(known, records), 4)
    without = [one for one in known if THIRD not in one.outing]
    out = said_by(capsys, *asked, "5", "--map-blame")
    blame = blame_answer(without, sources, answer.scans, files)
    assert out.endswith(f"\n\n{format_answer(blame, kept=answer.moment.shown)}\n")
    assert THIRD[:8] not in out
    err = said_by(capsys, *asked, "32", status=1)
    assert err == "error: 32: the walk has scans 1 to 31\n"


def test_an_answer_of_a_run_is_set_against_a_gps_where_there_is_one(three, capsys, monkeypatch):
    mapa, folder = three
    monkeypatch.chdir(folder)
    start = 86400 * 60
    legs = [(start - 10, spot(0, 12)), (start + 60, spot(120, 12)), (start + 160, spot(320, 300))]
    gps(folder, route(legs))
    asked = ["--voice", "none", "--map", mapa, "--locate", "cccc.jsonl", "--gps", "gps.jsonl"]
    out = said_by(capsys, *asked, "--at", "10")
    assert re.search(r"\n  The GPS was 1\d m from there\n$", out)
    # The third block is only in the walk itself, and off what the rest of the map has.
    out = said_by(capsys, *asked, "--at", "31")
    assert re.search(r"\n  The GPS had you 2\d\d m from the nearest block of the map\n$", out)
    # An answer that is not where somebody was is told so, and that they were off the map.
    gps(folder, route([(start - 10, spot(0, 300)), (start + 160, spot(320, 300))]))
    out = said_by(capsys, *asked, "--at", "10")
    assert re.search(
        r"\n  The GPS was 3\d\d m from there\n"
        r"  The GPS had you 3\d\d m from the nearest block of the map\n$",
        out,
    )
    (folder / "gps.jsonl").write_text(json.dumps(route(legs)[0]) + "\n", encoding="utf-8")
    out = said_by(capsys, *asked, "--at", "10")
    assert "\n  Not set against the GPS: " in out


def test_what_is_held_is_explained_by_the_scan_that_gave_it(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_map("mapa.jsonl", fingerprints())
    run_log(tmp_path, lambda second: 2.0 * second if second < 30 else -900, 60, every=5)
    asked = ["--voice", "none", "--map", "mapa.jsonl", "--locate", "corrida.jsonl", "--map-blame"]
    out = said_by(capsys, *asked, "--at", "8")
    assert "\n\nIt is still the answer of scan 6, and so is this:\n\nThe passes most like" in out
    assert "still the answer" not in said_by(capsys, *asked, "--at", "6")
    out = said_by(capsys, *asked, "--at", "12")
    assert out.endswith("\n\nNothing on the map heard any network that is in view.\n")
    # And where no card could scan there is no answer, and nothing to say of what it rests on.
    failed = {"time": at(61).isoformat(), "event": "scan_failed", "outing": "o1", "cycle": 13}
    with open("corrida.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps({**failed, "reason": "Wi-Fi is off"}) + "\n")
    out = said_by(capsys, *asked, "--at", "13")
    assert out.endswith("on its line 13:\nNo card could scan: Wi-Fi is off\n")


def test_what_the_run_said_is_told_as_it_went_about_it(tmp_path, capsys, monkeypatch):
    # Half a minute down the street, and then nothing in view, which it holds for a while.
    monkeypatch.chdir(tmp_path)
    write_map("mapa.jsonl", fingerprints())
    scans = hearing_of(tmp_path, lambda second: 2.0 * second if second < 60 else -900)
    lived(tmp_path, {1: Ways(), 4: Ways(TRAVELS["bicycle"], along="matches")}, scans)
    asked = ["--voice", "none", "--map", "mapa.jsonl", "--locate", "seguida.jsonl", "--at"]
    recorded = ["--as-recorded", "--map-blame"]

    def told(at_scan, *flags):
        return " ".join(said_by(capsys, *asked, at_scan, *flags).split())

    first, later = told("2", *recorded), told("5", *recorded)
    ends = "The run said so as it went, by its log, and went about it"
    assert f"{ends} as by default The passes most like the scan" in first
    assert f"{ends} with --travel bicycle --along matches from scan 4 on The passes" in later
    # What it rests on is told in the ways that it had by then.
    assert "by the levels they heard there" not in later
    assert (
        later.partition("The passes")[2]
        == (
            told("5", "--travel", "bicycle", "--along", "matches", "--map-blame").partition(
                "The passes"
            )[2]
        )
    )
    held = told("7", *recorded)
    assert "Nothing on the map looks like this scan: the answer before stays" in held
    assert "It is still the answer of scan 6, and so is this: The passes" in held
    gone = told("20", "--as-recorded")
    assert gone.startswith("Scan 20 of seguida.jsonl, 2026-09-05 17:03:10, on its line 39: Not on")
    assert gone.endswith(f"{ends} with --travel bicycle --along matches from scan 4 on")
    # Told to go another way while it was holding an answer, what it holds from there is what the
    # other way makes of the scan that gave it.
    lived(tmp_path, {1: Ways(), 7: Ways(along="matches")}, scans)
    before, held = told("6", *recorded), told("7", *recorded)
    assert f"{ends} as by default The passes" in before
    assert f"{ends} with --along matches from scan 7 on It is still the answer of scan 6" in held
    ways = "--along", "matches", "--map-blame"
    assert held.partition("The passes")[2] == told("7", *ways).partition("The passes")[2]


def test_an_answer_that_comes_out_otherwise_by_now_is_not_explained(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_map("mapa.jsonl", fingerprints())
    scans = hearing_of(tmp_path, lambda second: 2.0 * second if second < 60 else -900)
    log = lived(tmp_path, {1: Ways()}, scans)

    def moved(said):
        return {**said, "shown": {**said["shown"], "to": "Otra y 04", "fraction": 0.5}}

    changed_in(log, 6, moved)
    changed_in(log, 7, moved)
    asked = ["--voice", "none", "--map", "mapa.jsonl", "--locate", "seguida.jsonl"]
    asked += ["--as-recorded", "--map-blame", "--at"]
    out = " ".join(said_by(capsys, *asked, "6").split())
    assert 'You are between "Real y 01" and "Otra y 04", 50% of the way' in out
    assert "1 walk" not in out and "It was held" not in out
    # The log says that the map was another one.
    assert (
        "Worked out again, on the map as it is now, it comes out otherwise: at the corner of "
        '"Real y 01", with a match of 100%. So'
    ) in out
    assert out.endswith(
        "So what it rested on is not known Without --as-recorded, --map-blame says what the answer "
        "that comes out now rests on."
    )
    out = " ".join(said_by(capsys, *asked, "7").split())
    assert "It was held from scan 6 Worked out again" in out and "The passes" not in out
    lived(tmp_path, {1: Ways()}, scans, sealed=map_as_read("mapa.jsonl")[1])
    changed_in(log, 6, moved)
    assert " Worked out again it comes out otherwise: " in said_by(capsys, *asked, "6")
    # Off the map is not for want of anything like it on this one.
    changed_in(log, 6, lambda said: {"found": None, "shown": None})
    out = " ".join(said_by(capsys, *asked, "6").split())
    assert "on its line 11: Not on the map The run said so" in out
    assert "Worked out again it comes out otherwise: at the corner of" in out
    # And with none in the log there is nothing to explain.
    changed_in(log, 6, lambda said: None)
    out = said_by(capsys, *asked, "6")
    assert out.endswith("on its line 11:\nThe log has no answer for it\n")


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (["--check-map"], "--map-blame, --check-map: each of these is a command of its own"),
        (["--outing", "ab"], "--outing: only meaningful together with --reconcile"),
        (["--pace", "clock"], "--pace: only meaningful together with --reconcile or --map-add"),
        (["--scans"], "--scans: with --map-blame it takes the words of a street, or --locate"),
        (["--travel", "car"], "--travel: only meaningful together with"),
        (["--at", "5"], "--at: only meaningful together with --locate LOG"),
        (["--locate", "--at", "5"], "--at: only meaningful together with --locate LOG"),
        (["real", "--locate"], "--map-blame: with --locate it takes no words"),
        (["--locate", "--watch"], "--map-blame: not meaningful with --watch or --tui"),
        (["--locate", "log.jsonl", "--tui"], "--map-blame: not meaningful with --watch or --tui"),
        (["--tui"], "--tui: "),
        (["--locate", "log.jsonl", "--gps", "g.jsonl"], "--gps it takes --at, to say which scan"),
        (["--assistant"], "--assistant: --map-blame is a command of its own"),
    ],
)
def test_what_does_not_go_with_the_command_is_refused(flags, said, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--map-blame", *flags])
    assert stopped.value.code == 2 and said in capsys.readouterr().err


# --- a walk of two laptops, and corners by two names -------------------------------------

LAPTOP = "dddd4444" * 4


def renamed(note):
    """The notebook with the two streets of each corner the other way round."""
    text = note.read_text("utf-8")
    note.write_text(re.sub(r"Real y (\d\d)", r"\1 y Real", text), encoding="utf-8")
    return note


def test_a_walk_that_two_laptops_recorded_is_one_and_is_told_with_the_lines_of_each(tmp_path):
    folder, mapa = tmp_path / "paseos", tmp_path / "mapa.jsonl"
    add_to_map(mapa, *walked(folder, FIRST, 0, [0, 1, 2]))
    add_to_map(mapa, *walked(folder, SECOND, 30, [2, 1, 0]))
    before = blame_map(*of(mapa)[:2])
    log, note = walked(folder, LAPTOP, 0, [0, 1, 2], cards=2)
    add_to_map(mapa, log, renamed(note))
    known, sources, files = of(mapa, folder)
    blame = blame_map(known, sources)
    # As many outings, and as many times down each block, as there were with one of the two.
    for one, was in zip(blame.outings, before.outings, strict=True):
        assert (one.passes, one.stretches, one.alone) == (was.passes, was.stretches, was.alone)
    assert [one.times for one in blame.stretches] == [2, 2]
    assert [len(one.passes) for one in blame.stretches] == [3, 3]
    # In a map from before its walks had sources each of the two is still one of them, and what
    # names no pass is as many as there are scans of it.
    old = blame_map([replace(one, source="") for one in known], {})
    assert [(one.times, len(one.passes)) for one in old.stretches] == [(2, 3), (2, 3)]
    passless = blame_map([replace(one, walk="") for one in known], {})
    assert [one.times for one in passless.stretches] == [
        one.fingerprints for one in passless.stretches
    ]
    said = format_map_blame("mapa.jsonl", blame)
    assert "mapa.jsonl: 63 fingerprints, 4 passes over 2 stretches, 2 outings." in said
    assert (
        f"  {called_short(f'x/{FIRST}')} and {called_short(f'x/{LAPTOP}')}, 2026-09-05 17:00:00 to"
    ) in said
    assert "\n    2 logs of the same walk, made at once: it counts as one\n" in said
    assert f"    log       {folder / 'aaaa.jsonl'}" not in said  # which are asked for by street
    assert said.count("log of its own") == 0
    # Each log with its lines, and which way it went, in the words of the map.
    stretches = blame_stretches(known, sources, "real", files)
    told = [each for one in stretches.stretches for each in one.passes]
    by_log = {}
    for one in told:
        by_log.setdefault(called_short(one.recorded_as), []).append(one)
        assert one.lines is not None and one.between is not None
        assert folded(one.came_from) in one.place.key
    assert {name: len(some) for name, some in by_log.items()} == {
        called_short(f"x/{name}"): 2 for name in (FIRST, SECOND, LAPTOP)
    }
    text = format_stretches(stretches)
    rows = Counter(row.split()[0] for row in text.splitlines() if re.search(r"\d+-\d+$", row))
    assert rows == dict.fromkeys(by_log, 2)
    assert " in the notebook of " not in text  # which has the same streets, turned round
    ways = {
        name: {folded(one.came_from) for one in some if one.place.key == told[0].place.key}
        for name, some in by_log.items()
    }
    mine, back, laptop = (ways[called_short(f"x/{name}")] for name in (FIRST, SECOND, LAPTOP))
    assert mine == laptop != back
    # An answer that rests on it rests on it once, and without it there is neither of the two.
    answer = blame_answer(known, sources, [view(120)], files)
    assert len(answer.there) == 2 and len(answer.shares) == 2
    said = unwrapped(format_answer(answer))
    names = f"{called_short(f'x/{FIRST}')} and {called_short(f'x/{LAPTOP}')}"
    assert re.search(rf"\d+% from {names}", said) and f"Without {names} it would be" in said


def test_a_stretch_that_two_laptops_were_down_once_was_walked_once(tmp_path):
    # So it is worth walking again before one that somebody has been down twice.
    folder, mapa, later = tmp_path / "paseos", tmp_path / "mapa.jsonl", 1 / 24
    add_to_map(mapa, *walked(folder, FIRST, 0, [0, 1, 0]))
    add_to_map(mapa, *walked(folder, SECOND, later, [1, 2]))
    add_to_map(mapa, *walked(folder, LAPTOP, later, [1, 2]))
    blame = blame_map(*of(mapa)[:2])
    assert [(one.times, len(one.passes)) for one in blame.stretches] == [(1, 2), (2, 2)]
    said = format_map_blame("mapa.jsonl", blame)
    assert "3 passes over 2 stretches, 2 outings." in said
    rows = re.findall(r"^ +(\d) +(\d) +(\d+) +2026-09-05   Real, (.*)$", said, re.MULTILINE)
    assert rows == [("1", "1", "22", "01 to 02"), ("1", "2", "21", "00 to 01")]


def test_which_way_a_pass_went_is_told_by_the_names_that_the_map_has(tmp_path):
    # Its notebook has the two streets of each corner the other way round, so its first corner
    # is not the first of the block in the words of the map.
    folder, mapa = tmp_path / "paseos", tmp_path / "mapa.jsonl"
    add_to_map(mapa, *walked(folder, FIRST, 0, [0, 1, 2]))
    add_to_map(mapa, *walked(folder, THIRD, 60, [0, 1, 2]))
    log, note = walked(folder, SECOND, 30, [2, 1, 0])
    add_to_map(mapa, log, renamed(note))
    known, sources, files = of(mapa, folder)
    told = [
        each
        for one in blame_stretches(known, sources, "real", files).stretches
        for each in one.passes
    ]
    ways = {one.recorded_as.partition("/")[2]: [] for one in told}
    for one in told:
        ways[one.recorded_as.partition("/")[2]].append((one.place.stretch, one.came_from))
    assert (
        ways[FIRST]
        == ways[THIRD]
        == [
            (("Real y 00", "Real y 01"), "Real y 00"),
            (("Real y 01", "Real y 02"), "Real y 01"),
        ]
    )
    assert ways[SECOND] == [
        (("Real y 00", "Real y 01"), "Real y 01"),
        (("Real y 01", "Real y 02"), "Real y 02"),
    ]
    # A single scan of it says nothing of the way it went, in words that are not its own.
    own = next(one for one in told if SECOND in one.recorded_as)
    alone = MapPass(own.fingerprints[:1], own.written)
    assert alone.came_from is None and own.between is not None


def test_a_stretch_is_told_in_other_words_from_the_end_that_the_map_has_it_from():
    # By letter "Bravo y Rubio" goes before "Rubio y Alfa", so to the map this block goes from
    # Bravo to Alfa. It goes from Alfa to Bravo by the names that the other two have.
    def called(first, second, *when):
        return days([(first, (0, 0)), (second, (100, 0))], *when)

    known = as_one(
        [
            *called("Rubio y Alfa", "Bravo y Rubio", 0),
            *called("Avenida Rubio y Alfa", "Avenida Rubio y Bravo", 1),
            *called("Rubio y Alfa", "Rubio y Bravo", 2),
        ]
    )
    said = format_stretches(blame_map(known, {}))
    assert said.startswith("Rubio, Bravo to Alfa, 100 m:\n")
    # And the third has the very name that the map has, so nothing is told of it.
    assert [line.strip() for line in said.splitlines() if " is " in line] == [
        "Rubio, Bravo to Alfa is Avenida Rubio, Bravo to Alfa in the notebook of 0001."
    ]


@pytest.mark.parametrize("located", [True, False], ids=["with coordinates", "with none"])
def test_what_a_notebook_calls_a_stretch_is_told_where_that_is_another_name(located, tmp_path):
    # Whoever goes to its lines looks for "Real y 00" and finds the avenue, or one block of two
    # hundred metres where the map has two. With no coordinates that one was told to be each of
    # the two of the map, since its notebook does not say how long it is.
    folder, mapa = tmp_path / "paseos", tmp_path / "mapa.jsonl"
    add_to_map(mapa, *walked(folder, FIRST, 0, [0, 1, 2]))
    add_to_map(mapa, *walked(folder, THIRD, 60, [0, 1, 2]))
    log, note = walked(folder, SECOND, 30, [2, 1, 0, 1, 2])
    note.write_text(note.read_text("utf-8").replace("Real y", "Avenida Real y"), encoding="utf-8")
    add_to_map(mapa, log, note)
    log, note = walked(folder, LAPTOP, 90, [0, 1, 2])
    rows = [row for row in note.read_text("utf-8").splitlines() if "y 01" not in row]
    rows = rows if located else [row.partition(" @")[0] for row in rows]
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    add_to_map(mapa, log, note)
    known, sources, files = of(mapa, folder)
    said = format_stretches(blame_stretches(known, sources, "real", files))
    first, second, _ = said.split("\n\n", 2)
    avenue, long = (called_short(f"x/{name}") for name in (SECOND, LAPTOP))
    for told, here in ((first, "Real, 00 to 01"), (second, "Real, 01 to 02")):
        assert told.startswith(f"{here}, 100 m:")
        assert told.splitlines()[-2:] == [
            f"  {here} is {here.replace('Real', 'Avenida Real')} in the notebook of {avenue}.",
            f"  {here} is part of Real, 00 to 02 in the notebook of {long}.",
        ]
        assert len(told.splitlines()) == 2 + 5 + 2  # however many times it went down it
    # And of what an answer rests on, whichever stretch each of it is on.
    answer = blame_answer(known, sources, [view(98)], files)
    there, elsewhere, _ = format_answer(answer).split("\n\n", 2)
    for told, some in ((there, answer.there), (elsewhere, answer.elsewhere)):
        others = {one.part.recorded_as for one in some if SECOND in one.part.recorded_as}
        others |= {one.part.recorded_as for one in some if LAPTOP in one.part.recorded_as}
        here = stretch_called(some[0].part.place)
        assert told.count(f"{here} is ") == told.count(" in the notebook of ") == len(others)
    assert " in the notebook of " in there + elsewhere
