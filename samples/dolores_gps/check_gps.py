"""The third Dolores outing against its GPS: how far off its map is, and what it is placed by.

    uv run python samples/dolores_gps/check_gps.py > samples/dolores_gps/dolores-gps-check.txt

Three measurements, with Enodia's own map and matching. How far from the GPS the map of this
outing puts its scans. How far off its repeated passes are placed, each located from the rest
of that map. And how far from the GPS its scans are placed by the maps of the two older
outings, which were made without one. The last two by networks, each scan alone, at the
middle of what matched and by the levels.
"""

import random
import sys
from bisect import bisect_right
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from statistics import mean, median

from enodia.fingerprint import Levels, check_map, key_weights, locate_scan, read_map, scans_from_log
from enodia.geotag import read_gps
from enodia.netlog import read_log
from enodia.reconcile import folded
from enodia.streets import distance_metres, nearest_point

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parent
OUTING = HERE / "dolores-gps-outing.jsonl"
OLDER = (
    SAMPLES / "dolores" / "dolores-map.jsonl",
    SAMPLES / "dolores_busy" / "dolores-busy-map.jsonl",
)
# The export writes a scan's time to the second it began in, so on average it was
# taken half a second later.
HALF = timedelta(seconds=0.5)
ON_THE_MAP_M = 15.0  # how near a block the older maps know a scan has to be to count
RESAMPLED = 2000
WAYS = ("matches", "levels")


class Track:
    """Where the GPS was at any moment, on the straight line between two positions."""

    def __init__(self, path):
        self.fixes = read_gps(path)
        self.times = [one.time for one in self.fixes]

    def at(self, when):
        index = min(max(bisect_right(self.times, when), 1), len(self.fixes) - 1)
        here, there = self.fixes[index - 1], self.fixes[index]
        share = (when - here.time) / (there.time - here.time)
        return (
            here.lat + (there.lat - here.lat) * share,
            here.lon + (there.lon - here.lon) * share,
        )


def spread(errors):
    errors = sorted(errors)
    ninth = errors[int(0.9 * len(errors))]
    return f"mean {mean(errors):.1f} m, median {median(errors):.1f} m, nine in ten {ninth:.0f} m"


def of_the_map(known, track, out):
    off = [
        distance_metres(*track.at(one.time + HALF), one.place.lat, one.place.lon) for one in known
    ]
    print("The map against the GPS", file=out)
    print(f"  {len(off)} scans: {spread(off)}", file=out)


def of_the_passes(known, out):
    walks = defaultdict(set)
    for one in known:
        walks[one.place.key].add(one.walk)
    again = {key for key, passes in walks.items() if len(passes) > 1}
    print(f"\nEach pass located from the rest, on {len(again)} of {len(walks)} blocks", file=out)
    for way in WAYS:
        held = [one for one in check_map(known, along=way) if one.truth.key in again]
        right = sum(1 for one in held if one.found and one.found.place.key == one.truth.key)
        print(
            f"  {way}: {spread([one.error_m for one in held if one.error_m is not None])}", file=out
        )
        print(
            f"    of {len(held)} scans, {right} on the right block, "
            f"{sum(one.wrong_stretch for one in held)} on another street and not in the errors, "
            f"{sum(one.abstained for one in held)} not on the map",
            file=out,
        )


def blocks_of(known):
    """The two corners of every block, by the names the notebooks give them."""
    lines = {}
    for line in (SAMPLES / "dolores" / "dolores-notebook.txt", HERE / "dolores-gps-notebook.txt"):
        for row in line.read_text(encoding="utf-8").splitlines():
            if "@" in row:
                name, where = row.split("@")
                lat, lon = where.split(",")
                lines[name.split(" ", 1)[1].strip()] = (float(lat), float(lon))
    ends = {folded(name): where for name, where in lines.items()}
    return {one.place.key: tuple(ends[name] for name in one.place.key) for one in known}


def located_from(known, track):
    """This outing's scans located from another map: a row for each one within reach of a
    block it knows, and how many of those it missed, how many were beyond, and how many of
    the ones beyond it gave a place."""
    blocks, weigh = blocks_of(known), key_weights(known)
    levels = Levels.of(known, weigh)
    whens = [one.time for one in read_log(OUTING) if one.is_scan]
    scans = scans_from_log(OUTING, count=len(whens))
    rows, missed, beyond, placed_beyond = [], 0, 0, 0
    for when, scan in zip(whens, scans, strict=True):
        here = track.at(when + HALF)
        off, block = min((nearest_point(ends, here)[2], key) for key, ends in blocks.items())
        found = locate_scan(known, scan, by_rarity=weigh)
        if off > ON_THE_MAP_M:
            beyond += 1
            placed_beyond += found is not None
        elif found is None:
            missed += 1
        else:
            answers = (found.place, levels.place(found, scan).place)
            errors = [distance_metres(*here, one.lat, one.lon) for one in answers]
            rows.append((when, errors, [one.key == block for one in answers]))
    return rows, missed, beyond, placed_beyond


def by_the_minute(gains):
    """The mean of what each moment gained, and what 95 of 100 resamplings make of it. By
    whole minutes, since scans a second apart are not separate evidence."""
    minutes = defaultdict(list)
    for when, gain in gains:
        minutes[when.replace(second=0)].append(gain)
    rng, whole = random.Random(1), list(minutes.values())
    means = sorted(
        mean(gain for one in rng.choices(whole, k=len(whole)) for gain in one)
        for _ in range(RESAMPLED)
    )
    return mean(gain for _, gain in gains), means[RESAMPLED // 40], means[-RESAMPLED // 40]


def of_the_older_maps(track, out):
    known = [one for path in OLDER for one in read_map(path)]
    rows, missed, beyond, placed_beyond = located_from(known, track)
    print("\nThis outing located from the September and December maps", file=out)
    print(f"  {len(rows) + missed} scans within {ON_THE_MAP_M:g} m of a block they know", file=out)
    for index, way in enumerate(WAYS):
        print(f"  {way}: {spread([errors[index] for _, errors, _ in rows])}", file=out)
        right = sum(on[index] for _, _, on in rows)
        print(f"    {right} on the block nearest the GPS, {missed} not on the map", file=out)
    gain, low, high = by_the_minute([(when, one[0] - one[1]) for when, one, _ in rows])
    print(
        f"  the levels nearer by {gain:.1f} m on average, "
        f"{low:.1f} to {high:.1f} m in 95 of 100 resamplings by the minute",
        file=out,
    )
    print(f"  {beyond} scans further than that, {placed_beyond} of them given a place", file=out)


def report(out):
    known = read_map(HERE / "dolores-gps-map.jsonl")
    track = Track(HERE / "dolores-gps-track.jsonl")
    of_the_map(known, track, out)
    of_the_passes(known, out)
    of_the_older_maps(track, out)


if __name__ == "__main__":
    report(sys.stdout)
