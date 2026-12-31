"""Which corners of a notebook a walk was not at, and which walk of a map has one that is wrong."""

import json
import re
from dataclasses import replace
from itertools import accumulate, pairwise
from math import hypot

import pytest
from test_corners import FIRST, SECOND, THIRD, off, ran, unwrapped
from test_geotag import at
from test_replay import EAST_ALONG_IT, SOUTH_OF_IT

from enodia import cli, corners
from enodia.astray import Elsewhere
from enodia.corners import (
    CornersChecked,
    Misnoted,
    WalkChecked,
    _by_the_fewest,
    _Fewest,
    _or_else,
    _Pair,
    _was_not_at,
    _ways_to_have_it,
    check_corners,
    check_map_corners,
    check_walk,
    format_corner_check,
    format_walk_check,
)
from enodia.fingerprint import add_to_map, read_map, read_sources
from enodia.reconcile import Waypoint, reconcile

# Three streets that go east side by side, a hundred metres from one another, with a corner every
# hundred metres and a router every twenty-three. And a lane between two of them that has none.
STREETS = {"Real": 0, "Colón": 100, "Rivera": 200}
SOUTH = STREETS | {"Alta": 155}
ROUTERS = [(23.0 * n, float(south)) for south in STREETS.values() for n in range(58)]
FOURTH = "dddd4444" * 4


def corner(street, number):
    return f"{street} y {number:02d}"


def there(street, number):
    """Where a corner is, as a notebook has it."""
    south = SOUTH[street] * SOUTH_OF_IT
    return f"{-34.9 - south:.6f}, {-56.2 + 100 * number * EAST_ALONG_IT:.6f}"


def heard_at(east, south):
    """What is heard from somewhere, up to some seventy metres off and louder the nearer."""
    return [
        {
            "ssid": f"R{number}",
            "bssid": f"00:00:5e:00:53:{number:02x}",
            "frequency": 2412,
            "signal_dbm": -40 - round(0.7 * away),
        }
        for number, (x, y) in enumerate(ROUTERS)
        if (away := hypot(x - east, y - south)) <= 70
    ]


def down(street, first=0, last=12):
    """The corners of a street, one after the other, from one end or from the other."""
    step = 1 if last >= first else -1
    return [(street, number) for number in range(first, last + step, step)]


def went(folder, path, name=FIRST, day=0, start=0, noted=None, late=(), moved=None, took=70):
    """A walk by some corners, a block every seventy seconds or so and a scan every five, with its
    notebook.

    :param noted: which corner some of them were noted as, by which of the walk they were.
    :param late: how many seconds after they were passed some of them were noted.
    :param moved: the coordinates that the notebook has some of them at.
    """
    folder.mkdir(exist_ok=True)
    noted, late, moved = noted or {}, dict(late), moved or {}
    places = [(100.0 * number, float(SOUTH[street])) for street, number in path]
    # From two seconds less to two more, since nobody goes down two blocks in the same time.
    spent = [took + (3 * nth) % 5 - 2 for nth in range(len(path) - 1)]
    passed = [0, *accumulate(spent)]
    first = 86400 * day + start
    rows = []
    for cycle, second in enumerate(range(0, passed[-1] + 1, 5), 1):
        block = next(n for n, (_, end) in enumerate(pairwise(passed)) if second <= end)
        gone = (second - passed[block]) / spent[block]
        (x, y), (to_x, to_y) = places[block], places[block + 1]
        rows.append(
            {
                "time": at(first + second).isoformat(),
                "event": "scan",
                "interface": "wlan0",
                "outing": name,
                "cycle": cycle,
                "networks": heard_at(x + gone * (to_x - x), y + gone * (to_y - y)),
            }
        )
    log, note = folder / f"{name[:4]}.jsonl", folder / f"{name[:4]}.txt"
    log.write_text("".join(json.dumps(one) + "\n" for one in rows), encoding="utf-8")
    lines = [
        f"{at(first + second + late.get(nth, 0)):%H:%M:%S} {corner(*noted.get(nth, one))} @ "
        f"{moved.get(nth) or there(*noted.get(nth, one))}"
        for nth, (one, second) in enumerate(zip(path, passed, strict=True))
    ]
    note.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log, note


# Down one street and back up the next one, which is what goes by both.
ROUND = [*down("Real"), *down("Colón", 12, 0)]
# Four corners of Real that somebody noted on the street beside it.
ON_COLÓN = {nth: ("Colón", nth) for nth in range(4, 8)}


def town_in(folder):
    """A map with two walks down Real and up Colón, on two days."""
    path = folder / "mapa.jsonl"
    add_to_map(path, *went(folder / "otros", ROUND, SECOND, -30))
    add_to_map(path, *went(folder / "otros", ROUND, THIRD, -20, took=74))
    return path


@pytest.fixture
def town(tmp_path):
    return town_in(tmp_path)


def checked(walk, known=()):
    return check_corners(reconcile(*walk), known)


def wrong(found):
    """Which corners are said to be in the wrong place, and where the walk was instead."""
    return {one.at: one.name for one in found.elsewhere}


# --- One walk against others ---------------------------------------------------


def test_a_street_noted_on_the_one_beside_it_is_told_corner_by_corner(tmp_path, town):
    # Each block of it took what a block takes, so by the pace of the walk there is nothing to say.
    walk = went(tmp_path / "mia", down("Real"), noted=ON_COLÓN)
    assert checked(walk).well
    found = checked(walk, read_map(town))
    assert found.off == () and not found.well
    assert wrong(found) == {nth: corner("Real", nth) for nth in range(4, 8)}
    assert found.there == (0, 1, 2, 3, 8, 9, 10, 11, 12)
    for one in found.elsewhere:
        assert one.away_m == pytest.approx(100, abs=8)
        assert set(one.there) == set(one.here) and len(one.there) == 2 and one.rival is None
        assert one.point.name == corner("Colón", one.at)
    said = unwrapped(format_corner_check(found, "mia.txt", list(range(1, 14)), "mapa.jsonl"))
    assert said.startswith("4 of the 13 corners of mia.txt look noted in the wrong place: line 5, ")
    assert "Colón y 04 The walk was 100 m from there, at Real y 04." in said
    assert (
        "What the walk heard around each of them is what 2 other outings of mapa.jsonl heard where "
        "this has it, and nothing like what others heard at the corner. The name of another corner "
        "does that, and so do coordinates that are of somewhere else."
    ) in said
    assert said.endswith("What others heard has the walk at 9 of them when its notebook does.")


@pytest.mark.parametrize("which", [0, 6, 12], ids=["the first", "one between two", "the last"])
def test_one_corner_by_the_name_of_another_is_told_wherever_it_is(tmp_path, town, which):
    walk = went(tmp_path / "mia", down("Real"), noted={which: ("Colón", which)})
    found = checked(walk, read_map(town))
    assert wrong(found) == {which: corner("Real", which)}
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert said.startswith("1 of the 13 corners of mia.txt looks noted in the wrong place: 17:")
    assert "What the walk heard around it is what 2 other outings" in said


def test_a_walk_that_is_right_is_at_all_of_its_corners(tmp_path, town):
    for path in (ROUND, down("Real", 12, 0), [*down("Real", 0, 6), *down("Colón", 6, 12)]):
        found = checked(went(tmp_path / "mia", path), read_map(town))
        assert (found.elsewhere, found.off) == ((), ()) and found.well
        assert found.there == tuple(range(len(path)))


@pytest.mark.parametrize("away", [("Colón", 6), ("Real", 9)], ids=["beside", "blocks away"])
def test_a_corner_that_others_have_somewhere_else_is_told_as_that(tmp_path, town, away):
    # The name is the right one, and what is wrong is where the notebook says it is. The scans are
    # what others heard at the corner of that name, which is not at those coordinates.
    walk = went(tmp_path / "mia", down("Real"), moved={6: there(*away)})
    found = checked(walk, read_map(town))
    (one,) = found.elsewhere
    assert (one.at, one.name) == (6, corner("Real", 6)) and one.rival is None
    metres = 100 if away[0] == "Colón" else 300
    assert one.away_m == pytest.approx(metres, abs=10)
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert (
        f"Real y 06 Others have that corner {one.away_m:.0f} m from there, which is where the walk "
        "was."
    ) in said
    assert "(another)" not in said  # which is how the two are told apart inside


def test_a_corner_noted_as_one_on_the_other_side_of_the_town_is_told(tmp_path, town):
    # The two blocks that it is between are a kilometre long by that notebook, and by those there
    # was no scan within twenty-five metres of the corner.
    walk = went(tmp_path / "mia", down("Real"), noted={2: ("Colón", 12)})
    found = checked(walk, read_map(town))
    (one,) = found.elsewhere
    assert (one.at, one.name) == (2, corner("Real", 2))
    assert one.away_m == pytest.approx(1005, abs=10)
    # And of the ones next to it, which are as far by the notebook, the walk is known to be there.
    assert found.there == (0, 1, *range(3, 13))
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert f" Colón y 12 The walk was {one.away_m:.0f} m from there, at Real y 02." in said


def test_a_corner_that_was_noted_late_is_one_that_the_walk_was_at(tmp_path, town):
    # Forty seconds on it was some way down the next block, and with that put right it is there.
    found = checked(went(tmp_path / "mia", down("Real"), late={6: 40}), read_map(town))
    assert off(found) == {6: pytest.approx(40, abs=5)}
    assert found.elsewhere == () and 6 in found.there


def test_nothing_is_said_of_where_a_walk_was_that_nobody_else_was_near(tmp_path, town):
    # Rivera is new to the map. What is heard there is not what is heard on the street beside it,
    # which is no reason to have the walk on that one.
    walk = went(tmp_path / "mia", down("Rivera"))
    found = checked(walk, read_map(town))
    assert found.elsewhere == () and found.there == () and found.heard == 0
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert "in the wrong place" not in said and "What others heard" not in said


def test_a_corner_that_nobody_was_ever_at_is_told_by_where_the_walk_was(tmp_path, town):
    # Down Real, with some of it noted on a street that the map has nobody on.
    noted = {nth: ("Rivera", nth) for nth in range(4, 8)}
    found = checked(went(tmp_path / "mia", down("Real"), noted=noted), read_map(town))
    assert wrong(found) == {nth: corner("Real", nth) for nth in range(4, 8)}
    assert all(one.here == () and len(one.there) == 2 for one in found.elsewhere)
    assert found.elsewhere[0].away_m == pytest.approx(200, abs=8)
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert "heard where this has it. The name of another corner does that" in said
    assert "nothing like what others heard at the corner" not in said


def test_a_corner_with_no_coordinates_is_where_others_have_it(tmp_path, town):
    log, note = went(tmp_path / "mia", down("Real"), noted={6: ("Colón", 6)})
    text = note.read_text("utf-8")
    note.write_text(re.sub(r"(Colón y 06) @ .*", r"\1", text), encoding="utf-8")
    (one,) = checked((log, note), read_map(town)).elsewhere
    assert (one.at, one.name) == (6, corner("Real", 6))
    assert one.point.coordinates is None and one.away_m == pytest.approx(100, abs=8)


# --- A watch that is off, and the notebook of another walk -----------------------


@pytest.mark.parametrize(
    "seconds", [90, 300, -420], ids=["as far as it looks", "five minutes slow", "seven fast"]
)
def test_a_watch_that_is_minutes_off_is_told_as_that(tmp_path, town, seconds):
    # Each corner is where the walk was some blocks before or after, and it was at all of them.
    late = dict.fromkeys(range(26), seconds)
    found = checked(went(tmp_path / "mia", ROUND, late=late), read_map(town))
    assert found.whole_s == pytest.approx(seconds, abs=12) and found.all_off
    assert found.elsewhere == () and len(found.there) > 15 and not found.another
    assert len(found.outings) == 2 and found.or_else == ()
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    how = "late" if seconds > 0 else "early"
    assert re.search(rf"The whole of mia.txt looks some \d+ s {how}, by what 2 other", said)
    assert "in the wrong place" not in said
    # As they were noted, half of them were nowhere near when they were passed.
    assert re.search(
        r"With the \d+ s taken out, half of them were noted within \d s of when they were passed, "
        rf"and what others heard has the walk at {len(found.there)} of them when its notebook does",
        said,
    )
    assert "Half of them were noted" not in said and "What others heard has" not in said


def test_who_says_that_all_of_it_is_off_is_known_with_no_corner_that_has_a_time(tmp_path):
    # As it was noted the walk has none of its corners between two blocks that the other was down,
    # so nothing is said of when any of them was. It was then said to be off by what 0 others heard.
    mapa = alone(tmp_path, down("Real"), SECOND, -30)
    path = [*down("Colón", 3, 0), *down("Real", 0, 5)]
    found = checked(went(tmp_path / "mia", path, late=dict.fromkeys(range(10), 60)), read_map(mapa))
    assert found.whole_s == pytest.approx(60, abs=8) and found.heard == 0
    assert [one[-32:] for one in found.outings] == [SECOND]


def test_as_far_as_it_looks_is_no_number_where_the_walk_is_at_no_corner_by_it(tmp_path):
    # The other one was ten minutes late, and nothing that the walk heard is where the map has it.
    # What it was the most like was as far as that looks, a minute and a half, and it was said that
    # all of its notebook was off by that.
    mapa = alone(tmp_path, ROUND, SECOND, -30, late=dict.fromkeys(range(26), 600))
    found = checked(went(tmp_path / "mia", down("Real", 0, 7)), read_map(mapa))
    assert (found.whole_s, found.there, found.elsewhere, found.or_else) == (None, (), (), ())


def test_the_notebook_of_another_walk_is_told_as_that(tmp_path, town):
    # The log of one that went down Real and the notes of one that came down Rivera and up Colón.
    log, _ = went(tmp_path / "mia", down("Real"))
    _, note = went(tmp_path / "suya", [*down("Colón", 12, 6), *down("Rivera", 6, 0)][:13], FOURTH)
    found = checked((log, note), read_map(town))
    assert found.another and found.whole_s is None and not found.all_off
    many = len(found.elsewhere)
    assert many > 6 and many > len(found.there)
    said = unwrapped(format_corner_check(found, "suya.txt", (), "mapa.jsonl"))
    assert f"{many} of the 13 corners of suya.txt look noted in the wrong place: " in said
    assert said.count("The walk was ") + said.count("Others have that corner") == 5
    assert f" and {many - 5} more " in said
    least = len(found.there) or "none"
    # And that is all. Neither its pace nor when each was noted is of this walk.
    assert said.endswith(
        f" With so many, and the walk at {least} of the rest, suya.txt looks to be of another walk."
    )
    late = replace(found, off=(Misnoted(3, found.points[3], 40, 2, None, None, None),), hand_s=9)
    assert format_corner_check(late, "suya.txt", (), "mapa.jsonl") == format_corner_check(
        found, "suya.txt", (), "mapa.jsonl"
    )


def test_corners_noted_from_far_off_are_told_by_how_far(tmp_path, town):
    # Now before each of them and now after it, by a quarter of a minute: none of them is one to
    # put right by itself, and all of what the walk heard is some metres from where it was.
    late = {nth: (16, 14, -13, 15, -17, -14)[nth % 6] for nth in range(1, 25)}
    found = checked(went(tmp_path / "mia", ROUND, late=late), read_map(town))
    assert found.loose and not found.well and 6.5 < found.hand_s < 17
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert f"Half of the corners of mia.txt were noted {found.hand_s:.0f} s or more from " in said
    assert "Where each is noted as it is crossed that is some 2 s." in said
    assert "Half of them were noted within" not in said
    well = checked(went(tmp_path / "bien", ROUND), read_map(town))
    assert well.hand_s < 3 and not well.loose


def test_a_corner_that_was_noted_on_the_way_to_it_is_not_taken_for_another():
    # In a notebook that is off all over there is no telling by how much one of them is, and what is
    # left of it is where the walk was.
    points = tuple(
        Waypoint(at(70 * number), corner("Real", number), -34.9, -56.2 + 0.001 * number)
        for number in range(4)
    )

    def told(*blocks):
        found = [
            Elsewhere(nth, points[nth], (0, 0), (0, 0), 62, None, block, ("b", "c"), ("b",), 0.8)
            for nth, block in enumerate(blocks, 1)
        ]
        whole = CornersChecked(points, elsewhere=tuple(found))
        return unwrapped(format_corner_check(whole, "mia.txt", (), "mapa.jsonl"))

    names = [one.name for one in points]
    said = told((names[0], names[1]), (names[3], names[2]))
    assert "Real y 01 The walk was 62 m from there, on the block before it. " in said
    assert "Real y 02 The walk was 62 m from there, on the block after it. " in said
    assert (
        "nothing like what others heard at the corner. One that was noted long before the walk got "
        "there does that, or long after, and so do coordinates that are further down the street."
    ) in said
    said = told((names[0], names[1]), (corner("Colón", 2), corner("Colón", 3)))
    assert "The walk was 62 m from there, on Colón, 02 to 03." in said
    assert "The name of another corner does that, and so do coordinates" in said


# --- Who has a say -------------------------------------------------------------


def alone(tmp_path, *walk, **how):
    """A map with one walk in it."""
    path = tmp_path / f"{len(list(tmp_path.glob('una-*')))}".replace("", "una-", 1)
    add_to_map(path, *went(tmp_path / path.name.replace("una-", "de-"), *walk, **how))
    return path


def test_with_one_other_walk_either_of_the_two_may_be_the_wrong_one(tmp_path):
    mapa = alone(tmp_path, ROUND, SECOND, -30)
    found = checked(went(tmp_path / "mia", down("Real"), noted=ON_COLÓN), read_map(mapa))
    assert set(wrong(found)) == {4, 5, 6, 7}
    (rival,) = {one.rival for one in found.elsewhere}
    assert rival.endswith(SECOND)
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    began = rival.partition("/")[0]
    assert said.startswith(
        "4 of the 13 corners of mia.txt look noted in the wrong place, or else those of "
        f"{began}/{SECOND[:8]} are: "
    )
    assert (
        "What the walk heard around each of them is what that one heard where this has it, and "
        "nobody else was there to say which of the two is right. Another walk down there would."
    ) in said


def test_people_who_go_out_at_the_same_hour_have_a_say_in_the_notes_of_each_other(tmp_path):
    # What was heard while a walk was going on was left out whoever heard it, and of some people
    # who map a town on one afternoon nobody had anything to say of what the rest had noted.
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, *went(tmp_path / "una", ROUND[::-1], SECOND, start=30))
    add_to_map(mapa, *went(tmp_path / "otra", down("Real", 12, 0), THIRD, start=60))
    found = checked(went(tmp_path / "mia", down("Real"), noted=ON_COLÓN), read_map(mapa))
    assert set(wrong(found)) == {4, 5, 6, 7} and len(found.outings) == 2
    # And somebody who goes along with it has none: that is a step from it all the way, with the
    # same notes or with the same mistake.
    beside = tmp_path / "al-lado.jsonl"
    add_to_map(beside, *went(tmp_path / "una", down("Real"), SECOND))
    found = checked(went(tmp_path / "mia", down("Real"), noted=ON_COLÓN), read_map(beside))
    assert (found.outings, found.there, found.elsewhere) == ((), (), ())


def test_somebody_who_was_with_a_walk_for_some_blocks_has_a_say_in_the_rest(tmp_path):
    # They set out together down Real, and some blocks on one of them turned back up Colón while
    # the other went on: of the blocks that they did together there is one account, and not two.
    mapa = tmp_path / "mapa.jsonl"
    path = [*down("Real", 0, 4), *down("Colón", 4, 0), *down("Rivera", 0, 4)]
    add_to_map(mapa, *went(tmp_path / "una", path, SECOND))
    add_to_map(mapa, *went(tmp_path / "otra", down("Real"), THIRD, -20))
    walk = went(tmp_path / "mia", down("Real"), noted={3: ("Colón", 3), 9: ("Colón", 9)})
    found = checked(walk, read_map(mapa))
    together, after = found.elsewhere
    assert (together.at, after.at) == (3, 9)
    # That one was at Real y 03 along with this walk, and so it is not asked. It was at Colón y 03
    # some minutes later, and that it is asked.
    assert [name.endswith(THIRD) for name in together.there] == [True]
    assert [name.endswith(SECOND) for name in together.here] == [True]


# --- A walk that arrives, and the ones that a map had ----------------------------


def received(mapa, walk):
    """What there is to say of a walk as it goes in a map, and of the ones that it is against."""
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    return wrong(found), {
        one.outing.rpartition("/")[2]: [(each.at, each.rival) for each in one.checked.elsewhere]
        for one in others
    }


def test_an_older_walk_with_the_wrong_street_is_found_when_somebody_goes_down_it(tmp_path):
    # Nothing showed it on the day that it went in the map, with nobody else down there.
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=ON_COLÓN)
    known, sources = read_map(mapa), read_sources(mapa)
    assert [one.checked.well for one in check_map_corners(known, sources)] == [True]
    # Somebody who is right goes by both of the streets. It is one against the other, and it is
    # said once, of the one that is asked about.
    walk = went(tmp_path / "mia", ROUND)
    found, others = check_walk(reconcile(*walk), known, sources)
    assert wrong(found) == {nth: corner("Colón", nth) for nth in range(4, 8)} and others == ()
    assert {one.rival.endswith(SECOND) for one in found.elsewhere} == {True}
    # With a third one it is that one, and nothing is left against this.
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, THIRD, -20))
    own, others = received(mapa, walk)
    assert own == {} and others == {SECOND: [(nth, None) for nth in range(4, 8)]}


def test_who_was_on_the_wrong_street_does_not_say_that_somebody_else_was(tmp_path):
    # What somebody hears on Real is what the map has on Colón, by the one walk that was on Real and
    # was noted on Colón. The other one that is on Colón was there, and heard something else.
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=ON_COLÓN)
    add_to_map(mapa, *went(tmp_path / "otra", down("Colón"), THIRD, -20))
    walk = went(tmp_path / "mia", down("Real"))
    found = checked(walk, read_map(mapa))
    assert {one.rival.endswith(SECOND) for one in found.elsewhere} == {True}
    own, others = received(mapa, walk)
    assert own == {} and others == {SECOND: [(nth, None) for nth in range(4, 8)]}


def test_a_corner_in_a_row_with_some_that_others_settle_is_settled_too(tmp_path):
    # The other one that was on Real turned back halfway down what was noted on Colón. Of the rest
    # of it there is the word of this walk alone.
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=ON_COLÓN)
    add_to_map(mapa, *went(tmp_path / "otra", down("Real", 0, 5), THIRD, -20))
    walk = went(tmp_path / "mia", ROUND)
    assert {one.rival is None for one in checked(walk, read_map(mapa)).elsewhere} == {False}
    own, others = received(mapa, walk)
    assert own == {} and others == {SECOND: [(nth, None) for nth in range(4, 8)]}


def test_a_watch_that_was_off_in_the_map_is_told_of_once_there_is_a_third(tmp_path):
    late = dict.fromkeys(range(26), 300)
    mapa = alone(tmp_path, ROUND, SECOND, -30, late=late)
    # Between two, either of them may be the one, and it is said of the one that is asked about.
    walk = went(tmp_path / "otra", ROUND, THIRD, -20)
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.whole_s == pytest.approx(-300, abs=12) and others == ()
    add_to_map(mapa, *walk)
    walk = went(tmp_path / "mia", ROUND)
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and found.elsewhere == () and len(found.there) > 20
    assert other.outing.endswith(SECOND) and other.again
    assert other.checked.whole_s == pytest.approx(300, abs=12) and other.checked.all_off


def test_one_with_its_watch_off_has_no_say_of_the_rest(tmp_path, town):
    # It took three times as long, so most of what the map has down those streets is what it heard,
    # five minutes from where it was. Whoever was right was told that they were off, the other way.
    slow = {"late": dict.fromkeys(range(26), 300), "took": 210}
    walk = went(tmp_path / "mia", ROUND, **slow)
    found, others = check_walk(reconcile(*walk), read_map(town), read_sources(town))
    assert found.whole_s == pytest.approx(300, abs=12) and len(found.outings) == 2
    assert others == ()

    mapa = alone(tmp_path, ROUND, SECOND, -30, **slow)
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, THIRD, -20))
    walk = went(tmp_path / "suya", ROUND, FOURTH, -10)
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and [one.endswith(THIRD) for one in found.outings] == [True]
    assert other.outing.endswith(SECOND) and len(other.checked.outings) == 2
    assert other.checked.whole_s == pytest.approx(300, abs=12)


def test_one_with_the_notebook_of_another_walk_has_no_say_of_the_rest(tmp_path, town):
    # It went by where everybody goes, and its notebook has it on other streets the other way.
    theirs = dict(enumerate([*down("Rivera", 12, 0), *down("Real", 12, 0)]))
    lost = {"noted": theirs, "took": 210}
    walk = went(tmp_path / "mia", ROUND, **lost)
    found, others = check_walk(reconcile(*walk), read_map(town), read_sources(town))
    assert found.another and others == ()

    mapa = alone(tmp_path, ROUND, SECOND, -30, **lost)
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, THIRD, -20))
    walk = went(tmp_path / "suya", ROUND, FOURTH, -10)
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and [one.endswith(THIRD) for one in found.outings] == [True]
    assert other.outing.endswith(SECOND) and other.checked.another


def test_a_watch_that_was_off_goes_before_the_notebook_of_another_walk(tmp_path):
    # This one goes down one of the two streets as the first did and down the other against it, so
    # no number of seconds puts its own corners right. The first is, with all of it five minutes
    # earlier.
    both_ways = [*down("Real"), *down("Rivera", 12, 0), *down("Colón")]
    mapa = alone(tmp_path, ROUND, SECOND, -30, late=dict.fromkeys(range(26), 300))
    walk = went(tmp_path / "mia", both_ways)
    # By the first alone it would be this one, and that is said of either of the two.
    alone_with_it = checked(walk, read_map(mapa))
    assert alone_with_it.another and alone_with_it.elsewhere[0].rival.endswith(SECOND)
    told = unwrapped(format_corner_check(alone_with_it, "mia.txt"))
    assert "of the rest, one of the two notebooks looks to be of another walk." in told
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and found.outings == ()
    assert other.outing.endswith(SECOND) and len(other.checked.outings) == 1
    assert other.checked.whole_s == pytest.approx(300, abs=12)
    told = unwrapped(format_walk_check(other, "mapa.jsonl"))
    assert re.search(
        r"The whole of its notebook looks some \d+ s late, or else that of \S+/aaaa1111 is as much "
        "early, by what each of the two heard. A watch that is not with the clock of its log ",
        told,
    )
    # And the other way about, of the one that comes with its watch off.
    mapa = alone(tmp_path, both_ways, THIRD, -20)
    walk = went(tmp_path / "suya", ROUND, FOURTH, -10, late=dict.fromkeys(range(26), 300))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.whole_s == pytest.approx(300, abs=12) and others == ()


def test_that_a_watch_is_off_is_the_word_of_one_where_nobody_else_says_so(tmp_path):
    mapa = alone(tmp_path, ROUND, SECOND, -30, late=dict.fromkeys(range(26), 40))
    walk = went(tmp_path / "mia", ROUND)
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.all_off and others == ()
    assert [one.endswith(SECOND) for one in found.or_else] == [True]
    assert found.or_else == found.outings == checked(walk, read_map(mapa)).or_else
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    how = "early, or else that of .*/bbbb2222 is as much late, by what each of the two heard"
    assert re.search(rf"The whole of mia.txt looks some \d+ s {how}", said)
    # Somebody else who was right was down four of those blocks, which is too few for how late
    # another is, and enough for which of the two is. They were counted with the one that is off,
    # and this one was said to be by what both of them heard.
    add_to_map(mapa, *went(tmp_path / "otra", down("Real", 0, 4), THIRD, -20))
    assert checked(walk, read_map(mapa)).or_else == ()
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and other.outing.endswith(SECOND) and other.checked.or_else == ()
    assert other.checked.whole_s == pytest.approx(40, abs=8)


def of_each_other(late=None, **pairs):
    """What some walks say of each other.

    :param pairs: of each two, which looks to be the one that is off, and neither where they go
        with each other.
    :param late: how many seconds late one of two is to the other, by the two of them.
    """
    each = {frozenset(both): _Pair(frozenset(off)) for both, off in pairs.items()}
    for (one, *others), seconds in (late or {}).items():
        both = frozenset((one, *others))
        each[both] = each[both]._replace(late={one: seconds, others[0]: -seconds})
    return each


def fewest(late=None, **pairs):
    """Whose notebooks are off in each of the ways to have it that take the fewest."""
    ways = _ways_to_have_it(of_each_other(late, **pairs))
    least, _ = min(ways.values())
    return {"".join(sorted(off)) for off, (many, _) in ways.items() if many == least}


def test_the_notebooks_that_are_off_are_the_fewest_that_have_to_be():
    assert fewest() == fewest(ab="") == {""}
    assert fewest(ab="ab") == {"a", "b"}  # with two alone it may be either
    assert fewest(ab="ab", ac="ac") == {"a"}  # and with a third it is the one that both say
    assert fewest(ab="ab", bc="") == {"a"}  # or the one of two that nobody else goes with
    assert fewest(ab="ab", ac="ac", bc="bc") == {"ab", "ac", "bc"}  # three watches of three hours
    two_and_two = {"ab": "", "cd": "", "ac": "ac", "ad": "ad", "bc": "bc", "bd": "bd"}
    assert fewest(**two_and_two) == {"ab", "cd"}  # one watch on two days, it may be
    assert fewest(**two_and_two, ae="", ce="ce", de="de") == {"cd"}
    # That one of two looks to be the one says which only where it may be either.
    one = {frozenset("ab"): _Pair(frozenset("a"))}
    assert {"".join(sorted(off)): how for off, how in _ways_to_have_it(one).items()} == {
        "a": (1, 0),
        "b": (1, 1),
        "ab": (2, 0),
    }
    assert fewest(ab="a", bc="bc") == {"b"}


def test_a_watch_is_off_by_one_number_of_seconds():
    # One that is 86 s late to somebody and 236 to somebody else has one of those off as well, and
    # then it may as well be the two of them.
    apart = {"ab": "ab", "ac": "ac"}
    assert fewest({"ab": 86, "ac": 236}, **apart) == {"ab", "ac", "bc"}
    assert fewest({"ab": 86, "ac": 110}, **apart) == {"a"}
    # One that is 26 s late to somebody is 14 s late to somebody else, which is as much and too
    # little to tell, and not one that it goes with. At 4 it would be.
    assert fewest({"ab": 26, "ac": 14}, ab="ab", ac="", bc="") == {"a"}
    assert fewest({"ab": 26, "ac": 4}, ab="ab", ac="", bc="") == {"a", "b"}


def test_a_walk_is_told_for_sure_only_where_there_is_no_other_way_to_have_it():
    # With one other it is either of the two, and what it looks to be is no more than likelier.
    assert _by_the_fewest("a", of_each_other(ab="ab")) == (set(), True, 0, ("b",))
    assert _by_the_fewest("a", of_each_other(ab="a")) == (set(), True, 0, ("b",))
    assert _by_the_fewest("b", of_each_other(ab="a")) == ({"a"}, False, 0, ())
    # With two that say so it is, and that of neither of those.
    told = _by_the_fewest("a", of_each_other(ab="ab", ac="ac"))
    assert told.for_sure and told == (set(), True, 1, ())
    assert _by_the_fewest("b", of_each_other(ab="ab", ac="ac")) == ({"a"}, False, -1, ())
    # One that it goes with says as much for it.
    assert _by_the_fewest("a", of_each_other(ab="ab", ac="")) == ({"b"}, False, -1, ())
    assert _by_the_fewest("a", of_each_other(ab="ab", ac="ac", ad="")).or_else == ("b", "c")
    # Of the ones that are off in one way to have it or another, only those that it does not go
    # with would be in its place.
    in_a_row = of_each_other(ab="ab", bc="bc", cd="cd")
    assert _by_the_fewest("a", in_a_row) == (set(), True, 0, ("b",))
    # And of one that nobody says anything of there is nothing to say.
    told = _by_the_fewest("d", of_each_other(ab="ab", ac="ac"))
    assert told.others == {"a"} and not told.off and told.ahead < -9


def test_with_the_notebook_of_another_walk_all_of_its_corners_say_so(town):
    walk = went(town.parent / "mia", ROUND, noted={3: ("Colón", 3)})
    (one,) = checked(walk, read_map(town)).elsewhere
    found = CornersChecked((), elsewhere=(one,) * 8)
    for_sure, tie = _Fewest(frozenset(), True, 1), _Fewest(frozenset(), True, 0, ("b",))
    assert {each.settled for each in _or_else(found, for_sure).elsewhere} == {8}
    assert {each.settled for each in _or_else(found, tie).elsewhere} == {0}
    assert _or_else(found, tie).or_else == ("b",)
    assert _or_else(found, _Fewest(frozenset("b"), False, -1)) == found


def test_a_walk_that_another_goes_with_is_not_the_one_that_is_off(tmp_path):
    # Nobody has been down Real but somebody whose watch was 40 s late. This walk goes down half of
    # it and comes back up half of Colón, where somebody else was who had it right. What the two of
    # them heard, all together, was most like it with all of its corners as much earlier.
    mapa = alone(tmp_path, down("Real"), SECOND, -30, late=dict.fromkeys(range(13), 40))
    add_to_map(mapa, *went(tmp_path / "otra", down("Colón", 12, 0), THIRD, -20))
    walk = went(tmp_path / "mia", [*down("Real", 0, 6), *down("Colón", 6, 0)])
    assert checked(walk, read_map(mapa)).all_off
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and other.outing.endswith(SECOND)
    assert other.checked.whole_s == pytest.approx(40, abs=8) and other.checked.or_else == ()
    assert re.search(
        r"The whole of its notebook looks some \d+ s late, by what \S+/aaaa1111 heard, and the "
        r"notebook of that one goes with what others did\. A watch that is not with the clock of "
        r"the log does that, and so does a name out of its place\. ",
        unwrapped(format_walk_check(other, "mapa.jsonl")),
    )
    # And so it is as the one with the late watch arrives, with the other two in the map.
    mapa = alone(tmp_path, down("Colón", 12, 0), THIRD, -20)
    add_to_map(mapa, *went(tmp_path / "otra", [*down("Real", 0, 6), *down("Colón", 6, 0)]))
    walk = went(tmp_path / "suya", down("Real"), SECOND, 10, late=dict.fromkeys(range(13), 40))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.whole_s == pytest.approx(40, abs=8) and found.or_else == others == ()


def test_two_with_one_watch_against_two_may_be_either(tmp_path):
    late = dict.fromkeys(range(26), 40)
    mapa = alone(tmp_path, ROUND, SECOND, -30, late=late)
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, THIRD, -20, late=late))
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, FOURTH, -10))
    walk = went(tmp_path / "mia", ROUND)
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.all_off and others == ()
    assert [one[-32:] for one in found.or_else] == [SECOND, THIRD]
    assert re.search(
        r"The whole of mia\.txt looks some \d+ s early, or else those of \S+/bbbb2222 and "
        r"\S+/cccc3333 are the ones that are off, by what each of them heard\. A watch that is not "
        r"with the clock of its log does that, and so does a name out of its place\. Another walk "
        r"down there would say which it is\. ",
        unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl")),
    )


def test_two_with_the_streets_the_wrong_way_round_against_two_may_be_either(tmp_path):
    # Somebody has been down Real and back up Colón twice and has each of them as the other. One
    # more has been up Colón, and this walk goes down Real.
    round_the_other_way = dict(enumerate([*down("Colón"), *down("Real", 12, 0)]))
    mapa = alone(tmp_path, ROUND, SECOND, -30, noted=round_the_other_way)
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, THIRD, -20, noted=round_the_other_way))
    add_to_map(mapa, *went(tmp_path / "otra", down("Colón"), FOURTH, -10))
    walk = went(tmp_path / "mia", down("Real"))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.another and others == ()
    assert [one[-32:] for one in found.or_else] == [SECOND, THIRD]
    said = unwrapped(format_corner_check(found, "mia.txt", (), "mapa.jsonl"))
    assert re.match(
        r"\d+ of the 13 corners of mia\.txt look noted in the wrong place, or else those of "
        r"\S+/bbbb2222 and \S+/cccc3333 are: ",
        said,
    )
    assert (
        "What the walk heard around each of them is what those heard where this has it, and nobody "
        "else was there to say which of them is right. Another walk down there would. With so "
        "many, and the walk at none of the rest, one of them looks to be of another walk."
    ) in said


def test_where_each_was_down_a_few_of_the_blocks_it_takes_more_than_one(tmp_path):
    # Five blocks with one and five with the other, which is too few to be told by either.
    path = [*down("Rivera", 0, 5), *down("Colón", 5, 0)]
    mapa = alone(tmp_path, ROUND, SECOND, -30, late=dict.fromkeys(range(26), 35))
    walk = went(tmp_path / "mia", path)
    assert not checked(walk, read_map(mapa)).all_off
    add_to_map(mapa, *went(tmp_path / "otra", down("Rivera", 12, 0), THIRD, -20))
    assert checked(walk, read_map(mapa)).all_off
    # What one of them heard goes with the notebook, and what the other did does not.
    found, _ = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert not found.all_off
    # With both of those right it is this one that is off, and both of them say so.
    mapa = alone(tmp_path, ROUND, SECOND, -30)
    add_to_map(mapa, *went(tmp_path / "otra", down("Rivera", 12, 0), THIRD, -20))
    for late in (30, 40):
        walk = went(tmp_path / f"suya-{late}", path, late=dict.fromkeys(range(12), late))
        found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
        assert found.whole_s == pytest.approx(late, abs=8)
        assert len(found.outings) == 2 and found.or_else == others == ()


def test_a_few_blocks_with_somebody_are_no_word_that_the_two_go_together(tmp_path):
    # A watch that is 40 s late has every corner near enough to where the walk was, and with five
    # blocks that is not to be told by them. It was as good as having somebody who goes with it,
    # and with that it was the other one that was told to be off.
    mapa = alone(tmp_path, ROUND, SECOND, -30)
    add_to_map(mapa, *went(tmp_path / "otra", down("Real", 0, 5), THIRD, -20))
    walk = went(tmp_path / "mia", ROUND, late=dict.fromkeys(range(26), 40))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.whole_s == pytest.approx(40, abs=8) and found.or_else == others == ()


def test_a_few_scans_do_not_say_which_of_two_it_is(tmp_path):
    # A block and a half apart, there is hardly a scan of the only block of the third that is on it
    # both ways, and what those are like is anything.
    mapa = alone(tmp_path, ROUND, SECOND, -30)
    add_to_map(mapa, *went(tmp_path / "otra", [*down("Real", 11, 12), ("Colón", 12)], THIRD, -20))
    walk = went(tmp_path / "mia", down("Real"), late=dict.fromkeys(range(13), 60))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.whole_s == pytest.approx(60, abs=12) and others == ()
    assert [one[-32:] for one in found.or_else] == [SECOND]


def test_three_walks_by_one_watch_do_not_outvote_the_one_that_is_right(tmp_path):
    # Somebody with a watch that is 40 s late has been down Real three times and nobody else has.
    # Three to one it is whoever goes down there next, until those three are asked in their turn.
    mapa = tmp_path / "mapa.jsonl"
    late = dict.fromkeys(range(26), 40)
    for nth, name in enumerate(["b", "c", "d"]):
        add_to_map(mapa, *went(tmp_path / "suyas", ROUND, name * 32, nth - 30, late=late))
    walk = went(tmp_path / "mia", down("Real"))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.whole_s == pytest.approx(-40, abs=8) and found.or_else == others == ()
    for nth, name in enumerate(["e", "f", "9"]):
        add_to_map(mapa, *went(tmp_path / "otras", down("Colón", 12, 0), name * 32, nth - 20))
    found, others = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well
    assert {one.outing[-1]: round(one.checked.whole_s, -1) for one in others} == dict.fromkeys(
        "bcd", 40
    )


def test_the_notebook_of_another_walk_has_no_say_of_the_street_that_it_was_on(tmp_path):
    # Somebody was down Real with the notebook of a walk down Rivera. By their word alone whoever
    # goes down Real was on Rivera, and the two have no block in common to be asked by. But two more
    # have been down Rivera and heard something else there.
    there = dict(enumerate(down("Rivera", 12, 0)))
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=there)
    add_to_map(mapa, *went(tmp_path / "otra", down("Rivera"), THIRD, -20))
    add_to_map(mapa, *went(tmp_path / "otra", down("Rivera", 12, 0), FOURTH, -10))
    walk = went(tmp_path / "mia", [*down("Colón", 4, 0), *down("Real", 0, 6)])
    assert checked(walk, read_map(mapa)).elsewhere
    found, (other,) = check_walk(reconcile(*walk), read_map(mapa), read_sources(mapa))
    assert found.well and other.outing.endswith(SECOND) and other.checked.another
    assert other.checked.or_else == ()


def some_walks(monkeypatch, near, off, few=()):
    """Some walks that say of each other what they are told to, and which two have been asked.

    :param near: for each, the ones that were down any of its blocks, from the most of them on.
    :param off: which two do not go with each other.
    :param few: which two were down too few of the same blocks to say so.
    """
    walks, asked = corners._WalksOfAMap([], {}), []

    def which_off(one, other):
        both = frozenset((one, other))
        asked.append("".join(sorted(both)))
        if asked[-1] in few:
            return None
        return _Pair(both if asked[-1] in off else frozenset())

    monkeypatch.setattr(walks, "_nearest", lambda one: list(near.get(one, "")))
    monkeypatch.setattr(walks, "_which_off", which_off)
    late = WalkChecked("a", checked=CornersChecked((), whole_s=30.0))
    monkeypatch.setattr(walks, "_by_all", lambda *_: (late,))
    return walks, asked


def test_the_ones_beside_a_walk_are_asked_only_where_the_two_do_not_go_together(monkeypatch):
    # That b goes with it and c does not is one against one. What tells which is that the ones
    # beside c go with that one, and with the ones beside b before them there is no room for all.
    near = {"a": "bc", "b": "aefghi", "c": "ajklmn"}
    walks, asked = some_walks(monkeypatch, near, {"ac"})
    told = walks._off_beside("a")
    assert asked == ["ab", "ac", "ac", "cj", "ck", "cl", "cm"]
    assert told.for_sure and told.others == set()


def test_no_more_than_nine_walks_are_asked_two_by_two(monkeypatch):
    # Half of the walks down a street are by one watch and half by another, and each way to have it
    # is tried. That is twice as many ways with each more of them.
    names = "abcdefghijkl"
    near = {one: names.replace(one, "") for one in names}
    apart = {one + other for one in names[::2] for other in names[1::2]}
    walks, asked = some_walks(monkeypatch, near, {"".join(sorted(both)) for both in apart})
    told = walks._off_beside("a")
    assert len(set("".join(asked))) == 9
    # Those are five by its watch and four by the other one.
    assert not told.off and told.others == set("bdfh")
    # And neither is there room for all of the ones beside another.
    walks, asked = some_walks(monkeypatch, {"a": "bcdef", "b": "ghijk"}, {"ab", "ac", "ad"})
    walks._off_beside("a")
    assert asked[-3:] == ["bg", "bh", "bi"]


def test_what_two_say_of_all_of_a_notebook_is_not_asked_again_for_some_seconds(monkeypatch):
    # One that has said that it goes with the walk, and one that could say nothing.
    walks, _ = some_walks(monkeypatch, {"a": "bcd"}, {"ac"}, few={"ad"})
    seconds = []

    def goes_with(one, other, late):
        seconds.append((one, other, late))
        return False

    monkeypatch.setattr(walks, "_goes_with", goes_with)
    told = walks._off_beside("a")
    assert seconds == [("a", "d", 30.0)]
    assert told == (set(), True, 0, ("c", "d"))


def test_the_walks_that_are_asked_are_the_ones_with_the_most_in_common(tmp_path):
    mapa = tmp_path / "mapa.jsonl"
    for name, blocks in {"b": 2, "c": 7, "d": 1, "e": 5, "f": 3, "9": 6, "8": 4}.items():
        add_to_map(
            mapa, *went(tmp_path / "otros", down("Real", 0, blocks), name * 32, -int(name, 16))
        )
    add_to_map(mapa, *went(tmp_path / "otros", down("Rivera"), "7" * 32, -30))
    add_to_map(mapa, *went(tmp_path / "otros", down("Real"), FIRST))
    asked = corners._WalksOfAMap(read_map(mapa), read_sources(mapa))
    (walk,) = (one for one in asked.parts if one.endswith(FIRST))
    assert "".join(one[-1] for one in asked._nearest(walk)) == "c9e8fbd"


def test_one_that_is_off_has_no_say_of_a_few_corners_either(tmp_path):
    # Nobody else was down Rivera, where this walk was for four blocks. That it was four blocks
    # from there is too little for all of either notebook to be told by it, and the other two that
    # went down Real have that one five minutes late.
    path = [*down("Real"), *down("Rivera", 12, 0)]
    mapa = alone(tmp_path, path, SECOND, -30, late=dict.fromkeys(range(26), 300))
    add_to_map(mapa, *went(tmp_path / "otra", down("Real"), THIRD, -20))
    add_to_map(mapa, *went(tmp_path / "otra", down("Real"), FOURTH, -10))
    walk = went(tmp_path / "mia", down("Rivera", 6, 2))
    assert checked(walk, read_map(mapa)).elsewhere
    own, others = received(mapa, walk)
    assert own == {} and list(others) in ([], [SECOND])


def test_no_more_walks_are_asked_than_it_takes(tmp_path, monkeypatch):
    # That one is off is settled by a few of those that were down there, however many were.
    mapa = tmp_path / "mapa.jsonl"
    for nth in range(8):
        add_to_map(mapa, *went(tmp_path / "otros", ROUND, f"{nth}bbb2222" * 4, nth - 30))
    known, sources = read_map(mapa), read_sources(mapa)
    theirs = [*down("Rivera", 12, 0), *down("Real", 12, 0)]
    asked = {"_by_one": set(), "_by_all": set()}

    def counted(real, some):
        def ask(walks, walk, *rest):
            some.add((walk, *map(str, rest)))
            return real(walks, walk, *rest)

        return ask

    for name, some in asked.items():
        real = getattr(corners._WalksOfAMap, name)
        monkeypatch.setattr(corners._WalksOfAMap, name, counted(real, some))
    for how in ({"late": dict.fromkeys(range(26), 90)}, {"noted": dict(enumerate(theirs))}):
        for some in asked.values():
            some.clear()
        found, others = check_walk(reconcile(*went(tmp_path / "mia", ROUND, **how)), known, sources)
        assert found.none_of_it and found.or_else == others == ()
        # Five of them and it, each by the other, and one of those by the ones that are nearest.
        assert len(asked["_by_one"]) <= 15
        assert len({walk for walk, *_ in asked["_by_all"]}) == 1
    # And with one of those in the map, whoever comes next has nothing said of them by the rest, and
    # is asked by all of them once, which is what takes the longest.
    late = dict.fromkeys(range(26), 90)
    add_to_map(mapa, *went(tmp_path / "mia", ROUND, FIRST, -60, late=late))
    for some in asked.values():
        some.clear()
    walk = reconcile(*went(tmp_path / "suya", down("Real"), FOURTH, 10))
    found, (other,) = check_walk(walk, read_map(mapa), read_sources(mapa))
    assert found.well and other.outing.endswith(FIRST)
    assert sum(one.endswith(FOURTH) for one, *_ in asked["_by_all"]) == 1


def test_who_was_not_at_a_corner_does_not_say_that_somebody_else_was_not(tmp_path):
    # Somebody was on Real and noted Alta, where nobody else has been until this walk was. What it
    # heard there is nothing like what the map has there, and what it is the most like is Colón,
    # which is no more than the nearest street that anybody was down.
    on_alta = {nth: ("Alta", nth) for nth in range(4, 8)}
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=on_alta)
    add_to_map(mapa, *went(tmp_path / "otra", ROUND, THIRD, -20))
    walk = went(tmp_path / "mia", down("Alta"))
    found = checked(walk, read_map(mapa))
    assert found.elsewhere and {one.rival for one in found.elsewhere} == {None}
    assert all(one.alike < 0.55 and len(one.here) == 1 for one in found.elsewhere)
    own, others = received(mapa, walk)
    assert own == {} and others == {SECOND: [(nth, None) for nth in range(4, 8)]}


def test_a_walk_has_no_say_of_where_its_own_notebook_is_off():
    here, there = (-34.9, -56.2), (-34.9, -56.19)  # nine hundred metres from each other
    point = Waypoint(at(0), "Real y 00", *here)
    corner_off = Elsewhere(0, point, here, there, 900, None, ("a", "b"), ("b", "c"), (), 0.8)
    points = (point, Waypoint(at(600), "Real y 09", *there))

    def by_how_much(where=here, **what):
        return _was_not_at(CornersChecked(points, speed=1.5, **what), where)

    assert by_how_much() == -1
    # At another corner, by as many in a row as others settle, or by the word of one alone.
    settled, alone = replace(corner_off, settled=3), replace(corner_off, there=("b",))
    assert (by_how_much(elsewhere=(settled,)), by_how_much(elsewhere=(alone,))) == (3, 0)
    assert by_how_much(there, elsewhere=(settled,)) == -1
    # At that one half a minute later it was some forty metres from there, and that is near enough.
    late = {seconds: Misnoted(0, point, seconds, 2, None, None, None) for seconds in (30, -40)}
    assert [by_how_much(off=(one,)) for one in late.values()] == [-1, 1]
    # Nor does it add to what is said of the next one, which is the word of one alone.
    next_one = replace(alone, at=1, noted=there)
    assert by_how_much(there, off=(late[30],), elsewhere=(next_one,)) == 0
    # One that the notebook does not place is where others have it, where they say where it is.
    nowhere = CornersChecked((Waypoint(at(0), "Real y 00"), points[1]), speed=1.5)
    assert _was_not_at(replace(nowhere, off=(late[-40],)), here) == -1
    assert _was_not_at(replace(nowhere, elsewhere=(settled,)), here) == 3
    # With a watch that is off it is all of it, and so it is with the notebook of another walk.
    watch = {"whole_s": -120.0, "there": (0, 1)}
    assert by_how_much(there, **watch, outings=("b", "c")) == 2
    assert by_how_much(there, **watch, outings=("b", "c"), or_else=("b",)) == 0
    assert by_how_much(there, whole_s=-20.0, outings=("b", "c")) == -1
    many = tuple(replace(settled, at=nth, settled=7) for nth in range(7))
    assert by_how_much(there, elsewhere=many) == 7


def test_nor_of_the_blocks_beside_a_corner_that_it_was_not_at():
    # Four corners in a row, a hundred and twenty metres from one to the next.
    def down_there(metres):
        return -34.9, -56.2 + metres * EAST_ALONG_IT

    points = tuple(Waypoint(at(90 * n), f"Real y {n:02d}", *down_there(120 * n)) for n in range(4))
    where = (-34.89, -56.2)

    def has_no_say_of(metres, *which):
        off = [
            Elsewhere(n, points[n], points[n].coordinates, where, metres, None, ("", ""), (), (), 1)
            for n in which
        ]
        checked = CornersChecked(points, speed=1.5, elsewhere=tuple(off))
        return [n for n in range(0, 361, 20) if _was_not_at(checked, down_there(n)) >= 0]

    # All of the block between two of them, and some half of the one on either side.
    assert has_no_say_of(110, 1, 2) == list(range(60, 301, 20))
    assert has_no_say_of(110, 1) == list(range(60, 181, 20))
    # However far it was from the one, it was at the next one when it says.
    assert has_no_say_of(2000, 1) == list(range(20, 221, 20))
    # And however little it was off there, of nothing that is as near to the corner as that.
    assert has_no_say_of(55, 1) == list(range(80, 161, 20))


def test_a_walk_that_is_right_among_ones_that_are_right_has_nobody_told_of(tmp_path, town):
    assert received(town, went(tmp_path / "mia", ROUND)) == ({}, {})
    assert received(town, went(tmp_path / "mia", down("Rivera"))) == ({}, {})


def test_the_wrong_one_that_arrives_is_the_one_that_is_told_of(tmp_path, town):
    own, others = received(town, went(tmp_path / "mia", down("Real"), noted=ON_COLÓN))
    assert set(own) == {4, 5, 6, 7} and others == {}


def test_whoever_was_down_the_next_street_is_not_asked_of_for_that(tmp_path, town, monkeypatch):
    # Each of them heard on one street what the one that is wrong has on the next, so it was against
    # them all, and to ask of a walk what everybody heard takes some seconds in a large map.
    for nth in range(4):
        add_to_map(town, *went(tmp_path / "otros", ROUND, f"{nth}eee5555" * 4, -10 + nth))
    asked = []

    def counted(outing, *how):
        asked.append(outing)
        return ask(outing, *how)

    ask = corners._walk_checked
    monkeypatch.setattr(corners, "_walk_checked", counted)
    own, others = received(town, went(tmp_path / "mia", down("Real"), noted=ON_COLÓN))
    assert set(own) == {4, 5, 6, 7} and others == {}
    assert len(asked) < 3


def test_the_walk_may_be_in_the_map_already_by_another_notebook(tmp_path, town):
    # As where one is put right with --replace: what the map has of it is not asked, nor told of.
    log, note = went(tmp_path / "mia", down("Real"), noted=ON_COLÓN)
    add_to_map(town, log, note)
    right = went(tmp_path / "bien", down("Real"))
    assert received(town, right) == ({}, {})
    assert set(received(town, (log, note))[0]) == {4, 5, 6, 7}


def test_the_walks_that_a_map_just_got_are_asked_and_the_ones_they_are_against(tmp_path):
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=ON_COLÓN)
    add_to_map(mapa, *went(tmp_path / "otros", ROUND, THIRD, -20))
    add_to_map(mapa, *went(tmp_path / "otros", ROUND, FOURTH, -10))
    known, sources = read_map(mapa), read_sources(mapa)
    names = {one.outing.rpartition("/")[2]: one.outing for one in known}
    got = list(check_map_corners(known, sources, only=[names[THIRD], names[FOURTH]]))
    assert [(one.outing, one.again) for one in got] == [
        (names[THIRD], False),
        (names[FOURTH], False),
        (names[SECOND], True),
    ]
    assert [len(one.checked.elsewhere) for one in got] == [0, 0, 4]
    # And each of them once and in its turn where it is all of the map that is asked about.
    every = list(check_map_corners(known, sources))
    assert [(one.outing, one.again) for one in every] == [
        (names[name], False) for name in (SECOND, THIRD, FOURTH)
    ]
    assert [len(one.checked.elsewhere) for one in every] == [4, 0, 0]


# --- From the command line -----------------------------------------------------


@pytest.fixture
def here(tmp_path, monkeypatch):
    """The folder that somebody is in, with a home that has nothing in it."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    folder = tmp_path / "aca"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def test_a_walk_with_the_wrong_street_is_told_of_as_it_goes_in(here, town, capsys):
    log, note = went(here, down("Real"), noted=ON_COLÓN)
    said = ran(capsys, "--map-add", log.name, note.name, "--map", town)
    assert "added to " in said
    assert "4 of the 13 corners of aaaa.txt look noted in the wrong place: line 5, " in said
    assert said.endswith(
        "With that put right in the notebook, --map-add LOG NOTEBOOK --replace puts the walk in "
        "the map by it."
    )
    # And there is no notebook to be written out of that, since nobody can say which corner it was.
    command = ["--reconcile", log.name, note.name, "--check-corners", "--map", town]
    told = ran(capsys, *command)
    assert "4 of the 13 corners of aaaa.txt look noted in the wrong place" in told
    assert "--out" not in told
    assert "Nothing was written to otra.txt" in ran(capsys, *command, "--out", "otra.txt")
    assert not (here / "otra.txt").exists()


def test_the_notebook_of_another_walk_is_not_one_to_put_right(here, town, capsys):
    log, _ = went(here, down("Real"))
    _, note = went(here, [*down("Colón", 12, 6), *down("Rivera", 6, 0)][:13], FOURTH)
    said = ran(capsys, "--map-add", log.name, note.name, "--map", town)
    assert "dddd.txt looks to be of another walk. --map-add LOG NOTEBOOK --replace, with " in said
    assert said.endswith("with the notebook of the walk, puts it in the map by that one.")
    command = ["--reconcile", log.name, note.name, "--check-corners", "--map", town]
    assert "--out" not in ran(capsys, *command)
    assert "Nothing was written to otra.txt: none of its times is to be put right, and " in ran(
        capsys, *command, "--out", "otra.txt"
    )
    assert not (here / "otra.txt").exists()


def test_the_walk_that_a_new_one_is_against_is_told_of_after_it(here, tmp_path, capsys):
    mapa = alone(tmp_path, down("Real"), SECOND, -30, noted=ON_COLÓN)
    add_to_map(mapa, *went(tmp_path / "otros", ROUND, THIRD, -20), given_by="Berta")
    log, note = went(here, ROUND)
    said = ran(capsys, "--map-add", log.name, note.name, "--map", mapa)
    assert (
        "None of the 26 corners of aaaa.txt looks noted at the wrong time or in the wrong" in said
    )
    assert (
        f"With what this walk heard there is something to say of another that {mapa} has:" in said
    )
    assert "4 of the 13 corners of its notebook look noted in the wrong place: 17:" in said


def test_two_maps_put_together_say_which_walks_do_not_fit(here, tmp_path, town, capsys):
    theirs = alone(tmp_path, down("Real"), FOURTH, -10, noted=ON_COLÓN)
    said = ran(capsys, "--map", town, "--map-merge", theirs, "--from", "Ana")
    assert "1 walk added" in said
    assert f"/{FOURTH[:8]}, given by Ana 4 of the 13 corners of its notebook look noted in " in said
    # The other way round there are two new ones, and it is the one that was there that is wrong.
    said = ran(capsys, "--map", theirs, "--map-merge", town)
    assert "2 walks added" in said
    assert said.count("None of the 26 corners of its notebook looks noted at the wrong") == 2
    assert f"With what those walks heard there is something to say of another that {theirs}" in said
    assert "4 of the 13 corners of its notebook look noted in the wrong place" in said


def test_whoever_has_seen_enough_leaves_with_the_map_as_it_is(
    here, tmp_path, town, capsys, monkeypatch
):
    # What was left to say was cut short by a traceback, right after the map had been written.
    def leaves(*args, **kwargs):
        raise KeyboardInterrupt

    for asks in ("check_walk", "check_map_corners", "check_theirs"):
        monkeypatch.setattr(cli, asks, leaves)
    log, note = went(here, down("Real"))
    theirs = alone(tmp_path, down("Rivera"), FOURTH, -10)
    asks_again = "Stopped. The map was written before this, and --check-corners asks it all of "
    for command, many, last in (
        (["--map-add", log.name, note.name, "--map", town], 3, asks_again),
        (["--map-merge", theirs, "--map", town], 4, asks_again),
        (["--map-diff", theirs, "--map", town], 4, "Stopped."),
        (["--check-corners", "--map", town], 4, "Stopped."),
    ):
        assert cli.main(list(map(str, command))) == 130
        said = capsys.readouterr()
        assert last in said.out.splitlines()[-1] and not said.err
        assert len({one.outing for one in read_map(town)}) == many


def test_what_is_said_of_a_walk_says_who_walked_it(tmp_path, town):
    log, note = went(tmp_path / "mia", down("Real"), noted=ON_COLÓN)
    rows = [json.loads(one) for one in log.read_text("utf-8").splitlines()]
    rows[0]["capture"] = {"walker": "María"}
    log.write_text("".join(json.dumps(one) + "\n" for one in rows), encoding="utf-8")
    add_to_map(town, log, note, given_by="Laura")
    *_, mine = check_map_corners(read_map(town), read_sources(town))
    assert mine.who == "walked by María, given by Laura"
    said = unwrapped(format_walk_check(mine, "mapa.jsonl"))
    assert f"/{FIRST[:8]}, walked by María, given by Laura 4 of the 13 corners of " in said


def test_a_walk_that_there_is_nothing_to_ask_by_says_why():
    assert format_walk_check(WalkChecked("ayer", why_not="No."), "m") == "ayer\n  No."
