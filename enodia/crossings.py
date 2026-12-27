"""Writing the notebook from a GPS: every corner OpenStreetMap draws, as the GPS went past it.

`--geotag` puts coordinates on crossings somebody noted. This is for an outing
where nobody noted any and a GPS was logging beside it: the crossings are the
moments the GPS was nearest each corner of a streets file, and what is written
is an ordinary notebook, which every other command reads as one kept by hand.

Not a crossing for every position. A stretch is what lies between two crossings
in a row, and everything the map knows is by stretch: which networks are heard
where along it, and that two passes were of the same block. A notebook with a
line a second makes stretches three metres long, each with one scan in it and a
name no other pass has, and the map of it can tell none of that.

The GPS decides which corners and when, and nothing else. The scans in between
are placed by the reconciliation, as always. So where the walk did not go from
one corner to the next along the street, because it turned round halfway or cut
through a square, the notebook has to say so, or those scans land on a street
nobody was on: a mark is added where the GPS was farthest off, and it is named
by its moment, since a name another outing also had would make the two one place.

The button's marks count too, where there are any. One pressed at a corner the GPS
found is that crossing and not another. One pressed where the GPS missed the
corner, because it strayed or went silent for a moment, says there was one, and
the corner is written when only one can be meant. The rest are reported with a
line to fill in, since nobody but who pressed the button knows what they are.

The times written are the laptop's, which are what the scans have, and are
worked out from GNSS time by the clocks `--geotag` uses, the other way round.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import pairwise
from math import cos, floor, radians
from pathlib import Path
from statistics import median

from enodia.geocode import JUNCTION_CLUSTER_M, left_alone, read_crossings
from enodia.geotag import (
    GPS_GAP_S,
    Fix,
    GeotagError,
    Geotagging,
    SharedClock,
    clock_report,
    position_at,
    read_gps,
    when_passed,
)
from enodia.netlog import MARK_EVENT, LogRecord, counted, read_log, records_for_outing
from enodia.reconcile import NotebookError, Waypoint, corner_streets, folded, merged_scans
from enodia.streets import Place, StreetMap, distance_metres, nearest_point
from enodia.system import made_whole

NEAR_CORNER_M = 15.0  # how near a corner the GPS has to come to have gone past it
ASTRAY_M = 25.0  # how far from the block between two crossings the GPS may be and be on it
SAME_CORNER_M = 8.0  # how near a corner another notebook places is that corner
EDGE_S = 120.0  # how long before the first scan, or after the last, a crossing still counts
PRESSED_M = 25.0  # how near a corner the button has to be pressed to have been pressed at it
PRESSED_S = 15.0  # how long before or after a crossing a press that is at no corner is still of it
PRESSED_GAP_S = 20.0  # the longest silence of the GPS a press is given a place in
METRES_A_DEGREE = 111_320.0


@dataclass(frozen=True)
class Corner:
    """Where two streets of different names meet, and how far apart its own points are."""

    name: str
    place: Place
    across_m: float = 0.0  # from the middle to the farthest of the points it was drawn as


@dataclass(frozen=True)
class Crossed:
    """One line of the notebook to be: a corner gone past, or a mark where no corner was."""

    when: datetime  # GNSS time
    name: str
    place: Place
    off_m: float = 0.0  # how near the GPS came
    mark: bool = False
    said: datetime | None = None  # the time to write, by the laptop's clock
    pressed: int | None = None  # the button's mark that said so, where the GPS alone did not


@dataclass(frozen=True)
class Unplaced:
    """A press of the button that is at no corner that can be told, and why."""

    number: int
    said: datetime  # by the laptop's clock
    place: Place | None
    why: str


@dataclass
class GpsNotebook:
    """Everything one run established, before a single byte is written."""

    crossed: list[Crossed] = field(default_factory=list)
    doubtful: list[tuple[Crossed, str]] = field(default_factory=list)
    gaps: list[tuple[datetime, datetime]] = field(default_factory=list)
    scans: int = 0  # in the walk
    covered: int = 0  # of them, those between the first crossing and the last
    clocks: Geotagging = field(default_factory=Geotagging)  # what the clocks were found to say
    marks: int = 0  # times the button was pressed
    agreed: int = 0  # of them, those at a crossing the GPS had found
    unplaced: list[Unplaced] = field(default_factory=list)  # and those at no corner


# --- The corners -------------------------------------------------------------


def _written(names: Sequence[str]) -> str:
    """A corner's name as a notebook writes it, so that it reads back as those two streets.

    A comma parts them when a street has a word in it that would part them too,
    as "Treinta y Tres" has. And `#` and `@` begin a comment and a position.
    """
    clean = [" ".join(re.sub(r"[#@,]", " ", one).split()) for one in names[:2]]
    plain = " y ".join(clean)
    halves = corner_streets(plain)
    return plain if halves == tuple(clean) else ", ".join(clean)


def corners_of(streets: StreetMap, named: Mapping[str, Place] | None = None) -> list[Corner]:
    """Every corner of a streets file, walked streets and the neighbourhood's alike.

    A point two ways share is a corner when they are two streets. The file has
    the walked streets twice, as the notebook called them and as OpenStreetMap
    does, and the two names of one street are not two streets: a road that runs
    along a walked street is that street. A wide avenue is two ways and crosses
    a street at two points, which are one corner, in the middle of them.

    `named` is the corners of another notebook and where it puts them. One of
    those keeps the name it has there: two outings are on one stretch of the map
    only when they call its ends the same.
    """
    walked = {frozenset(pair): one.name for one in streets.streets for pair in pairwise(one.line)}
    also: dict[str, str] = {}
    for road in streets.roads:
        for pair in pairwise(road.line):
            if frozenset(pair) in walked:
                also.setdefault(folded(road.name), walked[frozenset(pair)])
    meeting: dict[Place, dict[str, str]] = {}
    for one in (*streets.streets, *streets.roads):
        name = also.get(folded(one.name), one.name)
        for point in one.line:
            meeting.setdefault(point, {}).setdefault(folded(name), name)
    by_name: dict[str, list[list[Place]]] = {}
    for point, names in meeting.items():
        if len(names) < 2:
            continue
        groups = by_name.setdefault(_written(sorted(names.values())), [])
        for group in groups:
            if distance_metres(*group[0], *point) <= JUNCTION_CLUSTER_M:
                group.append(point)
                break
        else:
            groups.append([point])
    found = []
    for name, groups in by_name.items():
        for group in groups:
            middle = (
                sum(lat for lat, _ in group) / len(group),
                sum(lon for _, lon in group) / len(group),
            )
            across = max(distance_metres(*middle, *point) for point in group)
            called = name
            if named:
                nearest = min(named, key=lambda one: distance_metres(*named[one], *middle))
                if distance_metres(*named[nearest], *middle) <= SAME_CORNER_M + across:
                    called = nearest
            found.append(Corner(called, middle if len(group) > 1 else group[0], across))
    return found


def named_corners(path: str | Path) -> dict[str, Place]:
    """The crossings of another notebook that say where they are, by name."""
    return {
        one.name: (one.lat, one.lon)
        for one in read_crossings(path)
        if one.lat is not None and one.lon is not None
    }


# --- Going past them ---------------------------------------------------------


def passes(fixes: Sequence[Fix], corners: Sequence[Corner]) -> list[Crossed]:
    """Every time the GPS went past a corner, at the moment it was nearest, in order.

    On the straight line between one position and the next, since a second apart
    on a bicycle is several metres, and never across a gap in the log, where the
    line cuts whatever corner was turned. A corner left and come back to is two
    passes. Corners are looked for only around each line, by a grid coarse
    enough that no line between two positions reaches past the squares beside.
    """
    if not corners:
        return []
    # Squares of about 220 m either way at the latitude of the corners.
    tall = 220.0 / METRES_A_DEGREE
    wide = tall / max(cos(radians(corners[0].place[0])), 0.01)
    squares: dict[tuple[int, int], list[int]] = {}
    for index, corner in enumerate(corners):
        lat, lon = corner.place
        squares.setdefault((floor(lat / tall), floor(lon / wide)), []).append(index)
    found: list[Crossed] = []
    near: dict[int, tuple[int, float, datetime]] = {}  # last line, how near, when

    def gone(index: int) -> None:
        _, off, when = near.pop(index)
        found.append(Crossed(when, corners[index].name, corners[index].place, off))

    for step, (here, there) in enumerate(pairwise(fixes)):
        span = there.time - here.time
        if span.total_seconds() <= GPS_GAP_S:
            row, column = floor(here.lat / tall), floor(here.lon / wide)
            around = [(row + up, column + over) for up in (-1, 0, 1) for over in (-1, 0, 1)]
            for index in [one for square in around for one in squares.get(square, ())]:
                line = ((here.lat, here.lon), (there.lat, there.lon))
                (_, share), _, off = nearest_point(line, corners[index].place)
                if off > NEAR_CORNER_M + corners[index].across_m:
                    continue
                before = near.get(index)
                if before is None or off < before[1]:
                    near[index] = (step, off, here.time + span * share)
                else:
                    near[index] = (step, before[1], before[2])
        for index in [one for one, (last, _, _) in near.items() if last < step]:
            gone(index)
    for index in list(near):
        gone(index)
    return sorted(found, key=lambda one: one.when)


def _between(fixes: Sequence[Fix], start: datetime, end: datetime) -> Sequence[Fix]:
    """The positions taken strictly between two moments."""
    first = bisect_right(fixes, start, key=lambda one: one.time)
    return fixes[first : bisect_left(fixes, end, key=lambda one: one.time)]


def _joined(
    fixes: Sequence[Fix], start: Crossed, end: Crossed, streets: StreetMap
) -> list[Crossed]:
    """The marks two crossings in a row need between them for the walk to be where it was.

    None when the GPS kept to the block as the reconciliation will draw it.
    Otherwise one where it was farthest from that, and whatever each half needs.
    """
    line = streets.between(start.place, end.place) or (start.place, end.place)
    offs = [
        (nearest_point(line, (one.lat, one.lon))[2], one)
        for one in _between(fixes, start.when, end.when)
    ]
    off, farthest = max(offs, key=lambda one: one[0], default=(0.0, None))
    if farthest is None or off <= ASTRAY_M:
        return []
    mark = Crossed(farthest.time, "", (farthest.lat, farthest.lon), mark=True)
    before = _joined(fixes, start, mark, streets)
    return [*before, mark, *_joined(fixes, mark, end, streets)]


def followed(fixes: Sequence[Fix], crossed: Sequence[Crossed], streets: StreetMap) -> list[Crossed]:
    """The crossings with a mark wherever the walk left the way between two of them.

    And with one crossing for a corner somebody stood at, whose position strayed
    out of reach and back without them going anywhere: the nearer of the two.
    """
    kept: list[Crossed] = []
    for one in crossed:
        if kept:
            last = kept[-1]
            marks = _joined(fixes, last, one, streets)
            if not marks and last.place == one.place:
                kept[-1] = min(last, one, key=lambda each: each.off_m)
                continue
            kept += marks
        kept.append(one)
    return kept


# --- The button --------------------------------------------------------------


def _corner_at(place: Place, corners: Sequence[Corner]) -> tuple[Corner | None, str]:
    """The one corner a press at this place can be of, or None and why there is none.

    The next nearest has to be twice as far. Between two that are nearly as near
    the GPS cannot choose, and its error is of that size.
    """

    def away(corner: Corner) -> float:
        return max(distance_metres(*corner.place, *place) - corner.across_m, 0.0)

    nearest, *others = sorted(corners, key=away)[:2]
    if away(nearest) > PRESSED_M:
        return None, f"{away(nearest):.0f} m from the nearest corner, {nearest.name}"
    if others and away(others[0]) < 2 * away(nearest):
        return None, f"as near {others[0].name} as {nearest.name}"
    return nearest, ""


def _one_visit(fixes: Sequence[Fix], corner: Corner, one: datetime, other: datetime) -> bool:
    """Whether the walk was at a corner all the while between two moments, as the GPS saw it."""
    start, end = min(one, other), max(one, other)
    inside = _between(fixes, start, end)
    times = [start, *(each.time for each in inside), end]
    if any((b - a).total_seconds() > PRESSED_GAP_S for a, b in pairwise(times)):
        return False
    reach = PRESSED_M + corner.across_m
    return all(distance_metres(*corner.place, each.lat, each.lon) <= reach for each in inside)


def _silence(fixes: Sequence[Fix], when: datetime) -> tuple[datetime, ...]:
    """The two ends of the silence of the GPS a moment is in, or nothing when it is in none."""
    if position_at(fixes, when)[0] is not None:
        return ()
    index = bisect_left(fixes, when, key=lambda one: one.time)
    return tuple(one.time for one in fixes[max(index - 1, 0) : index + 1])


def _with_the_button(
    fixes: Sequence[Fix],
    corners: Sequence[Corner],
    crossed: Sequence[Crossed],
    presses: Sequence[tuple[LogRecord, datetime, str]],
    result: GpsNotebook,
) -> list[Crossed]:
    """The crossings, and those only the button says there were, in order.

    `presses` is each mark, when it was pressed by GNSS time, and any doubt
    about that. What could not be placed goes into `result`.
    """
    found = list(crossed)
    for record, when, doubt in presses:
        if record.number is None or record.time is None:
            continue
        result.marks += 1
        fix = None if doubt else position_at(fixes, when, PRESSED_GAP_S)[0]
        place = None if fix is None else (fix.lat, fix.lon)
        corner, why = None, doubt or "the GPS had no position then"
        if place is not None:
            corner, why = _corner_at(place, corners)
        if corner is not None and place is not None:
            # Found at the very end of a silence the button was pressed in, a crossing
            # has the moment the GPS went silent or came back, and not its own.
            cut = _silence(fixes, when)
            found = [one for one in found if one.place != corner.place or one.when not in cut]
            here = [one for one in found if one.place == corner.place]
            if any(_one_visit(fixes, corner, one.when, when) for one in here):
                result.agreed += 1
                continue
            off = distance_metres(*corner.place, *place)
            found.append(Crossed(when, corner.name, corner.place, off, pressed=record.number))
        elif not doubt and any(
            abs((one.when - when).total_seconds()) <= PRESSED_S for one in found
        ):
            result.agreed += 1  # pressed a little before the corner, or a little after
        else:
            said = _to_the_second(record.wall or record.time)
            result.unplaced.append(Unplaced(record.number, said, place, why))
    return sorted(found, key=lambda one: one.when)


# --- The laptop's clock ------------------------------------------------------


def _by_the_walk(clock: SharedClock, when: datetime) -> datetime:
    """A moment of GNSS time by the walk's clock, or as it is when the logs share none.

    `SharedClock` answers the other way, and what it answers with is off by next
    to nothing from one minute to the next, so asking it where it puts a guess
    and moving the guess by the difference lands on the moment. Twice, since a
    clock that was minutes off is asked first about the wrong end of the walk.
    """
    moment = when
    for _ in range(2):
        on_clock = clock.of_time(moment)
        found = clock.gnss_time(on_clock[0], on_clock[1]) if on_clock is not None else None
        if found is None:
            return when
        moment += when - found[0]
    return moment


def _as_shown(records: Sequence[LogRecord], moment: datetime) -> datetime:
    """What the laptop's clock showed at a moment of the walk, for a notebook to say.

    The walk is read as if its clock had been right from the start (`steadied`),
    and a time in a notebook is taken for one read off the clock as it stood.
    """
    timed = [one for one in records if one.time is not None]
    near = min(timed, key=lambda one: abs((one.time or moment) - moment))
    return moment if near.wall is None or near.time is None else moment + (near.wall - near.time)


def _to_the_second(moment: datetime) -> datetime:
    return (moment + timedelta(seconds=0.5)).replace(microsecond=0)


# --- The whole thing ---------------------------------------------------------


def notebook_from_gps(
    log_path: str | Path,
    gps_path: str | Path,
    streets: StreetMap,
    outing: str | None = None,
    names_from: str | Path | None = None,
    trust_clock: bool = False,
) -> GpsNotebook:
    """The crossings of a walk, from the GPS that was logging beside it.

    Those from the walk's first scan to its last, and the one before and the one
    after when they were within `EDGE_S`, without which the scans of the first
    block and the last would lie outside the notebook. A crossing whose moment
    the clocks leave in doubt is not written unless `trust_clock` says so.
    """
    records = records_for_outing(read_log(log_path), outing)
    if outing is not None and not records:
        raise NotebookError(f"{log_path}: no walk called {outing!r} in it")
    scans = merged_scans([one for one in records if one.is_scan and one.time is not None])
    times = [one.time for one in scans if one.time is not None]
    if not times:
        raise NotebookError(f"{log_path}: no timestamped scans found")
    fixes = read_gps(gps_path)
    if not fixes:
        raise GeotagError(
            f"{gps_path}: no position with a fix in it. It is read as gpsd's JSON, one "
            "report per line, as gpspipe -w writes it"
        )
    corners = corners_of(streets, named_corners(names_from) if names_from else None)
    if not corners:
        raise GeotagError("the streets file draws no corner: two streets that share a point")

    clock = SharedClock(fixes, records)
    lags = [(one.received - one.time).total_seconds() for one in fixes if one.received]
    result = GpsNotebook(scans=len(times))
    result.clocks = Geotagging(
        fixes=len(fixes),
        first=fixes[0].time,
        last=fixes[-1].time,
        walked=times[0],
        lag_s=min(lags) if lags else None,
        moved_s=clock.moved_s,
    )
    edge = timedelta(seconds=EDGE_S)
    presses = [
        (
            one,
            *when_passed(clock, Waypoint(one.time, "", None, None), {one.time: one}, result.clocks),
        )
        for one in records
        if one.event == MARK_EVENT and one.time is not None
    ]
    if trust_clock:
        presses = [(one, when, "") for one, when, _ in presses]
    went = _with_the_button(fixes, corners, passes(fixes, corners), presses, result)
    timed = [(_by_the_walk(clock, one.when), one) for one in went]
    before = [one for one in timed if times[0] - edge <= one[0] <= times[0]][-1:]
    during = [one for one in timed if times[0] < one[0] < times[-1]]
    after = [one for one in timed if times[-1] <= one[0] <= times[-1] + edge][:1]
    ours = [one for _, one in (*before, *during, *after)]

    zone = times[0].tzinfo
    for one in followed(fixes, ours, streets):
        moment = _by_the_walk(clock, one.when).astimezone(zone)
        name = f"GPS {_to_the_second(moment):%Y-%m-%d %H:%M:%S}" if one.mark else one.name
        said = replace(one, name=name, said=_to_the_second(_as_shown(records, moment)))
        _, doubt = when_passed(clock, Waypoint(moment, name, None, None), None, result.clocks)
        if doubt and not trust_clock:
            result.doubtful.append((said, doubt))
        elif result.crossed and result.crossed[-1].said == said.said:
            # Two corners in one second are one line: a block of no length is not one.
            result.crossed[-1] = min(result.crossed[-1], said, key=lambda each: each.off_m)
        else:
            result.crossed.append(said)
    if len(result.crossed) >= 2:
        first, last = result.crossed[0].when, result.crossed[-1].when
        for here, there in pairwise(fixes):
            silent = (there.time - here.time).total_seconds() > GPS_GAP_S
            if silent and here.time < last and there.time > first:
                result.gaps.append((here.time, there.time))
        ends = [_to_the_second(_by_the_walk(clock, one)) for one in (first, last)]
        result.covered = sum(ends[0] <= one <= ends[1] for one in times)
    return result


# --- Writing it --------------------------------------------------------------


def notebook_path(log: str | Path) -> Path:
    """Where a notebook made from a GPS goes: beside the walk's log, and named after it."""
    source = Path(log)
    return source.with_name(source.stem + ".notebook.txt")


def notebook_text(crossed: Iterable[Crossed]) -> str:
    """The notebook: its day, and a line for each crossing, dated again where the day changes."""
    lines: list[str] = []
    day = None
    for one in crossed:
        if one.said is None:  # pragma: no cover - `notebook_from_gps` gives each its time
            continue
        if one.said.date() != day:
            day = one.said.date()
            lines.append(f"date {day.isoformat()}")
        lat, lon = one.place
        lines.append(f"{one.said:%H:%M:%S} {one.name} @ {lat:.6f}, {lon:.6f}")
    return "\n".join(lines) + "\n"


def write_notebook(target: str | Path, result: GpsNotebook) -> None:
    """Write the notebook, and never over one already there, as `--geotag` never does.
    Whole or not at all, as that one is written too (`made_whole`)."""
    out = Path(target)
    if out.exists():
        raise GeotagError(left_alone(out))
    with made_whole(out, newline="") as written:
        written.write(notebook_text(result.crossed))


def format_notebook(result: GpsNotebook, target: Path) -> str:
    """What the GPS went past, what it could not say, and what is left outside."""
    clocks = result.clocks
    corners = [one for one in result.crossed if not one.mark]
    pressed = [one for one in corners if one.pressed is not None]
    marks = [one for one in result.crossed if one.mark]
    if len(result.crossed) < 2:
        lines = [
            (
                f"The GPS went past {counted(len(corners), 'corner')} of the streets file during "
                "the walk,\nand a notebook needs two crossings, so none was written."
            )
        ]
    else:
        places = len({one.name for one in corners})
        lines = [
            (
                f"{counted(len(corners), 'crossing')} at {counted(places, 'corner')}, "
                f"written to {target}."
            )
        ]
        offs = [one.off_m for one in corners if one.pressed is None]
        if offs:
            them = "the others" if pressed else "them"
            lines.append(
                f"The GPS came within {max(offs):.0f} m of every one of {them}, and within "
                f"{median(offs):.0f} m of half."
            )
        lines.append(f"{result.covered} of {counted(result.scans, 'scan')} are between them.")
    if result.marks:
        lines.append(
            f"The button was pressed {counted(result.marks, 'time')}, {result.agreed} of them at "
            "crossings already found."
        )
    if pressed:
        lines.append("")
        lines.append(
            "The GPS missed these or was silent as they were passed, and the button says when:"
        )
        lines += [f"  {one.said:%H:%M:%S} {one.name}, mark {one.pressed}" for one in pressed]
    if result.unplaced:
        lines.append("")
        lines.append(
            "These marks are at no corner that can be told, and are not in the notebook. If one\n"
            "should be, put its line where its time goes, with the name of the place:"
        )
        for each in result.unplaced:
            where = "" if each.place is None else f" @ {each.place[0]:.6f}, {each.place[1]:.6f}"
            lines.append(f"  {each.said:%H:%M:%S} NAME{where}")
            lines.append(f"    mark {each.number}: {each.why}")
    if marks:
        lines.append("")
        lines.append(
            "The walk left the way from one corner to the next, and a mark was added where it was\n"
            "farthest off:"
        )
        lines += [f"  {one.name}" for one in marks]
    if result.gaps:
        zone = clocks.walked.tzinfo if clocks.walked is not None else None
        lines.append("")
        lines.append(
            "The GPS has no position here, and a corner passed then is not in the notebook"
            + (" unless\nthe button marked it:" if result.marks else ":")
        )
        lines += [
            f"  {here.astimezone(zone):%H:%M:%S} to {there.astimezone(zone):%H:%M:%S}"
            for here, there in result.gaps
        ]
    if result.doubtful:
        lines.append("")
        lines.append("Left out, since when they were passed is in doubt:")
        lines += [f"  {one.said:%H:%M:%S} {one.name}: {why}" for one, why in result.doubtful]
    if clocks.shared or clocks.timed:
        lines += ["", clock_report(clocks)]
    return "\n".join(lines)
