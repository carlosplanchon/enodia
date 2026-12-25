"""What `--travel` makes of somebody on foot, on a bicycle and in a car.

    uv run python samples/dolores_gps/check_travel.py > samples/dolores_gps/dolores-gps-travel.txt

The rides are made out of the two outings with a scan a second: December's, which was walked,
and the third, which went at some 10 km/h. Each is located from the other's map, the way
`--locate --watch` runs, and all of that is Enodia's own code.

A ride takes the streets of its outing at speeds of its own. It has one for each block, slows
down for the corners where it turns and for some of the others, and waits at some of them. Its
scans are put together channel by channel. A scan takes half a second to sweep its channels, and
a car is five metres further on by the end of it, so each channel is as the outing heard it in
the scan that came to it nearest to where the ride is by then. Which channels a scan sweeps is as
in the scans of the outing, one after another, and what it did not sweep is filled in from the
ones before it, as on any run, which is how a car goes on hearing a street it has left.

What that leaves out is the car itself, whose body the signals have to get through. And the
speeds are made up, for streets with a corner every hundred metres. The first thing measured is
an outing made again this way at the pace it really had, which should come out as it was.
"""

import random
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import cache
from itertools import pairwise
from math import atan2, degrees, hypot, inf, sqrt
from statistics import mean, median

from check_gps import HALF, HERE, OLDER, ON_THE_MAP_M, OUTING, RESAMPLED, Track, blocks_of
from check_off_the_map import table
from check_pace import NOTEBOOK, OLD_OUTINGS, STREETS, TRACK
from check_walking_pace import AT_A_TIME, travelled

from enodia.fingerprint import (
    AUTO,
    BAND_SLOPE_M,
    LOOK_BACK,
    ON_FOOT,
    TRAVELS,
    InView,
    OnTheMap,
    Pace,
    Speedometer,
    Travel,
    check_map,
    follow,
    read_map,
    without_walk,
)
from enodia.reconcile import filled_in, reconcile
from enodia.streets import distance_metres, east_north, nearest_point, read_streets

# Each outing, its notebook, and the map it is located from.
OUTINGS = {
    "December": (*OLD_OUTINGS[1], HERE / "dolores-gps-map.jsonl"),
    "the third": (OUTING, NOTEBOOK, OLDER[1]),
}
OWN = {"December": OLDER[1], "the third": HERE / "dolores-gps-map.jsonl"}
# How long before the end of a scan it swept a channel of 2.4 GHz and one of 5, on average, by
# the log of the third outing as it was before it was published, which leaves that out.
AGO_S = {2: 0.25, 5: 0.5}
STEP_M = 0.5  # how finely the speed of a ride is worked out
STANDING_MS = 0.3
TURNS = 45.0  # degrees, from which a way turns at a corner
GOING_S = 1.5  # either side of a scan, to say which way somebody was going and how fast
AGAIN, WAS = "made again", "as it was"
BASES = (5, 10, 15, 20, 25)  # metres that a band could start from
ALIKE = (0.0, 0.3, 0.4, 0.5, 0.6, inf)  # how alike an answer and its scan were, to go by


@dataclass(frozen=True)
class Going:
    """How somebody goes along the streets: in m/s, m/s2 and seconds, between two ends."""

    rides: int
    along: tuple[float, float]
    turning: tuple[float, float]  # past a corner where the way turns
    past: tuple[float, float]  # past some of the others, by how often
    slows: float
    waiting: tuple[float, float]  # how long, and at how many of the corners
    waits: float
    speeds_up: float
    slows_down: float
    fast: float  # from where on it is said how far behind the answers are


GOING = {
    "foot": Going(1, (1.2, 1.5), (1.0, 1.3), (1.0, 1.3), 0.0, (3, 20), 0.20, 1.0, 1.0, 1.0),
    "bicycle": Going(3, (4.2, 5.6), (2.2, 3.2), (2.5, 4.0), 0.45, (2, 15), 0.15, 0.8, 1.5, 4.0),
    "car": Going(4, (8.5, 12.5), (3.5, 5.5), (4.5, 7.0), 0.40, (2, 20), 0.35, 1.8, 2.5, 7.5),
}
CASES = [(name, travel) for travel in GOING for name in OUTINGS]


@dataclass(frozen=True)
class Way:
    """An outing as a way to ride along, and what there was to hear on it."""

    scans: list
    where: list  # each of them was taken
    along: list  # and how far along the way that is, in metres
    corners: list  # how far along each one is, and whether the way turns there
    heard: dict  # the scans that swept each channel, by how far along they came to it
    every_s: float  # from one scan to the next

    def place(self, metres):
        """The coordinates so far along the way."""
        index = min(max(bisect_right(self.along, metres), 1), len(self.along) - 1)
        share = part(self.along[index - 1], metres, self.along[index])
        (lat, lon), (to_lat, to_lon) = self.where[index - 1], self.where[index]
        return lat + (to_lat - lat) * share, lon + (to_lon - lon) * share

    def bearing(self, first, last):
        return degrees(atan2(*east_north(self.place(first), self.place(last))))


@dataclass(frozen=True)
class Ride:
    """Somebody going along a way: the scans, where each was taken, which block of the map that
    is nearest to and how far from it, and how many metres east and north a second they went."""

    scans: list
    where: list
    near: list
    ahead: list


@dataclass(frozen=True)
class Shown:
    """An answer as a run shows it after a scan."""

    block: tuple  # the nearest to the scan, and not the one it was placed on
    beyond_m: float  # how far the scan was from it
    off_m: float
    behind_m: float | None  # how far back along the way they were going
    unsteady_m: float | None  # how much more or less it moved than they did since the last scan
    fast: float
    score: float
    held_s: float
    doubt: float  # the variance the pace has of where along the block they are
    going: Travel | None  # how they were taken to be going, unless each scan was as it came
    average: float | None  # the last that `--travel auto` had to tell that by, if it did


def part(before, here, after):
    """How far along something is between two others, from nought to one."""
    return 0.0 if after <= before else min(1.0, max(0.0, (here - before) / (after - before)))


@cache
def map_for(name):
    """The map an outing is located from, as a log is gone through on it, what its networks
    weigh, and its levels."""
    known, _ = without_walk(read_map(OUTINGS[name][2]), [])
    return known, known.weights, known.levels(True)


@cache
def way_of(name):
    log, notebook, _ = OUTINGS[name]
    placed = reconcile(log, notebook, False, read_streets(STREETS)).placed
    scans, where = [one.scan for one in placed], [one.position.coordinates for one in placed]
    if name == "the third":
        track = Track(TRACK)
        where = [track.at(one.time + HALF) for one in scans]
    along, heard = travelled(where), defaultdict(list)
    every = (scans[-1].time - scans[0].time).total_seconds() / (len(scans) - 1)
    for index, scan in enumerate(scans):
        first, last = max(0, index - 3), min(len(scans) - 1, index + 3)
        speed = (along[last] - along[first]) / ((last - first) * every)
        for channel in scan.swept:
            heard[channel].append((along[index] - speed * AGO_S[channel // 1000], index))
    way = Way(scans, where, along, [], {one: sorted(by) for one, by in heard.items()}, every)
    blocks = [{one.position.start.name, one.position.end.name} for one in placed]
    for at, before, after in zip(along[1:], blocks, blocks[1:], strict=False):
        if before != after:
            turned = way.bearing(at + 8, at + 30) - way.bearing(at - 30, at - 8)
            way.corners.append((at, abs((turned + 180) % 360 - 180) > TURNS))
    return way


def ridden(way, going, rng, stops=()):
    """When a ride passes each step of a way: the seconds, and the metres. It comes to a stop
    at some of them, for whoever gets in or out."""
    steps = int(way.along[-1] / STEP_M) + 1
    speed, waits = [0.0] * steps, {}
    corners = [(int(at / STEP_M), turns) for at, turns in way.corners]
    for first, last in pairwise([0, *(at for at, _ in corners), steps]):
        speed[first:last] = [rng.uniform(*going.along)] * (last - first)
    for at, turns in corners:
        if rng.random() < going.waits:
            speed[at], waits[at] = STANDING_MS, rng.uniform(*going.waiting)
        elif turns:
            speed[at] = min(speed[at], rng.uniform(*going.turning))
        elif rng.random() < going.slows:
            speed[at] = min(speed[at], rng.uniform(*going.past))
    for at in (0, *(int(one / STEP_M) for one in stops), -1):
        speed[at] = STANDING_MS
    # No sooner than it can speed up after a corner, nor slow down before the next one.
    for at in range(1, steps):
        speed[at] = min(speed[at], sqrt(speed[at - 1] ** 2 + 2 * going.speeds_up * STEP_M))
    for at in range(steps - 2, -1, -1):
        speed[at] = min(speed[at], sqrt(speed[at + 1] ** 2 + 2 * going.slows_down * STEP_M))
    seconds, passed = 0.0, []
    for at in range(steps):
        passed.append((seconds, at * STEP_M))
        if at in waits:
            seconds += waits[at]
            passed.append((seconds, at * STEP_M))
        seconds += 2 * STEP_M / (speed[at] + speed[min(at + 1, steps - 1)])
    return passed


def reached(passed, seconds):
    """How far along the way a ride is by then."""
    index = min(max(bisect_right(passed, (seconds, inf)), 1), len(passed) - 1)
    (before, here), (after, there) = passed[index - 1], passed[index]
    return here + (there - here) * part(before, seconds, after)


def heard_at(way, passed, seconds, swept):
    """The networks that a scan of these channels hears on a ride, when it ends by then."""
    networks = {}
    for channel in sorted(swept):
        here = reached(passed, max(0.0, seconds - AGO_S[channel // 1000]))
        scans = way.heard[channel]
        after = bisect_left(scans, (here, -1))
        _, index = min(scans[max(0, after - 1) : after + 1], key=lambda one: abs(one[0] - here))
        for network in way.scans[index].networks:
            if network.frequency == channel:
                networks.setdefault(network.key, network)
    return list(networks.values())


def ride_of(asked):
    """A ride along the way of an outing, or the outing itself, made again or as it was."""
    name, travel, number = asked
    way = way_of(name)
    if travel in GOING:
        rng = random.Random(f"{name}, {travel}, {number}")
        return ride_by(name, ridden(way, GOING[travel], rng), rng)
    moments = [(one.time - way.scans[0].time).total_seconds() for one in way.scans]
    passed = list(zip(moments, way.along, strict=True))
    return taken_at(name, passed, moments, again=travel == AGAIN)


def ride_by(name, passed, rng):
    """The scans of somebody who passes each step of the way of an outing when `passed` says."""
    way, late = way_of(name), rng.random()
    first = rng.randrange(len(way.scans))
    count = int((passed[-1][0] - late) / way.every_s)
    return taken_at(name, passed, [late + index * way.every_s for index in range(count)], first)


def taken_at(name, passed, moments, first=0, again=True):
    """The scans that end at some moments on a ride, or those of the outing as they were. Each
    sweeps the channels that one of the outing did, from the `first` on."""
    way, blocks = way_of(name), blocks_of(map_for(name)[0]).items()
    began, ride = way.scans[0].time, Ride([], [], [], [])
    for index, moment in enumerate(moments):
        scan = way.scans[(first + index) % len(way.scans)]
        if again:
            networks = heard_at(way, passed, moment, scan.swept)
            when = began + timedelta(seconds=moment)
            scan = replace(scan, time=when, networks=networks, cycle=index + 1)
        ends = [way.place(reached(passed, moment + one)) for one in (-GOING_S, 0, GOING_S)]
        ride.scans.append(scan)
        ride.where.append(ends[1])
        ride.near.append(min((nearest_point(line, ends[1])[2], key) for key, line in blocks))
        east, north = east_north(ends[0], ends[2])
        ride.ahead.append((east / (2 * GOING_S), north / (2 * GOING_S)))
    return ride


def tasks_of(name, ride):
    """The scans of a ride as they are looked up, some at a time (`answers`)."""
    looks = [InView(list(one.networks), one.swept) for one in filled_in(ride.scans)]
    for first in range(0, len(looks), AT_A_TIME):
        before = min(first, LOOK_BACK)
        yield name, looks[first - before : first + AT_A_TIME], before


def answers(task):
    """Where some of the scans of a ride put it, before it is kept to any pace, but for the
    first few, which are there for the ones after them to look back on."""
    name, looks, before = task
    known, weigh, levels = map_for(name)
    placed = list(follow(known, looks, by_rarity=weigh))
    return [levels.place(*one) for one in zip(placed[before:], looks[before:], strict=True)]


def held_out(name):
    """The scans of an outing with each pass held out of its own map, as `--check-map` does it at
    a walking pace, by whether the rest of the map still has the block they were taken on."""
    known, passes, rows = read_map(OWN[name]), defaultdict(set), {True: [], False: []}
    for one in known:
        passes[one.place.key].add(one.walk)
    for one in check_map(known, sequence="tie", keep_pace=True):
        if one.wrong_stretch or one.error_m is not None:
            band = ON_FOOT.band_m(one.found.score)
            held = not one.wrong_stretch and one.error_m <= band
            rows[len(passes[one.truth.key]) > 1].append((one.across_mark, one.error_m, held))
    return rows


def shown(name, ride, found, travel, meter=None):
    """What a run shows after each scan of a ride, by which scan it is, for somebody going by
    `travel`, or taking each scan as it comes. `travel` can be a way for each of the scans, and
    with `--travel auto` a `meter` can tell which it is in another way."""
    pace, standing, last, rows, doubt = None, OnTheMap(), None, {}, 0.0
    going, meter = None, (meter or Speedometer()) if travel == AUTO else None
    if travel is not None:
        pace = Pace.of(map_for(name)[0])
    for index, one in enumerate(found):
        when, here, (east, north) = ride.scans[index].time, ride.where[index], ride.ahead[index]
        if meter is not None:
            going = meter.keep(one, when.timestamp())
        elif pace is not None:
            going = TRAVELS[travel if isinstance(travel, str) else travel[index]]
        if pace is not None:
            pace.max_speed_ms, pace.acceleration_ms2 = going.max_speed_ms, going.acceleration_ms2
        kept = one if pace is None else pace.keep(one, when.timestamp())
        if pace is not None and pace.walking is not None:
            doubt = pace.walking.spread[0]
        before = last
        if not standing.keep(kept, when.timestamp()):
            last = None
        elif kept is not None:
            last = kept.place.coordinates, kept.score
        if last is None:
            continue
        (there, score), (beyond, block), fast = last, ride.near[index], hypot(east, north)
        to_east, to_north = east_north(there, here)
        behind = (to_east * east + to_north * north) / fast if fast > STANDING_MS else None
        unsteady = None
        if before is not None:
            moved = distance_metres(*ride.where[index - 1], *here)
            unsteady = abs(distance_metres(*before[0], *there) - moved)
        held = when.timestamp() - standing.matched
        off = distance_metres(*there, *here)
        average = meter.averages[-1][1] if meter is not None and meter.averages else None
        rows[index] = Shown(
            block, beyond, off, behind, unsteady, fast, score, held, doubt, going, average
        )
    return rows


def by_the_block(pairs):
    """A mean, and what 95 of 100 resamplings make of it. By whole blocks, since the rides pass
    each of them more than once and hear the same scans there."""
    blocks = defaultdict(list)
    for block, value in pairs:
        blocks[block].append(value)
    whole = [(sum(one), len(one)) for _, one in sorted(blocks.items())]
    rng, means = random.Random(1), []
    for _ in range(RESAMPLED):
        drawn = rng.choices(whole, k=len(whole))
        means.append(sum(one for one, _ in drawn) / sum(many for _, many in drawn))
    means.sort()
    low, high = means[int(0.025 * RESAMPLED)], means[int(0.975 * RESAMPLED) - 1]
    return sum(one for one, _ in whole) / sum(many for _, many in whole), low, high


def until_now(one):
    """How far off an answer was said to be at most, two times in three, up to Enodia 0.14.0."""
    return 20 + 60 * (1 - one.score)


def from_base(travel, base_m=None):
    """The same as it is said now, or as it would be from another base."""
    base = TRAVELS[travel].band_base_m if base_m is None else base_m
    grows = TRAVELS[travel].band_grows_ms
    return lambda one: base + BAND_SLOPE_M * (1 - one.score) + grows * one.held_s


def as_taken(one):
    """The same for how `--travel auto` took them to be going at that scan."""
    return one.going.band_m(one.score, one.held_s)


def within(some, band):
    return sum(one.off_m <= band(one) for one in some)


def share_within(some, band):
    held, low, high = by_the_block((one.block, one.off_m <= band(one)) for one in some)
    return f"{held:.0%} ({low:.0%} to {high:.0%})"


class Runs:
    """Every ride located, and what a run shows of each by one way of going or another."""

    def __init__(self):
        wanted = [(name, one, 0) for name in OUTINGS for one in (AGAIN, WAS)]
        wanted += [(*case, number) for case in CASES for number in range(GOING[case[1]].rides)]
        self.rides, self.found, self.kept = defaultdict(list), defaultdict(list), {}
        with ProcessPoolExecutor() as pool:
            passes = pool.map(held_out, OWN)
            for (name, travel, _), ride in zip(wanted, pool.map(ride_of, wanted), strict=True):
                self.rides[name, travel].append(ride)
            asked = [
                (case, number, task)
                for case, some in self.rides.items()
                for number, ride in enumerate(some)
                for task in tasks_of(case[0], ride)
            ]
            done = pool.map(answers, [task for _, _, task in asked])
            for (case, number, _), some in zip(asked, done, strict=True):
                self.found[case, number] += some
            self.passes = dict(zip(OWN, passes, strict=True))

    def shown(self, case, travel):
        """For each ride of a case, every answer shown, by which scan it was after."""
        if (case, travel) not in self.kept:
            self.kept[case, travel] = [
                shown(case[0], ride, self.found[case, number], travel)
                for number, ride in enumerate(self.rides[case])
            ]
        return self.kept[case, travel]

    def on_the_map(self, case, travel):
        rows = [one for ride in self.shown(case, travel) for one in ride.values()]
        return [one for one in rows if one.beyond_m <= ON_THE_MAP_M]

    def off(self, case, travel):
        return f"{mean(one.off_m for one in self.on_the_map(case, travel)):.1f} m"

    def nearer(self, case, travel):
        """How much nearer the answers are than with the pace of a walk."""
        both = zip(self.shown(case, "foot"), self.shown(case, travel), strict=True)
        pairs = [
            (now[one].block, was[one].off_m - now[one].off_m)
            for was, now in both
            for one in sorted(was.keys() & now.keys())
            if now[one].beyond_m <= ON_THE_MAP_M
        ]
        gain, low, high = by_the_block(pairs)
        return f"{gain:.1f} m ({low:.1f} to {high:.1f})"

    def behind(self, case, travel):
        fast = GOING[case[1]].fast
        some = [one for one in self.on_the_map(case, travel) if one.fast >= fast]
        return f"{median(one.behind_m for one in some):.0f} m"

    def unsteady(self, case, travel):
        some = [one.unsteady_m for one in self.on_the_map(case, travel)]
        return f"{mean(one for one in some if one is not None):.1f} m"


def of_the_rides(runs, out):
    rows = []
    for name, travel in CASES:
        rides, way = runs.rides[name, travel], way_of(name)
        scans = sum(len(one.scans) for one in rides)
        fast = sorted(3.6 * hypot(*one) for ride in rides for one in ride.ahead)
        whole = 3.6 * way.along[-1] * len(rides) / (scans * way.every_s)
        speeds = whole, median(fast), fast[int(0.99 * len(fast))]
        rows.append((len(rides), scans, *(f"{one:.0f} km/h" for one in speeds)))
    labels = ("rides", "scans, in all", "on average", "half the time under", "at the most")
    columns = [f"{name}, {travel}" for name, travel in CASES]
    table(
        "The rides, each located from the map of the other outing",
        columns,
        list(zip(labels, zip(*rows, strict=True), strict=True)),
        out,
    )


def of_the_outings(runs, out):
    table(
        "An outing made again this way at its own pace, how far off on average",
        [f"{name}, {one}" for name in OUTINGS for one in (AGAIN, WAS)],
        [
            (said, [runs.off((name, one), way) for name in OUTINGS for one in (AGAIN, WAS)])
            for said, way in (("each scan as it comes", None), ("--travel foot", "foot"))
        ],
        out,
    )


def of_the_pace(runs, out):
    columns = [f"{name}, {travel}" for name, travel in CASES]
    ways = {"each scan as it comes": None} | {f"--travel {one}": one for one in (*GOING, AUTO)}
    for title, of, those in (
        ("How far off, on average", runs.off, ways),
        (
            "How much nearer than with --travel foot, and in 95 of 100 resamplings by the block",
            runs.nearer,
            {said: way for said, way in ways.items() if way != "foot"},
        ),
        (
            "How far behind them, half the time, going at over "
            + ", ".join(f"{3.6 * one.fast:.0f}" for one in GOING.values())
            + " km/h",
            runs.behind,
            ways,
        ),
        (
            "How much more or less than them the answer moved, from one scan to the next",
            runs.unsteady,
            ways,
        ),
    ):
        rows = [(said, [of(case, way) for case in CASES]) for said, way in those.items()]
        table(title, columns, rows, out)


def of_the_average(runs, out):
    """What `--travel auto` tells how somebody goes by, and what it makes of it."""
    cases = [*((name, WAS) for name in OUTINGS), *CASES]
    taken = {
        case: [one for ride in runs.shown(case, AUTO) for one in ride.values()] for case in cases
    }
    rows = []
    for share, said in ((0.5, "half the time under"), (0.9, "nine in ten"), (0.99, "99 in 100")):
        fast = {
            case: sorted(3.6 * one.average for one in some if one.average is not None)
            for case, some in taken.items()
        }
        rows.append((said, [f"{one[int(share * len(one))]:.0f} km/h" for one in fast.values()]))
    for way in TRAVELS.values():
        shares = [mean(one.going is way for one in some) for some in taken.values()]
        rows.append((f"taken to be {way.said}", [f"{one:.0%}" for one in shares]))
    table(
        "How fast the answers of 45 seconds say that they go, and what --travel auto makes of it",
        [f"{name}, {travel}" for name, travel in cases],
        rows,
        out,
    )


def two_in_three(some):
    """How far off two in three of some answers were at the most."""
    return f"{sorted(one.off_m for one in some)[2 * len(some) // 3]:.0f} m"


def of_the_error(runs, out):
    """What there is to tell a good answer by: how alike it was, and how sure the pace is of it."""
    alike, columns = list(pairwise(ALIKE)), []
    for name in OUTINGS:
        rows = [one for one in runs.on_the_map((name, WAS), "foot") if not one.held_s]
        sure = sorted(rows, key=lambda one: one.doubt)
        some = [rows]
        some += [[one for one in rows if low <= one.score < high] for low, high in alike]
        for first, last in pairwise(round(len(sure) * one / 3) for one in range(4)):
            some.append(sure[first:last])
        columns += [list(map(len, some)), list(map(two_in_three, some))]
    labels = ["all of them", f"under {ALIKE[1]:.0%} alike"]
    labels += [f"{low:.0%} to {high:.0%}" for low, high in alike[1:-1]]
    labels += [f"{ALIKE[-2]:.0%} and up"]
    labels += ["the pace's surest third", "its middle third", "the third it doubts most"]
    table(
        "On foot, as they were, how far off two in three of the answers that a scan gave were",
        [one for name in OUTINGS for one in (f"{name}, answers", "within")],
        list(zip(labels, zip(*columns, strict=True), strict=True)),
        out,
    )


def of_the_band(runs, out):
    columns = [f"{name}, {travel}" for name, travel in CASES]
    own = {case: runs.on_the_map(case, case[1]) for case in CASES}
    comes = {case: runs.on_the_map(case, None) for case in CASES}
    rows = [("up to 0.14.0", [share_within(own[case], until_now) for case in CASES])]
    for base in BASES:
        said = [share_within(own[case], from_base(case[1], base)) for case in CASES]
        rows.append((f"from {base} m", said))
    said = [share_within(own[case], from_base(case[1])) for case in CASES]
    rows.append(("as it is", said))
    said = [share_within(comes[case], from_base(case[1])) for case in CASES]
    rows.append(("with --no-walking-pace", said))
    said = [share_within(runs.on_the_map(case, AUTO), as_taken) for case in CASES]
    rows.append(("with --travel auto", said))
    table("How many answers the band holds, which promises two in three", columns, rows, out)
    table(
        "How far off it says they may be, on average",
        columns,
        [
            ("up to 0.14.0", [f"{mean(map(until_now, own[case])):.0f} m" for case in CASES]),
            ("as it is", [f"{mean(map(from_base(case[1]), own[case])):.0f} m" for case in CASES]),
        ],
        out,
    )
    held = {case: [one for one in own[case] if one.held_s > 0] for case in CASES}
    still = {case: [replace(one, held_s=0.0) for one in held[case]] for case in CASES}
    table(
        "The answers held over scans that match nothing",
        columns,
        [
            ("answers", [len(held[case]) for case in CASES]),
            ("in the band", [within(held[case], from_base(case[1])) for case in CASES]),
            ("if it did not grow", [within(still[case], from_base(case[1])) for case in CASES]),
        ],
        out,
    )


def of_the_passes(runs, out):
    some = {(name, has): runs.passes[name][has] for name in OWN for has in (True, False)}
    off = [mean(one for _, one, _ in rows if one is not None) for rows in some.values()]
    table(
        "Each pass held out of the map of its own outing, as --check-map does, at a walking pace",
        [f"{name}, blocks {'it still has' if has else 'walked once'}" for name, has in some],
        [
            ("answers", [len(rows) for rows in some.values()]),
            ("on the block next door", [sum(one for one, _, _ in rows) for rows in some.values()]),
            ("how far off, on average", [f"{one:.0f} m" for one in off]),
            ("in the band", [sum(one for _, _, one in rows) for rows in some.values()]),
        ],
        out,
    )


def of_the_rest(runs, out):
    """The third outing left the streets of December's map three times."""
    rows = []
    everywhere = [one for ride in runs.shown(("the third", WAS), "foot") for one in ride.values()]
    for low, high, said in ((ON_THE_MAP_M, 50, "15 to 50 m off"), (50, inf, "over 50 m off")):
        some = [one for one in everywhere if low < one.beyond_m <= high]
        held = within(some, until_now), within(some, from_base("foot"))
        rows.append((said, (len(some), f"{mean(one.off_m for one in some):.0f} m", *held)))
    table(
        "The third as it was, where its scans were taken off the map and given a place on it",
        ("answers", "how far off", "in the band up to 0.14.0", "as it is"),
        rows,
        out,
    )


def report(out):
    runs = Runs()
    print("What --travel makes of somebody on foot, on a bicycle and in a car", file=out)
    of_it = of_the_rides, of_the_outings, of_the_pace, of_the_average, of_the_error, of_the_band
    for part_of_it in (*of_it, of_the_passes, of_the_rest):
        part_of_it(runs, out)


if __name__ == "__main__":
    report(sys.stdout)
