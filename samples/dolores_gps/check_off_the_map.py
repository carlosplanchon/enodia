"""When `--locate --watch` says it is not on the map, on the map and off it.

    uv run python samples/dolores_gps/check_off_the_map.py \\
      > samples/dolores_gps/dolores-gps-off-the-map.txt

A block or two past the streets a map knows, a scan now and then still hears enough of their
routers to be given a place on them. And in the middle of the map a scan of a few channels now
and then matches nothing. So the run goes by its last scans together (`OnTheMap`), and this is
what several ways of doing it make of both.

On the map: each of the three Dolores outings located from the maps of the other two, the way the
command runs, and the ride in a car made out of the third. And December and the third again from
September's map alone, which was 72 and 91 days old by then. A map matches worse the older it is,
and is still the map of those streets.

Off the map, twice over. The third outing left the streets of the other two behind three times,
and 241 of its scans were taken more than 50 m from any of them. And every scan of the three
outings is looked up again in the maps of the other two without anything they heard within 100 m
of where it was taken, which is being off the map with the very same scans. That map is another
one for each scan, so there each is looked up alone, and so it is in September's.
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from math import cos, radians
from statistics import mean, median

from check_gps import OLDER, ON_THE_MAP_M, blocks_of
from check_walking_pace import (
    AT_A_TIME,
    RUNS,
    answers,
    known_by,
    looked_up_in,
    shown,
    taken,
    tasks_of,
)

from enodia.fingerprint import (
    MAX_WALKING_SPEED_MS,
    PACE_ACCELERATION,
    InView,
    OnTheMap,
    locate_scan,
)
from enodia.streets import distance_metres, nearest_point

OUTINGS = ("September", "December", "the third")
WITHOUT_M = 100.0  # how much is taken out of the map around each scan
LEFT_M = 50.0  # how far from every block it knows a scan is off a map
PACE = (PACE_ACCELERATION, MAX_WALKING_SPEED_MS)
# Each run located, and from which maps. A star is September's alone.
CASES = {name: (name, RUNS[name].maps) for name in (*OUTINGS, "a car")}
OLD = {f"{name}*": (name, (OLDER[0],)) for name in ("December", "the third")}
CASES |= OLD
LEAVING = ("the third", "the third*", "a car")  # the ones that leave their maps


class ByTheAverage(OnTheMap):
    """Lost by how well the last seconds match, and not by the misses in a row."""

    def __init__(self, lost_below):
        super().__init__()
        self.lost_below = lost_below

    def keep(self, found, when):
        was = self.here
        super().keep(found, when)
        self.here = self.average >= (self.lost_below if was else self.found_from)
        return self.here


WAS, NOW, STRICT = "up to 0.12.0", "the default", "lost under 18%"
RULES = {
    WAS: lambda: OnTheMap(found_from=0.0, lost_after=0.0),
    NOW: OnTheMap,
    STRICT: lambda: ByTheAverage(0.18),
    "lost under 10%": lambda: ByTheAverage(0.10),
    "lost after 3 misses": lambda: OnTheMap(lost_after=0.0),
    "lost after 3 and 8 s": lambda: OnTheMap(lost_after=8.0),
    "found from 12%": lambda: OnTheMap(found_from=0.12),
    "found from 24%": lambda: OnTheMap(found_from=0.24),
    "found by 10 s": lambda: OnTheMap(seconds=10.0),
    "found by 20 s": lambda: OnTheMap(seconds=20.0),
}
FAR = ((0, 15), (15, 30), (30, 50), (50, 100), (100, 200))  # metres from the nearest block


def band_then(score):
    """How far off an answer was said to be at most, two times in three, up to 0.14.0."""
    return 20 + 60 * (1 - score)


@cache
def on_a_plane(maps):
    """Where each fingerprint was taken, in metres from the first, and how to get there."""
    lat, lon = known_by(maps)[0].place.coordinates

    def flat(where):
        return (where[0] - lat) * 111_195, (where[1] - lon) * 111_195 * cos(radians(lat))

    return [flat(one.place.coordinates) for one in known_by(maps)], flat


def alone(task):
    """What some scans match, each alone, in a map with nothing heard near it, or in all of it."""
    maps, looks, without_m = task
    weigh, _ = looked_up_in(maps)
    known, (places, flat) = known_by(maps), on_a_plane(maps)
    found = []
    for look, where in looks:
        x, y = flat(where)
        left = [
            one
            for one, (a, b) in zip(known, places, strict=True)
            if (a - x) ** 2 + (b - y) ** 2 > without_m**2
        ]
        found.append(locate_scan(left if without_m else known, look, by_rarity=weigh))
    return found


def alone_tasks(name, maps, without_m):
    scans, where = taken(name)
    looks = [
        (InView(list(one.networks), one.swept), here)
        for one, here in zip(scans, where, strict=True)
    ]
    for first in range(0, len(looks), AT_A_TIME):
        yield maps, looks[first : first + AT_A_TIME], without_m


@cache
def beyond(name, maps):
    """How far each scan of a run was from the nearest block these maps know."""
    blocks = blocks_of(known_by(maps)).values()
    return [min(nearest_point(ends, here)[2] for ends in blocks) for here in taken(name)[1]]


def on_it(case):
    return [one <= ON_THE_MAP_M for one in beyond(*CASES[case])]


def off_it(case):
    return [one > LEFT_M for one in beyond(*CASES[case])]


def whens(case):
    return [one.time.timestamp() for one in taken(CASES[case][0])[0]]


def said(case, found, rule):
    """Whether the run shows a place after each scan, by one way of deciding it."""
    standing = RULES[rule]()
    return [standing.keep(one, when) for one, when in zip(found, whens(case), strict=True)]


def share(shows, wanted):
    return mean(one for one, here in zip(shows, wanted, strict=True) if here)


def lost_on_it(case, shows):
    """How many times the run stopped showing a place from one scan to the next, on the map."""
    here = on_it(case)
    return sum(
        shows[one - 1] and not shows[one] and here[one - 1] and here[one]
        for one in range(1, len(shows))
    )


def to_say_so(case, shows):
    """How many seconds the run took to stop showing a place, each time it left the map."""
    far, when = off_it(case), whens(case)
    for first in range(1, len(far)):
        if far[first] and not far[first - 1]:
            last = first
            while last < len(far) - 1 and far[last] and shows[last]:
                last += 1
            yield when[last] - when[first]


def matched(case, found):
    """How well each scan taken on the map matched it, the worst first."""
    pairs = zip(found, on_it(case), strict=True)
    return sorted(0.0 if one is None else one.score for one, here in pairs if here)


def table(title, columns, rows, out):
    print(f"\n{title}", file=out)
    lines = [("", columns), *rows]
    wide = [
        3 + max(len(str(one)) for one in column)
        for column in zip(*(row for _, row in lines), strict=True)
    ]
    for name, row in lines:
        cells = "".join(f"{one:>{width}}" for one, width in zip(row, wide, strict=True))
        print(f"{name:<24}{cells}", file=out)


def by_rule(title, columns, value, out):
    """One row for each way of deciding it, and one column for each run."""
    table(title, columns, [(rule, [value(one, rule) for one in columns]) for rule in RULES], out)


def report(out):
    ahead = [(case, task) for case in CASES if case not in OLD for task in tasks_of(case)]
    single = [(case, task) for case in OLD for task in alone_tasks(*OLD[case], 0)]
    bare = [(case, task) for case in OUTINGS for task in alone_tasks(*CASES[case], WITHOUT_M)]
    found = {case: [] for case in CASES}
    without = {case: [] for case in OUTINGS}
    with ProcessPoolExecutor() as pool:
        placed = pool.map(answers, [task for _, task in ahead])
        looked_up = pool.map(alone, [task for _, task in (*single, *bare)])
        for (case, _), some in zip(ahead, placed, strict=True):
            found[case] += some
        for index, ((case, _), some) in enumerate(zip((*single, *bare), looked_up, strict=True)):
            (found if index < len(single) else without)[case] += some
    shows = {rule: {case: said(case, found[case], rule) for case in CASES} for rule in RULES}
    bared = {rule: {case: said(case, without[case], rule) for case in OUTINGS} for rule in RULES}

    print(
        "Whether the run shows a place, by what says that it is on the map. Up to 0.12.0 any scan\n"
        "that matched something found it, and three in a row that matched nothing lost it. By\n"
        "default it is found once those of the last 15 s match by 18% on average, and lost after\n"
        "three in a row and 5 s that match nothing. The others change one of the two.\n"
        "A star is from the first outing's map alone, 72 and 91 days old by then.",
        file=out,
    )
    table(
        "On the map, how well a scan matches it",
        CASES,
        [
            (
                label,
                [
                    f"{matched(case, found[case])[int(part * sum(on_it(case)))]:.0%}"
                    for case in CASES
                ],
            )
            for label, part in (("half, less than", 0.5), ("one in ten, less than", 0.1))
        ],
        out,
    )
    by_rule(
        "On the map, how often it shows a place",
        CASES,
        lambda case, rule: f"{share(shows[rule][case], on_it(case)):.1%}",
        out,
    )
    by_rule(
        "On the map, how many times it stopped showing one",
        CASES,
        lambda case, rule: lost_on_it(case, shows[rule][case]),
        out,
    )
    by_rule(
        f"With nothing in the map from within {WITHOUT_M:.0f} m of a scan, how often it shows one",
        OUTINGS,
        lambda case, rule: f"{share(bared[rule][case], on_it(case)):.0%}",
        out,
    )
    by_rule(
        f"More than {LEFT_M:.0f} m from every block of the map, how often it shows one",
        LEAVING,
        lambda case, rule: f"{share(shows[rule][case], off_it(case)):.0%}",
        out,
    )
    by_rule(
        "How many seconds it took to stop, each of the three times it left",
        LEAVING,
        lambda case, rule: ", ".join(f"{one:.0f}" for one in to_say_so(case, shows[rule][case])),
        out,
    )

    # What a map that matches worse all over loses to a rule that goes by how well it matches.
    rows = []
    for case in OLD:
        off = {True: [], False: []}
        for one, where, here, was, strict in zip(
            found[case],
            taken(CASES[case][0])[1],
            on_it(case),
            shows[WAS][case],
            shows[STRICT][case],
            strict=True,
        ):
            if here and was and one is not None:
                off[strict].append(distance_metres(*one.place.coordinates, *where))
        rows.append(
            (case, (len(off[False]), *(f"{mean(off[one]):.0f} m" for one in (False, True))))
        )
    table(
        f"On the old map, the answers that '{STRICT}' leaves out",
        ("answers", "how far off", "the ones it shows"),
        rows,
        out,
    )

    # How far off is said of what the run showed up to 0.12.0, which is more to measure it by.
    where = taken("the third")[1]
    was, now = (
        shown("the third", found["the third"], PACE, RULES[rule]())[0] for rule in (WAS, NOW)
    )
    rows = []
    for low, high in FAR:
        far = beyond(*CASES["the third"])
        those = [index for index in range(len(far)) if low <= far[index] < high]
        answered = [
            (distance_metres(*was[one].place.coordinates, *where[one]), band_then(was[one].score))
            for one in those
            if was[one] is not None
        ]
        row = (
            len(those),
            f"{len(answered) / len(those):.0%}",
            f"{mean(off for off, _ in answered):.0f} m",
            f"{median(band for _, band in answered):.0f} m",
            f"{mean(off <= band for off, band in answered):.0%}",
            f"{mean(now[one] is not None for one in those):.0%}",
        )
        rows.append((f"{low} to {high} m", row))
    table(
        "The third outing by how far each scan was from a block of the older maps",
        (
            "scans",
            "shown up to 0.12.0",
            "how far off",
            "the band",
            "within it",
            "shown by default",
        ),
        rows,
        out,
    )


if __name__ == "__main__":
    report(sys.stdout)
