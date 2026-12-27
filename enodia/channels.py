"""Which channels a cycle sweeps, where the Wi-Fi daemon can be told: the busy ones often,
and every one now and then.

A scan of every channel takes about five seconds on a card that sweeps 2.4 and 5 GHz, a
little over a tenth of a second for each, and the channels do not carry the street
equally: how many networks are on each, and how close, differs from one channel to the
next and from one street to the next. Sweeping the busy ones more often hears more of the
street more often, and each network on them from more places along it, which is what
placing a network is made of. What each round sweeps is planned here, card by card, from
what the rounds before it heard, and `ifpeek.wifi_scan` asks the daemon for it (`--sweep
busy`, the default on the walk and with `--locate --watch`). Only wpa_supplicant and iwd in
developer mode can be told; any other sweeps everything whatever it is asked.

A round is as many channels as fit in SHARE of the interval, at what a channel has been
taking the card. Some of them are the channels swept longest ago, as many as it takes for
the card's share of the channels to come round again within REVISIT seconds: routers come
into range on quiet channels as well, and the next pass over the channel finds them. The
rest are the channels where the most was heard close by (`closeness`), for longest: a
network's level moves fastest close to it, so those are the channels where one more second
between two looks loses the most.

The cards of a walk scan one after another, and share the interval out between them and
the channels as well. A channel one card swept is swept, so the next card's round goes
first to what the first one left, and each card keeps its share of the channels within
REVISIT, a channel that two cards sweep counting half for each. A card that missed its
turn, unplugged, blocked or failing, has no share until it has a round again, and the
others take it over meanwhile.

Every channel of a card is swept by its first round, which is how the planner learns which
ones the card has, and by a round after a pause longer than REVISIT, a suspend or a radio
switched off, after which all of them are out of date at once. And a round that would have
no room for the busy channels, at an interval too short for the card or shared out between
cards, sweeps the whole of the card's share instead, the oldest channels of it: rounds of
the oldest few take longer to go round them all, since every round pays the same asking
and waiting.

With no interval asked for, the planner chooses one, from the other end: a round is one
channel in ROUND of the card's share of them, and the interval is what such rounds take the
cards, over SHARE. An interval in seconds is a different round on every card, since what a
channel takes differs from one card to the next. One second was thirteen channels a round
on the card the second Dolores outing was walked with, and is five on the card of
`samples/sweep_simulation`, where five did worse than the twelve of two seconds. A third of
the channels is about that round on either, whatever it takes: a second or so on the one
card and two on the other. Where no card sweeps a round that was chosen for it, the
interval is INTERVAL, that of a walk that sweeps every channel: to begin with, and all
along under a daemon that cannot be told what to sweep.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from fractions import Fraction

import ifpeek
from ifpeek import AccessPoint, WifiScan

from enodia.netlog import counted, seen_network
from enodia.reconcile import PATH_LOSS_EXPONENT

INTERVAL = 5.0  # seconds from one cycle to the next, of a walk that asks for none
REVISIT = 15.0  # seconds: the longest a channel goes unswept, where the interval leaves room
SHARE = 0.8  # of the interval: what a round of chosen channels is planned to take
ROUND = 3  # a round is one channel in this many of a card's share, with no interval asked for
NEAR_DBM = -50.0  # a network heard this strongly is as close as counts
SMOOTHING = 0.5  # how far each round moves the estimate of what a channel takes


def closeness(dbm: float) -> float:
    """How fast the level of a network heard at `dbm` moves as one walks, against one heard
    at NEAR_DBM or stronger, which is 1.

    The level falls with the logarithm of the distance, in the log-distance model that
    `reconcile` weighs sightings by, so it moves as fast as one over the distance, and ten
    times the path-loss exponent in decibels weaker is ten times as far: at -80 dBm a
    tenth as fast as at -50.
    """
    return min(1.0, 10 ** ((dbm - NEAR_DBM) / (10 * PATH_LOSS_EXPONENT)))


class NoSuchCard(RuntimeError):
    """The Wi-Fi daemon was asked to scan with a card it does not have."""


def scan_with(
    card: str, fresh: bool = False, frequencies: AbstractSet[int] | None = None
) -> WifiScan:
    """What the Wi-Fi daemon hears with `card`, which is what `ifpeek.wifi_scan` answers,
    unless the daemon has no such card: then it is a NoSuchCard, and no scan.

    A daemon asked to scan with a card it does not have answers with no network and
    not a word more, which is what a street with no Wi-Fi on it answers. A walk begun
    with `-i` and a name typed wrong wrote down a scan of nothing every cycle, all the
    way round, and so does one whose card comes unplugged in the backpack: networks
    that were there are then gone to whatever reads the log, and the stretch is one
    where nothing is heard. `--preflight` said of such a card that the daemon scanned
    and found no networks, and that it was ready to go.

    So an answer with nothing in it is asked about before it is taken for a street: the
    daemon says which card it would scan with by that name, and with none there was no
    scan. One that cannot be asked is not taken at its word either, and whatever it
    raises is the reason. An answer with a network in it is asked nothing, which is
    every scan but the rare one, so a walk is no slower for this.

    An ifpeek after 1.7.2 says so itself, by raising `NoWifiInterface` where it answered
    with nothing. That is the same card that cannot scan, and it is said in the same
    words, so that a walk reads the same whichever ifpeek it was made with. The one
    before it is still asked, for as long as it may be the one installed.

    This is the scan of the walk, of `--locate` and of `--preflight`, which has to try
    what the walk will try.
    """
    try:
        found = ifpeek.wifi_scan(interface=card, fresh=fresh, frequencies=frequencies)
    except getattr(ifpeek, "NoWifiInterface", ()) as told:
        # Both by `getattr`: 1.7.2 is an ifpeek that may be the one installed, and it has
        # neither the error nor, to whatever checks these lines, the `daemon` it names.
        daemon = getattr(told, "daemon")  # noqa: B009
        raise NoSuchCard(f"{daemon} has no such interface to scan with") from told
    if not found.access_points:
        daemon = ifpeek.wifi_daemon(card)
        if daemon.interface is None:
            raise NoSuchCard(f"{daemon.name} has no such interface to scan with")
    return found


def heard_in(
    access_points: Sequence[AccessPoint], swept: AbstractSet[int], took: float
) -> list[AccessPoint]:
    """The access points a round heard on the channels it swept, in the `took` seconds it took.

    The daemon answers with its whole view, and on a channel the round did not sweep that
    is what earlier rounds heard: iwd with no age for it, since it has the kernel let go
    of whatever a scan did not hear, and wpa_supplicant with an age older than the round.
    Recorded as this round's, those would be heard again where the round ended. So would
    an access point on a swept channel that wpa_supplicant goes on listing for at least a
    scan after it was last heard. And one on a channel beside a swept one is heard from it
    too, filed under its own channel, at a level far below the one it has there: one was
    measured at -57 dBm on its channel and -93 dBm from others. That is left for the round
    that sweeps its own channel.
    """
    within = took * 1000
    return [
        ap
        for ap in access_points
        if ap.frequency in swept and ap.seen_ms_ago is not None and ap.seen_ms_ago <= within
    ]


@dataclass(frozen=True)
class Scanning:
    """How a run is asked to scan, which can change from one scan to the next, and whether what
    comes of it is said aloud."""

    sweep: str = "busy"  # or "all"
    interval: float | None = None  # seconds, or None for as often as such scans can come
    voice: bool = True


@dataclass
class Card:
    """What the planner has learned of one card."""

    channels: set[int] = field(default_factory=set)  # every frequency it was heard to sweep
    per_channel: float | None = None  # seconds a channel takes it, by its rounds so far
    measured: float = -math.inf  # when one of its rounds last measured that
    last: float = -math.inf  # when its last round ended
    full_only: bool = False  # every round of it sweeps everything from now on
    whole: bool = False  # the round planned for it is the whole of its share of the channels
    takes: float = 0.0  # seconds the round planned for it is to take: none, for every channel
    # Its last round as it went, for the log to have beside what it swept: the frequencies
    # it asked for, or None for every one, and the seconds it took.
    asked: frozenset[int] | None = None
    took: float | None = None


class ChannelPlanner:
    """What every card of a walk sweeps, round after round, and what the rounds taught it."""

    def __init__(self, interval: float | None = None, asked_for: bool = True) -> None:
        """:param interval: seconds from the start of one cycle to the start of the next, or
        None for the planner to choose them. `interval` is then what it has chosen so far,
        for the caller to keep: what the rounds of the cards scanning are to take between
        them, over SHARE, and INTERVAL while none of them sweeps a round chosen for it.
        :param asked_for: whether the operator asked for these rounds (`--sweep busy`) or
        has them by default. Only one who asked is told that the daemon swept more than it
        was asked for: under a daemon that cannot be told, the default comes to a walk that
        sweeps every channel, with nothing the operator did wrong, and `--preflight` is
        where the reason is given, before the walk rather than in the middle of it."""
        self.chooses = interval is None
        self.interval = INTERVAL if interval is None else interval
        self.asked_for = asked_for
        self.cards: dict[str, Card] = {}  # by interface
        self._asked: dict[int, float] = {}  # when each channel was last asked for, of any card
        self._near: dict[int, float] = {}  # how much was heard close by on it then
        self._last = -math.inf  # when the last round of any card ended
        self._told: set[str] = set()

    def ask_for(self, interval: float | None) -> None:
        """Have the rounds from the next one on come at another interval, or None for the
        planner to choose it. What it has learned of the cards and of the channels it keeps.
        Not while a round is going on, which is planned and learned from by the one there is."""
        self.chooses = interval is None
        self.interval = INTERVAL if interval is None else interval
        self.asked_for = True

    @property
    def cannot(self) -> bool:
        """Whether no card can be told what to sweep, as far as the rounds so far have said."""
        cards = list(self.cards.values())  # which a round that is going on may add to
        return bool(cards) and all(card.full_only for card in cards)

    def plan(self, card: str, now: float) -> frozenset[int] | None:
        """The frequencies `card` is to sweep in a round that starts at `now`, or None for
        every one.

        The cards scan one after another, so the interval is shared out between them, a
        round of each, of the same length, and so are the channels. With no interval asked
        for it is the other way about: the round is one channel in ROUND of the card's
        share of them, and the interval is what such rounds take the cards (`learn`).
        """
        state = self.cards.get(card)
        if state is None:
            return None
        state.whole, state.takes = False, 0.0
        # Not before a round has said what a channel takes the card, and not when one said
        # it takes nothing, by a clock that did not move: there is room for every channel.
        if state.full_only or not state.per_channel:
            return None
        if now - self._last > REVISIT:
            return None
        # The cards scanning, as far as can be told: the ones that finished a round since
        # this one last did, and this one. They take their turns one after another, so a
        # card that missed its turn since, unplugged, blocked or failing, has none of the
        # interval and none of the channels, and the others take its share over from their
        # next round on, until it has a round again.
        active = [
            other for name, other in self.cards.items() if name == card or other.last > state.last
        ]
        # Its share of the channels, which it keeps within REVISIT: each of its channels
        # counts for one over how many of the cards planned for sweep it. In fractions,
        # so that a share of a whole number of channels is that number exactly where it
        # is rounded up to the channels of a round of the whole of it, below.
        planned = [other for other in active if not other.full_only and other.per_channel]
        share = sum(
            (
                Fraction(1, sum(channel in other.channels for other in planned))
                for channel in state.channels
            ),
            Fraction(0),
        )
        if self.chooses:
            fits = max(1, math.ceil(share / ROUND))
        else:
            fits = max(1, int(SHARE * self.interval / len(active) / state.per_channel))
        if fits >= len(state.channels):
            return None
        # How often a round comes: every interval, or as often as one round of each
        # card can when the interval is shorter than that. And with no interval asked
        # for, as often as this round and the ones last planned for the other cards
        # leave it, at SHARE.
        if self.chooses:
            others = sum(other.takes for other in active if other is not state)
            period = (fits * state.per_channel + others) / SHARE
        else:
            period = max(self.interval, len(active) * fits * state.per_channel)
        due = math.ceil(share * period / REVISIT)
        age = {channel: now - self._asked[channel] for channel in state.channels}
        oldest = sorted(state.channels, key=lambda channel: (-age[channel], channel))
        if due >= fits and now - state.measured <= REVISIT:
            # No room for the busy channels. Rounds of the oldest alone would go round
            # the card's share in turn, each paying for its asking and waiting, and a sweep
            # of the whole of it goes round sooner: every channel for one card, the oldest
            # half of them for each of two. Except once every REVISIT seconds, when a round
            # of the oldest measures again what a channel takes: rounds that were slow for
            # a reason of their own can have made it look dearer than it is, and sweeps of
            # the whole share would never find that out.
            whole = math.ceil(share)
            if whole >= len(state.channels):
                return None
            state.whole, state.takes = True, whole * state.per_channel
            return frozenset(oldest[:whole])
        due = min(due, fits)
        busiest = sorted(
            oldest[due:],
            key=lambda channel: (-self._near[channel] * age[channel], -age[channel], channel),
        )
        state.takes = fits * state.per_channel
        return frozenset(oldest[:due] + busiest[: fits - due])

    def learn(
        self,
        card: str,
        asked: frozenset[int] | None,
        swept: frozenset[int] | None,
        access_points: Sequence[AccessPoint],
        took: float,
        now: float,
    ) -> str | None:
        """Take in a round of `card`: it asked for `asked` (None: every channel), the
        kernel said it swept `swept`, the daemon listed `access_points`, and it took `took`
        seconds, to `now`. Returns what to tell the operator about it, the first time there
        is anything.

        A channel asked for counts as swept whether it was or not, and swept by whichever
        card. A round can come back with less than it asked for because the kernel does
        not sweep a channel it has switched off, or because the daemon refused the round,
        and either way the channel is better asked for again in its turn than at once,
        round after round.

        An interval that is the planner's to choose is chosen here, once the round is in:
        what the rounds planned for the cards scanning are to take between them, over
        SHARE. The cards scanning are the ones that finished a round since this one last
        did, and this one, so a card whose scans fail has none of it. A round of every
        channel is not planned by the clock, nor is one of the whole of a card's share,
        nor one that swept what it was not asked for or cannot say what it swept, and
        none of them counts: they come one after another, as they do at an interval too
        short for them, and cards that have nothing else are a walk that sweeps every
        channel, at its interval.
        """
        self._last = now
        state = self.cards.setdefault(card, Card())
        since, state.last = state.last, now
        state.asked, state.took = asked, took
        if swept is None or (asked is not None and swept - asked):
            state.takes = 0.0  # not the round that was planned, whatever it took
        if self.chooses:
            scanning = [
                other for other in self.cards.values() if other is state or other.last > since
            ]
            planned = sum(other.takes for other in scanning if not other.whole)
            self.interval = planned / SHARE if planned else INTERVAL
        if state.full_only:
            return None
        if swept is None:
            # And without what it swept, a round of some channels cannot be told from a
            # round of all of them, which is how a scan that does not say is read.
            return self._give_up(card, "the radio does not say which channels a scan swept")
        if asked is None and access_points and all(ap.seen_ms_ago is None for ap in access_points):
            # Without an age, what a round heard cannot be told from what earlier rounds
            # did (`heard_in`), and every round would come out empty.
            return self._give_up(card, "the kernel gave no network an age")
        state.channels |= swept
        for channel in swept | (asked or frozenset()):
            self._asked[channel] = now
            self._near.setdefault(channel, 0.0)
        near = dict.fromkeys(swept, 0.0)
        for ap in heard_in(access_points, swept, took):
            network = seen_network(ap)
            if network.frequency in near and network.has_signal:
                near[network.frequency] += closeness(network.strength)
        self._near.update(near)
        # Rounds of every channel only to begin with: one carries the same few tenths of
        # a second of asking and waiting as a round of three channels, spread over forty.
        # And so does a round of the whole of the card's share, which is that for one card.
        if swept and not state.whole and (asked is not None or state.per_channel is None):
            cost = took / len(swept)
            if state.per_channel is None:
                state.per_channel = cost
            else:
                state.per_channel += SMOOTHING * (cost - state.per_channel)
            state.measured = now
        if asked is not None and swept - asked and self.asked_for:
            return self._tell(
                "overswept",
                f"asked to sweep {counted(len(asked), 'channel')}, the Wi-Fi daemon swept "
                f"{len(swept)}. Only wpa_supplicant, and iwd in developer mode (iwd -E), "
                "sweep the channels they are asked for.",
            )
        return None

    def sweep(
        self,
        card: str,
        scan: Callable[[frozenset[int] | None], WifiScan | None],
        clock: Callable[[], float],
    ) -> tuple[WifiScan | None, str | None]:
        """A round of `card` over the channels planned for it, and what the round itself
        heard on them, with what to tell the operator about it, the first time there is
        anything.

        `scan` asks the daemon to sweep the frequencies it is handed, or every one for
        None, and `clock` says when, in seconds, the round starts and ends. A scan that
        answers None, or raises, could not be done, and the planner is not told of it: a
        card that missed its turn has no round. The walk's scan answers None and says why
        itself, and `--locate --watch`'s raises, to be counted among the cards that
        refused.

        A round of some channels comes back with what the round itself heard (`heard_in`),
        since the daemon answers with its whole view and the rest of it is earlier
        rounds'. One that cannot say what it swept is taken to have swept nothing: read as
        a scan that swept everything, which is how a scan that does not say is read, the
        networks of every channel it left out would be counted gone.
        """
        started = clock()
        chosen = self.plan(card, started)
        found = scan(chosen)
        if found is None:
            return None, None
        ended = clock()
        took = ended - started
        note = self.learn(card, chosen, found.swept, found.access_points, took, ended)
        if chosen is None:
            return found, note
        swept = found.swept if found.swept is not None else frozenset()
        return WifiScan(heard_in(found.access_points, swept, took), swept), note

    def _give_up(self, card: str, why: str) -> str | None:
        self.cards[card].full_only = True
        return self._tell(f"full {card}", f"{why}, so this card sweeps every channel from now on.")

    def _tell(self, about: str, note: str) -> str | None:
        """`note`, unless the operator was already told `about` this."""
        if about in self._told:
            return None
        self._told.add(about)
        return note
