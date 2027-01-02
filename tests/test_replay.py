"""A run of `--locate --watch` set against a GPS: gone through again from its log, or as it goes."""

import json
import re
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from itertools import groupby, product

import pytest
from test_cli import heard, placed_streets, two_streets, watching
from test_geotag import UP, also, arriving, at, gps, jsonl, route

from enodia import cli, fingerprint, netlog
from enodia.fingerprint import (
    TRAVELS,
    Fingerprint,
    InView,
    LiveRun,
    Location,
    Pace,
    Place,
    RadioBlocked,
    Step,
    as_of,
    map_as_read,
    read_map,
    shifted,
    similarity,
    stretch_lines,
    without_walk,
    write_map,
)
from enodia.geotag import LiveGps
from enodia.netlog import LogRecord, network_from_json, read_log, records_for_outing
from enodia.reconcile import LastHeard
from enodia.replay import (
    HANDED_S,
    NOT_ON_IT,
    UNSAID,
    AsRecorded,
    Blocks,
    Compared,
    Followed,
    LiveCheck,
    Rerun,
    RunCheckError,
    Ways,
    check_run,
    cycles_of,
    format_run_check,
    go_through,
    replay,
    said_from_json,
    said_of,
    ways_from_json,
    ways_to_json,
)
from enodia.replay import scan_at as which_scan
from enodia.same import as_one
from enodia.streets import distance_metres, nearest_point
from enodia.track import GpsTrack

# Calle Real runs east for a kilometre and a half, a corner every hundred metres, and a
# router every twenty-three, heard from forty-five metres either way and louder the nearer.
SOUTH_OF_IT = 1 / 111_194.93  # degrees of latitude in a metre
EAST_ALONG_IT = SOUTH_OF_IT / 0.820152  # and of longitude, this far south
BEFORE = "2026-09-01T10:00:00-03:00/before"


def spot(metres, south=0.0):
    """The place that many metres down the street, and that many off it."""
    return -34.9 - south * SOUTH_OF_IT, -56.2 + metres * EAST_ALONG_IT


def in_view(metres):
    return [
        {
            "ssid": f"R{number}",
            "bssid": f"02:00:00:00:00:{number:02x}",
            "frequency": 2412,
            "signal_dbm": -40 - round(abs(metres - 23 * number)),
        }
        for number in range(66)
        if abs(metres - 23 * number) <= 45
    ]


def fingerprints(blocks=15, outing=BEFORE, where=spot, days=4, bare=()):
    """The street as an outing some days before had it, a scan every five metres.

    The blocks in `bare` have no coordinates, as when the notebook gave none.
    """
    return [
        Fingerprint(
            Place(
                f"Real y {block:02d}",
                f"Real y {block + 1:02d}",
                along / 100,
                *((None, None) if block in bare else where(100 * block + along)),
                100.0,
            ),
            tuple(map(network_from_json, in_view(100 * block + along))),
            outing,
            f"{outing}#{block}",
            at(100 * block + along - days * 86400),
        )
        for block in range(blocks)
        for along in range(0, 100, 5)
    ]


def run_log(tmp_path, hearing, seconds=720, outing="o1", every=10):
    """A run's log, a scan every ten seconds, each hearing what there is `hearing(second)`
    metres down the street."""
    return jsonl(
        tmp_path / "corrida.jsonl",
        [
            {
                "time": at(second + 0.25).isoformat(timespec="milliseconds"),
                "event": "scan",
                "outing": outing,
                "cycle": cycle,
                "networks": in_view(hearing(second + 0.25)),
            }
            for cycle, second in enumerate(range(0, seconds, every), 1)
        ],
    )


def checked(tmp_path, hearing, legs, known=None, seconds=720, trust_clock=False, **options):
    """A run set against a GPS that went along the `legs`, [(second, place), ...]."""
    reports = options.pop("reports", None) or route(legs)
    log = run_log(tmp_path, hearing, seconds)
    records = records_for_outing(read_log(log))
    track = GpsTrack(gps(tmp_path, reports), trust_clock)
    return check_run(known or fingerprints(), records, track, **options)


def unwrapped(report):
    """The sentences of a report, without the line breaks they were filled with."""
    return " ".join(report.split())


def two_a_second(second):
    return 2.0 * second


WALKED = [(-10, spot(-20)), (730, spot(1460))]  # down the street at 2 m/s


# --- the run again --------------------------------------------------------------


@pytest.mark.parametrize("how", [[], ["--no-walking-pace"], ["--along", "matches"]])
def test_a_run_read_back_from_its_log_says_what_it_said(monkeypatch, tmp_path, how):
    # Down one street, a scan that matches nothing and is held, onto the other, the radio
    # off for two cycles, a scan after it that matches nothing and is not held any more,
    # and off the map for good.
    mapa, log = two_streets(tmp_path), tmp_path / "corrida.jsonl"
    here, there = heard("Casa", "Kiosco"), heard("Casa", "Pan")
    views = [here, there, [], there, heard("Bar"), [], heard("Bar"), [], [], []]
    off = [None] * 5 + ["soft", "soft"] + [None] * 5
    watching(monkeypatch, views, switches=off, every=2.0)

    def told(ago=0.0):
        return at(cli.time.monotonic() - ago).isoformat(timespec="milliseconds")

    monkeypatch.setattr(netlog, "now_iso", told)
    lived, real = [], LiveRun.follow

    def watched(self, scans, ticking):
        for step in real(self, scans, ticking):
            lived.append(step)
            yield step

    monkeypatch.setattr(LiveRun, "follow", watched)
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "-t", "0", "--sweep", "all"]
    ran = [*flags, *how, "--cycles", "12", "--map", str(mapa), "--log", str(log)]
    assert cli.main(ran) == 0
    showed = [step.shown for step in lived]
    assert [one is not None for one in showed] == [True] * 5 + [False, True, True, True, False]
    lived.clear()
    known = read_map(mapa)
    pace = None if "--no-walking-pace" in how else Pace.of(known)
    run = LiveRun(known, pace, along="matches" if "matches" in how else "levels")
    assert [shown for _, shown in replay(run, records_for_outing(read_log(log)))] == showed


# --- what its log says of it ------------------------------------------------------

DEFAULTS = {
    "travel": "foot",
    "max_speed": None,
    "walking_pace": True,
    "along": "levels",
    "match": "networks",
    "weigh": "rarity",
    "sequence": "tie",
}
EVERY_WAY = [
    Ways(*ways)
    for ways in product(
        [*TRAVELS.values(), None, replace(TRAVELS["bicycle"], max_speed_ms=5.0)],
        [True, False],
        ["tie", "path"],
        [False, True],
        [True, False],
        ["levels", "matches"],
    )
]


def test_the_ways_of_a_run_are_written_in_the_words_of_the_command():
    assert ways_to_json(Ways()) == DEFAULTS
    by_car = replace(TRAVELS["car"], max_speed_ms=12.5)
    assert ways_to_json(Ways(by_car, False, "path", True, False, "matches")) == {
        "travel": "car",
        "max_speed": 12.5,
        "walking_pace": False,
        "along": "matches",
        "match": "signal",
        "weigh": "alike",
        "sequence": "path",
    }
    # The most the speed is taken for is said only where it is not the travel's own.
    assert ways_to_json(Ways(TRAVELS["car"])) == {**DEFAULTS, "travel": "car"}
    assert ways_to_json(Ways(None)) == {**DEFAULTS, "travel": "auto"}


def test_every_way_there_is_comes_back_from_a_log_as_it_was():
    assert len(set(EVERY_WAY)) == 160
    for ways in EVERY_WAY:
        assert ways_from_json(json.loads(json.dumps(ways_to_json(ways)))) == ways
    # What else a log says beside them, as which map it was, is not theirs to read.
    on = {"file": "mapa.jsonl", "sha256": "0f" * 32}
    assert ways_from_json({"map": on, **DEFAULTS}) == Ways()


@pytest.mark.parametrize(
    "said",
    [
        None,
        "foot",
        [DEFAULTS],
        {},
        *[{key: value for key, value in DEFAULTS.items() if key != left} for left in DEFAULTS],
        {**DEFAULTS, "travel": "scooter"},
        {**DEFAULTS, "travel": None},
        {**DEFAULTS, "travel": ["foot"]},
        {**DEFAULTS, "max_speed": 0},
        {**DEFAULTS, "max_speed": -2.5},
        {**DEFAULTS, "max_speed": "5"},
        {**DEFAULTS, "max_speed": True},
        {**DEFAULTS, "max_speed": float("inf")},
        # There is no most to take the speed for where the run works out how somebody goes.
        {**DEFAULTS, "travel": "auto", "max_speed": 5.0},
        {**DEFAULTS, "walking_pace": "yes"},
        {**DEFAULTS, "walking_pace": 1},
        {**DEFAULTS, "along": "guesses"},
        {**DEFAULTS, "along": ["levels"]},
        {**DEFAULTS, "match": "names"},
        {**DEFAULTS, "match": {"signal": True}},
        {**DEFAULTS, "weigh": True},
        {**DEFAULTS, "weigh": ["rarity"]},
        {**DEFAULTS, "sequence": None},
        # A way that a later Enodia has and this one does not know, with the map or without.
        {**DEFAULTS, "floor": 0.3},
        {"map": {"file": "mapa.jsonl", "sha256": "0f" * 32}, **DEFAULTS, "hold": "long"},
    ],
)
def test_ways_that_are_not_all_there_or_not_all_known_make_no_run(said):
    # Half of them read is other ways, and a run made of those would pass for the log's.
    assert ways_from_json(said) is None


def test_a_travel_that_is_none_of_the_three_is_said_by_its_own_name_and_not_read_back():
    scooter = replace(TRAVELS["bicycle"], said="by scooter")
    said = ways_to_json(Ways(scooter))
    assert said == {**DEFAULTS, "travel": "by scooter"} and ways_from_json(said) is None


@pytest.mark.parametrize("by", ["foot", "car", None])
def test_a_run_is_made_of_its_ways(by):
    known = fingerprints(blocks=2)
    travel = by if by is None else TRAVELS[by]
    run = Ways(travel, True, "path", False, False, "matches").run(known)
    starts = travel or TRAVELS["foot"]
    assert run.fingerprints is known and run.travel is starts
    assert (run.speedometer is None) == (by is not None)
    assert (run.pace.max_speed_ms, run.pace.acceleration_ms2) == (
        starts.max_speed_ms,
        starts.acceleration_ms2,
    )
    assert (run.sequence, run.weigh, run.levels, run.calibration) == ("path", False, None, None)
    by_signal = Ways(travel, False, "tie", True, True, "levels").run(known)
    assert by_signal.pace is None and by_signal.by_signal
    assert by_signal.levels is not None and by_signal.calibration is not None


class Clock:
    """A clock that somebody sets."""

    now, asked = 0.0, 0

    def __call__(self):
        self.asked += 1
        return self.now


def handed(hearing, seconds=300, every=5, db=0):
    """A walk as a run is handed it, a scan every five seconds: when each was, and what there
    was in view `hearing(second)` metres down the street, each level read `db` higher."""
    return [
        (float(second), InView(shifted(map(network_from_json, in_view(hearing(second))), db)))
        for second in range(0, seconds, every)
    ]


def hand(followed, clock, cycles):
    """What a run that is followed says of some cycles, and None of one with no scan."""
    said = []
    for when, scan in cycles:
        clock.now = when
        said.append(followed.blocked() if scan is None else followed.answer(scan))
    return said


EVERY_OTHER_WAY = [
    Ways(along="matches"),
    Ways(paced=False),
    Ways(sequence="path"),
    Ways(by_rarity=False),
    Ways(TRAVELS["car"]),
    Ways(None),
]


@pytest.mark.parametrize("ways", [Ways(), *EVERY_OTHER_WAY, Ways(by_signal=True)])
def test_a_run_that_is_followed_answers_as_the_run_alone_does(ways):
    known, cycles, clock = fingerprints(), handed(in_and_out), Clock()
    followed, times = Followed(ways, known, clock), iter([when for when, _ in cycles])
    alone = ways.run(known).follow((scan for _, scan in cycles), lambda: next(times))
    assert hand(followed, clock, cycles) == list(alone)
    # The time is asked for once for each answer, when the run asks for it.
    assert followed.ways == ways and clock.asked == len(cycles)


@pytest.mark.parametrize("to", EVERY_OTHER_WAY)
def test_a_run_had_to_go_otherwise_is_where_one_that_went_so_all_along_is(to):
    known, cycles, clock = fingerprints(), handed(in_and_out), Clock()
    all_along = hand(Followed(to, known, clock), clock, cycles)
    # Before its first scan, where there is nothing to hand it, and after some.
    for many in (0, 7, 40):
        followed = Followed(Ways(), known, clock)
        before = hand(followed, clock, cycles[:many])
        was, asked = followed.run, clock.asked
        followed.go_by(to)
        # What it is handed is handed with the time it was, and nothing that was said is unsaid.
        assert followed.ways == to and followed.run is not was and clock.asked == asked
        assert hand(followed, clock, cycles[many:]) == all_along[many:]
        assert before == hand(Followed(Ways(), known, clock), clock, cycles[:many])


def test_a_run_is_handed_the_scans_of_the_last_while_and_no_more():
    known, cycles, clock = fingerprints(), handed(in_and_out), Clock()
    assert HANDED_S == 240.0
    for seconds, many in ((20.0, 5), (0.0, 1), (4.9, 1)):
        followed = Followed(Ways(), known, clock, seconds)
        hand(followed, clock, cycles[:40])
        followed.go_by(Ways(None))
        # Those of so many seconds before the last one, which is one of them.
        afresh = Followed(Ways(None), known, clock)
        hand(afresh, clock, cycles[40 - many : 40])
        assert hand(followed, clock, cycles[40:]) == hand(afresh, clock, cycles[40:])
    # Which is not where one that was handed all of them is.
    whole = Followed(Ways(None), known, clock)
    hand(whole, clock, cycles[:40])
    assert hand(whole, clock, cycles[40:]) != hand(afresh, clock, cycles[40:])


def test_a_cycle_no_card_could_scan_in_is_handed_over_as_one(monkeypatch):
    known, cycles, clock = fingerprints(), handed(two_a_second, 100), Clock()
    cycles[9] = (cycles[9][0], None)
    all_along = hand(Followed(Ways(paced=False), known, clock), clock, cycles)
    blocked = []
    monkeypatch.setattr(LiveRun, "blocked", lambda self: blocked.append(self))
    followed = Followed(Ways(), known, clock)
    assert hand(followed, clock, cycles[:10])[-1] is None
    was = followed.run
    followed.go_by(Ways(paced=False))
    assert blocked == [was, followed.run]
    assert hand(followed, clock, cycles[10:]) == all_along[10:]


def test_what_a_run_has_learned_of_the_card_is_kept_and_not_learned_again():
    # A card that reads six decibels under the one the map was made with.
    known, cycles, clock = fingerprints(), handed(two_a_second, 200, db=-6), Clock()
    # Handed the last two scans, which are not enough to learn it from.
    followed = Followed(Ways(by_signal=True), known, clock, seconds=5.0)
    hand(followed, clock, cycles[:30])
    learned, look = followed.run.calibration, followed.run.look
    pairs = list(learned.pairs)
    assert learned.offset == -6.0 and 30 <= len(pairs) < learned.pairs.maxlen
    followed.go_by(Ways(by_signal=True, along="matches"))
    # The scans it was handed were corrected by it, and taught it nothing they had not.
    assert followed.run.calibration is learned and list(learned.pairs) == pairs
    assert followed.run.look == look != cycles[29][1]
    hand(followed, clock, cycles[30:32])
    assert len(learned.pairs) > len(pairs)
    # One that matches by the networks has no use for it, and one that starts to match by the
    # signal has only the scans it is handed to learn it from.
    followed.go_by(Ways())
    assert followed.run.calibration is None
    followed.go_by(Ways(by_signal=True))
    again = followed.run.calibration
    assert again is not learned and 0 < len(again.pairs) < 30 and again.offset is None


@pytest.mark.parametrize("many", [13, 20, 31])
def test_a_scan_is_handed_over_as_the_card_was_known_at_it(many):
    # The run knows the card from its thirteenth scan on, and did not correct the ones before.
    known, cycles, clock = fingerprints(), handed(two_a_second, 200, db=-6), Clock()
    to = Ways(by_signal=True, along="matches")
    all_along = hand(Followed(to, known, clock), clock, cycles)
    followed = Followed(Ways(by_signal=True), known, clock)
    hand(followed, clock, cycles[:12])
    assert followed.run.calibration.offset is None
    hand(followed, clock, cycles[12:many])
    assert followed.run.calibration.offset == -6.0
    # So neither does the run that takes over, which is where one that went so all along is.
    followed.go_by(to)
    assert hand(followed, clock, cycles[many:]) == all_along[many:]


def test_how_somebody_was_taken_to_be_going_is_counted_once_for_each_scan():
    known, cycles, clock = fingerprints(), handed(in_and_out, 600), Clock()
    followed = Followed(Ways(None), known, clock)
    hand(followed, clock, cycles[:60])
    went = Counter(followed.run.went)
    assert sum(went.values()) == 60 and len(went) > 1
    followed.go_by(Ways(None, along="matches"))
    assert followed.run.went == went
    hand(followed, clock, cycles[60:])
    assert sum(followed.run.went.values()) == len(cycles)
    # Told how somebody goes, it counts no more, and has what it had counted for the report.
    counted = Counter(followed.run.went)
    followed.go_by(Ways(TRAVELS["car"]))
    hand(followed, clock, cycles[-5:])
    assert followed.run.went == counted and followed.run.speedometer is None


HERE = Location(
    Place("Alfa", "Bravo", 0.123456, -34.9061234567, -56.1901234567, 96.74),
    0.712345,
    2,
    0.05,
    within_m=14.2567,
)
SAID_HERE = {
    "from": "Alfa",
    "to": "Bravo",
    "fraction": 0.1235,
    "lat": -34.906123,
    "lon": -56.190123,
    "length_m": 96.7,
    "score": 0.7123,
    "within_m": 14.3,
    "uncertain": False,
}


def test_what_a_run_said_is_what_its_scan_matched_and_where_it_had_somebody():
    run = LiveRun(fingerprints(blocks=1))
    held = replace(HERE, within_m=19.26)
    # The run goes by the scan, holds the answer before over one that matched nothing,
    # does not go by one that matched, and has nothing to say.
    assert said_of(run, Step(HERE, HERE)) == {"found": SAID_HERE, "shown": SAID_HERE}
    assert said_of(run, Step(None, held)) == {
        "found": None,
        "shown": {**SAID_HERE, "within_m": 19.3},
    }
    assert said_of(run, Step(HERE, None)) == {"found": SAID_HERE, "shown": None}
    assert said_of(run, Step(None, None)) == {"found": None, "shown": None}
    # A tie that nothing settled is said, and what a map does not have is not made up:
    # a place it gave no coordinates, a stretch nobody measured, a band nobody measured.
    bare = Location(Place("Alfa", "Bravo", 0.5), 0.4, 1, 0.0, Place("Charlie", "Delta", 0.5))
    assert said_of(run, Step(bare, bare))["shown"] == {
        "from": "Alfa",
        "to": "Bravo",
        "fraction": 0.5,
        "lat": None,
        "lon": None,
        "length_m": None,
        "score": 0.4,
        "within_m": None,
        "uncertain": True,
    }
    # And it is what a log takes.
    assert json.loads(json.dumps(said_of(run, Step(HERE, held)))) == said_of(run, Step(HERE, held))


def test_what_a_run_works_out_for_itself_is_said_beside_its_answers():
    known = fingerprints(blocks=1)
    # How somebody goes, of a run that nobody told.
    untold = LiveRun(known, travel=None)
    assert said_of(untold, Step(None, None)) == {"found": None, "shown": None, "going": "foot"}
    untold.travel = TRAVELS["car"]
    assert said_of(untold, Step(None, None))["going"] == "car"
    assert "going" not in said_of(LiveRun(known, travel=TRAVELS["car"]), Step(None, None))
    # And what the levels of the scan were corrected by, of one that matches by the signal:
    # nothing while it learns the card, and nothing where that is too far to be a card.
    by_signal = LiveRun(known, by_signal=True)
    assert said_of(by_signal, Step(None, None)) == {
        "found": None,
        "shown": None,
        "card_offset_db": None,
    }
    by_signal.calibration.pairs.extend([-6.26] * 30)
    assert said_of(by_signal, Step(None, None))["card_offset_db"] == -6.3
    by_signal.calibration.pairs.extend([40.0] * 100)
    assert said_of(by_signal, Step(None, None))["card_offset_db"] is None


HOW = [
    [],
    ["--no-walking-pace"],
    ["--along", "matches"],
    ["--weigh", "alike"],
    ["--sequence", "path"],
    ["--match", "signal"],
    ["--travel", "auto"],
    ["--travel", "bicycle", "--max-speed", "5"],
]


@pytest.mark.parametrize("how", HOW, ids=" ".join)
def test_a_log_gone_through_again_in_its_own_ways_says_what_it_says_the_run_said(
    monkeypatch, tmp_path, how
):
    # Off the map for a while, a scan that matches and is not enough to go by, one that is,
    # one that matches nothing and is held, the radio off for a cycle, and on again.
    mapa, log = placed_streets(tmp_path), tmp_path / "corrida.jsonl"
    here, bar = heard("Casa", "Kiosco"), heard("Bar")
    views = [*[[]] * 8, bar, bar, [], here, [], here]
    watching(monkeypatch, views, switches=[None] * 12 + ["soft"], every=2.0)

    def told(ago=0.0):
        return at(cli.time.monotonic() - ago).isoformat(timespec="milliseconds")

    monkeypatch.setattr(netlog, "now_iso", told)
    lived, real = [], LiveRun.follow

    def watched(self, scans, ticking):
        for step in real(self, scans, ticking):
            lived.append(said_of(self, step))
            yield step

    monkeypatch.setattr(LiveRun, "follow", watched)
    flags = ["--locate", "--watch", "--voice", "none", "-i", "wlan0", "-t", "0", "--sweep", "all"]
    ran = [*flags, *how, "--cycles", "15", "--map", str(mapa), "--log", str(log)]
    assert cli.main(ran) == 0
    records = records_for_outing(read_log(log))
    scans = [one for one in records if one.is_scan]
    answers = [one for one in records if one.event == "answer"]
    # Each scan is followed by what the run said of it, as the run said it.
    assert [one.cycle for one in answers] == [one.cycle for one in scans] == [*range(1, 13), 14, 15]
    assert [one.said for one in answers] == lived
    if not how:
        assert [(one.said["found"] is None, one.said["shown"] is None) for one in answers] == [
            *[(True, True)] * 8,
            (False, True),
            (False, False),
            (True, False),
            (False, False),
            (True, True),
            (False, False),
        ]
    # How it went about them is on its first scan, and is the command as it was given.
    assert [one.ways is not None for one in scans] == [True] + [False] * 13
    ways = ways_from_json(scans[0].ways)
    assert ways == cli.ways_of(cli.build_parser().parse_args(ran))
    # And from the log alone, on the map it names, the same is said again.
    lived.clear()
    run, cycles = ways.run(read_map(mapa)), cycles_of(records)
    again = [said_of(run, step) for step in go_through(run, cycles) if step is not None]
    assert again == [one.said for one in answers]
    # Which is what it has the run saying, where that is what is asked of it.
    known, sealed = map_as_read(mapa)
    rerun = Rerun(known, records, as_recorded=True, sealed=sealed)
    moments = [one for one in rerun.moments() if not one.blocked]
    assert as_said(moments) == [
        {key: one.said[key] for key in ("found", "shown")} for one in answers
    ]
    assert not any(one.again or one.unsaid for one in moments) and rerun.changed is False


# --- as its log has it --------------------------------------------------------------


def as_said(moments):
    """What there is to show of some scans, in the words of a log (`said_of`)."""
    run = LiveRun(fingerprints(blocks=1))
    return [said_of(run, Step(one.found, one.shown)) for one in moments]


def lived(tmp_path, changes, scans=None, known=None, late=lambda cycle: 0.03, sealed=None):
    """The log that `--locate --watch --log` leaves of a run: each of the `scans`, and what the
    run said of it so many seconds after (`late`). It goes about its answers as `changes` has it
    from each of its cycles on, {cycle: Ways}. By default it goes down the street at 2 m/s, a
    scan every ten seconds."""
    if scans is None:
        scans = map(json.loads, open(run_log(tmp_path, two_a_second), encoding="utf-8"))
    scans, clock, lines = list(scans), Clock(), []
    read = records_for_outing(read_log(jsonl(tmp_path / "escaneos.jsonl", scans)))
    first, *_ = changes.values()
    followed, heard = Followed(first, known or fingerprints(), clock), LastHeard()
    for fields, record in zip(scans, cycles_of(read), strict=True):
        cycle, when = fields["cycle"], record.time + timedelta(seconds=late(fields["cycle"]))
        clock.now = when.timestamp()
        if cycle in changes:
            if followed.ways != changes[cycle]:
                followed.go_by(changes[cycle])
            on = {"file": "mapa.jsonl", "sha256": sealed or "5d0e" * 16}
            fields = {**fields, "ways": {"map": on, **ways_to_json(changes[cycle])}}
        lines.append(fields)
        if not record.is_scan:
            followed.blocked()
            continue
        look = heard.fill(record)
        said = said_of(followed.run, followed.answer(InView(look.networks, look.swept)))
        told = {"time": when.isoformat(timespec="milliseconds"), "event": "answer"}
        lines.append({**told, "outing": fields["outing"], "cycle": cycle, "said": said})
    return jsonl(tmp_path / "seguida.jsonl", lines)


def changed_in(log, cycle, change):
    """The same log with what it has the run saying of a scan changed, or without it where what
    comes of the change is None."""
    lines = []
    for line in log.read_text(encoding="utf-8").splitlines():
        fields = json.loads(line)
        if fields["event"] == "answer" and fields["cycle"] == cycle:
            fields["said"] = change(fields["said"])
            if fields["said"] is None:
                continue
        lines.append(fields)
    return jsonl(log, lines)


def of_log(log, known=None, **options):
    """A walk gone through as its log has it."""
    options = {"as_recorded": True, **options}
    return Rerun(known or fingerprints(), records_for_outing(read_log(log)), **options)


@pytest.mark.parametrize(
    "step",
    [
        Step(HERE, HERE),
        Step(None, replace(HERE, within_m=19.26)),
        Step(HERE, None),
        Step(None, None),
        Step(*[Location(Place("Alfa", "Bravo", 0.5), 0.4, 1, 0.0, Place("Uno", "Dos", 0.5))] * 2),
    ],
)
def test_what_a_run_said_is_read_back_from_its_log_to_the_last_digit(step):
    run = LiveRun(fingerprints(blocks=1), travel=None)
    run.travel = TRAVELS["car"]
    said = said_of(run, step)
    read = said_from_json(json.loads(json.dumps(said)))
    assert said_of(run, Step(read.found, read.shown)) == said and read.going == TRAVELS["car"]


def test_what_a_log_does_not_say_of_an_answer_is_not_made_up():
    torn = {**SAID_HERE, "uncertain": True, "lon": None, "length_m": None, "within_m": None}
    read = said_from_json({"found": None, "shown": torn}).shown
    # That another stretch matched as well, and not which, nor how many walks agreed on this.
    assert read.uncertain and read.alternative is None and read.matches == 0
    assert fingerprint.how_sure(read) == "best similarity 71%"
    assert fingerprint.otherwise(read) == (
        "Uncertain: another stretch matched as well, and the log does not say which"
    )
    assert (read.place.lat, read.place.lon) == (None, None)  # half a coordinate is none
    assert (read.place.length_m, read.within_m) == (None, None)
    sure = said_from_json({"found": SAID_HERE, "shown": SAID_HERE}).shown
    assert not sure.uncertain and fingerprint.otherwise(sure) is None
    assert said_from_json({"found": None, "shown": None}).going is None


@pytest.mark.parametrize(
    "said",
    [
        None,
        [],
        {},
        {"found": None},
        {"shown": SAID_HERE},
        {"found": "Alfa", "shown": None},
        {"found": SAID_HERE, "shown": {}},
        *(
            {"found": None, "shown": {**SAID_HERE, key: wrong}}
            for key, wrong in (
                ("from", None),
                ("to", 7),
                ("fraction", 1.2),
                ("fraction", None),
                ("score", "0.7"),
                ("uncertain", None),
                ("uncertain", 0),
            )
        ),
    ],
)
def test_an_answer_that_cannot_be_read_is_no_answer_of_nowhere(said):
    assert said_from_json(said) is None


def test_how_it_took_somebody_to_be_going_is_one_of_the_ways_there_are():
    for going, travel in (("bicycle", TRAVELS["bicycle"]), ("sled", None), (["car"], None)):
        assert said_from_json({"found": None, "shown": None, "going": going}).going == travel


CHANGES = {1: Ways(), 20: Ways(along="matches"), 45: Ways(TRAVELS["car"], sequence="path")}


def test_a_run_is_gone_through_as_it_went_with_the_ways_it_had_at_each_scan(tmp_path):
    log = lived(tmp_path, CHANGES)
    answers = [one.said for one in read_log(log) if one.event == "answer"]
    rerun = of_log(log)
    moments = list(rerun.moments())
    assert as_said(moments) == answers and len(moments) == 72 and rerun.ways == AsRecorded()
    # What each rested on is what comes of working it out again as the run did.
    assert not any(one.again or one.unsaid for one in moments)
    assert all(one.shown.matches == 1 and one.speed_ms for one in moments[2:])
    assert {one.travel for one in moments[:44]} == {TRAVELS["foot"]}
    assert {one.travel for one in moments[44:]} == {TRAVELS["car"]}
    assert [rerun.went_by(at) for at in (0, 18, 19, 43, 44, 71)] == [
        (0, CHANGES[1]),
        (0, CHANGES[1]),
        (19, CHANGES[20]),
        (19, CHANGES[20]),
        (44, CHANGES[45]),
        (44, CHANGES[45]),
    ]
    # By the run that did it, which is another from each change on.
    runs = [rerun.run_of(at) for at in (0, 18, 19, 43, 44, 71)]
    assert runs[0] is runs[1] is not runs[2] is runs[3] is not runs[4] is runs[5] is rerun.run
    assert [run.sequence for run in runs[::2]] == ["tie", "tie", "path"]
    # In one set of ways for all of it, it is another run, and says so.
    other = rerun.again(Ways())
    assert as_said(other.moments()) != answers
    assert other.otherwise == (
        "as by default, from scan 20 on with --along matches, from scan 45 on with --travel car "
        "--sequence path"
    )
    assert rerun.otherwise is None and rerun.again(AsRecorded()).otherwise is None


def test_how_a_run_went_about_it_is_said_where_it_is_gone_through_otherwise(tmp_path):
    log = lived(tmp_path, {1: Ways(TRAVELS["bicycle"])})
    assert of_log(log, as_recorded=False).otherwise == "with --travel bicycle"
    assert of_log(log, as_recorded=False, travel=TRAVELS["bicycle"]).otherwise is None
    # Nor is anything said of a log that does not say how it went.
    assert of_log(run_log(tmp_path, two_a_second), as_recorded=False).otherwise is None


def test_an_answer_is_worked_out_again_as_of_when_it_was_given(tmp_path):
    # Every other one took four seconds, and by when its scan was some would be elsewhere.
    late = {cycle: 4.0 if cycle % 2 else 0.1 for cycle in range(1, 73)}
    log = lived(tmp_path, {1: Ways(None)}, hearing_of(tmp_path, in_and_out), late=late.get)
    assert not any(one.again for one in of_log(log).moments())
    lines = [json.loads(one) for one in open(log, encoding="utf-8")]
    for scan, answer in zip(lines[::2], lines[1::2], strict=True):
        answer["time"] = scan["time"]
    assert sum(one.again is not None for one in of_log(jsonl(log, lines)).moments()) > 10


def test_what_an_answer_rested_on_is_not_told_where_it_does_not_come_out_again(tmp_path):
    log = lived(tmp_path, {1: Ways()})
    was = list(of_log(log).moments())
    there = was[29].shown.describe()

    def told(change):
        """What there is of the thirtieth scan, with what the log has of it changed."""
        changed_in(log, 30, change)
        moments = list(of_log(log).moments())
        assert [one.again for one in moments[:29] + moments[30:]] == [None] * 71
        return moments[29]

    def with_shown(**changes):
        return lambda said: {**said, "shown": {**said["shown"], **changes}}

    # Two metres further on, and it is another answer: as the log has it, and nothing beside it
    # but what is of the scan.
    fraction = round(was[29].shown.place.fraction, 4)
    moved = told(with_shown(fraction=fraction + 0.02))
    assert moved.shown.place.fraction == fraction + 0.02
    assert (moved.shown.matches, moved.speed_ms, moved.why) == (0, None, None)
    assert (moved.heard, moved.known) == (was[29].heard, was[29].known)
    assert moved.again == f"{there}, with a match of {was[29].shown.score:.0%}"
    # Less than one is the same, with where the log has it.
    near = told(with_shown(fraction=fraction + 0.005))
    assert near.again is None and near.shown.place.fraction == fraction + 0.005
    assert near.shown.matches == 1 and near.speed_ms == was[29].speed_ms
    for change in (
        with_shown(fraction=fraction, score=0.2),
        with_shown(fraction=fraction, score=was[29].shown.score, uncertain=True),
        with_shown(uncertain=False, to="Imaginaria"),
        lambda said: {**said, "shown": None},
        lambda said: {"found": None, "shown": said["found"]},
        lambda said: {"found": None, "shown": None},
    ):
        assert told(change).again is not None


def test_why_an_answer_was_held_is_not_told_of_another(tmp_path):
    # Down the street for a minute, and then nothing in view, which the answer is held over.
    scans = hearing_of(tmp_path, lambda second: 2.0 * second if second < 60 else -900)
    log = lived(tmp_path, {1: Ways()}, scans)
    held = list(of_log(log).moments())[6]
    assert held.found is None and held.why.startswith("Nothing on the map looks like this scan")
    changed_in(log, 7, lambda said: {**said, "shown": {**said["shown"], "score": 0.5}})
    other = list(of_log(log).moments())[6]
    assert other.why is None and other.again.endswith(", held")


@pytest.mark.parametrize(
    ("found", "shown", "said"),
    [
        (HERE, HERE, "{}, with a match of 71%"),
        (replace(HERE, doubted=True), replace(HERE, doubted=True), "{}, with a match of 71%, un"),
        (None, HERE, "{}, with a match of 71%, held"),
        (HERE, None, "{}, with a match of 71%, not enough to go by"),
        (None, None, "not on the map"),
    ],
)
def test_what_comes_out_again_is_told_with_all_that_makes_it_another(
    tmp_path, monkeypatch, found, shown, said
):
    monkeypatch.setattr(LiveRun, "follow", lambda *_: iter([Step(found, shown)] * 99))
    log = lived(tmp_path, {1: Ways()})
    changed_in(log, 1, lambda said: {"found": None, "shown": {**SAID_HERE, "to": "Otra"}})
    first = next(of_log(log).moments())
    assert first.again.startswith(said.format(HERE.describe()))


def test_a_stretch_of_no_known_length_is_gone_along_by_its_hundredths(tmp_path):
    known = [replace(one, place=replace(one.place, length_m=None)) for one in fingerprints()]
    log = lived(tmp_path, {1: Ways()}, known=known)
    moments = list(of_log(log, known).moments())
    assert not any(one.again for one in moments)
    fraction = moments[29].shown.place.fraction

    def comes_out_again(there):
        changed_in(log, 30, lambda said: {**said, "shown": {**said["shown"], "fraction": there}})
        return list(of_log(log, known).moments())[29].again is None

    assert comes_out_again(round(fraction + 0.009, 4))
    assert not comes_out_again(round(fraction + 0.02, 4))


def test_a_scan_that_its_log_has_no_answer_for_is_not_one_off_the_map(tmp_path):
    log = changed_in(lived(tmp_path, {1: Ways()}), 30, lambda said: None)
    changed_in(log, 31, lambda said: {**said, "found": "por ahí"})
    track = GpsTrack(gps(tmp_path, route(WALKED)))
    moments = list(of_log(log, track=track).moments())
    assert [at for at, one in enumerate(moments) if one.unsaid] == [29, 30]
    for one in moments[29:31]:
        assert (one.found, one.shown, one.again, one.why) == (None, None, None, None)
        assert one.compared == UNSAID and one.wrong is None and one.heard
    # The rest are what they were, and so is what the report counts.
    assert not any(one.again for one in moments)
    check = of_log(log, track=track).check()
    assert (check.scans, check.unsaid, len(check.compared)) == (70, 2, 70)
    said = unwrapped(format_run_check(check))
    assert "The log has no answer for 2 scans more." in said and "70 (100%)" in said


@pytest.mark.parametrize("reading", [{"travel": "sled"}, {"wind": "north"}])
def test_a_run_whose_log_does_not_say_what_it_said_cannot_be_shown_saying_it(tmp_path, reading):
    walk = run_log(tmp_path, two_a_second)
    for log in (
        walk,
        # What it said and not how it went about it, and the other way about.
        jsonl(tmp_path / "a.jsonl", without(lived(tmp_path, {1: Ways()}), "ways")),
        jsonl(tmp_path / "b.jsonl", without(lived(tmp_path, {1: Ways()}), "said")),
        # And one that only says so later on, which is of its first scans as well.
        jsonl(tmp_path / "c.jsonl", without(lived(tmp_path, CHANGES), "ways", first=True)),
    ):
        assert "from its first scan on, which --locate --watch --log writes in it, from" in (
            of_log(log, as_recorded=False).unrecorded
        )
        with pytest.raises(RunCheckError, match="the log does not have what a run said"):
            of_log(log)
        with pytest.raises(RunCheckError, match="the log does not have what a run said"):
            of_log(log, as_recorded=False).again(AsRecorded())
    # A later Enodia may go about it in ways that this one has no word for.
    lines = [json.loads(one) for one in open(lived(tmp_path, CHANGES), encoding="utf-8")]
    (scan,) = [one for one in lines if one["event"] == "scan" and one["cycle"] == 20]
    scan["ways"].update(reading)
    with pytest.raises(RunCheckError, match="scan 20 of the log says that the run went about its"):
        of_log(jsonl(tmp_path / "d.jsonl", lines))


def without(log, field, first=False):
    """The lines of a log without what one field has, or without the first that has it."""
    lines = [json.loads(one) for one in open(log, encoding="utf-8")]
    with_it = [one for one in lines if field in one]
    for one in with_it[: 1 if first else None]:
        del one[field]
    return [one for one in lines if one["event"] != "answer" or "said" in one]


def test_the_radio_can_be_blocked_before_the_first_scan_says_how_it_goes_about_it(tmp_path):
    scans = [json.loads(one) for one in open(run_log(tmp_path, two_a_second), encoding="utf-8")]
    for at_ in (0, 1, 30):
        blocked = {**scans[at_], "event": "scan_failed", "reason": "radio blocked"}
        del blocked["networks"]
        scans[at_] = blocked
    rerun = of_log(lived(tmp_path, {3: Ways(TRAVELS["car"]), 40: Ways()}, scans))
    moments = list(rerun.moments())
    assert [at_ for at_, one in enumerate(moments) if one.blocked] == [0, 1, 30]
    assert not any(one.again or one.unsaid for one in moments)
    assert rerun.went_by(0) == rerun.went_by(38) == (0, Ways(TRAVELS["car"]))
    assert rerun.went_by(39) == (39, Ways())
    assert moments[0].travel == TRAVELS["car"]


SINCE = "2026-09-09T10:00:00-03:00/later"


def test_the_map_of_a_run_as_its_log_has_it_is_the_one_there_was_by_then(tmp_path):
    log = lived(tmp_path, {1: Ways()})
    mine = fingerprints(outing="2026-09-05T17:00:00-03:00/o1", days=0)
    later = fingerprints(outing=SINCE, days=-4)
    everything = [*fingerprints(), *mine, *later]
    track = GpsTrack(gps(tmp_path, route(WALKED)))
    rerun = of_log(log, everything, track=track)
    assert rerun.itself == (mine[0].outing,) and rerun.since == (SINCE,)
    assert list(rerun.run.fingerprints) == fingerprints()
    # So it comes out as it did, where with what was walked since two walks would agree.
    assert {one.shown.matches for one in rerun.moments()} == {1}
    said = unwrapped(format_run_check(of_log(log, everything, track=track).check()))
    assert said.startswith(
        "Map: 300 fingerprints, 15 walks over 15 stretches, 1 outing. Left out of the map, as the "
        "run did not have it: this walk, which it has as 2026-09-05T17:00:00-03:00/o1; and 1 "
        f"outing walked since, {SINCE}. 72 scans from"
    )
    assert "each with what the run said of it as it went, by its log, and set against" in said
    # Worked out in some ways it is on the map there is now, and as its log has it on that one,
    # whichever of the two is asked for first.
    now = of_log(log, everything, track=track, as_recorded=False)
    assert now.since == () and {one.shown.matches for one in now.moments()} == {2}
    then = now.again(AsRecorded())
    assert then.since == (SINCE,) and then.blocks.summary.fingerprints == 300
    assert now.since == () and now.blocks.summary.fingerprints == 600
    # On the map as it was, other ways are set beside what it said.
    assert {one.shown.matches for one in rerun.again(Ways(along="matches")).moments()} == {1}
    with pytest.raises(RunCheckError, match="all that the map has was walked after this run"):
        of_log(log, later)
    with pytest.raises(RunCheckError, match="all that the map has was walked after this run"):
        of_log(log, later, as_recorded=False).again(AsRecorded())


def test_what_a_run_said_is_on_the_streets_as_the_map_had_them_then(tmp_path):
    # Somebody went down that street since, and noted a corner half way down each block. On the map
    # of today each of those is two, and no answer of the run was on any: with that walk taken out
    # its corners stayed, and none of the scans could be set against the GPS.
    log, track = lived(tmp_path, {1: Ways()}), GpsTrack(gps(tmp_path, route(WALKED)))
    later = []
    for one in fingerprints(outing=SINCE, days=-4):
        place, second = one.place, one.place.fraction >= 0.5
        middle = f"{place.name_from} bis"
        half = {"name_from": middle} if second else {"name_to": middle}
        place = replace(place, fraction=2 * place.fraction - second, length_m=50.0, **half)
        later.append(replace(one, place=place, walk=f"{one.walk}-{second}"))
    known = as_one([*fingerprints(), *later])
    assert len({one.place.key for one in known}) == 30
    rerun = of_log(log, known, track=track)
    assert rerun.since == (SINCE,) and list(rerun.run.fingerprints) == fingerprints()
    check = rerun.check()
    assert len(check.compared) == 72 and not check.left
    assert check.compared == of_log(log, track=track).check().compared


@pytest.mark.parametrize(
    ("sealed", "changed"), [("ab" * 32, False), ("cd" * 32, True), (None, None)]
)
def test_the_map_is_told_to_have_changed_by_the_sum_of_its_file(tmp_path, sealed, changed):
    track = GpsTrack(gps(tmp_path, route(WALKED)))
    log = lived(tmp_path, {1: Ways()}, sealed="ab" * 32)
    rerun = of_log(log, track=track, sealed=sealed)
    assert rerun.changed is changed
    said = unwrapped(format_run_check(rerun.check()))
    assert ("The map has changed since. The run was on another, by the SHA-256" in said) == (
        changed is True
    )
    # How it is worked out by default says nothing of it, being of the map there is.
    plain = of_log(log, track=track, sealed=sealed, as_recorded=False).check()
    assert "has changed since" not in format_run_check(plain)


def test_the_map_that_a_log_does_not_say_is_not_told_to_have_changed(tmp_path):
    lines = [json.loads(one) for one in open(lived(tmp_path, {1: Ways()}), encoding="utf-8")]
    for named in ("mapa.jsonl", {"file": "mapa.jsonl"}, {"sha256": 7}):
        lines[0]["ways"]["map"] = named
        assert of_log(jsonl(tmp_path / "d.jsonl", lines), sealed="ab" * 32).changed is None


def test_the_report_is_of_what_the_log_has_the_run_saying(tmp_path, monkeypatch):
    log, track = lived(tmp_path, CHANGES), GpsTrack(gps(tmp_path, route(WALKED)))
    records = records_for_outing(read_log(log))
    answers = [said_from_json(one.said).shown for one in records if one.event == "answer"]
    # It is there to be read: nothing is matched against the map again.
    monkeypatch.setattr(LiveRun, "follow", lambda *_: iter(()))
    check = check_run(fingerprints(), records, track, as_recorded=True)
    assert [one.shown for one in check.compared] == answers and check.recorded
    # On a map without the streets that it said, there is no saying where that was.
    fewer = check_run(fingerprints(blocks=10), records, track, as_recorded=True)
    gone = sum(one.place.key[0] >= "real y 10" for one in answers)
    assert fewer.left == {NOT_ON_IT: gone} and gone == 22
    said = unwrapped(format_run_check(fewer))
    assert (
        "Left out of it all: 22 scans that the run had on a stretch that the map does not have, so "
        "it is not the map that the run was on." in said
    )
    assert "not in the table, with no saying" not in said


def test_the_report_has_how_the_run_took_somebody_to_be_going(tmp_path):
    log = lived(tmp_path, {1: Ways(None)}, hearing_of(tmp_path, in_and_out))
    track = GpsTrack(gps(tmp_path, route(WALKED)))
    went = Counter(one.said["going"] for one in read_log(log) if one.event == "answer")
    check = of_log(log, track=track).check()
    assert check.went == {TRAVELS[name].said: many for name, many in went.items()}
    assert len(went) > 1 and "By how fast the answers moved, you went" in format_run_check(check)
    # And at each scan it is the way that the log has, whatever comes of working it out again.
    moments = list(of_log(log).moments())
    assert Counter(one.travel.said for one in moments) == check.went
    other = next(name for name, one in TRAVELS.items() if one != moments[29].travel)
    changed_in(log, 30, lambda said: {**said, "going": other})
    then = list(of_log(log).moments())[29]
    assert then.travel == TRAVELS[other] and then.again is None


def hearing_of(tmp_path, hearing):
    return [json.loads(one) for one in open(run_log(tmp_path, hearing), encoding="utf-8")]


@pytest.mark.parametrize("how", [{}, {"by_rarity": False}, {"by_signal": True}])
def test_the_block_a_scan_is_most_like_is_the_one_it_was_matched_to(tmp_path, how):
    # Asked once the run is over, of each of its scans. The card of the map read twelve decibels
    # higher, which matching by the signal finds out as it goes, and corrects.
    louder = [replace(one, networks=tuple(shifted(one.networks, 12))) for one in fingerprints()]
    log = run_log(tmp_path, two_a_second)
    rerun = Rerun(louder, records_for_outing(read_log(log)), **how)
    run, moments = rerun.run, list(rerun.moments())
    assert len(moments) == 72 and (run.calibration is None) == ("by_signal" not in how)
    for moment in moments:
        alike = run.alike(moment.look)
        most, there = max(zip(alike, run.fingerprints, strict=True), key=lambda one: one[0])
        # By that scan alone, before the levels have a say, and as much as it was ranked on.
        first, *_ = fingerprint._candidates(
            run.fingerprints, moment.look, run.by_signal, by_rarity=run.weigh
        )
        assert first.place.key == there.place.key and first.weight == pytest.approx(most)
        # Which is a mean, and the answer has the best of what it is the mean of.
        assert 0.15 <= most <= first.score + 1e-9
        assert first.score == pytest.approx(moment.found.score)
    if run.calibration is not None:
        assert run.calibration.offset == pytest.approx(-12, abs=1)


def test_how_alike_a_place_is_goes_by_what_the_same_walk_heard_around_it():
    def at_second(second, metres, walk="uno"):
        when = None if second is None else at(second)
        place = Place("A", "B", metres / 100, *spot(metres), 100.0)
        # With one on a channel that the scan did not listen on, which is no difference from it.
        other = {"ssid": "5G", "bssid": "02:00:00:00:02:00", "frequency": 5180, "signal_dbm": -50}
        networks = tuple(map(network_from_json, [*in_view(metres), other]))
        return Fingerprint(place, networks, "", walk, when)

    known = [
        at_second(100, 50),  # out of order, as two logs that were put together may be
        at_second(0, 0),
        at_second(15, 10),
        at_second(31, 25),
        at_second(5, 10, walk="otro"),
        at_second(7, 10, walk=""),  # with no walk, or no time, each is one by itself
        at_second(8, 25, walk=""),
        at_second(None, 0),
        at_second(None, 25),
    ]
    run = LiveRun(known, by_rarity=False)
    look = InView(list(map(network_from_json, in_view(0))), frozenset({2412}))
    query = {one.key: one.strength for one in look}
    alone = [similarity(query, one, heard_on=look.swept) for one in known]
    assert len(set(alone[:4])) == 4 and alone[1] == 1.0
    two = (alone[1] + alone[2]) / 2
    assert run.alike(look) == pytest.approx([alone[0], two, two, *alone[3:]])


@pytest.mark.parametrize("how", [{}, {"by_rarity": False}, {"by_signal": True}])
def test_what_a_network_says_of_two_blocks_is_what_the_matching_would_lose_without_it(how):
    def seen(name, dbm=-60, frequency=2412):
        bssid = f"02:00:00:00:00:{ord(name):02x}"
        one = {"ssid": name, "bssid": bssid, "frequency": frequency, "signal_dbm": dbm}
        return network_from_json(one)

    def block(ends, walk, *networks):
        return [
            Fingerprint(
                Place(*ends, along / 100, *spot(along), 100.0), networks, "", walk, at(when)
            )
            for when, along in ((0, 40), (5, 60))
        ]

    one, other, far = ("A", "B"), ("B", "C"), ("C", "D")
    both, away = seen("s"), seen("x", frequency=5180)
    known = [
        *block(one, "uno", both, seen("p"), seen("m"), away),
        *block(other, "dos", both, seen("q")),
        *block(far, "tres", seen("z")),
    ]
    one, other = known[0].place.key, known[2].place.key
    look = InView([both, seen("p")], frozenset({2412}))
    run = LiveRun(known, **how)
    apart = run.tell_apart(look, one, other)
    alike = run.alike(look)
    assert (apart.one.score, apart.other.score) == pytest.approx((alike[0], alike[2]))
    assert (apart.one.place.key, apart.other.place.key) == (known[0].place.key, known[2].place.key)
    assert apart.one.place.fraction == pytest.approx(0.5)
    says = {name.key[-2:]: name for name in apart.says}
    # What it did not listen for says nothing, and neither does a block that is not of the two.
    p, q, m = (f"{ord(name):02x}" for name in "pqm")
    assert says.keys() == {f"{ord('s'):02x}", p, q, m}
    assert says[p].heard and says[p].leans > 0 and says[p].level == -60
    # One that is at the other and was not heard says it is not that one, and so the other way.
    assert not says[q].heard and says[q].leans > 0 and says[q].level is None
    assert not says[m].heard and says[m].leans < 0
    assert [abs(each.leans) for each in apart.says] == sorted(
        (abs(each.leans) for each in apart.says), reverse=True
    )
    # It is the difference there is, less the one there is with that network nowhere.
    if run.weigh is False:
        assert says[p].leans == pytest.approx((2 / 3 - 1 / 3) - (1 / 2 - 1 / 2))
    # Asked the other way round it is the same, of the other.
    back = {name.key[-2:]: name.leans for name in run.tell_apart(look, other, one).says}
    assert back == pytest.approx({name: -each.leans for name, each in says.items()})
    # With no other named it is the next most like the scan, and one that is not there is none.
    assert run.tell_apart(look, one) == apart
    assert (
        run.tell_apart(look, one, ("X", "Y")) is None and run.tell_apart(look, ("X", "Y")) is None
    )
    assert LiveRun(known[:2], **how).tell_apart(look, one) is None


# --- what it is set against -----------------------------------------------------


def test_a_run_with_nothing_wrong_is_where_the_gps_was(tmp_path):
    check = checked(tmp_path, two_a_second, WALKED)
    assert check.scans == len(check.compared) == 72 and not check.left
    assert all(one.on_map and one.on_block for one in check.compared)
    assert max(one.off_m for one in check.compared) < 8
    assert abs(check.trailing.behind_m) < 1
    assert check.trailing.going_ms == pytest.approx(2.0, abs=0.01)
    report = format_run_check(check)
    said = unwrapped(report)
    assert "Map: 300 fingerprints, 15 walks over 15 stretches, 1 outing." in said
    assert "72 scans from 17:00:00 to 17:11:50 on 2026-09-05, each located as" in said
    assert "  scans                           72             0             0\n" in report
    assert "  given a place            72 (100%)             -             -\n" in report
    assert "  on the right block       72 (100%)             -             -\n" in report
    assert "held 72 of the 72 given on the map. It promises two in three." in said
    assert "The GPS put its own error at 4 m in the middle" in said
    assert "Timed by the laptop's time of day, which agreed with GNSS time." in said
    assert "in the map too" not in said and "Left out" not in said
    assert "no coordinates" not in said and "not in the table" not in said


@pytest.mark.parametrize(
    ("late", "says"),
    [
        (5, "It ran 10 m behind you, give or take 0: 5 s at the 7 km/h you were going."),
        (-4, "It ran 8 m ahead of you, give or take 0: 4 s at the 7 km/h you were going."),
    ],
)
def test_how_far_behind_it_ran_is_measured_along_the_way_somebody_was_going(tmp_path, late, says):
    check = checked(tmp_path, lambda second: 2.0 * (second - late), WALKED)
    assert check.trailing.behind_m == pytest.approx(2.0 * late, abs=0.6)
    assert says in unwrapped(format_run_check(check))


def test_a_few_minutes_are_too_few_to_say_how_far_behind_it_ran(tmp_path):
    # And so is standing there for twelve, when there is nothing to be behind.
    for seconds, legs in ((540, WALKED), (720, [(-10, spot(700)), (730, spot(700))])):
        check = checked(tmp_path, two_a_second, legs, seconds=seconds)
        assert check.trailing is None
        assert "takes 10 minutes of going somewhere on the map" in format_run_check(check)


def test_the_minutes_that_were_off_together_are_what_is_in_doubt(tmp_path):
    # Every other minute it has them ten metres behind, and the rest where they are: five
    # on average, and seventy scans say no more of it than the twelve minutes do.
    check = checked(tmp_path, lambda second: 2.0 * second - (10 if second // 60 % 2 else 0), WALKED)
    assert check.trailing.behind_m == pytest.approx(5.0, abs=1)
    assert check.trailing.doubt_m == pytest.approx(2 * 5 / 12**0.5, abs=0.5)


def test_off_the_map_any_place_is_a_wrong_one(tmp_path):
    # The scans go on hearing the street while the GPS leaves it: for four minutes along
    # it, four more thirty metres off it, and the last four two hundred.
    legs = [
        (-10, spot(-20)),
        (239, spot(478)),
        (240, spot(480, 30)),
        (479, spot(958, 30)),
        (480, spot(960, 200)),
        (730, spot(1460, 200)),
    ]
    check = checked(tmp_path, two_a_second, legs)
    zones = [(one.on_map, one.off_map) for one in check.compared]
    assert [zones.count(one) for one in ((True, False), (False, False), (False, True))] == [24] * 3
    off = [one.off_m for one in check.compared if one.off_map]
    assert min(off) > 199 and not any(one.on_block for one in check.compared if one.off_map)
    rows = [line.split() for line in format_run_check(check).splitlines()]
    assert ["given", "a", "place", "24", "(100%)", "24", "(100%)", "24", "(100%)"] in rows
    assert ["on", "the", "right", "block", "24", "(100%)", "-", "-"] in rows


def test_the_right_block_is_the_one_the_gps_was_on(tmp_path):
    # It has them two hundred metres back: on the map, and on another block of it.
    check = checked(tmp_path, lambda second: 2.0 * second - 200, WALKED)
    placed = [one for one in check.compared if one.shown is not None]
    assert len(placed) > 50 and not any(one.on_block for one in placed)
    assert "0 (0%)" in format_run_check(check)


def test_a_block_that_bends_is_the_map_all_along_it(tmp_path):
    # Fifty metres east and fifty north: the straight line between its corners passes
    # thirty-five metres from the bend.
    def bent(metres):
        return spot(min(metres, 50), -max(0, metres - 50))

    known = fingerprints(blocks=1, where=bent)
    legs = [(-10, bent(50)), (730, bent(50))]
    check = checked(tmp_path, lambda second: 50.0, legs, known, seconds=10)
    assert all(one.on_map and one.on_block and one.beyond_m < 3 for one in check.compared)
    assert distance_metres(*bent(50), *spot(25, -25)) > 35


# --- what cannot be set against it ------------------------------------------------


def test_the_scans_the_gps_says_nothing_of_are_left_out_and_counted(tmp_path):
    reports = route(WALKED, skip=range(100, 200))
    for one in reports[210:310]:  # from five minutes on, for a hundred seconds
        one["eph"] = 40.0
    check = checked(tmp_path, two_a_second, WALKED, reports=reports)
    assert check.left == {
        "the GPS had no position then": 10,
        "the GPS put its own error over 25 m": 10,
    }
    said = format_run_check(check)
    assert "  20 scans not in the table, with no saying where the GPS was:\n" in said
    assert "    10: the GPS had no position then" in said


def test_a_clock_in_doubt_compares_nothing_unless_told(tmp_path):
    reports = route(WALKED, arrived=9.0)
    with pytest.raises(RunCheckError, match="none of the 72 scans can be set against the GPS: 72"):
        checked(tmp_path, two_a_second, WALKED, reports=reports)
    check = checked(tmp_path, two_a_second, WALKED, reports=reports, trust_clock=True)
    assert len(check.compared) == 72
    assert "No position arrived sooner than 9.0 s after the GPS took it" in format_run_check(check)


def test_a_gps_that_puts_no_error_on_its_positions_is_not_given_one(tmp_path):
    check = checked(tmp_path, two_a_second, WALKED, reports=route(WALKED, eph=None))
    assert len(check.compared) == 72 and "its own error" not in format_run_check(check)


def test_a_block_without_coordinates_is_said_to_be_one(tmp_path):
    check = checked(tmp_path, two_a_second, WALKED, fingerprints(bare=(5,)))
    unmeasured = [one for one in check.compared if one.shown and one.off_m is None]
    assert check.unplaced == 1 and len(unmeasured) >= 4
    assert not any(one.on_map for one in unmeasured[1:-1])
    said = format_run_check(check)
    assert f"Left out of the errors: {len(unmeasured)} answers without coordinates." in said
    assert "The map has no coordinates for 1 of its 15 stretches, and somebody" in said


def test_the_band_is_only_judged_the_way_it_was_measured(tmp_path):
    check = checked(tmp_path, two_a_second, WALKED, by_signal=True, paced=False)
    assert len(check.compared) == 72 and "The band" not in format_run_check(check)


@pytest.mark.parametrize("by", TRAVELS)
def test_a_run_goes_by_how_somebody_went(tmp_path, by):
    records, travel = records_for_outing(read_log(run_log(tmp_path, two_a_second))), TRAVELS[by]
    run = Rerun(fingerprints(), records, travel=travel).run
    assert run.travel is travel and run.pace is not None
    assert (run.pace.max_speed_ms, run.pace.acceleration_ms2) == (
        travel.max_speed_ms,
        travel.acceleration_ms2,
    )
    # And with no pace the answers are as far off as they were said to be for them.
    run = Rerun(fingerprints(), records, travel=travel, paced=False).run
    assert run.travel is travel and run.pace is None


def in_and_out(second):
    """Two minutes on foot, one by car and the rest on foot, in metres down the street."""
    walked, driven = min(second, 120) + max(second - 180, 0), min(max(second - 120, 0), 60)
    return 1.5 * walked + 10.0 * driven


@pytest.mark.parametrize("paced", [True, False])
def test_a_run_that_nobody_has_told_works_out_how_somebody_goes(tmp_path, paced):
    records = records_for_outing(read_log(run_log(tmp_path, in_and_out, 600, every=5)))
    rerun, went = Rerun(fingerprints(), records, travel=None, paced=paced), []
    for moment in rerun.moments():
        travel, pace = moment.travel, rerun.run.pace
        went.append(travel.said)
        # The pace and how far off the answer may be go by it from that very scan.
        assert moment.shown.within_m == travel.band_m(moment.shown.score)
        assert (pace is not None) == paced
        if pace is not None:
            limits = travel.max_speed_ms, travel.acceleration_ms2
            assert (pace.max_speed_ms, pace.acceleration_ms2) == limits
    turns = [said for said, _ in groupby(went)]
    assert turns == ["on foot", "by bicycle", "by car", "by bicycle", "on foot"]
    assert rerun.run.went == Counter(went)


def test_the_report_says_how_somebody_was_taken_to_be_going_when_nobody_said(tmp_path):
    legs = [(second, spot(in_and_out(second))) for second in (0, 120, 180, 600)]
    check = checked(tmp_path, in_and_out, legs, seconds=600, travel=None)
    said = re.search(
        r"By how fast the answers moved, you went on foot for (\d+)% of the scans, "
        r"by bicycle for (\d+)%, by car for (\d+)%\.",
        unwrapped(format_run_check(check)),
    )
    assert said is not None and sum(check.went.values()) == 60
    assert sum(map(int, said.groups())) == pytest.approx(100, abs=1)
    told = checked(tmp_path, in_and_out, legs, seconds=600, travel=TRAVELS["car"])
    assert not told.went and "By how fast" not in format_run_check(told)


def test_a_map_without_coordinates_cannot_tell_how_fast_somebody_went(tmp_path):
    records = records_for_outing(read_log(run_log(tmp_path, two_a_second)))
    with pytest.raises(RunCheckError, match="no coordinates to tell how fast you went by"):
        Rerun(fingerprints(bare=range(15)), records, travel=None)


@pytest.mark.parametrize("by", TRAVELS)
def test_an_answer_says_how_far_off_it_may_be_and_more_the_longer_it_is_held(by):
    # Over scans that match nothing, by a clock that goes back an hour in the end, as that of a
    # log can: nobody was ever nearer for that.
    travel, looks = TRAVELS[by], [in_view(105), [], [], []]
    clock = iter((0.0, 2.0, 4.0, -3600.0))
    run = LiveRun(fingerprints(), travel=travel)
    scans = [InView(list(map(network_from_json, one))) for one in looks]
    first, *held = run.follow(scans, lambda: next(clock))
    assert first.found is first.shown
    assert first.shown.within_m == travel.band_m(first.shown.score) < travel.band_m(0.5)
    assert [one.found for one in held] == [None] * 3
    grown = [one.shown.within_m - first.shown.within_m for one in held]
    assert grown == pytest.approx([2 * travel.band_grows_ms, 4 * travel.band_grows_ms, 0.0])
    # It is the same answer but for that.
    same = [replace(one.shown, within_m=first.shown.within_m) for one in held]
    assert same == [first.shown] * 3


@pytest.mark.parametrize("how", [{"by_signal": True}, {"by_rarity": False}, {"bare": (1,)}])
def test_how_far_off_an_answer_may_be_is_only_said_where_it_was_measured(how):
    # Which was by networks weighed by rarity. And one with no place has none to be off from.
    known = fingerprints(bare=how.get("bare", ()))
    run = LiveRun(known, **{name: value for name, value in how.items() if name != "bare"})
    scans = [InView(list(map(network_from_json, one))) for one in (in_view(150), [])]
    first, held = run.follow(scans, lambda: 0.0)
    assert first.shown is not None and first.shown.within_m is None
    assert held.shown == first.shown


def test_a_walk_that_is_in_the_map_is_left_out_of_it(tmp_path):
    mine = fingerprints(outing="2026-09-05T17:00:00-03:00/o1", days=0)
    check = checked(tmp_path, two_a_second, WALKED, [*fingerprints(), *mine])
    assert check.itself == ("2026-09-05T17:00:00-03:00/o1",)
    assert check.summary.fingerprints == 300
    said = format_run_check(check)
    assert "This walk is in the map too, as 2026-09-05T17:00:00-03:00/o1, and was left" in said
    named = replace(check, itself=("2026-09-05/3f9a2c1d5b7e80461c2d3e4f5a6b7c8d",))
    assert "too, as 2026-09-05/3f9a2c1d, and was left" in format_run_check(named)
    with pytest.raises(RunCheckError, match="holds nothing but this walk"):
        checked(tmp_path, two_a_second, WALKED, mine)


def test_a_walk_from_before_logs_named_theirs_is_known_by_its_scans():
    mine, other = fingerprints(blocks=1, outing="", days=0), fingerprints(blocks=1)
    unnamed = [netlog.LogRecord("scan", one.time) for one in mine[:3]]
    rest, itself = without_walk([*other, *mine], unnamed)
    assert list(rest) == [*other, *mine[3:]] and itself == ("",)
    # A log that does name its walk is known by that alone, whoever else was out then.
    named = [netlog.LogRecord("scan", one.time, outing="o9") for one in mine]
    assert without_walk(mine, named) == (mine, ())


def test_the_map_as_it_was_has_no_outing_that_was_not_over_by_then():
    before, during, after, unnamed, undated = (
        fingerprints(blocks=1, outing=outing, days=0) for outing in ("a", "b", "c", "", "e")
    )
    before = [replace(one, time=one.time - timedelta(days=1)) for one in before]
    after = [replace(one, time=one.time + timedelta(days=1)) for one in after]
    undated = [replace(one, time=None) for one in undated]
    known = [*before, *during, *after, *unnamed, *undated]
    # Half way through the second, which is out of it whole. One that has no name is out of it
    # from there on, since nothing says what else is of its walk.
    rest, since = as_of(known, during[10].time)
    assert list(rest) == [*before, *unnamed[:10], *undated] and since == ("b", "c")
    assert as_of(known, after[-1].time + timedelta(seconds=1)) == (known, ())
    # Nor is one over by the end of the first half of it, for having a notebook for each.
    first = fingerprints(blocks=1, outing="ida/3f9a2b10", days=0)
    then = [
        replace(one, outing="vuelta/3f9a2b10", time=one.time + timedelta(hours=1)) for one in first
    ]
    known = as_one([*before, *first, *then])
    rest, since = as_of(known, then[10].time)
    assert list(rest) == before and since == ("ida/3f9a2b10",)


@pytest.mark.parametrize(
    ("known", "why"),
    [
        ([], "there is nothing in the map"),
        (fingerprints(bare=range(15)), "the map has no coordinates to set against a GPS"),
    ],
)
def test_a_map_that_places_nothing_has_nothing_to_check(tmp_path, known, why):
    records = records_for_outing(read_log(run_log(tmp_path, two_a_second)))
    with pytest.raises(RunCheckError, match=why):
        check_run(known, records, GpsTrack(gps(tmp_path, route(WALKED))))


# --- a scan of it ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "which"),
    [
        ("1", 0),
        ("13", 12),
        ("0013", 12),
        ("23:59:40", 0),
        ("23:59", None),  # which is 23:59:00, before it began, and then of the day after
        ("23:59:49", 0),  # none had been since
        ("23:59:50", 1),
        ("00:00", 2),  # the walk went on past midnight
        ("0:00:09", 2),
        ("00:01:40", 12),
    ],
)
def test_a_scan_is_told_by_its_number_or_by_when_it_was(said, which):
    # A scan every ten seconds from 23:59:40.25: its second is the one that is written of it.
    start = at(7 * 3600 - 20 + 0.25)
    cycles = [
        LogRecord(event="scan", cycle=number, time=start + timedelta(seconds=10 * number))
        for number in range(13)
    ]
    if which is None:
        with pytest.raises(RunCheckError, match=r"23:59: the walk went from 23:59:40 to 00:01:40"):
            which_scan(cycles, said)
    else:
        assert which_scan(cycles, said) == which


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("0", "0: the walk has scans 1 to 3"),
        ("4", "4: the walk has scans 1 to 3"),
        ("-1", "-1: a scan is told by its number or by the time, HH:MM[:SS]"),
        ("17:0", "17:0: a scan is told by its number or by the time, HH:MM[:SS]"),
        ("\u0661", "\u0661: a scan is told by its number or by the time, HH:MM[:SS]"),
        ("17:00:21", "17:00:21: the walk went from 17:00:00 to 17:00:20"),
        ("25:00", "25:00: that is no time of the day"),
        ("17:00:60", "17:00:60: that is no time of the day"),
    ],
)
def test_a_scan_that_there_is_not_is_none(said, why):
    cycles = [LogRecord(event="scan", cycle=n, time=at(10 * n)) for n in range(3)]
    with pytest.raises(RunCheckError) as refused:
        which_scan(cycles, said)
    assert str(refused.value) == why


def test_a_cycle_with_no_time_is_told_by_its_number_alone():
    cycles = [LogRecord(event="scan_failed", cycle=1), LogRecord(event="scan", time=at(0))]
    assert (which_scan(cycles, "1"), which_scan(cycles, "17:00")) == (0, 1)


# --- the command ------------------------------------------------------------------


@pytest.fixture
def files(tmp_path):
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, fingerprints())
    log = run_log(tmp_path, two_a_second)
    return [
        "--locate",
        str(log),
        "--gps",
        str(gps(tmp_path, route(WALKED))),
        "--map",
        str(mapa),
    ]


def test_the_command_reports_every_scan_of_the_log_and_says_nothing_aloud(files, capsys):
    assert cli.main(files) == 0
    out, err = capsys.readouterr()
    assert "72 scans from 17:00:00 to 17:11:50" in out and "72 (100%)" in out
    assert "Say (" not in out and "You are" not in out and not err


def test_the_command_reports_what_the_run_said_where_it_is_asked_for(files, tmp_path, capsys):
    log = lived(tmp_path, CHANGES, sealed=map_as_read(files[5])[1])
    files[1] = str(log)
    assert cli.main([*files, "--as-recorded"]) == 0
    out, err = capsys.readouterr()
    assert not err and "with what the run said of it as it went, by its log" in unwrapped(out)
    check = of_log(log, track=GpsTrack(files[3])).check()
    assert out == f"{format_run_check(check)}\n" and "has changed since" not in out
    # Without it, it is worked out in one way for all of it. That is said by default, when it is
    # not the way of the run, and not when it was asked for.
    assert cli.main(files) == 0
    out, err = capsys.readouterr()
    assert "each located as --locate --watch locates it" in unwrapped(out)
    assert err == (
        "note: the run itself went about its answers as by default, from scan 20 on with --along "
        "matches, from scan 45 on with --travel car --sequence path, by its log. This is worked "
        "out as by default. --as-recorded has what the run said\n"
    )
    assert cli.main([*files, "--travel", "car"]) == 0 and not capsys.readouterr().err
    files[1] = str(lived(tmp_path, {1: Ways()}))
    assert cli.main(files) == 0 and not capsys.readouterr().err
    # The map is told to be another where it is.
    assert cli.main([*files, "--as-recorded"]) == 0
    assert "The map has changed since. The run was on another" in capsys.readouterr().out
    # And the log of a walk has nothing of the kind.
    files[1] = str(run_log(tmp_path, two_a_second))
    assert cli.main([*files, "--as-recorded"]) == 1
    out, err = capsys.readouterr()
    assert err.startswith("error: the log does not have what a run said and how it") and not out


@pytest.mark.parametrize(
    ("flags", "says"),
    [
        ([], "--as-recorded: only meaningful together with --locate LOG and --gps, --tui or --at"),
        (["--locate", "--watch"], "--as-recorded: only meaningful together with --locate LOG and"),
        (["--locate", "a.jsonl"], "--as-recorded: only meaningful together with --locate LOG and"),
        (["--tui"], "--as-recorded: only meaningful together with --locate LOG and"),
        (["--assistant"], "--as-recorded: only meaningful together with --locate LOG and"),
        *(
            (["--locate", "a.jsonl", "--at", "5", *way], f"{way[0]}: not meaningful with --as-rec")
            for way in (
                ["--travel", "car"],
                ["--max-speed", "3"],
                ["--no-walking-pace"],
                ["--along", "matches"],
                ["--match", "signal"],
                ["--weigh", "alike"],
                ["--sequence", "path"],
            )
        ),
        (
            ["--locate", "a.jsonl", "--tui", "--travel", "car", "--along", "matches"],
            (
                "--travel, --along: not meaningful with --as-recorded, which goes by the options "
                "that the run had, as its log says them"
            ),
        ),
    ],
)
def test_as_recorded_is_of_a_log_and_in_the_ways_that_the_log_has(flags, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--as-recorded", *flags])
    assert stopped.value.code == 2 and says in capsys.readouterr().err


def test_the_command_takes_the_ways_a_run_takes_without_a_word_against_them(files, capsys):
    # Setting a relegated way against the default is what this is for.
    ways = (
        ["--along", "matches", "--no-walking-pace"],
        ["--weigh", "alike", "--max-speed", "5"],
        ["--sequence", "path"],
    )
    for how in ways:
        assert cli.main([*files, *how]) == 0
        out, err = capsys.readouterr()
        assert "72 (100%)" in out and not err
        assert ("The band" in out) == ("alike" not in how)


def test_the_command_reads_the_walk_it_is_told_to(files, capsys):
    log = files[1]
    with open(log, encoding="utf-8") as walk:
        first = walk.read()
    with open(log, "a", encoding="utf-8") as walk:
        walk.write(first.replace('"o1"', '"o2"').replace("T17:", "T18:"))
    assert cli.main([*files, "--outing", "o1"]) == 0
    assert "Reading o1, not o2" in (out := capsys.readouterr().out) and "17:11:50" in out
    # The last one is what it reads otherwise, an hour after the GPS was put away.
    assert cli.main(files) == 1
    assert "none of the 72 scans can be set against the GPS" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("which", "holding", "why"),
    [
        (1, None, "No such file"),
        (1, '{"event": "new", "time": "2026-09-05T17:00:00-03:00"}\n', "no timestamped scans"),
        (3, None, "No such file"),
        (3, '{"class": "SKY"}\n', "no position with a fix"),
        (5, None, "no such map"),
        (5, "", "there is nothing in the map"),
    ],
)
def test_a_file_that_is_not_there_or_holds_nothing_is_an_error(
    files, tmp_path, which, holding, why, capsys
):
    other = tmp_path / "otro.jsonl"
    if holding is not None:
        other.write_text(holding, encoding="utf-8")
    files[which] = str(other)
    assert cli.main(files) == 1
    out, err = capsys.readouterr()
    assert why in err and "Map:" not in out


def test_one_scan_is_not_a_run_to_set_against_a_gps(capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--locate", "--gps", "gps.jsonl"])
    assert stopped.value.code == 2
    assert "--gps: with --locate it takes --watch, to set the run against the GPS as it goes" in (
        capsys.readouterr().err
    )


# --- as it goes -------------------------------------------------------------------


@pytest.fixture
def beside_a_gps(monkeypatch, tmp_path):
    """`--locate --watch` down the street, a scan a second, and a GPS that goes along.

    Each scan hears what there is `hearing(second)` metres down it, and before it the log of
    the GPS is given the reports that had arrived by then, as a phone and its laptop would.
    The radio is off in the seconds that are `blocked`, and Ctrl+C is pressed at `stops`.
    """
    mapa, log = tmp_path / "mapa.jsonl", tmp_path / "corrida.jsonl"
    write_map(mapa, fingerprints())
    track = gps(tmp_path, [{"class": "VERSION", "release": "3.28"}])
    now = [0.0]

    def told(ago=0.0):
        return at(now[0] - ago).isoformat(timespec="milliseconds")

    monkeypatch.setattr(cli.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(netlog, "now_iso", told)

    def run(hearing, reports, *flags, blocked=(), stops=600):
        now[0] = 0.25
        waiting = sorted(reports, key=lambda one: one["received"])

        def scan_now(interfaces=None, planner=None, clock=None):
            now[0] += 1.0
            while waiting and waiting[0]["received"] <= told():
                also(track, waiting.pop(0))
            if now[0] >= stops:
                raise KeyboardInterrupt
            if int(now[0]) in blocked:
                raise RadioBlocked("radio soft blocked (rfkill)")
            return InView(list(map(network_from_json, in_view(hearing(now[0])))), None)

        monkeypatch.setattr(cli, "scan_now", scan_now)
        watch = ["--locate", "--watch", "--voice", "none", "--map", str(mapa), "-t", "0"]
        return cli.main([*watch, *flags])

    run.map, run.log, run.gps = str(mapa), str(log), str(track)
    return run


def state_of(page):
    """The lines of the panel that are about the GPS."""
    said = page.read_text(encoding="utf-8").partition('class="telemetry"')[2].partition("<svg")[0]
    return [one for one in re.findall(r"<div>([^<]*)</div>", said) if "GPS" in one]


def test_a_run_says_how_far_off_it_is_while_it_goes_and_reports_when_it_ends(
    beside_a_gps, tmp_path, capsys
):
    page = tmp_path / "vivo.html"
    keep = ["--log", beside_a_gps.log, "--live-map", str(page), "--gps", beside_a_gps.gps]
    # A position arrives 0.3 s after its time, so the one after a scan comes between the
    # next scan and the one after that, and the last two are left waiting for theirs.
    assert beside_a_gps(two_a_second, route(WALKED), *keep, "--cycles", "60") == 0
    out = capsys.readouterr().out
    assert f"Setting each answer against the GPS in {beside_a_gps.gps}\n" in out
    assert out.count("No position from the GPS yet") == 0
    drawn = page.read_text(encoding="utf-8")
    assert '<path class="gps"' in drawn and '<circle class="gps-error"' in drawn
    (line,) = state_of(page)
    said = re.fullmatch(
        r"The answer at 17:00:58 was (\d+) m from the GPS, the diamond, and (\d+) m on average "
        r"so far",
        line,
    )
    assert said is not None, line
    assert int(said[1]) < 10 and int(said[2]) < 10
    report = out.partition("\n\nMap: ")[2]
    assert "58 scans from 17:00:01 to 17:00:58 on 2026-09-05" in unwrapped(report)
    assert "  given a place            58 (100%)             -             -\n" in report
    # The same that is said of its log afterwards, but for the two that were left out,
    # each of them a scan and what the run said of it.
    kept = tmp_path / "corrida.jsonl"
    kept.write_text("".join(kept.read_text(encoding="utf-8").splitlines(True)[:-4]))
    where = ["--gps", beside_a_gps.gps, "--map", beside_a_gps.map]
    assert cli.main(["--locate", beside_a_gps.log, *where]) == 0
    assert capsys.readouterr().out == f"Map: {report}"


def test_a_run_says_how_you_seem_to_be_going_each_time_that_it_changes(
    beside_a_gps, tmp_path, capsys
):
    page, legs = tmp_path / "vivo.html", [(one, spot(in_and_out(one))) for one in (0, 120, 180)]
    keep = ["--log", beside_a_gps.log, "--live-map", str(page), "--gps", beside_a_gps.gps]
    ran = beside_a_gps(in_and_out, route(legs), *keep, "--travel", "auto", "--cycles", "175")
    out = capsys.readouterr().out
    assert ran == 0 and re.findall(r"^You seem to be going (.*)$", out, re.M) == [
        "by bicycle",
        "by car",
    ]
    assert re.search(r"<div>Going by car at \d+\.\d m/s</div>", page.read_text(encoding="utf-8"))
    # In its log, after each scan, is how it took you to be going at that one.
    records = read_log(beside_a_gps.log)
    assert records[0].ways["travel"] == "auto"
    went = [one.said["going"] for one in records if one.event == "answer"]
    assert len(went) == 175 and [said for said, _ in groupby(went)] == ["foot", "bicycle", "car"]
    # In the report as well, and in that of its log.
    share = r"you went on foot for \d+% of the scans, by bicycle for \d+%, by car for \d+%\."
    said = re.search(share, unwrapped(out))
    where = ["--gps", beside_a_gps.gps, "--map", beside_a_gps.map, "--travel", "auto"]
    assert cli.main(["--locate", beside_a_gps.log, *where]) == 0
    assert said is not None and said[0] in unwrapped(capsys.readouterr().out)


@pytest.mark.parametrize("off", [0.0, 300.0])
def test_nothing_the_gps_says_changes_what_the_run_answers(beside_a_gps, capsys, off):
    # One that is right, and one that has you three blocks away from where you are.
    legs = [(second, spot(2 * second + off)) for second in (-10, 730)]
    told = []
    for flags in ([], ["--gps", beside_a_gps.gps]):
        assert beside_a_gps(two_a_second, route(legs), *flags, "--cycles", "30") == 0
        told.append(re.findall(r"^\d\d:\d\d:\d\d  (.*)$", capsys.readouterr().out, re.M))
    assert len(told[0]) == 30 and told[0] == told[1]


def test_without_a_log_the_run_is_reported_all_the_same_and_ctrl_c_is_how_it_ends(
    beside_a_gps, monkeypatch, capsys
):
    told, real = [], LiveCheck.add

    def add(self, scan, shown, now):
        told.append(scan)
        real(self, scan, shown, now)

    monkeypatch.setattr(LiveCheck, "add", add)
    assert beside_a_gps(two_a_second, route(WALKED), "--gps", beside_a_gps.gps, stops=40) == 0
    out = capsys.readouterr().out
    assert "Recording scans" not in out
    # Its records are as those of a log, which say which start of the machine they count from.
    assert [one.time for one in told[:2]] == [at(1.25), at(2.25)]
    assert {one.boot_id for one in told} == {netlog.boot_id()}
    assert "38 scans from 17:00:01 to 17:00:38 on 2026-09-05" in unwrapped(
        out.partition("\nStopped.\n")[2]
    )


def test_ctrl_c_again_while_the_report_is_made_leaves_without_it(beside_a_gps, monkeypatch, capsys):
    def again(self, went):
        raise KeyboardInterrupt

    monkeypatch.setattr(LiveCheck, "report", again)
    assert beside_a_gps(two_a_second, route(WALKED), "--gps", beside_a_gps.gps, stops=9) == 0
    assert capsys.readouterr().out.endswith("\nStopped.\n\nStopped before the report was done.\n")


def test_a_run_that_ended_before_its_first_scan_has_nothing_to_report(beside_a_gps, capsys):
    assert beside_a_gps(two_a_second, route(WALKED), "--gps", beside_a_gps.gps, stops=1) == 0
    assert capsys.readouterr().out.endswith("\nStopped.\n")


def test_a_run_that_can_no_longer_draw_its_page_still_reports_and_still_fails(
    beside_a_gps, monkeypatch, tmp_path, capsys
):
    pages, real = [], cli.live_map

    def drawn(*args, **kwargs):
        pages.append(None)
        if len(pages) == 20:
            raise OSError(28, "No space left on device")
        return real(*args, **kwargs)

    monkeypatch.setattr(cli, "live_map", drawn)
    keep = ["--live-map", str(tmp_path / "vivo.html"), "--gps", beside_a_gps.gps]
    assert beside_a_gps(two_a_second, route(WALKED), *keep) == 1
    out, err = capsys.readouterr()
    assert "No space left on device" in err and "18 scans from 17:00:01" in out


def test_a_gps_with_no_position_yet_is_said_once_and_kept_on_the_page(
    beside_a_gps, tmp_path, capsys
):
    page = tmp_path / "vivo.html"
    keep = ["--live-map", str(page), "--gps", beside_a_gps.gps]
    late = route([(8, spot(16)), (730, spot(1460))])
    assert beside_a_gps(two_a_second, late, *keep, "--cycles", "5") == 0
    out = capsys.readouterr().out
    assert out.count(f"No position from the GPS yet: is it writing to {beside_a_gps.gps}?") == 1
    assert state_of(page) == ["No position from the GPS yet"]
    # The first scan is the first there is, after however many cycles without one.
    assert beside_a_gps(two_a_second, [], *keep, blocked=(1, 2)) == 0
    assert capsys.readouterr().out.count("No position from the GPS yet: is it writing to") == 1
    assert '<path class="gps"' not in page.read_text(encoding="utf-8")
    # And at the end there is nothing to have set the run against, which is said as it is.
    assert out.endswith(
        "\n\nNone of the 5 scans can be set against the GPS: 5, the GPS had no position then.\n"
    )


def test_a_gps_that_goes_quiet_is_taken_off_the_page_until_it_is_back(
    beside_a_gps, tmp_path, monkeypatch, capsys
):
    # Nothing between second 9 and second 20, with the radio off for some of it.
    page, seen, real = tmp_path / "vivo.html", {}, cli.live_map

    def drawn(*args, **kwargs):
        seen[int(cli.time.monotonic())] = (kwargs["gps"] is not None, kwargs["notes"])
        return real(*args, **kwargs)

    monkeypatch.setattr(cli, "live_map", drawn)
    keep = ["--live-map", str(page), "--gps", beside_a_gps.gps, "--cycles", "26"]
    away = route(WALKED, skip=range(10, 20))
    assert beside_a_gps(two_a_second, away, *keep, blocked=range(17, 20)) == 0
    assert [second for second, (there, _) in seen.items() if not there] == list(range(16, 21))
    assert seen[15][1][-1].startswith("The answer at 17:00:08 was")
    assert seen[16][1][-1] == "No position from the GPS for 6 s"
    since, grey, quiet = seen[18][1]
    assert since.startswith("Radio blocked since") and quiet == "No position from the GPS for 8 s"
    assert grey == "The grey dot is the last place known, 2 s ago"
    # Back, and what it was silent through is said to have been so, until the first scan after.
    silent = "is not set against the GPS: the GPS had no position then"
    assert seen[21][1][-1] == f"The scan of 17:00:16 {silent}"
    assert seen[22][1][-1].startswith("The answer at 17:00:20 was")
    out = unwrapped(capsys.readouterr().out)
    assert "8 scans not in the table, with no saying where the GPS was: 8: the GPS had no" in out


def test_off_the_map_it_says_how_far_the_map_is(beside_a_gps, tmp_path):
    # Eighty metres off the street and hearing nothing of it, and then the same with the
    # networks of the street, as when one carries: a place is named, and none was right.
    page = tmp_path / "vivo.html"
    keep = ["--live-map", str(page), "--gps", beside_a_gps.gps, "--cycles", "20"]
    aside = route([(second, spot(2 * second, south=80)) for second in (-10, 730)])
    assert beside_a_gps(lambda second: 9999.0, aside, *keep) == 0
    assert state_of(page) == ["The GPS had you 80 m from the nearest block of the map"]
    assert beside_a_gps(two_a_second, aside, *keep) == 0
    first, second = state_of(page)
    assert re.fullmatch(r"The answer at 17:00:18 was 8\d m from the GPS, the diamond", first)
    assert second == "The GPS had you 80 m from the nearest block of the map"


@pytest.mark.parametrize(
    ("which", "holding", "why"),
    [
        ("gps", None, "No such file"),
        ("gps", '{"event": "scan"}\n', "not the log of a GPS"),
        ("map", "", "there is nothing in the map"),
        ("map", "bare", "the map has no coordinates to set against a GPS"),
    ],
)
def test_what_a_run_cannot_be_set_against_is_said_before_the_radio_is_asked(
    beside_a_gps, tmp_path, which, holding, why, capsys
):
    path = tmp_path / {"gps": "gps.jsonl", "map": "mapa.jsonl"}[which]
    if holding is None:
        path.unlink()
    elif holding == "bare":
        path.unlink()  # or they would be added to the ones there
        write_map(path, fingerprints(bare=range(15)))
    else:
        path.write_text(holding, encoding="utf-8")
    flags = ["--gps", beside_a_gps.gps, "--log", beside_a_gps.log]
    assert beside_a_gps(two_a_second, [], *flags) == 1
    assert why in capsys.readouterr().err
    assert not (tmp_path / "corrida.jsonl").exists()


def scan_at(second, metres):
    """A scan of a run, by the clock of the time of day alone."""
    networks = list(map(network_from_json, in_view(metres)))
    return LogRecord(event="scan", time=at(second), networks=networks)


def had_by(notebook, north, *fractions):
    """What a notebook has on a block of a hundred metres, so many north of the street."""
    ends = "Real y 00", "Real y 01"
    places = [Place(*ends, one, *spot(100 * one, north), 100.0) for one in fractions]
    return [Fingerprint(one, (), source=notebook) for one in places]


TENTHS = [nth / 10 + 0.05 for nth in range(10)]  # the middle of each


@pytest.mark.parametrize("slow", [20, 5])
def test_a_street_is_drawn_where_its_answers_are_put(slow):
    # Two notebooks have it ten metres from one another, and the card of one of them made five scans
    # or more for each one of the other. Drawn by all of the scans it was three metres or more from
    # the line that the answers are put on, which is in the middle of the two. And by each in the
    # tenths where it has one, with the slower card it was five metres from it in every other tenth.
    fast = had_by("una", 0, *((nth + 0.5) / 100 for nth in range(100)))
    known = [*fast, *had_by("otra", 10, *((nth + 0.5) / slow for nth in range(slow)))]
    ((drawn, _),), (line,) = Blocks(known).lines.values(), stretch_lines(known).values()
    for tenths in range(2, 10):
        answer = tuple(a + b * tenths / 10 for a, b in (line[:2], line[2:]))
        assert nearest_point(drawn, answer)[2] == pytest.approx(0, abs=0.1)
        assert distance_metres(*answer, *spot(10 * tenths, 5)) == pytest.approx(0, abs=0.1)


def test_a_notebook_has_a_street_from_its_first_scan_to_its_last():
    # One that was down a third of it, and has it farther and farther to the north, says nothing of
    # the rest, which is drawn as the other has it.
    other = had_by("otra", 4, TENTHS[0]) + had_by("otra", 10, TENTHS[3])
    (((_, *middles, end), _),) = Blocks([*had_by("una", 0, *TENTHS), *other]).lines.values()
    assert end == spot(95, 0)
    for nth, middle in enumerate(middles):
        assert middle == pytest.approx(spot(10 * nth + 5, 2 + nth if nth <= 3 else 0), abs=1e-7)


def test_a_street_is_drawn_as_those_who_say_where_it_goes_have_it():
    # And not by a notebook with no coordinates, which has it straight from corner to corner. The
    # tenths are those of whoever it is drawn by, since a plan goes by the two of them at once.
    said = had_by("una", 0, *TENTHS[::4])
    straight = [
        replace(one, written=replace(one, place=replace(one.place, lat=None, lon=None)))
        for one in had_by("otra", 10, *TENTHS)
    ]
    both, alone = Blocks([*said, *straight]), Blocks(said)
    assert (both.lines, both.tenths) == (alone.lines, alone.tenths)
    assert both.unplaced == 0 and [*both.tenths.values()] == [[0, 4, 8]]
    # Where there is nobody else it is drawn by that one.
    blocks = Blocks(straight)
    (((first, *middles, last), _),) = blocks.lines.values()
    assert [*blocks.tenths.values()] == [[*range(10)]] and len(middles) == 10
    assert (first, last) == (spot(5, 10), spot(95, 10))


def test_an_answer_is_set_against_where_the_gps_was_and_not_where_it_was_last(tmp_path):
    # At 10 m/s the last position there is when the scan is made is five metres back, and
    # the run was right to the metre.
    track = gps(tmp_path, [])
    known = fingerprints()
    live = LiveCheck(Blocks(known), LiveGps(track), now=0.0)
    reports = route([(0, spot(0)), (60, spot(600))])
    (answer,) = replay(LiveRun(known, None), [scan_at(10.5, 105)])
    also(track, *reports[:11])
    live.add(*answer, now=10.5)
    assert live.last is None and live.off_m == [] and live.here is not None
    assert (live.here.lat, live.here.lon) == pytest.approx(spot(100), abs=1e-9)
    live.look(now=11.0)
    assert live.last is None
    also(track, reports[11])
    live.look(now=11.5)
    scan, one = live.last
    assert scan.time == at(10.5) and scan.networks == []
    assert isinstance(one, Compared) and live.off_m == [one.off_m]
    assert one.off_m == pytest.approx(
        distance_metres(*spot(105), *answer[1].place.coordinates), abs=0.1
    )


def test_a_cycle_without_a_scan_is_only_told_where_the_gps_was(tmp_path):
    track = gps(tmp_path, [])
    known = fingerprints()
    live = LiveCheck(Blocks(known), LiveGps(track), now=0.0)
    (first,) = replay(LiveRun(known, None), [scan_at(1.0, 2)])
    live.add(*first, now=1.0)
    blocked = LogRecord(event="scan_failed", time=at(2.0), reason="radio soft blocked (rfkill)")
    live.add(blocked, None, now=2.0)
    assert (len(live.said), live.scans, live.compared) == (2, 1, [])
    also(track, *route([(0, spot(0)), (5, spot(10))]))
    live.look(now=5.0)
    # One for each cycle, in their order, and what is said of the run is of the last scan.
    answer, none = live.compared
    assert live.last == (live.said[0][0], answer) and live.off_m == [answer.off_m]
    assert none.where == pytest.approx(spot(4), abs=2e-5) and none.shown is None
    assert "1 scan from 17:00:01 to 17:00:01" in unwrapped(live.report())


def test_the_time_of_day_set_while_it_goes_moves_no_scan(tmp_path):
    # Ten minutes back at second 20, as NTP sets a clock that was ahead once there is a
    # network. By the time of day, each scan after it is where the GPS was ten minutes before.
    def moved(second):
        return -600.0 if second >= 20 else 0.0

    track = gps(tmp_path, [])
    known = fingerprints()
    live = LiveCheck(Blocks(known), LiveGps(track), now=0.0)
    reports = arriving(route([(0, spot(0)), (60, spot(120))]), moved=moved)
    for second in range(60):
        seen = scan_at(second + 0.5 + moved(second + 0.5), 2 * second + 1)
        seen = replace(seen, boottime=UP + second + 0.5, boot_id="b1")
        ((_, shown),) = replay(LiveRun(known, None), [seen])
        also(track, reports[second])  # the next is what the scan waits for
        live.add(seen, shown, now=float(second))
    assert len(live.off_m) == 59 and max(live.off_m) < 8
    report = unwrapped(live.report())
    assert "given a place 59 (100%)" in report and "not in the table" not in report
    assert "Timed by the clock the two logs share, good to 0.0 s." in report


def test_a_position_that_cannot_place_a_scan_says_why_on_the_page(tmp_path):
    track = gps(tmp_path, [])
    live = LiveCheck(Blocks(fingerprints()), LiveGps(track), now=0.0)
    assert cli.gps_state(live) == ["No position from the GPS yet"]
    also(track, *route([(0, spot(0)), (3, spot(6))], eph=40.0))
    live.look(now=3.0)
    assert cli.gps_state(live) == []  # it is there, and nothing has been set against it
    live.add(scan_at(2.0, 4), None, now=3.0)
    said = "The scan of 17:00:02 is not set against the GPS: the GPS put its own error over 25 m"
    assert cli.gps_state(live) == [said]


def test_a_clock_in_doubt_places_no_scan_unless_it_is_to_be_trusted(tmp_path):
    # Every report ten minutes after its own time: which of the two clocks is wrong?
    for trusted in (False, True):
        track = gps(tmp_path, [])
        live = LiveCheck(Blocks(fingerprints()), LiveGps(track), now=0.0, trust_clock=trusted)
        also(track, *route([(0, spot(0)), (9, spot(18))], arrived=600.0))
        live.add(scan_at(4.0, 8), None, now=9.0)
        doubtful = (
            "The scan of 17:00:04 is not set against the GPS: the clocks leave the moment in doubt"
        )
        near = "The GPS had you 0 m from the nearest block of the map"
        assert cli.gps_state(live) == [near if trusted else doubtful]
