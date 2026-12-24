"""How good the answers are that `--locate --watch` holds over scans that match nothing.

    uv run python samples/dolores_gps/check_held.py > samples/dolores_gps/dolores-gps-held.txt

The run goes on showing its last answer until several scans in a row have matched nothing
(`OnTheMap`), in the colour of one it is not sure of. After that, what is left on the map is a
grey dot where the last answer was, and how old it is beside it. This is what both rest on.

The outing is gone through as `--locate LOG --gps` does it (`Rerun`), on the maps of the two
older outings together, which is the run that `dolores-gps-run-check.txt` is the report of, and
on each of them alone. Wrong is what that report counts as wrong: an answer on another block
than the GPS, or given off the map.
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from statistics import mean, median

from check_gps import HERE, OLDER, OUTING
from check_off_the_map import table

from enodia.fingerprint import read_map
from enodia.netlog import read_log, records_for_outing
from enodia.replay import Rerun
from enodia.streets import distance_metres
from enodia.track import GpsTrack

MAPS = {
    "both maps": OLDER,
    "September's alone": OLDER[:1],
    "December's alone": OLDER[1:],
}
# What an answer was given on. A held one, by how many scans in a row have matched nothing.
SURE, UNSURE = "the scan", "the scan, uncertain"
HELD = ("held over 1 scan", "held over 2", "held over 3 or more")


def gone_through(paths):
    """What the GPS says of each answer shown, by what it was given on, and where there was
    none, how old the last one was and how far from it the GPS was by then."""
    known = [one for path in paths for one in read_map(path)]
    outing = records_for_outing(read_log(OUTING))
    answers = {given_on: [] for given_on in (SURE, UNSURE, *HELD)}
    grey, last, missed = [], None, 0
    for moment in Rerun(known, outing, GpsTrack(HERE / "dolores-gps-track.jsonl")).moments():
        when, by_gps = moment.scan.time, moment.compared
        if moment.shown is None:
            if last is not None:
                far = distance_metres(*last[1], *by_gps.where)
                grey.append(((when - last[0]).total_seconds(), far))
            continue
        if moment.found is None:
            missed += 1
            given_on = HELD[min(missed, len(HELD)) - 1]
        else:
            last, missed = (when, moment.shown.place.coordinates), 0
            given_on = UNSURE if moment.shown.uncertain else SURE
        answers[given_on].append((by_gps.off_m, by_gps.wrong is not None))
    return answers, grey


def report(out):
    with ProcessPoolExecutor() as pool:
        runs = dict(zip(MAPS, pool.map(gone_through, MAPS.values()), strict=True))
    print("The third outing located from the older ones, and what its GPS says of it.", file=out)
    for name, (answers, _) in runs.items():
        rows = [
            (
                given_on,
                (
                    len(those),
                    f"{mean(wrong for _, wrong in those):.0%}",
                    f"{mean(off for off, _ in those):.0f} m",
                ),
            )
            for given_on, those in [
                *answers.items(),
                ("held, all of them", [one for given_on in HELD for one in answers[given_on]]),
            ]
        ]
        table(f"On {name}, by what the answer was given on", ("answers", "wrong", "off"), rows, out)
    rows = []
    for name, (_, grey) in runs.items():
        old, far = zip(*grey, strict=True)
        rows.append(
            (name, (len(grey), f"{median(old):.0f} s", f"{max(old):.0f} s", f"{median(far):.0f} m"))
        )
    table(
        "Without an answer, the grey dot where the last one was",
        ("scans", "how old", "at the most", "from the GPS"),
        rows,
        out,
    )


if __name__ == "__main__":
    report(sys.stdout)
