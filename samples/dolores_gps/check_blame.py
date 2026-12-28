"""What an answer of a map rests on, and whether the other outings tell a corner noted late.

    uv run python samples/dolores_gps/check_blame.py > samples/dolores_gps/dolores-gps-blame.txt

`--map-blame` says how much of an answer is of each outing, which is read off the sums that it
came out of, and what it would have been without each, which is asked of the map again and costs
as much as the answer did. The first measurement is whether the one would have done for the
other. The third outing is located on the maps of the other two, and the answer to one scan in so
many is taken apart: the one that a run gives, before it is kept to a walking pace. What the pace
does to an answer is no doing of the map, and how far it takes one is measured too.

The second is of something that it does not say, which is whether a pass is where it was walked.
A walk is placed between the times of its corners, so a corner that was noted late leaves what
is on either side of it behind where it was. Here one corner at a time is noted so many seconds
late, in the notebook of each of the three outings, that outing is placed again as its map has
it, and the two passes that meet at the corner are set against the others down their stretches,
by where the scans of each are put by what the other outings heard there. How far off that is
from where the map has them is the plain way of telling. The other is how far ahead it is, the
way the pass was going, or behind, next to how far ahead the rest of its outing is put: each has
a lag of its own, for when its corners were noted and for how long its scans took, and two
passes that went opposite ways are as far apart as both lags together.
"""

import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from statistics import median

from check_gps import HERE, OLDER, OUTING
from check_off_the_map import table
from check_pace import OUTINGS, STREETS

from enodia.blame import SAME_PLACE_M, away_m, blame_answer
from enodia.fingerprint import (
    LOOK_BACK,
    InView,
    Levels,
    Location,
    fingerprints_from,
    read_map,
    read_sources,
)
from enodia.netlog import read_log, records_for_outing
from enodia.reconcile import LastHeard, reconcile
from enodia.replay import Rerun, cycles_of
from enodia.streets import read_streets
from enodia.upgrade import Files

EVERY = 6  # one scan of so many has its answer taken apart
LATE_S = (0, 15, 30)
# Two passes are both put ahead when it is by this much, which was chosen on these same outings.
AHEAD_M = 8.0
# What is counted of the passes that meet at a corner, and of the corners.
PASSES, CORNERS = "passes", "corners"
OFF, AHEAD = "  furthest off", "  furthest ahead"
EITHER = {OFF: "  a pass furthest off", AHEAD: "  a pass furthest ahead"}
BOTH = f"  both {AHEAD_M:.0f} m ahead"


@cache
def scans():
    """The scans of the third outing as they are set against a map, filled in."""
    last, found = LastHeard(), []
    for one in cycles_of(records_for_outing(read_log(OUTING))):
        look = last.fill(one)
        found.append(InView(look.networks, look.swept))
    return found


@cache
def maps():
    """The map of each of the three outings, and how each was placed."""
    paths = (*OLDER, HERE / "dolores-gps-map.jsonl")
    placed = [next(iter(read_sources(path).values())).placed for path in paths]
    return [read_map(path) for path in paths], [one.pace == "movement" for one in placed]


# --- What an answer rests on ---------------------------------------------------


@cache
def older():
    return [one for each in maps()[0][:2] for one in each]


def gone_through(paced):
    """What a run has to say of each scan of the third outing, kept to a walking pace or not."""
    rerun = Rerun(older(), records_for_outing(read_log(OUTING)), paced=paced)
    return [moment.found for moment in rerun.moments()]


def taken_apart(at):
    """The answer to one scan, and how much of it is of each outing, the most first, with what
    there is without that one. None is no answer, and an infinite distance is another block."""
    blame = blame_answer(older(), {}, scans()[at - LOOK_BACK : at + 1], Files([]))
    if blame.found is None:
        return None, []
    without = {one.outing: one for one in blame.without}
    rows = []
    for outing, share in blame.shares:
        other = without[outing].found if outing in without else blame.found
        moved = None
        if other is not None:
            same_block = other.place.key == blame.found.place.key
            moved = without[outing].away_m if same_block else float("inf")
        rows.append((share, moved))
    return blame.found, rows


def of_the_answers(pool, out):
    asked = range(LOOK_BACK, len(scans()), EVERY)
    runs = pool.map(gone_through, (True, False))
    taken = list(pool.map(taken_apart, asked, chunksize=4))
    paced, plain = runs
    same = sum(
        found == (plain[at] and replace(plain[at], within_m=None))
        for at, (found, _) in zip(asked, taken, strict=True)
    )
    answers = [rows for found, rows in taken if found is not None]
    print(
        f"The third outing on the maps of the other two, one scan of every {EVERY}: "
        f"{len(answers)} answers of {len(asked)}.\nWhat is taken apart is what a run says of the "
        f"scan before its pace in {same} of the {len(asked)}.\nEvery answer is of both outings, "
        "more of one and less of the other.",
        file=out,
    )
    rows = []
    for name, which in (("the one it is more of", 0), ("the other", 1)):
        shares, moved = zip(*(one[which] for one in answers), strict=True)
        there = [one for one in moved if one is not None and one < 1000]
        rows.append(
            (
                name,
                (
                    f"{median(shares):.0%}",
                    sum(one < SAME_PLACE_M for one in there),
                    sum(one >= SAME_PLACE_M for one in there),
                    f"{median(there):.0f} m",
                    sum(one is not None and one > 1000 for one in moved),
                    sum(one is None for one in moved),
                ),
            )
        )
    table(
        "What there is of them without one of the two",
        ("its part", "the same", "moved", "by", "another block", "no answer"),
        rows,
        out,
    )
    both = [(more[1], less[1]) for more, less in answers if None not in (more[1], less[1])]
    print(
        "\nWithout the one that it is less of it is further from where it was than without the "
        f"other in {sum(less > more for more, less in both)}\nof the {len(both)} that have an "
        "answer without either.",
        file=out,
    )
    kept = [(one, other) for one, other in zip(paced, plain, strict=True) if one is not None]
    moved = [away_m(one.place, other.place) for one, other in kept]
    print(
        f"\nThe pace of the run moves its {len(kept)} answers by {median(moved):.1f} m at the "
        f"median and {max(moved):.0f} m at the most,\nand "
        f"{sum(one.place.key != other.place.key for one, other in kept)} of them onto another "
        "block.",
        file=out,
    )


# --- A corner that was noted late ----------------------------------------------


def corners(which):
    """The lines of a notebook that have a crossing, with when it was."""
    found = []
    for number, line in enumerate(OUTINGS[which][2].read_text(encoding="utf-8").splitlines()):
        clock, _, rest = line.partition(" ")
        if clock.count(":") == 2:
            when = datetime.strptime(clock, "%H:%M:%S").replace(tzinfo=UTC)
            found.append((number, when, rest))
    return found


def placed_with(which, at, late):
    """The fingerprints of an outing with one corner of its notebook noted so much later."""
    number, clock, rest = corners(which)[at]
    lines = OUTINGS[which][2].read_text(encoding="utf-8").splitlines()
    lines[number] = f"{clock + timedelta(seconds=late):%H:%M:%S} {rest}"
    known, by_movement = maps()
    with tempfile.TemporaryDirectory() as folder:
        notebook = Path(folder) / "notebook.txt"
        notebook.write_text("\n".join(lines), encoding="utf-8")
        streets = read_streets(STREETS)
        result = reconcile(OUTINGS[which][1], notebook, by_movement[which], streets)
    return fingerprints_from(result, known[which][0].outing)


def put(levels, scans_of_it):
    """How far from where the map has them some scans of one pass are put along its stretch, and
    how far ahead, both at the median: None where they are put nowhere."""
    first, last = scans_of_it[0].place, scans_of_it[-1].place
    way = 1 if first.fraction <= last.fraction else -1
    ahead = []
    for one in scans_of_it:
        there = levels.place(Location(one.place, 1.0, 1, 0.0), one.networks)
        if there.rssi_cosine is not None:
            ahead.append(way * one.place.metres(there.place.fraction - one.place.fraction))
    return (median(map(abs, ahead)), median(ahead)) if ahead else None


@cache
def others_of(which):
    """What the other two outings heard, for a pass of this one to be put by."""
    return Levels.of([one for at, each in enumerate(maps()[0]) if at != which for one in each])


def by_pass(prints):
    found = {}
    for one in prints:
        found.setdefault(one.walk, []).append(one)
    return found


def of_an_outing(which):
    """How far ahead each pass of an outing is put, as it was noted."""
    return [
        there[1]
        for one in by_pass(maps()[0][which]).values()
        if (there := put(others_of(which), one)) is not None
    ]


def around(asked):
    """The passes of each stretch that meets at a corner noted so much later, as the others put
    them: whether it is the one that meets there, of which outing, how far off and ahead."""
    which, at, late = asked
    known = list(maps()[0])
    if late:
        known[which] = placed_with(which, at, late)
    outing = known[which][0].outing
    found = []
    for segment in (at - 1, at):
        own = by_pass(known[which]).get(f"{outing}#{segment}")
        if own is None or len({*own[0].place.key}) == 1:
            continue
        key = own[0].place.key
        there = [[one for one in each if one.place.key == key] for each in known]
        if not all(there):
            continue  # down one that all three went down, or there is not much to be set against
        rows = []
        for one, prints in enumerate(there):
            levels = others_of(which)
            if one != which:
                rest = [each for other, each in enumerate(known) if other != one]
                levels = Levels.of([each for some in rest for each in some])
            for walk, passed in by_pass(prints).items():
                said = put(levels, passed)
                if said is not None:
                    rows.append((walk == own[0].walk, one, *said))
        found.append(rows)
    return found


def tasks():
    for late in LATE_S:
        for which in range(len(OUTINGS)):
            when = [clock for _, clock, _ in corners(which)]
            for at in range(1, len(when) - 1):
                if (when[at + 1] - when[at]).total_seconds() > late + 5:
                    yield which, at, late


def of_the_corners(pool, out):
    lags = [median(one) for one in pool.map(of_an_outing, range(len(OUTINGS)))]
    said = ", ".join(f"{lag:+.0f} m" for lag in lags)
    print(
        f"\nHow far ahead of where its map has it each outing is put by the other two: {said}.",
        file=out,
    )
    asked = list(tasks())
    counted = {late: Counter() for late in LATE_S}
    for (_, _, late), found in zip(asked, pool.map(around, asked, chunksize=2), strict=True):
        if not found:
            continue
        came, either, ahead = counted[late], set(), []
        for passes in found:
            beside = [(one[0], one[3] - lags[one[1]]) for one in passes]
            told = {
                OFF: max(passes, key=lambda one: one[2])[0],
                AHEAD: max(beside, key=lambda one: abs(one[1]))[0],
            }
            either |= {by for by, right in told.items() if right}
            came.update({PASSES: 1} | told)
            ahead += [metres for own, metres in beside if own]
        came.update({CORNERS: 1} | dict.fromkeys((EITHER[by] for by in either), 1))
        came[BOTH] += len(ahead) == 2 and min(ahead) >= AHEAD_M
    rows = []
    for many, those in ((PASSES, (OFF, AHEAD)), (CORNERS, (*EITHER.values(), BOTH))):
        rows.append((many, [counted[late][many] for late in LATE_S]))
        for one in those:
            of_them = [counted[late][one] / counted[late][many] for late in LATE_S]
            rows.append((one, [f"{share:.0%}" for share in of_them]))
    table(
        "The two passes that meet at a corner, against the others down their stretches",
        ["as it was noted" if not late else f"{late} s late" for late in LATE_S],
        rows,
        out,
    )


def report(out):
    with ProcessPoolExecutor() as pool:
        of_the_answers(pool, out)
        of_the_corners(pool, out)


if __name__ == "__main__":
    report(sys.stdout)
