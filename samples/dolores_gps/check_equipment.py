"""What two logs of one walk differ by when one card made both, and what is found of another.

    uv run python samples/dolores_gps/check_equipment.py > \
        samples/dolores_gps/dolores-gps-equipment.txt

`--compare` sets two logs of one walk against each other, made at once with two sets of
equipment, to say how much of what a walk hears and of where a run has somebody is the
equipment's. Nobody has walked Dolores with two yet. What there is is the third outing, with
a scan a second, and taken apart into its even scans and its odd ones it is two logs of one
walk made with one card, a scan every two seconds each. What is found between those is what
any two logs of one walk differ by: two readings of one network a second apart are not the
same, and two runs fed alternate scans are not on the same block every second. Only what is
beyond that, between two cards, is the cards'.

How alike the two hear one network is what the clocks of two logs are told apart by, and
what says how far apart two readings may be and still be of one moment. So the same pairs
are made with the clock of the odd scans taken to be some seconds out, which sets each
reading against one from that much earlier or later.

Then the odd scans are made into what another card would have logged, where what there is
to find is known: one that reads some decibels lower and hears nothing under a floor, and
one whose clock is behind as well. And each pair is gone through on the maps of the two
older outings in two ways, by networks and by the signal, against the GPS: what changes
from one column to the next is the equipment's doing, and from one table to the next the
way of working it out.

With `--logs DIRECTORY` it writes those logs instead, for the command to be tried on:

    uv run python samples/dolores_gps/check_equipment.py --logs two
    enodia --compare two/even.jsonl two/odd-lower-behind.jsonl
"""

import json
import sys
import textwrap
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from statistics import mean, median

from check_gps import HERE, OLDER, OUTING

from enodia.compare import Side, compare_logs, paired, readings, strong
from enodia.fingerprint import read_map
from enodia.netlog import read_log, record_to_json, records_for_outing
from enodia.replay import ROWS, Ways, column
from enodia.track import GpsTrack

LOWER_DB = 6
FLOOR_DBM = -90
BEHIND_S = 12.0
EVEN, ODD = "the even scans", "the odd scans"
LOWER = f"{LOWER_DB} dB lower"
BEHIND = f"and {BEHIND_S:g} s behind"
# What the even scans are set against: how much lower the card reads, and how far behind
# its clock is.
OTHERS = {ODD: (0, 0.0), LOWER: (LOWER_DB, 0.0), BEHIND: (LOWER_DB, BEHIND_S)}
ON_A_MAP = (ODD, LOWER)
# The logs `--logs` writes: the even scans, and the odd ones as each of those.
LOGS = {ODD: "odd.jsonl", LOWER: "odd-lower.jsonl", BEHIND: "odd-lower-behind.jsonl"}
MATCHING = {"by networks, as by default": Ways(), "with --match signal": Ways(by_signal=True)}
# How far out the clock of the odd scans is taken to be, to see how alike the two are then.
OUT_S = (0, 2, 4, 6, 10, 20, 60)
LABEL = 44
WIDTH = LABEL + 3 * 17


def halves():
    """The scans of the outing by turns: the even ones, and the odd ones as a walk of their
    own, which is what two sets of equipment write."""
    scans = [one for one in records_for_outing(read_log(OUTING)) if one.is_scan]
    return scans[::2], [replace(one, outing="the-odd-scans") for one in scans[1::2]]


def as_another_card(scans, lower, behind):
    """Scans as a card would have logged them that reads `lower` decibels under this one,
    hears nothing that would come in under the floor, and has its clock `behind` seconds
    behind."""
    if not lower and not behind:
        return scans
    by = timedelta(seconds=behind)
    return [
        replace(
            scan,
            time=scan.time - by,
            networks=tuple(
                replace(network, signal_dbm=network.signal_dbm - lower)
                for network in scan.networks
                if network.signal_dbm is not None and network.signal_dbm - lower >= FLOOR_DBM
            ),
        )
        for scan in scans
    ]


def sides(other):
    even, odd = halves()
    return Side(EVEN, even), Side(other, as_another_card(odd, *OTHERS[other]))


def heard(other):
    """The two logs set against each other without a map: what each heard, how far apart
    they read, and how the clocks stood."""
    found = compare_logs(*sides(other))
    return found.heard, found.both, found.levels, found.clocks


def out_by(seconds):
    """How alike the even scans and the odd ones heard the same networks with the clock of
    the odd ones taken to be so far out: how many pairs are strong enough to tell by, their
    median, and how far from it they are on average."""
    even, odd = (readings(scans) for scans in halves())
    apart = strong(paired(even, odd, float(seconds)))
    middle = median(apart)
    return len(apart), middle, mean(abs(one - middle) for one in apart)


def located(asked):
    """The two logs gone through on the older maps one way, against the GPS: a column of
    the report for each, and where the two runs had somebody against each other."""
    other, matching = asked
    known = [one for path in OLDER for one in read_map(path)]
    track = GpsTrack(HERE / "dolores-gps-track.jsonl")
    found = compare_logs(*sides(other), known, track, MATCHING[matching]).located
    columns = [
        column([one for one in check.compared if one.on_map], on_map=True) for check in found.checks
    ]
    return columns, found.between, len(known)


def table(title, columns, rows, out, wide=17):
    """A row to each thing and a column to each case, as wide together as the others are."""
    label = WIDTH - wide * len(columns)
    print(f"\n{title}", file=out)
    for name, row in [("", columns), *rows]:
        print(f"{name:<{label}}" + "".join(f"{one:>{wide}}" for one in row), file=out)


def said(words, out):
    print("\n" + textwrap.fill(words, WIDTH, break_on_hyphens=False), file=out)


def decibels(value):
    return "-" if value is None else f"{value:+g} dB"


def report(out):
    even, odd = halves()
    print("Two logs of one walk set against each other: one card twice, and another", file=out)
    said(
        f"The third outing, {len(even) + len(odd):,} scans, taken apart into its even scans "
        f"and its odd ones: two logs of one walk made with one card, {len(even)} and "
        f"{len(odd)} scans, a scan every two seconds each. What is found between them is "
        "what any two logs of one walk differ by. The odd scans are then made into what a "
        f"card would have logged that reads {LOWER_DB} dB lower and hears nothing under "
        f"{FLOOR_DBM} dBm, and into that with its clock {BEHIND_S:g} seconds behind as well.",
        out,
    )
    tasks = [(other, matching) for matching in MATCHING for other in ON_A_MAP]
    with ProcessPoolExecutor() as pool:
        without = dict(zip(OTHERS, pool.map(heard, OTHERS), strict=True))
        on_map = dict(zip(tasks, pool.map(located, tasks), strict=True))
        alike = list(pool.map(out_by, OUT_S))

    def each(value):
        return [value(*without[other]) for other in OTHERS]

    def of_levels(value):
        return each(lambda _heard, _both, levels, _clocks: value(levels))

    def band(name):
        return of_levels(lambda levels: decibels((levels.bands or {}).get(name, [None])[0]))

    table(
        "The even scans set against",
        list(OTHERS),
        [
            ("networks the even scans heard", each(lambda heard, *_: f"{heard[0].networks:,}")),
            ("networks the other heard", each(lambda heard, *_: f"{heard[1].networks:,}")),
            ("that both heard", each(lambda _, both, *_rest: f"{both:,}")),
            ("pairs of readings of one moment", of_levels(lambda levels: f"{levels.pairs:,}")),
            ("of them, strong enough to tell by", of_levels(lambda levels: f"{levels.strong:,}")),
            (
                "the even scans less the other, at the median",
                of_levels(lambda levels: decibels(levels.offset_db)),
            ),
            (
                "half of the pairs between",
                of_levels(lambda levels: f"{levels.low_db:+g} and {levels.high_db:+g} dB"),
            ),
            ("on 2.4 GHz", band("2.4 GHz")),
            ("on 5 GHz", band("5 GHz")),
            (
                "the clock of the other, ahead by",
                each(lambda _heard, _both, _levels, clocks: f"{clocks.lag_s:+g} s"),
            ),
        ],
        out,
    )
    said(
        "A pair is a reading by each of one network no more than 2.5 s apart, and it is "
        "strong enough to tell by at -75 dBm or more on the mean of the two. With the clock "
        "found, the times of the other are read by it, and what is left is the log it was "
        "before its clock was put behind.",
        out,
    )
    table(
        "The even scans and the odd ones, with the clock of the odd ones taken to be out by",
        [f"{seconds} s" for seconds in OUT_S],
        [
            ("pairs strong enough to tell by", [f"{many:,}" for many, _, _ in alike]),
            ("even less odd, at the median", [decibels(one) for _, one, _ in alike]),
            ("and from that, on average", [f"{one:.1f} dB" for _, _, one in alike]),
        ],
        out,
        9,
    )
    said(
        "With the clocks as they were a pair is of two scans a second apart, and with one "
        "of them out it is of two that much further apart. Two logs whose clocks are not "
        "known to agree are read with the second moved to where the pairs are least far "
        "from their median, and are not of one walk when that is nowhere.",
        out,
    )
    fingerprints = on_map[tasks[0]][2]
    said(
        f"Each gone through on the maps of the two older outings, {fingerprints:,} "
        "fingerprints, as --locate --watch goes through its scans, and set against the GPS "
        "where it was on those maps. The two runs are set against each other second by "
        "second, each by its last answer.",
        out,
    )
    for matching in MATCHING:
        mine = on_map[ODD, matching][0][0]
        theirs = [on_map[other, matching] for other in ON_A_MAP]
        rows = [
            (label, [mine[at], *(columns[1][at] for columns, _, _ in theirs)])
            for at, label in enumerate(ROWS)
        ]
        between = [told for _, told, _ in theirs]
        rows[0] = ("scans taken on the map", rows[0][1])
        rows += [
            (
                "seconds both had a place in",
                ["", *(f"{told.both:,} of {told.seconds:,}" for told in between)],
            ),
            (
                "on the same block as the even scans",
                ["", *(f"{told.same_block / told.both:.0%}" for told in between)],
            ),
            (
                "apart from them, at the median",
                ["", *(f"{median(told.apart_m):.1f} m" for told in between)],
            ),
            (
                "and nine times in ten within",
                ["", *(f"{told.apart_m[int(0.9 * len(told.apart_m))]:.1f} m" for told in between)],
            ),
        ]
        table(f"Located {matching}", [EVEN, *ON_A_MAP], rows, out)


def write_logs(directory):
    """The logs this sets against each other, as files, and their names."""
    directory.mkdir(parents=True, exist_ok=True)
    even, odd = halves()
    walks = {"even.jsonl": even}
    walks |= {name: as_another_card(odd, *OTHERS[other]) for other, name in LOGS.items()}
    for name, scans in walks.items():
        lines = [json.dumps(record_to_json(scan), ensure_ascii=False) for scan in scans]
        (directory / name).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return list(walks)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--logs"] and len(sys.argv) == 3:
        print(f"{sys.argv[2]}: {', '.join(write_logs(Path(sys.argv[2])))}")
    else:
        report(sys.stdout)
