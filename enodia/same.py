"""What a map has by more than one name: a corner that two notebooks call otherwise, and a walk
that two laptops recorded.

A map keeps every walk as its own notebook had it, and what two of them have in common is
nowhere in it. It is worked out here, out of the whole map, each time that one is read. So
nothing that anybody noted is lost or put in the words of somebody else, two maps put together
are the same file in whatever order (`enodia.merge`), and what is taken for one thing today can
be told apart by a later Enodia with no map to bring up to date.

A corner is a point on the ground, and its name is what somebody called it. The name was all
there was of it, so a corner noted as "Rubio y Argentina" and as "Argentina y Rubio" was two,
with two blocks to each side of it where there is one, and that of 18 de Julio and Artigas was
the same in every town that has those two streets, which is most of them. Where it is known
where they are, that is what tells one from another (`Corners`).

A walk is somebody going down some streets once. Two laptops that went along are two logs, each
with a name of its own, and what they heard is one thing that happened. Taken for two walks
they agree as no two days do, and the map looks better than it is (`one_walk_each`).

And a log can be in a map by two notebooks, each of which counts the blocks that it has. One time
down a block is then a number in the one and another number in the other, and two blocks can have
the same (`_each_pass_once`).
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import combinations, pairwise
from math import cos, inf, radians
from statistics import fmean, median
from typing import TYPE_CHECKING, NamedTuple

from enodia.reconcile import canonical, folded, is_stop, named
from enodia.sources import Source, walk_of
from enodia.streets import BLOCK_M, EARTH_RADIUS_M, distance_metres

if TYPE_CHECKING:
    from enodia.fingerprint import Fingerprint, Place
    from enodia.reconcile import Waypoint

# Two corners no further apart than this are one, whatever each is called, unless a notebook has
# the two of them.
SAME_CORNER_M = 25.0
# And no further apart than this they are one even so, since that is one spot to anybody: a
# notebook that has a corner as "Rubio y Argentina" one time and as "Argentina y Rubio" another
# has it at the coordinates of the one crossing.
SAME_SPOT_M = 5.0
# And two that are called the same are two where they are further apart than this.
ANOTHER_PLACE_M = 200.0
# How far from the line of a block a corner is that is still on that block.
ON_THE_LINE_M = 15.0
# How far from a corner another is that is around there, for a notebook that has the two of them
# to say by the one which of two towns the other is of.
AROUND_M = 5_000.0
# A walk made to share has its first crossing at nought and nought, and the rest from there
# (`enodia.anonymize.Shift`): nothing is said of where two corners are by how far apart these put
# them. In degrees, and there is no street this near to that point.
MADE_UP = 1.0

# Somebody who says nothing of where a corner is was at the one that others have by its name where
# no fewer networks than this were heard there by both. With less it can be the phone that they had
# on them, which is a network or two and goes along to any town.
HEARD_THERE = 3
# And no less than this share of what the one of the two that heard less did. Two outings of Dolores
# have half of that in common at a corner that they came to down two blocks, and hardly ever a
# twentieth at two corners that are 400 m from one another.
OF_WHAT_WAS_HEARD = 0.1

# Two scans of two recordings were made at once where there is no more than this between them.
AT_ONCE = timedelta(seconds=10)
# And side by side where the one that heard less has at least this much of it in the other.
HEARD_BY_BOTH = 0.5
# How many of those it takes to say that two recordings were.
LEAST_AT_ONCE = 5
# Two times down a block are two though the one seems to be over this long after the other began. A
# map has how far along each scan is to four digits, and when the walk was at an end of the block
# comes out of that some tenths of a second sooner or later.
OVER_BY_S = 1.0
# A scan that does not say which way the walk was going is of a time down a block where there is as
# long between the two as it takes to get from the one to the other, give or take this. Two
# notebooks have a corner some seconds apart.
APART_S = 30.0
# And this share of how long it takes, since nobody goes down every block at one pace.
OFF_PACE = 0.5
# But not where there and back explains it better by more than this share of what the block takes.
# With less than that it may be the two notebooks again.
BETTER_BY = 0.25
# It takes two scans no nearer to one another than this to say which way that was, and at what pace.
FURTHER_M = 5.0
# How long it takes to go a metre where nothing of the walk says, which is at 1.25 m/s, on foot.
A_METRE_S = 0.8

# Which block of its notebook a fingerprint is on is the last of what its walk is called.
LEG = re.compile(r"#(\d+)$")

# What a corner of others is called next to one of the same name in a notebook, where the two are
# two places (`in_the_words_of`).
ANOTHER = " (another)"

METRES_A_DEGREE = radians(EARTH_RADIUS_M)  # of latitude, and of longitude on the equator

_Where = tuple[float, float]
# One time down a block, as one notebook has it: which notebook that is, which pass, and the two
# names, folded and in order.
_Block = tuple[str, str, tuple[str, str]]


class End(NamedTuple):
    """What a block says of where one of its ends is."""

    # How far that is carried from its nearest scan, in how far apart the two scans are that it
    # goes by. The less, the surer.
    far: float
    where: _Where
    # And of a block with all of its scans in one spot, where that is, and how far from there the
    # end can be, in metres.
    within: float = 0.0


# What a notebook says of where a corner is: how far from there it can be, in metres, which is
# nothing where it says it, the place, and which notebook that is.
_Said = tuple[float, _Where, str]
# And which corner it was found to mean by that, of the ones noted. There is no place where it
# says nothing of that.
_Meant = tuple[float, _Where | None, int]
# When a notebook has its say: whether the walk was given, when it was begun, and its name.
_Turn = tuple[bool, float, str]


class AsOne(list["Fingerprint"]):
    """The fingerprints of a map with each corner and each walk in it under one name (`as_one`), and
    the corners that they go by.

    All of that is worked out of the whole of a map. So what is left of one when a walk goes out of
    it is not the rest of these, each of which may be called what that walk calls it, or be where
    that walk says that it is. It takes working it out again (`enodia.fingerprint.Rest.of`).
    """

    def __init__(self, prints: Iterable[Fingerprint], corners: Corners) -> None:
        super().__init__(prints)
        self.corners = corners


def corners_of(prints: Iterable[Fingerprint]) -> Corners | None:
    """The corners that some fingerprints go by, or None of a list that nobody made one."""
    return getattr(prints, "corners", None)


def as_one(prints: Sequence[Fingerprint], sources: Mapping[str, Source] | None = None) -> AsOne:
    """The fingerprints of a map with each corner and each walk in it under one name, and with
    those that their own notebook has no coordinates for where others have the corners.

    Every one that is not as its own notebook has it says what that is in `as_written`. The rest
    are the very ones that were given. `sources` are those of the map, for a corner to go by
    what its owner calls it and not by what somebody does whose walk they were given.
    """
    corners = Corners(prints, sources)
    placed = corners.located([corners.placed(one) for one in prints])
    return AsOne(one_walk_each(placed, corners), corners)


def one_again(prints: Sequence[Fingerprint]) -> Sequence[Fingerprint]:
    """Some fingerprints that somebody picked out of a map that was read, or put together out of
    several, made one again as they are now. A map as it was read is one already, and a list that
    nobody made one is left as it is."""
    if corners_of(prints) is None and any(one.written is not None for one in prints):
        return as_one(prints)
    return prints


# --- Which corner is which -----------------------------------------------------


@dataclass(frozen=True)
class _Noted:
    """A corner as the notebooks that have one name for it have it."""

    where: _Where | None
    about: _Where | None  # some place that is there, or no further than a block is long
    notebooks: set[str]


@dataclass(frozen=True)
class Corner:
    """A corner as the map has it: what it goes by there, and where it is."""

    name: str
    where: _Where | None


@dataclass(frozen=True)
class _Part:
    """A block of a notebook, or as much of it as goes from one corner of the map to the next."""

    start: str
    end: str
    first: float
    last: float


class Corners:
    """The corners of a map, each of them once, by where they are.

    Each notebook has some, by the names it calls them. Two of one name are one corner, unless
    they are `ANOTHER_PLACE_M` apart, and then they are of two towns. Two of other names are one
    where they are `SAME_CORNER_M` from one another or nearer, the nearest first, and not two
    that one same notebook has, unless in one spot (`SAME_SPOT_M`): whoever noted both knew them
    for two. All of it goes by what the map says and never by the order it says it in, so two
    maps put together have the same corners whichever was put into which.

    Whoever does not note every corner has a block of three where another has three, and those
    are three for the two of them (`_on_the_way`).

    It goes by the name that the oldest notebook that has it has for it, or by that of another
    where more of the blocks that end there are down a street by their names with that one
    (`_called`). Those of walks that somebody gave have a say only where there are no others. So
    a map goes on calling its corners what it did when another walk goes into it, of a friend or
    of one's own. Where two of one name are two corners, the oldest keeps it, and each of the
    others has where it is after it, as a notebook writes that (`TOLD_APART`).

    One that has no coordinates in any notebook, or made up ones (`MADE_UP`), is what it is
    called, and nothing else is known of it. Of two of a name that have, it is the one that the
    rest of the notebook that says nothing of that is around (`_by_name_alone`).
    """

    def __init__(
        self,
        prints: Iterable[Fingerprint],
        sources: Mapping[str, Source] | None = None,
        whole: bool = False,
    ) -> None:
        self._whole = whole  # with each block of a notebook left as long as it has it
        self.sources = sources or {}
        self._given = {name for name, one in self.sources.items() if one.given_by}
        blocks: dict[_Block, list[Place]] = {}
        # In which order the notebooks have a say: one's own, and then by when each was begun.
        self._turn: dict[str, _Turn] = {}
        for one in prints:
            said, notebook = one.as_written, notebook_of(one)
            blocks.setdefault((notebook, said.walk, said.place.key), []).append(said.place)
            when = inf if one.time is None else one.time.timestamp()
            turn = notebook in self._given, when, notebook
            self._turn[notebook] = min(turn, self._turn.get(notebook, turn))
        ends = {block: ends_of(places) for block, places in blocks.items()}
        self._around: dict[str, set[_Where]] = {}  # where each notebook has any of its corners
        for (notebook, *_), both in ends.items():
            self._around.setdefault(notebook, set()).update(end.where for end in both if end)
        # What each notebook has of each corner, by name: how it writes that, and what each of its
        # blocks that end there says of where it is.
        self._words: dict[tuple[str, str], str] = {}
        told: dict[str, dict[str, list[End]]] = {}
        for (notebook, walk, key), places in blocks.items():
            written = min(one.stretch for one in places)
            for name, spelled, end in zip(key, written, ends[notebook, walk, key], strict=True):
                words = self._words.setdefault((name, notebook), spelled)
                self._words[name, notebook] = min(words, spelled)
                there = told.setdefault(name, {}).setdefault(notebook, [])
                there += [end] if end else []
        self._noted: list[_Noted] = []  # each corner that some have by a name, name by name
        # Which of those a notebook means by a name. It is one, but for whoever has been to two
        # towns with a corner of that name in both.
        self._meant: dict[tuple[str, str], list[_Meant]] = {}
        named = {name: self._note(name, told[name]) for name in sorted(told)}
        self._by_name_alone(told, named)
        self._first = self._found_to_be_one()
        # From which corner to which each block goes, and every two that somebody has been from
        # the one to the other of. Not where one of them is of another town, and it is by its name
        # alone that it is that one: on the way there from here is any corner that happens to be.
        goes = {block: self._ends_in_the_map(block, ends[block]) for block in blocks}
        gone = {block for block, both in goes.items() if ends[block][0] or self._near_by(*both)}
        self._walked = {frozenset(goes[block]) for block in gone if len({*goes[block]}) == 2}
        self._corners = self._each_once()
        self._north = sorted(
            (one.where, at) for at, one in self._corners.items() if one.where is not None
        )
        self._ways: dict[tuple[int, int], tuple[tuple[float, int], ...]] = {}
        self._parts = {
            block: self._as_the_map_has(block, *both, block in gone) for block, both in goes.items()
        }

    def _rank(self, notebooks: Collection[str]) -> tuple[int, int]:
        """How much a thing has going for it that these notebooks say: how many of them are of
        one's own walks, and then how many there are."""
        return len(set(notebooks) - self._given), len(notebooks)

    def _note(self, name: str, told: Mapping[str, Sequence[End]]) -> range:
        """Every corner that some notebooks have by one name, by where each says that it is, and
        which of those noted they are."""
        known: list[_Said] = []
        for notebook, ends in told.items():
            sure: list[_Where] = []
            # The one that is to be believed the most, and any that is not where that one is. Not
            # one that is carried further than the scans it is carried from reach, which on a
            # road that bends can be anywhere.
            for far, where, within in sorted(ends):
                if within:
                    known.append((within, where, notebook))
                elif not sure or (
                    far <= 1.0
                    and all(distance_metres(*where, *other) > ANOTHER_PLACE_M for other in sure)
                ):
                    sure.append(where)
            known += [(0.0, where, notebook) for where in sure]
        first = len(self._noted)
        for at, some in enumerate(_by_place(known) or [[]], first):
            for within, where, notebook in some:
                self._meant.setdefault((name, notebook), []).append((within, where, at))
            here = _middle([where for within, where, _ in some if not within])
            about = some[0][1] if some else None
            self._noted.append(_Noted(here, about, {notebook for *_, notebook in some}))
        return range(first, len(self._noted))

    def _by_name_alone(
        self, told: Mapping[str, Mapping[str, Sequence[End]]], named: Mapping[str, Sequence[int]]
    ) -> None:
        """Which corner a notebook means by a name, where it says nothing of where that is.

        There is the name, and that the corners of a notebook are near one another. So where two
        have it, it is the one that has the most of the others of that notebook around: of those
        that it has the place of, or if it has that of none, of those that are the only ones of
        their name. With neither, the first of them is the one that the map has the most of, which
        is the likely one, and the rest are by where that is. Each name by itself went to the town
        with more walks by it, and one walk of somebody with no coordinates was in two towns.
        """
        rank = [self._rank(one.notebooks) for one in self._noted]
        best = {name: max(rank[at] for at in ones) for name, ones in named.items()}
        silent: dict[str, list[str]] = {}
        for name in sorted(named, key=lambda name: best[name], reverse=True):
            for notebook, ends in told[name].items():
                if not ends:
                    silent.setdefault(notebook, []).append(name)
        for notebook, names in sorted(silent.items()):
            alone = [self._noted[named[name][0]] for name in names if len(named[name]) == 1]
            around = self._around[notebook] or {one.about for one in alone if one.about}
            for name in names:
                at = max(named[name], key=lambda at: (self._among(at, around), rank[at]))
                self._meant[name, notebook] = [(inf, None, at)]
                self._noted[at].notebooks.add(notebook)
                about = self._noted[at].about
                if about and not around:
                    around = {about}

    def _among(self, at: int, around: Collection[_Where]) -> tuple[int, float]:
        """How many of some places one of the corners noted has around, and how near the nearest
        of them is, which is more the nearer it is."""
        about = self._noted[at].about
        if about is None or not around:
            return 0, 0.0
        away = [distance_metres(*about, *one) for one in around]
        return sum(metres <= AROUND_M for metres in away), -min(away)

    def _found_to_be_one(self) -> list[int]:
        """The first of the ones that each of the corners noted is one with."""
        first = list(range(len(self._noted)))
        notebooks = [set(one.notebooks) for one in self._noted]

        def the_first(at: int) -> int:
            while first[at] != at:
                at = first[at]
            return at

        north = sorted(
            (one.where, at) for at, one in enumerate(self._noted) if one.where is not None
        )
        near = []
        for at, (here, one) in enumerate(north):
            for beside in range(at + 1, len(north)):
                there, other = north[beside]
                if (there[0] - here[0]) * METRES_A_DEGREE > SAME_CORNER_M:
                    break  # and no more of them is as near, since they go north
                away = distance_metres(*here, *there)
                if away <= SAME_CORNER_M:
                    near.append((away, min(one, other), max(one, other)))
        for away, one, other in sorted(near):
            one, other = the_first(one), the_first(other)
            if one != other and (away <= SAME_SPOT_M or not notebooks[one] & notebooks[other]):
                first[other] = one
                notebooks[one] |= notebooks[other]
        return [the_first(at) for at in first]

    def _each_once(self) -> dict[int, Corner]:
        """Each corner of the map, by the first of the ones noted that are it."""
        said: dict[int, set[tuple[_Turn, str]]] = {}
        where: dict[int, list[tuple[bool, _Turn, _Where]]] = {}
        for (name, notebook), there in self._meant.items():
            turn = self._turn[notebook]
            for within, place, at in there:
                said.setdefault(self._first[at], set()).add((turn, self._words[name, notebook]))
                if place is not None:
                    where.setdefault(self._first[at], []).append((within > 0, turn, place))
        names = self._called(said)
        namesakes: dict[str, list[int]] = {}
        for _, at in sorted((min(those), at) for at, those in said.items()):
            namesakes.setdefault(folded(names[at]), []).append(at)
        corners: dict[int, Corner] = {}
        taken = set(namesakes)  # what the first of each goes by, for no other to be called so
        for those in namesakes.values():
            for nth, at in enumerate(those):
                name, places = names[at], sorted(where.get(at, ()))
                if nth:
                    # There are two of a name only where each has a place. By that of the first to
                    # have it, for it to be called the same after one more walk, which moves the
                    # middle of all of them.
                    name = _told_apart(name, places[0][2], taken)
                    taken.add(folded(name))
                corners[at] = Corner(name, _middle([one for vague, _, one in places if not vague]))
        return corners

    def _called(self, said: Mapping[int, Collection[tuple[_Turn, str]]]) -> dict[int, str]:
        """What each corner goes by, of what the notebooks that have it call it, each with whose
        turn it is before whose.

        By the first of them. But a corner is two streets, and a block is down the one that the
        names of its two ends have in common (`named`). With one end by a notebook that has
        "Rubio y Alfa" and the other by one that has "Avenida Rubio y Bravo" it is down none,
        though it is down one for either of the two. So a corner goes by another of its names
        where that puts more of the blocks that end there down a street. Each time that one does
        there are more of them that are, so there is an end to it.
        """
        beside: dict[int, set[int]] = {}
        for one, other in self._walked:
            beside.setdefault(one, set()).add(other)
            beside.setdefault(other, set()).add(one)
        # Of whoever was given a walk, only where there is nobody else.
        able = {
            at: [words for turn, words in sorted(those) if turn[0] == min(those)[0][0]]
            for at, those in said.items()
        }
        names = {at: words[0] for at, words in able.items()}

        def down_a_street(at: int, name: str) -> int:
            ways = (named(name, names[other]) for other in beside.get(at, ()))
            return sum(bool(street and start) for street, start, _ in ways)

        settled = False
        while not settled:
            settled = True
            for at in sorted(able):
                best = max(able[at], key=lambda name: down_a_street(at, name))
                if down_a_street(at, best) > down_a_street(at, names[at]):
                    names[at], settled = best, False
        return names

    def _ends_in_the_map(
        self, block: _Block, ends: tuple[End | None, End | None]
    ) -> tuple[int, int]:
        """Which corners of the map a block of a notebook goes from and to."""
        notebook, _, key = block

        def corner(name: str, end: End | None) -> int:
            def away(meant: _Meant) -> float:
                _, where, _ = meant
                return 0.0 if where is None or end is None else distance_metres(*where, *end.where)

            return self._first[min(self._meant[name, notebook], key=away)[2]]

        return corner(key[0], ends[0]), corner(key[1], ends[1])

    def _near_by(self, here: int, there: int) -> bool:
        """Whether two of the corners noted are around one another, as far as anybody says."""
        one, other = self._noted[here].about, self._noted[there].about
        return one is None or other is None or distance_metres(*one, *other) <= AROUND_M

    def _as_the_map_has(
        self, block: _Block, here: int, there: int, gone: bool
    ) -> tuple[_Part, ...]:
        """A block of a notebook in the words of the map, from its first end to its second, or
        nothing where those are its own."""
        *_, key = block
        passed = self._on_the_way(here, there) if gone and not self._whole else ()
        names = [self._corners[at].name for at in (here, *(at for _, at in passed), there)]
        if not passed and tuple(map(folded, names)) == key:
            return ()
        shares = [0.0, *(share for share, _ in passed), 1.0]
        return tuple(
            _Part(one, other, first, last)
            for (one, other), (first, last) in zip(pairwise(names), pairwise(shares), strict=True)
        )

    def _on_the_way(self, here: int, there: int) -> tuple[tuple[float, int], ...]:
        """The corners of the map that somebody passes going from one to another in a straight
        line, in order, each with how much of the way there it is.

        Only the ones that somebody has gone from, or to, along that same line, which is what
        makes a street of it. A corner that is only near the line is of another street, or of
        none of them where somebody noted the station they left from and the one they got off
        at, thirty kilometres on.
        """
        start, end = self._corners[here].where, self._corners[there].where
        if start is None or end is None:
            return ()
        if (here, there) in self._ways:
            return self._ways[here, there]
        near = self._beside(start, end)
        along = {here, there, *(at for _, at in near)}
        self._ways[here, there] = tuple(
            (share, at)
            for share, at in near
            if any(frozenset((at, other)) in self._walked for other in along)
        )
        return self._ways[here, there]

    def _beside(self, start: _Where, end: _Where) -> list[tuple[float, int]]:
        """The corners that are near the straight line from one place to another, in order, and
        not near either of the two, where one that is a little to a side can be of any street."""
        wide = METRES_A_DEGREE * cos(radians(start[0]))
        east, north = (end[1] - start[1]) * wide, (end[0] - start[0]) * METRES_A_DEGREE
        square = east * east + north * north
        long = square**0.5
        slack = ON_THE_LINE_M / METRES_A_DEGREE
        low = bisect_left(self._north, min(start[0], end[0]) - slack, key=lambda one: one[0][0])
        high = bisect_right(self._north, max(start[0], end[0]) + slack, key=lambda one: one[0][0])
        found = []
        for (lat, lon), at in self._north[low:high]:
            x, y = (lon - start[1]) * wide, (lat - start[0]) * METRES_A_DEGREE
            along, beside = x * east + y * north, abs(x * north - y * east)
            if (
                beside <= ON_THE_LINE_M * long
                and SAME_CORNER_M * long < along < square - SAME_CORNER_M * long
            ):
                found.append((along / square, at))
        return sorted(found)

    def placed(self, one: Fingerprint) -> Fingerprint:
        """A fingerprint where it is, by the corners of the map, or as it was written where that
        is by those."""
        said = one.as_written
        place = said.place
        parts = self._parts[notebook_of(said), said.walk, place.key]
        if not parts:
            return said
        at = _which_of(parts, place)
        part = parts[at]
        long = part.last - part.first
        start, end, fraction = canonical(part.start, part.end, (place.fraction - part.first) / long)
        length = None if place.length_m is None else place.length_m * long
        there = replace(place, name_from=start, name_to=end, fraction=fraction, length_m=length)
        # A pass is of one block, and what was one down a block of three is three.
        walk = said.walk if len(parts) == 1 or not said.walk else f"{said.walk}/{at + 1}"
        return replace(said, place=there, walk=walk, written=said)

    def put_back(self, place: Place, beside: Fingerprint) -> Fingerprint:
        """A place of the map as the notebook of a fingerprint that is on the same block of it has
        it, which is `placed` the other way round."""
        said = beside.as_written
        parts = self._parts[notebook_of(said), said.walk, said.place.key]
        first, share, along = 0.0, 1.0, place.fraction
        if parts:
            part = parts[_which_of(parts, said.place)]
            first, share = part.first, part.last - part.first
            if folded(part.start) > folded(part.end):
                along = 1.0 - along
        there = replace(
            said.place,
            fraction=first + along * share,
            lat=place.lat,
            lon=place.lon,
            length_m=None if place.length_m is None else place.length_m / share,
        )
        return replace(said, place=there)

    def share_of(self, one: Fingerprint) -> float:
        """How much of the block that its notebook has a fingerprint on the one of the map is, and
        less than nought where the map has that from its other end."""
        said = one.as_written
        parts = self._parts[notebook_of(said), said.walk, said.place.key]
        if not parts:
            return 1.0
        part = parts[_which_of(parts, said.place)]
        share = part.last - part.first
        return share if folded(part.start) <= folded(part.end) else -share

    def located(self, prints: Sequence[Fingerprint]) -> Sequence[Fingerprint]:
        """The fingerprints of a map, given where they are by its corners (`placed`), with those
        that their own notebook has no coordinates for on the ground where others have the two
        corners of their block.

        Such a one is at some share of the way from one corner to another, and where the map has
        both of them that is a place. Nobody was told it: an answer by what that walk had heard was
        on a block that the map knew both ends of, and there was nowhere to draw it.

        But it is by its name that a corner of that notebook is the one of the others
        (`_by_name_alone`), and most towns have an 18 de Julio y Artigas. So it takes that the walk
        was at both (`_been_at`). If it was not, where it is stays unsaid, since a place that is
        another town's is worse than none.

        It is straight from the one to the other, which is all that is known of a block that nobody
        with coordinates went down, and where somebody did it is no longer or shorter than theirs.
        """
        where = {folded(one.name): one.where for one in self._corners.values() if one.where}
        lost = {
            (notebook_of(one), corner)
            for one in prints
            if on_the_ground(one.place) is None and where.keys() >= set(one.place.key)
            for corner in one.place.key
        }
        if not lost:
            return prints
        been, lengths = self._been_at(lost, prints), _lengths_of(prints)
        found = []
        for one in prints:
            place, notebook = one.place, notebook_of(one)
            if on_the_ground(place) is None and been >= {(notebook, at) for at in place.key}:
                start, end = (where[corner] for corner in place.key)
                lat, lon = (a + place.fraction * (b - a) for a, b in zip(start, end, strict=True))
                long = place.length_m or lengths.get(place.key) or distance_metres(*start, *end)
                there = replace(place, lat=lat, lon=lon, length_m=long)
                one = replace(one, place=there, written=one.as_written)
            found.append(one)
        return found

    def _been_at(
        self, asked: Collection[tuple[str, str]], prints: Iterable[Fingerprint]
    ) -> set[tuple[str, str]]:
        """Which of some corners of the map a notebook was at, each asked by the two: those that
        another of its blocks says where they are, and those where it heard what the ones who do
        say heard there (`HEARD_THERE`, `OF_WHAT_WAS_HEARD`).

        Of the ones asked about and no others. A block with one scan says how far from there its
        corners can be, and where nobody says more than that of one the map has no place for it."""
        says = {
            (notebook, folded(self._corners[self._first[at]].name))
            for (_, notebook), there in self._meant.items()
            for _, where, at in there
            if where is not None
        }
        been = says & set(asked)
        # What was heard at each, by each notebook that does not say where it was, and by all of
        # those that do together.
        heard: dict[tuple[str | None, str], set[str]] = {}
        blocks: dict[tuple[str | None, tuple[str, str]], list[Fingerprint]] = {}
        for one in prints:
            who = notebook_of(one) if on_the_ground(one.place) is None else None
            blocks.setdefault((who, one.place.key), []).append(one)
        for (who, key), some in blocks.items():
            for corner, end in zip(key, (0.0, 1.0), strict=True):
                # On the half of the block that is to that side, or as near to it as a slow card
                # has any.
                away = [abs(one.place.fraction - end) for one in some]
                near = max(0.5, min(away))
                beside = (one.keys for one, far in zip(some, away, strict=True) if far <= near)
                heard.setdefault((who, corner), set()).update(*beside)
        for notebook, corner in asked:
            ours, theirs = (heard.get((who, corner), set()) for who in (notebook, None))
            both = len(ours & theirs)
            if both >= max(HEARD_THERE, OF_WHAT_WAS_HEARD * min(len(ours), len(theirs))):
                been.add((notebook, corner))
        return been

    def noted(self) -> dict[Corner, dict[str, str]]:
        """What each notebook that has a corner calls it, for each of those of the map."""
        found: dict[Corner, dict[str, str]] = {}
        for (name, notebook), there in self._meant.items():
            for *_, at in there:
                corner = self._corners[self._first[at]]
                found.setdefault(corner, {})[notebook] = self._words[name, notebook]
        return found


def _which_of(parts: Sequence[_Part], place: Place) -> int:
    """Which of the parts of a block a place on it is on."""
    return sum(place.fraction > part.first for part in parts[1:])


def _by_place(said: Iterable[_Said]) -> list[list[_Said]]:
    """What some notebooks say of where they have a corner of one name, for each that there is.

    The ones that say where it is go first, and are of one where they are no further apart than
    `ANOTHER_PLACE_M`. One that says no more than how far from some place it can be means the
    nearest of those that are no further, and where there is none it is another. By the name
    alone, a block with one scan on it went to the town next door that has a corner called so.
    """
    places: list[list[_Said]] = []
    for one in sorted(said):
        within, where, _ = one
        near = [
            (away, nth)
            for nth, (first, *_) in enumerate(places)
            if (away := distance_metres(*first[1], *where)) <= ANOTHER_PLACE_M + within + first[0]
        ]
        if near:
            places[min(near)[1]].append(one)
        else:
            places.append([one])
    return places


def _told_apart(name: str, where: _Where, taken: Collection[str]) -> str:
    """The name of a corner that another one has, with where this one is after it: to a kilometre,
    which tells two towns apart, or as near as it takes for no other to be called so."""
    said = name
    for digits in range(2, 7):
        said = f"{name} @ {where[0]:.{digits}f}, {where[1]:.{digits}f}"
        if folded(said) not in taken:
            break
    return said


def leg_of(one: Fingerprint) -> int | None:
    """Which block of its notebook a fingerprint is on, counted from nought."""
    leg = LEG.search(one.as_written.walk)
    return None if leg is None else int(leg[1])


def notebook_of(one: Fingerprint) -> str:
    """What says which notebook a fingerprint was placed by, the same for all that were."""
    return one.source or one.as_written.outing


def on_the_ground(place: Place | Waypoint) -> _Where | None:
    """The coordinates of a place, where it has any and they are not made up ones."""
    where = place.coordinates
    return None if where is None or max(map(abs, where)) <= MADE_UP else where


def _middle(places: Sequence[_Where]) -> _Where | None:
    """Halfway between some places, or None where there are none."""
    if not places:
        return None
    return fmean(sorted(lat for lat, _ in places)), fmean(sorted(lon for _, lon in places))


def ends_of(places: Iterable[Place]) -> tuple[End | None, End | None]:
    """Where the two corners of a block of a notebook are, by where the scans on it are.

    A map has where each scan was and not where each corner is. A scan is on the line from the
    one to the other, at the share of the way that it says, so two of them say where both ends
    are. The nearest to an end does, carried the rest of the way as it goes from there to the
    next one that is as far from it as that is, since a block that was drawn as it bends goes on
    as it goes there and not as it does on the whole.

    One scan alone, or all of them in one spot, says of an end that it is no further from there
    than that much of the length of the block.
    """
    places = list(places)
    known = sorted((one.fraction, where) for one in places if (where := on_the_ground(one)))
    if not known:
        return None, None
    if is_stop(*places[0].stretch):  # all of it at the corner, whatever share of it each says
        return End(0.0, known[0][1]), End(0.0, known[0][1])
    long = max(BLOCK_M if one.length_m is None else one.length_m for one in places)

    def carried(along: Sequence[tuple[float, _Where]], to: float) -> End:
        (share, where), last = along[0], along[-1]
        short = abs(to - share)
        if not short:
            return End(0.0, where)
        beyond, there = next((one for one in along if abs(one[0] - share) >= short), last)
        if beyond == share:
            return End(inf, where, short * long)
        far = (to - share) / (beyond - share)
        carried_to = where[0] + far * (there[0] - where[0]), where[1] + far * (there[1] - where[1])
        return End(abs(far), carried_to)

    return carried(known, 0.0), carried(known[::-1], 1.0)


def in_the_words_of(own: Sequence[Fingerprint], others: Sequence[Fingerprint]) -> list[Fingerprint]:
    """Some fingerprints of a map with each corner called what the notebook that `own` were placed
    by calls it, for a walk to be set against them block by block as its notebook has it.

    A block that it has in one piece and they have in two is not one that they went down.
    """
    corners = Corners([*own, *others], whole=True)
    notebook = notebook_of(own[0]) if own else ""
    names = {
        folded(corner.name): words[notebook]
        for corner, words in corners.noted().items()
        if notebook in words
    }
    its_own = set(map(folded, names.values()))

    def called(name: str) -> str:
        said = names.get(folded(name))
        if said is None:  # and one of a name of its own that is somewhere else is not that one
            said = f"{name}{ANOTHER}" if folded(name) in its_own else name
        return said

    found = []
    for one in one_walk_each([corners.placed(each) for each in others], corners):
        place = one.place
        first, second = map(called, place.stretch)
        start, end, fraction = canonical(first, second, place.fraction)
        if (start, end) != place.stretch:
            there = replace(place, name_from=start, name_to=end, fraction=fraction)
            one = replace(one, place=there, written=one.as_written)
        found.append(one)
    return found


# --- Which walk is which -------------------------------------------------------


class _Names:
    """Names, some of which are of one thing, which goes by the first of them in order."""

    def __init__(self) -> None:
        self._other: dict[str, str] = {}

    def of(self, name: str) -> str:
        while name in self._other:
            name = self._other[name]
        return name

    def join(self, one: str, other: str) -> None:
        first, second = sorted((self.of(one), self.of(other)))
        if first != second:
            self._other[second] = first


def one_walk_each(prints: Sequence[Fingerprint], corners: Corners) -> list[Fingerprint]:
    """The fingerprints of a map with each walk in it once, by whatever names it has, given where
    they are by the corners of that map.

    A walk goes by two where each half of it had a notebook of its own, or where two maps were
    put together and the better of its two notebooks began at a later corner (`enodia.merge`).
    Those are of one log, and say so. And it goes by two where two laptops went along, which are
    two logs. Those are of one walk where, of the time that both were recording, they were
    side by side for the most of it (`side_by_side`), by what the two heard and not by what the
    notebooks say, since each may have its own. It is one outing all the same, and to count it
    for two is to have more days on a street than anybody went down it.

    Two people who set out together and part are two walks. What they went down together is one
    pass, all the same, and each of the others is one for each.
    """
    prints = _each_pass_once(prints, corners)
    recordings: dict[str, list[Fingerprint]] = {}
    outings, walks = _Names(), _Names()
    for one in prints:
        name = one.as_written.outing
        if name:
            recording = recordings.setdefault(walk_of(name), [])
            if recording:
                outings.join(recording[0].as_written.outing, name)
            recording.append(one)
    for one, other in _during_each_other(recordings.values()):
        both = side_by_side(one, other)
        if both.all_along:
            outings.join(one[0][1].as_written.outing, other[0][1].as_written.outing)
        for walk, beside in both.passes:
            walks.join(walk, beside)
    found = []
    for one in prints:
        outing, walk = outings.of(one.as_written.outing), walks.of(one.walk)
        if (outing, walk) != (one.outing, one.walk):
            one = replace(one, outing=outing, walk=walk, written=one.as_written)
        found.append(one)
    return found


# The scans of one recording that say when they were taken, in order.
_Timed = Sequence[tuple[datetime, "Fingerprint"]]


class _Down(NamedTuple):
    """One time down a block as one notebook has it, by the scans that a map has there by it."""

    notebook: str
    first: float  # when the first of those scans was taken, by the clock
    last: float  # and the last
    here: float  # how far down the block the first was, from the end that a map has first
    there: float  # and the last
    way: int  # 1 from that end to the other, -1 back, 0 where nothing says
    takes: float  # how many seconds it takes to go down all of it, or nought where nothing says
    usual: float  # and how many at the pace of the walk, which is none for a stop

    def apart(self, other: _Down) -> float:
        """How long there is between the scans of the one and those of the other."""
        return max(self.first - other.last, other.first - self.last)

    def on_it(self, takes: float) -> tuple[float, float]:
        """From when to when somebody was on the block that takes so long to go down it, and was
        where these scans are when they were made."""
        here, there = (self.here, self.there) if self.way > 0 else (1 - self.here, 1 - self.there)
        return self.first - here * takes, self.last + (1 - there) * takes

    def is_another(self, other: _Down) -> bool:
        """Whether two of these can be no one time down the block.

        A notebook that has both counted two, and so are one each way. So are two the same way,
        where the one was over before the other began. One that does not say the way is of the time
        that the other has if it was made during that. If it was not there are two things that it
        can be, and each says how long there is between the two: one time down the block, from
        where the one was last to where the other was first, or there and back, by way of the
        corner. It is one time where that is near enough and there and back is not much nearer.

        It went with the nearest that had no other scan of the walk in between, and in a map of
        one street that can be a turn round the block before.
        """
        if self.notebook == other.notebook or self.way * other.way < 0:
            return True
        takes = self.takes or other.takes or self.usual
        if self.way and other.way:
            ours, theirs = self.on_it(self.takes or takes), other.on_it(other.takes or takes)
            return _at_once(ours, theirs) <= OVER_BY_S
        if _at_once(self.on_it(self.takes), other.on_it(other.takes)) >= 0:
            return False
        before, after = sorted((self, other), key=lambda one: one.first)
        # How much of the block the walk went down between the two, if that was one time down it,
        # and if it went on to the corner and came back.
        on = max(way * (after.here - before.there) for way in _either(before.way or after.way))
        back = [
            2 - before.there - after.here if way > 0 else before.there + after.here
            for way in _either(before.way or -after.way)
        ]
        # And how many seconds off each of those is.
        between = self.apart(other)
        once = abs(between - on * takes)
        twice = min(abs(between - share * takes) for share in back)
        return once > min(APART_S + OFF_PACE * max(on, 0.0) * takes, twice + BETTER_BY * takes)


def _either(way: int) -> tuple[int, ...]:
    """That way down a block, or both where nothing says which it was."""
    return (way,) if way else (1, -1)


def _at_once(one: tuple[float, float], other: tuple[float, float]) -> float:
    """How long two stretches of time have in common, and less than nought of two that have a
    while in between."""
    return min(one[1], other[1]) - max(one[0], other[0])


def _each_pass_once(prints: Sequence[Fingerprint], corners: Corners) -> Sequence[Fingerprint]:
    """The fingerprints of a map with each time that a walk went down a block by a name of its own.

    A pass goes by its number in the notebook, and two notebooks of one walk do not count alike.
    One begins later, or has a corner more. So where a map was put together of the two
    (`enodia.merge`), what was one time down a block went by two numbers and counted for two, and
    two blocks went by one. A look at the corner between those two was then of both (`Look`), and
    the answer was on the one that it was not on.

    The passes of such a walk go by the order that they were made in. Two notebooks have one where
    they have it on the same block and going the same way, and each has somebody there when the
    other does (`_Down.is_another`). The nearest go together first, and never two of which
    something says that they are another time each.
    """
    recordings: dict[str, dict[_Block, list[Fingerprint]]] = {}
    for one in prints:
        name = one.as_written.outing
        if name and one.walk:
            blocks = recordings.setdefault(walk_of(name), {})
            blocks.setdefault((notebook_of(one), one.walk, one.place.key), []).append(one)
    names: dict[_Block, str] = {}
    lengths: dict[tuple[str, str], float] = {}
    for blocks in recordings.values():
        notebooks, walks = ({block[at] for block in blocks} for at in (0, 1))
        if len(notebooks) == 1 and len(walks) == len(blocks):
            continue
        lengths = lengths or _lengths_of(prints)
        outing = min(one.as_written.outing for some in blocks.values() for one in some)
        for number, some in enumerate(_passes_of(_times_down(blocks, corners, lengths), blocks)):
            names.update(dict.fromkeys(some, f"{outing}#{number}"))
    found = []
    for one in prints if names else ():
        walk = names.get((notebook_of(one), one.walk, one.place.key), one.walk)
        found.append(one if walk == one.walk else replace(one, walk=walk, written=one.as_written))
    return found or prints


def _lengths_of(prints: Iterable[Fingerprint]) -> dict[tuple[str, str], float]:
    """How long each block of a map is, in metres, of those that some notebook says it of."""
    on_it: dict[tuple[str, str], list[Fingerprint]] = {}
    for one in prints:
        on_it.setdefault(one.place.key, []).append(one)
    return {block: long for block, some in on_it.items() if (long := length_of(some))}


def length_of(on_it: Iterable[Fingerprint]) -> float | None:
    """How long a block of a map is, in metres, by the fingerprints on it, or None where no
    notebook of theirs says: the median of what they say, and each of them says it once.

    That is how far a notebook has one corner from the other, and every scan that was placed by it
    has it. It was the median of the scans, so of two notebooks that do not have a block alike it
    was as long as the one said whose card scans the most. With a scan more of somebody else's walk
    on it, one time that another walk went down the block was two.
    """
    said: dict[str, set[float]] = {}
    for one in on_it:
        if one.place.length_m:
            said.setdefault(notebook_of(one), set()).add(one.place.length_m)
    return median(map(median, said.values())) if said else None


def who_say_where(on_it: Sequence[Fingerprint]) -> Sequence[Fingerprint]:
    """The fingerprints of a block that say where the street goes: those whose own notebook has
    coordinates for them, or all of them where those are at one spot of it and no more.

    The others are straight from the one corner to the other (`Corners.located`), and a street
    that bends was straighter with each walk of somebody who had said nothing of that.
    """
    own = [one for one in on_it if on_the_ground(one.as_written.place) is not None]
    return own if len({one.place.fraction for one in own}) > 1 else on_it


def by_the_corners_of_others(prints: Iterable[Fingerprint]) -> tuple[int, int]:
    """Of the blocks of a map that some of its fingerprints are on, and that none of those has
    coordinates for in its own notebook: how many there are, and how many of them are where the
    map has their corners by what others say (`Corners.located`). A stop is no block."""
    blocks: dict[tuple[str, str], list[Fingerprint]] = {}
    for one in prints:
        if not is_stop(*one.place.key):
            blocks.setdefault(one.place.key, []).append(one)
    unsaid = [
        some
        for some in blocks.values()
        if all(on_the_ground(one.as_written.place) is None for one in some)
    ]
    found = [some for some in unsaid if any(on_the_ground(one.place) is not None for one in some)]
    return len(unsaid), len(found)


def _passes_of(down: Mapping[_Block, _Down], blocks: Iterable[_Block]) -> list[set[_Block]]:
    """The times that one walk went down a block, in the order that they were made, each as what
    the notebooks that have it have of it."""
    there: dict[tuple[str, str], list[_Block]] = {}
    for block in sorted(down):
        there.setdefault(block[2], []).append(block)
    near = sorted(
        (down[one].apart(down[other]), one, other)
        for some in there.values()
        for one, other in combinations(some, 2)
        if not down[one].is_another(down[other])
    )
    passes = {block: {block} for block in blocks}
    for _, one, other in near:
        ours, theirs = passes[one], passes[other]
        if not any(down[each].is_another(down[that]) for each in ours for that in theirs):
            ours |= theirs
            passes.update(dict.fromkeys(theirs, ours))
    began = {block: down[block].first if block in down else inf for block in passes}
    each_once = {min(some): some for some in passes.values()}.values()
    return sorted(each_once, key=lambda some: min((began[block], block) for block in some))


def _times_down(
    blocks: Mapping[_Block, Iterable[Fingerprint]],
    corners: Corners,
    lengths: Mapping[tuple[str, str], float],
) -> dict[_Block, _Down]:
    """Each time that a walk went down a block of the map as each of its notebooks has it, where
    the scans on it say when they were."""
    scans = {block: timed for block, some in blocks.items() if (timed := _in_order(some))}
    each: dict[_Block, list[Fingerprint]] = {}
    for (notebook, *_), timed in scans.items():
        for _, one in timed:
            said = one.as_written
            each.setdefault((notebook, said.walk, said.place.key), []).append(one)
    legs = {}
    for leg, some in each.items():
        timed = _in_order(some)
        (began, one), (ended, other) = timed[0], timed[-1]
        # A notebook with no coordinates does not say how long a block is, and another may.
        known = lengths.get(one.place.key, BLOCK_M) / abs(corners.share_of(one))
        metres = one.as_written.place.length_m or known
        legs[leg] = _Leg(leg_of(one), metres, began, ended, one.as_written, other.as_written)
    rows = _in_a_row(legs)
    ways = _ways_gone(legs, rows)
    pace = _pace_of(legs, rows, ways)
    down = {}
    for block, timed in scans.items():
        (first, one), (last, other) = timed[0], timed[-1]
        said, share = one.as_written, corners.share_of(one)
        leg = block[0], said.walk, said.place.key
        down[block] = _Down(
            notebook=block[0],
            first=first.timestamp(),
            last=last.timestamp(),
            here=one.place.fraction,
            there=other.place.fraction,
            way=ways[leg] if share > 0 else -ways[leg],
            takes=abs(legs[leg].takes * share),
            usual=0.0 if is_stop(*block[2]) else pace * lengths.get(block[2], BLOCK_M),
        )
    return down


class _Leg(NamedTuple):
    """A block as a notebook has it, by the scans that a map has there by it."""

    number: int | None  # which of that notebook it is
    metres: float  # how long it is
    began: datetime  # when the first of those scans was taken
    ended: datetime  # and the last
    first: Fingerprint  # as the notebook has them
    last: Fingerprint

    @property
    def takes(self) -> float:
        """How long it takes from its first name to the other, and less than nought where it was
        gone down from the other, or nought where the scans on it do not say.

        A notebook has somebody go down a block at one pace, or near it, so the first scan there
        and the last say so. Not where the one is hardly further down than the other, since a GPS
        has whoever waits at a corner going some metres to and fro.
        """
        further = self.last.place.fraction - self.first.place.fraction
        if abs(further) * self.metres < FURTHER_M:
            return 0.0
        return (self.ended - self.began).total_seconds() / further


def _in_a_row(legs: Mapping[_Block, _Leg]) -> list[dict[int, _Block]]:
    """The blocks of each notebook by their number in it, in that order."""
    several: dict[tuple[str, int], list[_Block]] = {}
    for leg, one in legs.items():
        if one.number is not None:
            several.setdefault((leg[0], one.number), []).append(leg)
    rows: dict[str, dict[int, _Block]] = {}
    for (notebook, number), (leg, *others) in sorted(several.items()):
        # Of a map that does not say which notebook it was by two can have a block of one number.
        if not others:
            rows.setdefault(notebook, {})[number] = leg
    return list(rows.values())


def _ways_gone(legs: Mapping[_Block, _Leg], rows: Iterable[dict[int, _Block]]) -> dict[_Block, int]:
    """Which way each block of some notebooks was gone down: 1 from its first name to the other,
    -1 back, 0 where nothing says.

    A notebook is its corners one after another, and a block goes from one to the next. So two
    blocks in a row went by way of the corner that they have in common, and where it is known
    which way one of them was so it is of the ones beside it. A single scan says nothing of that by
    itself, and one of the way back went with the way there.
    """
    ways = {leg: (one.takes > 0) - (one.takes < 0) for leg, one in legs.items()}
    for own in rows:
        at: dict[int, str] = {}  # the corner that each goes from, and the one before it goes to
        for number, leg in own.items():
            if ways[leg]:
                at[number], at[number + 1] = leg[2][:: ways[leg]]
        for number, (*_, names) in own.items():
            common = {*names} & {*own[number + 1][2]} if number + 1 in own else set()
            if len(common) == 1:
                (at[number + 1],) = common
        for number in own:
            if number in at:
                at.setdefault(number + 1, _the_other(own[number][2], at[number]))
        for number in reversed(own):
            if number + 1 in at:
                at.setdefault(number, _the_other(own[number][2], at[number + 1]))
        for number, leg in own.items():
            if number in at and not is_stop(*leg[2]):  # which goes no way
                ways[leg] = 1 if at[number] == leg[2][0] else -1
    return ways


def _pace_of(
    legs: Mapping[_Block, _Leg],
    rows: Iterable[dict[int, _Block]],
    ways: Mapping[_Block, int],
) -> float:
    """How many seconds it takes a walk to go a metre, at the median of what its notebooks say of
    each block, and from the last scan on one to the first on the next.

    By the metre, for a block can be as long as three. It was how long a block takes, whatever it
    measures, and where each of two notebooks had one scan of a long one it was gone down twice.
    """
    paces = [abs(one.takes) / one.metres for one in legs.values() if one.takes]
    for own in rows:
        for number, leg in own.items():
            after = own.get(number + 1)
            if after is None or not ways[leg] or not ways[after]:
                continue
            one, other = legs[leg], legs[after]
            left, gone = one.last.place.fraction, other.first.place.fraction
            metres = (1 - left if ways[leg] > 0 else left) * one.metres
            metres += (gone if ways[after] > 0 else 1 - gone) * other.metres
            seconds = (other.began - one.ended).total_seconds()
            if metres >= FURTHER_M and seconds > 0:
                paces.append(seconds / metres)
    return median(paces or [A_METRE_S])


def _the_other(names: tuple[str, str], corner: str) -> str:
    """The corner of a block that is not that one of it."""
    return names[1] if corner == names[0] else names[0]


def made_beside(
    prints: Iterable[Fingerprint], log: Iterable[Fingerprint]
) -> tuple[frozenset[str], frozenset[str]]:
    """What of a map was recorded beside a log that has no place in it: which outings are of its
    very walk, and which passes were made with whoever made it. With "" among either, for what
    of the map says no name of its own.

    `log` is its scans as fingerprints of nowhere. Two laptops went along and one of the two logs
    is in the map: a scan of the other finds what the first heard that very second, a metre away.
    """
    scans = _in_order(log)
    outings, walks = set(), set()
    recordings: dict[str, list[Fingerprint]] = {}
    for one in prints:
        recordings.setdefault(walk_of(one.as_written.outing), []).append(one)
    for some in recordings.values():
        timed = _in_order(some)
        if not timed or not scans:
            continue
        sides = _set_beside(timed, scans)
        if sides.all_along:
            outings.add(some[0].outing)
        long = Counter(one.walk for one in some)
        during = Counter(one.walk for _, one in sides.ours)
        walks |= {
            walk
            for (walk, _), many in sides.beside.items()
            if many >= LEAST_AT_ONCE
            and 2 * many >= sides.met[walk, ""]
            and 2 * during[walk] >= long[walk]
        }
    return frozenset(outings), frozenset(walks)


def _in_order(some: Iterable[Fingerprint]) -> _Timed:
    """The ones of some fingerprints that say when they were, by the clock. Those of one second go
    by their cycle, and one scan that two notebooks have by what each says of it. Left as the map
    has them, its passes went by other names when its lines were in another order."""
    timed = ((one.time, one) for one in some if one.time is not None)

    def by_the_clock(each: tuple[datetime, Fingerprint]) -> tuple[datetime, int, str, float]:
        when, one = each
        return when, one.cycle or 0, one.walk, one.place.fraction

    return sorted(timed, key=by_the_clock)


def _during_each_other(
    recordings: Iterable[Iterable[Fingerprint]],
) -> Iterable[tuple[_Timed, _Timed]]:
    """Every two recordings of a map that were going on at one time."""
    going = []
    for some in recordings:
        timed = _in_order(some)
        if timed:
            going.append((timed[0][0], timed[-1][0], timed[0][1].outing, timed))
    going.sort(key=lambda one: one[:3])
    for at, (_, ended, _, one) in enumerate(going):
        for began, _, _, other in going[at + 1 :]:
            if began > ended:
                break  # nor had any of the ones after it, which began later
            yield one, other


@dataclass(frozen=True)
class _Sides:
    """Two recordings set against one another: how many scans of each pass of the one were taken
    at once with one of each pass of the other, and how many of those heard the same."""

    met: Counter[tuple[str, str]]
    beside: Counter[tuple[str, str]]
    all_along: bool  # whether they are of one walk
    ours: _Timed  # of the first, the scans that were taken while both were going on


def _set_beside(one: _Timed, other: _Timed) -> _Sides:
    """Whether two recordings were made by the same people, down the same streets at once.

    Of the one with the fewest scans while both were going on, each is set against the one of
    the other that is nearest to it in time. Of two that went side by side the one that heard
    less has most of it in the other, whatever cards they had (`heard_by_both`). In the scans
    of Dolores that is 0.8 of it at the median at a second of one another, and no less where
    one of the two is made to hear a third of what it did, or one band and not the other. At
    25 to 50 metres it is some 0.4, at more than 50 it is 0.2 at the most, and past a hundred
    there is none.

    Of one walk are two where that is so of most of the time that both were going on, and that
    was the most of the time of one of them: one laptop is turned on after the other, or runs
    out of battery before it. Whoever somebody meets on the way is not on their walk, and what
    they went down together is what was.
    """
    began, ended = max(one[0][0], other[0][0]), min(one[-1][0], other[-1][0])
    ours, theirs = ([each for each in some if began <= each[0] <= ended] for some in (one, other))
    turned = len(theirs) < len(ours)
    few, many = (theirs, ours) if turned else (ours, theirs)
    times = [when for when, _ in many]
    met: Counter[tuple[str, str]] = Counter()
    beside: Counter[tuple[str, str]] = Counter()
    for when, each in few:
        at = bisect_left(times, when)
        away, near = min(
            (abs(times[nth] - when), nth) for nth in (at - 1, at) if 0 <= nth < len(times)
        )
        that = many[near][1]
        share = heard_by_both(each, that)
        if share is None or away > AT_ONCE:
            continue
        passes = (that.walk, each.walk) if turned else (each.walk, that.walk)
        met[passes] += 1
        if share >= HEARD_BY_BOTH:
            beside[passes] += 1
    most = max(len(ours) / len(one), len(theirs) / len(other))
    both = met.total()
    all_along = both >= LEAST_AT_ONCE and 2 * beside.total() >= both and most >= 0.5
    return _Sides(met, beside, all_along, ours)


@dataclass(frozen=True)
class SideBySide:
    """What two recordings have to do with one another: whether they are of one walk, and which
    of the passes of each are one."""

    all_along: bool = False
    passes: tuple[tuple[str, str], ...] = ()


def side_by_side(one: _Timed, other: _Timed) -> SideBySide:
    """Whether two recordings are of one walk (`_set_beside`), and which passes of the two are
    one: those that have more of one another than of any other, and at least half of what the
    shorter of them is.

    Two people noted the same corner some seconds apart, so the last scans of a block for one
    are the first of the next for the other, and are no more than that. Of two that were not on
    one walk it takes as many scans as it does of any two to say so (`LEAST_AT_ONCE`).
    """
    sides = _set_beside(one, other)
    long = Counter(each.walk for _, each in one)
    wide = Counter(each.walk for _, each in other)
    first: dict[str, tuple[int, str]] = {}
    second: dict[str, tuple[int, str]] = {}
    for (ours, theirs), many in sides.beside.items():
        if ours and theirs:
            first[ours] = max(first.get(ours, (0, "")), (many, theirs))
            second[theirs] = max(second.get(theirs, (0, "")), (many, ours))
    passes = tuple(
        (ours, theirs)
        for ours, (many, theirs) in sorted(first.items())
        if second[theirs] == (many, ours)
        and 2 * many >= min(long[ours], wide[theirs])
        and (sides.all_along or many >= LEAST_AT_ONCE)
    )
    return SideBySide(sides.all_along, passes)


def heard_by_both(one: Fingerprint, other: Fingerprint) -> float | None:
    """How much of what the one of two scans that heard less had in view the other had too.

    Of what each could have heard: a network on a channel that the other one never listened on
    is no more there than it is not (`Fingerprint.listened_on`). None where one of the two heard
    nothing at all that the other could have.
    """
    mine = one.keys if other.listened_on is None else one.keys_on(other.listened_on)
    theirs = other.keys if one.listened_on is None else other.keys_on(one.listened_on)
    both = one.keys & other.keys
    fewer = min(len(mine | both), len(theirs | both))
    return len(both) / fewer if fewer else None
