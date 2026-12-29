"""What a map has by more than one name: corners that two notebooks call otherwise, and walks
that two laptops recorded."""

import random
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from math import cos, dist, inf, isclose, radians

import pytest

from enodia import same
from enodia.fingerprint import (
    BLOCK_M,
    Fingerprint,
    InView,
    LiveRun,
    Lookups,
    Place,
    as_of,
    canonical,
    check_map,
    doubled_walks,
    fingerprint_from_json,
    fingerprint_to_json,
    format_map_check,
    jumps,
    locate_scan,
    looks_at,
    map_summary,
    read_map,
    without_walk,
    write_map,
)
from enodia.netlog import LogRecord, SeenNetwork
from enodia.reconcile import corner_streets, folded, is_stop, named
from enodia.same import (
    LEAST_AT_ONCE,
    METRES_A_DEGREE,
    Corners,
    as_one,
    heard_by_both,
    in_the_words_of,
    notebook_of,
)
from enodia.sources import FileRead, Source
from enodia.streets import distance_metres

BASE = -34.9, -56.2
NOON = datetime(2026, 9, 5, 12, tzinfo=timezone(timedelta(hours=-3)))
EVERY_S, WALKED_MS = 4, 1.25  # a scan each five metres
OLD_BAND, NEW_BAND = 2437, 5180


def where(east, north, base=BASE):
    """A point of the ground, given in metres from a corner of the town."""
    lat = base[0] + north / METRES_A_DEGREE
    return lat, base[1] + east / (METRES_A_DEGREE * cos(radians(base[0])))


def in_view(east, north, base=BASE, reach=60.0, on=(OLD_BAND, NEW_BAND), fainter=0):
    """What is heard there: a router every twenty metres each way, every other one at 5 GHz, and
    each fainter by half a decibel a metre."""
    found = []
    for column in range(int((east - reach) // 20), int((east + reach) // 20) + 2):
        for row in range(int((north - reach) // 20), int((north + reach) // 20) + 2):
            away = dist((east, north), (column * 20, row * 20))
            frequency = (OLD_BAND, NEW_BAND)[(column + row) % 2]
            if away <= reach and frequency in on:
                name = f"red {base[0]} {column} {row}"
                level = int(-40 - away / 2) - fainter
                found.append(SeenNetwork(name, None, "psk", frequency, level, None))
    return tuple(found)


def walk(corners, outing="2026-09-05T12:00:00-03:00/aaaa", began=NOON, source="", **how):
    """The fingerprints of somebody going from corner to corner, as a map has them.

    :param corners: what the notebook calls each, and where it is, in metres.
    """
    base, places = how.pop("base", BASE), how.pop("placed", True)
    every, at_a_time = how.pop("every", EVERY_S), how.pop("speed", WALKED_MS)
    on = how.get("on", (OLD_BAND, NEW_BAND))
    prints, seconds = [], 0.0
    for leg, ((first, here), (second, there)) in enumerate(pairwise(corners)):
        long = dist(here, there)
        took = long / at_a_time or 12.0
        while seconds < took:
            share = seconds / took
            east, north = (here[i] + share * (there[i] - here[i]) for i in (0, 1))
            name, other, fraction = canonical(first, second, share)
            lat, lon = where(east, north, base) if places else (None, None)
            prints.append(
                Fingerprint(
                    Place(name, other, fraction, lat, lon, long or None),
                    in_view(east, north, base, **how),
                    outing,
                    f"{outing}#{leg}",
                    began,
                    source,
                    len(prints) + 1,
                    frozenset(on),
                )
            )
            began += timedelta(seconds=every)
            seconds += every
        seconds -= took
    return prints


# One street of the town, and a corner of the next one.
A, B, C, D = (0, 0), (100, 0), (200, 0), (200, 100)
MINE = [("Rubio y Alfa", A), ("Rubio y Bravo", B), ("Rubio y Charlie", C), ("Delta y Charlie", D)]
THEIRS = [("Alfa y Rubio", A), ("Bravo y Rubio", B), ("Charlie y Rubio", C), ("Charlie y Delta", D)]
OTHER = "2026-09-07T12:00:00-03:00/bbbb"
LATER = NOON + timedelta(days=2)
THIRD = "2026-09-09T12:00:00-03:00/cccc"


def keys(prints):
    return {one.place.key for one in prints}


def names_in(prints):
    return {name for one in prints for name in one.place.stretch}


def told(prints):
    """What a map says, whatever order it says it in."""
    return sorted(
        (one.as_written.outing, str(one.time), one.cycle, one.outing, one.walk, one.place)
        for one in prints
    )


# --- corners ---------------------------------------------------------------------


def test_a_corner_written_the_other_way_round_is_the_one_corner():
    mine, theirs = walk(MINE), walk(THEIRS, OTHER, LATER)
    assert len(keys([*mine, *theirs])) == 6
    read = as_one([*mine, *theirs])
    assert len(keys(read)) == 3
    # By the names of the older of the two, and each is on the ground that it was on.
    assert names_in(read) == {name for name, _ in MINE}
    for one, was in zip(read, [*mine, *theirs], strict=True):
        assert one.as_written == was and one.networks == was.networks and one.walk == was.walk
        assert (one.place.lat, one.place.lon) == (was.place.lat, was.place.lon)
    # What the one had at a point of the street is where the other had it.
    for one in read:
        east = (one.place.lon - BASE[1]) * METRES_A_DEGREE * cos(radians(BASE[0]))
        if one.place.key == ("rubio y alfa", "rubio y bravo"):
            assert isclose(one.place.fraction * 100, east, abs_tol=0.5)


def test_a_map_that_calls_everything_alike_is_left_as_it_is():
    mine = walk(MINE)
    again = walk(MINE, OTHER, LATER)
    read = as_one([*mine, *again])
    assert all(one is was for one, was in zip(read, [*mine, *again], strict=True))
    # And reading what was read already says the same of it.
    both = as_one([*mine, *walk(THEIRS, OTHER, LATER)])
    assert as_one(both) == both
    assert [one.written for one in as_one(both)] == [one.written for one in both]


def test_two_spellings_of_one_name_are_one_name():
    # A block goes by its names whatever case they are in, and is not put in other words for it.
    mine = walk(MINE)
    theirs = walk([(name.upper(), at) for name, at in MINE], OTHER, LATER)
    read = as_one([*mine, *theirs])
    assert all(one.written is None for one in read) and len(keys(read)) == 3


def test_what_a_map_says_is_the_same_in_any_order():
    # Of one that has all there is in this file: two notebooks for a walk, laptops that went
    # along, people that met, two of them out at once in two towns, corners some metres apart
    # and hundreds, and one that its notebook writes in two ways.
    night, first = LATER + timedelta(hours=9), "2026-09-05T12:0{}:20-03:00/3f9a2b10"
    twice = [*THEIRS[:3], (THEIRS[1][0].upper(), B), THEIRS[0]]
    drift = [[("Zelmar", (0, 900 + 130 * n)), ("Yí", (90, 900 + 130 * n))] for n in range(4)]
    prints = [
        *walk(LONGER[3:], first.format(4), NOON + timedelta(seconds=240)),
        *walk(LONGER[:4], first.format(0)),
        *walk(LONGER, **LAPTOP, on=(OLD_BAND,)),
        *met_on_the_way(),
        *walk(twice, OTHER, LATER),
        *walk(MINE, "noche/1", night, every=9, speed=0.2),
        *walk(THEIRS, "noche/2", night + timedelta(minutes=5), **ANOTHER_TOWN),
        *(one for n, corners in enumerate(drift) for one in days(corners, 9 - n)),
        *walk(
            [("Kiosco", (0, 12)), ("Rubio y Bravo", (100, 21))],
            "dia-20/20",
            LATER + timedelta(days=20),
        ),
        *walk(MINE, "sin/lugar", LATER + timedelta(days=30), placed=False),
        *days([("ZAPALLO", (0, 3000)), ("Este", (90, 3000)), ("Zapallo", (0, 3000))], 40),
        *days([("El zapallo", (0, 3000)), ("El norte", (0, 3090))], 41),
    ]
    once = told(as_one(prints))
    assert len({one.outing for one in as_one(prints)}) == 13
    for seed in range(8):
        shuffled = random.Random(seed).sample(prints, len(prints))
        assert told(as_one(shuffled)) == once


def test_a_corner_that_two_notebooks_have_some_metres_apart_is_one():
    for off, blocks in ((5.0, 2), (15.0, 2), (24.0, 2), (26.0, 4)):
        moved = [(name, (east, north - off)) for name, (east, north) in THEIRS[:3]]
        assert len(keys(as_one([*walk(MINE[:3]), *walk(moved, OTHER, LATER)]))) == blocks
    # Which is halfway between them, by as many as have it: thirty metres apart these two are of
    # one name, and the shop is eight metres from the one and twenty three from the middle.
    corner = [
        [("Rubio y Alfa", (0, 0)), ("Este 1", (100, 0))],
        [("Rubio y Alfa", (0, 30)), ("Este 2", (100, 30))],
        [("El almacén", (0, 38)), ("Este 3", (100, 68))],
    ]
    prints = [one for day, corners in enumerate(corner) for one in days(corners, day)]
    assert keys(as_one(prints)) == {(f"este {n}", "rubio y alfa") for n in (1, 2, 3)}
    found = {one.name: one.where for one in Corners(prints[:40]).noted()}
    assert distance_metres(*found["Rubio y Alfa"], *where(0, 15)) < 0.5
    found = {one.name: one.where for one in Corners(prints).noted()}
    assert distance_metres(*found["Rubio y Alfa"], *where(0, 68 / 3)) < 0.5


def test_two_corners_that_one_notebook_has_are_two_however_near():
    # Where a street goes on a bit further along the one it crosses there are two corners, and
    # whoever noted both knew them for two. Another who noted one of them has the nearer one.
    mine = [
        ("Rubio y Alfa", A),
        ("Rubio y Bravo", B),
        ("Bravo y Rubio (sur)", (100, -20)),
        ("Bravo y Sosa", (100, -100)),
    ]
    for south, other in ((14, ("bravo y rubio (sur)", "rubio y alfa")), (6, None)):
        theirs = [("Rubio y Alfa", A), ("Esquina del almacén", (100, -south))]
        read = as_one([*walk(mine), *walk(theirs, OTHER, LATER)])
        assert keys(read) == keys(walk(mine)) | ({other} if other else set())
    # Nor are they one for there being a third between them, which is one with the nearer.
    row = [("Alfa", (0, 0)), ("Charlie", (36, 0))]
    between = walk([("Bravo", (17, 0)), ("Lejos", (17, 90))], OTHER, LATER)
    assert keys(as_one([*walk(row), *between])) == {("alfa", "charlie"), ("alfa", "lejos")}
    # And whoever says nothing of where they are has two as well, by having a block between.
    two = [
        *walk([("Alfa", A), ("Este", B)]),
        *walk([("Bravo", (0, -9)), ("Oeste", (-90, 0))], OTHER),
    ]
    assert keys(as_one(two)) == {("alfa", "este"), ("alfa", "oeste")}
    silent = walk([("Alfa", A), ("Bravo", (0, -9))], THIRD, LATER, placed=False)
    assert keys(as_one([*two, *silent])) == keys([*two, *silent])


def test_a_notebook_that_has_one_corner_by_two_names_has_it_once():
    # Written one way going and the other coming back, at the one crossing, as `--geocode` has it.
    back = [("Charlie y Rubio", C), ("Bravo y Rubio", B), ("Rubio y Alfa", A)]
    read = as_one(walk([*MINE[:3], *back[1:]]))
    assert keys(read) == {("bravo y rubio", "rubio y alfa"), ("bravo y rubio", "rubio y charlie")}


def days(corners, *when, **how):
    """The same walk again on each of some days, counted from the first of all."""
    return [
        one
        for day in when
        for one in walk(corners, f"dia-{day}/{day:04}", NOON + timedelta(days=day), **how)
    ]


def test_a_map_goes_on_calling_its_corners_what_it_did():
    # However many walks go into it that call them otherwise. By how many call it so, one more
    # walk could have the whole of a map told in other words than the day before.
    mine, theirs = walk(MINE), days(THEIRS, 1, 2, 3)
    assert names_in(as_one([*theirs, *mine])) == {name for name, _ in MINE}
    # Written as the first of those that call it so did, too.
    capitals = [(name.upper(), at) for name, at in MINE]
    assert names_in(as_one([*theirs, *days(capitals, 4, 5), *mine])) == {
        name for name, _ in [*MINE, *capitals]
    }
    assert names_in(as_one([*theirs, *days(capitals, 4, 5), *mine])[: len(theirs)]) == {
        name for name, _ in MINE
    }
    # And where the one of another town is, which goes after its name, is where the first to have
    # it had it. By the middle of all of them one walk more put it on the other side of a round
    # number.
    edge = {"base": (-33.50497, -58.2)}
    town = [*mine, *days(MINE, 1, **edge)]
    south = [(name, (east, north - 9)) for name, (east, north) in MINE]
    before = names_in(as_one(town))
    assert "Rubio y Alfa @ -33.50, -58.20" in before
    assert names_in(as_one([*town, *days(south, 2, **edge)])) == before
    # One that says nothing of when it was goes after those that do.
    timeless = [replace(one, time=None) for one in walk(THEIRS, "antes/1")]
    assert names_in(as_one([*timeless, *mine])) == {name for name, _ in MINE}
    assert names_in(as_one(timeless)) == {name for name, _ in THEIRS}
    # Older ones of whoever gave them have a say where there are no others, and only there.
    given = [
        *walk([*THEIRS, ("Delta y Eco", (300, 100))], "dado/1", NOON - timedelta(days=9), "de1"),
        *walk(THEIRS, "dado/2", NOON - timedelta(days=8), "de2"),
    ]
    sources = {name: Source(name, "", FileRead(), given_by=("Ana",)) for name in ("de1", "de2")}
    prints = [*given, *mine]
    others = {name for name, _ in THEIRS} | {"Delta y Eco"}
    assert names_in(as_one(prints)) == others
    assert names_in(as_one(prints, sources)) == {name for name, _ in MINE} | {"Delta y Eco"}
    assert names_in(as_one(given, sources)) == others


def streets_of(prints):
    """The street of each block that some fingerprints are on, or "" where its names have none
    in common."""
    return {one.place.key: named(*one.place.stretch)[0] for one in prints}


def test_a_block_is_down_a_street_by_the_names_of_its_two_ends():
    # Each corner by itself went by the name that the most had for it, and where some had been
    # as far as one and not to the next, a block of Rubio was from a corner of the avenue to one
    # of the street, and down neither.
    rubio = [(f"Rubio y {n}", (100 * n, 0)) for n in range(8)]
    avenue = [(f"{n} y Avenida Rubio", (100 * n, 0)) for n in range(8)]
    mine, theirs = days(rubio[:5], 0), days(avenue[3:], 1, 2)
    assert streets_of(as_one(mine)).keys() == keys(mine)
    read = as_one([*mine, *theirs])
    # All of what there was is as it was, and one block has to be from the one to the other.
    assert set(streets_of(as_one(read[: len(mine)])).values()) == {"Rubio"}
    streets = streets_of(read)
    assert len(streets) == 7
    assert [street for _, street in sorted(streets.items())].count("") == 1
    assert {key for key, street in streets.items() if not street} == {
        ("5 y avenida rubio", "rubio y 4")
    }
    # Whoever was first at a corner of it, on another street, does not have the say for that.
    across = walk([("4 y Calle Sosa", (400, 100)), avenue[4]], "antes/1", NOON - timedelta(days=1))
    read = as_one([*across, *mine])
    assert names_in(read) == {name for name, _ in rubio[:5]} | {"4 y Calle Sosa"}
    assert set(streets_of(read).values()) == {"Rubio", "4"}
    # Nor does a name that is of no street, where another has it by its two, and nor do two in a
    # row, of which the first is down a street once the other is.
    square = [("La fuente", (0, 0)), ("La plaza", (100, 0)), rubio[2]]
    first, later = days(square, 0), days(rubio[:3], 1)
    assert set(streets_of(as_one(first)).values()) == {""}
    assert set(streets_of(as_one([*first, *later])).values()) == {"Rubio"}
    # But not by those of a walk that somebody gave, which have no say in what one's own is.
    given = [replace(one, source="de") for one in later]
    sources = {"de": Source("de", "", FileRead(), given_by=("Ana",))}
    assert names_in(as_one([*first, *given], sources)) == {name for name, _ in square}
    # Two corners of one name are no street that goes from the one to the other.
    kiosks = [
        *days([("Alfa", (0, 0)), ("Kiosco", (300, 0))], 1),
        *days([("Kiosco", (0, 0)), ("Zelmar", (0, 90))], 2),
        *days([("Kiosco", (300, 0)), ("Yí", (400, 0))], 0),
    ]
    assert names_in(as_one(kiosks)) == {"Alfa", "Kiosco", "Zelmar", "Yí"}


ANOTHER_TOWN = {"base": (-33.5, -58.2)}


def test_two_towns_with_a_corner_of_one_name_have_two():
    here, there = walk(MINE), days(MINE, 2, 4, **ANOTHER_TOWN)
    read = as_one([*there, *here])
    assert len(keys(read)) == 6
    # The one that was noted first goes by its name, and the other has where it is after it.
    assert keys(one for one in read if one.outing == here[0].outing) == keys(here)
    others = {one.place.stretch for one in read if one.outing != here[0].outing}
    assert others == {
        ("Rubio y Alfa @ -33.50, -58.20", "Rubio y Bravo @ -33.50, -58.20"),
        ("Rubio y Bravo @ -33.50, -58.20", "Rubio y Charlie @ -33.50, -58.20"),
        ("Delta y Charlie @ -33.50, -58.20", "Rubio y Charlie @ -33.50, -58.20"),
    }
    # Which is no part of the name of either of its streets.
    assert set(streets_of(read).values()) == {"Rubio", "Charlie"}
    assert named(*min(others)) == ("Charlie", "Delta @ -33.50, -58.20", "Rubio @ -33.50, -58.20")
    assert corner_streets("Alfa y Rubio @ -33.50, -58.20") == ("Alfa", "Rubio")
    mixed = named("Alfa y Rubio @ -33.50, -58.20", "Bravo y Rubio")
    assert mixed == ("Rubio", "Alfa @ -33.50, -58.20", "Bravo")
    # Whichever of the two is the one to the north.
    read = as_one([*days(MINE, 2), *walk(MINE, **ANOTHER_TOWN)])
    assert keys(one for one in read if one.outing.startswith("2026")) == keys(here)


def test_a_corner_is_told_to_be_written_both_ways_round_only_where_nobody_knows_where_it_is():
    def told(*notebooks):
        known = as_one([one for prints in notebooks for one in prints])
        report = format_map_check(known, *[check_map(known)] * 6)
        assert report.startswith("Map: ")
        return report.partition("written both ways round")[2]

    # Where they are says that they are one, or that they are of two towns.
    assert not told(days(MINE, 0), days(THEIRS, 1))
    assert not told(days(MINE, 0), days(MINE, 1, **ANOTHER_TOWN))
    assert not told(days(MINE, 0), days(THEIRS, 1, **ANOTHER_TOWN))
    # Of a notebook that says nothing of that there is only what it calls them, and there is as
    # little to go by in one made to share.
    silent = days(THEIRS, 1, placed=False)
    for others in (
        [days(MINE, 0)],
        [days(MINE, 0), days(MINE, 2, **ANOTHER_TOWN)],
        [days(MINE, 0, placed=False)],
    ):
        said = told(*others, silent)
        assert '"Alfa y Rubio" and "Rubio y Alfa"\n' in said and "@" not in said
    nought = {"base": (0.0, 0.0)}
    assert told(days(MINE, 0, **nought), days(THEIRS, 1, **nought))


def test_two_corners_of_one_name_never_go_by_one():
    # Three of one name, each far enough from the last, which to a kilometre are in one place.
    # Whatever case the last of them is in, since a corner goes by its name in any.
    called = (("Zelmar", 0), ("Zelmar", 250), ("ZELMAR", 500))
    near = [[("Rubio y Alfa", (0, north)), (name, (60, north))] for name, north in called]
    read = as_one([one for day, corners in enumerate(near) for one in days(corners, day)])
    assert len(keys(read)) == 3
    assert {name for name in names_in(read) if "zelmar" in folded(name)} == {
        "Zelmar",
        "Zelmar @ -34.90, -56.20",
        "ZELMAR @ -34.896, -56.199",
    }
    every = {f"zelmar @ -34.{9:0<{digits}}, -56.{2:0<{digits}}" for digits in range(2, 7)}
    assert same._told_apart("Zelmar", (-34.9, -56.2), every) == "Zelmar @ -34.900000, -56.200000"
    # Nor where a notebook has as the name of one what the map would have put after another.
    called = (("Zelmar", 0), ("Zelmar", 250), ("Zelmar @ -34.90, -56.20", 500))
    near = [[("Rubio y Alfa", (0, north)), (name, (60, north))] for name, north in called]
    read = as_one([one for day, corners in enumerate(near) for one in days(corners, day)])
    assert len(keys(read)) == 3
    assert {name for name in names_in(read) if "Zelmar" in name} == {
        "Zelmar",
        "Zelmar @ -34.898, -56.199",
        "Zelmar @ -34.90, -56.20",
    }


def test_a_notebook_that_goes_to_two_towns_has_a_corner_of_one_name_in_each():
    # One outing that takes a bus between the two, four kilometres on.
    far = [(name, (east + 4000, north)) for name, (east, north) in MINE]
    both = walk([*MINE, *far])
    read = as_one(both)
    assert len(keys(read)) == 2 * len(MINE) - 1
    assert len(keys(read[:60])) == len(keys(read[-60:])) == 3
    assert not keys(read[:60]) & keys(read[-60:])
    other = walk([(name, at) for (name, _), (_, at) in zip(THEIRS, far, strict=True)], OTHER, LATER)
    assert len(keys(as_one([*both, *other]))) == 2 * len(MINE) - 1
    assert keys(as_one([*both, *other])[-60:]) == keys(as_one([*both, *other])[-120:-60])
    # As it has where it only scanned once on each block, which says where none of them is.
    once = as_one([*both[:60], *one_a_block(both[60:])])
    assert len(keys(once[:60])) == len(keys(once[-3:])) == 3
    assert not keys(once[:60]) & keys(once[-3:])
    # Of two that it has some way from one another it means the one that is where it has it, and
    # not the one that somebody else has nearest to there.
    four = [
        *walk([("Kiosco", (0, 0)), ("Alfa", (90, 0)), ("Bravo", (90, 340)), ("Kiosco", (0, 340))]),
        *days([("Kiosco", (0, -190)), ("Sur", (90, -190))], 3),
        *days([("Kiosco", (0, 150)), ("Norte", (90, 150))], 4),
    ]
    kiosks = [one.place.stretch for one in as_one(four)]
    assert kiosks[0][1] == kiosks[-21][0] != kiosks[-1][0]
    # And by a single scan half way down a block of it, which says where neither of its ends is.
    middle = next(at for at, one in enumerate(both) if one.walk.endswith("#5"))
    few = [one for one in both if not one.walk.endswith("#5")]
    few.insert(middle, both[middle + 10])
    assert as_one(few)[middle].place.key == read[middle + 10].place.key


def one_a_block(prints, share=0.5):
    """A walk that scanned once on each block, about that much of the way down it."""
    blocks = {}
    for one in prints:
        blocks.setdefault(one.walk, []).append(one)
    return [min(some, key=lambda one: abs(one.place.fraction - share)) for some in blocks.values()]


def test_a_block_with_one_scan_is_of_the_town_that_it_was_in():
    # It says where neither of its corners is, and by their names alone it went to whichever town
    # somebody had mapped with more care.
    here, there = days(MINE, 1), days(MINE, 2, **ANOTHER_TOWN)
    for few in (one_a_block(here), one_a_block(there, 0.1), one_a_block(there, 0.9)):
        for others in (here, there, one_a_block(here), one_a_block(there)):
            read = as_one([*others, *on_day(few, 3)])
            alike = few[0].place.lat == pytest.approx(others[0].place.lat, abs=0.1)
            assert len(keys(read)) == (3 if alike else 6)
            assert keys(read[-len(few) :]) == keys(others) or not alike
    # The one that was noted first goes by its name, however little is known of where it is.
    read = as_one([*there, *on_day(one_a_block(here), 0)])
    assert keys(read[-3:]) == keys(here)
    assert all("@ -33.50, -58.20" in name for name in names_in(read[: len(there)]))
    # And with one that was in each of the two, each block goes to its own.
    both = [*here, *there, *on_day(one_a_block(here), 3), *on_day(one_a_block(there), 4)]
    read = as_one(both)
    assert keys(read[-6:-3]) == keys(read[: len(here)]) and len(keys(read)) == 6
    assert keys(read[-3:]) == keys(read[len(here) : -6])


def on_day(prints, day):
    """A walk as another one, on another day."""
    outing = f"otro-{day}/{day:04}"
    return [
        replace(
            one,
            outing=outing,
            walk=f"{outing}#{one.walk.rpartition('#')[2]}",
            time=one.time.replace(day=NOON.day + day),
        )
        for one in prints
    ]


def test_a_corner_is_no_further_than_the_block_is_long_from_a_scan_on_it():
    # A road of nine hundred metres with a scan at one end of it, and the corner of the other end
    # by somebody who came by the next street.
    (road,) = one_a_block(walk([("Rubio y Alfa", A), ("Ruta", (900, 0))]), 0.1)
    corner = walk([("Ruta", (900, 40)), ("Zeta", (900, 140))], OTHER, LATER)
    assert names_in(as_one([road, *corner])) == {"Rubio y Alfa", "Ruta", "Zeta"}
    # One called so that is further on than it goes is another.
    further = walk([("Ruta", (1300, 0)), ("Zeta", (1400, 0))], OTHER, LATER)
    apart = names_in(as_one([road, *further]))
    assert apart == {"Rubio y Alfa", "Ruta", "Zeta", "Ruta @ -34.90, -56.19"}
    # Of two that it can be it is the nearest, and it makes no one corner of those.
    for north in (-90, 90):
        nearer = days([("Ruta", (500, north)), ("Yí", (500, 200))], 20)
        read = as_one([road, *corner, *nearer])
        names = [read[at].place.stretch for at in (0, 1, -1)]
        assert names[0][1] == names[2][0] != names[1][0]
    # And two of these are of one where it can be that of the two, as where each is at the far end
    # of its own road from there.
    for length, blocks in ((900, {"Ruta"}), (600, {"Ruta", "Ruta @ -34.90, -56.18"})):
        (back,) = one_a_block(walk([("Ruta", (900, 0)), ("Zeta", (1800, 0))], OTHER, LATER), 0.9)
        back = replace(back, place=replace(back.place, length_m=float(length)))
        assert {
            one.place.stretch[at] for one, at in zip(as_one([road, back]), (1, 0), strict=True)
        } == blocks
    # And neither of them where nobody says how far it goes. The nearest, however far that was,
    # was in another town, four hundred kilometres away.
    unsaid = replace(road, place=replace(road.place, length_m=None))
    read = as_one([unsaid, *corner, *nearer])
    assert read[0].place.stretch[1] not in names_in(read[1:])


def test_corners_with_no_coordinates_go_by_their_names():
    unplaced = walk(MINE, OTHER, LATER, placed=False)
    assert keys(as_one([*walk(MINE), *unplaced])) == keys(walk(MINE))
    assert len(keys(as_one([*walk(THEIRS), *unplaced]))) == 6
    # Of two towns it is of the one that the most notebooks have been to.
    read = as_one([*walk(MINE), *days(MINE, 2, 3, **ANOTHER_TOWN), *unplaced])
    assert keys(one for one in read if one.outing == OTHER) == keys(
        one for one in read if one.outing.startswith("dia-")
    )
    assert all("@" in name for one in read if one.outing == OTHER for name in one.place.stretch)
    # And of one's own before that of any number of people who gave theirs.
    given = days(MINE, 2, 3, source="de", **ANOTHER_TOWN)
    sources = {"de": Source("de", "", FileRead(), given_by=("Ana",))}
    given = [replace(one, source=one.outing) for one in given]
    sources = {one.source: Source(one.source, "", FileRead(), given_by=("Ana",)) for one in given}
    read = as_one([*walk(MINE), *given, *unplaced], sources)
    assert keys(one for one in read if one.outing == OTHER) == keys(walk(MINE))


def without(prints, *names):
    """A walk by a notebook that has no coordinates for some of its corners, and so none for a
    scan on any block that ends at one of them."""
    return [
        replace(one, place=replace(one.place, lat=None, lon=None, length_m=None))
        if not set(names).isdisjoint(one.place.stretch)
        else one
        for one in prints
    ]


def test_a_corner_with_no_coordinates_is_of_the_town_that_the_rest_of_its_notebook_is_of():
    # As one is that `--geocode` did not find. By its name alone it was of the town with the most
    # notebooks, and its blocks went from this one to that.
    mine, there = days(MINE, 1, 2, 3), days(MINE, 4, **ANOTHER_TOWN)
    for lost in (["Rubio y Bravo"], ["Rubio y Alfa"], ["Rubio y Charlie", "Delta y Charlie"]):
        read = as_one([*mine, *there, *without(days(MINE, 5, **ANOTHER_TOWN), *lost)])
        assert keys(read[-len(there) :]) == keys(read[len(mine) : -len(there)])
        read = as_one([*mine, *there, *without(days(THEIRS, 5), *lost)])
        assert not keys(read[-len(there) :]) & keys(read[len(mine) : -len(there)])
    # Of any part of it, for whoever took a bus: this one is by the stop that they got off at, and
    # not the one half way there.
    trip = [("Rubio y Alfa", A), ("Sosa y Alfa", (4000, 0)), ("Kiosco", (4100, 0))]
    stop = days([("Kiosco", (4100, 0)), ("Norte", (4100, 90))], 1)
    half = days([("Kiosco", (2000, 0)), ("Sur", (2000, -90))], 2, 3)
    read = as_one([*stop, *half, *without(days(trip, 4), "Kiosco")])
    assert read[-1].place.stretch[0] == read[0].place.stretch[0] != read[len(stop)].place.stretch[0]
    # What it has the place of goes before what it only has a name for, though there is more of
    # that and all of it in the other town.
    sosa = [("Sosa y Bravo", B), ("Sosa y Charlie", C)]
    corners = [("Norte", (0, 200)), ("Sur", (0, 100)), ("Rubio y Alfa", A), *sosa]
    some = without(days(corners, 5, **ANOTHER_TOWN), "Rubio y Alfa", *dict(sosa))
    read = as_one([*days([MINE[0], *sosa], 1, 2), *days(MINE[:2], 4, **ANOTHER_TOWN), *some])
    assert "Rubio y Alfa" not in names_in(read[-len(some) :])
    # Wherever that is, where this town has none called so.
    few = [("Rubio y Alfa", A), ("Rubio y Zelmar", B)]
    read = as_one([*mine, *without(days(few, 4, **ANOTHER_TOWN), "Rubio y Alfa")])
    assert keys(read[-1:]) == {("rubio y alfa", "rubio y zelmar")}


def test_a_notebook_with_no_coordinates_is_of_one_town():
    # Somebody else's, as they sent it. Each of its names by itself went to the town with more
    # walks by it, and one walk was in two towns.
    east = [("Rubio y Zelmar", (300, 0)), ("Rubio y Yí", (400, 0))]
    here, there = days(MINE, 1, 2, 3), days([*MINE[:3], *east], 9, **ANOTHER_TOWN)
    theirs = days([*MINE[:3], *east], 12, placed=False)
    read = as_one([*here, *there, *theirs])
    assert keys(read[-len(theirs) :]) == keys(read[len(here) : -len(theirs)])
    # It is the one that has the most of what there is in one alone, and not the one with a corner
    # of those the nearest to one of these: Sosa is ten metres from this Tacuarembó.
    both = [("Rubio y Alfa", A), ("Tacuarembó y Bravo", (100, 10))]
    here = days([("Sosa y Bravo", B), *both], 1, 2, 3)
    there = days([*both, *east], 9, **ANOTHER_TOWN)
    theirs = days([("Sosa y Bravo", (100, 90)), *both, *east], 12, placed=False)
    read = as_one([*here, *there, *theirs])
    assert keys(read[len(here) : -len(theirs)]) < keys(read[-len(theirs) :])
    # And where both have all of them it is the one with the most walks by any, for all of them.
    here = [*days(MINE[:2], 1, 2), *days(east, 3, 4, 5, 6, 7)]
    there = [*days(MINE[:2], 8, 9, 10, **ANOTHER_TOWN), *days(east, 11, **ANOTHER_TOWN)]
    theirs = days([*MINE[:2], *east], 12, placed=False)
    read = as_one([*here, *there, *theirs])
    assert names_in(read[-len(theirs) :]) == names_in(read[: len(here)])


def test_corners_with_made_up_coordinates_go_by_their_names():
    # Without --keep-places a walk made to share has its first crossing at nought and nought, and
    # two of them at that are no nearer to one another than any two streets are.
    shared = walk(MINE, base=(0.0, 0.0))
    another = walk([(f"Z{name}", at) for name, at in MINE], OTHER, LATER, base=(0.0, 0.0))
    assert len(keys(as_one([*shared, *another]))) == 6
    assert as_one(shared) == shared and keys(as_one([*shared, *walk(MINE)])) == keys(shared)


def test_a_block_of_three_is_three_to_whoever_did_not_note_every_corner():
    along = [(f"Rubio y {n}", (100 * n, 0)) for n in range(5)]
    theirs = walk([along[0], along[3], along[4]], OTHER, LATER)
    read = as_one([*walk(along), *theirs])
    own = [one for one in read if one.outing == OTHER]
    assert [one.place.key for one in own[10::20]] == [
        tuple(sorted(folded(name) for name in (along[n][0], along[n + 1][0]))) for n in range(4)
    ]
    assert keys(read) == keys(walk(along))
    # Each where it was, by the block it is on, and each block with its length.
    for one, was in zip(own, theirs, strict=True):
        assert (one.place.lat, one.place.lon) == (was.place.lat, was.place.lon)
        assert isclose(one.place.length_m, 100.0, abs_tol=0.5)
        assert 0.0 <= one.place.fraction <= 1.0
        east = (one.place.lon - BASE[1]) * METRES_A_DEGREE * cos(radians(BASE[0]))
        begins = min(at[0] for name, at in along if folded(name) in one.place.key)
        assert isclose(one.place.fraction * 100, east - begins, abs_tol=0.5)
    # A pass is one time down one block, and what was a pass down three is one of each. One that
    # says no name of its own has none in any of them.
    assert [one.walk for one in own[10::20]] == [f"{OTHER}#0/{n}" for n in (1, 2, 3)] + [
        f"{OTHER}#1"
    ]
    unnamed = as_one([*walk(along), *(replace(one, outing="", walk="") for one in theirs)])
    assert {one.walk for one in unnamed if not one.outing} == {""} and keys(unnamed) == keys(read)
    # Whoever noted none but its ends has one block still.
    assert keys(as_one(theirs)) == keys(theirs)
    # However near one another two of them are, or the piece between has no other walk on it.
    near = walk([along[0], along[1], ("Rubio y 1 bis", (120, 0)), along[3]])
    assert keys(as_one([*near, *theirs])) == keys(near) | {("rubio y 3", "rubio y 4")}
    # Somebody that went from the one before it is enough, as it is with the one after, or from
    # one of those that it passes to another.
    for some, passed in ((along[:2], [1]), (along[2:4], [2]), (along[1:3], [1, 2])):
        row = [along[n] for n in (0, *passed, 3, 4)]
        assert keys(as_one([*theirs, *walk(some)])) == keys(walk(row))
    # In the order that they are passed in, to the south as well.
    south = [(f"Sosa y {n}", (0, -100 * n)) for n in range(4)]
    read = as_one([*walk(south), *walk([south[0], south[3]], OTHER, LATER)])
    assert keys(read) == keys(walk(south))


def test_a_corner_that_is_not_on_the_block_is_no_part_of_it():
    # Sixteen metres to a side of it, or on it and with nobody who went along it from there.
    off = walk([("Alfa", (100, 16)), ("Bravo", (100, 100))], OTHER, LATER)
    ends = walk([("Alfa", (100, 0)), ("Bravo", (100, 100))], OTHER, LATER)
    mine = walk([("Rubio y 0", (0, 0)), ("Rubio y 2", (200, 0))])
    for other in (off, ends):
        assert keys(as_one([*mine, *other])) == keys([*mine, *other])
    # With one who went on from there to the next, that street has a corner there, if it is on it
    # and not so near to either end of it that it can be of any street that begins there. A metre
    # to the east is as much as one to the north.
    for far, off, on_it in (
        (100, 0, True),
        (100, 14, True),
        (100, 16, False),
        (100, -14, True),
        (100, -16, False),
        (27, 0, True),
        (23, 0, False),
        (173, 0, True),
        (177, 0, False),
    ):
        for turned in (False, True):
            ends = [
                (name, at[::-1] if turned else at)
                for name, at in (("R y 0", (0, 0)), ("Alfa", (far, off)), ("R y 2", (200, 0)))
            ]
            read = as_one([*walk(ends[::2]), *walk(ends, OTHER, LATER)])
            assert keys(read) == {("alfa", "r y 0"), ("alfa", "r y 2")} | (
                set() if on_it else {("r y 0", "r y 2")}
            )


def test_a_stop_is_at_the_corner_that_it_is_at():
    # And of a stop there is no way along it, so any share of it is all the way.
    stop = [("Rubio y Alfa", A), ("Rubio y Alfa", A), ("Rubio y Bravo", B)]
    later = walk(stop, OTHER, LATER)[:3]
    mine = [replace(one, place=replace(one.place, fraction=0.4)) for one in later]
    assert all(is_stop(*one.place.stretch) for one in mine)
    read = as_one([*mine, *walk(THEIRS)])
    assert {one.place.stretch for one in read[:3]} == {("Alfa y Rubio", "Alfa y Rubio")}
    assert is_stop(*read[0].place.stretch) and read[0].place.lat == mine[0].place.lat


def placed_at(fraction, east, north, names=("Alfa", "Bravo")):
    return Place(*names, fraction, *where(east, north), 100.0)


def off_by(end, east, north):
    """How far from a point of the ground, in metres, a block says that one of its ends is."""
    return distance_metres(*end[1], *where(east, north))


def test_where_a_corner_is_comes_from_the_scans_nearest_to_it():
    scans = [placed_at(0.2, 20, 0), placed_at(0.7, 70, 0), placed_at(0.5, 50, 0)]
    start, end = same._ends_of(scans)
    assert off_by(start, 0, 0) < 0.01 and off_by(end, 100, 0) < 0.01
    # The less it is carried, in how far apart the two that it goes by are, the surer it is.
    assert isclose(start[0], 0.2 / 0.3) and isclose(end[0], 0.3 / 0.5)
    # One that was drawn as it bends, forty metres to the north and then on to the east.
    bends = [placed_at(0.1, 0, 10), placed_at(0.4, 0, 40), placed_at(0.9, 50, 40)]
    start, end = same._ends_of(bends)
    assert off_by(start, 0, 0) < 0.01 and off_by(end, 60, 40) < 0.01
    # Of the scans that are at an end that one is right there, however they go on.
    start, end = same._ends_of([placed_at(0.0, 3, 0), placed_at(1.0, 77, 0)])
    assert (start[0], end[0]) == (0.0, 0.0) and off_by(start, 3, 0) < 0.01
    # One scan alone, or all of them where somebody stood, says of an end that it is no further
    # from there than that much of the block is long.
    for scans in ([placed_at(0.3, 30, 0)], [placed_at(0.3, 30, 0)] * 3):
        start, end = same._ends_of(scans)
        assert start.far == end.far == inf and off_by(start, 30, 0) == off_by(end, 30, 0) == 0
        assert (start.within, end.within) == (pytest.approx(30), pytest.approx(70))
    # Where the mark is that it is at. And a block that nobody says the length of is taken for one
    # of a hundred metres, as it is for everything else.
    start, end = same._ends_of([replace(placed_at(1.0, 700, 0), length_m=None)])
    assert (start.within, end.within) == (BLOCK_M, 0.0) and off_by(end, 700, 0) == 0
    # And none of them where the map does not say where they are.
    assert same._ends_of([Place("Alfa", "Bravo", 0.5)]) == (None, None)


def test_a_road_that_bends_puts_no_corner_in_two_places():
    # A kilometre and a half of road that goes round, with three scans near its first corner
    # alone, points to where its other corner is not, five times as far on as they reach. Another
    # block that ends there says where it is.
    road = [
        replace(one, place=placed_at(share, 0, 1500 * share, ("Alfa", "Ruta")))
        for one, share in zip(
            walk([("Alfa", A), ("Ruta", (0, 900))]), (0.0, 0.1, 0.15), strict=False
        )
    ]
    block = walk([("Ruta", (800, 0)), ("Delta", (900, 0))], began=NOON + timedelta(hours=1))
    prints = [*road, *(replace(one, walk=f"{one.outing}#7") for one in block)]
    assert keys(as_one(prints)) == keys(prints) == {("alfa", "ruta"), ("delta", "ruta")}


STREETS, CROSSED = ("Rubio", "Solari", "Puig"), ("Alfa", "Bravo", "Charlie", "Delta")


def somebody(any_of, day):
    """A walk in one of three towns that call their streets the same, as whoever made it noted it.

    They write the corners in a way of their own, have each some metres from where it is, and do
    not note every one that they go straight on at. Some scan every five metres, some once a
    block, some say nothing of where they were, and some do not have the place of one corner.

    :return: Its fingerprints, and which corner of which town each of its names is.
    """
    town = any_of.choice((BASE, BASE, (-34.86, -56.16), ANOTHER_TOWN["base"]))
    ways = {name: any_of.choice((name, name, f"Avenida {name}", name.upper())) for name in STREETS}
    order, corners, really = any_of.choice((1, -1)), {}, {}
    for row, street in enumerate(STREETS):
        for column, crossed in enumerate(CROSSED):
            name = " y ".join((ways[street], crossed)[::order])
            east, north = 100 * column + any_of.uniform(-8, 8), 80 * row + any_of.uniform(-8, 8)
            corners[row, column] = name, (east, north)
            really[folded(name)] = town, street, crossed
    at = [any_of.randrange(3), any_of.randrange(4)]
    noted = [corners[tuple(at)]]
    for turn in range(any_of.randint(2, 6)):
        side, was = turn % 2, at[turn % 2]
        at[side] = any_of.choice([to for to in range((3, 4)[side]) if to != was])
        for by in range(was, at[side], 1 if was < at[side] else -1)[1:]:
            passed = (by, at[1]) if side == 0 else (at[0], by)
            noted += [corners[passed]] if any_of.random() < 0.6 else []
        noted.append(corners[tuple(at)])
    placed, every = any_of.random() < 0.85, any_of.choice((4, 20, 60, 90))
    how = {"base": town, "every": every, "placed": placed, "reach": 25.0}
    prints = walk(noted, f"dia-{day}/{day:04}", NOON + timedelta(days=day), **how)
    lost = [any_of.choice(noted)[0]] if any_of.random() < 0.3 else []
    return without(prints, *lost), really


@pytest.mark.parametrize("seed", range(10))
def test_whatever_the_notebooks_are_a_corner_is_one_and_a_scan_is_where_it_was(seed):
    # Where a block with one scan went by its names alone, and one with no coordinates did, 542 of
    # the first 1,440 maps made like this had a corner of one town for that of another.
    any_of = random.Random(seed)
    for _ in range(12):
        prints, really, unsaid = [], {}, {}
        for day in range(any_of.randint(2, 6)):
            some, corners = somebody(any_of, day)
            prints += some
            placed = {name for one in some if one.place.coordinates for name in one.place.key}
            for name, corner in corners.items():
                (really if name in placed else unsaid)[some[0].outing, name] = corner
        read = as_one(prints)
        found = {
            one: {(who, folded(name)) for who, name in named.items()}
            for one, named in Corners(prints).noted().items()
        }
        assert told(as_one(any_of.sample(prints, len(prints)))) == told(read) == told(as_one(read))
        assert [one.as_written for one in read] == prints
        assert max(Counter(folded(one.name) for one in found).values()) == 1
        # No two of the ground are one of the map, and none is two that the map has the place of.
        which = {
            one: {really[each] for each in names if each in really} for one, names in found.items()
        }
        assert all(len(corners) <= 1 for corners in which.values())
        sure = [corner for one, corners in which.items() if one.where for corner in corners]
        assert len(sure) == len(set(sure))
        # One that its notebook has nowhere is of the town of the rest of it, if that has it: of
        # what it has the place of, or where it has that of none, of what is in one town alone.
        placed, every = {}, set().union(*found.values())
        for (_, name), corner in really.items():
            placed.setdefault(name, set()).add(corner)
        for one, names in found.items():
            for who, name in names & unsaid.keys():
                its_own = {name for other, name in every if other == who}
                sure = [{really[who, name]} for name in its_own if (who, name) in really]
                alone = [placed[name] for name in its_own if len(placed.get(name, ())) == 1]
                towns = {town for corners in sure or alone for town, *_ in corners}
                if towns == {unsaid[who, name][0]} and unsaid[who, name] in placed.get(name, ()):
                    assert which[one] == {unsaid[who, name]}
        # And where a scan is on its block is where it was.
        ends = {folded(one.name): one.where for one in found}
        for place in (one.place for one in read):
            start, end = (ends[folded(name)] for name in place.stretch)
            if start and end and place.coordinates:
                here = [a + place.fraction * (b - a) for a, b in zip(start, end, strict=True)]
                assert distance_metres(*here, *place.coordinates) < 25


# --- walks -----------------------------------------------------------------------

ALONG = [("Rubio y Alfa", A), ("Rubio y Bravo", B), ("Rubio y Charlie", C)]
SECOND = "2026-09-05T12:00:02-03:00/zzzz"
LAPTOP = {"outing": SECOND, "began": NOON + timedelta(seconds=2)}
LONGER = [(f"Rubio y {n}", (100 * n, 0)) for n in range(6)]


def test_a_walk_that_two_laptops_recorded_is_one_walk():
    both = as_one([*walk(ALONG), *walk(ALONG, **LAPTOP)])
    assert {one.outing for one in both} == {walk(ALONG)[0].outing}
    assert {one.walk for one in both} == {f"{both[0].outing}#0", f"{both[0].outing}#1"}
    assert {one.as_written.outing for one in both} == {both[0].outing, SECOND}
    summary = map_summary(both)
    assert (summary.walks, len(summary.outings)) == (2, 1)
    # Whatever cards they have, and whatever each notebook calls the corners.
    other_names = [(name, at) for (name, _), (_, at) in zip(THEIRS, ALONG, strict=False)]
    for card in ({"fainter": 12}, {"on": (OLD_BAND,)}, {"reach": 35.0}, {"every": 11}):
        both = as_one([*walk(ALONG), *walk(other_names, **LAPTOP, **card)])
        assert len({one.outing for one in both}) == 1
        assert {one.walk for one in both} == {f"{both[0].outing}#0", f"{both[0].outing}#1"}
        # And as many when that is read again, with each corner by the notebook that called it so.
        assert told(as_one(both)) == told(both)
    # A block of three scans is one of each as well, which of two that only met is too few to say.
    short = [*ALONG, ("Rubio (el portón)", (215, 0)), ("Rubio y Delta", (315, 0))]
    both = as_one([*walk(short), *walk(short, **LAPTOP)])
    assert len({one.walk for one in both}) == 4


def test_a_walk_goes_by_the_first_of_its_names():
    # Whichever of its logs was begun first, as an outing that one of them has by two.
    names = ("c/1", "b/2", "a/3")
    logs = [walk(ALONG, name, NOON + timedelta(seconds=n)) for n, name in enumerate(names)]
    both = as_one([one for log in logs for one in log])
    assert {one.outing for one in both} == {"a/3"} and {one.walk for one in both} == {
        "a/3#0",
        "a/3#1",
    }


def test_a_walk_that_a_laptop_recorded_part_of_is_one_walk():
    # Turned on a block later, and out of battery two before the end. In any order: here with
    # a walk of another day between the two of them.
    whole = walk(LONGER)
    part = [
        replace(one, outing=SECOND, walk=one.walk.replace(one.outing, SECOND))
        for one in whole[30:60]
    ]
    both = as_one([*whole, *walk(LONGER, OTHER, LATER), *part])
    assert len({one.outing for one in both}) == 2 and len({one.walk for one in both}) == 10


def test_two_that_were_together_for_less_than_half_of_either_walk_are_two_walks():
    # All of the time that both of them were out, and that was a third of each: somebody who
    # comes to the last block of a walk and goes on from there.
    mine = walk(LONGER[:4])
    theirs = walk(LONGER[2:], SECOND, NOON + timedelta(seconds=160))
    both = as_one([*mine, *theirs])
    assert len({one.outing for one in both}) == 2 and len({one.walk for one in both}) == 5
    # With a log of theirs that nobody has placed, what goes out of the map is that last block.
    rest, itself = without_walk([*mine, *walk(LONGER, OTHER, LATER)], records_of(theirs))
    assert itself == () and len(rest) == 40 + 100
    # And none of it where the log was over before they were half way down it.
    for scans, left in ((38, 100), (45, 80)):
        rest, itself = without_walk(walk(LONGER), records_of(met_on_the_way()[:scans]))
        assert itself == () and len(rest) == left
    # Four scans are too few to say so, of however short a block.
    corner = [*LONGER[:3], ("Rubio y 2 bis", (220, 0))]
    few = walk(corner[2:], SECOND, NOON + timedelta(seconds=160))
    assert len(few) == 4 and len({one.walk for one in walk(corner)[-4:]}) == 1
    assert len(without_walk(walk(corner), records_of(few))[0]) == len(walk(corner))


def test_a_card_that_scans_less_often_is_beside_another_all_the_same():
    # Each of its scans is set against the nearest of the ones of the other, whichever of the
    # two it is, and one that is not within ten seconds of any says nothing.
    dense, sparse = walk(LONGER), walk(LONGER, **{**LAPTOP, "every": 9})
    for one, other in ((dense, sparse), (sparse, dense)):
        both = as_one([*one, *other])
        assert len({one.outing for one in both}) == 1 and len({one.walk for one in both}) == 5
        assert without_walk(one, records_of(other)) == ([], (one[0].outing,))
    # Who meets whom has nothing to do with which of the two cards is the one that scans more.
    met = met_on_the_way()
    for every in (2, 9):
        rest, itself = without_walk(met, records_of(walk(LONGER, every=every)))
        assert itself == () and {one.walk for one in rest} == {f"{MET}#{n}" for n in (0, 2, 3, 4)}
    # It takes as many of the one that scans less as it does of any, however many the other has.
    for every, other in ((20, 2), (2, 20)):
        both = as_one([*walk(LONGER, every=every), *met_on_the_way(every=other)])
        assert len({one.walk for one in both}) == 10
    # Ten metres apart all along, and never at the same time.
    slow = {"every": 40, "speed": 0.5}
    apart = [*walk(LONGER, **slow), *walk(LONGER, SECOND, NOON + timedelta(seconds=20), **slow)]
    assert len({one.outing for one in as_one(apart)}) == 2


def test_two_that_were_out_at_once_and_not_together_are_two_walks():
    # On another street, and down the same one the other way or a minute behind.
    for other in (
        walk([("Sosa y Alfa", (0, 300)), ("Sosa y Bravo", (100, 300))], **LAPTOP),
        walk(ALONG[::-1], **LAPTOP),
        walk(ALONG, SECOND, NOON + timedelta(seconds=60)),
        walk(ALONG, SECOND, NOON + timedelta(days=1)),
    ):
        both = as_one([*walk(ALONG), *other])
        assert len({one.outing for one in both}) == 2 and all(one.written is None for one in both)
    # On the two sides of an avenue they have more than half in common, and a block apart not.
    for north, outings in ((30, 1), (75, 2)):
        beside = [(f"Avenida {name}", (east, north)) for name, (east, _) in ALONG]
        both = as_one([*walk(ALONG), *walk(beside, **LAPTOP)])
        assert len({one.outing for one in both}) == outings


MET = "2026-09-05T11:58:00-03:00/mmmm"


def met_on_the_way(seconds=0, every=EVERY_S):
    """Somebody else, who comes to the first corner of `LONGER` with whoever goes down that, and
    goes with them as far as the next one and up the street that crosses there."""
    corners = [
        ("Zelmar y 0", (0, 150)),
        LONGER[0],
        LONGER[1],
        ("Sosa y 1", (100, 100)),
        ("Zelmar y 1", (100, 200)),
        ("Zelmar y 2", (100, 300)),
    ]
    return walk(corners, MET, NOON - timedelta(seconds=120 + seconds), every=every)


def test_what_two_people_walk_together_is_one_time_down_that_street():
    mine, theirs = walk(LONGER), met_on_the_way()
    both = as_one([*mine, *theirs])
    assert len({one.outing for one in both}) == 2  # they are two walks all the same
    block = ("rubio y 0", "rubio y 1")
    first = {one.walk for one in both if one.place.key == block}
    assert len(first) == 1 and len({one.walk for one in both}) == 9
    # And a block that they went down one a minute after the other they went down twice.
    apart = as_one([*mine, *met_on_the_way(seconds=60)])
    assert len({one.walk for one in apart}) == 10
    # Of a block that one of them has in two, by a corner that is near its end, it is one with
    # the longer. The other is no more than a part of it that goes by its own name.
    near = walk([*LONGER[:2], ("El portón", (115, 0)), *LONGER[2:]])
    longer = walk([LONGER[0], ("Rubio (reja)", (114, 0)), *LONGER[2:]], **LAPTOP)
    passes = {one.as_written.walk: one.walk for one in as_one([*near, *longer])}
    assert passes[f"{SECOND}#0"] == passes[f"{near[0].outing}#0"] == f"{near[0].outing}#0"
    assert passes[f"{near[0].outing}#1"] == f"{near[0].outing}#1"
    # So the check of a map takes that block out with either of them, and no more than that.
    lookups = Lookups(both)
    for own, other in ((mine, theirs), (theirs, mine)):
        rest = lookups.rest(own[0].outing.partition("/")[2], by_outing=True)
        assert not first & {one.walk for one in rest} and len({one.walk for one in rest}) == 4
        together = sum(one.place.key == block for one in other)
        assert len(rest) == len(other) - together and together


def test_a_few_scans_at_once_are_not_enough_to_be_together():
    few = walk(ALONG, **LAPTOP)[: LEAST_AT_ONCE - 1]
    assert all(one.written is None for one in as_one([*walk(ALONG), *few]))
    # And two that heard nothing are not to be found together, whatever they did not hear.
    silent = [replace(one, networks=()) for one in walk(ALONG, **LAPTOP)]
    assert all(one.written is None for one in as_one([*walk(ALONG), *silent]))


def test_logs_that_do_not_say_whose_they_are_are_left_apart():
    unnamed = [replace(one, outing="", walk="") for one in walk(ALONG, **LAPTOP)]
    both = as_one([*walk(ALONG), *unnamed])
    assert all(one.written is None for one in both)
    # As are the ones that do not say when, and the passes of one that has no name for them.
    timeless = [replace(one, time=None) for one in walk(ALONG, **LAPTOP)]
    half = [*timeless[:20], *walk(ALONG, **LAPTOP)[20:]]
    assert all(one.written is None for one in as_one([*walk(ALONG), *timeless]))
    assert len({one.outing for one in as_one([*walk(ALONG), *half])}) == 1
    passless = [replace(one, walk="") for one in walk(ALONG, **LAPTOP)]
    both = as_one([*walk(ALONG), *passless])
    assert len({one.outing for one in both}) == 1 and "" in {one.walk for one in both}
    assert len({one.walk for one in both}) == 3
    # None of those is held out with whatever log it is set against, and nothing is with one
    # that says nothing.
    known = [*unnamed, *timeless, *walk(ALONG, OTHER, LATER)]
    for log in (walk(ALONG), []):
        assert without_walk(known, records_of(log)) == (known, ())


def heard(*networks, swept=None):
    """A scan of nowhere that heard some networks, each by its name and its frequency."""
    found = tuple(SeenNetwork(name, None, "psk", on, -50, None) for name, on in networks)
    return Fingerprint(Place("", "", 0.0), found, swept=swept)


def test_two_scans_are_as_alike_as_what_the_poorer_of_the_two_has_in_the_other():
    old, new = frozenset({OLD_BAND}), frozenset({OLD_BAND, NEW_BAND})
    ours = [("a", OLD_BAND), ("b", OLD_BAND), ("c", OLD_BAND), ("d", OLD_BAND)]
    fives = [("e", NEW_BAND), ("f", NEW_BAND), ("g", NEW_BAND)]
    assert heard_by_both(heard(*ours), heard(*ours[:2])) == 1.0
    assert heard_by_both(heard(*ours), heard(*ours[2:], *fives)) == 2 / 4
    # What the other never listened for is no more there than it is not, whichever that is.
    both = heard(*ours[:1], *fives, swept=new), heard(*ours, swept=old)
    assert heard_by_both(*both) == heard_by_both(*both[::-1]) == 1.0
    assert heard_by_both(heard(*fives, swept=new), heard(*ours, swept=old)) is None
    # One that both have is in both, on whatever channel it was for each.
    steered = heard(("a", NEW_BAND), swept=new), heard(("a", OLD_BAND), swept=old)
    assert heard_by_both(*steered) == heard_by_both(*steered[::-1]) == 1.0


def test_three_laptops_on_one_walk_are_one_walk_whatever_the_order():
    prints = [
        one
        for n, on in enumerate(((OLD_BAND,), (OLD_BAND, NEW_BAND), (NEW_BAND,)))
        for one in walk(ALONG, f"laptop-{n}/{n}", NOON + timedelta(seconds=n), on=on)
    ]
    # The first and the last heard nothing that the other could, and are of one walk by the second.
    assert heard_by_both(prints[0], prints[-1]) is None
    assert len({one.outing for one in as_one(prints)}) == 1
    once = told(as_one(prints))
    for seed in range(4):
        random.Random(seed).shuffle(prints)
        assert told(as_one(prints)) == once


def test_a_walk_by_two_notebooks_is_one_outing():
    # The second half of it by a notebook of its own is called after its own first scan.
    first, then = (f"2026-09-05T12:0{minute}:00-03:00/3f9a2b10" for minute in (0, 1))
    halves = [*walk(ALONG[:2], first), *walk(ALONG[1:], then, NOON + timedelta(minutes=1))]
    read = as_one(halves)
    assert {one.outing for one in read} == {first}
    assert {one.as_written.outing for one in read} == {first, then}


# --- what reads a map ------------------------------------------------------------


def test_a_map_is_read_as_one_and_written_as_each_said_it(tmp_path):
    mapa, again = tmp_path / "mapa.jsonl", tmp_path / "otra.jsonl"
    prints = [*walk(MINE), *walk(THEIRS, OTHER, LATER)]
    write_map(mapa, prints)
    read = read_map(mapa)
    assert len(keys(read)) == 3 and [one.as_written.place for one in read] == [
        one.place.kept for one in prints
    ]
    write_map(again, read)
    assert again.read_bytes() == mapa.read_bytes()
    # Whose each walk is, a map says as well, and somebody else's older one does not name mine.
    given = Source("de-ana", "", FileRead(), given_by=("Ana",))
    older = walk(THEIRS, "antes/1", NOON - timedelta(days=9), source=given.name)
    write_map(tmp_path / "dada.jsonl", [*older, *walk(MINE)], sources=[given])
    assert names_in(read_map(tmp_path / "dada.jsonl")) == {name for name, _ in MINE}
    other_words = next(one for one in read if one.written is not None)
    assert fingerprint_from_json(fingerprint_to_json(other_words)) == replace(
        other_words.written, place=other_words.written.place.kept
    )


def test_two_recordings_of_one_pass_are_one_look_and_it_is_that_of_the_better():
    # A card that hears less is less like a scan of another than the first of the two is, and the
    # pass is as like it as its better one. Put together, it would have been half as like it.
    mine, other_card = walk(ALONG), walk(ALONG, **LAPTOP, fainter=8, reach=30.0)
    elsewhere = walk(ALONG, OTHER, LATER)
    both = as_one([*mine, *other_card, *elsewhere])
    scan = [*in_view(50, 0)]
    looks = looks_at(both, scan, floor=0.0, by_rarity=False)
    assert len(looks) == len({look.walk for look in looks})
    alone = looks_at([*mine, *elsewhere], scan, floor=0.0, by_rarity=False)
    assert [(look.score, look.outing) for look in looks[:2]] == [
        (look.score, look.outing) for look in alone[:2]
    ]
    found = locate_scan(both, scan)
    assert found.matches == 2 and found.outings == (mine[0].outing, OTHER)
    # And each scan of a look is of the one of the two.
    assert all(len({one.as_written.outing for _, one in look.scans}) == 1 for look in looks)
    # What the screen paints of each scan of the map is what it is like with the ones around it
    # that the same card heard.
    seen = InView(scan)
    alike = LiveRun(both, by_rarity=False).alike(seen)
    apart = [LiveRun(each, by_rarity=False).alike(seen) for each in (mine, other_card, elsewhere)]
    assert alike == [one for each in apart for one in each]
    # A fingerprint that names no pass is one by itself, whatever its notebook calls the block.
    passless = [replace(one, walk="") for one in walk(THEIRS, OTHER, LATER)]
    looks = looks_at(as_one([*walk(MINE), *passless]), scan, floor=0.0)
    assert any(not look.walk for look in looks)
    assert all(len(look.scans) == 1 for look in looks if not look.walk)


def test_the_check_of_a_map_holds_out_the_two_logs_of_a_walk_at_once():
    # And each is a run of its own: with the scans of the two in the order they are in the map,
    # an answer was kept to a walking pace from where the other card had been a minute before,
    # and what one of them hears was learned from the other.
    mine, other_card = walk(ALONG), walk(ALONG, **LAPTOP, fainter=20)
    elsewhere = walk(ALONG, OTHER, LATER)
    both = as_one([*mine, *other_card, *elsewhere])
    held = check_map(both, by_signal=True, calibrate=True, keep_pace=True)
    assert len(held) == len(both)
    learned = {}
    for one, result in zip([*mine, *other_card], held, strict=False):
        learned.setdefault(one.outing, []).append(result.corrected_db)
    assert abs(learned[mine[0].outing][-1]) < 3 < 15 < abs(learned[SECOND][-1])
    # So each of them goes as it would have gone alone.
    for at, own in ((0, mine), (len(mine), other_card)):
        alone = check_map([*own, *elsewhere], by_signal=True, calibrate=True, keep_pace=True)
        for one, was in zip(held[at : at + len(own)], alone, strict=False):
            assert (one.found, one.corrected_db) == (was.found, was.corrected_db)
    # And from the last answer of one to the first of the other nobody walked.
    block = ALONG[:2]
    logs = [walk(block), walk(block, **LAPTOP), walk(block, OTHER, LATER)]
    held = check_map(as_one([one for log in logs for one in log]))
    steps = [jumps(held[at : at + 20]) for at in (0, 20, 40)]
    assert jumps(held) == (0, sum(many for _, many in steps)) and min(steps) > (0, 10)
    # By itself it is one outing, and each pass is held out with both of its recordings.
    alone = as_one([*mine, *other_card])
    assert map_summary(alone).outings == (mine[0].outing,)
    for walk_held in {one.walk for one in alone}:
        rest = Lookups(alone).rest(walk_held, by_outing=False)
        assert {one.walk for one in rest} == {one.walk for one in alone} - {walk_held}
    results = check_map(alone)
    assert all(one.own_outing_only for one in results if one.found is not None)
    # Of the ones that name no pass, none goes out for being like the ones that are held out.
    passless = [replace(one, walk="") for one in [*mine, *elsewhere]]
    assert Lookups(passless).rest("bbbb", by_outing=True) == passless[: len(mine)]


def records_of(prints):
    """The log that some fingerprints came out of."""
    return [
        LogRecord(
            "scan",
            one.time,
            cycle=one.cycle,
            outing=one.outing.partition("/")[2] or None,
            networks=list(one.networks),
            swept=one.swept,
        )
        for one in prints
    ]


def test_a_walk_is_taken_out_of_a_map_with_what_was_recorded_beside_it():
    mine, laptop, other = walk(ALONG), walk(ALONG, **LAPTOP), walk(ALONG, OTHER, LATER)
    names = (mine[0].outing, SECOND)
    for known in ([*mine, *laptop, *other], [*laptop, *other], [*mine, *other]):
        for log in (mine, laptop):
            rest, itself = without_walk(as_one(known), records_of(log))
            assert list(rest) == other
            assert itself == tuple(name for name in names if name in {one.outing for one in known})
            # However little there is of the log, it is of the walk that it says that it is.
            few = records_of(log[: LEAST_AT_ONCE - 1])
            if {log[0].outing} <= {one.outing for one in known}:
                assert without_walk(as_one(known), few) == (rest, itself)
    # A log of another day has nothing to do with either of them, and one that says no name of
    # its own is known by when its scans were taken, as it always was.
    another_day = walk(ALONG, "x/eeee", LATER + timedelta(days=1))
    rest, itself = without_walk(as_one([*mine, *laptop, *other]), records_of(another_day))
    assert len(rest) == 120 and itself == ()
    unnamed = [replace(one, outing=None) for one in records_of(laptop)]
    rest, itself = without_walk(as_one([*mine, *other]), unnamed)
    assert list(rest) == other and itself == names[:1]
    # And from somebody met on the way goes what the two went down together, and no name.
    met = met_on_the_way()
    rest, itself = without_walk(as_one([*met, *other]), records_of(walk(LONGER)))
    assert itself == () and len(rest) == len(met) + len(other) - 20
    assert {one.walk for one in rest if one.outing == MET} == {f"{MET}#{n}" for n in (0, 2, 3, 4)}
    both = as_one([*walk(LONGER), *met, *other])
    for scans in (len(both), LEAST_AT_ONCE - 1):
        rest, itself = without_walk(both, records_of(walk(LONGER)[:scans]))
        assert itself == names[:1] and len(rest) == len(met) + len(other) - 20
    # What the card of the log never listened for is not to say that the two were apart.
    faint = [
        replace(
            one,
            networks=tuple(
                n for n in one.networks if n.frequency == NEW_BAND or n.signal_dbm > -50
            ),
        )
        for one in mine
    ]
    log = records_of(walk(ALONG, **LAPTOP, on=(OLD_BAND,)))
    assert without_walk(faint, log) == ([], names[:1])


def test_a_map_as_it_was_has_neither_of_the_logs_of_a_walk_that_was_not_over():
    mine, laptop, other = walk(ALONG), walk(ALONG, **LAPTOP), walk(ALONG, OTHER, LATER)
    rest, since = as_of(as_one([*mine, *laptop, *other]), NOON + timedelta(minutes=2))
    assert list(rest) == [] and since == (mine[0].outing, OTHER)


def test_two_logs_of_one_second_are_not_one_walk_twice():
    both = as_one([*walk(ALONG), *walk(ALONG, SECOND)])
    assert len({one.outing for one in both}) == 1 and doubled_walks(both) == []


def test_a_walk_is_set_against_others_in_the_words_of_its_own_notebook():
    mine = walk(MINE)
    names = [("Al Oeste", (0, 0)), *THEIRS[1:]]
    others = [
        *walk(names, OTHER, LATER),
        *walk([("Rubio y Alfa", (0, -500)), ("Sosa y Alfa", (0, -600))], THIRD, LATER),
    ]
    told_so = in_the_words_of(mine, others)
    assert {one.place.key for one in told_so if one.outing == OTHER} == keys(mine)
    assert {one.place.key for one in told_so if one.outing == THIRD} == {
        ("rubio y alfa @ -34.90, -56.20", "sosa y alfa")
    }
    # And where it is the older of the two that goes by the name alone, it is not that one.
    before = [replace(one, time=one.time - timedelta(days=30)) for one in others[-40:]]
    (away,) = keys(in_the_words_of(mine, [one for one in before if one.outing == THIRD]))
    assert away == ("rubio y alfa (another)", "sosa y alfa")
    for one, was in zip(told_so, others, strict=True):
        assert one.as_written == was and one.networks == was.networks
    # A block of two for them is one of one for whoever has it so, and the other way round.
    short, long = walk(LONGER[:3], OTHER, LATER), walk([LONGER[0], LONGER[2]])
    assert keys(in_the_words_of(long, short)) == keys(short)
    assert keys(in_the_words_of(short, long)) == keys(long)
    # Of one whose words are those of the map, what is put in others is as it was written too.
    theirs = walk(THEIRS, OTHER, LATER)
    told_so = in_the_words_of(theirs, mine)
    assert keys(told_so) == keys(theirs)
    assert all(one.as_written is was for one, was in zip(told_so, mine, strict=True))
    assert in_the_words_of([], others)[0].place == others[0].place
    assert notebook_of(as_one(others)[0]) == OTHER


def test_the_corners_of_a_map_say_what_each_notebook_calls_them():
    corners = Corners([*walk(MINE), *walk(THEIRS, OTHER, LATER)])
    noted = {corner.name: words for corner, words in corners.noted().items()}
    assert noted["Rubio y Alfa"] == {walk(MINE)[0].outing: "Rubio y Alfa", OTHER: "Alfa y Rubio"}
    assert len(noted) == 4
