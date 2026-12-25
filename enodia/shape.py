"""The shape of a walk, from which networks were heard and when: no map, notebook or GPS.

Two moments a few metres apart hear nearly the same networks, and two a block apart
hear few of the same. How soon that falls off is something the walk itself says, by
how alike the moments are that are ten seconds apart, or twenty, or forty. So how
alike any two of them are says how far apart they were, however long there was in
between. When the walk comes back to somewhere it has been, that ties two far away
parts of it together, and with enough of those ties there is one way to draw it.

It is a chain that is as long as what was walked, tied to itself wherever the walk
was back, and let go: every link pulls or pushes until it is as long as it should
be, and the shape is where they all come to rest.

What comes out has no north and no metres, and it may be in a mirror. A walk that is
turned round, drawn larger or seen in a mirror hears the same. A few corners with
coordinates say all three (`placed`).

And a walk that never comes back says how long it was, and nothing of where it
turned. Drawn all the same it would look like an answer. So each return is hidden in
turn, and the rest of the walk is asked how far from there it was by then, which is
how `Shape.holds` knows whether to believe any of it.
"""

from __future__ import annotations

import textwrap
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from heapq import heappop, heappush
from itertools import groupby, pairwise
from math import ceil, dist, exp, hypot, inf, log, sin, sqrt
from operator import mul
from statistics import median
from typing import NamedTuple

from enodia.netlog import LogRecord, counted, how_long
from enodia.reconcile import Waypoint
from enodia.streets import Place, distance_metres, east_north, place_at

# How far two moments are from each other is counted in reaches. At one reach they are
# alike by a bit over a third (1/e), at two by a third of that, and so on: on the third
# Dolores outing some 64 m, whichever way it went. No other length is known here.
GRID_S = 5.0  # the walk is first gone through every so often, with what is heard to either side
PACE_S = 60.0  # and how fast it went is worked out over this long, to either side
STILL_S = 120.0  # what still sounds the same after this long is somebody standing
SILENT_S = 180.0  # with nothing heard for longer than this, its pace no longer says how far it went
FEW = 5  # with fewer networks than this, how alike two moments are says little of where they were
TOO_OFTEN = 0.25  # and with so few for more of the walk than this, it looks sure of what it is not
EVERYWHERE = 0.8  # heard over more of the way than this, a network goes along with it
STEP = 0.5  # then it is cut into steps this long, whatever each took
AROUND = 0.3  # and what was heard to either side of each
ALIKE = 0.4  # from here on, two moments are at the same place, or nearly
LATER = 3.0  # if there is this much walk in between, or they are only one after the other
# How much each thing gives. A step can be a third longer or shorter than the radio says.
# A return is off by half of how far away it is, as they were, and none is known better
# than `NEAREST`. The returns of a moment pull half as hard as its steps, however many they
# are, and to turn costs as much as a fifth of a reach off, a little or a lot, since streets
# are straight and then turn.
PACE_OFF = 0.35
RETURN_OFF = 0.5
NEAREST = 0.15
RETURNS_PULL = 0.5
TURN_COSTS = 0.2
STRAIGHT = 0.1
LANDMARKS = 200  # of this many of its points, how far each is from the others is a start for all
MOST_STEPS = 1500
AT_REST = 1e-5  # gaining less than this part of it in ten steps, it is as low as it goes
ROUGHLY = 1e-3  # which is more than it takes to see if a hidden return comes out within a reach
HIDDEN = 10  # how many of the returns are hidden, one at a time, to see if the rest finds them
HELD = 0.5  # further along the walk than this from any return, where it went is a guess
CORNERS = 4  # how many places on the ground it takes to put it there, and to check that by one
# Seen in a mirror, the shape has to be this much further off them, in reaches: the squares
# of how far each corner is, added up. Corners in a line are as far off either way, and these
# are when they stray from one by about a reach in all.
MIRRORED = 4.0

Point = tuple[float, float]
Cost = Callable[[list[float]], tuple[float, list[float]]]


class ShapeError(ValueError):
    """The scans do not say where the walk went."""


class Link(NamedTuple):
    """Two moments at the same place, or nearly, and how far apart that is in reaches."""

    now: int
    then: int
    apart: float


@dataclass(frozen=True)
class Return:
    """Once that the walk was back somewhere it had been."""

    now: datetime
    then: datetime
    links: tuple[Link, ...]
    missed_by: float | None = None  # how far off it was drawn when this was hidden, in reaches


@dataclass(frozen=True)
class Shape:
    """Where the walk went, on a plane of its own, in reaches."""

    began: datetime
    ended: datetime
    scans: int
    networks: int
    points: tuple[Point, ...]  # one every `step`
    step: float
    walked: tuple[float, ...]  # how far it had gone by every so many seconds
    every_s: float
    reach_s: float  # how long a reach took it, at its usual pace
    returns: tuple[Return, ...]

    def along(self, when: datetime) -> float:
        """How far the walk had gone by then."""
        return _between(self.walked, (when - self.began).total_seconds() / self.every_s)

    def at(self, when: datetime) -> Point:
        """Where it was."""
        along = self.along(when) / self.step
        first = min(max(int(along), 0), len(self.points) - 2)
        two = self.points[first : first + 2]
        x, y = (_between(each, along - first) for each in zip(*two, strict=True))
        return x, y

    @property
    def missed_by(self) -> float:
        """How far off the returns were drawn that were hidden, half of them at the most."""
        return median(one.missed_by for one in self.returns if one.missed_by is not None)

    @property
    def holds(self) -> bool:
        """Whether the rest of the walk knew of a return without being told, nearly always.

        Within a reach is about as far as two moments can be and still hear each
        other's networks, so it is where the walk would have found it out by itself.
        """
        return self.missed_by <= 1.0

    @property
    def held(self) -> tuple[bool, ...]:
        """For each point, whether a return is near enough along the walk to hold it.

        One that came out drawn in two places holds neither: it was not a return, or the rest
        of the walk says so.
        """
        links = [link for one in self.returns for link in one.links]
        tied = sorted(
            end
            for now, then, apart in links
            if dist(self.points[now], self.points[then]) <= apart + HELD
            for end in (now, then)
        )
        near = HELD / self.step
        return tuple(
            bisect_right(tied, index + near) > bisect_left(tied, index - near)
            for index in range(len(self.points))
        )


class Corner(NamedTuple):
    """A crossing that a shape was put on the ground by."""

    when: datetime
    name: str
    place: Place
    missed_m: float  # how far off it is drawn when the shape is put there by the others


@dataclass(frozen=True)
class Placed:
    """A shape on the ground: seen in a mirror or not, then turned, to scale and moved."""

    corners: tuple[Corner, ...]
    here: Place  # where the metres of `turn` and `move` are counted from
    mirrored: bool
    turn: complex
    move: complex

    @property
    def reach_m(self) -> float:
        """How long a reach was on the ground."""
        return abs(self.turn)

    def place(self, point: Point) -> Place:
        """Where a point of the shape is."""
        moved = self.turn * _seen(point, self.mirrored) + self.move
        return place_at(self.here, moved.real, moved.imag)


def shape_of(records: Sequence[LogRecord]) -> Shape:
    """The shape of the walk these scans were taken on: one walk, of one log."""
    scans = [(one.time, one) for one in records if one.is_scan and one.time is not None]
    scans.sort(key=lambda one: one[0])
    if len(scans) < 2 or scans[-1][0] <= scans[0][0]:
        raise ShapeError("there is no walk in it: a shape takes scans, one after another")
    began, ended = scans[0][0], scans[-1][0]
    times = [(when - began).total_seconds() for when, _ in scans]
    heard, networks = _heard([one for _, one in scans])
    every_s = times[-1] / max(1, round(times[-1] / GRID_S))
    walked = _walked(times, heard, every_s)
    if walked[-1] <= LATER:
        raise ShapeError("what it heard hardly changed: it was too short a walk, or went nowhere")
    if along_with_it := _everywhere([_between(walked, one / every_s) for one in times], heard):
        heard = [mask & ~along_with_it for mask in heard]
        walked = _walked(times, heard, every_s)
    steps = round(walked[-1] / STEP)
    step = walked[-1] / steps
    links = _links([_between(walked, one / every_s) for one in times], heard, steps + 1, step)
    if not links:
        raise ShapeError("it was never back anywhere it had been, so nothing says where it turned")
    passed_s = [_when(walked, one * step) * every_s for one in range(steps + 1)]
    returns = _returns(links, [began + timedelta(seconds=one) for one in passed_s])
    return Shape(
        began=began,
        ended=ended,
        scans=len(scans),
        networks=networks,
        points=_drawn(steps + 1, step, links),
        step=step,
        walked=tuple(walked),
        every_s=every_s,
        reach_s=median(there - here for here, there in pairwise(passed_s)) / step,
        returns=_hidden(returns, steps + 1, step, links),
    )


# --- What was heard, and how far it went --------------------------------------


def _heard(scans: Sequence[LogRecord]) -> tuple[list[int], int]:
    """The networks each scan heard, a bit for each, and how many there were in all."""
    bits: dict[str, int] = {}
    heard = []
    for scan in scans:
        mask = 0
        for network in scan.networks:
            if network.identified:
                mask |= 1 << bits.setdefault(network.key, len(bits))
        heard.append(mask)
    return heard, len(bits)


def _everywhere(along: Sequence[float], heard: Sequence[int]) -> int:
    """The networks that were heard nearly all of the way, which say nothing of where it was.

    A phone's hotspot goes along, and so does what a bus carries. By how much of the way and
    not by how much of the time: whoever sat for an hour at the start of the walk heard the
    networks of one place for most of it, and those are as good as any.
    """
    steps = defaultdict[int, int](int)
    for far, mask in zip(along, heard, strict=True):
        steps[int(far / STEP)] |= mask
    everywhere = 0
    for bit in range(max(steps.values()).bit_length()):
        if sum(mask >> bit & 1 for mask in steps.values()) > EVERYWHERE * len(steps):
            everywhere |= 1 << bit
    return everywhere


def _during(where: Sequence[float], heard: Sequence[int], start: float, end: float) -> int:
    """All that was heard from one point of the walk to another, or nothing if it was too little."""
    together = 0
    for mask in heard[bisect_left(where, start) : bisect_right(where, end)]:
        together |= mask
    return together if together.bit_count() >= FEW else 0


def _alike(one: int, other: int) -> float:
    """How many of the networks of two moments are in both, from none to all of them."""
    both = (one & other).bit_count()
    return both / sqrt(one.bit_count() * other.bit_count()) if both else 0.0


def _walked(times: Sequence[float], heard: Sequence[int], every_s: float) -> list[float]:
    """How far the walk had gone by every so many seconds, in reaches.

    By how long it took, around each of those moments, for what was heard to be alike
    by 1/e. Somebody who stands hears the same for longer, and goes nowhere, and somebody
    who gets on a bicycle halfway goes farther in the same time. With nothing heard to
    tell by, it went on at its usual pace.
    """
    count = round(times[-1] / every_s) + 1
    around = [
        _during(times, heard, one * every_s - GRID_S, one * every_s + GRID_S)
        for one in range(count)
    ]
    stood = _stood(around, every_s)
    # Any closer together and the same scan could be in both.
    gaps = range(ceil(2 * GRID_S / every_s), max(2, int(STILL_S / every_s)) + 1)
    alike = {
        gap: [
            _alike(around[one], around[one - gap]) if around[one] and around[one - gap] else None
            for one in range(gap, count)
        ]
        for gap in gaps
    }
    near = PACE_S / every_s
    paces: list[float | None] = []
    for one in range(count):
        apart: list[tuple[float, float]] = []
        for gap in gaps:
            # The pairs that far apart with the middle of them near enough to here.
            low, high = ceil(one - near - gap / 2), int(one + near - gap / 2)
            these = [
                each for each in alike[gap][max(0, low) : max(0, high + 1)] if each is not None
            ]
            if these:
                apart.append((gap * every_s, -log(max(median(these), exp(-4.0)))))
                if apart[-1][1] >= 1.0:
                    break
        paces.append(0.0 if one in stood else _pace(apart))
    known = [pace for pace in paces if pace is not None]
    usual = median(known) if known else 0.0
    walked = [0.0]
    for here, there in pairwise(usual if pace is None else pace for pace in paces):
        walked.append(walked[-1] + (here + there) / 2 * every_s)
    return walked


def _pace(apart: Sequence[tuple[float, float]]) -> float | None:
    """How many reaches a second, by how many apart two moments seem that are so many seconds apart.

    One over how long a reach took. Where it never went that far, by how much farther apart
    they seem as the seconds go by, and not by how far: two scans from one chair are not quite
    alike either, and somebody who sat on it for an hour would have walked a few blocks.
    """
    if not apart:
        return None
    seconds, reaches = apart[-1]
    if reaches >= 1.0:
        before_s, before = apart[-2] if len(apart) > 1 else (0.0, 0.0)
        return 1.0 / (before_s + (seconds - before_s) * (1.0 - before) / (reaches - before))
    first_s, first = apart[0]
    return max(0.0, reaches - first) / (seconds - first_s) if seconds > first_s else None


def _stood(around: Sequence[int], every_s: float) -> set[int]:
    """The moments of each long silence, where what was heard before it is there after it.

    A laptop that was shut over a coffee is where it was. If what is heard is something
    else by then, it went there some way that nobody heard, and there is no shape. Nor is
    there one with short silences all along it, where there are hardly any networks: too few
    of its returns are left to be hidden, and those can come out right with the rest wrong.
    """
    found: set[int] = set()
    for silent, run in groupby(range(len(around)), lambda one: not around[one]):
        moments = list(run)
        if not silent or len(moments) * every_s <= SILENT_S:
            continue
        before, after = moments[0] - 1, moments[-1] + 1
        if before < 0 or after == len(around) or _alike(around[before], around[after]) < ALIKE:
            raise ShapeError(
                f"nothing was heard for {how_long(len(moments) * every_s)}, "
                f"{how_long(moments[0] * every_s)} into it, that says where it was by then"
            )
        found.update(moments)
    few = (sum(not each for each in around) - len(found)) / (len(around) - len(found))
    if few > TOO_OFTEN:
        raise ShapeError(
            f"for {few:.0%} of it there were fewer than {FEW} networks to say where it was"
        )
    return found


def _between(values: Sequence[float], index: float) -> float:
    """What a list has at a place that may be between two of its values."""
    first = min(max(int(index), 0), len(values) - 2)
    share = min(max(index - first, 0.0), 1.0)
    return values[first] + (values[first + 1] - values[first]) * share


def _when(walked: Sequence[float], far: float) -> float:
    """At which of the moments it had gone that far, or between which two."""
    after = min(max(bisect_left(walked, far), 1), len(walked) - 1)
    here, there = walked[after - 1], walked[after]
    return after - 1 + (min(max((far - here) / (there - here), 0.0), 1.0) if there > here else 0.0)


# --- Being back ----------------------------------------------------------------


def _links(along: Sequence[float], heard: Sequence[int], count: int, step: float) -> list[Link]:
    """Every two moments that are alike with enough of the walk in between."""
    around = [
        _during(along, heard, one * step - AROUND, one * step + AROUND) for one in range(count)
    ]
    later = ceil(LATER / step)
    return [
        Link(now, then, abs(log(alike)))
        for now in range(later, count)
        for then in range(now - later + 1)
        if (alike := _alike(around[now], around[then])) >= ALIKE
    ]


def _returns(links: Sequence[Link], clock: Sequence[datetime]) -> list[Return]:
    """The links of each time it was back, together: those next to each other both times."""
    left = {link[:2]: link for link in links}
    found = []
    while left:
        together, waiting = [], [next(iter(left))]
        while waiting:
            now, then = waiting.pop()
            if (link := left.pop((now, then), None)) is None:
                continue
            together.append(link)
            waiting += [(now + one, then + other) for one in (-1, 0, 1) for other in (-1, 0, 1)]
        nearest = min(together, key=lambda link: link.apart)
        found.append(Return(clock[nearest.now], clock[nearest.then], tuple(sorted(together))))
    return sorted(found, key=lambda one: one.now)


def _hidden(
    returns: Sequence[Return], count: int, step: float, links: Sequence[Link]
) -> tuple[Return, ...]:
    """The returns, and how far off the walk is drawn without some of them, one at a time."""
    if len(returns) > HIDDEN:
        chosen = {round(one * (len(returns) - 1) / (HIDDEN - 1)) for one in range(HIDDEN)}
    else:
        chosen = set(range(len(returns)))
    asked = []
    for index, one in enumerate(returns):
        if index in chosen:
            points = _drawn(count, step, sorted(set(links) - set(one.links)), ROUGHLY)
            now, then, apart = min(one.links, key=lambda link: link.apart)
            one = replace(one, missed_by=abs(dist(points[now], points[then]) - apart))
        asked.append(one)
    return tuple(asked)


# --- Drawing it ----------------------------------------------------------------


def _drawn(
    count: int, step: float, links: Sequence[Link], at_rest: float = AT_REST
) -> tuple[Point, ...]:
    """The points of the walk, `step` apart, where its steps and its returns let them rest."""
    # Every point against every other is a gigabyte for a day's drive. A few hundred of them
    # do, with the rest on the line from one to the next.
    every = ceil(count / LANDMARKS)
    marks = [*range(0, count - 1, every), count - 1]
    spread = _spread(_ways(count, step, links, marks))
    start = []
    for axis in (spread[: len(marks)], spread[len(marks) :]):
        for (first, here), (last, there) in pairwise(zip(marks, axis, strict=True)):
            each = (there - here) / (last - first)
            start += [here + each * one for one in range(last - first)]
        start.append(axis[-1])
    found = _lowest(_strain(count, step, links), start, at_rest)
    return tuple(zip(found[:count], found[count:], strict=True))


def _ways(
    count: int, step: float, links: Sequence[Link], marks: Sequence[int]
) -> list[list[float]]:
    """How far it is between some of the points, along the walk and through its returns."""
    joined: list[list[tuple[int, float]]] = [[] for _ in range(count)]
    ways = [(one, one + 1, step) for one in range(count - 1)] + list(links)
    for one, other, far in ways:
        joined[one].append((other, far))
        joined[other].append((one, far))
    found = []
    for start in marks:
        nearest = [inf] * count
        nearest[start] = 0.0
        waiting = [(0.0, start)]
        while waiting:
            far, here = heappop(waiting)
            if far > nearest[here]:
                continue
            for there, more in joined[here]:
                if far + more < nearest[there]:
                    nearest[there] = far + more
                    heappush(waiting, (far + more, there))
        found.append([nearest[one] for one in marks])
    return found


def _spread(ways: Sequence[Sequence[float]]) -> list[float]:
    """Points on a plane that are about that far from each other: every x, and then every y.

    Classical multidimensional scaling, by the two longest axes of the distances. It is
    what the points are let go from: near enough to where they belong for the rest to be
    a matter of settling, and not of being on the wrong side of each other.
    """
    count = len(ways)
    squares = [[far * far for far in row] for row in ways]
    means = [sum(row) / count for row in squares]
    middle = sum(means) / count
    inner = [
        [(means[one] + means[other] - middle - square) / 2 for other, square in enumerate(row)]
        for one, row in enumerate(squares)
    ]
    axes: list[list[float]] = []
    points: list[float] = []
    for axis in (1.3, 2.3):
        # Any start will do that is not at right angles to the answer.
        along = [sin((one + 1) * axis) for one in range(count)]
        length = 0.0
        for _ in range(300):
            for other in axes:
                share = _dot(other, along)
                along = [one - share * each for one, each in zip(along, other, strict=True)]
            turned = [_dot(row, along) for row in inner]
            before, length = length, sqrt(_dot(turned, turned))
            along = [one / max(length, 1e-12) for one in turned]
            if abs(length - before) <= 1e-7 * length:
                break
        axes.append(along)
        points += [sqrt(length) * one for one in along]
    return points


def _strain(count: int, step: float, links: Sequence[Link]) -> Cost:
    """What it costs the points to be where they are, and which way each would rather go.

    A step or a return that is off by less than it gives costs little, and one that is off
    by far more does not pull in proportion: that is a return that never was, and the rest
    of the walk knows better.
    """
    ties = Counter(end for link in links for end in link[:2])
    pulls = [(one, one + 1, step, 1.0, 1 / (PACE_OFF * step)) for one in range(count - 1)]
    for now, then, apart in links:
        weight = RETURNS_PULL * step * 2 / max(6, ties[now] + ties[then])
        pulls.append((now, then, apart, weight, 1 / max(RETURN_OFF * apart, NEAREST)))
    bend = STRAIGHT * step
    turning = TURN_COSTS / step

    def cost(points: list[float]) -> tuple[float, list[float]]:
        at = list(map(complex, points[:count], points[count:]))
        slope = [0j] * count
        total = 0.0
        for one, other, far, weight, gives in pulls:
            between = at[one] - at[other]
            apart = abs(between)
            off = (apart - far) * gives
            root = sqrt(1.0 + off * off)
            total += weight * (root - 1.0)
            between *= weight * off * gives / (root * max(apart, 1e-9))
            slope[one] += between
            slope[other] -= between
        for one in range(1, count - 1):
            turn = at[one - 1] - 2 * at[one] + at[one + 1]
            root = hypot(turn.real, turn.imag, bend)
            total += turning * (root - bend)
            turn *= turning / root
            slope[one - 1] += turn
            slope[one] -= 2 * turn
            slope[one + 1] += turn
        return total, [one.real for one in slope] + [one.imag for one in slope]

    return cost


def _dot(one: Sequence[float], other: Sequence[float]) -> float:
    return sum(map(mul, one, other))


def _lowest(cost: Cost, start: list[float], at_rest: float = AT_REST) -> list[float]:
    """Where a cost is least, from a start downhill: L-BFGS, with its last five steps.

    Every point is moved at once. Moved one at a time, each to where its own links would
    have it, they never got the shape as a whole any straighter than it began.
    """
    here = start
    total, slope = cost(here)
    steps: deque[tuple[list[float], list[float], float]] = deque(maxlen=5)
    lately: deque[float] = deque([total], maxlen=10)
    for _ in range(MOST_STEPS):
        way = slope
        shares = []
        for moved, turned, curve in reversed(steps):
            share = _dot(moved, way) / curve
            shares.append(share)
            way = [one - share * each for one, each in zip(way, turned, strict=True)]
        if steps:
            _, turned, curve = steps[-1]
            size = curve / _dot(turned, turned)
        else:
            size = 1 / max(sqrt(_dot(slope, slope)), 1e-12)
        way = [size * one for one in way]
        for (moved, turned, curve), share in zip(steps, reversed(shares), strict=True):
            back = share - _dot(turned, way) / curve
            way = [one + back * each for one, each in zip(way, moved, strict=True)]
        downhill, far = _dot(slope, way), 1.0
        while True:
            there = [one - far * each for one, each in zip(here, way, strict=True)]
            total_there, slope_there = cost(there)
            if total_there <= total - 1e-4 * far * downhill:
                break
            far *= 0.4
            if far < 1e-6:  # as low as it goes, to the last digit
                return here
        moved = [one - each for one, each in zip(there, here, strict=True)]
        turned = [one - each for one, each in zip(slope_there, slope, strict=True)]
        if (curve := _dot(moved, turned)) > 1e-10:
            steps.append((moved, turned, curve))
        here, total, slope = there, total_there, slope_there
        lately.append(total)
        if len(lately) == lately.maxlen and lately[0] - total < at_rest * total:
            break
    return here


# --- Putting it on the ground ----------------------------------------------------


def placed(shape: Shape, waypoints: Sequence[Waypoint]) -> Placed:
    """The shape on the ground, by where the walk was at a few moments of it.

    They say which way is north, how long a reach is and whether the shape is in a mirror,
    and nothing else: none of them bends it. So each can be left out, and be found or not by
    the others, which is how far off the rest of the walk is likely to be.
    """
    known = [
        (one, place)
        for one in waypoints
        if (place := one.coordinates) is not None and shape.began <= one.time <= shape.ended
    ]
    if len(known) < CORNERS:
        raise ShapeError(
            f"it takes {CORNERS} crossings with coordinates, passed during the walk, to say where "
            f"on the ground its shape goes, and it has {len(known)}"
        )
    here = known[0][1]
    ground = [complex(*east_north(here, place)) for _, place in known]
    ways = []
    for mirrored in (False, True):
        points = [_seen(shape.at(one.time), mirrored) for one, _ in known]
        turn, move = _fitted(points, ground)
        off = sum(abs(turn * one + move - to) ** 2 for one, to in zip(points, ground, strict=True))
        ways.append((off, mirrored, turn, move, points))
    (off, mirrored, turn, move, points), (other, *_) = sorted(ways, key=lambda way: way[0])
    if other - off <= MIRRORED * abs(turn) ** 2:
        raise ShapeError(
            "its crossings with coordinates are too near a line, or to each other, to say which "
            "way round the shape goes: seen in a mirror it fits them about as well. One that is "
            "away from the rest would say it"
        )
    corners = []
    for index, (one, place) in enumerate(known):
        by, to = _fitted(points[:index] + points[index + 1 :], ground[:index] + ground[index + 1 :])
        drawn = by * points[index] + to
        missed_m = distance_metres(*place, *place_at(here, drawn.real, drawn.imag))
        corners.append(Corner(one.time, one.name, place, missed_m))
    return Placed(tuple(corners), here, mirrored, turn, move)


def _seen(point: Point, mirrored: bool) -> complex:
    return complex(point[0], -point[1] if mirrored else point[1])


def _fitted(points: Sequence[complex], ground: Sequence[complex]) -> tuple[complex, complex]:
    """The turn, with its scale, and the move that leave some points the nearest to others."""
    middle, there = sum(points) / len(points), sum(ground) / len(ground)
    turn = sum(
        (to - there) * (one - middle).conjugate() for one, to in zip(points, ground, strict=True)
    ) / max(sum(abs(one - middle) ** 2 for one in points), 1e-12)
    return turn, there - turn * middle


# --- Saying it ---------------------------------------------------------------------


def format_shape(shape: Shape, ground: Placed | None = None) -> str:
    """Where the walk was back, whether the rest of it knew, and where on the ground it was."""
    back = shape.returns
    lines = [
        _paragraph(
            f"{how_long((shape.ended - shape.began).total_seconds())} of walk, from "
            f"{counted(shape.scans, 'scan')} and {counted(shape.networks, 'network')}. "
            f"It was back somewhere it had been {counted(len(back), 'time')}:"
        )
    ]
    for one in back:
        off = "" if one.missed_by is None else f" ({how_long(one.missed_by * shape.reach_s)} off)"
        lines.append(f"  {one.now:%H:%M:%S}, where it was at {one.then:%H:%M:%S}{off}")
    asked = sum(one.missed_by is not None for one in back)
    if len(back) == 1:
        hidden, them, half = "It was hidden", "it", "It was"
    else:
        hidden = f"{'They' if asked == len(back) else asked} were hidden one at a time"
        them, half = "them", "Half were"
    said = f"{hidden}, to see how far off the rest of the walk would put {them}, in walking. {half}"
    missed = how_long(shape.missed_by * shape.reach_s)
    if not shape.holds:
        said += (
            f" {missed} off or more, so where it turned cannot be told, and no shape is drawn. It "
            "takes a longer walk, or one that is back more often where it has been."
        )
        return "\n".join([*lines, "", _paragraph(said)])
    said += (
        f" within {missed}, so its shape can be told. "
        f"{sum(shape.held) / len(shape.held):.0%} of it is near enough to a return to be held "
        "there. The rest is more of a guess, and is dotted in the drawing."
    )
    lines += ["", _paragraph(said), ""]
    if ground is None:
        said = (
            "It has no north and no metres, and may be in a mirror. With --corners, "
            f"{CORNERS} crossings or more of a notebook with coordinates say all three."
        )
        return "\n".join([*lines, _paragraph(said)])
    said = (
        f"It was put on the ground by {len(ground.corners)} crossings. Each was left out in turn, "
        "to see how far off the others would put it:"
    )
    lines.append(_paragraph(said))
    lines += [f"  {one.when:%H:%M:%S} {one.name}: {one.missed_m:.0f} m" for one in ground.corners]
    said = (
        f"Half were within {median(one.missed_m for one in ground.corners):.0f} m, which is about "
        "how far off the rest of the walk is. "
        f"It was some {shape.walked[-1] * ground.reach_m / 1000:.1f} km long."
    )
    return "\n".join([*lines, _paragraph(said)])


def _paragraph(text: str) -> str:
    return textwrap.fill(text, 90)
