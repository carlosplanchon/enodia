"""Taking walks out of a map and into another, which putting the two together undoes.

A map is added to for years, and some of what is in it is wanted somewhere else, or nowhere: the
walk that was put in by the notebook of another day, the ones that somebody gave and wants back,
those from before the routers of a street were changed. A walk could only be put in. To have one
out was to make the map again without it, with the log and the notebook of all of the others at
hand.

What goes out goes into a map of its own, and nothing is thrown away. The lines of the map are
shared out between the two, each as it is to the last byte. A map without the last walk that was
added to it is the file that there was before that one, and to put back in one that `--map-merge`
made what was taken out of it gives that very file.

A walk can be cut in two by it, where what is asked for is a street. Then what the map says of the
walk goes in both parts, where it came from and which scans of it have no place, since each of the
two is a map that somebody may put into a third. One that says nothing of where it came from gets
a line that says so, and those scans are the only ones that are written again.

It is no way to keep a street from somebody who is given the map. What was heard down it goes, and
the routers of it stay wherever else they were heard: with all that three walks heard down Carlos
P. Puig out of the map of Dolores, 179 of the 200 access points of there are in it still.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from itertools import compress
from pathlib import Path

from enodia.blame import called_short, during, filled, streets_called
from enodia.compare import listed
from enodia.fingerprint import (
    Fingerprint,
    Row,
    as_bytes,
    map_locked,
    map_rows,
    outing_token,
    put_in_place,
    said_by,
    walk_of,
)
from enodia.netlog import counted, shown
from enodia.placings import MapError, a_map, read_placed, when_of
from enodia.reconcile import folded, is_stop
from enodia.same import as_one
from enodia.sources import Source, without_place


@dataclass(frozen=True)
class WalkTaken:
    """What went out of a map of one walk, and what the map has left where that was."""

    outing: str  # what the map calls it
    began: datetime | None
    ended: datetime | None
    fingerprints: int  # that went
    left: int  # and that stay, since they are of other streets than what was asked for
    stretches: int  # that the ones that went are on
    alone: int  # and of those, how many the map has nothing on now
    given_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class MapSplit:
    """What came of taking some of what is in a map out of it."""

    path: Path
    into: Path
    walks: tuple[WalkTaken, ...]  # by when they began
    outings: int  # how many walks the map has now
    fingerprints: int
    copied: bool = False  # whether it has what went into the other as well
    # The walks that went and that another laptop recorded as well, each by its name and by that
    # of the log of it that the map still has.
    beside: tuple[tuple[str, str], ...] = ()


def split_map(
    map_path: str | Path,
    into: str | Path,
    outings: Iterable[str] = (),
    given_by: str | None = None,
    street: str = "",
    copy: bool = False,
) -> MapSplit:
    """Take some of what is in a map out of it and put that in another, which is made for it and
    is never a file that was there.

    :param outings: the walks to take, each by how its name begins, or by how the moment that it
        began at does: "2026-09" is every walk of that month.
    :param given_by: only what the map says is from somebody (`merge_maps`).
    :param street: only what was heard down a street, or down the stretches with these words
        between their two corners, as `blame_stretches` finds them.
    :param copy: whether the map stays as it is, with what goes into the other.

    Of what is asked for in more than one of these ways it is what is all of it at once.
    """
    os.stat(map_path)  # or there would be a lock beside a map that is not there
    with nullcontext(Path(map_path)) if copy else map_locked(map_path) as target:
        was = target.read_bytes()
        read: dict[str, Row] = {}  # what each line says, in whichever of the maps it ends
        rows = list(map_rows(was, read))
        a_map(map_path, rows)  # which is what says of a log that it is one
        asked = _Asked(str(map_path), tuple(outings), given_by, street)
        found = _Found.of(rows, asked)
        named = found.with_what_is_cut_named(map_path)
        if named is not None:
            found = _Found.of(list(map_rows(named, read)), asked)
        if not copy and all(found.taken):
            raise MapError(
                f"that is all there is in {map_path}, and nothing would be left of it. To have it "
                "under another name is to rename the file"
            )
        part, rest = found.shared_out()
        for written, went in ((part, True), (rest, False)):
            # Read back before anything is written, as whoever has either of the two will.
            if said_by(map_rows(written, read))[0] != found.prints_that(went):
                raise MapError(
                    f"{map_path}: left as it was, since what was going to be written did not say "
                    "the same"
                )
        _make(Path(into), part)
        if not copy:
            try:
                put_in_place(target, rest)
            except BaseException:
                # What stopped it may have come once the map was the other one already, and then
                # this is where those walks are.
                if target.read_bytes() == was:
                    Path(into).unlink()
                raise
    return found.told(Path(map_path), Path(into), copy)


@dataclass(frozen=True)
class _Asked:
    """What somebody wants of a map, and what the map is called."""

    path: str
    outings: tuple[str, ...]
    given_by: str | None
    street: str

    def of(
        self,
        known: Sequence[Fingerprint],
        walks: Sequence[str],
        sources: Mapping[str, Source],
    ) -> list[bool]:
        """Whether each fingerprint of the map is what is asked for, given which walk each is of."""
        names: dict[str, set[str]] = {}
        given: dict[str, set[str]] = {}
        for one, walk in zip(known, walks, strict=True):
            names.setdefault(walk, set()).add(one.as_written.outing)
            source = sources.get(one.source)
            given.setdefault(walk, set()).update(() if source is None else source.given_by)
        wanted = set(names)
        if self.outings:
            wanted &= {walk for said in self.outings for walk in self._called(said, names)}
        if self.given_by is not None:
            wanted &= self._from(self.given_by, given)
        stretches = {one.place.key for one in known}
        if self.street:
            stretches &= streets_called((one.place for one in known), self.street)
            if not stretches:
                raise MapError(
                    f'{self.path} has no street called "{shown(self.street)}", and no corner. '
                    "--map-blame says which it has"
                )
        taken = [
            walk in wanted and one.place.key in stretches
            for one, walk in zip(known, walks, strict=True)
        ]
        if not any(taken):
            raise MapError(f"nothing in {self.path} is all of what was asked for at once")
        return taken

    def _called(self, said: str, names: Mapping[str, Iterable[str]]) -> set[str]:
        """The walks that somebody means: the one whose name begins as they wrote it, as `--outing`
        has it of the walks of a log, or every one that began when they say."""
        by_name, by_when = set(), set()
        for walk, every in names.items() if said else ():
            for name in every:
                token = outing_token(name)
                if token == said:
                    return {walk}
                if token.startswith(said):
                    by_name.add(walk)
                if name.startswith(said.replace(" ", "T")):  # which has when it began first
                    by_when.add(walk)
        found = by_name | by_when
        if not found:
            raise MapError(
                f'no walk of {self.path} has a name that begins with "{shown(said)}", and none '
                "began then. --map-blame says which it has"
            )
        if by_name and len(found) > 1:
            those = sorted(called_short(min(names[walk])) for walk in found)
            raise MapError(
                f'"{shown(said)}" begins the name of {len(found)} walks of {self.path}: '
                f"{listed(those)}. It takes more of the name of one"
            )
        return found

    def _from(self, who: str, given: Mapping[str, Iterable[str]]) -> set[str]:
        """The walks that a map says are from somebody."""
        found = {
            walk for walk, names in given.items() if folded(who) in {folded(name) for name in names}
        }
        if not found:
            there = sorted({shown(name) for names in given.values() for name in names})
            has = f"It has some from {listed(there)}" if there else "It says of none who it is from"
            raise MapError(f"{self.path} has no walk from {shown(who)}. {has}")
        return found


@dataclass(frozen=True)
class _Found:
    """A map, and which of its fingerprints are what was asked for."""

    rows: Sequence[Row]
    sources: Mapping[str, Source]
    prints: Sequence[Fingerprint]  # as each is written
    known: Sequence[Fingerprint]  # with each corner and each walk under one name (`enodia.same`)
    walks: Sequence[str]  # which one each is of
    taken: Sequence[bool]

    @classmethod
    def of(cls, rows: Sequence[Row], asked: _Asked) -> _Found:
        prints, sources = said_by(rows)
        known = as_one(prints, sources)
        walks = [walk_of(one.outing, sources.get(one.source)) for one in prints]
        return cls(rows, sources, prints, known, walks, asked.of(known, walks, sources))

    def prints_that(self, went: bool) -> list[Fingerprint]:
        """The fingerprints that go into the other map, or the ones that stay."""
        return list(compress(self.prints, (goes is went for goes in self.taken)))

    def _walks_that(self, went: bool) -> set[str]:
        """The walks that have some of theirs among those."""
        return set(compress(self.walks, (goes is went for goes in self.taken)))

    def with_what_is_cut_named(self, path: str | Path) -> bytes | None:
        """The map with a source for the scans that name none, where their walk goes in part, or
        None where there are none of those.

        All that the source says is that nothing is known, and it is the one that they have as
        soon as the map is put together with another (`read_placed`). It goes by where they all
        are, there being nothing else to tell that placing of the walk by, so each half of them
        would have had another, and been a placing of its own to whoever puts the two together.
        """
        cut = self._walks_that(True) & self._walks_that(False)
        lines = [row.line for row in self.rows]
        untold: dict[str, list[int]] = {}
        walks = iter(self.walks)
        for at, (_, one, _) in enumerate(self.rows):
            # One that does not say when it was, or of what walk, has one that goes by itself.
            if isinstance(one, Fingerprint) and next(walks) in cut and one.outing and one.time:
                if not one.source:
                    untold.setdefault(one.outing, []).append(at)
        for rows in untold.values():
            left = iter(rows)
            for copy in read_placed(path, (self.rows[at] for at in rows))[0]:
                said = f"{copy.line}\n"
                for scan in (scan for scans in copy.scans.values() for scan in scans):
                    lines[next(left)] = said + scan.line
                    said = ""
        return as_bytes(lines) if untold else None

    def shared_out(self) -> tuple[bytes, bytes]:
        """The lines of what goes, and those of what stays, in the order that the map has them.

        A source is where any of its scans is. It says of some that they have no place as well,
        and that is said of a walk: wherever there is some of that walk it is said there too, or
        whoever has the scans in a map from before would have them back by one part and not by the
        other. One with nothing of it left in the map, and what is of no walk, stays, unless all
        of its walk goes.
        """
        names = {went: {one.source for one in self.prints_that(went)} for went in (True, False)}
        walks = {went: self._walks_that(went) for went in (True, False)}

        def has(went: bool, source: Source) -> bool:
            walk = walk_of("", source)
            return source.name in names[went] or bool(without_place(source) and walk in walks[went])

        parts: dict[bool, list[str]] = {True: [], False: []}
        taken = iter(self.taken)
        for line, said, _ in self.rows:
            if isinstance(said, Fingerprint):
                parts[next(taken)].append(line)
                continue
            goes = stays = False
            if said is not None:
                walk = walk_of("", said)
                whole = walk in walks[True] - walks[False]
                goes, stays = has(True, said) or whole, has(False, said)
            if goes:
                parts[True].append(line)
            if stays or not goes:
                parts[False].append(line)
        return as_bytes(parts[True]), as_bytes(parts[False])

    def told(self, path: Path, into: Path, copied: bool) -> MapSplit:
        """What there is to say of it."""
        went: dict[str, list[Fingerprint]] = {}
        left: dict[str, list[Fingerprint]] = {}
        for one, walk, goes in zip(self.known, self.walks, self.taken, strict=True):
            (went if goes else left).setdefault(walk, []).append(one)
        stays = [one for some in left.values() for one in some]
        there = {one.place.key for one in stays}
        walks = []
        for walk, some in went.items():
            times = [one.time for one in some if one.time is not None]
            stretches = {one.place.key for one in some if not is_stop(*one.place.key)}
            said = [self.sources[name] for name in {one.source for one in some} & {*self.sources}]
            walks.append(
                WalkTaken(
                    min(one.as_written.outing for one in some),
                    min(times, default=None),
                    max(times, default=None),
                    len(some),
                    len(left.get(walk, ())),
                    len(stretches),
                    len(stretches - there),
                    tuple(sorted({who for one in said for who in one.given_by})),
                )
            )
        # A walk that two laptops recorded is one, and what was asked for was one log of it.
        beside = {
            (called_short(gone[0].as_written.outing), called_short(kept[0].as_written.outing))
            for walk, gone in went.items()
            for other, kept in left.items()
            if gone[0].outing and gone[0].outing == kept[0].outing
            if walk not in left and other not in went
        }
        has = self.known if copied else stays
        return MapSplit(
            path,
            into,
            tuple(sorted(walks, key=lambda one: (when_of(one.began), one.outing))),
            len({one.outing for one in has}),
            len(has),
            copied,
            tuple(sorted(beside)),
        )


def _make(path: Path, written: bytes) -> None:
    """A new map with this in it, which only its owner can read, as any that is made
    (`put_in_place`). It is on the disk when this is over, so that no map loses a walk which is
    not in the other yet, or it is not there."""
    try:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise MapError(
            f"{path} is there already and was left alone. What goes out of a map goes into one "
            "that is made for it, which --map-merge puts into any other"
        ) from None
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(written)
            out.flush()
            os.fsync(handle)
        folder = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


# --- For a person to read ------------------------------------------------------


def format_split(split: MapSplit) -> str:
    """What came of taking some of a map out of it, for a person to read."""
    path, into = shown(str(split.path)), shown(str(split.into))
    lines = [
        f"Copied from {path} into {into}:"
        if split.copied
        else f"Taken out of {path} and put in {into}:"
    ]
    for one in split.walks:
        lines.append(f"  {called_short(one.outing)}, {during(one.began, one.ended)}")
        lines.append(filled(_taken(one, split.copied), "    "))
        if one.given_by:
            lines.append(filled(f"given by {listed([shown(who) for who in one.given_by])}", "    "))
    for gone, kept in split.beside:
        has = "it has both" if split.copied else "it still has that one"
        lines.append(filled(f"{kept} is another log of the walk of {gone}, and {has}.", "  "))
    if split.copied:
        lines.append("  The map is as it was.")
    else:
        now = f"{counted(split.outings, 'walk')} and {counted(split.fingerprints, 'fingerprint')}"
        lines.append(filled(f"The map has {now} now. --map-merge {into} puts it back.", "  "))
    return "\n".join(lines)


def _taken(one: WalkTaken, copied: bool) -> str:
    """What there was of a walk, and what the map is left with where that was."""
    whole = one.fingerprints + one.left
    said = (
        f"{one.fingerprints} of its {whole} fingerprints"
        if one.left
        else counted(one.fingerprints, "fingerprint")
    )
    if not one.stretches:
        return f"{said}, all of them at a stop"
    said += f" on {counted(one.stretches, 'stretch', 'stretches')}"
    if copied or not one.alone:
        return said
    many = "all" if one.alone == one.stretches else str(one.alone)
    if one.stretches == 1:
        return f"{said}, which the map has nothing on now"
    return f"{said}, {many} of which the map has nothing on now"
