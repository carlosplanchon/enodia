"""Putting the notebook on the map from a GPS: every crossing where the GPS was as it was passed.

Enodia carries no GPS on purpose. The question is whether a map of radios can
place you by itself, and a receiver in the loop would answer it for the radio.
A GPS logging on its own beside the walk is another matter: it says where the
walk really went, and the place for that is the notebook, as coordinates beside
the crossings, which is what every check is measured against. This reads such a
log afterwards, offline, and writes a second notebook carrying them, the way
`--geocode` writes one from OpenStreetMap.

The log is gpsd's JSON, one report per line, as `gpspipe -w` or `gps-connect up
--log` writes it, and only the TPV reports with a fix are read. The crossings
are timed exactly as `--reconcile` times them: from the notebook and the walk's
button marks, on the walk's day, in its time zone. So each one is looked up at
the moment the reconciliation will put it, and the walk's log is not optional:
without it a bare `17:45:03` is on no day and in no time zone.

What is matched is the laptop's clock, which timed the crossings, against GNSS
time, which timed the positions. That is only as good as the clock, and a log
written by `gps-connect` says when each position arrived by that same clock,
which is enough to catch one that was off.

It refuses rather than guesses, as the lookup does. A crossing is one pass of a
place, and a place is where all its passes put it: the median of them, written
on every line that names it. Passes that disagree by more than `SAME_PLACE_M`
are not averaged into a place that is none of them. One of them names another
place or carries another time, and nothing is written for that place until the
notebook says which. A time written to the minute is not looked up at all,
since anywhere in that minute is most of a block away.
"""

from __future__ import annotations

import json
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from enodia.geocode import Crossing, Skipped, left_alone, notebook_with_coordinates, read_crossings
from enodia.netlog import counted, number, parse_timestamp, read_log, records_for_outing
from enodia.reconcile import (
    NOTEBOOK_LINE,
    NotebookError,
    button_marks,
    confusable_crossings,
    corner_streets,
    folded,
    merged_scans,
    read_notebook,
    strip_comment,
)
from enodia.streets import distance_metres

GPS_GAP_S = 3.0  # the most seconds between the two positions a crossing is placed between
SAME_PLACE_M = 40.0  # passes of one place farther apart than this are not one place
CLOCK_BEHIND_S = 1.0  # a position arriving this long before the GPS took it: a slow clock
CLOCK_AHEAD_S = 2.0  # none arriving sooner than this after it: a fast clock, or a slow phone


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
    received: datetime | None = None  # by the laptop's clock, where the log says (gps-connect)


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
    return Fix(when, lat, lon, number(fields.get("eph"), 0.0), _timestamp(fields.get("received")))


def read_gps(path: str | Path) -> list[Fix]:
    """Every position in a gpsd log, one per GNSS time, in the order the GPS took them.

    gpsd reports an epoch once for each sentence that completes it, ten times
    over from some phones, and every one of them is the same place. One is kept:
    the last, which gpsd wrote having heard the whole epoch, with the arrival of
    the first, which is when the epoch reached the laptop. A line that is not
    JSON was never finished, as in Enodia's own log, and costs only itself. A
    log of several sessions is one track, since nothing in a position depends on
    the session it came in, and sorting puts back in order whatever a phone
    sent late.
    """
    found: dict[datetime, Fix] = {}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            fields = json.loads(line)
        except ValueError:
            continue
        fix = _fix_from(fields) if isinstance(fields, dict) else None
        if fix is None:
            continue
        earlier = found.get(fix.time)
        if earlier is not None and earlier.received is not None:
            if fix.received is None or earlier.received < fix.received:
                fix = replace(fix, received=earlier.received)
        found[fix.time] = fix
    return sorted(found.values(), key=lambda one: one.time)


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


def geotag_notebook(
    log_path: str | Path,
    notebook_path: str | Path,
    gps_path: str | Path,
    outing: str | None = None,
    gap_s: float = GPS_GAP_S,
    same_place_m: float = SAME_PLACE_M,
) -> Geotagging:
    """Put every crossing where the GPS was as it was passed, and work out which to trust."""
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

    for crossing, waypoint in zip(crossings, waypoints, strict=True):
        minute = _to_the_minute(crossing)
        if minute is not None:
            why = f"{minute} has no seconds, and anywhere in that minute is most of a block away"
            result.passes.append(GpsPass(crossing, waypoint.time, reason=why))
            continue
        fix, why = position_at(fixes, moment_of(waypoint.time), gap_s)
        result.passes.append(GpsPass(crossing, waypoint.time, fix, why))

    places: dict[tuple[str, ...], list[GpsPass]] = {}
    for one in result.passes:
        places.setdefault(_place(one.crossing.name), []).append(one)
    result.places = len(places)
    for passes in places.values():
        _settle(result, passes, same_place_m)
    result.skipped.sort(key=lambda one: one.line)
    return result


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
    the second run is the one after four corners were filled in by hand.
    """
    out = Path(target)
    if out.exists():
        raise GeotagError(left_alone(out))
    text, changed = notebook_with_coordinates(source, result.crossings, result.found)
    with out.open("x", encoding="utf-8", newline="") as written:
        written.write(text)
    return changed


def _clock_check(lag_s: float | None) -> str:
    """What the arrival times say about the laptop's clock, which timed every crossing."""
    if lag_s is None:
        return (
            "The GPS log does not say when its positions arrived, so the laptop's clock,\n"
            "which timed the crossings, could not be checked against GNSS time."
        )
    if lag_s < -CLOCK_BEHIND_S:
        return (
            f"A position arrived {-lag_s:.1f} s before the GPS took it, by the laptop's clock:\n"
            "the clock was behind GNSS time by at least that much, and every crossing was\n"
            "looked up that much too early."
        )
    if lag_s > CLOCK_AHEAD_S:
        return (
            f"No position arrived sooner than {lag_s:.1f} s after the GPS took it. Either the\n"
            "laptop's clock was that far ahead of GNSS time, and every crossing was looked up\n"
            "that much too late, or the phone held back every position it sent."
        )
    return (
        "The laptop's clock agreed with GNSS time: the promptest position arrived\n"
        f"{lag_s:.1f} s after the GPS took it."
    )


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
    lines.append(_clock_check(result.lag_s))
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
