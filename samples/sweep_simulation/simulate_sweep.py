"""`--sweep busy` against `--sweep all`, on a simulated street, with Enodia's own code.

    uv run python samples/sweep_simulation/simulate_sweep.py \
        > samples/sweep_simulation/sweep-check.txt

A log of full sweeps cannot answer this. It sweeps each channel once every five
seconds or so, and what `busy` is for is sweeping the channels with networks
close by more often than that: resampling such a log cannot invent the looks it
never took. So the street is invented, and every round a strategy asks for is
heard from it, channel by channel, from where the walker is while that channel
is being swept.

Everything that decides is Enodia's: the map is built by `add_to_map` from a log
and a notebook, exactly as `--map-add` builds one, and each run is the loop of
`--locate --watch`, `ChannelPlanner.sweep` planning the rounds, `LastHeard`
filling them in, `follow` locating them and `Pace` keeping them to a walk, with
"Not on the map" held over `MISSES_BEFORE_LOST` scans. Only the radio and the
clock are simulated, and the clock is the one the planner plans by.

What this measures is the model, and the model is stated here so that it can be
argued with. A street of six blocks, with eighteen routers a block and then six,
a third of them dual band, over 38 channels and crowded the way this model
assumes a city crowds them: most of 2.4 GHz on 1, 6 and 11, and 5 GHz mostly on
36-48. Each router falls off with a path loss exponent of 2.8, not the
estimator's 3, behind a shadowing that changes along the street and is the same
every day, with a drift of its own each day and noise on every sighting; one
router in twenty is off on the day located. The card takes 0.11 s a channel and
0.2 s of asking and waiting a round, the synthetic card of `docs/design.md`,
and a full sweep 4.4 s, about what a card of both bands takes. Nothing of it has
been walked.
"""

from __future__ import annotations

import argparse
import math
import random
import statistics
import sys
import tempfile
from bisect import bisect_right
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import pairwise, repeat
from pathlib import Path

from ifpeek import AccessPoint, WifiScan

from enodia.channels import INTERVAL, ChannelPlanner
from enodia.cli import MISSES_BEFORE_LOST
from enodia.fingerprint import Fingerprint, InView, Location, Pace, add_to_map, follow, read_map
from enodia.netlog import SCAN_EVENT, LogRecord, NetworkLog, seen_network
from enodia.reconcile import LastHeard, folded

TZ = timezone(timedelta(hours=-3))
EARTH_M = 6_371_000.0
LAT0, LON0 = -34.9, -56.16  # where the street starts; it runs due west

STREET = "Larga"
CROSSINGS = ("Uno", "Dos", "Tres", "Cuatro", "Cinco", "Seis", "Siete")
BLOCK_M = 110.0
LENGTH_M = BLOCK_M * (len(CROSSINGS) - 1)
BEYOND_M = 60.0  # routers past either end, so the end blocks are not empty

# Routers a block: a street of flats in a city, and one of houses where the map is thin.
DENSITIES = (18, 6)
DUAL_BAND = 0.35  # of routers, a second BSSID on 5 GHz at the same place
OFF_ON_THE_DAY = 0.05  # of BSSIDs, off on the day located

FREQUENCIES_24 = tuple(2412 + 5 * k for k in range(13))
COMMON_24 = (2412, 2437, 2462)
LOW_5 = (5180, 5200, 5220, 5240)
DFS_5 = (5260, 5280, 5300, 5320, *range(5500, 5721, 20))
HIGH_5 = (5745, 5765, 5785, 5805, 5825)
FREQUENCIES = (*FREQUENCIES_24, *LOW_5, *DFS_5, *HIGH_5)  # 38 channels

EXPONENT = 2.8
ANTENNA_M = 3.0
HEARD_DBM = -90.0
NOISE_DB = 2.5  # on every sighting
DRIFT_DB = 1.5  # each router, each day
SHADOW_DB = 3.0  # each of two waves of it along the street

DWELL_S = 0.11  # a channel
ASKING_S = 0.2  # a round, half before the first channel and half after the last
WORK_S = 0.05  # locating and drawing, after each round
MAP_INTERVAL_S = 5  # the walks the map is made of, at Enodia's default

SAMPLE_S = 0.5  # how often what the run shows is compared with where the walker is
SETTLE_S = 10.0  # the start, before any strategy has had a round, is not counted


def mark(index: int) -> str:
    return f"{STREET} y {CROSSINGS[index]}"


def coordinates(along: float, offset: float = 0.0) -> tuple[float, float]:
    """A point `along` metres west of the first corner and `offset` north of the street."""
    per_degree = math.radians(EARTH_M)
    lat = LAT0 + offset / per_degree
    return lat, LON0 - along / (per_degree * math.cos(math.radians(LAT0)))


# --- The street ---------------------------------------------------------------


@dataclass(frozen=True)
class Router:
    """One BSSID: where it stands, what it sends, and how the street shadows it."""

    number: int
    along: float
    offset: float
    frequency: int
    power_dbm: float
    waves: tuple[tuple[float, float, float], ...]  # (amplitude, wavelength, phase)

    def level(self, along: float, drift: float, rng: random.Random) -> float:
        distance = math.sqrt((along - self.along) ** 2 + self.offset**2 + ANTENNA_M**2)
        shadow = sum(a * math.sin(2 * math.pi * along / w + p) for a, w, p in self.waves)
        return (
            self.power_dbm
            + drift
            + shadow
            - 10 * EXPONENT * math.log10(max(distance, 1.0))
            + rng.gauss(0.0, NOISE_DB)
        )

    def heard(self, level: float, seen_ms_ago: int) -> AccessPoint:
        return AccessPoint(
            ssid=f"sim-{self.number:03d}",
            bssid=f"02:00:00:00:{self.number >> 8:02x}:{self.number & 0xFF:02x}",
            frequency=self.frequency,
            signal_dbm=round(level),
            signal_percent=0,
            security="psk",
            connected=False,
            seen_ms_ago=seen_ms_ago,
        )


def frequency_24(rng: random.Random) -> int:
    return rng.choice(COMMON_24) if rng.random() < 0.75 else rng.choice(FREQUENCIES_24)


def frequency_5(rng: random.Random) -> int:
    roll = rng.random()
    return rng.choice(LOW_5 if roll < 0.5 else HIGH_5 if roll < 0.7 else DFS_5)


def street(rng: random.Random, per_block: int) -> list[Router]:
    """The routers of one simulated street."""
    routers: list[Router] = []

    def add(along: float, offset: float, frequency: int, power: float) -> None:
        waves = tuple(
            (SHADOW_DB, rng.uniform(15.0, 60.0), rng.uniform(0.0, 2 * math.pi)) for _ in range(2)
        )
        routers.append(Router(len(routers) + 1, along, offset, frequency, power, waves))

    span = LENGTH_M + 2 * BEYOND_M
    for _ in range(round(per_block * span / BLOCK_M)):
        along = rng.uniform(-BEYOND_M, LENGTH_M + BEYOND_M)
        far = rng.random() < 0.1
        offset = rng.uniform(60.0, 120.0) if far else rng.uniform(8.0, 40.0)
        offset *= rng.choice((-1.0, 1.0))
        power = rng.uniform(-45.0, -35.0)
        add(along, offset, frequency_24(rng), power)
        if rng.random() < DUAL_BAND:
            add(along, offset, frequency_5(rng), power - 5.0)
    return routers


@dataclass(frozen=True)
class Day:
    """The street on one day: each router's drift, and the ones that are off."""

    drift: dict[int, float]
    off: frozenset[int]

    @classmethod
    def of(cls, routers: Sequence[Router], rng: random.Random, off_share: float) -> Day:
        drift = {r.number: rng.gauss(0.0, DRIFT_DB) for r in routers}
        off = frozenset(r.number for r in routers if rng.random() < off_share)
        return cls(drift, off)


# --- The walker ---------------------------------------------------------------


class Walk:
    """Mark to mark at a steady pace, with one stop: where the walker is at each second."""

    def __init__(
        self,
        marks: Sequence[int],
        speed: float,
        stop_at_m: float | None = None,
        stop_for_s: float = 0.0,
    ) -> None:
        self.marks = list(marks)
        self.speed = speed
        self.stop_at_m = stop_at_m  # distance walked when the stop begins
        self.stop_for_s = stop_for_s
        self.legs = [(a * BLOCK_M, b * BLOCK_M) for a, b in pairwise(marks)]
        self.walked_m = sum(abs(b - a) for a, b in self.legs)
        self.end = self._seconds_to(self.walked_m)

    def _seconds_to(self, walked: float) -> float:
        seconds = walked / self.speed
        if self.stop_at_m is not None and walked > self.stop_at_m:
            seconds += self.stop_for_s
        return seconds

    def along(self, seconds: float) -> float:
        """How far west of the first corner the walker is, `seconds` into the walk."""
        if self.stop_at_m is not None:
            stop_begins = self.stop_at_m / self.speed
            if seconds >= stop_begins:
                seconds = max(stop_begins, seconds - self.stop_for_s)
        walked = min(self.walked_m, max(0.0, seconds * self.speed))
        for a, b in self.legs:
            leg = abs(b - a)
            if walked <= leg:
                return a + (b - a) * (walked / leg if leg else 0.0)
            walked -= leg
        return self.legs[-1][1]

    def crossings(self) -> list[float]:
        """When each mark of the walk is reached, the first and the last included."""
        times, walked = [0.0], 0.0
        for a, b in self.legs:
            walked += abs(b - a)
            times.append(self._seconds_to(walked))
        return times


# --- The card -----------------------------------------------------------------


class Card:
    """A radio on the simulated street, sweeping channel after channel by a shared clock."""

    def __init__(self, routers: Sequence[Router], day: Day, walk: Walk, rng: random.Random) -> None:
        self.on: dict[int, list[Router]] = {}
        for router in routers:
            if router.number not in day.off:
                self.on.setdefault(router.frequency, []).append(router)
        self.day, self.walk, self.rng = day, walk, rng
        self.now = 0.0

    def round(self, frequencies: frozenset[int] | None) -> WifiScan:
        """A round over `frequencies`, or every one for None, starting now: the clock moves
        on by what it took, and each network is heard from where the walker was while its
        channel was being swept."""
        channels = sorted(FREQUENCIES if frequencies is None else frequencies)
        start = self.now
        end = start + ASKING_S + len(channels) * DWELL_S
        heard = []
        for index, frequency in enumerate(channels):
            at = start + ASKING_S / 2 + (index + 0.5) * DWELL_S
            along = self.walk.along(at)
            for router in self.on.get(frequency, ()):
                level = router.level(along, self.day.drift[router.number], self.rng)
                if level >= HEARD_DBM:
                    heard.append(router.heard(level, round((end - at) * 1000)))
        self.now = end
        return WifiScan(heard, frozenset(channels))


# --- The map ------------------------------------------------------------------


def map_walk(
    folder: Path,
    token: str,
    start: datetime,
    walk: Walk,
    routers: Sequence[Router],
    day: Day,
    rng: random.Random,
) -> tuple[Path, Path]:
    """The log and the notebook of one walk of full sweeps, as the walk writes them."""
    log_path, notebook = folder / f"{token}.jsonl", folder / f"{token}.txt"
    card = Card(routers, day, walk, rng)
    full = ASKING_S + len(FREQUENCIES) * DWELL_S
    log = NetworkLog(log_path)
    cycle, ends = 0, float(MAP_INTERVAL_S)
    while ends <= walk.end:
        cycle += 1
        card.now = ends - full  # stamped to the second, when each sweep ends
        found = card.round(None)
        log.write(
            LogRecord(
                SCAN_EVENT,
                time=start + timedelta(seconds=ends),
                interface="sim0",
                cycle=cycle,
                outing=token,
                networks=[seen_network(ap) for ap in found.access_points],
                swept=found.swept,
            )
        )
        ends += MAP_INTERVAL_S
    lines = []
    for seconds, index in zip(walk.crossings(), walk.marks, strict=True):
        lat, lon = coordinates(index * BLOCK_M)
        when = start + timedelta(seconds=round(seconds))
        lines.append(f"{when:%H:%M:%S} {mark(index)} @ {lat:.6f}, {lon:.6f}")
    notebook.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log_path, notebook


def build_map(folder: Path, routers: Sequence[Router], rng: random.Random) -> list[Fingerprint]:
    """Two walks of the street on two days, one each way, added to a map by `add_to_map`."""
    last = len(CROSSINGS) - 1
    walks = [
        ("sim-d1", datetime(2026, 11, 2, 17, 0, tzinfo=TZ), Walk(range(last + 1), 1.3)),
        ("sim-d2", datetime(2026, 11, 5, 17, 0, tzinfo=TZ), Walk(range(last, -1, -1), 1.4)),
    ]
    target = folder / "map.jsonl"
    for token, start, walk in walks:
        day = Day.of(routers, rng, 0.0)
        log, notebook = map_walk(folder, token, start, walk, routers, day, rng)
        # By movement, the default up to Enodia 0.12.0, which is what the numbers the
        # documentation quotes were measured with.
        add_to_map(target, log, notebook, by_movement=True, outing=token)
    return read_map(target)


# --- A run of --locate --watch ------------------------------------------------


@dataclass(frozen=True)
class Strategy:
    name: str
    busy: bool
    interval: float | None  # seconds, or None for none asked for, as with no `-t`


STRATEGIES = (
    Strategy("all, -t 5", False, 5.0),
    Strategy("all, -t 1", False, 1.0),
    Strategy("busy, -t 3", True, 3.0),
    Strategy("busy, -t 2", True, 2.0),
    Strategy("busy, -t 1", True, 1.0),
    Strategy("busy", True, None),
)


def run(
    known: Sequence[Fingerprint], card: Card, strategy: Strategy, start: datetime
) -> tuple[list[float], list[Location | None], int]:
    """What the run shows after each round, and when, the way `--locate --watch` keeps it:
    the answer kept to a walking pace, and the last one held over a few that found nothing.
    And how many rounds it took."""
    planner = ChannelPlanner(strategy.interval) if strategy.busy else None
    asked = INTERVAL if strategy.interval is None else strategy.interval
    last_heard = LastHeard()
    rounds = 0

    def scans() -> Iterator[InView]:
        nonlocal rounds
        while card.now < card.walk.end:
            started = card.now
            rounds += 1
            if planner is None:
                found = card.round(None)
            else:
                found, _ = planner.sweep("sim0", card.round, lambda: card.now)
                assert found is not None
            record = LogRecord(
                SCAN_EVENT,
                time=start + timedelta(seconds=card.now),
                interface="sim0",
                cycle=rounds,
                networks=[seen_network(ap) for ap in found.access_points],
                swept=found.swept,
            )
            look = last_heard.fill(record)
            card.now += WORK_S
            yield InView(look.networks, look.swept)
            # The interval asked for, or the one the planner has chosen for its rounds.
            card.now = max(card.now, started + (asked if planner is None else planner.interval))

    pace = Pace.of(known)
    times: list[float] = []
    shown: list[Location | None] = []
    previous: Location | None = None
    missed = 0
    for answer in follow(known, scans(), "tie", False, True):
        found = pace.keep(answer, card.now)
        missed = missed + 1 if found is None else 0
        if found is not None:
            previous = found
        elif missed >= MISSES_BEFORE_LOST:
            previous = None
        times.append(card.now)
        shown.append(previous)
    return times, shown, rounds


# --- How it did ---------------------------------------------------------------

AT = {folded(mark(index)): index * BLOCK_M for index in range(len(CROSSINGS))}


def along_of(found: Location) -> float:
    place = found.place
    a, b = AT[folded(place.name_from)], AT[folded(place.name_to)]
    return a + place.fraction * (b - a)


def stretch_of(found: Location) -> frozenset[float]:
    return frozenset((AT[folded(found.place.name_from)], AT[folded(found.place.name_to)]))


def stretch_at(along: float, heading: float) -> frozenset[float]:
    """The stretch the walker is on, a mark counting as the one it is heading into."""
    index = min(len(CROSSINGS) - 2, max(0, math.floor(along / BLOCK_M + 1e-9)))
    if heading < 0 and abs(along - round(along / BLOCK_M) * BLOCK_M) < 1e-6:
        index = max(0, round(along / BLOCK_M) - 1)
    return frozenset((index * BLOCK_M, (index + 1) * BLOCK_M))


@dataclass
class Score:
    errors: list[float]  # metres, each sample with an answer shown
    fresh: list[float]  # metres, each answer at the moment it is given
    nothing: int  # samples with no answer shown
    samples: int
    latencies: list[float]  # seconds from a corner to the run showing the new stretch
    rounds: int
    seconds: float

    @property
    def mean_m(self) -> float:
        return statistics.fmean(self.errors)

    @property
    def corner_s(self) -> float:
        return statistics.fmean(self.latencies)


def score(walk: Walk, times: list[float], shown: list[Location | None], rounds: int) -> Score:
    errors: list[float] = []
    nothing = samples = 0
    t = SETTLE_S
    while t <= walk.end:
        samples += 1
        index = bisect_right(times, t) - 1
        found = shown[index] if index >= 0 else None
        if found is None:
            nothing += 1
        else:
            errors.append(abs(along_of(found) - walk.along(t)))
        t += SAMPLE_S
    fresh = [
        abs(along_of(found) - walk.along(t))
        for t, found in zip(times, shown, strict=True)
        if t >= SETTLE_S and found is not None
    ]
    latencies = []
    crossings = walk.crossings()
    for k in range(1, len(crossings) - 1):
        before, here, after = walk.marks[k - 1 : k + 2]
        if before == after:
            continue  # turned round at the mark: the same stretch either side of it
        crossed = crossings[k]
        heading = (after - here) * BLOCK_M
        t = crossed
        while t <= walk.end:
            index = bisect_right(times, t) - 1
            found = shown[index] if index >= 0 else None
            if found is not None and stretch_of(found) == stretch_at(walk.along(t), heading):
                break
            t += SAMPLE_S / 5
        latencies.append(t - crossed)
    return Score(errors, fresh, nothing, samples, latencies, rounds, walk.end)


def one_street(seed: int, per_block: int) -> dict[str, Score]:
    rng = random.Random(seed)
    routers = street(rng, per_block)
    with tempfile.TemporaryDirectory() as folder:
        known = build_map(Path(folder), routers, rng)
    # Located on another day: west four blocks and a half, half a minute's stop in the
    # third, round at the fifth corner and back two blocks.
    walk = Walk([0, 1, 2, 3, 4, 5, 4, 3], 1.35, stop_at_m=2.5 * BLOCK_M, stop_for_s=30.0)
    day = Day.of(routers, rng, OFF_ON_THE_DAY)
    start = datetime(2026, 11, 9, 17, 0, tzinfo=TZ)
    scores = {}
    for strategy in STRATEGIES:
        # Every strategy hears the same street on the same day, with noise of its own.
        card = Card(routers, day, walk, random.Random(seed * 1000 + STRATEGIES.index(strategy)))
        times, shown, rounds = run(known, card, strategy, start)
        scores[strategy.name] = score(walk, times, shown, rounds)
    return scores


def report(seeds: Sequence[int], out=sys.stdout) -> None:
    print(
        f"{len(seeds)} simulated streets of {len(CROSSINGS) - 1} blocks of {BLOCK_M:.0f} m "
        f"for each density, {len(FREQUENCIES)} channels;\na full sweep takes "
        f"{ASKING_S + len(FREQUENCIES) * DWELL_S:.1f} s. Each street located from a map of two "
        "walks of full sweeps, on a\nthird day, and what the run shows compared with where the "
        f"walker is every {SAMPLE_S} s.",
        file=out,
    )
    with ProcessPoolExecutor() as pool:
        for per_block in DENSITIES:
            per_seed = list(pool.map(one_street, seeds, repeat(per_block)))
            print(f"\n\n--- {per_block} routers a block ---\n", file=out)
            table(per_seed, out)
    print(
        "\nmean m and p90 m: how far what the run shows is from where the walker is, "
        "on the samples\nwith an answer shown; <=20 m and <=50 m: share of all samples within "
        "that; nothing: share\nwith no answer shown; corner s: seconds from walking past a "
        "corner to the run showing\nthe new block, mean and worst; when given: mean m of each "
        "answer at the moment it is\ngiven, before the walker has moved on from it. A change "
        f"below nought is the strategy doing\nbetter than {STRATEGIES[0].name} on the same "
        "street, on the same day.",
        file=out,
    )


def table(per_seed: Sequence[dict[str, Score]], out) -> None:
    header = (
        f"{'':12}{'rounds/min':>11}{'mean m':>9}{'p90 m':>8}{'<=20 m':>8}{'<=50 m':>8}"
        f"{'nothing':>9}{'corner s':>10}{'worst s':>9}{'when given':>12}"
        f"{'mean m, by street':>22}"
    )
    print(header, file=out)
    for strategy in STRATEGIES:
        scores = [one[strategy.name] for one in per_seed]
        errors = [e for s in scores for e in s.errors]
        samples = sum(s.samples for s in scores)
        latencies = [x for s in scores for x in s.latencies]
        rate = 60 * sum(s.rounds for s in scores) / sum(s.seconds for s in scores)
        means = [s.mean_m for s in scores]
        print(
            f"{strategy.name:12}{rate:>11.1f}{statistics.fmean(errors):>9.1f}"
            f"{statistics.quantiles(errors, n=10)[-1]:>8.1f}"
            f"{sum(e <= 20 for e in errors) / samples:>8.0%}"
            f"{sum(e <= 50 for e in errors) / samples:>8.0%}"
            f"{sum(s.nothing for s in scores) / samples:>9.0%}"
            f"{statistics.fmean(latencies):>10.1f}{max(latencies):>9.1f}"
            f"{statistics.fmean(f for s in scores for f in s.fresh):>12.1f}"
            f"{min(means):>13.1f} to {max(means):<5.1f}",
            file=out,
        )
    base = STRATEGIES[0]
    print(f"\nStreet by street, against {base.name}:\n", file=out)
    print(
        f"{'':12}{'mean m, change':>24}{'better on':>12}{'corner s, change':>26}{'better on':>12}",
        file=out,
    )
    for strategy in STRATEGIES[1:]:
        metres = [one[strategy.name].mean_m - one[base.name].mean_m for one in per_seed]
        corner = [one[strategy.name].corner_s - one[base.name].corner_s for one in per_seed]
        print(
            f"{strategy.name:12}"
            f"{statistics.fmean(metres):>+8.1f} ({min(metres):+.1f} to {max(metres):+.1f})"
            f"{sum(m < 0 for m in metres):>7} of {len(metres):<2}"
            f"{statistics.fmean(corner):>+10.1f} ({min(corner):+.1f} to {max(corner):+.1f})"
            f"{sum(c < 0 for c in corner):>7} of {len(corner):<2}",
            file=out,
        )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--streets", type=int, default=10, help="how many streets (default: 10)")
    args = parser.parse_args(argv)
    report(range(1, args.streets + 1))


if __name__ == "__main__":
    main()
