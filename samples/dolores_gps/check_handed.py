"""Whether a run had to go about its answers otherwise is where one that went so all along is.

    uv run python samples/dolores_gps/check_handed.py > samples/dolores_gps/dolores-gps-handed.txt

`--locate --watch --tui` changes how a run works out its answers while it goes on: another run
takes over, and is first handed the scans of the last while (`enodia.replay.Followed`). Here the
third outing is followed as the command follows it, and every so many scans it is had to go
about them another way, and then as by default again, to the end of the walk. What it says of
the scans after each change is set against what a run says of them that went about it that way
from the first scan. It is on the map of the first outing, which was three months old by then:
the run is off it now and then, and a scan costs a fifth of what it does with December's map as
well, on which all of this takes over six minutes.

How far back the scans have to go is what there is to choose (`HANDED_S`), so it is done with
less than that as well. A run that matches by the signal goes by what the whole walk has taught
it of the card, and is done twice: between two ways that both match by it, where that is kept
and each scan is handed over as it was read, and from one that does not, where it is learned
again from the scans that are handed over. That is why whether to match by the signal is not
among what is changed as it goes.

How long a change takes is said after it all, and not in what is kept, since it is not the same
twice. That is on the two maps together, which is what somebody would follow a walk on.
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from statistics import mean
from time import perf_counter

from check_gps import OLDER, OUTING
from check_off_the_map import table

from enodia.fingerprint import TRAVELS, InView, read_map
from enodia.netlog import read_log, records_for_outing
from enodia.reconcile import LastHeard
from enodia.replay import HANDED_S, Followed, Ways, cycles_of
from enodia.streets import distance_metres

# How many scans there are from one change to the next, which are the ones set against each
# other, and at which scan the first change is.
EVERY = 90
FIRST = 300
HANDED = (60.0, 120.0, HANDED_S)
DEFAULT, SIGNAL = Ways(), Ways(by_signal=True)
# What it is had to go by, and then as by default again.
OTHERS = {
    "--along matches": Ways(along="matches"),
    "--no-walking-pace": Ways(paced=False),
    "--sequence path": Ways(sequence="path"),
    "--weigh alike": Ways(by_rarity=False),
    "--travel bicycle": Ways(TRAVELS["bicycle"]),
    "--travel car": Ways(TRAVELS["car"]),
    "--travel auto": Ways(None),
}
BACK = "as by default again"
# A run that matches by the signal: between two ways that both do, and from one that does not.
KEPT, AGAIN = "the card as learned", "the card learned again"
BY_SIGNAL = {KEPT: (SIGNAL, replace(SIGNAL, along="matches")), AGAIN: (DEFAULT, SIGNAL)}
PAIRS = {name: (DEFAULT, other) for name, other in OTHERS.items()} | BY_SIGNAL
# The scans at which a change is timed, with nothing else going on.
TIMED = (300, 400)


class Walk:
    """The outing as a run is handed it: each scan filled in from the ones before, and when."""

    def __init__(self, maps=OLDER[:1]):
        self.map = [one for path in maps for one in read_map(path)]
        last, self.cycles = LastHeard(), []
        self.now = 0.0
        for one in cycles_of(records_for_outing(read_log(OUTING))):
            look = last.fill(one) if one.is_scan else None
            scan = None if look is None else InView(look.networks, look.swept)
            self.now = self.now if one.time is None else one.time.timestamp()
            self.cycles.append((self.now, scan))

    def followed(self, ways, seconds=HANDED_S):
        return Followed(ways, self.map, lambda: self.now, seconds)

    def hand(self, run, cycles):
        """What a run says of some cycles, one after another, and None of one with no scan."""
        said = []
        for when, scan in cycles:
            self.now = when
            said.append(run.blocked() if scan is None else run.answer(scan))
        return said

    def changes(self):
        """The cycles at which it is had to go another way, each with as many after it."""
        return range(FIRST, len(self.cycles) - EVERY + 1, EVERY)

    def handed(self, at, seconds=HANDED_S):
        """How many cycles a change at one hands over: those of the last so many seconds."""
        last = self.cycles[at - 1][0]
        return sum(last - when <= seconds for when, _ in self.cycles[:at])


WALK = None


def walk():
    global WALK
    if WALK is None:
        WALK = Walk()
    return WALK


def all_along(ways):
    """What a run says of every scan that goes about them one way from the first."""
    out = walk()
    return out.hand(out.followed(ways), out.cycles)


def changed(asked):
    """What a run says after each change, which is had to go one way and then the other every so
    many scans, with the scans of so many seconds handed over each time. For each change, the
    way it was had to go, the scan it was at, and what it said from there to the next."""
    name, seconds = asked
    one, other = PAIRS[name]
    out = walk()
    run = out.followed(one, seconds)
    out.hand(run, out.cycles[:FIRST])
    said = []
    for turn, at in enumerate(out.changes()):
        to = one if turn % 2 else other
        run.go_by(to)
        said.append((to, at, out.hand(run, out.cycles[at : at + EVERY])))
    return said


def apart(one, other):
    """Whether two answers are apart to the eye: on two blocks, or a metre from each other."""
    here, there = (None if step is None else step.shown for step in (one, other))
    if here is None or there is None:
        return here is not there
    if here.place.key != there.place.key:
        return True
    if here.place.coordinates is None or there.place.coordinates is None:
        return abs(here.place.fraction - there.place.fraction) >= 0.01
    return distance_metres(*here.place.coordinates, *there.place.coordinates) >= 1.0


def counted(changes, whole):
    """How many changes, how many answers after them, how many of those are not what a run
    says that went that way all along, how many are apart to the eye, and how many of the
    changes have the first answer after them among those."""
    row = [0, 0, 0, 0, 0]
    for to, at, said in changes:
        there = whole[to][at : at + len(said)]
        row[0] += 1
        row[1] += len(said)
        row[2] += sum(one != other for one, other in zip(said, there, strict=True))
        row[3] += sum(apart(one, other) for one, other in zip(said, there, strict=True))
        row[4] += said[0] != there[0]
    return row


def timed(out):
    """How long a change takes, as the command makes one, on the two older maps together."""
    there = Walk(OLDER)
    run, done, took = there.followed(DEFAULT), 0, []
    for at, to in zip(TIMED, (Ways(along="matches"), DEFAULT), strict=True):
        there.hand(run, there.cycles[done:at])
        began, done = perf_counter(), at
        run.go_by(to)
        took.append(f"{perf_counter() - began:.2f} s at scan {at}")
    print(f"On {len(there.map)} fingerprints, a change took {' and '.join(took)}.", file=out)


def report(out):
    there = walk()
    scans = sum(scan is not None for _, scan in there.cycles)
    print("A run that is had to go about its answers otherwise, against one that went so", file=out)
    print(
        f"\nThe third outing, {scans} scans, on the map of the first. From the {FIRST}th scan on "
        f"it is had to go\nanother way and as by default again by turns, every {EVERY} scans, "
        "and what it says of those is\nset against a run that went that way from the first scan.",
        file=out,
    )
    ways = list(dict.fromkeys(one for pair in PAIRS.values() for one in pair))
    tasks = [(name, seconds) for name in OTHERS for seconds in HANDED]
    tasks += [(name, HANDED_S) for name in BY_SIGNAL]
    with ProcessPoolExecutor() as pool:
        alone = pool.map(all_along, ways)
        came = dict(zip(tasks, pool.map(changed, tasks), strict=True))
        whole = dict(zip(ways, alone, strict=True))
    columns = ["changes", "answers", "not the very same", "apart to the eye", "the first of them"]
    for seconds in HANDED:
        rows = [
            (name, counted([one for one in came[name, seconds] if one[0] != DEFAULT], whole))
            for name in OTHERS
        ]
        again = [one for name in OTHERS for one in came[name, seconds] if one[0] == DEFAULT]
        table(
            f"Handed the scans of the last {seconds:.0f} seconds, and had to go",
            columns,
            [*rows, (BACK, counted(again, whole))],
            out,
        )
    table(
        f"A run that matches by the signal, handed the scans of the last {HANDED_S:.0f} seconds",
        columns,
        [
            (KEPT, counted(came[KEPT, HANDED_S], whole)),
            (AGAIN, counted([one for one in came[AGAIN, HANDED_S] if one[0] == SIGNAL], whole)),
        ],
        out,
    )
    handed = [there.handed(at) for at in there.changes()]
    print(
        f"\nA change hands the scans of {HANDED_S:.0f} seconds over, which are {min(handed)} to "
        f"{max(handed)} of them, {mean(handed):.0f} on average.",
        file=out,
    )


if __name__ == "__main__":
    report(sys.stdout)
    timed(sys.stderr)
