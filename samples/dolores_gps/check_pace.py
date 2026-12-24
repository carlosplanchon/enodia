"""The two ways of --pace against the GPS of the third Dolores outing, and why the clock wins.

    uv run python samples/dolores_gps/check_pace.py > samples/dolores_gps/dolores-gps-pace.txt

Three measurements, with Enodia's own reconciliation and matching. How far from the GPS each
way puts the scans of this outing. How far from the GPS this outing is placed by the maps of
the two older ones, made each way, by the levels. And how much the networks in view turn over
between two scans, which is what `--pace movement` takes for ground covered: by how fast the
GPS says the walk was going, and by how far apart the two scans were taken.
"""

import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from itertools import pairwise
from pathlib import Path
from statistics import mean

from check_gps import (
    HALF,
    HERE,
    OLDER,
    OUTING,
    SAMPLES,
    Track,
    by_the_minute,
    located_from,
    spread,
)

from enodia.fingerprint import add_to_map, read_map

# What `--pace movement` adds up along a block, and not a copy of it.
from enodia.reconcile import _step, reconcile
from enodia.streets import distance_metres, read_streets

STREETS = SAMPLES / "dolores" / "dolores-streets.jsonl"
TRACK = HERE / "dolores-gps-track.jsonl"
NOTEBOOK = HERE / "dolores-gps-notebook.txt"
# The outing each older map was made of, and its notebook.
OLD_OUTINGS = [
    [Path(str(path).replace("-map.jsonl", end)) for end in ("-outing.jsonl", "-notebook.txt")]
    for path in OLDER
]
OUTINGS = (
    ("September, every channel each 5 s", *OLD_OUTINGS[0]),
    ("December, a third of them each second", *OLD_OUTINGS[1]),
    ("this one, a third of them each second", OUTING, NOTEBOOK),
)
WAYS = (("movement", True), ("clock", False))
SPEED_OVER = timedelta(seconds=4)  # either side of a step, to say how fast the walk was going
SPEEDS = ((0.0, 2.0, "under 2 m/s"), (2.0, 3.0, "2 to 3 m/s"), (3.0, 99.0, "over 3 m/s"))
STEPS = (1, 2, 3, 4, 8)  # how many scans apart


def of_this_outing(streets, track, out):
    print("This outing's scans against the GPS, placed from its notebook", file=out)
    for way, by_movement in WAYS:
        placed = reconcile(OUTING, NOTEBOOK, by_movement, streets).placed
        off = [
            distance_metres(*track.at(one.scan.time + HALF), *one.position.coordinates)
            for one in placed
        ]
        print(f"  by {way}: {spread(off)}", file=out)


def from_maps_made(by_movement):
    """This outing located from the maps of the other two, made one way."""
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "map.jsonl"
        for log, notebook in OLD_OUTINGS:
            add_to_map(target, log, notebook, by_movement, read_streets(STREETS))
        rows, missed, _, _ = located_from(read_map(target), Track(TRACK))
    return rows, missed


def of_the_maps(out):
    print("\nThis outing located from the September and December maps, by the levels", file=out)
    errors = {}
    # A process for each way, since locating the outing once takes most of a minute.
    with ProcessPoolExecutor(len(WAYS)) as pool:
        made = pool.map(from_maps_made, [by_movement for _, by_movement in WAYS])
        for (way, _), (rows, missed) in zip(WAYS, made, strict=True):
            errors[way] = {when: levels for when, (_, levels), _ in rows}
            right = sum(on for _, _, (_, on) in rows)
            print(f"  made by {way}: {spread(errors[way].values())}", file=out)
            print(f"    {right} on the block nearest the GPS, {missed} not on the map", file=out)
    movement, clock = errors["movement"], errors["clock"]
    both = [(when, movement[when] - clock[when]) for when in movement if when in clock]
    gain, low, high = by_the_minute(both)
    print(
        f"  the clock's nearer by {gain:.1f} m on average, "
        f"{low:.1f} to {high:.1f} m in 95 of 100 resamplings by the minute",
        file=out,
    )


def of_the_turnover(streets, track, out):
    routes = [
        (name, reconcile(log, notebook, False, streets).placed) for name, log, notebook in OUTINGS
    ]
    print("\nHow much the networks turn over from one scan to the next, by speed", file=out)
    steps = []
    for here, there in pairwise(routes[-1][1]):
        step = _step(here.scan, there.scan)
        middle = here.scan.time + (there.scan.time - here.scan.time) / 2 + HALF
        ends = (track.at(middle - SPEED_OVER), track.at(middle + SPEED_OVER))
        speed = distance_metres(*ends[0], *ends[1]) / (2 * SPEED_OVER.total_seconds())
        if step is not None:
            steps.append((speed, step))
    for low, high, said in SPEEDS:
        those = [step for speed, step in steps if low <= speed < high]
        print(f"  {said}: {mean(those):.2f}, in {len(those)} steps", file=out)

    print("\nAnd between two scans of one block, by how far apart they were", file=out)
    for name, placed in routes:
        means = []
        for apart in STEPS:
            pairs = [
                (distance_metres(*a.position.coordinates, *b.position.coordinates), step)
                for a, b in zip(placed, placed[apart:], strict=False)
                if (a.position.start, a.position.end) == (b.position.start, b.position.end)
                and (step := _step(a.scan, b.scan)) is not None
            ]
            means.append((mean(one for one, _ in pairs), mean(one for _, one in pairs)))
        # A straight line through the first four, taken back to no distance at all.
        near = means[:4]
        x, y = mean(one for one, _ in near), mean(one for _, one in near)
        slope = sum((a - x) * (b - y) for a, b in near) / sum((a - x) ** 2 for a, _ in near)
        print(f"  {name}:", file=out)
        print("    " + ", ".join(f"{far:.0f} m {step:.2f}" for far, step in means), file=out)
        still = y - slope * x
        print(
            f"    {still:.2f} at no distance, {still / means[0][1]:.0%} of what one scan's step is",
            file=out,
        )


def report(out):
    streets, track = read_streets(STREETS), Track(TRACK)
    of_this_outing(streets, track, out)
    of_the_maps(out)
    of_the_turnover(streets, track, out)


if __name__ == "__main__":
    report(sys.stdout)
