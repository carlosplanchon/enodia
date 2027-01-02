"""A Wi-Fi fingerprint map: where you are, from what you can hear.

Reconciling a walk turns a log into a map. This turns the map back into a
compass. Every scan a reconciliation placed is already a fingerprint, the set of
access points in view with their strengths, tied to a place, so a map is nothing
but those scans kept. Given a fresh scan, the nearest fingerprints say where you
probably stand.

This is scene analysis, not trilateration: it never asks where an access point
is, only whether this pattern has been heard before and where. That sidesteps
the weakest part of the model (a centroid is pulled towards the middle of its
sightings, and a straight street cannot say which side of it a router is on),
and it degrades into the answer this project actually wants, a fraction of the
way between two street crossings, with no coordinates anywhere.

What it cannot do is worth saying plainly. It only places you where you have
already walked. Fingerprints rot, since routers are replaced and moved. Signal
strengths are not comparable between one radio and another, which is why which
networks are in view counts for more here than how loud they are. And the floor
on its accuracy is the error of the reconciliation that placed the fingerprints,
not anything about the matching.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import stat
import tempfile
import textwrap
import time
from collections import Counter, deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cached_property, partial
from itertools import accumulate, pairwise, repeat
from math import cos, exp, log, radians, sqrt
from pathlib import Path
from statistics import fmean, mean, median
from typing import Any, NamedTuple, Self, overload

import ifpeek

from enodia.channels import ChannelPlanner, scan_with
from enodia.geocode import MAX_WALKING_SPEED_MS
from enodia.netlog import (
    LogRecord,
    SeenNetwork,
    _refuse_constant,
    counted,
    frequencies,
    integer,
    lines_of,
    network_from_json,
    number,
    one_line,
    parse_timestamp,
    read_log,
    readable,
    records_for_outing,
    said_in,
    seen_network,
    shown,
    text,
)
from enodia.provenance import software
from enodia.reconcile import (
    NotebookError,
    Reconciliation,
    Whereabouts,
    canonical,
    confusable_crossings,
    corner_streets,
    describe_fraction,
    distance_metres,
    filled_in,
    folded,
    format_confusable,
    is_stop,
    merged_scans,
    plain_name,
    reconcile,
    signal_weight,
    swept_by_any,
)
from enodia.same import (
    Corners,
    as_one,
    corners_of,
    length_of,
    made_beside,
    notebook_of,
    on_the_ground,
    one_again,
    who_say_where,
)
from enodia.sources import (
    PLACED_BY,
    FileRead,
    Source,
    Taken,
    all_said,
    has_no_place,
    in_place_of,
    outing_token,
    precedence,
    source_from_json,
    source_name,
    source_to_json,
    walk_of,
    without_place,
)
from enodia.streets import BLOCK_M, EARTH_RADIUS_M, StreetMap

# --- A place, in a frame that does not depend on which walk saw it -----------

# How near a mark an answer has to be for it to be said as that mark: "at the
# corner of" rather than "97% of the way". Measured on the sample and on the
# Dolores outing, held out as `--check-map` holds them: at 15 m, 21 of 26
# answers said at a corner on the sample had the scan within 25 m of it, and at
# 30 m only 37 of 57. The real outing was flat either side, 63% at 15 m and 65%
# at 20 m. Placed by the levels and at the pace it has now, as `--watch` runs,
# 15 m is right two times in three on both.
AT_CORNER_M = 15.0


@dataclass(frozen=True)
class Place:
    """Somewhere on a stretch of street, as a map file holds it."""

    name_from: str
    name_to: str
    fraction: float
    lat: float | None = None
    lon: float | None = None
    length_m: float | None = None

    @property
    def stretch(self) -> tuple[str, str]:
        """The stretch this place is on, named as the notebook named it."""
        return (self.name_from, self.name_to)

    # Kept once worked out: the names are folded letter by letter, and checking
    # a map asks every place of it for its stretch, again for every scan.
    @cached_property
    def key(self) -> tuple[str, str]:
        """What decides whether two places are on the same stretch of street."""
        return (folded(self.name_from), folded(self.name_to))

    @property
    def coordinates(self) -> tuple[float, float] | None:
        if self.lat is None or self.lon is None:
            return None
        return (self.lat, self.lon)

    @property
    def kept(self) -> Place:
        """This place with the digits a map keeps of it, none of which is as much as ten
        centimetres of a block, and what it reads as once it was written in one."""
        lat, lon = self.coordinates or (None, None)
        return replace(
            self,
            fraction=round(self.fraction, 4),
            lat=None if lat is None else round(lat, 6),
            lon=None if lon is None else round(lon, 6),
            length_m=None if self.length_m is None else round(self.length_m, 1),
        )

    def metres(self, fraction: float) -> float | None:
        """A fraction of this stretch in metres, when its length is known."""
        return None if self.length_m is None else fraction * self.length_m

    def corner(self, within_m: float = AT_CORNER_M) -> str | None:
        """The mark this place is at, when it is near enough to one to say so, or None.

        Near enough is `within_m` along the stretch, and on a stretch too short to
        be anywhere else, the nearer of its two marks.
        """
        length = self.length_m if self.length_m else BLOCK_M
        to_first, to_second = self.fraction * length, (1.0 - self.fraction) * length
        if min(to_first, to_second) > within_m:
            return None
        return self.name_from if to_first <= to_second else self.name_to

    def describe(self) -> str:
        return describe_fraction(self.name_from, self.name_to, self.fraction)


@dataclass(frozen=True)
class Fingerprint:
    """One scan, and the place it was taken from."""

    place: Place
    networks: tuple[SeenNetwork, ...]
    outing: str = ""
    walk: str = ""
    time: datetime | None = None
    # Which source of the map it is of (`enodia.sources`), "" in a map from before they were
    # said, and the cycle of the scan in the log of that. `swept` is the frequencies it
    # listened on, its own scan's and the ones filled in: a network on one of them that is
    # not here was not in view, and of one on any other this says nothing. None where the
    # radio could not say, and in a map from before this was kept.
    source: str = ""
    cycle: int | None = None
    swept: frozenset[int] | None = None
    # As its own notebook has it, where a map that was read calls its corners or its walk
    # otherwise (`enodia.same`), or None. What it is called is no part of what it is.
    written: Fingerprint | None = field(default=None, compare=False, repr=False)

    @property
    def as_written(self) -> Fingerprint:
        """This one in the words of its own walk, as the map file has it."""
        return self.written or self

    # Both worked out once and kept, as `StreetMap.runs` is. A fingerprint never
    # changes, and each of these is asked for again every time a scan is set
    # against it: on the first real map a single column of `--check-map` built
    # half a million of these sets out of the same five hundred fingerprints,
    # and that was about half of the time it took. Neither is a field, so
    # neither is part of what makes two fingerprints equal, and the set is
    # frozen so that nobody handed the kept one can change it for everybody else.
    @cached_property
    def keys(self) -> frozenset[str]:
        return frozenset(network.key for network in self.networks if network.identified)

    @cached_property
    def signals(self) -> Mapping[str, float | None]:
        return {
            n.key: (n.strength if n.has_signal else None) for n in self.networks if n.identified
        }

    @cached_property
    def heard(self) -> frozenset[Loudness]:
        """What it heard, for the same scan in another map to be known by (`one_scan`)."""
        return heard_in(self.networks)

    @cached_property
    def recording(self) -> object:
        """Which recording of its pass it is of, or "" where it names no walk.

        What two laptops heard going down one block is one pass of it and two recordings, and a
        look is at one of them (`Look`): the scans of one card beside those of another are not what
        the walk heard there, and a scan like the one and not like the other is as like the walk as
        it is that one. What one card heard is one, by however many notebooks the map has it.
        """
        return (self.walk, walk_of(self.as_written.outing), self.place.key) if self.walk else ""

    @cached_property
    def _by_frequency(self) -> Mapping[int | None, frozenset[str]]:
        found: dict[int | None, set[str]] = {}
        for network in self.networks:
            if network.identified:
                found.setdefault(network.frequency, set()).add(network.key)
        return {frequency: frozenset(keys) for frequency, keys in found.items()}

    @cached_property
    def listened_on(self) -> frozenset[int] | None:
        """The frequencies it listened on, as of a scan that is set against it (`listened`): what
        was swept, and wherever it heard something. None where it does not say."""
        if self.swept is None:
            return None
        return _with_heard(self.swept, self.networks)

    def keys_on(self, frequencies: AbstractSet[int]) -> frozenset[str]:
        """The networks a scan that listened on `frequencies` could have heard here: the
        ones on those frequencies, and every one this fingerprint kept no frequency for,
        which is every network of a map written before the map kept them."""
        off = [
            keys
            for frequency, keys in self._by_frequency.items()
            if frequency is not None and frequency not in frequencies
        ]
        return self.keys.difference(*off) if off else self.keys


# A network that can be told from another, and how loud it was, in each of the two units.
Loudness = tuple[str, int | None, int | None]


def heard_in(networks: Iterable[SeenNetwork]) -> frozenset[Loudness]:
    """What a scan heard, as a map keeps it: each network it can tell from another, and how
    loud it was."""
    heard = {one.key: (one.signal_dbm, one.signal_percent) for one in networks if one.identified}
    return frozenset((key, *level) for key, level in heard.items())


def one_scan(one: Fingerprint, other: Fingerprint) -> bool:
    """Whether two fingerprints of one walk and of one second are the one scan of it.

    A walk and a second were taken to be a scan, and they can be two. A log says when to the
    second if it is from before Enodia 0.11.0 or was made to share, and the second and the third
    outing of Dolores have two scans in 360 of those. Two are told apart by their cycles, then:
    a walk goes on counting where it was left, and a log made to share has the numbers that it
    had.

    A map up to Enodia 0.16.0 has no cycles, and there it is by what they heard. In a map of each
    of the 35 versions there have been, the 4,808 scans of the three outings heard the same
    networks as loud as in one of this, but for 163 that had a part of them up to 0.6.1, before
    a scan was filled in with the channels that it did not sweep. So the one that heard a part
    of what the other did is that one, unless it says the channel of any: no map did before
    0.9.0, and since then a scan has all that it heard. Nor is one that heard nothing, which is
    a part of whatever another did: 3 of those 360 pairs have one, and it took the place of the
    one that had heard something. In 3 more the two heard the same. Nothing tells those from one
    scan in two maps, and they are taken for one.
    """
    if one.cycle is not None and other.cycle is not None:
        return one.cycle == other.cycle
    less, more = sorted((one, other), key=lambda each: len(each.heard))
    if not less.heard or any(network.frequency is not None for network in less.networks):
        return less.heard == more.heard
    return less.heard <= more.heard


def told_apart(
    placings: Iterable[Iterable[Fingerprint]],
) -> list[dict[Taken, list[Fingerprint]]]:
    """What each of some placings of a walk has, by which scan of it that is: the same one in
    every placing that has it. One that does not say when it was is none of them. Two that one
    placing has of a second are two where they can be, though what they heard was the same."""
    first: dict[datetime, list[Fingerprint]] = {}  # the first there was of each scan
    found = []
    for prints in placings:
        scans: dict[Taken, list[Fingerprint]] = {}
        for one in prints:
            if one.time is None:
                continue
            then = first.setdefault(one.time, [])
            same = [(one.time, at) for at, other in enumerate(then) if one_scan(one, other)]
            if not same:
                same = [(one.time, len(then))]
                then.append(one)
            free = (scan for scan in same if scan not in scans)
            scans.setdefault(next(free, same[0]), []).append(one)
        found.append(scans)
    return found


def _with_heard(swept: frozenset[int], networks: Iterable[SeenNetwork]) -> frozenset[int]:
    """What was swept, and every frequency that something was heard on: the very set it was
    given where that has them all, which is nearly always, and is then the same one for every
    fingerprint of a walk."""
    heard = {network.frequency for network in networks if network.frequency is not None}
    return swept if heard <= swept else swept | heard


# --- Building the map --------------------------------------------------------


def outing_name(result: Reconciliation) -> str:
    """What to call this outing in the map: when it began, and which walk it was.

    Not the log's filename. `--log walk.jsonl` reused every week would give every
    outing the same name, and then the map would refuse the second one as
    already added, while `check_map` would take two different walks for one and
    hold them out together.

    Nor the clock alone, which is what this was and what it could not carry. The
    timestamp has one second of resolution and two walks can begin inside one
    second, so the walk itself says who it is: the loop writes a token on every
    scan it records, and it is put after the date, which stays because a name in
    the map that a person can recognise is worth the nine characters. A log
    written before the token existed still falls back to the clock, the way
    `merged_scans` falls back to it for a log written before `cycle` did.
    """
    if not result.placed:
        return ""
    scan = result.placed[0].scan
    when = scan.time
    if when is None:  # pragma: no cover - reconcile places no scan without a time
        return ""
    return f"{when.isoformat()}/{scan.outing}" if scan.outing else when.isoformat()


def _held_as(
    there: Iterable[Fingerprint],
    said: Mapping[str, Source],
    name: str,
    source: Source | None,
    prints: Iterable[Fingerprint],
) -> str | None:
    """The name a map already holds these scans under, or None when it does not hold them.

    Under this very name, or under another one of the same walk with one of these
    scans, which is that one whatever the outing was called when it went in
    (`one_scan`). See `add_outing`. A walk that went in as two, by a notebook for
    each half, can have scans here of both, once one of the two is corrected: it is
    the half that has the most of them.
    """
    walk = walk_of(name, source)
    taken: dict[datetime | None, list[Fingerprint]] = {}
    for one in prints:
        if one.time is not None:
            taken.setdefault(one.time, []).append(one)

    def is_of_these(one: Fingerprint) -> bool:
        if one.time not in taken or walk_of(one.outing, said.get(one.source)) != walk:
            return False
        return any(one_scan(one, other) for other in taken[one.time])

    held = Counter(
        one.outing for one in there if one.outing and (one.outing == name or is_of_these(one))
    )
    return held.most_common(1)[0][0] if held else None


def fingerprints_from(result: Reconciliation, outing: str) -> list[Fingerprint]:
    """Every placed scan of one reconciliation, as one fingerprint each.

    One per placed scan, with no regrouping here, because the grouping is
    already done: `reconcile` runs `merged_scans` first, which folds each
    cycle's interfaces into a single record. Doing it again on the timestamp
    undid that, since the log keeps time to the second and two cycles can share
    one. The second place then vanished and its networks were transplanted onto
    the first, which is the mistake `cycle` was introduced to end, one layer
    further down.

    Each with what was in view on the channels its scan did not sweep, from the
    scans before it (`filled_in`), the ones before the first crossing included.

    One taken during a stop (`is_stop`) is at that corner, and how much of the
    wait had gone by is not kept: it would read as a share of a block.
    """
    source = "" if result.source is None else result.source.name
    # By identity: `reconcile` places its own scans, the very objects. A
    # reconciliation built with placed scans that are not among its scans has
    # them taken as they are.
    whole = {
        id(scan): filled for scan, filled in zip(result.scans, filled_in(result.scans), strict=True)
    }
    prints = []
    for placed_scan in result.placed:
        scan = whole.get(id(placed_scan.scan), placed_scan.scan)
        when, position = scan.time, placed_scan.position
        name_from, name_to, fraction = canonical(
            position.start.name, position.end.name, position.fraction
        )
        if is_stop(name_from, name_to):
            fraction = 0.0
        length = position.length_m
        place = position.coordinates
        networks = {network.key: network for network in scan.networks if network.identified}
        segment = result.waypoints.index(position.start)
        prints.append(
            Fingerprint(
                Place(
                    name_from,
                    name_to,
                    fraction,
                    None if place is None else place[0],
                    None if place is None else place[1],
                    length,
                ),
                tuple(networks.values()),
                outing,
                f"{outing}#{segment}",
                when,
                source,
                scan.cycle,
                scan.swept,
            )
        )
    return prints


def usual_sweep(fingerprints: Iterable[Fingerprint]) -> frozenset[int] | None:
    """What most of the fingerprints of a walk listened on, for its source to say once."""
    times: Counter[frozenset[int]] = Counter()
    for one in fingerprints:
        if one.swept is not None:
            times[one.swept] += 1
    if not times:
        return None
    # The same one every time where two are as many: one log makes one map, byte for byte.
    return min(times, key=lambda swept: (-times[swept], sorted(swept)))


def fingerprint_to_json(
    fingerprint: Fingerprint, usual: frozenset[int] | None = None
) -> dict[str, Any]:
    """A fingerprint as the line of a map that it is, one of a source whose fingerprints
    listened on the `usual` frequencies where they do not say otherwise.

    In the words of its own notebook, whatever the map that it was read out of calls its corners
    (`enodia.same`): those are worked out again out of whatever map it goes into."""
    fingerprint = fingerprint.as_written
    place = fingerprint.place.kept
    record: dict[str, Any] = {}
    if fingerprint.time is not None:
        record["time"] = fingerprint.time.isoformat()
    record.update(outing=fingerprint.outing, walk=fingerprint.walk)
    if fingerprint.source:
        record["source"] = fingerprint.source
    if fingerprint.cycle is not None:
        record["cycle"] = fingerprint.cycle
    record.update({"from": place.name_from, "to": place.name_to})
    record["fraction"] = place.fraction
    if place.coordinates is not None:
        record.update(lat=place.lat, lon=place.lon)
    if place.length_m is not None:
        record["length_m"] = place.length_m
    if fingerprint.swept != usual:
        # Null for one whose radio could not say, among others that could.
        record["swept"] = None if fingerprint.swept is None else sorted(fingerprint.swept)
    networks = []
    for network in fingerprint.networks:
        entry: dict[str, Any] = {"ssid": network.ssid, "bssid": network.bssid}
        # Kept, though it says nothing about where you are: it says where to
        # listen for the network, which a scan of some channels has to know to
        # tell a network it did not hear from one it did not ask about.
        if network.frequency is not None:
            entry["frequency"] = network.frequency
        if network.signal_dbm is not None:
            entry["signal_dbm"] = network.signal_dbm
        if network.signal_percent is not None:
            entry["signal_percent"] = network.signal_percent
        if network.cycle is not None:
            entry["cycle"] = network.cycle
        networks.append(entry)
    record["networks"] = networks
    return record


@contextmanager
def map_locked(path: str | Path) -> Iterator[Path]:
    """Hold the map while it is read, added to and put back, and say which file it is.

    Adding an outing is a read, a change and a write, and two of those running
    at once both read the map as it was, both wrote their own outing onto that,
    and the second one to finish left the first one's walk nowhere: no error,
    no warning, a map quietly missing an outing somebody walked. A lock beside
    the file closes that window, and closes the one where both of them decide
    the outing is not on the map yet and both add it.

    The lock is its own file rather than the map itself, because the map is
    replaced rather than written in place, and a lock on the old file protects
    nothing once the name points at a new one.

    The file is the one the name leads to, where the name is a link: a map kept
    in a folder that is synchronised, and called from here. Up to Enodia 0.16.0
    the file that was moved into place took the place of the link, and the map
    the link was of never had the walk.
    """
    target = Path(os.path.realpath(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(target.with_name(target.name + ".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield target
    finally:
        os.close(handle)


class OtherNamesError(ValueError):
    """What was to go into a map has names for its access points that none in the map can have."""


# What an access point goes by in a map: the name that an export gave it (`Names.of`), or its
# address, which can also be one of those, made to look like an address (`--mac-shaped`).
SHAPES = {
    "names given by --export-public": re.compile(r"ap-[0-9a-f]{12}"),
    "addresses": re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}"),
}
# What the access points of a walk go by: the key their names were made with, where its source
# says one, and what they look like, where that is one of those.
Naming = tuple[str | None, str | None]


def namings(prints: Iterable[Fingerprint], sources: Mapping[str, Source]) -> set[Naming]:
    """What the access points of each of the walks of a map go by."""
    found: dict[tuple[str, str], str | None] = {}
    for one in prints:
        walk = one.outing, one.source
        if found.get(walk) is None:
            found[walk] = next(
                (
                    shape
                    for network in one.networks
                    for shape, looks_so in SHAPES.items()
                    if network.bssid and looks_so.fullmatch(network.bssid)
                ),
                None,
            )
    return {
        (sources[source].pseudonyms if source in sources else None, shape)
        for (_, source), shape in found.items()
    }


def never_alike(these: Collection[Naming], those: Collection[Naming]) -> tuple[str, str] | None:
    """What the access points of some walks go by and what those of some others do, in words,
    where that says that none of the one can be one of the other. None where one may be.

    A scan is found on a map by the access points the two have in common, so walks that can
    have none are two maps in one file, and each is of no use to whoever is looked up by the
    names of the other. Nor does it do no harm. Every seventh scan of the third outing of
    Dolores was 17.5 m off, at the median, on the map of the first, 14.1 m with the second in it
    as well, and 21.7 m with the second in it under the names of another key.
    """

    def apart(one: Naming, other: Naming) -> bool:
        return any(this and that and this != that for this, that in zip(one, other, strict=True))

    if not these or not those or not all(apart(one, other) for one in these for other in those):
        return None
    (key, shape), (other_key, other_shape) = min(these, key=str), min(those, key=str)
    if key and other_key and key != other_key:
        return f"names made with {shown(key)}", f"names made with {shown(other_key)}"
    return str(shape), str(other_shape)


def write_map(
    path: str | Path,
    fingerprints: Iterable[Fingerprint],
    unless_outing: str | None = None,
    sources: Iterable[Source] = (),
    instead: bool = False,
) -> int:
    """Add fingerprints to a map file, all of them or none, and say how many.

    Each of `sources` goes in before the first of its fingerprints, and one that has none
    here does not go in. None of them goes in when the map holds `unless_outing` already, or
    else, with `instead`, these take the place of what it had of that outing
    (`_in_their_place`).

    One JSON object per line, the same shape as everything else Enodia writes.
    Unlike the log, which is appended to line by line because a walk that loses
    power should keep everything already written, this is written whole to a
    file beside it and moved into place. `add_to_map` treats a map holding any
    of an outing's fingerprints as holding the outing, so an append that stopped
    half way through left a walk a third of the way in and no way to finish it:
    running the command again found the outing already there and added nothing.
    Either the whole walk is on the map or none of it is, and the second is a
    state the same command can still repair.
    """
    prints, named = list(fingerprints), {one.name: one for one in sources}
    if not prints:
        return 0
    # The read, the change and the write, with the map held for all three.
    with map_locked(path) as target:
        before = target.read_bytes() if target.exists() else b""
        rows = list(map_rows(before))
        there, said = said_by(rows)
        apart = never_alike(namings(prints, named), namings(there, said))
        if apart is not None:
            raise OtherNamesError(
                f"the access points of that walk go by {apart[0]}, and those of {path} by "
                f"{apart[1]}, so no scan of the one could be found by the other. It goes into a "
                "map of its own, which --map names"
            )
        if unless_outing is not None:
            # Asked under the lock and not before it, so that two runs adding the
            # same outing cannot both find it absent and both put it on.
            source = named.get(prints[0].source)
            if not instead and _held_as(there, said, unless_outing, source, prints) is not None:
                return 0
            rows, changed = _in_their_place(rows, prints, unless_outing, named)
            if not changed:
                return 0
            there, said = said_by(rows)
            before = as_bytes(row.line for row in rows)
        # As it was to the last byte, one that is no text among them. The map used to be put
        # into words for this and back, and one such byte in it, which is no obstacle to
        # finding yourself on that map, was the end of adding to it.
        if before and not before.endswith(b"\n"):
            before += b"\n"
        # A source that nothing in the map is of any more is said again. Its walk was taken out
        # by hand and is back, as this Enodia places it, which may not be the one it names.
        held = {one.source for one in there}
        already = {name: source for name, source in said.items() if name in held}
        added = "".join(f"{line}\n" for line in as_lines(prints, named.values(), already))
        put_in_place(target, before + added.encode())
    return len(prints)


def _in_their_place(
    rows: Sequence[Row], prints: Sequence[Fingerprint], outing: str, sources: dict[str, Source]
) -> tuple[list[Row], bool]:
    """The lines of a map without what these fingerprints of a walk go in the place of
    (`in_place_of`), and whether that leaves anything to be written.

    Their source, one of `sources`, comes to say what that was, and who the map has the walk
    from. Where the map has each of them as they are, and in no other way, all there may be to
    add is from whom.
    """
    said, source = said_by(rows)[1], sources.get(prints[0].source)
    token, which = outing_token(outing), walk_of(outing, source)
    walk: dict[tuple[str, str], list[tuple[str, Fingerprint]]] = {}
    for line, one, _ in rows:
        if isinstance(one, Fingerprint) and (
            one.outing == outing or walk_of(one.outing, said.get(one.source)) == which
        ):
            walk.setdefault((one.outing, one.source), []).append((line, one))
    whole = all_said(one for _, one, _ in rows if isinstance(one, Source))
    held = {
        key: whole.get(key[1]) or untold(token, [one for _, one in scans])
        for key, scans in walk.items()
    }
    # One that has no scan left, and says of some that they have no place (`Replaced.dropped`).
    named = {one.source for _, one, _ in rows if isinstance(one, Fingerprint)}
    held |= {
        ("", name): one
        for name, one in whole.items()
        if name not in named and walk_of("", one) == which
    }
    keys = sorted(held, key=lambda key: (*precedence(held[key]), held[key].name))
    mine, *held_by = told_apart([prints, *([one for _, one in walk.get(key, ())] for key in keys)])
    if source is not None:
        given = {who for one in held.values() for who in one.given_by}
        source = replace(source, given_by=tuple(sorted({*source.given_by, *given})))
        lines = [one_line(fingerprint_to_json(one, source.swept)) for one in prints]
        # What the map has that says where any of these was, or that it was nowhere. A map made
        # with `cat` can have a walk by this notebook and by another, and for having it by this
        # one it was taken to have nothing to put right, and had the walk twice for good.
        say = {
            key
            for key, has in zip(keys, held_by, strict=True)
            if mine.keys() & has.keys() or any(has_no_place(held[key], when) for when, _ in mine)
        }
        for key, one in held.items():
            as_it_is = lines == [line for line, _ in walk.get(key, ())]
            if one.name == source.name and as_it_is and say <= {key}:
                sources[source.name] = replace(one, given_by=source.given_by)
                goes = {id(each) for _, each in walk.get(key, ())}
                return _without(rows, goes), one.given_by != source.given_by
    source, out = in_place_of(
        source or Source("", token, FileRead()),  # of a reconciliation of no files
        mine.keys(),
        [(held[key], scans.keys()) for key, scans in zip(keys, held_by, strict=True)],
    )
    if source.name:
        sources[source.name] = source
    # Each scan goes that this says where it is, or that it is nowhere, whichever has it. One of
    # what goes out can be neither, where a notebook that stays has another of its second, and
    # that one is where it was: with it gone, the map from before would bring it back.
    stay = {scan for at, scans in enumerate(held_by) if at not in out for scan in scans}
    goes = {
        id(one)
        for at, scans in enumerate(held_by)
        for scan, some in scans.items()
        if scan in mine
        or has_no_place(source, scan[0])
        or (at in out and (scan in stay or not source.names_its_walk))
        for one in some
    }
    # Where none of these says when it was, nothing tells which of the others each is, and it is
    # all of the outing for all of it. One there that does not say it stays, if these do.
    if not mine:
        goes = {id(one) for scans in walk.values() for _, one in scans}
    return _without(rows, goes), True


def _without(rows: Collection[Row], goes: Collection[int]) -> list[Row]:
    """The lines of a map without the fingerprints of these `id`, nor a source that nothing is
    left of. One stays that says of some scans that they have no place, since they go on having
    none."""
    prints = [one for _, one, _ in rows if isinstance(one, Fingerprint)]
    had = {one.source for one in prints}
    there = {one.source for one in prints if id(one) not in goes}

    def stays(said: Fingerprint | Source | None) -> bool:
        if isinstance(said, Fingerprint):
            return id(said) not in goes
        if said is None or said.name in there or said.name not in had:
            return True
        return bool(without_place(said))

    return [row for row in rows if stays(row.said)]


def untold(outing: str, prints: Iterable[Fingerprint], log: FileRead | None = None) -> Source:
    """The source of fingerprints that nothing says how they were placed. Where they are is
    then all there is to tell this placing of their walk from another by."""
    read, prints = log or FileRead(), list(prints)
    where = [
        [one.time.isoformat() if one.time else None, *one.place.stretch, one.place.fraction]
        for one in prints
    ]
    name = source_name(outing, read, None, where)
    return Source(name, outing, read, coordinates=share_located(prints))


def is_source_of(names: Collection[str], says: Mapping[str, Any]) -> bool:
    """Whether a line of a map is one of the sources with these names."""
    source = source_from_json(says)
    return source is not None and source.name in names


def as_lines(
    prints: Iterable[Fingerprint], sources: Iterable[Source], already: Mapping[str, Source]
) -> list[str]:
    """Fingerprints as the lines of a map, each source before the first of its own, unless
    the map has it `already`."""
    known = {**{one.name: one for one in sources}, **already}
    said, lines = set(already), []
    for one in prints:
        source = known.get(one.source)
        if source is not None and source.name not in said:
            said.add(source.name)
            lines.append(one_line(source_to_json(source)))
        lines.append(one_line(fingerprint_to_json(one, None if source is None else source.swept)))
    return lines


def put_in_place(target: Path, written: bytes) -> None:
    """Have a map say what is written here, all of it or what it said before.

    With the map held (`map_locked`) by whoever asks, since they have read it to know what to
    write.
    """
    # The mode the map already had, or one only its owner can read. A file
    # beside it is born with whatever the umask says, so moving it into place
    # quietly reopened a map somebody had deliberately shut: this one holds the
    # names and hardware addresses of the neighbours' routers, keyed to the
    # corners they sit near, and who can read it is not a detail.
    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
    # The name is unguessable and the file is created with O_EXCL, which is what
    # `mkstemp` is for. A fixed name beside the map, opened for writing, was a
    # hole: anybody who could write in that directory could leave a symlink
    # waiting under it, and the next outing would pour the map through the link
    # into whatever file it pointed at and then leave the map itself as that
    # link. O_EXCL refuses a path that already exists, symlink included, and two
    # copies of Enodia running at once no longer share a temporary either.
    handle, named = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".new")
    beside = Path(named)
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(written)
            os.fchmod(f.fileno(), mode)
            f.flush()
            # On disk before the move, so a power cut cannot leave the name
            # pointing at a file whose contents never arrived.
            os.fsync(f.fileno())
        os.replace(beside, target)
        # The contents were on disk before the move. The move itself lives in
        # the directory, and until that is on disk too a power cut can leave the
        # name pointing at the file it used to. One more fsync buys the last
        # step of the promise the rest of this is making.
        folder = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    finally:
        # Gone already after a move that worked. Still there after one that did
        # not, and a directory filling with half-written maps is its own problem.
        beside.unlink(missing_ok=True)


def fingerprint_from_json(fields: dict[str, Any]) -> Fingerprint | None:
    """One line of a map, or None when it is not a fingerprint.

    Every number is checked on the way in, and not merely for being present. A
    map is a file that gets copied about, merged and hand-edited, and JSON
    carries a string where a latitude belongs without complaining. Found later,
    that is a TypeError from inside an average which had no reason to doubt its
    own input.
    """
    name_from, name_to = fields.get("from"), fields.get("to")
    fraction = number(fields.get("fraction"), 0.0, 1.0)
    if not isinstance(name_from, str) or not isinstance(name_to, str) or fraction is None:
        return None
    lat, lon = number(fields.get("lat"), -90.0, 90.0), number(fields.get("lon"), -180.0, 180.0)
    stamp = fields.get("time")
    networks = fields.get("networks")
    return Fingerprint(
        Place(
            name_from,
            name_to,
            fraction,
            lat if lon is not None else None,  # half a coordinate is no coordinate
            lon if lat is not None else None,
            number(fields.get("length_m"), 0.0),
        ),
        tuple(
            _network_from_json(n)
            for n in (networks if isinstance(networks, list) else [])
            if isinstance(n, dict)
        ),
        str(fields.get("outing") or ""),
        str(fields.get("walk") or ""),
        parse_timestamp(stamp) if isinstance(stamp, str) else None,
        text(fields.get("source")) or "",
        integer(fields.get("cycle"), 1),
        frequencies(fields.get("swept")),
    )


def _network_from_json(fields: dict[str, Any]) -> SeenNetwork:
    """A network of a map: what a log has of one, and which scan heard it where that was
    not the scan it is in."""
    network = network_from_json(fields)
    cycle = integer(fields.get("cycle"), 1)
    return network if cycle is None else replace(network, cycle=cycle)


def read_map(path: str | Path) -> list[Fingerprint]:
    """The fingerprints in a map file. A map that does not exist yet is empty.

    With each corner and each walk that the map has under several names under one of them
    (`enodia.same`). What each notebook had is what the ones that go by another name say they
    are `as_written`.

    Only a missing file is empty. A map that exists and cannot be read, because
    of its permissions or because it is a directory, raises instead: otherwise
    each of those comes back as "not on the map", which is a sentence about the
    street when it was really a sentence about the file.
    """
    return map_as_read(path)[0]


def map_as_read(path: str | Path) -> tuple[list[Fingerprint], str | None]:
    """The fingerprints in a map file as `read_map` gives them, and which map that was:
    the SHA-256 of the file, as `sha256sum` says it, or None of one that does not exist.

    A map is added to, and is another map after each outing, under the same name. So a
    run that says how it went about its answers says which one it had, by this. Of the
    very bytes the fingerprints were read out of: a map somebody adds to meanwhile is
    then the one or the other, and never the fingerprints of one named by the other.

    The names in it are read as those of a log are (`readable`). None written here holds
    half of a pair, and a map another program made may spell one out in a place. Read as
    it stood, that place was one no file takes and no pipe: a run on the map ended where
    it first drew it on its page, and the thread that speaks ended where it first said it.
    """
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return [], None
    return as_one(*map_in(raw)), hashlib.sha256(raw).hexdigest()


def read_sources(path: str | Path) -> dict[str, Source]:
    """Where the fingerprints of a map came from, by the name that each of them has for it.

    A fingerprint with no source, or with one that is not here, is of a walk that nothing is
    known of but what the fingerprint says: an Enodia from before maps had sources added it,
    or the line of its source was taken out. Missing and unreadable are what they are to
    `read_map`.
    """
    try:
        return map_in(Path(path).read_bytes())[1]
    except FileNotFoundError:
        return {}


def map_in(written: bytes) -> tuple[list[Fingerprint], dict[str, Source]]:
    """What a map says, in the words of each notebook: its fingerprints, and the sources they
    came from.

    A source is written before the first of its fingerprints and is of the ones after it, until
    it is said again. So two maps that both have a walk, one made by a later Enodia than the
    other, can be put together with `cat`, and each fingerprint goes by the source of its own.
    """
    return said_by(map_rows(written))


class Row(NamedTuple):
    """A line of a map, as it is written, and what it is."""

    line: str
    said: Fingerprint | Source | None  # None for a line of something else
    listened: bool  # whether a fingerprint says on what channels, and not its source for it


def map_rows(written: bytes, read: dict[str, Row] | None = None) -> Iterator[Row]:
    """Each line of a map that has something on it, and what it is, for whoever is to write some
    of them again.

    To read a map takes nearly all of the time of what is done with one. So whoever asks more
    than one thing of it asks these, and whoever has more than one map keeps what was `read` of
    each line so far, which says the same in every other map that has it.
    """
    for line in _lines_in(written):
        row = None if read is None else read.get(line)
        if row is None:
            says = line_says(line) or {}
            found = fingerprint_from_json(says) or source_from_json(says)
            row = Row(line, found, "swept" in says)
        if read is not None:
            read[line] = row
        yield row


def said_by(rows: Iterable[Row]) -> tuple[list[Fingerprint], dict[str, Source]]:
    """`map_in` of a map that was read already."""
    prints: list[Fingerprint] = []
    sources: dict[str, Source] = {}
    early = []  # with their source after them, as in a file that was sorted, or not at all
    for _, found, listened in rows:
        if isinstance(found, Source):
            sources[found.name] = found
        if not isinstance(found, Fingerprint):
            continue
        if not listened:  # it listened on what is usual for its source, if it has one
            source = sources.get(found.source)
            if source is None:
                early.append(len(prints))
            else:
                found = replace(found, swept=source.swept)
        prints.append(found)
    for index in early:
        source = sources.get(prints[index].source)
        if source is not None:
            prints[index] = replace(prints[index], swept=source.swept)
    return prints, sources


def map_lines(written: bytes) -> Iterator[tuple[str, dict[str, Any] | None]]:
    """Each line of a map that has something on it, as it was written, and what it says
    (`line_says`)."""
    for line in _lines_in(written):
        yield line, line_says(line)


def _lines_in(written: bytes) -> Iterator[str]:
    """Each line of a map that has something on it. A byte that is no text is in it as
    `surrogateescape` has it, for whoever writes that line again to write it as it was
    (`as_bytes`)."""
    return filter(str.strip, lines_of(written.decode("utf-8", errors="surrogateescape")))


def as_bytes(lines: Iterable[str]) -> bytes:
    """Some lines of a map as they go into the file, to the last byte of each."""
    return "".join(f"{line}\n" for line in lines).encode(errors="surrogateescape")


def line_says(line: str) -> dict[str, Any] | None:
    """What a line of a map says, or None where that is nothing a map can use.

    A byte that is no text is the mark of a character that could not be read, as it is in every
    other file. Whoever was to write a line again read the byte in it, and whoever read the map
    afterwards the mark, so the one was never what the other said: with the name of one network
    cut in the middle of a letter, a map from before maps said where their walks came from was
    put together with no other, and was not brought up to date.
    """
    said = line
    if not line.isascii():
        said = line.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="replace")
    try:
        fields = said_in(said, parse_constant=_refuse_constant)
    except ValueError:
        return None
    return readable(fields, said) if isinstance(fields, dict) else None


def add_to_map(
    map_path: str | Path,
    log_path: str | Path,
    notebook_path: str | Path,
    by_movement: bool = False,
    streets: StreetMap | None = None,
    outing: str | None = None,
    gps: Whereabouts | None = None,
    instead: bool = False,
    given_by: str | None = None,
) -> tuple[int, str]:
    """Reconcile one outing and add its scans to the map. Returns (added, outing).

    See `reconcile` for what each argument does, and `add_outing` for when an
    outing is refused, and for `instead` and `given_by`.
    """
    return add_outing(
        map_path,
        reconcile(
            log_path,
            notebook_path,
            by_movement=by_movement,
            streets=streets,
            outing=outing,
            gps=gps,
        ),
        instead,
        given_by,
    )


def add_outing(
    map_path: str | Path,
    result: Reconciliation,
    instead: bool = False,
    given_by: str | None = None,
) -> tuple[int, str]:
    """Add a reconciled outing's scans to the map. Returns (added, outing).

    An outing already in the map is refused rather than added again: appending
    it twice would double every fingerprint it holds and pull the neighbours
    towards it, and it would break the one thing `check_map` relies on, that a
    walk appears once. The outing returned is then the name the map holds it
    under, which is not always the one it would have been given now.

    Already in the map is asked of the scans, and not of the name alone. The
    name begins with when the first placed scan was taken, and that is the
    notebook's doing: correct the time of the first crossing by ten seconds and
    the same walk begins at another second, under another name. By its name it
    was then a new outing. The map took it a second time, every fingerprint of
    it doubled, and `check_map` held each copy out against the other and
    reported a map that knew the street from another day. So a scan of the same
    walk, by the token the walk wrote, that the map has (`one_scan`) is the outing
    being there already. Two notebooks for two parts of one walk share no scan and
    both go in, as they always did. A walk with no token, from a log written before
    there was one, is known by that log (`walk_of`).

    With `instead`, an outing already in the map is not refused: what the map had
    of it is taken out, and these take its place. That is for a notebook that was
    put right, whose walk is in the map as the notebook had it before. Nothing is added
    where the map has every scan of it as this has them already.

    `given_by` is who the outing is from, where it is somebody else's, for the map to say it.
    """
    name = outing_name(result)
    if not name:
        return 0, ""
    prints = fingerprints_from(result, name)
    # Asked twice on purpose: once here, to say which outing the map holds it
    # as, and once inside the lock, where the answer cannot go stale between the
    # asking and the writing.
    target = Path(map_path)
    there, said = map_in(target.read_bytes() if target.exists() else b"")
    held = _held_as(there, said, name, result.source, prints)
    if held is not None and not instead:
        return 0, held
    sources = [] if result.source is None else [as_added(result.source, prints)]
    if given_by:
        sources = [replace(one, given_by=(given_by,)) for one in sources]
    return write_map(map_path, prints, name, sources, instead), name


def as_added(source: Source, fingerprints: Iterable[Fingerprint]) -> Source:
    """A source as a map says it: with what its fingerprints listened on, how many of them have
    coordinates, and with which Enodia placed them, which is this one."""
    ran, prints = software(), list(fingerprints)
    placed = source.placed
    if placed is not None:
        placed = replace(placed, software={key: ran[key] for key in PLACED_BY})
    return replace(
        source, placed=placed, swept=usual_sweep(prints), coordinates=share_located(prints)
    )


def share_located(prints: Sequence[Fingerprint]) -> float:
    """What share of some fingerprints has coordinates, with the digits that a map keeps of it."""
    has = [one.place.coordinates is not None for one in prints]
    return round(fmean(has), 4) if has else 1.0


# --- Finding yourself on it --------------------------------------------------

NEIGHBOURS = 5
# How far apart the fingerprints behind one answer may sit and still be one
# place. A stretch is a block, so when the map knows its length that is the
# measure, with room for crossings noted loosely. Without a length there is
# nothing to scale against, so the fallback is deliberately loose: it is there
# to catch two towns sharing a pair of crossing names, not to second-guess a
# long block, and a false alarm here withholds coordinates the map did have.
ONE_PLACE_BLOCKS = 3.0
ONE_PLACE_M = 5000.0
SIMILARITY_FLOOR = 0.15
RSSI_SCALE = 10.0
SIGNAL_UNKNOWN = 0.75
DOMINANCE = 0.6
# How far apart in time two scans of one walk can be and still be one look at
# one place. Fifteen seconds each way is the quarter of a minute LOOK_BACK is
# built on too, twenty metres at a walking pace: near enough that the scans
# see one place, wide enough that one lucky reading is not a look by itself.
ONE_LOOK_S = 15.0
# How much likelier the stretch is whose best look matched a tenth better:
# three to one, so two tenths is nine to one. This turns a similarity into a
# share of the evidence, which the tie and the path are judged on. Measured on
# the sample: at two to one the path lagged a scan more at each mark and four
# scans mid-block were called ties, at four to one nothing changed but one tie
# fewer at a mark, where a tie is the honest answer.
ODDS_PER_TENTH = 3.0


@dataclass(frozen=True)
class Rarity:
    """What each network in a map says about where you are: the rarer, the more.

    A router heard from thirty metres of one street places you; one heard down
    ten blocks hardly does, and counting the two alike let the long-range ones
    drown the short. The weight is `log(1 + N / df)`, `N` the fingerprints in
    the map and `df` how many of them hear the network: heard in all of them it
    still weighs `log 2`, never nothing, since it says you are on the map even
    if not where; heard in one it weighs `log(1 + N)`. A network the map never
    heard weighs as one heard once, which is the treatment it always had: it
    enters the union and lowers every match alike, and enough of them is what
    "too much of it has changed" is for.
    """

    weights: Mapping[str, float]
    unknown: float

    def __call__(self, key: str) -> float:
        return self.weights.get(key, self.unknown)


def key_weights(fingerprints: Sequence[Fingerprint]) -> Rarity:
    """The rarity of every network in a map, from one pass over it."""
    counted: dict[str, int] = {}
    for one in fingerprints:
        for key in one.keys:
            counted[key] = counted.get(key, 0) + 1
    total = len(fingerprints)
    return Rarity({key: log(1 + total / seen) for key, seen in counted.items()}, log(1 + total))


class Asked(dict[str, float | None]):
    """A scan as the matching takes one: each network it heard, by its key, and at what level,
    or None for one with no level.

    With it goes the frequency each was `on`, None for one that did not say, and what the scan
    `listened` on. A scan and a fingerprint are compared on what the two of them could have
    heard, and it takes both to know that.
    """

    def __init__(self, networks: Iterable[SeenNetwork]) -> None:
        heard = [network for network in networks if network.identified]
        super().__init__((n.key, n.strength if n.has_signal else None) for n in heard)
        self.on = {network.key: network.frequency for network in heard}
        self.listened = listened(networks)
        self._within: dict[frozenset[int], Collection[str]] = {}

    def within(self, listened_on: frozenset[int] | None) -> Collection[str]:
        """The networks of it that whoever listened on these frequencies could have heard: the
        ones on one of them, and every one with no frequency. All of them for None, of
        somebody who does not say."""
        if listened_on is None:
            return self
        # A map has a few of these sets and thousands of fingerprints.
        if listened_on not in self._within:
            could = {key for key, on in self.on.items() if on is None or on in listened_on}
            self._within[listened_on] = self if len(could) == len(self) else could
        return self._within[listened_on]

    def without(self, key: str) -> Asked:
        """The same scan with one of its networks left out, which is not to have listened on
        any less."""
        fewer = Asked(())
        fewer.update((other, level) for other, level in self.items() if other != key)
        fewer.on = {other: on for other, on in self.on.items() if other != key}
        fewer.listened = self.listened
        return fewer


def similarity(
    query: Mapping[str, float | None],
    fingerprint: Fingerprint,
    by_signal: bool = False,
    weights: Rarity | None = None,
    heard_on: AbstractSet[int] | None = None,
) -> float:
    """How alike a scan and a fingerprint are: 1 identical, 0 nothing in common.

    The first term is which access points are in view, as a Jaccard similarity
    over their BSSIDs, each weighed by how rare it is in the map (`Rarity`)
    when `weights` is given, and alike when not. It is the robust half: it
    survives a router dropping out of one scan, and it means the same thing on
    any radio.

    `by_signal` multiplies that by how closely the shared access points matched
    in strength, `exp(-mean|dRSSI| / RSSI_SCALE)`. It is the precise half and
    the fragile one, since one radio reads several dB apart from another and the
    operator's own body shadows differently walking one way than the other. With
    nothing to compare it falls back to the set alone, which is why the two are
    kept separate and `check_map` reports both. A fingerprint that kept no levels
    at all is scored at `SIGNAL_UNKNOWN` of its overlap rather than left alone,
    since counting "nothing to compare" as a perfect match would rank every
    level-less fingerprint above every measured one.

    `heard_on` is the frequencies the scan listened on (`listened`), and a
    network the fingerprint heard on any other is left out of the comparison:
    the scan could not have heard it, and counted, it said "gone" of a network
    nobody listened for. A card of one band set against a map made with two
    lost every network of the other band from every match, and most from the
    places with most of them. None, a scan that does not say, compares with
    everything, as every scan did before scans said.

    And the other way round, where the query says what each of its networks was
    on (`Asked`): one that the fingerprint never listened for
    (`Fingerprint.listened_on`) is left out too. Counted, it said "new" of a
    network that may have been there all along, and a map made with a card of
    one band had no place for half of the scans of a card with two. One that
    both heard is in both, whatever channel it was on each day.
    """
    # Nothing in common is nought, and that is known before a set is built or
    # a network weighed. Leaving out the channels the scan did not sweep only
    # ever takes networks away, so it is asked of all of them, and a scan of
    # nothing shares nothing, so the union below is never empty. It is most of
    # a map: two fingerprints in three of the first Dolores outing share no
    # network with a scan of it, and nine in ten of the second.
    if fingerprint.keys.isdisjoint(query):
        return 0.0
    here = fingerprint.keys if heard_on is None else fingerprint.keys_on(heard_on)
    mine = query.within(fingerprint.listened_on) if isinstance(query, Asked) else query
    both = fingerprint.keys.intersection(query)
    union = here.union(mine, both)
    if weights is None:
        # Each network counts one, and the counts are what adding up ones came to.
        alike = len(both) / len(union)
    else:
        # The weights straight from the table, added in the order they always
        # were, so the sum is the same number without a call for each network
        # of each fingerprint of the map.
        weigh, unknown = weights.weights.get, weights.unknown
        alike = sum(map(weigh, both, repeat(unknown))) / sum(map(weigh, union, repeat(unknown)))
    if not by_signal or alike <= 0.0:
        return alike
    signals = fingerprint.signals
    deltas = []
    for key in both:
        mine, theirs = query[key], signals[key]
        if mine is not None and theirs is not None:
            deltas.append(abs(mine - theirs))
    if not deltas:
        return alike * SIGNAL_UNKNOWN
    return alike * exp(-(sum(deltas) / len(deltas)) / RSSI_SCALE)


@dataclass(frozen=True)
class Location:
    """Where a scan says you probably are."""

    place: Place
    score: float
    matches: int
    spread: float
    alternative: Place | None = None
    when: datetime | None = None
    outings: tuple[str, ...] = ()
    scattered_m: float | None = None
    settled: int = 0
    alone: Place | None = None
    # How far off it may be, two times in three, as a live run says of its answers
    # (`Travel.band_m`). None where that was never measured, which is matching by the
    # signal or with the networks weighed alike, and where there is no place to be off from.
    within_m: float | None = None
    # The answer as it would be on the other stretch of a tie nothing settled,
    # with the evidence of that stretch and not of this one, for `Levels` to
    # settle the tie with. What else the answer could be is `alternative`; this
    # is no part of the answer, nor of what makes two answers equal.
    rival: Location | None = field(default=None, compare=False, repr=False)
    # Best signal fit along the chosen stretch, before the pace adjusts the fraction.
    # Keep it for display so a replay need not fit a scan again.
    rssi_cosine: float | None = field(default=None, compare=False, repr=False)
    # That another stretch matched as well, of an answer read off the log of a run
    # (`enodia.replay.said_from_json`), which says so and not which one it was. Nor does it
    # say how many walks agreed, and `matches` is nought there.
    doubted: bool = False

    @property
    def uncertain(self) -> bool:
        """True when a second stretch matched nearly as well and nothing settled which.

        `settled` is how many of the scans before this one had a say, when they
        settled a tie or overruled the scan: `alternative` then names the
        stretch they ruled out of a tie, and `alone` the stretch the scan by
        itself would have been put on.

        Two stretches that meet at the corner both answers are at are not a
        doubt about where you are. A scan at a corner hears the two blocks that
        meet there alike, which is exactly when the tie comes up, and "at the
        corner of X, uncertain" said the one thing and then took it back.
        """
        if self.doubted:
            return True
        if self.alternative is None or self.settled:
            return False
        here, there = self.place.corner(), self.alternative.corner()
        return here is None or there is None or folded(here) != folded(there)

    @property
    def corner(self) -> str | None:
        """The mark this answer is at, when it is near enough to one to say so."""
        return self.place.corner()

    @property
    def scattered(self) -> bool:
        """True when the fingerprints behind this were too far apart to be one place."""
        return self.scattered_m is not None

    def describe(self) -> str:
        return said(self.place)


def said(place: Place) -> str:
    """How an answer reads: the mark when it is at one, and how far along otherwise.

    Not how a reconciliation reads, which is `Place.describe` and keeps the
    exact fraction, since there the fraction is what was worked out and the
    report is about the working. An answer to "where am I" is a place for
    somebody standing in the street, and a few metres from a corner the corner
    is the true answer and 97% is a precision nobody has. A mark named after
    two streets is a corner; one that is a place, a plaza, is just where you
    are.
    """
    mark = place.corner()
    if mark is None:
        return place.describe()
    return f'at the corner of "{mark}"' if corner_streets(mark) else f'at "{mark}"'


def _spread_of(places: Sequence[Place]) -> float | None:
    """How far apart the places behind an answer sit, or None without coordinates."""
    known = [where for one in places if (where := one.coordinates) is not None]
    if len(known) < 2:
        return None
    return max(distance_metres(*here, *there) for here in known for there in known)


def _gather(pairs: Sequence[tuple[float, Place]]) -> tuple[Place, float]:
    """The weighted middle of a set of matched places, and how spread out they were.

    One that has nothing in common with the scan says nothing of where that is. Two notebooks of
    one walk, put together, can have some scans of a pass each, and one of the two no coordinates.
    Where the scans that had any had nothing in common with the one asked about, this divided by
    nought.
    """
    pairs = [(score, place) for score, place in pairs if score > 0.0]
    total = sum(score for score, _ in pairs)
    fraction = sum(score * place.fraction for score, place in pairs) / total
    spread = sum(score * abs(place.fraction - fraction) for score, place in pairs) / total
    known = [(score, where) for score, place in pairs if (where := place.coordinates) is not None]
    lat = lon = None
    if known:
        weight = sum(score for score, _ in known)
        lat = sum(score * where[0] for score, where in known) / weight
        lon = sum(score * where[1] for score, where in known) / weight
    first = pairs[0][1]
    length = next((place.length_m for _, place in pairs if place.length_m is not None), None)
    return Place(first.name_from, first.name_to, fraction, lat, lon, length), spread


@dataclass(frozen=True)
class Look:
    """One walk's look at a scan: the part of the walk that matched it best, as one witness.

    Consecutive scans of one pass see almost the same networks and are one
    look at one place, not several. Counted one by one they were: a pass that
    scanned every five seconds filled every seat among the neighbours and
    outvoted a single better match from another outing, so the map favoured
    whoever had walked slowest. Each walk speaks once instead, with the part
    of it that matched best: the scans taken within `ONE_LOOK_S` of one of
    them, whichever such neighbourhood has the highest mean similarity. The
    mean and not the best single scan, because on a run of nearly alike scans
    the best one is a lucky reading until the scans beside it agree, and the
    scans beside it are also what say where the look was taken from. A walk
    that scanned rarely gets a look of one scan and no penalty for it. A
    fingerprint that names no walk, from a map older than the field or built
    by hand, is a look by itself.
    """

    place: Place  # the weighted middle of the scans in it
    score: float  # their mean similarity: what the walk says, and what it is ranked on
    best: float  # the best single scan among them
    when: datetime | None
    outing: str
    # Which walk it is of (`Fingerprint.walk`), or "" for a fingerprint that names none.
    walk: str = field(default="", compare=False)
    # The scans in it, each with how alike it and the one asked about are, for whoever wants to
    # know what an answer came from (`enodia.blame`). No part of what makes two looks the same.
    scans: tuple[tuple[float, Fingerprint], ...] = field(default=(), compare=False, repr=False)


def _looks_around(stamps: Sequence[float]) -> list[tuple[int, int]]:
    """Which scans of a walk are one look with each of them, from the first one to before the
    last: the ones within `ONE_LOOK_S` of it, by when they were taken, in order."""
    reach = []
    low = high = 0
    for stamp in stamps:
        while stamps[low] < stamp - ONE_LOOK_S:
            low += 1
        while high < len(stamps) and stamps[high] <= stamp + ONE_LOOK_S:
            high += 1
        reach.append((low, high))
    return reach


def _look(scored: Sequence[tuple[float, Fingerprint]], floor: float) -> Look | None:
    """The neighbourhood of one walk that matched best, or None when none is evidence.

    The floor is applied to the look, before anything is put to a vote, and
    not to the best scan alone. Nothing that is not evidence on its own becomes
    evidence by turning up four times: four readings that were each too weak
    used to outvote one that cleared the floor, and the answer came back naming
    the street with the best of the losers, "you are here, best similarity
    11%", under a floor of 15%.
    """
    # A walk with no scan at the floor has no look that clears it, since no
    # neighbourhood's mean is above the best scan in it. Asked before anything
    # is swept, because that is most of the walks a scan is set against, and
    # they were the dearest to sweep: a walk that shares no network with the
    # scan scores nought throughout, every neighbourhood ties for the best, and
    # every one of them was summed again below. Turned away here, with nought
    # found early in `similarity`, `--check-map` of the second Dolores outing
    # came down from 323 seconds to 68. The margin leaves a best scan within
    # rounding of the floor to the sweep, whose sums can come out a hair above
    # it: three scans at 0.1 average 0.10000000000000002.
    best = max(score for score, _ in scored)
    if best <= 0.0 or best < floor - 1e-9:
        return None
    # Every scan without a time is a neighbourhood of one. The rest are sorted
    # by the clock and swept once, each with the scans within reach of it.
    alone = [(score, [(score, one)]) for score, one in scored if one.time is None]
    timed = sorted(
        ((one.time.timestamp(), score, one) for score, one in scored if one.time is not None),
        key=lambda stamped: stamped[0],
    )
    reach = _looks_around([stamp for stamp, _, _ in timed])
    # Each neighbourhood's mean from a running total, one pass down the walk
    # instead of a sum for every scan in it, which on a map of one scan a second
    # was half of what a lookup cost. A running total rounds differently, and
    # which neighbourhood wins must not depend on that: the ones within what
    # the rounding could have moved of the best are summed again the way they
    # always were, and the first of the best wins, as it always did.
    running = list(accumulate((score for _, score, _ in timed), initial=0.0))
    rough = [(running[high] - running[low]) / (high - low) for low, high in reach]
    within = max([score for score, _ in alone] + rough) - (1e-12 + 1e-15 * len(timed) ** 2)
    neighbourhoods: list[tuple[float, list[tuple[float, Fingerprint]] | tuple[int, int]]] = [
        *alone,
        *(
            (sum(score for _, score, _ in timed[low:high]) / (high - low), (low, high))
            for (low, high), mean in zip(reach, rough, strict=True)
            if mean >= within
        ),
    ]
    mean, kept = max(neighbourhoods, key=lambda found: found[0])
    if mean <= 0.0 or mean < floor:
        return None
    if isinstance(kept, tuple):
        low, high = kept
        beside = [(score, one) for _, score, one in timed[low:high]]
    else:
        beside = kept
    place, _ = _gather([(score, one.place) for score, one in beside])
    return Look(
        place,
        mean,
        max(score for score, _ in beside),
        max((one.time for _, one in beside if one.time is not None), default=None),
        beside[0][1].outing,
        beside[0][1].walk,
        tuple(beside),
    )


@dataclass(frozen=True)
class Candidate:
    """One stretch a scan could be on, and the evidence behind it."""

    place: Place
    spread: float
    score: float  # the best single match on this stretch
    weight: float  # how well its best look matched: what the stretches are ranked on
    matches: int
    when: datetime | None
    outings: tuple[str, ...]
    apart: float | None


def _candidates(
    fingerprints: Sequence[Fingerprint],
    networks: Iterable[SeenNetwork],
    by_signal: bool = False,
    neighbours: int = NEIGHBOURS,
    floor: float = SIMILARITY_FLOOR,
    by_rarity: bool | Rarity = True,
) -> list[Candidate]:
    """The stretches a scan could be on, best first, or nothing when the map does not know.

    `by_rarity` weighs each network by how rare it is in the map (`Rarity`);
    off, every network counts the same, which is the matching as it was before
    the weights and is kept so that a real map can measure them. It is also
    where a caller that asks the same map again and again hands in the
    `Rarity` it has already worked out for it, `key_weights(fingerprints)`,
    rather than have the whole map counted through again for every scan: a
    live run and `check_map` both do.

    Each walk of the map speaks once, with its best look (`Look`), and the
    `neighbours` best looks are grouped by stretch. A stretch is ranked on its
    best look and not on its looks added up: added up, the stretch walked most
    often won at every mark, where the two stretches match about alike, and on
    the sample that put 29 scans across a mark where the best look alone puts
    7. Two walks that agree are reported, then, and not counted twice.

    Asked of the rest of a map that `check_map` holds a part of out (`Lookups`),
    a question asked before is answered as it was the first time.
    """
    query = Asked(networks)
    if not query:
        return []
    if isinstance(by_rarity, Rarity):
        weights: Rarity | None = by_rarity
    else:
        weights = key_weights(fingerprints) if by_rarity else None
    if not isinstance(fingerprints, Rest):
        return _ranked(fingerprints, query, by_signal, neighbours, floor, weights)
    # The weights are kept beside the answer, so that the id the question names
    # is never that of other weights made after these were let go.
    heard = tuple(query.items()), tuple(query.on.values()), query.listened
    asked = (heard, by_signal, neighbours, floor, id(weights))
    if asked not in fingerprints.answers:
        ranked = _ranked(fingerprints, query, by_signal, neighbours, floor, weights)
        fingerprints.answers[asked] = (weights, ranked)
    return list(fingerprints.answers[asked][1])


def _walks(fingerprints: Iterable[Fingerprint]) -> list[list[Fingerprint]]:
    """A map's fingerprints walk by walk, each walk where it first comes in the map.

    Each walk speaks once (`Look`), and a fingerprint that names no walk is a
    walk by itself. One that two laptops recorded is a list for each of them
    (`Fingerprint.recording`), and it speaks once all the same (`_one_each`).
    """
    walks: dict[object, list[Fingerprint]] = {}
    for one in fingerprints:
        walks.setdefault(one.recording or id(one), []).append(one)
    return list(walks.values())


def _looks(
    fingerprints: Sequence[Fingerprint],
    query: Asked,
    by_signal: bool,
    floor: float,
    weights: Rarity | None,
) -> list[Look]:
    """The look of each walk of the map at the scan, where it has one that is evidence, the best
    first: every fingerprint of the map scored against the scan.

    Of the rest of a map that `check_map` asks again and again, only the walks
    that heard a network of the scan (`Rest.near`). Every other walk scores
    nought throughout and `_look` turns it away, so the answer is the same.
    """
    walks = fingerprints.near(query) if isinstance(fingerprints, Rest) else _walks(fingerprints)
    looks = []
    for walk in walks:
        scored = [(similarity(query, one, by_signal, weights, query.listened), one) for one in walk]
        if (look := _look(scored, floor)) is not None:
            looks.append(look)
    looks.sort(key=lambda look: look.score, reverse=True)
    return _one_each(looks)


def _one_each(looks: Iterable[Look]) -> list[Look]:
    """One look for each walk out of what a map's walks looked like, the best first: the first of
    the looks of its recordings (`_walks`)."""
    told: set[str] = set()
    found = []
    for look in looks:
        if not look.walk or look.walk not in told:
            found.append(look)
            told.add(look.walk)
    return found


def looks_at(
    fingerprints: Sequence[Fingerprint],
    networks: Iterable[SeenNetwork],
    by_signal: bool = False,
    neighbours: int = NEIGHBOURS,
    floor: float = SIMILARITY_FLOOR,
    by_rarity: bool | Rarity = True,
) -> list[Look]:
    """What `locate_scan` goes by, for the same arguments: the looks that chose the stretch,
    the best first, each with the scans in it.

    With no `floor`, also the ones that were too unlike the scan to be evidence of anything,
    for whoever wants to know how far a scan that is on no map is from the nearest of it.
    """
    query = Asked(networks)
    if not query:
        return []
    if isinstance(by_rarity, Rarity):
        weights: Rarity | None = by_rarity
    else:
        weights = key_weights(fingerprints) if by_rarity else None
    return _looks(fingerprints, query, by_signal, floor, weights)[:neighbours]


def _ranked(
    fingerprints: Sequence[Fingerprint],
    query: Asked,
    by_signal: bool,
    neighbours: int,
    floor: float,
    weights: Rarity | None,
) -> list[Candidate]:
    """`_candidates` worked out, from the best looks at the scan (`_looks`)."""
    groups: dict[tuple[str, str], list[Look]] = {}
    for look in _looks(fingerprints, query, by_signal, floor, weights)[:neighbours]:
        groups.setdefault(look.place.key, []).append(look)
    ranked = sorted(
        groups.values(), key=lambda group: max(one.score for one in group), reverse=True
    )
    candidates = []
    for group in ranked:
        place, spread = _gather([(look.score, look.place) for look in group])
        candidates.append(
            Candidate(
                place,
                spread,
                # The best of this street, not the best of all of them. One
                # fingerprint of a street that lost can score higher than any
                # of the winner's while the winner still carries more
                # evidence, and printing that number beside the winner's name
                # says "this place matched 100%" about a place that matched 67%.
                max(look.best for look in group),
                max(look.score for look in group),
                len(group),
                max((look.when for look in group if look.when is not None), default=None),
                tuple(sorted({look.outing for look in group if look.outing})),
                _spread_of([look.place for look in group]),
            )
        )
    return candidates


def _shares(candidates: Sequence[Candidate]) -> list[float]:
    """Each candidate's share of the scan's evidence, from how well its best look matched.

    A similarity is not a share. Two stretches matching 86% and 69% are not a
    56/44 split: the second is the poorer match by a margin that no scan taken
    mid-block on the sample ever showed between the right stretch and a
    neighbour. `ODDS_PER_TENTH` says what a margin is worth, and the shares
    are the odds normalised, which is what `DOMINANCE` and the path read.
    """
    odds = [ODDS_PER_TENTH ** (10.0 * one.weight) for one in candidates]
    total = sum(odds)
    return [one / total for one in odds]


def _tied(ranked: Sequence[Candidate]) -> bool:
    """Whether the second stretch matched nearly as well as the first."""
    return len(ranked) > 1 and _shares(ranked)[0] < DOMINANCE


def _apart(candidate: Candidate) -> bool:
    """Whether what matched on a stretch lies too far apart to be one place.

    Two places in the map answer to the same pair of crossing names, and the
    weighted middle of them is a point in between that is neither. A stretch's
    identity is its names, and a map that is read has two corners of one name
    told apart by where they are (`enodia.same`). This is for what gets past
    that, as two walks do that were made to share with no word of where they
    were, whose coordinates are made up.
    """
    far = candidate.place.metres(ONE_PLACE_BLOCKS) or ONE_PLACE_M
    return candidate.apart is not None and candidate.apart > far


def _location(
    candidate: Candidate,
    alternative: Place | None,
    settled: int = 0,
    alone: Place | None = None,
    rival: Location | None = None,
) -> Location:
    place = candidate.place
    if _apart(candidate):
        # The coordinates are withheld rather than averaged: an invented place
        # on a map is worse than no place.
        return Location(
            Place(place.name_from, place.name_to, place.fraction, None, None, place.length_m),
            candidate.score,
            candidate.matches,
            candidate.spread,
            None,
            candidate.when,
            candidate.outings,
            candidate.apart,
        )
    return Location(
        place,
        candidate.score,
        candidate.matches,
        candidate.spread,
        alternative,
        candidate.when,
        candidate.outings,
        settled=settled,
        alone=alone,
        rival=rival,
    )


def _unsettled(first: Candidate, second: Candidate) -> Location:
    """A tie that nothing settled: the first stretch, with the second named beside it.

    And the answer as it would be on the second, for `Levels` to settle the tie
    with, unless the second's names stand for two places: what the map heard
    along it is then two streets'.
    """
    rival = None if _apart(second) else _location(second, first.place)
    return _location(first, second.place, rival=rival)


def locate_scan(
    fingerprints: Sequence[Fingerprint],
    networks: Iterable[SeenNetwork],
    by_signal: bool = False,
    neighbours: int = NEIGHBOURS,
    floor: float = SIMILARITY_FLOOR,
    by_rarity: bool | Rarity = True,
) -> Location | None:
    """Where a scan puts you on the map, or None when the map does not know.

    None is an answer, and the important one. Off the map every fingerprint is a
    poor match and the best of them is still wrong, so below `floor` it says so
    instead of guessing confidently in the middle of a city it has never been to.

    The neighbours are grouped by stretch of street before anything is averaged.
    Two streets that both match are not averaged together: that would place you
    inside the block between them, where you certainly were not. When neither
    dominates, both are reported and the answer is marked uncertain.
    """
    ranked = _candidates(fingerprints, networks, by_signal, neighbours, floor, by_rarity)
    if not ranked:
        return None
    return _unsettled(ranked[0], ranked[1]) if _tied(ranked) else _location(ranked[0], None)


# How many of the scans before the last one get a say in a tie. Five-second
# cycles, so three of them are the last quarter of a minute of walking.
LOOK_BACK = 3


def _same_walk(here: Place, there: Place) -> bool:
    """Whether two places are on one stretch, or on stretches that share a mark."""
    return here.key == there.key or bool(set(here.key) & set(there.key))


def locate_sequence(
    fingerprints: Sequence[Fingerprint],
    scans: Sequence[Iterable[SeenNetwork]],
    sequence: str = "tie",
    by_signal: bool = False,
    neighbours: int = NEIGHBOURS,
    floor: float = SIMILARITY_FLOOR,
    by_rarity: bool | Rarity = True,
) -> Location | None:
    """Where the last of a run of scans puts you, with the scans before it having a say.

    `sequence` says what say they get. `"tie"` places the last scan exactly as
    `locate_scan` places it, and only when two stretches match it about as well
    do the scans before it decide: each of them names where it was, and of the
    two, the stretch those scans were on, or one sharing a mark with it, is the
    one the walk supports, since a walk does not jump a block in five seconds.
    `"path"` asks them every time and chooses the likeliest path through all of
    them, which can overrule the last scan: see `_along_the_path`.

    Either way they choose between answers that each cleared the floor, and
    never make one up: a scan the map does not know stays unknown however sure
    the scans before it were, and a tie they cannot break, because they were
    unknown too or torn the same way, stays a tie and is reported as one.
    """
    *before, last = scans
    ranked = _candidates(fingerprints, last, by_signal, neighbours, floor, by_rarity)
    earlier = (
        _candidates(fingerprints, networks, by_signal, neighbours, floor, by_rarity)
        for networks in before[-LOOK_BACK:]
    )
    return _in_sequence(ranked, earlier, sequence)


def _in_sequence(
    ranked: Sequence[Candidate], before: Iterable[Sequence[Candidate]], sequence: str
) -> Location | None:
    """`locate_sequence` once the scans have been set against the map: the last one, as
    `_candidates` ranked it, and up to `LOOK_BACK` of the ones before it.

    Those are taken one by one and only when they have a say, which for `"tie"` is only in
    a tie. So `locate_sequence` looks them up no sooner than that, and a run, which looked
    them up as they came (`follow`), hands in what it kept.
    """
    if sequence == "path":
        return _along_the_path(ranked, before)
    if sequence != "tie":
        raise ValueError(f"sequence is 'tie' or 'path', not {sequence!r}")
    if not ranked:
        return None
    if not _tied(ranked):
        return _location(ranked[0], None)
    votes = [0, 0]
    for earlier in before:
        if not earlier:
            continue
        named = [one.place for one in earlier[: 2 if _tied(earlier) else 1]]
        for index, candidate in enumerate(ranked[:2]):
            if any(_same_walk(candidate.place, place) for place in named):
                votes[index] += 1
    if votes[0] == votes[1]:
        return _unsettled(ranked[0], ranked[1])
    chosen, other = (0, 1) if votes[0] > votes[1] else (1, 0)
    return _location(ranked[chosen], ranked[other].place, settled=votes[chosen])


# What a step between two scans costs on the likeliest path, as a share of
# the evidence: staying on a stretch costs nothing, stepping onto one that
# shares a mark costs this, and jumping anywhere else costs that. The jump is
# the number no walk has measured yet, which is why the path is a flag.
NEXT_STRETCH = 0.5
JUMP = 0.05


def _leans(candidates: Sequence[Candidate]) -> dict[tuple[str, str], tuple[float, Candidate]]:
    """Each candidate's share of its scan's evidence, in logarithms, by stretch.

    A scan that is itself torn, tied under `DOMINANCE`, contributes its
    candidates and no lean at all. Nothing that is not evidence on its own
    becomes evidence by turning up four times: without this, twenty seconds
    standing at a lookalike corner turned four ties into a verdict, since four
    small leans the same way added up to one where three did not.
    """
    if _tied(candidates):
        return {one.place.key: (0.0, one) for one in candidates}
    return {
        one.place.key: (log(share), one)
        for share, one in zip(_shares(candidates), candidates, strict=True)
    }


def _step_cost(here: Place, there: Place) -> float:
    if here.key == there.key:
        return 0.0
    return log(NEXT_STRETCH) if _same_walk(here, there) else log(JUMP)


def _along_the_path(
    ranked: Sequence[Candidate], before: Iterable[Sequence[Candidate]]
) -> Location | None:
    """Where the last of a run of scans puts you, on the likeliest path through all of them.

    A small Viterbi over stretches. Each scan's candidates are its states, and
    a candidate's emission is the share of that scan's evidence it carries, so
    a scan that leans 62/38 leans a little and a scan the map has one answer
    for leans all the way, while a torn one does not lean (see `_leans`).
    Between scans, staying on a stretch is free, stepping onto one that shares
    a mark costs `NEXT_STRETCH`, and any other jump costs `JUMP`. The answer is
    the last stretch of the best path, and the path can only end on a candidate
    of the last scan, which is what keeps "never make one up" true. A scan
    before the last one that the map does not know has no emission and is left
    out of the run.

    The path can overrule the last scan, both ways. It corrects a scan that was
    sure and wrong, when the scans before it were sure of another street, and
    it can turn over a scan that was right, when the scans before it leaned the
    wrong way. That second half is the bet, and the report says so: `alone`
    names where the scan by itself would have gone.
    """
    if not ranked:
        return None
    layers = [earlier for earlier in before if earlier]
    if not layers:
        return _unsettled(ranked[0], ranked[1]) if _tied(ranked) else _location(ranked[0], None)
    layers.append(ranked)

    first = _leans(layers[0])
    scores = {key: lean for key, (lean, _) in first.items()}
    places = {key: one.place for key, (_, one) in first.items()}
    for layer in layers[1:]:
        here = _leans(layer)
        # The max is over the stretches that were states one scan back, and
        # only those: a stretch missing from the next scan dies there, and a
        # new one enters by a step from whatever was there before.
        scores = {
            key: lean + max(scores[prev] + _step_cost(places[prev], one.place) for prev in scores)
            for key, (lean, one) in here.items()
        }
        places = {key: one.place for key, (_, one) in here.items()}

    final = sorted(ranked, key=lambda one: scores[one.place.key], reverse=True)
    best = final[0]
    share = exp(scores[best.place.key]) / sum(exp(scores[one.place.key]) for one in final)
    if len(final) > 1 and share < DOMINANCE:
        # Two paths end about as well on two stretches. Uncertain, and said
        # so, even when the last scan by itself was sure.
        return _unsettled(best, final[1])
    earlier = len(layers) - 1
    if _tied(ranked):
        other = ranked[1] if best is ranked[0] else ranked[0]
        return _location(best, other.place, settled=earlier)
    if best is ranked[0]:
        return _location(best, None)
    return _location(best, None, settled=earlier, alone=ranked[0].place)


# Keeping a live run to a walking pace (`Pace`). How hard a walk is taken to
# speed up or slow down, in m/s2, how far off one scan's place along a stretch
# is taken to be, and how long a gap starts the walk afresh. The first was 0.1
# up to Enodia 0.12.0, which took the most jumps out of scans five seconds
# apart and cost them nothing in error. A second apart it left the answer
# trailing behind whoever carried it. With each of three real outings located
# from the other two, as `--watch` runs, 1 came out 1 to 3 m nearer than 0.1 on
# all of them, and 9 to 10 m on rides at a bicycle's and a car's speed made out
# of one, for an answer that moves a little more from one scan to the next
# (`samples/dolores_gps/check_walking_pace.py`).
PACE_ACCELERATION = 1.0
PACE_SCAN_M = 15.0
PACE_RESET_S = 30.0


@dataclass(frozen=True)
class _Walking:
    """Where a run is along a stretch, how fast it is going, and how sure of both."""

    place: Place
    at: float  # metres from the stretch's first mark, which may be short of it or past it
    speed: float  # metres a second towards its second mark
    spread: tuple[float, float, float]  # the variance of `at`, of `speed`, and between them
    when: float


# A stretch's fitted line: latitude and longitude as `a + b * fraction`, `c + d * fraction`.
StretchLine = tuple[float, float, float, float]


def _line(on_stretch: Sequence[Fingerprint]) -> StretchLine | None:
    """A straight line of latitude and longitude against the fraction, fitted to one stretch.

    So the fraction a run is kept to has a place on the map: a block is a
    straight line more often than not. Each notebook has one of its own, by
    least squares over every fingerprint it placed there with coordinates, and
    says by it where that begins and where it ends. The line of the stretch is
    by least squares over what they say, so two that have a street a few metres
    apart average into the middle of it. None without two distinct fractions to
    fit it to.

    It was over the fingerprints of all of them, which put the street where the
    notebook had it whose card scans the most. The second outing of Dolores has
    five scans for each one of the first. With its corners moved by up to 15 m
    the answers to the third were 16 m from its GPS on average, and are 14 m
    (`samples/dolores_gps/check_names.py`).
    """
    notebooks: dict[str, list[tuple[float, tuple[float, float]]]] = {}
    for one in who_say_where(on_stretch):
        if (where := one.place.coordinates) is not None:
            notebooks.setdefault(notebook_of(one), []).append((one.place.fraction, where))
    said = []
    for some in notebooks.values():
        line, along = _fitted(some), [fraction for fraction, _ in some]
        said += [(end, _on(line, end)) for end in sorted({min(along), max(along)})]
    return _fitted(said) if len({end for end, _ in said}) > 1 else None


def _fitted(known: Sequence[tuple[float, tuple[float, float]]]) -> StretchLine:
    """The line of least squares through some places of a stretch, each with its fraction of it,
    or with no slope through the middle of them where they are all at one."""
    mean_f = sum(fraction for fraction, _ in known) / len(known)
    mean_lat = sum(where[0] for _, where in known) / len(known)
    mean_lon = sum(where[1] for _, where in known) / len(known)
    if len({fraction for fraction, _ in known}) < 2:
        return mean_lat, 0.0, mean_lon, 0.0
    square = sum((fraction - mean_f) ** 2 for fraction, _ in known)
    lat = sum((fraction - mean_f) * (where[0] - mean_lat) for fraction, where in known) / square
    lon = sum((fraction - mean_f) * (where[1] - mean_lon) for fraction, where in known) / square
    return mean_lat - lat * mean_f, lat, mean_lon - lon * mean_f, lon


def stretch_lines(fingerprints: Sequence[Fingerprint]) -> dict[tuple[str, str], StretchLine]:
    """A line fitted to each stretch of a map that has two fractions with coordinates to fit."""
    by_stretch: dict[tuple[str, str], list[Fingerprint]] = {}
    for one in fingerprints:
        by_stretch.setdefault(one.place.key, []).append(one)
    return {key: line for key, some in by_stretch.items() if (line := _line(some))}


class Pace:
    """A live run's answers, kept to the pace somebody walks at along the stretch.

    A scan says which stretch you are on well and where along it less well:
    two in a row, five seconds apart, can put you thirty metres apart on the
    same block, which nobody walks. So the place along the stretch is followed
    with a filter of constant speed, a Kalman filter in one dimension: each
    scan moves the answer by how much it disagrees, weighed against how sure
    the walk so far is, and the speed is never more than a walk's. One scan
    that disagrees moves the dot part of the way and a run of them take it all
    the way, which is the difference between noise and having turned round.

    The stretch is never the filter's to choose: it is what `tie` or `path`
    said, and a stretch that shares a mark with the last one takes the walk
    over through that mark, while any other change of stretch, a stretch of no
    known length, or a gap of `PACE_RESET_S` start again from the scan. An
    answer of "not on the map" is passed through and forgets nothing, so a
    walk found again a cycle later carries on from where it was.

    `max_speed_ms` is the most the speed is taken for, and `acceleration_ms2`
    how hard it may change, which is what decides how soon the answer gives way
    to scans that disagree with it: the more, the sooner, and the less steady.
    """

    def __init__(
        self,
        lines: Mapping[tuple[str, str], StretchLine],
        max_speed_ms: float = MAX_WALKING_SPEED_MS,
        acceleration_ms2: float = PACE_ACCELERATION,
    ) -> None:
        self.lines = dict(lines)
        self.max_speed_ms = max_speed_ms
        self.acceleration_ms2 = acceleration_ms2
        self.walking: _Walking | None = None
        # Whether the last answer kept carried on the walk of the one before, so
        # that the speed is one the answers measured: a walk started again
        # stands still until a second answer says which way it went.
        self.carried = False

    @classmethod
    def of(
        cls,
        fingerprints: Sequence[Fingerprint],
        max_speed_ms: float = MAX_WALKING_SPEED_MS,
        acceleration_ms2: float = PACE_ACCELERATION,
    ) -> Pace:
        """A pace for a run against this map, with a line fitted to each of its stretches."""
        return cls(stretch_lines(fingerprints), max_speed_ms, acceleration_ms2)

    def _carried(self, place: Place, when: float) -> _Walking | None:
        """The walk so far, in this stretch's own measure, or None to start again."""
        walking = self.walking
        if walking is None or not 0.0 <= when - walking.when <= PACE_RESET_S:
            return None
        if walking.place.key == place.key:
            return walking
        shared = _shared_mark(walking.place, place)
        before = walking.place.length_m
        if shared is None or before is None or place.length_m is None:
            return None
        # Through the mark the two stretches share: how far short of it the
        # walk was and how fast it was heading there, turned into the new
        # stretch's measure, which may start at that mark or end at it.
        # The place and the speed turn over together or not at all, so how
        # sure the walk was of each, and of the two together, carries over.
        old_end, new_end = shared
        short = walking.at if old_end == 0.0 else before - walking.at
        towards = -walking.speed if old_end == 0.0 else walking.speed
        at = -short if new_end == 0.0 else place.length_m + short
        speed = towards if new_end == 0.0 else -towards
        return _Walking(place, at, speed, walking.spread, walking.when)

    def keep(self, found: Location | None, when: float) -> Location | None:
        """This answer with its place along the stretch kept to a walking pace."""
        if found is None:
            return None
        place = found.place
        length = place.length_m
        if length is None or length <= 0:
            self.walking, self.carried = None, False
            return found
        seen = place.fraction * length
        noise = max(PACE_SCAN_M, found.spread * length) ** 2
        walking = self._carried(place, when)
        self.carried = walking is not None
        if walking is None:
            at, speed = seen, 0.0
            spread = (noise, self.max_speed_ms**2, 0.0)
        else:
            gap = when - walking.when
            q = self.acceleration_ms2**2
            p_at, p_speed, p_between = walking.spread
            # Where the walk would be by now at the speed it was going, and
            # how much less sure of that the time since has made it.
            at = walking.at + walking.speed * gap
            p_at = p_at + 2 * gap * p_between + gap * gap * p_speed + q * gap**4 / 4
            p_between = p_between + gap * p_speed + q * gap**3 / 2
            p_speed = p_speed + q * gap * gap
            gain_at, gain_speed = p_at / (p_at + noise), p_between / (p_at + noise)
            miss = seen - at
            at += gain_at * miss
            speed = walking.speed + gain_speed * miss
            spread = (
                (1 - gain_at) * p_at,
                p_speed - gain_speed * p_between,
                (1 - gain_at) * p_between,
            )
        speed = max(-self.max_speed_ms, min(self.max_speed_ms, speed))
        self.walking = _Walking(place, at, speed, spread, when)
        fraction = max(0.0, min(1.0, at / length))
        line = self.lines.get(place.key)
        lat, lon = place.lat, place.lon
        if line is not None and place.coordinates is not None:
            # Only where the answer had a place to begin with: coordinates
            # withheld because two places share the stretch's names stay withheld.
            lat, lon = line[0] + line[1] * fraction, line[2] + line[3] * fraction
        return replace(found, place=replace(place, fraction=fraction, lat=lat, lon=lon))


# How many metres more an answer may be off for all the similarity short of a perfect match.
BAND_SLOPE_M = 15.0


@dataclass(frozen=True)
class Travel:
    """How somebody goes about the map (`--travel`), which a run needs to know twice.

    To keep its answers to their pace (`Pace`): how fast they go at the most, and how hard
    they speed up and slow down. And to say how far off an answer may be (`band_m`): by the
    time a street has been heard, a car is further from where it was heard than a walker is.

    A run that nobody has told how they go works it out, by how fast they go on average
    (`Speedometer`), and takes them for this from `average_from_ms` on.
    """

    said: str
    max_speed_ms: float
    acceleration_ms2: float
    band_base_m: float
    band_grows_ms: float  # metres a second, while the answer is held (`OnTheMap`)
    average_from_ms: float = 0.0

    def band_m(self, score: float, held_s: float = 0.0) -> float:
        """How far from where an answer puts you it may be off, two times in three.

        By how well it matched, and by how long it has been held over scans that match
        nothing, since whoever it is of has gone on meanwhile.
        """
        return self.band_base_m + BAND_SLOPE_M * (1.0 - score) + self.band_grows_ms * held_s


# The three there are, on two real outings with a scan a second, one of them walked, and on
# rides made out of them, each located from the other's map (`samples/dolores_gps/check_travel.py`).
# With the pace of a walk the answers run some thirty metres behind a car. Each band is the
# narrowest in steps of five metres under which two answers in three fell on both outings.
# Up to Enodia 0.14.0 it was 20 m and 60 more, for everybody, and held nearly all of them.
# The averages that tell them apart are 13 and 22 km/h. On foot the answers seldom come to the
# first. A bicycle and a car do much the same in a town, so the second is wrong more often, and
# little hangs on it (`samples/dolores_gps/check_auto.py`).
TRAVELS = {
    "foot": Travel("on foot", MAX_WALKING_SPEED_MS, PACE_ACCELERATION, 10.0, 2.5),
    "bicycle": Travel("by bicycle", 8.0, 3.0, 15.0, 5.0, 3.6),
    "car": Travel("by car", 17.0, 5.0, 20.0, 10.0, 6.1),
}
ON_FOOT = TRAVELS["foot"]
# What `--travel` is when nobody says which of them it is, and the run is to work it out.
AUTO = "auto"

# How long back that average goes: an answer is some fifteen metres off, which over a few
# seconds passes for a speed. And how long the fastest of them counts for, since to wait at a
# light, or in a queue, is not to get off.
SPEED_OVER_S = 45.0
SPEED_KEPT_S = 180.0


class Speedometer:
    """How somebody seems to be going, by how fast the answers of a run move.

    For a run that nobody has told (`--travel auto`). How fast is an average: in a straight
    line from the middle of the answers of the older half of the last `over_s` seconds to the
    middle of those of the newer, once there is a third of that between the two. And they go
    by the fastest of `travels` that the highest average of the last `kept_s` is enough for,
    so that they are taken for faster as soon as they are, and for slower only once they have
    been slower for all of that.

    The answers are the ones the scans give, before any pace (`Pace`): kept to the pace of a
    walk, they would say that whoever it is walks. And nothing else goes into it. A run knows
    nothing of the GPS that may be measuring it, and here too it is not asked.
    """

    def __init__(
        self,
        over_s: float = SPEED_OVER_S,
        kept_s: float = SPEED_KEPT_S,
        travels: Iterable[Travel] = TRAVELS.values(),
    ) -> None:
        self.over_s = over_s
        self.kept_s = kept_s
        self.travels = sorted(travels, key=lambda one: one.average_from_ms)
        # When each of the last answers was given and where it was, and when each of the last
        # averages was taken and how fast it is.
        self.answers: list[tuple[float, float, float]] = []
        self.averages: list[tuple[float, float]] = []

    def keep(self, answer: Location | None, now: float) -> Travel:
        """How they seem to be going as of this answer, or of a scan that matched nothing."""
        # The clock of a log can go back, and what is from after now is not of the last seconds.
        self.answers = [one for one in self.answers if 0.0 <= now - one[0] <= self.over_s]
        self.averages = [one for one in self.averages if 0.0 <= now - one[0] <= self.kept_s]
        if answer is not None and answer.place.coordinates is not None:
            self.answers.append((now, *answer.place.coordinates))
            average = self._average(now)
            if average is not None:
                self.averages.append((now, average))
        fastest = max((average for _, average in self.averages), default=0.0)
        return [one for one in self.travels if one.average_from_ms <= fastest][-1]

    def _average(self, now: float) -> float | None:
        """How fast they have gone, or None while the answers do not go back far enough."""
        older = [one for one in self.answers if now - one[0] > self.over_s / 2]
        newer = [one for one in self.answers if now - one[0] <= self.over_s / 2]
        if not older:
            return None
        then, *there = map(fmean, zip(*older, strict=True))
        when, *here = map(fmean, zip(*newer, strict=True))
        if when - then < self.over_s / 3:
            return None
        return distance_metres(*there, *here) / (when - then)


@dataclass(frozen=True)
class Band:
    """The streets an answer may be on: every stretch of the map within `radius_m` of it.

    In a straight line and not along the street, because that is how
    `check_map` measures an error where there are coordinates, and a band
    drawn along the street alone would claim more, round a corner, than the
    check counts. Each piece is the part of one stretch's fitted line inside
    the circle, from one end of it to the other.
    """

    radius_m: float
    pieces: tuple[tuple[tuple[float, float], tuple[float, float]], ...]


def _on(line: StretchLine, fraction: float) -> tuple[float, float]:
    return line[0] + line[1] * fraction, line[2] + line[3] * fraction


def _reach(
    line: StretchLine, centre: tuple[float, float], radius_m: float
) -> tuple[float, float] | None:
    """The fractions of one stretch's line within `radius_m` of `centre`, or None if none are.

    On the flat earth `distance_metres` assumes, in metres around the centre,
    where the line is `start + fraction * step` and the circle's edge is where
    that is `radius_m` long.
    """
    squeeze = cos(radians(centre[0]))

    def flat(fraction: float) -> tuple[float, float]:
        lat, lon = _on(line, fraction)
        return (
            EARTH_RADIUS_M * radians(lon - centre[1]) * squeeze,
            EARTH_RADIUS_M * radians(lat - centre[0]),
        )

    (x0, y0), (x1, y1) = flat(0.0), flat(1.0)
    dx, dy = x1 - x0, y1 - y0
    square = dx * dx + dy * dy
    if square <= 0.0:
        return None  # a line with no length to it
    half = x0 * dx + y0 * dy
    gap = half * half - square * (x0 * x0 + y0 * y0 - radius_m * radius_m)
    if gap <= 0.0:
        return None  # it passes nowhere near
    root = sqrt(gap)
    low, high = max(0.0, (-half - root) / square), min(1.0, (-half + root) / square)
    return (low, high) if low < high else None  # near, but only beyond the stretch's own ends


def band_of(found: Location, lines: Mapping[tuple[str, str], StretchLine]) -> Band | None:
    """Where an answer may be: every stretch of the map within `Location.within_m` of it.

    None when nothing says how far off it may be, when it has no coordinates, which
    keeps the withheld ones withheld, or when its own stretch has no line to draw on,
    unless it is a stop (`is_stop`), which is a corner and the streets around it are
    the band.
    """
    centre, own, radius = found.place.coordinates, found.place.key, found.within_m
    if centre is None or radius is None or (own not in lines and not is_stop(*own)):
        return None
    pieces = []
    for line in lines.values():
        reach = _reach(line, centre, radius)
        if reach is not None:
            pieces.append((_on(line, reach[0]), _on(line, reach[1])))
    return Band(radius, tuple(pieces))


# Placing an answer along its stretch by the levels (`Levels`, `--along levels`), which
# is what the commands do unless told otherwise. How far apart the fitted points are
# along the block, how wide the fit around each one is, and how much data a point needs
# around it to be chosen. The width is the best of 6, 8, 12, 16 and 24 m on the two
# Dolores outings, each held out from the other, if not by much: 15.38 m of mean error
# at 12, 15.44 at 8 and 15.66 at 24.
LEVELS_STEP_M = 2.0
LEVELS_WIDTH_M = 12.0
LEVELS_SUPPORT = 0.5


def _direction(networks: Iterable[SeenNetwork], weigh: Rarity | None) -> dict[str, float]:
    """What a scan hears, as a direction: how near each network's level says it is.

    Near rather than loud: `signal_weight` turns a level into one over the
    distance the log-distance model gives it, as it does to place an access
    point, so thirty decibels quieter is ten times further off, and a network
    heard at the floor counts for next to nothing beside one heard across the
    street. Nearness is counted from the nearest, as one, and each network is
    weighed by the root of its rarity, so that in the product of two directions
    it counts for its rarity, as in the matching (`Rarity`), or alike without
    one. Then the length is taken out: only the proportions are compared, and a
    card that reads every level six decibels low hears the same direction.
    """
    levels = {n.key: n.strength for n in networks if n.identified and n.has_signal}
    if not levels:
        return {}
    loudest = max(levels.values())
    near = {
        key: (1.0 if weigh is None else sqrt(weigh(key))) * signal_weight(level - loudest)
        for key, level in levels.items()
    }
    length = sqrt(sum(part * part for part in near.values()))
    return {key: part / length for key, part in near.items()}


def _directions(
    on_stretch: Iterable[Fingerprint],
    weigh: Rarity | None,
    heard_on: AbstractSet[int] | None = None,
) -> list[tuple[Fingerprint, dict[str, float]]]:
    """The fingerprints of a stretch that have levels, each with what it heard as a direction.

    `heard_on` is the frequencies a scan listened on (`listened`), and each
    fingerprint is then only what that scan could have heard there
    (`Fingerprint.keys_on`), as `similarity` sets the two side by side.
    """
    heard = []
    for one in on_stretch:
        networks: Iterable[SeenNetwork] = one.networks
        if heard_on is not None:
            could = one.keys_on(heard_on)
            networks = [network for network in one.networks if network.key in could]
        if seen := _direction(networks, weigh):
            heard.append((one, seen))
    return heard


# The fingerprints of a stretch with what each of them heard, as a direction (`_directions`).
_Heard = Sequence[tuple[Fingerprint, Mapping[str, float]]]


@dataclass(frozen=True)
class _Profile:
    """What the map heard along one stretch, as a direction at every point of it with data."""

    grid: tuple[float, ...]  # fractions of the stretch with data enough around them
    # Each network's part of the direction at each of them, nought where nobody listened for it.
    shares: dict[str, tuple[float, ...]]
    line: StretchLine | None  # coordinates against the fraction
    on: dict[str, frozenset[int | None]]  # the frequencies that each network was heard on there
    # How much there is around each point of the grid of the fingerprints that listened on each
    # set of frequencies. Not worked out where all of them listened on the same one.
    listened: dict[frozenset[int] | None, tuple[float, ...]]

    def cosines(self, heard: Mapping[str, float], asked: Asked) -> list[float] | None:
        """How well what a scan hears (`_direction`) fits each point of the grid, or None where
        it shares no network with the stretch.

        What it hears is taken at each of them without the networks that nobody there listened
        for (`beyond`): what was mapped with a card of one band is no worse a fit for a scan of
        two on their account.
        """
        shared = sorted(heard.keys() & self.shares.keys())
        if not shared:
            return None
        cosines = [
            sum(heard[key] * self.shares[key][index] for key in shared)
            for index in range(len(self.grid))
        ]
        beyond = self.beyond(heard, asked)
        if beyond is None:
            return cosines
        return [
            cosine / sqrt(1.0 - lost) if lost < 1.0 - 1e-9 else 0.0
            for cosine, lost in zip(cosines, beyond, strict=True)
        ]

    def beyond(self, heard: Mapping[str, float], asked: Asked) -> list[float] | None:
        """How much of what a scan hears is of networks that nobody around each point of the
        grid listened for, of the square of its length, which is one. None for a scan with no
        such network, as any is by the card that made the map."""
        lost = None
        for key, part in heard.items():
            on = self.on.get(key) or (asked.on[key],)
            could = [near for there, near in self.listened.items() if _hears(there, on)]
            if len(could) == len(self.listened):
                continue
            lost = lost or [0.0] * len(self.grid)
            for index in range(len(lost)):
                if sum(near[index] for near in could) < LEVELS_SUPPORT:
                    lost[index] += part * part
        return lost


def _hears(listened_on: AbstractSet[int] | None, on: Iterable[int | None]) -> bool:
    """Whether whoever listened on these frequencies could have heard a network that is on one
    of those. Where either does not say, it could."""
    return listened_on is None or any(one is None or one in listened_on for one in on)


def _length_of(on_stretch: Iterable[Fingerprint]) -> float:
    """How long a stretch is, in metres, or a block where nothing in the map says."""
    return length_of(on_stretch) or BLOCK_M


def _around(parts: _Heard, point: float, length: float) -> tuple[list[float], list[float]]:
    """How far from a point of a stretch each of its fingerprints is, in metres, and how much
    it counts there for that."""
    offsets = [(one.place.fraction - point) * length for one, _ in parts]
    return offsets, [exp(-(x * x) / (2 * LEVELS_WIDTH_M**2)) for x in offsets]


class _Along:
    """What the fingerprints of a stretch heard along it, and the lines through that.

    A line fitted to some points and read at one place is a sum with a term for each of the
    points, so what is said of a place is so much of what each fingerprint heard. Each network
    has its line through the ones that listened for it, and no others.
    """

    def __init__(self, parts: _Heard, length: float) -> None:
        self.parts, self.length = parts, length
        # Where the fingerprints come among them, by what they listened on.
        self.alike: dict[frozenset[int] | None, list[int]] = {}
        on: dict[str, set[int | None]] = {}
        for at, (one, seen) in enumerate(parts):
            self.alike.setdefault(one.listened_on, []).append(at)
            for network in one.networks:
                if network.key in seen:
                    on.setdefault(network.key, set()).add(network.frequency)
        self.on = {key: frozenset(on[key]) for key in sorted(on)}
        lines: dict[tuple[frozenset[int] | None, ...], set[str]] = {}
        for key, heard_on in self.on.items():
            could = tuple(there for there in self.alike if _hears(there, heard_on))
            lines.setdefault(could, set()).add(key)
        # Which of the fingerprints each line is through, in order, and which networks it is of,
        # or None where there is one line and it is of them all.
        self.lines = [
            (
                sorted(at for there in could for at in self.alike[there]),
                keys if len(lines) > 1 else None,
            )
            for could, keys in lines.items()
        ]

    def counts(self, point: float) -> list[tuple[int, float, AbstractSet[str] | None]]:
        """How much of what each fingerprint heard goes in what is said of a point, and of which
        networks, None for all of them. Nothing where too little was heard around it to say
        anything of any network."""
        offsets, weights = _around(self.parts, point, self.length)
        found: list[tuple[int, float, AbstractSet[str] | None]] = []
        for who, keys in self.lines:
            s0 = sum(weights[at] for at in who)
            if s0 < LEVELS_SUPPORT:
                continue
            s1 = sum(weights[at] * offsets[at] for at in who)
            s2 = sum(weights[at] * offsets[at] * offsets[at] for at in who)
            spread = s0 * s2 - s1 * s1
            # Every point at one fraction has no slope to fit: the plain mean.
            if spread <= 1e-9 * s0 * s2:
                found += [(at, weights[at] / s0, keys) for at in who]
                continue
            found += [(at, weights[at] * (s2 - s1 * offsets[at]) / spread, keys) for at in who]
        return found


def _profile(
    on_stretch: Sequence[Fingerprint],
    weigh: Rarity | None,
    heard_on: AbstractSet[int] | None = None,
) -> _Profile | None:
    """What the map heard along a stretch, by a local linear fit, or None without two points.

    Each network's part of the directions heard around a point, fitted as a
    line through them and read at the point, and then the length taken out as
    from a scan. Linear and not an average, because an average near the end of
    a block has data on one side only and bends every point towards the
    middle: averaged, a scan five metres from a corner went to the corner
    itself. On the two Dolores outings, each held out from the other, the line
    put the answers on the right stretch 10.8 m off and the average 11.3 m;
    over every answer the two were alike, 15.4 m and 15.3 m. A part below
    nothing, where a line carries on past its data, is nothing.

    `heard_on` is the frequencies a scan listened on, for what it could have
    heard and no more (`_directions`).

    And a network is fitted by the fingerprints that listened for it
    (`_Along`). One made with a card of one band says nothing of the networks
    of the other, and taken for one that did not find them there it brought
    each of those down along the whole of the stretch.
    """
    parts = _directions(on_stretch, weigh, heard_on)
    if len(parts) < 2:
        return None
    along = _Along(parts, _length_of(on_stretch))
    steps = max(round(along.length / LEVELS_STEP_M), 10)
    grid: list[float] = []
    shares: dict[str, list[float]] = {key: [] for key in along.on}
    for index in range(steps + 1):
        counts = along.counts(index / steps)
        if not counts:
            continue
        fitted = dict.fromkeys(shares, 0.0)
        for at, count, keys in counts:
            for key, part in parts[at][1].items():
                if keys is None or key in keys:
                    fitted[key] += count * part
        there = [max(part, 0.0) for part in fitted.values()]
        # A point where every part came out below nothing has no direction, and
        # fits no scan.
        size = sqrt(sum(part * part for part in there)) or 1.0
        grid.append(index / steps)
        for key, part in zip(shares, there, strict=True):
            shares[key].append(part / size)
    near = [_around(parts, point, along.length)[1] for point in grid if len(along.alike) > 1]
    return _Profile(
        tuple(grid),
        {key: tuple(each) for key, each in shares.items()},
        _line(on_stretch),
        along.on,
        {
            there: tuple(sum(weights[at] for at in who) for weights in near)
            for there, who in along.alike.items()
        },
    )


class Levels:
    """An answer's place along its stretch, from how near its networks sound along it.

    `--along levels`, and the default of the commands since a third outing, mapped
    by its own GPS, had its repeated passes placed 9.2 m off with it and 14.8 m
    without. The place along the stretch is otherwise the middle of the fingerprints
    that matched, which is only as fine as they are and leans towards the middle of
    the block near its ends. Here what the map heard along the stretch is a
    direction at every point of it, of how near each network sounds there
    (`_direction`, `_profile`), and the answer is the point whose direction is
    nearest the scan's: the largest cosine between the two. Directions and not
    levels, so a card that reads six decibels low lands in the same place, and it
    needs no `--match signal`. Each network weighs what it weighs in the matching:
    its rarity in the map, nothing more when `by_rarity` is False, and the `Rarity`
    given when one is.

    And only what the scan could have heard is set against it, as in the
    matching (`listened`): a network the map heard on a frequency the scan did
    not listen on is left out of the stretch, which is fitted again without it.
    Counted, it was a silence nobody listened for. With the scans of the second
    Dolores outing cut down to their 2.4 GHz networks, as a card of that band
    alone hears them, and held out a pass at a time, leaving it out took the
    mean error from 30.0 m to 29.5 m. A network that some of the fingerprints of
    the stretch never listened for is fitted by the ones that did (`_profile`),
    and one that none of them around a point did is no part of how well the
    scan fits there (`_Profile.beyond`).

    The stretch is this one's to choose only in a tie that nothing else settled
    (`Location.rival`): of the two stretches that matched about alike, the one
    what the scan hears fits better, and the matching's first when they fit
    alike. Otherwise only the fraction moves, as with `Pace`. Across the two
    Dolores outings, each held out from the other, that put 2216 answers of
    2764 on the right stretch where 2019 were, and none far off where 8 were,
    and the mean error went from 15.4 m to 13.5 m; a pass at a time, from
    32.1 m to 31.6 m on the first outing and from 25.8 m to 25.5 m on the
    second. Choosing among every stretch that matched, tie or not, did no
    better across the days, 13.6 m, for 655 stretches changed where this
    changes 474; a pass at a time its mean errors were a few decimetres lower,
    but on the second outing it took 16 answers off the right stretch, where
    this puts 2 more on it.

    A stretch with fewer than two fingerprints with levels, or a scan that
    shares no network with it, is answered as it was, and a tie with one of
    those on either side stays as the matching left it.
    """

    def __init__(
        self, fingerprints: Sequence[Fingerprint], by_rarity: bool | Rarity = True
    ) -> None:
        self.by_stretch: dict[tuple[str, str], list[Fingerprint]] = {}
        for one in fingerprints:
            self.by_stretch.setdefault(one.place.key, []).append(one)
        if isinstance(by_rarity, Rarity):
            self.weigh: Rarity | None = by_rarity
        else:
            self.weigh = key_weights(fingerprints) if by_rarity else None
        self.fitted: dict[tuple[tuple[str, str], frozenset[int]], _Profile | None] = {}
        self.heard_on: dict[tuple[str, str], frozenset[int]] = {}

    @classmethod
    def of(cls, fingerprints: Sequence[Fingerprint], by_rarity: bool | Rarity = True) -> Self:
        """What this map heard along its stretches, fitted as each is first asked for."""
        return cls(fingerprints, by_rarity)

    def profile(
        self, key: tuple[str, str], heard_on: AbstractSet[int] | None = None
    ) -> _Profile | None:
        """What the map heard along the stretch that a scan which listened on `heard_on`
        could have heard, fitted the first time it is asked for.

        Kept by the frequencies the stretch was heard on that the scan did not
        listen on, which is all that the fit depends on: a scan that listened on
        every one of them, or that does not say, has the fit of everything heard
        there. A run asks for few: on the second Dolores outing, which swept a few
        channels a cycle, 2575 scans listened on 2562 different sets of
        frequencies, and filled in (`filled_in`), as a run's scans are, on one.
        """
        on_stretch = self.by_stretch.get(key, [])
        if key not in self.heard_on:  # which takes going through all that was heard there
            self.heard_on[key] = frozenset(
                network.frequency
                for one in on_stretch
                for network in one.networks
                if network.identified and network.frequency is not None
            )
        unheard = frozenset() if heard_on is None else self.heard_on[key] - heard_on
        if (key, unheard) not in self.fitted:
            self.fitted[key, unheard] = _profile(
                on_stretch, self.weigh, heard_on if unheard else None
            )
        return self.fitted[key, unheard]

    def fit(
        self, place: Place, heard: Mapping[str, float], asked: Asked
    ) -> tuple[float, float, _Profile] | None:
        """How well what the scan hears (`_direction`) fits the stretch of an answer, and where.

        The largest cosine along the stretch, rounded, the fraction it is at, and
        the profile it was read from. None for a stretch with no profile, or one
        that shares no network with the scan.
        """
        profile = self.profile(place.key, asked.listened)
        cosines = None if profile is None else profile.cosines(heard, asked)
        if profile is None or cosines is None:
            return None
        # Rounded, and then the nearest to where the matching put it: a
        # stretch that says nothing about one point over another leaves it there.
        # Never empty: the point of the grid nearest any fingerprint is within a
        # step of it, and the fit there has that fingerprint's full weight.
        best, _, fraction = min(
            (-round(cosine, 9), abs(fraction - place.fraction), fraction)
            for fraction, cosine in zip(profile.grid, cosines, strict=True)
        )
        return -best, fraction, profile

    def likeness(
        self, key: tuple[str, str], networks: Iterable[SeenNetwork]
    ) -> list[tuple[float, float]] | None:
        """How like what the map heard at each point of a stretch a scan is: the points that
        there is anything to say of, as fractions of it, each with the cosine there.

        All of them nought for a scan that hears nothing that was heard down it, and None for a
        stretch that the map has nothing to say of.
        """
        asked = Asked(networks)
        profile = self.profile(key, asked.listened)
        if profile is None:
            return None
        cosines = profile.cosines(_direction(networks, self.weigh), asked)
        return list(zip(profile.grid, cosines or [0.0] * len(profile.grid), strict=True))

    def place(self, found: Location | None, networks: Iterable[SeenNetwork]) -> Location | None:
        """This answer, with its fraction where what the scan hears fits the stretch best.

        And on the other stretch of a tie that nothing settled (`Location.rival`),
        when what the scan hears fits that one better: still uncertain, and naming
        the stretch the matching had put first.
        """
        if found is None:
            return None
        heard, asked = _direction(networks, self.weigh), Asked(networks)
        fit = self.fit(found.place, heard, asked)
        if fit is None:
            return found
        if found.rival is not None:
            other = self.fit(found.rival.place, heard, asked)
            if other is not None and other[0] > fit[0]:
                found, fit = found.rival, other
        _, fraction, profile = fit
        place = found.place
        lat, lon = place.lat, place.lon
        if profile.line is not None and place.coordinates is not None:
            lat = profile.line[0] + profile.line[1] * fraction
            lon = profile.line[2] + profile.line[3] * fraction
        # The tie has had its say, and the other stretch is no longer this one's.
        moved = replace(place, fraction=fraction, lat=lat, lon=lon)
        return replace(found, place=moved, rival=None, rssi_cosine=fit[0])

    def shares(
        self, place: Place, networks: Iterable[SeenNetwork]
    ) -> list[tuple[float, Fingerprint]]:
        """How much of the fit at a place of a stretch comes from each fingerprint of it.

        That is, of the cosine between what a scan hears and what the map heard there
        (`fit`). What the map heard there is a line through what was heard around it, which
        is a sum with a term for each fingerprint, so the cosine is one as well, and these
        are its terms. The one of a fingerprint that the scan hears nothing of is nought, and
        near the end of what was walked, where a line leans on the near side of its data and
        away from the far one, a far one can take from the fit and be less than that.

        For a place where this put an answer. Nothing, for a stretch that has no fit.
        """
        heard, asked = _direction(networks, self.weigh), Asked(networks)
        on_stretch = self.by_stretch.get(place.key, [])
        profile = self.profile(place.key, asked.listened)
        if profile is None:
            return []
        parts = _directions(on_stretch, self.weigh, asked.listened)
        put: list[dict[str, float]] = [{} for _ in parts]
        fitted: dict[str, float] = {}
        for at, count, keys in _Along(parts, _length_of(on_stretch)).counts(place.fraction):
            for key, part in parts[at][1].items():
                if keys is None or key in keys:
                    put[at][key] = count * part
                    fitted[key] = fitted.get(key, 0.0) + count * part
        there = {key: part for key, part in fitted.items() if part > 0.0}
        size = sqrt(sum(part * part for part in there.values())) or 1.0
        beyond = profile.beyond(heard, asked)
        if beyond is not None:
            at = min(range(len(beyond)), key=lambda i: abs(profile.grid[i] - place.fraction))
            size *= sqrt(1.0 - beyond[at])
        return [
            (
                sum(
                    heard[key] * part for key, part in each.items() if key in heard and key in there
                )
                / size,
                one,
            )
            for each, (one, _) in zip(put, parts, strict=True)
        ]


def located(
    fingerprints: Sequence[Fingerprint],
    scans: Sequence[Iterable[SeenNetwork]],
    sequence: str = "tie",
    by_signal: bool = False,
    by_rarity: bool = True,
    along: str = "levels",
) -> Location | None:
    """Where the last of a run of scans puts you, as `--locate` says it: on the stretch that
    `locate_sequence` has it on, and along it where the levels put it (`Levels`), unless
    `along` is "matches".

    It is also what a live run makes of the scan before it keeps it to a pace (`LiveRun`).
    """
    weigh = key_weights(fingerprints) if by_rarity else False
    found = locate_sequence(fingerprints, scans, sequence, by_signal, by_rarity=weigh)
    return Levels.of(fingerprints, weigh).place(found, scans[-1]) if along == "levels" else found


def follow(
    fingerprints: Sequence[Fingerprint],
    scans: Iterable[Iterable[SeenNetwork]],
    sequence: str = "tie",
    by_signal: bool = False,
    by_rarity: bool | Rarity = True,
) -> Iterator[Location | None]:
    """Where each scan of a live run puts you, with the scans before it having a say.

    One answer per scan, each what `locate_sequence` says of the last
    `LOOK_BACK + 1` of them, so a tie is settled by the walk the way
    `--locate LOG` settles it, and the path can be chosen the same way, on
    scans taken a few seconds apart as they happen rather than read back from
    a file. No clock and no voice, which are the command's. The scans come
    from outside rather than being taken here so that a cycle whose scan
    failed is simply not handed in: the run keeps what the cycles before it
    knew, and one cycle without a radio does not throw away the walk.

    What it keeps of them is what each could have been, so each is set against
    the map once. Up to Enodia 0.14.0 it kept the scans, and every tie looked the
    three before it up again: on three real outings, more than half of what
    `--locate --watch` looked up, for the same answers. Going through a log again
    never paid for that, since its map (`Rest`) remembers what it was asked.
    """
    before: deque[list[Candidate]] = deque(maxlen=LOOK_BACK)
    # The map is the same one for the whole run, so what its networks weigh is
    # worked out here and not again for every scan handed in.
    weigh = key_weights(fingerprints) if by_rarity is True else by_rarity
    for scan in scans:
        ranked = _candidates(fingerprints, scan, by_signal, by_rarity=weigh)
        found = _in_sequence(ranked, before, sequence)
        before.append(ranked)
        yield found


# --- On the map or off it ------------------------------------------------

# Whether a live run is on the map (`OnTheMap`): over how many seconds its scans
# are taken together, how well they have to match on average for the map to have
# found it, and how many scans in a row, over how many seconds at least, have to
# match nothing for the map to have lost it. Up to Enodia 0.12.0 any match found
# it and three misses in a row lost it. On three real outings, each on the maps of
# the other two (`samples/dolores_gps/check_off_the_map.py`), that showed a place
# 28% of the time more than 50 m off the map, and this does 15%. On the map it
# shows one up to 1% less often, and 1 to 3% less on a map three months old, and
# says that it is lost a quarter as many times. The average was tried for losing it
# as well, and on that old map, which matches worse all over, it lost one scan in
# seven, whose answers were as good as the rest.
ON_THE_MAP_S = 15.0
FOUND_FROM = 0.18
MISSES_BEFORE_LOST = 3
LOST_AFTER_S = 5.0


class OnTheMap:
    """Whether a live run is on the map, by its last scans together and not by one.

    Off the map a scan still has a best match, and the floor it has to clear
    (`SIMILARITY_FLOOR`) does not keep all of those out: the routers of the last
    mapped block are heard a block or two further on, and now and then enough of
    them for a place a hundred metres from where the scan was taken. On the map,
    a round of a few channels now and then matches nothing. One scan does not
    tell the two apart, and several do.

    So the map has found a run once its scans of the last `seconds` match by
    `found_from` on average, each by the similarity of its answer, and one that
    matched nothing as nought. It has lost it once `misses` scans in a row have
    matched nothing and nothing has for `lost_after` seconds: at a scan a second
    three of them are over in no time. How well they match does not lose it. A map
    matches worse the older it is, on every one of its streets, and the answers
    that match an old one worst are no further off than the rest.

    With a `found_from` of nought any scan that matches something finds it.
    """

    def __init__(
        self,
        found_from: float = FOUND_FROM,
        seconds: float = ON_THE_MAP_S,
        misses: int = MISSES_BEFORE_LOST,
        lost_after: float = LOST_AFTER_S,
    ) -> None:
        self.found_from = found_from
        self.seconds = seconds
        self.misses = misses
        self.lost_after = lost_after
        self.here = False
        # When each scan of the last seconds was taken and how well it matched, how
        # many in a row have matched nothing, and when the last that did was taken.
        self.scans: deque[tuple[float, float]] = deque()
        self.missed = 0
        self.matched = 0.0

    @property
    def average(self) -> float:
        """How well the scans of the last seconds match, one that matched nothing as nought.

        To the ninth decimal, which is past what a similarity tells apart. Each is
        made of sums over sets of networks, a set comes in another order in every
        run, and up to Python 3.11 the last digit of a sum goes by the order: the
        same scans averaged 0.5 in one run and a hair under it, or 49%, in the next.
        """
        if not self.scans:
            return 0.0
        return round(sum(score for _, score in self.scans) / len(self.scans), 9)

    def keep(self, found: Location | None, when: float) -> bool:
        """Whether the run is on the map as of this scan, given what it matched, if anything."""
        self.scans.append((when, 0.0 if found is None else found.score))
        while when - self.scans[0][0] >= self.seconds:
            self.scans.popleft()
        if found is None:
            self.missed += 1
        else:
            self.missed, self.matched = 0, when
        if self.here:
            self.here = self.missed < self.misses or when - self.matched < self.lost_after
        else:
            # By a scan that says where, and not by one that matched nothing while
            # an older one like it went out of the average.
            self.here = found is not None and self.average >= self.found_from
        return self.here

    def forget(self) -> None:
        """Start again, as after a radio that was blocked: what came before says nothing of now."""
        self.scans.clear()
        self.here, self.missed = False, 0


# --- One card against another ---------------------------------------------

# Learning, on the run, how far this card reads from the one that built the map
# (`Calibration`). How sure a level-free answer must be before it teaches
# anything, how near along its stretch a fingerprint must be to be compared
# with the scan, how strong a pair has to be, on the mean of its two readings,
# how many pairs make an offset and how many are kept, and past how many
# decibels it is not a card reading differently but something else.
CALIBRATION_SURE = 0.4
CALIBRATION_NEAR_M = 10.0
CALIBRATION_STRONG = -75.0
CALIBRATION_PAIRS = 30
CALIBRATION_KEPT = 500
CALIBRATION_MOST_DB = 20.0


def shifted(networks: Iterable[SeenNetwork], db: float) -> list[SeenNetwork]:
    """The same networks, every level read `db` decibels higher.

    In dBm when the backend reported it, and in the percentage otherwise, by
    the same 0.6 dB a point that `SeenNetwork.strength` reads it with, since
    that is the level a percentage-only reading is compared at.
    """
    out = []
    for network in networks:
        if network.signal_dbm is not None:
            network = replace(network, signal_dbm=round(network.signal_dbm + db))
        elif network.signal_percent is not None:
            percent = round(network.signal_percent + db / 0.6)
            network = replace(network, signal_percent=max(0, min(100, percent)))
        out.append(network)
    return out


class Calibration:
    """How many decibels this card reads from the card that built the map, learned on the run.

    Two cards hear the same network several dB apart, and `--match signal`
    compares levels, so a card reading six below the map's scores every place
    as a poorer match than it is, and a street it knows comes back "not on the
    map". The run can measure it without being told anything. Matching on which
    networks are in view does not look at levels at all, so where that is sure
    of the place, the levels this card heard can be set against the ones the map
    kept there, and the median of the difference is the card's offset.

    The pairs are chosen on the mean of their two readings, and not on either
    one. Chosen on this card's reading, a card that misses its faintest networks
    keeps only the readings that came out high, and the offset came out short of
    the truth; chosen on the map's, the map's strong readings were partly the
    luck of that day, which regresses on this one, and it came out long. On the
    mean, neither side's luck decides which pairs count.
    """

    def __init__(self) -> None:
        self.pairs: deque[float] = deque(maxlen=CALIBRATION_KEPT)

    @property
    def measured(self) -> float | None:
        """The median difference, this card less the map's, once there are pairs enough."""
        return median(self.pairs) if len(self.pairs) >= CALIBRATION_PAIRS else None

    @property
    def offset(self) -> float | None:
        """What to correct by, or None: not enough pairs, or too far to be a card."""
        found = self.measured
        return found if found is not None and abs(found) <= CALIBRATION_MOST_DB else None

    def learn(
        self,
        fingerprints: Sequence[Fingerprint],
        networks: Iterable[SeenNetwork],
        by_rarity: bool | Rarity = True,
    ) -> None:
        """Set this scan's levels against the map's, where the map is sure where it was taken."""
        heard = networks if isinstance(networks, InView) else list(networks)
        sure = locate_scan(fingerprints, heard, by_signal=False, by_rarity=by_rarity)
        if sure is None or sure.uncertain or sure.score < CALIBRATION_SURE:
            return
        place = sure.place
        near = CALIBRATION_NEAR_M / place.length_m if place.length_m else 0.1
        beside = [
            one
            for one in fingerprints
            if one.place.key == place.key and abs(one.place.fraction - place.fraction) <= near
        ]
        mine = Asked(heard)
        if not beside:
            return
        closest = max(beside, key=lambda one: similarity(mine, one, heard_on=mine.listened))
        for key, level in mine.items():
            other = closest.signals.get(key)
            if level is None or other is None:
                continue
            if (level + other) / 2 >= CALIBRATION_STRONG:
                self.pairs.append(level - other)

    @overload
    def correct(self, networks: InView) -> InView: ...
    @overload
    def correct(self, networks: Iterable[SeenNetwork]) -> list[SeenNetwork]: ...
    def correct(self, networks: Iterable[SeenNetwork]) -> list[SeenNetwork] | InView:
        """The networks at the levels the map's card would have read them at, and a look
        still with what it swept."""
        offset = self.offset
        fixed = list(networks) if offset is None else shifted(networks, -offset)
        return InView(fixed, networks.swept) if isinstance(networks, InView) else fixed


def how_sure(location: Location) -> str:
    """How many walks agree on an answer, how well the best matched and how far apart they lay.

    The words `--locate` prints under the answer, and the live map's panel
    beside it. The spread only when there are two walks to spread: one walk
    speaks once, and the spread of a single look is nought whatever the
    answer, which read as certainty.
    """
    if not location.matches:  # read off the log of a run, which does not say
        return f"best similarity {location.score:.0%}"
    if location.matches == 1:
        return f"1 walk, best similarity {location.score:.0%}"
    spread = location.place.metres(location.spread)
    return (
        f"{location.matches} walks agree, best similarity {location.score:.0%}, "
        f"spread {location.spread:.0%} of the stretch"
        + ("" if spread is None else f" ({spread:.0f} m)")
    )


def otherwise(location: Location) -> str | None:
    """What else an answer could have been and what decided it, or None if nothing else.

    A tie the scans before it settled, a tie they could not, or a scan they
    overruled. Two stretches that meet at the corner both answers are at are
    no tie at all (`Location.uncertain`), and get nothing said about them.
    """

    def before(one: str, many: str) -> str:
        n = location.settled
        return f"The scan before it {one}" if n == 1 else f"The {n} scans before it {many}"

    if location.alternative is not None and location.settled:
        return (
            f"The scan alone could as easily be {said(location.alternative)}. "
            f"{before('settles', 'settle')} it here."
        )
    if location.uncertain and location.alternative is not None:
        return f"Uncertain: it could as easily be {said(location.alternative)}"
    if location.doubted:
        return "Uncertain: another stretch matched as well, and the log does not say which"
    if location.alone is not None:
        return (
            f"The scan alone would have said {said(location.alone)}. "
            f"{before('puts', 'put')} it here."
        )
    return None


def how_near(location: Location) -> str | None:
    """How far off an answer may be, or None of one that a run did not say it of (`within_m`)."""
    if location.within_m is None:
        return None
    return f"Within about {5 * round(location.within_m / 5)} m, 2 times in 3"


def rounded_down(share: float) -> str:
    """A share as a percentage, and never as one that it does not reach.

    It is read beside what it takes, and just short of that is not it. One that
    is whole is itself, though a hundred times 0.29 comes out a hair under 29.
    """
    return f"{int(round(100 * share, 7))}%"


def map_state(standing: OnTheMap) -> str | None:
    """Why an answer is held over the last scans, or, with none held, why there is none.

    With nothing matched there is no average to give, and one that is enough is
    waiting for a scan that says where.
    """
    if standing.here and standing.missed:
        scans = "this scan" if standing.missed == 1 else f"the last {standing.missed} scans"
        over = f", over {standing.lost_after:.0f} seconds," if standing.lost_after else ""
        return (
            f"Nothing on the map looks like {scans}: the answer before stays "
            f"until {standing.misses} in a row{over} match nothing"
        )
    if not standing.here and 0.0 < standing.average < standing.found_from:
        return (
            f"The last {standing.seconds:.0f} seconds match the map by "
            f"{rounded_down(standing.average)} on average, "
            f"and it takes {standing.found_from:.0%} to say where"
        )
    return None


def format_location(location: Location | None, map_path: str | Path) -> str:
    """Human-readable answer to "where am I"."""
    if location is None:
        return (
            f"Not on the map: nothing in {map_path} looks like what is in view.\n"
            "Either this street has not been walked yet, or too much of it has changed."
        )
    lines = [f"You are {location.describe()}"]
    where = location.place.coordinates
    if where is not None:
        lines.append(f"  around [{where[0]:.5f}, {where[1]:.5f}]")
    lines.append(f"  {how_sure(location)}")
    if location.when is not None:
        lines.append(f"  from evidence last gathered {location.when.strftime('%Y-%m-%d %H:%M')}")
    if (sentence := otherwise(location)) is not None:
        lines.append(f"  {sentence}")
    if location.scattered_m is not None:
        lines.append(
            f"  No coordinates given: the fingerprints behind this answer are "
            f"{location.scattered_m / 1000:.0f} km apart, so two different places in the map "
            f'are called "{location.place.name_from}" and "{location.place.name_to}". '
            "Crossing names have to be unique across a map, and the middle of the two would "
            "be a place neither of them is."
        )
    return "\n".join(lines)


# --- Scanning where you stand ------------------------------------------------


class RadioBlocked(RuntimeError):
    """The Wi-Fi radio is switched off, so a scan would hear nothing."""


@dataclass(frozen=True)
class InView:
    """What one fresh scan from every radio heard, and the frequencies it swept.

    `swept` is every frequency some card that answered swept, or None if one of
    them cannot say, which is how `merged_scans` puts a cycle's together.

    It is also a scan as the matching takes it: iterated, it is its networks,
    so it goes wherever a scan's networks go, and what it swept goes with them
    as far as `similarity` (`listened`).

    `asked` and `took` are how the scan went, for the log to say beside what it swept:
    the frequencies the cards were asked to sweep between them, or None where one of
    them was asked for every one, and the seconds their scans took, one after another.
    They are no part of what was heard, nor of what makes two looks the same one.
    """

    networks: list[SeenNetwork]
    swept: frozenset[int] | None = None
    asked: frozenset[int] | None = field(default=None, compare=False)
    took: float | None = field(default=None, compare=False)
    # Which cards it is of: the ones that answered, of the ones that were asked.
    cards: tuple[str, ...] = field(default=(), compare=False)

    def __iter__(self) -> Iterator[SeenNetwork]:
        return iter(self.networks)


def listened(networks: Iterable[SeenNetwork]) -> frozenset[int] | None:
    """The frequencies a scan listened on, or None when it does not say.

    What it swept, and every frequency it heard a network on as well. The list
    of what was swept can be short and is never long, since the kernel names
    the channels it was asked for and a sweep cut short claims none of them, and
    a network heard on a channel missing from it was listened for all the same:
    left out, the fingerprint's own sighting of it would be, and the scan's
    would be counted as one the fingerprint never had.
    """
    if not isinstance(networks, InView) or networks.swept is None:
        return None
    return _with_heard(networks.swept, networks.networks)


def scan_now(
    interfaces: Sequence[str] | str | None = None,
    planner: ChannelPlanner | None = None,
    clock: Callable[[], float] | None = None,
    timer: Callable[[], float] = time.perf_counter,
) -> InView:
    """One fresh scan of what is in view, from every radio, as one set of networks.

    Every interface and not just the first, and the same union the capture path
    makes of a cycle. The map was built from `merged_scans`, which puts both
    cards' views together, so looking yourself up with one card's half is
    training on the whole and asking with a fraction: the overlap that decides
    where you are comes out low for no reason but which radio answered.

    And what they swept between them, which is what `--log` writes beside the
    networks. A card that was refused swept nothing of this look, and is not
    part of it.

    `interfaces` names the cards to ask, and without it every Wi-Fi interface
    is asked. One name on its own is one card: a string is a sequence too, of
    its letters, and `scan_now("wlan0")` went looking for a radio called `w`.

    With `planner`, each card sweeps the channels it plans for it, as the cards
    of a walk with `--sweep busy` do (`ChannelPlanner.sweep`), and the look is
    what their rounds heard on the channels they swept between them. The rest
    is for the looks before it to fill in (`LastHeard`), which `--locate
    --watch` does before it locates anything. The planner is the run's, handed
    in look after look, since what it plans is what the rounds before taught
    it, and `clock` is the one it plans by, `time.monotonic` unless another is
    handed in. What it has to say of a card is printed, the first time.

    The look comes with the cards that answered (`InView.cards`), which is all that is
    left of whose it is, and with how it went (`InView.asked`, `InView.took`): of a round the
    planner plans, as the planner had it, by its clock. A scan of every channel is timed
    by `timer`, which is no clock that anything is planned by or kept to a pace by.
    """
    if isinstance(interfaces, str):
        interfaces = [interfaces]
    cards = list(interfaces) if interfaces else ifpeek.get_wifi_interfaces()
    if not cards:
        raise RadioBlocked("no Wi-Fi interface found")
    if clock is None:
        clock = time.monotonic
    seen: dict[str, SeenNetwork] = {}
    anonymous: list[SeenNetwork] = []
    answered: list[frozenset[int] | None] = []
    asked: list[frozenset[int] | None] = []
    took = 0.0
    refused = []
    of = []
    for card in cards:
        try:
            stopped = ifpeek.interface_rfkill(card)
        # Not being able to read the switch is not the switch being off, and it
        # is certainly not a reason to stop asking the other cards. The scan
        # loop settled this the same way.
        except Exception as exc:  # noqa: BLE001
            print(f"Could not read the radio switch of {card}: {exc}")
            stopped = None
        if stopped:
            refused.append(f"{card}: radio {stopped} blocked (rfkill)")
            continue
        # What the card was asked to sweep, None for every channel, and how long it took.
        went: tuple[frozenset[int] | None, float | None] = (None, None)
        try:
            if planner is None:
                started = timer()
                found = scan_with(card, fresh=True)
                went = (None, timer() - started)
            else:
                found, note = planner.sweep(card, partial(_fresh_scan, card), clock)
                if note is not None:
                    print(f"{card}: {note}", flush=True)
                # As the planner had the round, which is how it told what the round
                # itself heard from what the ones before it did (`heard_in`).
                state = planner.cards.get(card)
                if state is not None:
                    went = (state.asked, state.took)
        # One card refusing is not the end of the walk, the same way it is not
        # in the scan loop. A map can be built walking on wlan1 while wlan0
        # fails, and then failing to look yourself up with those same two cards
        # because wlan0 is asked first would be a strange thing to do.
        except Exception as exc:  # noqa: BLE001
            refused.append(f"{card}: {exc}")
            continue
        if found is None:  # pragma: no cover - a fresh scan raises rather than answer None
            continue
        of.append(card)
        answered.append(found.swept)
        asked.append(went[0])
        took += went[1] or 0.0
        for ap in found.access_points:
            network = seen_network(ap)
            if not network.identified:
                # Kept, and never folded: one empty key cannot stand for every
                # anonymous network the cards heard between them.
                anonymous.append(network)
            elif network.key not in seen or network.strength > seen[network.key].strength:
                seen[network.key] = network
    if not answered:
        raise RadioBlocked(", ".join(refused))
    return InView(
        [*seen.values(), *anonymous],
        swept_by_any(answered),
        swept_by_any(asked),
        took,
        tuple(of),
    )


def _fresh_scan(card: str, frequencies: frozenset[int] | None) -> ifpeek.WifiScan:
    """A fresh scan of `card`, of those frequencies only, or of every one for None."""
    return scan_with(card, fresh=True, frequencies=frequencies)


# --- A live run ----------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One scan of a live run: what it found, and where the run says you are after it."""

    found: Location | None  # what it matched, kept to the pace, or None when that was nothing
    # That, or the last answer while the run holds it over a scan that matched
    # nothing, or None while it is not on the map.
    shown: Location | None


@dataclass(frozen=True)
class Side:
    """One of two stretches a scan could be on, and how alike the two are."""

    place: Place
    score: float


@dataclass(frozen=True)
class Says:
    """What one network says of two stretches: above nought for the first, below for the other."""

    key: str
    heard: bool  # by the scan, or only by the map at one of the two
    level: float | None
    leans: float


@dataclass(frozen=True)
class Apart:
    """Two stretches a scan could be on, and what tells them apart (`LiveRun.tell_apart`)."""

    one: Side
    other: Side
    says: tuple[Says, ...]  # the ones that say the most first


class LiveRun:
    """What `--locate --watch` makes of its scans, one after another.

    Each is placed with the ones before it (`follow`), along its stretch by the
    levels (`Levels`), and kept to a pace (`Pace`), and the run goes by it while it
    is on the map (`OnTheMap`). It comes with how far off it may be, for somebody going
    by `travel`. With a `travel` of None nobody has said how they go: they are on foot
    until the answers say otherwise (`Speedometer`), and `travel` and the pace go by it
    from then on. Matching by the signal, the card is calibrated as it goes
    (`Calibration`), and the levels corrected before they are compared.

    It has no radio, no clock, no voice and no page, which are the command's: the
    scans come from outside, and so does the time each answer is given at. So a log
    of the run goes through it again afterwards (`replay`) and says what the run
    said, and what is measured of a run is what somebody saw on the page.
    """

    def __init__(
        self,
        fingerprints: Sequence[Fingerprint],
        pace: Pace | None = None,
        sequence: str = "tie",
        by_signal: bool = False,
        by_rarity: bool = True,
        along: str = "levels",
        travel: Travel | None = ON_FOOT,
    ) -> None:
        self.fingerprints = fingerprints
        self.pace = pace
        self.travel = ON_FOOT if travel is None else travel
        # Where nobody has said how they go, and how many of the scans it took them for each.
        self.speedometer = Speedometer() if travel is None else None
        self.went: Counter[str] = Counter()
        self.sequence = sequence
        self.by_signal = by_signal
        # What the networks weigh, worked out once for the whole run.
        self.weigh = key_weights(fingerprints) if by_rarity else False
        self.levels = Levels.of(fingerprints, self.weigh) if along == "levels" else None
        self.calibration = Calibration() if by_signal else None
        # By the signal the similarities are on a scale of their own, and far below
        # what the networks have to reach, so any match finds you and three misses
        # lose you.
        self.standing = OnTheMap(found_from=0.0, lost_after=0.0) if by_signal else OnTheMap()
        self.look = InView([])  # the last scan, as it was set against the map
        self._last: Location | None = None

    @cached_property
    def mapped(self) -> frozenset[str]:
        """Every network the map has."""
        return frozenset(key for one in self.fingerprints for key in one.keys)

    def _heard(self, scan: InView) -> InView:
        """A scan at the levels the map's card would have read, once the run knows them."""
        if self.calibration is not None:
            self.calibration.learn(self.fingerprints, scan, self.weigh)
            scan = self.calibration.correct(scan)
        self.look = scan
        return scan

    def follow(self, scans: Iterable[InView], clock: Callable[[], float]) -> Iterator[Step]:
        """What the run makes of each scan handed in, as it is handed in.

        `clock` is asked for the time, in seconds, once each answer is worked out.
        """
        answers = follow(
            self.fingerprints,
            map(self._heard, scans),
            self.sequence,
            self.by_signal,
            self.weigh,
        )
        for answer in answers:
            if self.levels is not None:
                answer = self.levels.place(answer, self.look)
            now = clock()
            if self.speedometer is not None:
                self._go(self.speedometer.keep(answer, now))
            found = answer if self.pace is None else self.pace.keep(answer, now)
            if found is not None:
                found = self._within(found)
            if not self.standing.keep(found, now):
                self._last = None
            elif found is not None:
                self._last = found
            shown = self._last
            if found is None and shown is not None:
                shown = self._within(shown, now - self.standing.matched)
            yield Step(found, shown)

    def _go(self, travel: Travel) -> None:
        """Take whoever the run is of to be going this way as of this scan."""
        self.travel = travel
        self.went[travel.said] += 1
        if self.pace is not None:
            self.pace.max_speed_ms = travel.max_speed_ms
            self.pace.acceleration_ms2 = travel.acceleration_ms2

    def _within(self, answer: Location, held_s: float = 0.0) -> Location:
        """An answer with how far off it may be, where it has a place to be off from and the
        run matches the one way that was measured in, by networks weighed by rarity."""
        if self.by_signal or self.weigh is False or answer.place.coordinates is None:
            return answer
        # The clock of a log can go back, and nobody was ever nearer for that.
        return replace(answer, within_m=self.travel.band_m(answer.score, max(held_s, 0.0)))

    def blocked(self) -> None:
        """The radio was off for a cycle, and what the run knew says nothing of where it is now."""
        self.standing.forget()

    @cached_property
    def _around(self) -> list[tuple[list[int], list[tuple[int, int]]]]:
        """Each walk of the map as which of the fingerprints are its own, in the order they were
        taken, and which of those are one look with each (`_looks_around`)."""
        walks: dict[object, list[tuple[float, int]]] = {}
        for at, one in enumerate(self.fingerprints):
            if one.walk and one.time is not None:
                walks.setdefault(one.recording, []).append((one.time.timestamp(), at))
            else:
                walks[at] = [(0.0, at)]  # a look by itself
        return [
            ([at for _, at in walk], _looks_around([stamp for stamp, _ in walk]))
            for walk in map(sorted, walks.values())
        ]

    def alike(self, look: InView) -> list[float]:
        """How alike a scan and what the map heard around each of its fingerprints are.

        `look` is that of one of the run's scans, which is how the scan was set against the
        map. Around a fingerprint are the ones of the same walk that are one look with it, and
        this is the mean of them, which is what the matching ranks the stretches on (`Look`):
        the stretch that has the highest of these is the one it puts first. What the levels
        and the scans before settle comes after that, and is no part of this.
        """
        query = Asked(look)
        weights = self.weigh if isinstance(self.weigh, Rarity) else None
        alone = [
            similarity(query, one, self.by_signal, weights, query.listened)
            for one in self.fingerprints
        ]
        around = [0.0] * len(alone)
        for walk, reach in self._around:
            running = list(accumulate((alone[at] for at in walk), initial=0.0))
            for at, (low, high) in zip(walk, reach, strict=True):
                around[at] = (running[high] - running[low]) / (high - low)
        return around

    def tell_apart(
        self, look: InView, one: tuple[str, str], other: tuple[str, str] | None = None
    ) -> Apart | None:
        """How alike a scan and two stretches are, and which networks say one or the other.

        `one` and `other` are the keys of the two (`Place.key`), and without the second it is
        the stretch most like the scan but for the first. None where the map has not both.

        Each is as alike as the part of it that is most like the scan (`alike`), which is what
        the stretches are ranked on. What a network says is how much of the difference between
        the two goes when it is left out, of the scan and of the map alike, so it is of the
        matching and not beside it. One that the scan did not hear, on a frequency it listened
        on, says something as well: that this is not where the map has it.
        """
        around = self.alike(look)
        best: dict[tuple[str, str], int] = {}
        for at, score in enumerate(around):
            key = self.fingerprints[at].place.key
            if key not in best or score > around[best[key]]:
                best[key] = at
        rest = [key for key in best if key != one] if other is None else [other]
        if one not in best or not rest or rest[0] not in best:
            return None
        second = max(rest, key=lambda key: around[best[key]])
        reach = {
            walk[at]: [walk[near] for near in range(*ends)]
            for walk, looks in self._around
            for at, ends in enumerate(looks)
            if walk[at] in (best[one], best[second])
        }
        query, heard_on = Asked(look), listened(look)
        weights = self.weigh if isinstance(self.weigh, Rarity) else None

        def mean_without(key: str, near: Sequence[Fingerprint]) -> float:
            rest = query.without(key)
            fewer = [
                replace(each, networks=tuple(n for n in each.networks if n.key != key))
                for each in near
            ]
            scores = [similarity(rest, each, self.by_signal, weights, heard_on) for each in fewer]
            return sum(scores) / len(scores)

        sides, nears = [], []
        for key in (one, second):
            near = [self.fingerprints[at] for at in reach[best[key]]]
            score = around[best[key]]
            # Weighed as a look is (`_look`), and in the middle of it where none is alike.
            scores = [
                similarity(query, each, self.by_signal, weights, heard_on) or 1e-9 for each in near
            ]
            place, _ = _gather(
                [(alike, each.place) for alike, each in zip(scores, near, strict=True)]
            )
            sides.append(Side(place, score))
            nears.append(near)
        there = set(query).union(
            *(
                each.keys if heard_on is None else each.keys_on(heard_on)
                for near in nears
                for each in near
            )
        )
        whole = sides[0].score - sides[1].score
        says = [
            Says(
                key,
                key in query,
                query.get(key),
                whole - (mean_without(key, nears[0]) - mean_without(key, nears[1])),
            )
            for key in there
        ]
        says.sort(key=lambda each: (-abs(each.leans), each.key))
        return Apart(sides[0], sides[1], tuple(says))


def scans_from_log(
    log_path: str | Path, outing: str | None = None, count: int = LOOK_BACK + 1
) -> list[InView]:
    """The networks of the last cycles of one walk, oldest first, to locate without a radio.

    The last cycles and not the last records. With two interfaces the last
    record is whichever card was asked second, and half of what was in view.
    The last one is the scan to place, and the ones before it are what settles
    a tie, which a fresh scan on its own never has.

    And one walk, the last in the file unless another is named. A file can hold
    several, and the last walk in it may have nothing usable in it at all: a
    radio blocked for its whole length writes `scan_failed` and no scans. Read
    across the file, that answered with where you were last week, which is a
    worse answer than saying there is nothing here to go on.
    """
    # Timestamped, as every other reader of a log asks for. A scan without a
    # time cannot be put in order against the others, and one line missing one
    # used to take down the whole lookup rather than cost only itself.
    records = records_for_outing(read_log(log_path), outing)
    # Filled in, as the map's own scans were: a walk with `--sweep busy` swept
    # some channels each cycle, and each of these is set against fingerprints
    # of everything in view.
    scans = filled_in(
        merged_scans([record for record in records if record.is_scan and record.time is not None])
    )
    if not scans:
        raise NotebookError(f"{log_path}: no timestamped scans found")
    return [InView(list(scan.networks), scan.swept) for scan in scans[-count:]]


# --- Is the map any good? ----------------------------------------------------


@dataclass(frozen=True)
class HeldOutScan:
    """One fingerprint located from a map with its own outing, or its own walk, taken out."""

    truth: Place
    found: Location | None
    error_m: float | None
    error_fraction: float | None
    outing: str = ""
    across_mark: bool = False
    when: float | None = None  # seconds, for how fast the answers moved
    group: str = ""  # what was held out with it, so a step is only ever inside one run
    corrected_db: float | None = None  # what the run's calibration corrected its levels by

    @property
    def abstained(self) -> bool:
        return self.found is None

    @property
    def wrong_stretch(self) -> bool:
        """True when the answer named a different street: a stretch with no mark in common.

        The stretch next door is not that. A scan taken at a mark is on two
        stretches at once, and an answer a few metres past that mark is a
        small error measured through it, `across_mark`, not a different
        street.
        """
        return (
            self.found is not None
            and self.found.place.key != self.truth.key
            and not self.across_mark
        )

    @property
    def own_outing_only(self) -> bool:
        """True when nothing but this scan's own outing backed the answer.

        A map built from one walk will find that walk again and prove nothing.
        This is what says so.
        """
        if self.found is None:
            return False
        return {walk_of(name) for name in self.found.outings} <= {walk_of(self.outing)}


def _shared_mark(truth: Place, found: Place) -> tuple[float, float] | None:
    """Which end of each stretch is the mark the two share, as fractions, or None."""
    for truth_end, name in enumerate(truth.key):
        for found_end, other in enumerate(found.key):
            if name == other:
                return float(truth_end), float(found_end)
    return None


def _measure(one: Fingerprint, found: Location | None, group: str = "") -> HeldOutScan:
    measured = _measured(one, found)
    when = None if one.time is None else one.time.timestamp()
    return replace(measured, when=when, group=group)


def _measured(one: Fingerprint, found: Location | None) -> HeldOutScan:
    truth = one.place
    if found is None:
        return HeldOutScan(truth, None, None, None, one.outing)
    here, there = truth.coordinates, found.place.coordinates
    straight = (
        distance_metres(here[0], here[1], there[0], there[1])
        if here is not None and there is not None
        else None
    )
    if found.place.key == truth.key:
        gap = abs(found.place.fraction - truth.fraction)
        metres = truth.metres(gap) if straight is None else straight
        return HeldOutScan(truth, found, metres, gap, one.outing)
    shared = _shared_mark(truth, found.place)
    if shared is None:
        return HeldOutScan(truth, found, None, None, one.outing)
    # Through the mark: how far the scan was from it along its own stretch,
    # plus how far the answer is from it along the next one.
    to_mark = abs(truth.fraction - shared[0])
    past_mark = abs(found.place.fraction - shared[1])
    metres = straight
    if metres is None:
        here_m, there_m = truth.metres(to_mark), found.place.metres(past_mark)
        metres = None if here_m is None or there_m is None else here_m + there_m
    return HeldOutScan(truth, found, metres, to_mark + past_mark, one.outing, True)


@dataclass(frozen=True)
class MapSummary:
    """How much of a map there is, and how much of it came from different walks.

    Counted apart from the report that prints it, because a map of one outing
    has nothing to hold out and `format_map_check` answers that with a sentence
    saying so, never reaching the line with the numbers on it. Somebody looking
    at a new map wants those numbers most of all.
    """

    fingerprints: int
    walks: int
    stretches: int
    outings: tuple[str, ...]

    def describe(self) -> str:
        return (
            f"Map: {counted(self.fingerprints, 'fingerprint')}, {counted(self.walks, 'walk')} "
            f"over {counted(self.stretches, 'stretch', 'stretches')}, "
            f"{counted(len(self.outings), 'outing')}."
        )


def map_summary(fingerprints: Sequence[Fingerprint]) -> MapSummary:
    """What a map holds, counted. A walk is one outing down one stretch."""
    return MapSummary(
        len(fingerprints),
        len({one.walk for one in fingerprints}),
        len({one.place.key for one in fingerprints}),
        tuple(sorted({one.outing for one in fingerprints if one.outing})),
    )


def doubled_walks(fingerprints: Sequence[Fingerprint]) -> list[tuple[str, ...]]:
    """The names under which a map holds the same scans of one walk more than once.

    One tuple of names for each walk it happened to, with a name in it as often as the map has
    those scans under it. `add_to_map` no longer lets it happen, and a map can be older than
    that: an outing added again after the first crossing of its notebook moved went in a second
    time under a second name. Or it is two maps put together with `cat` where both had the walk,
    under one name as a rule, and then the source of each scan tells the two apart. Two scans of
    one second are not one scan twice (`one_scan`). Whether two are that heard the same, in one
    placing and with no cycles, nothing says.
    """
    held: dict[str, dict[datetime, list[Fingerprint]]] = {}
    for one in (each.as_written for each in fingerprints):
        if one.outing and one.time is not None:
            held.setdefault(walk_of(one.outing), {}).setdefault(one.time, []).append(one)
    found = []
    for moments in held.values():
        most: Counter[tuple[str, str]] = Counter()
        for then in moments.values():
            scans: list[tuple[Fingerprint, Counter[tuple[str, str]]]] = []
            for one in then if len(then) > 1 else ():
                way = one.outing, one.source
                for first, ways in scans:
                    if one_scan(one, first):
                        ways[way] = 1 if one.cycle is None else ways[way] + 1
                        break
                else:
                    scans.append((one, Counter([way])))
            for _, ways in scans:
                if ways.total() > 1:
                    most |= ways
        if most:
            found.append(tuple(sorted(outing for outing, _ in most.elements())))
    return found


def _by_outing(fingerprints: Sequence[Fingerprint]) -> bool:
    """Whether the map holds enough outings to hold one out whole."""
    return len({walk_of(one.outing) for one in fingerprints}) > 1


def _recordings_in(held: Iterable[Fingerprint]) -> list[list[Fingerprint]]:
    """Some fingerprints of a map by which log they came out of, each in the order they are in.

    Two that were made at once are two runs, each with a card of its own: gone through as one,
    each answer was kept to a walking pace from where the other card had been a second before,
    and one offset was learned for both.
    """
    found: dict[str, list[Fingerprint]] = {}
    for one in held:
        found.setdefault(walk_of(one.as_written.outing), []).append(one)
    return list(found.values())


class Rest(list[Fingerprint]):
    """The rest of a map with one outing or one walk held out, and what it has been asked.

    What `_candidates` answered it, by the question (`Lookups`), what its
    networks weigh, which of its walks heard each network (`near`), and what it
    heard along each stretch (`Levels`), worked out once for every way of
    matching held against it.
    """

    def __init__(self, fingerprints: Iterable[Fingerprint]) -> None:
        super().__init__(fingerprints)
        self.corners = corners_of(fingerprints)  # the ones it goes by, where it was made one
        # Those of the map that it is the rest of, and how that has each of these.
        self._whole: tuple[Corners, Sequence[Fingerprint]] | None = None
        self.answers: dict[tuple[object, ...], tuple[Rarity | None, list[Candidate]]] = {}
        self._levels: dict[bool, Levels] = {}

    @classmethod
    def of(cls, known: Sequence[Fingerprint], left: Sequence[Fingerprint]) -> Self:
        """What is left of a map when the others of its fingerprints go out of it, which is the map
        that there would be had those never been in it.

        What a map that was read has of each is worked out of all of them (`enodia.same`): what its
        corners are called, where a long block is cut, and where a walk was whose notebook has no
        coordinates. With no more done than to take a walk out, the rest still had all that it
        says. Of two walks down one block, the one with no coordinates, every answer to the other
        was where that very one says that the block is. With that moved by a hundred metres in its
        notebook the answers moved as much, and the error they were given was what it had been.

        A list that nobody made one has nothing of that in it, and is left as it is.
        """
        if len(left) == len(known):
            return cls(known)
        corners = corners_of(known)
        if corners is None and all(one.written is None for one in left):
            return cls(left)
        rest = cls(as_one(left, None if corners is None else corners.sources))
        rest._whole = None if corners is None else (corners, left)
        return rest

    @cached_property
    def _otherwise(self) -> dict[tuple[str, str], list[Fingerprint]]:
        """What it has on each of the blocks that the map that it is the rest of has otherwise."""
        on_it: dict[tuple[str, str], list[Fingerprint]] = {}
        for one in self:
            on_it.setdefault(one.place.key, []).append(one)
        pairs = () if self._whole is None else zip(self, self._whole[1], strict=True)
        other = {
            one.place.key
            for one, was in pairs
            if (one.place.stretch, one.place.fraction) != (was.place.stretch, was.place.fraction)
        }
        return {block: on_it[block] for block in other}

    @cached_property
    def _outings(self) -> dict[str, str]:
        """What the map that it is the rest of calls each of its outings."""
        pairs = () if self._whole is None else zip(self, self._whole[1], strict=True)
        return {one.outing: was.outing for one, was in pairs}

    def told(self, found: Location | None) -> Location | None:
        """One of its answers in the words of the map that it is the rest of, for it to be set
        against where that has whoever asked.

        The two can have one corner under two names, and one block in three pieces where the corners
        in between are of the walk that is out. An answer on the right block was on another street
        then. Where it is on the ground is what it was, and so is what it rests on.
        """
        if found is None or self._whole is None:
            return found
        whole, _ = self._whole

        def said(place: Place, outings: Collection[str] = ()) -> tuple[Place, float]:
            """A place in those words, and how many times the block of it there goes into this."""
            beside = self._otherwise.get(place.key)
            if beside is None or self.corners is None:
                return place, 1.0
            # By the notebook of a walk that the answer rests on, since one corner of this, by its
            # name, can be two of the other.
            one = next((one for one in beside if one.outing in outings), beside[0])
            noted = self.corners.put_back(place, one)
            return whole.placed(noted).place, self.corners.share_of(one) / whole.share_of(noted)

        place, times = said(found.place, found.outings)
        other, alone = found.alternative, found.alone
        return replace(
            found,
            place=place,
            spread=found.spread * abs(times),
            alternative=None if other is None else said(other)[0],
            alone=None if alone is None else said(alone)[0],
            outings=tuple(sorted({self._outings.get(name, name) for name in found.outings})),
            rival=None,  # which is for the levels, and they have had their say
        )

    @cached_property
    def weights(self) -> Rarity:
        return key_weights(self)

    @cached_property
    def walks(self) -> list[list[Fingerprint]]:
        """Its fingerprints walk by walk (`_walks`)."""
        return _walks(self)

    @cached_property
    def _hearing(self) -> dict[str, list[int]]:
        """Which of its walks heard each network: where they come in `walks`, in order."""
        hearing: dict[str, list[int]] = {}
        for at, walk in enumerate(self.walks):
            for key in set().union(*(one.keys for one in walk)):
                hearing.setdefault(key, []).append(at)
        return hearing

    def near(self, keys: Iterable[str]) -> list[list[Fingerprint]]:
        """Its walks that heard one of these networks, in the order they come in `walks`.

        The only walks worth setting a scan of them against. Every other one
        shares no network with the scan, so each of its fingerprints scores
        nought and `_look` turns it away, and finding that out was nearly half of
        what a lookup cost: on the second Dolores outing a scan shares a network
        with 221 of the 2441 fingerprints of the rest, on 10 of its 37 walks, and
        asking only those, `--check-map` takes 38 s where it took 62, for 4 MB
        more at the peak.
        """
        hearing = self._hearing
        found: set[int] = set()
        for key in keys:
            found.update(hearing.get(key, ()))
        return [self.walks[at] for at in sorted(found)]

    def levels(self, by_rarity: bool) -> Levels:
        """What it heard along each stretch, weighed as the matching weighs it (`Levels`).

        One for every way of checking, where each had its own and fitted every
        stretch again: on the second Dolores outing, the levels took 39 s of the
        102 that `--check-map --along levels` took, and kept here they took 12 s of
        75, for 19 MB more at the peak.
        """
        if by_rarity not in self._levels:
            self._levels[by_rarity] = Levels.of(self, self.weights if by_rarity else False)
        return self._levels[by_rarity]


def _held_with(one: Fingerprint, by_outing: bool) -> str:
    """What a fingerprint is held out with: its outing, whole, or its one pass down a stretch."""
    return walk_of(one.outing) if by_outing else one.walk


class Lookups:
    """What `check_map` has asked one map, kept for the checks after it to ask again.

    `--check-map` measures six ways of matching, each holding out the same
    scans from the same map. Five of them ask every scan held out which
    stretches it could be on by networks alone, the tie and the path ask it
    again for the scans before, and two ask it by signal as well: on a map of
    2507 fingerprints, one a second, that was eleven lookups a scan and fifty
    minutes, for two questions. Kept here, each is answered once, and answered
    as it was the first time, since the question names everything the answer
    depends on.
    """

    def __init__(self, fingerprints: Sequence[Fingerprint]) -> None:
        self.fingerprints = fingerprints
        self.known = one_again(fingerprints)  # in whose words the answers are told
        self._rest: dict[str, Rest] = {}

    def rest(self, key: str, by_outing: bool) -> Rest:
        """The map as it would be had the outing, or the walk, `key` never been in it, nor any
        pass of somebody else that was made together with one of its own (`enodia.same`)."""
        if key not in self._rest:
            held = {one.walk for one in self.known if _held_with(one, by_outing) == key} - {""}
            left = [
                one
                for one in self.known
                if _held_with(one, by_outing) != key and one.walk not in held
            ]
            self._rest[key] = Rest.of(self.known, left)
        return self._rest[key]


def without_walk(
    fingerprints: Sequence[Fingerprint], records: Iterable[LogRecord]
) -> tuple[Sequence[Fingerprint], tuple[str, ...]]:
    """The map as if a walk had never been added to it, and the names it had that walk under.

    For locating a walk that may be in the map, where each of its scans would find
    itself and be a few metres off. It is the same walk by the token it wrote
    (`outing_token`), whatever the notebook had it called and however many times it went
    in. A log from before there was one is known by when its scans were taken.

    The same goes for one that another laptop recorded beside it, whether or not its own is in
    the map: a scan of it finds what that one heard the very same second. And where somebody
    was met on the way, for what the two went down together, which goes out with no name since
    the rest of that outing stays.
    """
    records = list(records)
    tokens = {one.outing for one in records if one.outing}
    times = set() if tokens else {one.time for one in records if one.time is not None}

    def its_own(one: Fingerprint) -> bool:
        return outing_token(one.as_written.outing) in tokens or one.time in times

    own = [one for one in fingerprints if its_own(one)]
    # In a map from before outings had names a pass is no more than its number, and that is of
    # any of them: only its own scans go out of one.
    named = [one for one in own if one.outing]
    outings, walks = {one.outing for one in named}, {one.walk for one in named}
    beside = [one for one in fingerprints if not its_own(one)]
    scans = filled_in(
        merged_scans([one for one in records if one.is_scan and one.time is not None])
    )
    those, passes = made_beside(
        beside,
        (
            Fingerprint(Place("", "", 0.0), tuple(one.networks), time=one.time, swept=one.swept)
            for one in scans
        ),
    )
    outings, walks = (outings | those) - {""}, (walks | passes) - {""}
    left = [one for one in beside if one.outing not in outings and one.walk not in walks]
    rest = Rest.of(fingerprints, left)
    called = {one.as_written.outing for one in own}
    called |= {one.as_written.outing for one in beside if one.outing in outings}
    return rest, tuple(sorted(called))


def as_of(
    fingerprints: Iterable[Fingerprint], when: datetime
) -> tuple[Sequence[Fingerprint], tuple[str, ...]]:
    """The map as it was at some time, as far as it says: without the outings that were still
    being walked by then or have been since, and the names of those.

    A map says when each of its scans was taken and not when an outing went into it, so one
    that was walked before then and put in it later is taken for one that it had.
    """

    def later(one: Fingerprint) -> bool:
        return one.time is not None and one.time >= when

    known = fingerprints if isinstance(fingerprints, list) else list(fingerprints)
    since = {one.outing for one in known if one.outing and later(one)}
    # One that names no outing goes by itself, as it does wherever a map is taken apart.
    left = [one for one in known if one.outing not in since and not later(one)]
    return Rest.of(known, left), tuple(sorted(since))


def check_map(
    fingerprints: Sequence[Fingerprint],
    by_signal: bool = False,
    sequence: str | None = None,
    by_rarity: bool = True,
    keep_pace: bool = False,
    calibrate: bool = False,
    card_offset: float = 0.0,
    along: str = "levels",
    lookups: Lookups | None = None,
) -> list[HeldOutScan]:
    """Hold out one outing at a time, or one walk when there is only one, and locate its scans.

    The unit held out is a whole outing when the map holds more than one, and
    the question is then the one anybody asks of a map: does it know this
    street from another day. Holding out a walk, one outing down one stretch,
    left the same outing's next stretch in, and its first scan was taken five
    seconds after the held-out walk's last one, a few metres on: the copy of
    the question that holding out a walk rather than a single scan was meant to
    keep out, arriving at the end of every stretch instead.

    An outing is a walk, by whatever names a map has it (`enodia.same`). With the
    third outing of Dolores by two notebooks, one of them from the fifth corner
    on, each of its two parts was located by the other: 1085 of its 1783 scans
    on their block and 11.1 m off at the median, where they are 986 and 12.5 m
    by the other outing in that map. Of one that two laptops recorded, each is a run of its
    own, and both are held out together with whatever somebody else went down beside them.

    A map of a single outing still holds out a walk, since that is all there
    is: an outing that doubled back is tested on the pass it did not train on,
    over the same street, and the report says that such an answer is the map
    recognising a walk rather than a place. Holding out one scan at a time
    would be worthless either way, since consecutive scans are five seconds and
    a few metres apart and see almost exactly the same networks.

    `sequence`, `"tie"` or `"path"`, places each held-out scan with the scans
    before it in the same group, the way `--locate LOG --sequence` does, so
    that what the walk adds to a scan alone is measured rather than assumed.
    The run is the group in file order, which is the outing's order over the
    scans it placed: two in a row can be several cycles apart where scans fell
    outside the notebook, and the path prices that as one step.

    `keep_pace` runs the group the way `--locate --watch` runs a walk: ties
    settled by the scans before, and each answer kept to a walking pace by
    `Pace`, on the clock of the scans themselves.

    `card_offset` hears every held-out scan as a card reading that many dB
    higher would, in every way of matching, which is what another card costs
    each of them. A finite number, or this raises ValueError. `calibrate` then
    learns the offset back on the run, the way `--locate --watch --match
    signal` does: one `Calibration` for each recording, which is one run, whether what
    is held out is the outing that it is of or one pass of it after another.

    `along="levels"`, the default here as on the command line, places each
    answer along its stretch by `Levels`, fitted from the rest of the map with
    each network weighed as the matching weighs it, and settles by them a tie
    that nothing else settled. `along="matches"` is the legacy way, the middle
    of what matched.

    `lookups` is what checks of this same map have asked it already, for this
    check to ask again (`Lookups`), and ValueError when they were of another.
    Without it the check asks everything afresh, and answers the same.
    """
    if along not in ("matches", "levels"):
        raise ValueError(f"along is 'matches' or 'levels', not {along!r}")
    if lookups is None:
        lookups = Lookups(fingerprints)
    elif lookups.fingerprints is not fingerprints:
        raise ValueError("lookups are what another map was asked")
    if number(card_offset) is None:
        # Refused here, where it is one line. A NaN or an infinity got as far as
        # `shifted` rounding the first level to a whole decibel, and came back
        # from there as a ValueError or an OverflowError about a conversion.
        raise ValueError(f"card_offset is a finite number of decibels, not {card_offset!r}")
    by_outing = _by_outing(lookups.known)
    groups: dict[str, list[Fingerprint]] = {}
    for one in lookups.known:
        groups.setdefault(_held_with(one, by_outing), []).append(one)
    if len(groups) < 2:
        return []
    results = []
    learned: dict[str, Calibration] = {}
    for key, held in groups.items():
        rest = lookups.rest(key, by_outing)
        # What the rest of the map's networks weigh, once for the whole group
        # held out and not once for every scan of it.
        weigh = rest.weights if by_rarity else False
        levels = rest.levels(by_rarity) if along == "levels" else None
        for run in _recordings_in(held):
            card = walk_of(run[0].as_written.outing)
            pace = Pace.of(rest) if keep_pace else None
            calibration = learned.setdefault(card, Calibration()) if calibrate else None
            heard: list[InView] = []
            for index, one in enumerate(run):
                read = shifted(one.networks, card_offset) if card_offset else list(one.networks)
                # With what it listened on, as whoever scans there is looked up.
                scan = InView(read, one.swept)
                corrected = None
                if calibration is not None:
                    calibration.learn(rest, scan, weigh)
                    corrected = calibration.offset
                    scan = calibration.correct(scan)
                heard.append(scan)
                if sequence is None and pace is None:
                    found = locate_scan(rest, scan, by_signal, by_rarity=weigh)
                else:
                    last = heard[max(0, index - LOOK_BACK) : index + 1]
                    how = sequence or "tie"
                    found = locate_sequence(rest, last, how, by_signal, by_rarity=weigh)
                if levels is not None:
                    found = levels.place(found, scan)
                if pace is not None:
                    # A scan without a time is taken to be one cycle after the last.
                    found = pace.keep(found, one.time.timestamp() if one.time else index * 5.0)
                measured = _measure(one, rest.told(found), f"{key} {card}")
                results.append(replace(measured, corrected_db=corrected))
    return results


# How far past a walking pace two answers in a row may move before the report
# counts it as a jump: a few metres, for what the clock's second rounds away.
JUMP_SLACK_M = 5.0


# How near a corner a scan has to be for its answer to count in `pulled_in`: the
# fifth of the block at each end.
NEAR_A_CORNER = 0.2


def pulled_in(results: Sequence[HeldOutScan]) -> float | None:
    """How far answers to scans near a corner landed towards the middle of the block, on average.

    Positive towards the middle, negative past the corner, and the answers that
    went past it into the block next door counted, measured through that corner.
    Counting only the answers on the right stretch is what first made this look
    like a pull of thirty metres towards the middle: near a corner, the answers
    that landed past it are exactly the ones that would have said otherwise, and
    leaving them out left only the ones inside.
    """
    moved = []
    for one in results:
        truth = one.truth
        if one.found is None or truth.length_m is None:
            continue
        if truth.fraction < NEAR_A_CORNER:
            end = 0.0
        elif truth.fraction > 1.0 - NEAR_A_CORNER:
            end = 1.0
        else:
            continue
        found = one.found.place
        if found.key == truth.key:
            inwards = found.fraction - truth.fraction
            moved.append((inwards if end == 0.0 else -inwards) * truth.length_m)
        elif one.across_mark and one.error_m is not None:
            shared = _shared_mark(truth, found)
            if shared is not None and shared[0] == end:
                moved.append(-one.error_m)
    return mean(moved) if moved else None


def jumps(results: Sequence[HeldOutScan]) -> tuple[int, int]:
    """How many steps between two answers in a row moved faster than anybody walks, of how many.

    A step is two answers in a row of one held-out run, both on the stretch the
    scans were taken on and on the same one, with a time on each: the move
    along that stretch against `MAX_WALKING_SPEED_MS` for the seconds between.
    """
    faster = steps = 0
    for before, after in pairwise(results):
        if (
            before.group != after.group
            or before.when is None
            or after.when is None
            or before.found is None
            or after.found is None
            or before.found.place.key != after.found.place.key
            or after.found.place.key != after.truth.key
            or before.truth.key != before.found.place.key
        ):
            continue
        there, here = after.found.place, before.found.place
        moved = there.metres(abs(there.fraction - here.fraction))
        if moved is None:
            continue
        steps += 1
        faster += moved > MAX_WALKING_SPEED_MS * (after.when - before.when) + JUMP_SLACK_M
    return faster, steps


def _middle(values: Sequence[float]) -> tuple[float, float]:
    """Mean and median of what was measured."""
    ordered = sorted(values)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return sum(ordered) / len(ordered), median


def _within_band(results: Sequence[HeldOutScan]) -> str:
    """How many answers the band held, of the ones it can be judged on.

    One on the wrong stretch is outside it: it is an answer, and leaving it
    out would flatter the band exactly where the answer was worst. An
    abstention claimed no band, and an answer with nothing measured in metres
    cannot be judged.
    """
    held = judged = 0
    for one in results:
        if one.found is None:
            continue
        if one.wrong_stretch:
            judged += 1
        elif one.error_m is not None:
            judged += 1
            held += one.error_m <= ON_FOOT.band_m(one.found.score)
    return f"{held} of {judged}" if judged else "-"


def _column(results: Sequence[HeldOutScan], banded: bool = True) -> tuple[list[str], int, int]:
    """One way of matching as a column of numbers, and what the distances cover.

    The fractions and the distances are separate rows rather than one falling
    back to the other. A map that mixes notebooks with coordinates and notebooks
    without has a length for some of its stretches and not for others, and
    averaging only the ones it can measure into a single "mean error" silently
    reports a subset, dropping exactly the answers it could not measure, which
    are not the small ones.
    """
    fractions = [r.error_fraction for r in results if r.error_fraction is not None]
    metres = [r.error_m for r in results if r.error_m is not None]
    rows = [
        str(len(results)),
        str(sum(1 for r in results if r.error_fraction is not None and not r.across_mark)),
        str(sum(1 for r in results if r.across_mark)),
        str(sum(1 for r in results if r.wrong_stretch)),
        str(sum(1 for r in results if r.abstained)),
    ]
    rows += ["-", "-"] if not fractions else [f"{one:.0%}" for one in _middle(fractions)]
    rows += ["-", "-"] if not metres else [f"{one:.0f} m" for one in _middle(metres)]
    rows.append(_within_band(results) if banded else "-")
    pull = pulled_in(results)
    rows.append("-" if pull is None else f"{pull:+.0f} m")
    faster, steps = jumps(results)
    rows.append(f"{faster} of {steps}" if steps else "-")
    return rows, len(fractions), len(metres)


def _learned(calibrated: Sequence[HeldOutScan]) -> str:
    """What the run's calibration did, to end the sentence that explains the column."""
    applied = [one.corrected_db for one in calibrated if one.corrected_db is not None]
    if not applied:
        return ": here it never had pairs enough to correct anything."
    corrected = f"{len(applied)} of {len(calibrated)} scans, by {median(applied):+.1f} dB"
    return f": here it corrected {corrected}."


def _written_both_ways(fingerprints: Iterable[Fingerprint]) -> list[tuple[str, ...]]:
    """The corners of a map that it has twice for being written both ways round
    (`confusable_crossings`).

    Only where it does not know where one of the two is. Where it knows and has them for two
    they are two, as those of two towns with the same streets are, and there is nothing to put
    right (`enodia.same`).
    """
    names, somewhere = set(), set()
    for one in fingerprints:
        ends = set(map(plain_name, one.place.stretch))
        names |= ends
        if on_the_ground(one.place) is not None:
            somewhere |= ends
    return [pair for pair in confusable_crossings(names) if not somewhere.issuperset(pair)]


def format_map_check(
    fingerprints: Sequence[Fingerprint],
    by_networks: Sequence[HeldOutScan],
    by_signal: Sequence[HeldOutScan],
    settling_ties: Sequence[HeldOutScan],
    choosing_path: Sequence[HeldOutScan],
    keeping_pace: Sequence[HeldOutScan],
    calibrated: Sequence[HeldOutScan],
    card_offset: float = 0.0,
    along: str = "levels",
    by_rarity: bool = True,
) -> str:
    """Human-readable verdict on how well the map locates a walk it has not seen.

    `card_offset`, `along` and `by_rarity` are what the checks were given, for
    the report to say. The band is judged in the columns matching by networks,
    and only when they are weighed by rarity, the one way it was measured.
    """
    if not by_networks:
        return (
            "Nothing to check: a map needs two walks before one of them can be held out.\n"
            "Add another outing, or walk a block and turn round at the corner, which "
            "covers one stretch twice and is the honest test."
        )
    labels = [
        "scans held out",
        "placed on the right stretch",
        "placed across a mark",
        "landed on the wrong stretch",
        "not on the map",
        "mean error, of a stretch",
        "median error, of a stretch",
        "mean error in metres",
        "median error in metres",
        "within the band",
        "pulled in, near a corner",
        "moved faster than a walk",
    ]
    left, placed, measured = _column(by_networks, by_rarity)
    right, _, _ = _column(by_signal, banded=False)
    corrected, _, _ = _column(calibrated, banded=False)
    ties, _, _ = _column(settling_ties, by_rarity)
    path, _, _ = _column(choosing_path, by_rarity)
    pace, _, _ = _column(keeping_pace, by_rarity)
    counted = map_summary(fingerprints)
    heard = ""
    if card_offset:
        way = "higher" if card_offset > 0 else "lower"
        heard = f", heard as a card reading {abs(card_offset):g} dB {way} would hear them,"
    held = (
        f"Each outing held out in turn, and its scans{heard} located from the other outings:"
        if _by_outing(fingerprints)
        else f"Each walk held out in turn, and its scans{heard} located from the rest of the map:"
    )
    if along == "levels":
        held = held.removesuffix(":") + (
            ", each answer placed along its stretch by the levels, which also choose the"
            " stretch of a tie that nothing else settled:"
        )
    lines = [
        counted.describe(),
        "",
        textwrap.fill(held, 90),
        "",
        (
            f"  {'':<28}{'by networks':>13}{'and by signal':>15}{'signal, calibrated':>20}"
            f"{'settling ties':>15}{'choosing the path':>18}{'at a walking pace':>19}"
        ),
    ]
    lines += [
        f"  {label:<28}{one:>13}{other:>15}{fixed:>20}{tie:>15}{run:>18}{kept:>19}"
        for label, one, other, fixed, tie, run, kept in zip(
            labels, left, right, corrected, ties, path, pace, strict=True
        )
    ]
    lines.append("")
    explained = (
        "A scan that landed on the wrong stretch is not a small error, it is a different "
        "street, so it is counted apart rather than averaged into the distances. One placed "
        "across a mark is on the stretch next door, a few metres past the mark the two share, "
        "and its error is measured through that mark. Signal, calibrated compares levels "
        "after correcting the card by what it learns on the run, as --locate --watch --match "
        f"signal does{_learned(calibrated)} Settling ties places each scan with the scans "
        "before it breaking a tie between two stretches. Choosing the path takes the "
        "likeliest path through them, which can overrule the scan itself. At a walking pace "
        "settles ties and keeps each answer's place along the stretch to a walk's speed, as "
        "--locate --watch does. Pulled in, near a corner is how far the answers to scans taken "
        "within a fifth of a block of a corner landed towards the middle of the block, on "
        "average, and negative past the corner, into the block next door. Moved faster than a "
        "walk counts the steps between two answers in a row on the right stretch that nobody "
        "walks in the seconds between them. Within the band counts the answers no further from "
        "where the scan was taken, in a straight line, than the band the live map draws around "
        f"them on foot: {ON_FOOT.band_base_m:g} m, and {BAND_SLOPE_M:g} m more for all the "
        "similarity short of a perfect match. It promises two in three on a block the map has. "
        "One walked only once is not in the rest of the map, and its scans land on the block "
        "next door, further off than that. An answer on the wrong stretch counts as outside it, "
        "and one with nothing measured in metres is left out. The band was measured matching by "
        "networks weighed by rarity, and is not given for the signal or for networks weighed "
        "alike."
    )
    lines.append(textwrap.fill(explained, 90, initial_indent="  ", subsequent_indent="  "))
    confusable = format_confusable(_written_both_ways(fingerprints))
    if confusable:
        lines.append("")
        lines.append("\n".join("  " + line for line in confusable.splitlines()))
    if 0 < measured < placed:
        lines.append("")
        lines.append(
            f"  The distances cover the {measured} of {placed} answers whose stretch has a "
            "known length.\n  The rest are in the fractions above: their crossings carry no "
            "coordinates, so how long\n  those blocks are is written down nowhere."
        )
    answered = [held for held in by_networks if not held.abstained]
    alone = sum(1 for held in answered if held.own_outing_only)
    if alone:
        lines.append("")
        lines.append(
            f"  {alone} of {len(answered)} answers were backed only by the outing the scan "
            "came from,\n  which flatters this result: that is the map recognising a walk, "
            "not a place.\n  Walk these streets again on another day and run this again."
        )
    for names in doubled_walks(fingerprints):
        lines.append("")
        lines.append(
            "  One walk is in this map more than once, the same scans each time:\n"
            + "".join(f"    {shown(name)}\n" for name in names)
            + "  Its notebook changed after it was added, when that still gave it a new name, or "
            "two maps\n  that had it were put together with cat. Every fingerprint of it counts "
            "more than once,\n  and one copy was located from another where their names are not "
            "the same, which flatters\n  this result. --map-add LOG NOTEBOOK --replace, with the "
            "notebook that is right, leaves\n  that one alone. Without the notebook, --map-merge "
            "with this map itself has each scan\n  once."
        )
    return "\n".join(lines)
