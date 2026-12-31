"""Whether `--check-corners` finds a corner that a walk was not at, and names none that it was.

    uv run python samples/dolores_gps/check_places.py \
      > samples/dolores_gps/dolores-gps-places.txt

The three outings are each checked by what the others heard, both of them and each one alone. With
every corner as it was noted there should be none to name.

What that goes by is given as well, for the ones that are right and for the ones of the stretches
below: how far from each corner the scans from around it are put, and how much less like what others
heard at it they are than like what they heard there. And how much like that they are where nobody
else was at the corner, as on a street that is new to the map: with every street of each outing in
turn left out of what the others heard, with all that ends at it.

Then some of them are noted as what they are not. A stretch of a street is noted as the one that
goes beside it and crosses the same streets, all of the ones that there are. One corner in six is
noted as the nearest one that has a street in common with it, or as the furthest one of its walk,
each of them in turn: half of the time by its name and where that is, and half by where it is alone.
It is counted how many of those are named, and how many of the rest.

A notebook may be all of it wrong. Its watch is some minutes off, and each corner is where the walk
was some blocks before or after. It is that of another walk, begun as this log was. Or it is of
somebody who notes each corner some seconds before or after passing it, and what there is to say of
that is a number for the whole of it. That is done `DRAWS` times over by each hand. And the third
outing is gone through against its GPS (`Rerun`) on a map of the first two with the second one by
each of those hands, and without it, for what such a walk is worth to whoever uses the map.

A map may have had the wrong one for a year before somebody else goes down there. So each of those
stretches is put in a map, one of the other two outings arrives, by its own notebook, and it is
counted whether it is told that one of the two is off, and which. That is done with the third in the
map as well, which is what can say so. And with what the third heard on the street that it was, or
on the street that it was noted as, left out, which is done with one stretch of every four. It is
counted too with all of one notebook off, by a watch or for being that of another walk, as that one
arrives or as one of the others does, and by a watch that is less than a minute off.

And the three are set to one hour of one day, as those of some people who go out to map a town at
once, with one of those stretches in the notebook of each.
"""

import sys
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import timedelta
from functools import cache
from itertools import pairwise, product
from pathlib import Path
from random import Random
from statistics import median, median_low

sys.path.insert(0, str(Path(__file__).resolve().parent))  # for the processes of the pool

from check_corners import NAMES, others_than, placed, prints
from check_gps import HERE
from check_off_the_map import table
from check_pace import OUTINGS

from enodia.astray import AWAY_M, LEAST_FOUND, _middle, _near
from enodia.corners import HAND_S, _but_for, _Walk, check_map_corners, check_points
from enodia.fingerprint import canonical
from enodia.netlog import read_log, records_for_outing
from enodia.reconcile import corner_streets, distance_metres
from enodia.replay import ROWS, Rerun, column
from enodia.track import GpsTrack

BESIDE_M = 125  # a street that goes beside another, or a corner that is near another
LEAST_CORNERS = 3  # in a row on one street, for it to be a stretch of it
EVERY = 6  # one corner of so many is noted wrong at once
WATCH_S = (90, -180, 420, 800)
A_LITTLE_S = (20, -30, 45)  # and one that is off by little more than what shows
HANDS_S = (0, 2, 4, 6, 12)
DRAWS = 4
# Half of what falls as a bell does is within this share of how wide it is.
HALF_OF_IT = 0.6745


def streets(name):
    return frozenset(corner_streets(name) or ())


@cache
def town():
    """Every corner that some outing noted, by its two streets: its name, and where it is."""
    found = {}
    for which in range(3):
        for one in placed(which).waypoints:
            found.setdefault(streets(one.name), (one.name, one.coordinates))
    return found


def alone(which):
    """The other two, each by itself."""
    return [other for other in range(3) if other != which]


# --- Notebooks that are wrong --------------------------------------------------


def with_its_watch_off(which, late):
    """The corners of an outing by a watch that is so many seconds late."""
    return [
        replace(one, time=one.time + timedelta(seconds=late)) for one in placed(which).waypoints
    ]


def by_that_of(which, whose):
    """The corners of another outing, begun as the log of this one was."""
    theirs = placed(whose).waypoints
    began = placed(which).waypoints[0].time - theirs[0].time
    return [replace(one, time=one.time + began) for one in theirs]


# The notebooks that are off, all of them: whose each is, what makes it so, and by how much or by
# whose. The first two outings went by the same corners in the same order and at the same pace, so
# the notebook of one is about right for the other.
OFF = [
    *((which, with_its_watch_off, late) for which, late in product(range(3), WATCH_S)),
    *((which, by_that_of, whose) for which, whose in ((0, 2), (1, 2), (2, 0), (2, 1))),
]
OFF_BY_LESS = [(which, with_its_watch_off, late) for which, late in product(range(3), A_LITTLE_S)]


def noted_as(which, other):
    """The corners of an outing with some of them as others: each by its name and where it is, or
    by where it is and under the name that it has."""
    points = list(placed(which).waypoints)
    for at, (name, (lat, lon)) in other.items():
        points[at] = replace(points[at], name=name or points[at].name, lat=lat, lon=lon)
    return points


def by_notebook(which, points, name=None):
    """What an outing heard, with each scan where a notebook puts it: as far along the straight line
    from one corner to the next as the time that had gone by."""
    times, found = [one.time for one in points], []
    for one in prints(which):
        leg = bisect_right(times, one.time) - 1
        if not 0 <= leg < len(points) - 1:
            continue
        (start, end), gone = points[leg : leg + 2], one.time - times[leg]
        gone /= times[leg + 1] - times[leg]
        first, second, fraction = canonical(start.name, end.name, gone)
        (lat, lon), (to_lat, to_lon) = start.coordinates, end.coordinates
        there = replace(
            one.place,
            name_from=first,
            name_to=second,
            fraction=fraction,
            lat=lat + gone * (to_lat - lat),
            lon=lon + gone * (to_lon - lon),
            length_m=distance_metres(lat, lon, to_lat, to_lon),
        )
        outing = name or one.outing
        found.append(replace(one, place=there, outing=outing, walk=f"{outing}#{leg}"))
    return found


def stretches(which):
    """The stretches of an outing down one street, as (first corner, last corner, street)."""
    each = [streets(one.name) for one in placed(which).waypoints]
    at = 0
    while at < len(each) - 1:
        ends = {}
        for street in sorted(each[at]):
            to = at
            while to + 1 < len(each) and street in each[to + 1] and each[to + 1] != each[to]:
                to += 1
            ends[street] = to
        street = max(ends, key=ends.get)
        if ends[street] - at + 1 >= LEAST_CORNERS:
            yield at, ends[street], street
        at = max(ends[street], at + 1)


@cache
def on_the_next_street(which):
    """Each stretch of an outing as each street that goes beside it and crosses the same ones."""
    found, every = [], town()
    for first, last, street in stretches(which):
        crossed = [
            streets(placed(which).waypoints[at].name) - {street} for at in range(first, last + 1)
        ]
        for other in sorted({one for key in every for one in key} - {street}.union(*crossed)):
            keys = [frozenset({other, *cross}) for cross in crossed]
            if not all(key in every for key in keys):
                continue
            there = {at: every[key] for at, key in enumerate(keys, first)}
            if max(apart(which, at, where) for at, (_, where) in there.items()) < BESIDE_M:
                found.append(there)
    return found


def apart(which, at, where):
    return distance_metres(*placed(which).waypoints[at].coordinates, *where)


def nearest(which, at):
    """The corner nearest to one of those that have a street in common with it, but for the two that
    the walk was at before and after."""
    points = placed(which).waypoints
    mine, beside = (
        streets(points[at].name),
        [streets(one.name) for one in points[max(at - 1, 0) :][:3]],
    )
    near = [
        (apart(which, at, where), name, where)
        for key, (name, where) in town().items()
        if key & mine and key not in beside
    ]
    away, name, where = min(near, default=(BESIDE_M, None, None))
    return (name, where) if away < BESIDE_M else None


def furthest(which, at):
    """The one of the walk that is the furthest from another of it."""
    there = max(placed(which).waypoints, key=lambda one: apart(which, at, one.coordinates))
    return there.name, there.coordinates


@cache
def wrong():
    """Every notebook with some of its corners wrong: what is wrong with it, whose it is, and which
    corners those are."""
    found = [
        ("a stretch, as next to it", which, other)
        for which in range(3)
        for other in on_the_next_street(which)
    ]
    for (what, other), which, first in product(
        (("near it", nearest), ("far off", furthest)), range(3), range(EVERY)
    ):
        corners = range(first, len(placed(which).waypoints), EVERY)
        some = {at: there for at in corners if (there := other(which, at)) is not None}
        if first % 2:
            some = {at: (None, where) for at, (_, where) in some.items()}
        found.append((f"one, as another {what}", which, some))
    return found


# --- What is said of them ------------------------------------------------------


def as_noted(asked):
    which, others = asked
    known = [one for other in others for one in prints(other)]
    return check_points(placed(which).waypoints, prints(which), known)


def of_each_corner(asked):
    """How far from each corner of an outing what it heard around it is put, how much like what was
    heard there that is, and how much like what others heard at the corner, or None where nobody
    did. It is what `enodia.astray` goes by, for the corners that this has something to say of."""
    which, others, nth, new = asked
    other = {} if nth is None else wrong()[nth][2]
    points = noted_as(which, other)
    own = by_notebook(which, points) if other else prints(which)
    known = [one for some in others for one in prints(some)]
    if new is not None:
        known = [one for one in known if not any(new in streets(end) for end in one.place.stretch)]
    walk = _Walk(points, own, _but_for(own, known))
    noted = [walk.seconds(one.time) for one in points]
    when, lengths = [second for second, _ in walk.scans], [leg.length_m for leg in walk.legs]
    found = []
    for at, point in enumerate(points):
        if (other and at not in other) or (new is not None and new not in streets(point.name)):
            continue
        scans = [walk.scans[one][1] for one in _near(at, noted, lengths, when)]
        ends = walk.around.ends_at(point)
        like = [one for scan in scans if (one := walk.around.like(scan, ends)) is not None]
        put = [one for scan in scans if (one := walk.around.put(scan)) is not None]
        if len(put) >= LEAST_FOUND:
            away = distance_metres(
                *point.coordinates, *_middle([one.place.coordinates for one in put])
            )
            there = median(one.rssi_cosine for one in put)
            found.append((away, there, median_low(like) if like else None))
    return found


def in_a_hundred(some, *many):
    """What so many in a hundred of some numbers are under."""
    some = sorted(some)
    return [some[min(int(len(some) * one / 100), len(some) - 1)] for one in many]


def of_what_it_goes_by(pool, out):
    beside = [nth for nth, (what, _, _) in enumerate(wrong()) if what.startswith("a stretch")]
    kinds = {
        "right": [(which, some, None, None) for which, some in CONFIGURATIONS],
        "on the street beside": [
            (which, alone(which), nth, None) for nth in beside[::2] for which in [wrong()[nth][1]]
        ],
        "right, and it is new": [
            (which, alone(which), None, street)
            for which in range(3)
            for street in sorted(
                {one for each in placed(which).waypoints for one in streets(each.name)}
            )
        ],
    }
    found = {
        kind: [one for some in pool.map(of_each_corner, asked) for one in some]
        for kind, asked in kinds.items()
    }
    nobody = [(away, there) for away, there, _ in found.pop("right, and it is new")]
    many = (1, 5, 50, 95, 99)
    columns = ("corners", *(f"{one} in 100" for one in many))
    table(
        "How far from a corner what was heard around it is put: so many are under",
        columns,
        [
            (
                kind,
                (
                    len(some),
                    *(f"{one:.0f} m" for one in in_a_hundred((a for a, _, _ in some), *many)),
                ),
            )
            for kind, some in found.items()
        ],
        out,
    )
    rows = []
    for kind, some in found.items():
        share = [here / there for _, there, here in some if here is not None]
        rows.append((kind, (len(share), *(f"{one:.2f}" for one in in_a_hundred(share, *many)))))
    table("And how much less like it than like what was heard there", columns, rows, out)
    far = [there for away, there in nobody if away >= AWAY_M]
    print(
        f"\nOn a street that is new, what was heard at {len(nobody)} corners is put somewhere, "
        f"{len(far)} of them {AWAY_M:.0f} m\naway or more, and is at the most {max(far):.2f} like "
        "what others heard there.",
        file=out,
    )


# Which outing is asked, and by which others.
CONFIGURATIONS = [
    (which, others)
    for which in range(3)
    for others in (alone(which), *([one] for one in alone(which)))
]


def of_right_ones(pool, out):
    found = list(pool.map(as_noted, CONFIGURATIONS))
    many, named = (
        sum(map(len, each))
        for each in zip(*((one.points, one.elsewhere) for one in found), strict=True)
    )
    print(
        "Every corner as it was noted, by what both of the others heard and by what each did:\n"
        f"{named} of {many} are named as ones that the walk was not at.",
        file=out,
    )
    table(
        "At how many of them it is said to have been",
        ("by both", "by the first of them", "by the second"),
        [
            (name, [f"{len(one.there)} of {len(one.points)}" for one in found[3 * at :][:3]])
            for at, name in enumerate(NAMES)
        ],
        out,
    )
    table(
        "How far from when it was passed half of them were noted, by both",
        ("s",),
        [(name, (f"{found[3 * at].hand_s:.1f}",)) for at, name in enumerate(NAMES)],
        out,
    )


def of_one(nth):
    _, which, other = wrong()[nth]
    points = noted_as(which, other)
    found = check_points(points, by_notebook(which, points), others_than(which))
    named = {one.at for one in found.elsewhere}
    return len(other), len(named & other.keys()), len(named - other.keys()), len(found.off)


def of_wrong_ones(pool, out):
    came = {}
    for (what, _, _), found in zip(wrong(), pool.map(of_one, range(len(wrong()))), strict=True):
        came.setdefault(what, []).append(found)
    rows = []
    for what, each in came.items():
        many, named, right, _ = map(sum, zip(*each, strict=True))
        rows.append(
            (what, (len(each), f"{named} of {many}", sum(one[1] > 0 for one in each), right))
        )
    table(
        "Corners noted as what they are not, by what both of the others heard",
        ("notebooks", "corners named", "notebooks with any", "right ones named"),
        rows,
        out,
    )


def of_a_watch(asked):
    which, late = asked
    points = with_its_watch_off(which, late)
    found = check_points(points, by_notebook(which, points), others_than(which))
    return found.whole_s, len(found.elsewhere)


def of_another(asked):
    which, whose = asked
    points = by_that_of(which, whose)
    found = check_points(points, by_notebook(which, points), others_than(which))
    return len(found.there), len(found.elsewhere), len(points), found.another, found.whole_s


def by_a_hand(which, much, draw=0):
    """The notebook of an outing with each corner some seconds off, half of them by more than so
    many."""
    chance, right = Random(f"{which} {much} {draw}"), placed(which).waypoints
    while True:  # until none of them comes past the next
        points = [
            replace(one, time=one.time + timedelta(seconds=chance.gauss(0, much / HALF_OF_IT)))
            for one in right
        ]
        if min(after.time - one.time for one, after in pairwise(points)) > timedelta(seconds=1):
            return points


def of_a_hand(asked):
    which, *hand = asked
    points = by_a_hand(which, *hand)
    found = check_points(points, by_notebook(which, points), others_than(which))
    return found.hand_s, found.loose, bool(found.off), len(found.elsewhere)


def on_the_map(much):
    """The third outing on the first two, with the second by a hand or without it."""
    known = list(prints(0))
    if much is not None:
        known += by_notebook(1, by_a_hand(1, much))
    records = records_for_outing(read_log(OUTINGS[2][1]))
    check = Rerun(known, records, GpsTrack(HERE / "dolores-gps-track.jsonl")).check()
    return column([one for one in check.compared if one.on_map], on_map=True)[1:]


def of_whole_ones(pool, out):
    asked = list(product(range(3), WATCH_S))
    found = dict(zip(asked, pool.map(of_a_watch, asked), strict=True))
    table(
        "A watch that is so far off: how late it says that all of them are",
        [f"{late} s" for late in WATCH_S],
        [
            (name, [f"{found[which, late][0] or 0:.0f} s" for late in WATCH_S])
            for which, name in enumerate(NAMES)
        ],
        out,
    )
    print(
        f"\nOf those {sum(away for _, away in found.values())} corners are named as ones that the "
        "walk was not at.",
        file=out,
    )
    asked = [(which, whose) for which in range(3) for whose in alone(which)]
    rows = []
    for (which, whose), (there, away, many, another, whole) in zip(
        asked, pool.map(of_another, asked), strict=True
    ):
        said = "of another walk" if another else "all of it off" if whole is not None else "nothing"
        rows.append(
            (f"{NAMES[which]}, {NAMES[whose]}", (f"{there} of {many}", f"{away} of {many}", said))
        )
    table(
        "The log of one and the notebook of another: at how many corners it was",
        ("was there", "was not", "said to be"),
        rows,
        out,
    )
    first, second = (placed(which).waypoints for which in (0, 1))
    assert [streets(one.name) for one in first] == [streets(one.name) for one in second]
    apart_s = max(
        abs((one.time - first[0].time) - (other.time - second[0].time)).total_seconds()
        for one, other in zip(first, second, strict=True)
    )
    print(
        f"\n{NAMES[0]} and {NAMES[1]} went past the same {len(first)} corners in the same order,\n"
        f"and with both begun at once they were {apart_s:.0f} s apart at the most.",
        file=out,
    )
    asked = [
        (which, much, draw)
        for much in HANDS_S
        for draw in range(DRAWS if much else 1)
        for which in range(3)
    ]
    came = {}
    for (_, much, _), found in zip(asked, pool.map(of_a_hand, asked), strict=True):
        came.setdefault(much, []).append(found)
    rows = []
    for much, each in came.items():
        says, loose, late, away = zip(*each, strict=True)
        rows.append(
            (
                f"{much} s" if much else "as they were noted",
                (
                    len(each),
                    *(f"{one:.1f} s" for one in (min(says), median(says), max(says))),
                    sum(loose),
                    sum(late),
                    sum(away),
                ),
            )
        )
    table(
        "Half of the corners noted this far off or more: how far it says that is",
        (
            "notebooks",
            "at the least",
            "median",
            "at the most",
            "said to be off",
            "with some late",
            "places named",
        ),
        rows,
        out,
    )
    print(f"\nIt is said to be off from {HAND_S} s on.", file=out)
    hands = [None, 0, *HANDS_S[-2:]]
    table(
        "The third outing on a map of the first two, with the corners of the second so far off",
        ROWS[1:],
        [
            ("without the second" if much is None else f"{much} s" if much else "as noted", found)
            for much, found in zip(hands, pool.map(on_the_map, hands), strict=True)
        ],
        out,
    )


# --- A map that had the wrong one ----------------------------------------------


# What there is of the third outing in the map: nothing, all of it, or all but what it heard on the
# street that the stretch was on, or on the one that it was noted as.
THIRD = {
    "with nobody else in it": None,
    "with a third one": (),
    "a third only where it was": ("noted",),
    "a third only where noted": ("was",),
}


# And one of how many of the stretches it is done with.
EACH_OF = {None: 2, (): 1, ("noted",): 4, ("was",): 4}
# What is told of the two as somebody arrives, in how many of the times that it was tried.
TOLD = ("of them", "it is that one", "one of the two", "nothing said", "a right one for sure")


def told(which, others, points, came, corners):
    """What is told as an outing arrives where one has a notebook with some `corners` of it wrong,
    or all of it: how many of those, how many right ones, and whether it is told for sure."""
    known = [*by_notebook(which, points, "wrong"), *(one for each in others for one in each)]
    named, right, settled = 0, 0, True
    for one in check_map_corners(known, {}, only=["wrong" if came == which else NAMES[came]]):
        off = {each.at for each in one.checked.elsewhere}
        settled = settled and all(each.rival is None for each in one.checked.elsewhere)
        if one.checked.all_off:
            off.update(range(len(one.checked.points)))
            settled = settled and not one.checked.or_else
        of_those = len(off & set(corners)) if one.outing == "wrong" else 0
        named, right = named + of_those, right + len(off) - of_those
    return named, right, settled


def row_of(name, each):
    """What was told each time, as it goes in a table of those."""
    said = [(right, settled) for named, right, settled in each if named or right]
    return (
        name,
        (
            len(each),
            sum(settled and not right for right, settled in said),
            sum(not settled for _, settled in said),
            len(each) - len(said),
            sum(right > 0 for right, settled in said if settled),
        ),
    )


def of_an_older(asked):
    """What is told as an outing arrives where another has a stretch of it wrong."""
    nth, without = asked
    _, whose, other = wrong()[nth]
    came, third = alone(whose)[:: 1 if nth % 2 else -1]
    ends = {
        "noted": {streets(name) for name, _ in other.values()},
        "was": {streets(placed(whose).waypoints[at].name) for at in other},
    }
    others = [prints(came)]
    if without is not None:
        gone = {end for street in without for end in ends[street]}
        others += [
            [one for one in prints(third) if gone.isdisjoint(map(streets, one.place.stretch))]
        ]
    return told(whose, others, noted_as(whose, other), came, other)


def of_older_ones(pool, out):
    stretch = [nth for nth, (what, _, _) in enumerate(wrong()) if what.startswith("a stretch")]
    asked = [(nth, without) for without in THIRD.values() for nth in stretch[:: EACH_OF[without]]]
    came = {}
    for (_, without), found in zip(asked, pool.map(of_an_older, asked), strict=True):
        came.setdefault(without, []).append(found)
    table(
        "A stretch that was wrong in the map already, as an outing that is right arrives",
        TOLD,
        [row_of(name, came[without]) for name, without in THIRD.items()],
        out,
    )


def of_one_that_is_off(asked):
    """What is told as an outing arrives where all of the notebook of one is off."""
    (which, how, what), others, came = asked
    points = how(which, what)
    return told(which, map(prints, others), points, came, range(len(points)))


def of_ones_that_are_off(pool, out):
    asked = []
    for name, some, third in (
        ("with nobody else in it", OFF, False),
        ("with a third one", OFF, True),
        ("with a third one, by less", OFF_BY_LESS, True),
    ):
        for nth, one in enumerate(some):
            others = alone(one[0]) if third else [alone(one[0])[nth // 2 % 2]]
            # Each of them arrives in its turn, and the one that is off is one of those.
            asked.append((name, (one, others, [one[0], *others][nth % (len(others) + 1)])))
    came = {}
    found = pool.map(of_one_that_is_off, [one for _, one in asked])
    for (name, _), one in zip(asked, found, strict=True):
        came.setdefault(name, []).append(one)
    table(
        "All of a notebook off, by its watch or for being that of another, as one arrives",
        TOLD,
        [row_of(name, each) for name, each in came.items()],
        out,
    )


def of_one_hour(which):
    """The three at once, with the first of the stretches of one of them wrong."""
    known, began = [], placed(0).waypoints[0].time
    other = on_the_next_street(which)[0]
    for one in range(3):
        points = noted_as(one, other) if one == which else placed(one).waypoints
        later = began + timedelta(minutes=one) - points[0].time
        known += [replace(each, time=each.time + later) for each in by_notebook(one, points)]
    found = list(check_map_corners(known, {}))
    away = [{each.at for each in one.checked.elsewhere} for one in found]
    return (
        [f"{len(one.checked.there)} of {len(one.checked.points)}" for one in found],
        f"{len(away[which] & other.keys())} of {len(other)}",
        len(away[which] - other.keys()) + sum(len(away[one]) for one in alone(which)),
    )


def of_all_at_once(pool, out):
    table(
        "The three at one hour of one day, with a stretch wrong in the notebook of one",
        (*(f"{name} was at" for name in NAMES), "wrong ones named", "right ones"),
        [
            (f"in that of {name}", (*there, named, right))
            for name, (there, named, right) in zip(
                NAMES, pool.map(of_one_hour, range(3)), strict=True
            )
        ],
        out,
    )


def report(out):
    with ProcessPoolExecutor() as pool:
        of_right_ones(pool, out)
        of_what_it_goes_by(pool, out)
        of_wrong_ones(pool, out)
        of_whole_ones(pool, out)
        of_older_ones(pool, out)
        of_ones_that_are_off(pool, out)
        of_all_at_once(pool, out)


if __name__ == "__main__":
    report(sys.stdout)
