"""What a map has by more than one name: corners that two notebooks call otherwise, and walks
that two laptops recorded."""

import random
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from itertools import combinations, pairwise
from math import cos, dist, inf, isclose, radians

import pytest

from enodia import same
from enodia.fingerprint import (
    BLOCK_M,
    Fingerprint,
    InView,
    LiveRun,
    Location,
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
from enodia.sources import FileRead, Source, walk_of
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
        (
            (one.as_written.outing, str(one.time), one.cycle, one.outing, one.walk, one.place)
            for one in prints
        ),
        key=str,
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


def test_by_its_name_alone_no_corner_is_on_the_way_to_another_town():
    # Nobody else has that corner but in a town to the west of this, two hundred kilometres on. All
    # of the street is on the straight line there, so a block that goes north was cut at each
    # corner of it, and what was heard on it was on the street.
    west = BASE[0], BASE[1] - 2.5
    there = days([("Bravo y Zelmar", (0, 0)), ("Yí y Zelmar", (0, 90))], 1, base=west)
    for corners in (
        [MINE[1], ("Bravo y Zelmar", (100, 90)), MINE[0]],  # and by the two blocks that it has
        [("Charlie y Rubio", C), ("Bravo y Zelmar", (200, 90))],  # and by those of the others
    ):
        theirs = days(corners, 5)
        for street in ([], days(MINE, 2, 3)):
            read = as_one([*there, *street, *without(theirs, "Bravo y Zelmar")])
            blocks = {frozenset(key) for key in keys(read[-len(theirs) :])}
            assert len(blocks) == len(corners) - 1
            assert all("bravo y zelmar" in block for block in blocks)
    # With the place of both in the notebook it is what it says, as somebody has on a train.
    far = -2.5 * METRES_A_DEGREE * cos(radians(BASE[0]))
    train = days([MINE[1], ("Bravo y Zelmar", (far, 0))], 5, every=20_000)
    read = as_one([*there, *days(MINE, 2, 3), *train])
    assert keys(read[-1:]) == {("bravo y zelmar", "rubio y alfa")}
    # But not for somebody who has gone from there to one of that name, which is no part of that.
    other = days([("Alfa y Sosa", (0, -90)), MINE[0], ("Bravo y Zelmar", (0, 90))], 6)
    read = as_one([*there, *without(other, "Bravo y Zelmar"), *train])
    assert keys(read[-1:]) == {("bravo y zelmar", "rubio y bravo")}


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


def far_from(known, was):
    """How many metres from where a walk was a map has each scan of it, or None where it has it
    nowhere."""
    found = []
    for one, there in zip(known, was, strict=True):
        here = one.place.coordinates
        found.append(here and distance_metres(*here, *there.place.coordinates))
    return found


def test_a_notebook_with_no_coordinates_is_where_others_have_its_corners():
    # Nobody else went down the block of the middle, and the map had both ends of it. An answer by
    # what this walk heard there was on that block and nowhere on the ground.
    was = walk(MINE, THIRD, LATER)
    first, last = walk(MINE[:2]), walk(MINE[2:], OTHER, LATER + timedelta(days=1))
    others, silent = [*first, *last], unplaced(was)
    read = as_one([*others, *silent])
    own = read[len(others) :]
    assert max(far_from(own, was)) < 0.5
    assert all(isclose(one.place.length_m, 100.0, abs_tol=0.5) for one in own)
    for east in (110, 150, 190):
        place = locate_scan(read, in_view(east, 0)).place
        assert place.key == ("rubio y bravo", "rubio y charlie")
        assert distance_metres(*place.coordinates, *where(east, 0)) < 5.0
    # The others are the very ones that were given, and this one says what its notebook does, which
    # is what goes into a file and what there is to judge that notebook by.
    assert all(one is given for one, given in zip(read, others, strict=False))
    assert [one.as_written for one in own] == silent
    assert [*map(fingerprint_to_json, own)] == [*map(fingerprint_to_json, silent)]
    assert as_one(read) == read and Corners(read).noted() == Corners([*others, *silent]).noted()
    assert in_the_words_of(first, own) == in_the_words_of(first, silent)
    # With one of its two corners there is no telling where a block is.
    for some, block in ((first, was[0]), (last, was[-1])):
        own = as_one([*some, *silent])[len(some) :]
        assert keys(one for one in own if one.place.coordinates) == {block.place.key}
        assert [one for one in own if not one.place.coordinates] == [
            one for one in silent if one.place.key != block.place.key
        ]


def test_a_block_is_as_long_as_whoever_says_has_it_and_else_as_far_as_from_corner_to_corner():
    # The first goes round a square, which the straight line between its two corners does not.
    mine = [replace(one, place=replace(one.place, length_m=130.0)) for one in walk(MINE[:2])]
    read = as_one([*mine, *walk(MINE[2:], OTHER, LATER), *unplaced(walk(MINE, THIRD, LATER))])
    long = {one.place.key: one.place.length_m for one in read if one.outing == THIRD}
    assert long["rubio y alfa", "rubio y bravo"] == 130.0
    assert long["rubio y bravo", "rubio y charlie"] == pytest.approx(100.0, abs=0.1)
    # And one that does say how long it is and not where, as one made to share, is as it says.
    shared = [
        replace(one, place=replace(one.place, lat=0.001, lon=0.001, length_m=104.0))
        for one in walk(MINE, THIRD, LATER)
    ]
    read = as_one([*mine, *walk(MINE[2:], OTHER, LATER), *shared])[-len(shared) :]
    assert {one.place.length_m for one in read} == {104.0}
    assert max(far_from(read, walk(MINE))) < 0.5


def test_a_stop_of_a_notebook_with_no_coordinates_is_at_the_corner_that_others_have():
    was = walk([MINE[0], MINE[0], MINE[1]], OTHER, LATER)
    read = as_one([*walk(MINE[:2]), *unplaced(was)])[-len(was) :]
    assert is_stop(*read[0].place.stretch) and read[0].place.length_m == 0.0
    assert max(far_from(read, was)) < 0.5


def test_a_long_block_with_no_coordinates_is_where_others_have_each_part_of_it():
    along = [(f"Rubio y {n}", (100 * n, 0)) for n in range(5)]
    was = walk([along[0], along[3], along[4]], OTHER, LATER)
    mine = walk(along)
    read = as_one([*mine, *unplaced(was)])[len(mine) :]
    assert keys(read) == keys(mine) and max(far_from(read, was)) < 0.5
    assert all(isclose(one.place.length_m, 100.0, abs_tol=0.5) for one in read)


@pytest.mark.parametrize("share", [0.05, 0.5, 0.95])
def test_a_slow_card_was_at_a_corner_by_the_scan_that_it_has_nearest_to_it(share):
    # Which can be at the other end of the block, and there is no other of that pass.
    was = one_a_block(walk(MINE, OTHER, LATER), share)
    others = [*walk(MINE[:2]), *walk(MINE[2:], THIRD, LATER)]
    read = as_one([*others, *unplaced(was)])[len(others) :]
    assert len(read) == 3 and max(far_from(read, was)) < 0.5


def test_a_corner_that_is_no_further_than_a_block_from_somewhere_is_nowhere_for_sure():
    # One scan on a block says that its corners are no further from there than it is long, which is
    # not where they are. With the corner after one of those with no coordinates, and the next two
    # known of by others, a map with the two walks could not be read at all.
    street = [("Rubio y 1", A), ("Rubio y 2", B), ("Rubio y 3", C), ("Rubio y 4", (300, 0))]
    was = walk(street, OTHER, LATER)
    slow = one_a_block(was, 0.5)
    others = walk(street[2:])
    read = as_one([*others, *without(slow, "Rubio y 3")])
    known, unknown, found = read[len(others) :]
    assert known.place == slow[0].place and unknown.place.coordinates is None
    assert far_from([found], slow[2:])[0] < 1.0
    # Who has been there and says where that is gives a place to the block in between.
    read = as_one([*walk(street[1:]), *without(slow, "Rubio y 3")])
    assert max(far_from(read[-3:], slow)) < 1.0


def and_heard(prints, *names):
    """Some fingerprints with these networks as well, heard wherever they were."""
    also = heard(*((name, OLD_BAND) for name in names)).networks
    return [replace(one, networks=(*one.networks, *also)) for one in prints]


def test_a_walk_of_another_town_is_not_put_in_this_one_by_the_names_of_its_corners():
    # Most towns have these streets, and it says nowhere that it was in another. With the phone of
    # whoever went there too, which is a network for each of its two bands.
    phone = "Ana", "Ana 5G"
    here = and_heard(walk(MINE), *phone)
    there = and_heard(unplaced(walk(MINE, OTHER, LATER, **ANOTHER_TOWN)), *phone)
    assert as_one([*here, *there]) == [*here, *there]
    # Nor is one of this town where a corner that it noted wrongly is, and the rest of it is where
    # it was: it turned at Bravo to the south, and wrote the corner of Delta that is to the north.
    turned = walk([*MINE[:2], ("Delta y Bravo", (100, -400))], THIRD, LATER)
    there_is = walk([("Delta y Bravo", (100, 400)), ("Delta y Charlie", (200, 400))], OTHER)
    read = as_one([*walk(MINE), *there_is, *unplaced(turned)])[-len(turned) :]
    found = far_from(read, turned)
    assert {one.place.key for one, far in zip(read, found, strict=True) if far is None} == {
        ("delta y bravo", "rubio y bravo")
    }
    assert max(far for far in found if far is not None) < 0.5
    # What it heard at the end that it set out from says nothing of the other, which it wrote as
    # the corner that is round this one.
    mine = walk([MINE[0], ("Sosa y Alfa", (0, 100))])
    silent = unplaced(walk([MINE[0], ("Sosa y Alfa", (400, 0))], OTHER, LATER))
    assert as_one([*mine, *silent]) == [*mine, *silent]


@pytest.mark.parametrize(
    ("both", "ours", "theirs", "there"),
    [
        (3, 30, 30, True),
        (3, 31, 31, False),
        (4, 31, 31, True),
        (3, 30, 400, True),
        (3, 400, 30, True),
        (2, 4, 4, False),
        (3, 3, 3, True),
    ],
)
def test_how_much_two_walks_have_to_have_heard_at_a_corner_to_have_been_at_the_one(
    both, ours, theirs, there
):
    def hearing(prints, whose, many):
        some = [*range(both), *(f"{whose} {nth}" for nth in range(many - both))]
        return and_heard([replace(one, networks=()) for one in prints], *map(str, some))

    mine = hearing(walk(MINE[:2]), "mía", theirs)
    silent = hearing(unplaced(walk(MINE[:2], OTHER, LATER)), "suya", ours)
    read = as_one([*mine, *silent])[len(mine) :]
    assert {one.place.coordinates is not None for one in read} == {there}


def test_what_was_heard_from_the_middle_of_a_block_on_is_of_the_corner_that_is_to_that_side():
    # A card does not hear each time all that there is, and the scan nearest to the corner may have
    # had none of what somebody else did.
    def heard_at(prints, *names):
        some = [one for one in prints if one.place.fraction in (0.1, 0.4, 0.6, 0.9)]
        return [
            and_heard([replace(one, networks=())], *(f"{name} {nth}" for nth in range(3)))[0]
            for one, name in zip(some, names, strict=True)
        ]

    mine = heard_at(walk(MINE[:2]), "a", "b", "c", "d")
    silent = heard_at(unplaced(walk(MINE[:2], OTHER, LATER)), "w", "b", "c", "z")
    assert all(one.place.coordinates for one in as_one([*mine, *silent]))
    other = heard_at(unplaced(walk(MINE[:2], OTHER, LATER)), "b", "x", "y", "c")
    assert all(one.place.coordinates for one in as_one([*mine, *other]))
    crossed = heard_at(unplaced(walk(MINE[:2], OTHER, LATER)), "c", "x", "y", "b")
    assert as_one([*mine, *crossed]) == [*mine, *crossed]


def test_how_many_blocks_of_a_walk_are_where_others_have_their_corners():
    mine = walk(MINE[:2])
    silent = unplaced(walk([MINE[0], *MINE], OTHER, LATER))
    read = as_one([*mine, *silent])
    assert is_stop(*read[len(mine)].place.stretch) and read[len(mine)].place.coordinates
    # One of its three. The stop that it began with is no block, and nor is that one without
    # coordinates of its own to both, since one of them has some.
    assert same.by_the_corners_of_others(read[len(mine) :]) == (3, 1)
    assert same.by_the_corners_of_others(read) == (2, 0)
    assert same.by_the_corners_of_others(mine) == same.by_the_corners_of_others([]) == (0, 0)


def test_a_notebook_says_of_a_corner_that_it_has_where_it_is_of_which_town_it_is():
    # `--geocode` did not find Bravo, and Alfa it did. What it heard from there on is none of what
    # was heard there by anybody, itself included, as by a card that was sweeping another band.
    def of_another_band(prints):
        return [replace(one, networks=heard(("otra", NEW_BAND)).networks) for one in prints]

    was = walk([("Rubio y Zelmar", (-100, 0)), *MINE[:2]], OTHER, LATER)
    given = without(was, "Rubio y Bravo")
    given[:20] = of_another_band(given[:20])
    mine = walk([MINE[1], ("Sosa y Bravo", (100, 100))])
    read = as_one([*mine, *given])[len(mine) :]
    assert max(far_from(read, was)) < 0.5
    # By one scan as well, which does not say where the corner is and does that it is around there.
    first, last = given[10:11], given[20:]
    assert keys(first) == keys(given[:20]) and keys(first) != keys(last)
    alfa = of_another_band(walk([MINE[0], ("Sosa y Alfa", (0, 100))], THIRD, LATER))
    read = as_one([*mine, *alfa, *first, *last])[len(mine) + len(alfa) :]
    assert max(far_from(read, [*was[10:11], *was[20:]])) < 0.5
    assert as_one([*mine, *alfa, *last]) == [*mine, *alfa, *last]
    # And where it says of neither, it is not.
    assert as_one([*mine, *unplaced(given)]) == [*mine, *unplaced(given)]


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
    start, end = same.ends_of(scans)
    assert off_by(start, 0, 0) < 0.01 and off_by(end, 100, 0) < 0.01
    # The less it is carried, in how far apart the two that it goes by are, the surer it is.
    assert isclose(start[0], 0.2 / 0.3) and isclose(end[0], 0.3 / 0.5)
    # One that was drawn as it bends, forty metres to the north and then on to the east.
    bends = [placed_at(0.1, 0, 10), placed_at(0.4, 0, 40), placed_at(0.9, 50, 40)]
    start, end = same.ends_of(bends)
    assert off_by(start, 0, 0) < 0.01 and off_by(end, 60, 40) < 0.01
    # Of the scans that are at an end that one is right there, however they go on.
    start, end = same.ends_of([placed_at(0.0, 3, 0), placed_at(1.0, 77, 0)])
    assert (start[0], end[0]) == (0.0, 0.0) and off_by(start, 3, 0) < 0.01
    # One scan alone, or all of them where somebody stood, says of an end that it is no further
    # from there than that much of the block is long.
    for scans in ([placed_at(0.3, 30, 0)], [placed_at(0.3, 30, 0)] * 3):
        start, end = same.ends_of(scans)
        assert start.far == end.far == inf and off_by(start, 30, 0) == off_by(end, 30, 0) == 0
        assert (start.within, end.within) == (pytest.approx(30), pytest.approx(70))
    # Where the mark is that it is at. And a block that nobody says the length of is taken for one
    # of a hundred metres, as it is for everything else.
    start, end = same.ends_of([replace(placed_at(1.0, 700, 0), length_m=None)])
    assert (start.within, end.within) == (BLOCK_M, 0.0) and off_by(end, 700, 0) == 0
    # And none of them where the map does not say where they are.
    assert same.ends_of([Place("Alfa", "Bravo", 0.5)]) == (None, None)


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


# --- the passes of a walk by two notebooks ---------------------------------------

WENT = "3f9a2b10"  # what the log of these calls itself


def by_notebook(log, name, *corners, placed=True, token=WENT):
    """The scans of a walk that a notebook has a place for, as it has them.

    :param corners: what it calls each, where that is, in metres, and how many seconds into the
        walk it was noted.
    """
    found = []
    for leg, ((first, here, left), (second, there, got)) in enumerate(pairwise(corners)):
        for one in log:
            seconds = (one.time - NOON).total_seconds()
            if left <= seconds < got or (seconds == got and leg == len(corners) - 2):
                share = 0.0 if is_stop(first, second) else (seconds - left) / (got - left)
                start, end, fraction = canonical(first, second, share)
                east, north = (a + share * (b - a) for a, b in zip(here, there, strict=True))
                lat, lon = where(east, north) if placed else (None, None)
                place = Place(start, end, fraction, lat, lon, dist(here, there) or None)
                found.append((leg, replace(one, place=place, source=name)))
    outing = f"{found[0][1].time.isoformat()}/{token}"
    return [replace(one, outing=outing, walk=f"{outing}#{leg}") for leg, one in found]


def put_together(*notebooks):
    """A walk as two maps put together have it, each scan by the first of these that has it."""
    best = {}
    for one in (one for prints in notebooks for one in prints):
        best.setdefault(one.cycle, one)
    return [best[cycle] for cycle in sorted(best)]


def passes_in(prints):
    """Every time down a block that a map has: from when to when it was, and the block."""
    found = {}
    for one in as_one(prints):
        found.setdefault(one.walk, []).append(one)
    told = []
    for some in found.values():
        seconds = [(one.time - NOON).total_seconds() for one in some]
        (block,) = keys(some)
        told.append((min(seconds), max(seconds), block))
    return sorted(told)


def each_80_s(corners):
    """A notebook that has each of them as far from the next as a block of a hundred metres is."""
    return [(name, at, 80 * n) for n, (name, at) in enumerate(corners)]


ALFA, BRAVO, CHARLIE = (folded(name) for name, _ in ALONG)
KIOSK = ("el kiosco", (50, 0), 40)
THERE_AND_BACK = [*ALONG, ALONG[1], ALONG[0]]


def test_two_blocks_of_one_number_in_two_notebooks_are_two_passes():
    # Both begin at one corner, and the better has one more on the first block and ends at the
    # second. So each has a second block, and the two went by that number. A look past the corner
    # was of both, and the answer was on the block that the walk was done with.
    log, corners = walk(ALONG), each_80_s(ALONG)
    mine = by_notebook(log, "mia", corners[0], KIOSK, corners[1])
    theirs = by_notebook(log, "suya", *corners)
    both = put_together(mine, theirs)
    assert mine[-1].walk == theirs[-1].walk and keys(mine[-1:]) != keys(theirs[-1:])
    assert passes_in(both) == [
        (0, 36, (KIOSK[0], ALFA)),
        (40, 80, (KIOSK[0], BRAVO)),
        (84, 156, (BRAVO, CHARLIE)),
    ]
    read = as_one(both)
    assert [one.as_written for one in read] == both and map_summary(read).walks == 3
    # They go by the order that they were made in, and by the name that the walk has.
    assert list(dict.fromkeys(one.walk for one in read)) == [
        f"{both[0].outing}#{n}" for n in range(3)
    ]
    for one in read[len(mine) :]:
        assert locate_scan(read, one.networks).place.key == (BRAVO, CHARLIE)


@pytest.mark.parametrize("late", [12, 6], ids=["two scans", "one scan"])
def test_one_time_down_a_block_is_one_by_however_many_notebooks(late):
    # The better one begins a block later, so its first is the second of the other, which has the
    # corner that it ends at some seconds later. What was heard between the two was down the same
    # block, and that one was told to have been gone down twice.
    log = walk(LONGER[:4])
    first, second, (name, at, noted), fourth = each_80_s(LONGER[:4])
    mine = by_notebook(log, "mia", second, (name, at, noted))
    both = put_together(
        mine, by_notebook(log, "suya", first, second, (name, at, noted + late), fourth)
    )
    blocks = list(pairwise(folded(name) for name, _ in LONGER[:4]))
    assert passes_in(both) == [
        (0, 76, blocks[0]),
        (80, 156 + late, blocks[1]) if late == 12 else (80, 164, blocks[1]),
        (172 if late == 12 else 168, 236, blocks[2]),
    ]
    # It is what one card heard, and one look is of whatever there is of it there.
    read = as_one(both)
    assert all(one.walk.startswith(f"{one.outing}#") for one in read)
    past = next(one for one in read if one.source == "suya" and one.time > mine[-1].time)
    looks = looks_at(read, past.networks, by_rarity=False)
    (look,) = (look for look in looks if look.walk == past.walk)
    assert {one.source for _, one in look.scans} == {"mia", "suya"}
    # And with that pass held out there is nothing of that block left.
    rest = Lookups(read).rest(past.walk, by_outing=False)
    assert len(rest) == len(read) - sum(one.place.key == blocks[1] for one in read)
    assert keys(rest) == {blocks[0], blocks[2]}


def test_two_notebooks_that_say_the_same_are_answered_as_one_is():
    # They take turns every three scans. Looked at one notebook at a time, a pass was two looks of
    # fewer scans each, and of 279 scans of the second outing of Dolores set against the third by
    # two notebooks like these, 17 had the answer that they have with one.
    log, other = walk(LONGER), walk(LONGER, OTHER, LATER)
    noted, turns = each_80_s(LONGER), ("una", "otra")
    one = by_notebook(log, "una", *noted)
    both = [replace(each, source=turns[at // 3 % 2]) for at, each in enumerate(one)]
    alone, read = as_one([*one, *other]), as_one([*both, *other])
    assert map_summary(read) == map_summary(alone) and len({each.source for each in read}) == 3
    asked = walk(LONGER, THIRD, NOON, fainter=5, speed=1.1)
    runs = [LiveRun(some, by_rarity=False) for some in (alone, read)]
    for scan in asked:
        looks = [looks_at(some, scan.networks, by_rarity=False) for some in (alone, read)]
        assert looks[0] == looks[1] and looks[0]
        assert locate_scan(alone, scan.networks) == locate_scan(read, scan.networks)
        seen = InView(list(scan.networks), scan.swept)
        assert runs[0].alike(seen) == runs[1].alike(seen)


@pytest.mark.parametrize("late", [-6, 0, 6, 14])
def test_there_and_back_is_twice_down_the_block_by_whichever_notebook(late):
    # What one of them has last and the other has first is one block, and the one goes on from the
    # other. Where the second has the corner later, what is before that is of the way there.
    log = walk(THERE_AND_BACK)
    alfa, bravo, (name, at, turned), again, back = each_80_s(THERE_AND_BACK)
    mine = by_notebook(log, "ida", alfa, bravo, (name, at, turned))
    theirs = by_notebook(log, "vuelta", bravo, (name, at, turned + late), again, back)
    blocks = [(ALFA, BRAVO), (BRAVO, CHARLIE), (BRAVO, CHARLIE), (ALFA, BRAVO)]
    for both in (put_together(mine, theirs), put_together(theirs, mine), [*mine, *theirs]):
        assert [block for *_, block in passes_in(both)] == blocks
    began = [began for began, *_ in passes_in(put_together(mine, theirs))]
    assert began == [
        0,
        80,
        max(164, next(at for at in range(0, 400, 4) if at >= turned + late)),
        240,
    ]


def test_a_block_that_was_gone_down_again_is_another_time_down_it():
    # Round the block and down it once more, which neither of the two noted all of.
    square = [("Rubio y Alfa", A), ("Rubio y Bravo", B), ("Sosa y Bravo", (100, 100))]
    corners = each_80_s([*square, ("Sosa y Alfa", (0, 100)), *square[:2]])
    log = walk([(name, at) for name, at, _ in corners])
    once, again = by_notebook(log, "una", *corners[:2]), by_notebook(log, "otra", *corners[4:])
    assert passes_in([*once, *again]) == [(0, 80, (ALFA, BRAVO)), (320, 396, (ALFA, BRAVO))]
    # Nor is the first half of the one and the second half of the other, as of maps that were cut.
    assert len(passes_in([*once[:10], *again[10:]])) == 2
    # And the two halves of one time are that one, with nothing in between that either has.
    half = by_notebook(log, "otra", corners[0], (*corners[1][:2], 88))
    assert passes_in([*once[:8], *half[14:]]) == [(0, 88, (ALFA, BRAVO))]


@pytest.mark.parametrize("names", [("una", "otra"), ("otra", "una")], ids=["", "the other way"])
@pytest.mark.parametrize("nth", [0, 10, 19], ids=["at first", "half way", "at last"])
def test_one_scan_a_turn_round_the_block_later_is_another_time_down_it(nth, names):
    # A map of one street, as `--map-split --on` leaves it, has nothing of the turn. One scan does
    # not say which way it was, and with no other of the walk in between the two went together, five
    # minutes apart.
    square = [("Rubio y Alfa", A), ("Rubio y Bravo", B), ("Sosa y Bravo", (100, 100))]
    corners = each_80_s([*square, ("Sosa y Alfa", (0, 100)), *square[:2]])
    log = walk([(name, at) for name, at, _ in corners])
    once = by_notebook(log, names[0], *corners[:2])
    alone = by_notebook(log, names[1], *corners[4:])[nth]
    assert passes_in([*once, alone]) == [
        (0, 80, (ALFA, BRAVO)),
        (320 + 4 * nth, 320 + 4 * nth, (ALFA, BRAVO)),
    ]
    # And so it is where one scan is all that there is of each of the two.
    assert len(passes_in([once[nth], alone])) == 2
    # With one that was made while the other had somebody on the block there is one time down it, or
    # some seconds later, at the corner that the other has the walk at by then.
    late = by_notebook(log, names[1], corners[0], (*corners[1][:2], 100), corners[2])
    for at in (5, 20, 24):
        assert len(passes_in([*once, late[at]])) == 1


@pytest.mark.parametrize("took", [71, 73, 77, 79, 83])
def test_a_block_that_one_notebook_has_a_place_behind_is_another_time_down_it(took):
    # With a name out of its place every one after it is at the corner before, so the block that
    # the one is over with is the next that the other has. By how the fractions are rounded, the
    # one ended a moment before the other began or a moment after, and the two were two times down
    # the block or one.
    corners = [(f"Rubio y {n}", (100 * n, 0)) for n in range(7)]
    times = [took * n + n % 3 for n in range(7)]
    right = [(*corner, when) for corner, when in zip(corners, times, strict=True)]
    behind = [(*corner, when) for corner, when in zip(corners, times[1:], strict=False)]
    log = walk(corners)
    for over in range(1, 5):
        mine = by_notebook(log, "mia", *right[: over + 1])
        both = [
            replace(one, place=replace(one.place, fraction=round(one.place.fraction, 4)))
            for one in put_together(mine, by_notebook(log, "suya", *behind[over - 1 :]))
        ]
        blocks = [block for *_, block in passes_in(both)]
        assert blocks.count((f"rubio y {over - 1}", f"rubio y {over}")) == 2


@pytest.mark.parametrize("name", ["mia", "ya"])
def test_two_scans_of_a_notebook_that_has_a_block_twice_are_of_two_times(name):
    # Each alone, one at the end of the way there and the other at the beginning of the way back,
    # with the rest of both by the other notebook. Next to each other on one block, and with no
    # word of the way, those two were a time down it that there never was. Whichever of the two
    # notebooks is the first by its name.
    log, corners = walk(THERE_AND_BACK), each_80_s(THERE_AND_BACK)
    mine, theirs = by_notebook(log, name, *corners), by_notebook(log, "suya", *corners)
    found = passes_in([*theirs[:39], *mine[39:41], *theirs[41:]])
    assert [(began, ended) for began, ended, _ in found] == [
        (0, 76),
        (80, 156),
        (160, 236),
        (240, 316),
    ]


def test_what_another_notebook_calls_some_of_a_block_is_in_the_middle_of_one_time_down_it():
    # It has no coordinates, so its kiosk is on no block of the others, and what it has up to there
    # is between what the other two have of theirs.
    log, (alfa, bravo, _) = walk(ALONG), each_80_s(ALONG)
    mine = by_notebook(log, "mia", alfa, bravo)
    theirs = by_notebook(log, "suya", alfa, (*bravo[:2], 84))
    third = by_notebook(log, "tercera", alfa, KIOSK, bravo, placed=False)
    found = passes_in([*mine[:5], *third[5:9], *theirs[9:]])
    assert found == [(0, 84, (ALFA, BRAVO)), (20, 32, (KIOSK[0], ALFA))]


def test_a_scan_alone_is_of_the_time_that_is_next_to_it():
    # By itself it does not say which way that was. The ones right before it and right after can be
    # there and back, and by way of it the two were one.
    log, corners = walk(THERE_AND_BACK), each_80_s(THERE_AND_BACK)
    mine, theirs = by_notebook(log, "ida", *corners[:3]), by_notebook(log, "vuelta", *corners[2:])
    (alone,) = by_notebook(log, "otra", *corners[:2], (*corners[2][:2], 170))[40:41]
    assert mine[-1].time == alone.time == theirs[0].time
    found = passes_in([*mine[:-1], alone, *theirs[1:]])
    assert [block for *_, block in found] == [
        (ALFA, BRAVO),
        (BRAVO, CHARLIE),
        (BRAVO, CHARLIE),
        (ALFA, BRAVO),
    ]
    # And with other blocks in between it is another time by itself.
    found = passes_in([*mine, *theirs[:20], replace(theirs[30], source="otra")])
    assert found[0][-1] == found[-1][-1] == (ALFA, BRAVO) and len(found) == 4


@pytest.mark.parametrize("far", ["Rubio y Charlie", "Avenida y Charlie"])
def test_one_scan_goes_the_way_that_its_notebook_goes_on_from_there(far):
    # Right after the corner where somebody turned round, and the notebook that has it has no more
    # of that block. It has one scan of the next, and the two have a corner in common, so the walk
    # was on its way to that one and not on the way there, which another notebook has. Whatever it
    # calls the far corner, where it was once more: by that name the block has its ends the other
    # way round.
    twice = [*THERE_AND_BACK, *ALONG[1:]]
    log, corners = walk(twice), each_80_s(twice)
    mine = by_notebook(log, "ida", *corners[:3])
    theirs = by_notebook(
        log, "vuelta", *((far if name == ALONG[2][0] else name, *of) for name, *of in corners[2:])
    )
    assert theirs[1].place.key == tuple(sorted((folded(far), BRAVO)))
    again = (400, 476, (BRAVO, CHARLIE))
    assert passes_in([*mine[:-1], theirs[1], theirs[25], *theirs[60:]]) == [
        (0, 76, (ALFA, BRAVO)),
        (80, 156, (BRAVO, CHARLIE)),
        (164, 164, (BRAVO, CHARLIE)),
        (260, 260, (ALFA, BRAVO)),
        again,
    ]
    # With nothing of the next block it could be of the one or of the other.
    assert passes_in([*mine[:-1], theirs[1], *theirs[60:]]) == [
        (0, 76, (ALFA, BRAVO)),
        (80, 164, (BRAVO, CHARLIE)),
        again,
    ]


@pytest.mark.parametrize("beside", [10, 70], ids=["before", "after"])
def test_the_way_of_one_block_is_that_of_the_ones_beside_it(beside):
    # One notebook has a scan of the way there and one of the way back. The two blocks have both of
    # their corners in common, and which way each of them was is told by the one before or the one
    # after. The other has the turn twelve seconds later, so the one of the way back is right after
    # the last that it has of the way there, and nearer to that than the one that is of it.
    log, corners = walk(THERE_AND_BACK), each_80_s(THERE_AND_BACK)
    (name, at, turned), rest = corners[2], corners[3:]
    mine = by_notebook(log, "mia", *corners)
    theirs = by_notebook(log, "suya", *corners[:2], (name, at, turned + 12), *rest)
    found = passes_in([mine[22], *theirs[36:43], mine[43], mine[beside]])
    there, back = (88, 168, (BRAVO, CHARLIE)), (172, 172, (BRAVO, CHARLIE))
    assert found == sorted([there, back, (4 * beside, 4 * beside, (ALFA, BRAVO))])
    # And by one more scan of the way there, where there is nothing of the blocks beside the two.
    assert passes_in([mine[22], mine[30], *theirs[36:43], mine[43]]) == [there, back]


def test_two_blocks_of_one_number_say_nothing_of_the_ones_beside_them():
    # A map from before they were said does not say which notebook a scan is by, and two that begin
    # at once have a block of each number. Next to the second of the one, the third of the other
    # was gone down from a corner that it was gone down to, or not, by which the map had first.
    log = walk(THERE_AND_BACK)
    alfa, bravo, charlie, again, back = each_80_s(THERE_AND_BACK)
    whole = by_notebook(log, "", alfa, bravo, charlie, again, back)
    short = by_notebook(log, "", alfa, KIOSK, bravo)
    other = by_notebook(log, "", bravo, charlie)
    prints = [*short, *other[1:10], whole[30], *other[11:20], whole[47]]
    assert short[-1].walk == whole[30].walk
    for both in (prints, prints[::-1]):
        assert [(began, ended) for began, ended, _ in passes_in(both)][2:] == [
            (84, 156),
            (188, 188),
        ]


def test_two_blocks_in_a_row_that_say_two_things_of_a_corner_say_the_same_in_any_order():
    # There and back, and a GPS that has the first steps back going on the way there. By the one
    # block the walk was at the far corner in between and by the other at the near one. It was the
    # one or the other by which of the two blocks the map has first, and the passes with it.
    log, corners = walk(THERE_AND_BACK), each_80_s(THERE_AND_BACK)
    mine, both = by_notebook(log, "mia", *corners), by_notebook(log, "suya", *corners)
    for at, share in ((22, None), (30, None), (41, 0.90), (43, 0.97)):
        there = mine[at].place
        both[at] = replace(mine[at], place=replace(there, fraction=share or there.fraction))
    assert passes_in(both) == passes_in(both[::-1])


def test_each_part_of_a_block_goes_the_way_that_all_of_it_does():
    # On the way back the one that goes on did not note the corner half way, and has one scan to
    # each side of it. By itself the first could be one more of the way there.
    log = walk(THERE_AND_BACK)
    alfa, bravo, charlie, _, back = each_80_s(THERE_AND_BACK)
    mine = by_notebook(log, "ida", alfa, bravo, charlie)
    theirs = by_notebook(log, "vuelta", charlie, back)
    found = passes_in([*mine[:-1], theirs[1], theirs[30]])
    assert [(began, ended) for began, ended, _ in found] == [
        (0, 76),
        (80, 156),
        (164, 164),
        (280, 280),
    ]


def test_whoever_waits_at_a_corner_goes_no_way_by_their_gps():
    # The one that goes on has the corner sixteen seconds later, and somebody who waits at it, whom
    # the GPS has a metre further back each time. That was the way back, and another time down it.
    log, (alfa, bravo, charlie) = walk(ALONG), each_80_s(ALONG)
    mine = by_notebook(log, "mia", alfa, bravo)
    waiting = []
    for nth, one in enumerate(by_notebook(log, "suya", alfa, (*bravo[:2], 96), charlie)[21:24]):
        lat, lon = where(99 - nth, 0)
        place = replace(one.place, fraction=0.99 - nth / 100, lat=lat, lon=lon)
        waiting.append(replace(one, place=place))
    assert passes_in([*mine, *waiting]) == [(0, 92, (ALFA, BRAVO))]


@pytest.mark.parametrize("metres", [50, 200, 400])
def test_one_time_down_a_block_is_one_however_long_the_block_is(metres, tmp_path):
    # Two notebooks that have one scan of it each, and there is nothing else of the walk. A block
    # took eighty seconds where nothing said, whatever it measured. By the end of one of two hundred
    # metres it was too late to be the time that somebody had been at the beginning of it.
    block = [("Rubio y Alfa", A), ("Rubio y Bravo", (metres, 0))]
    log, corners = walk(block), [(*one, nth * metres / WALKED_MS) for nth, one in enumerate(block)]
    mine, theirs = (by_notebook(log, name, *corners) for name in ("mia", "suya"))
    for one, other in combinations([*range(0, len(log), len(log) // 5), -1], 2):
        assert len(passes_in([mine[one], theirs[other]])) == 1
    write_map(tmp_path / "mapa.jsonl", [mine[0], theirs[-1]])
    assert len({one.walk for one in read_map(tmp_path / "mapa.jsonl")}) == 1


@pytest.mark.parametrize("speed", [WALKED_MS, 5.0], ids=["on foot", "by bicycle"])
@pytest.mark.parametrize("beside", [True, False], ids=["with the next", "alone"])
def test_a_long_block_takes_longer_than_the_others_of_the_walk(beside, speed):
    # Four times as long as the one before it and the one after, and each of the two notebooks has
    # one scan of it. By what the others took nobody would have been there for so long, whether the
    # blocks beside it say which way that was or nothing does.
    street = {"Rubio y Alfa": 0, "Rubio y Bravo": 100, "Rubio y Charlie": 500, "Rubio y Delta": 600}
    corners = [(name, (east, 0), east / speed) for name, east in street.items()]
    log = walk([(name, at) for name, at, _ in corners], speed=speed, every=5 / speed)
    mine, theirs = by_notebook(log, "mia", *corners[:3]), by_notebook(log, "suya", *corners[1:])
    both = [mine[22], theirs[77]]
    assert [one.place.fraction for one in both] == pytest.approx([0.025, 0.9625])
    before, after = mine[:20], theirs[80:]
    if not beside:
        before, after = by_notebook(log, "otra", *corners[:2])[:20], []
    (found,) = (one for one in passes_in([*before, *both, *after]) if one[2] == (BRAVO, CHARLIE))
    assert found[:2] == (110 / speed, 485 / speed)


def later(log, street, **how):
    """A walk that goes on down some other street ten minutes after it began, a scan a cycle."""
    both = [*log, *walk(street, began=NOON + timedelta(seconds=600), **how)]
    return [replace(one, cycle=nth) for nth, one in enumerate(both)]


@pytest.mark.parametrize("speed", [0.85, 2.0], ids=["slower", "faster"])
def test_nobody_goes_down_every_block_at_one_pace(speed):
    # Of a long one there are two scans alone, which do not say at what pace that was, and half a
    # minute more or less than at that of the rest is soon over.
    far = [("Sosa y Alfa", (0, 900)), ("Sosa y Bravo", (400, 900))]
    log = later(walk(ALONG[:2]), far, speed=speed)
    first = by_notebook(log, "otra", *each_80_s(ALONG[:2]))
    corners = [(*one, 600 + nth * 400 / speed) for nth, one in enumerate(far)]
    mine, theirs = (by_notebook(log, name, *corners) for name in ("mia", "suya"))
    one, other = mine[len(mine) // 20], theirs[-len(theirs) // 20]
    assert one.place.fraction < 0.05 and other.place.fraction > 0.93
    assert len(passes_in([*first, one, other])) == 2


@pytest.mark.parametrize("street", [ALONG, ALONG[::-1]], ids=["there", "back"])
def test_a_walk_goes_at_the_pace_that_it_has_from_one_block_to_the_next(street):
    # By bicycle, with a scan each twenty seconds, so no notebook has two on a block. At the pace
    # of somebody on foot the two scans of a long one were too near in time to be of one time down
    # it, and one each of two blocks in a row says how fast that was.
    far = [("Sosa y Alfa", (0, 900)), ("Sosa y Bravo", (800, 900))]
    log = later(walk(street, speed=5, every=20), far, speed=5)
    first = by_notebook(log, "otra", *((*one, 20 * nth) for nth, one in enumerate(street)))
    assert [one.place.key for one in first] == [
        tuple(sorted(folded(name) for name, _ in both)) for both in pairwise(street)
    ]
    corners = [(*one, 600 + 160 * nth) for nth, one in enumerate(far)]
    mine, theirs = (by_notebook(log, name, *corners) for name in ("mia", "suya"))
    assert [(began, ended) for began, ended, _ in passes_in([*first, mine[2], theirs[37]])] == [
        (0, 0),
        (20, 20),
        (608, 748),
    ]


@pytest.mark.parametrize("metres", [50, 100])
def test_one_scan_there_and_one_on_the_way_back_are_two_times_down_it(metres):
    # Half way there, and a little after the turn. Half a minute to either side is most of a short
    # block, and by that they could be of one time. But there and back is just as long as there is
    # between the two.
    block = [("Rubio y Alfa", A), ("Rubio y Bravo", (metres, 0)), ("Rubio y Alfa", A)]
    log, takes = walk(block), metres / WALKED_MS
    corners = [(*one, nth * takes) for nth, one in enumerate(block)]
    mine, theirs = by_notebook(log, "ida", *corners[:2]), by_notebook(log, "vuelta", *corners[1:])
    there, back = mine[len(mine) // 2], theirs[round(0.15 * len(theirs))]
    assert 0.8 <= back.place.fraction <= 0.85
    assert len(passes_in([there, back])) == 2


@pytest.mark.parametrize("early", [4, 8, 12])
def test_two_notebooks_that_have_a_corner_some_seconds_apart_are_no_way_back(early):
    # One of them has it before the walk was there. So its last scan is nearer to the corner than
    # that was, and the next one, which the other has, is no further down. Somebody who had gone on
    # to the corner and come back some steps would be there by then.
    log, (alfa, bravo, _) = walk(ALONG), each_80_s(ALONG)
    mine = by_notebook(log, "mia", alfa, (*bravo[:2], 80 - early))
    (one,) = by_notebook(log, "suya", alfa, bravo)[19:20]
    last = len(mine) - 2 if mine[-1].place.fraction == 1 else len(mine) - 1
    assert one.place.fraction - 0.01 < mine[last].place.fraction < one.place.fraction
    assert len(passes_in([*mine[: last + 1], one])) == len(passes_in([mine[last], one])) == 1


def unplaced(prints):
    """Some fingerprints as a notebook that has no coordinates has them."""
    return [
        replace(one, place=replace(one.place, lat=None, lon=None, length_m=None)) for one in prints
    ]


def test_how_long_a_block_is_may_be_in_another_notebook():
    # The two of this walk have no coordinates, and by a hundred metres, as where nobody says, the
    # one scan was of another time. Somebody else who went down the block does say.
    block = [("Rubio y Alfa", A), ("Rubio y Bravo", (400, 0))]
    log, corners = walk(block), [(*one, 320 * nth) for nth, one in enumerate(block)]
    mine, theirs = (unplaced(by_notebook(log, name, *corners)) for name in ("mia", "suya"))
    both = [mine[2], theirs[77]]
    assert len(passes_in(both)) == 2
    assert len({one.walk for one in as_one([*both, *walk(block, OTHER, LATER)])[:2]}) == 1
    # Or had its two corners, and went down others that end there.
    somebody = unplaced(walk(block, OTHER, LATER))
    across = [
        one
        for nth, (name, (east, _)) in enumerate(block)
        for one in days([(name, (east, 0)), (f"Sosa y {nth}", (east, 100))], 9 + nth)
    ]
    assert len({one.walk for one in as_one([*both, *somebody])[:2]}) == 2
    assert len({one.walk for one in as_one([*both, *somebody, *across])[:2]}) == 1


def that_say(*said):
    """What others have of the first block of the street: for each time that one went down it, how
    many metres it is to them, with how many scans, of which outing and by which notebook."""
    found = []
    for nth, (metres, scans, outing, notebook) in enumerate(said):
        block = [ALONG[0], ("Rubio y Bravo", (metres, 0))]
        began, every = LATER + timedelta(hours=nth), metres / WALKED_MS / scans
        some = walk(block, outing, began, notebook, every=every)[:scans]
        found += [replace(one, walk=f"{outing}#{nth}") for one in some]
    return found


@pytest.mark.parametrize(
    ("said", "times"),
    [
        ([(100, 25, OTHER, ""), (120, 24, THIRD, "")], 1),
        ([(100, 25, OTHER, ""), (120, 26, THIRD, "")], 1),
        ([(100, 90, OTHER, ""), (120, 1, THIRD, "")], 1),
        ([(100, 25, OTHER, "una"), (120, 24, OTHER, "otra")], 1),
        ([(100, 25, OTHER, "")] * 3 + [(120, 25, THIRD, "")], 1),
        ([(100, 25, OTHER, ""), (120, 24, OTHER, "")], 1),
        ([(98, 9, OTHER, ""), (100, 9, OTHER, ""), (120, 90, OTHER, "")], 2),
        ([(100, 1, OTHER, "una"), (100, 1, OTHER, "otra"), (120, 90, THIRD, "")], 2),
        ([(100, 1, OTHER, ""), (100, 1, SECOND, ""), (120, 90, THIRD, "")], 2),
    ],
    ids=[
        "a scan less",
        "a scan more",
        "many more",
        "of one walk",
        "more times down it",
        "one that has it two ways",
        "one that has it three ways",
        "most of them",
        "most of those of a map that does not say which they are",
    ],
)
def test_each_notebook_says_how_long_a_block_is_once(said, times):
    # The two of this walk do not say, and their scans are of one time down the block where it is
    # of a hundred and ten metres and of two where it is of a hundred. It went by the median of all
    # the scans there, so by whoever had a card that scans the most.
    log, corners = walk(ALONG[:2], speed=0.625), [(*ALONG[0], 0), (*ALONG[1], 160)]
    mine, theirs = (unplaced(by_notebook(log, name, *corners)) for name in ("mia", "suya"))
    read = as_one([mine[1], theirs[-1], *that_say(*said)])
    assert len({one.walk for one in read[:2]}) == times


def test_a_block_that_the_map_has_in_two_is_as_long_as_both():
    # One that says neither how long its blocks are nor that there is a corner half way down one.
    # By the half that each scan of it is on it went at half the pace that it did, and then one scan
    # on the way down another block and one on the way back were of one time.
    turn = [("Sosa y Alfa", (0, 900)), ("Sosa y Bravo", (100, 900)), ("Sosa y Alfa", (0, 900))]
    log = later(walk([ALONG[0], ALONG[2]]), turn)
    first = unplaced(by_notebook(log, "otra", (*ALONG[0], 0), (*ALONG[2], 160)))
    corners = [(*one, 600 + 80 * nth) for nth, one in enumerate(turn)]
    mine, theirs = by_notebook(log, "ida", *corners[:2]), by_notebook(log, "vuelta", *corners[1:])
    read = as_one([mine[10], theirs[3], *first, *walk(ALONG, OTHER, LATER)])
    assert keys(read[2 : 2 + len(first)]) == {(ALFA, BRAVO), (BRAVO, CHARLIE)}
    assert read[0].walk != read[1].walk


def test_whoever_stops_at_a_corner_does_not_go_there_and_back():
    # By bicycle, and each of them has a scan or two of the stop, half a minute apart. To go down a
    # block and back takes about as long, and a stop is no block.
    corners = [(*ALONG[0], 0), (*ALONG[1], 20), (*ALONG[1], 60), (*ALONG[2], 80)]
    log = walk([ALONG[0], ALONG[2]], speed=2.5)
    mine, theirs = by_notebook(log, "mia", *corners), by_notebook(log, "suya", *corners)
    assert passes_in([*mine[:7], theirs[13]]) == [(0, 16, (ALFA, BRAVO)), (20, 52, (BRAVO, BRAVO))]


@pytest.mark.parametrize("names", [("ida", "vuelta"), ("vuelta", "ida")], ids=["", "the other way"])
@pytest.mark.parametrize(
    ("long", "takes", "after"), [(100, 80, 20), (200, 160, 16), (100, 240, 20)]
)
def test_one_scan_on_the_way_back_is_not_of_the_way_there(long, takes, after, names):
    # Right after the other notebook leaves off, and no further from there than two notebooks can
    # have a corner apart. But by then the walk would be past it, and it is further back than it
    # was. How far that is goes by how long that very block takes, and not by the one before it.
    square = [("Sosa y Bravo", (100, 100)), ("Sosa y Alfa", (0, 100))]
    street = [*square, ("Rubio y Alfa", A), ("Rubio y Bravo", (long, 0))]
    log, turned = walk(LONGER, speed=0.6), 160 + takes
    corners = [(*corner, when) for corner, when in zip(street, (0, 80, 160, turned), strict=True)]
    first = by_notebook(log, "otra", *corners[:3])[:-1]
    there = by_notebook(log, names[0], *corners[2:])[:-1]
    back = by_notebook(log, names[1], corners[3], (*street[2], turned + takes))[1:]
    alone, began = back[after // 4 - 1], back[0].time
    assert passes_in([*first, *there, alone])[2:] == [
        (160, turned - 4, (ALFA, BRAVO)),
        (turned + after, turned + after, (ALFA, BRAVO)),
    ]
    # Nor is one on the way there of the way back.
    found = passes_in([*first, there[-after // 4], *back])[2:]
    assert [(one, block) for one, _, block in found] == [
        (turned - after, (ALFA, BRAVO)),
        ((began - NOON).total_seconds(), (ALFA, BRAVO)),
    ]


@pytest.mark.parametrize(
    ("times", "at", "known", "rest"),
    [
        ((0, 80, 160, 290), (180, 252), 0, slice(0, 40)),
        ((0, 130, 210, 290), (40, 112), 1, slice(33, None)),
    ],
    ids=["by the ones before", "by the ones after"],
)
def test_whoever_is_known_to_go_on_did_not_turn_round_at_the_corner_behind(times, at, known, rest):
    # One block took them longer than the others, and each of the two has one scan of it. To go on
    # to one of its ends and back would take about as long as there is between those, and by way of
    # the other it would not. The blocks that one of them has next to it say which way they were
    # going, and so which of the two ends it would have been.
    corners = [(*one, when) for one, when in zip(LONGER, times, strict=False)]
    both = [by_notebook(walk(LONGER), name, *corners) for name in ("mia", "suya")]
    alone = [some[when // 4] for some, when in zip(both, at, strict=True)]
    blocks = [block for *_, block in passes_in([*alone, *both[known][rest]])]
    assert len(blocks) == 3 and blocks.count(alone[0].place.key) == 1


LONG = [("Sosa y Alfa", (0, 900)), ("Sosa y Bravo", (400, 900))]


def one_scan_each(log):
    """The third scan of a long block that somebody goes down ten minutes into a walk, and the
    third from the last, by a notebook each that have no more of it."""
    corners = [(*one, 600 + 320 * nth) for nth, one in enumerate(LONG)]
    mine, theirs = (by_notebook(log, name, *corners) for name in ("mia", "suya"))
    return [mine[2], theirs[77]]


def test_a_walk_goes_at_the_pace_of_most_of_its_blocks():
    # Somebody ran down one of them and had a coffee on another. At the pace of either, two scans of
    # a long one that they went down like the rest would be of two times down it.
    log, times = later(walk(LONGER, speed=500 / 580), LONG), (0, 80, 160, 180, 500, 580)
    first = by_notebook(log, "otra", *((*one, at) for one, at in zip(LONGER, times, strict=True)))
    read = as_one([*one_scan_each(log), *first])
    assert len({one.walk for one in read}) == 6 and read[0].walk == read[1].walk


@pytest.mark.parametrize("what", ["a stop", "a light", "two notebooks for one"])
def test_what_says_nothing_of_the_pace_of_a_walk(what):
    # It has one scan of each block, and how long there is from the one to the next is how long it
    # took to get there. But not where they stopped on the way, or waited at a light, and there are
    # two on both sides of a corner that are a metre from it. Nor in a map from before they were
    # said, where a block of one notebook is next to one of another that was before it.
    log, (alfa, bravo, charlie) = later(walk(LONGER), LONG), each_80_s(ALONG)
    if what == "a stop":
        some = by_notebook(log, "otra", alfa, bravo, (*bravo[:2], 140), (*charlie[:2], 220))
        some = [some[10], some[21], some[40]]
    elif what == "a light":
        some = by_notebook(log, "otra", alfa, bravo, charlie)[18:24:5]
        some = [
            replace(one, place=replace(one.place, fraction=at))
            for one, at in zip(some, (0.99, 0.01), strict=True)
        ]
    else:
        some = [by_notebook(log, "", alfa, bravo)[17], by_notebook(log, "", alfa, KIOSK, bravo)[12]]
    read = as_one([*one_scan_each(log), *some])
    assert len({one.walk for one in read}) == 1 + len(some) and read[0].walk == read[1].walk


def test_half_of_a_block_takes_half_as_long():
    # One of them has nothing of the corner half way, and by all of its block the second half took
    # as long as the two do. So its walk was still there when the other has it on the way back.
    log = walk(THERE_AND_BACK)
    alfa, bravo, charlie, again, _ = each_80_s(THERE_AND_BACK)
    mine, theirs = (
        by_notebook(log, "ida", alfa, charlie),
        by_notebook(log, "vuelta", charlie, again),
    )
    first = by_notebook(log, "otra", alfa, bravo)[:3]
    found = passes_in([*first, *mine[3:22], theirs[10]])
    assert [(began, ended) for began, ended, _ in found] == [(0, 80), (84, 84), (200, 200)]


@pytest.mark.parametrize("says", [True, False], ids=["by its length", "by that of another"])
def test_a_few_steps_back_down_a_long_block_are_the_way_back(says):
    # Some thirty metres of it, which is hardly any of a block of a kilometre. By how much of the
    # block that was they said no way, and right after the corner it was one more of the way there.
    road = [("Ruta y Alfa", A), ("Ruta y Bravo", (1000, 0)), ("Ruta y Alfa", A)]
    log, corners = walk(road), [(*corner, 800 * nth) for nth, corner in enumerate(road)]
    mine, theirs = by_notebook(log, "ida", *corners[:2]), by_notebook(log, "vuelta", *corners[1:])
    back = theirs[1:8] if says else unplaced(theirs[1:8])
    assert 0.95 < back[-1].place.fraction < back[0].place.fraction < 1
    assert [(began, ended) for began, ended, _ in passes_in([*mine[:-1], *back])] == [
        (0, 796),
        (804, 828),
    ]


@pytest.mark.parametrize("takes", [10, 80], ids=["by car", "on foot"])
@pytest.mark.parametrize("street", [ALONG, ALONG[::-1]], ids=["there", "back"])
def test_two_scans_alone_are_of_one_time_down_a_block_at_the_pace_of_the_walk(street, takes):
    # Of the last block each notebook has one scan, at one end of it and at the other. Neither says
    # which way it was nor how long that takes, and the rest of the walk says how long.
    row = [("Rubio y Lejos", (0, -400)), ("Rubio y Cerca", (0, -300)), *street]
    log = [
        replace(one, time=NOON + timedelta(seconds=nth * takes / 10), cycle=nth + 1)
        for nth, one in enumerate(walk(row[:2], every=8) + walk(street, every=8))
    ]
    corners = [(name, at, takes * nth) for nth, (name, at) in enumerate(street, 1)]
    first = by_notebook(
        log, "otra", *((name, at, takes * n) for n, (name, at) in enumerate(row[:2]))
    )
    mine, theirs = (by_notebook(log, name, *corners[1:]) for name in ("mia", "suya"))
    found = passes_in([*first[:10], mine[1], theirs[9]])
    assert [(began, ended) for began, ended, _ in found] == [
        (0, 0.9 * takes),
        (2.1 * takes, 2.9 * takes),
    ]


@pytest.mark.parametrize("back", [-0.02, 0.02])
def test_two_scans_of_one_second_do_not_say_which_way_it_was(back):
    # Two cards, or a GPS that has them some metres apart. By those two alone it was gone down one
    # way or the other, and if that was the other it was another time down the block.
    log, corners = walk(THERE_AND_BACK), each_80_s(THERE_AND_BACK)
    (one,) = by_notebook(log, "mia", *corners)[25:26]
    there = one.place.fraction + back
    other = replace(one, cycle=1000, place=replace(one.place, fraction=there))
    theirs = by_notebook(log, "suya", *corners)
    found = passes_in([*theirs[:25], one, other, *theirs[26:]])
    assert [(began, ended) for began, ended, _ in found][:3] == [(0, 76), (80, 156), (160, 236)]
    assert len(found) == 4


def test_which_scan_of_a_second_the_map_has_first_is_all_one():
    # By whichever of them comes first there, each of these maps would have other passes with its
    # lines the other way round. In the first, three scans by another notebook are of somebody whom
    # the GPS has going back and forth at a light, and two of those are of one second: with the one
    # of them for the first they went one way, and with the other they went the other.
    log, corners = walk(LONGER), each_80_s(LONGER)
    mine, theirs = (by_notebook(log, name, *corners) for name in ("mia", "suya"))
    (one, other), there = mine[25:27], mine[25].place
    waiting = [
        one,
        replace(one, cycle=1000, place=replace(there, fraction=there.fraction + 0.05)),
        replace(other, place=replace(there, fraction=there.fraction + 0.02)),
    ]
    lights = [*theirs[:25], *waiting, *theirs[27:]]
    # A log from before there were cycles says the same.
    uncounted = [replace(one, cycle=None) for one in lights]
    # Another laptop has each second twice, once with what it hears in some other place.
    far = in_view(0, 3000)
    laptop = walk(LONGER, **LAPTOP)
    twice = [*laptop, *(replace(one, cycle=1000 + one.cycle, networks=far) for one in laptop)]
    # Or each scan by two notebooks, one of them with every corner a place behind.
    behind = [(name, at, when) for (name, at, _), (*_, when) in pairwise(corners)]
    token = SECOND.partition("/")[2]
    both = [
        each
        for name, noted in (("una", corners), ("otra", behind))
        for each in by_notebook(laptop, name, *noted, token=token)
    ]
    for prints in (lights, uncounted, [*mine, *twice], [*mine, *both]):
        assert told(as_one(prints)) == told(as_one(prints[::-1]))
    assert len(passes_in(lights)) == len(passes_in(uncounted)) == 5


def test_somebody_who_waits_on_a_block_is_on_it_that_time():
    # Who hardly moves would be at the end of the block an hour later, and has all of the next time
    # down it in that hour. As the two that had the most time in common, the wait went with that.
    square = [("Rubio y Alfa", A), ("Rubio y Bravo", B), ("Sosa y Bravo", (100, 100))]
    corners = each_80_s([*square, ("Sosa y Alfa", (0, 100)), *square[:2]])
    theirs = by_notebook(walk([(name, at) for name, at, _ in corners]), "suya", *corners)
    waiting = []
    for nth, one in enumerate(theirs[1:5]):
        lat, lon = where(2 + nth / 10, 0)
        place = replace(one.place, fraction=0.02 + nth / 1000, lat=lat, lon=lon)
        waiting.append(replace(one, place=place, source="mia"))
    times = [(began, ended) for began, ended, _ in passes_in([*waiting, *theirs[5:]])]
    assert times == [(4, 76), (80, 156), (160, 236), (240, 316), (320, 396)]


@pytest.mark.parametrize("until", [120, 200])
def test_a_stop_is_one_by_two_notebooks(until):
    # Where each has more than half a minute of it they are no further apart than that is long.
    log, (alfa, bravo, charlie) = walk(LONGER), each_80_s(ALONG)
    mine = by_notebook(log, "mia", alfa, bravo, (*bravo[:2], until))
    theirs = by_notebook(log, "suya", alfa, bravo, (*bravo[:2], 260), (*charlie[:2], 300))
    assert passes_in(put_together(mine, theirs)) == [
        (0, 76, (ALFA, BRAVO)),
        (80, 256, (BRAVO, BRAVO)),
        (260, 300, (BRAVO, CHARLIE)),
    ]


def test_a_stop_goes_no_way():
    # Somebody went some steps off and came back to the corner, and each notebook has one of the
    # two stops there. All of a stop is at its one corner, so nothing of it says how long it took,
    # and as a block that somebody was going down the first was still on when the second began.
    log, (alfa, bravo, charlie) = walk(LONGER), each_80_s(ALONG)
    corners = [
        alfa,
        bravo,
        (*bravo[:2], 100),
        ("Rubio, el kiosco", (120, 0), 116),
        (*bravo[:2], 132),
        (*bravo[:2], 152),
        (*charlie[:2], 232),
    ]
    mine, theirs = by_notebook(log, "mia", *corners), by_notebook(log, "suya", *corners)
    assert passes_in([*mine[:25], *theirs[33:58]]) == [
        (0, 76, (ALFA, BRAVO)),
        (80, 96, (BRAVO, BRAVO)),
        (132, 148, (BRAVO, BRAVO)),
        (152, 228, (BRAVO, CHARLIE)),
    ]


def test_each_part_of_a_block_that_the_map_has_in_two_is_a_pass_of_its_own():
    # One of them has the corner halfway and the other does not, so what that one has as one block
    # is two of the map, and each of those is one time down it whichever of the two has the scan.
    log, (alfa, bravo, charlie) = walk(ALONG), each_80_s(ALONG)
    mine, theirs = by_notebook(log, "mia", alfa, bravo), by_notebook(log, "suya", alfa, charlie)
    assert passes_in(put_together(mine, theirs)) == [
        (0, 80, (ALFA, BRAVO)),
        (84, 156, (BRAVO, CHARLIE)),
    ]
    late = by_notebook(log, "tarde", alfa, (*bravo[:2], 92), charlie)
    assert passes_in(put_together(mine, late, theirs)) == [
        (0, 88, (ALFA, BRAVO)),
        (92, 156, (BRAVO, CHARLIE)),
    ]


def test_a_pass_of_a_map_that_does_not_say_its_notebooks_is_of_one_block():
    # One from before the sources has the two of them for one. Two blocks of one number are two
    # all the same, and so are those of a map that something else made, with one name for a walk.
    log, (alfa, bravo, charlie) = walk(ALONG), each_80_s(ALONG)
    mine, theirs = (
        by_notebook(log, "", alfa, KIOSK, bravo),
        by_notebook(log, "", alfa, bravo, charlie),
    )
    both = put_together(mine, theirs)
    assert len({one.walk for one in both}) == 2 and len(passes_in(both)) == 3
    alike = [replace(one, walk="de ayer") for one in log]
    assert len(passes_in(alike)) == len({one.recording for one in alike}) == 2
    # And what names no pass goes on naming none.
    unnamed = [replace(one, walk="", cycle=None) for one in theirs]
    assert {one.walk for one in as_one([*both, *unnamed])[len(both) :]} == {""}
    # Of what does not say when it was there is no telling which pass it is of. Those come last.
    timeless = [replace(one, time=None) for one in theirs]
    names = [one.walk.rpartition("#")[2] for one in as_one([*timeless, *mine])]
    assert set(names[len(theirs) :]) == {"0", "1"} and min(names[: len(theirs)]) == "2"


def test_what_another_laptop_heard_is_of_the_pass_whichever_notebook_has_it():
    log, corners = walk(LONGER), each_80_s(LONGER)
    halves = by_notebook(log, "una", *corners[:4]), by_notebook(log, "otra", *corners[2:])
    read = as_one([*put_together(*halves), *walk(LONGER, **LAPTOP)])
    assert len({one.outing for one in read}) == 1 and map_summary(read).walks == 5
    cards = {}
    for one in read:
        cards.setdefault(one.walk, set()).add(one.recording)
    assert [len(each) for each in cards.values()] == [2] * 5


def somebody_out(any_of):
    """Some corners of a town in the order that somebody was at them, and when that was."""
    at, seconds, way = (2, 2), 0, (0, 1)
    been = [(at, seconds)]
    for _ in range(any_of.randint(4, 10)):
        ways = [way, way, (-way[0], -way[1]), (way[1], way[0]), (-way[1], -way[0])]
        way = any_of.choice([(a, b) for a, b in ways if 0 <= at[0] + a < 4 and 0 <= at[1] + b < 4])
        at, seconds = (at[0] + way[0], at[1] + way[1]), seconds + any_of.randint(60, 110)
        been.append((at, seconds))
    return been


def a_notebook_of(any_of, name, been, log):
    """A notebook of a walk from some corner of it to another, with some of them late and without
    some of the ones that it went straight on at: each scan that it has a place for, with its name
    and with from which to which of all the corners that the walk was at its block goes."""
    first, last = sorted(any_of.sample(range(len(been)), 2))
    corners, which = [], []
    for at in range(first, last + 1):
        (row, column), seconds = been[at]
        if first < at < last and any_of.random() < 0.3:
            (up, left), (down, right) = been[at - 1][0], been[at + 1][0]
            if (up == down) != (left == right):
                continue
        name_of_it = f"Calle {row} y {column}"
        corners.append(
            (name_of_it, (100 * column, 100 * row), seconds + any_of.choice((0, 0, 3, 17)))
        )
        which.append(at)
    legs = list(pairwise(which))
    return [
        (one, name, legs[int(one.walk.rpartition("#")[2])])
        for one in by_notebook(log, name, *corners, placed=False)
    ]


@pytest.mark.parametrize("seed", range(8))
def test_each_time_down_a_block_has_a_name_and_each_name_is_one_time(seed):
    # With no coordinates a block is the two corners that a notebook has for its ends, and from
    # which to which of all that the walk was at it goes says which time down it that was.
    any_of = random.Random(seed)
    for _ in range(30):
        been = somebody_out(any_of)
        log = [
            Fingerprint(Place("", "", 0.0), (), time=NOON + timedelta(seconds=second), cycle=second)
            for second in range(0, been[-1][1] + 20, 4)
        ]
        names = ("una", "otra", "tercera")[: any_of.randint(2, 3)]
        notebooks = [a_notebook_of(any_of, name, been, log) for name in names]
        found, twice = {}, any_of.random() < 0.2  # as `cat` has them, each scan by all of them
        for one, name, leg in (each for notebook in notebooks for each in notebook):
            found.setdefault((one.cycle, name if twice else ""), (one, name, leg))
        # One scan alone does not say which way it was gone down, and that is for another test.
        many = Counter((name, leg) for _, name, leg in found.values())
        kept = [(one, leg) for one, name, leg in found.values() if many[name, leg] > 1]
        prints, legs = [one for one, _ in kept], [leg for _, leg in kept]
        read = as_one(prints)
        assert [one.as_written for one in read] == prints
        which = {(one.walk, leg) for one, leg in zip(read, legs, strict=True)}
        assert len(which) == len({name for name, _ in which}) == len({leg for _, leg in which})
        # Whatever order the map has them in, and read again.
        assert told(as_one(any_of.sample(prints, len(prints)))) == told(read) == told(as_one(read))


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


@pytest.mark.parametrize("seed", range(6))
def test_what_is_left_of_a_map_is_the_map_that_never_had_the_walk(seed):
    # Whatever goes out said something of the others: what their corners are called, where a long
    # block of theirs is cut, in which town they were, and where, for who has no coordinates. It was
    # all still there, so a map was checked against a walk with what that very walk says of it.
    any_of, said = random.Random(seed), 0
    for _ in range(8):
        walks = [
            [replace(one, source=one.outing) for one in somebody(any_of, day)[0]]
            for day in range(any_of.randint(3, 6))
        ]
        sources = {
            one.source: Source(one.source, "", FileRead(), given_by=("Ana",) * any_of.randint(0, 1))
            for one, *_ in walks
        }
        known = as_one([one for each in walks for one in each], sources)
        lookups = Lookups(known)
        for out in walks:
            others = [one for each in walks if each is not out for one in each]
            never = told(as_one(others, sources))
            rest, itself = without_walk(known, records_of(out))
            assert told(rest) == never and itself == (out[0].outing,)
            held = lookups.rest(walk_of(out[0].outing), by_outing=True)
            assert told(held) == never
            left = [one for one in known if one.outing != out[0].outing]
            said += told(left) != never
            # And in the words of the whole map each of them is where that has it, or as near to it
            # as the two have the corners: on the same block, or on the next one at their corner.
            for one, was in zip(held, left, strict=True):
                place = held.told(Location(one.place, 1.0, 1, 0.0, outings=(one.outing,))).place
                assert place.coordinates == one.place.coordinates
                if place.key == was.place.key:
                    assert isclose(place.fraction, was.place.fraction, abs_tol=0.1)
                    if was.as_written.place.length_m:
                        assert isclose(place.length_m, was.place.length_m, rel_tol=0.15)
                else:
                    assert {*place.key} & {*was.place.key}
                    assert all(min(at, 1 - at) < 0.1 for at in (place.fraction, was.place.fraction))
        # And as it was on each of those days, with what had been walked by then.
        rest = known
        for day in reversed(range(len(walks))):
            before = told(as_one([one for each in walks[:day] for one in each], sources))
            for some in (known, rest):
                rest, since = as_of(some, NOON + timedelta(days=day))
                assert told(rest) == before and walks[day][0].outing in since
                assert len(since) == (len(walks) - day if some is known else 1)
    assert said > 10


def test_no_answer_to_a_walk_goes_by_what_its_own_notebook_says():
    # The street is known by somebody who has no coordinates, and the end of it by another who has.
    # With the walk that was held out still saying where the first had been, every answer to it was
    # where it says that it was itself. With its notebook a hundred metres off the answers were as
    # much off, and the error that they were given was the same.
    others = [*unplaced(walk(MINE)), *walk(MINE[2:], THIRD, LATER)]
    own = walk(MINE, OTHER, LATER + timedelta(days=5))
    north = 100 / METRES_A_DEGREE
    # Only of the ones that somebody else has the place of is it known that two names are of one.
    ways = {mine: mine for mine, _ in MINE} | {
        mine: theirs for (mine, _), (theirs, _) in zip(MINE[2:], THEIRS[2:], strict=True)
    }
    notebooks = {
        "as it was": own,
        "all of it off": [
            replace(one, place=replace(one.place, lat=one.place.lat + north)) for one in own
        ],
        "other names": [in_other_words(one, ways) for one in own],
        "a corner less": walk([MINE[0], *MINE[2:]], OTHER, LATER + timedelta(days=5)),
        "no coordinates": unplaced(own),
    }
    answers = {}
    for called, prints in notebooks.items():
        known = as_one([*others, *prints])
        results = [one for one in check_map(known) if one.outing == OTHER]
        answers[called] = [
            (one.found.place.coordinates, one.found.score, one.found.matches) for one in results
        ]
        assert not any(one.wrong_stretch or one.abstained for one in results)
        assert {one.found.place.key for one in results} <= keys(known)
        # What is off is told to be where somebody else says where the block is, and only there.
        off = 100 if called == "all of it off" else 0
        for one in results:
            if one.error_m is not None:
                wrong = one.error_m - off * (one.found.place.coordinates is not None)
                assert abs(wrong) < 15
    first, *rest = answers.values()
    assert rest == [first] * 4
    # Nobody else says where the street is, and somebody does say where the end of it is.
    assert Counter(where is None for where, *_ in first) == {True: 40, False: 20}


def in_other_words(one, ways):
    """A fingerprint by a notebook that calls each corner what `ways` has for it."""
    place = one.place
    start, end, fraction = canonical(ways[place.name_from], ways[place.name_to], place.fraction)
    return replace(one, place=replace(place, name_from=start, name_to=end, fraction=fraction))


def test_an_answer_is_told_in_the_words_of_the_map_that_was_asked():
    # The corners go by what the older of the two calls them, and the long block of the other is cut
    # where that one has a corner. With it out of the map neither is so, and an answer on the right
    # block was on another street. That one has the long block from its other end as well, and is
    # half a scan behind, for a scan at a corner to be as like the block before as the next.
    late = [("Yí y Rubio", (-2.5, 0)), ("Charlie y Rubio", C), ("Charlie y Delta", D)]
    older = walk(MINE)
    known = as_one([*older, *walk(late, OTHER, LATER)])
    assert keys(known) == keys(older)
    rest = Lookups(known).rest(walk_of(older[0].outing), by_outing=True)
    assert keys(rest) == {("charlie y rubio", "yi y rubio"), ("charlie y delta", "charlie y rubio")}
    results = check_map(known)
    assert not any(one.abstained or one.wrong_stretch or one.error_m > 15 for one in results)
    other = [one.found.alternative for one in results if one.found.alternative]
    assert other and {place.key for place in other} <= keys(known)
    # Where it is on the block of the map is where it is on the ground, and as far as that is long.
    ends = {folded(name): at for name, at in MINE}
    for place in [one.found.place for one in results] + other:
        (east, north), (to_east, to_north) = (ends[corner] for corner in place.key)
        east, north = (
            a + place.fraction * (b - a) for a, b in ((east, to_east), (north, to_north))
        )
        assert distance_metres(*place.coordinates, *where(east, north)) < 3.0
        assert isclose(place.length_m, 100.0, abs_tol=3.0)
    # And so is all that an answer has of a place: a quarter of the way back is on the second half.
    (long,) = {one.place.stretch for one in rest if "Yí y Rubio" in one.place.stretch}
    here, there = Place(*long, 0.25, *where(150, 0), 200.0), Place(*long, 0.9, *where(20, 0), 200.0)
    found = rest.told(Location(here, 0.8, 1, 0.1, there, outings=(OTHER,), settled=2, alone=here))
    assert found.place == found.alone != found.alternative and found.settled == 2
    assert isclose(found.place.metres(found.spread), here.metres(0.1), abs_tol=0.5)
    for place, block, share, east in (
        (found.place, MINE[1:3], 0.5, 150),
        (found.alternative, MINE[:2], 0.2, 20),
    ):
        assert place.stretch == tuple(name for name, _ in block)
        assert isclose(place.fraction, share, abs_tol=0.02)
        assert place.coordinates == where(east, 0) and isclose(place.length_m, 100.0, abs_tol=2.0)
    assert rest.told(None) is None


def test_an_answer_is_by_the_notebook_that_it_rests_on_where_that_is_of_another_corner():
    # With no coordinates a notebook is of the town that the map has, and with a walk of its own
    # town in it of that one. So one block of what is left is two of the map, and which of the two
    # an answer is on is for the walk to say that heard it.
    there = [*MINE, ("Delta y Zelmar", (100, 100))]
    silent = unplaced(walk(there, THIRD, LATER, **ANOTHER_TOWN))
    others = [*walk([*MINE, ("Delta y Yí", (300, 100))]), *silent]
    known = as_one([*others, *walk(there, OTHER, LATER + timedelta(days=1), **ANOTHER_TOWN)])
    rest = Lookups(known).rest("bbbb", by_outing=True)
    for prints, alike in ((rest, 3), (known, 0)):
        first, second = (
            keys(one for one in prints if one.outing == outing)
            for outing in (others[0].outing, THIRD)
        )
        assert len(first & second) == alike
    results = [one for one in check_map(known) if one.outing == OTHER]
    assert len(results) == 80 and {one.found.outings for one in results} == {(THIRD,)}
    assert not any(one.wrong_stretch for one in results)


def test_what_is_backed_by_the_walk_that_it_is_of_is_told_so_by_whichever_laptop():
    # One walk by two laptops, the first of which was on for no more than a block. With that block
    # held out what is left goes by the name that the other gave it, as if it were another walk.
    first, second = walk(LONGER)[:20], walk(LONGER, **LAPTOP)
    known = as_one([*first, *second])
    (outing,) = {one.outing for one in known}
    assert outing == first[0].outing
    held = check_map(known)
    assert {name for one in held if one.found for name in one.found.outings} == {outing}
    assert all(one.own_outing_only for one in held if one.found)


def test_a_list_that_nobody_made_one_is_asked_as_it_is():
    mine, theirs = walk(MINE), walk(THEIRS, OTHER, LATER)
    rests = [
        Lookups([*mine, *theirs]).rest("bbbb", by_outing=True),
        without_walk([*mine, *theirs], records_of(theirs))[0],
        as_of(iter([*mine, *theirs]), LATER)[0],
    ]
    for rest in rests:
        assert all(one is was for one, was in zip(rest, mine, strict=True))
    assert all(one.wrong_stretch for one in check_map([*mine, *theirs]))
    third = walk(MINE, THIRD, LATER + timedelta(days=1))
    rest = Lookups([*mine, *theirs, *third]).rest("cccc", by_outing=True)
    assert all(one is was for one, was in zip(rest, [*mine, *theirs], strict=True))
    # And what somebody picked out of a map that was read is made one again. Here the names are by
    # the one that is not there any more, and where the first had been is by the two others.
    older, silent = walk(THEIRS, THIRD, NOON - timedelta(days=1)), unplaced(mine)
    placed = walk(MINE, OTHER, LATER)
    known = [one for one in as_one([*older, *placed, *silent]) if one.outing != THIRD]
    assert type(known) is list and not keys(known) & keys(silent)
    assert list(without_walk(known, records_of(placed))[0]) == silent
    assert list(as_of(known, LATER)[0]) == silent
    held = check_map(known)
    assert not any(one.wrong_stretch or one.abstained for one in held)
    assert [one.found.place.coordinates is None for one in held] == [True] * 60 + [False] * 60
    # With nothing of it out it is what was given.
    another_day = records_of(walk(MINE, "x/eeee", LATER + timedelta(days=3)))
    rest, itself = without_walk(known, another_day)
    assert itself == () and all(one is was for one, was in zip(rest, known, strict=True))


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
