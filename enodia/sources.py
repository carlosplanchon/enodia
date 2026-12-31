"""Where the fingerprints of a map came from, said by the map itself.

A map was its fingerprints and nothing else: where each was taken, and what was in view
there. The log they came out of, the notebook that said where the corners were, and whether
the scans were shared out by the clock or by the networks were known to whoever had added
the walk, for as long as they remembered. Of the three maps of Dolores that come with Enodia
two were made one way and one the other, and nothing in them said which: it took building
each of them every way there is, to see which came out the same.

So a map has a line for each walk in it as well, its source, before the first of its
fingerprints, and each of those names the source it is of and the scan of the log it was.

A source says two kinds of thing and keeps them apart. What happened did so once: the walk
has the name it gave itself, its log is what it is, and so is what recorded it. Where each
scan was is worked out, from that log and a notebook, and is worked out again when the
notebook is put right, or by a later Enodia. That is what `placed` says, and all of it: with
the same files, the same way, anybody has the same map.

So one walk can be in two maps in two ways, and each scan of it goes once into the map that
comes of putting those together (`enodia.merge`). Which way is a matter of what the sources
say (`precedence`), and that has to be the same for everybody and in whatever order the maps
are put together, or two people with the same walks would not have the same map. The one thing
that the files do not say is that somebody put a notebook right, so a source that went in the
place of another says that it did (`Replaced`).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Self

from enodia.netlog import (
    LogRecord,
    frequencies,
    integer,
    number,
    parse_timestamp,
    shown,
    text,
)

# The layout of a source, and of the fingerprints that name one. The first had fingerprints
# and no sources, and says its number nowhere. It is on each source and not at the top of the
# file, since one file can hold both: a map is added to for years, by whichever Enodia there
# is, and an older one goes on adding fingerprints with no source to a map that has them.
MAP_SCHEMA = 2
DIGEST = re.compile("[0-9a-f]{64}")
# What did the placing, as a log says what did the recording. The version of ifpeek is left
# to the log: it scans, and has no part in where a scan was.
PLACED_BY = ("enodia_version", "git_commit", "git_dirty")
# The numbers a version begins with, for the later of two to be told. No longer than any that
# there will be: a map changes hands, and Python turns no number of thousands of digits into one.
VERSION = re.compile(r"([0-9]{1,9})\.([0-9]{1,9})(?:\.([0-9]{1,9}))?")


@dataclass(frozen=True)
class FileRead:
    """A file something was worked out from: what it was called, and the SHA-256 of what was
    read of it, as `sha256sum` says it.

    Not the folder it was in, which tells whoever is given the map about somebody's machine
    and is another one on the next. And neither of the two for what was given and came from
    no file, as streets that a program put together do not: that there were some is still said.
    """

    file: str | None = None
    sha256: str | None = None

    @classmethod
    def of(cls, path: str | Path, read: bytes) -> Self:
        """The file at `path`, whose bytes were these when they were read.

        Of the very bytes and not of the file read once more, as `map_as_read` has it: one
        that somebody saves in between is then the one or the other, and never what came of
        the one under the name of the other.
        """
        return cls(Path(path).name, hashlib.sha256(read).hexdigest())


@dataclass(frozen=True)
class Placing:
    """How the scans of a walk were put where a map has them: from which files besides the
    log, by which pace, and by which Enodia.

    Whatever moves a scan is here, and what only moves an access point is not
    (`--path-loss`): a map has none of those.
    """

    pace: str  # what `--pace` calls it: "clock" or "movement"
    notebook: FileRead
    streets: FileRead | None = None
    gps: FileRead | None = None
    trust_clock: bool = False  # which only a placing by a GPS has any use for
    software: Mapping[str, Any] = field(default_factory=dict)


# From when to when, the two included.
Span = tuple[datetime, datetime]


@dataclass(frozen=True)
class Replaced:
    """What a placing of a walk was put in the place of, in a map that had that walk already.

    A corner of a notebook is put right, and for as long as there is a copy of the map from
    before there are two placings of the walk, and nothing in either says which is the one put
    right. So the one that was put in the place of the other says it. And of the scans that the
    other had a place for and this one has none it says that they have none, or the copy from
    before would bring them back.
    """

    # One more than what it was put in the place of says, so of two placings of a walk the one
    # that was put there last says more. To go back to a notebook from before is one more too.
    times: int = 1
    sources: tuple[str, ...] = ()  # what those are called, and the ones that they had replaced
    dropped: tuple[Span, ...] = ()


@dataclass(frozen=True)
class Source:
    """One walk as a map has it: what was recorded, and how its scans were placed.

    `placed` is None where that is not known, for a walk that an older Enodia added and that
    no notebook at hand gives the places of (`enodia.upgrade`).
    """

    name: str
    outing: str  # the token the walk wrote on its records, or "" where it wrote none
    log: FileRead  # of the lines of this walk in it (`read_walk`)
    placed: Placing | None = None
    # The frequencies its fingerprints listened on, for the ones that do not say otherwise.
    # A walk that sweeps some channels a cycle is filled in with the rest, so as a rule this
    # is one list for all of them: in the 2,507 of a walk of an hour and a half, the same 26
    # every time, which on each line made the file an eighth longer.
    swept: frozenset[int] | None = None
    # What each run of the recording was made with, in the words of the log (`capture`), and
    # the cycle it began at: a fingerprint is of the last that began no later than its own.
    captures: tuple[Mapping[str, Any], ...] = ()
    schema: int = MAP_SCHEMA
    # Which key the names of its access points were made with, as its log says it, for a walk
    # that somebody made to share. None where they are the addresses that were heard, and where
    # nothing says.
    pseudonyms: str | None = None
    replaced: Replaced | None = None
    # Who the walk is from, as whoever put it in the map said it. It is of the walk, and no
    # matter of how that was placed.
    given_by: tuple[str, ...] = ()
    # What share of its scans has coordinates, which is all of them where each corner of the
    # notebook has some. As the walk was placed, whatever is left of it in the map.
    coordinates: float = 1.0

    @property
    def says_nothing(self) -> bool:
        """Whether it does not say where its walk came from: neither which log nor how it was
        placed. Of a walk from a map that had no source for it, there is no more to say."""
        return self.log.sha256 is None and self.placed is None

    @property
    def walkers(self) -> tuple[str, ...]:
        """Who walked, as each run of the recording has it from whoever set out (`--walker`)."""
        said = (text(one.get("walker")) for one in self.captures)
        return tuple(dict.fromkeys(who for who in said if who and who.strip()))

    @property
    def names_its_walk(self) -> bool:
        """Whether it says which walk it is of: what that called itself, or the log it is in."""
        return bool(self.outing or self.log.sha256)

    @property
    def files(self) -> dict[str, FileRead]:
        """The files that its walk came from, by what each was to it, which is what a dataset
        calls each of those as well (`enodia.dataset.INPUTS`)."""
        placed = self.placed
        files = {"log": self.log}
        if placed is not None:
            others = {"notebook": placed.notebook, "streets": placed.streets, "gps": placed.gps}
            files |= {what: read for what, read in others.items() if read is not None}
        return files

    @classmethod
    def of(cls, records: Sequence[LogRecord], log: FileRead, placed: Placing) -> Self:
        """The source that a walk placed so is, from the records of it."""
        outing = next((one.outing for one in records if one.outing), "")
        return cls(
            source_name(outing, log, placed),
            outing,
            log,
            placed,
            captures=captures_in(records),
            pseudonyms=pseudonyms_in(records),
        )


def source_name(outing: str, log: FileRead, placed: Placing | None, places: object = None) -> str:
    """What a source is called: the first sixteen digits of the SHA-256 of what decides where
    its scans are, so that whoever places the same walk from the same files, the same way, has
    it under the same name.

    By what is in the files and not by what they are called. And not by which Enodia did it,
    which the source says beside it: a map made again by a later one then differs from the one
    before in that line, and in the fingerprints that are somewhere else, and in no other. With
    the version in the name every fingerprint was another line, and which had moved was lost
    among them.

    `places` is for a walk whose placing is not known: where its scans are is then all there is
    to tell it from another placing of the same walk by.
    """
    said = {
        "outing": outing or None,
        "log": log.sha256,
        "placed": None if placed is None else _placing_to_json(placed, naming=True),
        **({} if places is None else {"places": places}),
    }
    spelled = json.dumps(said, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(spelled.encode("ascii")).hexdigest()[:16]


def walk_of(outing: str, source: Source | None = None) -> str:
    """Which walk an outing of a map is, by what it is called there and by its source, for the
    same one to be known whatever its notebook said and whichever map it is in.

    By the name it gave itself. One from before walks had a name is known by its log, whose
    digest is of its lines and no others. The rest of what a map calls it is when its first
    scan with a place was, and that is a matter of the notebook: with the first corner put
    right it was another walk, and all of its scans went in twice. It is all there is to go by
    where the map does not say which log it was, and `--map-upgrade` finds that out.
    """
    token = outing_token(outing)
    if source is not None:
        token = token or source.outing or source.log.sha256 or ""
    return token or outing


def outing_token(name: str) -> str:
    """The token of the walk an outing of the map came from, or "" when its name has none.

    The part of an outing's name the walk itself wrote. The date in front of it
    is for the person reading the map, and it is the notebook's doing as much
    as the walk's: it is when the first scan the notebook placed was taken.
    """
    return name.partition("/")[2]


def captures_in(records: Iterable[LogRecord]) -> tuple[dict[str, Any], ...]:
    """What each run of a walk was made with, as its log says it, with the cycle it began at."""
    return tuple(
        {"first_cycle": one.cycle, **one.capture} for one in records if one.capture is not None
    )


def pseudonyms_in(records: Iterable[LogRecord]) -> str | None:
    """Which key the names of the access points of a walk were made with, as its log says it."""
    return next((one.pseudonyms for one in records if one.pseudonyms), None)


# --- Two placings of one walk --------------------------------------------------


def precedence(source: Source) -> tuple[Any, ...]:
    """What a map goes by to have a scan where one placing of its walk has it and not where
    another does: the one with the most of this.

    First, which of them was put in the place of another, and how many times over: that is
    somebody saying which is right. Then a GPS, and the one that has coordinates for more of its
    scans: with that left out, a notebook and the same one with its corners looked up were two
    that nothing chose between, and the map of both had lost every one of them half of the times.
    Then what is known to have a scan nearer to where it was: that it says how it was placed,
    the clock before the networks (4 m from the corner against 9 on the first real outing), the
    streets as they are drawn, and a later Enodia. After that nothing does, and whoever puts two
    of them together is told so.
    """
    placed = source.placed
    version = None if placed is None else VERSION.match(placed.software.get("enodia_version") or "")
    return (
        source.replaced.times if source.replaced else 0,
        placed is not None and placed.gps is not None,
        source.coordinates,
        placed is not None,
        placed is not None and placed.pace == "clock",
        placed is not None and placed.streets is not None,
        tuple(int(one or 0) for one in version.groups()) if version else (),
    )


def without_place(source: Source) -> tuple[Span, ...]:
    """From when to when a placing says that the scans of its walk are nowhere.

    One that does not say which walk that is says it of none. Once its own scans are where a
    better placing has them, nothing is left to tell whose the others were, and a scan of a
    third map was in the one that the three made, or was not, by which two went first.
    """
    return source.replaced.dropped if source.replaced and source.names_its_walk else ()


def has_no_place(source: Source, when: datetime) -> bool:
    """Whether a placing says of a scan of its walk that it is nowhere."""
    return any(first <= when <= last for first, last in without_place(source))


def with_all_said(source: Source, others: Iterable[Source]) -> Source:
    """A source with all that it and some others say of what it was put in the place of, and of
    who its walk is from, where those are what a map said of the same scans before."""
    every = [source, *others]
    before = [one.replaced for one in every if one.replaced is not None]
    given = tuple(sorted({who for one in every for who in one.given_by}))
    if not before:
        return replace(source, given_by=given)
    replaced = Replaced(
        max(one.times for one in before),
        tuple(sorted({name for one in before for name in one.sources})),
        tuple(sorted({span for one in before for span in one.dropped})),
    )
    return replace(source, replaced=replaced, given_by=given)


def all_said(lines: Iterable[Source]) -> dict[str, Source]:
    """The sources that a map says, by name, each with all that any of its lines says of it.

    A map that was put together with `cat` can say one in two ways, as it was before it was put
    in the place of another and as it was after. With the last of them alone, what was put in
    the place of that said that it was the first time, and lost to a copy from before.
    """
    found: dict[str, Source] = {}
    for one in lines:
        found[one.name] = with_all_said(one, [found[one.name]] if one.name in found else [])
    return found


# A scan of a walk: when it was taken, and which it is of the ones that were taken then.
Taken = tuple[datetime, int]


def in_place_of(
    source: Source,
    scans: AbstractSet[Taken],
    held: Sequence[tuple[Source, AbstractSet[Taken]]],
    beside: Sequence[tuple[Source, AbstractSet[Taken]]] = (),
) -> tuple[Source, list[int]]:
    """A placing of a walk as a map that has the walk takes it when it is to go in all the same:
    saying what it is put in the place of. And which of the placings that the map `held` go out.

    Each of those is given with its scans, and `scans` are the ones that the new one has a place
    for. A scan that is in two of them is of the new one. What goes out is the one that has the
    most scans in it, whose notebook this is, put right, and with it any other that has more than
    half of its own: the notebooks of the two halves of a walk may have been made into one. The
    rest of a half that this one only reaches into stays.

    What it says that has no place is said by when that was, and is of the scans of others: one
    of its own can be of a second in which another scan is nowhere now. Of a second in which a
    placing that stays has a scan it says nothing, or that one would be nowhere too.

    `beside` is what else goes in with it, where it comes from another map that has the walk by
    more than one. What this one has no place for is where another of those has it, if one does.

    A map that was put together with `cat` can have a scan by two of its own, and it is of the
    last of the two in `held`, as it would be once the map has it once. It was of whichever
    stayed, and a copy from before, where the one that went out had it, brought that one back.
    """
    shared = [len(scans & has) for _, has in held]
    out = [at for at, (_, has) in enumerate(held) if 2 * shared[at] > len(has)]
    most = max(range(len(held)), key=lambda at: shared[at], default=None)
    if most is not None and shared[most] and most not in out:
        out = sorted([*out, most])
    others = {scan for _, has in beside for scan in has}
    over = [
        one
        for at, (one, has) in enumerate(held)
        if at in out or shared[at] or _nowhere(one, scans) or _nowhere(source, has - others)
    ]
    over += [one for one, _ in beside if _nowhere(one, scans)]
    if not over:
        return source, []
    of = {scan: at for at, (_, has) in enumerate(held) for scan in has}
    went = {scan for scan, at in of.items() if at in out}
    stays = {when for when, _ in (others | (of.keys() - went)) - scans}
    gone = {when for when, _ in went - scans} - stays
    known = sorted({when for when, _ in of.keys() | scans | others})
    dropped = set(spans(gone, known))
    if source.replaced is not None:
        dropped.update(source.replaced.dropped)
    before = [one.replaced for one in (source, *over) if one.replaced is not None]
    names = {one.name for one in over} | {name for one in before for name in one.sources}
    replaced = Replaced(
        1 + max((one.times for one in before), default=0),
        tuple(sorted(names - {source.name})),
        tuple(sorted(dropped)) if source.names_its_walk else (),
    )
    return replace(source, replaced=replaced), out


def _nowhere(source: Source, scans: Iterable[Taken]) -> bool:
    """Whether a placing says of any of some scans that it is nowhere."""
    return any(has_no_place(source, when) for when, _ in scans)


def spans(some: AbstractSet[datetime], known: Iterable[datetime]) -> list[Span]:
    """From when to when are the moments that are `some` of those `known`, which are in order,
    in as few spans as have none of the others in them."""
    spans: list[Span] = []
    inside = False
    for when in known:
        if when in some:
            first = spans.pop()[0] if inside else when
            spans.append((first, when))
        inside = when in some
    return spans


# --- In words ------------------------------------------------------------------


def how_placed(source: Source) -> str:
    """Where a walk came from and how it was placed, in words, by what its files are called."""
    placed = source.placed
    if placed is None:
        return f"from {file_called(source.log)}, and how it was placed is not known"
    return f"from {file_called(source.log)} and {file_called(placed.notebook)}, {by_what(placed)}"


def by_what(placed: Placing) -> str:
    """How the scans of a walk were put where they are, between the corners of its notebook."""
    said = "by the clock" if placed.pace == "clock" else f"by {shown(placed.pace)}"
    if placed.streets is not None:
        said += f", along the streets of {file_called(placed.streets)}"
    if placed.gps is not None:
        said += f", where the GPS of {file_called(placed.gps)} was"
    return said


def times_over(many: int) -> str:
    """How many times something was done, as a sentence has it."""
    return {0: "never", 1: "once", 2: "twice"}.get(many, f"{many} times")


def file_called(read: FileRead) -> str:
    """What a file that a map names was called, for a person to read."""
    return "no file" if read.file is None else shown(read.file)


def source_to_json(source: Source) -> dict[str, Any]:
    """A source as the line of a map that it is.

    It has none of the fields by which the other files of a walk are told apart (`kind_of`),
    and no `event` least of all, which every line of a log has. With one, a map kept beside the
    logs was one more of them to Enodia 0.16.0, and `--resume`, which goes on with the walk of
    the newest, would have gone on with it inside the map.

    The last four are only in the ones that have them to say, which are few.
    """
    said: dict[str, Any] = {
        "source": source.name,
        "schema": source.schema,
        "outing": source.outing or None,
        "log": _file_to_json(source.log),
        "placed": None if source.placed is None else _placing_to_json(source.placed),
        "swept": None if source.swept is None else sorted(source.swept),
        "captures": [dict(one) for one in source.captures],
    }
    if source.pseudonyms:
        said["pseudonyms"] = source.pseudonyms
    if source.replaced is not None:
        said["replaced"] = replaced_to_json(source.replaced)
    if source.given_by:
        said["given_by"] = list(source.given_by)
    if source.coordinates < 1:
        said["coordinates"] = source.coordinates
    return said


def replaced_to_json(replaced: Replaced) -> dict[str, Any]:
    return {
        "times": replaced.times,
        "sources": list(replaced.sources),
        "dropped": [[first.isoformat(), last.isoformat()] for first, last in replaced.dropped],
    }


def _file_to_json(read: FileRead, naming: bool = False) -> dict[str, Any]:
    digest = {"sha256": read.sha256}
    return digest if naming else {"file": read.file, **digest}


def _placing_to_json(placed: Placing, naming: bool = False) -> dict[str, Any]:
    """How a walk was placed, or with `naming` the part of that which goes into its name."""
    streets, gps = placed.streets, placed.gps
    said = {
        "pace": placed.pace,
        "notebook": _file_to_json(placed.notebook, naming),
        "streets": None if streets is None else _file_to_json(streets, naming),
        "gps": None
        if gps is None
        else {**_file_to_json(gps, naming), "trust_clock": placed.trust_clock},
    }
    return said if naming else {**said, **{key: placed.software.get(key) for key in PLACED_BY}}


def source_from_json(fields: Mapping[str, Any]) -> Source | None:
    """One line of a map as the source it is, or None when it is not one.

    Each thing in it is checked as it is read, as the numbers of a fingerprint are, and what
    is not what it should be is not known.
    """
    name, schema = text(fields.get("source")), integer(fields.get("schema"), MAP_SCHEMA)
    if not name or schema is None:
        return None
    captures, share = fields.get("captures"), number(fields.get("coordinates"), 0, 1)
    return Source(
        name,
        text(fields.get("outing")) or "",
        _file_from_json(fields.get("log")) or FileRead(),
        _placing_from_json(fields.get("placed")),
        frequencies(fields.get("swept")),
        tuple(one for one in captures if isinstance(one, dict))
        if isinstance(captures, list)
        else (),
        schema,
        text(fields.get("pseudonyms")) or None,
        _replaced_from_json(fields.get("replaced")),
        _words_from_json(fields.get("given_by")),
        1.0 if share is None else share,
    )


def _words_from_json(said: Any) -> tuple[str, ...]:
    return tuple(one for one in said if text(one)) if isinstance(said, list) else ()


def _replaced_from_json(said: Any) -> Replaced | None:
    times = integer(said.get("times"), 1) if isinstance(said, dict) else None
    if times is None:
        return None
    dropped = []
    for span in said["dropped"] if isinstance(said.get("dropped"), list) else ():
        ends = [when for one in _words_from_json(span) if (when := parse_timestamp(one))]
        if len(ends) == 2 == len(span):
            dropped.append((min(ends), max(ends)))
    return Replaced(times, _words_from_json(said.get("sources")), tuple(dropped))


def _file_from_json(said: Any) -> FileRead | None:
    if not isinstance(said, dict):
        return None
    digest = text(said.get("sha256"))
    return FileRead(text(said.get("file")), digest if digest and DIGEST.fullmatch(digest) else None)


def _placing_from_json(said: Any) -> Placing | None:
    pace = text(said.get("pace")) if isinstance(said, dict) else None
    if pace is None:
        return None
    gps, dirty = said.get("gps"), said.get("git_dirty")
    return Placing(
        pace,
        _file_from_json(said.get("notebook")) or FileRead(),
        _file_from_json(said.get("streets")),
        _file_from_json(gps),
        isinstance(gps, dict) and gps.get("trust_clock") is True,
        {
            "enodia_version": text(said.get("enodia_version")),
            "git_commit": text(said.get("git_commit")),
            "git_dirty": dirty if isinstance(dirty, bool) else None,
        },
    )
