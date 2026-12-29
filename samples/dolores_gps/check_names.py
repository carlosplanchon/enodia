"""What a map makes of a walk of somebody else, who calls the corners otherwise.

    uv run python samples/dolores_gps/check_names.py > samples/dolores_gps/dolores-gps-names.txt

The three notebooks of Dolores are by one person, who writes each corner the one way. So the
second outing is placed again here by a notebook as another person might have written it: with
the two streets of each corner the other way round, with every corner some metres from where it
was, any way, as whoever marks them on a map by hand has them, and with every other of the ones
that are passed going straight on left out, as whoever does not note every corner does. Its log
is what it was.

That map is put together with the one of the first outing, which has the corners as they were,
and the third is gone through on the two against its GPS, as `--locate LOG --gps` does it
(`Rerun`). It is done with the corners as the map has them now, each once by where it is
(`enodia.same`), with the names taken as they are, which is what it was before, and with the
notebook that the second outing had, for what there would be if both had written them alike.
"""

import random
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from math import atan2, cos, pi, radians, sin, sqrt
from pathlib import Path

from check_gps import HERE, OLDER, OUTING, SAMPLES
from check_off_the_map import table

from enodia.fingerprint import fingerprints_from, map_in, outing_name
from enodia.netlog import read_log, records_for_outing
from enodia.reconcile import reconcile
from enodia.replay import ROWS, Rerun, column
from enodia.same import METRES_A_DEGREE, Corners, as_one
from enodia.track import GpsTrack

BUSY = SAMPLES / "dolores_busy"
LOG, NOTEBOOK = BUSY / "dolores-busy-outing.jsonl", BUSY / "dolores-busy-notebook.txt"
OFF_BY_M = (0, 5, 10, 15, 20)


def other_way_round(name):
    """ "Rubio y Argentina" for "Argentina y Rubio", and likewise for one written with a comma."""
    for between in (" y ", ", "):
        first, found, second = name.partition(between)
        if found and between not in second:
            return f"{second}{between}{first}"
    return name


def straight_on(places, at):
    """Whether a corner is passed going straight on, as the ones that nobody notes are."""
    if not 0 < at < len(places) - 1:
        return False
    before, here, after = places[at - 1 : at + 2]
    wide = cos(radians(here[0]))
    ways = [
        atan2((there[1] - from_[1]) * wide, there[0] - from_[0])
        for from_, there in ((before, here), (here, after))
    ]
    return abs((ways[1] - ways[0] + pi) % (2 * pi) - pi) < radians(20)


def somebody_elses(off_by_m, every_corner=True):
    """The notebook of the second outing as somebody else might have written it."""
    chance = random.Random(off_by_m)
    date, *crossings = NOTEBOOK.read_text(encoding="utf-8").splitlines()
    places = [tuple(map(float, one.partition(" @ ")[2].split(","))) for one in crossings]
    lines, moved, last_out = [date], {}, -1
    for at, one in enumerate(crossings):
        if not every_corner and at - last_out > 1 and straight_on(places, at):
            last_out = at
            continue
        said = one.partition(" @ ")[0]
        time, _, name = said.partition(" ")
        if name not in moved:
            lat, lon = places[at]
            away, turn = off_by_m * sqrt(chance.random()), 2 * pi * chance.random()
            wide = METRES_A_DEGREE * cos(radians(lat))
            moved[name] = lat + away * cos(turn) / METRES_A_DEGREE, lon + away * sin(turn) / wide
        lat, lon = moved[name]
        lines.append(f"{time} {other_way_round(name)} @ {lat:.6f}, {lon:.6f}")
    return "\n".join(lines) + "\n"


def second(notebook):
    result = reconcile(LOG, notebook)
    return fingerprints_from(result, outing_name(result))


def known(case):
    """The map of the first outing and that of the second by one notebook or another."""
    ours = map_in(OLDER[0].read_bytes())[0]
    kind, off_by_m, every_corner = case
    if kind == "their own":
        return as_one([*ours, *second(NOTEBOOK)])
    with tempfile.TemporaryDirectory() as folder:
        notebook = Path(folder) / "libreta.txt"
        notebook.write_text(somebody_elses(off_by_m, every_corner), encoding="utf-8")
        prints = [*ours, *second(notebook)]
    return prints if kind == "as they are" else as_one(prints)


def located(case):
    prints = known(case)
    records = records_for_outing(read_log(OUTING))
    check = Rerun(prints, records, GpsTrack(HERE / "dolores-gps-track.jsonl")).check()
    blocks = len({one.place.key for one in prints})
    return [blocks, *column([one for one in check.compared if one.on_map], on_map=True)[1:]]


def corners_found(case):
    """How many corners the two notebooks have between them, and how many of the ones that both
    have are found to be one, and how many that are not."""
    off_by_m, every_corner = case
    ours = map_in(OLDER[0].read_bytes())[0]
    with tempfile.TemporaryDirectory() as folder:
        notebook = Path(folder) / "libreta.txt"
        notebook.write_text(somebody_elses(off_by_m, every_corner), encoding="utf-8")
        theirs = second(notebook)
    right = wrong = 0
    for words in Corners([*ours, *theirs]).noted().values():
        both = len(words) == 2
        same = len({min(name, other_way_round(name)) for name in words.values()}) == 1
        right += both and same
        wrong += both and not same
    mine = {name for one in ours for name in one.place.stretch}
    shared = {other_way_round(name) for one in theirs for name in one.place.stretch} & mine
    return f"{right} of {len(shared)}", str(wrong)


def report(out):
    kinds = [(off, True) for off in OFF_BY_M] + [(10, False)]
    called = {
        (off, True): f"off by up to {off} m" if off else "where they were" for off in OFF_BY_M
    }
    called[10, False] = "10 m, one in two out"
    ways = [("their own", 0, True)]
    ways += [(way, *kind) for way in ("as one", "as they are") for kind in kinds]
    with ProcessPoolExecutor(6) as pool:
        found = dict(zip(ways, pool.map(located, ways), strict=True))
        corners = dict(zip(kinds, pool.map(corners_found, kinds), strict=True))
    table(
        "The corners of somebody else's notebook",
        ("found to be the map's", "taken for another"),
        [(called[kind], corners[kind]) for kind in kinds],
        out,
    )
    rows = [("one notebook for both", found[ways[0]])]
    table("The third outing on the first two", ("blocks", *ROWS[1:]), rows, out)
    for title, way in (
        ("With each corner once, by where it is", "as one"),
        ("With the names as they are", "as they are"),
    ):
        rows = [(called[kind], found[way, *kind]) for kind in kinds]
        table(title, ("blocks", *ROWS[1:]), rows, out)


if __name__ == "__main__":
    report(sys.stdout)
