"""Putting the notebook on the map from a GPS: every crossing where the GPS was as it was passed.

Enodia carries no GPS on purpose. The question is whether a map of radios can
place you by itself, and a receiver in the loop would answer it for the radio.
A GPS logging on its own beside the walk is another matter: it says where the
walk really went, and the place for that is the notebook, as coordinates beside
the crossings, which is what every check is measured against. This reads such a
log afterwards, offline, and writes a second notebook carrying them, the way
`--geocode` writes one from OpenStreetMap.

The log is gpsd's JSON, one report per line, as `gpspipe -w` or `asterpipe up
--log` writes it, and only the TPV reports with a fix are read. The crossings
are timed exactly as `--reconcile` times them: from the notebook and the walk's
button marks, on the walk's day, in its time zone. So each one is looked up at
the moment the reconciliation will put it, and the walk's log is not optional:
without it a bare `17:45:03` is on no day and in no time zone.

What is matched is the laptop's clock, which timed the crossings, against GNSS
time, which timed the positions. Where both logs also say when things happened
in seconds since the laptop started, as Enodia's and `asterpipe`'s do, that is
the clock used: nothing sets it, so NTP moving the time of day moves no
crossing. It is lined up with GNSS time by the positions that arrived soonest,
since a position can arrive late and never early. Otherwise it is the time of
day, which is only as good as whoever set it, and the arrivals are enough to
catch one that was off. Crossings the clocks cannot place are not written.

It refuses rather than guesses, as the lookup does. A crossing is one pass of a
place, and a place is where all its passes put it: the median of them, written
on every line that names it. Passes that disagree by more than `SAME_PLACE_M`
are not averaged into a place that is none of them. One of them names another
place or carries another time, and nothing is written for that place until the
notebook says which. A time written to the minute is not looked up at all,
since anywhere in that minute is most of a block away.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import islice
from os import SEEK_END
from pathlib import Path
from statistics import median
from typing import Any

from enodia.geocode import Crossing, Skipped, left_alone, notebook_with_coordinates, read_crossings
from enodia.netlog import (
    MARK_EVENT,
    LogRecord,
    counted,
    lines_of,
    number,
    parse_timestamp,
    read_log,
    records_for_outing,
    said_in,
    text,
)
from enodia.reconcile import (
    NOTEBOOK_LINE,
    NotebookError,
    Waypoint,
    button_marks,
    confusable_crossings,
    corner_streets,
    folded,
    merged_scans,
    read_notebook,
    strip_comment,
)
from enodia.streets import distance_metres
from enodia.system import kind_of, made_whole

GPS_GAP_S = 3.0  # the most seconds between the two positions a crossing is placed between
SAME_PLACE_M = 40.0  # passes of one place farther apart than this are not one place
CLOCK_BEHIND_S = 1.0  # a position arriving this long before the GPS took it: a slow clock
CLOCK_AHEAD_S = 2.0  # none arriving sooner than this after it: a fast clock, or a slow phone
CLOCK_DOUBT_S = 2.0  # the most the arrivals around a crossing may disagree about its moment
CLOCK_MOVED_S = 1.0  # the time of day moving this much against the shared clock was set, not slow
ARRIVALS_S = 150.0  # how far either side of a crossing the arrivals have to agree
DRIFT = 100e-6  # how fast the laptop's clock may gain or lose on GNSS time: 0.36 s an hour


class GeotagError(ValueError):
    """The GPS log gave nothing to place the crossings with, or the result had nowhere to go."""


# --- Reading the GPS ---------------------------------------------------------


@dataclass(frozen=True)
class Fix:
    """One position the GPS took: when by GNSS time, where, and when it reached the laptop."""

    time: datetime
    lat: float
    lon: float
    eph: float | None = None  # the horizontal error gpsd estimates for it, in metres
    received: datetime | None = None  # by the laptop's clock, where the log says (asterpipe)
    boottime: float | None = None  # the same arrival, in seconds since the laptop started
    boot_id: str | None = None  # and which start that was


def _timestamp(value: Any) -> datetime | None:
    return parse_timestamp(value) if isinstance(value, str) else None


def _fix_from(fields: dict[str, Any]) -> Fix | None:
    """The position in one of gpsd's reports, or None for a report that holds none."""
    if fields.get("class") != "TPV":
        return None
    # Mode 2 is a fix in two dimensions and 3 in three. Below that there is no
    # position to give, and a report of one is gpsd saying it is still looking.
    mode = number(fields.get("mode"))
    when = _timestamp(fields.get("time"))
    lat = number(fields.get("lat"), -90.0, 90.0)
    lon = number(fields.get("lon"), -180.0, 180.0)
    if mode is None or mode < 2 or when is None or lat is None or lon is None:
        return None
    return Fix(
        when,
        lat,
        lon,
        number(fields.get("eph"), 0.0),
        _timestamp(fields.get("received")),
        number(fields.get("received_boottime"), 0.0),
        text(fields.get("boot_id")),
    )


def _fix_in(line: str | bytes) -> Fix | None:
    """The position in one line of a gpsd log, or None for a line with none in it.

    A line that is not JSON was never finished, as in Enodia's own log, and costs
    only itself.
    """
    try:
        fields = said_in(line)
    except ValueError:
        return None
    return _fix_from(fields) if isinstance(fields, dict) else None


def _one_epoch(earlier: Fix, fix: Fix) -> Fix:
    """Two reports of one GNSS time as one position: the later, arrived when the earlier did."""
    if earlier.received is not None:
        if fix.received is None or earlier.received < fix.received:
            fix = replace(fix, received=earlier.received)
    if earlier.boottime is not None:
        if fix.boottime is None or earlier.boottime < fix.boottime:
            fix = replace(fix, boottime=earlier.boottime, boot_id=earlier.boot_id)
    return fix


def read_gps(path: str | Path) -> list[Fix]:
    """Every position in a gpsd log, one per GNSS time, in the order the GPS took them.

    gpsd reports an epoch once for each sentence that completes it, ten times
    over from some phones, and every one of them is the same place. One is kept:
    the last, which gpsd wrote having heard the whole epoch, with the arrival of
    the first, which is when the epoch reached the laptop. A log of several
    sessions is one track, since nothing in a position depends on the session it
    came in, and sorting puts back in order whatever a phone sent late.
    """
    return fixes_in(Path(path).read_bytes())


def fixes_in(written: bytes) -> list[Fix]:
    """`read_gps` of what a gpsd log says, for whoever has read it already."""
    found: dict[datetime, Fix] = {}
    for line in lines_of(written.decode("utf-8", errors="replace")):
        fix = _fix_in(line)
        if fix is not None:
            earlier = found.get(fix.time)
            found[fix.time] = fix if earlier is None else _one_epoch(earlier, fix)
    return sorted(found.values(), key=lambda one: one.time)


class LiveGps:
    """The log of a GPS that is still being written, read as it grows.

    From where it ends when this is made. What is in it already is of before the
    run, and an hour and a half of a phone takes three seconds and a half to read.

    Nothing that becomes of it is worth stopping a run for, so once there was one
    to read, a log that is gone or will not open only has nothing new to say.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        with self.path.open("rb") as log:
            self._at = log.seek(0, SEEK_END)
        # An empty one is what asterpipe has just made, before the phone sends anything.
        if self._at and kind_of(self.path) != "gps":
            raise GeotagError(
                f"{path}: not the log of a GPS. It is read as gpsd's JSON, one report per "
                "line, as asterpipe up --log or gpspipe -w writes it"
            )
        self.fixes: list[Fix] = []  # in the order the GPS took them, one for each GNSS time
        self._cut = b""  # the start of a line that was still being written

    def read(self) -> bool:
        """Read what was written since the last time, and say whether a new position was."""
        try:
            with self.path.open("rb") as log:
                if log.seek(0, SEEK_END) < self._at:  # begun again, under the same name
                    self._at, self._cut = 0, b""
                log.seek(self._at)
                written = log.read()
                self._at = log.tell()
        except OSError:
            return False
        *lines, self._cut = (self._cut + written).split(b"\n")
        before = len(self.fixes)
        for fix in filter(None, map(_fix_in, lines)):
            index = bisect_left(self.fixes, fix.time, key=lambda one: one.time)
            if index < len(self.fixes) and self.fixes[index].time == fix.time:
                self.fixes[index] = _one_epoch(self.fixes[index], fix)
            else:
                self.fixes.insert(index, fix)
        return len(self.fixes) > before


GPS_LOOKS = 500  # how many places of a GPS log say how much of a walk it was on for
LINES_A_LOOK = 5  # for a position, among the lines of satellites and clocks between two
PAST_THE_END = datetime.max.replace(tzinfo=UTC)


def gps_during(path: str | Path, began: datetime, ended: datetime) -> list[Fix]:
    """Some of the positions a GPS log has between two moments, without reading all of it.

    For telling which walk it was logging beside, by the laptop's clock where the
    log says when each line reached it: a walk's own times are by that one, right
    or wrong. asterpipe goes on adding to a file for as long as it is given its
    name, and an hour and a half of a phone is twenty megabytes, three seconds and
    a half to read. The lines are in the order they were written, so where the
    walk begins and ends is found by halving, and `GPS_LOOKS` places spread between
    the two say the rest. A log put together out of that order is not searched
    any other way, and comes back without the walk.
    """
    with Path(path).open("rb") as log:
        size = log.seek(0, SEEK_END)

        def rows(at: int) -> Iterator[dict[str, Any]]:
            """The reports in the lines that begin at a byte of the log or after it."""
            # From the byte before, or a line that begins just here would be
            # taken for the rest of another.
            log.seek(max(0, at - 1))
            if at:
                log.readline()
            while row := log.readline():
                try:
                    fields = said_in(row)
                except ValueError:
                    continue
                if isinstance(fields, dict):
                    yield fields

        def moment(at: int) -> datetime:
            for fields in rows(at):
                when = _timestamp(fields.get("received")) or _timestamp(fields.get("time"))
                if when is not None:
                    return when
            return PAST_THE_END

        at = bisect_left(range(size), began, key=moment)
        last = bisect_right(range(size), ended, lo=at, key=moment)
        apart = (last - at) // GPS_LOOKS
        found = []
        while at < last:
            fix = next(filter(None, map(_fix_from, islice(rows(at), LINES_A_LOOK))), None)
            if fix is not None and began <= (fix.received or fix.time) <= ended:
                found.append(fix)
            at = max(log.tell(), at + apart)
    return found


def _clock(moment: datetime, near: datetime) -> str:
    """A moment on the walk's clock: its time of day, and its date too when that is another day."""
    local = moment.astimezone(near.tzinfo)
    return local.strftime("%H:%M:%S" if local.date() == near.date() else "%Y-%m-%d %H:%M:%S")


def position_at(
    fixes: Sequence[Fix], when: datetime, gap_s: float = GPS_GAP_S
) -> tuple[Fix | None, str]:
    """Where the GPS was at `when`, and no reason; or None, and why it cannot say.

    Between the two positions either side of it, in proportion to the time, so
    that a crossing a quarter of the way from one position to the next is a
    quarter of the way between them. Only when those two are at most `gap_s`
    apart: across a longer gap the walk may have turned the very corner being
    looked up, and the straight line between the two ends cuts it.
    """
    if not fixes:
        return None, "the GPS log has no position in it"
    index = bisect_left(fixes, when, key=lambda one: one.time)
    if index < len(fixes) and fixes[index].time == when:
        return fixes[index], ""
    if index == 0:
        return None, f"the GPS log only begins at {_clock(fixes[0].time, when)}"
    if index == len(fixes):
        return None, f"the GPS log ends at {_clock(fixes[-1].time, when)}"
    before, after = fixes[index - 1], fixes[index]
    span = (after.time - before.time).total_seconds()
    if span > gap_s:
        return None, (
            f"the GPS has no position between {_clock(before.time, when)} "
            f"and {_clock(after.time, when)}"
        )
    share = (when - before.time).total_seconds() / span
    errors = [one for one in (before.eph, after.eph) if one is not None]
    between = Fix(
        when,
        before.lat + share * (after.lat - before.lat),
        before.lon + share * (after.lon - before.lon),
        max(errors) if errors else None,
    )
    return between, ""


# --- Timing the crossings ----------------------------------------------------


def moment_of(time: datetime) -> datetime:
    """The moment a time written to the second stands for: the middle of that second.

    Enodia writes its times to the second, cut and not rounded, so a press at
    17:45:03.9 is 17:45:03 in the log. Looked up at the start of its second,
    every crossing would be half a second early, which on foot is most of a
    metre, and always in the direction of the walk.
    """
    return time + timedelta(seconds=0.5) if time.microsecond == 0 else time


def _telling(arrivals: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """The arrivals that can be the soonest for some moment, out of all of them in order.

    One that came later than another allows for, the drift between the two
    included, is later than it for every moment there is. That is nearly all of
    them, and a walk asks about thousands of moments.
    """
    kept = list(arrivals)
    for _ in range(2):  # against those before it, and then against those after
        best: tuple[float, float] | None = None
        passed = []
        for when, late in kept:
            if best is None or late < best[1] + DRIFT * abs(when - best[0]):
                best = (when, late)
                passed.append(best)
        kept = passed[::-1]
    return kept


class SharedClock:
    """The clock both logs kept, seconds since the laptop started, lined up with GNSS time.

    A position arrives some time after the GPS took it and never before, so each
    arrival says the shared clock is ahead of GNSS time by at most so much, and
    says it of the moments around it too, less surely the farther they are, by
    what the clock may have drifted since. The least of all those is the answer.
    A phone that sends in bursts only adds arrivals that say less.

    What this cannot see is a delay every position had, which reads as clock.
    """

    def __init__(self, fixes: Sequence[Fix], records: Sequence[LogRecord]) -> None:
        self._ahead: dict[str, list[tuple[float, float]]] = {}
        # The time of day against the shared clock, as each log's lines had it.
        self._set: dict[str, list[float]] = {}
        for one in fixes:
            if one.boottime is not None and one.boot_id is not None:
                late = one.boottime - one.time.timestamp()
                self._ahead.setdefault(one.boot_id, []).append((one.boottime, late))
                if one.received is not None:
                    offset = one.received.timestamp() - one.boottime
                    self._set.setdefault(one.boot_id, []).append(offset)
        for arrivals in self._ahead.values():
            arrivals.sort()
        self._telling = {boot: _telling(arrivals) for boot, arrivals in self._ahead.items()}
        self._walk: list[tuple[float, float, str]] = []
        for record in records:
            if record.time is None or record.boottime is None or record.boot_id is None:
                continue
            self._walk.append((record.time.timestamp(), record.boottime, record.boot_id))
            wall = (record.wall or record.time).timestamp()
            self._set.setdefault(record.boot_id, []).append(wall - record.boottime)
        self._walk.sort()

    @property
    def moved_s(self) -> float:
        """The most the time of day moved against this clock while either log ran."""
        return max((max(one) - min(one) for one in self._set.values()), default=0.0)

    def of_time(self, moment: datetime) -> tuple[float, str, float] | None:
        """A time of the walk on this clock, which start it is of, and the doubt, in seconds.

        Read off the walk's own records either side of it, which carry both. They
        are on one clock already (see `steadied`), so what two of them disagree
        by is what NTP nudged it in between.
        """
        if not self._walk:
            return None
        wall = moment.timestamp()
        index = bisect_left(self._walk, wall, key=lambda one: one[0])
        beside = self._walk[max(index - 1, 0) : index + 1]
        near = min(beside, key=lambda one: abs(one[0] - wall))
        offsets = [one[0] - one[1] for one in beside if one[2] == near[2]]
        return wall - (near[0] - near[1]), near[2], max(offsets) - min(offsets)

    def gnss_time(self, boottime: float, boot_id: str) -> tuple[datetime, float] | None:
        """GNSS time at a moment of this clock, and how far the arrivals around it disagree.

        The soonest arrival before the moment and the soonest after each have to
        bear the answer out. One side that does not is a phone that held its
        positions back all that while, or a GNSS time that jumped, and either
        way the answer rests on arrivals from some other time.
        """
        arrivals = self._ahead.get(boot_id)
        if not arrivals:
            return None
        ahead = min(late + DRIFT * abs(when - boottime) for when, late in self._telling[boot_id])
        start, here, end = (
            bisect(arrivals, moment, key=lambda one: one[0])
            for bisect, moment in (
                (bisect_left, boottime - ARRIVALS_S),
                (bisect_right, boottime),
                (bisect_right, boottime + ARRIVALS_S),
            )
        )
        sides = arrivals[start:here], arrivals[here:end]
        soonest = [min(late for _, late in side) for side in sides if side]
        doubt = max(soonest) - ahead if soonest else float("inf")
        return datetime.fromtimestamp(boottime - ahead, UTC), max(doubt, 0.0)


def _to_the_minute(crossing: Crossing) -> str | None:
    """The time a line gives itself, as written, when it gives it to the minute only."""
    found = NOTEBOOK_LINE.match(strip_comment(crossing.raw))
    if found is None or found.group("s") is not None:
        return None
    return f"{found.group('h')}:{found.group('m')}"


def _place(name: str) -> tuple[str, ...]:
    """One key for a place however it is spelled: a corner's two streets either way round.

    Unlike the reconciliation, which takes "Rivera y Obligado" and "Obligado y
    Rivera" for two corners until the notebook settles on one, and says so.
    Where a GPS put them does not depend on the spelling, and both get the same
    coordinates while the report asks for the spelling to be settled.
    """
    pair = corner_streets(name)
    if pair is None:
        return (folded(name),)
    return tuple(sorted(folded(half) for half in pair))


def _lines(numbers: Sequence[int]) -> str:
    """'lines 4 and 9', 'lines 4, 9 and 12': the passes of a place, of which there are two."""
    return f"lines {', '.join(str(one) for one in numbers[:-1])} and {numbers[-1]}"


# --- The whole thing ---------------------------------------------------------


@dataclass(frozen=True)
class GpsPass:
    """One crossing, and where the GPS was as it was passed, or why that is not known."""

    crossing: Crossing
    time: datetime
    fix: Fix | None = None
    reason: str = ""


@dataclass
class Geotagging:
    """Everything one run established, before a single byte is written."""

    crossings: list[Crossing] = field(default_factory=list)
    passes: list[GpsPass] = field(default_factory=list)
    found: dict[int, tuple[float, float]] = field(default_factory=dict)
    skipped: list[Skipped] = field(default_factory=list)
    confusable: list[tuple[str, ...]] = field(default_factory=list)
    places: int = 0  # places the notebook names, however many times
    placed: int = 0  # of them, those the GPS gave coordinates to
    repeated: int = 0  # of those, the ones passed more than once
    spread_m: float = 0.0  # the farthest apart two passes of one of those were
    errors: list[float] = field(default_factory=list)  # gpsd's eph of every position used
    fixes: int = 0  # positions in the GPS log
    first: datetime | None = None  # the GPS log's first position, and its last
    last: datetime | None = None
    walked: datetime | None = None  # the walk's first scan, which gives its day and time zone
    lag_s: float | None = None  # how soon any position arrived, by the laptop's clock
    timed: int = 0  # crossings looked up by the time of day
    shared: int = 0  # crossings looked up by the clock the two logs share
    doubt_s: float = 0.0  # the most the arrivals disagreed about any of those that was used
    moved_s: float = 0.0  # how far the time of day was moved while the logs ran


def geotag_notebook(
    log_path: str | Path,
    notebook_path: str | Path,
    gps_path: str | Path,
    outing: str | None = None,
    gap_s: float = GPS_GAP_S,
    same_place_m: float = SAME_PLACE_M,
    trust_clock: bool = False,
) -> Geotagging:
    """Put every crossing where the GPS was as it was passed, and work out which to trust.

    `trust_clock` places the crossings whose moment the clocks leave in doubt too.
    """
    crossings = read_crossings(notebook_path)
    if not crossings:
        raise GeotagError(f"{notebook_path}: no crossings found")
    # The walk read as `reconcile` reads it: one walk of the log, its day and
    # time zone from its first scan, its button marks for the lines without a
    # time. Read any other way, a crossing is looked up at a moment the
    # reconciliation does not put it at.
    records = records_for_outing(read_log(log_path), outing)
    if outing is not None and not records:
        raise NotebookError(f"{log_path}: no walk called {outing!r} in it")
    scans = merged_scans([one for one in records if one.is_scan and one.time is not None])
    first = scans[0].time if scans else None
    if first is None:
        raise NotebookError(f"{log_path}: no timestamped scans found")
    waypoints = read_notebook(notebook_path, first.date(), first.tzinfo, button_marks(records))
    if len(waypoints) != len(crossings):  # pragma: no cover - both walk the file alike
        raise GeotagError(
            f"the notebook read as {len(crossings)} crossings one way and "
            f"{len(waypoints)} the other, which should not happen"
        )
    fixes = read_gps(gps_path)
    if not fixes:
        raise GeotagError(
            f"{gps_path}: no position with a fix in it. It is read as gpsd's JSON, one "
            "report per line, as gpspipe -w writes it"
        )
    result = Geotagging(
        crossings=crossings,
        fixes=len(fixes),
        first=fixes[0].time,
        last=fixes[-1].time,
        walked=first,
        confusable=confusable_crossings(one.name for one in crossings),
    )
    lags = [(one.received - one.time).total_seconds() for one in fixes if one.received]
    result.lag_s = min(lags) if lags else None

    clock = SharedClock(fixes, records)
    result.moved_s = clock.moved_s
    pressed = {one.time: one for one in records if one.event == MARK_EVENT}

    for crossing, waypoint in zip(crossings, waypoints, strict=True):
        minute = _to_the_minute(crossing)
        if minute is not None:
            why = f"{minute} has no seconds, and anywhere in that minute is most of a block away"
            result.passes.append(GpsPass(crossing, waypoint.time, reason=why))
            continue
        written = NOTEBOOK_LINE.match(strip_comment(crossing.raw)) is not None
        when, doubt = when_passed(clock, waypoint, None if written else pressed, result)
        if doubt and not trust_clock:
            result.passes.append(GpsPass(crossing, waypoint.time, reason=doubt))
            continue
        fix, why = position_at(fixes, when, gap_s)
        result.passes.append(GpsPass(crossing, waypoint.time, fix, why))

    places: dict[tuple[str, ...], list[GpsPass]] = {}
    for one in result.passes:
        places.setdefault(_place(one.crossing.name), []).append(one)
    result.places = len(places)
    for passes in places.values():
        _settle(result, passes, same_place_m)
    result.skipped.sort(key=lambda one: one.line)
    return result


def when_passed(
    clock: SharedClock,
    waypoint: Waypoint,
    pressed: dict[datetime | None, LogRecord] | None,
    result: Geotagging,
) -> tuple[datetime, str]:
    """When a crossing was passed, in GNSS time, and why that is in doubt, if it is.

    `pressed` is the button marks by their time, for a crossing timed by one: a
    mark says for itself when it was on the shared clock, and a time in the
    notebook has to be read off the records around it.
    """
    time = waypoint.time
    mark = pressed.get(time) if pressed is not None else None
    on_clock: tuple[float, str, float] | None
    if mark is not None and mark.boottime is not None and mark.boot_id is not None:
        moment = time  # to the millisecond already
        on_clock = mark.boottime, mark.boot_id, 0.0
    else:
        # Cut to the second when it was written, wherever it has been moved since.
        moment = time + timedelta(seconds=0.5) if waypoint.moved else moment_of(time)
        on_clock = clock.of_time(moment)
    found = clock.gnss_time(on_clock[0], on_clock[1]) if on_clock is not None else None
    lag = result.lag_s
    if waypoint.doubt_s > CLOCK_DOUBT_S:
        return moment, f"the laptop's clock was moved {waypoint.doubt_s:.1f} s around then"
    if on_clock is None or found is None:
        result.timed += 1
        off = lag is not None and not -CLOCK_BEHIND_S <= lag <= CLOCK_AHEAD_S
        return moment, "the laptop's clock was off, as said above" if off else ""
    result.shared += 1
    when, apart = found
    doubt = apart + on_clock[2]
    if apart == float("inf"):
        return when, f"no position reached the laptop within {ARRIVALS_S:.0f} s of it"
    if doubt > CLOCK_DOUBT_S:
        return when, (
            f"the positions around it leave its moment {doubt:.1f} s in doubt: the phone held "
            "them back, or its GNSS time jumped"
        )
    if lag is not None and lag > CLOCK_AHEAD_S:
        return when, "the phone may have held back every position, as said above"
    result.doubt_s = max(result.doubt_s, doubt)
    return when, ""


def _settle(result: Geotagging, passes: Sequence[GpsPass], same_place_m: float) -> None:
    """Give one place's lines the place's coordinates, or say why they get none."""
    waiting = [one for one in passes if not one.crossing.placed]
    if not waiting:
        return  # every line naming it already says where it is
    measured = [one for one in passes if one.fix is not None]
    if not measured:
        result.skipped += [
            Skipped(one.crossing.line, one.crossing.name, one.reason) for one in waiting
        ]
        return
    fixes = [one.fix for one in measured if one.fix is not None]
    apart = max(
        (
            distance_metres(one.lat, one.lon, other.lat, other.lon)
            for index, one in enumerate(fixes)
            for other in fixes[index + 1 :]
        ),
        default=0.0,
    )
    if apart > same_place_m:
        # One entry for the place, on its first line still waiting: the same
        # reason once per line said nothing more and pushed the rest of the
        # list off the screen.
        lines = _lines([one.crossing.line for one in measured])
        result.skipped.append(
            Skipped(
                waiting[0].crossing.line,
                waiting[0].crossing.name,
                f"passed {apart:.0f} m apart ({lines}), so one of those names another place "
                "or carries another time, and none of its lines is written",
            )
        )
        return
    lat, lon = median(one.lat for one in fixes), median(one.lon for one in fixes)
    for one in waiting:
        result.found[one.crossing.line] = (lat, lon)
    result.placed += 1
    if len(fixes) > 1:
        result.repeated += 1
        result.spread_m = max(result.spread_m, apart)
    result.errors += [one.eph for one in fixes if one.eph is not None]


# --- Writing the second notebook ---------------------------------------------


def geotagged_path(path: str | Path) -> Path:
    """Where the notebook with the GPS's coordinates goes: beside the one it came from."""
    source = Path(path)
    return source.with_name(source.stem + ".gps" + source.suffix)


def write_geotagged(source: str | Path, target: str | Path, result: Geotagging) -> int:
    """Write the second notebook and return how many lines gained coordinates.

    Refuses a target that already exists, for the reason `write_geocoded` does:
    the second run is the one after four corners were filled in by hand. And it is
    there whole or not there, for the reason that one is.
    """
    out = Path(target)
    if out.exists():
        raise GeotagError(left_alone(out))
    text, changed = notebook_with_coordinates(source, result.crossings, result.found)
    with made_whole(out, newline="") as written:
        written.write(text)
    return changed


def _shared_check(result: Geotagging) -> str:
    """What the arrivals say about the crossings timed by the clock the two logs share."""
    lag_s = result.lag_s
    if lag_s is not None and lag_s > CLOCK_AHEAD_S:
        return (
            f"No position arrived sooner than {lag_s:.1f} s after the GPS took it. Either the\n"
            "laptop's clock was that far ahead of GNSS time, which moves no crossing timed by\n"
            "the clock the two logs share, or the phone held back every position it sent, and\n"
            "those crossings are looked up that much too early."
        )
    said = (
        "The crossings were timed by the clock the two logs share, which nothing sets. The\n"
        f"positions around them agreed on GNSS time to within {result.doubt_s:.1f} s"
    )
    if lag_s is None:
        return f"{said}."
    if lag_s < -CLOCK_BEHIND_S:
        return (
            f"{said}. The time of day was behind\n"
            f"by at least {-lag_s:.1f} s, which moved none of them."
        )
    return (
        f"{said}, and by the time\n"
        f"of day the promptest arrived {lag_s:.1f} s after the GPS took it."
    )


def _clock_check(lag_s: float | None) -> str:
    """What the arrival times say about the time of day, where that timed the crossings."""
    if lag_s is None:
        return (
            "The GPS log does not say when its positions arrived, so the laptop's clock,\n"
            "which timed the crossings, could not be checked against GNSS time."
        )
    if lag_s < -CLOCK_BEHIND_S:
        return (
            f"A position arrived {-lag_s:.1f} s before the GPS took it, by the laptop's clock:\n"
            "the clock was behind GNSS time by at least that much, and a crossing looked up\n"
            "by it is that much too early."
        )
    if lag_s > CLOCK_AHEAD_S:
        return (
            f"No position arrived sooner than {lag_s:.1f} s after the GPS took it. Either the\n"
            "laptop's clock was that far ahead of GNSS time, and a crossing looked up by it is\n"
            "that much too late, or the phone held back every position it sent."
        )
    return (
        "The laptop's clock agreed with GNSS time: the promptest position arrived\n"
        f"{lag_s:.1f} s after the GPS took it."
    )


def clock_report(result: Geotagging) -> str:
    """What the clocks were found to say, whichever of them timed the crossings."""
    lines = []
    if result.shared:
        lines.append(_shared_check(result))
    if result.timed or not result.shared:
        lines.append(_clock_check(result.lag_s))
    if result.moved_s > CLOCK_MOVED_S:
        lines.append(
            f"The laptop's time of day was moved {result.moved_s:.1f} s while the logs ran."
        )
    return "\n".join(lines)


def format_geotagging(result: Geotagging, target: Path, written: int) -> str:
    """What the GPS placed, what it left alone, and why."""
    span = ""
    if result.first is not None and result.last is not None and result.walked is not None:
        span = (
            f", from {_clock(result.first, result.walked)} to {_clock(result.last, result.walked)}"
        )
    crossings = counted(len(result.crossings), "crossing")
    lines = [
        (
            f"{crossings} at {counted(result.places, 'place')}, "
            f"and {counted(result.fixes, 'position')} in the GPS log{span}."
        )
    ]
    if written:
        lines.append(f"{counted(written, 'line')} gained coordinates, written to {target}.")
    elif result.crossings and all(one.placed for one in result.crossings):
        lines.append("Every line already carries coordinates, so none was taken from the GPS.")
    else:
        lines.append("No line gained coordinates, so no notebook was written.")
    if result.repeated:
        lines.append(
            f"{counted(result.repeated, 'place')} passed more than once, and no two passes of "
            f"one more than {result.spread_m:.0f} m apart."
        )
    if result.errors:
        lines.append(
            f"gpsd put the error of the positions used at {median(result.errors):.0f} m in the "
            f"middle, and {max(result.errors):.0f} m at worst."
        )
    lines.append(clock_report(result))
    if result.skipped:
        lines.append("")
        lines.append("Left without coordinates, to be filled in by hand:")
        lines += [f"  line {one.line}, {one.name}: {one.reason}" for one in result.skipped]
    if result.confusable:
        lines.append("")
        lines.append(
            "One corner is written both ways round here. It was placed as one corner, but the\n"
            "reconciliation takes it for two: settle on one spelling before you reconcile:"
        )
        lines += ["  " + " and ".join(f'"{name}"' for name in pair) for pair in result.confusable]
    return "\n".join(lines)
