"""Taking a map to the layout of now, where each walk in it says where it came from.

What an Enodia up to 0.16.0 added to a map says where each scan was, and nothing of how that
was worked out: from which log, with which notebook, along which streets, by the clock or by
the networks. Those files may be there still, and nobody is asked which of them went together.
A walk is placed again with each notebook that has its corners, every way there is, until it
comes out as the map has it, each scan at its place and with its levels. That is then how it
was placed, whether anybody remembers it or not, and the map says so from there on.

Where nothing gives those places, as when a notebook was put right after its walk had gone in,
the map keeps the ones it has and says that how they were come by is not known. No fingerprint
is ever moved by this. The log of a walk can be gone, and then what the map has is all there is.
"""

from __future__ import annotations

import os
import re
import textwrap
from collections import deque
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from copy import copy
from dataclasses import dataclass, replace
from datetime import datetime
from functools import cached_property
from hashlib import sha256
from itertools import chain, product
from pathlib import Path
from typing import Any, TypeVar

from enodia.fingerprint import (
    Fingerprint,
    Place,
    as_added,
    canonical,
    fingerprint_from_json,
    fingerprint_to_json,
    fingerprints_from,
    is_source_of,
    map_in,
    map_lines,
    map_locked,
    outing_name,
    outing_token,
    put_in_place,
    usual_sweep,
)
from enodia.geotag import gps_during
from enodia.netlog import (
    LogRecord,
    SeenNetwork,
    counted,
    one_line,
    outing_shown,
    read_log,
    read_walk,
    records_for_outing,
    shown,
)
from enodia.reconcile import (
    Position,
    Reconciliation,
    Waypoint,
    block_line,
    button_marks,
    filled_in,
    is_stop,
    merged_scans,
    read_notebook,
    reconcile,
    segment_of,
)
from enodia.sources import (
    MAP_SCHEMA,
    FileRead,
    Source,
    captures_in,
    how_placed,
    source_name,
    source_to_json,
)
from enodia.streets import StreetMap, read_streets
from enodia.system import kind_of
from enodia.track import GpsTrack

# What this finds out of a fingerprint, and a later look may find out better. All else that a
# line of a map says is left as the line has it.
FOUND_OUT = ("source", "cycle", "swept")
# Bytes: far past the notebook of any walk, which has a line for each corner, and short of what
# there may be under a name in .txt in a folder that nobody named, the one somebody is in.
LONGEST_NOTEBOOK = 1 << 20
# The name of a walk, as a log has it on each of its lines.
OUTING = re.compile(rb'"outing"\s*:\s*"([^"]*)"')
# A walk found: the source it is, and its fingerprints as they were, with what that adds.
Found = tuple[Source, list[Fingerprint]]
Made = TypeVar("Made")


class UpgradeError(ValueError):
    """The map was left as it was: what was going to be written did not say the same."""


@dataclass(frozen=True)
class Walk:
    """What was found out of one walk of a map."""

    outing: str
    fingerprints: int
    log: str | None  # what the log that has it is called, or None where none of them has
    source: Source | None  # None where the map says of it what it said before, and no more


@dataclass
class _Line:
    """A line of a map: as it is written, what it says, and the fingerprint that is, if any."""

    written: str
    says: Mapping[str, Any]
    one: Fingerprint | None


def upgrade_map(map_path: str | Path, places: Iterable[str | Path]) -> list[Walk]:
    """Have each walk of a map that does not say where it came from say it, and say what was
    found out of each, in the order the map has them.

    `places` are the files to find it out from and the folders to look for them in: logs,
    notebooks, streets and the logs of a GPS, told apart by what is in them. A folder inside
    another is not looked in.

    A walk that says how it was placed is left as it is, and one that only says which log it
    is from is looked for again, since its notebook may have turned up.
    """
    files = Files(places)
    Path(map_path).stat()  # one that is not there is an error, and no reason to leave a lock
    with map_locked(map_path) as target:
        before = target.read_bytes()
        lines = [
            _Line(written, says or {}, None if says is None else fingerprint_from_json(says))
            # One byte that is no text is left where it is, as it is by whoever adds to a map.
            for written, says in map_lines(before.decode("utf-8", errors="surrogateescape"))
        ]
        held, sources = map_in(before)
        walks, replaced = [], set()
        for outing, rows in _unexplained(lines, sources).items():
            log, found = files.origin(outing, [one for _, one in rows])
            source, whole = found or (None, [])
            walks.append(Walk(outing, len(rows), None if log is None else log.name, source))
            if source is None:
                continue
            # Where the map has that source already, its line stays, and these go by it.
            usual = sources.get(source.name, source).swept
            for (line, was), one in zip(rows, whole, strict=True):
                line.written = one_line(_completed(line.says, one, usual))
                line.one = one
                replaced.add(was.source)
            if source.name not in sources:
                first = rows[0][0]
                first.written = f"{one_line(source_to_json(source))}\n{first.written}"
        if all(walk.source is None for walk in walks):
            return walks
        # The source of a walk of which only the log had been found, now that it has another.
        replaced -= {line.one.source for line in lines if line.one is not None}
        after = "".join(
            f"{line.written}\n"
            for line in lines
            if line.one is not None or not is_source_of(replaced, line.says)
        ).encode(errors="surrogateescape")
        # Read back before it takes the place of the other. The logs of some of these walks
        # may be gone, and then nothing but this file knows where they were.
        if [_as_told(one) for one in map_in(after)[0]] != list(map(_as_told, held)):
            raise UpgradeError(
                f"{map_path}: left as it was, since what was going to be written did not say "
                "the same"
            )
        if after != before:
            put_in_place(target, after)
    return walks


def says_how(map_path: str | Path, outing: str) -> bool:
    """Whether a map says how the fingerprints it has of a walk were placed, all of them."""
    held, sources = map_in(Path(map_path).read_bytes())
    said = {one.source for one in held if one.outing == outing}
    return all(name in sources and sources[name].placed is not None for name in said)


def _unexplained(
    lines: Iterable[_Line], sources: Mapping[str, Source]
) -> dict[str, list[tuple[_Line, Fingerprint]]]:
    """The lines of each walk whose placing the map does not say, by what it calls the walk.

    What a later Enodia wrote is not among them: whatever this one cannot read in the source
    it gave a walk, it is not for this one to write it again.
    """
    walks: dict[str, list[tuple[_Line, Fingerprint]]] = {}
    for line in lines:
        if line.one is None or not line.one.outing:
            continue
        source = sources.get(line.one.source)
        if source is None or (source.placed is None and source.schema <= MAP_SCHEMA):
            walks.setdefault(line.one.outing, []).append((line, line.one))
    return walks


def _completed(
    says: Mapping[str, Any], one: Fingerprint, usual: frozenset[int] | None
) -> dict[str, Any]:
    """A line of a map with what was found out of it, and all else that it said, as it said
    it, what somebody else may have put in it included."""
    made = fingerprint_to_json(one, usual)
    networks = iter(made.pop("networks"))
    row = {key: value if key in FOUND_OUT else says.get(key, value) for key, value in made.items()}
    others = {
        key: value
        for key, value in says.items()
        if key not in made and key not in FOUND_OUT and key != "networks"
    }
    written = says.get("networks", [])
    if isinstance(written, list):
        written = [
            {
                **next(networks),
                **{key: value for key, value in old.items() if key not in FOUND_OUT},
            }
            if isinstance(old, dict)
            else old
            for old in written
        ]
    return {**row, **others, "networks": written}


def _as_told(one: Fingerprint) -> tuple[object, ...]:
    """What a fingerprint says in a map of either layout, for two to be told the same by."""
    heard = tuple((n.ssid, n.bssid, n.signal_dbm, n.signal_percent) for n in one.networks)
    return one.time, one.outing, one.walk, one.place, heard


class Files:
    """The files that the walks of a map may have come from, by what each of them is."""

    def __init__(self, places: Iterable[str | Path]) -> None:
        self.logs: list[Path] = []
        self.notebooks: list[Path] = []
        self.streets: list[Path] = []
        self.tracks: list[Path] = []
        self._named: dict[Path, frozenset[bytes]] = {}
        kinds = {"log": self.logs, "streets": self.streets, "gps": self.tracks}
        named, inside = [], []
        for place in map(Path, places):
            if place.is_dir():
                there = [*sorted(place.glob("*.json*")), *sorted(place.glob("*.txt"))]
                # A pipe is no file of a walk, and opening one waits for somebody to write to it.
                inside += [one for one in there if os.path.isfile(one)]
            else:
                place.open("rb").close()  # one that was named and is not there is an error
                named.append(place)
        seen = set()
        # The ones that were named go first: a file that its folder has too is then what
        # somebody said it is, by naming it here, and not what it looks like in there.
        for path in chain(named, inside):
            if path.resolve() in seen:
                continue
            seen.add(path.resolve())
            kind = kind_of(path)
            if kind in kinds:
                kinds[kind].append(path)
            elif kind is None and (path in named or _may_be_a_notebook(path)):
                self.notebooks.append(path)

    def origin(self, outing: str, held: Sequence[Fingerprint]) -> tuple[Path | None, Found | None]:
        """The log that has a walk of a map, and where its fingerprints came from: None for the
        first when none of the logs has it, and for the second when no more is known for it,
        as when the log is of the walk and is missing some of its scans."""
        there, partly = None, None
        for log, records in self._logs_of(outing_token(outing), held):
            for result in self._placings(log, records, held):
                whole = _the_same(held, result)
                if whole is not None:
                    return log, whole
            if partly is None:
                there, partly = log, _as_heard(held, log, records)
        return there, partly

    def _logs_of(
        self, token: str, held: Sequence[Fingerprint]
    ) -> Iterator[tuple[Path, list[LogRecord]]]:
        """The logs that have a walk, by the name it wrote in them or, where it wrote none, by
        the moment of any of its scans, each with its records of it.

        The names are looked for among the bytes of each log, once. Reading a log takes some
        tenths of a second, and there can be a year of them for a map of a few.
        """
        times = {one.time for one in held}
        for log in self.logs:
            if token and not self._names(log, token):
                continue
            records = records_for_outing(read_log(log), token)
            if any(token or when in times for when in _scanned_at(records)):
                yield log, records

    def _names(self, log: Path, token: str) -> bool:
        """Whether a walk of that name is anywhere in a log."""
        if log not in self._named:
            self._named[log] = frozenset(OUTING.findall(log.read_bytes()))
        return token.encode() in self._named[log]

    def log_of(self, source: Source) -> tuple[Path, list[LogRecord], bool] | None:
        """The log that a source of a map is of, with its records of that walk, and whether it
        still says of it what it said when the walk went into the map. None where none of the
        logs has it.

        By what is in it, under whatever name it has now, and the one of the name that the map
        has for it is read first. One that says something else of the walk is given where there
        is no other: it was gone on with (`--resume`), or a line of it was lost.
        """
        changed = None
        for log in sorted(self.logs, key=lambda path: path.name != source.log.file):
            if source.outing and not self._names(log, source.outing):
                continue
            records, digest = read_walk(log, source.outing)
            if digest == source.log.sha256:
                return log, records, True
            # A walk that wrote no name is known by its log being the very one, or else by what
            # that is called, which is all that is left to tell it from any other by.
            if changed is None and records and (source.outing or log.name == source.log.file):
                changed = log, records, False
        return changed

    def notebook_of(self, source: Source) -> tuple[Path, bool] | None:
        """The notebook that the scans of a source were placed by, and whether it still says what
        it said then, or None where it is not among these or the map does not say which it was.

        By what is in it, as a log (`log_of`). One that says something else is only taken for it
        by its name: another notebook of the same corners is that of another day.
        """
        wanted = None if source.placed is None else source.placed.notebook
        if wanted is None or wanted.sha256 is None:
            return None
        changed = None
        for notebook in sorted(self.notebooks, key=lambda path: path.name != wanted.file):
            if sha256(notebook.read_bytes()).hexdigest() == wanted.sha256:
                return notebook, True
            if changed is None and notebook.name == wanted.file:
                changed = notebook, False
        return changed

    def _placings(
        self, log: Path, records: Sequence[LogRecord], held: Sequence[Fingerprint]
    ) -> Iterator[Reconciliation]:
        """A walk placed every way there is that may give the places it has in the map.

        From the fewest files to the most, and by the clock before by the networks. Where two
        of them give the same, as with streets that are drawn nowhere near, the first will do.
        """
        first, marks = min(_scanned_at(records)), button_marks(records)
        fitting = []
        for notebook in self.notebooks:
            with suppress(OSError, ValueError):  # not a notebook, or not one for this walk
                points = read_notebook(notebook, first.date(), first.tzinfo, marks)
                lengths = _stretches(held, points)
                fitting += [
                    (notebook, drawn)
                    for drawn in ([None, *self._drawn] if lengths else [])
                    if all(
                        _length(points[index], points[index + 1], drawn) == length
                        for index, length in lengths.items()
                    )
                ]
        token = next((one.outing for one in records if one.outing), "")
        for track in chain([None], self._tracks_during(held)) if fitting else ():
            for (notebook, drawn), by_movement in product(fitting, (False, True)):
                yield reconcile(log, notebook, by_movement, drawn, token, gps=track)

    @cached_property
    def _drawn(self) -> list[StreetMap]:
        return [read_streets(path) for path in self.streets]

    def _tracks_during(self, held: Sequence[Fingerprint]) -> Iterator[GpsTrack]:
        """The GPS logs that were on during a walk, each one believed as far as the clocks
        allow and then whatever they say (`--trust-clock`).

        One at a time and only when it comes to them, since reading one takes some seconds, and
        most walks were placed with none.
        """
        times = [one.time for one in held if one.time is not None]
        for path in self.tracks:
            if gps_during(path, min(times), max(times)):
                careful = GpsTrack(path)
                yield careful
                trusting = copy(careful)
                trusting.trust_clock = True
                yield trusting


def from_here(path: Path) -> str:
    """Where a file is, from the folder that somebody is in where it is inside of that."""
    try:
        return shown(str(path.relative_to(Path.cwd())))
    except ValueError:
        return shown(str(path))


def _may_be_a_notebook(path: Path) -> bool:
    """Whether a file of a folder is worth reading as one, for a file that is none of the rest."""
    try:
        if path.suffix != ".txt" or path.stat().st_size > LONGEST_NOTEBOOK:
            return False
        path.open("rb").close()
    except OSError:  # one that is not ours to read is not to stop anybody from reading the rest
        return False
    return True


def _scanned_at(records: Iterable[LogRecord]) -> list[datetime]:
    return [one.time for one in records if one.is_scan and one.time is not None]


def _stretches(held: Sequence[Fingerprint], points: Sequence[Waypoint]) -> dict[int, float | None]:
    """How long the map has each stretch of a notebook that fingerprints of it are on, or
    nothing at all when one of them is on another stretch in the map than in the notebook.

    Which stretch a scan is on, and how long that is, are the same whichever way the scans are
    shared out along it. So the notebook of another day is told in some milliseconds, where
    placing the walk by it takes most of a second for each way there is, and whoever maps the
    way to work has one for every day.
    """
    names: dict[int, tuple[str, str]] = {}
    lengths: dict[int, float | None] = {}
    for one in held:
        index = None if one.time is None else segment_of(one.time, points)
        if index is None:
            return {}
        if index not in names:
            names[index] = canonical(points[index].name, points[index + 1].name, 0.0)[:2]
            lengths[index] = one.place.length_m
        if names[index] != one.place.stretch:
            return {}
    return lengths


def _length(start: Waypoint, end: Waypoint, drawn: StreetMap | None) -> float | None:
    """How long a stretch is along these streets, or in a straight line, as a map has it."""
    length = Position(start, end, 0.0, block_line(start, end, drawn)).length_m
    return Place("", "", 0.0, length_m=length).kept.length_m


def _the_same(held: Sequence[Fingerprint], result: Reconciliation) -> Found | None:
    """The fingerprints of a map as this placing of their walk has them, or None unless it has
    every one of them as the map does.

    It can have more, since some may have been taken out of the map by hand. And three things
    that an older Enodia did another way do not make it another placing: before 0.7.0 a scan
    that swept some of the channels went in with those alone, before 0.9.0 no network had its
    frequency, and before 0.13.0 one during a stop had how much of the wait had gone by.
    """
    name = outing_name(result)
    # With no scans to look back to, each is taken as it was heard.
    for looks in (result, replace(result, scans=[])):
        prints = fingerprints_from(looks, name)
        whole = _each_in_turn(map(_where, held), ((_where(one), one) for one in prints))
        if (
            whole is not None
            and result.source is not None
            and all(map(_on_its_channels, held, whole))
        ):
            return as_added(result.source, prints), whole
    return None


def _where(one: Fingerprint) -> tuple[object, ...]:
    """What a fingerprint and the one its scan gives now have to have the same."""
    place = one.place.kept
    if is_stop(*place.stretch):
        place = replace(place, fraction=0.0)
    return _as_told(replace(one, place=place))


def _on_its_channels(old: Fingerprint, new: Fingerprint) -> bool:
    return all(
        was.frequency in (None, now.frequency)
        for was, now in zip(old.networks, new.networks, strict=True)
    )


def _each_in_turn(
    wanted: Iterable[object], made: Iterable[tuple[object, Made]]
) -> list[Made] | None:
    """What was made for each of the wanted, by what both are told by, or None where there is
    one that nothing was made for.

    Two scans of one second can have heard the same, and then nothing but the order tells
    which is which: each is given once, for as long as there is another.
    """
    there: dict[object, deque[Made]] = {}
    for told_by, one in made:
        there.setdefault(told_by, deque()).append(one)
    found = []
    for told_by in wanted:
        alike = there.get(told_by)
        if alike is None:
            return None
        found.append(alike.popleft() if len(alike) > 1 else alike[0])
    return found


def _as_heard(held: Sequence[Fingerprint], log: Path, records: Sequence[LogRecord]) -> Found | None:
    """The fingerprints of a map with what their log alone says of them, or None unless each
    is a scan of it: which cycle it was, and what it listened on. How they were placed is not
    known, and where they are is then what tells this placing from another."""
    token = next((one.outing for one in records if one.outing), "")
    scans = merged_scans([one for one in records if one.is_scan and one.time is not None])
    told_by = [(one.time, _levels(one.networks)) for one in held]
    for looks in (filled_in(scans), scans):
        heard = _each_in_turn(told_by, (((one.time, _levels(one.networks)), one) for one in looks))
        if heard is not None:
            break
    else:
        return None
    whole = [
        replace(one, networks=_from_when(one, scan), cycle=scan.cycle, swept=scan.swept)
        for one, scan in zip(held, heard, strict=True)
    ]
    read = FileRead(log.name, read_walk(log, token)[1])
    where = [
        [one.time.isoformat() if one.time else None, *one.place.stretch, one.place.fraction]
        for one in held
    ]
    name = source_name(token, read, None, where)
    source = Source(name, token, read, None, usual_sweep(whole), captures_in(records))
    return source, [replace(one, source=name) for one in whole]


def _from_when(one: Fingerprint, scan: LogRecord) -> tuple[SeenNetwork, ...]:
    """The networks of a fingerprint, each with the channel it was on and the cycle that heard
    it as its scan has them."""
    there = {network.key: network for network in scan.networks if network.identified}
    return tuple(
        replace(
            network,
            frequency=network.frequency or there[network.key].frequency,
            cycle=there[network.key].cycle,
        )
        if network.identified
        else network
        for network in one.networks
    )


def _levels(networks: Iterable[SeenNetwork]) -> frozenset[tuple[str, int | None, int | None]]:
    """What a scan heard, as a map keeps it: each network it can tell from another, and how
    loud it was."""
    heard = {one.key: (one.signal_dbm, one.signal_percent) for one in networks if one.identified}
    return frozenset((key, *level) for key, level in heard.items())


def format_upgrade(name: str, walks: Sequence[Walk]) -> str:
    """What was found out of the walks of a map, for a person to read."""
    if not walks:
        return f"Every walk in {name} says where it came from already."
    came = "it came" if len(walks) == 1 else "they came"
    lines = [f"{counted(len(walks), 'walk')} in {name} did not say where {came} from:"]
    for walk in walks:
        lines.append(f"  {outing_shown(walk.outing)}, {counted(walk.fingerprints, 'fingerprint')}")
        if walk.log is None:
            found = "no log here has it, so it stays as it was"
        elif walk.source is None:
            found = (
                f"{shown(walk.log)} has it, but not each scan as it is in the map, so it stays "
                "as it was"
            )
        elif walk.source.placed is None:
            found = f"{how_placed(walk.source)}: no notebook here gives its places"
        else:
            found = how_placed(walk.source)
        lines.append(
            textwrap.fill(
                found,
                90,
                initial_indent="    ",
                subsequent_indent="    ",
                break_long_words=False,
                break_on_hyphens=False,
            )
        )
    lines.append("Each fingerprint is where it was.")
    return "\n".join(lines)
