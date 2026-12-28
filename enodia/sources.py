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
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from enodia.netlog import LogRecord, frequencies, integer, shown, text

# The layout of a source, and of the fingerprints that name one. The first had fingerprints
# and no sources, and says its number nowhere. It is on each source and not at the top of the
# file, since one file can hold both: a map is added to for years, by whichever Enodia there
# is, and an older one goes on adding fingerprints with no source to a map that has them.
MAP_SCHEMA = 2
DIGEST = re.compile("[0-9a-f]{64}")
# What did the placing, as a log says what did the recording. The version of ifpeek is left
# to the log: it scans, and has no part in where a scan was.
PLACED_BY = ("enodia_version", "git_commit", "git_dirty")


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

    @classmethod
    def of(cls, records: Sequence[LogRecord], log: FileRead, placed: Placing) -> Self:
        """The source that a walk placed so is, from the records of it."""
        outing = next((one.outing for one in records if one.outing), "")
        captures = captures_in(records)
        return cls(source_name(outing, log, placed), outing, log, placed, captures=captures)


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


def captures_in(records: Iterable[LogRecord]) -> tuple[dict[str, Any], ...]:
    """What each run of a walk was made with, as its log says it, with the cycle it began at."""
    return tuple(
        {"first_cycle": one.cycle, **one.capture} for one in records if one.capture is not None
    )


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


def file_called(read: FileRead) -> str:
    """What a file that a map names was called, for a person to read."""
    return "no file" if read.file is None else shown(read.file)


def source_to_json(source: Source) -> dict[str, Any]:
    """A source as the line of a map that it is.

    It has none of the fields by which the other files of a walk are told apart (`kind_of`),
    and no `event` least of all, which every line of a log has. With one, a map kept beside the
    logs was one more of them to Enodia 0.16.0, and `--resume`, which goes on with the walk of
    the newest, would have gone on with it inside the map.
    """
    return {
        "source": source.name,
        "schema": source.schema,
        "outing": source.outing or None,
        "log": _file_to_json(source.log),
        "placed": None if source.placed is None else _placing_to_json(source.placed),
        "swept": None if source.swept is None else sorted(source.swept),
        "captures": [dict(one) for one in source.captures],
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
    captures = fields.get("captures")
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
    )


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
