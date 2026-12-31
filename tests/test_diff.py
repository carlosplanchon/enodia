"""What two maps do not have alike, down to a corner that was noted at two times."""

import json
import random
import re
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta
from math import inf

import pytest
from test_corners import FIRST, SECOND, THIRD, TOOK, walked
from test_geotag import at, gps, jsonl, route
from test_merge import (
    A_DAY,
    ADDRESSES,
    FIRST_HALF,
    NAMES,
    OTHERS,
    RIGHT,
    SECOND_HALF,
    AtRandom,
    bare,
    heard_as,
    maps_in,
    walks_in,
)
from test_same import where
from test_sources import BENT, NAME, NOTEBOOK, STOPPED, lines
from test_upgrade import older, said_by

from enodia import cli
from enodia.corners import Misnoted, check_corners, check_points
from enodia.diff import (
    CornerPair,
    CornersCompared,
    Fits,
    OnlyIn,
    WalkOnly,
    diff_maps,
    format_diff,
)
from enodia.fingerprint import (
    Fingerprint,
    Place,
    add_to_map,
    outing_token,
    read_map,
    read_sources,
    walk_of,
)
from enodia.merge import format_merge, merge_maps
from enodia.netlog import one_line
from enodia.noted import CornerNoted, corners_noted
from enodia.reconcile import Waypoint, distance_metres, reconcile
from enodia.split import split_map
from enodia.track import GpsTrack


@pytest.fixture
def walk(tmp_path):
    return walks_in(tmp_path)


@pytest.fixture
def together(tmp_path):
    return maps_in(tmp_path)


def told(mapa, other):
    """What is said of the two, in one line."""
    return " ".join(format_diff(diff_maps(mapa, other)).split())


def corners_of(mapa, other):
    """What the notebooks of the one walk that two maps do not have alike have otherwise."""
    (one,) = diff_maps(mapa, other).differ
    (pair,) = one.placings
    return pair.corners


def but(found, **gone):
    """What is said of two notebooks with some of it taken out, and how near the rest of their
    corners are, which is never nought."""
    near = {"near_m": found.near_m, "near_s": found.near_s} | gone
    assert near["near_m"] < 1 and near["near_s"] < 1
    return replace(found, **gone | {"near_m": 0.0, "near_s": 0.0})


def clock(one):
    return f"{one.when:%H:%M:%S}"


# --- the notebook of a walk, out of a map ---------------------------------------


@pytest.mark.parametrize("by_movement", [False, True], ids=["clock", "movement"])
def test_a_map_says_when_each_corner_of_its_notebook_was_noted(by_movement, walk):
    read = corners_noted(read_map(walk("libreta", by_movement=by_movement)))
    assert [(nth, one.name, clock(one)) for nth, one in read.items()] == [
        (0, "A y B", "17:00:10"),
        (1, "A y C", "17:01:50"),
        (2, "A y D", "17:02:50"),
    ]
    for one, there in zip(read.values(), (-56.2, -56.199, -56.198), strict=True):
        assert one.where == pytest.approx((-34.9, there), abs=2e-6)
        assert one.when.microsecond == 0 and one.doubt_s < 0.03


def pressed_later(log, seconds):
    """The log of a walk with each press of the button of its headphones so much later."""
    rows = [json.loads(row) for row in log.read_text("utf-8").splitlines()]
    for one in rows:
        if one["event"] == "mark":
            later = datetime.fromisoformat(one["time"]) + timedelta(seconds=seconds)
            one["time"] = later.isoformat()
    log.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    return log


def test_a_press_of_a_button_is_at_the_moment_that_it_was(tmp_path):
    # And not at the second nearest to it, as a line that somebody wrote is.
    log, note = walked(tmp_path, pressed=True)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, pressed_later(log, 0.37), note)
    points = reconcile(log, note).waypoints
    read = corners_noted(read_map(mapa))
    assert len(read) == len(points) == 13
    for one, point in zip(read.values(), points, strict=True):
        assert abs((one.when - point.time).total_seconds()) < 0.01 and point.time.microsecond


def test_a_block_walked_from_its_other_end_has_its_corners_as_they_were_passed(walk):
    called = [row.partition(" ")[2] for row in NOTEBOOK.splitlines()[::-1]]
    times = "17:00:10", "17:01:50", "17:02:50"
    back = "".join(f"{when} {name}\n" for when, name in zip(times, called, strict=True))
    read = corners_noted(read_map(walk("vuelta", back)))
    assert [(one.name, clock(one)) for one in read.values()] == [
        ("A y D", "17:00:10"),
        ("A y C", "17:01:50"),
        ("A y B", "17:02:50"),
    ]


def test_a_wait_says_which_corner_it_was_at_and_not_when_it_was_over(walk):
    waited = NOTEBOOK.replace("A y D @ -34.900000, -56.198000", "A y C @ -34.900000, -56.199000")
    read = corners_noted(read_map(walk("espera", waited)))
    assert [(one.name, one.when and clock(one)) for one in read.values()] == [
        ("A y B", "17:00:10"),
        ("A y C", "17:01:50"),
        ("A y C", None),
    ]


@pytest.mark.parametrize("noted", ["on the second", "whenever it was"])
def test_a_corner_is_no_further_from_when_it_was_than_is_said(noted):
    # Out of any two scans of a block, down it or up. What a map says to four decimals leaves
    # that much in doubt, and a doubt of half as much again would be one that nothing is in.
    some, most = random.Random(1), 0.0
    for _ in range(1500):
        long, began = some.randint(20, 400), at(0)
        if noted != "on the second":
            began += timedelta(seconds=some.random())
        passed = began, began + timedelta(seconds=long)
        shares, back = sorted(some.random() for _ in range(2)), some.random() < 0.5
        prints = [
            Fingerprint(
                Place("A", "B", round(1 - share if back else share, 4)),
                (),
                "un paseo",
                "un paseo#0",
                began + timedelta(seconds=share * long),
            )
            for share in shares
        ]
        for one, when in zip(corners_noted(prints).values(), passed, strict=False):
            off = abs((one.when - when).total_seconds())
            if one.when.microsecond:
                assert off <= one.doubt_s
                most = max(most, off / one.doubt_s)
            elif noted == "on the second":
                assert off == 0 or one.doubt_s > 0.5
    assert noted == "on the second" or 0.7 < most


def test_a_corner_is_no_further_from_where_it_was_than_is_said():
    # A map has six decimals of where a scan was, and of how much of its block it had gone down.
    # Carried from two that are a step apart to the end of a block, that is some metres.
    some, most = random.Random(1), 0.0
    for _ in range(1500):
        ends = [
            (some.uniform(-35, -34.99), some.uniform(-56, -55.99)),
            (some.uniform(-35, -34.99), some.uniform(-56, -55.99)),
        ]
        shares = sorted(some.random() for _ in range(2))
        prints = [
            Fingerprint(
                Place("A", "B", share, *(a + share * (b - a) for a, b in zip(*ends, strict=True))),
                (),
                "un paseo",
                "un paseo#0",
                at(100 * share),
            )
            for share in shares
        ]
        prints = [replace(one, place=one.place.kept) for one in prints]
        for one, there in zip(corners_noted(prints).values(), ends, strict=False):
            off = distance_metres(*one.where, *there)
            assert off <= one.doubt_m
            most = max(most, off / one.doubt_m)
    assert most > 0.7


def test_what_a_map_says_in_whatever_order_is_the_one_notebook(walk):
    prints = read_map(walk("libreta"))
    read = corners_noted(prints)
    for some in (prints[::-1], random.Random(1).sample(prints, len(prints))):
        assert list(corners_noted(some).items()) == list(read.items())
    # With some that say nothing of it among them: of what block they are, or when they were.
    strays = replace(prints[4], walk="un paseo"), replace(prints[5], time=None)
    assert corners_noted([*prints, *strays]) == read


def test_two_blocks_that_do_not_say_the_same_of_a_corner_are_no_notebook(walk):
    prints = read_map(walk("libreta"))
    first, second = ([one for one in prints if one.walk.endswith(which)] for which in ("#0", "#1"))
    assert len(corners_noted([*first, *second])) == 3
    # A second later on the one than on the other, or under another name.
    later = [replace(one, time=one.time + timedelta(seconds=1)) for one in second]
    assert corners_noted([*first, *later]) == {}
    named = [replace(one, place=replace(one.place, name_from="A y Z")) for one in second]
    assert named[0].place.stretch == ("A y Z", "A y D") and corners_noted([*first, *named]) == {}


def test_a_corner_is_as_whichever_of_its_blocks_says_it_the_best_has_it(walk):
    prints = read_map(walk("libreta"))
    first, second = ([one for one in prints if one.walk.endswith(which)] for which in ("#0", "#1"))
    alone = corners_noted(first)[1], corners_noted(second)[1]
    # When it was, by the one with its scans the furthest apart, and where, by the nearest.
    for few, other in ((first[:3], second), (second[-3:], first)):
        read = corners_noted([*few, *other])[1]
        near = alone[other is second]
        assert near.doubt_s < corners_noted(few)[1].doubt_s and near.carried_m < 10
        assert near.doubt_m < corners_noted(few)[1].doubt_m
        assert (read.doubt_s, read.where, read.doubt_m, read.carried_m) == (
            near.doubt_s,
            near.where,
            near.doubt_m,
            near.carried_m,
        )
    # Each of the two can be by another block.
    near, long = corners_noted(first[-3:])[1], corners_noted(second[3:])[1]
    assert long.doubt_s < near.doubt_s and near.carried_m < long.carried_m
    read = corners_noted([*first[-3:], *second[3:]])[1]
    assert (read.when, read.doubt_s) == (long.when, long.doubt_s)
    assert (read.where, read.doubt_m, read.carried_m) == (near.where, near.doubt_m, near.carried_m)
    # Where only one of the two says where it is, that is where.
    for which, bare_one in enumerate((first, second)):
        some = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in bare_one]
        read = corners_noted([*some, *(second if bare_one is first else first)])[1]
        assert (read.where, read.carried_m) == (alone[1 - which].where, alone[1 - which].carried_m)
        assert clock(read) == "17:01:50"


def test_a_block_with_too_little_on_it_says_nothing_of_when(walk):
    prints = read_map(walk("libreta"))
    first = [one for one in prints if one.walk.endswith("#0")]
    assert list(corners_noted([*first, prints[-3]])) == [0, 1]
    # Nor does one where the scans are all in one spot, or were all taken at once.
    still = replace(first[4], time=first[9].time)
    assert corners_noted([first[4], still]) == {}
    assert corners_noted([first[4], replace(first[9], time=first[4].time)]) == {}
    assert corners_noted([replace(one, time=None) for one in first]) == {}


def test_what_no_notebook_gives_is_not_read_as_one(walk, tmp_path):
    # Where a GPS says where each scan was, the corners were passed at no such times.
    track = GpsTrack(gps(tmp_path, route(STOPPED)), True)
    assert corners_noted(read_map(walk("con gps", gps=track))) == {}
    # Of one block there is no other to tell that by, and what tells it is how it was placed.
    half = walk("media", FIRST_HALF)
    by_gps = walk("media con gps", FIRST_HALF + "# otra\n", gps=track)
    assert [clock(one) for one in corners_noted(read_map(by_gps)).values()] != [
        clock(one) for one in corners_noted(read_map(half)).values()
    ]
    assert corners_of(half, by_gps) is corners_of(by_gps, half) is None
    # And a map that something else made may number its walks for a reason of its own.
    prints = read_map(walk("libreta"))
    assert corners_noted([replace(one, walk="un paseo") for one in prints]) == {}
    assert corners_noted([replace(one, walk="un paseo#0") for one in prints]) == {}
    assert corners_noted([replace(one, walk="un paseo#0") for one in (prints[0], prints[-1])]) == {}
    odd = [replace(one, walk=one.walk[:-1] + "10"[int(one.walk[-1])]) for one in prints]
    assert corners_noted(odd) == {}
    later = [replace(one, walk=f"{one.walk[:-1]}{4 + int(one.walk[-1])}") for one in prints]
    assert list(corners_noted(later)) == [4, 5, 6]
    mine, theirs = walk("mia"), walk("suya", NOTEBOOK + "# otra\n")
    rows = [{**one, "walk": "un paseo#0"} if "walk" in one else one for one in lines(theirs)]
    theirs.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    assert corners_of(mine, theirs) is corners_of(theirs, mine) is None


def test_a_corner_with_no_coordinates_is_nowhere(walk):
    read = corners_noted(read_map(walk("sola", bare(NOTEBOOK))))
    assert [(one.where, clock(one)) for one in read.values()] == [
        (None, "17:00:10"),
        (None, "17:01:50"),
        (None, "17:02:50"),
    ]
    # One scan of a block that has some says which way neither of its two corners is.
    prints = read_map(walk("con"))
    first = [one for one in prints if one.walk.endswith("#0")]
    some = [replace(one, place=replace(one.place, lat=None, lon=None)) for one in first]
    read = corners_noted([*some[:4], first[4], *some[5:]])
    assert [(one.where, clock(one)) for one in read.values()] == [
        (None, "17:00:10"),
        (None, "17:01:50"),
    ]
    # And two that do say where both are, whatever the rest of them leave out.
    read = corners_noted([*some[:4], *first[4:6], *some[6:]])
    for one, there in zip(read.values(), (-56.2, -56.199), strict=True):
        assert distance_metres(*one.where, -34.9, there) <= one.doubt_m < 3


# --- two notebooks of one walk --------------------------------------------------


def test_a_corner_noted_at_two_times_is_told_and_no_other(walk):
    mine, theirs = walk("mia"), walk("suya", RIGHT)
    found = corners_of(mine, theirs)
    (one,) = found.late
    assert (one.at, one.later_s, one.ours.name) == ((1, 1), -30.0, "A y C")
    assert but(found, late=(), fits=()) == CornersCompared(3)
    (one,) = corners_of(theirs, mine).late
    assert (one.at, one.later_s) == ((1, 1), 30.0)
    # Two blocks are too few to tell a walk's pace by, and there is no other walk.
    assert found.fits == (None,)
    said = told(mine, theirs)
    assert "31 of its 33 scans are in two places, 18 m apart at the median and 30 m at the" in said
    assert "the map suya.jsonl notebook mia.txt suya.txt 1 of the 3 corners that both have" in said
    assert (
        "was noted at two times: the map suya.jsonl which is corner "
        "17:01:50 17:01:20 30 s earlier A y C Nothing tells which of the two is right." in said
    )


def test_one_corner_by_two_names_is_that_and_not_another(walk):
    mine = walk("mia")
    renamed = walk("nombre", NOTEBOOK.replace("A y C", "Avenida C esquina A"))
    found = corners_of(mine, renamed)
    names = [(one.ours.name, one.theirs.name) for one in found.renamed]
    assert names == [("A y C", "Avenida C esquina A")]
    assert but(found, renamed=()) == CornersCompared(3)
    said = told(mine, renamed)
    assert "31 of its 33 scans are in one place under two names." in said
    assert (
        "1 of the 3 corners that both have goes by two names: A y C, which is Avenida C esquina "
        "A in nombre.jsonl --map-merge has nothing to choose by, and would have those scans as "
        "the map does," in said
    )


def test_a_name_that_was_put_right_in_the_map_itself_is_told_by_one_notebook(walk, together):
    # Which is the same file in both, and only the letters of one of the two maps are others.
    mine = walk("mia")
    theirs = together()
    theirs.write_text(mine.read_text("utf-8").replace("A y C", "A Y c"), encoding="utf-8")
    (one,) = diff_maps(mine, theirs).differ
    assert (one.far, one.renamed, one.said) == (0, 33, 0)
    assert "All of its 33 scans are in one place under two names. 1 of the 3" in told(mine, theirs)
    (pair,) = one.placings
    assert pair.ours == pair.theirs
    assert [(each.ours.name, each.theirs.name) for each in pair.corners.renamed] == [
        ("A y C", "A Y c")
    ]


def test_another_corner_at_the_time_of_one_is_told_as_the_two(walk):
    mine = walk("mia")
    other = NOTEBOOK.replace("A y C @ -34.900000, -56.199000", "A y Z @ -34.9, -56.1985")
    theirs = walk("otra", other)
    found = corners_of(mine, theirs)
    (one,) = found.another
    assert (one.at, one.ours.name, one.theirs.name) == ((1, 1), "A y C", "A y Z")
    assert one.apart_m == pytest.approx(45.6, abs=0.2)
    assert but(found, another=(), stands=()) == CornersCompared(2)
    assert found.stands == (None,)  # which nobody else has been to
    assert (
        "At one time the two have another corner each: 17:01:50 A y C, which is A y Z in "
        "otra.jsonl, 46 m from there" in told(mine, theirs)
    )
    # With no coordinates there is nothing to say of how far.
    maps = [walk(f"sola {n}", bare(one)) for n, one in enumerate((NOTEBOOK, other))]
    assert "17:01:50 A y C, which is A y Z in sola 1.jsonl --map-merge" in told(*maps)
    # And so is the last of all, which nothing comes after.
    last = walk(
        "ultima", NOTEBOOK.replace("A y D @ -34.900000, -56.198000", "A y Z @ -34.9, -56.1985")
    )
    (one,) = corners_of(mine, last).another
    assert (one.at, one.ours.name, one.theirs.name) == ((2, 2), "A y D", "A y Z")


def test_a_corner_that_is_somewhere_else_is_told_with_how_far(walk):
    mine = walk("mia")
    moved = walk("corrida", NOTEBOOK.replace("-56.199000", "-56.198900"))
    found = corners_of(mine, moved)
    (one,) = found.moved
    assert one.ours.name == "A y C" and one.apart_m == pytest.approx(9.1, abs=0.1)
    assert but(found, moved=(), stands=()) == CornersCompared(3)
    said = told(mine, moved)
    assert "1 of the 3 corners that both have is in two places: A y C, 9 m apart" in said
    # It is by its name that it is one still, and by where it is, one of another name.
    further = walk("lejos", NOTEBOOK.replace("-56.199000", "-56.198600"))
    assert "is in two places: A y C, 36 m apart" in told(mine, further)
    called = walk("otra", NOTEBOOK.replace("A y C @ -34.900000, -56.199000", "Z @ -34.9, -56.1986"))
    found = corners_of(mine, called)
    assert (len(found.another), found.moved, found.renamed) == (1, (), ())
    # From as far on as two places that a scan was in are two, or it was said of one walk that its
    # scans by a corner were in two places and that the corner was in the same.
    near = walk("casi", NOTEBOOK.replace("-56.199000", "-56.198992"))
    assert but(corners_of(mine, near), moved=(), stands=()) == CornersCompared(3)
    said = told(mine, near)
    assert "of its 33 scans are in two places, 1 m" in said and "A y C, 0.7 m apart" in said
    # All of them, as in a notebook with its coordinates off a map that was drawn otherwise.
    every = walk("todas", re.sub(r"-34\.900000", "-34.900090", NOTEBOOK))
    found = corners_of(mine, every)
    assert but(found, moved=(), stands=()) == CornersCompared(3) and len(found.moved) == 3
    assert "All of the 3 corners that both have are in two places: A y " in told(mine, every)
    nearer = walk("ahi", NOTEBOOK.replace("-56.199000", "-56.198996"))
    assert but(corners_of(mine, nearer)) == CornersCompared(3)
    assert "Each of its 33 scans is in one place in the two, to half a metre." in told(mine, nearer)


def test_several_corners_are_told_one_by_one(walk):
    # The ones the furthest apart first, where it is by where they are.
    mine = walk("mia")
    moved = NOTEBOOK.replace("-56.199000", "-56.198900").replace("-56.198000", "-56.198400")
    assert (
        "2 of the 3 corners that both have are in two places: A y D, 36 m apart A y C, 9 m apart "
        "--map-merge" in told(mine, walk("corrida", moved))
    )
    called = NOTEBOOK.replace("A y C", "Rubio y Uno").replace("A y D", "Uno y Paraguay")
    assert (
        "2 of the 3 corners that both have go by two names: A y C, which is Rubio y Uno in "
        "nombres.jsonl A y D, which is Uno y Paraguay in nombres.jsonl --map-merge has nothing to "
        "choose by, and would have those scans as " in told(mine, walk("nombres", called))
    )
    others = NOTEBOOK.replace("A y C @ -34.900000, -56.199000", "Z @ -34.900000, -56.198500")
    others = others.replace("A y D @ -34.900000, -56.198000", "W @ -34.900000, -56.197300")
    assert (
        "At 2 times the two have another corner each: 17:01:50 A y C, which is Z in otras.jsonl, "
        "46 m from there 17:02:50 A y D, which is W in otras.jsonl, 64 m from there --map-merge"
        in told(mine, walk("otras", others))
    )


def test_the_one_corner_that_two_notebooks_have_is_told_as_that(walk):
    # At another time in each, and the other end of the block is another corner.
    _, first, last = NOTEBOOK.splitlines(keepends=True)
    mine = walk("una", first + last)
    theirs = walk("otra", first.replace("17:01:50", "17:01:40") + "17:02:50 Z @ -34.9, -56.197\n")
    said = told(mine, theirs)
    assert (
        " The one corner that both have was noted at two times: the map otra.jsonl which is" in said
    )
    assert (
        "17:01:50 17:01:40 10 s earlier A y C Nothing tells which of the two is right. At" in said
    )


def test_a_corner_that_was_waited_at_to_the_end_is_not_another_for_that(walk):
    # Nothing says when a wait was over that no block follows, so that is at no time at all.
    waited = NOTEBOOK.replace("A y D @ -34.900000, -56.198000", "A y C @ -34.900000, -56.199000")
    mine, theirs = walk("mia"), walk("espera", waited)
    for maps in ((mine, theirs), (theirs, mine)):
        assert but(corners_of(*maps)) == CornersCompared(2)


def test_a_corner_that_one_notebook_leaves_out_is_told_where_both_went(walk):
    mine = walk("mia")
    short = walk("corta", "".join(NOTEBOOK.splitlines(keepends=True)[::2]))
    found = corners_of(mine, short)
    assert [[clock(one) for one in some] for some in found.only] == [["17:01:50"], []]
    assert but(found, only=((), ())) == CornersCompared(2)
    assert "1 corner is only in the map: 17:01:50 A y C" in told(mine, short)
    assert "1 corner is only in mia.jsonl: 17:01:50 A y C" in told(short, mine)


def test_a_corner_that_each_has_and_the_other_has_not_are_two(walk):
    # Between the same two corners, and each at a time of its own.
    first, _, last = NOTEBOOK.splitlines(keepends=True)
    mine = walk("una", f"{first}17:01:00 Pasaje Uno @ -34.900000, -56.199500\n{last}")
    theirs = walk("otra", f"{first}17:02:00 Pasaje Dos @ -34.900000, -56.198500\n{last}")
    found = corners_of(mine, theirs)
    assert [[one.name for one in some] for some in found.only] == [["Pasaje Uno"], ["Pasaje Dos"]]
    assert but(found, only=((), ())) == CornersCompared(2)


def test_two_corners_a_few_metres_apart_are_each_the_one_of_its_name(walk):
    # The way in to a passage ten metres before the corner, noted when the other has the corner.
    # By where it is and when it was it would be that one under another name, and the corner one
    # more of the second. And it was said of neither map to have it, for being at that very time.
    mine = walk("mia")
    theirs = walk(
        "dos",
        NOTEBOOK.replace(
            "17:01:50 A y C", "17:01:50 Pasaje @ -34.900000, -56.199110\n17:02:00 A y C"
        ),
    )
    found = corners_of(mine, theirs)
    assert [(one.at, one.later_s) for one in found.late] == [((1, 2), 10.0)]
    assert [[one.name for one in some] for some in found.only] == [[], ["Pasaje"]]
    assert (found.both, found.renamed, found.moved, found.another) == (3, (), (), ())
    assert "1 corner is only in dos.jsonl: 17:01:50 Pasaje" in told(mine, theirs)


def test_a_corner_that_is_carried_a_long_way_is_as_near_as_that_leaves_it(walk):
    # Of one block there are two scans, five metres apart and eighty from the corner. What a map
    # leaves out of where they were is that much more there, and with the one notebook in both
    # maps it was said to be in two places.
    def few(name, text):
        mapa = walk(name, text)
        source, *rows = lines(mapa)
        rows = [one for one in rows if one["to"] == "A y D" and 0.8 < one["fraction"] < 0.93]
        mapa.write_text("".join(f"{one_line(one)}\n" for one in (source, *rows)), encoding="utf-8")
        return mapa

    mine = few("mia", SECOND_HALF)
    moved = [few(f"suya {n}", SECOND_HALF.replace("-56.199000", f"-56.1990{n}")) for n in (15, 80)]
    first = corners_noted(read_map(mine))[0]
    assert first.name == "A y C" and 1.5 < first.doubt_m < 3 and first.carried_m > 70
    near, far = (corners_of(mine, one) for one in moved)
    assert not near.any and near.near_m == pytest.approx(2 * first.doubt_m, rel=0.05)
    (one,) = far.moved
    assert one.ours.name == "A y C" and one.apart_m == pytest.approx(7.3, abs=2 * first.doubt_m)
    to = f"{near.near_m:.0f}"
    assert f"the same in the two notebooks: where (to {to} m), when and by what name." in told(
        mine, moved[0]
    )
    assert re.search(
        rf"in two places: A y C, \d+ m apart, give or take {to} --", told(mine, moved[1])
    )


@pytest.mark.parametrize(
    ("last", "where_", "when"),
    [("17:01:40", 160, "140 min"), ("23:00:00", 39, "502 s"), ("17:10:00", None, None)],
    ids=["the day after", "hours after", "minutes after"],
)
def test_a_corner_that_the_walk_did_not_get_to_is_as_near_as_a_map_says(last, where_, when, walk):
    # One that was noted before the one it comes after is taken to be of the day after, and what
    # was left of the walk is in the first of that block. Of when that was a map says next to
    # nothing, and it is no other corner in the map of somebody else for that.
    text = NOTEBOOK.replace("17:02:50", last)
    mine, theirs = walk("mia", text), walk("suya", text + "# otra\n")
    found = corners_of(mine, theirs)
    assert (found.both, found.any) == (3, False)
    to_where = f" (to {where_} m)" if where_ else ""
    to_when = f" (to {when})" if when else ""
    assert (
        f"The 3 corners that both have are the same in the two notebooks: where{to_where}, "
        f"when{to_when} and by what name."
    ) in told(mine, theirs)


def test_a_corner_of_a_street_that_bends_is_not_another_for_how_far_it_was_carried(walk, tmp_path):
    # With no scan of the second half of its block a corner is taken to be straight on from there.
    mine = walk("mia", streets=BENT)
    theirs = walk("suya", NOTEBOOK + "# otra\n", streets=BENT)
    source, *rows = lines(theirs)
    rows = [one for one in rows if one["to"] == "A y C" and one["fraction"] < 0.4]
    theirs.write_text("".join(f"{one_line(one)}\n" for one in (source, *rows)), encoding="utf-8")
    here, there = (corners_noted(read_map(one))[1] for one in (mine, theirs))
    assert here.name == there.name == "A y C" and here.when == there.when
    # Which leaves it further off than it was carried, on a block that turns halfway.
    assert there.carried_m < distance_metres(*here.where, *there.where) < 2 * there.carried_m
    for maps in ((mine, theirs), (theirs, mine)):
        found = corners_of(*maps)
        assert but(found, near_m=0.0) == CornersCompared(2) and round(found.near_m) == 89
        assert "the same in the two notebooks: where (to 89 m), when and by" in told(*maps)
    # It is so where only one of the two goes along them, and where neither does it has no way to
    # be that far off.
    for maps in ((walk("recta entera"), theirs), (theirs, tmp_path / "recta entera.jsonl")):
        assert corners_of(*maps).moved == ()
    straight = walk("recta", NOTEBOOK.replace("-56.199000", "-56.198900"))
    rows = [one for one in lines(straight) if one.get("to", "A y C") == "A y C"]
    rows = [one for one in rows if one.get("fraction", 0) < 0.4]
    straight.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    assert len(corners_of(walk("otra recta"), straight).moved) == 1


def test_a_corner_past_the_end_of_a_notebook_is_told_by_the_scans_alone(walk):
    # One that ends sooner says nothing of what was passed afterwards.
    mine, half = walk("mia"), walk("media", FIRST_HALF)
    assert but(corners_of(mine, half)) == CornersCompared(2)
    said = told(mine, half)
    assert "12 of its 33 scans are only in the map, from 17:01:55 to 17:02:50." in said
    assert "The 2 corners that both have are the same in the two notebooks: where, when" in said


def test_a_corner_that_the_other_may_have_is_not_said_to_be_missing(tmp_path):
    # A map with nothing left of the walk around a corner says nothing of whether it was noted.
    log, note = walked(tmp_path)
    rows = note.read_text("utf-8").splitlines(keepends=True)
    short = tmp_path / "sin una.txt"
    short.write_text("".join(rows[:5] + rows[6:]), encoding="utf-8")
    mine, theirs = tmp_path / "mia.jsonl", tmp_path / "suya.jsonl"
    add_to_map(mine, log, note)
    add_to_map(theirs, log, short)
    # With the block that it was in gone, the one before it and the one after are told to be next
    # to each other by how many there are. With the one after gone as well, nothing is.
    for street, only in ((None, ["Real y 05"]), ("04 real y 06", ["Real y 05"]), ("06", [])):
        if street:
            split_map(theirs, tmp_path / f"sin {street}.jsonl", street=f"real y {street}")
        missing = corners_of(mine, theirs).only
        assert [[one.name for one in some] for some in missing] == [only, []]
    assert but(corners_of(mine, theirs)) == CornersCompared(11)
    assert "are only in the map, from 17:04:45 to 17:08:10" in told(mine, theirs)


def test_who_goes_up_a_street_and_back_passes_each_corner_twice(walk):
    # The first time of each was set against the second of the other, by the name alone.
    where_ = {"A y B": "-34.900000, -56.200000", "A y C": "-34.900000, -56.199000"}
    names = ["A y B", "A y C", "A y B", "A y C", "A y B"]
    rows = [f"{at(30 + 60 * n):%H:%M:%S} {one} @ {where_[one]}\n" for n, one in enumerate(names)]
    mine, late = walk("toda", "".join(rows)), walk("corta", "".join(rows[2:]))
    assert but(corners_of(mine, late)) == CornersCompared(3)
    other = walk("tarde", "".join(rows).replace("17:02:30", "17:02:40"))
    (one,) = corners_of(mine, other).late
    assert (one.at, one.later_s) == ((2, 2), 10.0)


def test_one_with_coordinates_and_one_with_none_are_told_alike_both_ways(walk):
    # Measured by the length of a block that only one of the two has, each scan of the walk was in
    # one place when it was asked one way round and in two when it was asked the other.
    mine, none = walk("mia"), walk("sola", bare(NOTEBOOK))
    for maps, has, rows in (
        ((mine, none), "the map", "the map sola.jsonl notebook mia.txt sola.txt"),
        ((none, mine), "mia.jsonl", "the map mia.jsonl notebook sola.txt mia.txt"),
    ):
        said = told(*maps)
        assert said.endswith(
            "Each of its 33 scans is in one place in the two. "
            f"Only {has} has coordinates for its scans, and --map-merge would keep those. {rows} "
            "The 3 corners that both have are the same in the two notebooks: when and by what "
            f"name. Only the notebook of {has} says where each of them is."
        )
    some = walk("algunas", bare(NOTEBOOK, "A y D"))
    said = told(some, mine)
    assert "Only algunas.jsonl" not in said and "Only the map" not in said
    assert "Only mia.jsonl has coordinates for 13 of its scans, and --map-merge would keep" in said
    assert said.endswith("Only the notebook of mia.jsonl says where 1 of them is.")
    assert told(none, some).endswith("the notebook of algunas.jsonl says where 2 of them are.")
    # Of two with none there is nothing to say of where any of them is.
    late = walk("tarde", bare(FIRST_HALF))
    assert told(none, late).endswith("are the same in the two notebooks: when and by what name.")


def test_coordinates_that_a_merge_would_leave_out_are_said_to_be(walk, together):
    # Those of a map that somebody put right with a notebook that has none.
    mine = walk("mia")
    right = together(mine)
    walk("sola", bare(NOTEBOOK), into=right, instead=True)
    for maps, has, other in (
        ((mine, right), "the map", right.name),
        ((right, mine), mine.name, "the map"),
    ):
        assert (
            f"Only {has} has coordinates for its scans, and --map-merge would keep none of those. "
            f"It would have those scans as {other} does: those were put in the place of the ones "
            f"of {has}. " in told(*maps)
        )
    # Where they are in two places the reason is said of those.
    walk("tarde", bare(RIGHT), into=right, instead=True)
    said = told(mine, right)
    assert "Only the map has coordinates for its scans, and --map-merge would keep none of " in said
    assert said.count("those were put in the place of the ones of the map") == 1


@pytest.mark.parametrize("right", [0, 1], ids=["the longer half", "the shorter half"])
def test_coordinates_that_a_merge_leaves_out_of_one_half_have_the_reason_of_that_half(
    right, walk, together
):
    # A walk in two parts, and one of them put right. It was said of those that were lost that
    # more of the others have coordinates, which is why the ones of the other half were not.
    mine = walk("mia")
    first, second = (bare("".join(NOTEBOOK.splitlines(keepends=True)[n : n + 2])) for n in (0, 1))
    theirs = together(walk("primera", first), walk("segunda", second))
    walk("bien", (first, second)[right] + "# bien\n", into=theirs, instead=True)
    gone = (21, 13)[right]
    for maps, has, other in (
        ((mine, theirs), "the map", theirs.name),
        ((theirs, mine), mine.name, "the map"),
    ):
        assert (
            f"Only {has} has coordinates for its scans, and --map-merge would keep {33 - gone} of "
            f"those. It would have the rest as {other} does: those were put right once, and the "
            f"ones of {has} never. " in told(*maps)
        )
    after = together(mine)
    said = " ".join(format_merge(after, merge_maps(after, [theirs])).split())
    assert (
        f"{gone} of its 33 scans had coordinates and have none now, as {theirs} has them: those "
        "were put right once, and the ones that the map had never." in said
    )


def test_the_reason_of_the_coordinates_is_told_beside_that_of_the_places(walk, together):
    # Those of one half are in two places, and stay where they were. The other half did not.
    mine = walk("mia")
    parts = together(walk("ida", bare(FIRST_HALF)), walk("vuelta", bare(SECOND_HALF)))
    walk("ida bien", bare(FIRST_HALF) + "# bien\n", into=parts, instead=True)
    after = together(mine)
    said = " ".join(format_merge(after, merge_maps(after, [parts])).split())
    assert (
        "They stay where the map has them: more of those have coordinates. 21 of its 33 scans had "
        f"coordinates and have none now, as {parts} has them: those were put right once, and the "
        "ones that the map had never." in said
    )
    said = told(mine, parts)
    assert (
        f"--map-merge would keep 12 of those. It would have the rest as {parts.name} does: those "
        "were put right once, and the ones of the map never." in said
    )
    assert (
        "--map-merge would have those scans where the map does: more of those have coordinates. "
        f"With --replace it would have them where {parts.name} does." in said
    )


def test_that_nothing_says_which_coordinates_are_kept_is_told(walk, together):
    # Each of the two has them for one half of the walk, and for as many scans as the other.
    even = NOTEBOOK.replace("17:00:10", "17:00:14").replace("17:01:50", "17:01:32")
    mine, theirs = walk("mia", bare(even, "A y D")), walk("suya", bare(even, "A y B"))
    has = "has coordinates for 16 of its scans, and --map-merge would keep"
    chance = "there is nothing to choose by, and it is the same for anybody who has the two."
    # That of the two which it is goes by what the notebooks have in them, whoever asks.
    for maps, first, second in (
        ((mine, theirs), "the map", "suya.jsonl"),
        ((theirs, mine), "mia.jsonl", "the map"),
    ):
        said = told(*maps)
        assert f"Only {first} {has} those. " in said
        assert (
            f"Only {second} {has} none of those. It would have those scans as {first} does: "
            f"{chance} " in said
        )
        into = together(maps[0])
        assert chance in " ".join(format_merge(into, merge_maps(into, [maps[1]])).split())


def test_what_the_digits_of_a_map_leave_out_is_no_other_corner(walk):
    # One Enodia and another may not place a walk alike to the last digit of all.
    mine, theirs = walk("mia"), walk("suya", NOTEBOOK + "# la que vale\n")
    rows = lines(theirs)
    for one in rows[1:]:
        one["fraction"] = round(min(one["fraction"] + 0.0001, 1.0), 4)
    theirs.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    (one,) = diff_maps(mine, theirs).differ
    assert (one.far, one.renamed) == (0, 0) and one.near > 30
    said = told(mine, theirs)
    assert "Each of its 33 scans is in one place in the two, to half a metre." in said
    assert "The 3 corners that both have are the same in the two notebooks" in said
    # Nor where only one of the two has coordinates.
    for one in rows[1:]:
        one["lat"] = one["lon"] = None
    theirs.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    assert "Each of its 33 scans is in one place in the two, to half a metre." in told(mine, theirs)


def test_more_digits_than_a_map_has_say_nothing_else(walk, tmp_path):
    # As a program may write them that made the map again from what this one had in it.
    mine, theirs = walk("mia"), tmp_path / "suya.jsonl"
    rows = lines(mine)
    for one in rows[1:]:
        one |= {what: one[what] + 1e-8 for what in ("lat", "lon")}
        one |= {"length_m": one["length_m"] + 0.01, "fraction": max(one["fraction"] - 1e-6, 0.0)}
        one["swept"] = rows[0]["swept"][::-1]
    theirs.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    assert diff_maps(mine, theirs).same and not diff_maps(mine, theirs).same_file


# --- which of the two times of a corner fits ------------------------------------


@pytest.fixture
def two(tmp_path):
    """What makes two maps of one walk down Calle Real, by two notebooks with some of their
    corners so many seconds late, each with the walks of two others."""

    def made(ours=(), theirs=(), others=True):
        maps = []
        for name, late in (("mia", ours), ("suya", theirs)):
            mapa = tmp_path / f"{name}.jsonl"
            mapa.write_bytes(b"")
            if others:
                add_to_map(mapa, *walked(tmp_path / "otros", SECOND, -30))
                add_to_map(mapa, *walked(tmp_path / "otros", THIRD, -20, TOOK[::-1], back=True))
            add_to_map(mapa, *walked(tmp_path, late=late, note=name))
            maps.append(mapa)
        return maps

    return made


def test_the_time_that_fits_the_walk_and_what_others_heard_is_told(two):
    mine, theirs = two(theirs={6: 30})
    for maps, which in (((mine, theirs), 0), ((theirs, mine), 1)):
        found = corners_of(*maps)
        ((right, off),) = found.fits
        assert right == which and off.late_s == pytest.approx(30, abs=6)
        assert len(found.outings) == 2
    said = told(mine, theirs)
    assert (
        "The one in the map fits the pace of the walk and what 2 other walks heard. The one in "
        "suya.jsonl looks 30 s late, give or take" in said
    )
    assert "The one in mia.jsonl fits the pace of the walk and what 2 other walks" in told(
        theirs, mine
    )
    early = told(*two(ours={6: -30}))
    assert "The one in suya.jsonl fits" in early and "The one in the map looks 29 s early" in early


def test_the_pace_of_a_walk_tells_by_itself_with_no_other_there(two):
    mine, theirs = two(theirs={6: 40}, others=False)
    found = corners_of(mine, theirs)
    assert found.fits[0].which == 0 and found.outings == ()
    assert "The one in the map fits the pace of the walk. The one in suya" in told(mine, theirs)


def test_a_block_with_no_scan_on_it_is_as_long_as_from_one_corner_to_the_other(two):
    # As where the laptop was asleep for a minute: what says how long a block is is on its scans,
    # and with none there the pace of the walk on it is by where its two corners are.
    maps = two(theirs={7: 40}, others=False)
    for mapa in maps:
        source, *rows = lines(mapa)
        rows = [one for one in rows if not one["walk"].endswith("#7")]
        text = "".join(f"{one_line(one)}\n" for one in (source, *rows))
        mapa.write_text(text, encoding="utf-8")
    ((which, off),) = corners_of(*maps).fits
    assert which == 0 and off.late_s == pytest.approx(40, abs=6)
    assert (off.before is None, off.after is None) == (False, False)


def test_what_is_too_little_to_show_says_nothing_of_which_and_how_much_would(two, tmp_path):
    mine, theirs = two(theirs={6: 4, 8: 9, 9: -9})
    found = corners_of(mine, theirs)
    # With the surest of the two it would be said of one that the other does not show.
    others = [one for one in read_map(mine) if FIRST not in one.outing]
    log, notes = tmp_path / "aaaa.jsonl", (tmp_path / "mia.txt", tmp_path / "suya.txt")
    shows = [check_corners(reconcile(log, note), others).shows_s for note in notes]
    assert shows[1] > shows[0] + 1 and found.shows_s == pytest.approx(shows[1], abs=0.1)
    assert corners_of(theirs, mine).shows_s == found.shows_s and found.fits == (None,) * 3
    # Where nothing is late nothing is asked.
    called = tmp_path / "otro nombre.jsonl"
    rows = mine.read_text("utf-8").splitlines(keepends=True)
    called.write_text(
        "".join(row.replace("Real y 05", "Real y V") if FIRST in row else row for row in rows),
        encoding="utf-8",
    )
    named = corners_of(mine, called)
    assert len(named.renamed) == 1 and named.shows_s is None and named.outings == ()
    mine, theirs = two(theirs={6: 4})
    found = corners_of(mine, theirs)
    assert found.fits == (None,) and 5 < found.shows_s < 30
    assert (
        "Nothing tells which of the two is right. By the pace of the walk and what 2 other walks "
        f"heard, one that is {found.shows_s:.0f} s off nearly always shows." in told(mine, theirs)
    )


@pytest.mark.parametrize("others", [True, False], ids=["with others", "alone"])
@pytest.mark.parametrize(
    ("ours", "theirs"), [(40, -40), (-40, 40), (25, 60)], ids=["late", "early", "both late"]
)
def test_a_corner_that_both_have_wrong_fits_neither(ours, theirs, others, two):
    # Where the one pressed the button before the corner and the other once past it, each has the
    # other nearer to when it was. It was said that nothing told which was right, and by how much
    # one has to be off to show, of two that showed.
    mine, other = two(ours={6: ours}, theirs={6: theirs}, others=others)
    ((which, off),) = corners_of(mine, other).fits
    assert which is None and abs((off.fits - at(sum(TOOK[:6]))).total_seconds()) < 6
    by = "the pace of the walk" + " and what 2 other walks heard" * others
    assert f"Neither fits {by}: {off.fits:%H:%M:%S} would." in told(mine, other)


def test_when_it_was_is_told_by_the_surer_of_two_that_are_wrong(two, tmp_path):
    # Which is the one with its other corners at the pace of the walk, or nearly.
    uneven = {1: 3, 3: -3, 9: 3, 11: -3}
    mine, theirs = two(ours={6: 40}, theirs={6: -40, **uneven}, others=False)
    log, notes = tmp_path / "aaaa.jsonl", (tmp_path / "mia.txt", tmp_path / "suya.txt")
    (sure,), (unsure,) = (check_corners(reconcile(log, note)).off for note in notes)
    assert sure.doubt_s < unsure.doubt_s - 1 and sure.late_s > 0 > unsure.late_s
    for maps in ((mine, theirs), (theirs, mine)):
        found = corners_of(*maps)
        (off,) = (
            each.off for one, each in zip(found.late, found.fits, strict=True) if one.at[0] == 6
        )
        assert (off.late_s, off.doubt_s) == pytest.approx((sure.late_s, sure.doubt_s), abs=0.1)


def test_a_corner_that_one_has_wrong_and_the_other_more_or_nearly_so_fits_neither(two):
    # Of what the one says of itself it follows that the other is off, which it does not say: for
    # being so by less than what shows, or where its map has two blocks of the walk. It was said
    # that nothing told which of the two was right.
    def is_neither(mine, theirs):
        for maps in ((mine, theirs), (theirs, mine)):
            ((which, off),) = corners_of(*maps).fits
            assert which is None and abs((off.fits - at(sum(TOOK[:6]))).total_seconds()) < 2
            assert f"2 other walks heard: {off.fits:%H:%M:%S} would." in told(*maps)

    is_neither(*two(ours={6: 14}, theirs={6: 9}))
    mine, theirs = two(ours={6: 40}, theirs={6: 60})
    rows = [one for one in lines(theirs) if FIRST not in one.get("walk", "")]
    rows += [
        one
        for one in lines(theirs)
        if FIRST in one.get("walk", "") and one["from"] in ("Real y 05", "Real y 06")
    ]
    theirs.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    assert [one.name for one in corners_noted(prints_named(theirs, FIRST)).values()] == [
        "Real y 05",
        "Real y 06",
        "Real y 07",
    ]
    is_neither(mine, theirs)
    # And the same of all of them alike, or of one of a notebook that is late as a whole.
    maps = two(ours=dict.fromkeys(range(13), 30), theirs=dict.fromkeys(range(13), 18))
    for ours, other in (maps, maps[::-1]):
        found = corners_of(ours, other)
        assert len(found.late) >= 12 and set(found.fits) == {(None, None)}
    found = corners_of(*two(ours=dict.fromkeys(range(13), 40), theirs={6: 60}))
    assert [one.which for one in found.fits] == [1] * 6 + [None] + [1] * 6
    assert found.fits[6].off.late_s == pytest.approx(60, abs=2)


def test_of_several_that_both_have_wrong_it_is_said_that_they_are(two):
    maps = two(ours={3: 40, 8: -35}, theirs={3: -40, 8: 35})
    assert "Neither fits the pace of the walk and what 2 other walks heard. --map-" in told(*maps)
    # And in the table, where there is one that does.
    maps = two(ours={3: 40, 8: -35}, theirs={3: -40})
    said = told(*maps)
    assert "neither Real y 03" in said and "suya.jsonl Real y 08" in said
    assert "the one in suya.jsonl fits at 1 and neither does at 1." in said


def test_several_corners_say_in_the_table_which_fits_of_each(two):
    mine, theirs = two(ours={3: 30}, theirs={6: 4, 9: 40})
    assert [one and one.which for one in corners_of(mine, theirs).fits] == [1, None, 0]
    said = format_diff(diff_maps(mine, theirs))
    assert (
        """\
    3 of the 13 corners that both have were noted at two times:
      the map   suya.jsonl  which is      what fits   corner
      17:04:01  17:03:31    30 s earlier  suya.jsonl  Real y 03
      17:07:03  17:07:07    4 s later     no telling  Real y 06
      17:10:31  17:11:11    40 s later    the map     Real y 09
"""
        in said
    )
    assert (
        "By the pace of the walk and what 2 other walks heard, the one in the map fits at 1, the "
        "one in suya.jsonl fits at 1 and there is no telling at 1." in " ".join(said.split())
    )
    # Where it is the same of all of them there is no need to say it of each.
    mine, theirs = two(theirs={3: 30, 9: 40})
    said = told(mine, theirs)
    assert "which is corner 17:03:31 17:04:01 30 s later Real y 03" in said
    assert "The ones in the map fit the pace of the walk and what 2 other walks heard, and the" in (
        said
    )
    assert "ones in suya.jsonl do not." in said


@pytest.fixture
def table(walk):
    """What makes the table of some corners that two notebooks have at two times, each given by
    which of the crossings it is and by how many seconds later the second has it, and with what
    fits of each. And what is said of that after it."""
    found = diff_maps(walk("mia"), walk("tarde", RIGHT))
    (one,) = found.differ
    (pair,) = one.placings

    def said(late, fits=None, more=lambda nth: 3, **how):
        # Each is so many places further on in the notebook of the other.
        pairs = tuple(
            CornerPair(
                (nth, nth + more(nth)),
                CornerNoted(f"Real y {nth:02}", at(100 * nth)),
                CornerNoted(f"Real y {nth:02}", at(100 * nth) + timedelta(seconds=seconds)),
            )
            for nth, seconds in late.items()
        )
        fits = tuple(fits or [None] * len(pairs))
        corners = CornersCompared(20, pairs, fits=fits, **how)
        differ = (replace(one, placings=(replace(pair, corners=corners),)),)
        lines = format_diff(replace(found, differ=differ)).splitlines()
        first = next(nth for nth, line in enumerate(lines) if "noted at two times:" in line)
        last = next(nth for nth, line in enumerate(lines) if "--map-merge" in line)
        rows = [line for line in lines[first + 1 : last] if line.startswith("      ")]
        return rows, " ".join(" ".join(lines[first + 1 + len(rows) : last]).split())

    return said


def test_some_corners_in_a_row_that_are_as_late_are_told_by_the_first_and_the_last(table):
    # Each half a second from the one before it at the most, and with none between two that is not
    # in the table. Of three it takes no more to say each.
    rows, _ = table({1: 20, 2: 20.4, 3: 20, 5: 20, 6: 30, 7: 30, 8: 30.5, 9: 30})
    assert rows == [
        "      the map   tarde.jsonl  which is    corner",
        "      17:01:40  17:02:00     20 s later  Real y 01",
        "      17:03:20  17:03:40     20 s later  Real y 02",
        "      17:05:00  17:05:20     20 s later  Real y 03",
        "      17:08:20  17:08:40     20 s later  Real y 05",
        "      17:10:00  17:10:30     30 s later  Real y 06",
        "      ...       ...          ...         and 2 more between those two",
        "      17:15:00  17:15:30     30 s later  Real y 09",
    ]
    # Nor with one between them that only one of the two has.
    several = dict.fromkeys(range(1, 9), 20)
    assert len(table(several)[0]) == 1 + 3
    assert len(table(several, more=lambda nth: nth > 4)[0]) == 1 + 3 + 3


def test_what_fits_is_told_of_each_where_it_is_not_the_same_of_all(table):
    ours, theirs, neither = Fits(0, None), Fits(1, None), Fits(None, None)
    late = dict.fromkeys(range(8), -40) | {9: -700}
    rows, said = table(late, [ours] * 4 + [theirs] * 2 + [neither, None, ours])
    more = "and 2 more between those two"
    assert rows == [
        "      the map   tarde.jsonl  which is        what fits    corner",
        "      17:00:00  16:59:20     40 s earlier    the map      Real y 00",
        f"      ...       ...          ...             ...          {more}",
        "      17:05:00  17:04:20     40 s earlier    the map      Real y 03",
        "      17:06:40  17:06:00     40 s earlier    tarde.jsonl  Real y 04",
        "      17:08:20  17:07:40     40 s earlier    tarde.jsonl  Real y 05",
        "      17:10:00  17:09:20     40 s earlier    neither      Real y 06",
        "      17:11:40  17:11:00     40 s earlier    no telling   Real y 07",
        "      17:15:00  17:03:20     12 min earlier  the map      Real y 09",
    ]
    assert said == (
        "By the pace of the walk, the one in the map fits at 5, the one in tarde.jsonl fits at 2, "
        "neither does at 1 and there is no telling at 1."
    )


def test_of_the_corners_that_are_left_out_it_is_told_how_late_the_latest_is(table):
    late = {1: 9, 3: 8, 5: 12, 7: 11, 9: 13, 11: 10, 13: 0.9, 15: 9.4}
    rows, _ = table(late)
    assert [row[-9:] for row in rows[1:-1]] == [f"Real y {nth:02}" for nth in (5, 7, 9, 11, 15)]
    assert rows[-1] == "      and 3 more, none of them by more than 9 s"
    # By as little as a watch does not show, with one digit more.
    rows, _ = table({1: 0.94, 3: 1.0, 5: -0.6})
    assert rows[1:] == [
        "      17:01:40.0  17:01:40.9   0.9 s later    Real y 01",
        "      17:05:00    17:05:01     1 s later      Real y 03",
        "      17:08:20.0  17:08:19.4   0.6 s earlier  Real y 05",
    ]


def test_which_fits_is_told_of_one_and_of_more_than_one(table):
    off = Misnoted(1, Waypoint(at(100), "Real y 01"), 39.6, 2.6, None, None, None)
    early = replace(off, late_s=-39.6)
    by = "the pace of the walk and what 1 other walk heard"
    looks = "The one in {} looks 40 s {}, give or take 5.".format
    for fits, words in (
        ([Fits(0, off)], f"The one in the map fits {by}. {looks('tarde.jsonl', 'late')}"),
        ([Fits(1, early)], f"The one in tarde.jsonl fits {by}. {looks('the map', 'early')}"),
        ([Fits(1, None)], f"The one in tarde.jsonl fits {by}, and the one in the map does not."),
        ([Fits(0, off)] * 2, f"The ones in the map fit {by}, and the ones in tarde.jsonl do not."),
        ([Fits(None, off)], f"Neither fits {by}: 17:01:00 would."),
        ([Fits(None, off)] * 2, f"Neither fits {by}."),
        ([None], "Nothing tells which of the two is right."),
        ([None] * 2, "Nothing tells which of the two are right."),
    ):
        late = dict.fromkeys(range(1, 1 + len(fits)), 40)
        assert table(late, fits, outings=("otra",))[1] == words
    # How far off one has to be is said where it is known, and one of a short walk never shows.
    said = "Nothing tells which of the two is right."
    assert table({1: 4}, shows_s=15.6)[1] == (
        f"{said} By the pace of the walk, one that is 16 s off nearly always shows."
    )
    assert table({1: 4}, shows_s=inf)[1] == said


def test_a_notebook_all_of_it_late_is_told_in_three_lines(two):
    # As with a watch that is slow: nothing in it is out of step with the rest of it.
    mine, theirs = two(theirs=dict.fromkeys(range(13), 45))
    found = corners_of(mine, theirs)
    assert [one.later_s for one in found.late] == [45.0] * 13
    assert {one and one.which for one in found.fits} == {0}
    said = format_diff(diff_maps(mine, theirs))
    assert (
        """\
    All of the 13 corners that both have were noted at two times:
      the map   suya.jsonl  which is    corner
      17:00:00  17:00:45    45 s later  Real y 00
      ...       ...         ...         and 11 more between those two
      17:14:04  17:14:49    45 s later  Real y 12
"""
        in said
    )


@pytest.mark.parametrize("theirs", [-40, 90], ids=["the other way", "more"])
def test_two_watches_that_are_wrong_fit_neither(theirs, two):
    # All of the corners of each are as late, which only what others heard can tell. The nearest
    # of the two is not the one that is right for being so.
    maps = two(ours=dict.fromkeys(range(13), 40), theirs=dict.fromkeys(range(13), theirs))
    for ours, other in (maps, maps[::-1]):
        found = corners_of(ours, other)
        assert len(found.late) >= 12 and set(found.fits) == {(None, None)}
        assert "Neither fits the pace of the walk and what 2 other walks" in told(ours, other)


def test_how_late_a_corner_is_is_told_to_the_second_up_to_ten_minutes(table):
    # Two minutes and a half are no two minutes, for whoever is about to put it right.
    rows, _ = table({1: 0.4, 3: 1, 5: 150, 7: -599, 9: 660})
    assert [" ".join(row.split()[2:-3]) for row in rows[1:]] == [
        "0.4 s later",
        "1 s later",
        "150 s later",
        "599 s earlier",
        "11 min later",
    ]


def test_a_row_of_corners_is_as_late_as_the_latest_of_them(table):
    # Of which each is within half a second of the one before it, and the last is not of the first.
    runs = {1: 13, 3: 14, 5: 15, 7: 16, 9: 17, 11: 11, 12: 11.4, 13: 11.8, 14: 12.2, 15: 12.6}
    rows, _ = table(runs)
    assert rows[-1] == "      and 5 more, none of them by more than 13 s"
    runs |= {1: 12.4}
    rows, _ = table(runs)
    assert rows[-1] == "      and 1 more, none of them by more than 12 s"


def test_of_many_corners_the_ones_the_furthest_apart_are_told(two):
    late = {1: 9, 3: 8, 5: 12, 7: 11, 9: 13, 11: 10}
    said = told(*two(theirs=late))
    assert "6 of the 13 corners that both have were noted at two times:" in said
    assert "Real y 03" not in said and "Real y 01" in said
    assert "and 1 more, none of them by more than 8 s" in said


def test_two_times_of_one_second_are_told_with_a_digit_more(tmp_path):
    maps = []
    for name, later in (("mia", 0.1), ("suya", 0.9)):
        log, note = walked(tmp_path / name, pressed=True)
        maps.append(tmp_path / f"{name}.jsonl")
        add_to_map(maps[-1], pressed_later(log, later), note)
    said = told(*maps)
    assert "17:00:00.1 17:00:00.9 0.8 s later Real y 00" in said
    # Each is of a log of its own, which has the name of the other and says something else.
    assert "log aaaa.jsonl another aaaa.jsonl" in said


@pytest.mark.parametrize(
    ("late", "out"), [(9, 3), (3, 8), (5, 3)], ids=["after", "before", "first"]
)
def test_a_part_of_a_walk_tells_which_fits_by_the_corners_it_has_in_a_row(late, out, two, tmp_path):
    # With two blocks out of the middle of a map its notebook is two, and the corner is in one.
    mine, theirs = two(theirs={late: 40})
    for mapa in (mine, theirs):
        for block in (out, out + 1):
            street = f"real y {block:02} real y {block + 1:02}"
            split_map(mapa, tmp_path / f"{block} de {mapa.name}", ["aaaa"], street=street)
    assert set(corners_noted(prints_named(theirs, FIRST))) == set(range(13)) - {out + 1}
    # Which is what the check says of a notebook with those corners alone. Each block is as long
    # as the map has it, along its street, and one more than the one before it.
    rows, part = (tmp_path / "suya.txt").read_text("utf-8").splitlines(), tmp_path / "parte.txt"
    assert len(rows) == 13
    part.write_text("\n".join(rows[out + 2 :] if late > out else rows[: out + 1]), encoding="utf-8")
    log, by_part = tmp_path / "aaaa.jsonl", tmp_path / "parte.jsonl"
    add_to_map(by_part, log, part)
    for mapa in (mine, theirs, by_part):
        said = lines(mapa)
        for one in said:
            if FIRST in one["outing"] and "from" in one:
                one["length_m"] = 100.0 + 8 * int(one["from"][-2:])
        mapa.write_text("".join(f"{one_line(one)}\n" for one in said), encoding="utf-8")
    found = corners_of(mine, theirs)
    (fits,) = found.fits
    assert fits.which == 0 and fits.off.late_s == pytest.approx(40, abs=6)
    others = [one for one in read_map(mine) if FIRST not in one.outing]
    (off,) = check_points(reconcile(log, part).waypoints, read_map(by_part), others).off
    assert (fits.off.late_s, fits.off.doubt_s) == pytest.approx((off.late_s, off.doubt_s), abs=0.1)
    for one, other in zip(fits.off.heard, off.heard, strict=True):
        assert abs((one - other).total_seconds()) < 1
    # The rest of the walk is no other that went by there.
    assert [FIRST in one for one in found.outings] == [False, False]
    assert list(found.outings) == sorted(found.outings)


def test_a_wait_at_the_end_and_a_walk_of_one_block_have_their_corners_told_as_well(walk):
    # Nothing says when a wait was over that no block follows, and that is no corner to check.
    waited = NOTEBOOK.replace("A y D @ -34.900000, -56.198000", "A y C @ -34.900000, -56.199000")
    mine, theirs = walk("mia", waited), walk("suya", waited.replace("17:01:50", "17:01:20"))
    found = corners_of(mine, theirs)
    assert [(one.at, one.later_s) for one in found.late] == [((1, 1), -30.0)] and found.both == 3
    # And of a walk of one block both of its corners are asked about, with none beside them.
    half = walk("media", FIRST_HALF.replace("17:01:50", "17:01:20"))
    found = corners_of(walk("otra media", FIRST_HALF), half)
    assert [(one.at, one.later_s) for one in found.late] == [((1, 1), -30.0)] and found.both == 2
    assert found.fits == (None,)


def prints_named(mapa, outing):
    return [one for one in read_map(mapa) if outing in one.outing]


# --- notebooks that are changed in ways that are known --------------------------

EAST = ("Rubio", "Argentina", "Olmedo", "Gadea", "Rivera", "Artigas")
NORTH = ("Durazno", "Salto", "Colonia", "Rocha", "Florida", "Minas")


class Changed:
    """A notebook of some walk about a town of six streets by six, and the same one changed in
    ways that are known: what a comparison of their maps is to say, and no more."""

    def __init__(self, seed):
        self.any = random.Random(seed)
        self.lines = self.a_walk()  # as (seconds, name, (metres east, metres north))
        self.late, self.renamed, self.moved = {}, set(), set()
        self.another, self.gone, self.new = set(), set(), 0
        self.free = {  # and no two that are next to one another are changed
            nth
            for nth in range(1, len(self.lines) - 1)
            if self.lines[nth][1] not in (self.lines[nth - 1][1], self.lines[nth + 1][1])
        }
        self.after = dict(enumerate(self.lines))
        ways = (self.be_late, self.rename, self.replace, self.move, self.leave_out, self.put_in)
        for way in self.any.choices(ways, k=self.any.randint(1, 4)):
            if self.free:
                nth = self.any.choice(sorted(self.free))
                self.free -= {nth - 1, nth, nth + 1}
                way(nth, *self.after[nth])
        if self.any.random() < 0.2 and not (self.late or self.gone or self.new or self.another):
            first, by = self.any.randrange(len(self.lines)), self.any.choice([20, 45, 100])
            for nth in range(first, len(self.lines)):
                self.be_late(nth, *self.after[nth], by)
        if self.lines[-1][1] == self.lines[-2][1]:  # no map says when a wait at the end was over
            self.late.pop(len(self.lines) - 1, None)

    def a_walk(self):
        here, when, pace = (2, 3), 10.0, self.any.uniform(1.0, 1.6)
        found = []

        def note():
            column, row = here
            name = f"{EAST[column]} y {NORTH[row]}"
            found.append((round(when), name, (column * 100.0, row * 80.0)))

        note()
        for _ in range(self.any.randint(7, 20)):
            ways = [(here[0] + x, here[1] + y) for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1))]
            there = self.any.choice([one for one in ways if max(one) < 6 and min(one) >= 0])
            long = 100 if there[0] != here[0] else 80
            when += long / (pace * self.any.uniform(0.97, 1.03))
            here = there
            if self.any.random() < 0.1:  # a wait, on two lines
                note()
                when += self.any.randint(15, 60)
            note()
        return found

    def be_late(self, nth, when, name, place, by=None):
        by = by or self.any.choice([-1, 1]) * self.any.randint(1, 25)
        self.late[nth], self.after[nth] = by, (when + by, name, place)

    def rename(self, nth, _when, name, _place):
        first, second = self.lines[nth][1].split(" y ")
        if name != self.lines[nth][1]:
            return
        called = (f"{second} y {first}", f"General {first} y {second}", f"Plaza {first}-{second}")
        now = self.any.choice(called)
        for other, (at_, its, there) in self.after.items():
            if its == name:
                self.renamed.add(other)
                self.after[other] = at_, now, there

    def move(self, _nth, _when, name, _place):
        for other, (at_, its, (east, north)) in self.after.items():
            if its == name and other not in self.moved:
                self.moved.add(other)
                self.after[other] = at_, its, (east + 12, north - 5)

    def replace(self, nth, when, _name, place):
        self.another.add(nth)
        self.after[nth] = when, "Paysandú y Tacuarembó", (place[0] + 60, place[1] + 40)

    def leave_out(self, nth, *_):
        if self.after[nth - 1][1] != self.after[nth + 1][1]:  # or it would be a wait
            self.gone.add(nth)
            del self.after[nth]
            self.free = set()

    def put_in(self, nth, when, name, place):
        before, was, there = self.after[nth - 1]
        if not self.new and was != name:
            half = tuple((one + other) / 2 for one, other in zip(there, place, strict=True))
            self.after[nth - 0.5] = (before + when) // 2, "Esquina nueva", half
            self.new = 1

    @property
    def expected(self):
        another = self.another
        return {
            "late": self.late,
            "renamed": self.renamed - self.gone - another,
            "moved": self.moved - self.gone - another,
            "another": another,
            "only in the first": self.gone,
            "only in the other": self.new,
        }

    def notebooks(self):
        for some in (self.lines, [self.after[nth] for nth in sorted(self.after)]):
            yield "".join(
                f"{at(when):%H:%M:%S} {name} @ {lat:.6f}, {lon:.6f}\n"
                for when, name, place in some
                for lat, lon in [where(*place)]
            )

    def log(self, path):
        every = self.any.choice([2, 3, 5, 7])
        records = [
            {
                "time": at(second + self.any.random()).isoformat(),
                "event": "scan",
                "interface": "wlan0",
                "outing": NAME,
                "cycle": cycle,
                "networks": [{"ssid": "Red", "bssid": f"00:00:5e:00:53:{cycle % 256:02x}"}],
            }
            for cycle, second in enumerate(range(-150, self.lines[-1][0] + 150, every), 1)
        ]
        return jsonl(path, records)


@pytest.mark.parametrize("seed", range(24))
def test_whatever_was_changed_in_a_notebook_is_told_and_nothing_else(seed, tmp_path):
    changed = Changed(seed)
    log, moving = changed.log(tmp_path / "paseo.jsonl"), changed.any.random() < 0.3
    maps = []
    for name, text in zip(("mia", "suya"), changed.notebooks(), strict=True):
        note, mapa = tmp_path / f"{name}.txt", tmp_path / f"{name}.jsonl"
        note.write_text(text, encoding="utf-8")
        assert add_to_map(mapa, log, note, by_movement=moving)[0]
        maps.append(mapa)
    if not any(changed.expected.values()):
        assert diff_maps(*maps).same_file
        return
    found = corners_of(*maps)
    noted = {
        round((at(when) - at(0)).total_seconds()): nth
        for nth, (when, *_) in enumerate(changed.lines)
    }
    assert {
        "late": {one.at[0]: one.later_s for one in found.late},
        "renamed": {one.at[0] for one in found.renamed},
        "moved": {one.at[0] for one in found.moved},
        "another": {one.at[0] for one in found.another},
        "only in the first": {
            noted[round((one.when - at(0)).total_seconds())] for one in found.only[0]
        },
        "only in the other": len(found.only[1]),
    } == changed.expected
    # And the other way round it is the same.
    back = corners_of(*maps[::-1])
    assert {one.at[::-1]: -one.later_s for one in back.late} == {
        one.at: one.later_s for one in found.late
    }
    assert back.only == found.only[::-1] and len(back.another) == len(found.another)


# --- two maps -------------------------------------------------------------------


def test_a_copy_of_a_map_is_said_to_be_one(walk, tmp_path):
    mine = walk("mia")
    copy = tmp_path / "copia.jsonl"
    copy.write_bytes(mine.read_bytes())
    found = diff_maps(mine, copy)
    assert found.same_file and found.same and found.alike == 1
    assert told(mine, copy) == (
        f"{copy} next to the map, {mine}: They are one file to the last byte, with 1 walk and 33 "
        "fingerprints."
    )
    # And so is a map next to itself.
    assert diff_maps(mine, mine).same_file


def test_two_that_say_the_same_in_another_order_or_spelling_are_alike(walk, tmp_path):
    mine = walk("mia")
    walk("martes", outing=OTHERS[0], day=1, into=mine)
    rows = [json.dumps(json.loads(row)) for row in mine.read_text("utf-8").splitlines()]
    other = tmp_path / "otra.jsonl"
    other.write_text("".join(f"{row}\n" for row in [*rows[34:], *rows[:34]]), encoding="utf-8")
    found = diff_maps(mine, other)
    assert (found.same_file, found.same, found.differ, found.alike) == (False, True, (), 2)
    assert "They say the same, which is 2 walks and 66 fingerprints, in another order or" in told(
        mine, other
    )


def test_a_byte_that_is_no_text_is_what_everybody_reads_there(walk, tmp_path):
    mine, theirs = walk("mia"), tmp_path / "suya.jsonl"
    for one, name in ((theirs, "Red \ufffd".encode()), (mine, b"Red \xf0\x9f\x98")):
        one.write_bytes(mine.read_bytes().replace(b'"Red"', b'"' + name + b'"'))
    assert diff_maps(mine, theirs).same and not diff_maps(mine, theirs).same_file


def test_one_with_scans_more_than_once_is_told_and_has_each_once(walk, tmp_path):
    mine = walk("mia")
    double = tmp_path / "doble.jsonl"
    double.write_bytes(mine.read_bytes() * 2)
    found = diff_maps(mine, double)
    assert found.same and (found.again, found.fingerprints) == ((0, 33), (33, 33))
    assert (
        "doble.jsonl has scans more than once. 33 fingerprints of it are left out of this, as "
        "--map-merge would leave them out of a map." in told(mine, double)
    )
    rows = mine.read_bytes().splitlines(keepends=True)
    double.write_bytes(b"".join([*rows, rows[4]]))
    assert told(double, mine).endswith(
        "They say the same, which is 1 walk and 33 fingerprints, in another order or spelled "
        "otherwise. The map has scans more than once. 1 fingerprint of it is left out of this, as "
        "--map-merge would leave it out of a map."
    )


def test_the_walks_that_only_one_has_are_told_with_what_the_other_has_there(walk, together):
    mine = walk("mia")
    theirs = together(mine)
    merge_maps(theirs, [walk("martes", outing=OTHERS[0], day=1)], given_by="Ana")
    elsewhere = NOTEBOOK.replace("A y", "Z y").replace("-34.9", "-34.8")
    merge_maps(theirs, [walk("lejos", elsewhere, outing=OTHERS[1], day=2)])
    found = diff_maps(mine, theirs)
    (first, second), streets = found.only[1].walks, found.only[1].streets
    began, ended = (at(A_DAY + second) for second in (10, 170))
    name = f"{began.isoformat()}/{OTHERS[0]}"
    assert first == WalkOnly(name, began, ended, 33, ("Ana",))
    assert second.given_by == () and OTHERS[1] in second.outing
    assert (streets.stretches, streets.known) == (4, 2)
    assert found.only[0] == OnlyIn() and found.alike == 1
    said = told(mine, theirs)
    assert (
        "junto-1.jsonl has all that the map has, and more. 1 walk is the same in both and 2 are "
        "only in junto-1.jsonl. Only in junto-1.jsonl: 00000000, 2026-09-06 17:00:10 to 17:02:50, "
        "33 fingerprints, from Ana 00000000, 2026-09-07 17:00:10 to 17:02:50, 33 fingerprints "
        "They went down 4 stretches, 2 of which the map has, and heard 31 access points on "
        "those, all of which it has there." in said
    )
    assert (
        "junto-1.jsonl: The map has all that mia.jsonl has, and more. 1 walk is the same in both "
        "and 2 are only in the map. Only in the map:" in told(theirs, mine)
    )
    # And one of them was not there before.
    some = tmp_named(mine, "martes nuevo.jsonl")
    said = tmp_named(mine, "martes.jsonl").read_text("utf-8")
    assert said.count('"02:00:00:00:00:07"') > 1
    some.write_text(said.replace('"02:00:00:00:00:07"', '"02:00:00:00:07:07"'), encoding="utf-8")
    assert told(mine, some).endswith(
        "It went down 2 stretches, all of which the map has, and heard 31 access points on those, "
        "30 of which it has there."
    )
    # One that waited at a corner and went nowhere went down no stretch.
    still = walk(
        "quieta", NOTEBOOK.splitlines()[0] + "\n17:02:50 A y B @ -34.9, -56.2\n", OTHERS[0]
    )
    assert told(mine, still).endswith(
        "Only in quieta.jsonl: 00000000, 2026-09-06 17:00:10 to 17:02:50, 33 fingerprints"
    )


def test_two_maps_of_other_places_have_nothing_in_common(walk):
    mine = walk("mia")
    far = walk("lejos", NOTEBOOK.replace("A y", "Z y").replace("-34.9", "-34.8"), OTHERS[0], 1)
    said = told(mine, far)
    assert "1 walk is only in the map and 1 is only in lejos.jsonl. Only in the map:" in said
    assert "It went down 2 stretches, none of which lejos.jsonl has. Only in lejos.jsonl:" in said


def test_walks_are_told_in_the_order_that_they_were_taken(walk, together):
    # And not in that of what they are called, nor in that of the lines of a map.
    mine, theirs = together(), together()
    for day in (3, 1, 2, 0):
        name = OTHERS[0][:-1] + str(7 - day)
        merge_maps(mine, [walk(f"mia {day}", outing=name, day=day)], given_by=f"Ana {day}")
        merge_maps(theirs, [walk(f"suya {day}", RIGHT, outing=name, day=day)])
    days = [at(A_DAY * day + 10) for day in range(4)]
    found = diff_maps(mine, theirs)
    assert [one.began for one in found.differ] == days
    assert [ours for _, ours, _ in found.given] == [(f"Ana {day}",) for day in range(4)]
    found = diff_maps(mine, walk("sola", day=5))
    assert [one.began for one in found.only[0].walks] == days
    # Nor in the one that they were added to it.
    added = tmp_named(mine, "sumada.jsonl")
    for day in (3, 1, 2, 0):
        walk(f"suma {day}", outing=OTHERS[0][:-1] + str(7 - day), day=day, into=added)
    found = diff_maps(added, tmp_named(mine, "sola.jsonl"))
    assert [one.began for one in found.only[0].walks] == days
    assert "4 walks are only in the map and 1 is only in sola.jsonl." in told(
        mine, tmp_named(mine, "sola.jsonl")
    )


def tmp_named(mapa, name):
    return mapa.parent / name


def test_neither_of_two_that_each_have_a_walk_of_their_own_has_all_of_the_other(walk, together):
    both = walk("mia")
    mine = together(both, walk("lunes", outing=OTHERS[0], day=1))
    theirs = together(both, walk("martes", FIRST_HALF, outing=OTHERS[1], day=2))
    said = told(mine, theirs)
    assert "has all that" not in said
    assert (
        "1 walk is the same in both, 1 is only in the map and 1 is only in junto-2.jsonl." in said
    )
    assert (
        "2026-09-07 17:00:10 to 17:01:50, 21 fingerprints It went down 1 stretch, all of which "
        "the map has, and heard" in said
    )


def test_of_two_notebooks_with_no_corner_that_both_have_nothing_is_said(walk):
    # As where each map has the scans of a block that the other has too few of to tell.
    found = diff_maps(walk("mia"), walk("suya", NOTEBOOK + "# otra\n"))
    (one,) = found.differ
    (pair,) = one.placings
    for corners, many in ((pair.corners, 1), (CornersCompared(0), 0), (None, 0)):
        differ = (replace(one, placings=(replace(pair, corners=corners),)),)
        assert format_diff(replace(found, differ=differ)).count("corner") == many


def test_a_walk_of_one_scan_is_told_as_one(walk, tmp_path):
    def only(mapa, name, how=dict, which=slice(19, 20)):
        source, *rows = lines(mapa)
        rows = [how(row) for row in rows[which]]
        one = tmp_path / f"{name}.jsonl"
        one.write_text("".join(f"{one_line(row)}\n" for row in (source, *rows)), encoding="utf-8")
        return one

    whole = walk("mia")
    mine, moved = only(whole, "una"), only(walk("tarde", RIGHT), "otra")
    assert told(mine, moved).endswith(
        "3f9a2c1d, 2026-09-05 17:01:45 Its one scan is in two places, 30 m apart. the map "
        "otra.jsonl notebook mia.txt tarde.txt --map-merge has nothing to choose by, and would "
        "have that scan where the map does, which is the same for anybody who has the two. With "
        "--replace it would have it where otra.jsonl does."
    )
    # By one scan of a block there is no saying when either of its corners was.
    again = walk("de nuevo", NOTEBOOK + "# la misma\n")
    assert told(mine, only(again, "igual")).endswith(
        "17:01:45 Its one scan is in one place in the two. the map igual.jsonl notebook mia.txt "
        "de nuevo.txt"
    )
    two = (only(one, f"dos {n}", which=slice(5, 7)) for n, one in enumerate((whole, again)))
    assert told(*two).endswith(
        "17:00:35 to 17:00:40 Each of its 2 scans is in one place in the two. the map dos 1.jsonl "
        "notebook mia.txt de nuevo.txt The 2 corners that both have are the same in the two "
        "notebooks: where (to 5 m), when and by what name."
    )
    heard = only(whole, "oida", lambda row: row | {"networks": row["networks"][:1]})
    assert told(mine, heard).endswith(
        "17:01:45 Its one scan is in one place, and the two do not say the same of what was heard "
        "there."
    )
    source, row = lines(mine)
    source["otra"] = 1
    said = tmp_path / "dicha.jsonl"
    said.write_text(f"{one_line(source)}\n{one_line(row)}\n", encoding="utf-8")
    assert "17:01:45 Its one scan is in one place in the two. The two do not say the same of " in (
        told(mine, said)
    )


def test_scans_that_do_not_say_when_they_were_are_told_with_no_when(walk, tmp_path):
    # No Enodia ever wrote one of those, and a map changes hands.
    def with_no_time(mapa, name, many=None):
        rows = [{key: value for key, value in row.items() if key != "time"} for row in lines(mapa)]
        one = tmp_path / f"{name}.jsonl"
        text = "".join(f"{one_line(row)}\n" for row in rows[:many])
        one.write_text(text, encoding="utf-8")
        return one

    whole = walk("mia")
    mine, some = with_no_time(whole, "sin hora"), with_no_time(whole, "algunos", 20)
    assert told(mine, some).endswith(
        "3f9a2c1d, nobody knows when 14 of its 33 scans are only in the map."
    )


def test_who_a_walk_is_from_is_told_apart_from_the_walk(walk, together):
    alone = walk("mia")
    mine, theirs = together(alone, given_by="Ana"), together(alone)
    found = diff_maps(mine, theirs)
    assert (found.same, found.alike, found.differ) == (False, 1, ())
    assert [(ours, others) for _, ours, others in found.given] == [(("Ana",), ())]
    assert (
        "1 walk is the same in both. Not from the same people in both: 3f9a2c1d: Ana in the map, "
        "nobody in junto-2.jsonl" in told(mine, theirs)
    )


def test_what_was_left_with_no_place_is_said_to_be(walk, together):
    mine = walk("mia")
    right = together(mine)
    walk("media", FIRST_HALF, into=right, instead=True)
    (one,) = diff_maps(right, mine).differ
    alone = one.only[1]
    assert one.only[0].scans == 0
    assert (alone.scans, alone.nowhere, alone.parts) == (12, 12, 1)
    assert (alone.began, alone.ended) == (at(115), at(170))
    said = told(right, mine)
    assert (
        "12 of its 33 scans are only in mia.jsonl, from 17:01:55 to 17:02:50, and the map says "
        "that they have no place." in said
    )
    assert "mia.txt put right once never The 2 corners that both have are the same" in said


def left_nowhere(mapa, name, first, last, *kept):
    """A map with some scans of its walk put right to have no place, and only so many left."""
    source, *rows = lines(mapa)
    gone = [rows[first]["time"], rows[last]["time"]]
    source["replaced"] = {"times": 1, "sources": [], "dropped": [gone]}
    some = tmp_named(mapa, f"{name}.jsonl")
    rows = [row for nth, row in enumerate(rows) if nth in kept]
    some.write_text("".join(f"{one_line(row)}\n" for row in (source, *rows)), encoding="utf-8")
    return some


def test_how_many_of_the_scans_that_are_gone_have_no_place_is_told(walk):
    mine = walk("mia")
    some = left_nowhere(mine, "algunos", 4, 6, *range(4), *range(9, 33))
    said = told(mine, some)
    assert (
        "5 of its 33 scans are only in the map, from 17:00:30 to 17:00:50, and algunos.jsonl says "
        "that 3 of them have no place." in said
    )
    # It is said by the part of the walk that was put right, and not by one that was after that.
    two = tmp_named(mine, "dos.jsonl")
    two.write_bytes(mine.read_bytes())
    walk("ida", FIRST_HALF, into=two, instead=True)
    tail = "17:02:20 A y C @ -34.9, -56.1985\n17:02:50 A y D @ -34.9, -56.198\n"
    walk("cola", tail, into=two, instead=True)
    assert len(read_sources(two)) == 2
    assert (
        "5 of its 33 scans are only in the map, from 17:01:55 to 17:02:15, and dos.jsonl says that "
        "they have no place." in told(mine, two)
    )
    # A map can have that of the whole of a walk, which it calls as its source does.
    none = left_nowhere(mine, "nada", 0, 32)
    for maps, which, who in (
        ((none, mine), "mia.jsonl", "the map"),
        ((mine, none), "the map", "nada.jsonl"),
    ):
        assert told(*maps).endswith(
            "In both, and not the same: 3f9a2c1d, 2026-09-05 17:00:10 to 17:02:50 All of its 33 "
            f"scans are only in {which}, from 17:00:10 to 17:02:50, and {who} says that they have "
            "no place."
        )
    # And so can both of them, by what is not the same in the two.
    source, *_ = lines(none)
    source["replaced"]["times"] = 2
    again = tmp_named(mine, "nada tampoco.jsonl")
    again.write_text(f"{one_line(source)}\n", encoding="utf-8")
    assert told(none, again).endswith(
        "3f9a2c1d, nobody knows when Neither of the two has a place for any of its scans."
    )


def test_scans_that_only_one_has_are_told_in_as_many_parts_as_they_are(walk, tmp_path):
    mine, theirs = walk("mia"), tmp_path / "suya.jsonl"
    rows = mine.read_bytes().splitlines(keepends=True)
    theirs.write_bytes(b"".join([rows[0], *rows[3:9], *rows[12:20], *rows[21:]]))
    (one,) = diff_maps(mine, theirs).differ
    assert (one.only[0].scans, one.only[0].parts, one.only[0].nowhere) == (6, 3, 0)
    said = told(mine, theirs)
    assert "6 of its 33 scans are only in the map, from 17:00:10 to 17:01:45 in 3 parts." in said
    # All of it by the one notebook, of which there is nothing to say.
    assert said.endswith("in 3 parts.")
    theirs.write_bytes(b"".join([rows[0], *rows[3:20], *rows[21:]]))
    assert told(mine, theirs).endswith(
        "3 of its 33 scans are only in the map, from 17:00:10 to 17:01:45 in 2 parts."
    )


def test_what_was_heard_or_said_otherwise_in_one_place_is_told(walk, tmp_path):
    mine = walk("mia")
    rows = lines(mine)
    rows[3]["networks"][0]["signal_dbm"] = -45
    rows[4]["networks"].pop()
    rows[5]["nota"], rows[7]["swept"] = "llovía", None
    del rows[6]["cycle"]
    theirs = tmp_path / "suya.jsonl"
    theirs.write_text("".join(f"{one_line(row)}\n" for row in rows), encoding="utf-8")
    (one,) = diff_maps(mine, theirs).differ
    assert (one.heard, one.said, one.fields) == (2, 3, ("cycle", "nota", "swept"))
    said = told(mine, theirs)
    assert "2 of its 33 scans are in one place, and the two do not say the same of what was" in said
    assert (
        "3 are in one place and heard the same there, and the two do not say the same in what a "
        "map calls cycle, nota and swept." in said
    )


def test_what_a_walk_is_called_says_nothing_where_its_notebook_is_another(walk, tmp_path):
    # Each fingerprint says which block of the notebook it is on, and one more corner on the way
    # makes that another number for each that comes after it.
    mine = walk("mia")
    more = NOTEBOOK.replace("17:01:50", "17:01:00 Pasaje @ -34.900000, -56.199500\n17:01:50")
    theirs = walk("suya", more)
    legs = [{one.walk[-2:] for one in read_map(mapa)} for mapa in (mine, theirs)]
    assert legs == [{"#0", "#1"}, {"#0", "#1", "#2"}]
    (one,) = diff_maps(mine, theirs).differ
    assert (one.said, one.fields) == (0, ()) and "1 corner is only in suya.jsonl" in told(
        mine, theirs
    )
    # And when the walk began is when the first scan was that the notebook has a place for.
    half = walk("media", "".join(NOTEBOOK.splitlines(keepends=True)[1:]))
    assert not {one.outing for one in read_map(half)} & {one.outing for one in read_map(mine)}
    (one,) = diff_maps(mine, half).differ
    assert (one.far, one.said, one.fields, one.only[0].scans) == (0, 0, (), 20)
    # By the one notebook it is somebody who changed it.
    rows = lines(mine)
    for row in rows[1:]:
        row["walk"] += "0"
    by_hand = tmp_path / "a mano.jsonl"
    by_hand.write_text("".join(f"{one_line(row)}\n" for row in rows), encoding="utf-8")
    (one,) = diff_maps(mine, by_hand).differ
    assert (one.said, one.fields) == (33, ("walk",))


def test_a_map_from_before_it_said_where_its_walks_came_from_does_not_say(walk, together):
    mine = walk("mia")
    old = older(together(mine))
    (one,) = diff_maps(old, mine).differ
    assert (one.said, one.fields) == (33, ("cycle", "networks", "swept"))
    # That the one says how it was placed and the other does not is told by the table.
    assert [pair.fields for pair in one.placings] == [
        ("captures", "log.file", "log.sha256", "source", "swept")
    ]
    same = "the same in the two notebooks: where, when and by what name."
    for maps, that, rows in (
        ((old, mine), "mia.jsonl", "log not said paseo-0.jsonl notebook not said mia.txt"),
        ((mine, old), old.name, "log paseo-0.jsonl not said notebook mia.txt not said"),
    ):
        assert told(*maps).endswith(
            "All of its 33 scans are in one place and heard the same there, and the two do not "
            f"say the same in what a map calls cycle, networks and swept. the map {that} {rows} "
            f"The 3 corners that both have are {same}"
        )


def test_a_map_that_says_which_log_and_not_how_it_was_placed_is_told_so(walk, tmp_path):
    mine = walk("mia")
    source, *prints = lines(mine)
    source |= {"placed": None, "log": source["log"] | {"file": None}}
    theirs = tmp_path / "suya.jsonl"
    theirs.write_text("".join(f"{one_line(row)}\n" for row in (source, *prints)), encoding="utf-8")
    for maps, rows in (
        ((mine, theirs), "log paseo-0.jsonl no file, which is the same notebook mia.txt not said"),
        ((theirs, mine), "log no file paseo-0.jsonl, which is the same notebook not said mia.txt"),
    ):
        said = told(*maps)
        assert f"is in one place in the two. the map {maps[1].name} {rows} The 3" in said
    # Nor has one from before the log was read again its SHA-256.
    source["log"] = {"file": "paseo.jsonl", "sha256": None}
    theirs.write_text("".join(f"{one_line(row)}\n" for row in (source, *prints)), encoding="utf-8")
    assert " log paseo-0.jsonl paseo.jsonl notebook mia.txt not said " in told(mine, theirs)


# The scan of 17:01:15, and no other, half way down the first block.
ONE_OF_THEM = "17:01:13 A y B @ -34.900000, -56.200000\n17:01:17 A y C @ -34.900000, -56.199000\n"
STAY_WHERE_THE_CLOCK_HAS_THEM = (
    "--map-merge would have those scans where the map does: those were placed by the clock, and "
    "the others by the networks. With --replace it would have them where suya.jsonl does."
)
GO_ALONG_THE_STREETS = (
    "--map-merge would have those scans where suya.jsonl does: those were placed along the "
    "streets as they are drawn. To have them where the map does, it is the map that goes into "
    "suya.jsonl, with --replace."
)


@pytest.mark.parametrize(
    ("how", "row", "would"),
    [
        ({"by_movement": True}, "pace clock movement", STAY_WHERE_THE_CLOCK_HAS_THEM),
        ({"streets": BENT}, "streets none no file", GO_ALONG_THE_STREETS),
        ({"gps": STOPPED}, "GPS none gps.jsonl", "where suya.jsonl does: a GPS placed those."),
    ],
    ids=["pace", "streets", "gps"],
)
def test_how_each_was_placed_is_told_with_what_a_merge_makes_of_it(how, row, would, walk, tmp_path):
    if "gps" in how:
        how = {"gps": GpsTrack(gps(tmp_path, route(how["gps"])), True)}
    mine, theirs = walk("mia"), walk("suya", NOTEBOOK + "# otra\n", **how)
    said = told(mine, theirs)
    assert f" {row} " in said and would in said and " notebook mia.txt suya.txt " in said
    # Of a walk that a GPS placed the corners say nothing.
    assert ("The 3 corners that both have are the same" in said) is ("gps" not in how)


def test_that_the_map_was_put_right_and_the_other_was_not_is_why_it_stays(walk, together):
    was, late = walk("suya"), walk("tarde", RIGHT.replace("17:01:20", "17:01:40"))
    mine = together(was)
    walk("bien", RIGHT, into=mine, instead=True)
    stay = "--map-merge would have those scans where the map does: those were put"
    for theirs, why in (
        (was, "in the place of the ones of suya.jsonl."),
        (late, "right once, and the ones of tarde.jsonl never."),
    ):
        assert told(mine, theirs).endswith(
            f"{stay} {why} With --replace it would have them where {theirs.name} does."
        )


def test_a_walk_that_is_in_two_parts_by_two_notebooks_is_told_by_each(walk, together):
    mine = together(walk("ida", FIRST_HALF))
    merge_maps(mine, [walk("vuelta", SECOND_HALF)])
    theirs = walk("suya", RIGHT)
    (one,) = diff_maps(mine, theirs).differ
    assert [pair.scans for pair in one.placings] == [21, 12]
    # Neither half says anything of the corner that is past its end.
    assert [pair.corners.only for pair in one.placings] == [((), ())] * 2
    said = told(mine, theirs)
    assert "The map has 21 of its scans by ida.txt, and suya.jsonl by suya.txt: the map" in said
    assert "The map has 12 of its scans by vuelta.txt, and suya.jsonl by suya.txt: the map" in said
    # Of one that does not say what they were placed by it is said that nobody knows.
    said = told(mine, older(together(theirs)))
    assert "of its scans by ida.txt, and junto-2.jsonl by nobody knows what: the map" in said
    # It goes by the name that says when it began, whichever half is the better one.
    for name, text in (("vuelta bien", SECOND_HALF), ("ida bien", FIRST_HALF)):
        both = together(mine)
        walk(name, text + "# bien\n", into=both, instead=True)
        for maps in ((both, theirs), (both, walk(f"martes {name}", outing=OTHERS[0], day=1))):
            found = diff_maps(*maps)
            (one,) = found.differ or found.only[0].walks
            assert one.outing == f"{at(10).isoformat()}/{NAME}"
    # And of a part that is the same in both there is nothing to say.
    late = together(mine)
    walk("otra vuelta", SECOND_HALF.replace("17:02:50", "17:02:40"), into=late, instead=True)
    (one,) = diff_maps(mine, late).differ
    assert [pair.ours.placed.notebook.file for pair in one.placings] == ["vuelta.txt"]


@pytest.mark.parametrize("part", [FIRST_HALF, ONE_OF_THEM], ids=["half of it", "one scan"])
def test_a_merge_with_some_of_each_is_told_as_the_two(part, walk, together, tmp_path):
    # One part of theirs was put right, and the other was placed by the networks.
    mine = walk("mia", RIGHT)
    theirs = together(walk("ida", part))
    walk("ida bien", part + "# bien\n", into=theirs, instead=True)
    merge_maps(theirs, [walk("vuelta", SECOND_HALF, by_movement=True)])
    (one,) = diff_maps(mine, theirs).differ
    after = together(mine)
    (merged,) = merge_maps(after, [theirs])[0].walks
    assert one.merged == merged
    said = told(mine, theirs)
    assert 0 < merged.as_it_came < merged.elsewhere
    assert (merged.as_it_came == 1) is (part == ONE_OF_THEM)
    assert (
        f"--map-merge would have {merged.as_it_came} of those scans where {theirs.name} does and "
        f"the rest where the map does. With --replace all of them would be where {theirs.name} "
        "has them." in said
    )


def test_whatever_the_two_do_not_say_alike_of_where_a_walk_came_from_is_told(walk, tmp_path):
    # Each scan is where it is in the other, and the walk is not the same for some reason.
    mine, theirs = walk("mia"), tmp_path / "suya.jsonl"

    def said(**fields):
        rows = lines(mine)
        placed = rows[0]["placed"]
        rows[0] |= {field: value for field, value in fields.items() if field not in placed}
        placed |= {field: value for field, value in fields.items() if field in placed}
        theirs.write_text("".join(f"{one_line(row)}\n" for row in rows), encoding="utf-8")
        head, _, tail = told(mine, theirs).partition("Each of its 33 scans is in one place in the")
        assert head.endswith("2026-09-05 17:00:10 to 17:02:50 ")
        return tail

    (source, *_) = lines(mine)
    now = source["placed"]["enodia_version"]
    assert said(enodia_version="0.14.0") == f" two. the map suya.jsonl Enodia {now} 0.14.0"
    notebook = {**source["placed"]["notebook"], "file": "otro nombre.txt"}
    assert said(notebook=notebook) == (
        " two. the map suya.jsonl notebook mia.txt otro nombre.txt, which is the same"
    )
    assert said(enodia_version=None) == f" two. the map suya.jsonl Enodia {now} not said"
    assert said(git_commit="f" * 40, captures=[], otra=1) == (
        " two. The two do not say the same of where it came from in what a map calls captures, "
        "otra and placed.git_commit."
    )
    # And with what only the first of them has.
    said(otra=1)
    assert told(theirs, mine).endswith("where it came from in what a map calls otra.")


def test_maps_with_other_names_for_each_access_point_are_said_to_be(tmp_path):
    mine = heard_as(tmp_path / "mia.jsonl", ADDRESSES)
    theirs = heard_as(tmp_path / "suya.jsonl", NAMES, "key-000000000002", outing=OTHERS[1])
    assert diff_maps(mine, theirs).names is not None
    said = told(mine, theirs)
    assert (
        "The access points of the map go by addresses, and those of suya.jsonl by names given by "
        "--export-public, so no scan of the one could be found by the other." in said
    )
    assert (
        "It went down 1 stretch, all of which suya.jsonl has, and heard 2 access points on those, "
        "none of which it has there." in said
    )


def test_what_another_program_left_in_one_of_them_is_told(walk, tmp_path):
    mine, theirs = walk("mia"), tmp_path / "suya.jsonl"
    theirs.write_bytes(mine.read_bytes() + b'{"nota": 1}\n{"nota": 2}\n')
    found = diff_maps(mine, theirs)
    assert (found.same, found.others, found.alike) == (False, (0, 2), 1)
    assert "1 walk is the same in both. 2 lines of some other program are only in suya" in told(
        mine, theirs
    )
    assert "1 line of some other program is only in the map." in told(
        appended(tmp_path / "nota.jsonl", mine, b'{"nota": 1}\n'), mine
    )


def appended(path, mapa, more):
    path.write_bytes(mapa.read_bytes() + more)
    return path


def test_neither_map_is_touched_and_no_lock_is_left_beside_them(walk, tmp_path):
    mine, theirs = walk("mia"), walk("suya", RIGHT)
    before = [(one.read_bytes(), one.stat().st_mtime_ns) for one in (mine, theirs)]
    for one in (mine, theirs):
        one.chmod(0o444)
    there = sorted(tmp_path.iterdir())
    diff_maps(mine, theirs)
    assert [(one.read_bytes(), one.stat().st_mtime_ns) for one in (mine, theirs)] == before
    assert sorted(tmp_path.iterdir()) == there


def scans_by_themselves(mapa):
    """Where each scan of a map that has each once is, by its walk, when it was and what it heard,
    which is another way to tell them than the one under test. One that does not say when it was
    is told by where it is as well."""
    sources = read_sources(mapa)
    found = {}
    for one in read_map(mapa):
        walk, heard = (
            walk_of(one.outing, sources.get(one.source)),
            sorted(n.key for n in one.networks),
        )
        place = one.place.kept
        found.setdefault((walk, one.time, *heard, None if one.time else place), []).append(place)
    return found


def has_them(some):
    """Whether some places have coordinates, which are those of one scan."""
    return any(one.coordinates for one in some)


def whereabouts(here, there):
    """Whether one scan is not in one place in two maps, with nothing said of its coordinates
    where only one of the two has those."""
    if has_them(here) != has_them(there):
        here, there = (
            [replace(one, lat=None, lon=None, length_m=None) for one in some]
            for some in (here, there)
        )
    return here != there


@pytest.mark.parametrize("seed", range(16))
def test_whatever_two_maps_have_each_scan_is_told_once_and_the_same_both_ways(
    seed, together, tmp_path
):
    folder = tmp_path / "mapas"
    folder.mkdir()
    several, maps = AtRandom(seed, folder), []
    for _ in range(6):
        maps.append(several.a_map(maps[-3:]))
    clean = {one: together(one) for one in maps}  # as `--map-merge` writes each
    for mine, theirs in zip(maps, maps[1:] + maps[:1], strict=True):
        found, back = diff_maps(mine, theirs), diff_maps(theirs, mine)
        assert found.same is (clean[mine].read_bytes() == clean[theirs].read_bytes())
        # The one way and the other.
        assert (found.walks, found.fingerprints, found.only, found.others) == (
            back.walks[::-1],
            back.fingerprints[::-1],
            back.only[::-1],
            back.others[::-1],
        )
        assert found.alike == back.alike
        for one, other in zip(
            *(sorted(each.differ, key=lambda one: one.outing) for each in (found, back)),
            strict=True,
        ):
            assert (
                one.scans,
                one.far,
                one.apart_m,
                one.renamed,
                one.near,
                one.heard,
                one.said,
            ) == (
                other.scans,
                other.far,
                other.apart_m,
                other.renamed,
                other.near,
                other.heard,
                other.said,
            )
            assert one.only == other.only[::-1] and one.fields == other.fields
            assert one.located == other.located[::-1]
        # How many there are of each kind, counted out of what `--map-merge` made of each map.
        ours, others = (scans_by_themselves(clean[one]) for one in (mine, theirs))
        both = ours.keys() & others.keys()
        alone = [Counter(key[0] for key in some.keys() - both) for some in (ours, others)]
        elsewhere = Counter(key[0] for key in both if whereabouts(ours[key], others[key]))
        located = [
            Counter(key[0] for key in both if has_them(one[key]) and not has_them(other[key]))
            for one, other in ((ours, others), (others, ours))
        ]
        for one in found.differ:
            walk = outing_token(one.outing)
            if walk:
                assert [each.scans for each in one.only] == [some[walk] for some in alone]
                assert one.far + one.renamed + one.near == elsewhere[walk]
                assert one.located == (located[0][walk], located[1][walk])
        # And what it says of a merge is what a merge makes of the two.
        after = together(mine)
        merged = {one.outing: one for one in merge_maps(after, [theirs])[0].walks if one.known}
        for one in found.differ:
            if one.merged is not None:
                assert merged[one.merged.outing] == one.merged


# --- the command ----------------------------------------------------------------


def test_the_command_says_what_the_two_do_not_have_alike(walk, together, tmp_path, capsys):
    mapa, tuesday = walk("mia"), walk("martes", outing=OTHERS[0], day=1)
    merge_maps(mapa, [tuesday, walk("jueves", outing=OTHERS[1], day=3)])
    theirs = together(walk("suya", RIGHT), tuesday)
    assert (
        said_by(capsys, "--map", mapa, "--map-diff", theirs)
        == f"""\
{theirs} next to the map, {mapa}:
  1 walk is the same in both, 1 is in both and not the same and 1 is only in the map.

Only in the map:
  00000000, 2026-09-08 17:00:10 to 17:02:50, 33 fingerprints
  It went down 2 stretches, all of which junto-1.jsonl has, and heard 31 access points on
  those, all of which it has there.

In both, and not the same:
  3f9a2c1d, 2026-09-05 17:00:10 to 17:02:50
    31 of its 33 scans are in two places, 18 m apart at the median and 30 m at the most.
                the map  junto-1.jsonl
      notebook  mia.txt  suya.txt
    1 of the 3 corners that both have was noted at two times:
      the map   junto-1.jsonl  which is      corner
      17:01:50  17:01:20       30 s earlier  A y C
    Nothing tells which of the two is right.
    --map-merge has nothing to choose by, and would have those scans where the map does,
    which is the same for anybody who has the two. With --replace it would have them where
    junto-1.jsonl does.
"""
    )
    # Whether they are the same or not is an answer, and no error.
    assert "one file to the last byte" in said_by(capsys, "--map", mapa, "--map-diff", mapa)


@pytest.mark.parametrize(
    ("command", "said"),
    [
        (("--map-diff", "a.jsonl", "--map-merge", "b.jsonl"), "--map-merge"),
        (("--map-diff", "a.jsonl", "--map-split", "b.jsonl", "--on", "A"), "--map-diff"),
        (("--map-diff", "a.jsonl", "--from", "Ana"), "--from: only meaningful together with"),
        (("--map-diff", "a.jsonl", "--outing", "3f9a"), "--outing: only meaningful together with"),
        (("--map-diff", "a.jsonl", "--replace"), "--replace: only meaningful together with"),
        (("--map-diff", "a.jsonl", "b.jsonl"), "unrecognized arguments: b.jsonl"),
    ],
)
def test_what_the_command_does_not_go_with(command, said, capsys):
    with pytest.raises(SystemExit) as ended:
        cli.main(list(command))
    assert ended.value.code == 2 and said in capsys.readouterr().err


def test_what_is_no_map_is_not_set_against_one(walk, tmp_path, capsys):
    mapa, log, note = walk("libreta"), tmp_path / "paseo-0.jsonl", tmp_path / "libreta.txt"
    later = tmp_path / "despues.jsonl"
    later.write_text(mapa.read_text("utf-8").replace('"schema": 2', '"schema": 3'), "utf-8")
    for odd, said in (
        (log, f"{log}: that is a log."),
        (note, f"{note}: there is no map in it"),
        (later, f"{later}: a later Enodia made it"),
        (tmp_path / "ninguno.jsonl", "No such file or directory"),
        (tmp_path, "Is a directory"),
    ):
        err = said_by(capsys, "--map", mapa, "--map-diff", odd, status=1)
        assert err.startswith("error: ") and said in err
        if odd.name != "ninguno.jsonl":
            err = said_by(capsys, "--map", odd, "--map-diff", mapa, status=1)
            assert err.startswith("error: ") and said in err
    err = said_by(capsys, "--map", tmp_path / "ninguno.jsonl", "--map-diff", mapa, status=1)
    assert "ninguno.jsonl: no such map." in err
