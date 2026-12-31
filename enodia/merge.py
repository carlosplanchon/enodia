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

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

from enodia.blame import called_short, filled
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
from enodia.same import Corners, as_one, notebook_of
from enodia.sources import (
    Source,
    file_called,
    in_place_of,
    precedence,
    replaced_to_json,
    times_over,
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
    # The two placings themselves, of the map and of the one that came, that have the most of the
    # scans that are otherwise, for whoever asks which of the two fits (`enodia.fits`).
    placings: tuple[Placed, Placed] | None = field(default=None, repr=False, compare=False)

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
        merged = []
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
            placed = once_each([*had, *(_instead(had, came) if instead else came)])
            outings, beside = _walks_now(had, placed)
            merged.append(
                MapMerged(
                    path,
                    walks_merged(had, came, placed),
                    streets_merged(had, [one for one in came if one.walk not in known]),
                    outings,
                    how_many(placed),
                    instead,
                    again,
                    beside,
                )
            )
            again = 0  # which is of the map as it was, and said once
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
    return merged


def _walks_now(
    had: Iterable[Placed], placed: Sequence[Placed]
) -> tuple[int, tuple[tuple[str, str], ...]]:
    """How many walks a map has, with each that two laptops recorded once (`enodia.same`), and
    which of those that it did not have before are one with one that it had."""
    called = {
        one.as_written.outing: one.outing for one in as_one(prints_of(placed), sources_of(placed))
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
    had: Iterable[Placed], came: Iterable[Placed], placed: Iterable[Placed]
) -> tuple[WalkMerged, ...]:
    """What became of each walk that came, given what the map had and what it has now."""
    before, after = by_walk(had), by_walk(placed)
    walks = []
    for walk, ways in by_walk(came).items():
        held, now = before.get(walk, ()), after[walk]
        scans = each_scan(now)
        if not scans:
            continue
        otherwise: list[Otherwise] = []  # each scan that both had and not in the one place
        # Each that only one of them has coordinates for, by whether that is the map, and whether
        # it has them now.
        only_one: dict[tuple[bool, bool], list[tuple[Placed, Placed]]] = {}
        as_it_came = came_in = 0
        for each in scans:
            ours, theirs = in_any(held, *each), in_any(ways, *each)
            came_in += ours is None
            if ours is None or theirs is None:
                continue
            found = placed_otherwise(ours, theirs)
            if found is not None:
                otherwise.append(found)
                as_it_came += each[1].one.place.kept == theirs[1].one.place.kept
            had_some, came_with, has_some = (
                scan.one.place.coordinates is not None for scan in (ours[1], theirs[1], each[1])
            )
            if had_some != came_with:
                only_one.setdefault((had_some, has_some), []).append((ours[0], theirs[0]))
        known = [one.metres for one in otherwise if one.far and one.metres is not None]
        located, lost, without = (
            only_one.get(each, []) for each in ((False, True), (True, False), (False, False))
        )
        some_of_each = 0 < as_it_came < len(otherwise)
        first = min((scan.one for _, scan in scans), key=lambda one: when_of(one.time))
        walks.append(
            WalkMerged(
                first.outing,
                first.time,
                walk in before,
                len(scans),
                came_in,
                sum(in_any(now, *each) is None for each in each_scan(held)),
                sum(in_any(now, *each) is None for each in each_scan(ways)),
                len(otherwise),
                sum(not one.far for one in otherwise),
                median(known) if known else None,
                as_it_came,
                len(located),
                len(lost),
                len(without),
                None if some_of_each else _the_most((one.had, one.has) for one in otherwise),
                _the_most(lost),
                _the_most(without),
                now[0].source.given_by,
                _the_two((one.had, one.has) for one in otherwise),
            )
        )
    return tuple(sorted(walks, key=lambda one: (when_of(one.began), one.outing)))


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


def streets_merged(had: Sequence[Placed], came: Sequence[Placed]) -> StreetsMerged:
    """What some walks that came have to do with the ones that a map had, street by street and
    corner by corner, or nothing where there is none of the one or of the other.

    With the corners as whoever reads the map finds them (`enodia.same`), and not by what each
    notebook calls them.
    """
    ours, theirs = prints_of(had), prints_of(came)
    if not ours or not theirs:  # and the corners of a whole map need not be looked for
        return StreetsMerged()
    corners = Corners([*ours, *theirs], {**sources_of(had), **sources_of(came)})
    down, went = (_down_each(map(corners.placed, prints)) for prints in (ours, theirs))
    both = down.keys() & went.keys()
    before, now = (
        {key for stretch in both for one in some[stretch] for key in one.keys}
        for some in (down, went)
    )
    renamed, far = _names_merged(corners, Corners(ours, sources_of(had)), theirs)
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
            other = {words for words in said | had if read_as(words) != read_as(corner.name)}
            renamed |= {(words, corner.name) for words in other}
        for words in () if had else said:
            there = named.get(folded(words))
            if there is not None and there.where is not None and corner.where is not None:
                far.add((words, corner.name, distance_metres(*there.where, *corner.where)))
    return tuple(sorted(renamed)), tuple(sorted(far))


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
    said += _on_the_ground(walk, path, instead)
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


def _on_the_ground(walk: WalkMerged, path: str, instead: bool) -> str:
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
            f"map{why(walk.without_by, False)}. --replace has them as {path} does."
        )
    return said


def _which_way(walk: WalkMerged, path: str, instead: bool) -> str:
    """In which of two places, or under which names, the map has the scans of a walk now, and
    why so."""
    where = "as" if walk.renamed == walk.elsewhere else "where"
    if walk.elsewhere_by is None:
        return (
            f"{walk.as_it_came} of them are {where} {path} has them now, and the rest {where} "
            "the map had them."
        )
    had, has = "the ones that the map had", f"the ones of {path}"
    if walk.as_it_came:
        now, others = f"They are {where} {path} has them now", had
    else:
        now, others = f"They stay {where} the map has them", has
    if instead:
        return f"{now}, in the place of {others}."
    why = why_those(walk.elsewhere_by, bool(walk.as_it_came), had, has)
    if why:
        return f"{now}: {why}."
    went_by = _went_by(*walk.elsewhere_by)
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


def some_of(lines: Iterable[str], indent: str = "    ") -> list[str]:
    """The first of some lines, and how many more there are."""
    every = list(lines)
    more = len(every) - NAMED
    return [f"{indent}{one}" for one in every[:NAMED]] + (
        [f"{indent}and {more} more"] if more > 0 else []
    )
