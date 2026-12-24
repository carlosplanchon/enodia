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
other walk gives what it would have shown.
"""

from __future__ import annotations

import textwrap
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from math import cos, hypot, inf, radians, sqrt
from statistics import mean, median

from enodia.fingerprint import (
    Fingerprint,
    InView,
    LiveRun,
    Location,
    MapSummary,
    Pace,
    Place,
    band_m,
    map_summary,
    without_walk,
)
from enodia.geocode import MAX_WALKING_SPEED_MS
from enodia.geotag import Fix, LiveGps
from enodia.netlog import SCAN_FAILED_EVENT, LogRecord, counted
from enodia.reconcile import filled_in, merged_scans
from enodia.streets import (
    EARTH_RADIUS_M,
    Line,
    distance_metres,
    line_length_m,
    nearest_point,
)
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


class RunCheckError(ValueError):
    """There is no scan, no map or no GPS left to set the others against."""


def replay(run: LiveRun, records: Sequence[LogRecord]) -> list[tuple[LogRecord, Location | None]]:
    """Every scan of a walk, and where the run says you are after it, or None for nowhere.

    By the times in the log, where the run went by when each answer was worked out,
    a few hundredths of a second later. A cycle no card could scan in starts the run
    again, as it did: only `--locate --watch` logs one that names no card, since a walk
    writes down each card that failed, and another may have heard.
    """
    scans = filled_in(
        merged_scans([one for one in records if one.is_scan and one.time is not None])
    )
    # The scans that came next after one of those, by the order the log was written in: with
    # times to the second, as an exported log has them, both can be in the same one.
    restarted = set()
    blocked = False
    for one in records:
        if one.is_scan:
            if blocked:
                restarted.add((one.cycle, one.time))
            blocked = False
        elif one.event == SCAN_FAILED_EVENT and one.interface is None:
            blocked = True
    now = 0.0

    def looks() -> Iterator[InView]:
        nonlocal now
        for scan in scans:
            assert scan.time is not None  # only those were taken
            if (scan.cycle, scan.time) in restarted:
                run.blocked()
            now = scan.time.timestamp()
            yield InView(scan.networks, scan.swept)

    steps = run.follow(looks(), lambda: now)
    return [(scan, step.shown) for scan, step in zip(scans, steps, strict=True)]


@dataclass(frozen=True)
class Compared:
    """One scan of a run, set against where the GPS was as it was taken."""

    shown: Location | None  # where the run said you were after it
    when: datetime  # by GNSS time
    beyond_m: float  # from the GPS to the nearest block of the map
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
    banded: bool = True  # whether the band was measured for this way of matching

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


def _drawn(places: Sequence[Place]) -> Line | None:
    """A block as the map has it: its two ends, and the middle of each tenth in between.

    From where its fingerprints were taken, which follow the street where the map was
    made with `--streets`. A straight line fitted to them would cut the corner of a
    block that bends, and put somebody walking down it off the map.
    """
    known = sorted((one.fraction, where) for one in places if (where := one.coordinates))
    if not known:
        return None
    tenths: dict[int, list[tuple[float, float]]] = {}
    for fraction, where in known:
        tenths.setdefault(int(fraction * 10), []).append(where)
    middles = [
        (mean(lat for lat, _ in tenth), mean(lon for _, lon in tenth))
        for _, tenth in sorted(tenths.items())
    ]
    return known[0][1], *middles, known[-1][1]


def _apart(here: tuple[float, float], there: tuple[float, float]) -> tuple[float, float]:
    """How far east of `here` `there` is, and how far north, in metres."""
    east = EARTH_RADIUS_M * radians(there[1] - here[1]) * cos(radians(here[0]))
    return east, EARTH_RADIUS_M * radians(there[0] - here[0])


class Blocks:
    """The blocks of a map as lines, to set where a run had somebody against where a GPS did."""

    def __init__(self, fingerprints: Sequence[Fingerprint]) -> None:
        if not fingerprints:
            raise RunCheckError("there is nothing in the map")
        places: dict[tuple[str, str], list[Place]] = {}
        for one in fingerprints:
            places.setdefault(one.place.key, []).append(one.place)
        drawn = {key: _drawn(on_it) for key, on_it in places.items()}
        # Each with its length, which says without measuring that a place is nowhere near it.
        self.lines = {
            key: (line, line_length_m(line)) for key, line in drawn.items() if line is not None
        }
        if not self.lines:
            raise RunCheckError("the map has no coordinates to set against a GPS")
        self.unplaced = len(drawn) - len(self.lines)
        self.summary = map_summary(fingerprints)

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
            return Compared(shown, when, beyond, fix.eph)
        going = behind = None
        before, _ = beside.position(when - timedelta(seconds=GOING_S))
        after, _ = beside.position(when + timedelta(seconds=GOING_S))
        if before is not None and after is not None:
            east, north = _apart((before.lat, before.lon), (after.lat, after.lon))
            speed = hypot(east, north) / (2 * GOING_S)
            if speed >= GOING_MS:
                to_east, to_north = _apart(there, here)
                going = speed
                behind = (to_east * east + to_north * north) / hypot(east, north)
        line, _ = self.lines[shown.place.key]
        return Compared(
            shown,
            when,
            beyond,
            fix.eph,
            distance_metres(*here, *there),
            nearest_point(line, here)[2] <= ON_THE_MAP_M,
            going,
            behind,
        )

    def check(
        self,
        said: Sequence[tuple[LogRecord, Location | None]],
        beside: Beside,
        itself: Sequence[str] = (),
        banded: bool = True,
    ) -> RunCheck:
        """Every scan of a run set against the GPS, each with where the run said it was."""
        if not said:
            raise RunCheckError("no timestamped scans found in the log")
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
            banded,
        )


def check_run(
    fingerprints: Sequence[Fingerprint],
    records: Sequence[LogRecord],
    track: GpsTrack,
    *,
    max_speed_ms: float | None = MAX_WALKING_SPEED_MS,
    sequence: str = "tie",
    by_signal: bool = False,
    by_rarity: bool = True,
    along: str = "levels",
) -> RunCheck:
    """Locate every scan of a walk as a live run does, and set each against the GPS.

    `max_speed_ms` is the most the run takes the speed for, and None takes each scan as
    it comes (`--no-walking-pace`). The rest are the run's own ways of matching.
    """
    rest, itself = without_walk(fingerprints, records)
    if itself and not rest:
        raise RunCheckError(
            "the map holds nothing but this walk, and each scan would find itself. It takes "
            "another outing to see how well it is placed"
        )
    blocks = Blocks(rest)
    pace = None if max_speed_ms is None else Pace.of(rest, max_speed_ms)
    said = replay(LiveRun(rest, pace, sequence, by_signal, by_rarity, along), records)
    beside = Beside(track.fixes, records, track.trust_clock)
    return blocks.check(said, beside, itself, banded=by_rarity and not by_signal)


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
        banded: bool = True,
    ) -> None:
        self.blocks = blocks
        self.gps = gps
        self.trust_clock = trust_clock
        self.banded = banded
        # Every scan, without its networks, which are no longer needed and are most of it.
        self.said: list[tuple[LogRecord, Location | None]] = []
        # The last one a position has arrived from after, and how it came out.
        self.last: tuple[LogRecord, Compared | str] | None = None
        self.off_m: list[float] = []  # how far off each answer given on the map was
        self.quiet_s = 0.0  # since a new position arrived
        self._arrived = now
        self._next = 0  # the first scan that waits for one

    def add(self, scan: LogRecord, shown: Location | None, now: float) -> None:
        """Take in a scan of the run, and where it said somebody was after it."""
        self.said.append((replace(scan, networks=[]), shown))
        self.look(now)

    def look(self, now: float) -> None:
        """Read what the GPS has said since, and set against it the scans that waited for it."""
        if self.gps.read():
            self._arrived = now
        self.quiet_s = now - self._arrived
        fixes = self.gps.fixes[-LATELY:]
        if not fixes or self._next == len(self.said):
            return
        beside = Beside(fixes, (), self.trust_clock)
        for scan, shown in self.said[self._next :]:
            when = beside.moment(scan)
            if when is not None and when > fixes[-1].time:
                break
            self._next += 1
            one = self.blocks.compare(beside, scan, shown)
            self.last = scan, one
            if isinstance(one, Compared) and one.on_map and one.off_m is not None:
                self.off_m.append(one.off_m)

    @property
    def here(self) -> Fix | None:
        """The last position the GPS had, or None when it has been too long since."""
        return self.gps.fixes[-1] if self.gps.fixes and self.quiet_s <= QUIET_S else None

    def report(self) -> str:
        """The whole run set against the GPS, as `--locate LOG --gps` would set its log.

        Without the last scan or two while the GPS is going, whose position has yet to
        arrive: it would be said to have had none.
        """
        said = self.said if self.here is None else self.said[: self._next] or self.said
        beside = Beside(self.gps.fixes, [scan for scan, _ in said], self.trust_clock)
        try:
            return format_run_check(self.blocks.check(said, beside, banded=self.banded))
        except RunCheckError as exc:
            why = str(exc)
            return f"{why[0].upper()}{why[1:]}."


def _column(zone: Sequence[Compared], on_map: bool = False) -> list[str]:
    """One column of the report: the scans taken on the map, near it, or off it.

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


def format_run_check(check: RunCheck) -> str:
    """Human-readable verdict on where a run said you were, against where the GPS was."""
    on = [one for one in check.compared if one.on_map]
    off = [one for one in check.compared if one.off_map]
    near = [one for one in check.compared if not one.on_map and not one.off_map]
    labels = [
        "scans",
        "given a place",
        "on the right block",
        "mean error",
        "median error",
        "nine in ten within",
    ]
    ran = (
        f"{counted(check.scans, 'scan')} from {check.first.strftime('%H:%M:%S')} to "
        f"{check.last.strftime('%H:%M:%S')} on {check.first.strftime('%Y-%m-%d')}, each located "
        "as --locate --watch locates it, and set against where the GPS was as it was taken:"
    )
    lines = [check.summary.describe()]
    if check.itself:
        kept = (
            f"This walk is in the map too, as {' and '.join(check.itself)}, and was left out of "
            "it: each scan would have found itself."
        )
        lines.append(textwrap.fill(kept, 90, break_on_hyphens=False))
    lines += ["", textwrap.fill(ran, 90), ""]
    lines.append(f"  {'':<20}{'on the map':>14}{'near it':>14}{'off it':>14}")
    lines += [
        f"  {label:<20}{one:>14}{two:>14}{three:>14}"
        for label, one, two, three in zip(
            labels, _column(on, on_map=True), _column(near), _column(off), strict=True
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
    measured = [(one.off_m, one.shown.score) for one in on if one.shown and one.off_m is not None]
    if check.banded and measured:
        held = sum(metres <= band_m(score) for metres, score in measured)
        told.append(
            f"The band that the live map shades around an answer held {held} of the "
            f"{len(measured)} given on the map. It promises two in three."
        )
    own = [one.eph for one in check.compared if one.eph is not None]
    if own:
        told.append(
            f"The GPS put its own error at {median(own):.0f} m in the middle, and that is in "
            "every distance here."
        )
    told.append(f"{check.timed[0].upper()}{check.timed[1:]}.")
    without = sum(1 for one in check.compared if one.shown is not None and one.off_m is None)
    if without:
        told.append(f"Left out of the errors: {counted(without, 'answer')} without coordinates.")
    if check.unplaced:
        told.append(
            f"The map has no coordinates for {check.unplaced} of its {check.summary.stretches} "
            "stretches, and somebody on one of them counts as off it."
        )
    lines += [textwrap.fill(one, 90, initial_indent="  ", subsequent_indent="  ") for one in told]
    if check.left:
        lines.append(
            f"  {counted(sum(check.left.values()), 'scan')} not in the table, with no saying "
            "where the GPS was:"
        )
        lines += [f"    {many}: {why}" for why, many in check.left.items()]
    return "\n".join(lines)
