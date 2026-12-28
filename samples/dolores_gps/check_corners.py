"""Whether `--check-corners` finds a corner that was noted late, and names none that was not.

    uv run python samples/dolores_gps/check_corners.py \
      > samples/dolores_gps/dolores-gps-corners.txt

The three outings are each checked with the other two as the map, and by the pace of the walk
alone. With every corner as it was noted there should be none to name. Then one corner at a time
is noted so many seconds later than it was, or earlier, all of them one after another with the
two ends among them, and it is counted how often that one is named, and how often another is.

A stop on two lines has a block beside each of them, as the first corner has and the last. It is
made at every other corner in turn, with one of its lines noted at another time.

Nothing else is to be taken for it. So each outing is made to wait, once and with nobody writing
it down, on one block of every three: as soon as a corner was noted, halfway to the next, and
before the next one was. What it heard as it waited is what it heard just there, over and over.
Then, at every block in turn, it hurries, or goes on from there at another pace, or a wait at the
corner before is made up for. That last one leaves a corner between the very two blocks of one that
was noted late, and so do the coordinates of a corner that are off along the street. And one corner
at a time is noted late in the notebook of another outing, that one is the map, and the notebook of
this one is right.

The rest is what hides a corner that is off: others that are off too, with waits that nobody wrote
down or with none, the one next to it being off by as much or by some other time, and all of them
being off, which no pace can show. A notebook without its seconds is one of those, with each time
taken for the start of its minute.
"""

import sys
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import timedelta
from functools import cache
from itertools import pairwise, product
from math import inf
from pathlib import Path
from random import Random
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))  # for the processes of the pool

from check_off_the_map import table
from check_pace import OUTINGS, STREETS

# The check itself, on a walk that is made ready once for the thousand notebooks it is given.
from enodia.corners import _checked, _leg, _Walk, check_points
from enodia.fingerprint import canonical, fingerprints_from
from enodia.reconcile import reconcile
from enodia.streets import read_streets

NAMES = ("September", "December", "this one")
LATE_S = (10, 15, 20, 30)
WAITS_S = (20, 60, 180)
WAITED = (("once it is noted", 0.0), ("halfway to the next", 0.5), ("before the next", 1.0))
MADE_UP_S = 20  # waited at a corner and made up for on the block after the next one
STOP_S, STOP_OFF_S = 60, 25
# Corners that are off at once, one in so many, and how many waits that nobody wrote down.
AT_ONCE = {
    "one in 20": (20, 0),
    "one in 7": (7, 0),
    "one in 4": (4, 0),
    "none, and three waits": (None, 3),
    "one in 7, and three waits": (7, 3),
}
WAITED_S = (30, 60, 120)
DRAWS = 10
# Two in a row that are off, as they are and with late for early.
TWO_S = {
    "25 s, both of them": ((25, 25),),
    "20 s one and 40 s the other": ((20, 40), (40, 20)),
    "25 s, one late and one early": ((25, -25),),
}
WHOLE_S = (-40, -20, 0, 20, 40)
EVERY = 3  # one block of so many is waited on
OTHERS_EVERY = 6  # and one corner of so many is late in the map, which is made again for each
PAIRS_EVERY = 2  # and two in a row are off starting from one corner of so many
STOPS_EVERY = 2  # and one of so many is stopped at
APART_S = 5  # a corner is not noted any nearer to the ones beside it


@cache
def placed(which):
    return reconcile(*OUTINGS[which][1:], False, read_streets(STREETS))


@cache
def prints(which):
    return fingerprints_from(placed(which), NAMES[which])


def others_than(which):
    return [one for at in range(3) if at != which for one in prints(at)]


@cache
def walk(which, alone=False):
    """One of the outings, with the other two as the map, or with none. What they say of a corner
    is worked out once, and all but one or two are where they were in the notebook before."""
    others = [] if alone else others_than(which)
    return _Walk(placed(which).waypoints, prints(which), others)


def noted(which, late):
    """The corners of a notebook with some of them noted so many seconds later, or None where
    one would come too near to the next."""
    points = [
        replace(point, time=point.time + timedelta(seconds=late.get(at, 0)))
        for at, point in enumerate(placed(which).waypoints)
    ]
    gaps = [b.time - a.time for a, b in pairwise(points)]
    return points if min(gaps) > timedelta(seconds=APART_S) else None


def off(checked):
    return {one.at: one.late_s for one in checked.off}


# --- One corner that is off ----------------------------------------------------


def one_off(asked):
    which, alone, late, at = asked
    points = noted(which, {at: late})
    return None if points is None else off(_checked(walk(which, alone), points))


def of_one_corner(pool, out):
    found = [
        check_points(placed(which).waypoints, prints(which), others_than(which))
        for which in range(3)
    ]
    print("Each outing with the other two as the map.", file=out)
    table(
        "Every corner as it was noted",
        ("named", "heard by others", "all of them late by", "its pace within", "shows from"),
        [
            (
                name,
                (
                    f"{len(one.off)} of {len(one.points)}",
                    one.heard,
                    f"{one.whole_s:.0f} s",
                    f"{one.spread:.0%}",
                    f"{one.shows_s} s",
                ),
            )
            for name, one in zip(NAMES, found, strict=True)
        ],
        out,
    )
    asked = [
        (which, alone, sign * late, at)
        for which, alone, late, sign in product(range(3), (False, True), LATE_S, (1, -1))
        for at in range(len(placed(which).waypoints))
    ]
    came, errors = Counter(), {}
    for (which, alone, late, at), found in zip(
        asked, pool.map(one_off, asked, chunksize=8), strict=True
    ):
        if found is not None:
            of_it = [(which, alone, abs(late))]
            if at in (0, len(placed(which).waypoints) - 1):
                of_it.append(("ends", alone, abs(late)))
            for one in of_it:
                came[(*one, "asked")] += 1
                came[(*one, "named")] += at in found
            came[which, alone, abs(late), "another"] += bool(found.keys() - {at})
            if at in found:
                errors.setdefault((alone, abs(late)), []).append(abs(found[at] - late))
    for alone in (False, True):
        rows = [
            (
                name,
                [
                    f"{came[which, alone, late, 'named']} of {came[which, alone, late, 'asked']}"
                    for late in LATE_S
                ],
            )
            for which, name in (*enumerate(NAMES), ("ends", "the two ends, of those"))
        ]
        rows.append(
            (
                "another one named",
                [sum(came[which, alone, late, "another"] for which in range(3)) for late in LATE_S],
            )
        )
        rows.append(
            ("off by, at the median", [f"{median(errors[alone, late]):.0f} s" for late in LATE_S])
        )
        how = "by its pace alone" if alone else "on the map of the other two"
        table(
            f"One corner noted late, or early, {how}: how many of them are named",
            [f"{late} s" for late in LATE_S],
            rows,
            out,
        )


# --- An outing that goes otherwise ---------------------------------------------


class Otherwise(_Walk):
    """An outing that is made to go otherwise than it did, out of what it heard as it was."""

    def __init__(self, which, alone):
        self.straight = walk(which, alone)
        self.__dict__.update(self.straight.__dict__)
        self.said = {}  # nothing of what others say of it as it was
        self.points = list(placed(which).waypoints)
        # When each of its scans is, and which one that is of those there were.
        self.went = [(when, n) for n, (when, _) in enumerate(self.scans)]
        self.stop = len(self.legs)

    def later(self, corner, seconds):
        """Have it get to every corner from one on so many seconds later."""
        there = self.points[corner:]
        self.points[corner:] = [
            replace(one, time=one.time + timedelta(seconds=seconds)) for one in there
        ]

    def ends_of(self, block):
        return [self.seconds(one.time) for one in self.points[block : block + 2]]

    def wait(self, block, part, seconds):
        """Wait so far down a block, hearing what there was in view around there, one scan after
        another for as long as it lasts."""
        into, out = self.ends_of(block)
        moment = into + part * (out - into)
        every = max(round(median(b - a for (a, _), (b, _) in pairwise(self.went))), 1)
        before = [(when, n) for when, n in self.went if when <= moment]
        near = [n for when, n in self.went if abs(when - moment) <= 4]
        near = near or [self.went[max(len(before) - 1, 0)][1]]
        waited = enumerate(range(0, seconds, every))
        self.went = [
            *before,
            *((moment + gone, near[n % len(near)]) for n, gone in waited),
            *((when + seconds, n) for when, n in self.went if when > moment),
        ]
        self.later(block + 1, seconds)

    def go_on(self, block, part, share, until=None):
        """Go in such a share of the time it took from so far down a block on, or as far as the
        end of another."""
        into, out = self.ends_of(block)
        turn, end = into + part * (out - into), inf if until is None else self.ends_of(until)[1]

        def when(was):
            return was - (1 - share) * (min(was, end) - min(was, turn))

        self.went = [(when(was), n) for was, n in self.went]
        self.points = [
            replace(one, time=self.began + timedelta(seconds=when(self.seconds(one.time))))
            for one in self.points
        ]

    def misplace(self, corner, metres):
        """Have the coordinates of a corner so much nearer to the next."""
        self.legs = [*self.legs]
        for block, more in ((corner - 1, metres), (corner, -metres)):
            leg = self.legs[block]
            self.legs[block] = replace(leg, length_m=leg.length_m + more)

    def stop_at(self, corner, seconds):
        """Wait at a corner that has been noted, and note it again when going on."""
        self.wait(corner, 0.0, seconds)
        there = self.points[corner]
        self.points.insert(corner + 1, there)
        self.points[corner + 1] = replace(there, time=there.time + timedelta(seconds=seconds))
        leg = _leg(*self.points[corner : corner + 2], None)
        self.legs = [*self.legs[:corner], leg, *self.legs[corner:]]
        self.stop = corner

    def likeness(self, scan, leg):
        return self.straight.likeness(self.went[scan][1], leg - (leg > self.stop))

    def named(self):
        """Which of its corners are, and what is said of each."""
        heard = self.straight.scans
        self.scans = [(when, heard[n][1]) for when, n in self.went]
        return {one.at: one for one in _checked(self, self.points).off}


def waited(asked):
    which, alone, block, part, seconds = asked
    walk = Otherwise(which, alone)
    walk.wait(block, part, seconds)
    return bool(walk.named())


def made_up_for(walk, block):
    into, out = walk.ends_of(block)
    walk.wait(block - 1, 0.0, MADE_UP_S)
    walk.go_on(block, 0.0, 1 - MADE_UP_S / (out - into), until=block)


def is_fast_enough(walk, block):
    """Whether there is a corner before the one of a block to wait at, and somebody could be as
    fast as it takes to make up for it."""
    into, out = walk.ends_of(block)
    return block > 0 and 0.7 * (out - into) >= MADE_UP_S


# What is no corner that was noted late, with how a walk is made to have it at a block and which
# blocks those can be.
ELSE = {
    "a block in half its time": (lambda walk, at: walk.go_on(at, 0.0, 0.5, at), None),
    "a block in 0.7 of it": (lambda walk, at: walk.go_on(at, 0.0, 0.7, at), None),
    "on at twice the pace": (lambda walk, at: walk.go_on(at, 0.75, 0.5), None),
    "on at half the pace": (lambda walk, at: walk.go_on(at, 0.75, 2.0), None),
    f"{MADE_UP_S} s of wait made up for": (made_up_for, is_fast_enough),
    "coordinates 30 m off": (lambda walk, at: walk.misplace(at, 30), lambda walk, at: at > 0),
}


def otherwise(asked):
    which, alone, block, what = asked
    walk, (go, can) = Otherwise(which, alone), ELSE[what]
    if can is not None and not can(walk, block):
        return None
    go(walk, block)
    found = walk.named()
    return bool(found), any(one.heard for one in found.values())


def stopped(asked):
    which, corner, line, late = asked
    walk = Otherwise(which, False)
    walk.stop_at(corner, STOP_S)
    moved = walk.points[corner + line].time + timedelta(seconds=late)
    walk.points[corner + line] = replace(walk.points[corner + line], time=moved)
    gaps = [b.time - a.time for a, b in pairwise(walk.points)]
    return set(walk.named()) if min(gaps) > timedelta(seconds=APART_S) else None


def of_a_stop(pool, out):
    lates = (0, STOP_OFF_S, -STOP_OFF_S)
    asked = [
        (which, corner, line, late)
        for which, line, late in product(range(3), (0, 1), lates)
        for corner in range(1, len(placed(which).waypoints) - 1, STOPS_EVERY)
    ]
    came = {}
    for (_, corner, line, late), found in zip(
        asked, pool.map(stopped, asked, chunksize=8), strict=True
    ):
        if found is not None:
            of_it = came.setdefault((line, late), Counter())
            of_it["asked"] += 1
            of_it["named"] += corner + line in found
            of_it["another"] += bool(found - {corner + line})
    table(
        f"A stop of {STOP_S} s on two lines, with the map: how many have one of the two named",
        ["as noted", f"{STOP_OFF_S} s late", f"{STOP_OFF_S} s early", "another one"],
        [
            (
                name,
                [
                    *(f"{one['named']} of {one['asked']}" for one in of_it),
                    sum(one["another"] for one in of_it),
                ],
            )
            for line, name in enumerate(("when it was got to", "when it was left"))
            for of_it in [[came[line, late] for late in lates]]
        ],
        out,
    )


# --- What is no corner that is off ---------------------------------------------


def of_what_it_is_not(pool, out):
    asked = [
        (which, alone, block, part, seconds)
        for which, alone in product(range(3), (False, True))
        for block in range(0, len(placed(which).waypoints) - 1, EVERY)
        for (_, part), seconds in product(WAITED, WAITS_S)
    ]
    came = Counter()
    for (_, alone, _, part, seconds), named in zip(
        asked, pool.map(waited, asked, chunksize=8), strict=True
    ):
        came[alone, part, seconds, "asked"] += 1
        came[alone, part, seconds, "named"] += named
    table(
        "A wait at a corner, or on the way, that nobody wrote down: how many have a corner named",
        [f"{seconds} s" for seconds in WAITS_S],
        [
            (
                f"{name}{' *' if alone else ''}",
                [
                    "{} of {}".format(
                        *(came[alone, part, seconds, one] for one in ("named", "asked"))
                    )
                    for seconds in WAITS_S
                ],
            )
            for alone in (False, True)
            for name, part in WAITED
        ],
        out,
    )
    print("* by the pace alone", file=out)
    asked = [
        (which, alone, block, what)
        for which, alone in product(range(3), (False, True))
        for block in range(len(placed(which).waypoints) - 1)
        for what in ELSE
    ]
    came = {}
    for (_, alone, _, what), found in zip(
        asked, pool.map(otherwise, asked, chunksize=8), strict=True
    ):
        if found is not None:
            came.setdefault((what, alone), []).append(found)
    rows = []
    for what in ELSE:
        (mapped, said), (paced, _) = (
            zip(*came[what, alone], strict=True) for alone in (False, True)
        )
        rows.append(
            (
                what,
                (f"{sum(mapped)} of {len(mapped)}", sum(said), f"{sum(paced)} of {len(paced)}"),
            )
        )
    table(
        "What else is no corner noted late: how many have one named",
        ("with the map", "by others' word", "by the pace alone"),
        rows,
        out,
    )
    pairs = [(0, 1), (1, 0), (2, 1), (1, 2)]
    asked = [
        (which, other, late, at)
        for (which, other), late in product(pairs, (-25, 25))
        for at in range(1, len(placed(other).waypoints) - 1, OTHERS_EVERY)
    ]
    found = [one for one in pool.map(theirs, asked) if one is not None]
    print(
        "\nA corner noted 25 s late, or early, in the notebook of another outing, that being the "
        f"map:\n{sum(found)} of {len(found)} have one of this one named.",
        file=out,
    )


def theirs(asked):
    which, other, late, at = asked
    points = noted(other, {at: late})
    if points is None:
        return None
    times, known = [one.time for one in points], []
    for one in prints(other):
        leg = min(max(bisect_right(times, one.time) - 1, 0), len(points) - 2)
        gone = (one.time - times[leg]) / (times[leg + 1] - times[leg])
        start, end, fraction = canonical(points[leg].name, points[leg + 1].name, gone)
        where = replace(one.place, name_from=start, name_to=end, fraction=fraction)
        known.append(replace(one, place=where, walk=f"{one.outing}#{leg}"))
    return bool(check_points(placed(which).waypoints, prints(which), known).off)


# --- What hides it -------------------------------------------------------------


def several_off(asked):
    which, alone, what, draw = asked
    one_in, waits = AT_ONCE[what]
    chance, inside = Random(f"{which} {what} {draw}"), range(1, len(placed(which).waypoints) - 1)
    walk = Otherwise(which, alone)
    for _ in range(waits):
        block, (_, part) = chance.randrange(len(walk.points) - 1), chance.choice(WAITED)
        walk.wait(block, part, chance.choice(WAITED_S))
    right, late, near = walk.points, {}, True
    while near:  # until none of them comes past the next
        some = [] if one_in is None else chance.sample(inside, round(len(inside) / one_in))
        late = {at: chance.uniform(20, 35) * chance.choice((1, -1)) for at in some}
        walk.points = [
            replace(one, time=one.time + timedelta(seconds=late.get(at, 0)))
            for at, one in enumerate(right)
        ]
        gaps = [b.time - a.time for a, b in pairwise(walk.points)]
        near = min(gaps) <= timedelta(seconds=APART_S)
    found = {at: one.late_s for at, one in walk.named().items()}
    named = sum(at in found and found[at] * late[at] > 0 for at in late)
    return len(late), named, len(found.keys() - late.keys())


def two_off(asked):
    which, alone, _, (one, other), at = asked
    late = {at: one, at + 1: other}
    points = noted(which, late)
    if points is None:
        return None
    found = off(_checked(walk(which, alone), points))
    named = sum(at in found and found[at] * late[at] > 0 for at in late)
    return len(late), named, len(found.keys() - late.keys())


def all_off(asked):
    which, late = asked
    points = noted(which, dict.fromkeys(range(99), late or 0))
    if late is None:  # its times are without their seconds
        points = [replace(one, time=one.time.replace(second=0)) for one in points]
    return _checked(walk(which), points).whole_s


def counted_of(came, what):
    """How many of the corners that were off are named, with the map and then by the pace alone,
    and after each how many of the others are."""
    row = []
    for alone in (False, True):
        late, named, another = map(sum, zip(*came[what, alone], strict=True))
        row += [f"{named} of {late}", another]
    return row


def of_what_hides_it(pool, out):
    asked = list(product(range(3), (False, True), AT_ONCE, range(DRAWS)))
    came = {}
    for (_, alone, what, _), found in zip(asked, pool.map(several_off, asked), strict=True):
        came.setdefault((what, alone), []).append(found)
    table(
        "Several corners noted 20 to 35 s late or early at once: how many of them are named",
        ("with the map", "another one", "by the pace alone", "another one"),
        [(what, counted_of(came, what)) for what in AT_ONCE],
        out,
    )
    asked = [
        (which, alone, name, (sign * one, sign * other), at)
        for which, alone, sign in product(range(3), (False, True), (1, -1))
        for name, some in TWO_S.items()
        for one, other in some
        for at in range(1, len(placed(which).waypoints) - 2, PAIRS_EVERY)
    ]
    came = {}
    for (_, alone, name, _, _), found in zip(
        asked, pool.map(two_off, asked, chunksize=4), strict=True
    ):
        if found is not None:
            came.setdefault((name, alone), []).append(found)
    table(
        "Two corners in a row noted late or early: how many of them are named",
        ("with the map", "another one", "by the pace alone", "another one"),
        [(name, counted_of(came, name)) for name in TWO_S],
        out,
    )
    asked = list(product(range(3), (*WHOLE_S, None)))
    found = dict(zip(asked, pool.map(all_off, asked), strict=True))
    table(
        "Every corner noted so much later: how late it says that all of them are",
        [*(f"{late} s" for late in WHOLE_S), "no seconds"],
        [
            (name, [f"{found[which, late]:.0f} s" for late in (*WHOLE_S, None)])
            for which, name in enumerate(NAMES)
        ],
        out,
    )


def report(out):
    with ProcessPoolExecutor() as pool:
        of_one_corner(pool, out)
        of_a_stop(pool, out)
        of_what_it_is_not(pool, out)
        of_what_hides_it(pool, out)


if __name__ == "__main__":
    report(sys.stdout)
