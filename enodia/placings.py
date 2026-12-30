"""A map as its walks, each as one of its sources has it, with each scan of each in there once.

A map is lines, one for each scan and one for each time that a walk was placed (`enodia.sources`),
in whatever order somebody left them. What is done with whole maps is done with the walks in them:
two are put together walk by walk (`enodia.merge`), some walks are taken out of one
(`enodia.split`), and what two do not have alike is told of each walk (`enodia.diff`). So all of
those read a map as this has it, or one of them would have two walks where another has one.

A walk is known by the name it gave itself (`walk_of`), and a scan of it by when it was and by
which of the scans of that second it is (`one_scan`), whatever map they are in. Every choice made
here goes by what the lines say and never by which map was read first.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cached_property
from itertools import takewhile
from math import inf
from pathlib import Path
from typing import Any, NamedTuple

from enodia.blame import SAME_PLACE_M, away_m
from enodia.fingerprint import (
    Fingerprint,
    Place,
    Row,
    line_says,
    one_scan,
    outing_token,
    untold,
    walk_of,
)
from enodia.netlog import one_line
from enodia.reconcile import folded
from enodia.sources import (
    MAP_SCHEMA,
    FileRead,
    Source,
    Span,
    has_no_place,
    precedence,
    source_to_json,
    without_place,
)
from enodia.system import kind_of
from enodia.upgrade import FOUND_OUT, completed


class MapError(ValueError):
    """What was asked of some maps cannot be done, and each of them was left as it was."""


# --- A map as its walks, each as one of its sources has it ---------------------


@dataclass(frozen=True)
class Scan:
    """A fingerprint of a map, and the line of the map that it is."""

    line: str
    one: Fingerprint

    @property
    def says(self) -> dict[str, Any]:
        """What the line says, read again each time: a map has some thousands of them."""
        return line_says(self.line) or {}

    @property
    def meaning(self) -> str:
        """What it says, in one spelling: another program may have written it otherwise."""
        return json.dumps(self.says, sort_keys=True)

    @property
    def by_itself(self) -> str:
        """All that it says but for what may have been found out of it since."""
        return json.dumps(
            {key: value for key, value in self.says.items() if key not in FOUND_OUT},
            sort_keys=True,
        )

    @property
    def moment(self) -> Moment:
        """What tells it from the scans of its walk that are not of its second."""
        return self.one.time or self.by_itself


# When a scan of a walk was. One that does not say it, or of what walk it is, which no Enodia
# ever wrote, is told from the rest by all else that it says.
Moment = datetime | str


@dataclass(frozen=True)
class Placed:
    """A walk as one of the sources of a map has it."""

    walk: str  # which one it is (`walk_of`)
    source: Source
    says: Mapping[str, Any]  # the line of the source, but for who the walk is from
    scans: Mapping[Moment, Sequence[Scan]]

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

    def all_of(self, when: Moment, scan: Scan) -> list[Scan]:
        """What it has of a scan that another placing of its walk has: one, or none, or the two
        of its second that nothing tells apart."""
        return [mine for mine in self.scans.get(when, ()) if one_scan(mine.one, scan.one)]

    def has_a_say(self, when: Moment, scan: Scan) -> bool:
        """Whether it says where a scan that another placing of its walk has was, or that it was
        nowhere."""
        if isinstance(when, datetime) and has_no_place(self.source, when):
            return True
        return bool(self.all_of(when, scan))

    @property
    def line(self) -> str:
        given = {"given_by": list(self.source.given_by)} if self.source.given_by else {}
        return one_line({**self.says, **given})

    def with_all_of(self, other: Placed) -> Placed:
        """This and the same placing of the same walk in another map, as one."""
        scans = dict(self.scans)
        for when, theirs in other.scans.items():
            ours = scans.get(when)
            scans[when] = theirs if ours is None else _each_once(ours, theirs)
        given = self.source.given_by + other.source.given_by  # each once in the end (`once_each`)
        return Placed(
            self.walk,
            replace(self.source, given_by=given),
            min(self.says, other.says, key=one_line),
            scans,
        )


def _each_once(ours: Sequence[Scan], theirs: Sequence[Scan]) -> Sequence[Scan]:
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


def _how_much(scan: Scan) -> tuple[int, str, str]:
    """Which of two lines says more of a scan: one with the channel of each network does, and an
    Enodia from before 0.9.0 wrote none."""
    return len(scan.meaning), scan.meaning, scan.line


def read_placed(path: str | Path, lines: Iterable[Row]) -> tuple[list[Placed], list[str]]:
    """The walks of a map as each of its sources has them, and the lines that are of none.

    One that is in it more than once in the same way, as after `cat`, is here as many times: each
    time that its scans go back in time, or to a cycle from before in one second, is another copy,
    and where they have no cycles, to one of that second that is somewhere else (`_is_again`).
    A fingerprint that does not say when it was, or of what walk, is here by itself.

    :param lines: those of the map, as they were read (`map_rows`).
    """
    said: list[tuple[Source, dict[str, Any]]] = []
    last: dict[str, int] = {}  # which of those was the last to go by each name
    rows: list[tuple[Scan, bool, int | None]] = []
    others: list[str] = []
    for line, found, listened in lines:
        if isinstance(found, Fingerprint):
            rows.append((Scan(line, found), listened, last.get(found.source)))
        elif found is None:
            others.append(line)
        elif found.schema > MAP_SCHEMA:
            raise MapError(
                f"{path}: a later Enodia made it, and says things in it that this one does not "
                "know. It takes that one to do this"
            )
        else:
            last[found.name] = len(said)
            says = line_says(line) or {}
            said.append((found, {key: says[key] for key in says if key != "given_by"}))
    copies: list[tuple[int | None, list[Scan]]] = []
    going: dict[object, tuple[list[Scan], tuple[datetime, int]]] = {}  # and the last of each
    for scan, listened, at in rows:
        at = last.get(scan.one.source) if at is None else at  # one that comes after its scans
        if at is not None and not listened:  # it listened on what is usual for that source
            scan = Scan(scan.line, replace(scan.one, swept=said[at][0].swept))
        one = scan.one
        if one.time is None or not walk_of(one.outing, None if at is None else said[at][0]):
            copies.append((at, [scan]))
            continue
        scans, latest = going.get((one.outing, one.source, at), ([], None))
        here = one.time, one.cycle or 0
        # Two of one second with no cycle, as every map had them up to 0.16.0, are two scans.
        if latest is None or here < latest or (here == latest and _is_again(scan, scans)):
            scans = []
            copies.append((at, scans))
        scans.append(scan)
        going[one.outing, one.source, at] = scans, here
    placed = [_copy(scans, None if at is None else said[at]) for at, scans in copies]
    # And what says of some scans that they have no place, and has a place for none itself.
    for at in set(range(len(said))) - {at for at, _ in copies}:
        source, says = said[at]
        if without_place(source):
            placed.append(Placed(walk_of("", source), source, says, {}))
    return placed, others


def _is_again(scan: Scan, before: Sequence[Scan]) -> bool:
    """Whether a scan is one that a copy of its walk has already, of the last second in it.

    By its cycle it is the last of them. With none it is one that heard the very same and is
    somewhere else, since nobody is in two places at once. Two scans of a second can hear the
    same, as in three of the 360 pairs that the outings of Dolores have, and those are in one
    place in the maps of each of the 35 versions there have been, by the clock and by the
    networks alike. Of a walk by two notebooks, with the second copy of it from the second on that
    the first one ended at, a map had that scan in both places.
    """
    one = scan.one
    if one.cycle:
        return True
    then = takewhile(lambda same: same.one.time == one.time, reversed(before))
    return bool(one.heard) and any(
        same.one.heard == one.heard and same.one.place.kept != one.place.kept for same in then
    )


def _copy(scans: Sequence[Scan], said: tuple[Source, dict[str, Any]] | None) -> Placed:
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
    moments: dict[Moment, list[Scan]] = {}
    for scan in scans:
        moments.setdefault(scan.moment if walk else scan.by_itself, []).append(scan)
    return Placed(walk, source, says, moments)


def _named(scan: Scan, source: Source) -> Scan:
    """A fingerprint that does not say which source it is of, as one of this."""
    one = replace(scan.one, source=source.name)
    return Scan(one_line(completed(scan.says, one, source.swept)), one)


def a_map(path: str | Path, lines: Iterable[Row]) -> tuple[list[Placed], list[str]]:
    """The walks of a map (`read_placed`), or an error where the file is something else. A log put
    into a map would be a map with a log at the end of it, and the lines of that in no order."""
    if kind_of(Path(path)) == "log":
        raise MapError(f"{path}: that is a log. --map-add LOG NOTEBOOK puts a walk in the map")
    placed, others = read_placed(path, lines)
    if not placed:
        raise MapError(f"{path}: there is no map in it")
    return placed, others


def each_scan(ways: Iterable[Placed]) -> list[tuple[Moment, Scan]]:
    return [(when, scan) for one in ways for when, scans in one.scans.items() for scan in scans]


def in_any(ways: Iterable[Placed], when: Moment, scan: Scan) -> tuple[Placed, Scan] | None:
    """A scan as the first of some placings of its walk that has it does, and which that is."""
    return next(((one, same) for one in ways for same in one.all_of(when, scan)), None)


class Otherwise(NamedTuple):
    """A scan that two maps have and not in the one place, or not under the one name."""

    had: Placed  # by which placing the one has it
    has: Placed  # and by which the other
    far: bool  # whether those are two places, and not one under two names
    metres: float | None  # how far apart they are, where there is a way to measure it


def placed_otherwise(ours: tuple[Placed, Scan], theirs: tuple[Placed, Scan]) -> Otherwise | None:
    """How a scan that is in two maps is not the same in both, or None where it is.

    One at a corner is at the end of a block or at the beginning of the next one, and with no
    coordinates only the name of that corner says that it is one place.
    """
    here, there = (scan.one.place.kept for _, scan in (ours, theirs))
    metres, alike = away_m(here, there), _called_alike(here, there)
    if metres is None and alike and here.key != there.key:
        metres = 0.0
    far = here != there and (metres is None or metres >= SAME_PLACE_M)
    if far or not alike:
        return Otherwise(ours[0], theirs[0], far, metres)
    return None


def _called_alike(here: Place, there: Place) -> bool:
    """Whether what is one place in two maps goes by the names of one block in both, or by that
    of the corner where one block ends and the next begins."""
    if here.key == there.key:
        return True
    one, other = here.corner(SAME_PLACE_M), there.corner(SAME_PLACE_M)
    return one is not None and other is not None and folded(one) == folded(other)


def how_many(placed: Iterable[Placed]) -> int:
    return sum(len(scans) for one in placed for scans in one.scans.values())


def prints_of(placed: Iterable[Placed]) -> list[Fingerprint]:
    return [scan.one for one in placed for scans in one.scans.values() for scan in scans]


def sources_of(placed: Iterable[Placed]) -> dict[str, Source]:
    return {one.source.name: one.source for one in placed}


# --- Each scan once ------------------------------------------------------------


def by_walk(placed: Iterable[Placed]) -> dict[str, list[Placed]]:
    walks: dict[str, list[Placed]] = {}
    for one in placed:
        walks.setdefault(one.walk, []).append(one)
    return walks


def once_each(placed: Iterable[Placed]) -> list[Placed]:
    """Some walks as however many maps have them, with each scan of each as the best of its
    placings has it and no other, and each of those saying everybody that the walk is from.

    One that is left without a scan stays where it says of some that they have no place, and no
    better one says so. With its line gone, a third map that has them would bring them back or
    not by which of the three was put in first.
    """
    same: dict[tuple[str, str], Placed] = {}
    for one in placed:
        key = one.walk, one.spelled
        same[key] = same[key].with_all_of(one) if key in same else one
    left = []
    for ways in by_walk(same.values()).values():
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


# --- The file ------------------------------------------------------------------


def in_lines(
    placed: Iterable[Placed], others: Iterable[str]
) -> tuple[list[str], list[Fingerprint]]:
    """Some walks as the lines of the one map that they make, and its fingerprints.

    The walks go by when they began, and the scans of each by when they were, so that it is the
    same map in whatever order they came. What is of no walk goes after them, and last the lines
    that say nothing to a map, which some other program left in one of these.
    """
    lines: list[str] = []
    prints: list[Fingerprint] = []
    walks = {
        walk: (min((when_of(when) for one in ways for when in one.moments), default=inf), ways)
        for walk, ways in by_walk(placed).items()
    }
    said: dict[str, Placed] = {}
    for _, (_, ways) in sorted(walks.items(), key=lambda each: (each[1][0], each[0])):
        ways.sort(key=lambda one: one.order)
        rows = [
            (when_of(scan.one.time), scan.one.cycle or 0, scan.line, at, scan.one)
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


def when_of(moment: datetime | None) -> float:
    return inf if moment is None else moment.timestamp()
