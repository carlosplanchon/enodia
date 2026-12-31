"""Two logs of one walk, made with two sets of equipment, set against each other."""

from dataclasses import replace

import pytest
from test_geotag import at, gps, jsonl, route
from test_replay import fingerprints, in_view, spot, unwrapped

from enodia import cli
from enodia.compare import (
    CLOCKS_AGREE_S,
    HELD_S,
    PAIRS_TO_TELL,
    SAME_MOMENT_S,
    WHICH_UNIT,
    CompareError,
    Readings,
    Side,
    as_options,
    asked_for,
    band_of,
    between,
    clock_lag,
    compare_logs,
    differences,
    format_comparison,
    levels_of,
    made_with,
    moment,
    paired,
    readings,
    recorded_with,
    two_cards,
)
from enodia.fingerprint import TRAVELS, Place, write_map
from enodia.netlog import read_log, records_for_outing
from enodia.replay import RunCheckError, Ways
from enodia.track import GpsTrack

PACE = 1.4  # metres a second, down Calle Real
A_WALK = 600  # seconds of it


def hears(metres, lower=0, floor=-200):
    """What a card hears that far down the street: every level `lower` decibels under what
    the one the map was made with reads, the routers with an odd number on 5 GHz, and
    nothing that comes in under `floor`."""
    return [
        one | {"signal_dbm": level, "frequency": 5180 if number % 2 else 2412}
        for one in in_view(metres)
        if (level := one["signal_dbm"] - lower) >= floor
        for number in [int(one["ssid"][1:])]
    ]


def walked(
    outing="a",
    late=0.0,
    phase=0.0,
    every=2,
    seconds=A_WALK,
    where=lambda second: PACE * second,
    first=None,
    **card,
):
    """The scans of a walk down the street, as one set of equipment logs them.

    A scan every `every` seconds from `phase`, by a clock that is `late` seconds ahead, and
    the `first` of them with what that scan alone says.
    """
    rows = [
        {
            "time": at(second + phase + late).isoformat(timespec="milliseconds"),
            "event": "scan",
            "outing": outing,
            "cycle": cycle,
            "networks": hears(where(second + phase), **card),
        }
        for cycle, second in enumerate(range(0, seconds, every), 1)
    ]
    rows[0] |= first or {}
    return rows


def side(tmp_path, name, rows):
    path = jsonl(tmp_path / f"{name}.jsonl", rows)
    return Side(name, records_for_outing(read_log(path)))


def two(tmp_path, other=None, mine=None, **card):
    """The walk as two sets logged it, each scanning at the moments the other did."""
    first = side(tmp_path, "a", mine or walked())
    second = side(tmp_path, "b", other or walked("b", **card))
    return first, second


# --- how far apart two cards read ----------------------------------------------------


def test_two_cards_are_as_far_apart_as_they_heard_the_same_networks_at_the_same_moments(
    tmp_path,
):
    # Both were at the same place at every moment, so what the pairs are apart by is the
    # cards' own.
    found = compare_logs(*two(tmp_path, lower=6))
    levels = found.levels
    assert levels.offset_db == 6
    assert levels.low_db == levels.high_db == 6
    assert PAIRS_TO_TELL <= levels.strong < levels.pairs
    assert set(levels.bands) == {"2.4 GHz", "5 GHz"}
    assert all(apart == 6 and many >= PAIRS_TO_TELL for apart, many in levels.bands.values())
    assert sum(many for _, many in levels.bands.values()) == levels.strong
    told = unwrapped(format_comparison(found))
    assert f"A read 6 dB above B, at the median of {levels.strong:,} pairs" in told
    assert "By band: 2.4 GHz +6 dB (" in told
    assert "--card-offset -6 hears a map as B hears one made with A" in told
    assert "and --card-offset 6 as A hears one made with B" in told
    # And the other way about it is the same number, below.
    back = compare_logs(*reversed(two(tmp_path, lower=6)))
    assert back.levels.offset_db == -6
    assert "A read 6 dB below B" in format_comparison(back)
    # A second out of step is a metre and a half down the street, and what its levels
    # change by in that: as much up for the routers ahead as down for the ones behind.
    late = compare_logs(*two(tmp_path, other=walked("b", phase=1.0, lower=6)))
    assert late.levels.offset_db == pytest.approx(6, abs=1.5)
    assert late.levels.low_db < 6 < late.levels.high_db


def test_one_card_taken_twice_reads_the_same_and_the_report_says_no_more(tmp_path):
    found = compare_logs(*two(tmp_path))
    assert found.levels.offset_db == 0
    told = unwrapped(format_comparison(found))
    assert "A and B read the same, at the median of" in told
    assert "--card-offset" not in told


def test_a_card_that_misses_the_faint_ones_is_not_taken_to_read_nearer_for_it(tmp_path):
    # What is left of the faint networks on a card with a floor is the readings that came
    # out high, so the pairs that tell are the strong ones, on the mean of the two.
    found = compare_logs(*two(tmp_path, lower=6, floor=-80))
    assert found.levels.offset_db == 6
    mine, theirs = found.heard
    assert mine.networks > theirs.networks and found.both == theirs.networks
    assert (mine.alone, theirs.alone) == (mine.networks - theirs.networks, 0)
    assert mine.strongest_dbm is not None and theirs.strongest_dbm is None
    assert mine.bands["2.4 GHz"] + mine.bands["5 GHz"] == mine.networks
    assert found.scanning[0].networks > found.scanning[1].networks
    told = format_comparison(found)
    assert "that the other never heard" in told and "on 5 GHz" in told
    assert "on 6 GHz" not in told


def test_too_few_strong_pairs_say_nothing_of_the_cards(tmp_path):
    found = compare_logs(*two(tmp_path, mine=walked(seconds=12), other=walked("b", seconds=12)))
    assert found.levels.offset_db is None and 0 < found.levels.strong < PAIRS_TO_TELL
    assert found.clocks.lag_s is None and not found.clocks.moved
    told = unwrapped(format_comparison(found))
    assert f"Too little to say how far apart they read: {found.levels.strong} pairs" in told
    assert "Too little was heard by both to check one clock against the other" in told


def test_a_reading_is_when_the_card_heard_it_and_one_listed_again_is_one_reading(tmp_path):
    # A daemon goes on listing what it heard a while ago, each time a little older. One
    # with no level in dBm, and one that cannot be told from another, are no reading.
    def scan(second, ago, level=-50, **more):
        network = in_view(0)[0] | {"signal_dbm": level, "seen_ms_ago": ago} | more
        return {
            "time": at(second).isoformat(),
            "event": "scan",
            "outing": "a",
            "networks": [network],
        }

    rows = [scan(10, 1000), scan(12, 3000, -52), scan(14, 500, -60)]
    rows += [scan(16, 0, None), scan(18, 0, bssid="", ssid="")]
    log = jsonl(tmp_path / "a.jsonl", rows)
    (heard,) = readings(records_for_outing(read_log(log))).values()
    assert heard.when == [at(9).timestamp(), at(13.5).timestamp()]
    assert heard.dbm == [-50.0, -60.0] and heard.band == "2.4 GHz"


def test_a_reading_is_in_one_pair_with_the_nearest_of_the_other_within_a_moment():
    def heard(*when):
        return {"x": Readings(list(when), [-50.0 - at for at in range(len(when))], "5 GHz")}

    # Each with the nearest of the other, where it is the nearest to that one too: the
    # second reading of the first is nearest the one its first is paired with, and that
    # is not handed the next one along.
    assert paired(heard(10, 11), heard(10.4, 13)) == [(-50.0, -50.0, "5 GHz")]
    assert paired(heard(10, 11), heard(10.4)) == [(-50.0, -50.0, "5 GHz")]
    assert paired(heard(10.4), heard(10, 11)) == [(-50.0, -50.0, "5 GHz")]
    # Two sets that scan in turn, each as near to the scan before as to the one after:
    # every reading with the one before it, and none in two pairs.
    in_turn = paired(heard(10, 12, 14), heard(11, 13, 15))
    assert in_turn == [(-51.0, -50.0, "5 GHz"), (-52.0, -51.0, "5 GHz")]
    assert paired(heard(10), heard(10 + SAME_MOMENT_S + 0.1)) == []
    # With the clock of the second taken to be seven seconds ahead.
    assert paired(heard(10), heard(17.5), 7.0) == [(-50.0, -50.0, "5 GHz")]
    assert paired(heard(10), {"y": heard(10)["x"]}) == []
    assert levels_of([]).offset_db is None


@pytest.mark.parametrize(
    ("frequency", "band"),
    [(2412, "2.4 GHz"), (2484, "2.4 GHz"), (5180, "5 GHz"), (5955, "6 GHz"), (None, None)],
)
def test_a_frequency_is_on_one_of_three_bands(frequency, band):
    assert band_of(frequency) == band


# --- the clocks ----------------------------------------------------------------------


@pytest.mark.parametrize("late", [40.0, -12.0, 7.0])
def test_how_the_clocks_stood_is_told_by_what_both_heard_and_the_second_is_read_by_the_first(
    tmp_path, late
):
    as_it_was = compare_logs(*two(tmp_path, lower=6))
    found = compare_logs(*two(tmp_path, other=walked("b", late=late, lower=6)))
    assert found.clocks.lag_s == late
    assert found.clocks.moved and not found.clocks.one_machine
    assert found.levels.offset_db == 6
    # Read by the clock of the first, the second is the log it was with the clocks alike.
    assert found.levels == as_it_was.levels
    assert (found.start, found.end) == (as_it_was.start, as_it_was.end) == (at(0), at(598))
    assert [one.time for one in found.second.records] == [
        one.time for one in as_it_was.second.records
    ]
    told = unwrapped(format_comparison(found))
    way, read = ("ahead of", "earlier") if late > 0 else ("behind", "later")
    assert f"the clock of B was {abs(found.clocks.lag_s):g} s {way} that of A" in told
    assert f"The times of B are read as {abs(found.clocks.lag_s):g} s {read} than its log" in told


def test_clocks_that_are_within_what_can_be_told_are_left_as_they_are(tmp_path):
    first, second = two(tmp_path, other=walked("b", late=1.0))
    found = compare_logs(first, second)
    assert abs(found.clocks.lag_s) <= CLOCKS_AGREE_S and not found.clocks.moved
    assert found.second is second
    assert "their clocks were within 2 s of each other" in unwrapped(format_comparison(found))


def test_two_logs_of_one_start_of_one_machine_are_on_one_clock(tmp_path):
    # Two cards on one laptop: nothing to look for, whatever each of them heard.
    def aboard(rows, boot):
        return [row | {"boot_id": boot, "boottime": 5000.0 + at} for at, row in enumerate(rows)]

    mine = aboard(walked(), "b1")
    found = compare_logs(*two(tmp_path, mine=mine, other=aboard(walked("b", late=30.0), "b1")))
    assert found.clocks.one_machine and found.clocks.lag_s == 0 and not found.clocks.moved
    assert "One machine wrote both" in format_comparison(found)
    other = compare_logs(*two(tmp_path, mine=mine, other=aboard(walked("b", late=30.0), "b2")))
    assert not other.clocks.one_machine and other.clocks.lag_s == pytest.approx(30, abs=1.0)


def test_two_walks_that_heard_the_same_street_at_no_one_time_are_not_one_walk(tmp_path):
    # Up the street and down it at once: the same routers, and their levels alike at no
    # one setting of the clocks more than at another.
    def down(second):
        return PACE * (A_WALK - second)

    slow = {"every": 1, "seconds": A_WALK}
    first = side(tmp_path, "a", walked(**slow))
    second = side(tmp_path, "b", walked("b", where=down, **slow))
    with pytest.raises(CompareError, match="they are not of one walk"):
        compare_logs(first, second)


def test_logs_with_no_time_in_common_and_logs_with_no_scans_are_refused(tmp_path):
    first = side(tmp_path, "a", walked(seconds=60))
    later = side(tmp_path, "b", walked("b", late=3600.0, seconds=60, where=lambda at: 900.0))
    with pytest.raises(CompareError, match="the two logs have no time in common"):
        compare_logs(first, later)
    untimed = [{"event": "scan", "outing": "c", "networks": hears(0)}]
    with pytest.raises(CompareError, match=r"^c: no timestamped scans found"):
        compare_logs(first, side(tmp_path, "c", untimed))
    assert clock_lag({}, {}) is None


# --- how each scanned ----------------------------------------------------------------


def test_how_each_scanned_is_through_the_time_both_did(tmp_path):
    mine = walked(seconds=120)
    for row in mine:
        row |= {"took_ms": 1900, "swept": [2412, 2437, 5180], "asked": [2412]}
    failed = {"time": at(61).isoformat(), "event": "scan_failed", "outing": "a", "reason": "busy"}
    after = {"time": at(500).isoformat(), "event": "scan_failed", "outing": "a", "reason": "busy"}
    other = walked("b", phase=20.0, every=5, seconds=60)
    found = compare_logs(*two(tmp_path, mine=[*mine, failed, after], other=other))
    first, second = found.scanning
    # From the first scan of the second to its last, and the scans of the first in that time.
    assert (found.start, found.end) == (at(20), at(75))
    assert (first.scans, first.failed, first.every_s, first.took_s, first.channels) == (
        28,
        1,
        2.0,
        1.9,
        3,
    )
    assert (second.scans, second.failed, second.every_s) == (12, 0, 5.0)
    assert second.took_s is None and second.channels is None
    told = format_comparison(found)
    assert "Two logs of one walk, both scanning for 55 s of it, from 17:00:20 to 17:01:15" in told
    for row in (
        "  scans                                             28                12",
        "  a scan every                                   2.0 s             5.0 s",
        "  a scan took                                    1.9 s                 -",
        "  channels swept by a scan                           3                 -",
        "  times a card could not scan                        1                 0",
    ):
        assert row in told
    quiet = format_comparison(compare_logs(*two(tmp_path)))
    assert "could not scan" not in quiet and "both scanning for 9 min 58 s of it" in quiet


# --- what each was made with ---------------------------------------------------------

CARD = {
    "interface": "wlan0",
    "bus": "pci",
    "id": "1234:5678",
    "subsystem_id": "1234:0001",
    "revision": "20",
    "driver": "iwlwifi",
    "driver_version": None,
    "firmware": "fw-77",
    "antennas": {"available_tx": 3, "available_rx": 3, "tx": 3, "rx": 3},
    "daemon": "iwd",
    "takes_frequencies": False,
}
DONGLE = {
    "interface": "wlan1",
    "bus": "usb",
    "id": "abcd:0002",
    "subsystem_id": None,
    "revision": None,
    "driver": "mt7921u",
    "driver_version": "1.2",
    "firmware": "fw-2024",
    "antennas": {"available_tx": 3, "available_rx": 3, "tx": 1, "rx": 3},
    "daemon": "wpa_supplicant",
    "takes_frequencies": True,
}
RECORDED = {
    "enodia_version": "0.16.0",
    "git_commit": None,
    "git_dirty": None,
    "ifpeek_version": "0.7.0",
    "os": "Some Linux",
    "kernel": "6.12.1",
    "wifi_cards": ["iwlwifi 1234:5678"],
    "radios": [CARD],
    "equipment": "in the backpack",
    "sweep": "busy",
    "requested_interval_s": 1.0,
    "fresh": True,
}


def recorded(**said):
    return {"capture": RECORDED | said}


def test_what_each_was_made_with_is_what_its_first_scan_says(tmp_path):
    other = recorded(
        radios=[DONGLE],
        kernel="6.12.4",
        equipment="antenna on a cable, on the shoulder",
        walker="Ana",
        sweep="all",
        requested_interval_s=5,
        fresh=False,
    )
    first, second = two(
        tmp_path, mine=walked(first=recorded()), other=walked("b", phase=1.0, first=other)
    )
    assert made_with(first) == [
        ("card", "iwlwifi 1234:5678 on pci, variant 1234:0001, revision 20"),
        ("firmware", "fw-77"),
        ("antennas", "2 to receive with and 2 to send with"),
        ("daemon", "iwd, which sweeps every channel whatever it is asked for"),
        ("system", "Some Linux, kernel 6.12.1, Enodia 0.16.0, ifpeek 0.7.0"),
        ("asked for", "--sweep busy --interval 1"),
        ("equipment", "in the backpack"),
    ]
    assert made_with(second)[-1] == ("walked by", "Ana")
    assert made_with(second)[:4] == [
        ("card", "mt7921u abcd:0002 on usb, driver 1.2"),
        ("firmware", "fw-2024"),
        ("antennas", "2 to receive with and 2 to send with, set to use 2 and 1"),
        ("daemon", "wpa_supplicant, which sweeps the channels it is asked for"),
    ]
    assert made_with(second)[5] == ("asked for", "--sweep all --interval 5 --no-fresh")
    assert differences(first, second) == [
        "the card",
        "whose variant of it",
        "the firmware",
        "the antennas",
        "the daemon",
        "the kernel",
        "how they were asked to scan",
    ]
    told = format_comparison(compare_logs(first, second))
    assert "  A  card       iwlwifi 1234:5678 on pci, variant 1234:0001, revision 20\n" in told
    assert "  B  card       mt7921u abcd:0002 on usb, driver 1.2\n" in told
    assert "     equipment  antenna on a cable, on the shoulder\n" in told
    assert "     walked by  Ana\n" in told  # and who it was is no difference of the equipment
    assert (
        "By their logs the two differ in the card, whose variant of it, the firmware, the "
        "antennas, the daemon and the kernel. And they were not asked to scan alike, so what "
        "follows is of that as well as of the equipment."
    ) in unwrapped(told)


def test_two_recordings_of_the_same_equipment_say_so_and_one_that_says_nothing_says_that(
    tmp_path,
):
    same = two(tmp_path, mine=walked(first=recorded()), other=walked("b", first=recorded()))
    assert differences(*same) == []
    told = format_comparison(compare_logs(*same))
    assert "Their logs say the same of the equipment of both." in told
    # Only the system is another, and it is one thing.
    kernel = side(tmp_path, "k", walked("k", first=recorded(kernel="6.12.4")))
    assert "the two differ in the kernel." in format_comparison(compare_logs(same[0], kernel))
    silent = side(tmp_path, "s", walked("s"))
    assert made_with(silent) == [] and differences(same[0], silent) is None
    told = unwrapped(format_comparison(compare_logs(same[0], silent)))
    assert "B nothing in its log says: it was written by Enodia 0.14.0 or earlier" in told
    assert "differ in" not in told and "say the same" not in told


THIS, THAT = "card-1c8a74f992ae", "card-93b05de1277f"


def test_two_cards_of_one_model_are_told_apart_by_the_name_each_goes_by(tmp_path):
    def of(name, *cards):
        return side(tmp_path, name, walked(name, first=recorded(radios=list(cards))))

    mine, theirs = of("a", CARD | {"unit": THIS}), of("b", CARD | {"unit": THAT})
    assert made_with(mine)[:3] == [
        ("card", "iwlwifi 1234:5678 on pci, variant 1234:0001, revision 20"),
        ("unit", THIS),
        ("firmware", "fw-77"),
    ]
    assert differences(mine, theirs) == [WHICH_UNIT]
    told = unwrapped(format_comparison(compare_logs(mine, theirs)))
    assert "By their logs the two differ in the card itself (two of one model)." in told
    assert f"unit {THIS}" in told and f"unit {THAT}" in told
    # It comes before the rest of what they differ in, and is a difference beside others.
    newer = of("c", CARD | {"unit": THAT, "firmware": "fw-78"})
    assert differences(mine, newer) == [WHICH_UNIT, "the firmware"]
    assert differences(of("d", CARD | {"unit": THIS}, DONGLE | {"unit": THAT}), mine)[0] == (
        "the card"
    )
    # That two of two models are two goes without saying.
    assert WHICH_UNIT not in differences(mine, of("e", DONGLE | {"unit": THAT}))
    # One that has no name, or whose log gives it none, may be the same one or another.
    for unnamed in (CARD | {"unit": None}, CARD, CARD | {"unit": 7}):
        one = of("f", unnamed)
        assert "unit" not in dict(made_with(one)) and differences(mine, one) == []
        assert differences(one, one) == []


def test_what_a_log_says_of_its_equipment_is_printed_only_as_far_as_it_is_words(tmp_path):
    # Whoever wrote the file wrote that too: an older log has the cards in a word each, a
    # recording asked to scan otherwise on the way says from where, and what is no word,
    # no list and no number is left unsaid.
    older = recorded(radios=None, wifi_cards=["iwlwifi 1234:5678", 7], equipment=None)
    rows = walked(first=older)
    rows[30] |= recorded(sweep="all")
    rows[40] |= recorded(sweep="all")
    assert made_with(side(tmp_path, "a", rows)) == [
        ("card", "iwlwifi 1234:5678"),
        ("system", "Some Linux, kernel 6.12.1, Enodia 0.16.0, ifpeek 0.7.0"),
        ("asked for", "--sweep busy --interval 1"),
        ("", "and from its scan 31, --sweep all --interval 1"),
    ]
    odd = recorded(
        radios=["wlan0", {"driver": 7, "antennas": {"available_tx": "3"}, "daemon": "iwd"}, {}],
        os=None,
        kernel=["x"],
        enodia_version=None,
        ifpeek_version=None,
        sweep="some",
        requested_interval_s="1",
        equipment="a\x1b[2Jb",
    )
    assert made_with(side(tmp_path, "b", walked(first=odd))) == [
        ("card", "not said"),
        ("daemon", "iwd"),
        ("card", "not said"),
        ("equipment", "a\\x1b[2Jb"),
    ]
    assert asked_for({}) is None and asked_for({"fresh": False}) == "--no-fresh"
    bare = recorded(radios=[{"antennas": {"available_tx": 1, "available_rx": 3, "tx": 1}}])
    assert ("antennas", "2 to receive with and 1 to send with") in made_with(
        side(tmp_path, "c", walked(first=bare))
    )


CARDS_LINE = "iwlwifi 1234:5678 with firmware fw-77"
NAMED = RECORDED | {"radios": [CARD | {"unit": THIS}]}


@pytest.mark.parametrize(
    ("captures", "said"),
    [
        ([], None),
        ([{"first_cycle": 1, "radios": None, "equipment": None}], None),
        ([RECORDED], f"{CARDS_LINE}, in the backpack"),
        # Gone on with the same, it is the same, and with another card there is one more.
        ([RECORDED, RECORDED], f"{CARDS_LINE}, in the backpack"),
        # By its name where it has one, and another of its model is one more by that.
        ([NAMED], f"iwlwifi 1234:5678 ({THIS}) with firmware fw-77, in the backpack"),
        (
            [NAMED, RECORDED | {"radios": [CARD | {"unit": THAT}], "equipment": None}, NAMED],
            (
                f"iwlwifi 1234:5678 ({THIS}) with firmware fw-77, in the backpack, "
                f"iwlwifi 1234:5678 ({THAT}) with firmware fw-77"
            ),
        ),
        # And so is one that has none of its own, which its log says. One that an Enodia with
        # no names for the cards began with is the one that a later Enodia names.
        (
            [NAMED, RECORDED | {"radios": [CARD | {"unit": None}]}],
            f"iwlwifi 1234:5678 ({THIS}) with firmware fw-77, in the backpack, {CARDS_LINE}",
        ),
        (
            [RECORDED, NAMED],
            f"in the backpack, iwlwifi 1234:5678 ({THIS}) with firmware fw-77",
        ),
        (
            [RECORDED, RECORDED | {"radios": [CARD, DONGLE]}],
            f"{CARDS_LINE}, in the backpack, mt7921u abcd:0002 with firmware fw-2024",
        ),
        # What a log of Enodia 0.15.0 had of a card, and what no log should have.
        ([{"wifi_cards": ["iwlwifi 1234:5678", 7]}], "iwlwifi 1234:5678"),
        ([{"radios": [{"driver": 5, "firmware": "a\x1b[2Jb"}]}], "a card with firmware a\\x1b[2Jb"),
        ([{"radios": "none", "equipment": ["x"]}], None),
    ],
)
def test_what_a_walk_was_recorded_with_goes_in_a_line(captures, said):
    assert recorded_with(captures) == said


# --- two cards on one laptop ---------------------------------------------------------


def both_cards(every=2, turn=1.0, seconds=A_WALK, cards=("wlan0", "wlan1")):
    """One recording of the walk made with more than one card: a cycle every `every`
    seconds, each card asked `turn` seconds after the one before, and each reading 6 dB
    under it. What recorded it is said once, in the first scan, of every card."""
    rows = [
        {
            "time": at(second + turn * nth).isoformat(timespec="milliseconds"),
            "event": "scan",
            "outing": "a",
            "interface": card,
            "cycle": cycle,
            "networks": hears(PACE * (second + turn * nth), lower=6 * nth),
        }
        for cycle, second in enumerate(range(0, seconds, every), 1)
        for nth, card in enumerate(cards)
    ]
    rows[0] = recorded(radios=[CARD, DONGLE]) | rows[0]
    return rows


def one_log(tmp_path, rows, name="walk"):
    path = jsonl(tmp_path / f"{name}.jsonl", rows)
    return records_for_outing(read_log(path))


def test_a_walk_made_with_two_cards_is_two_logs_of_it_with_a_card_each(tmp_path):
    rows = both_cards()
    mark = {"time": at(30.5).isoformat(), "event": "mark", "number": 1, "outing": "a"}
    failed = {"time": at(61).isoformat(), "event": "scan_failed", "outing": "a", "reason": "busy"}
    rows += [mark, failed | {"interface": "wlan1"}]
    first, second = two_cards("walk.jsonl", one_log(tmp_path, rows))
    assert (first.name, first.card) == ("walk.jsonl, wlan0", "wlan0")
    assert (second.name, second.card) == ("walk.jsonl, wlan1", "wlan1")
    # Each has the scans of its card, and what is no card's is in both.
    assert {one.interface for one in first.records} == {"wlan0", None}
    assert {one.interface for one in second.records} == {"wlan1", None}
    assert sum(one.is_scan for one in first.records) == sum(one.is_scan for one in second.records)
    assert [one.event for one in first.records].count("mark") == 1
    assert [one.event for one in second.records].count("mark") == 1
    # What recorded the walk was said in a scan of the first card, and the second is told.
    assert (
        first.records[0].capture
        == second.records[0].capture
        == RECORDED | {"radios": [CARD, DONGLE]}
    )
    assert sum(one.capture is not None for one in second.records) == 1
    # And of the two cards it describes, each side has its own.
    assert made_with(first)[0] == (
        "card",
        "iwlwifi 1234:5678 on pci, variant 1234:0001, revision 20",
    )
    assert made_with(second)[0] == ("card", "mt7921u abcd:0002 on usb, driver 1.2")
    assert differences(first, second) == [
        "the card",
        "whose variant of it",
        "the firmware",
        "the antennas",
        "the daemon",
    ]
    found = compare_logs(first, second, one_log=True)
    assert found.clocks.one_log and found.clocks.lag_s == 0 and not found.clocks.moved
    assert found.levels.offset_db == pytest.approx(6, abs=1.5)
    assert (found.scanning[0].failed, found.scanning[1].failed) == (0, 1)
    told = unwrapped(format_comparison(found))
    assert told.startswith("The two cards of one walk, both scanning for 9 min 57 s of it")
    assert "A walk.jsonl, wlan0 B walk.jsonl, wlan1 One recording wrote both, a scan" in told
    assert "of each card in turn, so they are on one clock." in told
    assert "B card mt7921u abcd:0002 on usb, driver 1.2" in told
    assert "the antennas and the daemon." in told and "asked to scan alike" not in told


def test_a_recording_that_says_what_it_was_made_with_again_tells_both_cards_again(tmp_path):
    # Asked to scan otherwise on the way, which the first scan after it says, of whichever
    # card that is: here the second, so it is the first card that is told.
    rows = both_cards()
    rows[61] = recorded(radios=[CARD, DONGLE], sweep="all") | rows[61]
    first, second = two_cards("walk", one_log(tmp_path, rows))
    assert [at for at, one in enumerate(first.records) if one.capture] == [0, 31]
    assert [at for at, one in enumerate(second.records) if one.capture] == [0, 30]
    assert ("", "and from its scan 32, --sweep all --interval 1") in made_with(first)
    assert ("", "and from its scan 31, --sweep all --interval 1") in made_with(second)
    # A log that describes no card by its interface cannot say which is whose.
    rows = both_cards()
    rows[0]["capture"] = RECORDED | {"radios": [CARD | {"interface": None}, {"driver": "x"}]}
    first, second = two_cards("walk", one_log(tmp_path, rows))
    assert made_with(first)[:5] == made_with(second)[:5]
    assert [label for label, _ in made_with(first)].count("card") == 2
    assert differences(first, second) == []


def test_a_card_that_no_recording_describes_is_not_taken_for_the_one_it_does(tmp_path):
    # Plugged in half way, it was in no description, and the report gave it the hardware
    # of the first and said that the two were the same. Logs written so are still about.
    rows = both_cards()
    rows[0]["capture"] = RECORDED | {"radios": [CARD]}
    first, second = two_cards("walk", one_log(tmp_path, rows))
    assert made_with(first)[0][1].startswith("iwlwifi 1234:5678")
    unsaid = ("card", "its log does not say which")
    assert made_with(second)[0] == unsaid and "iwlwifi" not in str(made_with(second))
    assert differences(first, second) == []
    told = unwrapped(format_comparison(compare_logs(first, second, one_log=True)))
    assert "Not both logs describe the card, so whether it is another they do not tell." in told
    assert "say the same of the equipment" not in told
    # An older log has a line for each card, and one line for two is of nobody knows which.
    for lines, says in ((["iwlwifi 1234:5678"], [unsaid]), (["a 1:2", "b 3:4"], 2)):
        rows[0]["capture"] = RECORDED | {"radios": None, "wifi_cards": lines}
        of_it = [
            row
            for row in made_with(two_cards("walk", one_log(tmp_path, rows))[1])
            if row[0] == "card"
        ]
        assert of_it == says or len(of_it) == says


def test_a_side_says_from_where_it_went_on_with_another_card(tmp_path):
    rows = both_cards()
    another = DONGLE | {"id": "abcd:0003", "firmware": "fw-2025"}
    rows[61] = recorded(radios=[CARD, another]) | rows[61]
    first, second = two_cards("walk", one_log(tmp_path, rows))
    assert [words for label, words in made_with(second) if label in ("card", "firmware")] == [
        "mt7921u abcd:0002 on usb, driver 1.2",
        "fw-2024",
        "from its scan 31, mt7921u abcd:0003 on usb, driver 1.2",
        "fw-2025",
    ]
    assert [label for label, _ in made_with(first)].count("card") == 1
    # Another of the same model is another, by its name or by having none.
    for one, other, rows_of_it in (
        ({"unit": THIS}, {"unit": THAT}, 2),
        ({"unit": THIS}, {"unit": None}, 2),
        ({"unit": THIS}, {"unit": THIS}, 1),
        # One that an Enodia with no names for the cards began with, and a later one went on.
        ({}, {"unit": THIS}, 1),
    ):
        rows = both_cards()
        rows[0]["capture"] = RECORDED | {"radios": [CARD, DONGLE | one]}
        rows[61] = recorded(radios=[CARD, DONGLE | other]) | rows[61]
        _, second = two_cards("walk", one_log(tmp_path, rows))
        assert [label for label, _ in made_with(second)].count("card") == rows_of_it
    # Two cards under one daemon are under the same as one that is.
    whole = side(tmp_path, "both", walked(first=recorded(radios=[CARD, CARD | {"id": "1:2"}])))
    alone = side(tmp_path, "one", walked("b", phase=1.0, first=recorded()))
    assert differences(whole, alone) == ["the card"]


@pytest.mark.parametrize(
    ("cards", "says"),
    [
        (("wlan0",), "its walk was made with one card, wlan0."),
        (
            ("wlan0", "wlan1", "wl\x1ban2"),
            r"its walk was made with 3 cards (wlan0, wlan1, wl\x1ban2), and it is two",
        ),
        ((None,), "its walk was made with no card that its scans name."),
    ],
)
def test_a_log_is_set_against_itself_only_where_its_walk_was_made_with_two_cards(
    tmp_path, cards, says
):
    with pytest.raises(CompareError) as refused:
        two_cards("walk.jsonl", one_log(tmp_path, both_cards(cards=cards)))
    assert str(refused.value).startswith(f"walk.jsonl: {says}")
    assert "--compare takes one log of a walk made with two cards, or two logs of one walk" in str(
        refused.value
    )


def test_a_moment_is_as_long_as_the_set_that_scans_less_often_needs(tmp_path):
    # Two cards under a daemon that sweeps every channel for each: ten seconds a cycle,
    # and the readings of one network by the two always five seconds apart.
    def scans(every, seconds=60):
        return list(side(tmp_path, "x", walked(every=every, seconds=seconds)).records)

    assert moment(scans(2), scans(1)) == 2.5
    assert moment(scans(7), scans(2)) == pytest.approx(4.2)
    assert moment(scans(2), scans(10)) == 6.0
    assert moment(scans(30), scans(2)) == 6.0
    assert moment(scans(2, seconds=2), scans(2, seconds=2)) == 2.5  # one scan each
    first, second = two_cards("walk", one_log(tmp_path, both_cards(every=10, turn=5.0)))
    found = compare_logs(first, second, one_log=True)
    assert found.levels.within_s == 6.0
    assert found.levels.offset_db == pytest.approx(6, abs=3) and found.levels.strong > 50
    assert "no more than 6 s apart" in unwrapped(format_comparison(found))
    # With a moment no longer than it is for two that scan often, there would be no pair.
    apart = paired(readings(first.records), readings(second.records))
    assert apart == []
    # And a run that scans so seldom has its answers stand for two of its scans.
    on_map = compare_logs(first, second, fingerprints(), one_log=True).located.between
    assert on_map.held_s == 20
    assert "unless that was over 20 s old" in unwrapped(
        format_comparison(compare_logs(first, second, fingerprints(), one_log=True))
    )


# --- where a run had somebody with each ----------------------------------------------


def place(block, along=0.5):
    return Place(f"Real y {block:02d}", f"Real y {block + 1:02d}", along, *spot(100 * block), 100.0)


def test_two_runs_are_set_against_each_other_by_the_second_each_by_its_last_answer():
    first = [(at(0), place(0)), (at(4), place(1)), (at(8), None), (at(12), place(3))]
    second = [(at(1), place(0, 0.9)), (at(5), place(2)), (at(20), place(3)), (at(24), place(3))]
    told = between(first, second, at(0), at(30.5))
    # A alone at 0, the same block from 1 to 3, a block apart from 4 to 7, B alone while
    # A says it is nowhere, from 8 to 11, a block apart again till B's answer of 5 is too
    # old, after 15, A alone till 19, the same block till A's of 12 is too old, after 22,
    # and B alone to the end.
    assert (told.seconds, told.both, told.first_alone, told.second_alone) == (31, 14, 5, 12)
    assert told.neither == 0 and told.same_block == 6
    assert told.apart_m == pytest.approx([0.0] * 6 + [100.0] * 8, abs=0.5)
    assert told.held_s == HELD_S == 10
    # A run that scans every twelve seconds has its answers stand for two of its scans.
    slow = [(at(second), place(0)) for second in (0, 12, 24)]
    seldom = between(slow, [(at(0), place(0))], at(0), at(30))
    assert (seldom.held_s, seldom.both, seldom.first_alone) == (24, 25, 6)
    nobody = between([], [], at(0), at(9))
    assert (nobody.seconds, nobody.both, nobody.neither, nobody.apart_m) == (10, 0, 10, [])
    # A place the map has no coordinates of is a block all the same.
    bare = Place("Real y 00", "Real y 01", 0.5, None, None, 100.0)
    unplaced = between([(at(0), bare)], [(at(0), place(0))], at(0), at(3))
    assert (unplaced.both, unplaced.same_block, unplaced.apart_m) == (4, 4, [])


def test_each_log_is_gone_through_on_the_map_and_the_two_runs_set_against_each_other(tmp_path):
    first, second = two(tmp_path, other=walked("b", phase=1.0, lower=6))
    found = compare_logs(first, second, fingerprints())
    located = found.located
    assert located.itself == () and located.checks is None and located.ways == Ways()
    told = located.between
    assert told.seconds == 598 and told.both > 550 and told.neither < 30
    assert told.same_block / told.both > 0.9 and told.apart_m[len(told.apart_m) // 2] < 10
    report = unwrapped(format_comparison(found))
    assert "Where a run had you with each Map: 300 fingerprints" in report
    assert "Each log gone through as --locate --watch goes through its scans." in report
    assert f"both had you somewhere in {told.both:,} of the 598 seconds, A alone in" in report
    assert f"they had you on the same block in {told.same_block:,} (" in report
    assert "m apart at the median, within" in report and "Against the GPS" not in report
    # Without a map there is none of it.
    assert compare_logs(first, second).located is None


def test_with_a_gps_each_run_is_set_against_it_as_a_run_gone_through_again_is(tmp_path):
    first, second = two(tmp_path, lower=6)
    track = GpsTrack(gps(tmp_path, route([(-10, spot(-14)), (610, spot(854))])), False)
    ways = Ways(travel=TRAVELS["bicycle"], paced=True, by_signal=True, along="hits")
    found = compare_logs(first, second, fingerprints(), track, ways)
    mine, theirs = found.located.checks
    assert len(mine.compared) == len(theirs.compared) == 300
    assert sum(one.on_map for one in mine.compared) > 250
    report = format_comparison(found)
    for row in ("scans", "given a place", "on the right block", "median error"):
        assert f"\n  {row} " in report
    assert "  Against the GPS, the scans taken on the map:" in report
    assert "given a place off the map" in report
    assert (
        "gone through as --locate --watch goes through its scans, with --travel bicycle "
        "--along hits --match signal."
    ) in unwrapped(report)
    assert (
        "Against the log of the GPS, the scans of both were timed by the laptop's time of "
        "day, which agreed with GNSS time."
    ) in unwrapped(report)
    # Two logs that were timed in two ways are each said by its own.
    otherwise = replace(theirs, timed="timed by how long the laptop had been on")
    apart = replace(found, located=replace(found.located, checks=(mine, otherwise)))
    assert (
        "Against the log of the GPS, the scans of A were timed by the laptop's time of day, "
        "which agreed with GNSS time, and those of B timed by how long the laptop had been on."
    ) in unwrapped(format_comparison(apart))


def test_the_walk_itself_is_left_out_of_the_map_by_either_log(tmp_path):
    # A map with this walk in it, as the second log's outing: each scan of the first would
    # find the second's of the same moment there.
    first, second = two(tmp_path)
    today = fingerprints(blocks=3, outing="2026-09-05/b", days=0)
    found = compare_logs(first, second, [*fingerprints(), *today])
    assert found.located.itself == ("2026-09-05/b",)
    assert "Map: 300 fingerprints" in found.located.summary.describe()
    assert "This walk is in the map too, as 2026-09-05/b, and was left out of it" in unwrapped(
        format_comparison(found)
    )
    named = replace(found.located, itself=("2026-09-05/3f9a2c1d5b7e80461c2d3e4f5a6b7c8d",))
    said = unwrapped(format_comparison(replace(found, located=named)))
    assert "too, as 2026-09-05/3f9a2c1d, and was left out" in said
    with pytest.raises(RunCheckError, match="the map holds nothing but this walk"):
        compare_logs(first, second, today)


@pytest.mark.parametrize(
    ("ways", "options"),
    [
        (Ways(), ""),
        (Ways(travel=None), "--travel auto"),
        (Ways(paced=False), "--no-walking-pace"),
        (Ways(sequence="off", by_rarity=False), "--weigh alike --sequence off"),
        (Ways(travel=replace(TRAVELS["car"], max_speed_ms=9.5)), "--travel car --max-speed 9.5"),
    ],
)
def test_the_ways_of_a_run_that_are_not_the_usual_ones_are_said_as_its_options(ways, options):
    assert as_options(ways) == options


# --- the command ---------------------------------------------------------------------


def logs(tmp_path, **card):
    first = jsonl(tmp_path / "a.jsonl", walked(first=recorded()))
    second = jsonl(tmp_path / "b.jsonl", walked("b", **card))
    return str(first), str(second)


def test_compare_sets_the_last_walk_of_each_of_two_logs_against_the_other(tmp_path, capsys):
    first, second = logs(tmp_path, lower=6)
    assert cli.main(["--compare", first, second]) == 0
    out = capsys.readouterr().out
    assert f"  A  {first}\n  B  {second}\n" in out
    assert "A read 6 dB above B" in out and "Where a run had you" not in out
    assert "  A  card       iwlwifi 1234:5678 on pci" in out


def test_compare_goes_through_each_log_on_the_map_it_is_given_and_against_a_gps(tmp_path, capsys):
    first, second = logs(tmp_path, lower=6)
    known = tmp_path / "mapa.jsonl"
    write_map(known, fingerprints())
    track = gps(tmp_path, route([(-10, spot(-14)), (610, spot(854))]))
    command = ["--compare", first, second, "--map", str(known)]
    assert cli.main(command) == 0
    out = capsys.readouterr().out
    assert "Where a run had you with each" in out and "Against the GPS" not in out
    assert cli.main([*command, "--gps", str(track), "--match", "signal", "--travel", "auto"]) == 0
    out = unwrapped(capsys.readouterr().out)
    assert "Against the GPS, the scans taken on the map:" in out
    assert "goes through its scans, with --travel auto --match signal." in out


@pytest.mark.parametrize(
    ("more", "says"),
    [
        (["--gps", "gps.jsonl"], "--gps: with --compare it takes --map FILE"),
        (["--match", "signal", "--no-walking-pace"], "--match, --no-walking-pace: with --compare"),
        (["--travel", "car"], "--travel: with --compare it takes --map FILE"),
        (["--max-speed", "3"], "--max-speed: with --compare it takes --map FILE"),
        (["--locate"], "--locate, --compare: each of these is a command of its own"),
        (["c.jsonl"], "--compare: it takes two logs of one walk, or one log of a walk made with"),
        (["--outing", "1"], "--outing"),
        (["--keep-equipment"], "--keep-equipment: only meaningful together with --export-public"),
    ],
)
def test_what_compare_cannot_take_is_said_before_anything_is_read(tmp_path, capsys, more, says):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--compare", "a.jsonl", "b.jsonl", *more])
    assert stopped.value.code == 2
    assert says in capsys.readouterr().err


def test_compare_says_what_it_could_not_read_or_set_against_each_other(tmp_path, capsys):
    first, second = logs(tmp_path)
    assert cli.main(["--compare", first, str(tmp_path / "none.jsonl")]) == 1
    assert "error: " in capsys.readouterr().err
    assert cli.main(["--compare", first, second, "--map", str(tmp_path / "no.jsonl")]) == 1
    assert "no.jsonl: no such map" in capsys.readouterr().err
    empty = jsonl(tmp_path / "empty.jsonl", [{"event": "scan", "outing": "c", "networks": []}])
    assert cli.main(["--compare", first, str(empty)]) == 1
    assert "no timestamped scans found" in capsys.readouterr().err
    known = tmp_path / "mapa.jsonl"
    write_map(known, fingerprints(blocks=3, outing="2026-09-05/a", days=0))
    assert cli.main(["--compare", first, second, "--map", str(known)]) == 1
    assert "the map holds nothing but this walk" in capsys.readouterr().err


def test_compare_sets_the_two_cards_of_one_log_against_each_other(tmp_path, capsys):
    walk = jsonl(tmp_path / "walk.jsonl", both_cards())
    assert cli.main(["--compare", str(walk)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("The two cards of one walk, both scanning for")
    assert f"  A  {walk}, wlan0\n  B  {walk}, wlan1\n" in out
    one = jsonl(tmp_path / "one.jsonl", both_cards(cards=("wlan0",)))
    assert cli.main(["--compare", str(one)]) == 1
    assert "its walk was made with one card, wlan0" in capsys.readouterr().err


def test_compare_stopped_by_hand_says_so_and_nothing_of_what_it_had(tmp_path, capsys, monkeypatch):
    # Going through two logs on a map takes some seconds for each.
    def stopped(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "compare_logs", stopped)
    assert cli.main(["--compare", *logs(tmp_path)]) == 130
    assert capsys.readouterr().out == "\nStopped.\n"
