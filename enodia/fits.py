"""Which of two notebooks of one walk has it right, by the walk itself and by what others heard.

A walk that is in two maps in two ways was placed by two notebooks, as a rule since somebody put a
corner of the one right. Neither map says which. What a map does say is enough to read both of them
back out (`enodia.noted`), so they are set side by side here, corner by corner, and each corner that
the two do not have alike is set against the pace of the walk and against what other walks heard
(`enodia.corners`), as it is in the one and as it is in the other.

`--map-diff` tells that of each corner. `--map-merge` has to have the walk in one of the two ways,
and goes by what the maps say of how each came to be, which is the same for everybody whatever else
they have in theirs. That is never decided by this, or two people with the same walks would not have
the same map. What this is for there is to say so where it is the other one that fits.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path
from typing import NamedTuple

from enodia.blame import SAME_PLACE_M, called_short, filled
from enodia.compare import listed
from enodia.corners import Misnoted, NotedChecked, check_noted
from enodia.fingerprint import Fingerprint
from enodia.merge import MapMerged, read_as, to_have_it_so
from enodia.netlog import counted, shown
from enodia.noted import CornerNoted, Noted, corners_noted, is_late, seconds_later
from enodia.placings import Placed, prints_of, when_of
from enodia.reconcile import distance_metres
from enodia.same import ANOTHER_PLACE_M, SAME_CORNER_M

# Two notebooks have a corner at two times where those are further apart than this, with what
# either may be off by. A watch shows no less than a second.
ANOTHER_TIME_S = 0.5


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


class Stands(NamedTuple):
    """Which of the two corners that a walk is said to have been at it was at, and who says so."""

    which: int | None  # nought for that of the first notebook, one for the second's, or neither
    by: tuple[str, ...]  # what the other walks are called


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
    # And at which of the two the walk was, of each of the `moved` ones and then of each of those
    # that are `another` in each.
    stands: tuple[Stands | None, ...] = ()
    outings: tuple[str, ...] = ()  # the other walks that had a say in when they were noted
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

    @property
    def votes(self) -> tuple[int, int, int]:
        """Of the corners that are not at one time and in one place in the two, for how many it is
        the first that fits, for how many the second, and how many there are."""
        said: dict[tuple[int, int], set[int | None]] = {}
        for pairs, each in (
            (self.late, self.fits),
            ((*self.moved, *self.another), self.stands),
        ):
            for pair, one in zip(pairs, each, strict=True):
                said.setdefault(pair.at, set()).update(() if one is None else (one.which,))
        return (
            sum(one == {0} for one in said.values()),
            sum(one == {1} for one in said.values()),
            len(said),
        )

    @property
    def by(self) -> str:
        """What says which of the two it is, for the ones of which something does."""
        others = {who for one in self.stands if one is not None for who in one.by}
        return by_what_told({*self.outings, *others}, any(one is not None for one in self.fits))


def corners_compared(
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
    late = tuple(one for one in pairs if is_late(one.ours, one.theirs, ANOTHER_TIME_S))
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
        located=only_one_says([(one.ours.where, one.theirs.where) for one in pairs]),
        nowhere=sum(one.ours.where is None is one.theirs.where for one in pairs),
        near_m=max(
            (max(one.doubt_m, one.apart_m or 0) for one in pairs if one not in moved), default=0
        ),
        near_s=max(
            (max(one.doubt_s, abs(one.later_s)) for one in pairs if one not in late), default=0
        ),
    )
    if not (late or moved or another):
        return found
    wanted = (*late, *moved, *another)
    checked = [
        check_noted(noted, some, rest, {pair.at[side] for pair in wanted})
        for side, (noted, some) in enumerate(zip(read, prints, strict=True))
    ]
    asked = [one.checked for one in checked if one.checked.asked]
    return replace(
        found,
        fits=tuple(_which_fits(one, checked) for one in late),
        stands=tuple(_which_stands(one, checked) for one in (*moved, *another)),
        outings=tuple(sorted({name for one in asked for name in one.outings})),
        shows_s=max(one.shows_s for one in asked) if len(asked) == 2 else None,
    )


def only_one_says(each: Iterable[tuple[object, object]]) -> tuple[int, int]:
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
    return seconds_later(one, other) is not None and not is_late(one, other, ANOTHER_TIME_S)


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


def _which_fits(pair: CornerPair, checked: Sequence[NotedChecked]) -> Fits | None:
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


def _which_stands(pair: CornerPair, checked: Sequence[NotedChecked]) -> Stands | None:
    """At which of two corners a walk was, or None where what others heard has it at neither of
    them nor anywhere else.

    Where one of the two is one that it was not at, and there is nothing against the other, it is
    that one. Both of them are asked about in the same way, and the other would have been said to be
    as wrong as the one, had it been.
    """
    away = [one.elsewhere(at) for one, at in zip(checked, pair.at, strict=True)]
    if away[0] is None and away[1] is None:
        return None
    which = None if None not in away else int(away[0] is not None)
    by = {who for one in away if one is not None for who in (*one.there, *one.here)}
    return Stands(which, tuple(sorted(by)))


# --- For a person to read ------------------------------------------------------


def by_what_told(outings: Iterable[str], pace: bool = True) -> str:
    """What it is that says which of two fits."""
    many = len(set(outings))
    heard = f"what {counted(many, 'other walk')} heard" if many else ""
    return " and ".join(["the pace of the walk"] * (pace or not heard) + [heard] * bool(heard))


def fits_told(corners: CornersCompared, that: str) -> str:
    """Which of the two times of some corners fit the rest of the walk, as far as anything says."""
    by = by_what_told(corners.outings)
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


def stands_told(stands: Sequence[Stands | None], that: str) -> str:
    """At which of the two corners that two notebooks have at one time the walk was, given that of
    each, or nothing where nobody was near enough to any of them to say."""
    said = [one for one in stands if one is not None]
    if not said:
        return ""
    many = len(stands)
    by = by_what_told((who for one in said for who in one.by), pace=False)
    side = [sum(one.which == at for one in said) for at in (0, 1)]
    one, was = ("one", "it was") if many == 1 else ("ones", "they were")
    if many in side:
        who, other = ("the map", that) if side[0] else (that, "the map")
        return (
            f"The walk was at the {one} in {who} when {was} noted, by {by}, and not at the {one} "
            f"in {other}."
        )
    each = [
        (side[0], "at the one in the map at"),
        (side[1], f"at the one in {that} at"),
        (len(said) - sum(side), "at neither at"),
        (many - len(said), "nobody knows where at"),
    ]
    if many == 1:
        return f"The walk was at neither, by {by}."
    where = listed([f"{said} {number}" for number, said in each if number])
    return f"By {by} the walk was {where}."


def weigh_merge(merged: Sequence[MapMerged], known: Sequence[Fingerprint]) -> Iterator[str]:
    """Whether what a map has now of each walk that it was given in two ways is what fits, each as
    it is worked out: some seconds a walk.

    What it has is set against each other way that there was of the walk, once however many had it
    so. And walk by walk, which is the one order whatever that of the maps was.

    :param merged: what came of putting some maps into it (`merge_maps`).
    :param known: that one as it is now (`read_map`).
    """
    two_ways = [
        (when_of(walk.began), walk.outing, str(two.whose or ""), two)
        for one in merged
        for walk in one.walks
        for two in walk.placings
    ]
    told = set()
    for _, outing, _, two in sorted(two_ways, key=lambda each: each[:3]):
        both = two.now.spelled, two.other.spelled
        corners = None if both in told else corners_compared(two.now, two.other, known)
        told.add(both)
        if corners is not None:
            said = weighed_told(outing, corners, two.whose, len(merged) == 1)
            if said:
                yield filled(said)


def weighed_told(
    outing: str, corners: CornersCompared, whose: Path | None = None, alone: bool = True
) -> str:
    """Whether the walk itself and what others heard agree with how a map has it now, and not with
    another way that there was of it, or nothing where neither says.

    :param corners: what the notebooks that the two are by do not have alike, that of the map
        first (`corners_compared`).
    :param whose: which of the maps that were put into it has the other, or None for what it had.
    :param alone: whether that was the only one.
    """
    now, before, many = corners.votes
    if not now and not before:
        return ""
    if whose is None:
        which, here, there = "the map had otherwise", "it has", "it had"
        tells = "--map-diff tells them one by one, with a copy of the map from before"
        puts = "--map-add LOG NOTEBOOK --replace, with the notebook that it went by, puts it back"
    else:
        path = shown(str(whose))
        which, here, there = f"the map and {path} do not have alike", "the map has", f"{path} has"
        tells = f"--map-diff {path} tells them one by one"
        puts = (
            f"{to_have_it_so(path, alone)} puts it, and each other walk that both have, as {path} "
            "has it"
        )

    def them(those: int) -> str:
        return "it" if those == 1 else "them"

    fit = now or before
    those = "the one corner" if many == 1 else f"{fit} of the {many} corners"
    said = f"{called_short(outing)}: {those} that {which} {'fits' if fit == 1 else 'fit'}"
    if now and before:
        said += f" {corners.by} as {here} {them(now)} now, and {before} as {there} {them(before)}"
        return f"{said}. {tells}."
    if now:
        return f"{said} {corners.by} as {here} {them(now)} now."
    it = them(before)
    return f"{said} {corners.by} as {there} {it}, and not as {here} {it} now. {puts}."
