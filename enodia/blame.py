"""What a map says something from: which outings, which scans of theirs, and where they are written.

A map answers with a place and how well it matched, and what put that place there was three
files back: the lines of a log, the two lines of a notebook they were between, on a day that
somebody walked down that street. When an answer was wrong there was nothing to do about it
but to walk everything again. This goes from the answer back to those lines (`blame_answer`),
and from a street to every time somebody went down it (`blame_stretches`), and says of the
whole map which of its streets rest on one outing alone, or on an old one (`blame_map`).

Two words are kept apart in here. An outing is a walk with its log and its notebook, or with
one of each for every laptop that went along. A pass is one time that it went down a stretch,
which is what the matching has speak once (`Look`), however many of them recorded it.

The corners go by the names that the whole map has for them (`enodia.same`), and where a
notebook has a stretch as another, or as part of a longer one, that is told beside its lines.

Nothing is guessed. A map says of each fingerprint which source it is of and which cycle of it,
the source says what its log and its notebook were, to the last bit, and a file is one of those
if it says the same. One that has changed since is said to have, and a scan is only looked for
in it by its cycle and its time together. Where a map says nothing of where a walk came from,
`--map-upgrade` is what finds it out, and this says so. It is by what each file was as well that
it is known which dataset has it, and which version of that (`kept_in`).
"""

from __future__ import annotations

import re
import textwrap
from collections import deque
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cached_property
from math import inf, isclose
from pathlib import Path
from statistics import fmean

from enodia.compare import listed, recorded_with
from enodia.dataset import Datasets, Revision, numbers
from enodia.fingerprint import (
    LOOK_BACK,
    SIMILARITY_FLOOR,
    Fingerprint,
    InView,
    Levels,
    Location,
    Look,
    Place,
    Rest,
    format_location,
    how_near,
    located,
    looks_at,
    outing_token,
)
from enodia.geocode import Crossing, read_crossings
from enodia.netlog import LogRecord, SeenNetwork, counted, outing_shown, shown
from enodia.reconcile import distance_metres, folded, is_stop, named
from enodia.replay import AsRecorded, Moment, Rerun, RunCheckError, Ways, in_words
from enodia.same import by_the_corners_of_others, length_of, one_again
from enodia.sources import Source, by_what, file_called, times_over
from enodia.streets import east_north
from enodia.upgrade import Files, from_here

# A scan of a walk, by its cycle and by when it was: the first is None in a log from before
# cycles were counted.
Scan = tuple[int | None, datetime | None]
# From a line of a file to another, counted from one, as an editor and `sed -n` count them.
Lines = tuple[int, int]
WORD = re.compile(r"\w+")
# Less than this of where an answer is along its stretch is not worth a word.
LEAST_SHARE = 0.01
# An answer is of this many outings by name, the ones with the most part in it, and of so many
# others. A street that somebody goes down every day has a hundred of them, each with a hundredth
# of the answer, and what it would be without one takes as long to find out as the answer did.
NAMED = 5
# Two answers nearer than this are one, to whoever is told them to the metre.
SAME_PLACE_M = 0.5
# What a dataset has of the files that a walk came from (`Source.files`), and what it has in the
# place of one of them.
HAS = {"log": "log", "notebook": "notebook", "streets": "streets", "gps": "GPS track"}
ANOTHER = {"notebook": "another notebook", "streets": "other streets", "gps": "another GPS track"}


# --- Where a walk is written ---------------------------------------------------


def lines_of_scans(records: Iterable[LogRecord]) -> dict[Scan, Lines]:
    """The lines of its log that each scan of a walk is on: one for each card there was."""
    together: dict[object, list[LogRecord]] = {}
    for one in records:
        if one.is_scan and one.time is not None and one.line is not None:
            together.setdefault(one.time if one.cycle is None else one.cycle, []).append(one)
    found = {}
    for cards in together.values():
        lines = [one.line for one in cards if one.line is not None]
        # As a cycle is put together from its cards (`merged_scans`), which is at the first.
        first = min(one.time for one in cards if one.time is not None)
        found[cards[0].cycle, first] = min(lines), max(lines)
    return found


@dataclass(frozen=True)
class Written:
    """Where one walk of a map is written, as far as its files are at hand."""

    log: Path | None = None
    notebook: Path | None = None
    # Whether each still says what it said when the walk went into the map.
    same_log: bool = True
    same_notebook: bool = True
    scans: Mapping[Scan, Lines] = field(default_factory=dict)
    crossings: Sequence[Crossing] = ()

    @classmethod
    def of(cls, source: Source, files: Files) -> Written:
        """The files of a source, out of those there are."""
        log, notebook = files.log_of(source), files.notebook_of(source)
        crossings: list[Crossing] = []
        if notebook is not None:
            with suppress(OSError, ValueError):  # one that has changed, and is no notebook now
                crossings = read_crossings(notebook[0])
        return cls(
            None if log is None else log[0],
            None if notebook is None else notebook[0],
            log is None or log[2],
            notebook is None or notebook[1],
            {} if log is None else lines_of_scans(log[1]),
            crossings,
        )

    def line_of(self, one: Fingerprint) -> Lines | None:
        """The lines of the log that a fingerprint was, or None where they are not at hand."""
        return self.scans.get((one.cycle, one.time))

    def filled_from(self, one: Fingerprint) -> tuple[int, Lines] | None:
        """How many networks of a fingerprint a scan before its own heard, on channels that its
        own did not sweep, and from which line to which those scans are."""
        if self.line_of(one) is None:
            return None  # a cycle of that number in another log is another cycle
        cycles = [
            network.cycle
            for network in one.networks
            if network.identified and network.cycle is not None
        ]
        lines = [self._by_cycle[cycle] for cycle in cycles if cycle in self._by_cycle]
        if not lines:
            return None
        return len(cycles), (min(first for first, _ in lines), max(last for _, last in lines))

    @cached_property
    def _by_cycle(self) -> Mapping[int | None, Lines]:
        return {cycle: lines for (cycle, _), lines in self.scans.items()}

    def between(self, one: Fingerprint) -> tuple[Crossing, Crossing] | None:
        """The two crossings of the notebook that a fingerprint was placed between, in the order
        they were walked, or None where the notebook is not at hand or has others there now."""
        one = one.as_written
        _, _, segment = one.walk.rpartition("#")
        at = int(segment) if segment.isascii() and segment.isdecimal() else len(self.crossings)
        if at + 1 >= len(self.crossings):
            return None
        ends = self.crossings[at], self.crossings[at + 1]
        names = {folded(end.name) for end in ends}
        return ends if names == set(one.place.key) else None


# --- Which datasets have it ----------------------------------------------------


@dataclass(frozen=True)
class Kept:
    """What a dataset has of the files that a walk of a map came from, and in which versions."""

    versions: tuple[Revision, ...]  # the ones that have just these, from the first to the last
    files: tuple[str, ...]  # each by what it was to the walk (`Source.files`)
    # What it has another of, where it is a dataset of that very walk: a notebook, as a rule,
    # since that is what is put right in a later version.
    others: tuple[str, ...] = ()

    @property
    def dataset(self) -> str:
        return self.versions[0].dataset

    @property
    def newest(self) -> tuple[int, ...]:
        """The last of its versions, as `numbers` has it."""
        return numbers(self.versions[-1].version)


def kept_in(files: Mapping[str, str | None], datasets: Datasets) -> tuple[Kept, ...]:
    """Which datasets have some files, each given by its SHA-256, and in which of their versions.

    The datasets of a walk are the ones that have its log. Of each of them it is told which
    version has the most of the other files, and what the last one at hand has, where that is
    not the same. A corner is put right in a new version, and the map still has the walk by the
    notebook of the one before.

    What none of those has, as the streets that all the walks of a town are placed along, is told
    of one dataset that has it. With each walk of a year in a dataset, all of them have it.
    """
    every = _each_that_has(files, datasets)
    of_the_walk: dict[str, list[Kept]] = {}
    for one in every:
        if "log" in one.files:
            of_the_walk.setdefault(one.dataset, []).append(one)
    told: list[Kept] = []
    left = set(files)
    for versions in of_the_walk.values():
        last = max(versions, key=lambda one: one.newest)
        some = []
        for at, one in enumerate(versions):
            if at == 0 or one is last or left.intersection(one.files):
                some.append(one)
                left.difference_update(one.files)
        told += sorted(some, key=lambda one: one.newest)
    for one in every:
        if left.intersection(one.files):
            told.append(one)
            left.difference_update(one.files)
    return tuple(told)


def _each_that_has(files: Mapping[str, str | None], datasets: Datasets) -> list[Kept]:
    """Every dataset that has any of some files, the versions of it that have the same ones
    together: those with the most of them first, and of one dataset the later ones."""
    known = {what: sha256 for what, sha256 in files.items() if sha256 is not None}
    alike: dict[tuple[str, tuple[str, ...], tuple[str, ...]], list[Revision]] = {}
    for one in datasets.found:
        has = tuple(what for what, sha256 in known.items() if one.file_of(sha256) is not None)
        if has:
            others = [what for what in known if what not in has and one.has_a(what)]
            # The log and the notebook of another walk are no others of the ones of this.
            told_by = one.dataset, has, tuple(others) if "log" in has else ()
            alike.setdefault(told_by, []).append(one)
    every = [
        Kept(tuple(sorted(some, key=lambda one: numbers(one.version))), has, others)
        for (_, has, others), some in alike.items()
    ]
    every.sort(key=lambda one: one.newest, reverse=True)
    return sorted(every, key=lambda one: (-len(one.files), one.dataset))


@dataclass(frozen=True)
class MapPass:
    """One time that an outing went down a stretch, or the part of it that heard a scan best."""

    fingerprints: tuple[Fingerprint, ...]  # in the order they were taken
    written: Written = field(default_factory=Written, compare=False, repr=False)

    @property
    def outing(self) -> str:
        return self.fingerprints[0].outing

    @property
    def recorded_as(self) -> str:
        """The outing as the log that this is out of has it, of the ones that recorded it."""
        return self.fingerprints[0].as_written.outing

    @property
    def walk(self) -> object:
        """Which time down the stretch it is: the same for each of the laptops that recorded it."""
        return self.fingerprints[0].walk or id(self.fingerprints[0])

    @property
    def called(self) -> Place:
        """Where the first of it is as its own notebook has it."""
        return self.fingerprints[0].as_written.place

    @property
    def place(self) -> Place:
        """Where the first of it is, which is on the stretch that all of it is on."""
        return self.fingerprints[0].place

    @property
    def began(self) -> datetime | None:
        return self.fingerprints[0].time

    @property
    def ended(self) -> datetime | None:
        return self.fingerprints[-1].time

    @property
    def lines(self) -> Lines | None:
        """From which line of its log to which it is, or None where that is not at hand."""
        there = [lines for one in self.fingerprints if (lines := self.written.line_of(one))]
        return (min(low for low, _ in there), max(high for _, high in there)) if there else None

    @property
    def between(self) -> Lines | None:
        """The lines of the notebook that have its two crossings, or None likewise."""
        ends = self.written.between(self.fingerprints[0])
        return None if ends is None else (ends[0].line, ends[1].line)

    @property
    def came_from(self) -> str | None:
        """The end of the stretch that it went down it from, where there is a way to tell.

        By the notebook, or by where its first scan and its last are: a single scan with no
        notebook is a pass that nobody can say the way of, and so is a stop.
        """
        place = self.place
        if is_stop(*place.stretch):
            return None
        ends = self.written.between(self.fingerprints[0])
        if ends is not None and self.called.key == place.key:
            return ends[0].name
        first, last = place.fraction, self.fingerprints[-1].place.fraction
        if first == last:
            return None
        return place.name_from if first < last else place.name_to


@dataclass(frozen=True)
class MapStretch:
    """One stretch of a map, and every time that somebody went down it."""

    passes: tuple[MapPass, ...]  # in the order they were made

    @property
    def place(self) -> Place:
        return self.passes[0].place

    @property
    def outings(self) -> tuple[str, ...]:
        """Which outings have been down it, in the order that they first were."""
        return tuple(dict.fromkeys(one.outing for one in self.passes))

    @property
    def fingerprints(self) -> int:
        return sum(len(one.fingerprints) for one in self.passes)

    @property
    def times(self) -> int:
        """How many times somebody went down it, by however many laptops each was recorded."""
        return len({one.walk for one in self.passes})

    @property
    def last(self) -> datetime | None:
        """When somebody was last down it."""
        return max((one.ended for one in self.passes if one.ended is not None), default=None)

    @property
    def length_m(self) -> float | None:
        """How long it is, by the notebooks that say (`enodia.same.length_of`)."""
        return length_of(one for each in self.passes for one in each.fingerprints)

    @property
    def middle(self) -> tuple[float, float] | None:
        """About where it is, or None where the map has no coordinates for it."""
        places = [one.place.coordinates for each in self.passes for one in each.fingerprints]
        known = [where for where in places if where is not None]
        return (fmean(lat for lat, _ in known), fmean(lon for _, lon in known)) if known else None


@dataclass(frozen=True)
class MapOuting:
    """One outing of a map: what the map has of it, and where that came from."""

    name: str
    fingerprints: int
    passes: int
    stretches: int
    alone: int  # how many of those no other outing has been down
    began: datetime | None
    ended: datetime | None
    # One for each way it was placed, which is one for each laptop that recorded it, or none
    # where the map does not say.
    sources: tuple[Source, ...] = ()
    written: Mapping[str, Written] = field(default_factory=dict, compare=False, repr=False)
    # What it is called by each of the logs that recorded it.
    recorded_as: tuple[str, ...] = ()
    # Which of the datasets at hand have the files of each of its sources, by the name of that.
    kept: Mapping[str, tuple[Kept, ...]] = field(default_factory=dict, compare=False, repr=False)
    # How many of its stretches its own notebooks have no coordinates for, and how many of those are
    # where other notebooks have their corners (`enodia.same.by_the_corners_of_others`).
    unsaid: int = 0
    by_others: int = 0

    @property
    def logs(self) -> tuple[str, ...]:
        """The names its logs gave themselves (`called_short`): one, but for a walk that two
        laptops went along on. One that went in by a notebook for each half has one log."""
        return tuple(dict.fromkeys(map(called_short, self.recorded_as or (self.name,))))

    @property
    def called(self) -> str:
        """It by the names of its logs, for a person to read."""
        return listed(self.logs)


@dataclass(frozen=True)
class MapBlame:
    """What a map is made of, or some of its stretches are."""

    outings: tuple[MapOuting, ...]  # in the order they were walked
    stretches: tuple[MapStretch, ...]
    kept: tuple[Kept, ...] = ()  # which dataset has this very map


# --- A map, and its streets ----------------------------------------------------


def _when(one: Fingerprint) -> float:
    return inf if one.time is None else one.time.timestamp()


def _passes(fingerprints: Iterable[Fingerprint]) -> list[MapPass]:
    """Every pass of a map, in the order they were made.

    What was one time down a stretch is one walk to the map (`Fingerprint.walk`). The same
    one placed twice, as in two maps put together where both have it, is two of these: each
    of the two is a source of its own. So is one that two laptops recorded, each with lines
    of a log of its own (`MapStretch.times` has it once).
    """
    found: dict[object, list[Fingerprint]] = {}
    for one in fingerprints:
        recording = one.walk or id(one), one.as_written.walk, one.source, one.place.key
        found.setdefault(recording, []).append(one)
    passes = [MapPass(tuple(sorted(each, key=_when))) for each in found.values()]
    return sorted(passes, key=lambda each: _when(each.fingerprints[0]))


def _stretches(passes: Iterable[MapPass]) -> list[MapStretch]:
    found: dict[tuple[str, str], list[MapPass]] = {}
    for one in passes:
        found.setdefault(one.place.key, []).append(one)
    return [MapStretch(tuple(each)) for each in found.values()]


def _outings(
    passes: Iterable[MapPass],
    sources: Mapping[str, Source],
    datasets: Datasets,
    written: Mapping[str, Written] | None = None,
) -> tuple[MapOuting, ...]:
    """The outings that some passes are of, in the order they were walked."""
    held: dict[str, list[MapPass]] = {}
    been: dict[tuple[str, str], set[str]] = {}
    for one in passes:
        held.setdefault(one.outing, []).append(one)
        been.setdefault(one.place.key, set()).add(one.outing)
    found = []
    for name, own in held.items():
        times = [each.time for one in own for each in one.fingerprints if each.time is not None]
        # A stop is where nobody went anywhere, and is no pass down anything.
        walked = [one for one in own if not is_stop(*one.place.key)]
        stretches = {one.place.key for one in walked}
        of_it = dict.fromkeys(one.fingerprints[0].source for one in own)
        said = [sources[each] for each in of_it if each in sources]
        found.append(
            MapOuting(
                name,
                sum(len(one.fingerprints) for one in own),
                len({one.walk for one in walked}),
                len(stretches),
                sum(been[key] == {name} for key in stretches),
                min(times, default=None),
                max(times, default=None),
                tuple(said),
                {each: written[each] for each in of_it if each in written} if written else {},
                tuple(sorted({one.recorded_as for one in own})),
                {
                    each.name: kept_in(
                        {what: read.sha256 for what, read in each.files.items()}, datasets
                    )
                    for each in said
                },
                *by_the_corners_of_others(each for one in walked for each in one.fingerprints),
            )
        )
    return tuple(sorted(found, key=lambda one: inf if one.began is None else one.began.timestamp()))


def _by_need(one: MapStretch) -> tuple[object, ...]:
    """What puts first the stretches that it would do the most for to be walked again: those
    that the fewest outings have been down, of them the ones where that was longest ago, and
    of the ones of a day those with the fewest passes, which are all there is to tell the
    stretches of a map of one outing apart."""
    last = one.last
    when = ("", 0.0) if last is None else (last.date().isoformat(), last.timestamp())
    return len(one.outings), when[0], one.times, when[1]


def blame_map(
    fingerprints: Sequence[Fingerprint],
    sources: Mapping[str, Source],
    datasets: Datasets | None = None,
    sealed: str | None = None,
) -> MapBlame:
    """What a map is made of: its outings, and its stretches with the ones that rest on the
    fewest of them first, and on the oldest.

    A stop (`is_stop`) is no stretch that anybody can walk again, and is not among them.

    With the `datasets` at hand it is told which of them have the files that each outing came
    from, and by `sealed`, which is the SHA-256 of the map (`map_as_read`), which has the map.
    """
    passes = _passes(fingerprints)
    stretches = [one for one in _stretches(passes) if not is_stop(*one.place.key)]
    datasets = Datasets() if datasets is None else datasets
    return MapBlame(
        _outings(passes, sources, datasets),
        tuple(sorted(stretches, key=_by_need)),
        kept_in({"map": sealed}, datasets),
    )


def called(place: Place, words: str) -> tuple[bool, bool]:
    """Whether what somebody wrote is the street of a stretch, and whether it is the stretch.

    Each word has to begin one of those of the name, whatever its case and its accents, so
    that a street can be written as it is said and cut short. The street is what the names of
    its two marks have in common (`named`), and the stretch both of them, which is how one
    block is told from the others of its street, and the streets of a corner from the rest.
    """
    wanted = WORD.findall(folded(words))
    street, _, _ = named(*place.stretch)

    def begins(name: str) -> bool:
        there = WORD.findall(folded(name))
        return bool(wanted) and all(any(one.startswith(word) for one in there) for word in wanted)

    return begins(street), begins(" ".join(place.stretch))


def streets_called(places: Iterable[Place], words: str) -> frozenset[tuple[str, str]]:
    """Which stretches somebody calls by these words, of the ones that some places are on: those
    of a street, with the stops at its corners, or where no street is called that, those with
    the words between their two marks."""
    asked = {key: called(one, words) for key, one in {one.key: one for one in places}.items()}
    by_street = any(street for street, _ in asked.values())
    return frozenset(key for key, said in asked.items() if said[0 if by_street else 1])


def blame_stretches(
    fingerprints: Sequence[Fingerprint],
    sources: Mapping[str, Source],
    words: str,
    files: Files,
) -> MapBlame:
    """The stretches of a map that somebody calls by these words, each with every pass down it:
    when it was, and which lines of its log and of its notebook it is.

    A street, with all of its blocks, or where no street is called that, the stretches with
    those words between their two marks. None, where there is nothing of the kind in the map.
    """
    passes = _passes(fingerprints)
    stretches = streets_called((one.place for one in passes), words)
    wanted = [one for one in passes if one.place.key in stretches]
    written = {
        source: Written.of(sources[source], files)
        for source in dict.fromkeys(one.fingerprints[0].source for one in wanted)
        if source in sources and not sources[source].says_nothing
    }
    told = [
        replace(one, written=written.get(one.fingerprints[0].source, Written())) for one in wanted
    ]
    been = {one.outing for one in told}
    # Down a street from one end to the other, where there are coordinates to do it by.
    return MapBlame(
        tuple(
            one for one in _outings(passes, sources, files.datasets, written) if one.name in been
        ),
        tuple(_down_the_street(_stretches(told))),
    )


def _down_the_street(stretches: Iterable[MapStretch]) -> list[MapStretch]:
    """The stretches street by street, those of each in the order that somebody going down it
    comes to them, or as they were first walked where the map has no coordinates."""
    streets: dict[str, list[MapStretch]] = {}
    for one in stretches:
        streets.setdefault(folded(named(*one.place.stretch)[0]), []).append(one)
    found = []
    for _, blocks in sorted(streets.items()):
        middles = [middle for one in blocks if (middle := one.middle) is not None]
        if len(middles) == len(blocks):
            lats, lons = [lat for lat, _ in middles], [lon for _, lon in middles]
            east, north = east_north((min(lats), min(lons)), (max(lats), max(lons)))
            way = lons if east > north else lats
            blocks = [blocks[at] for at in sorted(range(len(blocks)), key=way.__getitem__)]
        found += blocks
    return found


def away_m(here: Place, there: Place) -> float | None:
    """How far apart two places of a map are, in a straight line, or along the stretch where
    the map has no coordinates for them. None where nothing says how long that is, which it is
    enough for either of the two to say."""
    one, other = here.coordinates, there.coordinates
    if one is not None and other is not None:
        return distance_metres(*one, *other)
    if here.key != there.key:
        return None
    return (there if here.length_m is None else here).metres(abs(here.fraction - there.fraction))


# --- An answer -----------------------------------------------------------------


@dataclass(frozen=True)
class Witness:
    """A pass that heard something like a scan, by the part of it that is the most like it."""

    alike: float  # the mean of them, which is what the matching goes by (`Look`)
    part: MapPass
    each: tuple[float, ...]  # and how alike each scan of that part is


@dataclass(frozen=True)
class Without:
    """An answer as it would have been had one outing never been added to the map."""

    outing: str
    found: Location | None
    away_m: float | None  # how far that is from the answer there is, where it can be measured


@dataclass(frozen=True)
class AnswerBlame:
    """What an answer rests on.

    `there` are the passes that heard the same as the scan on the stretch of the answer, the
    best first, and `elsewhere` the ones that did on some other. With no answer none was
    enough like the scan, and `elsewhere` are the ones that were the nearest to it.

    `shares` is how much of where on that stretch it is comes from each outing, the most
    first, by the levels (`by_levels`) or else by how well each of `there` matched. `without`
    has the ones of those with the most of it, and the ones that `there` are passes of.
    """

    found: Location | None
    there: tuple[Witness, ...]
    elsewhere: tuple[Witness, ...]
    shares: tuple[tuple[str, float], ...]
    by_levels: bool
    without: tuple[Without, ...]
    outings: tuple[MapOuting, ...]  # the ones that any of it is of


def blame_answer(
    fingerprints: Sequence[Fingerprint],
    sources: Mapping[str, Source],
    scans: Sequence[Iterable[SeenNetwork]],
    files: Files,
    *,
    sequence: str = "tie",
    by_signal: bool = False,
    by_rarity: bool = True,
    along: str = "levels",
) -> AnswerBlame:
    """What an answer of a map rests on: the one that the last of `scans` is given, with the
    ones before it having a say (`located`, which takes the same ways of going about it).

    Every number here is of the very sums that the answer came out of. The passes are the
    looks that chose the stretch. The share of an outing is its part of the fit that chose the
    point of it (`Levels.shares`). And what the answer would have been without an outing is
    asked of the map with it taken out, since how much it counts for and how much it changes
    are two things: where two outings say the same, either can go.
    """
    *_, scan = scans
    fingerprints = one_again(fingerprints)

    def answer(known: Sequence[Fingerprint]) -> Location | None:
        return located(known, scans, sequence, by_signal, by_rarity, along)

    found = answer(fingerprints)
    # With no answer, the ones that were nearest to being one, however far that is.
    floor = SIMILARITY_FLOOR if found is not None else 0.0
    looks = looks_at(fingerprints, scan, by_signal, floor=floor, by_rarity=by_rarity)
    key = None if found is None else found.place.key
    shares: dict[str, float] = {}
    by_levels = found is not None and found.rssi_cosine is not None
    if found is not None and by_levels:
        for part, one in Levels.of(fingerprints, by_rarity).shares(found.place, scan):
            shares[one.outing] = shares.get(one.outing, 0.0) + part
    else:
        for look in looks:
            if look.place.key == key:
                shares[look.outing] = shares.get(look.outing, 0.0) + look.score
    # An outing that takes from the fit more than it gives has no part in it.
    total = sum(share for share in shares.values() if share > 0.0)
    counts = sorted(
        ((outing, share / total) for outing, share in shares.items() if share > 0.0),
        key=lambda each: -each[1],
    )
    had_a_say = [outing for outing, _ in _worth_a_name(counts)]
    had_a_say += [look.outing for look in looks if look.place.key == key]
    without = []
    for outing in dict.fromkeys(had_a_say) if found is not None else ():
        left = [one for one in fingerprints if one.outing != outing]
        if not left:
            break  # it is the only one, and there is no map without it to ask
        rest = Rest.of(fingerprints, left)
        other = rest.told(answer(rest))
        away = None if found is None or other is None else away_m(found.place, other.place)
        without.append(Without(outing, other, away))
    mentioned = {*had_a_say, *(look.outing for look in looks)}
    passes = _passes(one for one in fingerprints if one.outing in mentioned)
    written = {
        name: Written.of(sources[name], files)
        for name in dict.fromkeys(one.fingerprints[0].source for one in passes)
        if name in sources and not sources[name].says_nothing
    }
    witnesses = [_witness(look, written) for look in looks]
    return AnswerBlame(
        found,
        tuple(one for one in witnesses if one.part.place.key == key),
        tuple(one for one in witnesses if one.part.place.key != key),
        tuple(counts),
        by_levels,
        tuple(without),
        _outings(passes, sources, files.datasets, written),
    )


def _worth_a_name(shares: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    """The outings that an answer is said to be of by their names, out of all that have a part in
    it, the most first: the first of them always, and the next where they have enough of it."""
    return [each for at, each in enumerate(shares[:NAMED]) if at == 0 or each[1] >= LEAST_SHARE]


def _witness(look: Look, written: Mapping[str, Written]) -> Witness:
    prints = tuple(one for _, one in look.scans)
    part = MapPass(prints, written.get(prints[0].source, Written()))
    return Witness(look.score, part, tuple(alike for alike, _ in look.scans))


@dataclass(frozen=True)
class RunAnswer:
    """What a run had to say after one of its scans, and what there is to ask of that.

    `scans` are the one that gave the answer and the ones before it that had a say, as they
    were set against the map: what `blame_answer` takes. While an answer is held over scans
    that match nothing, the one that gave it is an earlier one than the scan asked about.
    There are none where no card could scan.
    """

    at: int  # which of the cycles of the run, from nought
    gave: int  # and which of them gave the answer
    moment: Moment
    scans: tuple[InView, ...]
    # Of a run gone through as its log has it (`AsRecorded`): from which cycle on it went about
    # its answers as it did at that one, how that was, and whether the map is another by now.
    went: tuple[int, Ways] | None = None
    changed: bool = False


def answer_in_run(rerun: Rerun, at: int) -> RunAnswer:
    """A walk gone through again as far as one of its cycles, and what the run says after it."""
    lately: deque[InView] = deque(maxlen=LOOK_BACK + 1)
    gave = at
    scans: tuple[InView, ...] = ()
    for index, moment in enumerate(rerun.moments()):
        if moment.look is None:
            gave, scans = index, ()
        else:
            lately.append(moment.look)
            if moment.found is not None or moment.shown is None:
                gave, scans = index, tuple(lately)
        if index == at:
            # As it did at this one, and not at the one that gave the answer. A run that takes
            # over is handed the scans before, and what it holds is what it made of them itself.
            went = rerun.went_by(at) if isinstance(rerun.ways, AsRecorded) else None
            return RunAnswer(at, gave, moment, scans, went, bool(rerun.changed))
    raise RunCheckError(f"the run has no scan {at + 1}")


# --- For a person to read ------------------------------------------------------

WIDE = 90  # columns, for what is a sentence: a table takes what it takes


def filled(said: str, indent: str = "") -> str:
    """A sentence in lines, with every name in it in one piece and no metres at the start of a
    line, away from how many they are."""
    return textwrap.fill(
        re.sub(r"(?<=\d) (?=m\b)", "\N{NO-BREAK SPACE}", said),
        WIDE,
        initial_indent=indent,
        subsequent_indent=indent,
        break_long_words=False,
        break_on_hyphens=False,
    ).replace("\N{NO-BREAK SPACE}", " ")


def in_columns(rows: Sequence[Sequence[str]], right: Collection[int]) -> list[str]:
    """Rows as lines, the first of them the headings: each column as wide as what is in it, the
    `right` ones to the right, and none of those that have nothing under their heading."""
    there = [at for at, _ in enumerate(rows[0]) if any(row[at] for row in rows[1:])]
    wide = {at: max(len(row[at]) for row in rows) for at in there}
    return [
        "  "
        + "  ".join(
            row[at].rjust(wide[at]) if at in right else row[at].ljust(wide[at]) for at in there
        ).rstrip()
        for row in rows
    ]


def called_short(outing: str) -> str:
    """An outing as a row of a table has it: by the name the walk gave itself, or by when it
    was where it gave itself none. `--outing` takes the first."""
    return outing_shown(outing_token(outing) or outing) or "unnamed"


def stretch_called(place: Place) -> str:
    """A stretch by its street and the two that cross it, or by its two marks where they are
    no two corners of one street."""
    street, start, end = map(shown, named(*place.stretch))
    if not end:
        return f'a stop at "{street}"'
    return f"{street}, {start} to {end}" if street else f'"{start}" to "{end}"'


def _span(lines: Lines | None) -> str:
    if lines is None:
        return ""
    first, last = lines
    return f"{first}" if first == last else f"{first}-{last}"


def during(began: datetime | None, ended: datetime | None) -> str:
    if began is None or ended is None:
        return "nobody knows when"
    said = f"{began:%Y-%m-%d %H:%M:%S}"
    if f"{ended:%Y-%m-%d %H:%M:%S}" == said:
        return said
    return f"{said} to {ended:{'%H:%M:%S' if ended.date() == began.date() else '%m-%d %H:%M:%S'}}"


def by_whom(sources: Iterable[Source]) -> str:
    """Who walked, as they said themselves when they set out, and who the walk is from, as whoever
    put it in the map did, or nothing where nobody said."""
    every = list(sources)
    each = (
        ("walked", {who for one in every for who in one.walkers}),
        ("given", {who for one in every for who in one.given_by}),
    )
    return ", ".join(f"{how} by {listed(sorted(map(shown, who)))}" for how, who in each if who)


def _corner_left(one: MapPass) -> str:
    """The street that a pass came from, or the mark where that is no corner of its street."""
    mark = one.came_from
    if mark is None:
        return ""
    street, start, end = named(*one.place.stretch)
    if not street:
        return shown(mark)
    return shown(start if folded(mark) == one.place.key[0] else end)


def _source_said(source: Source, written: Written | None, kept: Iterable[Kept]) -> list[str]:
    """Where an outing came from, a file to a line, which datasets have those, and what else its
    source says of it."""
    placed, rows, told = source.placed, [], []
    if not source.says_nothing:
        rows = [*_files_said(source, written), *map(_dataset_said, kept)]
        told.append(
            "how it was placed is not known" if placed is None else f"placed {by_what(placed)}"
        )
    if source.replaced is not None:
        told.append(f"put right {times_over(source.replaced.times)} since a map first had it")
    made = recorded_with(source.captures)
    if made is not None:
        told.append(f"recorded with {made}")
    if source.pseudonyms:
        told.append(f"its access points go by names made with {shown(source.pseudonyms)}")
    return rows + [filled(one, "    ") for one in told]


def _files_said(source: Source, written: Written | None) -> list[str]:
    """The log and the notebook of an outing, and what there is to know of each before going by
    what it says: that it is not where it was looked for, or has changed since."""
    log = source.log, None if written is None else written.log, written is None or written.same_log
    files = [("log", *log)]
    placed = source.placed
    if placed is not None:
        notebook = None if written is None else written.notebook
        files.append(
            ("notebook", placed.notebook, notebook, written is None or written.same_notebook)
        )
    rows = []
    for what, read, path, same in files:
        said = file_called(read) if path is None else from_here(path)
        if written is not None and path is None:
            said += ", not found"
        elif not same:
            said += ", which has changed since"
        rows.append(f"    {what:<8}  {said}")
    return rows


def _dataset_said(kept: Kept) -> str:
    """What a dataset has of the files of an outing, and where it is."""
    has = [HAS[what] for what in kept.files] + [ANOTHER[what] for what in kept.others]
    return f"    {'dataset':<8}  {_named(kept)}: {listed(has)}, {_kept_where(kept)}"


def _named(kept: Kept) -> str:
    """A dataset by its name and its versions."""
    versions = dict.fromkeys(one.version for one in kept.versions)
    return f"{kept.dataset} {listed(list(versions))}"


def _kept_where(kept: Kept) -> str:
    """The folder of each version of a dataset, from the one that somebody is in."""
    there = [from_here(one.folder) for one in kept.versions]
    return listed(["here" if path == "." else f"in {path}" for path in there])


def with_no_coordinates(unsaid: int, by_others: int, whose: str) -> str:
    """Where a map has the stretches that a notebook has no coordinates for, given how many those
    are, how many of them are where others have the corners, and what that notebook is called."""
    found = "all of them" if by_others == unsaid else f"{by_others} of them"
    left = unsaid - by_others
    return (
        f"{whose} has no coordinates for {counted(unsaid, 'stretch', 'stretches')}: the map has "
        f"{'it' if unsaid == 1 else found} where other notebooks have the corners"
        + (f", and the other {left} nowhere" if left else "")
    )


def _outings_said(outings: Iterable[MapOuting], whole: bool = False) -> list[str]:
    """Each outing with where it came from and what recorded it, and with what the map has of
    each where it is the `whole` map that is asked about."""
    lines = []
    for one in outings:
        lines.append(f"  {one.called}, {during(one.began, one.ended)}")
        if whole:
            has = (
                f"{counted(one.fingerprints, 'fingerprint')}, "
                f"{counted(one.passes, 'pass', 'passes')} over "
                f"{counted(one.stretches, 'stretch', 'stretches')}"
            )
            if one.alone:
                has += f", {one.alone} of which no other outing has been down"
            lines.append(filled(has, "    "))
            if one.by_others:
                lines.append(
                    filled(with_no_coordinates(one.unsaid, one.by_others, "its notebook"), "    ")
                )
        if len(one.logs) > 1:
            many = f"{len(one.logs)} logs of the same walk, made at once: it counts as one"
            lines.append(filled(many, "    "))
        who = by_whom(one.sources)
        if who:
            lines.append(filled(who, "    "))
        if all(source.says_nothing for source in one.sources):
            unsaid = "the map does not say where it came from, which --map-upgrade finds out"
            lines.append(filled(unsaid, "    "))
        for source in one.sources:
            lines += _source_said(
                source, one.written.get(source.name), one.kept.get(source.name, ())
            )
    return lines


def format_map_blame(name: str, blame: MapBlame) -> str:
    """What a map is made of, for a person to read."""
    prints = sum(one.fingerprints for one in blame.outings)
    if not prints:
        return f"There is nothing in {name}."
    passes = sum(one.times for one in blame.stretches)
    alone = len(blame.outings) == 1  # and then it has what the map has
    lines = [
        filled(
            f"{name}: {counted(prints, 'fingerprint')}, {counted(passes, 'pass', 'passes')} over "
            f"{counted(len(blame.stretches), 'stretch', 'stretches')}, "
            f"{counted(len(blame.outings), 'outing')}."
        ),
        *(
            filled(f"It is the map of dataset {_named(one)}, {_kept_where(one)}.")
            for one in blame.kept
        ),
        *_outings_said(blame.outings, whole=not alone),
    ]
    if blame.stretches:
        rows = [("outings", "passes", "scans", "last walked", "stretch")]
        rows += [
            (
                "" if alone else str(len(one.outings)),
                str(one.times),
                str(one.fingerprints),
                "" if one.last is None else f"{one.last:%Y-%m-%d}",
                stretch_called(one.place),
            )
            for one in blame.stretches
        ]
        first = (
            "the ones that it went down the fewest times first"
            if alone
            else "the ones that the fewest outings have been down first, and of those the ones "
            "where that was longest ago"
        )
        lines += ["", filled(f"Its stretches, {first}:"), *in_columns(rows, {0, 1, 2})]
    return "\n".join(lines)


EARLIER = (
    "The ones heard earlier are those of its networks that are on a channel which that scan did "
    "not sweep: they are as the last scan that did sweep it heard them, on the lines given."
)
ALIKE = (
    "A pass is told by the few seconds of it that are the most like the scan, which are the scans "
    "counted here. Alike is how alike those are on average, which is what the stretch is chosen "
    "by, and best the most alike of them."
)


def _pass_row(one: MapPass) -> tuple[str, ...]:
    return (
        called_short(one.recorded_as),
        during(one.began, one.ended),
        _corner_left(one),
        str(len(one.fingerprints)),
        _span(one.lines),
        _span(one.between),
    )


def _in_its_words(passes: Iterable[MapPass]) -> list[str]:
    """What each stretch that some passes were down is called in the notebook of each of them,
    where that is another name than the map has for it, for whoever goes to the lines of it to
    know what to look for.

    From the end that the map has it from. Which of its two ends is the first goes by their
    names (`canonical`), and with others it can be the other one.
    """

    def along(each: Fingerprint) -> float:
        return each.place.fraction

    def as_far(each: Fingerprint) -> bool:
        """Whether it is as far down the stretch as its notebook has it, from either end."""
        here, there = each.place.fraction, each.as_written.place.fraction
        return any(isclose(here, far, abs_tol=1e-6) for far in (there, 1 - there))

    said = []
    for one in passes:
        here, there = one.place, one.called
        back = replace(there, name_from=there.name_to, name_to=there.name_from)
        if stretch_called(here) in (stretch_called(there), stretch_called(back)):
            continue
        # By how long the two are, or where the notebook has no coordinates to say so, by its scans.
        part = (
            not isclose(here.length_m, there.length_m)
            if here.length_m and there.length_m
            else not all(map(as_far, one.fingerprints))
        )
        first, last = min(one.fingerprints, key=along), max(one.fingerprints, key=along)
        turned = first.as_written.place.fraction > last.as_written.place.fraction
        said.append(
            f"{stretch_called(here)} is {'part of ' if part else ''}"
            f"{stretch_called(back if turned else there)} in the notebook of "
            f"{called_short(one.recorded_as)}."
        )
    return [filled(one, "  ") for one in dict.fromkeys(said)]


def format_stretches(blame: MapBlame, scans: bool = False) -> str:
    """Every pass down some stretches of a map, for a person to read, and with `scans` every
    scan of each."""
    passes = [each for one in blame.stretches for each in one.passes]
    head = ("outing", "when", "from", "scans", "log", "notebook")
    heading, *rest = in_columns([head, *map(_pass_row, passes)], {3})
    said = iter(rest)
    lines = []
    for one in blame.stretches:
        length = "" if one.length_m is None else f", {one.length_m:.0f} m"
        lines += [f"{stretch_called(one.place)}{length}:", heading]
        for each in one.passes:
            lines.append(next(said))
            if scans:
                lines += _scans_said(each)
        lines += [*_in_its_words(one.passes), ""]
    if scans and any(one.written.filled_from(each) for one in passes for each in one.fingerprints):
        lines += [filled(EARLIER), ""]
    return "\n".join([*lines, "Those outings:", *_outings_said(blame.outings)])


def _scans_said(one: MapPass, alike: Sequence[float] | None = None) -> list[str]:
    """Each scan of a pass, with where it was put, the lines it is on and what it heard."""
    rows = [("time", "along", "alike", "line", "networks", "heard earlier")]
    for at, each in enumerate(one.fingerprints):
        earlier = one.written.filled_from(each)
        rows.append(
            (
                "" if each.time is None else f"{each.time:%H:%M:%S}",
                f"{each.place.fraction:.0%}",
                "" if alike is None else f"{alike[at]:.0%}",
                _span(one.written.line_of(each)),
                str(sum(network.identified for network in each.networks)),
                "" if earlier is None else f"{earlier[0]}, on {_span(earlier[1])}",
            )
        )
    return [f"    {row}" for row in in_columns(rows, {1, 2, 4})]


def format_run_answer(
    answer: RunAnswer, records: Sequence[LogRecord], log: str, map_path: str | Path
) -> str:
    """The answer a run had after one of its scans, for a person to read, as `--locate` has the
    one of a scan by itself (`format_location`). `records` are those of the walk."""
    moment = answer.moment
    scan, found = moment.scan, moment.shown
    lines = lines_of_scans(records).get((scan.cycle, scan.time))
    if lines is None and scan.line is not None:  # where no card could scan, by what says so
        lines = scan.line, scan.line
    said = f"Scan {answer.at + 1} of {shown(log)}"
    said += "" if scan.time is None else f", {scan.time:%Y-%m-%d %H:%M:%S}"
    rows = [said + (":" if lines is None else f", on its line {_span(lines)}:")]
    if moment.blocked:
        rows.append(f"No card could scan: {shown(scan.reason or 'the log does not say why')}")
    elif moment.unsaid:
        rows.append("The log has no answer for it")
    elif found is None and moment.found is not None:
        rows.append(f"Not on the map: {moment.found.describe()}, not enough to go by")
    elif found is None and moment.again is not None:
        rows.append("Not on the map")
    else:
        rows.append(format_location(found, map_path))
    near = None if found is None else how_near(found)
    told = [near, moment.why, *_by_its_log(answer), *_by_the_gps(moment)]
    return "\n".join([*rows, *(filled(one, "  ") for one in told if one is not None)])


def _by_its_log(answer: RunAnswer) -> list[str]:
    """That an answer is the one the run gave, of a run gone through as its log has it, how the
    run went about it, and what comes of working it out again where that is another."""
    if answer.went is None or answer.moment.blocked or answer.moment.unsaid:
        return []
    first, ways = answer.went
    since = f" from scan {first + 1} on" if first else ""
    said = [f"The run said so as it went, by its log, and went about it {in_words(ways)}{since}"]
    if answer.moment.again is None:
        return said
    if answer.gave != answer.at:  # of one that comes out the same, that is said by why it is
        said.append(f"It was held from scan {answer.gave + 1}")
    on = ", on the map as it is now," if answer.changed else ""
    said.append(
        f"Worked out again{on} it comes out otherwise: {answer.moment.again}. So what it rested "
        "on is not known"
    )
    return said


def _by_the_gps(moment: Moment) -> list[str]:
    """How far the answer was from a GPS that went along, and that from the map, where there is
    one, in the words that the page of a run has for it."""
    against = moment.compared
    if against is None or moment.blocked:
        return []
    if isinstance(against, str):
        return [f"Not set against the GPS: {against}"]
    said = []
    if against.off_m is not None:
        other = ", on another block" if against.wrong == "wrong block" else ""
        said.append(f"The GPS was {against.off_m:.0f} m from there{other}")
    if against.shown is None or not against.on_map:
        said.append(f"The GPS had you {against.beyond_m:.0f} m from the nearest block of the map")
    return said


def format_answer(blame: AnswerBlame, scans: bool = False, kept: Location | None = None) -> str:
    """What an answer rests on, for a person to read beside the answer itself
    (`format_location`), and with `scans` every scan that it does. `kept` is the answer as a
    run then kept it to a pace, which is no doing of the map."""
    found = blame.found
    witnesses = [*blame.there, *blame.elsewhere]
    if not witnesses:
        return "Nothing on the map heard any network that is in view."
    head = ("alike", "best", "outing", "when", "from", "scans", "log", "notebook", "stretch")
    rows = [
        (
            f"{one.alike:.0%}",
            f"{max(one.each):.0%}",
            *_pass_row(one.part),
            "" if one in blame.there else stretch_called(one.part.place),
        )
        for one in witnesses
    ]
    heading, *rest = in_columns([head, *rows], {0, 1, 5})
    said = iter(rest)
    lines = []
    for title, some in (
        ("The passes most like the scan, down that stretch:", blame.there),
        (
            "The ones down others:"
            if found is not None
            else "The passes most like the scan, none of them enough to go by:",
            blame.elsewhere,
        ),
    ):
        if some:
            # The first are all of one stretch, and it is the one that the answer names.
            named_apart = some is blame.elsewhere
            lines += [title, heading if named_apart else heading.removesuffix("stretch").rstrip()]
        for one in some:
            lines.append(next(said))
            if scans:
                lines += _scans_said(one.part, one.each)
        if some:
            lines += [*_in_its_words(one.part for one in some), ""]
    lines += [filled(ALIKE), ""]
    if found is not None:
        lines += [*map(filled, _rests_on(blame, found, kept)), ""]
    return "\n".join([*lines, "Those outings:", *_outings_said(blame.outings)])


def _rests_on(blame: AnswerBlame, found: Location, kept: Location | None) -> list[str]:
    """How much of an answer is of each outing, and what it would be without each."""
    by_name = _worth_a_name(blame.shares)
    names = {one.name: one.called for one in blame.outings}

    def name_of(outing: str) -> str:
        return names.get(outing) or called_short(outing)

    shares = [(name_of(who), share) for who, share in by_name]
    others = [share for _, share in blame.shares[len(by_name) :]]
    if sum(others) >= LEAST_SHARE:
        shares.append((counted(len(others), "other"), sum(others)))
    if len(shares) == 1:
        said = [f"How far along it is comes from {shares[0][0]} alone."]
    else:
        *most, last = [f"{share:.0%} from {who}" for who, share in shares]
        by = "the levels they heard there" if blame.by_levels else "how alike each was"
        said = [f"How far along it is comes {', '.join(most)} and {last}, by {by}."]
    same = []
    for one in blame.without:
        if one.found is None:
            there = "nothing on the map would be like the scan"
        elif one.away_m is not None and one.away_m < SAME_PLACE_M:
            same.append(name_of(one.outing))
            continue
        else:
            there = f"it would be {one.found.describe()}"
            there += "" if one.away_m is None else f", {one.away_m:.0f} m away"
        said.append(f"Without {name_of(one.outing)} {there}.")
    # Any of these can go, which on a street that is walked a lot is most of them.
    if same:
        said.append(f"Without {', or without '.join(same)} it would be the same.")
    # The last thing that was done to it, and all of the above is of before.
    moved = None if kept is None else away_m(found.place, kept.place)
    if moved is not None and moved >= SAME_PLACE_M:
        said.append(f"The pace of the run then moved the answer {moved:.0f} m.")
    return said
