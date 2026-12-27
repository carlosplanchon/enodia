"""Placing the scans by a GPS that was logging beside the walk, stretch by stretch.

The notebook says which block a scan was on, and nothing about where on it: that
is shared out, by the clock or by how the networks in view turned over. Both take
the walk to have kept moving, more or less, and a minute stood at a traffic light
puts every scan of the block off by many metres. A GPS knows. So where it has a
position to give, a scan is put at the point of its block nearest to where the
GPS was, and where it has none the scan is shared out as it always was, between
the positions either side of it.

The blocks stay the notebook's. What a map learns by is a stretch between two
crossings, and only the fraction along it comes from the GPS, so an outing placed
this way goes into the same map as one that had none.

The clocks are the ones `--geotag` goes by, with the same doubts: a scan whose
moment they cannot settle is not looked up.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from statistics import median

from enodia.geotag import (
    CLOCK_AHEAD_S,
    CLOCK_BEHIND_S,
    Fix,
    GeotagError,
    Geotagging,
    SharedClock,
    fixes_in,
    position_at,
    when_passed,
)
from enodia.netlog import LogRecord
from enodia.reconcile import GpsPlacing, Position, Waypoint
from enodia.sources import FileRead
from enodia.streets import Line, distance_metres, line_length_m, nearest_point

OFF_BLOCK_M = 25.0  # farther than this from its block, a scan was not on it, or the GPS was lost
POOR_FIX_M = 25.0  # a position gpsd gives a larger error than this says little within a block

SILENT = "the GPS had no position then"
POOR = f"the GPS put its own error over {POOR_FIX_M:.0f} m"
DOUBTFUL = "the clocks leave the moment in doubt"
ELSEWHERE = f"the GPS was over {OFF_BLOCK_M:.0f} m from the block the notebook has them on"
NOWHERE = "their crossings have no coordinates, or are one place"


class GpsTrack:
    """A GPS log to place scans by, for `reconcile` to be given.

    `trust_clock` looks up the scans whose moment the clocks leave in doubt too.
    """

    def __init__(self, path: str | Path, trust_clock: bool = False) -> None:
        written = Path(path).read_bytes()
        self.read_from: FileRead | None = FileRead.of(path, written)
        self.fixes = fixes_in(written)
        if not self.fixes:
            raise GeotagError(
                f"{path}: no position with a fix in it. It is read as gpsd's JSON, one "
                "report per line, as gpspipe -w writes it"
            )
        self.trust_clock = trust_clock

    def place(
        self,
        records: Sequence[LogRecord],
        scans: Sequence[LogRecord],
        positions: Sequence[Position | None],
    ) -> tuple[list[Position | None], GpsPlacing]:
        """The scans where the GPS puts them, and what it could not place, and why."""
        beside = Beside(self.fixes, records, self.trust_clock)
        fractions: list[float | None] = []
        left: Counter[str] = Counter()
        off: list[float] = []
        for scan, position in zip(scans, positions, strict=True):
            fractions.append(None)
            if position is None or scan.time is None:
                continue
            line = _drawn(position)
            if line is None:
                left[NOWHERE] += 1
                continue
            when = beside.moment(scan)
            fix, why = (None, DOUBTFUL) if when is None else beside.position(when)
            if fix is None:
                left[why] += 1
                continue
            fraction, away = _along(line, (fix.lat, fix.lon))
            if away > OFF_BLOCK_M:
                left[ELSEWHERE] += 1
                continue
            fractions[-1] = fraction
            off.append(away)
        placing = GpsPlacing(
            len(off), dict(left.most_common()), median(off) if off else None, beside.said
        )
        return _filled(scans, positions, fractions), placing


class Beside:
    """Where a GPS was as the scans of one walk were taken, by the clocks `--geotag` goes by."""

    def __init__(
        self, fixes: Sequence[Fix], records: Sequence[LogRecord], trust_clock: bool = False
    ) -> None:
        self.fixes = fixes
        self.trust_clock = trust_clock
        self._clock = SharedClock(fixes, records)
        lags = [(one.received - one.time).total_seconds() for one in fixes if one.received]
        self._clocks = Geotagging(lag_s=min(lags) if lags else None)

    def moment(self, scan: LogRecord) -> datetime | None:
        """When a scan was taken, in GNSS time, or None where the clocks leave that in doubt."""
        assert scan.time is not None  # both that ask leave out the scans without one
        moment = Waypoint(scan.time, "", None, None)
        when, doubt = when_passed(self._clock, moment, {scan.time: scan}, self._clocks)
        return None if doubt and not self.trust_clock else when

    def position(self, when: datetime) -> tuple[Fix | None, str]:
        """Where the GPS was then, and no reason; or None, and why it cannot say."""
        fix, _ = position_at(self.fixes, when)
        if fix is None:
            return None, SILENT
        if fix.eph is not None and fix.eph > POOR_FIX_M:
            return None, POOR
        return fix, ""

    @property
    def said(self) -> str:
        """What the scans asked for so far were timed by, and what is known of it."""
        return _said(self._clocks)


def _drawn(position: Position) -> Line | None:
    """The block a scan is on as a line with some length, or None when it is not one."""
    start, end = position.start.coordinates, position.end.coordinates
    if start is None or end is None:
        return None
    line = position.line or (start, end)
    return line if line_length_m(line) > 0 else None


def _along(line: Line, place: tuple[float, float]) -> tuple[float, float]:
    """How far along a block a place is, as a fraction of its length, and how far off it."""
    (index, share), _, away = nearest_point(line, place)
    walked = line_length_m(line[: index + 1]) if index else 0.0
    walked += share * distance_metres(*line[index], *line[index + 1])
    return min(1.0, walked / line_length_m(line)), away


def _filled(
    scans: Sequence[LogRecord],
    positions: Sequence[Position | None],
    fractions: Sequence[float | None],
) -> list[Position | None]:
    """Every scan at its fraction, those without one shared out between the ones that have it.

    A scan the GPS could not place keeps its share of the way, but of the way
    between the scans it did place either side of it, or the crossing where there
    is none. Left at its share of the whole block it could be forty metres behind
    the scan a second before it, after a stop that the GPS saw and the sharing
    out did not. A stretch where the GPS placed nothing is left exactly as it was.
    """
    members: dict[tuple[Waypoint, Waypoint], list[int]] = {}
    for index, position in enumerate(positions):
        if position is not None:
            members.setdefault((position.start, position.end), []).append(index)
    found = list(positions)
    for indexes in members.values():
        if all(fractions[index] is None for index in indexes):
            continue
        # (shared out, by the GPS) at the last place that has both, the start being one.
        since = (0.0, 0.0)
        waiting: list[tuple[int, Position]] = []

        for index in sorted(indexes, key=lambda one: _seconds(scans[one])):
            position, fraction = positions[index], fractions[index]
            assert position is not None  # only those went into `members`
            if fraction is None:
                waiting.append((index, position))
                continue
            upto = (position.fraction, fraction)
            _share(found, waiting, since, upto)
            found[index] = replace(position, fraction=fraction)
            since, waiting = upto, []
        _share(found, waiting, since, (1.0, 1.0))
    return found


def _share(
    found: list[Position | None],
    waiting: Sequence[tuple[int, Position]],
    since: tuple[float, float],
    upto: tuple[float, float],
) -> None:
    """Put the scans waiting between two known places where their share of that way is."""
    span = upto[0] - since[0]
    for index, position in waiting:
        part = (position.fraction - since[0]) / span if span > 0 else 0.0
        part = max(0.0, min(1.0, part))
        found[index] = replace(position, fraction=since[1] + (upto[1] - since[1]) * part)


def _seconds(scan: LogRecord) -> float:
    assert scan.time is not None  # `reconcile` lets no other through
    return scan.time.timestamp()


def _said(clocks: Geotagging) -> str:
    """What the scans were timed by, and what is known of it."""
    lag = clocks.lag_s
    if clocks.shared and not clocks.timed:
        return f"timed by the clock the two logs share, good to {clocks.doubt_s:.1f} s"
    if lag is None:
        return "timed by the laptop's time of day, which could not be checked against GNSS time"
    if lag < -CLOCK_BEHIND_S:
        return f"the laptop's time of day was behind GNSS time by at least {-lag:.1f} s"
    if lag > CLOCK_AHEAD_S:
        return (
            f"no position arrived sooner than {lag:.1f} s after the GPS took it: the laptop's "
            "clock was ahead, or the phone held them back"
        )
    return "timed by the laptop's time of day, which agreed with GNSS time"
