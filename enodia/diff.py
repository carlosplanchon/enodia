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

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from enodia.blame import called_short, during, filled, in_columns
from enodia.compare import listed
from enodia.corners import WalkChecked, check_map_corners
from enodia.fingerprint import Row, map_rows, namings, never_alike
from enodia.fits import (
    ANOTHER_TIME_S,
    CornerPair,
    CornersCompared,
    Fits,
    Stands,
    corners_compared,
    fits_told,
    only_one_says,
    stands_told,
)
from enodia.merge import (
    NAMED,
    NO_REASON,
    StreetsMerged,
    WalkMerged,
    Ways,
    some_of,
    streets_merged,
    walks_merged,
    why_those,
)
from enodia.netlog import counted, how_long, shown
from enodia.noted import CornerNoted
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
from enodia.same import as_one
from enodia.sources import FileRead, Placing, Source, file_called, spans, times_over

# What two are apart by for no reason but what a map leaves out goes unsaid up to here, in seconds
# or in metres.
AS_GOOD_AS_NONE = 1.5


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


def check_theirs(map_path: str | Path, other: str | Path) -> Iterator[WalkChecked]:
    """What there is to say of the corners of each walk that only the other of two maps has, by
    what every walk of the two heard (`check_map_corners`), before they are put together."""
    read: dict[str, Row] = {}
    ours, theirs = (
        once_each(a_map(path, map_rows(Path(path).read_bytes(), read))[0])
        for path in (map_path, other)
    )
    had = {one.walk for one in ours}
    new = [one for one in theirs if one.walk not in had]
    sources = sources_of([*ours, *new])
    known = as_one(prints_of([*ours, *new]), sources)
    only = {one.outing for one in prints_of(new)}
    return check_map_corners(known, sources, only=only) if only else iter(())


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
            corners = corners_compared(one, other, prints_of(rest)) if asked else None
            said = tuple(sorted(_said_otherwise(one.says, other.says)))
            placings.append(PlacingsCompared(one.source, other.source, len(both), said, corners))
    known = [one for one in metres if one is not None]
    every_kind = sum(apart.values(), Counter())
    put = [(None, {walk: ours}), (None, {walk: theirs})]
    would = walks_merged(put, 1, [one for one in merged if one.walk == walk])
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
        only_one_says(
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

    def stood(stands: Sequence[Stands | None]) -> None:
        if said := stands_told(stands, that):
            lines.append(filled(said, "    "))

    if corners.late:
        many = len(corners.late)
        were = "was" if many == 1 else "were"
        told(f"{of_both(many)} {were} noted at two times:", _late_rows(corners, that))
        lines.append(filled(fits_told(corners, that), "    "))
    if corners.moved:
        away = sorted(corners.moved, key=lambda one: -(one.apart_m or 0.0))
        told(
            f"{of_both(len(away))} {_is(len(away))} in two places:",
            some_of((f"{shown(one.ours.name)}, {_apart(one)}" for one in away), "      "),
        )
        stood(corners.stands[: len(away)])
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
        stood(corners.stands[len(corners.moved) :])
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
