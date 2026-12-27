"""Tests for the channel planner of `--sweep busy`. No radio: every round is made up here."""

import itertools
import math
from statistics import mean

import ifpeek
import pytest
from ifpeek import AccessPoint, WifiDaemon, WifiScan

from enodia.channels import (
    INTERVAL,
    REVISIT,
    ROUND,
    SHARE,
    Card,
    ChannelPlanner,
    NoSuchCard,
    closeness,
    heard_in,
    scan_with,
)

# A card with 2.4 GHz and the 5 GHz channels a card commonly has: 38 of them,
# about the number a sweep of every channel goes through.
CARD = frozenset(
    [2412 + 5 * n for n in range(13)]
    + [5180 + 20 * n for n in range(8)]
    + [5500 + 20 * n for n in range(12)]
    + [5745 + 20 * n for n in range(5)]
)
TWO_FOUR = frozenset(f for f in CARD if f < 3000)  # a card with 2.4 GHz only
_addresses = itertools.count(1)


def heard(frequency, dbm=-60, ago=0):
    """An access point on `frequency`, heard `ago` milliseconds before the call returned."""
    return AccessPoint(
        ssid=f"Red{frequency}",
        bssid=f"aa:bb:cc:dd:{next(_addresses) % 256:02x}:01",
        frequency=frequency,
        signal_dbm=dbm,
        signal_percent=70,
        security="psk",
        connected=False,
        seen_ms_ago=ago,
    )


def learned(interval=1.0, near=(), per_channel=0.1, asked_for=True):
    """A planner that has had one round of every channel of wlan0, which ended at 3.8 s."""
    planner = ChannelPlanner(interval, asked_for=asked_for)
    took = per_channel * len(CARD)
    networks = [heard(frequency, dbm) for frequency, dbm in near]
    assert planner.learn("wlan0", None, CARD, networks, took, took) is None
    return planner


def test_closeness_is_how_fast_a_level_moves_against_one_close_by():
    assert closeness(-50) == closeness(-30) == 1.0
    # With the reconciliation's exponent of 3, thirty decibels weaker is ten
    # times as far, and its level moves a tenth as fast.
    assert closeness(-80) == pytest.approx(0.1)
    assert closeness(-65) == pytest.approx(10**-0.5)


def test_a_round_keeps_what_it_heard_on_its_channels_in_its_own_time():
    swept = frozenset({2412, 2437})
    own = heard(2412, ago=100)
    edge = heard(2437, ago=500)
    kept = heard_in(
        [
            own,
            edge,  # at the very start of the round
            heard(2437, ago=501),  # before it: an earlier round's, or wpa_supplicant's leftover
            heard(2412, ago=None),  # iwd's view of one the kernel no longer holds
            heard(2422, ago=50),  # from a channel beside its own, far weaker than on it
            AccessPoint("Sin canal", None, None, -60, 70, "psk", False, 10),
        ],
        swept,
        0.5,
    )
    assert kept == [own, edge]


def test_the_first_round_sweeps_every_channel_and_learns_the_card():
    planner = ChannelPlanner(1.0)
    assert planner.plan("wlan0", 0.0) is None
    assert planner.learn("wlan0", None, CARD, [heard(2437)], 3.8, 3.8) is None
    assert planner.cards["wlan0"].channels == CARD
    assert planner.cards["wlan0"].per_channel == pytest.approx(0.1)
    # And from then on as many as fit in four fifths of a second, at a tenth each.
    chosen = planner.plan("wlan0", 3.8)
    assert chosen is not None and len(chosen) == int(SHARE * 1.0 / 0.1) == 8
    assert chosen < CARD


def test_a_round_is_the_channels_swept_longest_ago_and_then_the_busiest():
    planner = learned(near=[(2437, -50), (2437, -50), (5180, -80)])
    chosen = planner.plan("wlan0", 4.0)
    # Three of the eight are the ones swept longest ago, which is all of them
    # here, taken from the bottom: 38 channels at three a second come round
    # in thirteen seconds, within fifteen. Then the two where something was
    # heard, two close networks before one far one, and the rest by age.
    assert chosen == frozenset({2412, 2417, 2422, 2437, 5180, 2427, 2432, 2442})
    # Swept and heard nothing this time: the channel loses its claim.
    planner.learn("wlan0", chosen, chosen, [], 0.8, 4.8)
    assert 2437 not in planner.plan("wlan0", 5.0)


def walk(planner, seconds, busy, overhead=0.2, per_channel=0.1, start=0.0, card=CARD):
    """Rounds of `card` from `start` for `seconds`, each taking `overhead` plus
    `per_channel` a channel, hearing a close network on each `busy` channel it sweeps,
    with the wait the walk keeps between them: what is left of the planner's interval,
    the one it was asked for or the one it chose. Returns when each channel was swept,
    and how long each round took."""
    now, times, took = start, {frequency: [] for frequency in card}, []
    while now < start + seconds:
        chosen = planner.plan("wlan0", now)
        swept = card if chosen is None else chosen
        lasted = overhead + per_channel * len(swept)
        networks = [heard(f, -50, ago=int(lasted * 500)) for f in swept if f in busy]
        planner.learn("wlan0", chosen, swept, networks, lasted, now + lasted)
        for frequency in swept:
            times[frequency].append(now + lasted)
        took.append(lasted)
        now += max(planner.interval, lasted)
    return times, took


def gaps(moments):
    return [later - earlier for earlier, later in itertools.pairwise(moments)]


def in_turn(
    interval, seconds, cards=(CARD, CARD), busy=frozenset({2437}), stop=None, per_channel=0.1
):
    """Cards scanned one after another each cycle, as the walk scans them, with one
    planner for all of them, asked for `interval` or left to choose it with None. Each
    round takes a fifth of a second plus `per_channel` a channel, and hears a close
    network on each `busy` channel it sweeps, and the walk's own work takes a hundredth
    of a second after it. `cards` is the channels of each card, and `stop` when every
    card but the first stops scanning, if they do. Returns when each channel was swept,
    by whichever card, what each card swept in each cycle, and how long each cycle
    took, the wait after it left out."""
    planner = ChannelPlanner(interval)
    named = [(f"wlan{n}", channels) for n, channels in enumerate(cards)]
    swept_at = {frequency: [] for frequency in frozenset().union(*cards)}
    now, rounds, cycles = 0.0, [], []
    while now < seconds:
        started, rounds_of_cycle = now, []
        for name, channels in named:
            if stop is not None and name != "wlan0" and now >= stop:
                continue
            chosen = planner.plan(name, now)
            swept = channels if chosen is None else chosen
            lasted = 0.2 + per_channel * len(swept)
            networks = [heard(f, -50, 10) for f in swept if f in busy]
            planner.learn(name, chosen, swept, networks, lasted, now + lasted)
            for frequency in swept:
                swept_at[frequency].append(now + lasted)
            rounds_of_cycle.append(swept)
            now += lasted + 0.01
        rounds.append(rounds_of_cycle)
        cycles.append(now - started)
        now = max(now, started + planner.interval)
    return swept_at, rounds, cycles


def test_every_channel_comes_round_within_revisit_and_the_busy_ones_far_more_often():
    # Four busy channels and 34 quiet ones, a round a second, a tenth of a
    # second a channel and a fifth of one of asking and waiting each round:
    # made up, to the order of what a card takes.
    busy = frozenset({2412, 2437, 2462, 5180})
    times, took = walk(ChannelPlanner(1.0), 300, busy)
    assert all(max(gaps(times[f])) <= REVISIT for f in CARD)
    every_busy = [gap for f in busy for gap in gaps(times[f])]
    every_quiet = [gap for f in CARD - busy for gap in gaps(times[f])]
    assert mean(every_busy) < 2.0
    assert mean(every_quiet) > 8.0
    # Every round after the first fits in the interval, with the overhead learned.
    assert took[0] == pytest.approx(4.0)
    assert max(took[1:]) <= 1.0


def test_cards_share_the_interval_and_the_channels_out():
    # Two cards, a round of each every two seconds. Planned apart, each would have no
    # room for the busy channels at that, and would sweep every channel every round.
    # Planned together, a channel one card swept is swept for the other as well, and
    # each keeps half of them within REVISIT.
    busy = frozenset({2412, 2437, 2462, 5180})
    swept_at, rounds, cycles = in_turn(2.0, 300, busy=busy)
    assert max(cycles[1:]) <= 2.0
    assert all(max(gaps(swept_at[f])) <= REVISIT for f in CARD)
    # As often as one card alone at a round a second, from the second cycle on, after
    # the first round of each card has swept everything.
    since = [[when for when in swept_at[f] if when > cycles[0]] for f in busy]
    every_busy = [gap for moments in since for gap in gaps(moments)]
    assert mean(every_busy) < 1.4 and max(every_busy) <= 2.0 + 1e-9
    # The second card's round goes first to what the first one left: the channels swept
    # longest ago after the first one's, and the busy ones it did not sweep. Then, with
    # room to spare, to busy ones the first card swept a second before: nothing was heard
    # on the rest, so the planner has nothing to gain from them before their turn.
    for first, second in rounds[1:]:
        assert busy - first <= second
        assert first & second <= busy
    # Each with half as many channels a round as one card alone would sweep.
    alone, two = learned(interval=3.0), learned(interval=3.0)
    two.learn("wlan1", None, CARD, [], 3.8, 7.6)
    assert len(two.plan("wlan0", 7.6)) == len(alone.plan("wlan0", 7.6)) // 2


def test_cards_with_no_room_for_the_busy_channels_sweep_their_share_each():
    # Two cards at a round of each a second leave each one room for two or three
    # channels a round, no more than keeping its half of them within REVISIT takes.
    # Rounds of the oldest few alone would leave a channel for nearly ten seconds.
    # Half of them each, the oldest, takes them round in a little over four, and in
    # never more than five and a fifth with the rounds that measure again what a
    # channel takes: about as often as each card sweeping every one, in cycles half
    # as long.
    swept_at, rounds, _ = in_turn(1.0, 120)
    assert max(max(gaps(swept_at[f])) for f in CARD) < 6.0
    halves = [len(swept) for cycle in rounds[1:] for swept in cycle]
    assert max(set(halves), key=halves.count) == len(CARD) // 2


def test_a_card_with_fewer_channels_leaves_the_rest_to_the_others():
    # A card of 2.4 GHz only beside one of both bands: the 5 GHz channels are the
    # other card's alone, and come round within REVISIT all the same.
    swept_at, rounds, _ = in_turn(2.0, 300, cards=(CARD, TWO_FOUR))
    assert all(max(gaps(swept_at[f])) <= REVISIT for f in CARD)
    assert all(second <= TWO_FOUR for _, second in rounds)


def test_a_card_that_stops_scanning_hands_its_share_over_from_the_turn_it_misses():
    # Unplugged, blocked or failing: the other card takes its share over from its next
    # round, and keeps every channel within REVISIT by itself, the handover included.
    busy = frozenset({2412, 2437, 2462, 5180})
    swept_at, rounds, _ = in_turn(2.0, 300, busy=busy, stop=60.0)
    assert all(max(gaps(swept_at[f])) <= REVISIT for f in CARD)
    assert [len(cycle) for cycle in rounds[-3:]] == [1, 1, 1]


def test_a_card_that_misses_a_turn_has_its_share_back_with_its_next_round():
    planner = learned(interval=3.0)
    planner.learn("wlan1", None, CARD, [], 3.8, 7.6)
    now, sizes = 7.6, []
    # wlan1's scan fails once, and then it is back.
    turns = [("wlan0", True), ("wlan1", False), ("wlan0", True), ("wlan1", True), ("wlan0", True)]
    for card, scans in turns:
        chosen = planner.plan(card, now)
        sizes.append(len(chosen))
        if scans:
            took = 0.2 + 0.1 * len(chosen)
            planner.learn(card, chosen, chosen, [], took, now + took)
            now += took
        now += 0.01
    shared, _, alone, _, again = sizes
    # The round after the turn it missed is as many channels as fit one card alone,
    # nearly twice as many, and the one after it is back is half of that again.
    assert alone > 1.5 * shared
    assert again < 0.6 * alone


def test_a_card_that_gives_up_leaves_the_others_planning():
    planner = learned()
    planner.learn("wlan1", None, CARD, [heard(2412)], 3.8, 7.6)
    note = planner.learn("wlan1", planner.plan("wlan1", 7.6), None, [], 0.4, 8.0)
    assert note == (
        "the radio does not say which channels a scan swept, so this card sweeps every "
        "channel from now on."
    )
    assert planner.plan("wlan1", 8.0) is None
    # And the other has every channel to keep within REVISIT, since what this one
    # sweeps cannot be told.
    assert planner.plan("wlan0", 8.0) is not None


def test_an_interval_with_no_room_for_the_busy_channels_sweeps_every_channel():
    times, took = walk(ChannelPlanner(0.0), 120, frozenset({2437}))
    # A sweep of every channel after another, four seconds each, and not rounds of
    # one channel each, which would take the 38 round in eleven seconds.
    assert all(max(gaps(times[f])) <= 4.3 + 1e-9 for f in CARD)
    # Bar a round of the channel swept longest ago every REVISIT seconds or so,
    # which measures again what a channel takes.
    measuring = [lasted for lasted in took if lasted < 1.0]
    assert measuring == pytest.approx([0.3] * len(measuring))
    assert 0 < len(measuring) <= 120 / REVISIT
    assert len(measuring) + took.count(4.0) == len(took)


def test_a_slow_round_keeps_the_busy_channels_waiting_only_for_a_while():
    planner = learned()
    chosen = planner.plan("wlan0", 4.0)
    # Eight channels in four seconds, five times what they take: the daemon busy
    # with something of its own. At that a round has no room for the busy channels,
    # so every channel is swept instead.
    planner.learn("wlan0", chosen, chosen, [], 4.0, 8.0)
    assert planner.plan("wlan0", 8.0) is None
    # Until the rounds of the oldest, every REVISIT seconds, find a channel taking
    # what it did, and the rounds of some channels come back, the busy one in them.
    times, took = walk(planner, 120, frozenset({2437}), start=8.0)
    assert took.count(4.0) > 3
    assert max(took[-20:]) <= 1.0
    assert max(gaps([when for when in times[2437] if when > 108])) <= 2.0


def test_an_interval_long_enough_for_every_channel_sweeps_them_all():
    assert learned(interval=5.0).plan("wlan0", 4.0) is None


def test_with_no_interval_asked_for_a_round_is_a_third_of_the_channels():
    planner = ChannelPlanner()
    # The interval of a walk that asks for none, before a round of some channels is
    # planned: the first round is of every channel, as that walk's are.
    assert planner.interval == INTERVAL
    assert planner.plan("wlan0", 0.0) is None
    assert planner.learn("wlan0", None, CARD, [heard(2437)], 3.8, 3.8) is None
    assert planner.interval == INTERVAL
    chosen = planner.plan("wlan0", 3.8)
    assert chosen is not None and len(chosen) == math.ceil(len(CARD) / ROUND) == 13
    # And the interval is the one that round is SHARE of: thirteen channels, at the tenth
    # of a second the first round took each.
    planner.learn("wlan0", chosen, chosen, [], 1.5, 5.3)
    assert planner.interval == pytest.approx(13 * 0.1 / SHARE)
    # One that was asked for is the one kept, whatever the rounds take.
    asked = learned(interval=1.0)
    again = asked.plan("wlan0", 3.8)
    asked.learn("wlan0", again, again, [], 1.5, 5.3)
    assert asked.interval == 1.0


def test_left_to_choose_the_planner_has_the_busy_channels_in_every_round():
    # Four busy channels and 34 quiet ones, a tenth of a second a channel and a fifth of
    # one of asking and waiting each round, and nobody saying how often: rounds of
    # thirteen channels, a second and a half each, which is four fifths of the 1.875
    # seconds from one to the next.
    busy = frozenset({2412, 2437, 2462, 5180})
    planner = ChannelPlanner()
    times, took = walk(planner, 300, busy)
    assert took[0] == pytest.approx(4.0)
    assert took[1:] == pytest.approx([1.5] * (len(took) - 1))
    assert planner.interval == pytest.approx(1.5 / SHARE)
    assert all(max(gaps(times[f])) <= REVISIT for f in CARD)
    every_busy = [gap for f in busy for gap in gaps([when for when in times[f] if when > 10])]
    assert max(every_busy) == pytest.approx(1.5 / SHARE)


@pytest.mark.parametrize(("overhead", "per_channel"), [(0.2, 0.1), (0.15, 0.05), (0.5, 0.11)])
def test_the_round_chosen_is_the_same_on_any_card_and_the_interval_is_what_it_takes(
    overhead, per_channel
):
    # What a channel takes differs from card to card, and so does what it takes to ask,
    # so the interval that suits one card is too short for another and too long for a
    # third. The round is what is chosen, and its interval comes out of the card: 1.875
    # seconds here, one second and 2.4.
    planner = ChannelPlanner()
    _, took = walk(planner, 120, frozenset({2437}), overhead, per_channel)
    a_round = overhead + 13 * per_channel
    assert took[1:] == pytest.approx([a_round] * (len(took) - 1))
    assert planner.interval == pytest.approx(a_round / SHARE)


def test_a_card_of_fewer_channels_has_a_shorter_round_to_itself():
    # Five of the thirteen channels of 2.4 GHz, and not the thirteen that are a third of
    # a card of both bands, which would be every one of them every time.
    planner = ChannelPlanner()
    times, took = walk(planner, 120, frozenset({2437}), card=TWO_FOUR)
    assert took[1:] == pytest.approx([0.7] * (len(took) - 1))
    assert planner.interval == pytest.approx(0.7 / SHARE)
    assert all(max(gaps(times[f])) <= REVISIT for f in TWO_FOUR)


def test_left_to_choose_two_cards_sweep_a_third_of_their_share_each():
    # Half of the channels are each card's to keep, so a round is seven of them, a third
    # of nineteen, and the cycle is both rounds: 0.9 seconds each, and 2.25 from one
    # cycle to the next. Two cards scan one after the other, and do what one does.
    busy = frozenset({2412, 2437, 2462, 5180})
    swept_at, rounds, cycles = in_turn(None, 300, busy=busy)
    assert all(len(first) == len(second) == 7 for first, second in rounds[1:])
    assert cycles[-1] == pytest.approx(2 * (0.9 + 0.01))
    assert all(max(gaps(swept_at[f])) <= REVISIT for f in CARD)
    # Each busy channel by both cards every cycle, as when the interval is asked for.
    last = swept_at[2437][-5:]
    assert last[-1] - last[-3] == pytest.approx(2 * 0.9 / SHARE)
    assert last[-3] - last[-5] == pytest.approx(2 * 0.9 / SHARE)


def test_left_to_choose_the_cards_share_out_what_each_of_them_can_sweep():
    # A card of 2.4 GHz only beside one of both bands: half of 2.4 GHz each and 5 GHz the
    # first card's alone, 31 channels and a half against six and a half, and a third of
    # each a round.
    swept_at, rounds, _ = in_turn(None, 300, cards=(CARD, TWO_FOUR))
    assert [len(swept) for swept in rounds[-1]] == [11, 3]
    assert all(max(gaps(swept_at[f])) <= REVISIT for f in CARD)
    # And when the second card stops, the first has every channel, and a third of them.
    swept_at, rounds, _ = in_turn(None, 300, stop=60.0)
    assert [len(swept) for swept in rounds[-1]] == [13]
    assert all(max(gaps(swept_at[f])) <= REVISIT for f in CARD)


def test_a_card_whose_scans_fail_has_none_of_the_interval_the_planner_chooses():
    planner = learned(interval=None)
    planner.learn("wlan1", None, CARD, [], 3.8, 7.6)
    now = 7.6

    def cycle(scanning):
        nonlocal now
        for card in ("wlan0", "wlan1"):
            chosen = planner.plan(card, now)
            if card in scanning:
                took = 0.1 * len(chosen)
                now += took
                planner.learn(card, chosen, chosen, [], took, now)

    cycle({"wlan0", "wlan1"})
    assert planner.interval == pytest.approx(2 * 7 * 0.1 / SHARE)
    # wlan1 is asked every cycle and cannot scan. After the turn it misses, the round
    # planned for it is none of the interval, which is what wlan0's takes by itself,
    # thirteen channels now that every one is its own to keep.
    cycle({"wlan0"})
    cycle({"wlan0"})
    assert planner.interval == pytest.approx(13 * 0.1 / SHARE)
    # And it has its share of both again once it has had a round.
    cycle({"wlan0", "wlan1"})
    cycle({"wlan0", "wlan1"})
    assert planner.interval == pytest.approx(2 * 7 * 0.1 / SHARE)


def test_a_card_that_sweeps_every_channel_walks_at_the_interval_of_a_walk_that_does():
    # A round of every channel is not planned by the clock, so there is nothing to choose
    # an interval by. A card that cannot be told what to sweep is `--sweep all`, and has
    # its interval too.
    planner = learned(interval=None)
    chosen = planner.plan("wlan0", 4.0)
    planner.learn("wlan0", chosen, chosen, [], 1.3, 5.3)
    assert planner.interval == pytest.approx(13 * 0.1 / SHARE)
    planner.learn("wlan0", planner.plan("wlan0", 5.3), None, [], 1.3, 6.6)
    assert planner.cards["wlan0"].full_only and planner.plan("wlan0", 6.6) is None
    planner.learn("wlan0", None, None, [], 3.8, 10.4)
    assert planner.interval == INTERVAL


def test_a_daemon_that_sweeps_every_channel_whatever_it_is_asked_walks_as_one_that_does():
    # Asked for thirteen channels, it sweeps all 38. The round that was planned is not the
    # round there was, so there is nothing to choose an interval by: the walk is the one
    # of `--sweep all`, at its interval, and not one sweep of everything after another at
    # the pace of the rounds that were asked for.
    planner = learned(interval=None)
    for now in (4.0, 9.0, 14.0):
        chosen = planner.plan("wlan0", now)
        assert chosen is not None and len(chosen) == 13
        planner.learn("wlan0", chosen, CARD, [], 3.8, now + 3.8)
        assert planner.interval == INTERVAL
    # Nor is a round that cannot say what it swept the one that was planned.
    planner = learned(interval=None)
    planner.learn("wlan0", planner.plan("wlan0", 4.0), None, [], 1.3, 5.3)
    assert planner.interval == INTERVAL


def test_a_card_that_cannot_scan_is_asked_again_no_sooner_than_the_interval():
    # The planner is not told of a round that could not be done, so its interval is
    # what it was: the walk's own from the first cycle, and never none at all, which
    # would have the loop ask a radio switched off as fast as it can be asked.
    planner = ChannelPlanner()
    for now in (0.0, 0.01, 0.02):
        assert planner.plan("wlan0", now) is None
        assert planner.interval == INTERVAL
    # And once rounds were planned, the interval of the last of them.
    planner = learned(interval=None)
    chosen = planner.plan("wlan0", 4.0)
    planner.learn("wlan0", chosen, chosen, [], 1.3, 5.3)
    for now in (5.3, 7.0, 30.0):
        planner.plan("wlan0", now)
        assert planner.interval == pytest.approx(13 * 0.1 / SHARE)


def test_a_round_of_the_whole_of_a_share_is_not_waited_for_either():
    # Two cards at four tenths of a second a channel, too slow for a third of a share
    # to leave room for the busy channels: one sweeps the whole of its share, nineteen
    # channels, while the other measures again what a channel takes, turn and turn
    # about. The whole of a share is not a round planned by the clock, so it is none of
    # the interval, and the cycles are all of the 400 seconds walked, with no wait.
    _, rounds, cycles = in_turn(None, 400, per_channel=0.4)
    assert all(sorted(len(swept) for swept in cycle) == [7, 19] for cycle in rounds[1:])
    assert sum(cycles) >= 400


def test_a_card_too_slow_for_a_third_of_its_channels_sweeps_every_one():
    # At three tenths of a second a channel, thirteen channels take four seconds, and in
    # the five from one such round to the next the channels swept longest ago would fill
    # it. No room for the busy ones, as at an interval too short for the card: a sweep of
    # every channel after another, bar the round every REVISIT seconds or so that
    # measures again what a channel takes.
    _, took = walk(ChannelPlanner(), 240, frozenset({2437}), per_channel=0.3)
    every, measuring = 0.2 + 0.3 * len(CARD), 0.2 + 0.3 * 13
    assert all(lasted in (pytest.approx(every), pytest.approx(measuring)) for lasted in took)
    assert 0 < sum(lasted < every - 1 for lasted in took) <= 240 / REVISIT


def test_a_round_that_took_no_time_leaves_room_for_every_channel():
    # By a clock that did not move: a channel takes nothing, and fitting channels into
    # the interval at that would divide by nought.
    planner = ChannelPlanner(1.0)
    planner.learn("wlan0", None, CARD, [], 0.0, 3.8)
    assert planner.cards["wlan0"].per_channel == 0.0
    assert planner.plan("wlan0", 4.0) is None


def test_a_pause_longer_than_revisit_sweeps_every_channel_again():
    # A suspend, or a radio switched off: every channel is out of date at once.
    planner = learned()
    assert planner.plan("wlan0", 3.8 + REVISIT) is not None
    assert planner.plan("wlan0", 3.8 + REVISIT + 0.1) is None


def test_a_channel_asked_for_and_not_swept_waits_its_turn():
    # The daemon refused the round, or the kernel had the channel switched off.
    planner = learned()
    first = planner.plan("wlan0", 4.0)
    assert planner.learn("wlan0", first, frozenset(), [], 0.1, 4.1) is None
    assert not planner.plan("wlan0", 4.2) & first


def test_what_a_channel_takes_is_learned_from_rounds_of_some_channels():
    planner = learned()
    chosen = planner.plan("wlan0", 4.0)
    planner.learn("wlan0", chosen, chosen, [], 0.2 * len(chosen), 5.6)
    assert planner.cards["wlan0"].per_channel == pytest.approx(0.15)
    # A round of every channel spreads the asking and waiting over all of them,
    # and would make one look cheaper than it is in a round of eight.
    planner.learn("wlan0", None, CARD, [heard(2412)], 3.8, 10.0)
    assert planner.cards["wlan0"].per_channel == pytest.approx(0.15)


def test_a_radio_that_does_not_say_what_it_swept_gets_every_channel_and_says_so_once():
    planner = learned()
    note = planner.learn("wlan0", planner.plan("wlan0", 4.0), None, [], 0.8, 4.8)
    assert note == (
        "the radio does not say which channels a scan swept, so this card sweeps every "
        "channel from now on."
    )
    assert planner.cards["wlan0"].full_only and planner.plan("wlan0", 5.0) is None
    assert planner.learn("wlan0", None, None, [], 3.8, 9.0) is None


def test_a_kernel_that_gives_no_ages_gets_every_channel():
    planner = ChannelPlanner(1.0)
    note = planner.learn("wlan0", None, CARD, [heard(2412, ago=None)], 3.8, 3.8)
    assert note is not None and "the kernel gave no network an age" in note
    assert planner.plan("wlan0", 4.0) is None
    # Not in a round of some channels, where every network the daemon lists can
    # be one the round did not listen for.
    planner = learned()
    chosen = planner.plan("wlan0", 4.0)
    outside = next(iter(CARD - chosen))
    assert planner.learn("wlan0", chosen, chosen, [heard(outside, ago=None)], 0.8, 4.8) is None
    assert not planner.cards["wlan0"].full_only


def test_a_daemon_that_sweeps_more_than_it_was_asked_is_named_once():
    planner = learned()
    chosen = planner.plan("wlan0", 4.0)
    note = planner.learn("wlan0", chosen, CARD, [], 3.8, 7.8)
    assert note == (
        "asked to sweep 8 channels, the Wi-Fi daemon swept 38. Only wpa_supplicant, and iwd "
        "in developer mode (iwd -E), sweep the channels they are asked for."
    )
    assert planner.learn("wlan0", planner.plan("wlan0", 8.0), CARD, [], 3.8, 11.8) is None
    # It goes on planning: such a round heard every channel, which is no harm.
    assert not planner.cards["wlan0"].full_only
    # And the daemon is the same for every card, so another card is not told it again.
    planner.learn("wlan1", None, CARD, [], 3.8, 15.6)
    assert planner.learn("wlan1", planner.plan("wlan1", 15.6), CARD, [], 3.8, 19.4) is None


def test_a_daemon_that_sweeps_more_than_it_was_asked_is_not_named_to_rounds_by_default():
    # --sweep left out, the command line's default: such a daemon is a walk that sweeps
    # every channel, which the preflight says. The planning goes on just the same.
    planner = learned(asked_for=False)
    assert planner.learn("wlan0", planner.plan("wlan0", 4.0), CARD, [], 3.8, 7.8) is None
    assert not planner.cards["wlan0"].full_only
    assert planner.plan("wlan0", 8.0) is not None
    # What the radio itself cannot say is said all the same.
    note = planner.learn("wlan0", planner.plan("wlan0", 8.0), None, [], 0.8, 8.8)
    assert note is not None and "the radio does not say which channels a scan swept" in note


def sweeping(listed):
    """A daemon that sweeps what it is asked for, or the whole card for None, at an eighth
    of a second a channel, and lists `listed` whatever it swept; with its clock, and what it
    was asked for, in order."""
    now = [0.0]
    asked = []

    def scan(frequencies):
        asked.append(frequencies)
        swept = CARD if frequencies is None else frequencies
        now[0] += 0.125 * len(swept)
        return WifiScan(listed, swept)

    return scan, (lambda: now[0]), asked


def test_a_round_is_swept_as_planned_and_keeps_what_it_heard_itself():
    # The walk's and --locate --watch's: the first round of a card sweeps every
    # channel and is kept whole, and the next ones sweep what is planned and keep
    # what they heard themselves on it.
    near = heard(2437, dbm=-50, ago=100)
    earlier = heard(5180, ago=None)  # listed with no reading of when, as iwd lists an old one
    scan, clock, asked = sweeping([near, earlier])
    planner = ChannelPlanner(1.0)
    assert planner.sweep("wlan0", scan, clock) == (WifiScan([near, earlier], CARD), None)
    assert asked == [None] and planner.cards["wlan0"].channels == CARD
    found, note = planner.sweep("wlan0", scan, clock)
    chosen = asked[1]
    assert chosen is not None and chosen < CARD and 2437 in chosen and note is None
    assert found == WifiScan([near], chosen)


def test_a_card_keeps_its_last_round_as_it_went_for_the_log_to_say():
    # What it asked for and how long it took, which the log writes beside what it swept.
    scan, clock, asked = sweeping([heard(2437, dbm=-50, ago=100)])
    planner = ChannelPlanner(1.0)
    planner.sweep("wlan0", scan, clock)
    card = planner.cards["wlan0"]
    assert (card.asked, card.took) == (None, 0.125 * len(CARD))
    planner.sweep("wlan0", scan, clock)
    chosen = asked[1]
    assert chosen is not None and card.asked == chosen
    assert card.took == pytest.approx(0.125 * len(chosen))
    # A round that could not be done is no round, and the last one stays the last.
    assert planner.sweep("wlan0", lambda frequencies: None, clock) == (None, None)
    assert card.asked == chosen and card.took == pytest.approx(0.125 * len(chosen))


def test_a_round_that_could_not_be_done_is_no_round():
    # The planner is not told of it, so the card's next round is still its first,
    # of every channel. A scan that answers None has said why itself, as the
    # walk's does, and one that raises is for the caller to count as refused.
    planner = ChannelPlanner(1.0)
    asked = []

    def failing(frequencies):
        asked.append(frequencies)
        return None

    def refusing(frequencies):
        asked.append(frequencies)
        raise RuntimeError("daemon gone")

    assert planner.sweep("wlan0", failing, lambda: 0.0) == (None, None)
    with pytest.raises(RuntimeError, match="daemon gone"):
        planner.sweep("wlan0", refusing, lambda: 1.0)
    assert asked == [None, None] and "wlan0" not in planner.cards


def test_a_round_that_cannot_say_what_it_swept_is_kept_as_one_that_swept_nothing():
    # Read as a scan that swept everything, it would have every network on the
    # channels it left out gone.
    scan, clock, asked = sweeping([heard(2437, dbm=-50, ago=100)])
    planner = ChannelPlanner(1.0)
    planner.sweep("wlan0", scan, clock)

    def silent(frequencies):
        return WifiScan(scan(frequencies).access_points, None)

    found, note = planner.sweep("wlan0", silent, clock)
    assert asked[1] is not None and found == WifiScan([], frozenset())
    assert note is not None and "does not say which channels a scan swept" in note


def test_the_interval_can_be_asked_for_again_and_what_was_learned_stays():
    planner = ChannelPlanner(4.0, asked_for=False)
    planner.cards["wlan0"] = card = Card(channels={2412, 2437}, per_channel=0.1)
    planner.ask_for(2.0)
    assert (planner.chooses, planner.interval, planner.asked_for) == (False, 2.0, True)
    planner.ask_for(None)
    assert (planner.chooses, planner.interval) == (True, INTERVAL)
    assert planner.cards == {"wlan0": card} and not planner.cannot
    # Once no card can be told, asking for the busy ones again changes nothing.
    card.full_only = True
    assert planner.cannot and not ChannelPlanner().cannot


def daemon_with(monkeypatch, answer, has=("wlan0",), name="iwd"):
    """A daemon that answers every scan with `answer`, and scans with the cards in `has`.
    What it was asked comes back: each scan, and each card it was asked whether it has."""
    scans, cards = [], []

    def wifi_scan(interface=None, fresh=False, frequencies=None):
        scans.append((interface, fresh, frequencies))
        return answer if interface in has else WifiScan([], None)

    def wifi_daemon(interface=None):
        cards.append(interface)
        return WifiDaemon(name, interface if interface in has else None, False)

    monkeypatch.setattr(ifpeek, "wifi_scan", wifi_scan)
    monkeypatch.setattr(ifpeek, "wifi_daemon", wifi_daemon)
    return scans, cards


def test_a_scan_is_what_the_daemon_heard_with_the_card(monkeypatch):
    answer = WifiScan([heard(2437)], frozenset({2437}))
    scans, cards = daemon_with(monkeypatch, answer)
    assert scan_with("wlan0", fresh=True, frequencies=frozenset({2437})) is answer
    assert scan_with("wlan0") is answer
    assert scans == [("wlan0", True, frozenset({2437})), ("wlan0", False, None)]
    # It heard something, so there is nothing to doubt, and the daemon is asked nothing.
    assert cards == []


def test_a_scan_that_heard_nothing_is_a_scan_where_the_daemon_has_the_card(monkeypatch):
    # A street with no Wi-Fi on it, which there are: the answer is kept as it came.
    for answer in (WifiScan([], None), WifiScan([], frozenset()), WifiScan([], frozenset({2412}))):
        _, cards = daemon_with(monkeypatch, answer)
        assert scan_with("wlan0", fresh=True) is answer
        assert cards == ["wlan0"]


@pytest.mark.parametrize("daemon", ["iwd", "NetworkManager", "wpa_supplicant"])
def test_a_daemon_with_no_such_card_scanned_nothing(monkeypatch, daemon):
    # It answers as a daemon that scanned and heard nothing does, whichever it is, and
    # that went into the log as a street with no Wi-Fi on it.
    scans, cards = daemon_with(monkeypatch, WifiScan([heard(2437)], None), name=daemon)
    with pytest.raises(NoSuchCard, match=f"^{daemon} has no such interface to scan with$"):
        scan_with("wlan9", fresh=True)
    assert scans == [("wlan9", True, None)] and cards == ["wlan9"]
    # And it is the failure of a scan, to whatever catches one.
    assert issubclass(NoSuchCard, RuntimeError)


def test_an_ifpeek_that_says_so_itself_is_the_same_card_that_cannot_scan(monkeypatch):
    # ifpeek after 1.7.2 raises for a card the daemon does not have, where it answered
    # with a scan of nothing. It is said in the same words, so that a walk reads the
    # same whichever ifpeek it was made with, and the daemon is not asked a second time.
    class NoWifiInterface(RuntimeError):
        def __init__(self, daemon, interface=None):
            super().__init__(daemon, interface)
            self.daemon, self.interface = daemon, interface

        def __str__(self):
            return f"{self.daemon} has no Wi-Fi interface named {self.interface!r} to scan with"

    def wifi_scan(interface=None, fresh=False, frequencies=None):
        raise NoWifiInterface("wpa_supplicant", interface)

    monkeypatch.setattr(ifpeek, "NoWifiInterface", NoWifiInterface, raising=False)
    monkeypatch.setattr(ifpeek, "wifi_scan", wifi_scan)
    monkeypatch.setattr(ifpeek, "wifi_daemon", lambda card: pytest.fail("asked a second time"))
    with pytest.raises(NoSuchCard, match=r"^wpa_supplicant has no such interface to scan with$"):
        scan_with("wlan9", fresh=True)

    # Whatever else it raises is the reason as it stands, and no card that is not there.
    def silent(interface=None, fresh=False, frequencies=None):
        raise RuntimeError("D-Bus call failed: no answer from the daemon in 10 s")

    monkeypatch.setattr(ifpeek, "wifi_scan", silent)
    for known in (True, False):
        if not known:  # the ifpeek that has no such error, as 1.7.2
            monkeypatch.delattr(ifpeek, "NoWifiInterface")
        with pytest.raises(RuntimeError, match="no answer from the daemon") as raised:
            scan_with("wlan0", fresh=True)
        assert not isinstance(raised.value, NoSuchCard)


def test_a_daemon_that_cannot_say_whether_it_has_the_card_is_not_taken_at_its_word(monkeypatch):
    daemon_with(monkeypatch, WifiScan([], None))

    def gone(interface=None):
        raise RuntimeError("no Wi-Fi daemon on D-Bus")

    monkeypatch.setattr(ifpeek, "wifi_daemon", gone)
    with pytest.raises(RuntimeError, match="no Wi-Fi daemon on D-Bus"):
        scan_with("wlan0", fresh=True)
