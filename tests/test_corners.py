"""Which corners of a notebook were noted at another time than they were passed."""

import json
import re
from dataclasses import replace
from datetime import timedelta
from itertools import accumulate, pairwise
from math import ceil, hypot, inf, sqrt
from types import SimpleNamespace

import pytest
from test_geotag import at
from test_replay import in_view, spot
from test_same import by_notebook, each_80_s
from test_same import walk as gone

from enodia import cli, corners, dataset
from enodia.corners import (
    Block,
    CornersChecked,
    Misnoted,
    WalkChecked,
    _evenly,
    _explained,
    _is_off,
    _lags,
    _last_passes,
    _leg,
    _Looked,
    _put_right_next,
    _Said,
    _shows,
    _Verdict,
    _Walk,
    check_corners,
    check_map_corners,
    check_points,
    format_corner_check,
    format_walk_check,
    put_right,
    write_put_right,
)
from enodia.fingerprint import (
    add_to_map,
    fingerprints_from,
    map_summary,
    outing_name,
    read_map,
    read_sources,
)
from enodia.merge import merge_maps
from enodia.netlog import read_log
from enodia.reconcile import NotebookError, Waypoint, button_marks, reconcile
from enodia.same import as_one
from enodia.upgrade import Files

# The names that three walks down Calle Real gave themselves, and how many seconds each of its
# twelve blocks of a hundred metres was walked in.
FIRST, SECOND, THIRD = "aaaa1111" * 4, "bbbb2222" * 4, "cccc3333" * 4
TOOK = (70, 72, 69, 71, 68, 73, 70, 67, 71, 74, 70, 69)


def walked(
    folder,
    name=FIRST,
    day=0,
    took=TOOK,
    late=(),
    waits=(),
    back=False,
    start=0,
    note=None,
    pressed=False,
):
    """A walk down Calle Real from its first corner, or up it from its last: its log, with a scan
    every five seconds, and its notebook, with each corner when it was passed.

    `late` says how many seconds later than that some of them were noted, as {corner: seconds}
    in the order they were walked, and `waits` how long was waited at some once they had been
    noted. With `pressed`, each corner was noted by the button of the headphones, and its line
    has no time.
    """
    folder.mkdir(exist_ok=True)
    late, waits = dict(late), dict(waits)
    first = 86400 * day + start
    spent = [seconds + waits.get(corner, 0) for corner, seconds in enumerate(took)]
    passed = [0, *accumulate(spent)]
    records = []
    for cycle, second in enumerate(range(0, passed[-1] + 1, 5), 1):
        block = next(n for n, (_, end) in enumerate(pairwise(passed)) if second <= end)
        gone = max(second - passed[block] - waits.get(block, 0), 0) / took[block]
        metres = 100 * (block + gone)
        records.append(
            {
                "time": at(first + second).isoformat(),
                "event": "scan",
                "interface": "wlan0",
                "outing": name,
                "cycle": cycle,
                "networks": in_view(100 * len(took) - metres if back else metres),
            }
        )
    rows = []
    for corner, second in enumerate(passed):
        lat, lon = spot(100 * (len(took) - corner if back else corner))
        clock = at(first + second + late.get(corner, 0))
        called = f"Real y {len(took) - corner if back else corner:02d} @ {lat:.6f}, {lon:.6f}"
        rows.append(called if pressed else f"{clock:%H:%M:%S} {called}")
        if pressed:
            mark = {"time": clock.isoformat(), "event": "mark", "outing": name}
            records.append({**mark, "number": corner + 1})
    records.sort(key=lambda one: one["time"])
    log, notebook = folder / f"{name[:4]}.jsonl", folder / f"{note or name[:4]}.txt"
    log.write_text("".join(json.dumps(one) + "\n" for one in records), encoding="utf-8")
    notebook.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return log, notebook


def stopped(folder, corner, seconds, came=0, went=0, **how):
    """The same with a stop at a corner, noted on two lines: when it was got to and when it was
    left, each so many seconds later than that."""
    log, note = walked(folder, waits={corner: seconds}, **how)
    rows = note.read_text("utf-8").splitlines()
    _, _, called = rows[corner].partition(" ")
    passed = sum(TOOK[:corner])
    rows[corner : corner + 1] = [
        f"{at(passed + came):%H:%M:%S} {called}",
        f"{at(passed + seconds + went):%H:%M:%S} {called}",
    ]
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return log, note


def stretched(folder, block, took=TOOK, **how):
    """The same with one of its blocks three hundred metres long, gone down like the rest."""
    took = [seconds * 3 if n == block else seconds for n, seconds in enumerate(took)]
    log, note = walked(folder, took=took, **how)
    rows = note.read_text("utf-8").splitlines()
    for corner in range(block + 1, 13):
        (_, was), (_, now) = spot(100 * corner), spot(100 * corner + 200)
        rows[corner] = rows[corner].replace(f"{was:.6f}", f"{now:.6f}")
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return log, note


@pytest.fixture
def mapa(tmp_path):
    """A map of two other walks, one down the street and one up it."""
    path = tmp_path / "mapa.jsonl"
    add_to_map(path, *walked(tmp_path / "otros", SECOND, -30))
    add_to_map(path, *walked(tmp_path / "otros", THIRD, -20, TOOK[::-1], back=True))
    return path


def off(checked):
    """Which corners look off, and by how many seconds, to the nearest one."""
    return {one.at: round(one.late_s) for one in checked.off}


def checked(walk, known=()):
    return check_corners(reconcile(*walk), known)


def unwrapped(report):
    return " ".join(report.split())


# --- By the pace of the walk ---------------------------------------------------


def test_a_corner_noted_late_shows_in_the_blocks_beside_it(tmp_path):
    found = checked(walked(tmp_path, late={5: 30}))
    (one,) = found.off
    assert (one.at, one.point.name) == (5, "Real y 05")
    assert one.late_s == pytest.approx(30, abs=3)
    assert one.fits == one.point.time - timedelta(seconds=round(one.late_s))
    assert (one.before.took_s, one.after.took_s) == (98, 43)
    assert [one.before.usual_s, one.after.usual_s] == pytest.approx([70, 70], abs=1)
    assert one.heard is None
    # Neither of the first corner nor of the last, with a block on one side alone.
    assert (found.asked, found.heard, found.outings, found.whole_s) == (11, 0, (), None)


def test_one_noted_early_does_too(tmp_path):
    assert off(checked(walked(tmp_path, late={5: -30}))) == {5: pytest.approx(-30, abs=3)}


def test_a_notebook_that_is_right_has_none(tmp_path):
    found = checked(walked(tmp_path))
    assert found.off == ()
    assert found.speed == pytest.approx(1.42, abs=0.01)
    assert found.spread == 0.05  # at the least, however steady the walk was
    assert 20 < found.shows_s < 40


def test_a_wait_that_nobody_wrote_down_is_no_corner_noted_late(tmp_path):
    for seconds in (20, 45, 180):
        for corner in (3, 4, 8):
            assert checked(walked(tmp_path, waits={corner: seconds})).off == ()
    # Nor are the corners between some of them, and one that is off is told all the same.
    for waits in ({2: 60, 5: 90}, {3: 60, 7: 90}):
        assert checked(walked(tmp_path, waits=waits)).off == ()
        found = checked(walked(tmp_path, waits=waits, late={10: 30}))
        assert off(found) == {10: pytest.approx(30, abs=4)}
    # But not beside a block that was waited on, which may have been for thirty seconds more.
    assert checked(walked(tmp_path, waits={9: 90}, late={10: 30})).off == ()


def test_whoever_runs_to_catch_a_light_has_no_corner_noted_late(tmp_path, mapa):
    known = read_map(mapa)
    for blocks in ((5,), (5, 6), (0,), (11,)):
        for share in (0.5, 0.7):
            took = [seconds * share if n in blocks else seconds for n, seconds in enumerate(TOOK)]
            walk = walked(tmp_path, took=[round(seconds) for seconds in took])
            assert checked(walk).off == ()
            assert checked(walk, known).off == ()


def test_whoever_gets_on_a_bus_has_no_corner_noted_late(tmp_path, mapa):
    # Every block up to there takes long next to the ones around it, and every one after it
    # little. It is seldom at the corner that one does, so it is asked half way down as well.
    known = read_map(mapa)
    for share in (0.3, 0.5, 2.0):
        for part in (1.0, 0.75, 0.5):
            took = [
                *TOOK[:5],
                TOOK[5] * (part + share * (1 - part)),
                *(one * share for one in TOOK[6:]),
            ]
            walk = walked(tmp_path, took=[round(seconds) for seconds in took])
            assert checked(walk).off == ()
            assert checked(walk, known).off == ()


def test_a_corner_with_its_coordinates_off_is_told_from_a_late_one_by_what_others_heard(
    tmp_path, mapa
):
    # Forty metres farther up the street than it is, so that the block before it looks to have
    # been gone down faster than any other, and the one after it slower.
    log, note = walked(tmp_path)
    (lat, lon), (_, there) = spot(500), spot(540)
    text = note.read_text("utf-8")
    note.write_text(text.replace(f"{lat:.6f}, {lon:.6f}", f"{lat:.6f}, {there:.6f}"), "utf-8")
    assert off(checked((log, note))) == {5: pytest.approx(-28, abs=3)}
    assert checked((log, note), read_map(mapa)).off == ()


def test_a_wait_that_is_made_up_for_is_told_from_a_late_corner_by_what_others_heard(tmp_path, mapa):
    # Both blocks are what they are beside a corner noted 30 s late, and it was noted on time.
    took = [seconds - 30 if n == 5 else seconds for n, seconds in enumerate(TOOK)]
    walk = walked(tmp_path, took=took, waits={4: 30})
    assert off(checked(walk)) == {5: pytest.approx(30, abs=3)}
    assert checked(walk, read_map(mapa)).off == ()


def test_the_first_corner_and_the_last_are_told_of_by_what_others_heard(tmp_path, mapa):
    known = read_map(mapa)
    for late in ({0: 35}, {12: -35}):
        walk = walked(tmp_path, late=late)
        assert checked(walk).off == ()  # one block that somebody hurried down
        ((corner, seconds),) = late.items()
        found = checked(walk, known)
        assert off(found) == {corner: pytest.approx(seconds, abs=3)}
        (one,) = found.off
        assert one.heard[0] == one.heard[1]  # nobody gets to the first, nor goes on from the last
        assert abs(one.heard[0] - one.fits) <= timedelta(seconds=3)
    # The other way there was a wait, for all that anybody can tell: the walk set out later
    # than it says, or the corner was noted once the laptop was put away.
    assert off(checked(walked(tmp_path, late={0: -35, 12: 35}), known)) == {}


def test_a_stop_that_was_written_down_is_not_in_the_pace(tmp_path):
    found = checked(stopped(tmp_path, 4, 200, late={8: 30}))
    assert off(found) == {9: pytest.approx(30, abs=3)}  # one crossing more down the notebook
    assert found.asked == 10  # not the ends, nor either line of the stop


def test_the_two_lines_of_a_stop_are_told_of_by_what_others_heard(tmp_path, mapa):
    known = read_map(mapa)
    right = checked(stopped(tmp_path, 4, 60), known)
    assert (right.off, right.asked, right.heard) == ((), 14, 14)
    early = checked(stopped(tmp_path, 4, 60, came=-30), known)
    assert off(early) == {4: pytest.approx(-30, abs=3)}
    late = checked(stopped(tmp_path, 4, 60, went=30), known)
    assert off(late) == {5: pytest.approx(30, abs=3)}
    # And the other way it was waited at for longer than it says, as anybody may have.
    for which in ({"came": 30}, {"went": -30}):
        assert checked(stopped(tmp_path, 4, 60, **which), known).off == ()
    # A corner on three lines has one with no block on either side.
    log, note = stopped(tmp_path, 4, 60)
    rows = note.read_text("utf-8").splitlines()
    rows.insert(5, f"{at(sum(TOOK[:4]) + 30):%H:%M:%S} {rows[4].partition(' ')[2]}")
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    three = checked((log, note), known)
    assert (three.off, three.asked) == ((), 14)
    assert len(three.points) == 15


def test_with_too_few_blocks_there_is_no_pace_to_go_by(tmp_path):
    found = checked(walked(tmp_path, took=TOOK[:5], late={2: 30}))
    assert (found.asked, found.off, found.shows_s) == (0, (), inf)
    # Nor a corner to set it against, with one in three that nobody knows the place of.
    log, note = walked(tmp_path, took=TOOK + TOOK[:6])
    rows = note.read_text("utf-8").splitlines()
    rows = [row.partition(" @ ")[0] if n % 3 == 2 else row for n, row in enumerate(rows)]
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    found = checked((log, note))
    assert (found.asked, found.off, found.shows_s) == (0, (), inf)
    assert "There is no telling whether" in format_corner_check(found, "aaaa.txt")
    log, note = walked(tmp_path, took=TOOK[:6], late={2: 30})
    assert off(checked((log, note))) == {2: pytest.approx(30, abs=3)}
    # A block between two corners noted at the same time is not one that was walked.
    rows = note.read_text("utf-8").splitlines()
    rows[5] = f"{rows[4].partition(' ')[0]} {rows[5].partition(' ')[2]}"
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert checked((log, note)).asked == 0


def test_two_corners_noted_at_the_same_time_have_no_pace_between_them(tmp_path):
    log, note = walked(tmp_path, late={9: 30})
    rows = note.read_text("utf-8").splitlines()
    rows[6] = f"{rows[5].partition(' ')[0]} {rows[6].partition(' ')[2]}"
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    found = checked((log, note))
    assert found.asked == 9  # not the ends, nor those two
    assert off(found) == {9: pytest.approx(30, abs=3)}


def test_how_far_off_one_has_to_be_is_of_nearly_all_the_corners_of_a_walk(tmp_path):
    # Its ninth block is three times as long as the rest, and what it takes give or take more.
    even = (70,) * 12
    assert checked(walked(tmp_path / "parejo", took=even)).shows_s == 23
    assert checked(stretched(tmp_path, 8, even)).shows_s == 61  # that of the two beside it


def test_all_the_corners_that_are_off_are_named_however_many_there_are(tmp_path, mapa):
    late = {2: 30, 3: 30, 6: -30, 7: -30, 10: 30}  # with the most of the blocks as they are
    found = checked(walked(tmp_path, late=late), read_map(mapa))
    assert off(found) == {corner: pytest.approx(one, abs=4) for corner, one in late.items()}


def test_corners_that_are_off_do_not_hide_each_other(tmp_path, mapa):
    # In a row and off by as much, or by more the one than the other, or late the one and early
    # the other. And with one between them that is right, and has two blocks that say it is not.
    known = read_map(mapa)
    for late in (
        {5: 30, 6: 30},
        {5: 20, 6: 45},
        {5: 45, 6: 20},
        {5: 30, 6: -30},
        {5: -30, 6: 30},
        {3: 30, 4: 40, 5: 30},
        {4: 30, 6: 30},
        {4: -30, 6: -30},
        {3: 30, 8: -30},
    ):
        walk = walked(tmp_path, late=late)
        named = {corner: pytest.approx(seconds, abs=4) for corner, seconds in late.items()}
        assert off(checked(walk)) == named
        assert off(checked(walk, known)) == named


def test_five_in_a_row_that_are_off_alike_are_a_wait_and_a_hurry_for_all_that_is_known(
    tmp_path, mapa
):
    # The blocks between them take what they should, and the two that do not are far apart.
    known = read_map(mapa)
    for many in (4, 5):
        late = dict.fromkeys(range(4, 4 + many), 40)
        named = {corner: pytest.approx(40, abs=5) for corner in late} if many == 4 else {}
        walk = walked(tmp_path, late=late)
        assert off(checked(walk)) == named
        assert off(checked(walk, known)) == named


def test_corners_that_are_off_by_more_than_the_block_between_them_lasts_are_named(tmp_path):
    for late in ({6: 100}, {5: 100, 6: 100}, {5: 60, 6: 90}, {7: -90, 8: -100}):
        named = {corner: pytest.approx(seconds, abs=4) for corner, seconds in late.items()}
        assert off(checked(stretched(tmp_path, 6, late=late))) == named


def test_what_is_said_of_a_block_is_what_it_took_with_the_others_that_are_off_right(tmp_path):
    # The one after it is ten seconds late, which is too little to be named. It was put right to
    # see, and what the block between them took is what the notebook says all the same.
    (one,) = checked(walked(tmp_path, late={5: -25, 6: 10})).off
    assert (one.at, one.before.took_s, one.after.took_s) == (5, 43, 108)
    # Nor does one that is not named take with it another that is not beside it.
    found = checked(walked(tmp_path, late={6: -15, 8: 30, 10: 12}))
    said = [(one.at, one.before.took_s, one.after.took_s) for one in found.off]
    assert said == [(6, 58, 85), (8, 97, 41)]
    # Of two in a row, each has the other where it would fit.
    one, other = checked(walked(tmp_path, late={4: -20, 5: 20})).off
    between = (other.point.time - one.point.time).total_seconds()
    assert (one.at, one.before.took_s, one.after.took_s) == (4, 51, between - other.late_s)
    assert (other.at, other.before.took_s, other.after.took_s) == (5, between + one.late_s, 53)


def test_one_that_is_off_only_with_another_put_right_goes_by_whether_that_one_is(tmp_path):
    # The fifth is too little late to be named. With it put right the fourth looked off, and with
    # it where it was noted, which is where whoever reads the report has it, it does not.
    late = {4: 20, 5: 12, 9: 30}
    assert off(checked(walked(tmp_path, late=late))) == {9: pytest.approx(30, abs=3)}
    # And one that is named is off by what it is with the next one where that was noted.
    assert off(checked(walked(tmp_path, late={10: -25, 11: -12}))) == {
        10: pytest.approx(-25 + 12 / 2, abs=3)
    }


def test_the_corner_that_explains_the_most_is_put_right_first(tmp_path):
    files = walked(tmp_path, late={3: 25, 8: 45})
    points = reconcile(*files).waypoints
    walk, times = gone_over(files)
    looked, right, order = _Looked(walk, times, times), set(), []
    while found := _put_right_next(looked, points, right):
        looked, late = found
        right.update(late)
        order.append(late)
    assert order == [{8: about(45)}, {3: about(25)}]
    # The one between those two is right, and looks early for as long as neither of them is.
    assert off(checked(walked(tmp_path, late={1: 15, 3: 20}))) == {
        1: pytest.approx(15, abs=3),
        3: pytest.approx(20, abs=3),
    }


def test_of_some_in_a_row_the_least_late_is_the_first_to_be_left_out(tmp_path):
    # All four are early, two of them by too little to be named, and the other two are named.
    late = {6: -40, 7: -10, 8: -20, 9: -10}
    assert list(off(checked(walked(tmp_path, late=late)))) == [6, 8]


def test_a_walk_with_no_scan_between_its_corners_says_nothing(tmp_path):
    points = reconcile(*walked(tmp_path)).waypoints
    assert check_points(points, []) == CornersChecked(tuple(points))


def test_a_pace_that_changes_from_block_to_block_hides_a_corner_that_is_off(tmp_path):
    uneven = (70, 200, 60, 150, 90, 260, 70, 180, 60, 240, 80, 190)
    found = checked(walked(tmp_path, took=uneven, late={5: 30}))
    assert found.off == ()
    assert found.shows_s > 90


# --- By what others heard ------------------------------------------------------


def test_what_others_heard_shows_one_that_is_less_off(tmp_path, mapa):
    walk = walked(tmp_path, late={5: 12})
    assert checked(walk).off == ()
    found = checked(walk, read_map(mapa))
    (one,) = found.off
    assert one.at == 5
    assert one.late_s == pytest.approx(12, abs=3)
    came, went = one.heard
    passed = one.point.time - timedelta(seconds=12)
    assert abs(came - passed) <= timedelta(seconds=5)
    assert timedelta() <= went - came <= timedelta(seconds=6)
    assert (found.asked, found.heard) == (13, 13)  # with the first and the last
    assert [name.rpartition("/")[2] for name in found.outings] == [SECOND, THIRD]
    assert found.shows_s < checked(walk).shows_s


def test_a_wait_is_not_a_late_corner_to_them_either(tmp_path, mapa):
    known = read_map(mapa)
    for seconds in (20, 45, 180):
        for corner in (3, 4, 8):
            assert checked(walked(tmp_path, waits={corner: seconds}), known).off == ()


def test_a_corner_of_theirs_that_was_noted_late_is_not_held_against_this_one(tmp_path):
    path = tmp_path / "mapa.jsonl"
    add_to_map(path, *walked(tmp_path / "otros", SECOND, -30, late={5: 30}))
    known = read_map(path)
    assert checked(walked(tmp_path), known).off == ()
    late = walked(tmp_path / "otros", SECOND, -30, late={5: 30})
    assert off(checked(late, known)) == {5: pytest.approx(30, abs=3)}


def test_a_notebook_that_is_all_of_it_late_is_told_from_one_with_a_late_corner(tmp_path, mapa):
    every = dict.fromkeys(range(13), 40)
    walk = walked(tmp_path, late=every)
    assert checked(walk).off == ()  # the pace is that of any other walk
    assert not checked(walk).all_off
    found = checked(walk, read_map(mapa))
    assert found.off == ()
    assert found.whole_s == pytest.approx(40, abs=4)
    assert found.all_off
    right = checked(walked(tmp_path), read_map(mapa))
    assert abs(right.whole_s) <= 4
    assert not right.all_off


def test_the_walk_itself_in_the_map_has_no_say(tmp_path, mapa):
    walk = walked(tmp_path, late={5: 30})
    add_to_map(mapa, *walk)
    found = checked(walk, read_map(mapa))
    assert off(found) == {5: pytest.approx(30, abs=3)}
    assert not any(FIRST in name for name in found.outings)
    # Nor has a second laptop that went along, placed by the very same notes.
    beside = tmp_path / "solo.jsonl"
    log, note = walked(tmp_path / "otra", THIRD, late={5: 30})
    add_to_map(beside, log, note)
    assert checked(walk, read_map(beside)).outings == ()


def test_others_that_were_hardly_down_any_of_it_have_no_say(tmp_path):
    path = tmp_path / "mapa.jsonl"
    add_to_map(path, *walked(tmp_path / "otros", SECOND, -30, took=TOOK[:5]))
    found = checked(walked(tmp_path, late={2: 30}), read_map(path))
    assert (found.heard, found.outings) == (0, ())
    assert off(found) == {2: pytest.approx(30, abs=3)}
    # Nor of all of them at once, which five blocks would have been enough to say.
    every = checked(walked(tmp_path, late=dict.fromkeys(range(13), 40)), read_map(path))
    assert (every.whole_s, every.all_off) == (None, False)


# --- What explains it ----------------------------------------------------------


def test_each_explanation_is_asked_how_well_it_fits():
    late = _explained(_Said((30, 4), (30, 4), (30, 4), (30, 4)))
    assert (late.late_s, late.left, late.doubt_s) == (30, 0, 2)
    # Next to it comes that others are wrong, which has the two blocks to explain.
    assert late.better == pytest.approx(2 * (30 / 4) ** 2)
    assert late.gain == pytest.approx(4 * (30 / 4) ** 2)
    # What there is less doubt of counts for more, and by as much as the doubt squared.
    assert _explained(_Said((30, 2), (15, 4))).late_s == pytest.approx((4 * 30 + 15) / 5)
    # Each of these is just what another explanation has, and leaves it nothing to be better by.
    for said in (
        # A wait at the corner once it was noted, or before it was. And one on the way.
        _Said((0, 4), (-30, 4), (0, 4), (-30, 4)),
        _Said((30, 4), (0, 4), (30, 4), (0, 4)),
        _Said((30, 4), (0, 4), (0, 4), (0, 4)),
        # Somebody who hurried down a block, with the corner where it is.
        _Said((0, 4), (30, 4), (0, 4), (0, 4)),
        _Said((-30, 4), (0, 4), (0, 4), (0, 4)),
        # Only the others are at odds with it, and both blocks took what they take.
        _Said((0, 4), (0, 4), (30, 4), (30, 4)),
    ):
        verdict = _explained(said)
        assert verdict.left > 10
        assert verdict.better == pytest.approx(-verdict.left)
    # By the pace alone, one block that is off is a wait or a hurry, and it takes both of them.
    assert _explained(_Said(after=(30, 4))).better == 0
    assert _explained(_Said(before=(30, 4))).better == 0
    assert _explained(_Said((30, 4), (30, 4))).better == pytest.approx((30 / 4) ** 2)
    assert _explained(_Said()) is None
    # What it leaves is no less left of what there was to explain, nor of what it is better by.
    uneven = _explained(_Said((30, 4), (20, 4)))
    left = 2 * (5 / 4) ** 2
    assert (uneven.late_s, uneven.left) == (pytest.approx(25), pytest.approx(left))
    assert uneven.gain == pytest.approx((30**2 + 20**2) / 4**2 - left)
    assert uneven.better == pytest.approx((20 / 4) ** 2 - left)


def test_a_walk_that_went_on_at_another_pace_explains_both_blocks():
    slow, fast = (0, 4), (40, 4)  # what a block is off by, at the pace it had and at the other
    both = _Said((20, 4), (20, 4))
    turned = _explained(replace(both, earlier=(slow, fast), later=(fast, slow)))
    assert turned.better == pytest.approx(0)
    slower = _Said((-20, 4), (-20, 4), earlier=(slow, (-40, 4)), later=((-40, 4), slow))
    assert _explained(slower).better == pytest.approx(0)
    # From some way down either of them on, and that one took something in between.
    for earlier, later in (
        (((-15, 4), fast), ((25, 4), slow)),
        ((slow, (-15, 4)), (fast, (25, 4))),
    ):
        assert _explained(replace(both, earlier=earlier, later=later)).better == pytest.approx(0)
    # But not of both, since the walk had one of the two paces on either side of there.
    neither = replace(both, earlier=((-15, 4), (-15, 4)), later=((25, 4), (25, 4)))
    assert _explained(neither).better == pytest.approx((15 / 4) ** 2)
    beyond = replace(both, earlier=((8, 4), fast), later=(fast, (4, 4)))
    assert _explained(beyond).better == pytest.approx((8**2 + 4**2) / 4**2)
    # A pace that did not change is no explanation, and neither is it of what others heard.
    even = replace(both, earlier=((20, 4), (20, 4)), later=((20, 4), (20, 4)))
    assert _explained(even).better == pytest.approx((20 / 4) ** 2)
    heard = replace(both, came=(20, 4), went=(20, 4), earlier=(slow, fast), later=(fast, slow))
    assert _explained(heard).better == pytest.approx(2 * (20 / 4) ** 2)


def test_a_corner_is_off_where_it_is_by_enough_and_nothing_else_comes_near():
    alone, heard = _Said((30, 4), (30, 4)), _Said((30, 4), (30, 4), (30, 3))

    def is_off(said, late=30.0, better=50.0, left=0.0, speed=1.0):
        return _is_off(said, _Verdict(late, 2.0, better, left, 90.0), speed)

    # By as much as it takes to say it, which is more by the pace alone.
    assert is_off(alone, better=7.0) and not is_off(alone, better=6.9)
    assert is_off(heard, better=5.0) and not is_off(heard, better=4.9)
    # And by as much as it leaves unexplained, whoever says it.
    for said in (alone, heard):
        assert is_off(said, left=50.0) and not is_off(said, left=50.1)
    # Fifteen metres of the walk, one way or the other.
    assert is_off(alone, 15.0) and is_off(alone, -15.0) and is_off(alone, 10.0, speed=1.5)
    assert (
        not is_off(alone, 14.9) and not is_off(alone, -14.9) and not is_off(alone, 9.9, speed=1.5)
    )


def test_how_far_off_a_corner_has_to_be_goes_by_what_there_is_to_say_of_it():
    # Three times the doubt of each to spare, over what it takes to be said at all.
    alone = _Said((0, 4), (0, 4))
    assert _shows(alone, 1.4) == ceil(4 * (sqrt(7) + 3)) == 23
    # With others to ask, what comes the nearest is that it was the corner of theirs that was
    # off, which leaves both blocks to explain. And where they are of no use, a wait again.
    others = replace(alone, came=(5, 3), went=(-2, 3))
    assert _shows(others, 1.4) == ceil(4 * (sqrt(5) + 3) / sqrt(2)) == 15
    vague = replace(alone, came=(5, 400), went=(-2, 400))
    assert _shows(vague, 1.4) == ceil(4 * (sqrt(5) + 3)) == 21
    # Of two blocks it is the one there is more doubt of that has to show it.
    for one, other in (((0, 4), (0, 8)), ((0, 8), (0, 4))):
        assert _shows(_Said(one, other), 1.4) == ceil(8 * (sqrt(7) + 3)) == 46
        said = _Said(one, other, (0, 3), (0, 3))
        assert _shows(said, 1.4) == ceil((sqrt(5) + 3) / hypot(1 / 4, 1 / 8)) == 19
    # And whether late or early, the one that shows the least.
    for doubts in ((4, 8, 3, 30), (8, 4, 30, 3)):
        said = _Said(*((0, doubt) for doubt in doubts))
        assert _shows(said, 1.4) == ceil((sqrt(5) + 3) / hypot(1 / 8, 1 / 30)) == 41
    assert _shows(alone, 0.5) == 30  # fifteen metres, whatever the measures are good for
    assert _shows(_Said((0, 40), (0, 40)), 1.4) == inf  # farther than a corner is looked for
    assert _shows(_Said(before=(0, 4)), 1.4) == inf  # a wait or a hurry, always
    assert _shows(_Said(), 1.4) == inf


def test_a_whole_notebook_is_off_from_a_quarter_of_a_minute_on():
    for late, said in ((15.0, True), (-15.0, True), (14.9, False), (-14.9, False), (None, False)):
        assert CornersChecked((), whole_s=late).all_off is said


# --- The pieces of it ----------------------------------------------------------


def gone_over(walk, known=()):
    """A walk as the check goes over it, with when each of its corners was noted."""
    result = reconcile(*walk)
    over = _Walk(result.waypoints, fingerprints_from(result, outing_name(result)), known)
    return over, [over.seconds(one.time) for one in result.waypoints]


def about(seconds):
    return pytest.approx(seconds, abs=4)


def test_a_block_is_set_against_the_pace_around_it_and_that_of_each_side(tmp_path):
    # Six blocks on foot and six by bus.
    walk, times = gone_over(walked(tmp_path, took=[70] * 6 + [35] * 6))
    paces, spread = walk.paces(times)
    assert spread == 0.05  # half of them take just what the ones around them do, and none less
    on_foot, got_on, by_bus = (paces[corner] for corner in (2, 6, 9))
    for one, took in ((on_foot, 70), (by_bus, 35)):
        doubt = hypot(0.05 * took, 2)
        for block in (one.before, one.after):
            said = (block.took_s, block.usual_s, block.doubt_s)
            assert said == pytest.approx((took, took, doubt), abs=0.2)
        assert one.speed == pytest.approx(100 / took, abs=0.01)
    # The six around the corner are three of each, and what is half way between the two in them
    # is as many times slower than the one as it is faster than the other.
    assert got_on.speed == pytest.approx(100 / sqrt(70 * 35), abs=0.01)
    for block in (got_on.before, got_on.after):
        assert block.usual_s == pytest.approx(sqrt(70 * 35), abs=0.2)
    slow, fast = hypot(0.05 * 70, 2), hypot(0.05 * 35, 2)
    assert got_on.earlier[0] == pytest.approx((0, slow), abs=0.2)
    assert got_on.earlier[1] == pytest.approx((35, slow), abs=0.2)
    assert got_on.later[0] == pytest.approx((35, fast), abs=0.2)
    assert got_on.later[1] == pytest.approx((0, fast), abs=0.2)
    # A side has the pace of three blocks, and it takes two of them for it to be another.
    assert paces[7].earlier[0] == pytest.approx((-35, slow), abs=0.2)
    assert paces[8].earlier[0] == pytest.approx((-35, slow), abs=0.2)
    assert paces[9].earlier[0] == pytest.approx((0, fast), abs=0.2)
    assert paces[4].later[0] == pytest.approx((35, fast), abs=0.2)
    assert paces[3].later[0] == pytest.approx((0, slow), abs=0.2)
    # The first and the last have one block, which on the side with none is its own pace.
    assert (paces[0].before, paces[12].after) == (None, None)
    assert (paces[0].earlier[0], paces[12].later[1]) == (None, None)
    assert paces[0].earlier[1] == pytest.approx((0, slow), abs=0.2)
    assert paces[12].later[0] == pytest.approx((0, fast), abs=0.2)


def test_a_whole_notebook_is_put_where_the_walk_hears_what_others_did(tmp_path, mapa):
    known = read_map(mapa)
    for late in (0, 40, -40, 90, -90):
        every = dict.fromkeys(range(13), late)
        walk, times = gone_over(walked(tmp_path, late=every), known)
        assert walk.whole(times) == late
    # Two of its corners that are off are no more than that.
    walk, times = gone_over(walked(tmp_path, late={4: 20, 5: 20}), known)
    assert walk.whole(times) == pytest.approx(0, abs=2)
    # The first of its blocks has as much of a say as any.
    files = walked(tmp_path)
    keys = [one.place.key for one in fingerprints_from(reconcile(*files), FIRST)]
    walk, times = gone_over(files, [one for one in known if one.place.key == keys[0]])
    assert walk.whole(times) is not None
    # And with nobody down any of it there is nothing to go by.
    walk, times = gone_over(files)
    assert walk.whole(times) is None


def test_the_corners_to_strike_out_are_those_the_rest_goes_at_its_pace_without(tmp_path):
    for some in (
        [],
        [{5: 30}],
        [{4: 20, 5: 45}],
        [{4: 30}, {6: 30}],  # and not the one between them, that both of its blocks have early
        [{1: 25, 2: 30}, {10: -30, 11: -25}],  # up to where there is a block on one side alone
        [{3: 30, 4: 40, 5: 30}],
    ):
        late = {corner: seconds for one in some for corner, seconds in one.items()}
        walk, times = gone_over(walked(tmp_path, late=late))
        found = _Looked(walk, times, times).struck_out()
        found.sort(key=lambda one: min(one.late))
        assert [one.late for one in found] == [
            {corner: about(seconds) for corner, seconds in one.items()} for one in some
        ]
        assert all(one.explains > 7 for one in found)
    # A wait is no corner to be struck out, nor is one that is off beside a block with no length.
    walk, times = gone_over(walked(tmp_path, waits={4: 90}))
    assert _Looked(walk, times, times).struck_out() == []
    walk, times = gone_over(walked(tmp_path, late={5: 30, 9: 30}))
    walk.legs[5] = replace(walk.legs[5], length_m=None)
    assert [one.late for one in _Looked(walk, times, times).struck_out()] == [{9: about(30)}]


def test_corners_are_put_apart_by_how_much_doubt_there_is_of_each_block(tmp_path):
    walk, times = gone_over(walked(tmp_path))
    looked = _Looked(walk, times, times)
    looked.blocks = [(0.0, 4.0)] * 12
    # Thirty seconds late the first of them and fifty the second, but for six in all, of which
    # the last block has the most, for being the one that there is the most doubt of.
    looked.blocks[3:6] = [(-32.0, 2.0), (-20.0 + 2, 2.0), (50.0 + 8, 4.0)]
    (found,) = looked.put_apart([4, 5])
    share = 8 / (2**2 + 2**2 + 4**2)
    assert found.late == {4: pytest.approx(32 + 4 * share), 5: pytest.approx(50 + 8 * share)}
    squares = [16.0**2, 9.0**2, 14.5**2]
    assert found.explains == pytest.approx(sum(squares) - 8 * share - 2 * 7)
    assert looked.put_apart([]) == []


def test_each_corner_that_is_struck_out_has_its_price_and_so_has_each_wait(tmp_path):
    walk, times = gone_over(walked(tmp_path))
    looked = _Looked(walk, times, times)

    def struck(*blocks):
        looked.blocks = [(0.0, 4.0)] * 12
        looked.blocks[3 : 3 + len(blocks)] = [(float(less), 4.0) for less in blocks]
        return sorted(corner for one in looked.struck_out() for corner in one.late)

    # One is worth its seven where its two blocks have more than that to explain.
    assert struck(-7, 7) == []
    assert struck(-8, 8) == [4]
    # But a wait is a wait however long it was, and it is not shared out among the corners.
    assert struck(-60) == struck(-60, 25) == struck(-600, 0, 25) == []
    assert struck(-600, 0, 0, -25, 25) == [7]
    # A wait and a hurry cost fourteen each, which three corners in a row are worth and five not.
    assert struck(-60, 0, 0, 60) == [4, 5, 6]
    assert struck(-60, 0, 0, 0, 0, 60) == []
    # A block that nothing is known of keeps the two sides of it apart.
    assert struck(-30, 30, -30, 30) == [4, 6]
    looked.blocks[4] = None
    assert [one.late for one in looked.struck_out()] == [{6: 30}]


def test_getting_to_a_corner_and_going_on_from_it_are_told_apart(tmp_path, mapa):
    known = read_map(mapa)
    for late, said in ((0, (0, -45)), (45, (45, 0)), (20, (20, -25))):  # of a wait of 45 s
        walk, times = gone_over(walked(tmp_path, waits={4: 45}, late={4: late}), known)
        assert walk.put(4, times) == tuple(map(about, said))
        assert walk.put(6, times) == (about(0), about(0))
        assert walk.put(0, times) == (None, about(0))
        assert walk.put(12, times) == (about(0), None)
    # Nobody else was down the block after the last one of theirs.
    short = tmp_path / "corto.jsonl"
    add_to_map(short, *walked(tmp_path / "otros", SECOND, -30, took=TOOK[:8]))
    walk, times = gone_over(walked(tmp_path), read_map(short))
    assert walk.put(7, times) == (about(0), about(0))
    assert walk.put(8, times) is None and walk.put(12, times) is None


def test_a_corner_is_looked_for_between_the_ones_beside_it_and_not_too_far(tmp_path, mapa):
    known = read_map(mapa)
    for late in (150, -150):
        walk, times = gone_over(walked(tmp_path, took=[200] * 12, late={5: late}), known)
        assert walk.put(5, times) == (max(min(late, 120), -120),) * 2
    # With the one after it noted two seconds before this one was passed, and the one before it
    # two seconds after: as near to each of them as a corner can be.
    walk, times = gone_over(walked(tmp_path, late={5: -30, 6: -72}), known)
    assert walk.put(5, times) == (times[5] - (times[6] - 4),) * 2
    walk, times = gone_over(walked(tmp_path, late={4: 70, 5: 30}), known)
    assert walk.put(5, times) == (times[5] - (times[4] + 4),) * 2


def test_a_corner_with_hardly_a_scan_beside_it_has_nothing_said_of_it(tmp_path, mapa):
    known = read_map(mapa)
    log, note = walked(tmp_path)
    scans = log.read_text("utf-8").splitlines(keepends=True)
    beside = range(ceil(sum(TOOK[:4]) / 5), ceil(sum(TOOK[:6]) / 5))  # on the blocks of the fifth
    for many, said in ((5, None), (6, (about(0), about(0)))):
        kept = {scan for scan in range(len(scans)) if scan not in beside} | {
            *beside[10 : 10 + many]
        }
        log.write_text("".join(scans[scan] for scan in sorted(kept)), encoding="utf-8")
        walk, times = gone_over((log, note), known)
        assert walk.put(5, times) == said
        assert walk.put(3, times) == (about(0), about(0))


def test_which_way_the_others_went_is_by_how_many_did(tmp_path, mapa):
    add_to_map(mapa, *walked(tmp_path / "otros", "dddd4444" * 4, -10))
    known = read_map(mapa)  # two down the street and one up it
    down, _ = gone_over(walked(tmp_path), known)
    up, _ = gone_over(walked(tmp_path, back=True), known)
    for corner in range(13):
        assert down.way(corner) == pytest.approx(1 / 3, abs=0.05)
        assert up.way(corner) == pytest.approx(-1 / 3, abs=0.05)
    stop, _ = gone_over(stopped(tmp_path, 4, 60), known)
    for corner in (4, 5):  # with one block each
        assert stop.way(corner) == pytest.approx(1 / 3, abs=0.05)
    # And of those that were down the two blocks of the corner alone: one of them was up all of
    # the street and the other down the first half of it.
    half = tmp_path / "media.jsonl"
    add_to_map(half, *walked(tmp_path / "otros", THIRD, -20, TOOK[::-1], back=True))
    add_to_map(half, *walked(tmp_path / "otros", SECOND, -30, TOOK[:6]))
    down, _ = gone_over(walked(tmp_path), read_map(half))
    assert [down.way(corner) for corner in (3, 6, 9)] == pytest.approx([0, -1 / 3, -1], abs=0.05)
    up, _ = gone_over(walked(tmp_path, back=True), read_map(half))
    assert [up.way(corner) for corner in (3, 6, 9)] == pytest.approx([1, 1 / 3, 0], abs=0.05)


def test_the_lag_of_a_walk_is_told_from_that_of_the_others():
    # It is dated four seconds late, and they are nine metres ahead of what they heard, which
    # comes off where it went the way they did and is added where it went the other.
    ways = [1, -1] * 8
    speeds = [1.0 if corner % 4 < 2 else 1.8 for corner in range(16)]
    there = {corner: 4 - 9 * way / speeds[corner] for corner, way in enumerate(ways)}
    put = {corner: (late, late) for corner, late in there.items()}
    put[3] = put[10] = (90, 90)  # two that are off, and say nothing of it
    put[0], put[15] = (None, there[0]), (there[15], None)
    lags = _lags(put, SimpleNamespace(way=ways.__getitem__), speeds)
    assert lags.own_s == pytest.approx(4, abs=0.1)
    assert lags.theirs_m == pytest.approx(9, abs=0.3)
    assert lags.doubt_s == 3
    for corner, late in there.items():
        at_it = ways[corner], speeds[corner]
        assert lags.taken_out(late, *at_it) == pytest.approx(0, abs=0.3)
        assert lags.taken_out(late + 30, *at_it) == pytest.approx(30, abs=0.3)
    few = {corner: put[corner] for corner in range(4, 9)}
    assert _lags(few, SimpleNamespace(way=ways.__getitem__), speeds) is None
    # With all of them gone the way it went there is no telling the two apart. Each has its share,
    # and what is left of both is nothing.
    one_way = _lags(dict.fromkeys(range(10), (8, 8)), SimpleNamespace(way=lambda at: 1), [1.0] * 10)
    assert one_way.own_s / -one_way.theirs_m == pytest.approx((10 / 12) ** 2)
    assert one_way.taken_out(8, 1, 1.0) == pytest.approx(0, abs=0.1)


def test_only_the_last_passes_down_a_block_are_asked(tmp_path):
    result = reconcile(*walked(tmp_path))
    own = fingerprints_from(result, outing_name(result))
    key = own[0].place.key
    block = [one for one in own if one.place.key == key]
    passes = [
        replace(one, time=one.time + timedelta(days=day), walk=f"{day}#0")
        for day in (3, 1, 9, 7, 5, 2, 8, 4, 6, 10)
        for one in reversed(block)
    ]
    found = _last_passes(passes)
    assert list(found) == [key]
    assert [one[0].walk for one in found[key]] == [f"{day}#0" for day in range(3, 11)]
    assert [one.place for one in found[key][0]] == [one.place for one in block]


def test_a_curve_is_asked_at_even_steps_and_is_level_beyond_its_ends():
    curve = [(0.1, 0.0), (0.5, 1.0), (0.9, 0.5)]
    assert _evenly(curve, 10) == pytest.approx(
        [0, 0, 0.25, 0.5, 0.75, 1, 0.875, 0.75, 0.625, 0.5, 0.5]
    )
    assert _evenly([(0.4, 0.7)], 2) == [0.7, 0.7, 0.7]


def test_a_block_is_as_long_as_the_walk_has_it_or_as_its_corners_are_apart():
    here, there = (
        Waypoint(at(0), name, *spot(m)) for name, m in (("Real y 01", 0), ("Real y 02", 100))
    )
    assert _leg(here, there, 120.0).length_m == 120.0
    assert _leg(here, there, None).length_m == pytest.approx(100, abs=1)
    assert _leg(here, Waypoint(at(9), "Real y 02"), None).length_m is None
    assert (_leg(here, there, None).back, _leg(there, here, None).back) == (False, True)
    assert _leg(here, there, None).key == _leg(there, here, None).key
    stop = _leg(here, here, None)
    assert (stop.stop, stop.length_m) == (True, None)


def test_a_corner_is_never_put_past_the_ones_beside_it(tmp_path):
    walk, times = gone_over(walked(tmp_path))
    looked = _Looked(walk, times, times)
    assert looked.moved({5: 999.0}).times[5] == times[4] + 4
    assert looked.moved({5: -999.0}).times[5] == times[6] - 4
    assert looked.moved({11: -999.0}).times[11] == times[12] - 4
    assert looked.moved({5: 1.5}).times == [*times[:5], times[5] - 1.5, *times[6:]]
    assert looked.times == times  # that is another
    ends = looked.moved({0: 999.0, 12: -999.0}).times
    assert (ends[0], ends[12]) == (times[0] - 999, times[12] + 999)
    # It is so many seconds before it was noted, wherever it had been put since.
    assert looked.moved({5: 20.0}).moved({5: 1.5}).times[5] == times[5] - 1.5
    # Of some in a row, each goes where it has to once the one in its way has.
    for late in ({5: 90.0, 6: 90.0, 7: 90.0}, {5: -90.0, 6: -90.0, 7: -90.0}):
        over, noted = gone_over(stretched(tmp_path, 4 if late[5] > 0 else 7))
        moved = _Looked(over, noted, noted).moved(late)
        assert moved.times[5:8] == [noted[corner] - late[corner] for corner in (5, 6, 7)]
    # One with no room between the two stays where it is.
    tight = [*times[:5], 400.0, 403.0, 406.0, *times[8:]]
    assert _Looked(walk, times, tight).moved({6: -50.0}).times[6] == 403.0


def test_what_others_say_of_a_corner_that_is_moved_is_what_they_say_of_one_that_was_there(
    tmp_path, mapa
):
    # It is worked out once for each moment that it and the ones beside it are at.
    known, files = read_map(mapa), walked(tmp_path, late={5: 30})
    walk, times = gone_over(files, known)
    looked = _Looked(walk, times, times)
    moved = looked.moved({5: 30.0})
    fresh, _ = gone_over(files, known)
    assert moved.heard == _Looked(fresh, times, moved.times).heard
    assert moved.heard != looked.heard
    assert looked.moved({5: 0.0}).heard == looked.heard
    asked = len(walk.said)
    looked.moved({5: 30.0})
    assert len(walk.said) == asked == 13 + 3  # the corner and the ones beside it
    for end in (0, 12):
        moved = looked.moved({end: 20.0})
        assert moved.heard == _Looked(fresh, times, moved.times).heard
        assert moved.heard[end] != looked.heard[end]


# --- What is said of it --------------------------------------------------------


def test_the_report_says_when_it_would_have_been_and_why(tmp_path, mapa):
    walk = walked(tmp_path, late={5: 30})
    found = checked(walk, read_map(mapa))
    said = unwrapped(format_corner_check(found, "aaaa.txt", range(1, 14), "mapa.jsonl"))
    (one,) = found.off
    assert said.startswith(
        "1 of the 13 corners of aaaa.txt looks noted at the wrong time: line 6, "
    )
    assert f"{one.point.time:%H:%M:%S}, Real y 05 Noted {one.late_s:.0f} s late, " in said
    give = f"give or take {2 * one.doubt_s:.0f}: {one.fits:%H:%M:%S} would fit. The block before it"
    assert f"{give} took 98 s and the one after it 43, which at the pace of the walk are " in said
    assert "What the others heard has it " in said
    assert "at 13 of them by what 2 other outings of mapa.jsonl heard. One that is " in said
    assert f"One that is {found.shows_s} s off nearly always shows." in said
    assert "The whole of" not in said
    for lines in ((), range(1, 13)):  # read out of a pipe, or changed in the meantime
        said = format_corner_check(found, "aaaa.txt", lines)
        assert f"\n  {one.point.time:%H:%M:%S}, Real y 05\n" in said


def test_the_report_says_which_others_were_put_right_for_what_a_block_took(tmp_path):
    found = checked(walked(tmp_path, late={4: 30, 5: 30, 6: 30, 9: 30}))
    said = unwrapped(format_corner_check(found, "aaaa.txt", range(1, 14)))
    assert said.startswith("4 of the 13 corners of aaaa.txt look noted at the wrong time: line 5, ")
    for one, with_which in zip(
        found.off,
        (
            "With the next one put right, the",
            "With the one before it and the next one put right, the",
            "With the one before it put right, the",
            "The",
        ),
        strict=True,
    ):
        before, after = f"{one.before.took_s:.0f}", f"{one.after.took_s:.0f}"
        blocks = f"block before it took {before} s and the one after it {after}, which at the"
        assert f"{one.fits:%H:%M:%S} would fit. {with_which} {blocks}" in said


def test_the_report_says_what_there_was_to_go_by(tmp_path):
    found = checked(walked(tmp_path))
    said = unwrapped(format_corner_check(found, "aaaa.txt"))
    assert said.startswith("None of the 13 corners of aaaa.txt looks noted at the wrong time. By")
    assert "the pace of the walk, which is 1.4 m/s and from block to block keeps within 5%" in said
    assert (
        "by nothing else: there is no map of what other outings heard. Nothing can be told of 2 "
        "of them, for want of a block on one side. One that is " in said
    )
    others = replace(found, heard=11, outings=("otra",))
    said = unwrapped(format_corner_check(others, "aaaa.txt"))  # with no name for the map
    assert "and at 11 of them by what 1 other outing of the map heard." in said
    alone = unwrapped(format_corner_check(found, "aaaa.txt", known="mapa.jsonl"))
    assert "by nothing else: no other outing of mapa.jsonl was down enough of it." in alone
    blind = unwrapped(format_corner_check(replace(found, shows_s=inf), "aaaa.txt"))
    assert "changes too much from block to block for one that is off to show." in blind
    none = unwrapped(format_corner_check(CornersChecked(found.points[:3]), "aaaa.txt"))
    assert none.startswith("There is no telling whether a corner of aaaa.txt was noted late.")


def test_the_report_says_what_else_looks_the_same_by_the_pace_alone(tmp_path, mapa):
    walk = walked(tmp_path, late={5: 30})
    same = (
        "By the pace alone, a wait on one block made up for on the next looks the same, and so do "
        "coordinates that are some way off along the street."
    )
    assert same in unwrapped(format_corner_check(checked(walk), "aaaa.txt"))
    assert same not in unwrapped(format_corner_check(checked(walk, read_map(mapa)), "aaaa.txt"))
    assert same not in unwrapped(format_corner_check(checked(walked(tmp_path)), "aaaa.txt"))


def test_an_end_is_told_with_its_one_block(tmp_path, mapa):
    known = read_map(mapa)
    first = format_corner_check(checked(walked(tmp_path, late={0: 35}), known), "aaaa.txt")
    assert "The block after it took 35 s, which at the pace of the walk is 7" in unwrapped(first)
    assert "block before" not in first
    last = format_corner_check(checked(walked(tmp_path, late={12: -35}), known), "aaaa.txt")
    assert "The block before it took 34 s, which at the pace of the walk is 7" in unwrapped(last)
    assert "Noted 3" in last
    assert " s early, " in last
    assert "What the others heard has it at " in last


def test_a_whole_notebook_that_is_off_is_said_to_be(tmp_path, mapa):
    walk = walked(tmp_path, late=dict.fromkeys(range(13), -40))
    found = checked(walk, read_map(mapa))
    said = unwrapped(format_corner_check(found, "aaaa.txt", known="mapa.jsonl"))
    assert said.startswith("The whole of aaaa.txt looks some ")
    assert " s early, by what 2 other outings of mapa.jsonl heard. A watch that is not " in said
    assert "None of the" not in said


def test_a_notebook_without_the_seconds_is_told_that_it_is_early_for_that(tmp_path, mapa):
    log, note = walked(tmp_path)
    lines = note.read_text(encoding="utf-8").splitlines()
    note.write_text("\n".join(one[:5] + one[8:] for one in lines), encoding="utf-8")
    found = checked((log, note), read_map(mapa))
    assert found.off == ()
    assert -45 <= found.whole_s <= -15
    said = unwrapped(format_corner_check(found, "aaaa.txt", known="mapa.jsonl"))
    assert " s early, by what 2 other outings of mapa.jsonl heard. Its times have no sec" in said
    assert "watch" not in said
    # Late is not what that makes it, and there it is something else.
    late = unwrapped(format_corner_check(replace(found, whole_s=40.0), "aaaa.txt"))
    assert " s late, by what 2 other outings of the map heard. A watch that is not " in late
    # Nor with seconds that happen to be none at one corner, as they are at one in sixty.
    points = (
        replace(found.points[0], time=found.points[0].time.replace(second=7)),
        *found.points[1:],
    )
    watch = unwrapped(format_corner_check(replace(found, points=points), "aaaa.txt"))
    assert " s early, by what 2 other outings of the map heard. A watch that is not " in watch


# --- The notebook put right ----------------------------------------------------


def misnoted(points, corner, late):
    return Misnoted(corner, points[corner], late, 2.0, None, None, None)


def test_a_corner_is_put_right_and_every_other_line_is_as_it_was(tmp_path):
    log, note = walked(tmp_path, late={5: 30})
    rows = note.read_text("utf-8").splitlines()
    rows[5] += "  # el kiosco  "
    text = "\ufeff# Calle Real\r\n\r\n" + "\r\n".join(rows) + "\r\n"
    note.write_bytes(text.encode())
    points = reconcile(log, note).waypoints
    written = put_right(note, [misnoted(points, 5, 30.4)], points)
    was, now = text.splitlines(keepends=True), written.splitlines(keepends=True)
    assert [n for n, (a, b) in enumerate(zip(was, now, strict=True)) if a != b] == [7]
    fits, noted = (points[5].time - timedelta(seconds=30)), points[5].time
    assert now[7] == (
        was[7].replace(f"{noted:%H:%M:%S}", f"{fits:%H:%M:%S}").rstrip()
        + f"; noted {noted:%X}  \r\n"
    )


def test_a_corner_on_the_first_line_is_put_right_with_the_mark_of_the_file_before_it(tmp_path):
    log, note = walked(tmp_path, late={0: 35})
    note.write_text(f"\ufeff{note.read_text('utf-8')}", encoding="utf-8")
    points = reconcile(log, note).waypoints
    first = put_right(note, [misnoted(points, 0, 35.0)], points).splitlines()[0]
    assert first.startswith(f"\ufeff{points[0].time - timedelta(seconds=35):%H:%M:%S} Real y 00 @ ")
    assert first.endswith(f"  # noted {points[0].time:%H:%M:%S}")


def test_a_corner_pressed_late_has_its_time_written_and_the_rest_keep_their_marks(tmp_path):
    log, note = walked(tmp_path, late={5: 30, 6: 30, 9: -30}, pressed=True)
    marks = button_marks(read_log(log))
    found = checked((log, note))
    points = found.points
    wrong = [misnoted(points, corner, late) for corner, late in ((5, 30.0), (6, 30.0), (9, -30.0))]
    was = note.read_text("utf-8").splitlines()
    now = put_right(note, wrong, points, marks).splitlines()
    # The next after each run of them is given its number, and no other needs one.
    assert [n for n, (a, b) in enumerate(zip(was, now, strict=True)) if a != b] == [5, 6, 7, 9, 10]
    assert now[7] == f"#8 {was[7]}"
    assert now[10] == f"#11 {was[10]}"
    assert now[5].startswith(f"{points[5].time - timedelta(seconds=30):%H:%M:%S} Real y 05")


def test_the_first_mark_is_as_free_as_any_other_once_its_corner_has_a_time(tmp_path):
    log, note = walked(tmp_path, late={0: 30}, pressed=True)
    marks, points = button_marks(read_log(log)), reconcile(log, note).waypoints
    was = note.read_text("utf-8").splitlines()
    now = put_right(note, [misnoted(points, 0, 30.0)], points, marks).splitlines()
    assert now[1:] == [f"#2 {was[1]}", *was[2:]]
    assert now[0].startswith(f"{points[0].time - timedelta(seconds=30):%H:%M:%S} Real y 00")


def test_one_with_its_number_leaves_it_and_the_next_has_its_own_already(tmp_path):
    log, note = walked(tmp_path, late={5: 30}, pressed=True)
    rows = note.read_text("utf-8").splitlines()
    rows[5], rows[6] = f"#6 {rows[5]}", f"  #7 {rows[6]}"
    note.write_text("\n".join(rows) + "\n", encoding="utf-8")
    marks, points = button_marks(read_log(log)), reconcile(log, note).waypoints
    now = put_right(note, [misnoted(points, 5, 30.0)], points, marks).splitlines()
    assert [n for n, (a, b) in enumerate(zip(rows, now, strict=True)) if a != b] == [5]
    assert now[5].startswith(f"{points[5].time - timedelta(seconds=30):%H:%M:%S} Real y 05")


def test_a_line_with_its_date_keeps_it_and_one_moved_past_midnight_is_given_one(tmp_path):
    noted = [at(second) for second in (0, 60, 120)]
    midnight = noted[0].replace(hour=0, minute=0, second=10) + timedelta(days=1)
    times = [midnight - timedelta(seconds=70), midnight, midnight + timedelta(seconds=70)]
    note = tmp_path / "noche.txt"
    note.write_text(
        f"date {times[0]:%Y-%m-%d}\n{times[0]:%H:%M:%S} A\n{times[1]:%H:%M:%S} B\n"
        f"{times[2]:%Y-%m-%d %H:%M:%S} C\n",
        encoding="utf-8",
    )
    points = [Waypoint(when, name) for when, name in zip(times, "ABC", strict=True)]
    now = put_right(note, [misnoted(points, 1, 20.0), misnoted(points, 2, 5.0)], points)
    _, first, second, third = now.splitlines()
    assert first == f"{times[0]:%H:%M:%S} A"
    assert second == f"{times[0]:%Y-%m-%d} 23:59:50 B  # noted 00:00:10"
    assert third == f"{times[2]:%Y-%m-%d} 00:01:15 C  # noted 00:01:20"


def test_a_notebook_that_would_not_read_back_as_that_is_not_written(tmp_path):
    log, note = walked(tmp_path, late={5: 30})
    points = reconcile(log, note).waypoints
    past = misnoted(points, 5, 200.0)  # before the corner above it
    with pytest.raises(NotebookError, match="not written"):
        put_right(note, [past], points)
    target = tmp_path / "bien.txt"
    found = replace(checked((log, note)), off=(past,))
    with pytest.raises(NotebookError, match="not written"):
        write_put_right(note, target, found)
    assert not target.exists()


def test_a_notebook_put_right_is_never_written_over_another(tmp_path):
    log, note = walked(tmp_path, late={5: 30})
    found, target = checked((log, note)), tmp_path / "bien.txt"
    write_put_right(note, target, found)
    assert checked((log, target)).off == ()
    assert target.read_text("utf-8").count("# noted ") == 1
    with pytest.raises(NotebookError, match="already there and was left alone"):
        write_put_right(note, target, found)


def test_when_it_would_fit_is_to_the_second():
    point = Waypoint(at(100) + timedelta(milliseconds=700), "A")
    assert Misnoted(0, point, 27.4, 2.0, Block(1, 1, 1), None, None).fits == at(73)


# --- The walks of a map --------------------------------------------------------


def of(mapa, *folders):
    """What `check_map_corners` has of a map, by the walk's name, with those folders to look in."""
    walks = check_map_corners(read_map(mapa), read_sources(mapa), Files(folders))
    return {one.outing.rpartition("/")[2]: one for one in walks}


def test_each_walk_of_a_map_is_asked_by_the_notebook_that_placed_it(tmp_path, mapa):
    folder = tmp_path / "paseos"
    log, note = walked(folder, late={5: 30})
    note.write_text(f"# de ida\n\n{note.read_text('utf-8')}", encoding="utf-8")
    add_to_map(mapa, log, note)
    walks = of(mapa, folder, tmp_path / "otros")
    assert list(walks) == [SECOND, THIRD, FIRST]  # as the map has them
    assert [len(one.checked.off) for one in walks.values()] == [0, 0, 1]
    assert walks[FIRST].notebook == str(note)
    said = unwrapped(format_walk_check(walks[FIRST], "mapa.jsonl"))
    assert said.startswith(f"{walks[FIRST].outing.rpartition('/')[0]}/")
    assert f"1 of the 13 corners of {note} looks noted at the wrong time: line 8, " in said
    well = format_walk_check(walks[SECOND], "mapa.jsonl").splitlines()
    there = tmp_path / "otros" / "bbbb.txt"
    assert unwrapped(" ".join(well[1:])) == (
        f"None of the 13 corners of {there} looks noted at the wrong time or in the wrong place, "
        "and half of them were noted within 1 s of when they were passed."
    )


def test_the_notebook_of_a_walk_is_read_out_of_the_dataset_that_has_it(
    tmp_path, mapa, capsys, monkeypatch
):
    # The one that somebody has since changed is not the one that the map was made by.
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "paseos"
    log, note = walked(folder, late={5: 30})
    add_to_map(mapa, log, note)
    dataset.create(log, folder / "datasets" / "uno", notebook=note)
    note.write_text("17:00:00 A\n", encoding="utf-8")
    log.unlink()
    walks = of(mapa, folder, tmp_path / "otros")
    assert walks[FIRST].notebook == "paseos/datasets/uno/notebook.txt"
    assert off(walks[FIRST].checked) == {5: pytest.approx(30, abs=5)}
    # Where a file of one is not to be found, how many datasets were looked in is said too.
    asked = ["--check-corners", "--map", str(mapa), "--dir", str(folder)]
    assert cli.main(asked) == 0
    out, err = capsys.readouterr()
    assert "not found." in out and err == ""
    assert " and the dataset there. --dir takes the folder of the logs.\n" in out
    # And with every file there, what is not right of a dataset is told where a walk could not be
    # asked, with others after it that could: of this one the notebook that somebody changed is
    # all that is left.
    monkeypatch.chdir(tmp_path / "otros")
    add_to_map(mapa, *walked(tmp_path / "otros", "dddd4444" * 4, 1))
    assert cli.main(asked) == 0
    assert capsys.readouterr().err == ""
    kept = folder / "datasets" / "uno" / "notebook.txt"
    kept.write_text("17:00:00 A\n", encoding="utf-8")
    assert cli.main(asked) == 0
    out, err = capsys.readouterr()
    assert "Looked in" not in out
    assert "aaaa.txt has been changed since the walk went" in " ".join(out.split())
    assert err == f"note: {kept}: not the file that the manifest beside it says\n"


def test_a_walk_that_a_map_has_by_two_notebooks_is_asked_of_each(tmp_path, mapa):
    # The one that goes before says a line more, and nothing from the seventh corner on, so
    # the rest is by the other, whose lines are numbered otherwise. All of it was asked of the
    # notebook of its first scan.
    folder, ours, theirs = tmp_path / "paseos", tmp_path / "nuestro.jsonl", tmp_path / "suyo.jsonl"
    log, note = walked(folder, late={3: 30, 9: 30})
    add_to_map(ours, log, note, by_movement=True)
    _, other = walked(folder, note="otra")
    rows = other.read_text("utf-8").splitlines(keepends=True)[:7]
    clock, _, corner = rows[2].partition(" ")
    rows.insert(3, f"{clock[:-1]}{int(clock[-1]) + 1} {corner}")  # a second at that corner
    other.write_text("".join(rows), encoding="utf-8")
    add_to_map(theirs, log, other)
    merge_maps(mapa, [ours, theirs])
    *_, one, rest = check_map_corners(
        read_map(mapa), read_sources(mapa), Files([folder, tmp_path / "otros"])
    )
    assert one.outing == rest.outing and one.notebook == str(other)
    assert (one.checked.off, len(one.checked.points)) == ((), 8)
    # The corner that it has late where the map goes by the other puts nothing anywhere.
    assert rest.notebook == f"{note}, lines 7 to 13," and len(rest.checked.points) == 7
    assert off(rest.checked) == {3: pytest.approx(30, abs=5)}
    said = unwrapped(format_walk_check(rest, "mapa.jsonl"))
    assert f"1 of the 7 corners of {note}, lines 7 to 13, looks noted at the wrong time: " in said
    assert "time: line 10, " in said
    # And neither part is another outing that was down the same blocks.
    assert "by what 2 other outings of mapa.jsonl heard" in said
    # Nor are the two parts of one of those.
    known = read_map(mapa)
    half = [one for one in known if SECOND in one.outing][60:]
    halves = [replace(one, outing=f"vuelta/{SECOND}") if one in half else one for one in known]
    assert len({one.outing for one in halves}) == 4
    *_, rest = check_map_corners(halves, read_sources(mapa), Files([folder, tmp_path / "otros"]))
    assert "by what 2 other outings of" in unwrapped(format_walk_check(rest, "mapa.jsonl"))


def test_a_map_that_has_a_walk_twice_is_asked_of_the_notebook_of_each(tmp_path, mapa):
    # As `cat` leaves two that both have it, one of them with a corner put right.
    folder = tmp_path / "paseos"
    was, now = tmp_path / "antes.jsonl", tmp_path / "ahora.jsonl"
    log, note = walked(folder, late={5: 30})
    add_to_map(was, log, note)
    _, right = walked(folder, note="bien")
    add_to_map(now, log, right)
    with mapa.open("ab") as file:
        file.write(was.read_bytes() + now.read_bytes())
    *_, one, other = check_map_corners(
        read_map(mapa), read_sources(mapa), Files([folder, tmp_path / "otros"])
    )
    assert (one.notebook, other.notebook) == (str(note), str(right))
    assert off(one.checked) == {5: pytest.approx(30, abs=3)} and other.checked.off == ()


def test_one_pressed_with_the_button_is_read_with_the_marks_of_its_log(tmp_path, mapa):
    folder = tmp_path / "paseos"
    add_to_map(mapa, *walked(folder, late={5: 30}, pressed=True))
    assert off(of(mapa, folder, tmp_path / "otros")[FIRST].checked) == {5: pytest.approx(30, abs=3)}


def test_one_that_was_walked_past_midnight_is_read_by_the_day_it_began(tmp_path, mapa):
    folder, began = tmp_path / "paseos", at(0)
    to_midnight = began.replace(hour=23, minute=57, second=0) - began
    log, note = walked(folder, late={5: 30}, start=to_midnight.seconds)
    assert note.read_text("utf-8").count("\n00:0") > 6
    add_to_map(mapa, log, note)
    found = of(mapa, folder, tmp_path / "otros")[FIRST].checked
    assert off(found) == {5: pytest.approx(30, abs=3)}
    assert found.heard == 13


def test_a_walk_whose_files_are_not_there_or_have_changed_says_so(tmp_path, mapa):
    folder = tmp_path / "paseos"
    log, note = walked(folder)
    add_to_map(mapa, log, note)
    nowhere = tmp_path / "vacia"
    nowhere.mkdir()
    lost = of(mapa, nowhere)[FIRST]
    assert lost.why_not == "aaaa.jsonl and aaaa.txt were not found."
    assert lost.lost == ("aaaa.jsonl", "aaaa.txt")
    note.write_text(note.read_text("utf-8") + "# fin\n", encoding="utf-8")
    changed = of(mapa, folder)[FIRST]
    assert changed.why_not.startswith(f"{note} has been changed since the walk went into the map")
    assert changed.lost == ()
    note.unlink()
    alone = of(mapa, folder)[FIRST]
    assert (alone.why_not, alone.lost) == ("aaaa.txt was not found.", ("aaaa.txt",))
    # And it is asked all the same, by the corners as the map has them.
    for one in (lost, changed, alone):
        assert (one.checked.off, one.notebook, one.lines) == ((), "its notebook", ())
        assert one.checked.there == tuple(range(13))
    said = format_walk_check(alone, "mapa.jsonl")
    assert unwrapped(said) == (
        f"{changed.outing.replace(FIRST, FIRST[:8])} aaaa.txt was not found. So this is by the "
        "corners as the map has them. None of the 13 corners of its notebook looks noted at the "
        "wrong time or in the wrong place, and half of them were noted within 1 s of when they "
        "were passed."
    )


def test_a_log_that_lost_a_mark_since_is_no_end_of_the_rest(tmp_path, mapa):
    folder = tmp_path / "paseos"
    log, note = walked(folder, pressed=True)
    add_to_map(mapa, log, note)
    rows = log.read_text("utf-8").splitlines(keepends=True)
    marked = [row for row in rows if '"mark"' in row]
    log.write_text("".join(row for row in rows if row != marked[-1]), encoding="utf-8")
    walks = of(mapa, folder, tmp_path / "otros")
    assert "every mark in the log is used up (12 of them)" in walks[FIRST].why_not
    # Which the map had when it was made, and has still.
    assert walks[FIRST].notebook == "its notebook" and len(walks[FIRST].checked.points) == 13
    assert walks[SECOND].checked is not None and walks[SECOND].why_not == ""


def test_a_walk_that_the_times_of_no_notebook_placed_is_not_asked(tmp_path):
    path = tmp_path / "mapa.jsonl"
    log, note = walked(tmp_path / "paseos")
    add_to_map(path, log, note)
    rows = path.read_text("utf-8").splitlines(keepends=True)
    source, prints = json.loads(rows[0]), rows[1:]
    source["placed"]["gps"] = {"file": "gps.jsonl", "sha256": "0" * 64}
    path.write_text(json.dumps(source) + "\n" + "".join(prints), encoding="utf-8")
    assert of(path)[FIRST].why_not.startswith("A GPS says where each of its scans was")
    path.write_text("".join(prints), encoding="utf-8")  # as an Enodia up to 0.16.0 had it
    assert of(path)[FIRST].why_not.endswith("--map-upgrade finds out.")


def test_a_walk_of_a_map_that_has_too_little_to_go_by_says_that(tmp_path):
    path, folder = tmp_path / "mapa.jsonl", tmp_path / "paseos"
    add_to_map(path, *walked(folder, took=TOOK[:3]))
    assert "There is no telling whether" in format_walk_check(of(path, folder)[FIRST], "m")
    assert format_walk_check(WalkChecked("ayer", why_not="No."), "m") == "ayer\n  No."


# --- From the command line -----------------------------------------------------


@pytest.fixture
def at_home(tmp_path, monkeypatch):
    """A home with nothing in it but what these put there, and the folder somebody is in."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    here = tmp_path / "aca"
    here.mkdir()
    monkeypatch.chdir(here)
    return here


def ran(capsys, *command):
    """What a command printed, in one line, once it ended as it should."""
    assert cli.main(list(map(str, command))) == 0
    return unwrapped(capsys.readouterr().out)


def test_the_corners_of_a_notebook_are_checked_from_the_command_line(at_home, mapa, capsys):
    log, note = walked(at_home, late={5: 30})
    command = ["--reconcile", log.name, note.name, "--check-corners"]
    alone = ran(capsys, *command)
    assert alone.startswith("1 of the 13 corners of aaaa.txt looks noted at the wrong time: line 6")
    assert "there is no map of what other outings heard." in alone
    assert alone.endswith("--out FILE writes a copy of the notebook with that put right.")
    found = ran(capsys, *command, "--map", mapa)
    assert f"by what 2 other outings of {mapa} heard." in found
    # One's own map is asked without being named, as it is by --locate.
    home = at_home.parent / "home" / "enodia" / "map"
    home.mkdir(parents=True)
    mapa.rename(home / "map.jsonl")
    assert f"by what 2 other outings of {home / 'map.jsonl'} heard." in ran(capsys, *command)


def test_the_notebook_put_right_is_written_where_it_is_asked_for(at_home, mapa, capsys):
    log, note = walked(at_home, late={5: 30}, pressed=True)
    command = ["--reconcile", log.name, note.name, "--check-corners", "--map", str(mapa)]
    before = note.read_bytes()
    said = ran(capsys, *command, "--out", "bien.txt")
    assert "bien.txt is aaaa.txt with 1 corner put right, and when each was noted in" in said
    assert "--map-add" not in said
    assert note.read_bytes() == before
    right = ran(capsys, "--reconcile", log.name, "bien.txt", "--check-corners", "--map", mapa)
    assert right.startswith(
        "None of the 13 corners of bien.txt looks noted at the wrong time or in the wrong place."
    )
    assert "--out" not in right
    # There is nothing to write of that one, and what is there is never written over.
    again = ["--reconcile", log.name, "bien.txt", "--check-corners", "--map", str(mapa)]
    assert "Nothing was written to otra.txt" in ran(capsys, *again, "--out", "otra.txt")
    assert not (at_home / "otra.txt").exists()
    assert cli.main([*command, "--out", "bien.txt"]) == 1
    assert "bien.txt is already there and was left alone" in capsys.readouterr().err


def test_a_walk_goes_back_into_the_map_by_the_notebook_put_right(at_home, mapa, capsys):
    log, note = walked(at_home, late={5: 30})
    on = ["--map", mapa]
    added = ran(capsys, "--map-add", log.name, note.name, *on)
    assert "169 fingerprints from the outing of " in added
    assert "1 of the 13 corners of aaaa.txt looks noted at the wrong time: line 6, " in added
    assert "--map-add LOG FILE --replace puts the walk in the map by it." in added
    wrong = {one.time: one.place.fraction for one in read_map(mapa) if FIRST in one.outing}
    command = ["--reconcile", log.name, note.name, "--check-corners", *on, "--out", "bien.txt"]
    assert "--map-add LOG NOTEBOOK --replace, with that one, puts the walk" in ran(capsys, *command)

    refused = ran(capsys, "--map-add", log.name, "bien.txt", *on)
    assert "is already in " in refused
    assert "nothing added. What the map has was placed by another notebook, or in an" in refused
    assert refused.endswith("--replace takes that out and puts this in its place.")
    assert "--replace" not in ran(capsys, "--map-add", log.name, note.name, *on)  # the same one
    assert {one.time: one.place.fraction for one in read_map(mapa) if FIRST in one.outing} == wrong

    put = ran(capsys, "--map-add", log.name, "bien.txt", *on, "--replace")
    assert f"put in {mapa}, in place of the 169 it had of it None of the 13 corners of bien" in put
    now = {one.time: one.place.fraction for one in read_map(mapa) if FIRST in one.outing}
    assert now.keys() == wrong.keys()
    assert sum(now[when] != wrong[when] for when in now) > 20  # those of the two blocks
    assert len(read_sources(mapa)) == 3
    assert "looks noted at the wrong time: line" not in ran(capsys, "--check-corners", *on)


def test_one_that_was_not_there_is_added_by_replace_too(at_home, capsys):
    log, note = walked(at_home)
    said = ran(capsys, "--map-add", log.name, note.name, "--map", "m.jsonl", "--replace")
    assert "added to m.jsonl, which had none None of the 13 corners of aaaa.txt looks noted" in said
    # With nobody else in it there is nothing but the pace to go by.
    assert "at the wrong time, and half of them were noted within " in said
    assert said.endswith(
        "That is by the pace of the walk alone, since no other outing of m.jsonl was down enough "
        "of it."
    )


def test_a_walk_with_a_notebook_that_is_all_late_says_so_as_it_goes_in(at_home, mapa, capsys):
    log, note = walked(at_home, late=dict.fromkeys(range(13), 40))
    said = ran(capsys, "--map-add", log.name, note.name, "--map", mapa)
    assert "The whole of aaaa.txt looks some " in said
    assert "--out" not in said  # no corner of it is any more off than the next
    assert said.endswith("--map-add LOG NOTEBOOK --replace puts the walk in the map by it.")
    # So there is nothing to write, and which of the two things it was is not for it to say.
    command = ["--reconcile", log.name, note.name, "--check-corners", "--map", mapa]
    assert "--out" not in ran(capsys, *command)
    assert "Nothing was written to otra.txt: all of it is off alike, and whether that was the " in (
        ran(capsys, *command, "--out", "otra.txt")
    )
    assert not (at_home / "otra.txt").exists()


def test_every_walk_of_a_map_is_checked_when_no_log_is_given(at_home, mapa, capsys):
    others = at_home.parent / "otros"
    log, note = walked(at_home, late={5: 30})
    ran(capsys, "--map-add", log.name, note.name, "--map", mapa)
    said = ran(capsys, "--check-corners", "--map", mapa, "--dir", others)
    assert said.count("None of the 13 corners of ") == 2
    assert said.count("1 of the 13 corners of aaaa.txt looks ") == 1  # and not all the way there
    assert "Looked in" not in said
    lost = ran(capsys, "--check-corners", "--map", mapa)  # the folder of the others is not said
    assert lost.count("not found.") == 2
    assert lost.endswith("--dir takes the folder of the logs.")


def test_a_map_that_is_not_there_is_an_error_and_no_empty_map(at_home, capsys):
    log, note = walked(at_home)
    for command in (
        ["--check-corners", "--map", "nada.jsonl"],
        ["--reconcile", log.name, note.name, "--check-corners", "--map", "nada.jsonl"],
    ):
        assert cli.main(command) == 1
        assert "error: nada.jsonl: no such map." in capsys.readouterr().err
    (at_home / "una").mkdir()
    assert cli.main(["--check-corners", "--map", "una"]) == 1
    assert capsys.readouterr().err.startswith("error: ")
    (at_home / "vacio.jsonl").touch()
    said = ran(capsys, "--check-corners", "--map", "vacio.jsonl")
    assert said == "There is nothing in vacio.jsonl."


@pytest.mark.parametrize(
    ("command", "why"),
    [
        (["--reconcile", "a", "b", "--check-corners", "--gps", "c"], "is for a walk without one"),
        (["--check-corners", "--match", "signal"], "--match: not meaningful with --check-cor"),
        (
            ["--reconcile", "a", "b", "--check-corners", "--weigh", "alike", "--along", "matches"],
            "--weigh, --along: not meaningful with --check-corners",
        ),
        (["--reconcile", "a", "b", "--out", "c"], "--out: only meaningful together with"),
        (["--check-corners", "--out", "c"], "--out: only meaningful together with"),
        (["--check-corners", "--map-add", "a", "b"], "each of these is a command of its own"),
        (["--check-corners", "--check-map"], "each of these is a command of its own"),
        (["--check-corners", "--assistant"], "--check-corners is a command of its own"),
        (["--check-corners", "--sweep", "busy"], "not with --check-corners"),
        (["--reconcile", "a", "b", "--replace"], "--replace: only meaningful together with"),
        (["--reconcile", "a", "b", "--map", "c"], "--map: only meaningful together with"),
    ],
)
def test_what_does_not_go_with_it_is_refused(command, why, capsys):
    with pytest.raises(SystemExit):
        cli.main(command)
    assert why in unwrapped(capsys.readouterr().err)


# --- By a notebook that calls the corners otherwise, and with two laptops ------------------


def in_other_words(note):
    text = note.read_text("utf-8")
    note.write_text(re.sub(r"Real y (\d\d)", r"\1 y Real", text), encoding="utf-8")


def test_what_others_heard_has_a_say_whatever_they_call_the_corners(tmp_path, mapa):
    log, note = walked(tmp_path / "paseos", late={5: 30})
    known = read_map(mapa)
    same_words = checked((log, note), known)
    in_other_words(note)
    found = checked((log, note), known)
    assert found.heard == same_words.heard > 0 and found.outings == same_words.outings
    assert off(found) == off(same_words) == {5: pytest.approx(30, abs=1)}
    assert found.points[5].name == "05 y Real"  # as its own notebook has it


def test_what_was_heard_on_the_way_there_is_not_taken_for_that_of_the_way_back():
    # Two who met half way, went down a block together and back, and parted. Each notebook of the
    # one is asked by what the other heard without that one, so the first of them without the way
    # there and the second without the way back. What is left for each has the same blocks in the
    # same order, as many scans in each and the same names, and by those alone it was worked out
    # for the first of the two and taken for what there was for the second.
    west = [(f"Rubio y {n}", (100 * n - 300, 0)) for n in range(4)]
    north = [(f"Sosa y {n}", (0, 100 * n)) for n in range(1, 4)]
    south = [(f"Terra y {n}", (0, 100 * n - 400)) for n in range(1, 4)]
    shared = [west[-1], ("Rubio y 4", (100, 0)), west[-1]]
    known = []
    for name, path in (
        ("mia", [*west[:-1], *shared, *north]),
        ("suya", [*south, *shared, *west[-2::-1]]),
    ):
        noted = [(corner, at, when - 1) for corner, at, when in each_80_s(path)]
        for half, some in (("una", noted[:5]), ("otra", noted[4:])):
            known += by_notebook(gone(path), f"{name}, {half}", *some, token=name)
    known = as_one(known)
    mine, theirs = dict.fromkeys(one.outing for one in known)
    walks = corners._WalksOfAMap(known, {})
    for walk, other in ((mine, theirs), (theirs, mine)):
        going, coming = [asked for _, asked in walks._set_against(walk, other)]
        block = "rubio y 3", "rubio y 4"
        assert going.ways[block] == (20, -1.0) and coming.ways[block] == (20, 1.0)
        assert going.around is not coming.around


def test_each_of_two_laptops_is_asked_by_its_own_notebook(tmp_path, mapa):
    # And neither of the two is an outing that has been down the same blocks on another day.
    folder = tmp_path / "paseos"
    add_to_map(mapa, *walked(folder))
    log, note = walked(folder, "dddd4444" * 4, late={5: 30}, note="otra")
    in_other_words(note)
    add_to_map(mapa, log, note)
    assert len(map_summary(read_map(mapa)).outings) == 3
    walks = of(mapa, folder, tmp_path / "otros")
    assert list(walks) == [SECOND, THIRD, FIRST, "dddd4444" * 4]
    first, other = walks[FIRST].checked, walks["dddd4444" * 4].checked
    assert off(first) == {} and off(other) == {5: pytest.approx(30, abs=3)}
    assert len(first.outings) == len(other.outings) == 2
