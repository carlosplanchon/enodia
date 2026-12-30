"""What two maps do not have alike, walk by walk and down to a corner that was noted at two times.

There are two maps as soon as somebody copies one: a backup, the one on the other laptop, the one
that was given to a friend who has been adding to it since. What `diff` makes of two of those is
no use to anybody. With one time of a notebook put right, all of the two thousand lines of its
walk are other lines, since each of them names what it was placed by.

So this goes by walks, and scan by scan in the ones that both have: how many are in two places, how
far apart, and how that came about. A map does not keep the notebook that a walk was placed by, but
where each scan is was worked out from it and can be worked back (`corners_noted`), so the two
notebooks are set side by side with neither of them at hand. And where they have a corner at two
times, each of those is set against the pace of the walk and against what other walks heard there
(`enodia.corners`), which as a rule says which of the two was right.

Nothing is written. It says what `--map-merge` would make of the two and why, for whoever was going
to put them together, and which of them has it right is still for somebody to say (`--replace`).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import isfinite
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

from enodia.blame import SAME_PLACE_M, called_short, during, filled, in_columns
from enodia.compare import listed
from enodia.corners import CornersChecked, Misnoted, check_points
from enodia.fingerprint import Fingerprint, Place, Row, map_rows, namings, never_alike
from enodia.merge import (
    NAMED,
    NO_REASON,
    StreetsMerged,
    WalkMerged,
    Ways,
    read_as,
    some_of,
    streets_merged,
    walks_merged,
    why_those,
)
from enodia.netlog import counted, how_long, shown
from enodia.placings import (
    Placed,
    Scan,
    a_map,
    by_walk,
    each_scan,
    how_many,
    once_each,
    placed_otherwise,
    prints_of,
    sources_of,
    when_of,
)
from enodia.reconcile import Waypoint, distance_metres, folded, is_stop
from enodia.same import ANOTHER_PLACE_M, SAME_CORNER_M, ends_of
from enodia.sources import FileRead, Placing, Source, file_called, spans, times_over

# Which block of its notebook a fingerprint is on is the last of what its walk is called.
LEG = re.compile(r"#(\d+)$")
# A map has four decimals of the share of its block that a scan had gone down.
ROUNDED = 0.00005
# And six of where it was, which is no further than this from there, in metres.
ROUNDED_M = 0.08
# And a moment is worked out no nearer than this, in seconds.
WORKED_OUT_S = 0.002
# Two notebooks have a corner at two times where those are further apart than this, with what
# either may be off by. A watch shows no less than a second.
ANOTHER_TIME_S = 0.5
# What two are apart by for no reason but what a map leaves out goes unsaid up to here, in seconds
# or in metres.
AS_GOOD_AS_NONE = 1.5


# --- The notebook of a walk, out of a map ---------------------------------------


@dataclass(frozen=True)
class CornerNoted:
    """A corner of the notebook that a walk was placed by, as far as a map says it."""

    name: str
    when: datetime | None  # when it was noted, where that can be told
    doubt_s: float = 0.0
    where: tuple[float, float] | None = None
    # How far from there it may be, for what a map leaves out of where the scans were.
    doubt_m: float = 0.0
    # And how far from its nearest scan that is, which it was carried straight on from.
    carried_m: float = 0.0


# A notebook, or as much of one as a map says: each corner by which of its crossings it is,
# counted from nought. The ones of a block with too little on it to say when it was are not there.
Noted = Mapping[int, CornerNoted]


def corners_noted(prints: Iterable[Fingerprint]) -> dict[int, CornerNoted]:
    """The notebook that some fingerprints of a walk were placed by, out of where they are.

    By the clock a scan is as far down its block as the share that had gone by of the time from
    one corner to the other, so two of them say when each of the two was noted. By the networks
    (`--pace movement`) that is so of the first and of the last on the block, and those are the
    ones that are asked. Out of maps of the three outings of Dolores, by the one or by the other,
    came the 129 corners of their notebooks, each at the very second that it was noted.

    A corner is where one block ends and the next begins, and the two have to say the same of it.
    Those of a walk placed by a GPS do not, nor do the ones of a map that something else made,
    where what goes by the number of one block may be on several, and then none of them says
    anything.
    """
    legs: dict[int, list[Fingerprint]] = {}
    for one in prints:
        leg = leg_of(one)
        if leg is not None and one.time is not None:
            legs.setdefault(leg, []).append(one)
    said: dict[int, list[CornerNoted]] = {}
    for leg, some in legs.items():
        if len({one.place.key for one in some}) > 1:
            return {}
        both = _both_ends(sorted(some, key=lambda one: when_of(one.time)))
        for at, corner in enumerate(both or (), leg):
            said.setdefault(at, []).append(corner)
    corners = {}
    for at, each in sorted(said.items()):
        found = _the_one(each)
        if found is None:
            return {}
        corners[at] = found
    return corners


def leg_of(one: Fingerprint) -> int | None:
    """Which block of its notebook a fingerprint is on, counted from nought."""
    leg = LEG.search(one.as_written.walk)
    return None if leg is None else int(leg[1])


def _both_ends(some: Sequence[Fingerprint]) -> tuple[CornerNoted, CornerNoted] | None:
    """The corners of a block, the one that was passed first and the other, given the scans on it
    in the order they were taken. None where they do not say when it was."""
    first, last = some[0], some[-1]
    start, end = _where_each([one.place for one in some])
    if is_stop(*first.place.stretch):  # all of it at the corner, and nothing says since when
        return start, end
    gone = last.place.fraction - first.place.fraction
    if not gone or first.time is None or last.time is None:
        return None
    # How long it took from the end that a map has first to the other, and less than nought where
    # it was walked from the other.
    whole = (last.time - first.time).total_seconds() / gone
    if not whole:
        return None
    doubt = abs(whole) * (2 * ROUNDED / abs(gone) + ROUNDED) + WORKED_OUT_S
    began = first.time - timedelta(seconds=first.place.fraction * whole)
    start = replace(start, when=_to_the_second(began, doubt), doubt_s=doubt)
    ended = began + timedelta(seconds=whole)
    end = replace(end, when=_to_the_second(ended, doubt), doubt_s=doubt)
    return (start, end) if whole > 0 else (end, start)


def _where_each(places: Sequence[Place]) -> Iterator[CornerNoted]:
    """The two corners of a block, each where the scans on it have it, as far as they say.

    Two scans a step apart have the far end of a block at as many times what a map leaves out of
    the place of each as there are such steps to it. Where all the rest of a walk is in the first
    half a metre of a block, for a corner that was taken for one of the day after, that corner came
    7 m from where it is.
    """
    ends = ends_of(places)
    long = distance_metres(*ends[0].where, *ends[1].where) if ends[0] and ends[1] else 0.0
    for name, there in zip(places[0].stretch, ends, strict=True):
        if there is None or there.within:
            yield CornerNoted(name, None)
            continue
        yield CornerNoted(
            name,
            None,
            where=there.where,
            doubt_m=(1 + 2 * there.far) * (ROUNDED_M + ROUNDED * long),
            carried_m=min(
                distance_metres(*there.where, *place.coordinates)
                for place in places
                if place.coordinates
            ),
        )


def _to_the_second(when: datetime, doubt: float) -> datetime:
    """A moment as a notebook has it, which is a whole second, unless it is too far from one: a
    press of a button is at whatever the log has it at."""
    whole = (when + timedelta(seconds=0.5)).replace(microsecond=0)
    return whole if abs((when - whole).total_seconds()) <= doubt else when


def _the_one(said: Sequence[CornerNoted]) -> CornerNoted | None:
    """A corner as the block before it and the one after it have it, or None where the two have
    another each."""
    if len({folded(one.name) for one in said}) > 1:
        return None
    timed = sorted((one for one in said if one.when is not None), key=lambda one: one.doubt_s)
    if len(timed) > 1 and _is_late(timed[0], timed[1], 0.0):
        return None
    found = sorted((one for one in said if one.where is not None), key=lambda one: one.carried_m)
    there = found[0] if found else said[0]
    if not timed:
        return there
    return replace(timed[0], where=there.where, doubt_m=there.doubt_m, carried_m=there.carried_m)


def _is_late(one: CornerNoted, other: CornerNoted, by_more_than: float) -> bool:
    """Whether two that say when a corner was noted say two times."""
    late = seconds_later(one, other)
    return late is not None and abs(late) > by_more_than + one.doubt_s + other.doubt_s


def seconds_later(one: CornerNoted, other: CornerNoted) -> float | None:
    """How many seconds later than the one the other was noted, or None where one does not say."""
    if one.when is None or other.when is None:
        return None
    return (other.when - one.when).total_seconds()


# --- Two notebooks of one walk --------------------------------------------------


class CornerPair(NamedTuple):
    """A corner in two notebooks of one walk."""

    at: tuple[int, int]  # which crossing it is of each
    ours: CornerNoted
    theirs: CornerNoted

    @property
    def later_s(self) -> float:
        """How much later the second of the two has it."""
        return seconds_later(self.ours, self.theirs) or 0.0

    @property
    def apart_m(self) -> float | None:
        if self.ours.where is None or self.theirs.where is None:
            return None
        return distance_metres(*self.ours.where, *self.theirs.where)

    @property
    def doubt_m(self) -> float:
        """How far apart one corner may be in the two for what a map leaves out."""
        return self.ours.doubt_m + self.theirs.doubt_m

    @property
    def doubt_s(self) -> float:
        """And how many seconds later in the one than in the other."""
        return self.ours.doubt_s + self.theirs.doubt_s


class Fits(NamedTuple):
    """Which of the two times of a corner fits the rest of its walk, and what is said of that."""

    which: int | None  # nought for that of the first notebook, one for the second's, or neither
    off: Misnoted | None  # what is said of the one that does not, where it is said of it alone


@dataclass(frozen=True)
class CornersCompared:
    """The corners of two notebooks of one walk, each next to the one that it is in the other."""

    both: int  # how many the two have
    late: tuple[CornerPair, ...] = ()  # those that they have at two times
    moved: tuple[CornerPair, ...] = ()  # in two places
    renamed: tuple[CornerPair, ...] = ()  # and by two names
    another: tuple[CornerPair, ...] = ()  # what each has at a time, where that is two corners
    # The ones that only the first has, and that only the second does, where the other says that
    # the walk went past there. Where it says nothing of the walk is told by the scans it lacks.
    only: tuple[tuple[CornerNoted, ...], tuple[CornerNoted, ...]] = ((), ())
    # Which of the two times of each of the `late` ones fits, or None where nothing tells.
    fits: tuple[Fits | None, ...] = ()
    outings: tuple[str, ...] = ()  # the other walks that had a say in it
    # How many seconds off a corner has to be for that to show, where it was asked.
    shows_s: float | None = None
    # How many of those that both have only the one says where they are, only the other, and none.
    located: tuple[int, int] = (0, 0)
    nowhere: int = 0
    # How far apart the two of a corner that is told as one are at the most, or may be for what a
    # map leaves out, and how many seconds.
    near_m: float = 0.0
    near_s: float = 0.0

    @property
    def any(self) -> bool:
        return bool(self.late or self.moved or self.renamed or self.another or any(self.only))


def _corners_compared(
    ours: Placed, theirs: Placed, rest: Sequence[Fingerprint]
) -> CornersCompared | None:
    """What the notebooks of two placings of a walk do not have alike, or None where what either
    was placed by cannot be told from where its scans are.

    :param rest: what the other walks of the two maps heard, for it to say which one fits.
    """
    if any(one.source.placed and one.source.placed.gps for one in (ours, theirs)):
        return None
    prints = prints_of([ours]), prints_of([theirs])
    read = [corners_noted(some) for some in prints]
    if not all(read):
        return None
    pairs = _side_by_side(*read)
    another, only = _only_one_has(read, pairs)
    straight = all(one.source.placed and not one.source.placed.streets for one in (ours, theirs))
    late = tuple(one for one in pairs if _is_late(one.ours, one.theirs, ANOTHER_TIME_S))
    moved = tuple(one for one in pairs if _is_moved(one, straight))
    found = CornersCompared(
        len(pairs),
        late,
        moved,
        tuple(one for one in pairs if one.ours.name != one.theirs.name),
        another,
        (
            tuple(one for one in only[0] if _went_past(read[1], one)),
            tuple(one for one in only[1] if _went_past(read[0], one)),
        ),
        located=_only_one_says([(one.ours.where, one.theirs.where) for one in pairs]),
        nowhere=sum(one.ours.where is None is one.theirs.where for one in pairs),
        near_m=max(
            (max(one.doubt_m, one.apart_m or 0) for one in pairs if one not in moved), default=0
        ),
        near_s=max(
            (max(one.doubt_s, abs(one.later_s)) for one in pairs if one not in late), default=0
        ),
    )
    if not late:
        return found
    checked = [
        _checked(noted, some, rest, {pair.at[side] for pair in late})
        for side, (noted, some) in enumerate(zip(read, prints, strict=True))
    ]
    asked = [one.checked for one in checked if one.checked.asked]
    return replace(
        found,
        fits=tuple(_which_fits(one, checked) for one in late),
        outings=tuple(sorted({name for one in asked for name in one.outings})),
        shows_s=max(one.shows_s for one in asked) if len(asked) == 2 else None,
    )


def _only_one_says(each: Iterable[tuple[object, object]]) -> tuple[int, int]:
    """Of how many things that two maps have only the one says where they are, and of how many
    only the other."""
    says = [(one is not None, other is not None) for one, other in each]
    return says.count((True, False)), says.count((False, True))


def _side_by_side(ours: Noted, theirs: Noted) -> list[CornerPair]:
    """Two notebooks of one walk, each corner of the one next to the one of the other that it is.

    As many as can be in the order that both have them, by their names before by where they are,
    and of the ways to do that the one with the times the nearest. Who goes up a street and back
    down it passes each corner twice, and one of those times was set against the other.
    """
    here, there = list(ours.items()), list(theirs.items())
    # The most that can be made of the two from each corner of the one and of the other on.
    best = [[(0, 0, 0.0)] * (len(there) + 1) for _ in range(len(here) + 1)]
    pair: dict[tuple[int, int], tuple[int, int, float]] = {}
    for i in reversed(range(len(here))):
        for j in reversed(range(len(there))):
            one, other = here[i][1], there[j][1]
            most = max(best[i + 1][j], best[i][j + 1])
            named = read_as(one.name) == read_as(other.name)
            if _one_corner(one, other, named):
                many, by_name, apart = best[i + 1][j + 1]
                away = abs(seconds_later(one, other) or 0.0)
                pair[i, j] = many + 1, by_name + named, apart - away
                most = max(most, pair[i, j])
            best[i][j] = most
    pairs: list[CornerPair] = []
    i = j = 0
    while i < len(here) and j < len(there):
        if pair.get((i, j)) == best[i][j]:
            pairs.append(CornerPair((here[i][0], there[j][0]), here[i][1], there[j][1]))
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return pairs


def _only_one_has(
    noted: Sequence[Noted], pairs: Iterable[CornerPair]
) -> tuple[tuple[CornerPair, ...], tuple[list[CornerNoted], list[CornerNoted]]]:
    """What is left of two notebooks with the corners that both have taken out of them: what each
    has at one same time, which is two corners, and the ones that only one of them has."""
    both = [{one.at[side] for one in pairs} for side in (0, 1)]
    left, rest = (
        {at: one for at, one in some.items() if at not in paired}
        for some, paired in zip(noted, both, strict=True)
    )
    another, only = [], []
    for at, one in left.items():
        same = next((nth for nth, other in rest.items() if _at_once(one, other)), None)
        if same is None:
            only.append(one)
        else:
            another.append(CornerPair((at, same), one, rest.pop(same)))
    return tuple(another), (only, list(rest.values()))


def _at_once(one: CornerNoted, other: CornerNoted) -> bool:
    return seconds_later(one, other) is not None and not _is_late(one, other, ANOTHER_TIME_S)


def _went_past(noted: Noted, corner: CornerNoted) -> bool:
    """Whether a walk was between two corners of a notebook, one right after the other, or at one
    of the two, when it was at one that is not there. Past the last of a notebook, or where a map
    has nothing of the walk, it says nothing of what was passed."""

    def by_then(one: CornerNoted, other: CornerNoted) -> bool:
        later = seconds_later(one, other)
        return later is not None and later >= 0

    return any(
        by_then(before, corner) and by_then(corner, noted[at + 1])
        for at, before in noted.items()
        if at + 1 in noted
    )


def _one_corner(one: CornerNoted, other: CornerNoted, named: bool) -> bool:
    """Whether two notebooks of one walk mean the same corner: by its name, or where they have
    another for it, by where it is."""
    if one.where is None or other.where is None:
        return named
    return distance_metres(*one.where, *other.where) <= (
        ANOTHER_PLACE_M if named else SAME_CORNER_M
    )


def _is_moved(pair: CornerPair, straight: bool) -> bool:
    """Whether two notebooks have a corner in two places, which are as far apart as two that a
    scan was in have to be, and further than a corner in one place could be.

    Along a street that bends, one that is carried straight on from its nearest scan can be off by
    twice as much as it was carried: that far the one way, where the street went as far the other.
    """
    away = pair.apart_m
    loose = 0.0 if straight else 2 * (pair.ours.carried_m + pair.theirs.carried_m)
    return away is not None and away >= SAME_PLACE_M and away > pair.doubt_m + loose


# --- Which of the two is right --------------------------------------------------


class _Checked(NamedTuple):
    """Some corners in a row of a notebook, set against its walk and against other walks."""

    first: int  # which crossing of the notebook the first of them is
    checked: CornersChecked

    def off(self, at: int) -> Misnoted | None:
        return next((one for one in self.checked.off if one.at + self.first == at), None)


def _checked(
    noted: Noted, own: Iterable[Fingerprint], rest: Sequence[Fingerprint], wanted: set[int]
) -> _Checked:
    """What `check_points` says of a notebook that was read out of a map, or of as much of it as
    is in one piece, which is the one that has the most of the corners that are `wanted`."""
    points = {
        at: Waypoint(one.when, one.name, *(one.where or (None, None)))
        for at, one in noted.items()
        if one.when is not None
    }
    runs: list[list[int]] = [[]]
    for at in points:
        if runs[-1] and runs[-1][-1] != at - 1:
            runs.append([])
        runs[-1].append(at)
    run = max(runs, key=lambda run: (len(wanted.intersection(run)), len(run)))
    scans = [
        replace(one, walk=f"{one.outing}#{leg - run[0]}")
        for one in own
        if (leg := leg_of(one)) is not None and run[0] <= leg < run[-1]
    ]
    return _Checked(run[0], check_points([points[at] for at in run], scans, rest))


def _which_fits(pair: CornerPair, checked: Sequence[_Checked]) -> Fits | None:
    """Which of the two times of a corner fits its walk and what others heard, or None where
    neither of them looks off, and there is no telling.

    One that looks off says by how much, and so when it was. The other fits where it is nearer to
    that than to the first. Where it is not it is off as well, though it may not look it: by less
    than what shows, or with too little of its walk in its map for anything to.
    """
    off = [one.off(at) for one, at in zip(checked, pair.at, strict=True)]
    if off[0] is not None and off[1] is not None:
        # Each of them says by itself when it was, and the two say the same: to within 2 s, in 246
        # corners that two notebooks had wrong. So it is not that each has the other for right.
        return Fits(None, off[0] if off[0].doubt_s <= off[1].doubt_s else off[1])
    # How much later than the first the second is, and the other way round.
    later = pair.later_s, -pair.later_s
    for side, by in enumerate(later):
        one = off[side]
        if one is not None:
            return Fits(1 - side if abs(by + one.late_s) < abs(by) else None, one)
    # A notebook with all of its corners late alike has none that is out of step with the rest.
    whole = [one.checked.whole_s if one.checked.all_off else None for one in checked]
    if None not in whole:
        return Fits(None, None)
    for side, by in enumerate(later):
        late_s = whole[side]
        if late_s is not None:
            return Fits(1 - side if abs(by + late_s) < abs(by) else None, None)
    return None


# --- Two maps -------------------------------------------------------------------


@dataclass(frozen=True)
class WalkOnly:
    """A walk that only one of two maps has."""

    outing: str
    began: datetime | None
    ended: datetime | None
    fingerprints: int
    given_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class OnlyIn:
    """What only one of two maps has, and what the other has where that went."""

    walks: tuple[WalkOnly, ...] = ()
    streets: StreetsMerged = field(default_factory=StreetsMerged)


@dataclass(frozen=True)
class ScansOnly:
    """The scans of a walk that both maps have and that only one of them has a place for."""

    scans: int = 0
    began: datetime | None = None
    ended: datetime | None = None
    parts: int = 0  # how many times it goes from ones that both have to these
    nowhere: int = 0  # and how many of them the other map says to have no place


@dataclass(frozen=True)
class PlacingsCompared:
    """Two placings of one walk, one of each map, that have scans in common."""

    ours: Source
    theirs: Source
    scans: int  # that both have
    fields: tuple[str, ...] = ()  # of what a map says of each, those that are not the same
    corners: CornersCompared | None = None


@dataclass(frozen=True)
class WalkCompared:
    """A walk that two maps have and that is not the same in both."""

    outing: str
    began: datetime | None
    ended: datetime | None
    scans: int  # that either of the two has
    only: tuple[ScansOnly, ScansOnly]
    far: int  # scans that are in two places
    apart_m: float | None  # how far apart those are at the median
    most_m: float | None  # and at the most
    renamed: int  # that are in one, and go by two names there
    near: int  # that are not half a metre from one another, and not in one spot
    heard: int  # that are in one place, and with something else heard there
    said: int  # and that have something else said of them, which is none of all that
    fields: tuple[str, ...]  # and what that is, as a line of a map calls it
    placings: tuple[PlacingsCompared, ...]  # each two that do not have it alike
    merged: WalkMerged | None  # what `merge_maps` would make of it
    # Of the scans that both have, how many only the one has coordinates for, and only the other.
    located: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class MapDiff:
    """What two maps do not have alike. Of every two things in it the first is of the map that is
    asked about, and the second of the one that it is set against."""

    path: Path
    other: Path
    same_file: bool  # to the last byte
    same: bool  # whether they say the same, whatever the order and the spelling
    walks: tuple[int, int]
    fingerprints: tuple[int, int]
    again: tuple[int, int]  # how many more fingerprints it has of scans that it has already
    only: tuple[OnlyIn, OnlyIn]
    alike: int  # how many walks are the same in both
    differ: tuple[WalkCompared, ...]
    # The walks that are not said to be from the same people in both, with who each says.
    given: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = ()
    # By what the access points of each go, where none of the one can be any of the other's.
    names: tuple[str, str] | None = None
    others: tuple[int, int] = (0, 0)  # lines of some other program that only one has


def diff_maps(map_path: str | Path, other: str | Path) -> MapDiff:
    """What a map and another do not have alike. Neither is touched."""
    paths = Path(map_path), Path(other)
    written = [path.read_bytes() for path in paths]
    read: dict[str, Row] = {}  # what each line says, whichever of the two has it
    maps = [a_map(path, map_rows(one, read)) for path, one in zip(paths, written, strict=True)]
    every, lines = zip(*maps, strict=True)
    ours, theirs = (once_each(one) for one in every)
    had, came = by_walk(ours), by_walk(theirs)
    merged = once_each([*ours, *theirs])
    alike, differ, given = 0, [], []
    for walk in had.keys() & came.keys():
        found = _walk_compared(walk, had[walk], came[walk], merged)
        if found is None:
            alike += 1
        else:
            differ.append(found)
        from_whom, or_whom = (some[0].source.given_by for some in (had[walk], came[walk]))
        if from_whom != or_whom:
            given.append((_called(had[walk]), from_whom, or_whom))
    only = _only_in(had, came), _only_in(came, had)
    left = [set(some) for some in lines]
    others = len(left[0] - left[1]), len(left[1] - left[0])
    names = never_alike(*(namings(prints_of(one), sources_of(one)) for one in (ours, theirs)))
    return MapDiff(
        paths[0],
        paths[1],
        written[0] == written[1],
        not (differ or given or any(one.walks for one in only) or any(others)),
        (len(had), len(came)),
        (how_many(ours), how_many(theirs)),
        (how_many(every[0]) - how_many(ours), how_many(every[1]) - how_many(theirs)),
        only,
        alike,
        tuple(sorted(differ, key=lambda one: (when_of(one.began), one.outing))),
        tuple(sorted(given)),
        names,
        others,
    )


def _called(ways: Iterable[Placed]) -> str:
    """What a map calls a walk: after the first of its scans that has a place there."""
    ways = list(ways)
    prints = sorted(prints_of(ways), key=lambda one: when_of(one.time))
    return prints[0].outing if prints else ways[0].source.outing


def _only_in(had: Mapping[str, list[Placed]], came: Mapping[str, list[Placed]]) -> OnlyIn:
    """The walks that one map has and another does not."""
    walks, theirs = [], [one for ways in came.values() for one in ways]
    ours = [one for walk, ways in had.items() if walk not in came for one in ways]
    for ways in by_walk(ours).values():
        times = [one.time for one in prints_of(ways) if one.time is not None]
        began, ended = min(times, default=None), max(times, default=None)
        given = ways[0].source.given_by
        walks.append(WalkOnly(_called(ways), began, ended, how_many(ways), given))
    return OnlyIn(
        tuple(sorted(walks, key=lambda one: (when_of(one.began), one.outing))),
        streets_merged(theirs, ours),
    )


def _walk_compared(
    walk: str, ours: Sequence[Placed], theirs: Sequence[Placed], merged: Sequence[Placed]
) -> WalkCompared | None:
    """How a walk that two maps have is not the same in both, or None where it is, but for who it
    is from.

    :param merged: the walks of the two put together, each scan once.
    """
    # The scans that each two placings of it have, and how many are not the same, by what is not.
    shared: dict[tuple[int, int], list[tuple[Scan, Scan]]] = {}
    apart: dict[tuple[int, int], Counter[str]] = {}
    metres: list[float | None] = []
    fields: set[str] = set()
    alone: list[tuple[datetime | str, Scan]] = []
    for at, one in enumerate(ours):
        for when, scan in each_scan([one]):
            found = _in_which(theirs, when, scan)
            if found is None:
                alone.append((when, scan))
                continue
            nth, same = found
            shared.setdefault((at, nth), []).append((scan, same))
            what = ""
            if scan.line != same.line:
                otherwise = placed_otherwise((one, scan), (theirs[nth], same))
                if otherwise is not None:
                    what = "far" if otherwise.far else "renamed"
                    metres += [otherwise.metres] if otherwise.far else []
                else:
                    what, of_it = _what_differs(scan, same)
                    fields |= of_it
            if what:
                apart.setdefault((at, nth), Counter())[what] += 1
    back = [(when, scan) for when, scan in each_scan(theirs) if _in_which(ours, when, scan) is None]
    if not (alone or back or apart) and _said_by(ours) == _said_by(theirs):
        return None
    every = [one.time for one in prints_of([*ours, *theirs]) if one.time is not None]
    rest = [one for one in merged if one.walk != walk]
    placings = []
    for (at, nth), both in sorted(shared.items(), key=lambda each: -len(each[1])):
        one, other = ours[at], theirs[nth]
        many = apart.get((at, nth), Counter())
        if many or one.spelled != other.spelled:
            # By one notebook, and by one log, which has when the button was pressed at each of
            # its corners, there is nothing to say of those but that somebody has put the names in
            # the map right in the file itself.
            files = [_one_file(one.source, other.source, what) for what in ("notebook", "log")]
            asked = many["renamed"] or not all(files)
            corners = _corners_compared(one, other, prints_of(rest)) if asked else None
            said = tuple(sorted(_said_otherwise(one.says, other.says)))
            placings.append(PlacingsCompared(one.source, other.source, len(both), said, corners))
    known = [one for one in metres if one is not None]
    every_kind = sum(apart.values(), Counter())
    would = walks_merged(ours, theirs, [one for one in merged if one.walk == walk])
    return WalkCompared(
        _called(ours),
        min(every, default=None),
        max(every, default=None),
        sum(map(len, shared.values())) + len(alone) + len(back),
        (_scans_only(alone, theirs, every), _scans_only(back, ours, every)),
        len(metres),
        median(known) if known else None,
        max(known) if known else None,
        every_kind["renamed"],
        every_kind["near"],
        every_kind["heard"],
        every_kind["said"],
        tuple(sorted(fields)),
        tuple(placings),
        would[0] if would else None,
        _only_one_says(
            (one.one.place.coordinates, other.one.place.coordinates)
            for both in shared.values()
            for one, other in both
        ),
    )


def _in_which(ways: Sequence[Placed], when: datetime | str, scan: Scan) -> tuple[int, Scan] | None:
    """Which of some placings of a walk has a scan of it, and as what."""
    return next(
        ((nth, same) for nth, one in enumerate(ways) for same in one.all_of(when, scan)), None
    )


def _said_by(ways: Iterable[Placed]) -> list[str]:
    """All that the sources of a walk say in a map, the best first, but for who it is from."""
    return [one.spelled for one in ways]


# What a line of a map says of a scan that is asked of it otherwise: which source it is of, where
# it was, and what it listened on, which goes unsaid where it is what is usual for its source.
ASKED_OTHERWISE = {"source", "from", "to", "fraction", "lat", "lon", "length_m", "swept"}


def _what_differs(scan: Scan, other: Scan) -> tuple[str, set[str]]:
    """What two maps do not say alike of a scan that both have in one place, or nothing, and
    which fields of its line that is where it is none of what there is a word for."""
    if scan.one.heard != other.one.heard:
        return "heard", set()
    here, there = scan.one.place.kept, other.one.place.kept
    if here.key == there.key and here.stretch != there.stretch:
        return "renamed", set()  # which is one name to a map, spelled in two ways
    if here != there:
        only_one = (here.coordinates is None) != (there.coordinates is None)
        return "located" if only_one and here.fraction == there.fraction else "near", set()
    ours, theirs = scan.says, other.says
    # What its walk is called goes by its notebook, and is another where that is.
    besides = {"outing", "walk"} if scan.one.source != other.one.source else set()
    fields = {
        field
        for field in (ours.keys() | theirs.keys()) - ASKED_OTHERWISE - besides
        if field not in ours or field not in theirs or ours[field] != theirs[field]
    }
    if scan.one.swept != other.one.swept:
        fields.add("swept")
    return "said" if fields else "", fields


def _said_otherwise(ours: Mapping[str, Any], theirs: Mapping[str, Any]) -> set[str]:
    """Which fields of the lines of two sources are not the same in both. How it was placed, or
    put right, is not one where only one of the two says it, which is said by itself."""
    here, there = _in_full(ours), _in_full(theirs)
    by_itself = {name for name in here.keys() ^ there.keys() if "." in name or name == "placed"}
    return {
        name
        for name in (here.keys() | there.keys()) - by_itself
        if name not in here or name not in there or here[name] != there[name]
    }


def _in_full(says: Mapping[str, Any], inside: str = "") -> dict[str, Any]:
    """All that the line of a source says, each field under the ones that it is inside of."""
    found: dict[str, Any] = {}
    for what, value in says.items():
        name = f"{inside}{what}"
        found |= _in_full(value, f"{name}.") if isinstance(value, dict) else {name: value}
    return found


def _one_file(one: Source, other: Source, what: str) -> bool:
    """Whether two placings of a walk say that they are from one same file."""
    here, there = one.files.get(what), other.files.get(what)
    return here is not None and there is not None and here.sha256 == there.sha256 is not None


def _scans_only(
    alone: Sequence[tuple[datetime | str, Scan]],
    others: Iterable[Placed],
    every: Iterable[datetime],
) -> ScansOnly:
    """The scans of a walk that one of two maps has and the other does not."""
    others = list(others)
    times = {scan.one.time for _, scan in alone if scan.one.time is not None}
    return ScansOnly(
        len(alone),
        min(times, default=None),
        max(times, default=None),
        len(spans(times, sorted(set(every)))),
        sum(any(one.has_a_say(when, scan) for one in others) for when, scan in alone),
    )


# --- For a person to read ------------------------------------------------------


def format_diff(diff: MapDiff) -> str:
    """What two maps do not have alike, for a person to read."""
    that = shown(diff.other.name)
    lines = [f"{shown(str(diff.other))} next to the map, {shown(str(diff.path))}:"]
    lines += [filled(line, "  ") for line in _in_short(diff, that)]
    said = [lines]
    sides = ("the map", that), (that, "the map")
    for (here, there), only in zip(sides, diff.only, strict=True):
        if only.walks:
            said.append([f"Only in {here}:", *_only_told(only, there)])
    for one in diff.differ:
        said.append(_walk_told(one, that))
    if diff.differ:
        said[-len(diff.differ)].insert(0, "In both, and not the same:")
    if diff.given:
        from_whom = (
            f"{called_short(name)}: {_from(ours)} in the map, {_from(theirs)} in {that}"
            for name, ours, theirs in diff.given
        )
        said.append(["Not from the same people in both:", *some_of(from_whom, "  ")])
    return "\n\n".join("\n".join(lines) for lines in said)


def _in_short(diff: MapDiff, that: str) -> list[str]:
    """How much the two have in common."""
    ours, theirs = (len(one.walks) for one in diff.only)
    has = f"{counted(diff.walks[0], 'walk')} and {counted(diff.fingerprints[0], 'fingerprint')}"
    if diff.same_file:
        said = [f"They are one file to the last byte, with {has}."]
    elif diff.same:
        said = [f"They say the same, which is {has}, in another order or spelled otherwise."]
    else:
        each = [
            (diff.alike, "the same in both"),
            (len(diff.differ), "in both and not the same"),
            (ours, "only in the map"),
            (theirs, f"only in {that}"),
        ]
        there = [(many, where) for many, where in each if many]
        counts = [
            f"{counted(many, 'walk') if not at else many} {'is' if many == 1 else 'are'} {where}"
            for at, (many, where) in enumerate(there)
        ]
        said = [f"{listed(counts)}."]
        if not diff.differ and bool(ours) != bool(theirs):
            more, less = ("The map", that) if ours else (that, "the map")
            said.insert(0, f"{more} has all that {less} has, and more.")
    for who, again in zip(("The map", that), diff.again, strict=True):
        if again:
            said.append(
                f"{who} has scans more than once. {counted(again, 'fingerprint')} of it "
                f"{_is(again)} left out of this, as --map-merge would leave "
                f"{'it' if again == 1 else 'them'} out of a map."
            )
    if diff.names is not None:
        these, those = diff.names
        said.append(
            f"The access points of the map go by {these}, and those of {that} by {those}, so no "
            "scan of the one could be found by the other."
        )
    for who, many in zip(("the map", that), diff.others, strict=True):
        if many:
            said.append(f"{counted(many, 'line')} of some other program {_is(many)} only in {who}.")
    return said


def _is(many: int) -> str:
    return "is" if many == 1 else "are"


def _from(who: Sequence[str]) -> str:
    return listed([shown(one) for one in who]) if who else "nobody"


def _only_told(only: OnlyIn, there: str) -> list[str]:
    """The walks that only one of the two has, and what the other has where they went."""
    lines = []
    for one in only.walks:
        given = f", from {_from(one.given_by)}" if one.given_by else ""
        prints = counted(one.fingerprints, "fingerprint")
        lines.append(
            f"  {called_short(one.outing)}, {during(one.began, one.ended)}, {prints}{given}"
        )
    streets = only.streets
    if streets.stretches:
        who = "It" if len(only.walks) == 1 else "They"
        said = f"{who} went down {counted(streets.stretches, 'stretch', 'stretches')}"
        known = "all" if streets.known == streets.stretches else streets.known or "none"
        said += f", {known} of which {there} has"
        if streets.known:
            alike = "all" if streets.alike == streets.heard else streets.alike or "none"
            said += (
                f", and heard {counted(streets.heard, 'access point')} on those, {alike} of which "
                "it has there"
            )
        said += "."
        lines.append(filled(said, "  "))
    return lines


def _walk_told(one: WalkCompared, that: str) -> list[str]:
    """A walk that is not the same in the two: how much of it is not, and how that came about."""
    lines = [f"  {called_short(one.outing)}, {during(one.began, one.ended)}"]
    lines += [filled(line, "    ") for line in [*_scans_told(one, that), *_located(one, that)]]
    for pair in one.placings:
        if len(one.placings) > 1:
            ours, theirs = (_by_which(source) for source in (pair.ours, pair.theirs))
            said = f"The map has {pair.scans} of its scans by {ours}, and {that} by {theirs}:"
            lines.append(filled(said, "    "))
        lines += _placings_told(pair, that)
    if one.merged is not None and one.merged.elsewhere:
        lines.append(filled(_merged_told(one.merged, that), "    "))
    return lines


def _by_which(source: Source) -> str:
    return file_called(source.placed.notebook) if source.placed else "nobody knows what"


def _merged_told(walk: WalkMerged, that: str) -> str:
    """Where `--map-merge` would have the scans that are not in the one place in two maps, and
    why, and how to have them where the other of the two does."""
    where = "as" if walk.renamed == walk.elsewhere else "where"
    those, them = _those(walk.elsewhere)
    if walk.elsewhere_by is None:
        return (
            f"--map-merge would have {walk.as_it_came} of those scans {where} {that} does and the "
            f"rest {where} the map does. With --replace all of them would be {where} {that} has "
            "them."
        )
    if walk.as_it_came:
        now = that
        other = (
            f"To have {them} {where} the map does, it is the map that goes into {that}, with "
            "--replace."
        )
    else:
        now = "the map"
        other = f"With --replace it would have {them} {where} {that} does."
    would = f"would have {those} {where} {now} does"
    why = _why(walk.elsewhere_by, bool(walk.as_it_came), that)
    if why:
        return f"--map-merge {would}: {why}. {other}"
    return (
        f"--map-merge has nothing to choose by, and {would}, which is the same for anybody who has "
        f"the two. {other}"
    )


def _those(many: int) -> tuple[str, str]:
    return ("that scan", "it") if many == 1 else ("those scans", "them")


def _why(by: Ways, as_theirs: bool, that: str) -> str:
    return why_those(by, as_theirs, "the ones of the map", f"the ones of {that}")


def _scans_told(one: WalkCompared, that: str) -> list[str]:
    """How many of the scans of a walk are not the same in the two, by what is not."""
    said: list[str] = []

    def these(many: int) -> str:
        """So many of its scans, out of how many there are where that has not been said yet."""
        if said:
            return f"{many} {_is(many)}"
        if many < one.scans:
            return f"{many} of its {one.scans} scans {_is(many)}"
        return "Its one scan is" if many == 1 else f"All of its {many} scans are"

    if one.far:
        away = ""
        if one.apart_m is not None and one.most_m is not None:
            middle, most = f"{one.apart_m:.0f} m", f"{one.most_m:.0f} m"
            away = f", {middle} apart"
            away += f" at the median and {most} at the most" if most != middle else ""
        said.append(f"{these(one.far)} in two places{away}.")
    if one.renamed:
        said.append(f"{these(one.renamed)} in one place under two names.")
    for who, other, only in zip(("the map", that), (that, "the map"), one.only, strict=True):
        if not only.scans:
            continue
        when = ""
        if only.began is not None and only.ended is not None:
            when = f", from {only.began:%H:%M:%S} to {only.ended:%H:%M:%S}"
            when += f" in {only.parts} parts" if only.parts > 1 else ""
        nowhere = ""
        if only.nowhere:
            many = "they have" if only.nowhere == only.scans else f"{only.nowhere} of them have"
            nowhere = f", and {other} says that {many} no place"
        said.append(f"{these(only.scans)} only in {who}{when}{nowhere}.")
    if one.heard:
        said.append(
            f"{these(one.heard)} in one place, and the two do not say the same of what was heard "
            "there."
        )
    if one.said:
        fields = listed([shown(field) for field in one.fields])
        said.append(
            f"{these(one.said)} in one place and heard the same there, and the two do not say the "
            f"same in what a map calls {fields}."
        )
    if not one.scans:
        said.append("Neither of the two has a place for any of its scans.")
    elif not said:
        near = ", to half a metre" if one.near else ""
        whole = f"Each of its {one.scans} scans" if one.scans > 1 else "Its one scan"
        said.append(f"{whole} is in one place in the two{near}.")
    return said


def _located(one: WalkCompared, that: str) -> list[str]:
    """How many scans of a walk only one of the two maps has coordinates for, and whether they
    would still have those with the two put together."""
    said, would = [], one.merged
    if would is None:
        return said
    goes = (
        ("the map", that, True, would.lost, would.lost_by),
        (that, "the map", False, would.without, would.without_by),
    )
    for many, (who, other, as_theirs, gone, by) in zip(one.located, goes, strict=True):
        if not many:
            continue
        of_it = "its scans" if many == one.scans else f"{many} of its scans"
        kept = f"{many - gone or 'none'} of those" if gone else "those"
        told = f"Only {who} has coordinates for {of_it}, and --map-merge would keep {kept}."
        # And why, unless it is what will be said of the ones that are in two places.
        if by is not None and by != would.elsewhere_by:
            them = _those(gone)[0] if gone == many else "the rest"
            why = _why(by, as_theirs, that) or NO_REASON
            told += f" It would have {them} as {other} does: {why}."
        said.append(told)
    return said


def _placings_told(pair: PlacingsCompared, that: str) -> list[str]:
    """How two placings of a walk came to have it otherwise."""
    lines = []
    rows = _how_each(pair.ours, pair.theirs)
    if rows:
        lines += [f"    {row}" for row in in_columns([("", "the map", that), *rows], ())]
    elif pair.fields:
        fields = listed([shown(field) for field in pair.fields])
        said = f"The two do not say the same of where it came from in what a map calls {fields}."
        lines.append(filled(said, "    "))
    corners = pair.corners
    if corners is None:
        return lines
    if corners.any:
        lines += _corners_told(corners, that)
    elif corners.both:
        every = f"{counted(corners.both, 'corner')} that both have {_is(corners.both)}"
        where = f"where{_to(corners.near_m, f'{corners.near_m:.0f} m')}, "
        if corners.nowhere or any(corners.located):
            where = ""
        when = f"when{_to(corners.near_s, _how_much(corners.near_s))}"
        said = f"The {every} the same in the two notebooks: {where}{when} and by what name."
        lines.append(filled(said, "    "))
    for who, many in zip(("the map", that), corners.located, strict=True):
        if many:
            which = "each of them is" if many == corners.both else f"{many} of them {_is(many)}"
            lines.append(filled(f"Only the notebook of {who} says where {which}.", "    "))
    return lines


def _to(near: float, said: str) -> str:
    """How near two are that are said to be the same, where a map does not say it any nearer."""
    return f" (to {said})" if near >= AS_GOOD_AS_NONE else ""


def _apart(one: CornerPair, how: str = "apart") -> str:
    """How far apart two notebooks have a corner, or the two that they have at one time."""
    assert one.apart_m is not None  # none is told of that does not say it
    doubt = f", give or take {one.doubt_m:.0f}" if one.doubt_m >= AS_GOOD_AS_NONE else ""
    away = f"{one.apart_m:.1f}" if one.apart_m < 1 else f"{one.apart_m:.0f}"
    return f"{away} m {how}{doubt}"


def _how_each(ours: Source, theirs: Source) -> list[tuple[str, str, str]]:
    """What two placings of a walk were made from and how, where it is not the same."""
    rows = []
    for what in ("log", "notebook", "streets", "gps"):
        here, there = ours.files.get(what), theirs.files.get(what)
        if here == there:
            continue
        one, other = _file_cell(here, ours), _file_cell(there, theirs)
        if _one_file(ours, theirs, what):
            other = f"{other}, which is the same"
        elif other == one:
            other = f"another {other}"
        rows.append((what if what != "gps" else "GPS", one, other))
    if ours.placed and theirs.placed:
        if ours.placed.pace != theirs.placed.pace:
            rows.append(("pace", shown(ours.placed.pace), shown(theirs.placed.pace)))
        one, other = (_version(placed) for placed in (ours.placed, theirs.placed))
        if one != other:
            rows.append(("Enodia", one, other))
    once, again = (one.replaced.times if one.replaced else 0 for one in (ours, theirs))
    if once != again:
        rows.append(("put right", times_over(once), times_over(again)))
    return rows


def _version(placed: Placing) -> str:
    return shown(str(placed.software.get("enodia_version") or "not said"))


def _file_cell(read: FileRead | None, source: Source) -> str:
    """What a map calls a file that a walk was placed by, as a table has it."""
    if read is not None and (source.placed or read.file or read.sha256):
        return file_called(read)
    return "none" if source.placed else "not said"


def _corners_told(corners: CornersCompared, that: str) -> list[str]:
    """What two notebooks of one walk do not have alike, corner by corner."""
    lines = []

    def of_both(many: int) -> str:
        if many < corners.both:
            return f"{many} of the {corners.both} corners that both have"
        every = "The one corner" if many == 1 else f"All of the {many} corners"
        return f"{every} that both have"

    def told(said: str, rows: Iterable[str]) -> None:
        lines.append(filled(said, "    "))
        lines.extend(rows)

    if corners.late:
        many = len(corners.late)
        were = "was" if many == 1 else "were"
        told(f"{of_both(many)} {were} noted at two times:", _late_rows(corners, that))
        lines.append(filled(_fits_told(corners, that), "    "))
    if corners.moved:
        away = sorted(corners.moved, key=lambda one: -(one.apart_m or 0.0))
        told(
            f"{of_both(len(away))} {_is(len(away))} in two places:",
            some_of((f"{shown(one.ours.name)}, {_apart(one)}" for one in away), "      "),
        )
    if corners.renamed:
        many = len(corners.renamed)
        go = "goes" if many == 1 else "go"
        # A corner that was passed twice has the one pair of names.
        names = dict.fromkeys((one.ours.name, one.theirs.name) for one in corners.renamed)
        told(
            f"{of_both(many)} {go} by two names:",
            some_of(
                (
                    f"{shown(ours)},\n        which is {shown(theirs)} in {that}"
                    for ours, theirs in names
                ),
                "      ",
            ),
        )
    if corners.another:
        rows = []
        for one in corners.another:
            far = "" if one.apart_m is None else f", {_apart(one, 'from there')}"
            rows.append(
                f"{_clock(one.ours)}  {shown(one.ours.name)},\n"
                f"        which is {shown(one.theirs.name)} in {that}{far}"
            )
        when = "one time" if len(rows) == 1 else f"{len(rows)} times"
        told(f"At {when} the two have another corner each:", some_of(rows, "      "))
    for who, only in zip(("the map", that), corners.only, strict=True):
        if only:
            told(
                f"{counted(len(only), 'corner')} {_is(len(only))} only in {who}:",
                some_of((f"{_clock(one)}  {shown(one.name)}" for one in only), "      "),
            )
    return lines


def _clock(one: CornerNoted, fine: bool = False) -> str:
    """When a corner was noted, or to the nearest tenth of a second where it is `fine`."""
    assert one.when is not None  # none is told of that does not say it
    if fine:
        return f"{one.when + timedelta(seconds=0.05):%H:%M:%S.%f}"[:-5]
    return f"{one.when:%H:%M:%S}"


def _late_rows(corners: CornersCompared, that: str) -> list[str]:
    """The corners that two notebooks have at two times, the ones furthest apart where there are
    many, each with which of the two fits where that is not the same for all of them. The ones
    in a row that are all as late are told by the first and the last."""
    fits = [_which_said(one, that) for one in corners.fits]
    runs: list[list[tuple[CornerPair, str]]] = []
    for one, which in zip(corners.late, fits, strict=True):
        last, said = runs[-1][-1] if runs else (None, "")
        if (
            last is not None
            and (one.at[0] - 1, one.at[1] - 1) == last.at
            and abs(one.later_s - last.later_s) <= ANOTHER_TIME_S
            and which == said
        ):
            runs[-1].append((one, which))
        else:
            runs.append([(one, which)])

    def by(run: Sequence[tuple[CornerPair, str]]) -> float:
        return max(abs(one.later_s) for one, _ in run)

    left = sorted(range(len(runs)), key=lambda nth: -by(runs[nth]))[NAMED:]
    several = len(set(fits)) > 1
    rows = [("the map", that, "which is", "what fits", "corner")]  # but for one with nothing
    for nth, run in enumerate(runs):
        some = [_late_row(one, which if several else "") for one, which in run]
        if len(some) > 3:
            more = f"and {len(some) - 2} more between those two"
            some[1:-1] = [("...", "...", "...", "..." if several else "", more)]
        rows += some if nth not in left else []
    lines = [f"    {row}" for row in in_columns(rows, ())]
    if left:
        more = sum(len(runs[nth]) for nth in left)
        most = _how_much(max(by(runs[nth]) for nth in left))
        lines.append(f"      and {more} more, none of them by more than {most}")
    return lines


def _late_row(one: CornerPair, which: str) -> tuple[str, str, str, str, str]:
    fine = abs(one.later_s) < 1  # or the two would be written alike
    later = f"{_how_much(abs(one.later_s))} {'later' if one.later_s > 0 else 'earlier'}"
    return _clock(one.ours, fine), _clock(one.theirs, fine), later, which, shown(one.ours.name)


def _which_said(fits: Fits | None, that: str) -> str:
    """Which of the two times of a corner fits, as a table has it."""
    if fits is None:
        return "no telling"
    return "neither" if fits.which is None else ("the map", that)[fits.which]


def _how_much(seconds: float) -> str:
    if seconds < 1:
        return f"{seconds:.1f} s"
    return f"{seconds:.0f} s" if seconds < 600 else how_long(seconds)


def _fits_told(corners: CornersCompared, that: str) -> str:
    """Which of the two times of some corners fit the rest of the walk, as far as anything says."""
    by = "the pace of the walk"
    if corners.outings:
        by += f" and what {counted(len(corners.outings), 'other walk')} heard"
    many = len(corners.fits)
    one, is_, does = ("one", "is", "does") if many == 1 else ("ones", "are", "do")
    fits = "fits" if many == 1 else "fit"
    side = [sum(each is not None and each.which == at for each in corners.fits) for at in (0, 1)]
    neither = sum(each is not None and each.which is None for each in corners.fits)
    unsure = many - sum(side) - neither
    if unsure == many:
        said = f"Nothing tells which of the two {is_} right."
        if corners.shows_s is not None and isfinite(corners.shows_s):
            said += f" By {by}, one that is {corners.shows_s:.0f} s off nearly always shows."
        return said
    first = corners.fits[0]
    off = first.off if many == 1 and first is not None else None
    if neither == many:
        return f"Neither fits {by}{f': {off.fits:%H:%M:%S} would' if off else ''}."
    if many in side:
        who, other = ("the map", that) if side[0] else (that, "the map")
        if off is None:
            return f"The {one} in {who} {fits} {by}, and the {one} in {other} {does} not."
        how = "late" if off.late_s > 0 else "early"
        return (
            f"The one in {who} fits {by}. The one in {other} looks {abs(off.late_s):.0f} s {how}, "
            f"give or take {2 * off.doubt_s:.0f}."
        )
    each = [
        (side[0], "the one in the map fits at"),
        (side[1], f"the one in {that} fits at"),
        (neither, "neither does at"),
        (unsure, "there is no telling at"),
    ]
    return f"By {by}, {listed([f'{said} {number}' for number, said in each if number])}."
