"""Which corners of a notebook the walk was not at when it has it there.

A corner noted late is one that the walk was at, and at another time (`enodia.corners`). This is
about the ones that it was never at. Somebody goes down one street and notes the next one, which
goes the same way a hundred metres off and crosses the very same streets, or writes one corner for
another, or has where one is from somebody who had it wrong. Each block takes what a block takes, so
the pace of the walk says nothing of it, and in a map there is a street where what is heard is what
is heard on another.

What others heard does say. The scans that a walk took around a corner are put where the rest of a
map has what they heard, as those of anybody who asks where they are (`locate_scan`). Around one
that is right they come out there. Around one that is not they come out where the walk was, and they
are nothing like what others heard at the corner.

It takes both of those for a corner to be named. By the first alone, one that nobody else was near
to would be, since its scans are put on the nearest street that anybody was down. By the second
alone, one where the street has changed since would be, and that has whatever is heard there no more
alike anywhere else.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import inf, sqrt
from statistics import median, median_low
from typing import NamedTuple

from enodia.fingerprint import (
    BLOCK_M,
    Fingerprint,
    InView,
    Levels,
    Location,
    Rarity,
    Rest,
    locate_scan,
    looks_at,
)
from enodia.reconcile import Waypoint, distance_metres, folded, is_stop
from enodia.same import ANOTHER, SAME_CORNER_M, ends_of, on_the_ground

# The scans around a corner are the ones that the notebook has this near to it, in metres along the
# walk, and no more of them than so many are asked, nor fewer than have to be put somewhere.
AROUND_M = 25.0
SCANS_ASKED = 6
LEAST_FOUND = 3
BESIDE_BLOCKS = 4  # and the pace that says how long that is, is that of so many on either side
# What others heard at a corner is what they heard this near to it, down any street.
AT_IT_M = 30.0
# The middle of where the scans around a corner are put is this far from it where the walk was not
# there. Around the ones of Dolores that are right it was 46 m from there or more in one of a
# hundred, and around ones of a street noted as the next one 69 m or less.
AWAY_M = 50.0
# And they are less than this as much like what others heard at the corner as like what was heard
# where they are put. Of the ones that are right, one in a hundred was less than 0.64, and of the
# others one in a hundred was more than 0.51.
SHARE = 0.6
# Or with nobody else ever at the corner, they are this much like that at the least. Around ones
# that are right, on a street that nobody else was down, they were 0.50 like it at the most.
ALIKE = 0.55

_Where = tuple[float, float]


@dataclass(frozen=True)
class Elsewhere:
    """A corner that the walk was not at when its notebook has it there, as others heard it."""

    at: int  # which crossing of the notebook it is, counted from nought
    point: Waypoint  # as it was noted
    noted: _Where  # where that is, as others have it where the notebook does not say
    where: _Where  # and where the others heard what the walk did
    away_m: float  # which is so far from there
    name: str | None  # what the map calls the corner that is there, where there is one
    block: tuple[str, str]  # and the block that it was heard on, or the one where most of it was
    there: tuple[str, ...]  # the outings that heard it there, the most like it first
    here: tuple[str, ...]  # and those that were at the corner that was noted, if any was
    alike: float  # how much like what was heard there what the walk heard is, up to one
    # Of how many of the corners in a row with it, itself among them, more than one other outing has
    # something to say.
    settled: int = 0

    @property
    def rival(self) -> str | None:
        """The one other outing that has anything to say of it, where there is but one. Then it is
        the word of one notebook against that of another, and either may be the one that is off.

        Not of one that is in a row with some that others settle. Whoever has some corners of a
        street on the next one has the ones in between there too, and who else was at each of them
        changes from one to the next."""
        others = {*self.there, *self.here}
        return None if self.settled or len(others) > 1 else next(iter(others), None)


class WhereItWas(NamedTuple):
    """What others have to say of where a walk was at each of the corners of its notebook. Of the
    ones that are in neither they have nothing."""

    there: tuple[int, ...] = ()  # which crossings of the notebook it was at
    elsewhere: tuple[Elsewhere, ...] = ()  # and the ones that it was not


@dataclass(frozen=True)
class _End:
    """An end of a stretch that others were down."""

    key: tuple[str, str]
    side: float  # nought for the end that a map has first, and one for the other
    long: float
    where: _Where | None
    outings: tuple[str, ...]


class Around:
    """What others heard, with each scan of a walk put where it is the most like that."""

    def __init__(self, others: Iterable[Fingerprint], weigh: Rarity) -> None:
        self.rest = Rest(others)
        self.weigh = weigh
        self.levels = Levels.of(self.rest, weigh)
        self._ends: dict[str, list[_End]] | None = None

    def ends_at(self, point: Waypoint) -> Sequence[_End]:
        """The stretches that end at a corner as a notebook has it.

        By its name, but for the ones that others have too far from where the notebook does: those
        are of a corner with its name right and the coordinates of somewhere else. Then it is
        whatever ends where it says, by whatever name.
        """
        ends, where = self.ends(point.name), on_the_ground(point)
        if where is None or not ends:
            return ends
        near = [
            one for one in ends if not one.where or distance_metres(*where, *one.where) < AWAY_M
        ]
        return near or [
            one
            for some in self._every().values()
            for one in some
            if one.where is not None and distance_metres(*where, *one.where) <= SAME_CORNER_M
        ]

    def ends(self, corner: str) -> Sequence[_End]:
        """The stretches that end at a corner, by its name."""
        return self._every().get(folded(corner), ())

    def _every(self) -> Mapping[str, list[_End]]:
        if self._ends is None:
            self._ends = {}
            for key, prints in self.levels.by_stretch.items():
                if is_stop(*key):
                    continue
                places = [one.place for one in prints]
                long = max(place.length_m or BLOCK_M for place in places)
                outings = tuple(sorted({one.outing for one in prints}))
                for side, end in zip((0.0, 1.0), ends_of(places), strict=True):
                    where = None if end is None or end.within else end.where
                    self._ends.setdefault(key[int(side)], []).append(
                        _End(key, side, long, where, outings)
                    )
        return self._ends

    def like(self, scan: InView, ends: Iterable[_End]) -> float | None:
        """How like what others heard at a corner a scan is, at the most, or as much of that as
        makes no difference (`SHARE`). None where nobody heard anything there."""
        best = None
        for end in ends:
            there = self.levels.likeness(end.key, scan)
            near = [
                cosine
                for fraction, cosine in there or ()
                if abs(fraction - end.side) * end.long <= AT_IT_M
            ]
            if near:
                best = max(near) if best is None else max(best, *near)
                if best >= SHARE:  # and each stretch that is not asked about need not be fitted
                    break
        return best

    def put(self, scan: InView) -> Location | None:
        """Where others heard what a scan did, or None where nobody has or where nobody says where
        that is."""
        found = self.levels.place(locate_scan(self.rest, scan, by_rarity=self.weigh), scan)
        return None if found is None or on_the_ground(found.place) is None else found

    def heard_by(self, scan: InView, put: Location) -> dict[str, float]:
        """Which outings heard what a scan did where it was put, and how like it that was.

        Not whoever was down there and heard something else. Of a street that one walk has under
        the name of the next one, that is everybody who was down the next one, and what they heard
        there says that it is that walk that has it wrong, and not whoever comes down the street
        later and heard what it did.
        """
        like: dict[str, float] = {}
        for one in looks_at(self.rest, scan, by_rarity=self.weigh):
            if one.place.key == put.place.key:
                like[one.outing] = max(one.score, like.get(one.outing, 0.0))
        least = SHARE * max(like.values(), default=0.0)
        return {outing: score for outing, score in like.items() if score >= least}

    def named(self, where: _Where, found: Iterable[Location]) -> str | None:
        """What the map calls the corner that is nearest to a place, of those of the stretches that
        some scans were put on, where one is near enough for that to be it."""
        near = {
            (distance_metres(*where, *end.where), name)
            for one in found
            for name in one.place.stretch
            for end in self.ends(name)
            if end.where is not None
        }
        away, name = min(near, default=(inf, None))
        return name.removesuffix(ANOTHER) if name and away <= SAME_CORNER_M else None


def elsewhere(
    points: Sequence[Waypoint],
    moments: Sequence[Sequence[float]],
    blocks: Sequence[tuple[tuple[str, str], float | None]],
    scans: Sequence[tuple[float, InView]],
    around: Around,
) -> WhereItWas:
    """Which corners of a notebook the walk was at, and which it was not, by what others heard.

    :param moments: when each corner was passed, in seconds, by each account that there is of it: as
        it was noted, and then as it would have been where some were noted late. One that the walk
        was at by any of those is one that it was at.
    :param blocks: from each corner to the next: which stretch it is, as a map has it, and how many
        metres, where it is known.
    :param scans: what the walk heard, each with its second, in order.
    """
    when = [second for second, _ in scans]
    lengths = [length for _, length in blocks]
    there: list[int] = []
    away: list[Elsewhere] = []
    for at, point in enumerate(points):
        # Down the two that the walk took first, where most of them are found to be right.
        its_own = {key for key, _ in blocks[max(at - 1, 0) : at + 1]}
        ends = sorted(around.ends_at(point), key=lambda end: end.key not in its_own)
        said: list[Elsewhere | bool | None] = []
        for some in dict.fromkeys(_near(at, times, lengths, when) for times in moments):
            said.append(_was_there(at, point, [scans[one][1] for one in some], ends, around))
            if said[-1] is True:
                there.append(at)
                break
        else:
            if None not in said:
                away += [one for one in said[:1] if isinstance(one, Elsewhere)]
    return WhereItWas(tuple(there), _in_rows(away))


def _in_rows(away: Sequence[Elsewhere]) -> tuple[Elsewhere, ...]:
    """Some corners, each with how many of those that it is in a row with are `settled`. One that
    nothing is said of in between makes no two rows of them."""
    rows: list[list[Elsewhere]] = []
    for one in away:
        if not rows or one.at - rows[-1][-1].at > 2:
            rows.append([])
        rows[-1].append(one)
    settled = [sum(one.rival is None for one in row) for row in rows]
    return tuple(
        replace(one, settled=many) for row, many in zip(rows, settled, strict=True) for one in row
    )


def _near(
    at: int, times: Sequence[float], lengths: Sequence[float | None], when: Sequence[float]
) -> tuple[int, ...]:
    """Which scans a walk took around a corner, by when each of its corners was passed.

    That goes by the pace of the walk on the blocks around it, and not by how long the notebook has
    the two that it is between: of a corner that is noted as one on the other side of the town those
    are as long as the way there, and there was no scan that was near to it.

    Of a corner on two lines, which is where somebody stood for as long as there is between them, no
    more than of a block. Whoever has the last corner of a street under the name of the one that
    comes after it has that one twice, and it was the one after it that looked wrong with all of the
    block between the two taken for a stop.
    """
    beside = range(max(at - BESIDE_BLOCKS, 0), min(at + BESIDE_BLOCKS, len(lengths)))
    took = {leg: times[leg + 1] - times[leg] for leg in beside}
    paces = [(lengths[leg] or BLOCK_M) / took[leg] for leg in beside if took[leg] > 0]
    # The lower of the two in the middle, since the corner before the first or after the last may be
    # the one that is far off, and then half of what there is around it is of that.
    near = AROUND_M / median_low(paces) if paces else 0.0
    first = times[at] - min(near, took.get(at - 1, 0.0))
    last = times[at] + min(near, took.get(at, 0.0))
    some = range(bisect_left(when, first), bisect_right(when, last))
    return tuple(some[:: -(-len(some) // SCANS_ASKED) or 1])


def _was_there(
    at: int, point: Waypoint, scans: Sequence[InView], ends: Sequence[_End], around: Around
) -> Elsewhere | bool | None:
    """Whether a walk was at a corner when it took some scans, or where it was if it was not. None
    where there is no telling.

    :param ends: the stretches that others were down and that end there.
    """
    corner = on_the_ground(point) or next((one.where for one in ends if one.where), None)
    if corner is None or len(scans) < LEAST_FOUND:
        return None
    alike = [like for scan in scans if (like := around.like(scan, ends)) is not None]
    # That half of them are as like as this, or less.
    here = median_low(alike) if alike else None
    if here is not None and here >= SHARE:  # there is nowhere that they could be so much more like
        return True
    found: list[Location] = []
    asked: list[InView] = []
    beside = 0
    for scan in scans:
        put = around.put(scan)
        if put is None or put.place.coordinates is None:
            continue
        found.append(put)
        asked.append(scan)
        # With more than half of them as near as this, the middle of all of them is no further than
        # that to the north and to the east, wherever the rest are put.
        beside += distance_metres(*corner, *put.place.coordinates) < AWAY_M / sqrt(2)
        if 2 * beside > len(scans):
            return True
    if len(found) < LEAST_FOUND:
        return None
    middle = _middle([put.place.coordinates for put in found if put.place.coordinates])
    away = distance_metres(*corner, *middle)
    if away < AWAY_M:
        return True
    there = median(put.rssi_cosine or 0.0 for put in found)
    if there < ALIKE if here is None else here >= SHARE * there:
        return None
    start, end = Counter(put.place.stretch for put in found).most_common(1)[0][0]
    return Elsewhere(
        at,
        point,
        corner,
        middle,
        away,
        around.named(middle, found),
        (start.removesuffix(ANOTHER), end.removesuffix(ANOTHER)),
        _most(map(around.heard_by, asked, found)),
        tuple(sorted({outing for end in ends for outing in end.outings})) if alike else (),
        there,
    )


def _middle(places: Sequence[_Where]) -> _Where:
    """The middle of some places, which one or two that are far from the rest do not move."""
    return median(lat for lat, _ in places), median(lon for _, lon in places)


def _most(heard: Iterable[Mapping[str, float]]) -> tuple[str, ...]:
    """Which outings some scans were put by, but for those that no more than a few of them were. The
    first is the one that where they were put rests on the most."""
    times: Counter[str] = Counter()
    like: Counter[str] = Counter()
    for some in heard:
        times.update(some.keys())
        like.update(some)
    most = max(times.values(), default=0)
    return tuple(
        sorted((one for one in times if 2 * times[one] >= most), key=lambda one: (-like[one], one))
    )
