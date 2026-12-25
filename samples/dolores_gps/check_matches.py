"""What else a scan is like than the block it was placed on, and whether that is where it was.

    uv run python samples/dolores_gps/check_matches.py > samples/dolores_gps/dolores-gps-matches.txt

`c` on the screen of `--tui` paints each block by how alike it and the scan that is looked at are,
from 15% on, by what the matching ranks the blocks on (`LiveRun.alike`), before the levels and the
scans before settle anything. This is what there is to see in it: whether a scan is ever like two
places, whether the screen says why an answer is not on the block that is most alike, and, when it
is on the wrong one, how alike the right one was.

The outing is gone through as `--locate LOG --gps` does it (`Rerun`), on the maps of the two
older outings together and on each of them alone. The right block is any that the GPS was on, and a
block is as alike as the place on it that is most so. Elsewhere is a block with no corner in common
with the first, and nearly as alike is as near as makes the run call an answer uncertain
(`DOMINANCE`). Named is by the line under the map (`otherwise`), as the other block it could be or
as the one that the scan alone would have said.
"""

import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from math import log
from statistics import median

from check_gps import HERE, ON_THE_MAP_M, OUTING
from check_held import MAPS
from check_off_the_map import table

from enodia.fingerprint import (
    DOMINANCE,
    ODDS_PER_TENTH,
    SIMILARITY_FLOOR,
    otherwise,
    read_map,
)
from enodia.netlog import read_log, records_for_outing
from enodia.reconcile import folded
from enodia.replay import Rerun
from enodia.streets import nearest_point
from enodia.track import GpsTrack

NEARLY = log(DOMINANCE / (1 - DOMINANCE), ODDS_PER_TENTH) / 10
# Where an answer is, by the block that the scan is most like.
ON_IT, NAMED, CORNER, UNSAID = "on it", "it is named", "at a corner of it", "none of these"


def named_under_the_map(shown):
    if otherwise(shown) is None:
        return set()
    return {one.key for one in (shown.alternative, shown.alone) if one is not None}


def beside(shown, first):
    if shown.place.key == first:
        return ON_IT
    if first in named_under_the_map(shown):
        return NAMED
    return CORNER if shown.corner is not None and folded(shown.corner) in first else UNSAID


def gone_through(paths):
    """What each scan that was placed is like, by itself, and of the ones that were put on the
    wrong block, where the right one came."""
    known = [one for path in paths for one in read_map(path)]
    track = GpsTrack(HERE / "dolores-gps-track.jsonl")
    rerun = Rerun(known, records_for_outing(read_log(OUTING)), track)
    placed, wrong = [], []
    for moment in rerun.moments():
        shown = moment.shown
        if shown is None or moment.found is None:
            continue
        alike = {}
        scores = rerun.run.alike(moment.look)
        for one, score in zip(rerun.run.fingerprints, scores, strict=True):
            # The last digits are of the order that things were added in.
            alike[one.place.key] = max(alike.get(one.place.key, 0.0), round(score, 6))
        first = max(alike, key=alike.get)
        apart = max(score for key, score in alike.items() if not {*key} & {*first})
        painted = sum(score >= SIMILARITY_FLOOR for score in alike.values())
        placed.append((painted, apart, alike[first], beside(shown, first)))
        if moment.wrong != "wrong block":
            continue
        right = {
            key
            for key, (line, _) in rerun.blocks.lines.items()
            if nearest_point(line, moment.compared.where)[2] <= ON_THE_MAP_M
        }
        best = max(alike[key] for key in right)
        wrong.append(
            (
                1 + sum(score > best for score in alike.values()),
                any({*key} & {*shown.place.key} for key in right),
                best >= SIMILARITY_FLOOR,
                bool(named_under_the_map(shown) & right),
            )
        )
    return placed, wrong


def report(out):
    with ProcessPoolExecutor() as pool:
        runs = dict(zip(MAPS, pool.map(gone_through, MAPS.values()), strict=True))
    print("What each scan of the third outing is like by itself, on the older ones.", file=out)
    rows = []
    for name, (placed, _) in runs.items():
        nearly = sum(first - apart < NEARLY for _, apart, first, _ in placed)
        matches = sum(apart >= SIMILARITY_FLOOR for _, apart, *_ in placed)
        many = len(placed)
        painted = median(painted for painted, *_ in placed)
        rows.append(
            (name, (many, f"{painted:.0f}", f"{matches / many:.0%}", f"{nearly / many:.0%}"))
        )
    table(
        "The scans that were given a place, and the blocks that each is at least 15% like",
        ("scans", "blocks", "one elsewhere", "nearly as alike"),
        rows,
        out,
    )
    where = (ON_IT, NAMED, CORNER, UNSAID)
    rows = []
    for name, (placed, _) in runs.items():
        came = Counter(said for *_, said in placed)
        rows.append((name, [came[one] for one in where]))
    table("Where the answer is, by the block that the scan is most like", where, rows, out)
    rows = []
    for name, (_, wrong) in runs.items():
        came = Counter(min(place, 4) for place, *_ in wrong)
        others = (sum(one[at] for one in wrong) for at in (1, 2, 3))
        rows.append((name, (len(wrong), *(came[place] for place in (1, 2, 3, 4)), *others)))
    table(
        "The ones put on the wrong block, and where the right one came by the scan alone",
        ("wrong", "first", "second", "third", "after", "next to it", "painted", "named"),
        rows,
        out,
    )


if __name__ == "__main__":
    report(sys.stdout)
