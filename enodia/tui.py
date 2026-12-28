"""A run on the whole terminal, scan by scan: from its log, with `--locate LOG --tui`, or while
it goes on, with `--locate --watch --tui`.

The page of `--locate --watch` shows an answer for as long as the next one takes, and the
report of `--locate LOG --gps` is of the whole run at once. Neither lets anybody go back to
where a run went wrong and look at what it had to go by. Here it stands still: where it said
you were, where a GPS was, how well the scans matched, and the next one when it is asked for.

Nothing in here works out an answer. The run is the one the report is made of (`Rerun`), or the
one that is going on, and what is shown of a scan is what the run knew as of that scan
(`Moment`). From a log it is worked out as it is looked at, a few scans between one look at the
keyboard and the next, so nobody waits for the end of a walk to see how it began. Where the log
has the answers that the run gave as it went, those can be looked at instead (`AsRecorded`). A run
that is going on is looked at while the radio is waited for (`Watching`), and is not held up by it.

What a colour says of an answer is
said by a word or by the shape of a mark as well, for whoever cannot tell them apart or has
asked for none.
"""

from __future__ import annotations

import os
import textwrap
import threading
import time
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import pairwise
from math import ceil, dist, floor, hypot, inf
from statistics import mean, median
from typing import Any, NamedTuple, Protocol, TypeVar

from enodia.channels import Scanning
from enodia.draw import (
    DARK_LOST,
    LATE_S,
)
from enodia.fingerprint import (
    AUTO,
    ON_FOOT,
    SIMILARITY_FLOOR,
    TRAVELS,
    Apart,
    InView,
    LiveRun,
    Location,
    band_of,
    otherwise,
    rounded_down,
    stretch_lines,
)
from enodia.netlog import LogRecord, channel_for, counted, how_long
from enodia.reconcile import FILL_WITHIN, folded, named
from enodia.replay import (
    AsRecorded,
    Blocks,
    Compared,
    LiveCheck,
    Moment,
    Rerun,
    RunCheckError,
    Ways,
    in_words,
    tenth,
    travel_name,
)
from enodia.streets import Line, StreetMap, east_north
from enodia.terminal import (
    COLORS_256,
    NO_COLOR,
    TRUE_COLOR,
    Canvas,
    blend,
    cells_of,
    shortened,
)

T = TypeVar("T")
Place = tuple[float, float]
Tenth = tuple[tuple[str, str], int]  # of a block: its two ends, and which one

# How long is spent working the run out between one look at the keyboard and the next, how
# often what comes of it is drawn, and how long to wait for a key while nothing moves, which
# is also how long it takes to see that the terminal has changed size.
WORK_S = 0.04
DRAWN_S = 0.1
IDLE_S = 0.25
# Played, two scans are never further apart than this, however long the radio was off.
GAP_S = 5.0
# A run that fell behind by more than this, by being worked out or by a slow terminal, goes
# on from where it is, and does not make up for it in a burst.
BEHIND_S = 0.5
# What a run that goes on has to say of itself, or answers to a key, stays for so long.
SAID_S = 10.0
SPEEDS = (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0)
ZOOMS = (0.25, 0.5, 1.0, 2.0, 4.0)  # 1 is the whole map
# Seconds between scans to choose from as a run goes on. With more than that between them, what
# the scans before heard on the other channels is of too far back.
INTERVALS = (1.0, 2.0, 3.0, 5.0, 10.0)
# And how fast somebody goes at the most, in metres a second, beside what each way of going
# has of its own: a slow walk, a run, a bicycle uphill and down, and a road out of town.
MOSTS = (1.5, 4.0, 6.0, 12.0, 25.0)
# The two things there are to choose of a run, which a run that is gone through again has one of.
SCANS, WORKED_OUT = "HOW IT SCANS", "HOW IT IS WORKED OUT"
# What a setting is of, of the one that is no way of working an answer out: whether to take the
# answers that the log of the run has instead (`AsRecorded`).
RECORDED = "recorded"
PAGE = 30  # scans, with Page Up and Page Down
STEPS = {
    **dict.fromkeys(("left", "up", "h", "k"), -1),
    **dict.fromkeys(("right", "down", "l"), 1),
    "page up": -PAGE,
    "page down": PAGE,
}
REDRAW = "\x0c"  # Ctrl+L, for a screen that something else has written on
# What comes of `q` while a run goes on, since there is no going back to one that was ended.
SURE = "q again ends the run. Any other key goes on with it."

# How far back the trails go, how much of the run's own is of just now, and how fast is no
# way of going but a jump from one place to another, which leaves none.
TRAIL_S = 90.0
FRESH_S = 15.0
# Over how long it is said how often there is a scan, and how many times what is usual is slow.
RATE_S = 15.0
SLOW = 2.0
JUMP_MS = 25.0
JUMP_M = 50.0
# What there is around the blocks with the whole map in view, for a GPS that left it a little.
AROUND_M = 40.0
LEAST_M = 100.0  # and the least there is across it, on a map of one block
SCALES = (10_000, 5000, 2000, 1000, 500, 200, 100, 50, 20, 10, 5)
# What fills the graph under the map: the distance from the GPS, or how well a scan matched.
# On the third Dolores outing nineteen answers in twenty were nearer than that, and some nine
# matches in ten were no better.
FAR_M = 50.0
ALIKE = 0.6

# The least it takes to draw a map with something beside it. In less there is a line or two.
LEAST = (66, 20)

# What the screen is of, what the map is, the strips at its two ends and the panel, and what is
# written on them.
PAPER, GROUND, STRIP, PANEL = "#0a1015", "#0b1219", "#10171d", "#111a21"
WHITE, TEXT, MUTED, RULE = "#edf3f7", "#c5d0d9", "#94a5b2", "#2a3943"
AMBER, CYAN, MINT, CORAL = "#ffbd59", "#69d6e5", "#6adcb1", "#ff8679"
GREY = DARK_LOST
SELECTED = blend(AMBER, PAPER, 0.2)

# What is drawn in dots, each over the ones before it.
ROAD, BLOCK, GPS_TRAIL, TRAIL, FRESH = range(5)
# The two trails keep their own colours, even when the run loses its place.
INKS = {
    ROAD: "#293c48",
    BLOCK: "#879daa",
    GPS_TRAIL: "#438f9f",
    TRAIL: "#d89745",
    FRESH: AMBER,
}
# What is under all of them, each over the one before it. It is there to know the place by, and is
# darker than anything that is said of the run.
BARE, WATER, PARK = range(3)
GROUNDS = {WATER: "#0d2b45", PARK: "#143322"}
# The nearest of the 256 to the one and to the other is the same grey, so there it is these.
GROUNDS_256 = {WATER: "#00005f", PARK: "#005f00"}
# A cell with some of its quarters in another colour, by which: the upper two are 1 and 2, and
# the lower two 4 and 8.
QUARTERS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"
# Over all of them, what a scan is like, with a layer for each hundredth of it (`_paint`).
LIKE = 100
# How wide a block is painted that a scan is just alike enough to to match, and one more dot
# for each tenth more: a tenth is three times the odds, as the matching has it.
WIDTHS = "⣤⣶⣿"
TENTH = 0.1
BARS = "▁▂▃▄▅▆▇█"
# At the edge, for what is further out: which way, by how many cells right and down.
ARROWS = {
    (0, -1): "↑",
    (1, -1): "↗",
    (1, 0): "→",
    (1, 1): "↘",
    (0, 1): "↓",
    (-1, 1): "↙",
    (-1, 0): "←",
    (-1, -1): "↖",
}

# The name of a street with blocks of the map in view, and of any other, and what ties each of
# them to its street. They are of a colour that nothing else on the map has, or a
# lighter piece of a street would be one that somebody chose.
NAMES = "#c4b8d8", "#7f7594"
TIES = "#ac9dc7", "#6a6180"

# An access point that is heard at a scan, where the map has it heard best: whether that is one
# place, or all along where it was heard. The stronger it is the lighter, between these.
PINNED, LOOSE = "▲", "△"
HEARD = f"{PINNED} APs heard"
FAINT_DBM, LOUD_DBM = -90.0, -55.0
# The levels that the bars of the channels go from and to, how many lines they take at the least
# and at the most, and how many networks are listed under them.
QUIET_DBM, NEAR_DBM = -100.0, -40.0
LINES_LEAST, LINES_MOST = 3, 6
HEARD_MOST = 12
# A channel that was listened to with nothing on it, and one that nobody listened to.
SILENT, UNSWEPT = "─", "?"
UNKNOWN = "+"  # a network that the map does not have
# A scan that somebody flagged as the run went on.
FLAG, FLAG_INK = "■", "#ffe08a"
# With the other block an answer could be on, the ones that say the answer and that say the other.
SAYS_ONE, SAYS_OTHER = PINNED + LOOSE, "▼▽"
ROSE = "#f07ac0"
# The least of a similarity that a network has to make a difference of to be said to say either,
# and how many of them there are at the most.
SAYS_LEAST, SAYS_MOST = 0.005, 12
# What there is behind a cell for each access point that the map has there, and the most.
GLOW, GLOWS = 0.05, 0.3


class State(NamedTuple):
    """What a run had to say at a scan: in a word, in a colour, and by a mark on a line."""

    word: str
    ink: str
    mark: str


PLACED = State("placed", MINT, "━")
UNSURE = State("uncertain", AMBER, "╍")
# In doubt as well: by the GPS of the third outing it is wrong more often than an uncertain one.
HELD = State("held", AMBER, "╍")
WEAK = State("too weak", GREY, "─")
NOWHERE = State("not on the map", GREY, "─")
BLOCKED = State("radio blocked", GREY, "·")
WRONG = State("wrong", CORAL, "x")
TO_COME = State("to come", RULE, "┈")
FIRST = State("first scan", MUTED, "·")
# A scan that the log of a run has no answer for, where it is its log that they are taken from.
UNSAID = State("not in the log", GREY, "·")

# What there is of a run while its first scan is waited for.
NOT_YET = Moment(LogRecord(event=""))


def state_of(moment: Moment) -> State:
    """What the run had to say at a scan."""
    if moment is NOT_YET:
        return FIRST
    if moment.blocked:
        return BLOCKED
    if moment.unsaid:
        return UNSAID
    if moment.shown is None:
        return NOWHERE if moment.found is None else WEAK
    if moment.found is None:
        return HELD
    return UNSURE if moment.shown.uncertain else PLACED


def trouble(moment: Moment, gps: bool) -> str | None:
    """What there is to go and look at in a scan, or None.

    By the GPS, what the report counts as wrong. Without one nothing says that an answer
    is wrong, and what there is to look at is where the run itself had doubts: an answer
    that is uncertain, one that is held, or none.
    """
    if moment is NOT_YET:
        return None
    if moment.blocked:
        return BLOCKED.word
    if moment.unsaid:
        return UNSAID.word
    if gps:
        return moment.wrong
    if moment.shown is None:
        return NOWHERE.word
    if moment.found is None:
        return HELD.word
    return UNSURE.word if moment.shown.uncertain else None


def _seen(moment: Moment, gps: bool) -> State:
    """What a scan is where there is a mark or a bar for it, and what is wrong comes first."""
    return WRONG if gps and moment.wrong else state_of(moment)


def _looked_at(moments: Sequence[Moment], gps: bool) -> tuple[State, float | None]:
    """What a few scans in a row come to: what most of them were, and how far off.

    By the GPS, how far from it their answers were, as a share of `FAR_M`. Without one, how
    well they matched, as a share of `ALIKE`.
    """
    states = Counter(_seen(one, gps) for one in moments)
    if gps:
        off = [
            one.compared.off_m
            for one in moments
            if isinstance(one.compared, Compared) and one.compared.off_m is not None
        ]
        height = mean(off) / FAR_M if off else None
    else:
        scores = [one.found.score for one in moments if one.found is not None]
        height = mean(scores) / ALIKE if scores else None
    return states.most_common(1)[0][0], height


class Tape:
    """A run, one scan after another, as far as there is of it.

    From its log (`Recorded`), or going on (`Live`). What is drawn of either is drawn of this.
    """

    live = False
    itself = False  # whether the walk is in the map too, and was left out of it

    def __init__(self, run: LiveRun, title: str, gps: bool) -> None:
        self.run = run
        self.title = title
        self.gps = gps  # whether there is one that went along
        # The lines of the blocks that a band is laid along. The pace has them already.
        self.lines = stretch_lines(run.fingerprints) if run.pace is None else run.pace.lines
        self.moments: list[Moment] = []
        # The scans that somebody flagged as the run went on, by where they are among them.
        self.flags: set[int] = set()
        # When each scan was, in seconds, the ones to come among them where those are known.
        self.at: list[float] = []
        # How far off the answers given on the map had been on average, as of each scan that
        # the GPS has said something of.
        self.averages: list[float | None] = []
        self._off, self._given = 0.0, 0
        self._looks: dict[tuple[int, int, bool], tuple[State, float | None]] = {}
        self._alike: tuple[InView, dict[Tenth, float]] | None = None
        # The frequencies of `channels`, and how many of the scans those are from.
        self._mapped_on = {
            network.frequency
            for one in run.fingerprints
            for network in one.networks
            if network.frequency is not None
        }
        self._heard_of = 0
        self._apart: tuple[InView, Location, Apart | None] | None = None

    @property
    def total(self) -> int:
        """How many scans there are, the ones to come among them where those are known."""
        return len(self.at)

    @property
    def done(self) -> bool:
        """Whether all of what there is has been worked out."""
        return len(self.moments) == self.total

    @property
    def notice(self) -> str:
        """What there is to say of the run and not of a scan of it."""
        return ""

    def _average(self, against: Compared | str | None) -> None:
        """Take one more answer into how far off they are."""
        if isinstance(against, Compared) and against.on_map and against.off_m is not None:
            self._off += against.off_m
            self._given += 1
        self.averages.append(self._off / self._given if self._given else None)

    def every(self, index: int) -> tuple[float, float] | None:
        """How many seconds there were between one scan and the next, as of a scan: over the last
        `RATE_S`, or since the one before if that was longer ago, and what is usual in the run.

        A radio that was blocked scanned nothing, and there is none to say of the first scan.
        """
        if self.moments[index].blocked:
            return None
        when = [
            at
            for at, one in zip(self.at, self.moments[: index + 1], strict=False)
            if not one.blocked
        ]
        gaps = [after - before for before, after in pairwise(when)]
        if not gaps or gaps[-1] < 0:
            return None
        # A log has whole seconds, so two scans can be at the same one, and what is usual is taken
        # of stretches as long as the last and not of the gaps. A clock set back is in none.
        stretches: list[tuple[int, float]] = [(0, 0.0)]
        for gap in reversed([gap for gap in gaps if gap >= 0]):
            many, seconds = stretches[-1]
            if many and seconds + gap > RATE_S:
                stretches.append((1, gap))
            else:
                stretches[-1] = (many + 1, seconds + gap)
        lately, *_ = each = [seconds / many for many, seconds in stretches]
        return (lately, median(each)) if lately else None

    @property
    def ways(self) -> Ways | Underway | None:
        """What can be chosen of it, as it is: how a log is worked out, or how a run that is
        going on scans and is worked out."""
        return None

    def run_of(self, index: int) -> LiveRun:
        """The run that gave the answer of a scan."""
        return self.run

    def average(self, index: int) -> float | None:
        """How far off the answers given on the map had been on average, as of a scan."""
        return self.averages[min(index, len(self.averages) - 1)] if self.averages else None

    def settled(self, gps: bool) -> int:
        """How many scans there is nothing more to come of, by the GPS or without it."""
        return len(self.moments)

    def look(self, first: int, last: int, gps: bool) -> tuple[State, float | None]:
        """What the scans from one to another come to, the ones there are of them (`_looked_at`).

        Kept once it is not going to change, since every drawing of the whole run asks again.
        """
        some = self.moments[first:last]
        if not some:
            return TO_COME, None
        if last > self.settled(gps):
            return _looked_at(some, gps)
        asked = first, last, gps
        if asked not in self._looks:
            self._looks[asked] = _looked_at(some, gps)
        return self._looks[asked]

    def alike(self, index: int) -> Mapping[Tenth, float]:
        """How alike a scan, by itself, and what the map heard around each tenth of each block
        are (`LiveRun.alike`). Nothing at a cycle without a scan.

        It is as much work as matching the scan was, so it is done for the one that is looked
        at, and kept until that is another.
        """
        look = self.moments[index].look
        if look is None:
            return {}
        if self._alike is None or self._alike[0] is not look:
            best: dict[Tenth, float] = {}
            run = self.run_of(index)
            for one, score in zip(run.fingerprints, run.alike(look), strict=True):
                where = one.place.key, tenth(one.place.fraction)
                best[where] = max(best.get(where, 0.0), score)
            self._alike = look, best
        return self._alike[1]

    def apart(self, index: int) -> Apart | None:
        """The block a scan was put on and the other it could be, and what tells them apart.

        The other is the one the run names, in doubt or not, and with none named the next most
        like the scan (`LiveRun.tell_apart`). None with no answer or no scan. It is kept as
        `alike` is.
        """
        moment = self.moments[index]
        look, shown = moment.look, moment.shown
        if look is None or shown is None:
            return None
        if self._apart is None or self._apart[0] is not look or self._apart[1] is not shown:
            named = shown.alternative or shown.alone
            other = None if named is None else named.key
            found = self.run_of(index).tell_apart(look, shown.place.key, other)
            if found is not None and named is not None:
                found = replace(found, other=replace(found.other, place=named))
            self._apart = look, shown, found
        return self._apart[2]

    def spread(self, width: int) -> int:
        """How many scans a line of so many cells is for."""
        return self.total

    def next_trouble(self, index: int, gps: bool) -> int | None:
        """The first scan after one where something goes wrong, or goes wrong otherwise."""
        before = trouble(self.moments[index], gps)
        for at in range(index + 1, len(self.moments)):
            now = trouble(self.moments[at], gps)
            if now is not None and now != before:
                return at
            before = now
        return None

    def last_trouble(self, index: int, gps: bool) -> int | None:
        """The last scan before one where something went wrong, or went wrong otherwise."""
        for at in range(index - 1, -1, -1):
            now = trouble(self.moments[at], gps)
            if now is not None and (at == 0 or now != trouble(self.moments[at - 1], gps)):
                return at
        return None

    def swept_ago(self, index: int) -> dict[int, float]:
        """How long before a scan each frequency was last listened to, in seconds, for as long
        as what was heard then fills in the scans after it (`LastHeard`)."""
        ago: dict[int, float] = {}
        for at in range(index, -1, -1):
            since = self.at[index] - self.at[at]
            if since > FILL_WITHIN.total_seconds():
                break
            for frequency in self.moments[at].scan.swept or ():
                ago.setdefault(frequency, since)
        return ago

    @property
    def channels(self) -> list[int]:
        """The frequencies there is a place for: the ones the map has networks on, and the ones
        that the run has heard one on."""
        known = self._mapped_on | {
            network.frequency
            for one in self.moments[self._heard_of :]
            for network in one.look or ()
            if network.frequency is not None
        }
        self._mapped_on, self._heard_of = known, len(self.moments)
        return sorted(known)

    def next_flag(self, index: int) -> int | None:
        """The first scan flagged after one."""
        return min((at for at in self.flags if at > index), default=None)

    def last_flag(self, index: int) -> int | None:
        """The last scan flagged before one."""
        return max((at for at in self.flags if at < index), default=None)

    def unanswered_s(self, index: int) -> float | None:
        """How long before a scan the last one was that gave an answer the run went by, in
        seconds, or None when none had. It is nought at a scan that gives one.
        """
        for at in range(index, -1, -1):
            if self.moments[at].found is not None and self.moments[at].shown is not None:
                return max(self.at[index] - self.at[at], 0.0)
        return None

    def lately(self, index: int) -> range:
        """The scans of the last while before one, and that one."""
        return range(bisect_left(self.at, self.at[index] - TRAIL_S), index + 1)

    def by_gps(self, index: int, now: bool) -> list[tuple[float, Place | None]]:
        """Where the GPS was in the last while before a scan, and when, and at the end where it
        was at the scan. Or where it is `now`, of a run that goes on."""
        return [(self.at[at], _where_the_gps_was(self.moments[at])) for at in self.lately(index)]

    def told_of(self, index: int, now: bool) -> int:
        """Which scan it is that the GPS has something to say of, at one of them."""
        return index


class Recorded(Tape):
    """A run from its log, as far as it has been worked out, and the rest of it to come."""

    def __init__(self, rerun: Rerun, title: str) -> None:
        super().__init__(rerun.run, title, rerun.beside is not None)
        self.rerun = rerun
        # The same walk in each of the ways it has been gone through, and the first of them.
        self.first: Recorded = self
        self._tried: dict[Ways | AsRecorded, Recorded] = {rerun.ways: self}
        self.itself = bool(rerun.itself)
        self._coming = rerun.moments()
        self.flags |= rerun.flagged  # known from the start, as when they were is
        # When they were is known of all of them from the start.
        for one in rerun.cycles:
            before = self.at[-1] if self.at else 0.0
            self.at.append(before if one.time is None else one.time.timestamp())

    @property
    def ways(self) -> Ways | AsRecorded:
        return self.rerun.ways

    def run_of(self, index: int) -> LiveRun:
        """The run that worked out the answer of a scan, which is another from each scan that its
        log has it going about them otherwise at, where it is gone through by its log."""
        return self.rerun.run_of(index)

    def work(self, until: float, clock: Callable[[], float]) -> None:
        """Work out what comes next until a time, and one scan at the least."""
        for moment in self._coming:
            self.moments.append(moment)
            self._average(moment.compared)
            if clock() >= until:
                return

    def again(self, ways: Ways | AsRecorded) -> Recorded:
        """The same walk gone through in some way, as far as it was if it has been before."""
        other = self._tried.get(ways)
        if other is None:
            # From the first, whichever it is asked of. What a run said is gone through on the map
            # as it was then, and what is worked out would be on that one too, or on the whole of
            # it, by where somebody had come from.
            other = Recorded(self.first.rerun.again(ways), self.title)
            other.first, other._tried = self.first, self._tried
            self._tried[ways] = other
        if not other.moments:
            other.work(0.0, lambda: 0.0)  # a scan, since there is always one that is looked at
        return other


@dataclass(frozen=True)
class Underway:
    """What can be chosen of a run that is going on, each as the option of the command has it:
    how it scans (`Scanning`), and how it goes about its answers from then on (`Ways`).

    `travel` is the word for how somebody goes, or `AUTO`, and `most` how fast at the most, in
    metres a second (`--max-speed`), or None for as fast as going that way is taken for.
    Whether it matches by the signal is as the run began, and is not chosen: that goes by what
    the whole run has learned of the card (`Calibration`).
    """

    sweep: str = "busy"
    interval: float | None = None
    voice: bool = True
    travel: str = "foot"
    most: float | None = None
    paced: bool = True
    along: str = "levels"
    by_rarity: bool = True
    sequence: str = "tie"
    by_signal: bool = False

    @classmethod
    def of(cls, scanning: Scanning, ways: Ways) -> Underway:
        """How a run scans and how it goes about its answers, as they are chosen here."""
        travel, most = ways.travel, None
        name = AUTO if travel is None else travel_name(travel)
        assert name is not None  # a way of going that the command has a word for
        if travel is not None and ways.paced and travel != TRAVELS[name]:
            most = travel.max_speed_ms
        return cls(
            scanning.sweep,
            scanning.interval,
            scanning.voice,
            name,
            most,
            ways.paced,
            ways.along,
            ways.by_rarity,
            ways.sequence,
            ways.by_signal,
        )

    @property
    def scanning(self) -> Scanning:
        return Scanning(self.sweep, self.interval, self.voice)

    @property
    def ways(self) -> Ways:
        travel = None
        if self.travel != AUTO:
            travel = TRAVELS[self.travel]
            if self.most is not None:
                travel = replace(travel, max_speed_ms=self.most)
        return Ways(travel, self.paced, self.sequence, self.by_signal, self.by_rarity, self.along)

    @property
    def at_most(self) -> float | None:
        """How fast somebody goes at the most, in metres a second, or None where there is no
        most: it is the pace that is kept under one, and a run that works out how somebody
        goes has the one that goes with it."""
        if not self.paced or self.travel == AUTO:
            return None
        return TRAVELS[self.travel].max_speed_ms if self.most is None else self.most

    def having(self, field: str, value: Any) -> Underway:
        """The same but for one thing, and for what goes with it: another way of going has its
        own most, and with no pace kept to there is none, as the command has it."""
        if field == "most":
            return replace(self, most=None if value == TRAVELS[self.travel].max_speed_ms else value)
        changed: dict[str, Any] = {field: value}
        if field in ("travel", "paced"):
            changed["most"] = None
        return replace(self, **changed)


class Setting(NamedTuple):
    """One of the things that can be chosen of a run, as the options of the command have it."""

    name: str
    flag: str
    field: str  # of `Ways` or `Underway`
    values: Sequence[tuple[str, object]]  # each as it is written, the one by default first
    group: str = WORKED_OUT

    def at(self, ways: Ways | Underway) -> int | None:
        """Which of the values it has, or None where there is nothing for it to have."""
        if self.field == RECORDED:
            return 0  # it is some ways that they are worked out in
        most = isinstance(ways, Underway) and self.field == "most"
        has = ways.at_most if most else getattr(ways, self.field)
        return next((at for at, (_, value) in enumerate(self.values) if value == has), None)

    def put(self, ways: Ways | Underway, value: Any) -> Ways | Underway:
        """The same ways with another of its values."""
        if isinstance(ways, Underway):
            return ways.having(self.field, value)
        changed: dict[str, Any] = {self.field: value}
        return replace(ways, **changed)


def _worked_out(travels: Sequence[tuple[str, object]]) -> list[Setting]:
    """What can be chosen of how a run goes about its answers, with the ways of going there are."""
    return [
        Setting("Travel", "--travel", "travel", travels),
        Setting("Walking pace", "--no-walking-pace", "paced", [("on", True), ("off", False)]),
        Setting("Along", "--along", "along", [("levels", "levels"), ("matches", "matches")]),
        Setting("Match", "--match", "by_signal", [("networks", False), ("signal", True)]),
        Setting("Weigh", "--weigh", "by_rarity", [("rarity", True), ("alike", False)]),
        Setting("Sequence", "--sequence", "sequence", [("tie", "tie"), ("path", "path")]),
    ]


def settings_of(tape: Tape, ways: Ways | Underway | None = None) -> list[Setting]:
    """What can be chosen of a run. Of one gone through again, how it is worked out, where
    `--max-speed` is kept as it was given, or as it is in the `ways` that are being chosen, and
    whether it is worked out at all where its log has the answers that it gave. Of one that is
    going on, how it scans, and how it is worked out from the next scan on: but for whether it
    matches by the signal, and with how fast at the most on a line of its own."""
    if isinstance(tape, Recorded):
        # Of the ways that are being chosen, and with none told apart in them, of the first.
        both = (one.travel for one in (ways, tape.first.ways) if isinstance(one, Ways))
        given, travels = next((one for one in both if one is not None), ON_FOOT), TRAVELS
        if given not in TRAVELS.values():
            most = given.max_speed_ms
            travels = {name: replace(one, max_speed_ms=most) for name, one in TRAVELS.items()}
        settings = _worked_out([*travels.items(), ("auto", None)])
        if tape.rerun.unrecorded is None:
            values = [("worked out", False), ("as recorded", True)]
            settings.insert(0, Setting("Answers", "--as-recorded", RECORDED, values))
        return settings
    assert isinstance(tape, Live)
    every = {*INTERVALS, *([] if tape.asked is None else [tape.asked])}
    seconds = [(f"{one:g}", one) for one in sorted(every)]
    voice = [("on", True), ("off", False)] if tape.speaks else [("none", False)]
    own = [one.max_speed_ms for one in TRAVELS.values()]
    fast = sorted({*MOSTS, *own, *([] if tape.fastest is None else [tape.fastest])})
    travel, *rest = _worked_out([*((name, name) for name in TRAVELS), (AUTO, AUTO)])
    every_one = [
        Setting("Sweep", "--sweep", "sweep", [("busy", "busy"), ("all", "all")], SCANS),
        Setting("Interval, seconds", "--interval", "interval", [("auto", None), *seconds], SCANS),
        Setting("Voice", "--voice none", "voice", voice, SCANS),
        travel,
        # Said beside the options once they are all said, as of a run gone through again.
        Setting("Max speed, m/s", "", "most", [(f"{one:g}", one) for one in fast]),
        *(one for one in rest if one.field != "by_signal"),
    ]
    return [one for one in every_one if one.group in tape.groups]


def as_options(tape: Tape, ways: Ways | Underway | AsRecorded) -> str:
    """Some ways of going about it as they are asked for on the command line."""
    if isinstance(ways, AsRecorded):
        return "--as-recorded"
    said = []
    for one in settings_of(tape, ways):
        at = one.at(ways)
        if at is None or not one.flag:
            continue
        word, _ = one.values[at]
        if word in ("off", "none"):
            said.append(one.flag)
        elif at:
            said.append(f"{one.flag} {word}")
    run = ways.ways if isinstance(ways, Underway) else ways
    if isinstance(ways, Underway) and ways.by_signal:
        said.append("--match signal")
    if run.travel is not None and run.travel not in TRAVELS.values():
        said.append(f"--max-speed {run.travel.max_speed_ms:g}")
    return " ".join(said)


class Live(Tape):
    """A run that is going on: each cycle as it ends, and what the GPS says of it once it can.

    Where the GPS was at a scan is known when a position from after it has arrived, a second or
    two later (`LiveCheck`). Until then what is said of the last scan is of the one before it,
    with its time, since a figure that came and went at every scan could not be read.

    `told` is what the run has printed since the terminal was taken from it, which grows, and
    `late_s` how long it may go without a scan before it is said that none comes. `keep` writes
    in the log that the scan of a cycle was flagged, and there is none without a log. `scanning`
    is how it is asked to scan, and `change` asks for another way and says what comes of it.
    `ways` are how it goes about its answers, and `go_by` has it go about them otherwise from
    the next scan on: it gives the run that does, which the scans from there on are asked of,
    or says with a `RunCheckError` why there is none.
    """

    live = True

    def __init__(
        self,
        run: LiveRun,
        title: str,
        beside: LiveCheck | None = None,
        *,
        now: float = 0.0,
        told: Sequence[str] = (),
        late_s: Callable[[], float] = lambda: LATE_S,
        keep: Callable[[int], object] | None = None,
        scanning: Scanning | None = None,
        change: Callable[[Scanning], str] | None = None,
        ways: Ways | None = None,
        go_by: Callable[[Ways], LiveRun] | None = None,
    ) -> None:
        super().__init__(run, title, beside is not None)
        self.beside = beside
        self.began = self.now = now
        self.moments, self.at = [NOT_YET], [now]
        self._told, self._read, self._stays = told, 0, now
        self._late_s = late_s
        self.keep = keep
        self._change, self._go_by = change, go_by
        # What there is to choose of it. How it goes about its answers is chosen where the
        # command has a word for how somebody goes, and so a line to say it on.
        said = ways is not None and (ways.travel is None or travel_name(ways.travel) is not None)
        scans, works = scanning is not None and change is not None, said and go_by is not None
        self.groups = (*([SCANS] if scans else []), *([WORKED_OUT] if works else []))
        self._scanning = Scanning() if scanning is None else scanning
        self._ways = ways if ways is not None and works else Ways()
        # The interval that was asked for to begin with, how fast at the most where that was
        # said, and whether there is a voice at all.
        self.asked = None if scanning is None else scanning.interval
        self.fastest = Underway.of(self._scanning, self._ways).most
        self.speaks = scanning is not None and scanning.voice
        # Which run gave the answers from each scan on.
        self._runs: list[tuple[int, LiveRun]] = [(0, run)]

    @property
    def ways(self) -> Underway | None:
        return Underway.of(self._scanning, self._ways) if self.groups else None

    @property
    def since(self) -> int:
        """The first scan that the run went about as it does now."""
        return self._runs[-1][0]

    def run_of(self, index: int) -> LiveRun:
        """The run that gave the answer of a scan, which is another from each scan that it was
        had to go about its answers otherwise at."""
        return next(run for first, run in reversed(self._runs) if first <= index)

    def change(self, to: Underway) -> str:
        """Have it scan in another way, or go about its answers in another, from the next scan
        on, and say what comes of that."""
        said = []
        if self._go_by is not None and to.ways != Underway.of(self._scanning, self._ways).ways:
            try:
                self.run = self._go_by(to.ways)
            except RunCheckError as exc:
                said.append(f"It cannot be worked out like that: {exc}.")
            else:
                self._ways = to.ways
                self._runs.append((0 if self.moments[0] is NOT_YET else self.total, self.run))
                said.append("It is worked out like that from the next scan on.")
        if self._change is not None and to.scanning != self._scanning:
            self._scanning = to.scanning
            said.append(self._change(to.scanning))
        return " ".join(said)

    def add(self, moment: Moment, now: float) -> None:
        """Take in a cycle of the run, as it ends."""
        if self.moments[0] is NOT_YET:
            self.moments, self.at = [], []
            self._heard_of = 0
            self._looks.clear()
        self.moments.append(moment)
        self.at.append(now)

    def flag(self, index: int) -> str:
        """Write in the log that somebody wants to come back to a scan, and say what came of it.

        It is on the screen once it is in the log, and not before: it is for afterwards.
        """
        cycle = self.moments[index].scan.cycle
        if self.keep is None:
            return "There is no log to flag a scan in. --log FILE keeps one."
        if self.moments[index] is NOT_YET or cycle is None:
            return "There is no scan to flag yet."
        if index in self.flags:
            return f"Scan {index + 1} is flagged already."
        self.keep(cycle)
        self.flags.add(index)
        return f"Scan {index + 1} is flagged in the log, to come back to."

    def catch_up(self, now: float) -> None:
        """Bring it up to a time: what the GPS has said by then, and what was printed."""
        self.now = now
        # Each of them in its turn: two that come together would be one that nobody saw.
        if now >= self._stays and len(self._told) > self._read:
            self._read, self._stays = self._read + 1, now + SAID_S
        if self.beside is None:
            return
        self.beside.look(now)
        for at in range(len(self.averages), len(self.beside.compared)):
            against = self.beside.compared[at]
            self.moments[at] = replace(self.moments[at], compared=against)
            self._average(against)

    @property
    def news(self) -> tuple[object, ...]:
        """What is on the screen of it. There is something new to draw when this is another."""
        fix = None if self.beside is None else self.beside.here
        return (
            None if self.moments[0] is NOT_YET else self.total,
            len(self.averages),
            None if fix is None else fix.time,
            self.silence,
            int(self.ago_s),
            self.notice,
        )

    @property
    def notice(self) -> str:
        """What the run printed, a line at a time, for a while each."""
        return self._told[self._read - 1] if self._read and self.now < self._stays else ""

    @property
    def ago_s(self) -> float:
        """How long ago the last cycle ended, or since the run began while none has."""
        return max(self.now - self.at[-1], 0.0)

    @property
    def late(self) -> bool:
        """Whether that is longer than a cycle takes."""
        return self.ago_s >= self._late_s()

    @property
    def silence(self) -> str | None:
        """What there is instead of where the GPS is now, or None when it says where."""
        if self.beside is None or self.beside.here is not None:
            return None
        if not self.beside.gps.fixes:
            return "no position yet"
        return f"quiet for {self.beside.quiet_s:.0f} s"

    def settled(self, gps: bool) -> int:
        """How many scans there is nothing more to come of, by the GPS or without it."""
        return len(self.averages) if gps else len(self.moments)

    def spread(self, width: int) -> int:
        """How many scans a line of so many cells is for: one to a cell for as long as they fit,
        and then two, so that what is on it stays where it is from one scan to the next."""
        return width * ceil(self.total / width)

    def by_gps(self, index: int, now: bool) -> list[tuple[float, Place | None]]:
        """Where the GPS was in the last while before a scan, and when, and at the end where it
        was at the scan. Or where it is `now`, of a run that goes on."""
        went = super().by_gps(index, now)
        if not now or self.beside is None:
            return went
        # What waits to be said of the last scans is no hole in where it went.
        said = went[: max(len(self.averages) - self.lately(index).start, 0)]
        fix = self.beside.here
        return [*said, (self.now, None if fix is None else (fix.lat, fix.lon))]

    def told_of(self, index: int, now: bool) -> int:
        """Which scan it is that the GPS has something to say of, at one of them.

        While it goes on, that is the last one that it has said something of, unless nothing
        more is coming from it.
        """
        said = len(self.averages)
        waits = now and index >= said > 0 and self.silence is None
        return said - 1 if waits else index


@dataclass
class View:
    """What somebody has asked to see of a run: which scan, how, and what comes next."""

    index: int = 0
    # Where they asked to go, while the run is not worked out that far, and whether they
    # are waiting for the next thing to go wrong in it.
    goal: int | None = None
    seeking: bool = False
    # Whether the next scan comes by itself. In a run that goes on that is at the last one
    # there is, where whoever gets there goes on with it.
    playing: bool = False
    speed: float = 1.0
    due: float = field(default=0.0, compare=False)  # when the next scan is, played
    zoom: float = 1.0
    table: bool = False
    gps: bool = False  # only where there is one
    matches: bool = False  # what else the scan is like, instead of where the run has been
    names: bool = True  # of the streets
    access: bool = False  # the access points, where each is heard best
    other: bool = False  # the other block an answer could be on, and what says which
    radio: bool = False  # what is heard on each channel, instead of the readings
    help: bool = False
    # An answer to the last key, until the next one, or until so long in a run that goes on.
    said: str = ""
    until: float = field(default=0.0, compare=False)
    full: bool = False  # the map alone, with nothing beside it or under it
    # The ways of going about it that are being chosen, while they are, and which is pointed at.
    ways: Ways | Underway | AsRecorded | None = None
    chosen: int = 0
    wanted: Ways | AsRecorded | None = None  # and the ones to go through the walk again in
    rate: bool = False  # how often there is a scan, among the readings
    bars: bool = True  # over the line of the run, how far off it was or how well it matched
    jump: str | None = None  # scan number being typed, one-based

    def go(self, to: int, tape: Tape) -> None:
        """Go to a scan, or as near it as there is yet, and on from there."""
        self.seeking = False
        self.goal = min(max(to, 0), tape.total - 1)
        self.settle(tape)

    def settle(self, tape: Tape) -> None:
        """Get on with where somebody asked to go, now that there is more of the run."""
        if self.goal is not None:
            self.index = min(self.goal, len(tape.moments) - 1)
            if self.index == self.goal:
                self.goal = None
            self.playing = tape.live and self.index == tape.total - 1
        if self.seeking:
            found = tape.next_trouble(self.index, self.gps)
            if found is not None:
                self.index = found
                self.playing = tape.live and found == tape.total - 1
            if found is not None or tape.done:
                self.seeking = False
                self.said = "" if found is not None else "Nothing else goes wrong after this scan."

    def start(self, tape: Tape, now: float) -> None:
        """Have the next scan be as long after this one as it was, by the speed."""
        self.due = now + _gap(tape, self.index) / self.speed

    def play(self, tape: Tape, now: float) -> None:
        """Go on to the scan that is due by now, when it is playing."""
        if tape.live:
            self.index = tape.total - 1 if self.playing else self.index
            self.said = self.said if now < self.until else ""
            return
        while self.playing and now >= self.due:
            if self.index + 1 >= tape.total:
                self.playing = False
            elif self.index + 1 >= len(tape.moments):
                self.due = now  # it waits for the run
                return
            else:
                self.index += 1
                since = self.due if now - self.due < BEHIND_S else now
                self.due = since + _gap(tape, self.index) / self.speed


def _gap(tape: Tape, index: int) -> float:
    """How long it was from one scan to the next, or as long of it as is waited for."""
    if index + 1 >= tape.total:
        return 0.0
    return min(max(tape.at[index + 1] - tape.at[index], 0.0), GAP_S)


def _no_most(ways: Ways | Underway) -> str:
    """Why there is no choosing how fast somebody goes at the most (`Underway.at_most`)."""
    if isinstance(ways, Underway) and ways.travel == AUTO:
        return "It works out how you go, and how fast at the most with that."
    return "It keeps to no pace, so there is no speed to keep it under."


def _at_this_scan(tape: Tape, view: View) -> Ways | Underway:
    """The ways that are being chosen, or, of a run that is taken as its log has it, the ones
    that it had at the scan that is looked at."""
    assert view.ways is not None
    if isinstance(view.ways, AsRecorded):
        assert isinstance(tape, Recorded)
        return tape.rerun.went_by(view.index)[1]
    return view.ways


def _chosen(key: str, view: View, tape: Tape) -> bool:
    """Do what a key does while something of the run is being chosen, if it is one of those.

    From a run as its log has it, any other way is one to work it out in, and the rest of them
    are the ones that it had at this scan."""
    assert view.ways is not None
    ways = _at_this_scan(tape, view)
    settings = settings_of(tape, ways)
    if key in ("up", "down"):
        view.chosen = (view.chosen + (1 if key == "down" else -1)) % len(settings)
    elif key in ("left", "right"):
        one = settings[view.chosen]
        at = one.at(ways)
        if one.field == RECORDED:
            view.ways = ways if isinstance(view.ways, AsRecorded) else AsRecorded()
        elif at is None:
            view.said = _no_most(ways)
        else:
            _, value = one.values[(at + (1 if key == "right" else -1)) % len(one.values)]
            view.ways = one.put(ways, value)
    elif key == "enter" and view.ways != tape.ways:
        if isinstance(tape, Live) and isinstance(view.ways, Underway):
            view.said = tape.change(view.ways)
        elif isinstance(view.ways, Ways | AsRecorded):
            view.wanted = view.ways
    elif key == "enter":
        pass
    elif key == "escape":
        view.ways = None
    else:
        return False
    return True


def press(key: str, view: View, tape: Tape, now: float) -> bool:
    """Do what a key asks for, and say whether to go on."""
    if key == "q" and (not tape.live or view.said == SURE):
        return False
    view.said, view.until = "", now + SAID_S
    if key == "q":
        view.said, view.help, view.jump = SURE, False, None
        return True
    if view.help:
        view.help = key not in ("?", "escape", "space", "enter")
        return True
    if view.jump is not None:
        if key == "enter":
            to = int(view.jump or "0")
            if 1 <= to <= tape.total:
                view.go(to - 1, tape)
            else:
                view.said = f"Enter a scan from 1 to {tape.total}."
            view.jump = None
        elif key == "escape":
            view.jump = None
        elif key in ("\x7f", "\b"):
            view.jump = view.jump[:-1]
        elif key.isascii() and key.isdecimal() and len(view.jump) < 12:
            view.jump += key
        return True
    if view.ways is not None and _chosen(key, view, tape):
        return True
    if key in ("o", "r", "i", "f", "tab", "t", ","):
        # Each has something else in the place of the settings, or closes them.
        was_open, view.ways = view.ways is not None, None
    else:
        was_open = False
    if key in ("j", "J"):
        view.jump = ""
        view.playing = view.playing and tape.live
    elif key == "f":
        # The table has the panel's place as well, so from there it is the map that is asked for.
        view.full, view.table = view.table or not view.full, False
    elif key == "b":
        # With the map alone there is no line of the run for them to be over.
        view.bars, view.full = view.full or not view.bars, False
    elif key in STEPS:
        # From where it is going, so that a key held down gets somewhere.
        view.go((view.index if view.goal is None else view.goal) + STEPS[key], tape)
    elif key == "home":
        view.go(0, tape)
    elif key == "end":
        view.go(tape.total - 1, tape)
    elif key == "n":
        view.go(view.index, tape)
        view.seeking = True
        view.settle(tape)
    elif key == "p":
        found = tape.last_trouble(view.index, view.gps)
        view.go(view.index if found is None else found, tape)
        view.said = "Nothing goes wrong before this scan." if found is None else ""
    elif key == "space":
        playing, last = not view.playing, tape.total - 1
        # From the last scan it is played from the first again, and a run that is going on is
        # gone back to where it is by now.
        again = last if tape.live else 0 if view.index == last else view.index
        view.go(again if playing else view.index, tape)
        view.playing = playing
    elif key in ("+", "=", "-") and not tape.live:
        at = SPEEDS.index(view.speed) + (-1 if key == "-" else 1)
        view.speed = SPEEDS[min(max(at, 0), len(SPEEDS) - 1)]
    elif key in ("tab", "t"):
        view.table, view.full = not view.table, False
    elif key in ("z", "Z"):
        at = ZOOMS.index(view.zoom) + (1 if key == "z" else -1)
        # Past the last one, either way, there is the whole map again.
        view.zoom = ZOOMS[at] if 0 <= at < len(ZOOMS) else 1.0
    elif key == "c":
        # From the table it is asked for on the map, whether it was there before or not.
        view.matches, view.table = view.table or not view.matches, False
    elif key == "s":
        view.names, view.table = view.table or not view.names, False
    elif key == "a":
        view.access, view.table = view.table or not view.access, False
    elif key == "o":
        view.other, view.table = view.full or view.table or not view.other, False
        view.radio = False  # which has the same place in the panel
        view.full = False
    elif key == "r":
        view.radio, view.table = view.full or view.table or not view.radio, False
        view.other = view.full = False
    elif key == "," and tape.ways is not None:
        view.ways = None if was_open else tape.ways
        view.chosen = min(view.chosen, len(settings_of(tape)) - 1)
        view.full = view.table = view.other = view.radio = False
    elif key == ",":
        view.said = "How a run goes about it is chosen before it starts, or of its log afterwards."
    elif key == "i":
        # Among the readings, so from anything that is in their place it is asked for.
        away = view.full or view.table or view.other or view.radio or was_open
        view.rate = away or not view.rate
        view.full = view.table = view.other = view.radio = False
    elif key == "m" and isinstance(tape, Live):
        view.said = tape.flag(view.index)
    elif key in ("m", "M"):
        found = tape.next_flag(view.index) if key == "m" else tape.last_flag(view.index)
        if found is None:
            view.said = f"No scan {'after' if key == 'm' else 'before'} this one is flagged."
        else:
            view.go(found, tape)
    elif key == "g" and tape.gps:
        view.gps = not view.gps
    elif key == "?":
        # What is played waits, and a run that is going on does not.
        view.help, view.playing = True, view.playing and tape.live
    view.start(tape, now)
    return True


# --- The map, in dots -----------------------------------------------------------


class Box(NamedTuple):
    """A part of the screen, in cells."""

    x: int
    y: int
    width: int
    height: int


Dot = tuple[int, int]
# A cell of it: what is drawn in it, and which of its eight dots are.
Drawn = dict[Dot, tuple[int, int]]
# And what is under it: what most of the cell is, what the rest of it is, and the character that
# has the rest where it goes.
Ground = dict[Dot, tuple[int, int, str]]


class Dots:
    """Lines in the dots of braille, two across a cell and four down it.

    A cell has one colour, so where two lines are in one it has the dots of the one that
    goes over the other. What a scan is like (`LIKE`) is all one line, brighter in one place
    than in another, and a cell of it has all of its dots and the brightest of its colours.
    """

    MASKS = ((0x01, 0x02, 0x04, 0x40), (0x08, 0x10, 0x20, 0x80))
    # The two that each quarter of a cell has, in the order of `QUARTERS`.
    PAIRS = (0x03, 0x18, 0x44, 0xA0)

    def __init__(self, width: int, height: int, drawn: Mapping[Dot, tuple[int, int]]) -> None:
        self.width, self.height = 2 * width, 4 * height
        self.cells: Drawn = dict(drawn)

    def path(self, ends: Sequence[Dot], layer: int) -> None:
        """Draw a line that turns: from one dot to the next, and on to the last."""
        for start, end in pairwise(ends):
            self.line(start, end, layer)

    def line(self, start: Dot, end: Dot, layer: int, wide: int = 1) -> None:
        """Draw a line from one dot to another, so many dots wide, as much of it as there is
        room for."""
        (x, y), (across, down) = start, (end[0] - start[0], end[1] - start[1])
        steps = max(abs(across), abs(down), 1)
        first, last = 0, steps
        # Only where it is in view, before it is gone along: a street can be kilometres long.
        for begin, change, size in ((x, across, self.width), (y, down, self.height)):
            if change:
                ends = sorted(((-1 - begin) * steps / change, (size - begin) * steps / change))
                first, last = max(first, floor(ends[0])), min(last, ceil(ends[1]))
        beside = range(-(wide // 2), wide - wide // 2)
        for step in range(first, last + 1):
            at, below = x + round(step * across / steps), y + round(step * down / steps)
            for right in beside:
                for lower in beside:
                    self._dot(at + right, below + lower, layer)

    def _dot(self, x: int, y: int, layer: int) -> None:
        if not (0 <= x < self.width and 0 <= y < self.height):
            return
        cell = x // 2, y // 4
        over, mask = self.cells.get(cell, (layer, 0))
        kind, there = min(layer, LIKE), min(over, LIKE)
        if kind >= there:
            mask = (mask if kind == there else 0) | self.MASKS[x % 2][y % 4]
            self.cells[cell] = max(layer, over), mask


@dataclass(frozen=True)
class Window:
    """The part of the plan that is in view, and how it falls on the cells."""

    width: int
    height: int
    scale: float  # in dots to a metre
    middle: tuple[float, float]  # in metres from the middle of the plan

    def dot(self, place: tuple[float, float]) -> Dot:
        """The dot a place of the plan falls on, in view or not."""
        x = (place[0] - self.middle[0]) * self.scale + self.width
        y = (self.middle[1] - place[1]) * self.scale + 2 * self.height
        return floor(x), floor(y)

    def cell(self, place: tuple[float, float]) -> tuple[Dot, str | None]:
        """The cell a place falls on, or the nearest there is and an arrow to where it is."""
        dot = self.dot(place)
        x, y = dot[0] // 2, dot[1] // 4
        nearest = min(max(x, 0), self.width - 1), min(max(y, 0), self.height - 1)
        right, down = x - nearest[0], y - nearest[1]
        return nearest, ARROWS.get(((right > 0) - (right < 0), (down > 0) - (down < 0)))


def _inside(window: Window, rings: Sequence[Sequence[tuple[float, float]]]) -> Iterator[Dot]:
    """The quarters of the cells that an area is in, two of them across a cell and two down it.

    A quarter is in it when its middle is, and that is when there is an odd number of shores to
    the west of it: the island in a river is not the river, and nobody has to say which of the
    rings it is (`Area`).
    """
    shores: dict[int, list[float]] = {}
    for ring in rings:
        dots = [window.dot(place) for place in ring]
        for (x, y), (to_x, to_y) in pairwise([*dots, dots[0]]):
            # The lines in view that it goes across, which is none for one that goes along them.
            for line in range(max(min(y, to_y) // 2, 0), min(max(y, to_y) // 2, 2 * window.height)):
                along = (2 * line + 1 - y) / (to_y - y)
                shores.setdefault(line, []).append(x + along * (to_x - x))
    for line, met in shores.items():
        met.sort()
        for start, end in zip(met[::2], met[1::2], strict=True):
            for x in range(max(ceil(start - 0.5), 0), min(ceil(end - 0.5), 2 * window.width)):
                yield x, line


def _under(window: Window, lines: Iterable[Sequence[tuple[float, float]]]) -> set[Dot]:
    """The cells that some lines go over, as much of them as is in view."""
    dots = Dots(window.width, window.height, {})
    for line in lines:
        dots.path([window.dot(place) for place in line], ROAD)
    return set(dots.cells)


def _around(cell: Dot) -> Iterator[Dot]:
    """A cell and the eight around it."""
    return ((cell[0] + right, cell[1] + down) for right in (-1, 0, 1) for down in (-1, 0, 1))


class Called(NamedTuple):
    """A street that has a name: the blocks of it that the map has, and all that is drawn of it."""

    name: str
    walked: list[list[tuple[float, float]]]
    whole: list[list[tuple[float, float]]]

    def ahead(self, metres: float) -> list[list[tuple[float, float]]]:
        """Where it would go on past the last of its blocks, at each end, straight on from it."""
        ends = [
            (last, first)
            for line in self.walked
            for first, last in ((line[0], line[-1]), (line[-1], line[0]))
            if first != last
        ]
        if not ends:
            return []
        # The two that are the farthest from each other.
        one = max(ends, key=lambda end: dist(end[0], ends[0][0]))
        other = max(ends, key=lambda end: dist(end[0], one[0]))
        gone = []
        for last, first in (one, other):
            share = metres / dist(first, last)
            east, north = last[0] - first[0], last[1] - first[1]
            gone.append([last, (last[0] + east * share, last[1] + north * share)])
        return gone


class Name(NamedTuple):
    """The name of a street where it is written, with a space at each end: from which cell on,
    whether there are blocks of it in view, and which street it is. At one end of it is the cell
    `at` which it is on the street. Its `stroke` is the dots of the street around there, and those
    from there to the name."""

    x: int
    y: int
    text: str
    walked: bool
    street: str
    at: Dot
    stroke: Mapping[Dot, int]

    def leads(self, cell: Dot) -> bool:
        """Whether a cell of the stroke is one of those between the street and the name."""
        x, y = cell
        return y == self.at[1] == self.y and (self.at[0] < x < self.x or self.x < x < self.at[0])


# How far from the blocks of its street a name may be, in lines of the map, with two columns to
# a line.
NAME_WITHIN = 9
# What it costs a name to hide a cell of a block, which is where the trails go, of any other
# street, and of the water or a park, which is seen behind it all the same.
HIDES_BLOCK, HIDES_STREET, HIDES_GROUND = 4, 1, 0.25
# The most that a name may hide of what is not its own street, when there are blocks of this in
# view and when there are none.
NAME_HIDES = 12, 6
# What there is against a name that is past the end of its street, and on the line above it.
PAST_THE_END, ABOVE = 2, 5
# And against each cell of its own street that it hides, or it would not start at the edge of it.
HIDES_OWN = 0.25
# And for each line that it is nearer than this to another street, as it would be at a corner, where
# it could be the name of either.
CLEAR, NEAR_ANOTHER = 3, 1.5
# And for each cell over or under another name, or two of them would be in the same corner.
CROWDED = 0.5
# How many cells there are from the street to the name, with a line of dots in them.
LEADER = 2
# How far the stroke of a name goes along its street, to each side of where the name is, in dots.
STROKE = 7


class Way(NamedTuple):
    """The cells of a window that a street with a name goes over: its blocks, all of it, and where
    it would go on past its end."""

    name: str
    walked: set[Dot]
    whole: set[Dot]
    ahead: set[Dot]
    dots: Drawn  # of its blocks and the rest of it, as the map has them
    dots_ahead: Drawn


class Spot(NamedTuple):
    """Where a name could be written, and what there is against it, whatever it would hide."""

    cost: float
    y: int
    x: int
    after: bool  # whether the name is to the right of the street, and not to the left


def _stroke(way: Way, at: Dot, drawn: Drawn, text: set[Dot]) -> dict[Dot, int]:
    """The dots of a street around a cell of it, in the cells they are in.

    They are the ones the map has, so it goes the way the street does, and turns where it turns.
    Past the end of the street they are the ones it would have, on from the last of it. It is all
    in one piece: it stops at the cells that the `text` of the name takes, and at those that have
    some of another street, which would lose it.
    """
    dots = way.dots if at not in way.ahead else {**way.dots_ahead, **way.dots}
    x, y = 2 * at[0] + 0.5, 4 * at[1] + 1.5
    stroke: dict[Dot, int] = {}
    reached = [at]
    while reached:
        cell = reached.pop()
        if cell in stroke or cell in text or cell not in dots:
            continue
        mask = dots[cell][1]
        if cell != at and drawn.get(cell, (ROAD, 0))[1] & ~mask:
            continue
        near = sum(
            one
            for right, column in enumerate(Dots.MASKS)
            for down, one in enumerate(column)
            if mask & one and hypot(2 * cell[0] + right - x, 4 * cell[1] + down - y) <= STROKE
        )
        if near:
            stroke[cell] = near
            reached += _around(cell)
    return stroke


def _spots(
    window: Window,
    wide: int,
    walked: set[Dot],
    whole: set[Dot],
    ahead: set[Dot],
    block: set[Dot] | None = None,
) -> Iterator[Spot]:
    """Where a name so many cells wide could be written, from the cells that its street goes over:
    its blocks, all of it, and where it would go on past its end.

    Straight, since a terminal has no other way, and from the street on, to one side of it or the
    other. Or on the line above, where the street goes along
    under all of it and would be hidden. Near the blocks, or near the middle of the map if there
    are none in view, or as near as it can be to one `block`.
    """
    street = walked | whole
    around = block or walked or {(window.width // 2, window.height // 2)}
    columns, lines = zip(*around, strict=True)
    (west, east), (north, south) = (min(columns), max(columns)), (min(lines), max(lines))
    for x, y in street | ahead:
        away = max(west - x, x - east, 0) / 2 + max(north - y, y - south, 0)
        if walked and away > NAME_WITHIN:
            continue
        cost = away / (1 if block else 3 if walked else 10) + PAST_THE_END * ((x, y) in ahead)
        for left, after in ((x, True), (x - wide + 1, False)):
            if not 0 <= left <= window.width - wide:
                continue
            # The first line and the last are for the north and for the scale.
            if 0 < y < window.height - 1:
                yield Spot(cost, y, left, after)
            under = (((at, y), (at, y + 1)) for at in range(left, left + wide))
            if y > 1 and all(one in street or lower in street for one, lower in under):
                yield Spot(cost + ABOVE, y - 1, left, after)


def _nearness(at: Dot, drawn: Drawn, own: set[Dot]) -> float:
    """How many lines nearer than `CLEAR` a cell is to a street that is not its own."""
    x, y = at
    others = (
        hypot(right / 2, down)
        for right in range(-2 * CLEAR, 2 * CLEAR + 1)
        for down in range(-CLEAR, CLEAR + 1)
        if (x + right, y + down) in drawn and (x + right, y + down) not in own
    )
    return max(CLEAR - min(others, default=CLEAR), 0)


def _leader(at: Dot, mask: int, after: bool, long: int) -> dict[Dot, int]:
    """A line of dots from a street to its name, from the height that the street has there."""
    column = Dots.MASKS[after]
    level = max((down for down in range(4) if mask & column[down]), default=None)
    if level is None:
        level = max((down for down in range(4) if mask & Dots.MASKS[not after][down]), default=2)
    dots = Dots.MASKS[0][level] | Dots.MASKS[1][level]
    way = 1 if after else -1
    return {(at[0] + way * step, at[1]): dots for step in range(1, long + 1)}


def _best(
    window: Window,
    way: Way,
    hides: Mapping[Dot, float],
    drawn: Drawn,
    others: Sequence[Name],
    block: set[Dot] | None = None,
    leader: int = LEADER,
) -> Name | None:
    """The name of a street where it hides the least, or None where there is no room for it.

    Which is past the blocks of its street, where this goes on, or over one of them where there is
    nowhere else, but over no more than a third of what there is of them. Or by one `block` of it.
    No other street goes through the end of a name that is on its own, or it could be the name of
    that one. It is better away from the `others` too, and right beside its street if there is no
    room for a line between the two.
    """
    name, walked, whole, ahead, *_ = way
    # With a space at each end, the cell of the street it is on, and what is between the two.
    wide = len(cells_of(name)) + 3 + leader
    # What it hides of its own street is not of the rest, unless there is a name over it.
    own = {at for at in walked | whole | ahead if hides[at] < inf}
    best, least = None, inf
    for spot in sorted(_spots(window, wide, walked, whole, ahead, block)):
        if spot.cost >= least:
            break
        over = [(at, spot.y) for at in range(spot.x, spot.x + wide)]
        rest = [0 if at in own else hides.get(at, 0) for at in over]
        end = wide // 8 + 2 + leader
        near = rest[:end] if spot.after else rest[-end:]
        blocks = len(walked.intersection(over))
        if (
            max(near) >= HIDES_STREET
            or sum(rest) > NAME_HIDES[not walked]
            or 3 * blocks > len(walked)
        ):
            continue
        itself = sum(at in own and at in drawn for at in over)
        cost = spot.cost + sum(rest) + HIDES_BLOCK * blocks + HIDES_OWN * itself
        anchor = spot.x if spot.after else spot.x + wide - 1, spot.y
        if cost < least:
            cost += NEAR_ANOTHER * _nearness(anchor, drawn, own)
            cost += sum(CROWDED * _over(over, one) for one in others)
        if cost < least:
            best, least = spot, cost
    if best is None:
        return _best(window, way, hides, drawn, others, block, 0) if leader else None
    anchor = best.x if best.after else best.x + wide - 1, best.y
    # On the line above, the street is under the name and not at the end of it.
    at = anchor if anchor in walked | whole | ahead else (anchor[0], anchor[1] + 1)
    left = best.x + (1 + leader) * best.after
    taken = {(one, best.y) for one in range(best.x, best.x + wide)} - {at}
    stroke = _stroke(way, at, drawn, taken)
    if at == anchor:
        stroke |= _leader(at, stroke.get(at, 0), best.after, leader)
    return Name(left, best.y, f" {name} ", bool(walked), name, at, stroke)


def _over(cells: Sequence[Dot], name: Name) -> int:
    """How many of the cells of a line are over or under a name, no more than two lines off."""
    if abs(cells[0][1] - name.y) > 2:
        return 0
    first, last = name.x, name.x + len(cells_of(name.text)) - 1
    return max(min(cells[-1][0], last) - max(cells[0][0], first) + 1, 0)


def _take(hides: dict[Dot, float], name: Name) -> None:
    """Leave a name its place: the next one is not over it nor right beside it, and on the line
    above or below there is an end of that one at the most."""
    hides.update(dict.fromkeys(name.stroke, inf))
    for at in range(name.x - 2, name.x + len(cells_of(name.text)) + 2):
        hides[at, name.y] = inf
        for away in (-1, 1):
            hides[at, name.y + away] = hides.get((at, name.y + away), 0) + 1


class Plan:
    """The map as it is drawn: its blocks and the streets around them, in metres.

    And the water and the parks, to know the place by, on a terminal that has colours. There is
    nothing else to tell them by.
    """

    def __init__(
        self, blocks: Blocks, streets: StreetMap | None = None, colours: str = TRUE_COLOR
    ) -> None:
        lines = [line for line, _ in blocks.lines.values()]
        lats = [lat for line in lines for lat, _ in line]
        lons = [lon for line in lines for _, lon in line]
        self.middle = (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2
        west, south = self.metres((min(lats), min(lons)))
        # From side to side, with what there is around the blocks.
        self.across = max(-2 * west + 2 * AROUND_M, LEAST_M)
        self.tall = max(-2 * south + 2 * AROUND_M, LEAST_M)
        around = StreetMap() if streets is None else streets
        self.roads = [self._flat(one.line) for one in (*around.roads, *around.streets)]
        self.blocks = [self._flat(line) for line in lines]
        self.colours = colours
        self.areas = [
            (kind, [self._flat(ring) for ring in area])
            for kind, areas in ((WATER, around.water), (PARK, around.parks))
            for area in areas
        ]
        self.rivers = [self._flat(line) for line in around.rivers]
        self.called = self._by_name(blocks, around)
        self._heard = blocks
        # Whether any of it is from OpenStreetMap, which is to be credited then.
        self.credited = bool(around.streets) or around.surroundings
        # The tenths of each, from halfway to the one before to halfway to the one after.
        self.tenths: dict[Tenth, tuple[tuple[float, float], ...]] = {}
        for (key, which), (start, *middles, end) in zip(
            blocks.tenths.items(), self.blocks, strict=True
        ):
            halfway = [((a + c) / 2, (b + d) / 2) for (a, b), (c, d) in pairwise(middles)]
            for at, middle, ends in zip(
                which, middles, pairwise([start, *halfway, end]), strict=True
            ):
                self.tenths[key, at] = ends[0], middle, ends[1]
        self._last: tuple[Window, Ground, Drawn] | None = None
        self._glow: tuple[Window, Counter[Dot]] | None = None
        self._names: tuple[Window, list[Name]] | None = None
        self._by_block: dict[tuple[str, str], list[Name]] = {}  # in that same window
        self.block_of = dict(zip(blocks.lines, self.blocks, strict=True))

    def metres(self, place: tuple[float, float]) -> tuple[float, float]:
        """Where a place is, east and north of the middle."""
        return east_north(self.middle, place)

    def _flat(self, line: Line) -> list[tuple[float, float]]:
        return [self.metres(place) for place in line]

    def window(
        self, width: int, height: int, zoom: float, at: tuple[float, float] | None = None
    ) -> Window:
        """All of the plan in so many cells, with more around it farther out, or the part of
        it a place is in, nearer.

        The place is not kept in the middle, or the streets would go by under a dot that
        stands still. The window moves by halves of itself, when what it follows has come
        within a quarter of its edge.
        """
        scale = zoom * min((2 * width - 1) / self.across, (4 * height - 1) / self.tall)
        if zoom <= 1 or at is None:
            return Window(width, height, scale, (0.0, 0.0))
        east, north = self.metres(at)
        half_across, half_tall = width / scale, 2 * height / scale
        middle = round(east / half_across) * half_across, round(north / half_tall) * half_tall
        return Window(width, height, scale, middle)

    def drawn(self, window: Window) -> tuple[Ground, Drawn]:
        """The ground in a window, and the streets and the blocks over it, kept until it is
        another one."""
        if self._last is None or self._last[0] != window:
            dots = Dots(window.width, window.height, {})
            for layer, lines in ((ROAD, self.roads), (BLOCK, self.blocks)):
                for line in lines:
                    dots.path([window.dot(place) for place in line], layer)
            self._last = window, self._ground(window), dots.cells
        return self._last[1:]

    @cached_property
    def access(self) -> dict[str, tuple[tuple[float, float], bool]]:
        """Where each access point of the map is heard best, and whether that is one place."""
        return {
            key: (self.metres((one.lat, one.lon)), not (one.few_sightings or one.barely_pinned))
            for key, one in self._heard.heard_best.items()
        }

    def glow(self, window: Window) -> Counter[Dot]:
        """How many access points are heard best in each cell of a window, kept like the rest."""
        if self._glow is None or self._glow[0] != window:
            dots = (window.dot(place) for place, _ in self.access.values())
            cells = Counter((x // 2, y // 4) for x, y in dots)
            inside = Counter(
                {
                    (x, y): many
                    for (x, y), many in cells.items()
                    if 0 <= x < window.width and 0 <= y < window.height
                }
            )
            self._glow = window, inside
        return self._glow[1]

    def _by_name(self, blocks: Blocks, around: StreetMap) -> list[Called]:
        """The streets that have a name, each with all there is of it.

        By the name in the notebook, which may be another than the one OpenStreetMap writes, and
        then the street is in the file under both. It is the same one where two points of it
        are, since two streets that cross each other share one.
        """
        found: dict[str, Called] = {}

        def street(name: str) -> Called:
            return found.setdefault(folded(name), Called(name, [], []))

        for key, (line, _) in blocks.lines.items():
            name, crossing, _ = named(*blocks.names[key])
            if name and crossing:
                street(name).walked.append(self._flat(line))
        noted = [(one.name, set(one.line)) for one in around.streets]
        for one in (*around.streets, *around.roads):
            as_noted = (name for name, way in noted if len(way.intersection(one.line)) > 1)
            street(next(as_noted, one.name)).whole.append(self._flat(one.line))
        return list(found.values())

    def names(self, window: Window, on: Location | None = None) -> list[Name]:
        """The names of the streets in a window, where each of them goes, kept like the rest.

        The one of the street that somebody is `on` is by the block they are on, if there is room,
        and stays there for as long as they are on that block. The others stay where they are.
        """
        if self._names is None or self._names[0] != window:
            self._names, self._by_block = (window, list(self._written(window))), {}
        names = self._names[1]
        if on is None or on.place.key not in self.block_of:
            return names
        key = on.place.key
        if key not in self._by_block:
            self._by_block[key] = self._moved(window, names, on)
        return self._by_block[key]

    def _moved(self, window: Window, names: list[Name], on: Location) -> list[Name]:
        """The names with the one of the street that somebody is on by the block they are on."""
        block = _under(window, [self.block_of[on.place.key]])
        street = folded(named(*on.place.stretch)[0])
        ways, hides = self._ways(window)
        way = next((one for one in ways if folded(one.name) == street), None)
        if way is None or not block:
            return names
        others = [one for one in names if folded(one.street) != street]
        for one in others:
            _take(hides, one)
        name = _best(window, way, hides, self.drawn(window)[1], others, block)
        return names if name is None else [*others, name]

    def _ways(self, window: Window) -> tuple[list[Way], dict[Dot, float]]:
        """The streets that have a name, as they are in a window, and what it costs to hide each
        cell of it."""
        ground, drawn = self.drawn(window)
        hides: dict[Dot, float] = dict.fromkeys(ground, HIDES_GROUND)
        for at, (layer, _) in drawn.items():
            hides[at] = HIDES_BLOCK if layer == BLOCK else HIDES_STREET
        ways = []
        for one in self.called:
            walked, whole = _under(window, one.walked), _under(window, one.whole)
            # A block and its street are seldom the same line, and beside it this is the block.
            walked |= {at for at in whole if not walked.isdisjoint(_around(at))}
            # Over a block of another street it would be the name of that one, and past the end of
            # its own over any other street.
            whole = {at for at in whole if at in walked or drawn[at][0] != BLOCK}
            on = Dots(window.width, window.height, {})
            for line in one.ahead(4 * NAME_WITHIN / window.scale):
                on.path([window.dot(place) for place in line], ROAD)
            ahead = on.cells.keys() - drawn.keys()
            dots = Dots(window.width, window.height, {})
            for layer, lines in ((ROAD, one.whole), (BLOCK, one.walked)):
                for line in lines:
                    dots.path([window.dot(place) for place in line], layer)
            ways.append(Way(one.name, walked, whole, ahead, dots.cells, on.cells))
            # Two streets that end at one corner would go on from it, each its own way.
            hides.update((at, max(hides.get(at, 0), HIDES_STREET)) for at in ahead)
        return ways, hides

    def _written(self, window: Window) -> Iterator[Name]:
        """The names that there is room for, each where it hides the least (`_best`).

        The ones that were walked go first, and of them the longest.
        """
        ways, hides = self._ways(window)
        ways.sort(key=lambda way: (-len(way.walked), -len(way.whole), way.name))
        written: list[Name] = []
        for way in ways:
            name = _best(window, way, hides, self.drawn(window)[1], written)
            if name is not None:
                written.append(name)
                yield name
                _take(hides, name)

    def _ground(self, window: Window) -> Ground:
        """The water and the parks in a window.

        A cell has one colour behind it and one in front. So where nothing goes over it a shore
        is as fine as a quarter of a cell, and under a street the cell is what most of it is.
        """
        if self.colours == NO_COLOR:
            return {}
        # A river that is drawn as a line and not as an area is as wide as a quarter.
        streams = Dots(window.width, window.height, {})
        for line in self.rivers:
            streams.path([window.dot(place) for place in line], WATER)
        cells: dict[Dot, list[int]] = {}
        for cell, (_, mask) in streams.cells.items():
            cells[cell] = [WATER if mask & pair else BARE for pair in Dots.PAIRS]
        for kind, rings in self.areas:
            for x, y in _inside(window, rings):
                cells.setdefault((x // 2, y // 2), [BARE] * 4)[x % 2 + 2 * (y % 2)] = kind
        ground: Ground = {}
        for cell, quarters in cells.items():
            most = max(quarters, key=lambda kind: (quarters.count(kind), kind))
            rest = max((kind for kind in quarters if kind != most), default=most)
            there = sum(1 << at for at, kind in enumerate(quarters) if kind == rest != most)
            ground[cell] = most, rest, QUARTERS[there]
        return ground


def _placed(moment: Moment) -> Place | None:
    """Where the run had somebody at a scan, or None when it had them nowhere there is to draw."""
    return None if moment.shown is None else moment.shown.place.coordinates


def _where_the_gps_was(moment: Moment) -> Place | None:
    return moment.compared.where if isinstance(moment.compared, Compared) else None


def _trail(went: Sequence[tuple[float, Place | None]]) -> Iterator[tuple[Place, Place, bool]]:
    """The steps from one place to the next, and whether each is of just now."""
    for (before, start), (at, end) in pairwise(went):
        if start is None or end is None:
            continue
        if hypot(*east_north(start, end)) <= max(JUMP_M, JUMP_MS * (at - before)):
            yield start, end, went[-1][0] - at < FRESH_S


def _paint(dots: Dots, window: Window, plan: Plan, alike: Mapping[Tenth, float]) -> None:
    """Draw what a scan is like over the blocks, wider and brighter the more it is.

    Less than `SIMILARITY_FLOOR` is no match, and leaves the block as it is. The width is there
    for whoever has no colours (`_draw_widths`).
    """
    for where, score in alike.items():
        if score < SIMILARITY_FLOOR or where not in plan.tenths:
            continue
        # Of hundredths, or 0.35 would be a hair less than two tenths over 0.15.
        wide = 2 + min(round(100 * (score - SIMILARITY_FLOOR)) // 10, len(WIDTHS) - 1)
        for start, end in pairwise([window.dot(place) for place in plan.tenths[where]]):
            dots.line(start, end, LIKE + round(100 * score), wide)


def _so_alike(hundredths: int) -> str:
    """The colour of what a scan is like: lighter than a block at the least that is a match,
    or the weaker ones would hardly show, and white where it is as wide as it gets."""
    share = (hundredths / 100 - SIMILARITY_FLOOR) / (TENTH * (len(WIDTHS) - 1))
    return blend(WHITE, INKS[BLOCK], 0.4 + 0.6 * min(max(share, 0.0), 1.0))


def _heard_at(moment: Moment, plan: Plan, window: Window) -> dict[Dot, tuple[float, bool]]:
    """The cells of the access points that a scan heard and the map has, each with how strong the
    strongest of them is there, and whether it is that one place that it is heard best at."""
    found: dict[Dot, tuple[float, bool]] = {}
    for network in moment.look or ():
        if network.identified and network.has_signal and network.key in plan.access:
            place, pinned = plan.access[network.key]
            cell, away = window.cell(place)
            if away is None:
                found[cell] = max(found.get(cell, (-inf, False)), (network.strength, pinned))
    return found


def _saying(apart: Apart, plan: Plan, window: Window) -> dict[Dot, tuple[float, bool]]:
    """The cells of the access points a scan heard that say one block or the other, each with how
    much the one that says the most there does, and whether that is one place (`_heard_at`)."""
    found: dict[Dot, tuple[float, bool]] = {}
    for one in apart.says:
        if one.heard and abs(one.leans) >= SAYS_LEAST and one.key in plan.access:
            place, pinned = plan.access[one.key]
            cell, away = window.cell(place)
            if away is None:
                found.setdefault(cell, (one.leans, pinned))
    return found


def _draw_map(canvas: Canvas, box: Box, tape: Tape, plan: Plan, view: View) -> None:
    """Where the run had somebody, on the blocks of the map, and where the GPS was."""
    moment = tape.moments[view.index]
    shown, here = moment.shown, _placed(moment)
    by_gps = tape.by_gps(view.index, view.playing) if view.gps else []
    gps = by_gps[-1][1] if by_gps else None
    # Lost, it is drawn where it last was, greyed.
    past = (tape.moments[at] for at in range(view.index, -1, -1))
    was = next((one.shown for one in past if _placed(one) is not None), None)
    last = None if was is None else was.place.coordinates
    window = plan.window(box.width, box.height, view.zoom, gps or last)

    def dot(place: Place) -> Dot:
        return window.dot(plan.metres(place))

    few = plan.colours == COLORS_256
    papers = {BARE: GROUND, **(GROUNDS_256 if few else GROUNDS)}
    ground, drawn = plan.drawn(window)
    for (x, y), (most, rest, one) in ground.items():
        canvas.mark(box.x + x, box.y + y, one, papers[rest], paper=papers[most])
    # A street is nearly as dark as the water it goes over, and would be lost in it. Of the 256
    # the green is lighter, so there it takes more.
    bridge = blend(WHITE, INKS[ROAD], 0.35 if few else 0.12)
    dots = Dots(box.width, box.height, drawn)
    band = None
    if view.matches:
        _paint(dots, window, plan, tape.alike(view.index))
    else:
        for start, end, _ in _trail(by_gps):
            dots.line(dot(start), dot(end), GPS_TRAIL)
        went = [(tape.at[at], _placed(tape.moments[at])) for at in tape.lately(view.index)]
        for start, end, fresh in _trail(went):
            dots.line(dot(start), dot(end), FRESH if fresh else TRAIL)
        band = band_of(shown, tape.lines) if shown is not None else None
    for (x, y), (layer, mask) in dots.cells.items():
        ink = _so_alike(layer - LIKE) if layer >= LIKE else INKS[layer]
        if layer == ROAD and (x, y) in ground:
            ink = bridge
        canvas.mark(box.x + x, box.y + y, chr(0x2800 + mask), ink)

    if view.access:
        for (x, y), many in plan.glow(window).items():
            behind = canvas.rows[box.y + y][box.x + x][2]
            canvas.tint(box.x + x, box.y + y, blend(MINT, behind, min(GLOW * many, GLOWS)))

    if band is not None:
        # The streets it may be on, with the light of the answer behind them.
        shade = Dots(box.width, box.height, {})
        for start, end in band.pieces:
            shade.line(dot(start), dot(end), ROAD)
        for x, y in shade.cells:
            canvas.tint(box.x + x, box.y + y, blend(AMBER, GROUND, 0.3))

    apart = tape.apart(view.index) if view.other else None
    if apart is not None and apart.other.place.key in plan.block_of:
        # The other block, all of it, in the colour of what says that it is that one.
        for x, y in _under(window, [plan.block_of[apart.other.place.key]]):
            canvas.tint(box.x + x, box.y + y, blend(ROSE, GROUND, 0.25))

    if view.access:
        for (x, y), (level, pinned) in _heard_at(moment, plan, window).items():
            share = (level - FAINT_DBM) / (LOUD_DBM - FAINT_DBM)
            ink = blend(MINT, GROUND, 0.6 + 0.4 * min(max(share, 0.0), 1.0))
            canvas.mark(box.x + x, box.y + y, PINNED if pinned else LOOSE, ink, bold=True)
    if apart is not None:
        for (x, y), (leans, pinned) in _saying(apart, plan, window).items():
            one = (SAYS_ONE if leans > 0 else SAYS_OTHER)[not pinned]
            canvas.mark(box.x + x, box.y + y, one, AMBER if leans > 0 else ROSE, bold=True)

    if view.names:
        # The street the answer is on has its name by it and in its colour. Lost, the name stays
        # where it was, as the dot does, or it would come and go with every scan that is too weak.
        on = "" if here is None or shown is None else named(*shown.place.stretch)[0]
        names = plan.names(window, was)
        for name in names:
            it = bool(on) and folded(name.street) == folded(on)
            for (x, y), mask in name.stroke.items():
                # Under the trails, and on a street never in their colour, or it would be one. And
                # with what a scan is like on the blocks, a lighter piece of one would be some of
                # that.
                layer = dots.cells.get((x, y), (ROAD, 0))[0]
                if layer == ROAD or (layer == BLOCK and not view.matches):
                    leads = it and name.leads((x, y)) and (x, y) not in drawn
                    ink = AMBER if leads else TIES[not name.walked]
                    canvas.mark(box.x + x, box.y + y, chr(0x2800 + mask), ink)
        for name in names:
            it = bool(on) and folded(name.street) == folded(on)
            ink = AMBER if it else NAMES[not name.walked]
            canvas.put(box.x + name.x, box.y + name.y, name.text, ink)

    # Under the marks, since the last line is where the arrow to what is south of it goes.
    _draw_scale(canvas, box, window.scale / 2)
    canvas.put(box.x, box.y, " N ↑ ", TEXT, bold=True, paper=STRIP)
    zoom = f" {view.zoom:g}\N{MULTIPLICATION SIGN} "
    canvas.put_right(box.x + box.width, box.y, zoom, MUTED, paper=STRIP)

    def mark(place: Place, one: str, ink: str) -> Dot:
        cell, arrow = window.cell(plan.metres(place))
        canvas.mark(box.x + cell[0], box.y + cell[1], arrow or one, ink, bold=True)
        return cell

    other = shown.alternative if shown is not None and shown.uncertain else None
    if apart is not None:
        other = apart.other.place
    if other is not None and other.coordinates is not None:
        mark(other.coordinates, "○", AMBER if apart is None else ROSE)
    under = None if gps is None else mark(gps, "◆", CYAN)
    if last is not None:
        cell = mark(last, "●", GREY if here is None else AMBER)
        if cell == under:
            # One cell for the two of them, with the GPS behind.
            canvas.tint(box.x + cell[0], box.y + cell[1], blend(CYAN, GROUND, 0.6))


def _draw_scale(canvas: Canvas, box: Box, scale: float) -> None:
    """How long some metres are, over a quarter of the width at the most, by cells to a metre."""
    metres = next((one for one in SCALES if one * scale <= box.width / 4), SCALES[-1])
    line = f"├{'─' * max(round(metres * scale) - 2, 0)}┤"
    canvas.put(
        box.x,
        box.y + box.height - 1,
        f" {line} {metres} m ",
        MUTED,
        paper=GROUND,
    )


# --- What is beside it, and under it ----------------------------------------------


@dataclass(frozen=True)
class Row:
    """A line of the panel: what it is on the left of it, and how much on the right."""

    left: str = ""
    right: str = ""
    ink: str = MUTED
    figure: str = TEXT
    bold: bool = False
    spare: int = 0  # the more it is, the sooner it goes where there is no room for all
    bars: Sequence[Moment] = ()  # or a bar for each of some scans, in its colour
    progress: float | None = None  # how far along the block, from A to B
    cells: Sequence[tuple[int, str, str]] = ()  # or what goes from some of its cells, and its ink


RULED = Row("─", ink=RULE, spare=6)


def _metres(value: float | None) -> str:
    return "—" if value is None else f"{value:.0f} m"


def _verdict(moment: Moment) -> tuple[str, str]:
    """What the GPS says of an answer, in a few words, and their colour.

    What is wrong has its mark before it, or a place given off the map, which is wrong,
    would read as none given there, which is right.
    """
    against = moment.compared
    if not isinstance(against, Compared) or moment.blocked:
        return "no saying", MUTED
    if against.wrong is not None:
        return f"{WRONG.mark} {against.wrong}", WRONG.ink
    if against.on_map:
        return "right block" if against.on_block else "no saying", TEXT
    return "off the map" if against.off_map else "beside the map", TEXT


def _bar(moment: Moment) -> str:
    """How well a scan matched, as a bar in one cell, and a space where nothing did."""
    return " " if moment.found is None else BARS[min(int(8 * moment.found.score / ALIKE), 7)]


def _settled(moment: Moment, apart: Apart) -> str:
    """What put an answer on one block and not on the other."""
    shown = moment.shown
    if moment.again is not None:
        return "—"  # its log does not say, and worked out again it is another answer
    if shown is None or moment.found is None:
        return "an earlier scan"
    if shown.settled:
        many = "scan" if shown.settled == 1 else counted(shown.settled, "scan")
        return f"the {many} before"
    if shown.alternative is None:
        return "the match"
    if not shown.uncertain:
        return "one corner, both"
    # A tie goes to the one the levels fit, which may be the less alike of the two.
    return "the levels, in doubt" if apart.one.score < apart.other.score else "nothing, in doubt"


def _the_other(tape: Tape, view: View) -> list[Row]:
    """The two blocks an answer could be on, how alike the scan and each are, and the networks
    that say which, the ones that say the most first."""
    apart = tape.apart(view.index)
    rows = [Row("ONE BLOCK OR THE OTHER", ink=AMBER, bold=True)]
    if apart is None:
        return [*rows, Row("No scan with an answer to set beside another", ink=MUTED)]
    shared = {*apart.one.place.stretch} & {*apart.other.place.stretch}
    for mark, side, ink in (("●", apart.one, AMBER), ("○", apart.other, ROSE)):
        street, start, end = named(*side.place.stretch)
        # The crossing that only this one has goes first, since it is the end that is cut.
        if end and side.place.stretch[0] in shared:
            start, end = end, start
        between = f"{start} · {end}" if end else start
        rows += [
            Row(f"{mark} {street or 'Between marks'}", f"{side.score:.0%}", ink, ink, bold=True),
            Row(f"  {between}", ink=MUTED),
        ]
    here, there = apart.one.place.coordinates, apart.other.place.coordinates
    off = None if here is None or there is None else hypot(*east_north(here, there))
    rows += [
        Row("Apart", _metres(off), MUTED),
        Row("Settled by", _settled(tape.moments[view.index], apart), MUTED),
        Row("─", ink=RULE, spare=1),
        Row("WHAT EACH NETWORK SAYS", "points", AMBER, MUTED, bold=True),
    ]
    says = [one for one in apart.says if abs(one.leans) >= SAYS_LEAST][:SAYS_MOST]
    for at, one in enumerate(says, 2):
        mark, ink = (SAYS_ONE[0], AMBER) if one.leans > 0 else (SAYS_OTHER[0], ROSE)
        level = "" if one.level is None else f"{one.level:.0f} dBm"
        # The end of its address, which is enough to find it in the log, and not its name: a
        # screen is shown to people.
        said = f"{mark} …{one.key[-5:]}  {level if one.heard else 'not heard'}"
        rows.append(Row(said, f"{100 * abs(one.leans):.1f}", ink, ink, spare=at))
    if not says:
        rows.append(Row("None says one more than the other", ink=MUTED))
    return rows


def _the_radio(tape: Tape, view: View, width: int, height: int) -> list[Row]:
    """What is heard on each channel, how strong the strongest is and how many there are, and the
    strongest networks, in so many lines or the least that takes.

    A scan listens to some of the channels, and is filled in with what the ones before it heard
    on the rest. What this one heard is bright and what is from before is dim. A channel with
    nothing on it is one thing, and one that nobody has listened to is another.
    """
    moment = tape.moments[view.index]
    rows = [Row("WHAT THE RADIO HEARS", "dBm", AMBER, MUTED, bold=True, spare=3)]
    if moment.look is None:
        return [*rows, Row("No card could scan", ink=MUTED)]
    dim = blend(AMBER, PANEL, 0.45)
    ago, heard = tape.swept_ago(view.index), moment.look.networks
    says = moment.scan.swept is not None  # which channels it listened to

    def since(frequency: int | None) -> float:
        # One heard where no scan says it listened was heard by this one.
        return 0.0 if frequency is None else ago.get(frequency, 0.0)

    bands: dict[str, list[int]] = {}
    for one in tape.channels:
        bands.setdefault(
            "2.4 GHz" if one < 3000 else "5 GHz" if one < 5925 else "6 GHz", []
        ).append(one)
    many = max(len(bands), 1)
    # Beside its bars a band has its name, its channels and how many are on each.
    lines = min(max((height - 3 * many - 2) // many - 2, LINES_LEAST), LINES_MOST)
    for number, (band, channels) in enumerate(bands.items()):
        # The third one, of the few cards that have it, goes where there is no room.
        spare = int(number > 1)
        on = {one: [n for n in heard if n.frequency == one] for one in channels}
        pitch = min(max((width - 5) // len(channels), 1), 4)
        bars: list[list[tuple[int, str, str]]] = [[] for _ in range(lines)]
        names: list[tuple[int, str, str]] = []
        counts: list[tuple[int, str, str]] = []
        free = 0
        for at, one in zip(range(5, width, pitch), channels, strict=False):
            wide, bright = max(pitch - 1, 1), since(one) == 0.0
            levels = [n.strength for n in on[one] if n.has_signal]
            if on[one]:
                most = max(levels, default=QUIET_DBM)
                share = (most - QUIET_DBM) / (NEAR_DBM - QUIET_DBM)
                eighths = min(max(round(share * 8 * lines), 1), 8 * lines)
                for up in range(ceil(eighths / 8)):
                    full = BARS[min(eighths - 8 * up, 8) - 1]
                    bars[lines - 1 - up].append((at, full * wide, AMBER if bright else dim))
                counts.append((at, str(len(on[one])), TEXT if bright else MUTED))
            else:
                mark = SILENT if one in ago else UNSWEPT if says else ""
                colour = TEXT if one in ago and bright else MUTED
                bars[-1].append((at, mark * (wide if mark == SILENT else 1), colour))
            name = str(channel_for(one) or one)
            if at >= free and at + len(name) <= width:
                names.append((at, name, MUTED))
                free = at + len(name) + 1
        # The two ends of the bars, on the left of them.
        bars[0].append((0, f"{NEAR_DBM:.0f}", MUTED))
        bars[-1].append((0, f"{QUIET_DBM:.0f}"[:4], MUTED))
        total = counted(sum(map(len, on.values())), "network")
        rows.append(Row(band, total, MUTED, MUTED, spare=2))
        rows += [Row(cells=line, spare=spare) for line in bars]
        rows += [Row(cells=names, spare=spare), Row(cells=counts, spare=4)]
    legend, at = [], 0
    for mark, means, colour in (
        ("█", "now", AMBER),
        ("█", "before", dim),
        (SILENT, "silent", TEXT),
        (UNSWEPT, "not listened", MUTED),
    ):
        if at + 2 + len(means) <= width:
            legend += [(at, mark, colour), (at + 2, means, MUTED)]
        at += len(means) + 4
    rows += [Row(cells=legend, spare=5), Row("─", ink=RULE, spare=7)]
    strongest = sorted(
        (one for one in heard if one.identified and one.has_signal),
        key=lambda one: (-one.strength, one.key),
    )
    known = sum(one.key in tape.run.mapped for one in strongest)
    rows.append(
        Row("THE STRONGEST", f"map has {known} of {len(strongest)}", AMBER, MUTED, True, spare=7)
    )
    for spare, one in enumerate(strongest[:HEARD_MOST], 7):
        before = since(one.frequency)
        mark = PINNED if one.key in tape.run.mapped else UNKNOWN
        when = f", {before:.0f} s ago" if before else ""
        said = f"{mark} …{one.key[-5:]}  ch {channel_for(one.frequency) or '—'}{when}"
        colour = MUTED if before else TEXT
        rows.append(Row(said, f"{one.strength:.0f}", colour, colour, spare=spare))
    return rows


def _channels_swept(moment: Moment) -> Row:
    swept, channels = moment.scan.swept, "—"
    if swept is not None and moment.covered is not None:
        channels = f"{len(swept)} of {moment.covered}"
    return Row("Channels swept", channels, spare=7)


def _on_enter(tape: Tape, ways: Ways | Underway | AsRecorded) -> str:
    """What Enter does with what is chosen, or nothing where the run is like that already."""
    now = tape.ways
    if ways == now:
        return ""
    if isinstance(ways, Underway) and isinstance(now, Underway):
        scans, works = ways.scanning != now.scanning, ways.ways != now.ways
        if scans and works:
            return "Enter has it go on like that"
        return "Enter has it scan like that" if scans else "Enter works it out like that"
    if isinstance(ways, AsRecorded):
        return "Enter shows what the run said"
    return "Enter works it out again"


def _what_comes(tape: Live, view: View, of: str) -> list[Row]:
    """What there is to see of a change to a run that is going on, once the scans that it is of
    have come: of how it scans, or of how it is worked out, whichever is being chosen."""
    moment = tape.moments[view.index]
    title = Row("WHAT COMES OF IT", ink=AMBER, bold=True)
    if of == SCANS:
        swept = replace(_channels_swept(moment), spare=0)
        return [replace(RULED, spare=10), title, swept, _how_often(tape, view.index)]
    found, speed = moment.found, moment.speed_ms
    rows = [
        RULED,
        title,
        # The answers before that one were worked out otherwise, and are as they were.
        Row("Like this from scan", str(tape.since + 1)),
        Row("Match", "—" if found is None else f"{found.score:.0%}"),
        Row("2 in 3 within", _within(moment.shown)),
        Row(f"Going {moment.travel.said}", "—" if speed is None else f"{speed:.1f} m/s"),
    ]
    # They are among the readings, which are there again once this is closed, so they go
    # where there is no room: after how it scans, which nobody is choosing.
    return [replace(row, spare=9) for row in rows]


def _the_settings(tape: Tape, view: View, ways: Ways | Underway | AsRecorded) -> list[Row]:
    """What can be chosen of a run, and what comes of it: how one that is going on scans and is
    worked out, or the answers that one gone through again gave against the ones it gave first.

    A run that is going on has two things to choose, and where there is no room for both, the
    one that is not being chosen is left with its title, and an arrow to where the rest of it is.
    """
    as_it_is = _at_this_scan(tape, view)
    settings = settings_of(tape, as_it_is)
    pointed = settings[view.chosen].group
    # What is not being chosen goes before what comes of what is, and after the line that rules
    # off what comes of how it scans, which goes first.
    folds = 9 if pointed == SCANS else 10
    rows: list[Row] = []
    for at, one in enumerate(settings):
        here = one.group == pointed
        if not at or one.group != settings[at - 1].group:
            rows.append(Row(one.group, "" if here else "↓" if at else "↑", AMBER, MUTED, bold=True))
        has = one.at(as_it_is)
        if one.field == RECORDED:
            has = int(isinstance(ways, AsRecorded))
        word = "—" if has is None else one.values[has][0]
        if at == view.chosen:
            chosen = word if has is None else f"< {word} >"
            rows.append(Row(f"> {one.name}", chosen, WHITE, AMBER, bold=True))
        else:
            rows.append(Row(f"  {one.name}", word, spare=0 if here else folds))
    does = _on_enter(tape, ways)
    rows.append(Row(does, ink=AMBER) if does else Row("← → change it, Esc closes"))
    if isinstance(tape, Live):
        return [*rows, *_what_comes(tape, view, pointed)]
    assert isinstance(tape, Recorded)
    if isinstance(ways, AsRecorded):
        first, _ = tape.rerun.went_by(view.index)
        rows.append(Row("Like this from scan", str(first + 1), spare=8))
    # As far as both have got, or the one that has gone through more would have more of it all.
    first, many = tape.first, min(len(tape.moments), len(tape.first.moments))
    of = f"{many} scans" if many == tape.total else f"first {many}"
    title = "WHAT CAME OF IT" if first is tape else "FIRST → NOW"
    rows += [replace(RULED, spare=9), Row(title, of, AMBER, MUTED, bold=True)]

    def both(said: Callable[[Recorded], str]) -> str:
        return said(tape) if first is tape else f"{said(first)} → {said(tape)}"

    def how_many(among: Callable[[Moment], bool]) -> str:
        return both(lambda one: str(sum(map(among, one.moments[:many]))))

    if view.gps:
        rows += [
            Row("Wrong", how_many(lambda one: one.wrong is not None)),
            Row("Off by", both(lambda one: _metres(one.average(many - 1)))),
        ]
    return [
        *rows,
        Row("Given a place", how_many(lambda one: one.shown is not None), spare=3),
        Row("In doubt", how_many(lambda one: state_of(one) in (UNSURE, HELD)), spare=4),
    ]


def _by_the_gps(tape: Tape, view: View) -> list[Row]:
    """What the GPS says of a scan, and which one that is when it is another."""
    of = tape.told_of(view.index, view.playing)
    moment = tape.moments[of]
    against = moment.compared if isinstance(moment.compared, Compared) else None
    said, ink = _verdict(moment)
    if isinstance(tape, Live):
        if view.playing and tape.silence is not None:
            said, ink = tape.silence, UNSURE.ink
        elif of >= len(tape.averages):
            said, ink = TO_COME.word, MUTED
    which = "Distance" if of == view.index else f"Distance at {_time_of(moment)}"
    off = _metres(against.off_m if against else None)
    return [
        Row("BY THE GPS", said, AMBER, ink, bold=True),
        Row(which, off, figure=WRONG.ink if moment.wrong else CYAN),
        Row("Average so far", _metres(tape.average(of)), spare=8),
        Row("GPS to the map", _metres(against.beyond_m if against else None), spare=10),
        Row("GPS reported ±", _metres(against.eph if against else None), spare=2),
    ]


def _over_a_while(tape: Tape, index: int) -> str:
    """How well the last scans match, and what it takes to be given a place, where that is
    what is missing.
    """
    moment = tape.moments[index]
    if moment.blocked or moment.unsaid or moment.again is not None:
        return "—"
    match, needed = rounded_down(moment.average), tape.run_of(index).standing.found_from
    short = moment.shown is None and moment.average < needed
    return f"{match} < {needed:.0%}" if short else match


def _within(shown: Location | None) -> str:
    """How far off an answer may be, as the page has it, where the run says it."""
    if shown is None or shown.within_m is None:
        return "—"
    return f"{5 * round(shown.within_m / 5)} m"


def _fitted(rows: Sequence[Row], height: int) -> list[Row]:
    """The lines there is room for, without the ones that can best be spared.

    The ones that are as spare as each other go together, or a title would be left with
    nothing under it.
    """
    kept = list(rows)
    while len(kept) > height and (most := max(row.spare for row in kept)):
        kept = [row for row in kept if row.spare != most]
    return kept


def _draw_table(canvas: Canvas, box: Box, tape: Tape, view: View) -> None:
    """The scans around this one, a line each."""
    head = f"  {'TIME':<8}  {'SCAN':>5}  {'':<14}  {'MATCH':>5}{'GPS' if view.gps else '':>8}"
    canvas.put(box.x, box.y, head, MUTED, bold=True, width=box.width)
    rows = box.height - 1
    first = max(min(view.index - rows // 2, len(tape.moments) - rows), 0)
    for y, at in enumerate(range(first, min(first + rows, len(tape.moments))), box.y + 1):
        moment, chosen = tape.moments[at], at == view.index
        if chosen:
            canvas.fill(box.x, y, box.width, 1, SELECTED)
        state = state_of(moment)
        ink = WHITE if chosen else TEXT
        match = "" if moment.found is None else f"{moment.found.score:.0%}"
        x = box.x + 2
        canvas.put(box.x, y, ">" if chosen else "", AMBER, bold=True)
        canvas.put(x, y, _time_of(moment), ink, bold=chosen)
        canvas.put_right(x + 15, y, _number_of(moment), MUTED)
        canvas.put(x + 16, y, FLAG if at in tape.flags else "", FLAG_INK, bold=True)
        canvas.put(x + 17, y, state.word, state.ink, bold=chosen)
        canvas.put_right(x + 38, y, match, ink)
        x += 38
        if view.gps:
            against = moment.compared
            off = _metres(against.off_m if isinstance(against, Compared) else None)
            wrong = moment.wrong is not None
            canvas.put_right(x + 8, y, off, WRONG.ink if wrong else ink)
            canvas.put(x + 1, y, WRONG.mark if wrong else "", WRONG.ink, bold=True)
            x += 8
        room = box.x + box.width - x - 8  # with how far along at the end of it
        if moment.shown is not None and room > 0:
            place = moment.shown.place
            street, start, end = named(place.name_from, place.name_to)
            canvas.put(x + 2, y, street or f"{start} → {end}", MUTED, width=room)
            canvas.put_right(box.x + box.width, y, f"{place.fraction:.0%}" if end else "", MUTED)


def _time_of(moment: Moment) -> str:
    return "" if moment.scan.time is None else moment.scan.time.strftime("%H:%M:%S")


def _number_of(moment: Moment) -> str:
    return "" if moment.scan.cycle is None else str(moment.scan.cycle)


def _draw_run(canvas: Canvas, box: Box, tape: Tape, view: View) -> None:
    """The whole run on one line, and over it how far off it was, or how well it matched.

    Each cell is as many scans as there are for it. What is to come is dotted.
    """
    graph = box.height - 1
    names = (f"{ALIKE:.0%}", "match", "")
    if view.gps:
        names = (f"{FAR_M:.0f} m", *(("from", "GPS") if graph > 2 else ("off",)))
    for y, name in enumerate(names[:graph], box.y):
        canvas.put(box.x, y, name, MUTED, width=6)
    aside = 6 if graph else 0
    x, width = box.x + aside, box.width - aside
    many = tape.spread(width)
    for column in range(width):
        first = column * many // width
        last = max((column + 1) * many // width, first + 1)
        state, height = tape.look(first, last, view.gps)
        canvas.mark(x + column, box.y + graph, state.mark, state.ink)
        if height is None:
            continue
        eighths = min(max(round(height * 8 * graph), 1), 8 * graph)
        for up in range(ceil(eighths / 8)):
            full = min(eighths - 8 * up, 8)
            # Not as bright as the line under them, or they would be seen before the map.
            ink = blend(state.ink, PAPER, 0.6)
            canvas.mark(x + column, box.y + graph - 1 - up, BARS[full - 1], ink)
    for one in tape.flags:
        at = round(one * (width - 1) / max(many - 1, 1))
        canvas.mark(x + at, box.y + graph, FLAG, FLAG_INK, bold=True)
    at = round(view.index * (width - 1) / max(many - 1, 1))
    canvas.mark(x + at, box.y + graph, "●", WHITE, bold=True)


def _span(seconds: float) -> str:
    minutes, left = divmod(int(seconds), 60)
    return f"{minutes}:{left:02d}"


def _gone_through(tape: Tape, view: View) -> tuple[str, list[str], str]:
    """Whether a walk is playing, how far into it this is, in one way or a shorter one, and
    which scan."""
    if view.seeking:
        doing = f"» looking for the next {'mistake' if view.gps else 'doubt'}"
    elif view.goal is not None:
        doing = f"» on the way to scan {view.goal + 1}"
    else:
        doing = (
            f"{'▶ PLAYING' if view.playing else '‖ PAUSED'} {view.speed:g}\N{MULTIPLICATION SIGN}"
        )
    place, cycle = f"scan {view.index + 1} of {tape.total}", tape.moments[view.index].scan.cycle
    if cycle not in (None, view.index + 1):
        place += f", {cycle} in the log"
    into = [f"{_span(tape.at[view.index] - tape.at[0])} of {_span(tape.at[-1] - tape.at[0])}"]
    if not tape.done:
        done = f"{len(tape.moments) / tape.total:.0%} worked out"
        into = [f"{into[0]}, {done}", done]
    return doing, into, place


def _going_on(tape: Live, view: View) -> tuple[str, list[str], str]:
    """Whether a run is being followed, for how long it has been going and how long ago its last
    scan was, or how far back this one is, and which."""
    ago, going = f"{tape.ago_s:.0f} s", _span(tape.now - tape.began)
    if tape.moments[0] is NOT_YET:
        doing = "▶ LIVE" if view.playing else "‖ HELD"
        return doing, [f"waiting for the first scan, {ago}", ago], ""
    if not view.playing:
        behind = tape.total - 1 - view.index
        doing = f"‖ HELD, {counted(behind, 'scan')} behind" if behind else "‖ HELD"
        into = [f"{_span(tape.at[view.index] - tape.began)} of {going}"]
        return doing, into, f"scan {view.index + 1} of {tape.total}"
    if tape.late:
        into = [f"no scan for {ago}"]
    else:
        last = f"{'tried' if tape.moments[-1].blocked else 'the last scan'} {ago} ago"
        into = [f"{going} so far, {last}", last, ago]
    return "▶ LIVE", into, f"scan {tape.total}"


def _state_of(tape: Tape, view: View) -> tuple[str, list[str], str]:
    """What the run is doing, how far into it this is, and which scan of it, flagged or not."""
    said = _going_on(tape, view) if isinstance(tape, Live) else _gone_through(tape, view)
    doing, into, place = said
    return doing, into, f"{FLAG} {place}" if view.index in tape.flags else place


# The key of the flags, in a run gone through again and in one that goes on.
FLAGS = (("m M", "flags", 1), ("m", "flag", 1))


# How many lines it takes for there to be bars over the line of the run.
WITH_BARS = 28


def _keys(tape: Tape, view: View) -> list[tuple[str, str, int]]:
    """The keys there are, what each does, and how soon it goes where there is no room."""
    plays = ("live", "hold") if tape.live else ("play", "pause")
    keys = [
        ("Space", plays[view.playing], 0),
        ("← →", "step", 0),
        ("n p", "mistakes" if view.gps else "doubts", 0),
        ("- +", "speed", 4),
        # In as much room as the last scan's takes, or the keys after it would move about.
        ("j", str(view.index + 1).ljust(len(str(tape.total))), 5),
        ("Tab", "map" if view.table else "scans", 0),
        ("c", "trails" if view.matches and not view.table else "matches", 6),
        ("g", "GPS", 3),
        ("z", "zoom", 2),
        ("s", "names", 7),
        FLAGS[tape.live],
        ("a", "APs", 8),
        ("o", "other", 8),
        ("r", "radio", 8),
        ("i", "interval", 9),
        (",", "settings", 5),
        ("b", "bars", 7),
        ("f", "panel" if view.full else "full map", 1),
        ("?", "help", 0),
        ("q", "end" if tape.live else "quit", 0),
    ]
    return [one for one in keys if _there_is(one[0], tape)]


def _there_is(key: str, tape: Tape) -> bool:
    """Whether a key does anything: without a GPS, to a run that goes at its own pace, or with
    no scan flagged and no log to flag one in."""
    if key in ("m", "m M"):
        return bool(tape.flags) or (isinstance(tape, Live) and tape.keep is not None)
    if key == ",":
        return tape.ways is not None
    return (key != "g" or tape.gps) and (key != "- +" or not tape.live)


def _draw_keys(canvas: Canvas, y: int, width: int, tape: Tape, view: View) -> None:
    pad = 2
    canvas.fill(0, y, width, canvas.height - y, STRIP)
    keys = [one for one in _keys(tape, view) if one[0] != "b" or canvas.height >= WITH_BARS]

    def room() -> int:
        return sum(len(key) + len(does) + 3 for key, does, _ in keys)

    available = width - 2 * pad + 2
    while room() > available and (most := max(spare for _, _, spare in keys)):
        keys.remove(next(one for one in keys if one[2] == most))
    extra = min(2, (available - room()) // (len(keys) - 1))
    x = pad
    for key, does, _ in keys:
        canvas.put(x, y, key, AMBER, bold=True)
        canvas.put(x + len(key) + 1, y, does, TEXT)
        x += len(key) + len(does) + 3 + extra


def _draw_state(canvas: Canvas, y: int, tape: Tape, view: View) -> None:
    """Whether it goes on by itself, how far into the run this is, and which scan of it."""
    late, width = isinstance(tape, Live) and tape.late and view.playing, canvas.width
    doing, into, place = _state_of(tape, view)
    canvas.put(2, y, doing, AMBER, bold=True)
    canvas.put_right(width - 2, y, place, TEXT)
    # In the middle, or as near it as there is room for between those two, if there is.
    left, right = len(doing) + 4, width - len(place) - 4
    said = next((one for one in into if len(one) <= right - left), "")
    x = min(max((width - len(said)) // 2, left), right - len(said))
    canvas.put(x, y, said, CORAL if late else MUTED, bold=late)


HELP = (
    ("Space", "Play, or stop"),
    ("← →", "A scan back, or on"),
    ("Home End", f"First or last. PgUp and PgDn move {PAGE} scans"),
    ("n p", "The next place something goes wrong, or the one before"),
    ("- +", "Slower, or faster"),
    ("Tab ,", "A table of the scans, or how it is worked out"),
    ("z Z", "Nearer, or farther: twice, four times, and back"),
    ("c", "What this scan by itself is like, or the trails"),
    ("g", "With the GPS, or without it"),
    ("s a o r", "Street names, APs, the other block and why, the radio"),
    ("m M", "The next scan flagged as it went, or the one before"),
    ("j f b i", "Jump to a scan, the map alone, bars, scan rate"),
    ("q", "Leave"),
)
# What some of them do to a run that is going on.
LIVE_HELP = {
    "Space": "Stay at this scan, or go back to the run as it goes",
    "Tab ,": "A table of the scans, or how it goes about it",
    "n p": "The next place something went wrong, or the one before",
    "m M": "Flag this scan in the log, or go to the last flagged",
    "q": "End the run. It asks before it does",
}


def _meanings(tape: Tape) -> list[tuple[str, str, str]]:
    """The marks there are, their colour, and what they mean."""
    marks = [
        ("●", AMBER, "Where it had you, grey once lost"),
        ("○", AMBER, "Where it could as easily have had you"),
    ]
    if tape.gps:
        marks += [
            (
                "◆",
                CYAN,
                "Where the GPS was. It has no part in the answers",
            ),
            (WRONG.mark, WRONG.ink, "Wrong by the GPS, as the report counts it"),
        ]
    return [*marks, (ARROWS[1, -1], TEXT, "At the edge: further out, that way")]


def _draw_help(canvas: Canvas, tape: Tape) -> None:
    others = LIVE_HELP if tape.live else {}
    keys = [(key, others.get(key, does)) for key, does in HELP if _there_is(key, tape)]
    marks = _meanings(tape)
    width = min(70, canvas.width - 2)
    # Over all but the line of the keys. In the smallest there is, the marks take the place of the
    # last one, the one to leave, which that line has.
    height = min(canvas.height - 1, len(keys) + len(marks) + 3)
    x, y = (canvas.width - width) // 2, max((canvas.height - height) // 2, 0)
    canvas.fill(x, y, width, height, PANEL)
    for at in range(y + 1, y + height - 1):
        canvas.put(x, at, "│", RULE)
        canvas.put(x + width - 1, at, "│", RULE)
    canvas.put(x, y, f"┌{'─' * (width - 2)}┐", RULE)
    canvas.put(x, y + height - 1, f"└{'─' * (width - 2)}┘", RULE)
    canvas.put(x + 2, y, " THE KEYS, AND THE MARKS ", WHITE, bold=True)
    for at, (key, does) in enumerate(keys, y + 1):
        canvas.put(x + 2, at, key, AMBER, bold=True)
        canvas.put(x + 13, at, does, TEXT, width=width - 15)
    for at, (mark, ink, means) in enumerate(marks, y + height - len(marks) - 1):
        canvas.put(x + 2, at, mark, ink, bold=True)
        canvas.put(x + 13, at, means, TEXT, width=width - 15)


def _said_of(tape: Tape, view: View) -> str:
    """What there is to say of a scan in a sentence, the words of the page where it has them."""
    moment = tape.moments[view.index]
    if view.said or tape.notice:
        return view.said or tape.notice
    if view.ways is not None:
        return f"As options: {as_options(tape, view.ways) or 'none, it is all as by default'}"
    if moment is NOT_YET:
        return "The first scan is of every channel, which takes a card about five seconds"
    if moment.blocked:
        return f"No card could scan: {moment.scan.reason or 'the log does not say why'}"
    said = _as_it_went(tape, view.index)
    return ". ".join(one for one in (*said, _of_the_answer(tape, view)) if one)


def _as_it_went(tape: Tape, index: int) -> list[str]:
    """What there is to say of a scan of a run that is taken as its log has it: that the run went
    about its answers otherwise from there on, that there is no answer, or that it comes out
    otherwise when it is worked out again."""
    if not isinstance(tape, Recorded) or not isinstance(tape.ways, AsRecorded):
        return []
    said, moment = [], tape.moments[index]
    first, ways = tape.rerun.went_by(index)
    if first == index > 0:
        said.append(f"From this scan on the run went about it {in_words(ways)}")
    if moment.unsaid:
        said.append("The log has no answer for this scan")
    if moment.again is not None:
        said.append(
            f"Worked out again it comes out otherwise: {moment.again}. So what it rested on is "
            "not known"
        )
    return said


def _of_the_answer(tape: Tape, view: View) -> str:
    """What there is to say of the answer of a scan, or of the GPS at it."""
    moment = tape.moments[view.index]
    if moment.why is not None:
        return moment.why
    other = None if moment.shown is None else otherwise(moment.shown)
    if other is not None:
        return other
    told = tape.moments[tape.told_of(view.index, view.playing)]
    if view.gps and isinstance(told.compared, str):
        which = "Not" if told is moment else f"The scan of {_time_of(told)} is not"
        return f"{which} set against the GPS: {told.compared}"
    if moment.shown is not None and moment.shown.place.coordinates is None:
        return "The map has no coordinates for this block, so there is nowhere to draw it"
    return ""


def _draw_little(canvas: Canvas, tape: Tape, view: View) -> None:
    """What there is to say of a scan where there is no room to draw anything."""
    moment = tape.moments[view.index]
    state = state_of(moment)
    canvas.put(0, 0, f"{_time_of(moment)}  {state.word}".strip(), state.ink, bold=True)
    if moment.shown is not None:
        canvas.put(0, 1, moment.shown.describe(), WHITE)
    against = moment.compared
    if view.gps and isinstance(against, Compared) and against.off_m is not None:
        canvas.put(0, 2, f"{against.off_m:.0f} m from the GPS", TEXT)
    doing, _, place = _state_of(tape, view)
    canvas.put(0, 3, "  ".join(one for one in (doing, place) if one), MUTED)
    leaves = "q ends the run" if tape.live else "q leaves"
    canvas.put(0, 4, view.said or f"The map takes {LEAST[0]} by {LEAST[1]}. {leaves}", MUTED)


# --- All of it --------------------------------------------------------------------


def _status(tape: Tape, view: View) -> tuple[str, str, str]:
    """What the run had to say at a scan, in a word, how old that is, and their colour."""
    state = state_of(tape.moments[view.index])
    if state is FIRST:
        return "WAITING", "First scan", MUTED
    if isinstance(tape, Live) and view.playing and tape.late:
        return "STALE", f"No scan for {how_long(tape.ago_s)}", CORAL
    since = tape.unanswered_s(view.index)
    if state is UNSAID:
        note = "Nobody knows what it said"
    elif state is PLACED:
        note = "Fresh estimate"
    elif state is UNSURE:
        note = "Two possible locations"
    elif state is HELD and since is not None:
        note = f"Last estimate {how_long(since)} ago"
    else:
        note = "No estimate" if since is None else f"No estimate for {how_long(since)}"
    return state.word.upper(), note, state.ink


def _how_often(tape: Tape, index: int) -> Row:
    """How long there is between scans, and what is usual when it is a lot longer than that.

    It was asked for, so it is not one of the lines to go where there is no room.
    """
    every = tape.every(index)
    if every is None:
        return Row("A scan every", "—")
    lately, usual = every
    if lately > SLOW * usual:
        return Row("A scan every", f"{lately:.1f} s > {usual:.1f} s", figure=AMBER)
    return Row("A scan every", f"{lately:.1f} s")


def _readings(tape: Tape, view: View, width: int, height: int) -> list[Row]:
    """What is said of a scan, a line for each thing, and the same lines for every scan.

    The answer, then the GPS, then what the answer was given on, or what was asked for in the
    place of those two (`_the_other`, `_the_radio`). A figure is always on the line it was on, so
    that going from one scan to the next shows which of them changed.
    """
    moment = tape.moments[view.index]
    shown, found = moment.shown, moment.found
    gap, rule = Row(spare=16), replace(RULED, spare=9)
    rows = [Row(_status(tape, view)[1]), gap]
    if shown is None:
        rows += [Row()] * 4
    else:
        place = shown.place
        street, start, end = named(place.name_from, place.name_to)
        rows += [
            Row(street or "Between marks", ink=WHITE, bold=True),
            Row(f"A  {start}" if end else "", ink=TEXT),
            Row(f"B  {end}" if end else "", ink=TEXT),
            Row("A → B", f"{place.fraction:.0%}", figure=AMBER, progress=place.fraction)
            if end
            else Row(),
        ]
    rows += [gap, rule]
    if view.other:
        return [*rows, *_the_other(tape, view)]
    if view.ways is not None:
        # Under the street, how far along it is goes before anything that is said of these. What
        # is over it, which the word over that has said already, goes before what comes of them.
        rows[3:] = [replace(row, spare=max(row.spare, 11)) for row in rows[3:]]
        rows[0] = replace(rows[0], spare=7)
        return [*rows, *_the_settings(tape, view, view.ways)]
    if view.radio:
        # The two gaps and the line after them are the first to go.
        return [*rows, *_the_radio(tape, view, width, height - len(rows) + 3)]
    if view.gps:
        rows += [*_by_the_gps(tape, view), rule]
    seconds = tape.run_of(view.index).standing.seconds
    cosine = found.rssi_cosine if found is not None else None
    # The log of a run does not say how many walks agreed on an answer (`said_from_json`).
    agree = "—" if shown is None or not shown.matches else str(shown.matches)
    recent = tape.moments[max(0, view.index + 1 - width) : view.index + 1]
    return [
        *rows,
        Row("BY THE WI-FI", ink=AMBER, bold=True, spare=4),
        Row("Match", "—" if found is None else f"{found.score:.0%}"),
        Row(f"Mean of {seconds:.0f} s", _over_a_while(tape, view.index)),
        Row("Walks that agree", agree, spare=3),
        Row("2 in 3 within", _within(shown)),
        Row("RSSI cosine", "—" if cosine is None else f"{cosine:.3f}", spare=6),
        Row(
            "Networks it knows",
            "—" if moment.blocked else f"{moment.known} of {moment.heard}",
            spare=1,
        ),
        _channels_swept(moment),
        *([_how_often(tape, view.index)] if view.rate else []),
        Row(
            f"Going {moment.travel.said}",
            "—" if moment.speed_ms is None else f"{moment.speed_ms:.1f} m/s",
            spare=5,
        ),
        replace(rule, spare=12),
        Row(
            "THE LAST SCANS",
            counted(len(recent), "scan"),
            AMBER,
            MUTED,
            bold=True,
            spare=12,
        ),
        Row(bars=recent, spare=12),
    ]


def _slider(canvas: Canvas, x: int, y: int, width: int, fraction: float) -> None:
    at = min(max(round(fraction * (width - 1)), 0), width - 1)
    canvas.put(x, y, "─" * at + "●", AMBER, bold=True)
    canvas.put(x + at + 1, y, "─" * (width - 1 - at), "#586b77")


def _draw_panel(canvas: Canvas, box: Box, tape: Tape, view: View) -> None:
    canvas.fill(*box, PANEL)
    pad = 2 if box.width >= 36 else 1
    x, end = box.x + pad, box.x + box.width - pad
    width, height = end - x, box.height - 2
    word, _, ink = _status(tape, view)
    canvas.put(box.x, box.y, "─" * box.width, blend(ink, PANEL, 0.7))
    canvas.put(x, box.y + 1, f"● {word}", ink, bold=True)
    rows = _fitted(_readings(tape, view, width, height), height)[:height]
    for y, row in enumerate(rows, box.y + 2):
        if row.left == RULED.left:
            canvas.put(x, y, "─" * width, row.ink)
            continue
        for at, one in enumerate(row.bars, end - len(row.bars)):
            canvas.mark(at, y, _bar(one) if one.found else "·", _seen(one, view.gps).ink)
        for at, one, ink in row.cells:
            canvas.put(x + at, y, one, ink, width=width - at)
        room = width - len(row.right) - 1 if row.right else width
        canvas.put(x, y, row.left, row.ink, bold=row.bold, width=room)
        canvas.put_right(end, y, row.right, row.figure, bold=row.figure != MUTED)
        if row.progress is not None:
            _slider(canvas, x + 6, y, width - 12, row.progress)


def _draw_heading(canvas: Canvas, top: int, tape: Tape, view: View) -> None:
    """What run it is, on a strip of so many lines, the last of which is ruled if there is room."""
    moment = tape.moments[view.index]
    y, end = int(top == 3), canvas.width - 2
    canvas.fill(0, 0, canvas.width, top, STRIP)
    if top > 1:
        canvas.put(0, y + 1, "─" * canvas.width, RULE)
    canvas.put(2, y, "◉  E N O D I A", AMBER, bold=True)
    what = "FIELD LIVE" if tape.live else "FIELD REPLAY"
    if isinstance(tape.ways, AsRecorded):
        what = "AS RECORDED"
    canvas.put(18, y, f"/  {what}", TEXT, bold=True)
    when = moment.scan.time
    if when is not None:
        canvas.put_right(end, y, _time_of(moment), WHITE, bold=True)
        canvas.put_right(end - 11, y, when.strftime("%d %b %Y").upper(), MUTED)
        end -= 25
    title = "".join(shortened(tape.title, end - 35))
    canvas.put_right(end, y, title, TEXT)


def _draw_left(canvas: Canvas, box: Box, tape: Tape, plan: Plan | None, view: View) -> None:
    """The map, or the table, with a line over it that says what its marks are."""
    x, y, end = box.x, box.y - 1, box.x + box.width
    canvas.put(x, y, "SCANS" if view.table else "SURVEY MAP", WHITE, bold=True)
    if view.table:
        _draw_table(canvas, box, tape, view)
        return
    if plan is None:
        said = "The map has no coordinates to draw. --geocode gives them."
        canvas.put(x, y + 2, said, MUTED, width=box.width)
        return
    if view.gps:
        canvas.put_right(end, y, "◆ GPS", CYAN)
        end -= 7
    canvas.put_right(end, y, "● Enodia", AMBER)
    end -= 10
    if view.access and end - x >= 30:
        canvas.put_right(end, y, HEARD, MINT)
        end -= len(HEARD) + 2
    if view.full:
        # With no panel to say it, the answer and what the run made of it are here.
        word, note, ink = _status(tape, view)
        shown = tape.moments[view.index].shown
        canvas.fill(x, y, end - x, 1, PAPER)
        canvas.put(x, y, f"● {word}", ink, bold=True, width=end - x)
        said = note if shown is None else shown.describe()
        canvas.put(x + len(word) + 4, y, said, TEXT, width=max(end - x - len(word) - 4, 0))
    elif view.matches:
        _draw_widths(canvas, x + 12, y, end)
    elif end - x >= 22:
        canvas.put(x + 14, y, counted(len(plan.blocks), "block"), MUTED, width=end - x - 14)
    canvas.fill(*box, GROUND)
    _draw_map(canvas, box, tape, plan, view)


def _of_the_map(tape: Tape) -> str:
    """What was left out of the map, or, of a run as its log has it, that it is another by now."""
    if not isinstance(tape, Recorded):
        return ""
    if tape.rerun.since:
        return "This walk and later left out" if tape.itself else "Later walks left out"
    if tape.itself:
        return "This walk left out"
    changed = isinstance(tape.ways, AsRecorded) and tape.rerun.changed
    return "The map has changed since" if changed else ""


def _draw_caption(canvas: Canvas, y: int, tape: Tape, plan: Plan | None, view: View) -> None:
    end = canvas.width - 2
    if view.gps:
        # The extra receive timestamp is the distinction between the two GPS log formats.
        fixes = ()
        if isinstance(tape, Recorded) and tape.rerun.beside is not None:
            fixes = tape.rerun.beside.fixes
        if isinstance(tape, Live) and tape.beside is not None:
            fixes = tape.beside.gps.fixes
        source = "GPS / Asterpipe" if fixes and fixes[0].received is not None else "GPS"
        if canvas.width < 70:
            source = "GPS"
        caption = f"{source}  ·  reference only"
        canvas.put_right(end, y, caption, CYAN)
        end -= len(caption) + 2
    if plan is not None and plan.credited and not view.table:
        canvas.put(2, y, "© OpenStreetMap contributors", MUTED)
    of_the_map = _of_the_map(tape)
    if of_the_map and end >= 33 + len(of_the_map):
        canvas.put_right(end, y, of_the_map, MUTED)


def _draw_all(canvas: Canvas, tape: Tape, plan: Plan | None, view: View) -> None:
    width, height = canvas.width, canvas.height
    roomy = height >= 34
    top = 3 if roomy else 2 if height >= 27 else 1
    # Two lines where there is room, or the other block an answer could be on, which is said by
    # the corners at its two ends, would be cut before the second.
    notes = 1 + (height >= 28)
    # And of the bars over the line of the run, which with the map alone is not there either.
    shown = view.bars and not view.full
    graph = (height >= WITH_BARS) + (height >= 34) + (height >= 40) if shown else 0
    run = 0 if view.full else graph + 1
    # In the smallest there is the line of the run gives its place to what there is to say.
    kept = int(top > 1 or view.full)
    below = height - max(top, 1 + kept) - 1 - notes - run
    side = 0 if view.full else min(max(round(width * 0.36), 30), 52)
    split = width - side
    if view.table and split < 52:
        split = width
    _draw_heading(canvas, top, tape, view)
    over = 3 if split != width else 4  # the panel begins a cell after the map
    _draw_left(canvas, Box(2, top + 1, split - over, below - top - 1), tape, plan, view)
    if split != width:
        _draw_panel(canvas, Box(split, top, side, below - top), tape, view)
    _draw_caption(canvas, below, tape, plan, view)
    _draw_state(canvas, below + 1, tape, view)
    if run:
        _draw_run(canvas, Box(2, below + 2, width - 4, run), tape, view)
    said = _said_of(tape, view)
    told = tape.moments[tape.told_of(view.index, view.playing)]
    # The panel says so where it has what the GPS says.
    unsaid = split == width or view.other or view.radio or view.ways is not None
    wrong = unsaid and view.gps and told.wrong and not (view.said or tape.notice)
    if wrong:
        which = "" if told is tape.moments[view.index] else f" at {_time_of(told)}"
        said = f"x {told.wrong}{which}   {said}"
    lines = textwrap.wrap(said, width - 4, max_lines=notes, placeholder=" …")
    for y, line in enumerate(lines, below + 1 + run + kept):
        canvas.fill(0, y, width, 1, PAPER)
        canvas.put(2, y, line, CORAL if wrong else TEXT)
    _draw_keys(canvas, height - 1 - roomy, width, tape, view)


def draw(tape: Tape, plan: Plan | None, view: View, width: int, height: int) -> Canvas:
    """The whole screen, as it is for one scan of a run."""
    small = width < LEAST[0] or height < LEAST[1]
    canvas = Canvas(width, height, TEXT, PAPER)
    if small:
        _draw_little(canvas, tape, view)
        view = replace(view, help=False)
    else:
        _draw_all(canvas, tape, plan, view)
    if view.help:
        _draw_help(canvas, tape)
    if view.jump is not None:
        canvas.fill(0, height - 1, width, 1, STRIP)
        canvas.put(1, height - 1, f"Jump to scan  {view.jump}▏   Enter go   Esc cancel", AMBER)
    return canvas


def _draw_widths(canvas: Canvas, x: int, y: int, end: int) -> None:
    """How alike each width of a block is, the ones there is room for before a cell."""
    for tenths, one in enumerate(WIDTHS):
        hundredths = round(100 * (SIMILARITY_FLOOR + tenths * TENTH))
        least = f"{hundredths}%"
        if x + 2 + len(least) <= end:
            canvas.put(x, y, one, _so_alike(hundredths))
            canvas.put(x + 2, y, least, MUTED)
        x += len(least) + 3
    like = "like this scan"
    canvas.put(x, y, like if x + len(like) <= end else "", MUTED)


# --- Going through it ---------------------------------------------------------------


class Terminal(Protocol):
    """What it takes to be looked at: `enodia.terminal.Screen`."""

    @property
    def size(self) -> tuple[int, int]: ...
    @property
    def ready(self) -> bool: ...
    def show(self, canvas: Canvas) -> None: ...
    def forget(self) -> None: ...
    def keys(self, wait_s: float, until: int | None = None) -> list[str]: ...


def _another_way(tape: Recorded, view: View) -> Recorded:
    """The walk gone through in the way that somebody wants, at the scan they were looking at."""
    wanted, view.wanted = view.wanted, None
    assert wanted is not None
    try:
        other = tape.again(wanted)
    except RunCheckError as exc:
        how = "shown as recorded" if isinstance(wanted, AsRecorded) else "worked out like that"
        view.said = f"It cannot be {how}: {exc}"
        return tape
    view.playing = False
    view.go(view.index if view.goal is None else view.goal, other)
    return other


def go_through_it(
    tape: Recorded,
    plan: Plan | None,
    screen: Terminal,
    clock: Callable[[], float] = time.monotonic,
    at: int = 0,
) -> None:
    """Show a run, a scan at a time, from one of its scans, until somebody has seen enough.

    It is one thing after another and no threads: some of the run is worked out, what there
    is of it is drawn, and the keyboard is looked at, some twenty times a second until the
    run is done, and after that only as often as there is something to see.

    Gone through in another way (`Ways`) it is another tape of the same walk. The first is
    worked out to its end too, once that one is, since the one is set against the other.
    """
    view = View(goal=at or None, table=plan is None, gps=tape.gps)
    if tape.ways == Ways() and tape.rerun.otherwise is not None:
        view.said = (
            f"The run itself went about it {tape.rerun.otherwise}. For what it said, press , and "
            "have Answers as recorded"
        )
    shown: tuple[tuple[int, int], View] | None = None  # what was asked for the last time
    many, last = (0, 0), 0.0  # and how much of the run there was, and when that was
    while True:
        if not tape.done:
            tape.work(clock() + WORK_S, clock)
        elif not tape.first.done:
            tape.first.work(clock() + WORK_S, clock)
        done = tape.done and tape.first.done
        view.settle(tape)
        now = clock()
        view.play(tape, now)
        asked = screen.size, replace(view)
        # What somebody asks for is drawn at once, and more of the run when there is some.
        there_is = len(tape.moments), len(tape.first.moments)
        more = there_is != many and (done or now - last >= DRAWN_S)
        if (asked != shown or more) and screen.ready:
            screen.show(draw(tape, plan, view, *asked[0]))
            shown, many, last = asked, there_is, now
        wait = IDLE_S
        if not done:
            wait = 0.0
        elif view.playing:
            wait = min(max(view.due - clock(), 0.0), IDLE_S)
        for key in screen.keys(wait):
            if key == REDRAW:
                screen.forget()
                shown = None
            elif not press(key, view, tape, clock()):
                return
            if view.wanted is not None:
                tape, shown = _another_way(tape, view), None


class Watching:
    """Somebody looking at a run while it goes on.

    A scan takes seconds, and nobody waits that long for a key to do something. So the radio is
    asked from a thread of its own (`during`), and that is all there is in it: the answers, the
    voice, the log and the GPS are seen to in this one, in the order they are without a screen,
    and the screen is seen to between them, in the time the run spends waiting. A terminal that
    does not take what it is sent is not waited for, so the run goes on as it would alone.
    """

    def __init__(
        self,
        tape: Live,
        plan: Plan | None,
        screen: Terminal,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.tape, self.plan, self.screen, self.clock = tape, plan, screen, clock
        self.view = View(playing=True, table=plan is None, gps=tape.gps)
        self._shown: tuple[object, ...] | None = None  # what the screen was drawn of

    def during(self, work: Callable[[], T]) -> T:
        """Have something done that takes its time, and see to the screen until it is.

        What comes of it is what would have come of calling it, an error included. Whoever
        leaves meanwhile does not wait for it, and then nothing comes of it.
        """
        over, tell = os.pipe()
        came: list[T] = []
        failed: list[BaseException] = []

        def does() -> None:
            try:
                came.append(work())
            except BaseException as exc:  # noqa: BLE001
                failed.append(exc)
            finally:
                os.close(tell)  # which wakes whoever waits at the other end of it

        threading.Thread(target=does, name="enodia-scan", daemon=True).start()
        try:
            while True:
                self._see_to_it(inf, over)
                if failed:
                    raise failed[0]
                if came:
                    return came[0]
        finally:
            os.close(over)

    def rest(self, seconds: float) -> None:
        """See to the screen for so long, which is what there is to do until the next scan."""
        until = self.clock() + seconds
        while self.clock() < until:
            self._see_to_it(until)

    def _see_to_it(self, until: float, over: int | None = None) -> None:
        """Draw what has changed, if anything has, and do what the keys ask for.

        It takes as long as there is to wait for a key, and no longer than until a time or until
        there is something to read from a file. Whoever leaves does it as Ctrl+C does.
        """
        now = self.clock()
        self.tape.catch_up(now)
        self.view.play(self.tape, now)
        size = self.screen.size
        asked = size, replace(self.view), self.tape.news
        if asked != self._shown and self.screen.ready:
            self.screen.show(draw(self.tape, self.plan, self.view, *size))
            self._shown = asked
        for key in self.screen.keys(min(max(until - self.clock(), 0.0), IDLE_S), over):
            if key == REDRAW:
                self.screen.forget()
                self._shown = None
            elif not press(key, self.view, self.tape, self.clock()):
                raise KeyboardInterrupt
            else:
                # From when it is done and not from when it was asked for. To go about it in
                # another way takes some seconds on a large map, and with as many of them as
                # what comes of it is said for, it was never seen.
                self.view.until = self.clock() + SAID_S
