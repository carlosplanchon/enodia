"""The notebook that a walk was placed by, out of the map that it is in.

A map does not keep the notebook of a walk. It keeps where each scan was, and that was worked out
from when the corners around it were noted, so it can be worked back. Neither the notebook nor the
log has to be at hand for it, which is what there is of a walk that somebody else gave, or of one
that was put in the map in another year.

What is told apart of two maps goes by it (`enodia.diff`), and so does what is asked of the corners
of a walk whose files are not there (`enodia.corners`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from enodia.fingerprint import Fingerprint, Place
from enodia.placings import when_of
from enodia.reconcile import distance_metres, folded, is_stop
from enodia.same import ends_of

# Which block of its notebook a fingerprint is on is the last of what its walk is called.
LEG = re.compile(r"#(\d+)$")
# A map has four decimals of the share of its block that a scan had gone down.
ROUNDED = 0.00005
# And six of where it was, which is no further than this from there, in metres.
ROUNDED_M = 0.08
# And a moment is worked out no nearer than this, in seconds.
WORKED_OUT_S = 0.002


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
    if len(timed) > 1 and is_late(timed[0], timed[1], 0.0):
        return None
    found = sorted((one for one in said if one.where is not None), key=lambda one: one.carried_m)
    there = found[0] if found else said[0]
    if not timed:
        return there
    return replace(timed[0], where=there.where, doubt_m=there.doubt_m, carried_m=there.carried_m)


def is_late(one: CornerNoted, other: CornerNoted, by_more_than: float) -> bool:
    """Whether two that say when a corner was noted say two times."""
    late = seconds_later(one, other)
    return late is not None and abs(late) > by_more_than + one.doubt_s + other.doubt_s


def seconds_later(one: CornerNoted, other: CornerNoted) -> float | None:
    """How many seconds later than the one the other was noted, or None where one does not say."""
    if one.when is None or other.when is None:
        return None
    return (other.when - one.when).total_seconds()
