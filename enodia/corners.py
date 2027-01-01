"""Which corners of a notebook were noted at the wrong time, or in the wrong place.

A walk is placed between the times of its corners. One noted half a minute late has forty
metres of the block after it on the block before, and what is left of both stretched over the
wrong lengths, and in a map that is where whoever walks there next is told they are. Nothing in
the notebook shows it: it is one time among forty, a minute or so after the one above it.

Two things know better. One is the walk. Whoever walks has a pace, and a corner noted late makes
the block before it take longer than they take, and the one after it less, by as much. The other
is what other outings heard down those two blocks, where a map has any: the corner is put at
every second that it may have been passed at, and at one of them what the scans around it heard
is most like what the others heard there.

Neither is taken at its word. A wait makes a block take longer too, and it is put right another
way, with the corner on two lines (`is_stop`). Whoever runs to catch a light has one that took
less, and whoever gets on a bus has all of them take less from there on. And where the corner of
another outing was the late one, it is this one that looks early to it. So a corner is only said
to be off where that explains what was measured much better than any of those does (`_explained`).
What gives it away is one block that is too long beside one that is too short by as much, in a
walk that goes at one pace before them and after them.

It says when the corner would have been passed for all of that to fit, and nothing is changed by
saying it. `put_right` has the notebook with those times in it, for whoever asks.

A corner can be right in its time and of somewhere else, as when a street is noted as the one beside
it. The pace says nothing of that and what others heard does (`enodia.astray`), so each corner is
asked both. And so is the whole of the notebook, where no one corner of it stands out: whether its
watch was off, whether it is that of another walk, and how far off half of it was noted.

A walk of a map is asked by all of the others (`check_map_corners`), and what those say of it is
worth what they are: one has no say of a place that it was not at itself, and none at all with the
whole of its notebook off. What all of them heard together does not tell which one that is, so it is
told by what each of them says of each other. As one arrives, the ones that it is against are told
of with it, since a street that somebody has wrong is found by whoever goes down it next.
"""

from __future__ import annotations

import re
import textwrap
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import combinations, pairwise
from math import ceil, exp, hypot, inf, isfinite, log, sqrt
from pathlib import Path
from statistics import median
from typing import NamedTuple

from enodia.astray import ALIKE, AWAY_M, Around, Elsewhere, WhereItWas, elsewhere
from enodia.blame import by_whom
from enodia.fingerprint import (
    AT_CORNER_M,
    BLOCK_M,
    LEVELS_STEP_M,
    Fingerprint,
    InView,
    canonical,
    fingerprints_from,
    key_weights,
    outing_name,
    walk_of,
)
from enodia.geocode import left_alone, read_crossings
from enodia.netlog import counted, outing_shown, shown
from enodia.noted import Noted, corners_noted
from enodia.reconcile import (
    NotebookError,
    Reconciliation,
    Waypoint,
    button_marks,
    distance_metres,
    folded,
    is_stop,
    named,
    notebook_in,
    read_notebook,
)
from enodia.same import in_the_words_of, leg_of, made_beside, on_the_ground
from enodia.sources import FileRead, Source, file_called
from enodia.streets import nearest_point
from enodia.system import made_whole
from enodia.upgrade import Files, from_here

# The pace at a corner is that of so many blocks, the nearest to it that are neither of the two
# it is between. A walk of fewer than `LEAST_BLOCKS` has no pace to tell one of its own by.
NEAREST_BLOCKS = 6
LEAST_BLOCKS = 6
# And that of the walk up to a corner, or from it on, is that of so many on that side of it.
BESIDE_BLOCKS = 3
# How far from that pace a block is, as a share of it, at the least: the steadiest of the three
# outings of Dolores was within 5.7%. And so many seconds more, for when a button is pressed.
LEAST_SPREAD = 0.05
PRESSED_WITHIN_S = 2.0
# How far off what the others heard has a corner, at the least.
LEAST_DOUBT_S = 3.0
# How much better than any other explanation it has to be that a corner is off, in squares of
# how many times its own doubt each measure is from where the explanation has it.
BETTER_BY = 5.0
BETTER_ALONE = 7.0  # by the pace alone, with nobody else to agree with it
# What it costs to say of a block that it was waited on or hurried down, next to those seven that
# it costs to say of a corner that it is off, where it is asked about all of a walk at once.
WAITED = 14.0
# And how many times their own doubt all of them have to spare for it to nearly always be so, at
# this share of the corners, since others were down some of the blocks of a walk and not the rest.
NEARLY_ALWAYS = 3.0
AT_MOST_CORNERS = 0.9
# A scan is late by how long its sweep took, and so is the thumb that pressed the button, on
# every corner of an outing alike. Its own lag is taken to be some seconds and that of the
# others some metres, of about this size, and what the outing says of them counts for more.
OWN_LAG_S = 10.0
THEIR_LAG_M = 12.0
HEARD_WITHIN_S = 5.0
# With fewer corners than this to go by, what the others heard has no lag that can be told.
LEAST_HEARD = 6
# A corner is looked for this far from when it was noted, and no nearer than this to the ones
# next to it, a second at a time.
REACH_S = 120.0
APART_S = 4.0
STEP_S = 1.0
# More scans around a corner than these say nothing more of it, and neither do more passes of
# others down a block than the last of them.
SCANS_ASKED = 40
PASSES_ASKED = 8
# All of the corners are put at another moment together by this many of the scans, some seconds at
# a time and at the most a block and a half on foot from when they were noted. As they were noted
# those of the three outings of Dolores were within 6 s of it.
WHOLE_ASKED = 100
WHOLE_STEP_S = 2
WHOLE_S = 90
WHOLE_OFF_S = 15.0
# And by as much as a watch that nobody has set in a year is, where most of them are at places that
# the walk was not at.
WATCH_S = 900
# From here on it is all of the corners of a notebook that were noted from too far off, by half of
# them. On the three outings of Dolores that was from 1 to 2 s. With half of their corners 4 s off
# or more besides it was less than 6, and with half of them 12 s off, more than 8.
HAND_S = 6.5
WIDE = 88
# With the notebook of another walk nearly every corner is one that the walk was not at, and so many
# of those are enough to see what it is.
SOME_OF_THEM = 5
# Which notebook is off is told of some walks two by two: of one and of so many that were down the
# most of its blocks, and the same of each that it does not go with, up to so many walks in all.
NEAREST_WALKS = 5
WALKS_ASKED = 9
# From here on what one says of another may be that it is off, though by itself it is too little to
# say so: by the third of the outings of Dolores the first looks 12 s early, and none of it is.
NEARLY_OFF_S = 5.0
# One that was down too few blocks of another to say how late it is may still say which of two it
# is, from this many scans on that are all like it the one way and nothing like it the other. Of
# some hundred and forty in maps made at random it was wrong in 3 of the 14 that had less to say
# and in 3 of the rest.
A_SAY = 2.0

# What a line of a notebook has before the name of its crossing: a time, with a date or without
# one, or the number of a button mark, or neither.
LINE_HEAD = re.compile(
    r"^(?P<before>\ufeff*\s*)"
    r"(?:(?:(?P<date>\d{4}-\d{2}-\d{2})[ T])?(?P<time>\d{1,2}:\d{2}(?::\d{2})?)\s+"
    r"|#(?P<number>\d+)\s+)?"
)

# What the notebook of a walk is called where its file is not at hand.
ITS_NOTEBOOK = "its notebook"

# How like a scan is to the block that a corner with one alone would have on its other side.
NOWHERE = [0.0]

# How many seconds late something has a corner, which is less than nought where it has it
# early, and give or take how many.
Measured = tuple[float, float]


@dataclass(frozen=True)
class Block:
    """A block next to a corner: how long it took, and how long at the pace around it."""

    took_s: float
    usual_s: float
    doubt_s: float


@dataclass(frozen=True)
class Misnoted:
    """A corner that was noted at another time than it was passed, and what says so."""

    at: int  # which crossing of the notebook it is, counted from nought
    point: Waypoint  # as it was noted
    late_s: float  # how late, and less than nought for one that was noted early
    doubt_s: float
    before: Block | None
    after: Block | None
    # When what others heard has the walk getting to it, and going on, as this walk notes its
    # corners. None where they were not down both of its blocks.
    heard: tuple[datetime, datetime] | None

    @property
    def fits(self) -> datetime:
        """When it would have been passed for the rest to fit, to the second."""
        return (self.point.time - timedelta(seconds=round(self.late_s))).replace(microsecond=0)


@dataclass(frozen=True)
class CornersChecked:
    """The corners of a notebook, set against the pace of its walk and what others heard."""

    points: tuple[Waypoint, ...]
    off: tuple[Misnoted, ...] = ()  # in the order they were passed
    asked: int = 0  # how many can be told of: with a block on either side, or heard by others
    heard: int = 0  # and at how many of those what others heard had a say
    outings: tuple[str, ...] = ()  # which others those were
    speed: float = 0.0  # of the walk, in metres a second
    spread: float = 0.0  # how far from the pace around it a block usually is, as a share of it
    shows_s: float = inf  # how far off one between two blocks has to be, for it to show
    # How late all of them were noted alike, by what others heard. None where they had no say.
    whole_s: float | None = None
    # How far from when it was passed a corner of it was noted, at the median, the ends aside.
    hand_s: float | None = None
    # Which of them the walk was at, by what others heard, and the ones that it was not.
    there: tuple[int, ...] = ()
    elsewhere: tuple[Elsewhere, ...] = ()
    # With all of it off, the others whose notebooks may as well be the ones that are.
    or_else: tuple[str, ...] = ()

    @property
    def all_off(self) -> bool:
        """Whether it is the notebook that is off, by more than one that is right ever is."""
        return self.whole_s is not None and abs(self.whole_s) >= WHOLE_OFF_S

    @property
    def another(self) -> bool:
        """Whether the walk was somewhere else at most of them, as when a log is given with the
        notebook of another."""
        return len(self.elsewhere) > max(LEAST_HEARD - 1, len(self.there))

    @property
    def none_of_it(self) -> bool:
        """Whether none of it is where the walk was when it says, for one reason or the other."""
        return self.all_off or self.another

    @property
    def loose(self) -> bool:
        """Whether they were noted from further off, one and all, than ones that are noted with
        care ever are."""
        return self.hand_s is not None and self.hand_s >= HAND_S

    @property
    def well(self) -> bool:
        """Whether nothing of it looks off."""
        return not (self.off or self.elsewhere or self.all_off or self.loose)


# --- What there is to say of a corner ------------------------------------------


@dataclass(frozen=True)
class _Said:
    """What there is to say of when a corner was passed, each in seconds that it was noted late."""

    before: Measured | None = None  # by how long the block before it took
    after: Measured | None = None  # and the one after it
    came: Measured | None = None  # by when what others heard has the walk getting to it
    went: Measured | None = None  # and going on from it
    # The two blocks again, by the pace of the walk up to the corner, and by that of the walk from
    # it on. None where nobody asks whether it changed.
    earlier: tuple[Measured | None, Measured | None] | None = None
    later: tuple[Measured | None, Measured | None] | None = None

    @property
    def heard(self) -> bool:
        """Whether what others heard has a say of it."""
        return self.came is not None or self.went is not None

    @property
    def all(self) -> tuple[Measured | None, ...]:
        return self.before, self.after, self.came, self.went

    def noted_later(self, seconds: float) -> _Said:
        """The same of a corner that was noted so many seconds after this one, which makes each
        of them as many more."""

        def than(one: Measured | None) -> Measured | None:
            return None if one is None else (one[0] + seconds, one[1])

        return _Said(
            than(self.before),
            than(self.after),
            than(self.came),
            than(self.went),
            None if self.earlier is None else (than(self.earlier[0]), than(self.earlier[1])),
            None if self.later is None else (than(self.later[0]), than(self.later[1])),
        )


@dataclass(frozen=True)
class _Verdict:
    """What a corner noted at another time would explain."""

    late_s: float
    doubt_s: float
    better: float  # by how much, than whatever else explains it best
    left: float  # what it leaves unexplained
    gain: float  # what it explains of all there is


def _cost(said: _Said, *ranges: tuple[float, float]) -> float:
    """How badly an explanation fits what is said, which it has each measure of between two
    numbers: how far from there each is, in times its own doubt, squared so as to add up."""
    return sum(
        (max(low - one[0], one[0] - high, 0.0) / one[1]) ** 2
        for one, (low, high) in zip(said.all, ranges, strict=True)
        if one is not None
    )


def _at_another_pace(said: _Said) -> float:
    """How badly it fits a corner noted when it was that the walk went on at another pace from
    somewhere along one of its two blocks, or from the corner itself.

    That block took anything between what it takes at one pace and at the other, and the other
    block what it takes at the pace of its own side.
    """
    if said.earlier is None or said.later is None:
        return inf

    def between(one: Measured | None, other: Measured | None) -> float:
        if one is None or other is None:
            return 0.0
        low, high = sorted((one[0], other[0]))
        return (max(low, -high, 0.0) / one[1]) ** 2

    (before, after), (before_later, after_later) = said.earlier, said.later
    blocks = min(
        between(before, before_later) + between(after_later, after_later),
        between(before, before) + between(after, after_later),
    )
    return blocks + _cost(_Said(came=said.came, went=said.went), *[(0.0, 0.0)] * 4)


def _explained(said: _Said) -> _Verdict | None:
    """How much better a corner noted at another time explains what is said of it than anything
    else does, or None where nothing is said.

    One that was noted late, or early, has every measure at the one number. A wait has the block
    that it was on taking longer, and what the others heard has the walk at the corner from when
    it got there to when it went on, where a corner that was only noted late has both at one
    moment. Somebody who hurried has a block that took less, and passed the corner when it was
    noted. Somebody who got on a bus has blocks that take long up to there and little from there
    on (`_at_another_pace`). And with this corner right and that of the others not, both blocks
    took what they take and what the others say is anything.

    So by the pace alone it takes a block that is too long and one that is too short, side by
    side, and a corner with one block has nothing said of it. Each of these is here for a corner
    that was right and was named. Without the hurry, a block of Dolores gone down in half of its
    time had one named beside it 91 times out of 126, and without the bus, a walk that went on at
    twice its pace from a corner had that one named 35 times out of 117.
    """
    there = [one for one in said.all if one is not None]
    if not there:
        return None
    weights = [1 / doubt**2 for _, doubt in there]
    late = sum(k * value for k, (value, _) in zip(weights, there, strict=True)) / sum(weights)
    longer = inf if said.before is None else max(said.before[0], 0.0)
    slower = -inf if said.after is None else min(said.after[0], 0.0)
    right, anything = (0.0, 0.0), (-inf, inf)
    noted = _cost(said, *[(late, late)] * 4)
    waited = _cost(said, (0.0, inf), (-inf, 0.0), (0.0, longer), (slower, 0.0))
    hurried = _cost(said, (-inf, 0.0), (0.0, inf), right, right)
    misled = _cost(said, right, right, anything, anything)
    return _Verdict(
        late,
        1 / sqrt(sum(weights)),
        min(waited, hurried, misled, _at_another_pace(said)) - noted,
        noted,
        _cost(said, right, right, right, right) - noted,
    )


# --- A walk, with each corner at any moment ------------------------------------


@dataclass(frozen=True)
class _Leg:
    """From one crossing of the notebook to the next."""

    key: tuple[str, str]  # as a map has it
    back: bool  # whether it was walked from the end that a map has second
    stop: bool  # at one corner all along, which says nothing of a pace
    length_m: float | None  # None for one that has none, or that nobody knows


def _leg(start: Waypoint, end: Waypoint, length_m: float | None) -> _Leg:
    first, second, _ = canonical(start.name, end.name, 0.0)
    stop = is_stop(start.name, end.name)
    if length_m is None and start.coordinates and end.coordinates:
        length_m = distance_metres(*start.coordinates, *end.coordinates)
    return _Leg(
        (folded(first), folded(second)),
        first != start.name,
        stop,
        None if stop else length_m or None,
    )


def _segment(one: Fingerprint) -> int:
    """Which leg of its notebook a fingerprint is on."""
    return int(one.as_written.walk.rpartition("#")[2])


def _evenly(curve: Sequence[tuple[float, float]], steps: int) -> list[float]:
    """How like a scan is to a stretch at both of its ends and at so many steps from one to the
    other, out of the points of it that there is something to say of.

    Worked out once for each scan and asked for by its number, since a corner is put at a
    hundred moments and every scan around it is somewhere else at each.
    """
    found = []
    for step in range(steps + 1):
        fraction = step / steps
        index = bisect_right(curve, (fraction, inf))
        (low, one), (high, other) = curve[max(index - 1, 0)], curve[min(index, len(curve) - 1)]
        beside = (fraction - low) / (high - low) if high > low else 0.0
        found.append(one + (other - one) * beside)
    return found


@dataclass(frozen=True)
class _Paced:
    """The two blocks of a corner, at the pace of the walk around it."""

    before: Block | None
    after: Block | None
    speed: float  # which is so many metres a second
    # How late they have it at the pace of the walk up to it, and at that of the walk from it on.
    earlier: tuple[Measured | None, Measured | None]
    later: tuple[Measured | None, Measured | None]


def _late(before: Block | None, after: Block | None) -> tuple[Measured | None, Measured | None]:
    """How late the two blocks of a corner have it: the one before by how much longer it took than
    it takes, and the one after by how much less."""
    return (
        None if before is None else (before.took_s - before.usual_s, before.doubt_s),
        None if after is None else (after.usual_s - after.took_s, after.doubt_s),
    )


class _Walk:
    """A walk as its corners are looked at: by how long each block took, and by what its scans
    heard next to what others did. Times are in seconds from its first corner."""

    def __init__(
        self,
        points: Sequence[Waypoint],
        own: Sequence[Fingerprint],
        others: Sequence[Fingerprint],
        around: Around | None = None,
    ) -> None:
        """:param around: what those others heard, where it has been worked out for another walk."""
        self.began = points[0].time
        lengths = {_segment(one): one.place.length_m for one in own}
        self.legs = [
            _leg(start, end, lengths.get(index))
            for index, (start, end) in enumerate(pairwise(points))
        ]
        self.scans = sorted(
            (
                (self.seconds(one.time), InView(list(one.networks), one.swept))
                for one in own
                if one.time is not None
            ),
            key=lambda scan: scan[0],
        )
        passes = _last_passes(others)
        there = {leg.key: passes[leg.key] for leg in self.legs if leg.key in passes}
        self.outings = tuple(
            sorted({one.outing for some in there.values() for each in some for one in each})
        )
        # As rare as each network is in the whole of the map, and not in what is asked of it.
        self.around = around or Around(
            (one for some in passes.values() for each in some for one in each), key_weights(others)
        )
        self.levels = self.around.levels
        self.ways = {key: _way_of(some) for key, some in there.items()}
        self.curves: dict[tuple[int, int], list[float] | None] = {}
        self.said: dict[tuple[float, ...], tuple[float | None, float | None] | None] = {}

    def seconds(self, moment: datetime) -> float:
        return (moment - self.began).total_seconds()

    def where(self, points: Sequence[Waypoint], *moments: Sequence[float]) -> WhereItWas:
        """At which of its corners it was, by what others heard, at any of the moments that each is
        said to have been passed (`enodia.astray`)."""
        blocks = [(leg.key, leg.length_m) for leg in self.legs]
        return elsewhere(points, moments, blocks, self.scans, self.around)

    def paces(self, times: Sequence[float]) -> tuple[list[_Paced], float]:
        """The two blocks of each corner, with the speed around it, and how far from that a
        block of this walk usually is, as a share of it.

        The speed around a block and not that of the whole walk: on foot in Dolores it went
        from 1.3 to 1.7 m/s and back within forty minutes. Nor are the corner's own blocks in
        it, which is what is being asked about.
        """
        speeds = {
            index: log(leg.length_m / (end - start))
            for index, (leg, (start, end)) in enumerate(
                zip(self.legs, pairwise(times), strict=True)
            )
            if leg.length_m is not None and end > start
        }

        known = list(speeds)

        def around(*own: int) -> float:
            here = bisect_left(known, own[0])
            there = known[max(here - NEAREST_BLOCKS, 0) : here + len(own) + NEAREST_BLOCKS]
            near = sorted(
                (one for one in there if one not in own),
                key=lambda one: min(abs(one - each) for each in own),
            )
            return median(speeds[one] for one in near[:NEAREST_BLOCKS])

        usual = median(abs(speed - around(index)) for index, speed in speeds.items())
        spread = max(1.4826 * usual, LEAST_SPREAD)

        def beside(blocks: Iterable[int], own: int, otherwise: float) -> float:
            # A side with no other block has the pace of the corner's own.
            near = [speeds[one] for one in blocks if one in speeds][:BESIDE_BLOCKS]
            return median(near) if near else speeds.get(own, otherwise)

        def block(index: int, pace: float) -> Block | None:
            if index not in speeds:
                return None
            usual_s = (self.legs[index].length_m or 0.0) / exp(pace)
            return Block(
                times[index + 1] - times[index],
                usual_s,
                hypot(spread * usual_s, PRESSED_WITHIN_S),
            )

        found = []
        for at in range(len(times)):
            here = around(at - 1, at)
            earlier = beside(range(at - 2, -1, -1), at - 1, here)
            later = beside(range(at + 1, len(self.legs)), at, here)
            found.append(
                _Paced(
                    block(at - 1, here),
                    block(at, here),
                    exp(here),
                    _late(block(at - 1, earlier), block(at, earlier)),
                    _late(block(at - 1, later), block(at, later)),
                )
            )
        return found, spread

    def likeness(self, scan: int, leg: int) -> list[float] | None:
        """How like one of the scans is to a leg, from where it was walked from to where it was
        walked to, by what others heard down it. None where nobody else has been."""
        if (scan, leg) not in self.curves:
            way = self.legs[leg]
            there = self.levels.likeness(way.key, self.scans[scan][1])
            if there is not None and way.back:
                there = [(1.0 - fraction, cosine) for fraction, cosine in reversed(there)]
            steps = max(round((way.length_m or BLOCK_M) / LEVELS_STEP_M), 10)
            self.curves[scan, leg] = None if there is None else _evenly(there, steps)
        return self.curves[scan, leg]

    def heard_at(self, at: int, times: Sequence[float]) -> tuple[float | None, float | None] | None:
        """What `put` says of a corner, worked out once for each moment that it and the two beside
        it are at: with one of them put somewhere else, the rest have no more said of them."""
        where = at, *times[max(at - 1, 0) : at + 2]
        if where not in self.said:
            self.said[where] = self.put(at, times)
        return self.said[where]

    def put(self, at: int, times: Sequence[float]) -> tuple[float | None, float | None] | None:
        """By how many seconds a corner was noted later than the walk got to it, and than it
        went on from it, by what others heard down its two blocks. None where they were not
        down both, and in place of either of the two where there is no such thing: a walk never
        gets to its first corner, nor goes on from its last. A stop on two lines is the end of
        what came before it and the beginning of the rest.

        The corner is put at each second in turn. The scans before it are then shared out down
        the block before by the clock and the ones after it down the block after, and what is
        added up is how like each is to what was heard where that puts it. Getting there and
        going on are asked apart, with every scan between the two at the corner, since that is
        what tells a corner that was noted late from one that was waited at.
        """
        first = at == 0 or self.legs[at - 1].stop
        last = at == len(self.legs) or self.legs[at].stop
        if first and last:
            return None
        noted = times[at]
        low = times[at - 1] if at else -inf
        high = times[at + 1] if at + 1 < len(times) else inf
        between = [index for index, (when, _) in enumerate(self.scans) if low <= when < high]
        asked = []
        for index in between[:: -(-len(between) // SCANS_ASKED) or 1]:
            before = NOWHERE if first else self.likeness(index, at - 1)
            after = NOWHERE if last else self.likeness(index, at)
            if before is not None and after is not None:
                asked.append((self.scans[index][0], before, after))
        start, end = max(low + APART_S, noted - REACH_S), min(high - APART_S, noted + REACH_S)
        if len(asked) < LEAST_HEARD or end <= start:
            return None
        sides = 2 - first - last
        here = [(before[-1] + after[0]) / sides for _, before, after in asked]
        down, on = len(asked[0][1]) - 1, len(asked[0][2]) - 1  # how many steps each block has
        best = came = None
        for step in range(int((end - start) / STEP_S) + 1):
            moment = start + step * STEP_S
            arrived = waiting = left = 0.0
            for (when, before, after), corner in zip(asked, here, strict=True):
                if when < moment:
                    arrived += (
                        corner if first else before[round((when - low) / (moment - low) * down)]
                    )
                    waiting += corner
                else:
                    left += corner if last else after[round((when - moment) / (high - moment) * on)]
            if came is None or arrived - waiting > came[0]:
                came = arrived - waiting, moment
            if best is None or came[0] + waiting + left > best[0]:
                best = came[0] + waiting + left, came[1], moment
        assert best is not None  # there is one moment to try at the least
        return None if first else noted - best[1], None if last else noted - best[2]

    def whole(self, times: Sequence[float], reach_s: int = WHOLE_S) -> float | None:
        """By how many seconds all of the corners were noted late alike, by what others heard, up
        to so many of them.

        No pace shows it, and with every corner of it 40 s off a notebook has none that is at
        odds with the next. It is what comes of a watch that is not with the clock of the log,
        and of a name out of its place, which has every one after it at the corner before.

        Not to be asked where others were down too little of the walk to have a say of its
        corners. With a single block of Dolores in the map, the notebook of one that had been
        down it was at times put a minute off, with that block out from under its scans.
        """
        # By how late they may have been noted, how like each scan is to what was heard there.
        each = {
            late: [*self.alike(times, late).values()]
            for late in range(-reach_s, reach_s + 1, WHOLE_STEP_S)
        }
        # With an end of the walk alone on a block or two, those few may be like anything.
        enough = max(LEAST_HEARD, max(map(len, each.values())) / 2)
        able = [(late, sum(some) / len(some)) for late, some in each.items() if len(some) >= enough]
        return float(max(able, key=lambda one: one[1])[0]) if able else None

    def alike(self, times: Sequence[float], late: float = 0.0) -> dict[int, float]:
        """How like what others heard some of the scans are, with every corner so much earlier: each
        by which scan it is, of those that this has down a block where anybody was."""
        found = {}
        for number in range(0, len(self.scans), -(-len(self.scans) // WHOLE_ASKED) or 1):
            when = self.scans[number][0] + late
            leg = bisect_right(times, when) - 1
            if not 0 <= leg < len(self.legs) or self.legs[leg].stop:
                continue
            there = self.likeness(number, leg)
            if there is not None:
                part = (when - times[leg]) / (times[leg + 1] - times[leg])
                found[number] = there[round(part * (len(there) - 1))]
        return found

    def way(self, at: int) -> float:
        """Which way the others went down the two blocks of a corner: 1 where all of them went
        as this walk did, -1 where all went the other, and in between where some did each."""
        ways = [
            (many, -way if leg.back else way)
            for leg in self.legs[max(at - 1, 0) : at + 1]
            if not leg.stop
            for many, way in [self.ways[leg.key]]
        ]
        return sum(many * way for many, way in ways) / sum(many for many, _ in ways)


def _last_passes(
    others: Iterable[Fingerprint],
) -> dict[tuple[str, str], list[list[Fingerprint]]]:
    """The last of the passes down each stretch of a map, each in the order it was walked."""
    found: dict[tuple[str, str], dict[str, list[Fingerprint]]] = {}
    for one in sorted(others, key=_moment):
        found.setdefault(one.place.key, {}).setdefault(one.walk, []).append(one)
    # In the order that each began, since that is the order their first scans came in.
    return {key: list(there.values())[-PASSES_ASKED:] for key, there in found.items()}


def _moment(one: Fingerprint) -> float:
    return 0.0 if one.time is None else one.time.timestamp()


def _way_of(passes: Sequence[Sequence[Fingerprint]]) -> tuple[int, float]:
    """How many fingerprints some passes down a stretch have, and which way they went down it:
    from -1, all of them from the end that a map has second, to 1, all from its first."""
    ways = 0
    for one in passes:
        gone = one[-1].place.fraction - one[0].place.fraction
        ways += len(one) * ((gone > 0) - (gone < 0))
    many = sum(map(len, passes))
    return many, ways / many


@dataclass(frozen=True)
class _Lags:
    """What the word of others on every corner of an outing is off by, and give or take how much
    what is left of it is.

    A scan is dated when its sweep ends and has heard what was around for some seconds before,
    so each outing is placed ahead of what it heard, by its own number of metres. An outing that
    went the same way as the others is off by the difference between the two, and one that went
    the other way by the sum. The third outing of Dolores was put 4 s late by the other two down
    the blocks that they went the same way, and 4 s early down the rest. With both taken out,
    what the others said of a corner that its GPS had timed was 2.4 s off, where it was 4.7 s off
    with only the median taken out.
    """

    own_s: float = 0.0
    theirs_m: float = 0.0
    doubt_s: float = LEAST_DOUBT_S

    def taken_out(self, late: float, way: float, speed: float) -> float:
        return late - self.own_s + self.theirs_m * way / speed


def _lags(
    put: Mapping[int, tuple[float | None, float | None]], walk: _Walk, speeds: Sequence[float]
) -> _Lags | None:
    """How late others have a walk everywhere, out of what they say of each of its corners. None
    with too few of those to tell a lag from a corner that is off."""
    if len(put) < LEAST_HEARD:
        return None
    rows = [
        (-walk.way(at) / speeds[at], late)
        for at, both in put.items()
        for late in both
        if late is not None
    ]
    own_prior, their_prior = (HEARD_WITHIN_S / OWN_LAG_S) ** 2, (HEARD_WITHIN_S / THEIR_LAG_M) ** 2
    weights = [1.0] * len(rows)
    found = _Lags()
    for _ in range(25):  # until a corner that is far off counts for next to nothing in it
        ones = sum(weights) + own_prior
        ways = sum(k * way for k, (way, _) in zip(weights, rows, strict=True))
        squares = sum(k * way**2 for k, (way, _) in zip(weights, rows, strict=True)) + their_prior
        lates = sum(k * late for k, (_, late) in zip(weights, rows, strict=True))
        both = sum(k * way * late for k, (way, late) in zip(weights, rows, strict=True))
        whole = ones * squares - ways * ways
        own, theirs = (lates * squares - both * ways) / whole, (ones * both - ways * lates) / whole
        left = [abs(late - own - theirs * way) for way, late in rows]
        size = 1.4826 * median(left)
        found = _Lags(own, theirs, max(size, LEAST_DOUBT_S))
        weights = [1 / (1 + (each / (2 * max(size, 1.0))) ** 2) for each in left]
    return found


# --- The corners of a notebook -------------------------------------------------


def check_corners(result: Reconciliation, known: Sequence[Fingerprint] = ()) -> CornersChecked:
    """Which corners of the notebook of a walk were noted at another time than they were passed.

    :param result: the walk, placed by its notebook (`reconcile`).
    :param known: the fingerprints of a map (`read_map`), for what other outings heard down the
        same blocks to have a say. The walk's own may be among them.
    """
    return check_points(result.waypoints, fingerprints_from(result, outing_name(result)), known)


def check_points(
    points: Sequence[Waypoint], own: Sequence[Fingerprint], known: Sequence[Fingerprint] = ()
) -> CornersChecked:
    """`check_corners` of a walk by the fingerprints of it that there are, as in a map.

    :param points: the crossings of the notebook, in the order they were walked.
    :param own: what the walk heard, placed between them.
    :param known: a map, with the walk in it or not. Neither that nor what another laptop heard that
        went along with it says anything of its own notebook (`_but_for`).

    What explains the most is put right first, one corner or some in a row, and the rest are
    looked at again. A late corner leaves a short block to the next one and has what others heard
    at odds with both of its neighbours, so with it still where it was noted each of the three
    looks off, and with it put right the other two do not.
    """
    if len(points) < 2 or all(one.time is None for one in own):
        return CornersChecked(tuple(points))
    walk = _Walk(points, own, in_the_words_of(own, _but_for(own, known)))
    return _and_where(walk, _checked(walk, points))


def _without(own: Sequence[Fingerprint], known: Iterable[Fingerprint]) -> list[Fingerprint]:
    """What a map has that is of other walks than one."""
    during = [one.time for one in own if one.time is not None]
    first, last = min(during), max(during)
    names = {walk_of(one.as_written.outing) for one in own}

    def its_own(one: Fingerprint) -> bool:
        name = one.as_written.outing
        if name:
            return walk_of(name) in names
        # A map from before the walks had names says of each scan when it was and no more.
        return one.time is not None and first <= one.time <= last

    return [one for one in known if not its_own(one)]


def _but_for(own: Sequence[Fingerprint], known: Iterable[Fingerprint]) -> list[Fingerprint]:
    """What a map has that is of nobody who was on a walk: neither what it has of the walk itself
    nor what another laptop heard that went along, which was placed by the same notes or by ones
    made at the same corners. Of somebody who was with it for some blocks, it is without those.

    It was without all that anybody heard while the walk was going on. Of some people who go out to
    map at the same hour, each down streets of their own, none had a say then in what the rest had
    noted: with two of the walks of Dolores set to the hour of the third, that one had 2 of its 39
    corners where they have them, and on any other day all of them.
    """
    rest = [one for one in _without(own, known) if one.time is not None]
    outings, passes = made_beside(rest, (replace(one, walk="") for one in own))
    outings, passes = outings - {""}, passes - {""}
    return [one for one in rest if one.outing not in outings and one.walk not in passes]


def _and_where(walk: _Walk, checked: CornersChecked) -> CornersChecked:
    """What was made of when each corner of a notebook was noted, with the ones that the walk was
    not at (`enodia.astray`).

    With a watch some minutes off most of them are at places that the walk got to later, or had
    left. What others heard down the blocks says how many seconds that is, up to a minute and a half
    (`whole`), and of a watch that was five minutes off it said some number of those all the same.
    So where most of them are not where the walk was it is looked for as far as a watch may be off,
    and no number is said that does not put most of them where it was. For the notebook of another
    walk there is none, unless both went past the same corners in the same order. On the three
    outings of Dolores a watch that was off had no corner anywhere else, for the seconds that it was
    said to be off by. And the notebook of another walk had 21 or more, and 2 at the most where the
    walk was.

    Nor is it one that is as far as that looks. By a watch that was ten minutes off, a walk that was
    right was a minute and a half early, and it was at none of its corners by that. In maps made at
    random it was so of 24 walks, and 17 of them were right.
    """
    points = checked.points
    noted = [walk.seconds(one.time) for one in points]
    late = {one.at: one.late_s for one in checked.off}
    righted = [when - late.get(at, 0.0) for at, when in enumerate(noted)]

    def earlier(seconds: float) -> list[float]:
        return [when - seconds for when in righted]

    whole = checked.whole_s
    found = walk.where(points, noted, righted)
    if len(found.elsewhere) > len(found.there):
        whole = walk.whole(righted, WATCH_S)
        moved = WhereItWas() if whole is None else walk.where(points, earlier(whole))
        # By one corner that was noted late, and nobody else at any other, all of them would be.
        if len(moved.there) > max(LEAST_HEARD - 1, len(moved.elsewhere), len(found.elsewhere) / 2):
            found = moved
        else:
            whole = None
    elif whole is not None and checked.all_off:
        # The end of where it looks is no number, since what it was the most like may be further on.
        whole = whole if abs(whole) < WHOLE_S else None
        found = found if whole is None else walk.where(points, noted, righted, earlier(whole))
    checked = replace(checked, whole_s=whole, there=found.there, elsewhere=found.elsewhere)
    if not checked.all_off:
        return checked
    # It is the word of one notebook against that of the other where there is but one.
    return replace(
        checked, outings=walk.outings, or_else=walk.outings if len(walk.outings) == 1 else ()
    )


def _checked(walk: _Walk, points: Sequence[Waypoint]) -> CornersChecked:
    """`check_corners` of a walk that is ready to be asked about, by when a notebook has each of
    its corners, but for where the walk was at each."""
    noted = [walk.seconds(one.time) for one in points]
    walked = [leg for leg, (a, b) in zip(walk.legs, pairwise(noted), strict=True) if b > a]
    if sum(leg.length_m is not None for leg in walked) < LEAST_BLOCKS:
        return CornersChecked(tuple(points))

    looked = _Looked(walk, noted, noted)
    hand = [abs(one.late_s) for said in looked.each()[1:-1] if (one := _explained(said))]
    right: set[int] = set()
    while found := _put_right_next(looked, points, right):
        looked, late = found
        right.update(late)
    said: dict[int, Misnoted] = {}
    asked = sorted(right)  # each of them once more, with all of the others right
    while asked:
        at = asked.pop(0)
        one = looked.misnoted(at, points[at])
        looked = looked.moved({at: 0.0 if one is None else one.late_s})
        if one is not None:
            said[at] = one
            continue
        # It is not off after all, and it had a part in what was said of the one before it. The
        # one after it has not been asked yet, or was not off either.
        said.pop(at, None)
        if at - 1 in said:
            asked.append(at - 1)
    off = []
    for at, one in sorted(said.items()):
        before, after = looked.as_noted(at, one.before, one.after)
        off.append(replace(one, late_s=noted[at] - looked.times[at], before=before, after=after))
    each = looked.each()
    told = [said for said in each if (said.before and said.after) or said.heard]
    heard_at = sum(said.heard for said in told)
    # One with a block on one side alone shows only where it is the short one that it has.
    shows = sorted(
        _shows(said, paced.speed)
        for said, paced in zip(each, looked.paces, strict=True)
        if said.before and said.after
    )
    speeds = [
        leg.length_m / (b - a)
        for leg, (a, b) in zip(walk.legs, pairwise(looked.times), strict=True)
        if leg.length_m is not None and b > a
    ]
    return CornersChecked(
        tuple(points),
        tuple(off),
        len(told),
        heard_at,
        walk.outings if heard_at else (),
        median(speeds),
        looked.spread,
        shows[ceil(AT_MOST_CORNERS * len(shows)) - 1] if shows else inf,
        walk.whole(looked.times) if heard_at else None,
        median(hand) if hand else None,
    )


def _put_right_next(
    looked: _Looked, points: Sequence[Waypoint], right: set[int]
) -> tuple[_Looked, dict[int, float]] | None:
    """The walk with one more of its corners put right, or some in a row, and by how many seconds
    each: those that explain the most of what was measured. None where there are no more.

    One by itself is only asked whether it is off once all of them are right, since with several
    that are not the pace around it is still of no use. But there is nothing that some in a row
    do not explain, with enough of them put somewhere else. So those are only taken where each
    of them is off with the others right, or else without the one that is not and is the least.
    """
    found = [
        one for one in (*looked.off_as_heard(), *looked.struck_out()) if right.isdisjoint(one.late)
    ]
    while found:
        most = max(found, key=lambda one: one.explains)
        found.remove(most)
        moved = looked.moved(most.late)
        alone = len(most.late) == 1
        not_off = [at for at in most.late if not alone and not moved.misnoted(at, points[at])]
        if not not_off:
            return moved, most.late
        out = min(not_off, key=lambda at: abs(most.late[at]))
        found += looked.put_apart([at for at in most.late if at < out])
        found += looked.put_apart([at for at in most.late if at > out])
    return None


@dataclass(frozen=True)
class _Found:
    """One corner that looks off, or some in a row, by how many seconds late each of them would
    be, and how much of what is measured that explains."""

    explains: float
    late: dict[int, float]


class _Looked:
    """A walk with each of its corners at some moment, and what there is to say of it there."""

    def __init__(self, walk: _Walk, noted: Sequence[float], times: Sequence[float]) -> None:
        self.walk = walk
        self.noted = noted
        self.times = times
        self.paces, self.spread = walk.paces(times)
        # How much less each block took than it takes, which is how late it has the corner before.
        self.blocks = [_late(one.before, one.after)[1] for one in self.paces[:-1]]
        said = {at: walk.heard_at(at, times) for at in range(len(times))}
        self.heard = {at: late for at, late in said.items() if late is not None}
        self.lags = _lags(self.heard, walk, [one.speed for one in self.paces])

    def moved(self, late: Mapping[int, float]) -> _Looked:
        """The same walk with one of its corners, or some in a row, so many seconds before each
        was noted, though after the one before it and before the next."""
        times = list(self.times)
        to = {at: self.noted[at] - seconds for at, seconds in late.items()}
        later = {at for at in to if to[at] > times[at]}
        # Each once the one that would be in its way is out of it.
        for at in (*sorted(to.keys() - later), *sorted(later, reverse=True)):
            low = times[at - 1] + APART_S if at else -inf
            high = times[at + 1] - APART_S if at + 1 < len(times) else inf
            if low < high:
                times[at] = min(max(to[at], low), high)
        return _Looked(self.walk, self.noted, times)

    def each(self) -> list[_Said]:
        """What there is to say of each corner."""
        found = []
        for at, one in enumerate(self.paces):
            came = went = None
            if self.lags is not None and at in self.heard:
                way = self.walk.way(at)
                came, went = (
                    None
                    if late is None
                    else (self.lags.taken_out(late, way, one.speed), self.lags.doubt_s)
                    for late in self.heard[at]
                )
            before, after = _late(one.before, one.after)
            found.append(_Said(before, after, came, went, one.earlier, one.later))
        return found

    def off_as_heard(self) -> list[_Found]:
        """The corners that others had a say of and are off, with the rest where they are."""
        found = []
        for at, (said, paced) in enumerate(zip(self.each(), self.paces, strict=True)):
            verdict = _explained(said) if said.heard else None
            if verdict is not None and _is_off(said, verdict, paced.speed):
                found.append(_Found(verdict.gain, {at: verdict.late_s}))
        return found

    def struck_out(self) -> list[_Found]:
        """The corners that would have to be struck out of the notebook for what is left of it to
        go at the pace of the walk, with the ones that are in a row together.

        Without a corner the two blocks beside it are one, and that takes what the two take
        whenever the corner was passed. So a notebook is cut up into stretches of one block or
        more. Each costs how far it is from the time that it takes, and every corner that is
        inside of one what it takes to say that a corner is off. The cheapest way to cut it up is
        the answer, and it is come by from the first corner to the last, out of the cheapest way
        to get to each.

        They are asked about all at once since one by one they are not to be told. With two in a
        row off, neither may look it by its own two blocks. And one that is right, between two
        that are late, has a block before it that took less and one after it that took longer, as
        if it was the one that is off, and early.

        A block by itself may have been waited on, or hurried down, and that is the most that it
        costs (`WAITED`). While it cost whatever it was far from, what somebody had waited was
        shared out among the corners after it. In thirty notebooks of Dolores with every corner
        as it was noted, and three waits in each that nobody had written down, 51 corners were
        named by the pace alone. Now none is.
        """
        ways = [(0.0, 0)]  # what it costs to get to each corner, and from which
        for end in range(1, len(self.times)):
            cheapest = inf, end - 1
            less = squares = 0.0
            for start in range(end - 1, -1, -1):
                block = self.blocks[start]
                corners = end - start - 1
                if block is None:  # which nothing is to be said of, and by itself it costs nothing
                    if not corners:
                        cheapest = ways[start][0], start
                    break
                less += block[0]
                squares += block[1] ** 2
                off = less**2 / squares
                cost = BETTER_ALONE * corners + off if corners else min(off, WAITED)
                cheapest = min(cheapest, (ways[start][0] + cost, start))
            ways.append(cheapest)
        found = []
        end = len(self.times) - 1
        while end:
            start = ways[end][1]
            found += self.put_apart(range(start + 1, end))
            end = start
        return found

    def put_apart(self, some: Sequence[int]) -> list[_Found]:
        """Some corners in a row, each as late as it takes for the blocks that they are between
        to take what those take, or nothing for none."""
        if not some:
            return []
        blocks = [one for one in self.blocks[some[0] - 1 : some[-1] + 1] if one is not None]
        # What they took too little or too much of between them all is not for the corners to
        # explain, and it is shared out by how much doubt there is about each block.
        all_less = sum(less for less, _ in blocks)
        share = all_less / sum(doubt**2 for _, doubt in blocks)
        late, longer = {}, 0.0
        for at, (less, doubt) in zip(some, blocks[:-1], strict=True):
            longer += share * doubt**2 - less
            late[at] = longer
        explains = sum((less / doubt) ** 2 for less, doubt in blocks) - all_less * share
        return [_Found(explains - BETTER_ALONE * len(some), late)]

    def misnoted(self, at: int, point: Waypoint) -> Misnoted | None:
        """A corner as it was noted, with the rest of them where they are, or None where it is
        not off."""
        # One of two in a row can have been noted when the other had been passed, or before it
        # was. It is asked about as near to there as a corner can be, and the rest is added.
        there = self.moved({at: 0.0})
        past = self.noted[at] - there.times[at]
        said, paced = there.each()[at].noted_later(past), there.paces[at]
        verdict = _explained(said)
        if verdict is None or not _is_off(said, verdict, paced.speed):
            return None
        heard = None
        came, went = said.came or said.went, said.went or said.came
        if came is not None and went is not None:
            heard = (
                point.time - timedelta(seconds=round(came[0])),
                point.time - timedelta(seconds=round(went[0])),
            )
        before, after = self.as_noted(at, paced.before, paced.after)
        return Misnoted(at, point, verdict.late_s, verdict.doubt_s, before, after, heard)

    def as_noted(
        self, at: int, before: Block | None, after: Block | None
    ) -> tuple[Block | None, Block | None]:
        """The two blocks of a corner by when it was noted, with the rest of them where they are.
        None of one that would have taken no time, or less."""

        def that_took(block: Block, seconds: float) -> Block | None:
            return replace(block, took_s=seconds) if seconds > 0 else None

        noted = self.noted[at]
        return (
            None if before is None else that_took(before, noted - self.times[at - 1]),
            None if after is None else that_took(after, self.times[at + 1] - noted),
        )


def _is_off(said: _Said, verdict: _Verdict, speed: float) -> bool:
    """Whether a corner is to be said to be off: far enough for the map to be the worse for it,
    and with that explaining what there is much better than anything else, and twice as well."""
    enough = BETTER_BY if said.heard else BETTER_ALONE
    return abs(verdict.late_s) * speed >= AT_CORNER_M and verdict.better >= max(
        enough, verdict.left
    )


def _shows(said: _Said, speed: float) -> float:
    """How many seconds off a corner like one has to be for it to be said to be nearly always:
    with three times as much as each measure may be off by to spare."""
    enough = (sqrt(BETTER_BY if said.heard else BETTER_ALONE) + NEARLY_ALWAYS) ** 2
    a_second_off = []
    for way in (1.0, -1.0):
        before, after, came, went = (None if one is None else (way, one[1]) for one in said.all)
        a_second_off.append(_explained(_Said(before, after, came, went)))
    # Every explanation is as far from a corner twice as late as twice from this one.
    better = min(0.0 if one is None else one.better for one in a_second_off)
    late = max(ceil(sqrt(enough / better)), ceil(AT_CORNER_M / speed)) if better > 0 else inf
    return late if late <= REACH_S else inf


# --- The walks of a map ---------------------------------------------------------


class NotedChecked(NamedTuple):
    """Some corners in a row of a notebook that was read out of a map, set against its walk and
    against other walks."""

    first: int  # which crossing of the notebook the first of them is
    checked: CornersChecked

    def off(self, at: int) -> Misnoted | None:
        """What is said of when a crossing of the notebook was noted, where it is off."""
        return next((one for one in self.checked.off if one.at + self.first == at), None)

    def elsewhere(self, at: int) -> Elsewhere | None:
        """And of where, where the walk was not there."""
        return next((one for one in self.checked.elsewhere if one.at + self.first == at), None)

    def there(self, at: int) -> bool:
        """Whether what others heard has the walk at one when it was noted."""
        return at - self.first in self.checked.there


def check_noted(
    noted: Noted,
    own: Iterable[Fingerprint],
    known: Sequence[Fingerprint],
    wanted: Collection[int] = (),
) -> NotedChecked:
    """`check_points` of a notebook that was read out of a map (`corners_noted`), or of as much of
    it as is in one piece, which is the one that has the most of the corners that are `wanted`."""
    first, points, scans = _in_one_piece(noted, own, wanted)
    return NotedChecked(first, check_points(points, scans, known))


def _in_one_piece(
    noted: Noted, own: Iterable[Fingerprint], wanted: Collection[int] = ()
) -> tuple[int, list[Waypoint], list[Fingerprint]]:
    """The most of a notebook that a map has with no corner missing between two: which crossing is
    the first of it, its corners, and what was heard between them."""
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
    run = max(runs, key=lambda run: (len(set(wanted).intersection(run)), len(run)))
    if not run:
        return 0, [], []
    scans = [
        replace(one, walk=f"{one.outing}#{leg - run[0]}")
        for one in own
        if (leg := leg_of(one)) is not None and run[0] <= leg < run[-1]
    ]
    return run[0], [points[at] for at in run], scans


@dataclass(frozen=True)
class WalkChecked:
    """The corners of one walk of a map, or why there is nothing to say of them."""

    outing: str
    notebook: str = ITS_NOTEBOOK  # where the one that it was placed by is now
    lines: tuple[int, ...] = ()  # which line of it each crossing is on
    checked: CornersChecked | None = None
    # Why its notebook was not asked, where it was to be. With something checked all the same, that
    # is by the corners as the map has them.
    why_not: str = ""
    lost: tuple[str, ...] = ()  # which of its files are not to be found
    who: str = ""  # who walked, and who the walk is from
    again: bool = False  # whether it is told of for what another heard, that was the one asked for


def check_map_corners(
    known: Sequence[Fingerprint],
    sources: Mapping[str, Source],
    files: Files | None = None,
    only: Collection[str] | None = None,
) -> Iterator[WalkChecked]:
    """`check_corners` of each walk of a map, one at a time and in the order it has them. Of one
    that two laptops recorded, each by the notebook of its own.

    By the notebook that each was placed by, where that is among `files` and still says what it
    said then, since what is asked is whether the map is right. Where it is not to be had it goes by
    the corners as the map has them (`corners_noted`), which is as good for all but which line each
    is on. One that is part by one notebook and part by another, as where two maps that had it were
    put together, is asked of each, and of the corners that this map has something by.

    :param only: which walks to ask, by what the map calls them, as the ones that it just got. After
        those come the others that have a corner against one of them.
    """
    walks = _WalksOfAMap(known, sources, files)
    wanted = [
        walk
        for walk, laptops in walks.parts.items()
        if only is None or any(walk_of(one) in laptops or one == walk for one in only)
    ]
    against: dict[str, WalkChecked] = {}
    for walk in wanted:
        yield from walks.checked(walk)
        if only is not None:
            against |= walks.against(walk, wanted)
    yield from (replace(one, again=True) for one in against.values())


def check_walk(
    result: Reconciliation, known: Sequence[Fingerprint], sources: Mapping[str, Source]
) -> tuple[CornersChecked, tuple[WalkChecked, ...]]:
    """`check_corners` of a walk, and of each other walk of a map that has a corner against it.

    :param known: a map (`read_map`), with the walk in it or not, and by this notebook or another.
    :param sources: where each of the walks in it came from (`read_sources`).
    """
    own = fingerprints_from(result, outing_name(result))
    if not own:
        return check_points(result.waypoints, own, known), ()
    walks = _WalksOfAMap([*_without(own, known), *own], sources)
    walk = own[0].outing
    walks.noted[walk] = result.waypoints, own
    (itself,) = walks.checked(walk)
    assert itself.checked is not None  # as it was asked
    against = walks.against(walk).values()
    return itself.checked, tuple(replace(one, again=True) for one in against)


class _Pair(NamedTuple):
    """What two walks that were at the same corners say of the notebooks of each other."""

    # Which of them looks to be the one that has all of it off, or both where either may be, and
    # neither where they go with each other.
    off: frozenset[str] = frozenset()
    late: Mapping[str, float] = {}  # and how many seconds late each is to the other, if it is any


class _Fewest(NamedTuple):
    """Whose notebooks are off, all of them, where that is the fewest that have to be."""

    others: frozenset[str]  # those of the others that are, whichever way it is
    off: bool  # and whether that of the walk that it is asked about is
    # How many more there would be to explain with that one right, and how many fewer below nought.
    ahead: float
    or_else: tuple[str, ...] = ()  # the ones that may as well be the ones that are, in its place

    @property
    def for_sure(self) -> bool:
        """Whether there is only one way to have it."""
        return self.off and not self.or_else


class _WalksOfAMap:
    """The walks of a map, each asked by what the others heard, when somebody wants to know and
    once."""

    def __init__(
        self,
        known: Sequence[Fingerprint],
        sources: Mapping[str, Source],
        files: Files | None = None,
    ) -> None:
        self.known, self.sources, self.files = known, sources, files
        # What each heard, by which laptop, and by what placed it where that is not all one thing.
        self.parts: dict[str, dict[str, dict[tuple[str, str], list[Fingerprint]]]] = {}
        for one in known:
            said = one.as_written
            laptop = self.parts.setdefault(one.outing, {}).setdefault(walk_of(said.outing), {})
            laptop.setdefault((said.outing, one.source), []).append(said)
        # The notebook of one that is not to be asked by what the map has of it, and what it heard.
        self.noted: dict[str, tuple[Sequence[Waypoint], Sequence[Fingerprint]]] = {}
        # What there is to say of each by all that the others heard, but for some of them.
        self._asked: dict[tuple[str, frozenset[str]], tuple[WalkChecked, ...]] = {}
        self._rest: dict[str, tuple[WalkChecked, ...]] = {}
        # What each heard, and what the rest are set against of it, by what they call its corners.
        self._heard: dict[str, tuple[list[Fingerprint], dict[tuple[object, ...], Around]]] = {}
        # The notebooks of each and the blocks that it was down, what each says of each other by
        # itself, and which of the two is off.
        self._notebooks: dict[str, list[tuple[list[Waypoint], list[Fingerprint]]]] = {}
        self._blocks: dict[str, set[tuple[str, str]]] = {}
        self._alone: dict[tuple[str, str], tuple[CornersChecked, ...]] = {}
        self._pairs: dict[frozenset[str], _Pair | None] = {}
        self._settled: set[str] = set()  # and those whose own notebook was told to be off by that

    def checked(self, walk: str) -> tuple[WalkChecked, ...]:
        """What there is to say of the corners of a walk, by each of the notebooks it has."""
        # With the notebook of another walk, who else was at each of its corners is no matter.
        return tuple(
            one
            if one.checked is None or (one.checked.another and walk in self._settled)
            else replace(one, checked=self._by_who_was_there(one.checked))
            for one in self._by_the_rest(walk)
        )

    def _by_all(self, walk: str, but: Collection[str] = ()) -> tuple[WalkChecked, ...]:
        """The same by all that the others heard, wherever they were, `but` some of them."""
        key = walk, frozenset(but)
        if key not in self._asked:
            gone = {walk, *but}
            others = [one for one in self.known if one.outing not in gone]
            if walk in self.noted:
                points, own = self.noted[walk]
                self._asked[key] = (WalkChecked(walk, checked=check_points(points, own, others)),)
                return self._asked[key]
            self._asked[key] = tuple(
                _walk_checked(
                    outing, own, self.sources.get(name), others, self.files, len(laptop) == 1
                )
                for laptop in self.parts[walk].values()
                for (outing, name), own in laptop.items()
            )
        return self._asked[key]

    def _by_the_rest(self, walk: str) -> tuple[WalkChecked, ...]:
        """The same by the ones whose notebook is not off, all of it.

        With one that was five minutes off in a map, or that was of another walk, what it heard is
        everywhere but where the map has it. A walk that was right was told that all of it was five
        minutes off the other way, since that one had heard the most, or that it had been somewhere
        else at some corners, and then the third of them was near enough to there to agree.

        What all of them heard down a block is one thing to be like, so that does not say who it is.
        It is asked of the walks two by two (`_ways_to_have_it`), and where there is nothing to say
        of this one it is not. All of them had nothing to say of one that was off along with two
        more by the same watch. So it is asked too of one that some of the nearest do not go with.
        """
        if walk not in self._rest:
            said = self._by_all(walk)
            some = any(
                one.checked and (one.checked.elsewhere or one.checked.all_off) for one in said
            )
            near = self._nearest(walk)[:NEAREST_WALKS]
            pairs = (self._which_off(walk, other) for other in near)
            if some or any(pair and pair.off for pair in pairs):
                told = self._off_beside(walk)
                if told.off:
                    self._settled.add(walk)
                if some or told.off:
                    said = tuple(
                        one
                        if one.checked is None or not one.checked.none_of_it
                        else replace(one, checked=_or_else(one.checked, told))
                        for one in self._by_all(walk, told.others)
                    )
            self._rest[walk] = said
        return self._rest[walk]

    def _off_beside(self, walk: str) -> _Fewest:
        """Whose notebooks are off, all of them, of a walk and the ones near to it."""
        pairs: dict[frozenset[str], _Pair] = {}
        asked, walks = [walk], {walk}
        for one in asked:  # which gets longer as it goes
            for other in self._nearest(one)[:NEAREST_WALKS]:
                if other not in walks and len(walks) == WALKS_ASKED:
                    continue
                pair = self._which_off(one, other)
                if pair is not None:
                    pairs[frozenset((one, other))] = pair
                    walks.add(other)
                    asked += [other] if pair.off and other not in asked else []
            told = _by_the_fewest(walk, pairs)
            # As far ahead as this it would take two more of them to say otherwise. But that some
            # do not go with this one says no more than that of one until one of them is asked.
            if told.ahead <= -2 or (told.ahead >= 2 and one != walk):
                break
        # And where that leaves it in doubt, so are the rest of the ones that were down its blocks.
        for other in self._nearest(walk)[NEAREST_WALKS:]:
            if abs(told.ahead) >= 2 or len(walks) == WALKS_ASKED:
                break
            pair = self._which_off(walk, other)
            if pair is not None:
                pairs[frozenset((walk, other))] = pair
                walks.add(other)
                told = _by_the_fewest(walk, pairs)
        if told.for_sure or -inf < told.ahead <= -2:
            return told
        # The rest were down too little of it to say so by themselves. But by so many seconds, which
        # is what all of them say, each can say whether what it heard is more like that.
        by = [one.checked for one in self._by_all(walk, told.others) if one.checked is not None]
        late = next((one.whole_s for one in by if one.all_off), None)
        if late is None:
            return told
        for other in self._nearest(walk)[:NEAREST_WALKS]:
            both = frozenset((walk, other))
            goes = None if both in pairs else self._goes_with(walk, other, late)
            if goes is not None:
                pairs[both] = _Pair() if goes else _Pair(both, {walk: late})
        return _by_the_fewest(walk, pairs)

    def _nearest(self, walk: str) -> list[str]:
        """The other walks that were down any of the blocks of one, from the most of them on."""
        if not self._blocks:
            for one in self.known:
                self._blocks.setdefault(one.outing, set()).add(one.place.key)
        both = {other: len(self._blocks[walk] & its) for other, its in self._blocks.items()}
        near = sorted((-many, other) for other, many in both.items() if many and other != walk)
        return [other for _, other in near]

    def _which_off(self, one: str, other: str) -> _Pair | None:
        """What two walks say of the notebooks of each other. None where they were at too few of the
        same corners to tell."""
        both = frozenset((one, other))
        if both in self._pairs:
            return self._pairs[both]
        first, second = sorted(both)
        said = {first: self._by_one(first, second)}
        apart = any(each.none_of_it for each in said[first])
        # One that was half a minute late has every corner near enough to where it was, and with too
        # few of them for that to be told it is no word on whether it was.
        if not apart and all(each.whole_s is None for each in said[first]):
            self._pairs[both] = None
            return None
        if apart or any(abs(each.whole_s or 0.0) >= NEARLY_OFF_S for each in said[first]):
            said[second] = self._by_one(second, first)
        late = {
            walk: each.whole_s
            for walk, some in said.items()
            for each in some
            if each.whole_s is not None and abs(each.whole_s) >= NEARLY_OFF_S
        }
        if not apart:
            self._pairs[both] = _Pair(late=late)
            return self._pairs[both]
        # Where one of them would be so many seconds off, and the other one the notebook of another
        # walk, it looks to be the first, since one number explains all of it.
        another = {walk for walk, some in said.items() if any(each.another for each in some)}
        looks = both if len(late) != 1 or not another - set(late) else frozenset(late)
        self._pairs[both] = _Pair(looks, late)
        return self._pairs[both]

    def _by_one(self, walk: str, other: str) -> tuple[CornersChecked, ...]:
        """What another walk by itself has to say of all of each notebook of one, and not of when
        each corner of it was noted, which is most of what it takes to ask."""
        if (walk, other) not in self._alone:
            found = []
            for points, asked in self._set_against(walk, other):
                noted = [asked.seconds(one.time) for one in points]
                enough = sum(leg.key in asked.ways for leg in asked.legs) >= LEAST_HEARD
                whole = asked.whole(noted) if enough else None
                found.append(_and_where(asked, CornersChecked(tuple(points), whole_s=whole)))
            self._alone[walk, other] = tuple(found)
        return self._alone[walk, other]

    def _set_against(self, walk: str, other: str) -> Iterator[tuple[Sequence[Waypoint], _Walk]]:
        """Each notebook of a walk with what another heard, where that was on any of its blocks."""
        # What it heard down each block is one thing for each of those that call the corners the
        # same, and to work it out is most of what is left.
        if other not in self._heard:
            self._heard[other] = [one for one in self.known if one.outing == other], {}
        theirs, around = self._heard[other]
        if walk not in self._notebooks:
            self._notebooks[walk] = [
                (points, scans)
                for laptop in self.parts[walk].values()
                for own in laptop.values()
                for _, points, scans in [_in_one_piece(corners_noted(own), own)]
            ]
        for points, scans in [self.noted[walk]] if walk in self.noted else self._notebooks[walk]:
            heard = in_the_words_of(scans, _but_for(scans, theirs)) if len(points) > 1 else []
            if not heard:
                continue
            words = tuple((one.time, one.walk, one.place.stretch) for one in heard)
            asked = _Walk(points, scans, heard, around.get(words))
            around[words] = asked.around
            yield points, asked

    def _goes_with(self, walk: str, other: str, late: float) -> bool | None:
        """Whether what another heard is more like what a walk did with all of its corners as they
        were noted than with each so much earlier, down however few blocks. None where that is as
        much like the one as like the other."""
        ahead = 0.0
        for points, asked in self._set_against(walk, other):
            noted = [asked.seconds(one.time) for one in points]
            as_noted, earlier = asked.alike(noted), asked.alike(noted, late)
            both = as_noted.keys() & earlier.keys()
            ahead += sum(as_noted[one] - earlier[one] for one in both)
        return ahead > 0 if abs(ahead) >= A_SAY else None

    def _by_who_was_there(self, checked: CornersChecked) -> CornersChecked:
        """A notebook without the corners that only walks which were somewhere else are against.

        A stretch that somebody noted as the street beside it is on that street in the map. Whoever
        comes later down the one that it was on heard what the map has on the other, by that walk
        alone. And whoever comes down the other heard nothing like what the map has there. Either of
        them was told that they had been somewhere else. So a walk has no say of a place that it was
        not at itself. With nobody left who heard what this one did where it is said to have been,
        this one was at its corner. With nobody left who was at the corner, it is one that nobody
        else was at, and it takes what one of those does to be named.

        Of two that say it of each other, it is the one with more corners in a row that somebody
        else settles.
        """
        there, left = set(checked.there), []
        for one in checked.elsewhere:
            if not self._any_was_at(one.there, one.where, one.settled):
                there.add(one.at)
            elif one.alike >= ALIKE or self._any_was_at(one.here, one.noted):
                left.append(one)
        return replace(checked, there=tuple(sorted(there)), elsewhere=tuple(left))

    def _any_was_at(self, walks: Iterable[str], where: tuple[float, float], but: int = -1) -> bool:
        """Whether there is nothing against some walk having been at a place where its notebook has
        it, or nothing that is `settled` by more corners in a row than some."""
        # One that was is enough, and to ask a walk of all that the rest heard is some seconds of a
        # large map, so the ones that have been asked go first.
        asked = {walk for walk, _ in self._asked}
        return any(
            all(
                each.checked is None or _was_not_at(each.checked, where) <= but
                for each in self._by_the_rest(walk)
            )
            for walk in sorted(walks, key=lambda walk: walk not in asked)
        )

    def against(self, walk: str, but: Collection[str] = ()) -> dict[str, WalkChecked]:
        """The others that have a corner that they were not at when what this one heard has a say.

        A street that somebody noted for the one beside it is in a map from the day that it was put
        there, and nothing shows it until somebody else goes down there. Of whoever does and notes
        it right there may be nothing to say, since what the other has on that street is what is
        heard on two. Asked the other way round there was each time, of the 43 stretches that were
        so in the notebook of another outing of Dolores.

        Of two walks that heard one thing at two corners either may be the one that has the wrong
        one. Where somebody else was at the corner that one of them has it at, and heard something
        else there, it is that one. Where nobody was, it is said once and of both.

        One that has all of its own notebook off has nothing to say of anybody.

        :param but: the ones that are told of in their own turn.
        """
        own = [each.checked for each in self.checked(walk) if each.checked is not None]
        if any(one.none_of_it for one in own):
            return {}
        said = {one.rival for each in own for one in each.elsewhere}
        found = {}
        for other in self.parts:
            # Some have been asked by now, for whether they were where they have something to say.
            asked = any(other == one for one, _ in self._asked)
            if other in (walk, *but) or not (asked or self._is_against(other, walk)):
                continue
            for each in self.checked(other):
                if each.checked is None:
                    continue
                of_this = any(
                    walk in (*one.there, *one.here) and (one.rival is None or other not in said)
                    for one in each.checked.elsewhere
                )
                if of_this or (each.checked.all_off and walk in each.checked.outings):
                    found[other] = each
        return found

    def _is_against(self, other: str, walk: str) -> bool:
        """Whether another has a corner that it was not at by what a walk heard and nobody else did,
        which is no more than whether it is to be asked by all that everybody heard.

        Not where the walk was not there itself. One that has a street as the next one is against
        everybody who was down the next one, and of the 26 others of a large map that was 18 of them
        and all 26, to be asked for some seconds each.
        """
        return any(
            one.none_of_it
            or self._by_who_was_there(CornersChecked(one.points, elsewhere=one.elsewhere)).elsewhere
            for one in self._by_one(other, walk)
        )


def _ways_to_have_it(
    pairs: Mapping[frozenset[str], _Pair],
) -> dict[frozenset[str], tuple[int, int]]:
    """Whose notebooks may be off, all of them, for some walks to have heard what they did: each of
    the ways to have it, by how much there is to explain in it. Between two that have as much, by
    how many times it is not the one of two that it looks to be.

    Of two that do not go with each other one is off, and one that is, is by as much to each of the
    others that are not. And of two that do, either both are or neither is, or else that they do is
    one more thing to explain, and counts as one more that is off. But not where what the one says
    of the other is as much as the rest do and only too little to be sure of.
    """
    walks = sorted(frozenset().union(*pairs))
    ways = {}
    for some in (off for many in range(len(walks) + 1) for off in combinations(walks, many)):
        off = frozenset(some)
        # How late each that is off is to the ones that are not, by the ones that say that it is
        # and by the ones that do not.
        late: dict[str, list[float]] = {walk: [] for walk in off}
        hardly: list[tuple[str, float]] = []
        for both, pair in pairs.items():
            its = off & both
            if pair.off and not its:
                break
            for walk in its if len(its) == 1 else ():
                if not pair.off:
                    hardly.append((walk, pair.late.get(walk, 0.0)))
                elif walk in pair.late:
                    late[walk].append(pair.late[walk])
        else:
            if any(each and max(each) - min(each) >= 2 * WHOLE_OFF_S for each in late.values()):
                continue
            alone = sum(
                not late[walk] or max(abs(by - one) for one in late[walk]) >= WHOLE_OFF_S
                for walk, by in hardly
            )
            looks = sum(not off & pair.off for pair in pairs.values() if pair.off)
            ways[off] = len(off) + alone, looks
    return ways


def _by_the_fewest(walk: str, pairs: Mapping[frozenset[str], _Pair]) -> _Fewest:
    """Whose notebooks are off, by what some walks say of each other, for one of them to be told
    whether its own is."""
    ways = _ways_to_have_it(pairs)
    it_is = min((how for off, how in ways.items() if walk in off), default=(inf, 0))
    is_not = min(how for off, how in ways.items() if walk not in off)
    least = min(it_is, is_not)
    likeliest = [off for off, how in ways.items() if how == least]
    others = frozenset.intersection(*likeliest) - {walk}
    ahead = is_not[0] - it_is[0]
    if it_is > is_not:
        return _Fewest(others, False, ahead)
    # And which would be in its place, in the ways to have it that take no more of them.
    or_else = {
        other
        for off, (many, _) in ways.items()
        if walk not in off and many == least[0]
        for other in off
        if pairs.get(frozenset((walk, other)), _Pair()).off
    }
    return _Fewest(others, True, ahead, tuple(sorted(or_else)))


def _or_else(checked: CornersChecked, told: _Fewest) -> CornersChecked:
    """What there is to say of a notebook that is all of it off, with whether it is that one."""
    if not told.off:
        return checked
    settled = len(checked.elsewhere) if told.for_sure else 0
    away = tuple(replace(one, settled=settled) for one in checked.elsewhere)
    return replace(checked, or_else=told.or_else, elsewhere=away)


def _was_not_at(checked: CornersChecked, where: tuple[float, float]) -> int:
    """By how much a walk was somewhere else when its notebook has it at a place: how many corners
    in a row say so that more than one other outing has a say of, or nought where it is the word of
    one against another. Less than nought where nothing does.

    It was at another corner, or at that one so much earlier or later that it was as far from there.
    Down each block next to it the notebook has the walk less and less far from where it was, up to
    the next corner, which may be another of those. By the corners alone, what was heard halfway
    down a block of 120 m between two of them was taken for heard there.

    Or its notebook has all of it somewhere else, and then it has it there as well.
    """
    if checked.whole_s is not None and abs(checked.whole_s) * checked.speed >= AWAY_M:
        return 0 if checked.or_else else len(checked.there)
    if checked.another:
        return max(one.settled for one in checked.elsewhere)
    corners = dict(enumerate(map(on_the_ground, checked.points)))
    corners |= {one.at: one.noted for one in checked.elsewhere}
    off = {one.at: abs(one.late_s) * checked.speed for one in checked.off}
    off |= {one.at: one.away_m for one in checked.elsewhere}
    settled = {one.at: one.settled for one in checked.elsewhere}
    found = -1
    for at, metres in off.items():
        corner = corners[at]
        if metres < AWAY_M or corner is None:
            continue
        for beside in (at - 1, at + 1):
            line = corner, corners.get(beside) or corner
            (_, gone), _, away = nearest_point(line, where)
            by_then = metres + gone * (off.get(beside, 0.0) - metres)
            if away < AWAY_M and by_then >= AWAY_M:
                found = max(found, settled.get(at, 1))
    return found


def _walk_checked(
    outing: str,
    own: Sequence[Fingerprint],
    source: Source | None,
    others: Sequence[Fingerprint],
    files: Files | None,
    whole: bool,
) -> WalkChecked:
    """What there is to say of the corners of a walk, or of some of its blocks where these
    fingerprints of it are not the `whole` of it."""
    who = "" if source is None else by_whom([source])
    if source is not None and source.placed is not None and source.placed.gps is not None:
        why = "A GPS says where each of its scans was, and not when a corner was noted."
        return WalkChecked(outing, why_not=why, who=who)
    found = WalkChecked(outing, who=who)
    if source is None or source.placed is None:
        why = "The map does not say which notebook it was placed by, which --map-upgrade finds out."
        found = replace(found, why_not=why)
    elif files is not None:
        found = _by_its_notebook(found, own, source, source.placed.notebook, others, files, whole)
    if found.checked is not None:
        return found
    _, checked = check_noted(corners_noted(own), own, others)
    return replace(found, checked=checked if checked.points else None)


def _by_its_notebook(
    walk: WalkChecked,
    own: Sequence[Fingerprint],
    source: Source,
    wanted: FileRead,
    others: Sequence[Fingerprint],
    files: Files,
    whole: bool,
) -> WalkChecked:
    """The same by the notebook that the walk was placed by, or why not by that."""
    log, notebook = files.log_of(source), files.notebook_of(source)
    if log is None or notebook is None:
        lost = [file_called(source.log)] if log is None else []
        lost += [file_called(wanted)] if notebook is None else []
        why = f"{' and '.join(lost)} {'was' if len(lost) == 1 else 'were'} not found."
        return replace(walk, why_not=why, lost=tuple(lost))
    path, same = notebook
    where = from_here(path)
    if not same:
        why = (
            f"{where} has been changed since the walk went into the map by it. --map-add with "
            "--replace puts it there as the notebook says now."
        )
        return replace(walk, why_not=why)
    records = log[1]
    first = min(one.time for one in records if one.is_scan and one.time is not None)
    try:
        points = read_notebook(path, first.date(), first.tzinfo, button_marks(records))
    except NotebookError as exc:  # a mark of it was on a line that the log has lost since
        return replace(walk, why_not=f"{exc}.")
    lines = tuple(one.line for one in read_crossings(path))
    legs = [_segment(one) for one in own]
    begins, ends = min(legs), max(legs) + 2
    if not whole and ends - begins < len(points):
        # The rest of the walk is by another notebook, and a corner that this one has late there
        # puts nothing in the wrong place.
        points, lines = points[begins:ends], lines[begins:ends]
        own = [
            replace(one, walk=f"{walk.outing}#{leg - begins}")
            for one, leg in zip(own, legs, strict=True)
        ]
        where = f"{where}, lines {lines[0]} to {lines[-1]},"
    checked = check_points(points, own, others)
    return replace(walk, notebook=where, lines=lines, checked=checked)


# --- What is said of them ------------------------------------------------------


def format_corner_check(
    checked: CornersChecked, notebook: str, lines: Sequence[int] = (), known: str | None = None
) -> str:
    """Human-readable account of which corners of a notebook look off, and what says so.

    :param lines: which line of the notebook each of its crossings is on. None is given of a
        notebook that has as many no longer, or that was read out of a pipe and is gone.
    :param known: what the map is called whose other outings were to have a say.
    """
    the_map = known or "the map"
    others = f"{counted(len(checked.outings), 'other outing')} of {the_map}"

    def row(at: int, point: Waypoint) -> str:
        where = f"line {lines[at]}, " if len(lines) == len(checked.points) else ""
        return f"  {where}{point.time:%H:%M:%S}, {shown(point.name)}"

    said = []
    if checked.off and not checked.another:
        said += [_filled(f"{in_short(checked, notebook)}:"), ""]
        off = {one.at for one in checked.off}
        for one in checked.off:
            said += [row(one.at, one.point), _filled(_what_says_so(one, off), "    "), ""]
    said += _places_told(checked, notebook, the_map, row)
    if checked.another:  # and when it has the walk at corners that it was not at is no matter
        return "\n".join(said[:-1])
    if checked.all_off:
        assert checked.whole_s is not None  # or it would not be off
        early = checked.whole_s < 0
        how, other_way = ("early", "late") if early else ("late", "early")
        whole = f"The whole of {notebook} looks some {abs(checked.whole_s):.0f} s {how}"
        why = (
            f"by what {others} heard. A watch that is not with the clock of the log does that, "
            "and so does a name out of its place, here or in the notebooks of the others."
        )
        if early and not any(one.time.second for one in checked.points):
            why = (
                f"by what {others} heard. Its times have no seconds, and each is read as the "
                "start of its minute, which is half a minute early on the whole."
            )
        elif len(checked.or_else) == 1:
            why = (
                f"or else that of {outing_shown(checked.or_else[0])} is as much {other_way}, by "
                "what each of the two heard. A watch that is not with the clock of its log does "
                "that, and so does a name out of its place. Another walk down there would say "
                "which of the two is right."
            )
        elif checked.or_else:
            why = (
                f"or else those of {' and '.join(map(outing_shown, checked.or_else))} are the "
                "ones that are off, by what each of them heard. A watch that is not with the clock "
                "of its log does that, and so does a name out of its place. Another walk down "
                "there would say which it is."
            )
        elif len(checked.outings) == 1:
            why = (
                f"by what {outing_shown(checked.outings[0])} heard, and the notebook of that one "
                "goes with what others did. A watch that is not with the clock of the log does "
                "that, and so does a name out of its place."
            )
        said += [_filled(f"{whole}, {why}"), ""]
    if checked.loose:
        assert checked.hand_s is not None  # or they would not be
        said += [
            _filled(
                f"Half of the corners of {notebook} were noted {checked.hand_s:.0f} s or more from "
                f"when they were passed, which is {checked.hand_s * checked.speed:.0f} m of walk. "
                "Where each is noted as it is crossed that is some 2 s."
            ),
            "",
        ]
    if not checked.asked:
        no_pace = (
            f"There is no telling whether a corner of {notebook} was noted late. That goes by the "
            f"pace of the walk. It takes {LEAST_BLOCKS} blocks with coordinates on both of their "
            "corners to know what that is, and one on either side of a corner to set it against."
        )
        return "\n".join([*said, _filled(no_pace + _on_the_whole(checked))])
    if not said:
        said += [_filled(f"{in_short(checked, notebook)}."), ""]
    by = (
        f"By the pace of the walk, which is {checked.speed:.1f} m/s and from block to block keeps "
        f"within {checked.spread:.0%} of what it is around it"
    )
    if checked.heard:
        by += f", and at {checked.heard} of them by what {others} heard."
    elif known is not None:
        by += f", and by nothing else: no other outing of {known} was down enough of it."
    else:
        by += ", and by nothing else: there is no map of what other outings heard."
    if any(one.heard is None for one in checked.off):
        by += (
            " By the pace alone, a wait on one block made up for on the next looks the same, and "
            "so do coordinates that are some way off along the street."
        )
    if blind := len(checked.points) - checked.asked:
        by += f" Nothing can be told of {blind} of them, for want of a block on one side."
    if isfinite(checked.shows_s):
        by += f" One that is {checked.shows_s:.0f} s off nearly always shows."
    else:
        by += " That changes too much from block to block for one that is off to show."
    return "\n".join([*said, _filled(by + _on_the_whole(checked))])


def _within(seconds: float) -> str:
    return f"within {max(ceil(seconds), 1)} s of when they were passed"


def _on_the_whole(checked: CornersChecked) -> str:
    """How near to when they were passed half of the corners of a notebook were noted, and at how
    many of them what others heard has the walk when it does: a sentence for each, with a space
    before it. Where all of them are off alike it is what they are with that taken out, and one that
    was some 300 s off was said to have half of them within 3 s."""
    said = []
    if checked.hand_s is not None and not checked.loose:
        said.append(f"half of them were noted {_within(checked.hand_s)}")
    if checked.there:
        there, away = len(checked.there), len(checked.elsewhere)
        was = f"what others heard has the walk at {there} of them when its notebook does"
        if left := len(checked.points) - there - away:
            was += f", and says nothing of {'the one' if left == 1 else f'the {left}'} left"
        said.append(was)
    if checked.all_off and checked.whole_s is not None and said:
        said = [f"with the {abs(checked.whole_s):.0f} s taken out, {', and '.join(said)}"]
    return "".join(f" {one[0].upper()}{one[1:]}." for one in said)


def _places_told(
    checked: CornersChecked, notebook: str, known: str, row: Callable[[int, Waypoint], str]
) -> list[str]:
    """The corners that a walk was not at when its notebook has it there, with where it was: the
    ones that it takes the word of one other outing for by themselves, since either of the two may
    be the one that has them wrong. And so may each of some, where it is the whole of a notebook."""
    said: list[str] = []
    of_them = f" of the {len(checked.points)} corners of {notebook}"
    each = [checked.or_else or ((one.rival,) if one.rival else ()) for one in checked.elsewhere]
    for rivals in sorted(set(each), key=lambda some: (bool(some), some)):
        some = [one for one, other in zip(checked.elsewhere, each, strict=True) if other == rivals]
        one_of_them = len(some) == 1
        head = f"{len(some)}{of_them if not said else ' more'} "
        head += "looks noted in the wrong place" if one_of_them else "look noted in the wrong place"
        if rivals:
            whose = "that of" if one_of_them else "those of"
            who = " and ".join(map(outing_shown, rivals))
            head += f", or else {whose} {who} {'is' if one_of_them else 'are'}"
        said += [_filled(f"{head}:"), ""]
        named = some[:SOME_OF_THEM] if checked.another else some
        beside = [_on_its_way(checked, one) for one in some]
        for one, way in zip(named, beside, strict=False):
            said += [row(one.at, one.point), _filled(_where_it_was(one, way), "    "), ""]
        if len(some) > len(named):
            said[-1:] = [f"  and {len(some) - len(named)} more", ""]
        them = "it" if one_of_them else "each of them"
        if not rivals:
            by = {outing for one in some for outing in (*one.there, *one.here)}
            why = (
                f"What the walk heard around {them} is what {counted(len(by), 'other outing')} of "
                f"{known} heard where this has it"
            )
            if any(one.here for one in some):
                why += ", and nothing like what others heard at the corner"
            if all(beside):
                why += (
                    ". One that was noted long before the walk got there does that, or long after, "
                    "and so do coordinates that are further down the street."
                )
            else:
                why += (
                    ". The name of another corner does that, and so do coordinates that are of "
                    "somewhere else."
                )
        else:
            that_one, the_two = ("that one", "the two") if len(rivals) == 1 else ("those", "them")
            why = (
                f"What the walk heard around {them} is what {that_one} heard where this has it, "
                f"and nobody else was there to say which of {the_two} is right. Another walk down "
                "there would."
            )
        said += [_filled(why), ""]
    if checked.another:
        which = notebook
        if () not in each:
            which = "one of the two notebooks" if len(set().union(*each)) == 1 else "one of them"
        so_many = f"With so many, and the walk at {len(checked.there) or 'none'} of the rest"
        said += [_filled(f"{so_many}, {which} looks to be of another walk."), ""]
    return said


def _on_its_way(checked: CornersChecked, one: Elsewhere) -> str:
    """Which of its two blocks the walk was on when its notebook has it at a corner, where it was on
    one of them. That is what comes of noting a corner a good while before it is passed or after it,
    and not of noting one for another."""
    for start, which in ((one.at - 1, "before"), (one.at, "after")):
        ends = {folded(end.name) for end in checked.points[max(start, 0) : start + 2]}
        if ends == set(map(folded, one.block)):
            return f"on the block {which} it"
    return ""


def _where_it_was(one: Elsewhere, beside: str = "") -> str:
    """Where a walk was when its notebook has it at a corner that it was not at.

    :param beside: which of the two blocks of that corner it was on, if it was on one of them.
    """
    away = f"{one.away_m:.0f} m from there"
    if one.name is not None and folded(one.name) == folded(one.point.name):
        return f"Others have that corner {away}, which is where the walk was."
    street, start, end = map(shown, named(*one.block))
    if one.name is not None:
        where = f"at {shown(one.name)}"
    elif beside:
        where = beside
    elif not end:
        where = f"by {street}"
    else:
        where = f"on {street}, {start} to {end}" if street else f"between {start} and {end}"
    return f"The walk was {away}, {where}."


def format_again(walks: Sequence[WalkChecked], known: str, new: int = 1) -> str:
    """What there is to say of some walks for what others heard since, which are the `new` ones."""
    many = "another" if len(walks) == 1 else f"{len(walks)} others"
    heard = "this walk" if new == 1 else "those walks"
    head = f"With what {heard} heard there is something to say of {many} that {known} has:"
    return "\n\n".join([_filled(head), *(format_walk_check(one, known) for one in walks)])


def in_short(checked: CornersChecked, notebook: str) -> str:
    """How many corners of a notebook were noted at the wrong time, in a sentence without its stop,
    and where there are none whether they are in their place."""
    off = len(checked.off)
    look = "look" if off > 1 else "looks"
    many = f"{off or 'None'} of the {len(checked.points)} corners of {notebook}"
    said = f"{many} {look} noted at the wrong time"
    return f"{said} or in the wrong place" if not off and checked.there else said


def format_walk_check(walk: WalkChecked, known: str) -> str:
    """What `format_corner_check` says of a walk of a map, and in one line where all is well."""
    said = [f"{outing_shown(walk.outing)}{f', {walk.who}' if walk.who else ''}"]
    why = walk.why_not
    if walk.checked is not None and why:
        why += " So this is by the corners as the map has them."
    if why:
        said.append(_filled(why, "  "))
    if walk.checked is not None:
        told = format_checked(walk.checked, walk.notebook, walk.lines, known)
        said.append(textwrap.indent(told, "  "))
    return "\n".join(said)


def format_checked(checked: CornersChecked, notebook: str, lines: Sequence[int], known: str) -> str:
    """What `format_corner_check` says of a notebook, and in a sentence or two where nothing of it
    looks off."""
    if not checked.well:
        return format_corner_check(checked, notebook, lines, known)
    if not checked.asked:
        said = (
            f"There is no telling whether a corner of {notebook} was noted late, which takes "
            f"{LEAST_BLOCKS} blocks with coordinates on both of their corners."
        )
        return _filled(said + _on_the_whole(checked))
    said = in_short(checked, notebook)
    if checked.hand_s is not None:
        said += f", and half of them were noted {_within(checked.hand_s)}"
    said += "."
    if not checked.outings and not checked.there:
        said += (
            f" That is by the pace of the walk alone, since no other outing of {known} was down "
            "enough of it."
        )
    return _filled(said)


def _what_says_so(one: Misnoted, off: Collection[int]) -> str:
    """What is off about a corner, and what would not be.

    :param off: which corners of the notebook are, since a block that has one of those at its
        other end took what is said here with that one put right, and not by the notebook.
    """
    how = "late" if one.late_s > 0 else "early"
    noted = f"Noted {abs(one.late_s):.0f} s {how}, give or take {2 * one.doubt_s:.0f}"
    said = [f"{noted}: {one.fits:%H:%M:%S} would fit."]
    righted = [
        which
        for block, at, which in (
            (one.before, one.at - 1, "the one before it"),
            (one.after, one.at + 1, "the next one"),
        )
        if block is not None and at in off
    ]
    the = f"With {' and '.join(righted)} put right, the" if righted else "The"
    if one.before and one.after:
        said.append(
            f"{the} block before it took {one.before.took_s:.0f} s and the one after it "
            f"{one.after.took_s:.0f}, which at the pace of the walk are "
            f"{one.before.usual_s:.0f} and {one.after.usual_s:.0f}."
        )
    else:
        said += [
            f"{the} block {which} it took {block.took_s:.0f} s, which at the pace of the walk is "
            f"{block.usual_s:.0f}."
            for block, which in ((one.before, "before"), (one.after, "after"))
            if block is not None
        ]
    if one.heard is not None:
        came, went = (f"{moment:%H:%M:%S}" for moment in one.heard)
        when = f"at {came}" if came == went else f"from {came} to {went}"
        said.append(f"What the others heard has it {when}.")
    return " ".join(said)


def _filled(said: str, indent: str = "") -> str:
    """A sentence in lines, with every name in it in one piece."""
    return textwrap.fill(
        said,
        WIDE,
        initial_indent=indent,
        subsequent_indent=indent,
        break_long_words=False,
        break_on_hyphens=False,
    )


# --- A notebook put right ------------------------------------------------------


def put_right(
    path: str | Path,
    off: Iterable[Misnoted],
    points: Sequence[Waypoint],
    marks: Sequence[tuple[int, datetime]] = (),
) -> str:
    """The text of a notebook with some of its corners at the time that would fit, each with a
    comment that says when it was noted, and every other line as it was, byte for byte.

    A corner that took its time from a button mark has it written in place of the number, and
    the mark is then nobody's. The next line that has neither a time nor a number takes the
    first mark that is, and would have this one, and the line after it the mark of that one, all
    the way down: so the first of them is given the number it has.

    What was going to be written is read back first, and it raises NotebookError where a corner
    comes out at any other moment, as one can where the clock was set along the way and a time
    of it stands for two.
    """
    wrong = {one.at: one for one in off}
    numbers = {when: number for number, when in marks}
    with Path(path).open(encoding="utf-8", newline="") as source:
        lines = source.read().splitlines(keepends=True)
    freed: set[int] = set()
    last = 0  # the highest mark that a line has taken so far
    for at, crossing in enumerate(read_crossings(path)):
        head = LINE_HEAD.match(crossing.raw)
        assert head is not None  # whatever it begins with, it has a beginning
        point, one = points[at], wrong.get(at)
        name = crossing.raw[head.end() :]
        mark = None if head["time"] else numbers.get(point.time)
        if one is None:
            if mark is not None:
                if not head["number"] and any(last < free < mark for free in freed):
                    lines[crossing.line - 1] = f"{head['before']}#{mark} {name}"
                last = max(last, mark)
            continue
        if mark is not None:
            freed.add(mark)
        when = f"{one.fits:%H:%M:%S}"
        if head["date"] or one.fits.date() != point.time.date():
            when = f"{one.fits:%Y-%m-%d} {when}"
        text = name.rstrip()
        note = f"noted {point.time:%H:%M:%S}"
        comment = f"; {note}" if "#" in text else f"  # {note}"
        lines[crossing.line - 1] = f"{head['before']}{when} {text}{comment}{name[len(text) :]}"
    written = "".join(lines)
    day, tz = points[0].time.date(), points[0].time.tzinfo
    expected = [
        (one.name, wrong[at].fits if at in wrong else one.time) for at, one in enumerate(points)
    ]
    read = [(one.name, one.time) for one in notebook_in(written, path, day, tz, marks)]
    if read != expected:
        raise NotebookError(
            f"{path}: not written, since the corners would not have come out at those times"
        )
    return written


def write_put_right(
    source: str | Path,
    target: str | Path,
    checked: CornersChecked,
    marks: Sequence[tuple[int, datetime]] = (),
) -> None:
    """Write the notebook with the corners that look off at the time that would fit (`put_right`)
    under another name, and never over a file that is there. Whole or not at all, as every
    notebook is written (`made_whole`)."""
    out = Path(target)
    if out.exists():
        raise NotebookError(left_alone(out))
    text = put_right(source, checked.off, checked.points, marks)
    with made_whole(out, newline="") as written:
        written.write(text)
