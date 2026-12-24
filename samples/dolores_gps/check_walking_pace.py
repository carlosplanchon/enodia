"""How far `--locate --watch` lets the scans move its answer, on foot and on wheels.

    uv run python samples/dolores_gps/check_walking_pace.py \\
      > samples/dolores_gps/dolores-gps-walking-pace.txt

Each of the three Dolores outings is located from the maps of the other two, the way the
command runs: every scan filled in from the ones before it, a tie settled by them, the place
along the block by the levels, kept to a pace by `Pace`, and shown while the last scans say it is
on the map (`OnTheMap`). All of it is Enodia's own code, and only the filter changes from one row
to the next: by the acceleration it allows for (`PACE_ACCELERATION`) and by `--max-speed`.

Two rides are made out of the third outing, whose scans are a second and some three metres
apart: at each second of the ride, the scan taken nearest to where it would be by then. One goes
at a steady 5 m/s, like a bicycle, and the other from 3 m/s to 12 and back, like a car. What
that leaves out is the ground a single scan covers while it sweeps, which at 12 m/s is some ten
metres. The channels a scan did not sweep are filled in from as long before as on any walk.

The third outing is measured against its GPS, and the other two against where their notebooks
put each scan by the clock, which on the third was 4 m from the GPS.
"""

import sys
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cache
from itertools import pairwise
from statistics import mean
from unittest.mock import patch

from check_gps import HALF, HERE, OLDER, ON_THE_MAP_M, OUTING, Track, blocks_of, by_the_minute
from check_pace import OLD_OUTINGS, STREETS, TRACK

from enodia import fingerprint
from enodia.fingerprint import (
    LOOK_BACK,
    MAX_WALKING_SPEED_MS,
    PACE_ACCELERATION,
    InView,
    Levels,
    OnTheMap,
    Pace,
    follow,
    key_weights,
    read_map,
)
from enodia.netlog import read_log
from enodia.reconcile import filled_in, merged_scans, reconcile
from enodia.streets import distance_metres, nearest_point, read_streets

THIS_MAP = HERE / "dolores-gps-map.jsonl"
AT_A_TIME = 200  # how many scans are looked up by one process before it takes some more
SPEED_OVER = timedelta(seconds=6)  # either side of a scan, to say how fast the walker was going
WAS = 0.1  # the acceleration up to Enodia 0.12.0


def bicycle(when):
    return 5.0


def car(when):
    """Fifteen seconds at 3 m/s, six to reach 12, ten at that, and four and a half to slow down."""
    when %= 35.5
    if when < 15:
        return 3.0
    return min(12.0, 3 + 1.5 * (when - 15)) if when < 31 else 12 - 2 * (when - 31)


@dataclass(frozen=True)
class Run:
    said: str
    maps: tuple
    old: int | None = None  # which of the older outings it is, or None for the third
    speed: Callable[[float], float] | None = None


RUNS = {
    "September": Run("on foot, each 5 s", (OLDER[1], THIS_MAP), 0),
    "December": Run("on foot, each 1 s", (OLDER[0], THIS_MAP), 1),
    "the third": Run("at 10 km/h", OLDER),
    "a bicycle": Run("at 18 km/h", OLDER, speed=bicycle),
    "a car": Run("11 to 43 km/h", OLDER, speed=car),
}
# What the filter is given: the acceleration it allows for, and the most it takes the speed for.
FILTERS = {
    "each scan as it comes": None,
    "0.1 m/s2, up to 0.12.0": (WAS, MAX_WALKING_SPEED_MS),
    "0.1 and --max-speed 7": (WAS, 7.0),
    "0.1 and --max-speed 15": (WAS, 15.0),
    "0.3 m/s2": (0.3, MAX_WALKING_SPEED_MS),
    "1 m/s2, the default": (PACE_ACCELERATION, MAX_WALKING_SPEED_MS),
    "1 and --max-speed 7": (PACE_ACCELERATION, 7.0),
    "1 and --max-speed 15": (PACE_ACCELERATION, 15.0),
    "3 m/s2": (3.0, MAX_WALKING_SPEED_MS),
}


@cache
def taken(name):
    """The scans of a run, filled in as the command fills them in, and where each was taken."""
    run = RUNS[name]
    if run.old is None:
        track = Track(TRACK)
        scans = merged_scans([one for one in read_log(OUTING) if one.is_scan])
        where = [track.at(one.time + HALF) for one in scans]
    else:
        placed = reconcile(*OLD_OUTINGS[run.old], False, read_streets(STREETS)).placed
        scans = [one.scan for one in placed]
        where = [one.position.coordinates for one in placed]
    if run.speed is not None:
        scans, where = ridden(run.speed, scans, where)
    return filled_in(scans), where


def travelled(where):
    """How far along the way each place is, in metres."""
    along = [0.0]
    for here, there in pairwise(where):
        along.append(along[-1] + distance_metres(*here, *there))
    return along


def ridden(speed, scans, where):
    """The scans somebody going that fast would have taken, one a second, out of these."""
    along, chosen, gone, index = travelled(where), [], 0.0, 0
    while gone < along[-1]:
        while index + 1 < len(along) and abs(along[index + 1] - gone) <= abs(along[index] - gone):
            index += 1
        second = len(chosen)
        when = scans[0].time + timedelta(seconds=second)
        chosen.append((replace(scans[index], time=when), where[index]))
        gone += mean(speed(second + tenth / 10) for tenth in range(10))
    return [scan for scan, _ in chosen], [here for _, here in chosen]


@cache
def known_by(maps):
    return [one for path in maps for one in read_map(path)]


@cache
def looked_up_in(maps):
    weigh = key_weights(known_by(maps))
    return weigh, Levels.of(known_by(maps), weigh)


def answers(task):
    """Where some of a run's scans put it, before any filter, but for the first few, which are
    there for the ones after them to look back on."""
    maps, looks, before = task
    weigh, levels = looked_up_in(maps)
    candidates, looked_up = fingerprint._candidates, {}

    def once(known, look, *how):
        # A tie looks the scans before it up again, and they were looked up already.
        if id(look) not in looked_up:
            looked_up[id(look)] = candidates(known, look, *how)
        return looked_up[id(look)]

    with patch.object(fingerprint, "_candidates", once):
        placed = list(follow(known_by(maps), looks, by_rarity=weigh))
    return [levels.place(*one) for one in zip(placed[before:], looks[before:], strict=True)]


def tasks_of(name):
    looks = [InView(list(one.networks), one.swept) for one in taken(name)[0]]
    for first in range(0, len(looks), AT_A_TIME):
        before = min(first, LOOK_BACK)
        yield RUNS[name].maps, looks[first - before : first + AT_A_TIME], before


def shown(name, found, given, standing=None):
    """What the run shows after each scan, kept to a pace and while it is on the map, as the
    command does, and how fast it says it is going, when it says it."""
    pace = None if given is None else Pace.of(known_by(RUNS[name].maps), given[1], given[0])
    standing = OnTheMap() if standing is None else standing
    said, speeds, last = [], [], None
    for scan, one in zip(taken(name)[0], found, strict=True):
        when = scan.time.timestamp()
        kept = one if pace is None else pace.keep(one, when)
        if not standing.keep(kept, when):
            last = None
        elif kept is not None:
            last = kept
        said.append(last)
        moving = kept is not None and pace is not None and pace.carried
        speeds.append(abs(pace.walking.speed) if moving else None)
    return said, speeds


@cache
def on_the_map(name):
    """Whether each scan of a run was taken near a block its maps know."""
    blocks = blocks_of(known_by(RUNS[name].maps)).values()
    return [
        min(nearest_point(ends, here)[2] for ends in blocks) <= ON_THE_MAP_M
        for here in taken(name)[1]
    ]


@cache
def going(name):
    """How fast the walker was going at each scan of a run."""
    scans, where = taken(name)
    along, whens, speeds = travelled(where), [one.time for one in scans], []
    for when in whens:
        first = bisect_left(whens, when - SPEED_OVER)
        last = bisect_right(whens, when + SPEED_OVER) - 1
        took = (whens[last] - whens[first]).total_seconds()
        speeds.append((along[last] - along[first]) / took if took else None)
    return speeds


def measured(name, said, speeds):
    """How far off each answer was, with when, how much further or less it moved from the one
    before than the walker did, and how far off its speed was. Only near the blocks the maps
    know."""
    scans, where = taken(name)
    off, unsteady, wrong_speed = [], [], []
    for index, here in enumerate(where):
        if not on_the_map(name)[index] or said[index] is None:
            continue
        off.append((scans[index].time, distance_metres(*said[index].place.coordinates, *here)))
        if index and said[index - 1] is not None:
            before, after = (said[one].place.coordinates for one in (index - 1, index))
            moved = distance_metres(*before, *after)
            unsteady.append(abs(moved - distance_metres(*where[index - 1], *here)))
        if speeds[index] is not None and going(name)[index] is not None:
            wrong_speed.append(abs(speeds[index] - going(name)[index]))
    return off, unsteady, wrong_speed


def report(out):
    tasks = [(name, task) for name in RUNS for task in tasks_of(name)]
    found = {name: [] for name in RUNS}
    with ProcessPoolExecutor() as pool:
        for (name, _), some in zip(
            tasks, pool.map(answers, [one for _, one in tasks]), strict=True
        ):
            found[name] += some
    rows = {
        said: {name: measured(name, *shown(name, found[name], given)) for name in RUNS}
        for said, given in FILTERS.items()
    }

    print("Each outing located from the other two, as --locate --watch does it", file=out)
    for name, run in RUNS.items():
        made = "" if run.speed is None else ", made out of the third"
        print(f"  {name}: {run.said}, {len(found[name])} scans{made}", file=out)
    head = " " * 24 + "".join(f"{name:>12}" for name in RUNS)
    for title, unit, of in (
        ("How far off, on average", "m", lambda off, *_: mean(one for _, one in off)),
        (
            "Nine in ten within",
            "m",
            lambda off, *_: sorted(one for _, one in off)[int(0.9 * len(off))],
        ),
        (
            "How much more or less than the walker the answer moved, from one scan to the next",
            "m",
            lambda _, unsteady, __: mean(unsteady),
        ),
        (
            "How far the speed the live map gives was from the walker's, on average",
            "m/s",
            lambda _, __, wrong: mean(wrong) if wrong else None,
        ),
    ):
        print(f"\n{title}\n{head}", file=out)
        for said, row in rows.items():
            values = [of(*row[name]) for name in RUNS]
            if None not in values:
                line = "".join(f"{f'{one:.1f} {unit}':>12}" for one in values)
                print(f"{said:<24}{line}", file=out)

    print("\nNearer by 1 m/s2 than by 0.1, in 95 of 100 resamplings by the minute", file=out)
    was, now = rows["0.1 m/s2, up to 0.12.0"], rows["1 m/s2, the default"]
    for name in RUNS:
        gains = [
            (when, before - after)
            for (when, before), (_, after) in zip(was[name][0], now[name][0], strict=True)
        ]
        gain, low, high = by_the_minute(gains)
        print(f"  {name}: {gain:.1f} m on average, {low:.1f} to {high:.1f} m", file=out)


if __name__ == "__main__":
    report(sys.stdout)
