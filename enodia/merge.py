"""Putting maps together, so that each scan of each walk in them is once in the map they make.

A map is lines, and `cat` puts two of them together. That is right for as long as no walk is in
both. One that is goes in twice, and as a rule in two ways, since it is in both because somebody
put a corner of its notebook right in the meantime. On the second outing of Dolores, with one
corner forty seconds late in one of the two, the answers in doubt on those streets went from 31
to 68 of 122.

So what is put together here is walks, and not lines. A walk is known by the name it gave itself
(`walk_of`), and a scan of it by when it was and by which of the scans of that second it is
(`one_scan`), whatever map they are in. Where two maps have a scan of a walk in two ways, it goes
in as one of them has it (`precedence`), and the two never both have a say.

Nothing is kept of which map went into which. The map says what its walks are and where each of
them came from, and two maps with the same walks are the same file, to the last byte, whoever
made them and in whatever order. For that every choice made here goes by what the maps say, and
never by which was given first. Where nothing says which of two placings of a walk is right it is
still the same one for everybody, and the report says that nothing did.

The report is of that map as well. It goes through what was put in one by one, and what it says of
each is how that stands with all of them in (`walks_merged`), whichever of them had the last word.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import datetime
from itertools import islice
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

from enodia.blame import called_short, filled, with_no_coordinates
from enodia.compare import listed
from enodia.fingerprint import (
    Fingerprint,
    Place,
    Row,
    as_bytes,
    map_locked,
    map_rows,
    namings,
    never_alike,
    put_in_place,
    said_by,
    told_apart,
    walk_of,
)
from enodia.netlog import counted, shown
from enodia.placings import (
    MapError,
    Moment,
    Otherwise,
    Placed,
    Scan,
    a_map,
    by_walk,
    each_scan,
    how_many,
    in_any,
    in_lines,
    once_each,
    placed_otherwise,
    prints_of,
    sources_of,
    when_of,
)
from enodia.reconcile import corner_streets, distance_metres, folded, is_stop, plain_name
from enodia.same import Corner, Corners, as_one, by_the_corners_of_others, notebook_of
from enodia.sources import (
    Source,
    file_called,
    in_place_of,
    precedence,
    replaced_to_json,
    times_over,
    without_place,
)

# Fewer access points than this, on the streets that two maps both have, are too few for it to
# mean anything that none is in both. On every block that two of the outings of Dolores have both
# been down there were 22 or more in the two.
ENOUGH_HEARD = 10


# --- In the place of what a map has --------------------------------------------


def _instead(ours: Iterable[Placed], theirs: Iterable[Placed]) -> list[Placed]:
    """Their walks, each saying that it is put in the place of ours (`in_place_of`), where both
    maps have it and not placed the one way."""
    here, put = by_walk(ours), []
    for walk, ways in by_walk(theirs).items():
        have = here.get(walk, []) if walk else []
        if _alike(have, ways) and _alike(ways, have):
            put += ways
            continue
        # From the least to the most, for the one that had a scan to go on having it.
        ways.sort(key=lambda one: one.order)
        for at, one in enumerate(ways):
            held = [*have, *ways[:at], *ways[at + 1 :]]
            mine, *others = told_apart(prints_of([each]) for each in (one, *held))
            has = [(each.source, some.keys()) for each, some in zip(held, others, strict=True)]
            source, _ = in_place_of(
                one.source, mine.keys(), has[: len(have)], beside=has[len(have) :]
            )
            if source.replaced is not None:
                says = {**one.says, "replaced": replaced_to_json(source.replaced)}
                ways[at] = Placed(walk, source, says, one.scans)
        put += ways
    return put


def _alike(have: Sequence[Placed], ways: Sequence[Placed]) -> bool:
    """Whether what a map says of the scans of a walk that another has is what that one says, or
    nothing. By where each is as well as by its source, which stays as it was in a map where
    somebody put the names of the streets right in the file itself.

    That a scan has no place is something said of it too. With `--replace` the half of a walk
    that a map had none for did not go into it, for having no scan in common with the rest."""
    for when, scan in each_scan(ways):
        mine = in_any(have, when, scan)
        if mine is None:
            if any(one.has_a_say(when, scan) for one in have):
                return False
        elif _where(mine[1]) != _where(scan):
            return False
    return True


def _where(scan: Scan) -> tuple[str, Place]:
    return scan.one.source, scan.one.place.kept


# --- One map into another ------------------------------------------------------


class Ways(NamedTuple):
    """How two maps placed some scans of a walk, or the most of those."""

    had: Source  # the map
    has: Source  # and the one that was put into it


class NowAndNot(NamedTuple):
    """Two placings of a walk: the one that a map goes by, and one that it does not."""

    now: Placed
    other: Placed
    # Which of the maps that were put into it that one is of, or None where the map had it so.
    whose: Path | None


@dataclass(frozen=True)
class WalkMerged:
    """What became of a walk of one map in the one that it was put into, with whatever else was
    put into that at a time (`walks_merged`)."""

    outing: str  # what the map calls it
    began: datetime | None
    known: bool  # whether the map had it before
    fingerprints: int  # that it has of it now, or that came where it had none
    came: int  # and how many of those are scans that it had none of
    gone: int  # scans that it had, and that have no place in it now
    left: int  # scans of the one that came that did not go in, since the map gives them no place
    # How many scans the two had otherwise, how many of those in the one place under two names,
    # how far apart the others are at the median, where there is a way to measure it, and how
    # many are now as the map that came has them.
    elsewhere: int = 0
    renamed: int = 0
    apart_m: float | None = None
    as_it_came: int = 0
    # And how many are as one that went in after it has them, by which that is.
    as_after: tuple[tuple[Path, int], ...] = ()
    # How many have coordinates now and had none in the map, how many had some there and have
    # none now, and for how many it is the map that came that has them, and the other goes without.
    located: int = 0
    lost: int = 0
    without: int = 0
    # How the two placed the ones that they had otherwise, where all of those are now as one of
    # the two has them. And the ones that are without coordinates now which one of them has. A
    # walk is in a map in two parts where each half of it was placed by itself, and what was said
    # of why those of the one half went as they did was the reason of the other.
    elsewhere_by: Ways | None = None
    lost_by: Ways | None = None
    without_by: Ways | None = None
    given_by: tuple[str, ...] = ()
    # Every two placings that have some of the scans that are otherwise, the ones of the most of
    # them first, for whoever asks which of the two fits (`enodia.fits`).
    placings: tuple[NowAndNot, ...] = field(default=(), repr=False, compare=False)

    @property
    def is_as_it_was(self) -> bool:
        """Whether nothing came of it: each scan is where the map had it, and so has the other,
        which has coordinates for none that the map has none for."""
        scans = self.came, self.gone, self.left, self.elsewhere
        return not any((*scans, self.located, self.lost, self.without))


@dataclass(frozen=True)
class StreetsMerged:
    """What the walks that a map got have to do with the ones that it had, street by street."""

    stretches: int = 0  # that they went down
    known: int = 0  # and of those, how many the map had
    heard: int = 0  # access points that they heard on those that it had
    alike: int = 0  # and of those, how many were heard there before
    enough: bool = False  # whether so many were heard, then and now, that none alike is no chance
    # The corners that both have and that go by another name now than one of the two had for
    # them, each with the two names. And the ones that are called as one that the map has
    # somewhere else, each with what it goes by now, and how far apart the two are in metres.
    renamed: tuple[tuple[str, str], ...] = ()
    far: tuple[tuple[str, str, float], ...] = ()


# A map, by its path or None for the one that the others are put into, and how it has each walk.
Walks = tuple[Path | None, Mapping[str, Sequence[Placed]]]


class Ended(NamedTuple):
    """The map that some maps made of one, for what each of them has to do with it to be told."""

    corners: Corners
    # Where it has the scans that there were before one of those, and where the ones of the walks
    # that came with that one. By scan and not by walk: of a walk that there was the half of, the
    # other half came with it as well, and the map was said to have had the streets of that.
    had: Sequence[Fingerprint]
    came: Sequence[Fingerprint]
    # What the walks that there were before it have a place for (`_noted_in`).
    ours: AbstractSet[tuple[str, str]]
    was: Corners  # and the corners that the map had before any of them
    told: AbstractSet[tuple[str, str]]  # what goes by another name, as said with the ones before


@dataclass(frozen=True)
class MapMerged:
    """What came of putting one map into another."""

    path: Path
    walks: tuple[WalkMerged, ...]  # those of the map that was put in, by when they began
    streets: StreetsMerged
    outings: int  # how many walks the other has now
    fingerprints: int
    instead: bool = False
    # Fingerprints that went out of the other because it had some scan more than once.
    again: int = 0
    # The walks added that are one with one that the map had, as two laptops recorded it, each
    # by its name and by that of the other.
    beside: tuple[tuple[str, str], ...] = ()


class _Put(NamedTuple):
    """One map as it went into another."""

    path: Path
    had: list[Placed]  # what the other had by then
    came: list[Placed]  # and what went into it


def merge_maps(
    map_path: str | Path,
    others: Iterable[str | Path],
    instead: bool = False,
    given_by: str | None = None,
) -> list[MapMerged]:
    """Put the walks of some maps into another, each scan of each once, and say what came of
    each of them, in the order they were given. The map is made if it is not there.

    Where a walk is in two of them and not placed the one way, a scan goes where the best of
    the two has it (`precedence`), or, with `instead`, where the map that is put in does.
    `given_by` is who the walks that the map did not have are from, but for those that say it
    themselves.

    The map is another file afterwards even where nothing came of it, if its lines were not in
    the order that they have in one of these (`in_lines`), or did not say what they are of.
    """
    read: dict[str, Row] = {}  # what each line says, whichever of them has it
    maps = [(Path(path), *a_map(path, map_rows(Path(path).read_bytes(), read))) for path in others]
    with map_locked(map_path) as target:
        before = target.read_bytes() if target.exists() else b""
        placed, lines = a_map(target, map_rows(before, read)) if before.strip() else ([], [])
        held = how_many(placed)
        placed = once_each(placed)
        again = held - how_many(placed)
        _of_one_naming([(Path(map_path), placed), *((path, came) for path, came, _ in maps)])
        first, puts = placed, []
        for path, came, rest in maps:
            came, had = once_each(came), placed
            known = {one.walk for one in had}
            if given_by:
                came = [
                    one
                    if one.walk in known or one.source.given_by or not one.walk
                    else replace(one, source=replace(one.source, given_by=(given_by,)))
                    for one in came
                ]
            came = _instead(had, came) if instead else came
            placed = once_each([*had, *came])
            puts.append(_Put(path, had, came))
            lines += rest
        written, prints = in_lines(placed, lines)
        after = as_bytes(written)
        # Read back before it takes the place of the other, as whoever has it will.
        if said_by(map_rows(after, read))[0] != prints:
            raise MapError(
                f"{map_path}: left as it was, since what was going to be written did not say "
                "the same"
            )
        if after != before:
            put_in_place(target, after)
    return _all_told(first, puts, placed, instead, again)


def _all_told(
    first: list[Placed], puts: Sequence[_Put], placed: list[Placed], instead: bool, again: int
) -> list[MapMerged]:
    """What came of each of some maps, by the map that all of them made.

    :param first: what that had before any of them was put into it, and `placed` what it has.
    :param again: how many fingerprints went out of it for its having some scan more than once.
    """
    each: list[Walks] = [(None, by_walk(first)), *((put.path, by_walk(put.came)) for put in puts)]
    known = [{one.walk for one in put.had} for put in puts]
    added = [
        [one for one in put.came if one.walk not in had]
        for put, had in zip(puts, known, strict=True)
    ]
    # The corners of a whole map need not be looked for where no walk is new to it.
    new_to_it = any(had and new for had, new in zip(known, added, strict=True))
    now, was = (
        Corners(prints_of(some), sources_of(some)) if new_to_it else None
        for some in (placed, first)
    )
    merged, told, walks = [], set(), _counted_once(placed)
    for at, (put, had, new) in enumerate(zip(puts, known, added, strict=True), 1):
        came, ended = {one.walk for one in new}, None
        if now and was:
            before = [one for _, some in each[:at] for ways in some.values() for one in ways]
            ours = _noted_in(prints_of(one for one in placed if one.walk in had), located=True)
            there_were = _as_it_has_them(placed, by_walk(before))
            ended = Ended(now, there_were, _as_it_has_them(placed, by_walk(new)), ours, was, told)
        streets = streets_merged(put.had, new, ended)
        told = told.union(streets.renamed)
        beside = {
            (name, other)
            for logs in walks
            for walk, name in logs
            for held, other in logs
            if walk in came and held in had
        }
        merged.append(
            MapMerged(
                put.path,
                walks_merged(each, at, placed),
                streets,
                len(walks),
                how_many(placed),
                instead,
                again if at == 1 else 0,  # which is of the map as it was, and said once
                tuple(sorted(beside)),
            )
        )
    return merged


def _as_it_has_them(
    placed: Iterable[Placed], walks: Mapping[str, Sequence[Placed]]
) -> list[Fingerprint]:
    """Where a map has each scan that some placings of its walks have as well."""
    return [
        scan.one
        for one in placed
        for when, scan in each_scan([one] if one.walk in walks else [])
        if in_any(walks[one.walk], when, scan)
    ]


def _counted_once(placed: Sequence[Placed]) -> list[set[tuple[str, str]]]:
    """The walks that a map has, with each that two laptops recorded once (`enodia.same`): each
    log that one is of, by its walk and what it is called.

    Of a map with all that goes into it. Two that were side by side in the half of a walk that
    one map has can have parted in the half that the next one brings.
    """
    called = {
        one.as_written.outing: one.outing for one in as_one(prints_of(placed), sources_of(placed))
    }
    walks: dict[str, set[tuple[str, str]]] = {}
    for one in placed:
        if one.scans:
            name = next(iter(one.scans.values()))[0].one.outing
            walks.setdefault(called[name] or one.walk, set()).add((one.walk, called_short(name)))
    return list(walks.values())


def _of_one_naming(maps: Iterable[tuple[Path, Sequence[Placed]]]) -> None:
    """An error where the access points of some of these maps can be none of those of the rest."""
    first, *rest = [
        (
            path,
            namings(
                [scan.one for one in placed for scans in one.scans.values() for scan in scans],
                {one.source.name: one.source for one in placed},
            ),
        )
        for path, placed in maps
        if placed
    ]
    path, known = first
    while rest:
        near = next((each for each in rest if never_alike(each[1], known) is None), None)
        if near is None:
            other, names = rest[0]
            these, those = never_alike(names, known) or ("", "")
            raise MapError(
                f"the access points of {other} go by {these}, and those of {path} by {those}, so "
                "no scan of the one could be found by the other. They stay two maps"
            )
        rest.remove(near)
        known |= near[1]


def walks_merged(
    maps: Sequence[Walks], at: int, placed: Iterable[Placed]
) -> tuple[WalkMerged, ...]:
    """What became of each walk of one of the maps that were put into another at a time.

    Where a scan is now is where the best of all of them has it, and that may be one that went in
    later. It was told map by map, by what there was of the other with each of them in. Of a
    notebook that somebody had late in one map and right in the next, the report said that the
    scans were where the first of the two has them, that they had been better off before and how
    to have them so again, and after that that they were where the second does.

    So a walk is told by two things. Where the map has a scan as this one does, it is told with
    what there was in its place before. And where it has it otherwise, with what there is now. In
    300 sets of three or four maps made at random 127 of the 1,483 things that were said of a walk
    had not been so.

    :param maps: what the one that they were put into had, and what each of them has, in the order
        that they went in.
    :param at: which of them it is.
    :param placed: what the map has with all of them in it.
    """
    now, walks = by_walk(placed), []
    for walk, ways in maps[at][1].items():
        here = now[walk]
        scans = each_scan(here)
        if not scans:
            continue
        first = min((scan.one for _, scan in scans), key=lambda one: when_of(one.time))
        told = first.outing, first.time
        had = [(path, one) for path, some in maps[:at] for one in some.get(walk, ())]
        if not had:
            many, given = len(each_scan(ways)), ways[0].source.given_by
            walks.append(WalkMerged(*told, False, many, many, 0, 0, given_by=given))
            continue
        held = [one for _, one in had]
        whose = {one.order: path for path, one in reversed(had)}  # the first that has each
        otherwise: list[Otherwise] = []  # each scan that both had and not in the one place
        two: list[NowAndNot] = []  # and by which placings each of those is
        # Each that only one of them has coordinates for, by whether that is the map, and whether
        # it has them now.
        only_one: dict[tuple[bool, bool], list[tuple[Placed, Placed]]] = {}
        after: Counter[Path] = Counter()
        as_it_came = came_in = 0
        for one in here:
            for each in each_scan([one]):
                was, theirs = in_any(held, *each), in_any(ways, *each)
                if theirs is None:
                    continue
                if was is None:
                    came_in += 1
                    continue
                if each[1].line == was[1].line == theirs[1].line:
                    continue
                when, now_at = each[0], (one, each[1])
                before, as_theirs = _has_it_so(held, when, now_at), _has_it_so(ways, when, now_at)
                ours = was if as_theirs and not before else now_at
                found = placed_otherwise(ours, (theirs[0], each[1]) if as_theirs else theirs)
                if found is not None:
                    otherwise.append(found)
                    other = (was[0], whose[was[0].order]) if as_theirs else (theirs[0], maps[at][0])
                    two.append(NowAndNot(one, *other))
                    as_it_came += as_theirs
                    if not as_theirs and not before:
                        later = (
                            path
                            for path, some in maps[at + 1 :]
                            if path and _has_it_so(some.get(walk, ()), when, now_at)
                        )
                        after.update(islice(later, 1))
                had_some, came_with, has_some = (
                    scan.one.place.coordinates is not None for scan in (ours[1], theirs[1], each[1])
                )
                if had_some != came_with:
                    only_one.setdefault((had_some, has_some), []).append((ours[0], theirs[0]))
        known = [one.metres for one in otherwise if one.far and one.metres is not None]
        located, lost, without = (
            only_one.get(each, []) for each in ((False, True), (True, False), (False, False))
        )
        stayed = len(otherwise) - as_it_came - after.total()
        some_of_each = sum(many > 0 for many in (as_it_came, stayed, *after.values())) > 1
        walks.append(
            WalkMerged(
                *told,
                True,
                len(scans),
                came_in,
                _went_out(next(some[walk] for _, some in maps if walk in some), held, ways, here),
                sum(in_any(here, *each) is None for each in each_scan(ways)),
                len(otherwise),
                sum(not one.far for one in otherwise),
                median(known) if known else None,
                as_it_came,
                tuple(after.most_common()),
                len(located),
                len(lost),
                len(without),
                None if some_of_each else _the_most((one.had, one.has) for one in otherwise),
                _the_most(lost),
                _the_most(without),
                here[0].source.given_by,
                _each_two(two),
            )
        )
    return tuple(sorted(walks, key=lambda one: (when_of(one.began), one.outing)))


def _has_it_so(ways: Iterable[Placed], when: Moment, now_at: tuple[Placed, Scan]) -> bool:
    """Whether any of some placings of a walk has a scan of it where a map has it, and with
    coordinates if that has it with some."""
    here = now_at[1].one.place.kept
    return any(
        same.one.place.kept == here
        or (
            (here.coordinates is None) == (same.one.place.coordinates is None)
            and placed_otherwise(now_at, (one, same)) is None
        )
        for one in ways
        for same in one.all_of(when, now_at[1])
    )


def _each_two(two: Iterable[NowAndNot]) -> tuple[NowAndNot, ...]:
    """Every two placings once, given the ones of each scan, the ones of the most of them first."""
    times: Counter[tuple[Any, ...]] = Counter()
    found = {}
    for one in two:
        both = one.now.order, one.other.order, str(one.whose or "")
        times[both] += 1
        found[both] = one
    return tuple(found[both] for both in sorted(found, key=lambda both: (-times[both], both)))


def _went_out(
    first: Iterable[Placed], held: Iterable[Placed], ways: Iterable[Placed], here: Iterable[Placed]
) -> int:
    """How many scans of a walk went out of a map for what one of some says of them, and have no
    place in what it has `here` in the end.

    :param first: the walk as the first of them that has it does. Of the scans that only another
        has it is told with that one that they did not go in.
    :param held: each way that there was of it before that one, whose `ways` are.
    """
    nowhere = [one for one in here if without_place(one.source)]
    said = {one.spelled for one in ways} - {one.spelled for one in held}
    return sum(
        next((one.spelled for one in nowhere if one.has_a_say(*each)), None) in said
        for each in each_scan(first)
        if in_any(here, *each) is None
    )


def _the_two(pairs: Iterable[tuple[Placed, Placed]]) -> tuple[Placed, Placed] | None:
    """The placing of each of two maps that have the most of some scans, given which has each."""
    times: Counter[tuple[Any, ...]] = Counter()
    ways = {}
    for had, has in pairs:
        both = had.order, has.order
        times[both] += 1
        ways[both] = had, has
    return ways[max(times, key=lambda both: (times[both], both))] if times else None


def _the_most(pairs: Iterable[tuple[Placed, Placed]]) -> Ways | None:
    """How two maps placed the most of some scans, given how each of them placed each."""
    both = _the_two(pairs)
    return None if both is None else Ways(both[0].source, both[1].source)


def streets_merged(
    had: Sequence[Placed], came: Sequence[Placed], ended: Ended | None = None
) -> StreetsMerged:
    """What some walks that came have to do with the ones that a map had, street by street and
    corner by corner, or nothing where there is none of the one or of the other.

    With the corners as whoever reads the map finds them (`enodia.same`), and not by what each
    notebook calls them. Of the map that there is now, where that is given: a block of one of
    those walks is two where another that went in has the corner between them, and it is down
    another street where that one has the walk put right.

    :param ended: that map, where it may be of more than those.
    """
    ours, theirs = prints_of(had), prints_of(came)
    if not ours or not theirs:  # and the corners of a whole map need not be looked for
        return StreetsMerged()
    corners = Corners([*ours, *theirs], {**sources_of(had), **sources_of(came)})
    there, its, others = (corners, ours, theirs) if ended is None else ended[:3]
    down, went = (_down_each(map(there.placed, prints)) for prints in (its, others))
    both = down.keys() & went.keys()
    before, now = (
        {key for stretch in both for one in some[stretch] for key in one.keys}
        for some in (down, went)
    )
    was = Corners(ours, sources_of(had)) if ended is None else ended.was
    renamed, far = _names_merged(corners, was, ours, theirs, ended)
    return StreetsMerged(
        len(went),
        len(both),
        len(now),
        len(now & before),
        min(len(now), len(before)) >= ENOUGH_HEARD,
        renamed,
        far,
    )


def _down_each(prints: Iterable[Fingerprint]) -> dict[tuple[str, str], list[Fingerprint]]:
    """Some fingerprints by the stretch that each is on. A stop is on none."""
    found: dict[tuple[str, str], list[Fingerprint]] = {}
    for one in prints:
        if not is_stop(*one.place.key):
            found.setdefault(one.place.key, []).append(one)
    return found


def _noted_in(prints: Iterable[Fingerprint], located: bool = False) -> set[tuple[str, str]]:
    """Which corners some notebooks have, each by the notebook and what that calls it.

    :param located: only the ones that it says where they are.
    """
    return {
        (notebook_of(one), name)
        for one in prints
        if not located or one.as_written.place.coordinates is not None
        for name in one.as_written.place.key
    }


def _names_merged(
    both: Corners,
    was: Corners,
    had: Sequence[Fingerprint],
    came: Iterable[Fingerprint],
    ended: Ended | None = None,
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str, float], ...]]:
    """What has another name on a map of two than one of the two had for it, given its corners,
    those of the map that there was, and what each of the two has.

    Its two streets the other way round are no other name to whoever reads it, and nor is where
    it is after the one that it has.

    :param ended: the map that there is, where that is not of the two and no more. Each corner
        is called what it goes by there, since the notebook that one of the two had its name from
        may be in it no longer, and another may have gone in.
    """
    known, theirs = _noted_in(had), set(map(notebook_of, came))
    called = {
        (notebook, folded(words)): corner.name
        for corner, by_whom in was.noted().items()
        for notebook, words in by_whom.items()
    }
    now, ours, told = both, _noted_in(had, located=True), set()
    if ended is not None:
        now, ours, told = ended.corners, ended.ours, ended.told
    there_is: dict[tuple[str, str], list[Corner]] = {}
    named: dict[str, list[Corner]] = {}  # by each name that a walk of the one has for it
    for corner, by_whom in now.noted().items():
        for notebook, words in by_whom.items():
            one = notebook, folded(words)
            there_is.setdefault(one, []).append(corner)
            if one in ours:
                named.setdefault(folded(words), []).append(corner)
    renamed, far = set(), set()
    for corner, by_whom in both.noted().items():
        each = {(notebook, folded(words)): words for notebook, words in by_whom.items()}
        said = {one: words for one, words in each.items() if one[0] in theirs}
        # A notebook that was in two towns has one of the name in each.
        those = [place for one in said for place in there_is.get(one, ())]
        if not those:
            continue  # it is not on the map, with another placing of its walks in after
        here = min(those, key=lambda one: _from_one_to(corner, one) or 0.0)
        ours_too = each.keys() & known
        if ours_too:
            # What the map called it is told with the first of them that has that corner.
            calls = {(called[one], here.name) for one in ours_too if one in called} - told
            calls |= {(words, here.name) for words in said.values()}
            renamed |= {one for one in calls if read_as(one[0]) != read_as(here.name)}
            continue
        for (_, name), words in said.items():
            away = [_from_one_to(here, one) for one in named.get(name, ()) if one != here]
            far_from = [metres for metres in away if metres is not None]
            if far_from:
                far.add((words, here.name, min(far_from)))
    return tuple(sorted(renamed)), tuple(sorted(far))


def _from_one_to(one: Corner, other: Corner) -> float | None:
    """How far apart two corners are, where it is known of both where they are."""
    if one.where is None or other.where is None:
        return None
    return distance_metres(*one.where, *other.where)


def read_as(name: str) -> list[str]:
    """What a person reads in the name of a corner: its two streets, or what it is called."""
    return sorted(map(folded, corner_streets(name) or (plain_name(name),)))


# --- For a person to read ------------------------------------------------------

NAMED = 5  # blocks that are told one by one, of the ones that there is something to say of
# Why one placing of a walk goes before another (`precedence`), past which was put right.
REASONS = (
    "a GPS placed those",
    "more of those have coordinates",
    "the others do not say how they were placed",
    "those were placed by the clock, and the others by the networks",
    "those were placed along the streets as they are drawn",
    "a later Enodia placed those",
)
NO_REASON = "there is nothing to choose by, and it is the same for anybody who has the two"


def format_merge(map_path: str | Path, merged: Sequence[MapMerged]) -> str:
    """What came of putting some maps into another, for a person to read."""
    said = []
    for nth, one in enumerate(merged, 1):
        path = shown(str(one.path))
        lines = _walks_told(one, path, len(merged) == 1)
        if nth == len(merged):  # which is what it has once all of them are in
            now = f"{counted(one.outings, 'walk')} and {counted(one.fingerprints, 'fingerprint')}"
            lines.append(f"The map has {now} now.")
        head = f"{path} put in {shown(str(map_path))}:"
        said.append("\n".join([head, *(filled(line, "  ") for line in lines)]))
        said += ["\n".join(lines) for lines in _streets_told(one.streets, path)]
    return "\n\n".join(said)


def to_have_it_so(path: str, alone: bool) -> str:
    """What puts the walks of a map as one that went into it has them. That one by itself, since
    of several at a time it is the last that has a walk that they would be as."""
    return "--replace" if alone else f"--map-merge {path} --replace"


def _walks_told(merged: MapMerged, path: str, alone: bool) -> list[str]:
    added = [walk for walk in merged.walks if not walk.known]
    known = [walk for walk in merged.walks if walk.known]
    same = [walk for walk in known if walk.is_as_it_was]
    lines = []
    if merged.again:
        lines.append(
            f"The map had scans more than once: {counted(merged.again, 'fingerprint')} went out "
            "of it, and each is in it once now."
        )
    if added:
        prints = counted(sum(walk.fingerprints for walk in added), "fingerprint")
        givers = listed(sorted({shown(who) for walk in added for who in walk.given_by}) or [""])
        given = f", from {givers}" if all(one.given_by for one in added) else ""
        said = f"{counted(len(added), 'walk')} added, {prints}{given}."
        lines.append(f"{said}{_heard_there(merged.streets, 'It' if len(added) == 1 else 'They')}")
    for new, old in merged.beside:
        lines.append(f"{new} and {old} are two logs of one walk, made at once: it counts as one.")
    if same:
        were = "was" if len(same) == 1 else "were"
        lines.append(f"{counted(len(same), 'walk')} {were} there already, each scan where it is.")
    how = merged.instead, to_have_it_so(path, alone)
    return lines + [_told(walk, path, *how) for walk in known if walk not in same]


def _heard_there(streets: StreetsMerged, who: str) -> str:
    """What the walks added have in common with the ones of the map, where there is any to say."""
    if not streets.stretches:
        return ""
    went = f" {who} went down {counted(streets.stretches, 'stretch', 'stretches')}"
    if not streets.known:
        return f"{went}, none of which the map had."
    known = "all" if streets.known == streets.stretches else streets.known
    alike = "all" if streets.alike == streets.heard else streets.alike or "none"
    return (
        f"{went}, {known} of which the map had, and heard "
        f"{counted(streets.heard, 'access point')} on those, {alike} of which had been heard "
        "there before."
    )


def _told(walk: WalkMerged, path: str, instead: bool, puts: str) -> str:
    """What became of a walk that both maps had, and that is not the same in the two.

    :param puts: what would have it as the one that came does (`to_have_it_so`).
    """
    when = "" if walk.began is None else f" of {walk.began:%Y-%m-%d}"
    said = f"{called_short(walk.outing)}{when} was there already"
    if walk.elsewhere:
        many = f"{walk.elsewhere} of its {walk.fingerprints} scans"
        far = "" if walk.apart_m is None else f", {walk.apart_m:.0f} m apart at the median"
        if walk.renamed == walk.elsewhere:
            said += f", and the two have other names for the streets of {many}. "
        else:
            said += f", and the two have {many} in two places{far}. "
        said += _which_way(walk, path, instead, puts)
    else:
        said += "."
    said += _on_the_ground(walk, path, instead, puts)
    if walk.came:
        said += f" {counted(walk.came, 'scan')} that the map did not have came in."
    if walk.gone:
        said += f" {counted(walk.gone, 'scan')} that it had went out, and have no place in it now."
    if walk.left:
        said += (
            f" {counted(walk.left, 'scan')} of {path} did not go in: the map has the walk put "
            f"right, with no place for any of those. {puts} has it as {path} does."
        )
    return said


def _on_the_ground(walk: WalkMerged, path: str, instead: bool, puts: str) -> str:
    """What became of the coordinates of the scans that only one of the two maps had them for."""
    of_its, said = f"of its {walk.fingerprints} scans", ""

    def why(by: Ways | None, as_it_came: bool) -> str:
        if instead or by is None or by == walk.elsewhere_by:  # which has been said by then
            return ""
        ours, theirs = "the ones that the map had", f"the ones of {path}"
        return f": {why_those(by, as_it_came, ours, theirs) or NO_REASON}"

    if walk.located:
        said += f" {walk.located} {of_its} have coordinates now, which {path} has for them."
    if walk.lost:
        said += (
            f" {walk.lost} {of_its} had coordinates and have none now, as {path} has "
            f"them{why(walk.lost_by, True)}."
        )
    if walk.without:
        said += (
            f" {walk.without} {of_its} have coordinates in {path} and none in the "
            f"map{why(walk.without_by, False)}. {puts} has them as {path} does."
        )
    return said


def _which_way(walk: WalkMerged, path: str, instead: bool, puts: str) -> str:
    """In which of two places, or under which names, the map has the scans of a walk now, and
    why so."""
    where = "as" if walk.renamed == walk.elsewhere else "where"
    later = [(many, shown(str(one))) for one, many in walk.as_after]
    if walk.elsewhere_by is None:
        each = [(walk.as_it_came, path)]
        each += [(many, f"{who}, which went in after it,") for many, who in later]
        rest = walk.elsewhere - sum(many for many, _ in each)
        said = [f"{many} of them are {where} {who} has them now" for many, who in each if many]
        said += [f"and the rest {where} the map had them"] if rest else []
        return f"{', '.join(said)}."
    was = walk.elsewhere_by.had if walk.as_it_came else None
    whose = next((two.whose for two in walk.placings if two.other.source == was), None)
    who = "the map" if whose is None else shown(str(whose))
    had = "the ones that the map had" if whose is None else f"the ones of {who}"
    has = f"the ones of {path}"
    if walk.as_it_came:
        now, others = f"They are {where} {path} has them now", had
    elif later:
        ((_, who),) = later
        now, others = f"They are {where} {who}, which went in after it, has them now", has
    else:
        now, others = f"They stay {where} the map has them", has
    if instead:
        return f"{now}, in the place of {others}."
    why = why_those(walk.elsewhere_by, bool(walk.as_it_came), had, has)
    if why:
        return f"{now}: {why}."
    went_by = _went_by(*walk.elsewhere_by)
    by = "" if went_by is None else f": {who} went by {went_by[0]}, and {path} by {went_by[1]}"
    otherwise = (
        "--map-add LOG NOTEBOOK --replace puts them by the notebook that is"
        if walk.as_it_came
        else f"{puts} puts them {where} {path} has them"
    )
    return (
        f"Nothing says which are right{by}. {now}, which is the same for anybody who has the "
        f"two, and {otherwise}."
    )


def why_those(by: Ways, as_it_came: bool, had: str, has: str) -> str:
    """Why some scans are where one of two maps has them and not where the other does, given what
    those that the map had and those of the one that came are called, or nothing where there is
    no more of a reason than that they have to be in one of the two."""
    best, worst, others = (by.has, by.had, had) if as_it_came else (by.had, by.has, has)
    if best.replaced is not None and worst.name in best.replaced.sources:
        return f"those were put in the place of {others}"
    here, there = precedence(best), precedence(worst)
    if here[0] != there[0]:
        return f"those were put right {times_over(here[0])}, and {others} {times_over(there[0])}"
    ranked = zip(here[1:], there[1:], REASONS, strict=True)
    return next((why for one, other, why in ranked if one != other), "")


def _went_by(one: Source, other: Source) -> tuple[str, str] | None:
    """What two placings of a walk did not both go by, as each of them calls it: the notebook as
    a rule, and else the streets or the GPS."""
    if one.placed is None or other.placed is None:
        return None
    for what in ("notebook", "streets", "gps"):
        read, another = getattr(one.placed, what), getattr(other.placed, what)
        if read and another and read.sha256 != another.sha256:
            here, there = file_called(read), file_called(another)
            return here, there if here != there else f"another {there}"
    return None


def _streets_told(streets: StreetsMerged, path: str) -> list[list[str]]:
    """What makes the map of the two worse than it looks, as far as their streets say, each in
    its lines."""
    said = []
    if streets.enough and not streets.alike:
        said.append(
            [
                filled(
                    "None of the access points heard on the streets that both have is in both, "
                    "which is too few whatever has changed there. What looks likely is that the "
                    "two maps have other names for each, as after an export with another key, "
                    "which one by Enodia 0.16.0 or earlier does not say. Then no scan of the one "
                    "can be found by the other, and they are better as two maps.",
                    "  ",
                )
            ]
        )
    said += _names_told(streets.renamed, streets.far, path)
    return said


def _names_told(
    renamed: Sequence[tuple[str, str]], far: Sequence[tuple[str, str, float]], whose: str
) -> list[list[str]]:
    """The corners that go by another name on a map than in what was put into it, or that are
    called as one that is somewhere else, each of the two in its lines."""
    said = []
    if renamed:
        one = len(renamed) == 1
        said.append(
            [
                filled(
                    f"{counted(len(renamed), 'corner')} of {whose} {'is' if one else 'are'} on the "
                    f"map under another name. By where {'it is, it' if one else 'they are, each'} "
                    "is one corner, and goes by one of the two:",
                    "  ",
                ),
                *some_of(
                    f"{shown(words)},\n      which goes by {shown(name)}" for words, name in renamed
                ),
            ]
        )
    if far:
        one = len(far) == 1
        said.append(
            [
                filled(
                    f"{counted(len(far), 'corner')} of {whose} {'has' if one else 'have'} the name "
                    "of one that the map has somewhere else, and each is a corner of its own:",
                    "  ",
                ),
                *some_of(
                    f"{shown(words)}, {away / 1000:.1f} km from there,\n      which goes by "
                    f"{shown(name)}"
                    for words, name, away in far
                ),
            ]
        )
    return said


def format_added(
    known: Sequence[Fingerprint], sources: Mapping[str, Source], outing: str, notebook: str
) -> str:
    """What a map makes of a walk that was just put into it that the walk does not say, or
    nothing: which walk it is one with, where it was by the corners of other notebooks, and the
    corners that go by another name than its own.

    :param known: the map as it is with the walk in it (`read_map`).
    :param outing: what the walk is called there (`add_to_map`).
    """
    own = [one for one in known if one.as_written.outing == outing]
    if not own:
        return ""
    others = {one.as_written.outing for one in known if one.outing == own[0].outing}
    said = [
        [
            filled(
                f"{called_short(outing)} and {called_short(other)} are two logs of one walk, made "
                "at once: it counts as one."
            )
        ]
        for other in sorted(others)
        if walk_of(other) != walk_of(outing)
    ]
    unsaid, by_others = by_the_corners_of_others(own)
    if by_others:
        gives = "" if by_others == unsaid else " --geocode gives a notebook its own."
        said.append([filled(f"{with_no_coordinates(unsaid, by_others, shown(notebook))}.{gives}")])
    books = set(map(notebook_of, own))
    rest = [one for one in known if notebook_of(one) not in books]
    renamed, far = _names_merged(Corners(known, sources), Corners(rest, sources), rest, own)
    said += _names_told(renamed, far, shown(notebook))
    return "\n\n".join("\n".join(lines) for lines in said)


def some_of(lines: Iterable[str], indent: str = "    ") -> list[str]:
    """The first of some lines, and how many more there are."""
    every = list(lines)
    more = len(every) - NAMED
    return [f"{indent}{one}" for one in every[:NAMED]] + (
        [f"{indent}and {more} more"] if more > 0 else []
    )
