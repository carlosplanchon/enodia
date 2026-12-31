"""Two logs of one walk, made at once with two sets of equipment, set against each other.

A map is made with one card and asked where somebody is with another, and what a walk
hears is what its card, its antennas, its firmware and its Wi-Fi daemon make of the
street. How much of an answer is theirs is nothing one log can say. Two of the same
walk can: both sets of equipment were at the same place at every moment of it, so what
the two logs differ in is the equipment's doing, or how it was asked to scan, and
nothing of the street's.

So this says of each log what it was made with, as its first scan does (`capture`),
how it scanned and what it heard, and of the two together how many decibels apart
they heard the same networks at the same moments. That is the offset of one card from
the other, which a run otherwise learns as it goes and against a map (`Calibration`),
here measured. With a map, each log is gone through as `--locate --watch` goes through
its scans, and where the two runs had somebody is set against each other second by
second, and each against a GPS where one went along.

What two logs of one card differ by is the measure of all of it. Two readings of one
network a second apart are some decibels apart on any card, and two runs fed alternate
scans of one walk are not on the same block every second
(`samples/dolores_gps/check_equipment.py`). Only what is beyond that is the equipment.

The clocks are two as well, unless one machine wrote both logs, and a clock that is
ten seconds out has the two sets fourteen metres apart at a walking pace. What both
heard says how the clocks stood: the levels they heard one network at are most alike
with the times of one log moved by as much as its clock was ahead, and less alike the
further from that they are moved (`clock_lag`).

Two cards on one laptop are the nearest two sets to hand, and one recording asks them
in turn and writes one log, with a scan for each. That is taken apart by the card
(`two_cards`), and is two logs of one walk on one clock.
"""

from __future__ import annotations

import json
import textwrap
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import pairwise
from math import ceil, floor
from statistics import mean, median
from typing import Any

from enodia.fingerprint import (
    CALIBRATION_PAIRS,
    CALIBRATION_STRONG,
    Fingerprint,
    MapSummary,
    Place,
    map_summary,
    without_walk,
)
from enodia.netlog import SCAN_FAILED_EVENT, LogRecord, number, outing_shown, shown
from enodia.reconcile import heard_at, merged_scans
from enodia.replay import (
    OFF_THE_MAP_M,
    ON_THE_MAP_M,
    ROWS,
    Compared,
    Rerun,
    RunCheck,
    RunCheckError,
    Ways,
    as_options,
    column,
    go_through,
)
from enodia.streets import distance_metres
from enodia.track import GpsTrack

# How far apart in time two readings of one network may be, one by each set, and still be
# of one moment: half of the five seconds a sweep of every channel takes, so that two cards
# sweeping so always have a pair, and three or four metres at a walking pace.
SAME_MOMENT_S = 2.5
# Two sets that scan less often than that have their readings further apart, and two cards
# that one recording asks in turn have them half a cycle apart every time: ten seconds a
# cycle where the daemon sweeps every channel for each. So a moment is as long as the set
# that scans less often needs, this share of the time from one of its scans to the next,
# which is half of it and a little for scans that do not come evenly. And no longer than
# this: on the third Dolores outing taken apart in two, the readings of one network six
# seconds apart were 10 dB from each other on average, against 5 dB a second apart, and
# their median was still where it was. At ten seconds they were 13 dB apart.
MOMENT_OF_A_SCAN = 0.6
MOMENT_MOST_S = 6.0
# Two readings of the other set that are this near to being as far from one, before it and
# after it, are as near: a log times a scan to the millisecond.
AS_NEAR_S = 0.001
# Two readings of one network count towards how far apart the cards read where they are
# strong on the mean of the two, as a run takes them that learns it (`Calibration`): a card
# that misses its faintest networks keeps of them only the readings that came out high.
STRONG_DBM = CALIBRATION_STRONG
# And this many pairs make an offset, as there.
PAIRS_TO_TELL = CALIBRATION_PAIRS
# How far apart two clocks are looked for, either way, and how finely: first every two
# seconds, within which the levels stay alike even on a bicycle, and then around the best
# of those. Ten minutes is two logs made to share that each begin their own clock at their
# first scan, and a laptop nobody has set the clock of since it was last on a network.
LAG_MOST_S = 600.0
LAG_STEP_S = 2.0
LAG_FINE_S = 0.5
# How much more alike the levels have to be at the best of them than they are at most, for
# that to be where the clocks stood: on the third Dolores outing split in two the pairs were
# 5 dB from their median there, on average, and 22 dB with a minute between the clocks
# (`samples/dolores_gps/dolores-gps-equipment.txt`). And how near the
# best the others around it are that count as it: within a second and a half either way
# they were all alike there, to a twentieth, and where the clocks stood is the middle of
# those.
LAG_CLEAR = 0.6
LAG_AS_GOOD = 1.05
# A reading this far below what makes a pair strong is in none worth having: the other of
# the pair would be as far above it, and the two that far apart are no pair. Left out of
# the search for the clocks, which goes through every reading some hundreds of times.
LAG_FAINT_DB = 10.0
# Clocks nearer than this are taken to agree. What both heard tells them apart to a
# second or so, and moving the times of a log by less than that would be moving them by
# what is in doubt.
CLOCKS_AGREE_S = 2.0
# How long an answer of a run stands for where no scan came after it. A run that is not
# scanning says nothing of where somebody is. Or for two scans of the set that scans less
# often, where that is longer: an answer stands until the next one, and one scan may fail.
HELD_S = 10.0
# The bands a card hears on, by the frequencies up to which each goes, in MHz.
BANDS = ((3000, "2.4 GHz"), (5925, "5 GHz"), (100_000, "6 GHz"))
WIDTH = 90


class CompareError(ValueError):
    """The two logs cannot be set against each other, and why."""


@dataclass(frozen=True)
class Side:
    """One of the two logs: what the report calls it, and the records of its walk.

    `card` is the interface its scans were taken with, where it is one card of a walk
    made with more: of what the recording says it was made with, that card is its own.
    """

    name: str
    records: Sequence[LogRecord]
    card: str | None = None


@dataclass(frozen=True)
class Scanning:
    """How one set of equipment scanned through the time both did."""

    scans: int
    failed: int  # times a card could not scan
    every_s: float | None  # from one scan to the next, at the median
    took_s: float | None  # how long a scan took, at the median, where the log says
    channels: float | None  # how many frequencies a scan swept, at the median, where it says
    networks: float  # how many networks a scan heard, at the median


@dataclass(frozen=True)
class Heard:
    """What one set of equipment heard through the time both scanned."""

    networks: int
    bands: Mapping[str, int]  # how many of them on each band
    alone: int  # that the other never heard
    strongest_dbm: float | None  # how strong those came in at their best, at the median


@dataclass(frozen=True)
class Levels:
    """How many decibels apart the two heard the same networks at the same moments.

    Every number is the first log's reading less the second's. `offset_db` is the median
    of the pairs that are strong enough to tell by, None from too few of them, and half
    of those pairs are between `low_db` and `high_db`.
    """

    pairs: int  # readings of one network by both within a moment of each other
    strong: int  # of them, the ones strong enough to tell by
    offset_db: float | None = None
    low_db: float = 0.0
    high_db: float = 0.0
    bands: Mapping[str, tuple[float, int]] | None = None  # by band: the offset, of how many
    within_s: float = SAME_MOMENT_S  # how far apart the two readings of a pair may be


@dataclass(frozen=True)
class Clocks:
    """How the clocks of the two logs stood to each other."""

    one_machine: bool  # both logs are of one start of one machine, and so of one clock
    lag_s: float | None  # how far ahead the second log's was, or None where nothing says
    moved: bool  # whether the times of the second log were moved by that
    one_log: bool = False  # the two are the cards of one recording


@dataclass(frozen=True)
class Between:
    """Where two runs of one walk had somebody, second by second."""

    seconds: int
    both: int  # seconds in which both had a place
    first_alone: int
    second_alone: int
    same_block: int  # of those both had one in, the ones they had the same block in
    apart_m: Sequence[float]  # and how far apart, in order, where the map has coordinates
    held_s: float = HELD_S  # how long an answer stood for with none after it

    @property
    def neither(self) -> int:
        return self.seconds - self.both - self.first_alone - self.second_alone


@dataclass(frozen=True)
class Located:
    """Each log gone through on one map as a run goes through its scans."""

    summary: MapSummary
    itself: Sequence[str]  # what the map had this walk as, before it was left out
    ways: Ways
    between: Between
    checks: tuple[RunCheck, RunCheck] | None  # each against the GPS, where there is one


@dataclass(frozen=True)
class Comparison:
    """Two logs of one walk set against each other."""

    first: Side
    second: Side
    start: datetime  # of the time both were scanning, by the first log's clock
    end: datetime
    clocks: Clocks
    scanning: tuple[Scanning, Scanning]
    heard: tuple[Heard, Heard]
    both: int  # networks that both heard
    levels: Levels
    located: Located | None = None


def band_of(frequency: int | None) -> str | None:
    """Which band a frequency is on, by its name, or None of none."""
    if frequency is None:
        return None
    return next(name for upto, name in BANDS if frequency < upto)


def _scans(records: Sequence[LogRecord]) -> list[LogRecord]:
    """The scans of a walk, one to a cycle whatever cards it had, in order."""
    return merged_scans([one for one in records if one.is_scan and one.time is not None])


@dataclass(frozen=True)
class Readings:
    """Every level one set heard a network at, in order, and when each was."""

    when: list[float]
    dbm: list[float]
    band: str | None


def readings(scans: Iterable[LogRecord]) -> dict[str, Readings]:
    """What a walk heard of each network it can tell from another, by the network's key.

    Each reading is when the card heard it, where the log says, and not when its scan was
    written (`heard_at`). A daemon lists a network it heard a while ago in the scans after
    that one too, each time a little older: those are one reading and are taken once.
    Only levels in dBm, which is what two cards are apart in.
    """
    heard: dict[str, Readings] = {}
    for scan in scans:
        for network in scan.networks:
            if not network.identified or network.signal_dbm is None:
                continue
            when = heard_at(scan, network).timestamp()
            one = heard.setdefault(network.key, Readings([], [], band_of(network.frequency)))
            if not one.when or when - one.when[-1] >= LAG_FINE_S / 2:
                one.when.append(when)
                one.dbm.append(float(network.signal_dbm))
    return heard


def _nearest(when: Sequence[float], to: float, later: bool) -> int:
    """Which of some times, in order, is nearest `to`: of two that are as near, to within
    what a log times a scan to, the later of them or the earlier."""
    at = bisect_left(when, to)
    if at == 0 or at == len(when):
        return min(at, len(when) - 1)
    before, after = to - when[at - 1], when[at] - to
    if abs(before - after) < AS_NEAR_S:
        return at if later else at - 1
    return at - 1 if before < after else at


def moment(first: Sequence[LogRecord], second: Sequence[LogRecord]) -> float:
    """How far apart two readings of one network may be, one of each of two walks' scans,
    and be of one moment: as far as the one that scans less often needs, within what a
    moment can be."""
    every = [
        median((_when(after) - _when(before)).total_seconds() for before, after in pairwise(scans))
        for scans in (first, second)
        if len(scans) > 1
    ]
    return min(max(SAME_MOMENT_S, MOMENT_OF_A_SCAN * max(every, default=0.0)), MOMENT_MOST_S)


def paired(
    first: Mapping[str, Readings],
    second: Mapping[str, Readings],
    lag_s: float = 0.0,
    within_s: float = SAME_MOMENT_S,
) -> list[tuple[float, float, str | None]]:
    """The readings of one network that the two sets took at one moment, a pair at a time:
    the first's, the second's, and the band they are on.

    Each reading of the first with the reading of the second nearest to it in time, where
    it is the nearest to that one too, and no more than `within_s` from it. So no
    reading is in two pairs, and none is paired with the one after the nearest because an
    earlier reading had that: two sets that scan in turn would then be set a scan apart
    all the way down a street, and always the same way. `lag_s` is how far ahead the
    second log's clock is taken to have been.
    """
    pairs = []
    for key, mine in first.items():
        theirs = second.get(key)
        if theirs is None:
            continue
        for at, when in enumerate(mine.when):
            other = _nearest(theirs.when, when + lag_s, later=False)
            then = theirs.when[other] - lag_s
            if abs(then - when) <= within_s and _nearest(mine.when, then, later=True) == at:
                pairs.append((mine.dbm[at], theirs.dbm[other], mine.band))
    return pairs


def strong(pairs: Iterable[tuple[float, float, str | None]]) -> list[float]:
    """How far apart the pairs are that are strong enough to tell by, the first less the
    second, in order."""
    return sorted(mine - theirs for mine, theirs, _ in pairs if (mine + theirs) / 2 >= STRONG_DBM)


def levels_of(
    pairs: Sequence[tuple[float, float, str | None]], within_s: float = SAME_MOMENT_S
) -> Levels:
    """How far apart the two sets read, from their readings of one network at one moment,
    which were no more than `within_s` apart."""
    apart = strong(pairs)
    if len(apart) < PAIRS_TO_TELL:
        return Levels(len(pairs), len(apart), within_s=within_s)
    bands = {}
    for _, name in BANDS:
        on_it = strong(one for one in pairs if one[2] == name)
        if len(on_it) >= PAIRS_TO_TELL:
            bands[name] = (median(on_it), len(on_it))
    quarter = len(apart) // 4
    return Levels(
        len(pairs),
        len(apart),
        median(apart),
        apart[quarter],
        apart[-quarter - 1],
        bands,
        within_s,
    )


def _alike(
    first: Mapping[str, Readings], second: Mapping[str, Readings], lag_s: float, within_s: float
) -> tuple[float, int]:
    """How unlike the two sets heard the same networks with the second's clock taken to be
    so far ahead: how far the strong pairs are from their own median, on average, and how
    many of them there are."""
    apart = strong(paired(first, second, lag_s, within_s))
    if not apart:
        return 0.0, 0
    middle = median(apart)
    return mean(abs(one - middle) for one in apart), len(apart)


def clock_lag(
    first: Mapping[str, Readings],
    second: Mapping[str, Readings],
    within_s: float = SAME_MOMENT_S,
) -> float | None:
    """How far ahead of the first log's clock the second's was, in seconds, by what both
    heard, or None where too little was heard by both to say. `within_s` is how far apart
    two readings of one moment may be (`moment`).

    Two sets that are carried together hear a network rise and fall together. With the
    clocks as they were, their readings of it are apart by what the cards are apart, and
    by what any two readings are. With one clock taken to be some seconds out, each
    reading is set against one from some metres on, and they are apart by what the
    street does to a level in those metres as well, which is a good deal more. So the
    lag is where the pairs are most alike, looked for every few seconds and then finely
    around the best of those.

    Where there are pairs enough to tell by and they are nowhere more alike than
    anywhere else, the two logs are not of one walk, and that is refused.
    """
    first, second = _loud(first), _loud(second)
    steps = round(LAG_MOST_S / LAG_STEP_S)
    coarse: list[tuple[float, float, int]] = []
    for step in range(-steps, steps + 1):
        unlike, many = _alike(first, second, step * LAG_STEP_S, within_s)
        coarse.append((step * LAG_STEP_S, unlike, many))
    most = max(many for _, _, many in coarse)
    if most < PAIRS_TO_TELL:
        return None
    # Of the lags that leave pairs enough: far from where the clocks stood there are few,
    # and a few can be alike by chance.
    enough = max(PAIRS_TO_TELL, most / 2)
    best, least, _ = min(
        (one for one in coarse if one[2] >= enough), key=lambda one: (one[1], abs(one[0]))
    )
    usual = median(unlike for _, unlike, many in coarse if many >= PAIRS_TO_TELL)
    if least > LAG_CLEAR * usual:
        raise CompareError(
            "the two logs heard nothing alike at any one time, with their clocks taken to be "
            f"up to {LAG_MOST_S / 60:.0f} minutes apart either way: they are not of one walk"
        )
    # Finely around it, and between the half seconds: logs made to share have their times
    # to the second, and two of those are as near to a scan before as to the one after at
    # every half second, where which of the two a reading is paired with is no measure.
    around = round(LAG_STEP_S / LAG_FINE_S)
    lags = [best + (step + 0.5) * LAG_FINE_S for step in range(-around - 1, around + 1)]
    fine = [_alike(first, second, lag, within_s)[0] for lag in lags]
    # The middle of the lags that are as good as the best of them, which the best is one
    # of by a hair: two sets that scan a second apart are as alike a second either way.
    # To the half second, which is as finely as it was looked for.
    low = high = min(range(len(lags)), key=lambda at: (fine[at], abs(lags[at])))
    as_good = fine[low] * LAG_AS_GOOD
    while low > 0 and fine[low - 1] <= as_good:
        low -= 1
    while high < len(lags) - 1 and fine[high + 1] <= as_good:
        high += 1
    return round(lags[low] + lags[high]) / 2


def _loud(heard: Mapping[str, Readings]) -> dict[str, Readings]:
    """The readings that can be in a strong pair, which are the ones the clocks are told by."""
    least = STRONG_DBM - LAG_FAINT_DB
    loud = {}
    for key, one in heard.items():
        kept = [
            (when, level) for when, level in zip(one.when, one.dbm, strict=True) if level >= least
        ]
        if kept:
            loud[key] = Readings([when for when, _ in kept], [level for _, level in kept], one.band)
    return loud


def _moved(records: Sequence[LogRecord], by_s: float) -> list[LogRecord]:
    """The records as a clock that was not `by_s` seconds ahead would have timed them."""
    by = timedelta(seconds=by_s)
    return [one if one.time is None else replace(one, time=one.time - by) for one in records]


def _one_machine(first: Sequence[LogRecord], second: Sequence[LogRecord]) -> bool:
    """Whether both logs were written through one start of one machine."""
    starts = {one.boot_id for one in first if one.boot_id}
    return any(one.boot_id in starts for one in second if one.boot_id)


def _when(scan: LogRecord) -> datetime:
    assert scan.time is not None  # `_scans` takes no other
    return scan.time


def _scanning(scans: Sequence[LogRecord], failed: int) -> Scanning:
    """How the scans of one log came, through the time both logs have scans of."""
    every = [(_when(after) - _when(before)).total_seconds() for before, after in pairwise(scans)]
    took = [one.took_ms / 1000 for one in scans if one.took_ms is not None]
    channels = [len(one.swept) for one in scans if one.swept is not None]
    networks = [
        len({network.key for network in one.networks if network.identified}) for one in scans
    ]
    return Scanning(
        len(scans),
        failed,
        median(every) if every else None,
        median(took) if took else None,
        median(channels) if channels else None,
        median(networks),
    )


def _heard(scans: Sequence[LogRecord], other: Sequence[LogRecord]) -> tuple[Heard, int]:
    """What one log heard through those scans, and how much of it the other heard in its own."""
    mine: dict[str, tuple[str | None, float | None]] = {}
    for scan in scans:
        for network in scan.networks:
            if network.identified:
                band, best = mine.get(network.key, (band_of(network.frequency), None))
                level = network.signal_dbm
                if level is not None and (best is None or level > best):
                    best = float(level)
                mine[network.key] = (band, best)
    theirs = {network.key for scan in other for network in scan.networks if network.identified}
    alone = [best for key, (_, best) in mine.items() if key not in theirs]
    levels = [best for best in alone if best is not None]
    bands = {name: sum(band == name for band, _ in mine.values()) for _, name in BANDS}
    heard = Heard(len(mine), bands, len(alone), median(levels) if levels else None)
    return heard, len(mine) - len(alone)


Answer = tuple[datetime, Place | None]


def _each_second(answers: Sequence[Answer], seconds: range, held_s: float) -> list[Place | None]:
    """Where a run had somebody at each of those seconds: by its last answer till then,
    unless that is over `held_s` old."""
    had: list[Place | None] = []
    at, last = 0, None
    for second in seconds:
        while at < len(answers) and answers[at][0].timestamp() <= second:
            last = answers[at]
            at += 1
        fresh = last is not None and second - last[0].timestamp() <= held_s
        had.append(last[1] if fresh and last is not None else None)
    return had


def _held(*runs: Sequence[Answer]) -> float:
    """How long an answer stands for with none after it: `HELD_S`, or two scans of the
    run that has them furthest apart, at the median, where that is longer."""
    every = [
        median((after - before).total_seconds() for (before, _), (after, _) in pairwise(run))
        for run in runs
        if len(run) > 1
    ]
    return max(HELD_S, 2 * max(every, default=0.0))


def between(
    first: Sequence[Answer], second: Sequence[Answer], start: datetime, end: datetime
) -> Between:
    """Where two runs of one walk had somebody at each whole second from `start` to `end`.

    By the second and not by the scan: the two sets scan when each of them does, and as
    often as each does, and a second is the same to both. Each run is taken by its last
    answer, as whoever follows it sees it.
    """
    seconds = range(ceil(start.timestamp()), floor(end.timestamp()) + 1)
    held = _held(first, second)
    both = same = first_alone = second_alone = 0
    apart = []
    for mine, theirs in zip(
        _each_second(first, seconds, held), _each_second(second, seconds, held), strict=True
    ):
        if mine is None or theirs is None:
            first_alone += theirs is None and mine is not None
            second_alone += mine is None and theirs is not None
            continue
        both += 1
        same += mine.key == theirs.key
        if mine.coordinates is not None and theirs.coordinates is not None:
            apart.append(distance_metres(*mine.coordinates, *theirs.coordinates))
    return Between(len(seconds), both, first_alone, second_alone, same, sorted(apart), held)


def locate(
    first: Side,
    second: Side,
    fingerprints: Sequence[Fingerprint],
    track: GpsTrack | None,
    ways: Ways,
    start: datetime,
    end: datetime,
) -> Located:
    """Go through each log on the map as `--locate --watch` goes through its scans, in the
    same `ways`, and set where the two runs had somebody against each other, and each
    against the GPS where there is a `track` of one.

    On the map as if this walk had never been added to it, by either log: a scan of the
    second would find the first's of the same moment there, taken a metre away.
    """
    rest, itself = without_walk(fingerprints, first.records)
    rest, also = without_walk(rest, second.records)
    names = tuple(sorted({*itself, *also}))
    if names and not rest:
        raise RunCheckError(
            "the map holds nothing but this walk, and each scan would find itself. It takes "
            "another outing to see where a run has you with each"
        )
    said: list[list[Answer]] = []
    checks = []
    for side in (first, second):
        rerun = Rerun(
            rest,
            side.records,
            track,
            travel=ways.travel,
            paced=ways.paced,
            sequence=ways.sequence,
            by_signal=ways.by_signal,
            by_rarity=ways.by_rarity,
            along=ways.along,
        )
        steps = zip(rerun.cycles, go_through(rerun.run, rerun.cycles), strict=True)
        answers = [(scan, step.shown) for scan, step in steps if step is not None]
        said.append(
            [(_when(scan), None if shown is None else shown.place) for scan, shown in answers]
        )
        if rerun.beside is not None and rerun.blocks is not None:
            checks.append(rerun.blocks.check(answers, rerun.beside, went=rerun.run.went))
    return Located(
        map_summary(rest),
        names,
        ways,
        between(said[0], said[1], start, end),
        (checks[0], checks[1]) if len(checks) == 2 else None,
    )


def compare_logs(
    first: Side,
    second: Side,
    fingerprints: Sequence[Fingerprint] | None = None,
    track: GpsTrack | None = None,
    ways: Ways | None = None,
    one_log: bool = False,
) -> Comparison:
    """Set two logs of one walk against each other, and with `fingerprints` where a run on
    that map has somebody with each, in `ways` (as by default without them).

    The first log's clock is the one both are read by: where what both heard says the
    second's was ahead of it or behind, by more than that can be told to, the times of
    the second are moved. Not where one machine wrote both, nor where the two are the
    cards of one recording (`one_log`, as `two_cards` makes them), which are on one
    clock. The GPS of a `track` is lined up with each as `--locate LOG --gps` lines it up.
    """
    scans = [_scans(first.records), _scans(second.records)]
    for side, taken in zip((first, second), scans, strict=True):
        if not taken:
            raise CompareError(f"{shown(side.name)}: no timestamped scans found")
    within = moment(*scans)
    one_machine = one_log or _one_machine(first.records, second.records)
    lag = 0.0 if one_machine else clock_lag(readings(scans[0]), readings(scans[1]), within)
    moved = lag is not None and abs(lag) > CLOCKS_AGREE_S
    if lag is not None and moved:
        second = replace(second, records=_moved(second.records, lag))
        scans[1] = _scans(second.records)
    start = max(_when(taken[0]) for taken in scans)
    end = min(_when(taken[-1]) for taken in scans)
    if end <= start:
        raise CompareError(
            "the two logs have no time in common: by their clocks one ended before the other "
            "began, and nothing both heard says the clocks were wrong by so much"
        )
    common = [[one for one in taken if start <= _when(one) <= end] for taken in scans]
    failed = [
        sum(
            one.event == SCAN_FAILED_EVENT and one.time is not None and start <= one.time <= end
            for one in side.records
        )
        for side in (first, second)
    ]
    mine, both = _heard(common[0], common[1])
    theirs, _ = _heard(common[1], common[0])
    located = None
    if fingerprints is not None:
        located = locate(first, second, fingerprints, track, ways or Ways(), start, end)
    return Comparison(
        first,
        second,
        start,
        end,
        Clocks(one_machine, lag, moved, one_log),
        (_scanning(common[0], failed[0]), _scanning(common[1], failed[1])),
        (mine, theirs),
        both,
        levels_of(paired(readings(scans[0]), readings(scans[1]), within_s=within), within),
        located,
    )


def two_cards(name: str, records: Sequence[LogRecord]) -> tuple[Side, Side]:
    """A walk made with two cards on one laptop, as two logs of it with a card each.

    One recording asks its cards in turn and writes a scan for each, under its
    `interface`, in the order this has them. Each side has what its card wrote and
    whatever of the walk is no card's. What recorded the walk is said once, in a scan of
    whichever card was asked first, and describes them all: the other is told it too, in
    its scan after that one.
    """
    cards = list(dict.fromkeys(one.interface for one in records if one.is_scan and one.interface))
    if len(cards) != 2:
        with_what = (
            f"{len(cards)} cards ({', '.join(shown(card) for card in cards)}), and it is two "
            "that are set against each other"
            if len(cards) > 2
            else f"one card, {shown(cards[0])}"
            if cards
            else "no card that its scans name"
        )
        raise CompareError(
            f"{shown(name)}: its walk was made with {with_what}. --compare takes one log of "
            "a walk made with two cards, or two logs of one walk"
        )
    sides = []
    for card in cards:
        mine: list[LogRecord] = []
        said = None  # what a scan of the other card says recorded both, until this one has it
        for one in records:
            if one.interface not in (None, card):
                said = one.capture if one.is_scan and one.capture is not None else said
                continue
            if one.is_scan and one.interface == card:
                if one.capture is None and said is not None:
                    one = replace(one, capture=said)
                said = None
            mine.append(one)
        sides.append(Side(f"{name}, {card}", mine, card))
    return sides[0], sides[1]


# --- What each was made with, as its log says ------------------------------------

LABEL = 11  # the widest of the words a line of it begins with, and the space after
UNIT = "unit"  # the one with the name that a card goes by
# What a card says of itself in a word each, and what a daemon does with what it is asked.
CARD = ("driver", "id", "bus", "subsystem_id", "revision", "driver_version", "firmware", "daemon")
SWEEPS = {
    True: ", which sweeps the channels it is asked for",
    False: ", which sweeps every channel whatever it is asked for",
}
UNSAID = (
    "nothing in its log says: it was written by Enodia 0.14.0 or earlier, or made to share "
    "without --keep-equipment"
)


def _word(value: Any) -> str | None:
    """A word of what a log says of its equipment, as it can be printed, or None of what
    is no word: whoever wrote the file wrote that too."""
    return shown(value) if isinstance(value, str) and value else None


def _antennas(said: Any) -> str | None:
    """The antennas of a card in words, from the four numbers the kernel has of them, each
    with one bit to an antenna."""
    if not isinstance(said, dict):
        return None
    have = [said.get(key) for key in ("available_rx", "available_tx", "rx", "tx")]
    there, sending, used, used_sending = (
        one.bit_count() if type(one) is int and one >= 0 else None for one in have
    )
    if there is None or sending is None:
        return None
    words = f"{there} to receive with and {sending} to send with"
    if used is not None and used_sending is not None and (used, used_sending) != (there, sending):
        words += f", set to use {used} and {used_sending}"
    return words


def _which_card(radio: Mapping[str, Any]) -> str | None:
    """Which card one is, by its driver and its number, or None where the log says neither."""
    said = [_word(radio.get(key)) for key in ("driver", "id")]
    return " ".join(one for one in said if one is not None) or None


def _card(radio: Mapping[str, Any]) -> list[tuple[str, str]]:
    """One card as a log describes it (`provenance.radios`), a line to each thing said."""
    said = {key: _word(radio.get(key)) for key in CARD}
    parts = [(_which_card(radio) or "not said") + (f" on {said['bus']}" if said["bus"] else "")]
    parts += [
        f"{words} {said[key]}"
        for key, words in (
            ("subsystem_id", "variant"),
            ("revision", "revision"),
            ("driver_version", "driver"),
        )
        if said[key] is not None
    ]
    rows = [("card", ", ".join(parts))]
    unit = _word(radio.get("unit"))
    if unit is not None:
        rows.append((UNIT, unit))
    if said["firmware"] is not None:
        rows.append(("firmware", said["firmware"]))
    antennas = _antennas(radio.get("antennas"))
    if antennas is not None:
        rows.append(("antennas", antennas))
    if said["daemon"] is not None:
        takes = radio.get("takes_frequencies")
        how = SWEEPS[takes] if isinstance(takes, bool) else ""
        rows.append(("daemon", said["daemon"] + how))
    return rows


def asked_for(capture: Mapping[str, Any]) -> str | None:
    """How a recording was asked to scan, in the options of the command for it."""
    words = []
    if capture.get("sweep") in ("busy", "all"):
        words.append(f"--sweep {capture['sweep']}")
    interval = number(capture.get("requested_interval_s"))
    if interval is not None:
        words.append(f"--interval {interval:g}")
    if capture.get("fresh") is False:
        words.append("--no-fresh")
    return " ".join(words) or None


def _captures(records: Sequence[LogRecord]) -> list[tuple[int, Mapping[str, Any]]]:
    """What the scans of a walk say recorded it, each with which scan of the walk says it,
    counted from one."""
    return [(at, one.capture) for at, one in enumerate(_scans(records), 1) if one.capture]


def _radios(capture: Mapping[str, Any], card: str | None) -> Sequence[Mapping[str, Any]]:
    """The cards a recording describes: of one made with more than the `card` of a side,
    that one alone. Where it is not among them there is none, and the ones it does describe
    are not it. A card with no name to it, which might be any, is left for the reader."""
    radios = capture.get("radios")
    described = [one for one in radios if isinstance(one, dict)] if isinstance(radios, list) else []
    if card is None:
        return described
    own = [one for one in described if one.get("interface") == card]
    return own or [one for one in described if _word(one.get("interface")) is None]


def _of_the_card(capture: Mapping[str, Any], card: str | None) -> list[tuple[str, str]]:
    """What a recording says of its cards, or of the `card` of a side, a line to each thing."""
    radios = _radios(capture, card)
    if radios:
        return [row for radio in radios for row in _card(radio)]
    cards = capture.get("wifi_cards")
    if capture.get("radios") or not isinstance(cards, list):
        return []
    # All that a log written by Enodia 0.15.0 or earlier has of a card, and it does not
    # say which is whose. Of two cards that make one line, it is not known of which.
    if card is not None and len(cards) < 2:
        return []
    return [("card", one) for card in cards if (one := _word(card)) is not None]


def made_with(side: Side) -> list[tuple[str, str]]:
    """What a walk was made with, as the first of its scans to say so does, a line to each
    thing: what it is, and what the log says of it. Nothing where no scan says.

    A walk that was asked to scan otherwise on the way says from which scan, and how, and
    so does one that went on with other cards.
    """
    said = _captures(side.records)
    if not said:
        return []
    _, capture = said[0]
    rows: list[tuple[str, str]] = []
    # The cards as the one before had them: none of them where it had a line to a card, which
    # says less of the same one.
    before: Sequence[Mapping[str, Any]] | None = None
    for at, one in said:
        now, radios = _of_the_card(one, side.card), _radios(one, side.card)
        if not now:
            continue
        if before is None or (before and not _same_cards(radios, before)):
            (label, words), *rest = now
            rows += [(label, words if before is None else f"from its scan {at}, {words}"), *rest]
        before = radios
    if side.card is not None and before is None:
        rows.append(("card", "its log does not say which"))
    system = [_word(capture.get("os"))]
    kernel = _word(capture.get("kernel"))
    system.append(None if kernel is None else f"kernel {kernel}")
    for name, key in (("Enodia", "enodia_version"), ("ifpeek", "ifpeek_version")):
        version = _word(capture.get(key))
        system.append(None if version is None else f"{name} {version}")
    if any(system):
        rows.append(("system", ", ".join(one for one in system if one is not None)))
    asked = asked_for(capture)
    if asked is not None:
        rows.append(("asked for", asked))
    for at, later in said[1:]:
        other = asked_for(later)
        if other is not None and other != asked:
            rows.append(("", f"and from its scan {at}, {other}"))
            asked = other
    for label, key in (("equipment", "equipment"), ("walked by", "walker")):
        words = _word(capture.get(key))
        if words is not None:
            rows.append((label, words))
    return rows


def _same_cards(now: Sequence[Mapping[str, Any]], before: Sequence[Mapping[str, Any]]) -> bool:
    """Whether two runs of a walk describe the same cards. One of an Enodia that named none
    says all of a card but which unit it is, and what it does not say is no difference."""
    named = all("unit" in radio for radio in (*now, *before))
    one, other = (
        [row for radio in radios for row in _card(radio) if named or row[0] != UNIT]
        for radios in (now, before)
    )
    return one == other


def recorded_with(captures: Iterable[Mapping[str, Any]]) -> str | None:
    """What a walk was recorded with, in a line: each card it had, with its firmware, and what
    its owner had to say of it. None where the walk says nothing of that.

    `captures` are what each run of it said (`capture`), in order. A card that came in on the
    way, or that took the place of another, is one more. One that an Enodia with no names for
    the cards began the walk with is not, where a later one went on with it and named it.
    """
    said: list[tuple[str | None, bool]] = []  # each with whether that is all there is to say
    named = set()
    for capture in captures:
        radios = _radios(capture, None)
        for radio in radios:
            card, unit = _which_card(radio) or "a card", _word(radio.get("unit"))
            firmware = _word(radio.get("firmware"))
            runs = "" if firmware is None else f" with firmware {firmware}"
            if unit is not None:
                named.add(card + runs)
                card += f" ({unit})"
            said.append((card + runs, "unit" in radio))
        if not radios:
            said += [(words, True) for _, words in _of_the_card(capture, None)]
        said.append((_word(capture.get("equipment")), True))
    once = dict.fromkeys(
        words for words, whole in said if words is not None and (whole or words not in named)
    )
    return ", ".join(once) or None


# What two recordings can differ in, by the words a report has for it and where each
# says it: of each card, or of the recording.
THE_CARD, WHICH_UNIT = "the card", "the card itself (two of one model)"
OF_A_CARD = (
    (THE_CARD, ("driver", "id")),
    ("whose variant of it", ("subsystem_id", "revision")),
    ("the firmware", ("firmware",)),
    ("the antennas", ("antennas",)),
    ("the daemon", ("daemon", "takes_frequencies")),
)
OF_A_RECORDING = (
    ("the kernel", ("kernel",)),
    ("the system", ("os",)),
    ("Enodia", ("enodia_version", "git_commit", "git_dirty")),
    ("ifpeek", ("ifpeek_version",)),
)


def differences(first: Side, second: Side) -> list[str] | None:
    """What the two recordings say differently of themselves, in the words a report has
    for each, or None unless both say what they were made with.

    How they were asked to scan is the last of them, where it is one, and it is no
    part of the equipment: what follows it in a report is of both.
    """
    mine, theirs = _captures(first.records), _captures(second.records)
    if not mine or not theirs:
        return None
    one, other = mine[0][1], theirs[0][1]
    ours, others = _all_radios(first), _all_radios(second)
    differ = []
    if ours and others:  # what one of them does not say is no difference
        differ = [words for words, keys in OF_A_CARD if _each(ours, keys) != _each(others, keys)]
        # Of two that are not of one model, that they are two goes without saying.
        if THE_CARD not in differ and _two_units(ours, others):
            differ.insert(0, WHICH_UNIT)
    differ += [
        words
        for words, keys in OF_A_RECORDING
        if [_plain(one.get(key)) for key in keys] != [_plain(other.get(key)) for key in keys]
    ]
    if asked_for(one) != asked_for(other):
        differ.append(ASKED)
    return differ


ASKED = "how they were asked to scan"


def _two_units(ours: Iterable[Mapping[str, Any]], others: Iterable[Mapping[str, Any]]) -> bool:
    """Whether two sides had each a card of its own of one model, by the names the cards go
    by. Of a card with no name nobody can tell which it was, and it is not said to be another."""
    mine, theirs = ({_word(radio.get("unit")) for radio in radios} for radios in (ours, others))
    return None not in mine | theirs and mine != theirs


def _each(radios: Sequence[Mapping[str, Any]], keys: Sequence[str]) -> set[str]:
    """What some cards say of one thing, as a set to be held against that of others: two
    cards under one daemon are under the same as one that is. In the words of JSON, since
    whoever wrote the file wrote that too, and a set takes no list."""
    return {json.dumps([radio.get(key) for key in keys], sort_keys=True) for radio in radios}


def _all_radios(side: Side) -> list[Mapping[str, Any]]:
    """Every card a side was made with, as often as its log describes it."""
    return [
        radio for _, capture in _captures(side.records) for radio in _radios(capture, side.card)
    ]


def _plain(value: Any) -> Any:
    """Something a log says, as it can be set against what another says: a table of the
    antennas by its numbers."""
    return tuple(sorted(value.items())) if isinstance(value, dict) else value


# --- The report ------------------------------------------------------------------


def _span(seconds: float) -> str:
    """How long both were scanning for, to the second."""
    minutes, left = divmod(round(seconds), 60)
    return f"{minutes} min {left} s" if minutes else f"{left} s"


def _fill(words: str, indent: str = "  ") -> str:
    return textwrap.fill(
        words, WIDTH, initial_indent=indent, subsequent_indent=indent, break_on_hyphens=False
    )


def _row(label: str, one: str, other: str = "") -> str:
    return f"  {label:<34}{one:>18}{other:>18}".rstrip()


def _or_dash(value: float | None, as_said: str) -> str:
    return "-" if value is None else as_said.format(value)


def listed(words: Sequence[str]) -> str:
    """Some words as the list that a sentence has of them."""
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _clocks(clocks: Clocks) -> str:
    """How the two clocks stood, and what was done about it."""
    lag = clocks.lag_s
    if clocks.one_log:
        return "One recording wrote both, a scan of each card in turn, so they are on one clock."
    if clocks.one_machine:
        return "One machine wrote both, so their times are on one clock."
    if lag is None:
        return (
            "Too little was heard by both to check one clock against the other, so the "
            "times of each are taken as its log has them."
        )
    if not clocks.moved:
        return (
            f"By what both heard, their clocks were within {CLOCKS_AGREE_S:g} s of each "
            "other, and the times of each are taken as its log has them."
        )
    return (
        f"By what both heard, the clock of B was {abs(lag):g} s "
        f"{'ahead of' if lag > 0 else 'behind'} that of A: that is how the levels they "
        f"heard the same networks at are most alike. The times of B are read as "
        f"{abs(lag):g} s {'earlier' if lag > 0 else 'later'} than its log has them."
    )


def _made_with(found: Comparison) -> list[str]:
    lines = ["What each was made with, as its log says"]
    for letter, side in (("A", found.first), ("B", found.second)):
        rows = made_with(side) or [("", UNSAID)]
        for at, (label, said) in enumerate(rows):
            lead = f"  {letter if at == 0 else ' '}  " + (f"{label:<{LABEL}}" if label else "")
            lines.append(
                textwrap.fill(
                    said,
                    WIDTH,
                    initial_indent=lead,
                    subsequent_indent=" " * len(lead),
                    break_on_hyphens=False,
                )
            )
    differ = differences(found.first, found.second)
    if differ is not None:
        of_them = [one for one in differ if one != ASKED]
        told = (
            f"By their logs the two differ in {listed(of_them)}."
            if of_them
            else "Their logs say the same of the equipment of both."
        )
        if not (_all_radios(found.first) and _all_radios(found.second)):
            told = (
                f"{told} " if of_them else ""
            ) + "Not both logs describe the card, so whether it is another they do not tell."
        if ASKED in differ:
            told += (
                " And they were not asked to scan alike, so what follows is of that as well "
                "as of the equipment."
            )
        lines.append(_fill(told))
    return lines


def _scanned(found: Comparison) -> list[str]:
    mine, theirs = found.scanning
    rows = [
        ("scans", f"{mine.scans:,}", f"{theirs.scans:,}"),
        ("a scan every", _or_dash(mine.every_s, "{:.1f} s"), _or_dash(theirs.every_s, "{:.1f} s")),
        ("a scan took", _or_dash(mine.took_s, "{:.1f} s"), _or_dash(theirs.took_s, "{:.1f} s")),
        (
            "channels swept by a scan",
            _or_dash(mine.channels, "{:.0f}"),
            _or_dash(theirs.channels, "{:.0f}"),
        ),
        ("networks heard by a scan", f"{mine.networks:.0f}", f"{theirs.networks:.0f}"),
    ]
    if mine.failed or theirs.failed:
        rows.append(("times a card could not scan", f"{mine.failed:,}", f"{theirs.failed:,}"))
    return [
        "How each scanned, through the time both did",
        _row("", "A", "B"),
        *(_row(*row) for row in rows),
        _fill(
            "Every one but the first at the median: half the scans were under it. A dash "
            "is what a log does not say."
        ),
    ]


def _heard_by(found: Comparison) -> list[str]:
    mine, theirs = found.heard
    rows: list[tuple[str, ...]] = [("networks", f"{mine.networks:,}", f"{theirs.networks:,}")]
    rows += [
        (f"  on {name}", f"{mine.bands.get(name, 0):,}", f"{theirs.bands.get(name, 0):,}")
        for _, name in BANDS
        if mine.bands.get(name) or theirs.bands.get(name)
    ]
    rows += [
        ("that the other never heard", f"{mine.alone:,}", f"{theirs.alone:,}"),
        (
            "  at their strongest, median",
            _or_dash(mine.strongest_dbm, "{:.0f} dBm"),
            _or_dash(theirs.strongest_dbm, "{:.0f} dBm"),
        ),
        ("that both heard", f"{found.both:,}"),
    ]
    return ["What each heard in that time", _row("", "A", "B"), *(_row(*row) for row in rows)]


def _levels(levels: Levels) -> list[str]:
    lines = ["How strongly they heard the same networks"]
    what = (
        f"a reading by each of one network, no more than {levels.within_s:g} s apart, and "
        f"{STRONG_DBM:g} dBm or more on the mean of the two"
    )
    offset = levels.offset_db
    if offset is None:
        lines.append(
            _fill(
                f"Too little to say how far apart they read: {levels.strong:,} pairs, "
                f"and it takes {PAIRS_TO_TELL}. A pair is {what}."
            )
        )
        return lines
    read = (
        "A and B read the same"
        if offset == 0
        else f"A read {abs(offset):g} dB {'above' if offset > 0 else 'below'} B"
    )
    lines.append(
        _fill(
            f"{read}, at the median of {levels.strong:,} pairs: {what}. Half of the pairs "
            f"were between {levels.low_db:+g} and {levels.high_db:+g} dB, A less B."
        )
    )
    bands = levels.bands or {}
    if len(bands) > 1:
        each = ", ".join(
            f"{name} {apart:+g} dB ({many:,} pairs)" for name, (apart, many) in bands.items()
        )
        lines.append(_fill(f"By band: {each}."))
    if offset:
        lines.append(
            _fill(
                f"What that costs a map made with one and walked with the other is for "
                f"--check-map to say: --card-offset {-offset:g} hears a map as B hears one "
                f"made with A, and --card-offset {offset:g} as A hears one made with B."
            )
        )
    return lines


def _on_the_map(check: RunCheck) -> list[Compared]:
    return [one for one in check.compared if one.on_map]


def _off_it(check: RunCheck) -> str:
    """How many of the scans taken off the map were given a place all the same."""
    off = [one for one in check.compared if one.off_map]
    placed = sum(one.shown is not None for one in off)
    return f"{placed} of {len(off)}" if off else "-"


def _located(located: Located) -> list[str]:
    lines = ["Where a run had you with each", _fill(located.summary.describe())]
    if located.itself:
        names = " and ".join(map(outing_shown, located.itself))
        lines.append(
            _fill(
                f"This walk is in the map too, as {names}, and was "
                "left out of it: each scan would have found itself, or the other log's."
            )
        )
    options = as_options(located.ways)
    lines.append(
        _fill(
            "Each log gone through as --locate --watch goes through its scans"
            + (f", with {options}." if options else ".")
        )
    )
    told = located.between
    seconds = (
        f"Second by second through the time both scanned, each by its last answer unless "
        f"that was over {told.held_s:g} s old: both had you somewhere in {told.both:,} of the "
        f"{told.seconds:,} seconds, A alone in {told.first_alone:,}, B alone in "
        f"{told.second_alone:,} and neither in {told.neither:,}."
    )
    if told.both:
        seconds += (
            f" Where both did, they had you on the same block in {told.same_block:,} "
            f"({told.same_block / told.both:.0%})"
        )
        apart = told.apart_m
        if apart:
            seconds += (
                f", and {median(apart):.0f} m apart at the median, within "
                f"{apart[int(0.9 * len(apart))]:.0f} m nine times in ten"
            )
        seconds += "."
    lines += ["", _fill(seconds)]
    if located.checks is None:
        return lines
    mine, theirs = located.checks
    lines += ["", "  Against the GPS, the scans taken on the map:", _row("", "A", "B")]
    lines += [
        _row(label, one, other)
        for label, one, other in zip(
            ROWS,
            column(_on_the_map(mine), on_map=True),
            column(_on_the_map(theirs), on_map=True),
            strict=True,
        )
    ]
    lines.append(_row("given a place off the map", _off_it(mine), _off_it(theirs)))
    meant = (
        f"On the map is within {ON_THE_MAP_M:g} m of a block it has, by the GPS, and off it "
        f"is over {OFF_THE_MAP_M:g} m from every one, where the right answer is no place at "
        f"all. The right block is one the GPS was within {ON_THE_MAP_M:g} m of, and an error "
        "is the straight line from where the GPS was to where the run had you."
    )
    lines += ["", _fill(meant)]
    # In the words `--locate LOG --gps` has for it, where the two logs are a walk's and
    # the GPS's.
    how = (
        f"the scans of both were {mine.timed}"
        if mine.timed == theirs.timed
        else f"the scans of A were {mine.timed}, and those of B {theirs.timed}"
    )
    lines.append(_fill(f"Against the log of the GPS, {how}."))
    return lines


def format_comparison(found: Comparison) -> str:
    """Human-readable account of two logs of one walk set against each other."""
    both = (found.end - found.start).total_seconds()
    lines = [
        _fill(
            f"{'The two cards' if found.clocks.one_log else 'Two logs'} of one walk, both "
            f"scanning for {_span(both)} of it, from {found.start.strftime('%H:%M:%S')} to "
            f"{found.end.strftime('%H:%M:%S')} on {found.start.strftime('%Y-%m-%d')}:",
            "",
        ),
        f"  A  {shown(found.first.name)}",
        f"  B  {shown(found.second.name)}",
        _fill(_clocks(found.clocks), ""),
        "",
        *_made_with(found),
        "",
        *_scanned(found),
        "",
        *_heard_by(found),
        "",
        *_levels(found.levels),
    ]
    if found.located is not None:
        lines += ["", *_located(found.located)]
    return "\n".join(lines)
