"""A run of `--locate --watch` set against a GPS that went along, as it goes or gone through again.

`--check-map` says how well a map finds the walks it was made of, against where the
map itself has them, and what it has is as good as its notebooks. A GPS that was
logging beside a walk says where somebody was whatever the map thinks. So each place
a run names is set against where the GPS was as the scan was taken: while the run
goes (`LiveCheck`), or afterwards, every scan of its log located again by what
locates them as they happen (`check_run`).

The GPS measures, and that is all it does. No answer has anything of it, or it would
be the GPS set against itself. And a walk that is in the map already is left out of it
first, since each of its scans would find itself there.

A log that `--locate --watch` wrote (`--log`) gives what the run showed. The log of any
other walk gives what it would have shown. Such a log says how the run went about its
answers (`ways_to_json`) and what it said after each scan (`said_of`), so that what is
made of it afterwards can be set against what was made of it then. And it can be gone
through as it was (`AsRecorded`), which is that and not what is made of it now.

Gone through again, a run gives its answers one at a time and as they are asked for
(`Rerun`), so that somebody can be looking at the first of them while the last are still
to be worked out (`enodia.tui`). The report is of those same answers.
"""

from __future__ import annotations

import re
import textwrap
from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cached_property
from math import hypot, inf, sqrt
from statistics import mean, median
from typing import Any

from enodia.fingerprint import (
    AUTO,
    ON_FOOT,
    TRAVELS,
    Calibration,
    Fingerprint,
    InView,
    LiveRun,
    Location,
    MapSummary,
    Pace,
    Place,
    Rarity,
    Step,
    Travel,
    as_of,
    map_state,
    map_summary,
    without_walk,
)
from enodia.geotag import Fix, LiveGps
from enodia.netlog import (
    ANSWER_EVENT,
    FLAG_EVENT,
    SCAN_FAILED_EVENT,
    LogRecord,
    SeenNetwork,
    counted,
    number,
    outing_shown,
    text,
)
from enodia.reconcile import Estimate, LastHeard, estimate_from, merged_scans, signal_weight
from enodia.same import notebook_of, who_say_where
from enodia.streets import Line, distance_metres, east_north, line_length_m, nearest_point
from enodia.track import DOUBTFUL, Beside, GpsTrack

# How near a block of the map the GPS has to be for a scan to count as taken on it, and
# how far from every one of them for it to count as taken off the map. In between it is
# neither: the street behind one that was walked, or a GPS that is itself off.
ON_THE_MAP_M = 15.0
OFF_THE_MAP_M = 50.0
# Which way somebody was going is read off where the GPS was this long before a scan and
# after it, and only at some speed: there is no being behind somebody who is standing.
GOING_S = 1.5
GOING_MS = 0.5
# How far behind the run was changes from one minute to the next by more than it comes to
# in all, so it takes some minutes to say, and it is said with what they leave in doubt.
MINUTES_TO_TELL = 10
# How long a GPS may go without a new position before a run says it is saying nothing. A
# phone sent one a second, and through 86 minutes of it none was three seconds coming.
QUIET_S = 5.0
# How many positions a scan just taken is timed and placed by, five minutes of a phone. All
# of them would be gone through again at every scan, more of them each time.
LATELY = 300
# An answer worked out again is the one that the log of the run has when it is on the same
# stretch, no further from it than this, and matched as well to the hundredth, which is as far
# as either is told to.
SAME_M = 1.0
SAME_ALONG = 0.01  # of a stretch of no known length
SAME_SCORE = 0.01
# Why there is no setting an answer of a log against a GPS, on a map that has changed since.
NOT_ON_IT = "the run had you on a stretch that the map does not have"
UNSAID = "the log has no answer for this scan"


class RunCheckError(ValueError):
    """There is no scan, no map or no GPS left to set the others against."""


def cycles_of(records: Sequence[LogRecord]) -> list[LogRecord]:
    """The cycles of a walk in order: the scan of each, or what says that no card could scan.

    That is a `scan_failed` that names no card. `--locate --watch` logs one, and so does a
    walk of a cycle in which it had no card to ask. Where a walk names the card that failed,
    another may have heard.
    """
    taken = [one for one in records if one.is_scan and one.time is not None]
    # What came before each scan, by the order the log was written in: with times to the
    # second, as an exported log has them, both can be in the same one.
    before: dict[object, list[LogRecord]] = {}
    blocked: list[LogRecord] = []
    for one in records:
        if one.is_scan and one.time is not None:
            if blocked:
                before[_cycle(one)] = blocked
                blocked = []
        elif one.event == SCAN_FAILED_EVENT and one.interface is None:
            blocked.append(one)
    cycles = []
    for scan in merged_scans(taken):
        cycles += [*before.get(_cycle(scan), ()), scan]
    return cycles + blocked


def _cycle(scan: LogRecord) -> object:
    """What puts the scans of two cards in one cycle, as `merged_scans` has it."""
    return scan.time if scan.cycle is None else scan.cycle


# A scan of a run as somebody asks for it: by its number, or by the time of day.
WHICH_SCAN = re.compile(
    r"(?P<number>\d{1,9})|(?P<h>\d{1,2}):(?P<m>\d{2})(?::(?P<s>\d{2}))?", re.ASCII
)


def scan_at(cycles: Sequence[LogRecord], said: str) -> int:
    """Which of the cycles of a walk somebody means, from nought.

    By its number, counted from one, which is how it is counted where a run is gone through on
    the terminal. Or by the time of day, HH:MM or HH:MM:SS, and then it is the last one that
    had been by then, which is the one whose answer there was. The times are told to the
    second there too, so a scan is of the whole of the second that it was in.
    """
    found = WHICH_SCAN.fullmatch(said)
    if found is None:
        raise RunCheckError(f"{said}: a scan is told by its number or by the time, HH:MM[:SS]")
    if found["number"] is not None:
        if 1 <= int(found["number"]) <= len(cycles):
            return int(found["number"]) - 1
        raise RunCheckError(f"{said}: the walk has scans 1 to {len(cycles)}")
    times = [
        (one.time.replace(microsecond=0), at)
        for at, one in enumerate(cycles)
        if one.time is not None
    ]
    first, last = times[0][0], times[-1][0]
    try:
        asked = first.replace(
            hour=int(found["h"]), minute=int(found["m"]), second=int(found["s"] or 0)
        )
    except ValueError as exc:  # 25:00
        raise RunCheckError(f"{said}: that is no time of the day") from exc
    if asked < first:
        asked += timedelta(days=1)  # a walk that went on past midnight
    if asked > last:
        raise RunCheckError(f"{said}: the walk went from {first:%H:%M:%S} to {last:%H:%M:%S}")
    return max(at for when, at in times if when <= asked)


def go_through(run: LiveRun, cycles: Sequence[LogRecord]) -> Iterator[Step | None]:
    """What a run makes of each cycle, as it is asked for, and None of one with no scan.

    By the times in the log, where the run went by when each answer was worked out, a few
    hundredths of a second later. Each scan is filled in from the ones before it, as the run
    filled it in. A cycle no card could scan in starts the run again, as it did.
    """
    last_heard = LastHeard()
    now = 0.0

    def looks() -> Iterator[InView]:
        nonlocal now
        for one in cycles:
            if one.is_scan:
                assert one.time is not None  # `cycles_of` takes no other
                now = one.time.timestamp()
                look = last_heard.fill(one)
                yield InView(look.networks, look.swept)

    steps = run.follow(looks(), lambda: now)
    for one in cycles:
        if one.is_scan:
            yield next(steps)
        else:
            run.blocked()
            yield None


def replay(run: LiveRun, records: Sequence[LogRecord]) -> list[tuple[LogRecord, Location | None]]:
    """Every scan of a walk, and where the run says you are after it, or None for nowhere."""
    cycles = cycles_of(records)
    return [
        (scan, step.shown)
        for scan, step in zip(cycles, go_through(run, cycles), strict=True)
        if step is not None
    ]


@dataclass(frozen=True)
class Compared:
    """One scan of a run, set against where the GPS was as it was taken."""

    shown: Location | None  # where the run said you were after it
    when: datetime  # by GNSS time
    where: tuple[float, float]  # that the GPS was then
    beyond_m: float  # from there to the nearest block of the map
    eph: float | None = None  # what the GPS put its own error at
    off_m: float | None = None  # from the GPS to where the run said, if that has coordinates
    on_block: bool = False  # whether the GPS was on the block the run named
    going_ms: float | None = None  # how fast it was going, when it was going anywhere
    behind_m: float | None = None  # and how far back along that way the run had you

    @property
    def on_map(self) -> bool:
        return self.beyond_m <= ON_THE_MAP_M

    @property
    def off_map(self) -> bool:
        return self.beyond_m > OFF_THE_MAP_M

    @property
    def wrong(self) -> str | None:
        """What is wrong with the answer, by where the GPS was, or None.

        The ways the report has of counting one. Between the map and off it there is no
        saying which it should have been, and an answer without coordinates is on no block
        there is to look for the GPS on.
        """
        if self.shown is None:
            return "no place given" if self.on_map else None
        if self.off_map:
            return "off the map"
        missed = self.on_map and self.off_m is not None and not self.on_block
        return "wrong block" if missed else None


@dataclass(frozen=True)
class Trailing:
    """How far behind somebody a run had them, on average, and how well that is known."""

    behind_m: float  # less than nought when it had them ahead of where they were
    doubt_m: float
    going_ms: float

    def describe(self) -> str:
        way = "behind" if self.behind_m >= 0 else "ahead of"
        metres, seconds = abs(self.behind_m), abs(self.behind_m) / self.going_ms
        return (
            f"It ran {metres:.0f} m {way} you, give or take {self.doubt_m:.0f}: "
            f"{seconds:.0f} s at the {self.going_ms * 3.6:.0f} km/h you were going."
        )


@dataclass(frozen=True)
class RunCheck:
    """A whole run set against a GPS."""

    first: datetime
    last: datetime
    scans: int
    compared: Sequence[Compared]
    left: Mapping[str, int]  # the scans there is no saying where they were taken, by why
    timed: str  # what they were timed by
    summary: MapSummary
    itself: Sequence[str] = ()  # what the map had this walk as, before it was left out
    unplaced: int = 0  # stretches of the map with no coordinates
    # How many scans it took somebody to be going each way for, where it was to work that out.
    went: Mapping[str, int] = field(default_factory=dict)
    # Whether it is of what its log says that the run said (`AsRecorded`), and then the outings
    # of the map that were walked since, which are left out as well, whether the map is another
    # file by now, and how many scans the log has no answer for.
    recorded: bool = False
    since: Sequence[str] = ()
    changed: bool = False
    unsaid: int = 0

    @property
    def trailing(self) -> Trailing | None:
        """How far behind the run was while on the map, or None from too few minutes to say.

        The answers of one minute are off together, by the block they are on, so a
        thousand scans are not a thousand measurements. What is in doubt is worked
        out from how far each minute as a whole was from the average.
        """
        minutes: dict[int, list[float]] = {}
        speeds = []
        for one in self.compared:
            if one.on_map and one.behind_m is not None and one.going_ms is not None:
                minutes.setdefault(int(one.when.timestamp() // 60), []).append(one.behind_m)
                speeds.append(one.going_ms)
        if len(minutes) < MINUTES_TO_TELL:
            return None
        behind = mean(off for minute in minutes.values() for off in minute)
        apart = [sum(off - behind for off in minute) for minute in minutes.values()]
        doubt = 2 * sqrt(sum(one * one for one in apart)) / len(speeds)
        return Trailing(behind, doubt, mean(speeds))


def tenth(fraction: float) -> int:
    """Which tenth of a block something is in, by how far along it that is. Its end is an
    eleventh."""
    return int(fraction * 10)


def _drawn(on_it: Iterable[Fingerprint]) -> Line | None:
    """A block as the map has it: its two ends, and the middle of each tenth in between.

    From where its fingerprints were taken, which follow the street where the map was
    made with `--streets`. A straight line fitted to them would cut the corner of a
    block that bends, and put somebody walking down it off the map.

    Each notebook has the street from the first of its own to the last, straight on from
    one tenth to the next that it has some in, and it is drawn in the middle of them, as
    the line that answers are put on is (`enodia.fingerprint.stretch_lines`). By all of
    the fingerprints alike, a street that two notebooks have ten metres apart was drawn
    from three to five metres from its answers. And with a notebook counted only in the
    tenths where it has some, it went to and fro wherever a slow card has none.
    """
    known = sorted(
        (one.place.fraction, where, notebook_of(one))
        for one in on_it
        if (where := one.place.coordinates)
    )
    if not known:
        return None
    notebooks: dict[str, dict[int, list[tuple[float, float]]]] = {}
    for fraction, where, notebook in known:
        notebooks.setdefault(notebook, {}).setdefault(tenth(fraction), []).append(where)
    streets = [{at: _middle(some) for at, some in own.items()} for own in notebooks.values()]
    middles = [
        _middle([_had(own, at) for own in streets if min(own) <= at <= max(own)])
        for at in sorted({at for own in streets for at in own})
    ]
    return known[0][1], *middles, known[-1][1]


def _had(street: Mapping[int, tuple[float, float]], at: int) -> tuple[float, float]:
    """Where a notebook has a tenth of a block, or between which two of the others that it has."""
    before, after = max(one for one in street if one <= at), min(one for one in street if one >= at)
    share = (at - before) / max(after - before, 1)
    (lat, lon), (next_lat, next_lon) = street[before], street[after]
    return lat + share * (next_lat - lat), lon + share * (next_lon - lon)


def _middle(places: Sequence[tuple[float, float]]) -> tuple[float, float]:
    return mean(lat for lat, _ in places), mean(lon for _, lon in places)


class Blocks:
    """The blocks of a map as lines, to set where a run had somebody against where a GPS did."""

    def __init__(self, fingerprints: Sequence[Fingerprint]) -> None:
        if not fingerprints:
            raise RunCheckError("there is nothing in the map")
        places: dict[tuple[str, str], list[Fingerprint]] = {}
        for one in fingerprints:
            places.setdefault(one.place.key, []).append(one)
        drawn_by = {key: who_say_where(on_it) for key, on_it in places.items()}
        drawn = {key: _drawn(on_it) for key, on_it in drawn_by.items()}
        # Each with its length, which says without measuring that a place is nowhere near it.
        self.lines = {
            key: (line, line_length_m(line)) for key, line in drawn.items() if line is not None
        }
        if not self.lines:
            raise RunCheckError("the map has no coordinates to set against a GPS")
        # The two ends of each as they were written, which the keys are not (`Place.key`).
        self.names = {key: places[key][0].place.stretch for key in self.lines}
        # The tenths that the points of each are the middles of, but for its two ends.
        self.tenths = {
            key: sorted(
                {tenth(one.place.fraction) for one in drawn_by[key] if one.place.coordinates}
            )
            for key in self.lines
        }
        self.unplaced = len(drawn) - len(self.lines)
        self.summary = map_summary(fingerprints)
        self._fingerprints = fingerprints

    @cached_property
    def heard_best(self) -> dict[str, Estimate]:
        """Where each network of the map is heard best, by its key, as a report has it.

        That is on the streets that were walked or between them, and not where the access point
        is: whoever goes down a street hears the ones on both sides of it from the middle.
        """
        heard: dict[str, list[tuple[float, float, float]]] = {}
        for one in self._fingerprints:
            if one.place.coordinates is None:
                continue
            for key, level in one.signals.items():
                if level is not None:
                    seen = (*one.place.coordinates, signal_weight(level))
                    heard.setdefault(key, []).append(seen)
        found = {key: estimate_from(points) for key, points in heard.items()}
        return {key: estimate for key, estimate in found.items() if estimate is not None}

    def beyond(self, here: tuple[float, float]) -> float:
        """How far a place is from the nearest of them, in metres."""
        nearest = inf
        for line, length in self.lines.values():
            # No point of a block is nearer than its first one less the whole of its length.
            if distance_metres(*here, *line[0]) - length < nearest:
                nearest = min(nearest, nearest_point(line, here)[2])
        return nearest

    def compare(self, beside: Beside, scan: LogRecord, shown: Location | None) -> Compared | str:
        """One scan set against the GPS, or why it cannot be."""
        when = beside.moment(scan)
        if when is None:
            return DOUBTFUL
        fix, why = beside.position(when)
        if fix is None:
            return why
        here = fix.lat, fix.lon
        beyond = self.beyond(here)
        there = None if shown is None else shown.place.coordinates
        if shown is None or there is None:
            return Compared(shown, when, here, beyond, fix.eph)
        drawn = self.lines.get(shown.place.key)
        if drawn is None:
            return NOT_ON_IT
        going = behind = None
        before, _ = beside.position(when - timedelta(seconds=GOING_S))
        after, _ = beside.position(when + timedelta(seconds=GOING_S))
        if before is not None and after is not None:
            east, north = east_north((before.lat, before.lon), (after.lat, after.lon))
            speed = hypot(east, north) / (2 * GOING_S)
            if speed >= GOING_MS:
                to_east, to_north = east_north(there, here)
                going = speed
                behind = (to_east * east + to_north * north) / hypot(east, north)
        return Compared(
            shown,
            when,
            here,
            beyond,
            fix.eph,
            distance_metres(*here, *there),
            nearest_point(drawn[0], here)[2] <= ON_THE_MAP_M,
            going,
            behind,
        )

    def check(
        self,
        said: Sequence[tuple[LogRecord, Location | None]],
        beside: Beside,
        itself: Sequence[str] = (),
        went: Mapping[str, int] | None = None,
    ) -> RunCheck:
        """Every scan of a run set against the GPS, each with where the run said it was.

        `went` is how it took somebody to be going, if it had to work that out (`LiveRun.went`).
        """
        found = [self.compare(beside, scan, shown) for scan, shown in said]
        compared = [one for one in found if isinstance(one, Compared)]
        left = dict(Counter(one for one in found if isinstance(one, str)).most_common())
        if not compared:
            reasons = "; ".join(f"{many}, {why}" for why, many in left.items())
            raise RunCheckError(
                f"none of the {counted(len(found), 'scan')} can be set against the GPS: {reasons}"
            )
        first, last = said[0][0].time, said[-1][0].time
        assert first is not None and last is not None  # only scans with a time are taken
        return RunCheck(
            first,
            last,
            len(said),
            compared,
            left,
            beside.said,
            self.summary,
            itself,
            self.unplaced,
            went or {},
        )


@dataclass(frozen=True)
class Moment:
    """One cycle of a run: its scan, what the run made of it, and where a GPS was.

    Everything there is to show of it, taken down as the run comes to it. The run goes by
    its last scans, and cannot be asked afterwards what it knew some scans ago.
    """

    scan: LogRecord  # without its networks, which `look` has as they were compared
    found: Location | None = None  # what it matched, kept to the pace
    shown: Location | None = None  # where the run says somebody is after it
    heard: int = 0  # the networks there were to go by
    known: int = 0  # how many of them the map has
    covered: int | None = None  # the channels they are from, or None where nothing says
    average: float = 0.0  # how well the scans of the last seconds match
    speed_ms: float | None = None  # how fast the pace has somebody going, once it knows
    why: str | None = None  # an answer is held, or there is none (`map_state`)
    compared: Compared | str | None = None  # with the GPS, or why not, or None without one
    look: InView | None = None  # what was set against the map, to ask what else is like it
    travel: Travel = ON_FOOT  # how somebody was taken to be going
    # Of a run gone through as its log has it (`AsRecorded`): what came of working the answer out
    # again, where that is not the answer that the log has, and whether it has none.
    again: str | None = None
    unsaid: bool = False

    @property
    def blocked(self) -> bool:
        """Whether no card could scan."""
        return not self.scan.is_scan

    @property
    def wrong(self) -> str | None:
        """What is wrong with the answer, by the GPS, where there is a scan to have answered."""
        against = self.compared
        return against.wrong if isinstance(against, Compared) and not self.blocked else None


def moment_of(
    run: LiveRun, cycle: LogRecord, step: Step | None, compared: Compared | str | None = None
) -> Moment:
    """A cycle as there is to show it, taken down before the run goes on to the next one.

    `step` is what the run made of it, and None of one that no card could scan in. By this one
    piece of code whether the run is from a log or going on, so that what is seen of it as it
    happens is what is seen of its log afterwards.
    """
    scan = replace(cycle, networks=[])
    if step is None:
        return Moment(scan, compared=compared, travel=run.travel)
    keys = {network.key for network in run.look if network.identified}
    pace = run.pace.walking if run.pace is not None and run.pace.carried else None
    return Moment(
        scan,
        step.found,
        step.shown,
        len(keys),
        len(keys & run.mapped),
        None if run.look.swept is None else len(run.look.swept),
        run.standing.average,
        None if pace is None else abs(pace.speed),
        map_state(run.standing),
        compared,
        run.look,
        run.travel,
    )


@dataclass(frozen=True)
class Ways:
    """How a run goes about its answers, which are the options of `--locate --watch` for that.

    `travel` is how somebody went, or None for the run to work it out, and the answers are
    kept to its pace unless `paced` is false, which takes each scan as it comes
    (`--no-walking-pace`). The rest are the run's own ways of matching.
    """

    travel: Travel | None = ON_FOOT
    paced: bool = True
    sequence: str = "tie"
    by_signal: bool = False
    by_rarity: bool = True
    along: str = "levels"

    def run(self, fingerprints: Sequence[Fingerprint]) -> LiveRun:
        """A run against a map that goes about its answers so, and has heard nothing yet."""
        first = self.travel or ON_FOOT  # as a run that works it out starts
        pace = None
        if self.paced:
            pace = Pace.of(fingerprints, first.max_speed_ms, first.acceleration_ms2)
        return LiveRun(
            fingerprints,
            pace,
            self.sequence,
            self.by_signal,
            self.by_rarity,
            self.along,
            self.travel,
        )


# The ways of a run as a log says them, each by the option of the command it is, in that
# option's own words. What each word stands for in `Ways`:
MATCH = {"networks": False, "signal": True}  # by_signal
WEIGH = {"rarity": True, "alike": False}  # by_rarity
ALONG = ("levels", "matches")
SEQUENCE = ("tie", "path")
WAYS = ("travel", "max_speed", "walking_pace", "along", "match", "weigh", "sequence")


def travel_name(travel: Travel) -> str | None:
    """Which of the travels there are one is, whatever the most its speed is taken for."""
    return next((name for name, one in TRAVELS.items() if one.said == travel.said), None)


def ways_to_json(ways: Ways) -> dict[str, Any]:
    """How a run goes about its answers as its log says it, on the first of its scans.

    By the options of `--locate --watch` and in their words, so that the command can be
    read off it: `travel`, `walking_pace`, `along`, `match`, `weigh` and `sequence`, and
    `max_speed`, in metres a second, where the most the speed is taken for is not the one
    `travel` has, and None where it is. The inverse of `ways_from_json`.

    Only the words: what each of them does is in the version of Enodia the same scan
    names (`capture`). A travel that is none of the three there are is written by what it
    calls itself, which no log can be read back to.
    """
    travel, most = ways.travel, None
    if travel is None:
        named = AUTO
    else:
        named = travel_name(travel)
        if named is None:
            named = travel.said
        elif travel.max_speed_ms != TRAVELS[named].max_speed_ms:
            most = travel.max_speed_ms
    return {
        "travel": named,
        "max_speed": most,
        "walking_pace": ways.paced,
        "along": ways.along,
        "match": "signal" if ways.by_signal else "networks",
        "weigh": "rarity" if ways.by_rarity else "alike",
        "sequence": ways.sequence,
    }


def ways_from_json(fields: Any) -> Ways | None:
    """The ways a log says a run went about its answers (`LogRecord.ways`), or None where
    it says none, or some that this cannot make a run of.

    Every one of them has to be there and be one this knows, and there may be no other
    but the map they were for. Ways that are half read are other ways, and a run made of
    them would be taken for the one the log is of: so would one made without a way that a
    later Enodia has and this does not know.
    """
    if not isinstance(fields, dict) or set(fields) - {"map"} != set(WAYS):
        return None
    named, most = fields.get("travel"), fields.get("max_speed")
    if named == AUTO:
        travel = None
    elif isinstance(named, str) and named in TRAVELS:
        travel = TRAVELS[named]
    else:
        return None
    if most is not None:
        speed = number(most)
        # As the command has it: a speed is more than nought, and there is none to
        # take for the most where the run works out how somebody goes.
        if speed is None or speed <= 0 or travel is None:
            return None
        travel = replace(travel, max_speed_ms=speed)
    paced, along, sequence = (fields.get(key) for key in ("walking_pace", "along", "sequence"))
    match, weigh = fields.get("match"), fields.get("weigh")
    known = (
        isinstance(paced, bool)
        and along in ALONG
        and sequence in SEQUENCE
        and isinstance(match, str)
        and match in MATCH
        and isinstance(weigh, str)
        and weigh in WEIGH
    )
    if not known:
        return None
    return Ways(travel, paced, sequence, MATCH[match], WEIGH[weigh], along)


def as_options(ways: Ways) -> str:
    """The ways of a run that are not the usual ones, as the options of the command for
    them, or nothing where they are all the usual."""
    said, usual = ways_to_json(ways), ways_to_json(Ways())
    words = []
    for key, value in said.items():
        if value == usual[key]:
            continue
        if key == "walking_pace":
            words.append("--no-walking-pace")
        elif key == "max_speed":
            words.append(f"--max-speed {value:g}")
        else:
            words.append(f"--{key} {value}")
    return " ".join(words)


def in_words(ways: Ways) -> str:
    """How a run went about its answers, to go in a sentence."""
    options = as_options(ways)
    return f"with {options}" if options else "as by default"


def _answer(location: Location | None) -> dict[str, Any] | None:
    """An answer as a log says it: the place as a map file has one, and how sure it is."""
    if location is None:
        return None
    place = location.place
    lat, lon = place.coordinates or (None, None)
    return {
        "from": place.name_from,
        "to": place.name_to,
        "fraction": round(place.fraction, 4),
        "lat": None if lat is None else round(lat, 6),
        "lon": None if lon is None else round(lon, 6),
        "length_m": None if place.length_m is None else round(place.length_m, 1),
        "score": round(location.score, 4),
        "within_m": None if location.within_m is None else round(location.within_m, 1),
        "uncertain": location.uncertain,
    }


def said_of(run: LiveRun, step: Step) -> dict[str, Any]:
    """What a run said after a scan, as its log keeps it, taken down before the run goes on
    to the next one.

    `found` is what the scan matched and `shown` where the run had somebody after it, each
    None or an answer: the place as a map file has one (`from`, `to`, `fraction`, `lat`,
    `lon`, `length_m`), the `score` it matched by, how far off it may be (`within_m`) and
    whether another stretch matched as well (`uncertain`). They are one answer while the
    run goes by its scans. `shown` alone is the answer before, held over a scan that
    matched nothing, and `found` alone a match that was not enough to go by.

    Beside them is what the run works out for itself and goes by from then on, where it
    is left to: `going`, how it took somebody to be going, of a run nobody told
    (`--travel auto`), and `card_offset_db`, what it corrected the levels of the scan by,
    or None while it corrects nothing, of one that matches by the signal.

    What a panel says beside an answer, how many walks agreed and how many networks the
    map knew, is not kept: it comes of going through the scans again in the same ways.
    """
    said: dict[str, Any] = {"found": _answer(step.found), "shown": _answer(step.shown)}
    if run.speedometer is not None:
        said["going"] = travel_name(run.travel)
    if run.calibration is not None:
        offset = run.calibration.offset
        said["card_offset_db"] = None if offset is None else round(offset, 1)
    return said


@dataclass(frozen=True)
class Said:
    """What the log of a run says that it said after a scan, read back (`said_of`)."""

    found: Location | None
    shown: Location | None
    going: Travel | None = None  # how it took somebody to be going, of one nobody had told


def said_from_json(fields: Any) -> Said | None:
    """What a run said after a scan, by its log (`LogRecord.said`), or None where that cannot
    be read.

    The inverse of `said_of`, as far as that goes: a log does not say how many walks agreed
    on an answer nor what else it could have been, only that it was in doubt. An answer that
    is there and cannot be read is no answer of "not on the map", so with either of the two
    like that there is nothing said at all.
    """
    if not isinstance(fields, dict) or not {"found", "shown"} <= set(fields):
        return None
    found, shown = _location_from_json(fields["found"]), _location_from_json(fields["shown"])
    if (found is None) != (fields["found"] is None) or (shown is None) != (fields["shown"] is None):
        return None
    going = fields.get("going")
    return Said(found, shown, TRAVELS.get(going) if isinstance(going, str) else None)


def _location_from_json(fields: Any) -> Location | None:
    """An answer as a log has it (`_answer`), or None for what is none that can be read."""
    if not isinstance(fields, dict) or not isinstance(fields.get("uncertain"), bool):
        return None
    start, end = text(fields.get("from")), text(fields.get("to"))
    fraction, score = number(fields.get("fraction"), 0.0, 1.0), number(fields.get("score"), 0.0)
    if start is None or end is None or fraction is None or score is None:
        return None
    lat, lon = number(fields.get("lat"), -90.0, 90.0), number(fields.get("lon"), -180.0, 180.0)
    if lat is None or lon is None:
        lat = lon = None  # half a coordinate is no coordinate
    return Location(
        Place(start, end, fraction, lat, lon, number(fields.get("length_m"), 0.0)),
        score,
        matches=0,
        spread=0.0,
        within_m=number(fields.get("within_m"), 0.0),
        doubted=fields["uncertain"],
    )


# How far back the scans go that a run is handed which takes over from another (`Followed`),
# in seconds. A run keeps little of what it has heard: three scans to settle a tie by
# (`follow`), the pace of its last answers (`Pace`), how well those of fifteen seconds matched
# (`OnTheMap`) and, where nobody told it how somebody goes, how fast the answers of three
# minutes moved (`Speedometer`). So one that is handed the scans of the last four minutes is
# where one that had gone about them so from the first scan would be by now
# (`samples/dolores_gps/check_handed.py`).
HANDED_S = 240.0


class _Known(Calibration):
    """What a run knew of the card at a scan, for the run that takes over from it to go by
    while it is handed that scan: it is read as it was read then, and teaches nothing again."""

    def __init__(self) -> None:
        super().__init__()
        self.at: float | None = None  # what the scan that is handed was corrected by

    @property
    def offset(self) -> float | None:
        return self.at

    def learn(
        self,
        fingerprints: Sequence[Fingerprint],
        networks: Iterable[SeenNetwork],
        by_rarity: bool | Rarity = True,
    ) -> None:
        """Nothing, since the run before learned it of these already."""


class Followed:
    """A run that goes on, which can be had go about its answers otherwise between two scans.

    A run is not told other ways. What it keeps of its last scans is what its own made of
    them: which stretches each could be, the pace of the answers, how well they matched. So
    another run takes over (`go_by`), which is first handed what this one was in its last
    `seconds`: each scan as it was handed in, with the time its answer was given at, and each
    cycle no card could scan in. From there it answers as a run that had gone about it so
    all along does (`HANDED_S`). Nothing that was said is said again. The answers that were
    given stand, and the next scan is the first that the other ways have a say in.

    Two things are of the whole run, and no scans of four minutes give them back, so they are
    kept: what a run that matches by the signal has learned of the card (`Calibration`), which
    is the same card whatever else is changed, and how many of the scans somebody was taken to
    be going each way (`LiveRun.went`). Each scan is handed over with what was known of the
    card at it, and is read by that, as a run that had gone so all along read it.

    `clock` is asked for the time once each answer is worked out, as `LiveRun.follow` asks it.
    """

    def __init__(
        self,
        ways: Ways,
        fingerprints: Sequence[Fingerprint],
        clock: Callable[[], float],
        seconds: float = HANDED_S,
    ) -> None:
        self.fingerprints, self.clock, self.seconds = fingerprints, clock, seconds
        # What it was handed lately, and when: a scan, or None of a cycle that had none, and
        # what a run that matches by the signal corrected its levels by.
        self._lately: deque[tuple[float, InView | None, float | None]] = deque()
        self._scan = InView([])
        self._when: float | None = None  # of a scan that is handed again
        self._start(ways)

    def _start(self, ways: Ways) -> None:
        """Have a run that goes about it so, and has heard nothing yet."""
        self.ways, self.run = ways, ways.run(self.fingerprints)
        self._steps = self.run.follow(self._scans(), self._now)

    def _scans(self) -> Iterator[InView]:
        while True:
            yield self._scan

    def _now(self) -> float:
        """When an answer is given: now, or when it was, of a scan that is handed again."""
        if self._when is None:
            self._when = self.clock()
        return self._when

    def answer(self, scan: InView) -> Step:
        """What the run makes of a scan, handed in as it comes."""
        self._scan, self._when = scan, None
        step = next(self._steps)
        learned = self.run.calibration
        self._keep(self._now(), scan, None if learned is None else learned.offset)
        return step

    def blocked(self) -> None:
        """No card could scan in a cycle (`LiveRun.blocked`)."""
        self.run.blocked()
        self._keep(self.clock(), None)

    def _keep(self, when: float, scan: InView | None, offset: float | None = None) -> None:
        self._lately.append((when, scan, offset))
        while when - self._lately[0][0] > self.seconds:
            self._lately.popleft()

    def go_by(self, ways: Ways) -> None:
        """Have it go about its answers otherwise from the next scan on."""
        before = self.run
        self._start(ways)
        learned, run, then = before.calibration, self.run, _Known()
        kept = learned is not None and run.calibration is not None
        if kept:
            run.calibration = then
        for when, scan, offset in self._lately:
            if scan is None:
                run.blocked()
            else:
                self._scan, self._when, then.at = scan, when, offset
                next(self._steps)
        if kept:
            run.calibration = learned
        run.went = before.went


@dataclass(frozen=True)
class AsRecorded:
    """To go through a run as its log says that it went, in the place of the `Ways` to go
    through it in (`Rerun`).

    The answers are the ones that the log has (`said_from_json`), to the last digit and
    whatever has become since of the map and of the rules. Working them out again does not
    give them: a run goes by the moment it answers at, and with the very map and ways that it
    had, some of the answers of a half hour come out on another block, or as none.

    What an answer rested on is not in the log: how many walks agreed, what else it could have
    been, how well the last seconds matched. That is worked out again as the run did it. In
    the ways that the log says it had at each scan, by another run that takes over where those
    change (`Followed`), and each answer at the time that the log has it given at, which is
    after its scan by as long as it took. Where it does not come to the answer that the log
    has, it is not what that one rested on, and it is not told as if it were (`Moment.again`).
    """


def _the_same(said: Location | None, again: Location | None) -> bool:
    """Whether an answer worked out again is the one that the log has, and so whether what it
    rests on is what that one did."""
    if said is None or again is None:
        return said is again
    here, there = said.place, again.place
    along = abs(here.fraction - there.fraction)
    if here.length_m:
        near = along * here.length_m <= SAME_M
    else:
        near = along <= SAME_ALONG
    alike = abs(said.score - again.score) <= SAME_SCORE
    return here.key == there.key and near and alike and said.uncertain == again.uncertain


def _with_what_it_rested_on(said: Location | None, again: Location | None) -> Location | None:
    """An answer of a log, with what the same one worked out again says that it rests on."""
    if said is None or again is None:
        return said
    return replace(again, place=said.place, score=said.score, within_m=said.within_m)


def _told_apart(moment: Moment) -> str:
    """What a run made of a scan, with all of what may make it another answer (`_the_same`)."""
    answer = moment.shown or moment.found
    if answer is None:
        return "not on the map"
    said = f"{answer.describe()}, with a match of {answer.score:.0%}"
    if answer.uncertain:
        said += ", uncertain"
    if moment.shown is None:
        return f"{said}, not enough to go by"
    return said if moment.found is not None else f"{said}, held"


def _as_said(moment: Moment, said: Said | None) -> Moment:
    """A cycle of a run that was worked out again, with the answer that its log has instead."""
    if moment.blocked:
        return moment
    if said is None:
        return replace(moment, found=None, shown=None, speed_ms=None, why=None, unsaid=True)
    going = said.going or moment.travel
    if _the_same(said.found, moment.found) and _the_same(said.shown, moment.shown):
        found = _with_what_it_rested_on(said.found, moment.found)
        shown = _with_what_it_rested_on(said.shown, moment.shown)
        return replace(moment, found=found, shown=shown, travel=going)
    return replace(
        moment,
        found=said.found,
        shown=said.shown,
        speed_ms=None,
        why=None,
        travel=going,
        again=_told_apart(moment),
    )


class Rerun:
    """A walk gone through again as `--locate --watch` goes through its scans, one at a time.

    On the map as if that walk had never been added to it, since each of its scans would
    find itself there, and set against a GPS where there is a `track` of one. The answers
    are worked out as they are asked for: those of half an hour are twenty seconds of work,
    and whoever is going through them starts with the first. It is gone through once, by
    `moments` or by `check`, since a run goes by what it has heard and does not unlearn it.
    `again` is the same walk to be gone through another time, in the same `Ways` or in others.

    With `as_recorded` it is gone through as its log says that it went (`AsRecorded`), and the
    map is taken as it was then, as far as it says (`as_of`): without what has been walked
    since either, which the run did not have. On a street that nobody had been down by then
    it had nothing to answer with, and it would be in the wrong for that. `sealed` is which
    map this is, by the SHA-256 of its file, to say whether it is still the one that the run
    was on (`changed`).
    """

    def __init__(
        self,
        fingerprints: Sequence[Fingerprint],
        records: Sequence[LogRecord],
        track: GpsTrack | None = None,
        *,
        travel: Travel | None = ON_FOOT,
        paced: bool = True,
        sequence: str = "tie",
        by_signal: bool = False,
        by_rarity: bool = True,
        along: str = "levels",
        as_recorded: bool = False,
        sealed: str | None = None,
    ) -> None:
        rest, self.itself = without_walk(fingerprints, records)
        if self.itself and not rest:
            raise RunCheckError(
                "the map holds nothing but this walk, and each scan would find itself. It takes "
                "another outing to see how well it is placed"
            )
        self._records, self._track = records, track
        self.since: tuple[str, ...] = ()  # the outings of the map from after it, left out as well
        self._take_map(rest)
        self.cycles = cycles_of(records)
        if not any(one.is_scan for one in self.cycles):
            raise RunCheckError("no timestamped scans found in the log")
        self._read_what_it_said(sealed)
        ways = Ways(travel, paced, sequence, by_signal, by_rarity, along)
        self._start(AsRecorded() if as_recorded else ways)
        asked = {one.cycle for one in records if one.event == FLAG_EVENT} - {None}
        # Which of the cycles somebody flagged as the run went on, to come back to.
        self.flagged = frozenset(at for at, one in enumerate(self.cycles) if one.cycle in asked)

    def _take_map(self, rest: Sequence[Fingerprint]) -> None:
        """Take the map that the walk is gone through on."""
        # A map that places nothing still names the blocks. It has only nothing to draw,
        # and nothing to set against a GPS.
        self._rest = rest
        self._placed = any(one.place.coordinates is not None for one in rest)
        needed = self._placed or self._track is not None or not rest
        self.blocks = Blocks(rest) if needed else None

    def _take_map_as_it_was(self) -> None:
        """Take the map as it was when the run began, as far as it says (`as_of`)."""
        began = next((one.time for one in self.cycles if one.time is not None), None)
        assert began is not None  # there is a scan, and only the ones with a time are taken
        rest, since = as_of(self._rest, began)
        if since and not rest:
            raise RunCheckError(
                "all that the map has was walked after this run, so it is not the one that the "
                "run was on"
            )
        if since:
            self.since = since
            self._take_map(rest)

    def _read_what_it_said(self, sealed: str | None) -> None:
        """Take down what the log has of the run itself: what it said after each cycle and when
        that was, and how it went about its answers, from each cycle that says so on."""
        answers = {
            one.cycle: one
            for one in self._records
            if one.event == ANSWER_EVENT and one.cycle is not None
        }
        given = [answers.get(one.cycle) if one.is_scan else None for one in self.cycles]
        self.said = [None if one is None else said_from_json(one.said) for one in given]
        self._given = [None if one is None else one.time for one in given]
        self.changes: list[tuple[int, Ways]] = []
        self._unknown: int | None = None  # the first that says it in words this does not know
        for at, one in enumerate(self.cycles):
            if one.ways is None:
                continue
            ways = ways_from_json(one.ways)
            if ways is None:
                self._unknown = at
                break
            self.changes.append((at, ways))
        # Whether the map is another file by now than the one that the run was on, as its log
        # has it, or None where nobody says.
        self.changed: bool | None = None
        named = next((one.ways.get("map") for one in self.cycles if one.ways is not None), None)
        was = named.get("sha256") if isinstance(named, dict) else None
        if sealed is not None and isinstance(was, str):
            self.changed = was != sealed

    @property
    def unrecorded(self) -> str | None:
        """Why the run cannot be gone through as its log has it, or None where it can be."""
        if self._unknown is not None:
            return (
                f"scan {self._unknown + 1} of the log says that the run went about its answers "
                "in ways that this version of Enodia does not know"
            )
        first = next(at for at, one in enumerate(self.cycles) if one.is_scan)
        if not any(self.said) or not self.changes or self.changes[0][0] != first:
            return (
                "the log does not have what a run said and how it went about it from its first "
                "scan on, which --locate --watch --log writes in it, from Enodia 0.16.0 on"
            )
        return None

    def went_by(self, at: int) -> tuple[int, Ways]:
        """From which cycle on the run went about its answers as it did at one of them, by its
        log, and how that was. There has to be nothing against going through it so."""
        said = [one for one in self.changes[1:] if one[0] <= at]
        # The first is of the first scan, and before that there may be cycles that had none.
        return said[-1] if said else (0, self.changes[0][1])

    @property
    def otherwise(self) -> str | None:
        """How the run itself went about its answers, by its log, where that is not how it is
        gone through here."""
        if self.unrecorded is not None or isinstance(self.ways, AsRecorded):
            return None
        if all(ways == self.ways for _, ways in self.changes):
            return None
        (_, first), *rest = self.changes
        return ", ".join(
            [in_words(first), *(f"from scan {at + 1} on {in_words(ways)}" for at, ways in rest)]
        )

    def run_of(self, at: int) -> LiveRun:
        """The run that worked out the answer after one of the cycles: another from each at
        which the log says that it went about them otherwise."""
        return next(run for first, run in reversed(self._runs) if first <= at)

    def _start(self, ways: Ways | AsRecorded) -> None:
        """Have a run that has heard nothing yet, and a GPS that has been asked nothing."""
        first = ways
        if isinstance(first, AsRecorded):
            if self.unrecorded is not None:
                raise RunCheckError(self.unrecorded)
            self._take_map_as_it_was()
            _, first = self.went_by(0)
        if first.travel is None and not self._placed:
            raise RunCheckError("the map has no coordinates to tell how fast you went by")
        self.ways, self._now = ways, 0.0
        # What has another run take over where the log says that one did.
        self._followed = Followed(first, self._rest, lambda: self._now)
        self.run = self._followed.run
        self._runs = [(0, self.run)]
        track = self._track
        self.beside = None
        if track is not None:
            self.beside = Beside(track.fixes, self._records, track.trust_clock)

    def again(self, ways: Ways | AsRecorded) -> Rerun:
        """The same walk on the same map, from its first scan, with a run that goes about it so."""
        other = copy(self)
        other._start(ways)
        return other

    def _as_it_went(self) -> Iterator[Step | None]:
        """What comes of each cycle when it is worked out again as the run did it, by its log:
        in the ways it had by then, and each answer at the time it was given at."""
        last_heard, changes = LastHeard(), dict(self.changes[1:])
        for at, one in enumerate(self.cycles):
            if at in changes:
                self._followed.go_by(changes[at])
                self.run = self._followed.run
                self._runs.append((at, self.run))
            when = self._given[at] or one.time
            self._now = self._now if when is None else when.timestamp()
            if one.is_scan:
                look = last_heard.fill(one)
                yield self._followed.answer(InView(look.networks, look.swept))
            else:
                self._followed.blocked()
                yield None

    def moments(self) -> Iterator[Moment]:
        """Each cycle of the walk in turn, worked out as it is asked for."""
        as_recorded = isinstance(self.ways, AsRecorded)
        steps = self._as_it_went() if as_recorded else go_through(self.run, self.cycles)
        for one, step, said in zip(self.cycles, steps, self.said, strict=True):
            moment = moment_of(self.run, one, step)
            if as_recorded:
                moment = _as_said(moment, said)
            if self.beside is not None and self.blocks is not None and one.time is not None:
                compared = self.blocks.compare(self.beside, one, moment.shown)
                moment = replace(moment, compared=UNSAID if moment.unsaid else compared)
            yield moment

    def check(self) -> RunCheck:
        """Every scan of it set against the GPS, which there has to be."""
        assert self.beside is not None and self.blocks is not None  # as there is with a track
        if isinstance(self.ways, AsRecorded):
            # The answers are there to be read, and nothing here asks what they rested on.
            scans = [each for each in zip(self.cycles, self.said, strict=True) if each[0].is_scan]
            told = [(scan, said) for scan, said in scans if said is not None]
            went = Counter(said.going.said for _, said in told if said.going is not None)
            shown = [(scan, said.shown) for scan, said in told]
            return replace(
                self.blocks.check(shown, self.beside, self.itself, went),
                recorded=True,
                since=self.since,
                changed=bool(self.changed),
                unsaid=len(scans) - len(told),
            )
        steps = zip(self.cycles, go_through(self.run, self.cycles), strict=True)
        said = [(scan, step.shown) for scan, step in steps if step is not None]
        return self.blocks.check(said, self.beside, self.itself, self.run.went)


def check_run(
    fingerprints: Sequence[Fingerprint],
    records: Sequence[LogRecord],
    track: GpsTrack,
    *,
    travel: Travel | None = ON_FOOT,
    paced: bool = True,
    sequence: str = "tie",
    by_signal: bool = False,
    by_rarity: bool = True,
    along: str = "levels",
    as_recorded: bool = False,
) -> RunCheck:
    """Locate every scan of a walk as a live run does (`Rerun`), and set each against the GPS.
    Or, `as_recorded`, what its log says that the run said of each (`AsRecorded`)."""
    return Rerun(
        fingerprints,
        records,
        track,
        travel=travel,
        paced=paced,
        sequence=sequence,
        by_signal=by_signal,
        by_rarity=by_rarity,
        along=along,
        as_recorded=as_recorded,
    ).check()


class LiveCheck:
    """A run set against a GPS while it goes: what its page says of it, and the report after it.

    An answer is set against where the GPS was as its scan was taken, and that is known
    once a position from after the scan has arrived, which takes a second or two and the
    answer does not wait for. The last one there is comes from about a second before, and
    against that the run would be charged with the ground covered since.

    Nothing here goes back to the run. It is told what the run said, and not asked.
    """

    def __init__(
        self,
        blocks: Blocks,
        gps: LiveGps,
        now: float,
        trust_clock: bool = False,
    ) -> None:
        self.blocks = blocks
        self.gps = gps
        self.trust_clock = trust_clock
        # Every cycle, without its networks, which are no longer needed and are most of it, and
        # how each came out, as far as the last one a position has arrived from after.
        self.said: list[tuple[LogRecord, Location | None]] = []
        self.compared: list[Compared | str] = []
        self.scans = 0  # how many of the cycles there was a scan in
        # The last scan that came out, and how.
        self.last: tuple[LogRecord, Compared | str] | None = None
        self.off_m: list[float] = []  # how far off each answer given on the map was
        self.quiet_s = 0.0  # since a new position arrived
        self._arrived = now

    def add(self, cycle: LogRecord, shown: Location | None, now: float) -> None:
        """Take in a cycle of the run, and where it said somebody was after it.

        One that no card could scan in says nothing, and is no part of the report. It is taken
        in for where the GPS was meanwhile.
        """
        self.said.append((replace(cycle, networks=[]), shown))
        self.scans += cycle.is_scan
        self.look(now)

    def look(self, now: float) -> None:
        """Read what the GPS has said since, and set against it the cycles that waited for it."""
        if self.gps.read():
            self._arrived = now
        self.quiet_s = now - self._arrived
        fixes = self.gps.fixes[-LATELY:]
        if not fixes or len(self.compared) == len(self.said):
            return
        beside = Beside(fixes, (), self.trust_clock)
        for cycle, shown in self.said[len(self.compared) :]:
            when = beside.moment(cycle)
            if when is not None and when > fixes[-1].time:
                break
            one = self.blocks.compare(beside, cycle, shown)
            self.compared.append(one)
            if cycle.is_scan:
                self.last = cycle, one
            if isinstance(one, Compared) and one.on_map and one.off_m is not None:
                self.off_m.append(one.off_m)

    @property
    def here(self) -> Fix | None:
        """The last position the GPS had, or None when it has been too long since."""
        return self.gps.fixes[-1] if self.gps.fixes and self.quiet_s <= QUIET_S else None

    def report(self, went: Mapping[str, int] | None = None) -> str:
        """The whole run set against the GPS, as `--locate LOG --gps` would set its log.

        Without the last scan or two while the GPS is going, whose position has yet to
        arrive: it would be said to have had none. `went` is for `Blocks.check`.
        """
        scans = [one for one in self.said if one[0].is_scan]
        ready = [one for one in self.said[: len(self.compared)] if one[0].is_scan]
        said = scans if self.here is None else ready or scans
        beside = Beside(self.gps.fixes, [scan for scan, _ in said], self.trust_clock)
        try:
            return format_run_check(self.blocks.check(said, beside, went=went))
        except RunCheckError as exc:
            why = str(exc)
            return f"{why[0].upper()}{why[1:]}."


# What a report says of the scans taken on the map, near it or off it, a row to each.
ROWS = (
    "scans",
    "given a place",
    "on the right block",
    "mean error",
    "median error",
    "nine in ten within",
)


def column(zone: Sequence[Compared], on_map: bool = False) -> list[str]:
    """One column of the report: the scans taken on the map, near it, or off it, by `ROWS`.

    Only on the map is there a right block to have named.
    """
    placed = [one for one in zone if one.shown is not None]
    off = sorted(one.off_m for one in placed if one.off_m is not None)
    right = sum(one.on_block for one in placed)
    rows = [str(len(zone)), f"{len(placed)} ({len(placed) / len(zone):.0%})" if zone else "-"]
    if not off:
        return [*rows, "-", "-", "-", "-"]
    return [
        *rows,
        f"{right} ({right / len(off):.0%})" if on_map else "-",
        f"{mean(off):.0f} m",
        f"{median(off):.0f} m",
        f"{off[int(0.9 * len(off))]:.0f} m",
    ]


def _as_it_was(check: RunCheck) -> str | None:
    """What was done to the map to have it as it was for a run that is taken by its log, and
    that it is another by now where nothing was."""
    left = []
    if check.itself:
        left.append(f"this walk, which it has as {' and '.join(map(outing_shown, check.itself))}")
    if check.since:
        walked = f"{counted(len(check.since), 'outing')} walked since"
        left.append(f"{walked}, {' and '.join(map(outing_shown, check.since))}")
    if left:
        return f"Left out of the map, as the run did not have it: {'; and '.join(left)}."
    if check.changed:
        return "The map has changed since. The run was on another, by the SHA-256 in its log."
    return None


def format_run_check(check: RunCheck) -> str:
    """Human-readable verdict on where a run said you were, against where the GPS was."""
    on = [one for one in check.compared if one.on_map]
    off = [one for one in check.compared if one.off_map]
    near = [one for one in check.compared if not one.on_map and not one.off_map]
    how = "located as --locate --watch locates it"
    if check.recorded:
        how = "with what the run said of it as it went, by its log"
    ran = (
        f"{counted(check.scans, 'scan')} from {check.first.strftime('%H:%M:%S')} to "
        f"{check.last.strftime('%H:%M:%S')} on {check.first.strftime('%Y-%m-%d')}, each {how}, "
        "and set against where the GPS was as it was taken:"
    )
    lines = [check.summary.describe()]
    if check.recorded:
        kept = _as_it_was(check)
        lines += [] if kept is None else [textwrap.fill(kept, 90, break_on_hyphens=False)]
    elif check.itself:
        kept = (
            f"This walk is in the map too, as {' and '.join(map(outing_shown, check.itself))}, "
            "and was left out of it: each scan would have found itself."
        )
        lines.append(textwrap.fill(kept, 90, break_on_hyphens=False))
    lines += ["", textwrap.fill(ran, 90), ""]
    lines.append(f"  {'':<20}{'on the map':>14}{'near it':>14}{'off it':>14}")
    lines += [
        f"  {label:<20}{one:>14}{two:>14}{three:>14}"
        for label, one, two, three in zip(
            ROWS, column(on, on_map=True), column(near), column(off), strict=True
        )
    ]
    meant = (
        f"On the map is within {ON_THE_MAP_M:g} m of a block it has, by the GPS, and off it is "
        f"over {OFF_THE_MAP_M:g} m from every one, where the right answer is no place at all. "
        f"The right block is one the GPS was within {ON_THE_MAP_M:g} m of. An error is the "
        "straight line from where the GPS was to where the run had you."
    )
    filled = textwrap.fill(meant, 90, initial_indent="  ", subsequent_indent="  ")
    lines += ["", filled, ""]
    told = []
    trailing = check.trailing
    if trailing is not None:
        told.append(trailing.describe())
    else:
        told.append(
            f"How far behind you it ran takes {MINUTES_TO_TELL} minutes of going somewhere on "
            "the map to tell."
        )
    held = [
        one.off_m <= one.shown.within_m
        for one in on
        if one.shown and one.shown.within_m is not None and one.off_m is not None
    ]
    if held:
        told.append(
            f"The band that the live map shades around an answer held {sum(held)} of the "
            f"{len(held)} given on the map. It promises two in three."
        )
    if check.went:
        scans = sum(check.went.values())
        first, *rest = [
            f"{way.said} for {check.went[way.said] / scans:.0%}"
            for way in TRAVELS.values()
            if way.said in check.went
        ]
        shares = ", ".join([f"{first} of the scans", *rest])
        told.append(f"By how fast the answers moved, you went {shares}.")
    own = [one.eph for one in check.compared if one.eph is not None]
    if own:
        told.append(
            f"The GPS put its own error at {median(own):.0f} m in the middle, and that is in "
            "every distance here."
        )
    told.append(f"{check.timed[0].upper()}{check.timed[1:]}.")
    gone = check.left.get(NOT_ON_IT, 0)
    if gone:
        told.append(
            f"Left out of it all: {counted(gone, 'scan')} that the run had on a stretch that the "
            "map does not have, so it is not the map that the run was on."
        )
    if check.unsaid:
        told.append(f"The log has no answer for {counted(check.unsaid, 'scan')} more.")
    without = sum(1 for one in check.compared if one.shown is not None and one.off_m is None)
    if without:
        told.append(f"Left out of the errors: {counted(without, 'answer')} without coordinates.")
    if check.unplaced:
        told.append(
            f"The map has no coordinates for {check.unplaced} of its {check.summary.stretches} "
            "stretches, and somebody on one of them counts as off it."
        )
    lines += [textwrap.fill(one, 90, initial_indent="  ", subsequent_indent="  ") for one in told]
    left = {why: many for why, many in check.left.items() if why != NOT_ON_IT}
    if left:
        lines.append(
            f"  {counted(sum(left.values()), 'scan')} not in the table, with no saying "
            "where the GPS was:"
        )
        lines += [f"    {many}: {why}" for why, many in left.items()]
    return "\n".join(lines)
