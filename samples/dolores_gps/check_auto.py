"""What `--travel auto` makes of somebody who gets in and out on the way, and of a car in queues.

    uv run python samples/dolores_gps/check_auto.py > samples/dolores_gps/dolores-gps-auto.txt

What it makes of somebody who goes one way from end to end is in `check_travel.py`, and so is how
these rides are made out of December's outing and the third, each located from the other's map.

Here somebody walks the first three tenths of the way, goes the next four and a half in a car or on
a bicycle, and walks the rest, and stands for a while at each change. And a car goes all of the way
through queues, standing for one to three minutes at a third of its corners. That is the hardest
there is to tell by how fast somebody goes, since for minutes they go nowhere.

Each trip is run as if they were on foot, as if they said how they go at each change, which nobody
would, and with the run working it out. And then with it working it out by other numbers than the
ones it has, to see how much hangs on them.
"""

import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from itertools import groupby, pairwise
from statistics import mean

from check_gps import ON_THE_MAP_M
from check_off_the_map import table
from check_travel import (
    GOING,
    OUTINGS,
    answers,
    as_taken,
    ridden,
    ride_by,
    shown,
    tasks_of,
    way_of,
)

from enodia.fingerprint import AUTO, SPEED_KEPT_S, SPEED_OVER_S, TRAVELS, Speedometer

# How they go along each part of the way, how many trips are made, and how much of the way is
# behind them at the end of each part.
TRIPS = {
    "foot, car, foot": (("foot", "car", "foot"), 2),
    "foot, bicycle, foot": (("foot", "bicycle", "foot"), 1),
    "a car in queues": (("queues",), 1),
}
PARTS = (0.3, 0.75)
CHANGING_S = 25.0
GOING = GOING | {"queues": replace(GOING["car"], waiting=(60.0, 180.0))}
FAST_MS = 4.0  # over any walk
CASES = [(name, trip) for trip in TRIPS for name in OUTINGS]
TOLD = "said at each change"
FROM = tuple(3.6 * TRAVELS[one].average_from_ms for one in ("bicycle", "car"))
AS_IT_IS = (SPEED_OVER_S, SPEED_KEPT_S, FROM)
# The seconds each average is over, the seconds it counts for, and the km/h that a bicycle and a
# car are told from.
OTHERS = {
    "as it is": AS_IT_IS,
    "averages of 30 s": (30.0, SPEED_KEPT_S, FROM),
    "averages of 60 s": (60.0, SPEED_KEPT_S, FROM),
    "kept for 1 minute": (SPEED_OVER_S, 60.0, FROM),
    "kept for 5 minutes": (SPEED_OVER_S, 300.0, FROM),
    "from 11 and 18 km/h": (SPEED_OVER_S, SPEED_KEPT_S, (11.0, 18.0)),
    "from 15 and 26 km/h": (SPEED_OVER_S, SPEED_KEPT_S, (15.0, 26.0)),
}


def trip_of(asked):
    """A trip along the way of an outing, and how they went at each of its scans."""
    name, trip, number = asked
    way, rng = way_of(name), random.Random(f"{name}, {trip}, {number}")
    goes, _ = TRIPS[trip]
    changes = [part * way.along[-1] for part in PARTS[: len(goes) - 1]]
    seconds, passed, since = 0.0, [], []
    for travel, (first, last) in zip(goes, pairwise([0.0, *changes, way.along[-1]]), strict=True):
        whole = ridden(way, GOING[travel], rng, changes)
        part = [(when, metres) for when, metres in whole if first <= metres <= last]
        since.append((seconds, "car" if travel == "queues" else travel))
        passed += [(seconds + when - part[0][0], metres) for when, metres in part]
        seconds = passed[-1][0] + CHANGING_S
    ride, began = ride_by(name, passed, rng), way.scans[0].time
    moments = [(one.time - began).total_seconds() for one in ride.scans]
    return ride, [[one for at, one in since if at <= moment][-1] for moment in moments]


def run_of(task):
    """Every answer on the map that a run shows of a trip, and how it took them to be going at
    each scan it showed one of."""
    name, (ride, went), found, travel = task
    meter = None
    if travel != "foot" and travel != TOLD:
        over_s, kept_s, (bicycle, car) = OTHERS[travel]
        by_speed = {"foot": 0.0, "bicycle": bicycle / 3.6, "car": car / 3.6}
        ways = [replace(TRAVELS[one], average_from_ms=ms) for one, ms in by_speed.items()]
        meter = Speedometer(over_s, kept_s, ways)
    how = went if travel == TOLD else travel if meter is None else AUTO
    return shown(name, ride, found, how, meter)


class Runs:
    """Every trip located, and run in each of the ways."""

    def __init__(self):
        wanted = [(*case, number) for case in CASES for number in range(TRIPS[case[1]][1])]
        with ProcessPoolExecutor() as pool:
            trips = list(pool.map(trip_of, wanted))
            asked = [
                (index, task)
                for index, ((name, _, _), (ride, _)) in enumerate(zip(wanted, trips, strict=True))
                for task in tasks_of(name, ride)
            ]
            found = defaultdict(list)
            done = pool.map(answers, [task for _, task in asked])
            for (index, _), some in zip(asked, done, strict=True):
                found[index] += some
            tasks = {
                (index, travel): (asked[0], trips[index], found[index], travel)
                for index, asked in enumerate(wanted)
                for travel in ("foot", TOLD, *OTHERS)
            }
            self.shown = dict(zip(tasks, pool.map(run_of, tasks.values()), strict=True))
        self.trips = defaultdict(list)
        for index, (name, trip, _) in enumerate(wanted):
            self.trips[name, trip].append((index, *trips[index]))

    def on_the_map(self, case, travel):
        """The answers shown on the map, over every trip of a case."""
        rows = [one for index, *_ in self.trips[case] for one in self.shown[index, travel].values()]
        return [one for one in rows if one.beyond_m <= ON_THE_MAP_M]

    def off(self, case, travel):
        return f"{mean(one.off_m for one in self.on_the_map(case, travel)):.1f} m"

    def off_going(self, case, travel):
        fast = [one for one in self.on_the_map(case, travel) if one.fast >= FAST_MS]
        return f"{mean(one.off_m for one in fast):.1f} m"

    def in_the_band(self, case, travel):
        return f"{mean(one.off_m <= as_taken(one) for one in self.on_the_map(case, travel)):.0%}"

    def right(self, case):
        """How often it takes them to be going as they are."""
        pairs = [
            one.going.said == TRAVELS[went[scan]].said
            for index, _, went in self.trips[case]
            for scan, one in self.shown[index, "as it is"].items()
        ]
        return f"{mean(pairs):.0%}"

    def notices(self, case, change):
        """How long after a change of each trip it was that it said so, getting in and out."""
        late = []
        for index, ride, went in self.trips[case]:
            firsts = [next(some)[0] for _, some in groupby(enumerate(went), lambda one: one[1])]
            if change >= len(firsts):
                return "-"
            first, rows = firsts[change], self.shown[index, "as it is"]
            on_foot = went[first] == "foot"
            said = next(
                scan
                for scan, one in rows.items()
                if scan >= first and (one.going.said == TRAVELS["foot"].said) == on_foot
            )
            late.append((ride.scans[said].time - ride.scans[first].time).total_seconds())
        return " and ".join(f"{one:.0f}" for one in late) + " s"


def report(out):
    runs = Runs()
    print("What --travel auto makes of somebody who gets in and out, and of queues", file=out)
    columns = [f"{name}, {trip}" for name, trip in CASES]
    ways = {"--travel foot": "foot", TOLD: TOLD, "--travel auto": "as it is"}
    scans = [sum(len(ride.scans) for _, ride, _ in runs.trips[case]) for case in CASES]
    table(
        "The trips, each located from the map of the other outing",
        columns,
        [("trips", [len(runs.trips[case]) for case in CASES]), ("scans, in all", scans)],
        out,
    )
    for title, of in (
        ("How far off, on average", runs.off),
        (f"And while they went at over {3.6 * FAST_MS:.0f} km/h", runs.off_going),
        ("How many answers the band holds, which promises two in three", runs.in_the_band),
    ):
        table(
            title,
            columns,
            [(said, [of(one, way) for one in CASES]) for said, way in ways.items()],
            out,
        )
    table(
        "How --travel auto took them to be going",
        columns,
        [
            ("as they were", [runs.right(case) for case in CASES]),
            ("getting in, said after", [runs.notices(case, 1) for case in CASES]),
            ("getting out, said after", [runs.notices(case, 2) for case in CASES]),
        ],
        out,
    )
    table(
        "How far off while they went at over "
        f"{3.6 * FAST_MS:.0f} km/h, by other numbers than its own",
        columns,
        [(said, [runs.off_going(case, said) for case in CASES]) for said in OTHERS],
        out,
    )


if __name__ == "__main__":
    report(sys.stdout)
