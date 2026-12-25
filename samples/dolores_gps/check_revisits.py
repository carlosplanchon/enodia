"""Whether a walk can tell by its scans alone that it is somewhere it has been, with no map.

    uv run python samples/dolores_gps/check_revisits.py \\
      > samples/dolores_gps/dolores-gps-revisits.txt

Nothing in Enodia says so as the walk goes. `--shape` does afterwards, in another way. The
networks heard in each ten seconds of the walk are set against the ones heard in every ten
seconds of it from its start to two minutes before. How
alike two of those are is how many of the networks of either are in both. If the most alike of
the earlier ones is alike enough, the walk has been here before, and that was when.

Nothing else goes into it: no name, no level and no channel, no map and no notebook. The GPS
says afterwards whether it was so. The walk had been there if it had passed within 25 m, which
is about what it covered in ten seconds, and either it was going along the same street, one way
or the other, or it only went across it.

The scans say which way as well. From one ten seconds to the next, the time that they are most
like moves on if the walk is going the way it went then, and back if it is going the other way.
"""

import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta
from itertools import groupby, pairwise
from math import atan2, degrees, hypot
from statistics import mean

from check_gps import HERE, OUTING, Track
from check_off_the_map import table

from enodia.netlog import read_log
from enodia.streets import distance_metres, east_north

WINDOW_S = 10
BEFORE_S = 120  # or the walk would find itself where it still is
SAME_PLACE_M = 25.0
ALIKE = 0.5
OTHERS = (0.3, 0.4, 0.5, 0.6, 0.7)
GO_ALONG = (1, 6)  # networks heard all the way, as a phone's hotspot is, or those of a bus
ALONG, ACROSS, NEW = "along a street again", "across one again", "somewhere new"
SAME_WAY, OTHER_WAY = "the same way", "the other way"
COURSE_S, MOVING_M = 4.0, 6.0  # to either side, to say which way it was going, and that it was
TURNED = 45.0  # degrees off the way it went then, or off the opposite, and still that street
# How far on, or back, the earlier time is from one ten seconds to the next, if it is the same
# street again at anything from a third of the speed of then to two and a half times it.
IN_ORDER_S = range(3, 26)


@dataclass(frozen=True)
class Window:
    """Ten seconds of the walk, and the earlier ten that they are the most like."""

    at: int  # when each began, in seconds from the first scan
    then: int
    alike: float
    off_m: float  # from one to the other, by the GPS
    was: str  # where the walk was, by the GPS
    way: str | None  # and which way it was going there, against the other time

    @property
    def right(self):
        return self.off_m <= SAME_PLACE_M


class Walk:
    """What the outing heard in every ten seconds of it, and where the GPS had it by then."""

    def __init__(self):
        scans = [one for one in read_log(OUTING) if one.is_scan]
        track = Track(HERE / "dolores-gps-track.jsonl")
        self.began = scans[0].time
        # One bit for each network. Sets take many times as long to go through.
        bits, heard = {}, defaultdict(int)
        for scan in scans:
            for network in scan.networks:
                bit = 1 << bits.setdefault(network.key, len(bits))
                heard[int((scan.time - self.began).total_seconds())] |= bit
        self.heard, self.where, self.course = [], [], []
        for at in range(max(heard) - WINDOW_S + 2):
            window = 0
            for second in range(at, at + WINDOW_S):
                window |= heard[second]
            self.heard.append(window)
            middle = self.middle(at)
            self.where.append(track.at(middle))
            either_side = timedelta(seconds=COURSE_S)
            east, north = east_north(track.at(middle - either_side), track.at(middle + either_side))
            moving = hypot(east, north) > MOVING_M
            self.course.append(degrees(atan2(east, north)) if moving else None)
        self.asked = range(BEFORE_S, len(self.heard), WINDOW_S)
        self.passed = {at: self.times_here(at) for at in self.asked}

    def middle(self, at):
        return self.began + timedelta(seconds=at + WINDOW_S / 2)

    def times_here(self, at):
        """Every earlier time that the walk was at the same place, by the GPS."""
        here = self.where[at]
        return [
            then
            for then in range(at - BEFORE_S + 1)
            if distance_metres(*here, *self.where[then]) <= SAME_PLACE_M
        ]

    def way(self, at, then):
        """Which way it was going, against then. None going across it, or standing."""
        if self.course[at] is None or self.course[then] is None:
            return None
        turned = abs((self.course[at] - self.course[then] + 180) % 360 - 180)
        return SAME_WAY if turned < TURNED else OTHER_WAY if turned > 180 - TURNED else None

    def windows(self, go_along=0):
        """Each ten seconds of it, one after another, with so many more networks in all of them."""
        found = []
        for at in self.asked:
            here, alike, then = self.heard[at], 0.0, 0
            for earlier in range(at - BEFORE_S + 1):
                both = (here & self.heard[earlier]).bit_count() + go_along
                either = (here | self.heard[earlier]).bit_count() + go_along
                # The earliest of the ones that are as alike.
                if both and both / either > alike:
                    alike, then = both / either, earlier
            again = any(self.way(at, one) for one in self.passed[at])
            was = ALONG if again else ACROSS if self.passed[at] else NEW
            off_m = distance_metres(*self.where[at], *self.where[then])
            found.append(Window(at, then, alike, off_m, was, self.way(at, then)))
        return found


def said(windows, alike=ALIKE):
    """The ones that say that the walk has been here before."""
    return [one for one in windows if one.alike >= alike]


def in_order(windows):
    """Of those, the ones that move on from the one before, or back, and which way that is."""
    ways = {}
    for before, one in pairwise(windows):
        moved = one.then - before.then
        if one.at - before.at == WINDOW_S and abs(moved) in IN_ORDER_S:
            ways[one] = SAME_WAY if moved > 0 else OTHER_WAY
    return ways


def of_the_windows(walk, windows, out):
    ways = [(f"{alike:.0%} alike", windows, alike) for alike in OTHERS]
    for many in GO_ALONG:
        name = f"{ALIKE:.0%}, and {many} going along"
        ways.append((name, walk.windows(many), ALIKE))
    of_all, rows = Counter(one.was for one in windows), []
    for name, some, alike in ways:
        some = said(some, alike)
        found = Counter(one.was for one in some if one.right)
        wrong = [one for one in some if not one.right]
        row = [f"{found[was]} of {of_all[was]}" for was in (ALONG, ACROSS)]
        row.append(f"{sum(one.was == NEW for one in wrong)} of {of_all[NEW]}")
        row += [len(wrong), f"{max(one.off_m for one in wrong):.0f} m" if wrong else "-"]
        rows.append((name, row))
    columns = (ALONG, ACROSS, f"said of {NEW}", "wrong, in all", "off by up to")
    table(
        "What it finds, by how alike is enough, and with networks that go along", columns, rows, out
    )
    chance = mean(len(walk.passed[one.at]) / (one.at - BEFORE_S + 1) for one in windows)
    print(f"\nAn earlier time taken at random would be right {chance:.1%} of the time.", file=out)


def of_the_returns(walk, windows, out):
    """Each time that the walk went along a street again, and what its scans say of it."""
    some, rows = said(windows), []
    ways = in_order(some)
    for was, together in groupby(windows, lambda one: one.was):
        together = list(together)
        if was != ALONG:
            continue
        found = [one for one in together if one in some and one.right]
        asked = [ways[one] == one.way for one in found if one in ways and one.way]
        by_gps = Counter(one.way for one in found if one.way).most_common(1)
        row = [
            f"{WINDOW_S * len(together)} s",
            f"{mean(one.at - one.then for one in found) / 60:.0f} minutes" if found else "-",
            f"{len(found)} of {len(together)}",
            by_gps[0][0] if by_gps else "-",
            f"{sum(asked)} of {len(asked)}",
        ]
        rows.append((f"{walk.middle(together[0].at):%H:%M:%S}", row))
    columns = ("for", "after", "found", "going, by the GPS", "the scans agree")
    table(f"Each time it went {ALONG}, at {ALIKE:.0%} alike", columns, rows, out)


def of_the_notices(windows, out):
    """How many times somebody would be told, if it was said once until it is no longer so."""
    some = said(windows)
    rows = []
    for name, told in (("at the first window", some), ("at two in order", list(in_order(some)))):
        at = {one.at for one in told}
        began = Counter(one.was for one in told if one.at - WINDOW_S not in at)
        rows.append((name, [began.total(), *(began[was] for was in (ALONG, ACROSS, NEW))]))
    minutes = (windows[-1].at + WINDOW_S) / 60
    title = (
        f"How many times it would say so in {minutes:.0f} minutes, and where, at {ALIKE:.0%} alike"
    )
    table(title, ("in all", ALONG, ACROSS, NEW), rows, out)


def report(out):
    walk = Walk()
    windows = walk.windows()
    print("Whether the third outing could tell where it had been, by its scans alone.", file=out)
    of_the_windows(walk, windows, out)
    of_the_returns(walk, windows, out)
    of_the_notices(windows, out)


if __name__ == "__main__":
    report(sys.stdout)
