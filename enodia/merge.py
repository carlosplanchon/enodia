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
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cached_property
from math import inf
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

from enodia.blame import SAME_PLACE_M, away_m, called_short, filled
from enodia.compare import listed
from enodia.fingerprint import (
    Fingerprint,
    Place,
    fingerprint_from_json,
    map_in,
    map_lines,
    map_locked,
    namings,
    never_alike,
    one_scan,
    outing_token,
    put_in_place,
    told_apart,
    untold,
    walk_of,
)
from enodia.netlog import counted, one_line, said_in, shown
from enodia.reconcile import corner_streets, distance_metres, folded, is_stop, plain_name
from enodia.same import Corners, as_one, notebook_of
from enodia.sources import (
    MAP_SCHEMA,
    FileRead,
    Source,
    Span,
    file_called,
    has_no_place,
    in_place_of,
    precedence,
    replaced_to_json,
    source_from_json,
    source_to_json,
    times_over,
    without_place,
)
from enodia.system import kind_of
from enodia.upgrade import FOUND_OUT, completed

# Fewer access points than this, on the streets that two maps both have, are too few for it to
# mean anything that none is in both. On every block that two of the outings of Dolores have both
# been down there were 22 or more in the two.
ENOUGH_HEARD = 10


class MergeError(ValueError):
    """The maps cannot be put together, and the one they were to go into was left as it was."""


# --- A map as its walks, each as one of its sources has it ---------------------


@dataclass(frozen=True)
class _Scan:
    """A fingerprint of a map, and the line of the map that it is."""

    line: str
    one: Fingerprint

    @property
    def meaning(self) -> str:
        """What the line says, in one spelling: another program may have written it otherwise."""
        return json.dumps(said_in(self.line), sort_keys=True)

    @property
    def by_itself(self) -> str:
        """All that it says but for what may have been found out of it since."""
        says = said_in(self.line)
        return json.dumps(
            {key: value for key, value in says.items() if key not in FOUND_OUT}, sort_keys=True
        )

    @property
    def moment(self) -> _Moment:
        """What tells it from the scans of its walk that are not of its second."""
        return self.one.time or self.by_itself


# When a scan of a walk was. One that does not say it, or of what walk it is, which no Enodia
# ever wrote, is told from the rest by all else that it says.
_Moment = datetime | str


@dataclass(frozen=True)
class _Placed:
    """A walk as one of the sources of a map has it."""

    walk: str  # which one it is (`walk_of`)
    source: Source
    says: Mapping[str, Any]  # the line of the source, but for who the walk is from
    scans: Mapping[_Moment, Sequence[_Scan]]

    @cached_property
    def spelled(self) -> str:
        """What its source says, for two maps that have the same to be told by."""
        return json.dumps(self.says, sort_keys=True)

    @cached_property
    def order(self) -> tuple[Any, ...]:
        """What it goes before the other placings of its walk by. After all that there is a
        reason for it is what the source is called and the letters of its line, which are none and
        are the same for everybody."""
        return *precedence(self.source), self.source.name, self.spelled

    @cached_property
    def moments(self) -> frozenset[datetime]:
        return frozenset(when for when in self.scans if isinstance(when, datetime))

    def all_of(self, when: _Moment, scan: _Scan) -> list[_Scan]:
        """What it has of a scan that another placing of its walk has: one, or none, or the two
        of its second that nothing tells apart."""
        return [mine for mine in self.scans.get(when, ()) if one_scan(mine.one, scan.one)]

    def has_a_say(self, when: _Moment, scan: _Scan) -> bool:
        """Whether it says where a scan that another placing of its walk has was, or that it was
        nowhere."""
        if isinstance(when, datetime) and has_no_place(self.source, when):
            return True
        return bool(self.all_of(when, scan))

    @property
    def line(self) -> str:
        given = {"given_by": list(self.source.given_by)} if self.source.given_by else {}
        return one_line({**self.says, **given})

    def with_all_of(self, other: _Placed) -> _Placed:
        """This and the same placing of the same walk in another map, as one."""
        scans = dict(self.scans)
        for when, theirs in other.scans.items():
            ours = scans.get(when)
            scans[when] = theirs if ours is None else _each_once(ours, theirs)
        given = {*self.source.given_by, *other.source.given_by}
        return _Placed(
            self.walk,
            replace(self.source, given_by=tuple(sorted(given))),
            min(self.says, other.says, key=one_line),
            scans,
        )


def _each_once(ours: Sequence[_Scan], theirs: Sequence[_Scan]) -> Sequence[_Scan]:
    """The scans of one second of a walk that two maps have, placed the one way: each that
    either of them has, as the one that says more of it has it. The second was taken whole from
    the map with the most of it, and of two scans with one in each map there was one left."""
    if [one.line for one in ours] == [one.line for one in theirs]:
        return ours
    ours, left = (sorted(some, key=_how_much, reverse=True) for some in (ours, theirs))
    found = []
    for one in ours:
        same = next((other for other in left if one_scan(one.one, other.one)), None)
        if same is not None:
            left.remove(same)
        found.append(one if same is None else max(one, same, key=_how_much))
    return [*found, *left]


def _how_much(scan: _Scan) -> tuple[int, str, str]:
    """Which of two lines says more of a scan: one with the channel of each network does, and an
    Enodia from before 0.9.0 wrote none."""
    return len(scan.meaning), scan.meaning, scan.line


def _read(path: str | Path, written: bytes) -> tuple[list[_Placed], list[str]]:
    """The walks of a map as each of its sources has them, and the lines that are of none.

    One that is in it more than once in the same way, as after `cat`, is here as many times: each
    time that its scans go back in time, or to a cycle from before in one second, is another copy.
    A fingerprint that does not say when it was, or of what walk, is here by itself.
    """
    said: list[tuple[Source, dict[str, Any]]] = []
    last: dict[str, int] = {}  # which of those was the last to go by each name
    rows: list[tuple[_Scan, bool, int | None]] = []
    others: list[str] = []
    for line, says in map_lines(written.decode("utf-8", errors="surrogateescape")):
        one = None if says is None else fingerprint_from_json(says)
        source = None if says is None or one is not None else source_from_json(says)
        if says is not None and one is not None:
            rows.append((_Scan(line, one), "swept" in says, last.get(one.source)))
        elif says is None or source is None:
            others.append(line)
        elif source.schema > MAP_SCHEMA:
            raise MergeError(
                f"{path}: a later Enodia made it, and says things in it that this one does not "
                "know. That one can put it together with others"
            )
        else:
            last[source.name] = len(said)
            said.append((source, {key: says[key] for key in says if key != "given_by"}))
    copies: list[tuple[int | None, list[_Scan]]] = []
    going: dict[object, tuple[list[_Scan], tuple[datetime, int]]] = {}  # and the last of each
    for scan, listened, at in rows:
        at = last.get(scan.one.source) if at is None else at  # one that comes after its scans
        if at is not None and not listened:  # it listened on what is usual for that source
            scan = _Scan(scan.line, replace(scan.one, swept=said[at][0].swept))
        one = scan.one
        if one.time is None or not walk_of(one.outing, None if at is None else said[at][0]):
            copies.append((at, [scan]))
            continue
        scans, latest = going.get((one.outing, one.source, at), ([], None))
        here = one.time, one.cycle or 0
        # Two of one second with no cycle, as every map had them up to 0.16.0, are two scans.
        if latest is None or here < latest or (one.cycle and here == latest):
            scans = []
            copies.append((at, scans))
        scans.append(scan)
        going[one.outing, one.source, at] = scans, here
    placed = [_copy(scans, None if at is None else said[at]) for at, scans in copies]
    # And what says of some scans that they have no place, and has a place for none itself.
    for at in set(range(len(said))) - {at for at, _ in copies}:
        source, says = said[at]
        if without_place(source):
            placed.append(_Placed(walk_of("", source), source, says, {}))
    return placed, others


def _copy(scans: Sequence[_Scan], said: tuple[Source, dict[str, Any]] | None) -> _Placed:
    """Some scans of a walk in the order a map has them, and the source they are of.

    Those that name none name one from here on, though all it says is that nothing is known.
    With no name the only way to tell which placing of the walk they are by is where each of
    them is, and that is another for some of them than for all. Of two maps with other lines of
    such a walk taken out of each, what they made did not know either of the two again.
    """
    first = scans[0].one
    token = outing_token(first.outing)
    if said is not None:
        source, says = said
    else:
        if first.source:  # one whose line was taken out of the map
            source = Source(first.source, token, FileRead())
        else:
            # One that does not say when it was, or of what walk, is told by all that it says.
            source = untold(token, [one.one for one in scans if one.one.time and one.one.outing])
            scans = [_named(scan, source) for scan in scans]
        says = source_to_json(source)
    walk = walk_of(first.outing, source)
    moments: dict[_Moment, list[_Scan]] = {}
    for scan in scans:
        moments.setdefault(scan.moment if walk else scan.by_itself, []).append(scan)
    return _Placed(walk, source, says, moments)


def _named(scan: _Scan, source: Source) -> _Scan:
    """A fingerprint that does not say which source it is of, as one of this."""
    one = replace(scan.one, source=source.name)
    return _Scan(one_line(completed(said_in(scan.line), one, source.swept)), one)


# --- Each scan once ------------------------------------------------------------


def _by_walk(placed: Iterable[_Placed]) -> dict[str, list[_Placed]]:
    walks: dict[str, list[_Placed]] = {}
    for one in placed:
        walks.setdefault(one.walk, []).append(one)
    return walks


def _once_each(placed: Iterable[_Placed]) -> list[_Placed]:
    """Some walks as however many maps have them, with each scan of each as the best of its
    placings has it and no other, and each of those saying everybody that the walk is from.

    One that is left without a scan stays where it says of some that they have no place, and no
    better one says so. With its line gone, a third map that has them would bring them back or
    not by which of the three was put in first.
    """
    same: dict[tuple[str, str], _Placed] = {}
    for one in placed:
        key = one.walk, one.spelled
        same[key] = same[key].with_all_of(one) if key in same else one
    left = []
    for ways in _by_walk(same.values()).values():
        ways.sort(key=lambda one: one.order, reverse=True)
        given = tuple(sorted({who for one in ways for who in one.source.given_by}))
        nowhere: set[Span] = set()  # what the better ones say that has no place
        for at, one in enumerate(ways):
            scans = {}
            for when, then in one.scans.items():
                some = [
                    scan
                    for scan in then
                    if not any(better.has_a_say(when, scan) for better in ways[:at])
                ]
                if some:
                    scans[when] = some
            if not scans and nowhere.issuperset(without_place(one.source)):
                continue
            nowhere.update(without_place(one.source))
            left.append(replace(one, source=replace(one.source, given_by=given), scans=scans))
    return left


def _instead(ours: Iterable[_Placed], theirs: Iterable[_Placed]) -> list[_Placed]:
    """Their walks, each saying that it is put in the place of ours (`in_place_of`), where both
    maps have it and not placed the one way."""
    here, put = _by_walk(ours), []
    for walk, ways in _by_walk(theirs).items():
        have = here.get(walk, []) if walk else []
        if _alike(have, ways) and _alike(ways, have):
            put += ways
            continue
        # From the least to the most, for the one that had a scan to go on having it.
        ways.sort(key=lambda one: one.order)
        for at, one in enumerate(ways):
            held = [*have, *ways[:at], *ways[at + 1 :]]
            mine, *others = told_apart(_prints([each]) for each in (one, *held))
            has = [(each.source, some.keys()) for each, some in zip(held, others, strict=True)]
            source, _ = in_place_of(
                one.source, mine.keys(), has[: len(have)], beside=has[len(have) :]
            )
            if source.replaced is not None:
                says = {**one.says, "replaced": replaced_to_json(source.replaced)}
                ways[at] = _Placed(walk, source, says, one.scans)
        put += ways
    return put


def _alike(have: Sequence[_Placed], ways: Sequence[_Placed]) -> bool:
    """Whether what a map says of the scans of a walk that another has is what that one says, or
    nothing. By where each is as well as by its source, which stays as it was in a map where
    somebody put the names of the streets right in the file itself.

    That a scan has no place is something said of it too. With `--replace` the half of a walk
    that a map had none for did not go into it, for having no scan in common with the rest."""
    for when, scan in _each_scan(ways):
        mine = _in_any(have, when, scan)
        if mine is None:
            if any(one.has_a_say(when, scan) for one in have):
                return False
        elif _where(mine[1]) != _where(scan):
            return False
    return True


def _where(scan: _Scan) -> tuple[str, Place]:
    return scan.one.source, scan.one.place.kept


# --- The file ------------------------------------------------------------------


def _in_lines(
    placed: Iterable[_Placed], others: Iterable[str]
) -> tuple[list[str], list[Fingerprint]]:
    """Some walks as the lines of the one map that they make, and its fingerprints.

    The walks go by when they began, and the scans of each by when they were, so that it is the
    same map in whatever order they came. What is of no walk goes after them, and last the lines
    that say nothing to a map, which some other program left in one of these.
    """
    lines: list[str] = []
    prints: list[Fingerprint] = []
    walks = {
        walk: (min((_when(when) for one in ways for when in one.moments), default=inf), ways)
        for walk, ways in _by_walk(placed).items()
    }
    said: dict[str, _Placed] = {}
    for _, (_, ways) in sorted(walks.items(), key=lambda each: (each[1][0], each[0])):
        ways.sort(key=lambda one: one.order)
        rows = [
            (_when(scan.one.time), scan.one.cycle or 0, scan.line, at, scan.one)
            for at, one in enumerate(ways)
            for scans in one.scans.values()
            for scan in scans
        ]
        lines += [one.line for one in ways if not one.scans]
        for *_, line, at, one in sorted(rows, key=lambda row: row[:4]):
            if said.get(one.source) is not ways[at]:
                said[one.source] = ways[at]
                lines.append(ways[at].line)
            lines.append(line)
            prints.append(one)
    return [*lines, *sorted(set(others))], prints


def _when(moment: datetime | None) -> float:
    return inf if moment is None else moment.timestamp()


# --- One map into another ------------------------------------------------------


@dataclass(frozen=True)
class WalkMerged:
    """What became of a walk of one map in the one that it was put into."""

    outing: str  # what the map calls it
    began: datetime | None
    known: bool  # whether the map had it before
    fingerprints: int  # that it has of it now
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
    # How the map had the most of those placed, and how the one that came has them.
    had: Source | None = None
    has: Source | None = None
    given_by: tuple[str, ...] = ()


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
    the order that they have in one of these (`_in_lines`), or did not say what they are of.
    """
    maps = [(Path(path), *_a_map(path, Path(path).read_bytes())) for path in others]
    with map_locked(map_path) as target:
        before = target.read_bytes() if target.exists() else b""
        placed, lines = _a_map(target, before) if before.strip() else ([], [])
        held = _how_many(placed)
        placed = _once_each(placed)
        again = held - _how_many(placed)
        _of_one_naming([(Path(map_path), placed), *((path, came) for path, came, _ in maps)])
        merged = []
        for path, came, rest in maps:
            came, had = _once_each(came), placed
            known = {one.walk for one in had}
            if given_by:
                came = [
                    one
                    if one.walk in known or one.source.given_by or not one.walk
                    else replace(one, source=replace(one.source, given_by=(given_by,)))
                    for one in came
                ]
            placed = _once_each([*had, *(_instead(had, came) if instead else came)])
            outings, beside = _walks_now(had, placed)
            merged.append(
                MapMerged(
                    path,
                    _walks_merged(had, came, placed),
                    _streets_merged(had, [one for one in came if one.walk not in known]),
                    outings,
                    _how_many(placed),
                    instead,
                    again,
                    beside,
                )
            )
            again = 0  # which is of the map as it was, and said once
            lines += rest
        written, prints = _in_lines(placed, lines)
        after = "".join(f"{line}\n" for line in written).encode(errors="surrogateescape")
        # Read back before it takes the place of the other, as whoever has it will.
        if map_in(after)[0] != prints:
            raise MergeError(
                f"{map_path}: left as it was, since what was going to be written did not say "
                "the same"
            )
        if after != before:
            put_in_place(target, after)
    return merged


def _how_many(placed: Iterable[_Placed]) -> int:
    return sum(len(scans) for one in placed for scans in one.scans.values())


def _prints(placed: Iterable[_Placed]) -> list[Fingerprint]:
    return [scan.one for one in placed for scans in one.scans.values() for scan in scans]


def _sources(placed: Iterable[_Placed]) -> dict[str, Source]:
    return {one.source.name: one.source for one in placed}


def _walks_now(
    had: Iterable[_Placed], placed: Sequence[_Placed]
) -> tuple[int, tuple[tuple[str, str], ...]]:
    """How many walks a map has, with each that two laptops recorded once (`enodia.same`), and
    which of those that it did not have before are one with one that it had."""
    called = {
        one.as_written.outing: one.outing for one in as_one(_prints(placed), _sources(placed))
    }
    before = {one.walk for one in had}
    walks: dict[str, tuple[set[str], set[str]]] = {}
    for one in placed:
        if one.scans:
            name = next(iter(one.scans.values()))[0].one.outing
            ours, came = walks.setdefault(called[name] or one.walk, (set(), set()))
            (ours if one.walk in before else came).add(called_short(name))
    beside = {(new, old) for ours, came in walks.values() for new in came for old in ours}
    return len(walks), tuple(sorted(beside))


def _a_map(path: str | Path, written: bytes) -> tuple[list[_Placed], list[str]]:
    """The walks of a map (`_read`), or an error where the file is something else. A log put into
    a map would be a map with a log at the end of it, and the lines of that in no order."""
    if kind_of(Path(path)) == "log":
        raise MergeError(f"{path}: that is a log. --map-add LOG NOTEBOOK puts a walk in the map")
    placed, others = _read(path, written)
    if not placed:
        raise MergeError(f"{path}: there is no map in it")
    return placed, others


def _of_one_naming(maps: Iterable[tuple[Path, Sequence[_Placed]]]) -> None:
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
            raise MergeError(
                f"the access points of {other} go by {these}, and those of {path} by {those}, so "
                "no scan of the one could be found by the other. They stay two maps"
            )
        rest.remove(near)
        known |= near[1]


def _walks_merged(
    had: Iterable[_Placed], came: Iterable[_Placed], placed: Iterable[_Placed]
) -> tuple[WalkMerged, ...]:
    """What became of each walk that came, given what the map had and what it has now."""
    before, after = _by_walk(had), _by_walk(placed)
    walks = []
    for walk, ways in _by_walk(came).items():
        held, now = before.get(walk, ()), after[walk]
        scans = _each_scan(now)
        if not scans:
            continue
        # Each scan that both of them had and not in the one place: where the map had it, where
        # the one that came has it, how far that is, and where it is now.
        otherwise: list[_Otherwise] = []
        came_in = 0
        for each in scans:
            ours, theirs = _in_any(held, *each), _in_any(ways, *each)
            came_in += ours is None
            if ours is None or theirs is None:
                continue
            here, there = (scan.one.place.kept for _, scan in (ours, theirs))
            metres = away_m(here, there)
            far = here != there and (metres is None or metres >= SAME_PLACE_M)
            if far or not _called_alike(here, there):
                is_theirs = each[1].one.place.kept == there
                otherwise.append(_Otherwise(ours[0], theirs[0], far, metres, is_theirs))
        known = [one.metres for one in otherwise if one.far and one.metres is not None]
        first = min((scan.one for _, scan in scans), key=lambda one: _when(one.time))
        walks.append(
            WalkMerged(
                first.outing,
                first.time,
                walk in before,
                len(scans),
                came_in,
                sum(_in_any(now, *each) is None for each in _each_scan(held)),
                sum(_in_any(now, *each) is None for each in _each_scan(ways)),
                len(otherwise),
                sum(not one.far for one in otherwise),
                median(known) if known else None,
                sum(one.is_theirs for one in otherwise),
                _the_most(one.had for one in otherwise),
                _the_most(one.has for one in otherwise),
                now[0].source.given_by,
            )
        )
    return tuple(sorted(walks, key=lambda one: (_when(one.began), one.outing)))


class _Otherwise(NamedTuple):
    """A scan that two maps have and not in the one place, or not under the one name."""

    had: _Placed  # by which placing the map had it
    has: _Placed  # and by which the one that came
    far: bool  # whether those are two places, and not one under two names
    metres: float | None  # how far apart they are, where there is a way to measure it
    is_theirs: bool  # whether it is now where the one that came has it


def _each_scan(ways: Iterable[_Placed]) -> list[tuple[_Moment, _Scan]]:
    return [(when, scan) for one in ways for when, scans in one.scans.items() for scan in scans]


def _in_any(ways: Iterable[_Placed], when: _Moment, scan: _Scan) -> tuple[_Placed, _Scan] | None:
    """A scan as the first of some placings of its walk that has it does, and which that is."""
    return next(((one, same) for one in ways for same in one.all_of(when, scan)), None)


def _called_alike(here: Place, there: Place) -> bool:
    """Whether what is one place in two maps goes by the names of one block in both, or by that
    of the corner where one block ends and the next begins."""
    if here.key == there.key:
        return True
    one, other = here.corner(SAME_PLACE_M), there.corner(SAME_PLACE_M)
    return one is not None and other is not None and folded(one) == folded(other)


def _the_most(placed: Iterable[_Placed]) -> Source | None:
    """How the most of some scans were placed, given the placing of each."""
    times: Counter[tuple[Any, ...]] = Counter()
    ways = {}
    for one in placed:
        times[one.order] += 1
        ways[one.order] = one.source
    return ways[max(times, key=lambda order: (times[order], order))] if times else None


def _streets_merged(had: Sequence[_Placed], came: Sequence[_Placed]) -> StreetsMerged:
    """What some walks that came have to do with the ones that a map had, street by street and
    corner by corner, or nothing where there is none of the one or of the other.

    With the corners as whoever reads the map finds them (`enodia.same`), and not by what each
    notebook calls them.
    """
    ours, theirs = _prints(had), _prints(came)
    corners = Corners([*ours, *theirs], {**_sources(had), **_sources(came)})
    down, went = (_down_each(map(corners.placed, prints)) for prints in (ours, theirs))
    if not down or not went:
        return StreetsMerged()
    both = down.keys() & went.keys()
    before, now = (
        {key for stretch in both for one in some[stretch] for key in one.keys}
        for some in (down, went)
    )
    renamed, far = _names_merged(corners, Corners(ours, _sources(had)), theirs)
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


def _names_merged(
    now: Corners, before: Corners, came: Iterable[Fingerprint]
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str, float], ...]]:
    """What has another name on a map of two than one of the two had for it, given its corners,
    those of the map that there was, and what was put into that.

    Its two streets the other way round are no other name to whoever reads it, and nor is where
    it is after the one that it has.
    """
    theirs = set(map(notebook_of, came))
    was = {
        (notebook, folded(words)): corner
        for corner, by_whom in before.noted().items()
        for notebook, words in by_whom.items()
    }
    named = {name: corner for (_, name), corner in was.items()}
    renamed, far = set(), set()
    for corner, by_whom in now.noted().items():
        said = {words for notebook, words in by_whom.items() if notebook in theirs}
        had = {
            was[notebook, folded(words)].name
            for notebook, words in by_whom.items()
            if (notebook, folded(words)) in was
        }
        if said and had:
            other = {words for words in said | had if _read_as(words) != _read_as(corner.name)}
            renamed |= {(words, corner.name) for words in other}
        for words in () if had else said:
            there = named.get(folded(words))
            if there is not None and there.where is not None and corner.where is not None:
                far.add((words, corner.name, distance_metres(*there.where, *corner.where)))
    return tuple(sorted(renamed)), tuple(sorted(far))


def _read_as(name: str) -> list[str]:
    """What a person reads in the name of a corner: its two streets, or what it is called."""
    return sorted(map(folded, corner_streets(name) or (plain_name(name),)))


# --- For a person to read ------------------------------------------------------

NAMED = 5  # blocks that are told one by one, of the ones that there is something to say of
# Why one placing of a walk goes before another (`precedence`), past which was put right.
REASONS = (
    "the others do not say how they were placed",
    "a GPS placed those",
    "those were placed by the clock, and the others by the networks",
    "those were placed along the streets as they are drawn",
    "a later Enodia placed those",
)


def format_merge(map_path: str | Path, merged: Iterable[MapMerged]) -> str:
    """What came of putting some maps into another, for a person to read."""
    said = []
    for one in merged:
        path = shown(str(one.path))
        now = f"{counted(one.outings, 'walk')} and {counted(one.fingerprints, 'fingerprint')}"
        lines = [*_walks_told(one, path), f"The map has {now} now."]
        head = f"{path} put in {shown(str(map_path))}:"
        said.append("\n".join([head, *(filled(line, "  ") for line in lines)]))
        said += ["\n".join(lines) for lines in _streets_told(one.streets, path)]
    return "\n\n".join(said)


def _walks_told(merged: MapMerged, path: str) -> list[str]:
    added = [walk for walk in merged.walks if not walk.known]
    known = [walk for walk in merged.walks if walk.known]
    same = [walk for walk in known if not (walk.elsewhere or walk.came or walk.gone or walk.left)]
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
    return lines + [_told(walk, path, merged.instead) for walk in known if walk not in same]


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


def _told(walk: WalkMerged, path: str, instead: bool) -> str:
    """What became of a walk that both maps had, and that is not the same in the two."""
    when = "" if walk.began is None else f" of {walk.began:%Y-%m-%d}"
    said = f"{called_short(walk.outing)}{when} was there already"
    if walk.elsewhere:
        many = f"{walk.elsewhere} of its {walk.fingerprints} scans"
        far = "" if walk.apart_m is None else f", {walk.apart_m:.0f} m apart at the median"
        if walk.renamed == walk.elsewhere:
            said += f", and the two have other names for the streets of {many}. "
        else:
            said += f", and the two have {many} in two places{far}. "
        said += _which_way(walk, path, instead)
    else:
        said += "."
    if walk.came:
        said += f" {counted(walk.came, 'scan')} that the map did not have came in."
    if walk.gone:
        said += f" {counted(walk.gone, 'scan')} that it had went out, and have no place in it now."
    if walk.left:
        said += (
            f" {counted(walk.left, 'scan')} of {path} did not go in: the map has the walk put "
            f"right, with no place for any of those. --replace has it as {path} does."
        )
    return said


def _which_way(walk: WalkMerged, path: str, instead: bool) -> str:
    """In which of two places, or under which names, the map has the scans of a walk now, and
    why so."""
    where = "as" if walk.renamed == walk.elsewhere else "where"
    if 0 < walk.as_it_came < walk.elsewhere or walk.had is None or walk.has is None:
        return (
            f"{walk.as_it_came} of them are {where} {path} has them now, and the rest {where} "
            "the map had them."
        )
    if walk.as_it_came:
        now, best, worst = f"They are {where} {path} has them now", walk.has, walk.had
        others = "the ones that the map had"
    else:
        now, best, worst = f"They stay {where} the map has them", walk.had, walk.has
        others = f"the ones of {path}"
    if instead:
        return f"{now}, in the place of {others}."
    if best.replaced is not None and worst.name in best.replaced.sources:
        return f"{now}: those were put in the place of {others}."
    here, there = precedence(best), precedence(worst)
    if here[0] != there[0]:
        ours, theirs = times_over(here[0]), times_over(there[0])
        return f"{now}: those were put right {ours}, and {others} {theirs}."
    for one, other, why in zip(here[1:], there[1:], REASONS, strict=True):
        if one != other:
            return f"{now}: {why}."
    went_by = _went_by(walk.had, walk.has)
    by = "" if went_by is None else f": the map went by {went_by[0]}, and {path} by {went_by[1]}"
    otherwise = (
        "--map-add LOG NOTEBOOK --replace puts them by the notebook that is"
        if walk.as_it_came
        else f"--replace puts them {where} {path} has them"
    )
    return (
        f"Nothing says which are right{by}. {now}, which is the same for anybody who has the "
        f"two, and {otherwise}."
    )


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
                *_some(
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
                *_some(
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
    nothing: which walk it is one with, and the corners that go by another name than its own.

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
    books = set(map(notebook_of, own))
    rest = [one for one in known if notebook_of(one) not in books]
    renamed, far = _names_merged(Corners(known, sources), Corners(rest, sources), own)
    said += _names_told(renamed, far, shown(notebook))
    return "\n\n".join("\n".join(lines) for lines in said)


def _some(lines: Iterable[str]) -> list[str]:
    """The first of some lines, and how many more there are."""
    every = list(lines)
    more = len(every) - NAMED
    return [f"    {one}" for one in every[:NAMED]] + ([f"    and {more} more"] if more > 0 else [])
