"""Tests for the fingerprint map: building it, looking yourself up in it, measuring it."""

import hashlib
import itertools
import json
import os
import random
import re
import stat
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from math import cos, exp, log, nextafter, radians
from statistics import mean

import ifpeek
import pytest
from ifpeek import AccessPoint, WifiScan

from enodia import fingerprint, netlog
from enodia.channels import ChannelPlanner
from enodia.fingerprint import (
    LOOK_BACK,
    Candidate,
    Fingerprint,
    HeldOutScan,
    InView,
    Lookups,
    MapSummary,
    Place,
    RadioBlocked,
    _shares,
    _tied,
    add_to_map,
    canonical,
    check_map,
    doubled_walks,
    fingerprints_from,
    folded,
    follow,
    format_location,
    format_map_check,
    how_sure,
    key_weights,
    listened,
    locate_scan,
    locate_sequence,
    map_as_read,
    map_summary,
    otherwise,
    outing_name,
    outing_token,
    read_map,
    scan_now,
    scans_from_log,
    similarity,
    told_apart,
    write_map,
)
from enodia.netlog import LogRecord, NetworkLog, SeenNetwork
from enodia.reconcile import (
    NotebookError,
    PlacedScan,
    Position,
    Reconciliation,
    Waypoint,
    reconcile,
)
from enodia.same import as_one
from enodia.streets import EARTH_RADIUS_M, distance_metres

TZ = timezone(timedelta(hours=-3))


def net(name, dbm=-60, bssid=None):
    return SeenNetwork(name, bssid or f"aa:bb:cc:dd:ee:{ord(name[0]):02x}", "wpa2", 2412, dbm, None)


def ap(ssid, bssid="aa:bb:cc:dd:ee:01", dbm=-60):
    return AccessPoint(
        ssid=ssid,
        bssid=bssid,
        frequency=2412,
        signal_dbm=dbm,
        signal_percent=70,
        security="psk",
        connected=False,
    )


_marked = itertools.count()


def mark(fraction, *networks, walk=None, street=("Alfa", "Bravo"), when=None, length=100.0):
    """A fingerprint at a fraction of one stretch, built without a reconciliation.

    Each one is its own walk unless told otherwise, and so its own look: a
    walk speaks once, with its best look, so two marks on one walk with no
    time between them would be one witness and the poorer one would vanish.
    """
    if walk is None:
        walk = f"one#{next(_marked)}"
    return Fingerprint(
        Place(street[0], street[1], fraction, None, None, length),
        tuple(networks),
        walk.split("#")[0],
        walk,
        when,
    )


def walk_log(tmp_path, monkeypatch, scans, notebook, outing=""):
    """A log of timed scans and the notebook that places them."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    stamps = iter(stamp for stamp, _ in scans)
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    log = NetworkLog(tmp_path / "paseo.jsonl")
    log.outing = outing
    for _, networks in scans:
        log.record_scan(networks, "wlan0")
    nb = tmp_path / "libreta.txt"
    nb.write_text(notebook)
    return log.path, nb


# --- the canonical frame ------------------------------------------------------


def test_a_place_is_stored_in_one_frame_whichever_way_it_was_walked():
    assert canonical("Alfa", "Bravo", 0.25) == ("Alfa", "Bravo", 0.25)
    assert canonical("Bravo", "Alfa", 0.25) == ("Alfa", "Bravo", 0.75)
    # A degenerate stretch (the same crossing noted twice) is left as it is.
    assert canonical("Alfa", "Alfa", 0.4) == ("Alfa", "Alfa", 0.4)


def test_the_return_pass_lands_on_top_of_the_outbound_one(tmp_path, monkeypatch):
    # Walked Bravo to Alfa and straight back. The two scans below were taken at
    # the same spot on the street, a quarter of the way from Bravo, one on each
    # pass. Stored as the reconciliation phrased them they would be 0.25 and
    # 0.75 of two different-looking stretches. Canonically they are one place.
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [
            ("2026-09-05T17:00:30-03:00", [ap("Casa")]),
            ("2026-09-05T17:03:30-03:00", [ap("Casa")]),
        ],
        "17:00 Bravo\n17:02 Alfa\n17:04 Bravo\n",
    )
    there, back = fingerprints_from(reconcile(log, nb, by_movement=False), "paseo")
    assert there.place.stretch == back.place.stretch == ("Alfa", "Bravo")
    assert there.place.fraction == pytest.approx(0.75)
    assert back.place.fraction == pytest.approx(0.75)
    assert (there.walk, back.walk) == ("paseo#0", "paseo#1")


def test_two_interfaces_scanning_at_once_make_one_fingerprint_not_two(tmp_path, monkeypatch):
    # Watching two interfaces writes a record each at the same instant, from one
    # place. Counted twice it would weigh double among the neighbours.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T17:05:00-03:00")
    log = NetworkLog(tmp_path / "paseo.jsonl")
    log.record_scan([ap("Casa", bssid="aa:bb:cc:dd:ee:01")], "wlan0")
    log.record_scan([ap("Bar", bssid="aa:bb:cc:dd:ee:02")], "wlan1")
    nb = tmp_path / "libreta.txt"
    nb.write_text("17:00 Alfa\n17:10 Bravo\n")
    (only,) = fingerprints_from(reconcile(log.path, nb, by_movement=False), "paseo")
    assert only.keys == {"aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"}


def test_a_walk_that_swept_some_channels_a_cycle_still_maps_all_that_was_in_view(
    tmp_path, monkeypatch
):
    # `--sweep busy`: every channel on the first cycle, before the first
    # crossing, and some on each after it. Each fingerprint is still all that
    # was in view there, the channels its cycle left out filled in from the
    # cycles before it, the one before the crossing included.
    stamps = iter(
        ["2026-09-05T17:00:58-03:00", "2026-09-05T17:01:02-03:00", "2026-09-05T17:01:04-03:00"]
    )
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    log = NetworkLog(tmp_path / "paseo.jsonl")
    casa = ap("Casa", bssid="aa:bb:cc:dd:ee:01")
    bar = ap("Bar", bssid="aa:bb:cc:dd:ee:02")._replace(frequency=5180)
    log.record_scan([casa, bar], "wlan0", 1, frozenset({2412, 5180}))
    log.record_scan([casa], "wlan0", 2, frozenset({2412}))
    log.record_scan([bar], "wlan0", 3, frozenset({5180}))
    nb = tmp_path / "libreta.txt"
    nb.write_text("17:01 Alfa\n17:02 Bravo\n")
    prints = fingerprints_from(reconcile(log.path, nb, by_movement=False), "paseo")
    assert [one.keys for one in prints] == [{"aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"}] * 2
    # And a scan located from the log is set against them the same way.
    assert [n.ssid for n in scans_from_log(log.path)[-1]] == ["Bar", "Casa"]


def test_every_scan_of_a_stop_is_at_its_corner_in_the_map(tmp_path, monkeypatch):
    # Kept as it was reconciled, how much of the wait had gone by read as a share of a
    # block: two outings that waited at one corner were most of a stretch apart there.
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [(f"2026-09-05T17:0{minute}:00-03:00", [ap("Casa")]) for minute in (1, 3, 5, 7)],
        "17:00 Alfa @ -34.9, -56.190\n17:02 Bravo @ -34.9, -56.189\n"
        "17:06 Bravo @ -34.9, -56.189\n17:08 Charlie @ -34.9, -56.188\n",
    )
    before, *waiting, after = fingerprints_from(reconcile(log, nb), "paseo")
    assert before.place.fraction == after.place.fraction == pytest.approx(0.5)
    for one in waiting:
        assert one.place.stretch == ("Bravo", "Bravo") and one.place.fraction == 0.0
        assert one.place.coordinates == (-34.9, -56.189) and one.place.length_m == 0.0


# --- the file -----------------------------------------------------------------


def test_a_map_survives_a_round_trip_through_the_file(tmp_path):
    path = tmp_path / "mapa.jsonl"
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)
    original = Fingerprint(
        Place("Alfa", "Bravo", 0.25, -34.9, -56.19, 118.4),
        (net("Casa", -55), SeenNetwork("Hidden", "aa:bb:cc:dd:ee:09", None, None, None, 40)),
        "paseo",
        "paseo#0",
        when,
    )
    assert write_map(path, [original]) == 1
    (back,) = read_map(path)
    assert (back.place, back.outing, back.walk, back.time) == (
        original.place,
        "paseo",
        "paseo#0",
        when,
    )
    assert back.keys == original.keys
    assert [n.strength for n in back.networks] == [n.strength for n in original.networks]
    # The map keeps what matching uses and where each network is listened for.
    # Security says nothing of either, so it is not written, and a network
    # heard with no frequency is written without one.
    assert back.networks[0].security is None and back.networks[0].frequency == 2412
    assert back.networks[1].frequency is None
    written = json.loads(path.read_text())
    assert written["from"] == "Alfa" and written["to"] == "Bravo"
    assert written["fraction"] == 0.25 and written["length_m"] == 118.4
    assert written["networks"][0] == {
        "ssid": "Casa",
        "bssid": "aa:bb:cc:dd:ee:43",
        "frequency": 2412,
        "signal_dbm": -55,
    }
    assert "frequency" not in written["networks"][1]
    assert written["networks"][1]["signal_percent"] == 40  # one with no dBm keeps its strength


def test_a_network_named_with_the_end_of_a_line_costs_the_map_no_fingerprint(tmp_path):
    # The map keeps the name of each network, as it was heard. One with a character in
    # it that ends a line to `str.splitlines`, and is no newline, made two lines of every
    # fingerprint that heard it, and none of those came back out of the map.
    path = tmp_path / "mapa.jsonl"
    nasty = "Casa\x85Ñandú\u2028東京\u2029"
    heard = Fingerprint(
        Place("Alfa", "Bravo", 0.25),
        (SeenNetwork(nasty, "aa:bb:cc:dd:ee:01", None, 2412, -55, None), net("Bar", -70)),
        "paseo",
        "paseo#0",
    )
    beside = Fingerprint(Place("Alfa", "Bravo", 0.75), (net("Bar", -60),), "paseo", "paseo#0")
    assert write_map(path, [heard, beside]) == 2
    back = read_map(path)
    assert [one.place.fraction for one in back] == [0.25, 0.75]
    assert [n.ssid for n in back[0].networks] == [nasty, "Bar"]
    # A line to each fingerprint, with the rest of the name as it is.
    written = path.read_text(encoding="utf-8")
    assert len(written.splitlines()) == 2 and "Ñandú" in written and "東京" in written
    # A map made before has the name as it was heard. Its fingerprints are read too,
    # and stay when it is added to.
    old = tmp_path / "viejo.jsonl"
    as_heard = written
    for end in "\x85\u2028\u2029":
        as_heard = as_heard.replace(f"\\u{ord(end):04x}", end)
    old.write_text(as_heard, encoding="utf-8")
    assert len(as_heard.splitlines()) == 5 and read_map(old) == back
    further = Fingerprint(Place("Bravo", "Charlie", 0.5), (net("Bar", -65),), "otro", "otro#0")
    assert write_map(old, [further]) == 1
    assert read_map(old) == [*back, *read_map(old)[2:]] and len(read_map(old)) == 3


def test_a_place_spelled_with_half_of_a_pair_is_read_with_the_mark_of_it(tmp_path):
    # No map written here holds half of a pair, which is written as the mark of a
    # character that could not be read. One made by another program may spell it out,
    # and it was read as it stood: a place that no file takes, and no pipe. The run on
    # that map ended where it first drew the place on its page, and the thread that
    # speaks where it first said it.
    path = tmp_path / "mapa.jsonl"
    here = Fingerprint(Place("Alfa", "Bravo", 0.25), (net("Bar", -70),), "paseo", "paseo#0")
    there = Fingerprint(Place("Bravo", "Charlie", 0.5), (net("Bar", -60),), "paseo", "paseo#0")
    assert write_map(path, [here, there]) == 2
    spelled = path.read_text(encoding="utf-8").replace('"Alfa"', '"Al\\ud83dfa"')
    spelled = spelled.replace('"paseo"', '"pa\\udcf1seo"')
    path.write_text(spelled, encoding="utf-8")
    back = read_map(path)
    assert [one.place.name_from for one in back] == ["Al\ufffdfa", "Bravo"]
    assert {one.outing for one in back} == {"pa\ufffdseo"}
    for one in back:  # each is text a file takes, and a pipe
        f"{one.place.name_from} {one.place.name_to} {one.outing} {one.walk}".encode()
    # Which map it was is said of the file as it is, not of what was read out of it.
    assert map_as_read(path) == (back, hashlib.sha256(path.read_bytes()).hexdigest())
    # And the name of a place is still set against the same name: an outing that is in
    # the map with it is in the map, however the file spelled it.
    assert write_map(path, back[:1]) == 1
    assert [one.place.name_from for one in read_map(path)] == ["Al\ufffdfa", "Bravo", "Al\ufffdfa"]


@pytest.mark.parametrize("ends", [b"\r\n", b"\r"])
def test_a_map_that_went_through_another_system_reads_the_same(tmp_path, ends):
    # A map is read as the bytes it is, for saying which map it was, so nothing has made
    # newlines of the line ends of another system by the time it is cut into its lines.
    path = tmp_path / "mapa.jsonl"
    nasty = SeenNetwork("Casa\u2028Ñandú", "aa:bb:cc:dd:ee:01", None, 2412, -55, None)
    prints = [
        Fingerprint(Place("Alfa", "Bravo", n / 4), (nasty, net("Bar", -60 - n)), "paseo", "p#0")
        for n in range(3)
    ]
    assert write_map(path, prints) == 3
    ours = path.read_bytes()
    assert ours.count(b"\n") == 3 and b"\r" not in ours
    path.write_bytes(ours.replace(b"\n", ends))
    back = read_map(path)
    assert [one.place.fraction for one in back] == [0.0, 0.25, 0.5]
    assert all(one.networks[0].ssid == nasty.ssid for one in back)


def test_a_fingerprint_with_nothing_but_a_place_round_trips_too(tmp_path):
    path = tmp_path / "mapa.jsonl"
    write_map(path, [Fingerprint(Place("Alfa", "Bravo", 0.5), ())])
    (back,) = read_map(path)
    assert back.place.coordinates is None and back.place.length_m is None
    assert back.time is None and back.networks == ()
    assert "lat" not in json.loads(path.read_text())


def test_a_missing_map_file_reads_as_an_empty_map(tmp_path):
    assert read_map(tmp_path / "todavia-no.jsonl") == []


def test_a_map_is_read_with_which_map_it_was(tmp_path):
    # By the bytes the fingerprints were read out of, as sha256sum says them, so that a
    # run can say which map it had: the same name is another map once it is added to.
    path = tmp_path / "mapa.jsonl"
    row = '{"from": "Alfa", "to": "Bravo", "fraction": 0.5, "networks": []}'
    # As it stands in the file, with what is not a fingerprint and what is no UTF-8 at all.
    raw = f"{row}\r\nno es json\n".encode() + b"\xf1\n" + f"{row}\n".encode()
    path.write_bytes(raw)
    known, sealed = map_as_read(path)
    assert known == read_map(path) and len(known) == 2
    assert sealed == hashlib.sha256(raw).hexdigest()
    path.write_bytes(raw + f"{row}\n".encode())
    grown, other = map_as_read(path)
    assert len(grown) == 3 and other != sealed
    # A map nobody has made yet is empty and is no map to name, and one that cannot be
    # read is still not an empty map.
    assert map_as_read(tmp_path / "todavia-no.jsonl") == ([], None)
    with pytest.raises(OSError):
        map_as_read(tmp_path)


def test_a_map_line_that_is_not_a_fingerprint_is_skipped(tmp_path):
    path = tmp_path / "mapa.jsonl"
    path.write_text(
        "\n"
        "no es json\n"
        "[1, 2]\n"
        '{"from": "Alfa", "to": 7, "fraction": 0.5}\n'
        '{"from": "Alfa", "to": "Bravo"}\n'
        '{"from": "Alfa", "to": "Bravo", "fraction": 0.5, "networks": "no es una lista"}\n'
    )
    (only,) = read_map(path)
    assert only.place.fraction == 0.5 and only.networks == ()
    # Nor is one of brackets deeper than is read, which used to end the reading of the
    # map, and with it every command that looks a place up in one.
    deep = "[" * 200_000 + "]" * 200_000
    with path.open("a") as more:
        more.write(f'{{"from": "Alfa", "to": "Bravo", "fraction": 0.7, "networks": {deep}}}\n')
        more.write('{"from": "Alfa", "to": "Bravo", "fraction": 0.9, "networks": []}\n')
    assert [one.place.fraction for one in read_map(path)] == [0.5, 0.9]


def test_adding_an_outing_writes_fingerprints_and_a_second_one_appends(tmp_path, monkeypatch):
    path = tmp_path / "mapa.jsonl"
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [("2026-09-05T17:05:00-03:00", [ap("Casa")])],
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert add_to_map(path, log, nb) == (1, "2026-09-05T17:05:00-03:00")
    # The same log under another name is the same outing and is refused, which
    # is the point of naming an outing by when it happened.
    same = tmp_path / "copia.jsonl"
    same.write_text(log.read_text())
    assert add_to_map(path, same, nb) == (0, "2026-09-05T17:05:00-03:00")
    other, nb2 = walk_log(
        tmp_path / "otro",
        monkeypatch,
        [("2026-09-12T17:05:00-03:00", [ap("Casa")])],
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert add_to_map(path, other, nb2) == (1, "2026-09-12T17:05:00-03:00")
    assert len({one.outing for one in read_map(path)}) == 2


def test_adding_the_same_outing_twice_is_refused_instead_of_doubling_it(tmp_path, monkeypatch):
    path = tmp_path / "mapa.jsonl"
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [("2026-09-05T17:05:00-03:00", [ap("Casa")])],
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert add_to_map(path, log, nb)[0] == 1
    assert add_to_map(path, log, nb)[0] == 0
    assert len(read_map(path)) == 1


# --- similarity ---------------------------------------------------------------


def test_similarity_is_how_much_of_what_is_in_view_the_two_share():
    here = mark(0.5, net("A"), net("B"))
    assert similarity({"aa:bb:cc:dd:ee:41": -60.0, "aa:bb:cc:dd:ee:42": -60.0}, here) == 1.0
    assert similarity({"aa:bb:cc:dd:ee:41": -60.0}, here) == pytest.approx(0.5)
    assert similarity({"aa:bb:cc:dd:ee:5a": -60.0}, here) == 0.0


def test_the_signal_term_separates_two_places_that_see_the_same_networks():
    # Same access points in view from both, so on the networks alone the two are
    # indistinguishable. What tells them apart is how loud each one came in.
    near = mark(0.2, net("A", -40), net("B", -80))
    far = mark(0.8, net("A", -80), net("B", -40))
    query = {"aa:bb:cc:dd:ee:41": -42.0, "aa:bb:cc:dd:ee:42": -78.0}
    assert similarity(query, near) == similarity(query, far) == 1.0
    assert similarity(query, near, by_signal=True) > similarity(query, far, by_signal=True)


def test_a_fingerprint_with_no_levels_ranks_below_one_whose_levels_match():
    # Nothing to compare is not a perfect match. Scored as one, every fingerprint
    # that kept no levels would outrank every fingerprint that actually agreed.
    silent = mark(0.5, SeenNetwork("A", "aa:bb:cc:dd:ee:41", None, None, None, None))
    measured = mark(0.5, net("A", -50))
    query = {"aa:bb:cc:dd:ee:41": -50.0}
    assert similarity(query, silent, by_signal=True) == pytest.approx(0.75)
    assert similarity(query, measured, by_signal=True) == pytest.approx(1.0)
    assert similarity(query, silent) == 1.0  # without the signal term they are the same


# --- what a scan listened on -------------------------------------------------

TWO_FOUR = frozenset({2412, 2437, 2462})


def tuned(name, frequency, dbm=-60):
    """A network heard on `frequency`."""
    return replace(net(name, dbm), frequency=frequency)


def test_a_network_on_a_channel_the_scan_did_not_sweep_is_not_counted_gone():
    # A card of one band set against a place the map heard in two: the other
    # band's networks were never listened for, and counted they halved the match.
    here = mark(0.5, tuned("A", 2412), tuned("B", 2437), tuned("C", 5180), tuned("D", 5200))
    query = {n.key: n.strength for n in here.networks[:2]}
    assert similarity(query, here) == pytest.approx(0.5)
    assert similarity(query, here, heard_on=TWO_FOUR) == 1.0
    # A network on a channel the scan did listen on, and did not hear, is still gone.
    assert similarity(query, here, heard_on=TWO_FOUR | {5180}) == pytest.approx(2 / 3)


def test_a_network_the_map_kept_no_frequency_for_is_always_compared():
    # A map written before the map kept frequencies says nothing of where to
    # listen, and its networks are compared as they always were.
    old = mark(0.5, tuned("A", 2412), replace(net("B"), frequency=None))
    assert similarity({old.networks[0].key: -60.0}, old, heard_on=TWO_FOUR) == pytest.approx(0.5)


def test_a_scan_listened_on_what_it_swept_and_wherever_it_heard_something():
    heard = [tuned("A", 2412), tuned("B", 5180), replace(net("C"), frequency=None)]
    assert listened(heard) is None  # networks alone do not say
    assert listened(InView(heard)) is None  # nor does a scan that cannot say what it swept
    # The list of what was swept can be short, never long: 5180 was heard, so listened on.
    assert listened(InView(heard, frozenset({2412, 2437}))) == {2412, 2437, 5180}


def one_band_street():
    """A place the map heard on 2.4 GHz once and on 5 GHz six times, and another street."""
    here = mark(
        0.5,
        tuned("A", 2412),
        *(tuned(name, 5180 + 20 * k) for k, name in enumerate("BCDEFG")),
    )
    return here, [here, mark(0.5, tuned("Z", 2462), street=("Charlie", "Delta"))]


def test_a_card_of_one_band_finds_a_place_the_map_heard_in_two():
    # On 2.4 GHz alone the place matches one network in seven, under the floor,
    # and the map said it did not know a street it knew.
    here, known = one_band_street()
    scan = [tuned("A", 2412)]
    assert locate_scan(known, scan) is None
    found = locate_scan(known, InView(scan, TWO_FOUR))
    assert found is not None and found.place.key == here.place.key
    assert found.score == pytest.approx(1.0)


def test_a_live_run_and_its_calibration_keep_what_each_scan_swept():
    _, known = one_band_street()
    look = InView([tuned("A", 2412)], TWO_FOUR)
    assert None not in list(follow(known, [look, look]))
    assert list(follow(known, [look.networks, look.networks])) == [None, None]
    calibration = fingerprint.Calibration()
    assert calibration.correct(look) == look
    calibration.pairs.extend([3.0] * fingerprint.CALIBRATION_PAIRS)
    corrected = calibration.correct(look)
    assert isinstance(corrected, InView) and corrected.swept == TWO_FOUR
    assert [n.signal_dbm for n in corrected] == [-63]
    calibration.learn(known, look)  # sure of the place, and set against it with what it swept
    assert len(calibration.pairs) == fingerprint.CALIBRATION_PAIRS + 1
    # And with the fingerprint there that is the most like what it could have heard. By all that
    # each had, it was set against one that had heard less, and further from the router.
    strong = [tuned("A", 2412, -50), tuned("B", 2437, -50)]
    near = mark(0.5, *strong, *(tuned(name, 5180, -50) for name in "CDEFG"))
    far = mark(0.52, tuned("A", 2412, -64))
    calibration = fingerprint.Calibration()
    calibration.learn([far, near], InView(fingerprint.shifted(strong, -6), TWO_FOUR))
    assert list(calibration.pairs) == [-6, -6]


def test_a_map_held_out_answers_each_sweep_for_itself():
    # `check_map` keeps the answers it has given; the same networks, swept
    # differently, are another question.
    _, known = one_band_street()
    rest = fingerprint.Rest(known)
    scan = [tuned("A", 2412)]
    assert fingerprint._candidates(rest, scan, by_rarity=rest.weights) == []
    assert fingerprint._candidates(rest, InView(scan, TWO_FOUR), by_rarity=rest.weights) != []
    # And so are the same ones on other channels, for a map that says where it listened.
    rest = fingerprint.Rest([swept(mark(0.5, net), TWO_FOUR) for net in (*scan, tuned("Z", 2462))])
    loud = [*scan, *(tuned(name, 5180) for name in "PQRSTU")]
    low = [replace(one, frequency=2437) for one in loud]
    for heard, found in ((low, False), (loud, True)):
        scan = InView(heard, TWO_FOUR | {5180})
        assert bool(fingerprint._candidates(rest, scan, by_rarity=rest.weights)) == found
    assert len(rest.answers) == 2


def swept(one, on):
    """The same fingerprint, saying that its scan swept `on`."""
    return replace(one, swept=frozenset(on))


def test_a_network_the_fingerprint_never_listened_for_is_not_counted_new():
    # The other way round: a scan of two bands at a place mapped with a card of one. What it
    # hears on the other band may have been there all along, and counted it halved the match.
    both = [tuned("A", 2412), tuned("B", 2437), tuned("C", 5180), tuned("D", 5200)]
    scan = fingerprint.Asked(InView(both, TWO_FOUR | {5180, 5200}))
    here = mark(0.5, *both[:2])
    assert similarity(scan, swept(here, TWO_FOUR), heard_on=scan.listened) == 1.0
    # A network on a channel that the map did listen on, and did not hear, is still new.
    assert similarity(scan, swept(here, TWO_FOUR | {5180})) == pytest.approx(2 / 3)
    # A fingerprint that does not say what it listened on is set against all of the scan, and
    # so is one by a scan that does not say what its networks were on.
    assert similarity(scan, here) == pytest.approx(0.5)
    assert similarity(dict(scan), swept(here, TWO_FOUR)) == pytest.approx(0.5)
    # And so is a network that the scan heard and nobody knows the frequency of.
    unknown = fingerprint.Asked([*both[:2], replace(both[2], frequency=None), both[3]])
    assert similarity(unknown, swept(here, TWO_FOUR)) == pytest.approx(2 / 3)


@pytest.mark.parametrize("weights", [None, fingerprint.Rarity({}, 1.0)])
def test_a_network_that_both_heard_is_in_both_whatever_channel_it_was_on(weights):
    # A router picks another channel some nights. Heard on one that the other did not listen
    # on, it was heard by both all the same.
    before, after = mark(0.5, tuned("A", 2412)), mark(0.5, tuned("A", 2472))
    for one, other in ((before, after), (after, before)):
        scan = fingerprint.Asked(InView(list(one.networks), {one.networks[0].frequency}))
        there = swept(other, {other.networks[0].frequency})
        assert similarity(scan, there, weights=weights, heard_on=scan.listened) == 1.0


def test_a_fingerprint_listened_on_what_it_swept_and_wherever_it_heard_something():
    here = mark(0.5, tuned("A", 2412), tuned("B", 5180), replace(net("C"), frequency=None))
    assert here.listened_on is None
    assert swept(here, {2412, 2437}).listened_on == {2412, 2437, 5180}
    # The very same set where it had them all, as a walk has one for all of its scans.
    on = frozenset({2412, 5180, 5200})
    assert replace(here, swept=on).listened_on is on


def test_what_a_scan_heard_is_asked_as_the_matching_takes_it():
    hidden = SeenNetwork("", None, "wpa2", 2412, -40, None)
    mute = replace(tuned("B", 5180), signal_dbm=None)
    scan = fingerprint.Asked(InView([tuned("A", 2412, -50), mute, hidden], TWO_FOUR))
    a, b = net("A").key, net("B").key
    assert scan == {a: -50, b: None}
    assert scan.on == {a: 2412, b: 5180}
    assert scan.listened == TWO_FOUR | {5180}
    # Whoever listened on one band could have heard one of them, and one who does not say, both.
    assert set(scan.within(TWO_FOUR)) == {a}
    assert scan.within(None) is scan
    assert scan.within(frozenset({2412, 5180})) is scan
    # Without one of its networks it listened as much as it did.
    alone = scan.without(b)
    assert (alone, alone.on, alone.listened) == ({a: -50}, {a: 2412}, scan.listened)
    assert set(alone.within(frozenset({5180}))) == set()
    assert scan == {a: -50, b: None}


def test_a_map_of_one_band_has_a_place_for_a_scan_of_two():
    # One network in seven is under the floor, and a map made with a card of 2.4 GHz did not
    # know the street that it was of for whoever heard more there than its card could.
    here, _ = one_band_street()
    place = replace(here, networks=here.networks[:1])
    known = [place, mark(0.5, tuned("Z", 2462), street=("Charlie", "Delta"))]
    scan = InView(list(here.networks), here.listened_on)
    assert locate_scan(known, scan) is None
    said = [swept(one, TWO_FOUR) for one in known]
    found = locate_scan(said, scan)
    assert found is not None and found.place == place.place
    assert found.score == pytest.approx(1.0)
    # What it is found by counts among what the scan heard, with the rest left out of it.
    (look, *_) = fingerprint.looks_at(said, scan)
    assert look.score == pytest.approx(1.0)
    assert None not in list(follow(said, [scan, scan]))


def test_what_a_fingerprint_did_not_listen_for_is_no_reason_to_be_elsewhere():
    # Two streets with the same neighbour, one mapped with each card. A scan at the first, by a
    # card of two bands, hears two more that the card of one could not have: they said that it
    # was at the other, where the map had none of them.
    vecino, otros = tuned("V", 2412), [tuned("B", 5180), tuned("C", 5200)]
    here = mark(0.5, vecino, tuned("A", 2437))
    there = mark(0.5, vecino, tuned("D", 5220), street=("Charlie", "Delta"))
    scan = InView([vecino, *otros], TWO_FOUR | {5180, 5200, 5220})
    weights = fingerprint.Rarity({}, 1.0)
    before = [one.score for one in fingerprint.looks_at([here, there], scan, by_rarity=weights)]
    assert before == [pytest.approx(1 / 4), pytest.approx(1 / 4)]
    said = [swept(here, TWO_FOUR), swept(there, scan.swept)]
    scores = [one.score for one in fingerprint.looks_at(said, scan, by_rarity=weights)]
    assert scores == [pytest.approx(1 / 2), pytest.approx(1 / 4)]


def test_the_scans_of_a_log_keep_what_they_swept(tmp_path, monkeypatch):
    stamps = iter(["2026-09-05T17:00:00-03:00", "2026-09-05T17:00:05-03:00"])
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    log = NetworkLog(tmp_path / "paseo.jsonl")
    log.record_scan([ap("Casa")], "wlan0", swept=[2412])
    log.record_scan([ap("Casa")], "wlan0", swept=[2412, 2437])
    assert [scan.swept for scan in scans_from_log(log.path)] == [{2412}, {2412, 2437}]


def test_nothing_against_nothing_is_nothing_in_common():
    # An empty union is not a perfect match, it is nothing to compare.
    assert similarity({}, Fingerprint(Place("Alfa", "Bravo", 0.5), ())) == 0.0


def test_the_signal_term_does_not_bother_with_a_fingerprint_that_shares_nothing():
    assert similarity({"aa:bb:cc:dd:ee:5a": -60.0}, mark(0.5, net("A")), by_signal=True) == 0.0


def test_a_fingerprint_that_shares_nothing_is_nought_before_anything_is_worked_out(monkeypatch):
    # Most of a map shares no network with any one scan. Nothing in common is
    # nought whatever the scan swept and whatever the networks weigh, so neither
    # is asked for.
    def asked(*args):
        raise AssertionError("worked out for a fingerprint that shares nothing")

    class Unweighed(dict):
        get = asked

    monkeypatch.setattr(Fingerprint, "keys_on", asked)
    here = mark(0.5, tuned("A", 2412), tuned("B", 5180))
    weights = fingerprint.Rarity(Unweighed(), 1.0)
    assert similarity({"aa:bb:cc:dd:ee:5a": -60.0}, here, True, weights, TWO_FOUR) == 0.0


# --- locating -----------------------------------------------------------------


def test_an_exact_scan_finds_the_place_it_was_taken_from():
    here = [mark(0.2, net("A"), net("B")), mark(0.8, net("C"), net("D"))]
    found = locate_scan(here, [net("A"), net("B")])
    assert found is not None
    assert found.place.fraction == pytest.approx(0.2)
    assert found.score == 1.0 and found.matches == 1 and found.spread == 0.0
    assert not found.uncertain
    assert found.describe() == 'between "Alfa" and "Bravo", 20% of the way'


def test_a_scan_with_nothing_in_view_is_not_located():
    assert locate_scan([mark(0.5, net("A"))], []) is None


def test_a_scan_sharing_nothing_with_the_map_is_not_located():
    assert locate_scan([mark(0.5, net("A"))], [net("Z")]) is None


def test_a_weak_best_match_abstains_instead_of_guessing():
    # One network in common out of nine: off the map, and saying so is the answer.
    here = mark(0.5, *[net(name) for name in "ABCDE"])
    query = [net("A"), *[net(name) for name in "VWXYZ"]]
    assert similarity({n.key: n.strength for n in query}, here) < 0.15
    assert locate_scan([here], query) is None
    assert locate_scan([here], query, floor=0.0) is not None  # the floor is what abstains


def test_two_candidate_streets_are_both_reported_instead_of_averaged():
    # Two stretches match equally. Averaging them would place you inside the
    # block between the two, which is the one place you certainly were not.
    here = [
        mark(0.2, net("A"), net("B"), street=("Alfa", "Bravo")),
        mark(0.8, net("A"), net("B"), street=("Charlie", "Delta")),
    ]
    found = locate_scan(here, [net("A"), net("B")])
    assert found is not None and found.uncertain
    assert found.place.stretch != found.alternative.stretch
    assert {found.place.stretch, found.alternative.stretch} == {
        ("Alfa", "Bravo"),
        ("Charlie", "Delta"),
    }


def test_a_dominant_street_is_reported_without_an_alternative():
    here = [
        mark(0.2, net("A"), net("B"), street=("Alfa", "Bravo")),
        mark(0.3, net("A"), net("B"), street=("Alfa", "Bravo")),
        mark(0.4, net("A"), net("B"), street=("Alfa", "Bravo")),
        mark(0.8, net("A"), net("Z"), street=("Charlie", "Delta")),
    ]
    found = locate_scan(here, [net("A"), net("B")])
    assert found is not None and not found.uncertain and found.alternative is None
    assert found.matches == 3
    assert found.place.fraction == pytest.approx(0.3)
    assert found.spread == pytest.approx(0.0667, abs=0.001)


def test_the_middle_of_the_matches_carries_their_coordinates():
    here = [
        Fingerprint(Place("Alfa", "Bravo", 0.2, -34.90, -56.20), (net("A"),)),
        Fingerprint(Place("Alfa", "Bravo", 0.4, -34.90, -56.18), (net("A"),)),
    ]
    found = locate_scan(here, [net("A")])
    assert found is not None and found.place.coordinates is not None
    assert found.place.lon == pytest.approx(-56.19)


def test_the_location_reports_the_freshest_evidence_behind_it():
    old = datetime(2025, 1, 1, 9, 0, tzinfo=TZ)
    new = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)
    here = [mark(0.2, net("A"), when=old), mark(0.3, net("A"), when=new)]
    found = locate_scan(here, [net("A")])
    assert found is not None and found.when == new


# --- the report ---------------------------------------------------------------


def test_the_report_says_where_you_are_and_how_sure_it_is():
    # Two hundred metres apart, which is what a two hundred metre block allows.
    here = [
        Fingerprint(Place("Alfa", "Bravo", 0.2, -34.90, -56.200000, 200.0), (net("A"),)),
        Fingerprint(
            Place("Alfa", "Bravo", 0.4, -34.90, -56.197811, 200.0),
            (net("A"),),
            time=datetime(2026, 9, 5, 17, 5, tzinfo=TZ),
        ),
    ]
    report = format_location(locate_scan(here, [net("A")]), "mapa.jsonl")
    assert 'You are between "Alfa" and "Bravo", 30% of the way' in report
    assert "around [-34.90000, -56.19891]" in report
    assert "2 walks agree, best similarity 100%, spread 10% of the stretch (20 m)" in report
    assert "from evidence last gathered 2026-09-05 17:05" in report
    assert "Uncertain" not in report


def test_the_report_reads_the_same_line_for_line_once_its_sentences_are_shared():
    # The live map's panel says how sure an answer is and what else it could
    # have been in these same words, so here they are pinned whole.
    here = Place("Alfa", "Bravo", 0.3, -34.90, -56.19891, 200.0)
    elsewhere = Place("Charlie", "Delta", 0.5)
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)
    settled = fingerprint.Location(here, 1.0, 2, 0.1, elsewhere, when, settled=2)
    assert format_location(settled, "mapa.jsonl") == "\n".join(
        [
            'You are between "Alfa" and "Bravo", 30% of the way',
            "  around [-34.90000, -56.19891]",
            "  2 walks agree, best similarity 100%, spread 10% of the stretch (20 m)",
            "  from evidence last gathered 2026-09-05 17:05",
            (
                '  The scan alone could as easily be between "Charlie" and "Delta", 50% of the '
                "way. The 2 scans before it settle it here."
            ),
        ]
    )
    torn = fingerprint.Location(Place("Alfa", "Bravo", 0.5), 0.8, 1, 0.0, elsewhere)
    assert format_location(torn, "mapa.jsonl") == "\n".join(
        [
            'You are between "Alfa" and "Bravo", 50% of the way',
            "  1 walk, best similarity 80%",
            '  Uncertain: it could as easily be between "Charlie" and "Delta", 50% of the way',
        ]
    )
    overruled = replace(torn, alternative=None, settled=1, alone=elsewhere)
    assert format_location(overruled, "mapa.jsonl").splitlines()[-1] == (
        '  The scan alone would have said between "Charlie" and "Delta", 50% of the way. '
        "The scan before it puts it here."
    )


def test_how_sure_an_answer_is_reads_as_the_report_reads_it():
    lone = fingerprint.Location(Place("Alfa", "Bravo", 0.5), 0.8, 1, 0.0)
    # One walk has nothing to spread, and saying it spread nought read as certainty.
    assert how_sure(lone) == "1 walk, best similarity 80%"
    agreed = fingerprint.Location(Place("Alfa", "Bravo", 0.5, length_m=200.0), 1.0, 2, 0.1)
    assert how_sure(agreed) == (
        "2 walks agree, best similarity 100%, spread 10% of the stretch (20 m)"
    )
    assert f"  {how_sure(agreed)}" in format_location(agreed, "mapa.jsonl").splitlines()


def test_what_else_an_answer_could_have_been_is_one_sentence_or_nothing():
    plain = fingerprint.Location(Place("Alfa", "Bravo", 0.5, length_m=100.0), 0.9, 1, 0.0)
    assert otherwise(plain) is None
    there = Place("Charlie", "Delta", 0.5)
    torn = replace(plain, alternative=there)
    assert otherwise(torn) == (
        'Uncertain: it could as easily be between "Charlie" and "Delta", 50% of the way'
    )
    assert otherwise(replace(torn, settled=1)) == (
        'The scan alone could as easily be between "Charlie" and "Delta", 50% of the way. '
        "The scan before it settles it here."
    )
    many = otherwise(replace(torn, settled=3))
    assert many is not None and many.endswith("The 3 scans before it settle it here.")
    overruled = replace(plain, settled=2, alone=there)
    assert otherwise(overruled) == (
        'The scan alone would have said between "Charlie" and "Delta", 50% of the way. '
        "The 2 scans before it put it here."
    )
    # Two stretches that meet at the corner both answers are at: no doubt.
    soca, brito = "Rivera y Soca", "Rivera y Brito del Pino"
    past = Place(brito, "Rivera y Bolívar", 0.04, length_m=100.0)
    corner = fingerprint.Location(Place(soca, brito, 0.97, length_m=100.0), 0.9, 1, 0.0, past)
    assert otherwise(corner) is None


def test_the_report_says_plainly_when_you_are_not_on_the_map():
    report = format_location(None, "mapa.jsonl")
    assert "Not on the map" in report and "mapa.jsonl" in report


def test_the_report_names_the_other_candidate_street():
    here = [
        mark(0.2, net("A"), net("B"), street=("Alfa", "Bravo"), length=None),
        mark(0.8, net("A"), net("B"), street=("Charlie", "Delta"), length=None),
    ]
    report = format_location(locate_scan(here, [net("A"), net("B")]), "mapa.jsonl")
    assert "Uncertain: it could as easily be" in report
    assert " m)" not in report  # with no length for the block there are no metres to give
    assert "evidence last gathered" not in report


# --- scanning where you stand -------------------------------------------------


def test_a_live_scan_asks_every_radio_and_puts_their_views_together(monkeypatch):
    # The map was built from the union of a cycle's radios. Asking with one
    # card's half is training on the whole and querying with a fraction.
    monkeypatch.setattr(ifpeek, "get_wifi_interfaces", lambda: ["wlan0", "wlan1"])
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    asked = []

    def scan(interface=None, fresh=False, frequencies=None):
        asked.append((interface, fresh))
        return {
            "wlan0": WifiScan(
                [ap("Casa", dbm=-70), ap("Bar", bssid="aa:bb:cc:dd:ee:02", dbm=-50)],
                frozenset({2412, 2437}),
            ),
            "wlan1": WifiScan([ap("Casa", dbm=-44)], frozenset({2412, 5180})),
        }[interface]

    monkeypatch.setattr(ifpeek, "wifi_scan", scan)
    heard = scan_now()
    found = {one.ssid: one for one in heard.networks}
    assert asked == [("wlan0", True), ("wlan1", True)]
    assert set(found) == {"Casa", "Bar"}
    assert found["Casa"].signal_dbm == -44  # the stronger reading of the two
    assert heard.swept == {2412, 2437, 5180}  # and what they swept between them

    asked.clear()
    assert scan_now(["wlan1"]).swept == {2412, 5180}
    assert asked == [("wlan1", True)]  # and only the ones it is asked for

    # One name on its own is one card, and not a card for each of its letters.
    asked.clear()
    scan_now("wlan1")
    assert asked == [("wlan1", True)]


def test_what_a_live_scan_swept_cannot_be_told_if_one_card_cannot_say(monkeypatch):
    # The card that cannot say may have swept anything at all, so the two
    # together may have too, as `merged_scans` reads a cycle of the log.
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    answers = {"wlan0": frozenset({2412}), "wlan1": None}
    monkeypatch.setattr(
        ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan(
            [ap("Casa")], answers[interface]
        ),
    )
    assert scan_now(["wlan0", "wlan1"]).swept is None
    assert scan_now(["wlan0"]).swept == {2412}


def test_a_live_scan_of_every_channel_says_how_long_its_cards_took(monkeypatch):
    # One after another, by a timer of its own, for the log to write beside what they
    # swept. Every channel was asked for, which is no list of them.
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)

    def scan(interface=None, fresh=False, frequencies=None):
        if interface == "wlan2":
            raise RuntimeError("daemon gone")
        return WifiScan([ap("Casa")], frozenset({2412}))

    monkeypatch.setattr(ifpeek, "wifi_scan", scan)
    ticks = iter([10.0, 11.5, 11.5, 13.75])
    heard = scan_now(["wlan0", "wlan1"], timer=lambda: next(ticks))
    assert (heard.asked, heard.took) == (None, 3.75) and heard.cards == ("wlan0", "wlan1")
    # A card that refused is no part of the look, and neither is the time it took to.
    ticks = iter([10.0, 11.5, 11.5])
    heard = scan_now(["wlan0", "wlan2"], timer=lambda: next(ticks))
    assert (heard.asked, heard.took) == (None, 1.5) and heard.cards == ("wlan0",)
    # How a look went is no part of what was in view.
    assert heard == InView(heard.networks, heard.swept)


def test_every_radio_blocked_stops_a_live_scan(monkeypatch):
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: "soft")
    with pytest.raises(RadioBlocked, match="wlan0: radio soft blocked"):
        scan_now(["wlan0"])


def test_one_radio_blocked_and_one_working_still_answers(monkeypatch):
    # The monitor would walk on wlan1, so looking yourself up should too, and
    # what the look swept is what that card swept: the other swept nothing.
    monkeypatch.setattr(
        fingerprint.ifpeek, "interface_rfkill", lambda card: "hard" if card == "wlan0" else None
    )
    monkeypatch.setattr(
        ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan(
            [ap("Casa")], frozenset({2412})
        ),
    )
    heard = scan_now(["wlan0", "wlan1"])
    assert [one.ssid for one in heard.networks] == ["Casa"] and heard.swept == {2412}


def test_no_wifi_interface_stops_a_live_scan(monkeypatch):
    monkeypatch.setattr(ifpeek, "get_wifi_interfaces", list)
    with pytest.raises(RadioBlocked, match="no Wi-Fi interface"):
        scan_now()


# A card of eight channels, and on each one a network of its own.
EIGHT = (2412, 2437, 2462, 5180, 5200, 5220, 5240, 5745)


def on_every_channel(monkeypatch, cards, answer=None):
    """Cards that sweep what they are asked for, an eighth of a second a channel on the
    clock handed back, and list a network on each channel of EIGHT: heard by this scan on
    the channels it swept, and with no reading of when on the rest, as iwd lists them.
    `answer(interface, asked)` is what a card sweeps instead, when it is not told."""
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda interface: None)
    now = [0.0]
    asked = []

    def scan(interface=None, fresh=False, frequencies=None):
        asked.append((interface, frequencies))
        if interface not in cards:
            raise RuntimeError("no such device")
        swept = frozenset(EIGHT) if frequencies is None else frequencies
        if answer is not None:
            swept = answer(interface, swept)
        now[0] += 0.125 * len(swept)
        listed = [
            AccessPoint(
                f"Red {frequency}",
                f"aa:bb:cc:dd:{EIGHT.index(frequency):02x}:01",
                frequency,
                -50,
                100,
                "psk",
                False,
                50 if frequency in swept else None,
            )
            for frequency in EIGHT
        ]
        return WifiScan(listed, swept)

    monkeypatch.setattr(ifpeek, "wifi_scan", scan)
    return asked, lambda: now[0]


def test_a_live_scan_with_a_planner_sweeps_what_it_plans_for_each_card(monkeypatch, capsys):
    # As the cards of a walk with --sweep busy do: every channel the first time,
    # and then each card a round of its own share, and the look is what those
    # rounds heard on what they swept between them.
    asked, clock = on_every_channel(monkeypatch, ["wlan0", "wlan1"])
    planner = ChannelPlanner(1.0)
    first = scan_now(["wlan0", "wlan1"], planner, clock)
    assert asked == [("wlan0", None), ("wlan1", None)]
    assert len(first.networks) == len(EIGHT) and first.swept == set(EIGHT)
    second = scan_now(["wlan0", "wlan1"], planner, clock)
    (_, mine), (_, yours) = asked[2:]
    assert mine is not None and yours is not None and not mine & yours
    assert second.swept == mine | yours < set(EIGHT)
    assert sorted(one.frequency for one in second.networks) == sorted(second.swept)
    assert capsys.readouterr().out == ""


def test_a_planned_live_scan_says_what_its_rounds_asked_for_and_took_between_them(monkeypatch):
    # As the planner had each round, by the clock it plans with.
    asked, clock = on_every_channel(monkeypatch, ["wlan0", "wlan1"])
    planner = ChannelPlanner(1.0)
    alone = scan_now(["wlan0"], planner, clock, timer=None)
    assert (alone.asked, alone.took) == (None, 1.0)
    # A card's first round is of every channel, and then so is what the two asked for.
    both = scan_now(["wlan0", "wlan1"], planner, clock, timer=None)
    (_, mine), (_, yours) = asked[1:]
    assert mine is not None and yours is None
    assert both.asked is None and both.took == pytest.approx(0.125 * len(mine) + 1.0)
    planned = scan_now(["wlan0", "wlan1"], planner, clock, timer=None)
    (_, mine), (_, yours) = asked[3:]
    assert mine is not None and yours is not None
    assert planned.asked == mine | yours == planned.swept
    assert planned.took == pytest.approx(0.125 * len(mine | yours))


def test_what_the_planner_says_of_a_card_is_printed_once_and_a_refusal_teaches_it_nothing(
    monkeypatch, capsys
):
    # iwd started without -E sweeps every channel whatever it is asked, which is
    # said once. A card that refused has no round, as on the walk.
    asked, clock = on_every_channel(
        monkeypatch, ["wlan0"], answer=lambda interface, asked: frozenset(EIGHT)
    )
    planner = ChannelPlanner(0.5)
    for _ in range(3):
        heard = scan_now(["wlan0", "wlan1"], planner, clock)
        assert len(heard.networks) == len(EIGHT) and heard.swept == set(EIGHT)
    out = capsys.readouterr().out
    assert out.count("wlan0: asked to sweep ") == 1 and "the Wi-Fi daemon swept 8." in out
    assert set(planner.cards) == {"wlan0"} and [card for card, _ in asked].count("wlan1") == 3


def test_the_last_scan_of_a_log_is_what_gets_located(tmp_path, monkeypatch):
    log, _ = walk_log(
        tmp_path,
        monkeypatch,
        [
            ("2026-09-05T17:00:00-03:00", [ap("Antes")]),
            ("2026-09-05T17:05:00-03:00", [ap("Ahora")]),
        ],
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert [n.ssid for n in scans_from_log(log)[-1]] == ["Ahora"]


def test_a_log_with_no_scans_cannot_be_located(tmp_path):
    log = tmp_path / "vacio.jsonl"
    log.write_text('{"time": "2026-09-05T17:00:00-03:00", "event": "mark", "number": 1}\n')
    with pytest.raises(NotebookError, match="no timestamped scans found"):
        scans_from_log(log)


def test_a_scan_with_no_time_costs_only_itself(tmp_path):
    # Every other reader of a log asks for a timestamp and this one did not, so
    # one line missing one took down the whole lookup: the scans are put in
    # order by their times, and there was nothing to order that one by.
    log = tmp_path / "torcido.jsonl"
    log.write_text(
        '{"event": "scan", "cycle": 1, "networks": [{"ssid": "Perdida"}]}\n'
        '{"time": "2026-09-05T17:00:01-03:00", "event": "scan", "cycle": 2, "networks": '
        '[{"ssid": "X", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -50}]}\n'
    )
    assert [network.ssid for network in scans_from_log(log)[-1]] == ["X"]

    only_bad = tmp_path / "solo-torcido.jsonl"
    only_bad.write_text('{"event": "scan", "cycle": 1, "networks": []}\n')
    with pytest.raises(NotebookError, match="no timestamped scans found"):
        scans_from_log(only_bad)


# --- measuring ----------------------------------------------------------------


def two_walks(fraction_a=0.2, fraction_b=0.25):
    """The same stretch walked twice, each pass seeing the same two networks."""
    return [
        mark(fraction_a, net("A", -40), net("B", -80), walk="paseo#0"),
        mark(fraction_b, net("A", -40), net("B", -80), walk="paseo#1"),
    ]


def test_the_check_holds_out_a_whole_walk_not_a_single_scan():
    # Each pass is located from the other one only. With its own neighbours left
    # in, a scan would find the one taken five seconds later and score perfectly.
    results = check_map(two_walks())
    assert len(results) == 2
    assert all(not r.abstained and not r.wrong_stretch for r in results)
    assert all(r.error_fraction == pytest.approx(0.05) for r in results)
    assert all(r.error_m == pytest.approx(5.0) for r in results)  # 5% of 100 m


def test_a_map_with_one_walk_has_nothing_to_check():
    assert check_map([mark(0.2, net("A"), walk="one#0"), mark(0.4, net("A"), walk="one#0")]) == []


def three_passes():
    """One stretch walked three times, a scan every five seconds, the networks changing along it."""
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)
    return [
        mark(
            fraction,
            net("A", -40 - 10 * step),
            net("B", -80 + 10 * step + walk),
            net("CDEF"[step], -60),
            walk=f"paseo#{walk}",
            when=clock + timedelta(minutes=walk, seconds=5 * step),
        )
        for walk in range(3)
        for step, fraction in enumerate((0.1, 0.4, 0.7, 0.95))
    ]


CHECKS = [
    {},
    {"by_signal": True},
    {"sequence": "tie"},
    {"sequence": "path"},
    {"keep_pace": True},
    {"by_signal": True, "calibrate": True},
]


@pytest.mark.parametrize("along", ["levels", "matches"])
def test_the_ways_of_checking_a_map_ask_each_question_once_and_answer_the_same(along, monkeypatch):
    # --check-map asks one map six ways, and five of them ask every scan the same
    # question by networks alone: eleven lookups a scan, on a map of one scan a
    # second, for two questions. Shared, each is worked out once, and every
    # answer is the one the check gave when each way asked for itself.
    here = three_passes()
    alone = [check_map(here, **how, along=along) for how in CHECKS]
    asked = []
    real = fingerprint._ranked

    def ranked(fingerprints, query, by_signal, *rest):
        asked.append((tuple(query.items()), by_signal, len(fingerprints)))
        return real(fingerprints, query, by_signal, *rest)

    monkeypatch.setattr(fingerprint, "_ranked", ranked)
    lookups = Lookups(here)
    assert [check_map(here, **how, along=along, lookups=lookups) for how in CHECKS] == alone
    assert len(asked) == len(set(asked))  # no question worked out twice
    assert len(asked) == 2 * len(here)  # by networks and by signal, for each scan held out


def test_the_ways_of_checking_a_map_fit_each_stretch_once_along_the_levels(monkeypatch):
    # Along the levels, each way placed its answers by levels of its own, and
    # fitted every stretch again. Kept with the rest of the map, each stretch is
    # fitted once, and every answer is the one each way gave on its own.
    here = three_passes()
    alone = [check_map(here, **how, along="levels") for how in CHECKS]
    fitted = []
    real = fingerprint._profile

    def profile(on_stretch, weigh, heard_on=None):
        fitted.append((tuple(map(id, on_stretch)), id(weigh), heard_on))
        return real(on_stretch, weigh, heard_on)

    monkeypatch.setattr(fingerprint, "_profile", profile)
    lookups = Lookups(here)
    assert [check_map(here, **how, along="levels", lookups=lookups) for how in CHECKS] == alone
    assert len(fitted) == len(set(fitted)) == 3  # the one stretch, for each walk held out
    # Weighed as the matching weighs it, and each weighing kept apart.
    rest = fingerprint.Rest(here)
    assert rest.levels(True) is rest.levels(True)
    assert rest.levels(True).weigh is rest.weights and rest.levels(False).weigh is None


def test_the_ways_of_checking_a_map_find_which_walks_heard_each_network_once(monkeypatch):
    # The walks of the rest, and which of them heard each network, are worked out
    # the first time a scan is set against it, and kept for every scan after, in
    # every way of checking.
    here = three_passes()
    walked = []
    real = fingerprint._walks

    def walks(fingerprints):
        walked.append(len(fingerprints))
        return real(fingerprints)

    monkeypatch.setattr(fingerprint, "_walks", walks)
    lookups = Lookups(here)
    for how in CHECKS:
        check_map(here, **how, lookups=lookups)
    assert walked == [8, 8, 8]  # once for each walk held out, of the other two


def test_lookups_kept_for_one_map_are_not_answers_for_another():
    with pytest.raises(ValueError, match="another map"):
        check_map(two_walks(), lookups=Lookups(two_walks()))


def summed_look(scored, floor):
    """The look as it was found before the running totals, every neighbourhood summed afresh."""
    neighbourhoods = [(score, [(score, one)]) for score, one in scored if one.time is None]
    timed = sorted(
        ((one.time.timestamp(), score, one) for score, one in scored if one.time is not None),
        key=lambda stamped: stamped[0],
    )
    low = high = 0
    for stamp, _, _ in timed:
        while timed[low][0] < stamp - fingerprint.ONE_LOOK_S:
            low += 1
        while high < len(timed) and timed[high][0] <= stamp + fingerprint.ONE_LOOK_S:
            high += 1
        beside = [(score, one) for _, score, one in timed[low:high]]
        neighbourhoods.append((sum(score for score, _ in beside) / len(beside), beside))
    mean, beside = max(neighbourhoods, key=lambda found: found[0])
    if mean <= 0.0 or mean < floor:
        return None
    place, _ = fingerprint._gather([(score, one.place) for score, one in beside])
    return fingerprint.Look(
        place,
        mean,
        max(score for score, _ in beside),
        max((one.time for _, one in beside if one.time is not None), default=None),
        beside[0][1].outing,
    )


def test_the_running_totals_choose_the_neighbourhood_summing_each_one_did():
    # A running total rounds differently from a sum (0.1 + 0.2 is not 0.3), and
    # two neighbourhoods that tie exactly must still be settled the way they
    # were: the first of the best. Scores that round, clocks that repeat a
    # second, scans with no time at all, and floors either side of the best.
    rng = random.Random(20260922)
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)
    for _ in range(400):
        scored = []
        for _ in range(rng.randint(1, 45)):
            when = None if rng.random() < 0.1 else clock + timedelta(seconds=rng.randint(0, 60))
            one = mark(rng.random(), net("A"), walk="paseo#0", when=when)
            scored.append((rng.choice((0.0, 0.1, 0.2, 0.3, 0.7, 1 / 3, 2 / 3, 1.0)), one))
        for floor in (0.0, 0.15, 0.5):
            assert fingerprint._look(scored, floor) == summed_look(scored, floor)


def test_a_lookup_sweeps_only_the_walks_that_could_be_evidence(monkeypatch):
    # No neighbourhood's mean is above the best scan in it, so a walk whose best
    # scan is under the floor has no look, and is not swept for one. Most walks
    # of a map are, and they were the dearest: one that shares nothing scores
    # nought throughout, every neighbourhood ties for the best, and every one
    # of them was summed again.
    swept = []
    real = fingerprint.accumulate

    def counted(*args, **kwargs):
        swept.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(fingerprint, "accumulate", counted)
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)

    def walked(name, street, *networks):
        return [
            mark(
                fraction,
                *networks,
                walk=f"{name}#0",
                street=street,
                when=clock + timedelta(seconds=5 * step),
            )
            for step, fraction in enumerate((0.2, 0.5, 0.8))
        ]

    here = walked("here", ("Alfa", "Bravo"), net("A"), net("B"))
    elsewhere = walked("elsewhere", ("Charlie", "Delta"), net("Y"), net("Z"))
    # One network in common out of ten, and the commonest one: under the floor.
    faintly = walked("faintly", ("Echo", "Foxtrot"), net("A"), *[net(n) for n in "PQRSTUVW"])
    known = [*here, *elsewhere, *faintly]
    scan = [net("A"), net("B")]
    found = locate_scan(known, scan)
    assert found is not None and found.place.key == here[0].place.key
    assert len(swept) == 1  # nothing at all from one walk, too little from the other
    swept.clear()
    # With no floor the faint walk is evidence, and is swept. Nothing is still nothing.
    assert locate_scan(known, scan, floor=0.0) == found
    assert len(swept) == 2


def test_the_rest_of_a_map_sets_a_scan_only_against_the_walks_that_heard_it(monkeypatch):
    # A walk that heard none of a scan's networks scores nought throughout and is
    # never a look, and on a real map that is most of them. The rest of a map
    # that `check_map` asks again and again keeps which walks heard each network,
    # sets a scan against those alone, and answers as setting it against every
    # fingerprint does, ties included, which still go to the walk that comes first.
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)
    first, apart, second = (
        [
            mark(
                fraction,
                *networks,
                walk=f"{name}#0",
                street=street,
                when=clock + timedelta(seconds=5 * step),
            )
            for step, fraction in enumerate((0.2, 0.5, 0.8))
        ]
        for name, street, networks in (
            ("first", ("Alfa", "Bravo"), (net("A"), net("B"))),
            ("apart", ("Charlie", "Delta"), (net("Y"), net("Z"))),
            ("second", ("Echo", "Foxtrot"), (net("A"), net("B"))),
        )
    )
    alone = mark(0.5, net("Z"), walk="")  # names no walk, and is one by itself
    known = [*first, *apart, alone, *second]
    rest = fingerprint.Rest(known)
    assert rest.near([net("A").key]) == [first, second]
    assert rest.near([net("Z").key]) == [apart, [alone]]
    assert rest.near(["nobody"]) == []
    scored = []
    real = fingerprint.similarity

    def similarity(query, one, *args):
        scored.append(one.walk)
        return real(query, one, *args)

    monkeypatch.setattr(fingerprint, "similarity", similarity)
    for scan, heard in (
        ([net("A"), net("B")], {"first#0", "second#0"}),
        ([net("Y", -70)], {"apart#0"}),
        ([net("Q")], set()),
    ):
        for by_signal in (False, True):
            whole = fingerprint._candidates(list(known), scan, by_signal)
            scored.clear()
            assert fingerprint._candidates(rest, scan, by_signal) == whole
            assert set(scored) == heard
    # Both stretches matched alike, and the first walked is the first answer.
    tied = fingerprint._candidates(rest, [net("A"), net("B")])
    assert [one.place.key for one in tied] == [first[0].place.key, second[0].place.key]


SHARED = net("Compartida", bssid="aa:bb:cc:00:02:00")


def own(number):
    """A network that one walk of `walks_apart` hears and no other does."""
    return net("Propia", bssid=f"aa:bb:cc:00:01:{number:02x}")


def walks_apart(count, sharing=()):
    """`count` walks of one fingerprint each, every one on a stretch of its own and
    hearing a network of its own (`own`), and those `sharing` names `SHARED` too."""
    return [
        mark(
            0.5,
            own(number),
            *([SHARED] if number in sharing else []),
            street=(f"Norte {number}", f"Sur {number}"),
        )
        for number in range(count)
    ]


def test_the_rest_of_a_map_settles_a_tie_as_the_whole_map_does_however_far_apart_the_walks():
    # A tie goes to the walk that comes first in the map, and the rest of a map
    # hands a scan the walks that heard it in that order: not in the order a set
    # of where they come keeps them in, which for walks far enough apart is
    # another. Every pair of sixteen walks, each pair matching its scan alike.
    known = walks_apart(16)
    rest = fingerprint.Rest(known)
    for first, second in itertools.combinations(range(16), 2):
        scan = [own(first), own(second)]
        found = fingerprint._candidates(rest, scan)
        assert found == fingerprint._candidates(list(known), scan)
        assert [one.place.key for one in found] == [known[first].place.key, known[second].place.key]


def test_the_rest_of_a_map_keeps_the_same_five_of_more_walks_that_match_alike():
    # Seven walks that match a scan alike, spread out over the map, and room for
    # five of them (`NEIGHBOURS`): the five that come first in the map, from the
    # rest of it as from the whole of it.
    for start, step in ((0, 5), (1, 7), (3, 4), (2, 9), (6, 3)):
        sharing = range(start, start + 7 * step, step)
        known = walks_apart(sharing[-1] + 1, set(sharing))
        found = fingerprint._candidates(fingerprint.Rest(known), [SHARED])
        assert found == fingerprint._candidates(list(known), [SHARED])
        first = sharing[: fingerprint.NEIGHBOURS]
        assert [one.place.key for one in found] == [known[number].place.key for number in first]


def test_a_walk_within_rounding_of_the_floor_is_swept_as_it_always_was():
    # Three scans at 0.1 average a hair over 0.1, the way 0.1 + 0.2 is not 0.3:
    # a floor of that average is cleared by the walk and not by its best scan,
    # which is why a walk is turned away on its best scan only well short of it.
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)
    scored = [
        (0.1, mark(0.5, net("A"), walk="paseo#0", when=clock + timedelta(seconds=step)))
        for step in range(3)
    ]
    floor = sum([0.1, 0.1, 0.1]) / 3
    assert floor > 0.1
    found = fingerprint._look(scored, floor)
    assert found is not None and found == summed_look(scored, floor)


def test_landing_on_the_wrong_stretch_counts_apart_from_the_distance_error():
    # Two streets that see exactly the same networks: the map cannot tell them
    # apart, and the miss is a different street, not a small error.
    results = check_map(
        [
            mark(0.2, net("A"), net("B"), walk="paseo#0", street=("Alfa", "Bravo")),
            mark(0.2, net("A"), net("B"), walk="paseo#1", street=("Charlie", "Delta")),
        ]
    )
    assert [r.wrong_stretch for r in results] == [True, True]
    assert all(r.error_m is None and r.error_fraction is None for r in results)


def test_the_error_is_measured_in_metres_when_both_places_have_coordinates():
    here = [
        Fingerprint(Place("Alfa", "Bravo", 0.2, -34.90, -56.2000), (net("A"),), walk="p#0"),
        Fingerprint(Place("Alfa", "Bravo", 0.3, -34.90, -56.1990), (net("A"),), walk="p#1"),
    ]
    results = check_map(here)
    assert all(r.error_m == pytest.approx(91, abs=2) for r in results)


def test_an_abstention_is_neither_a_hit_nor_a_wrong_stretch():
    held = HeldOutScan(Place("Alfa", "Bravo", 0.2), None, None, None)
    assert held.abstained and not held.wrong_stretch


def test_a_scan_at_a_mark_answered_on_the_next_stretch_is_placed_across_it():
    # The scan was taken two metres before the mark and the answer is two
    # metres past it, on the stretch next door. That is a four-metre error
    # through the mark the two stretches share, and it was counted as landing
    # on the wrong stretch, which the report calls a different street.
    lunes = mark(0.98, net("A"), net("B"), walk="lunes#0", street=("Alfa", "Bravo"))
    martes = [
        mark(0.02, net("A"), net("B"), walk="martes#1", street=("Bravo", "Charlie")),
        mark(0.5, net("X"), walk="martes#0", street=("Alfa", "Bravo")),
    ]
    held, *_ = check_map([lunes, *martes])
    assert held.truth.fraction == 0.98
    assert held.across_mark and not held.wrong_stretch and not held.abstained
    assert held.error_fraction == pytest.approx(0.04)
    assert held.error_m == pytest.approx(4.0)  # two metres to the mark and two past it


def test_an_error_across_a_mark_is_the_straight_distance_when_both_have_coordinates():
    before = Fingerprint(
        Place("Alfa", "Bravo", 0.98, -34.9000, -56.20002, 100.0), (net("A"),), "lunes", "lunes#0"
    )
    after = Fingerprint(
        Place("Bravo", "Charlie", 0.02, -34.9000, -56.19998, 100.0), (net("A"),), "martes", "m#1"
    )
    held = check_map([before, after])[0]
    assert held.across_mark and held.error_fraction == pytest.approx(0.04)
    assert held.error_m == pytest.approx(3.65, abs=0.1)  # 0.00004 degrees of longitude


def test_an_error_across_a_mark_has_no_metres_when_a_stretch_has_no_length():
    before = mark(0.98, net("A"), walk="lunes#0", street=("Alfa", "Bravo"))
    after = mark(0.02, net("A"), walk="martes#1", street=("Bravo", "Charlie"), length=None)
    held = check_map([before, after])[0]
    assert held.across_mark and held.error_fraction == pytest.approx(0.04)
    assert held.error_m is None


def test_with_two_outings_the_whole_outing_is_held_out_and_its_next_stretch_with_it():
    # The scan at the end of one stretch has a twin five seconds later at the
    # start of the next stretch of the same outing. Holding out the walk alone
    # left that twin in, and the map scored itself on a copy of the question at
    # the end of every stretch. With another outing on the map the unit held
    # out is the outing, so the twin goes with it and the other day has to
    # answer, and here the other day cannot.
    lunes = [
        mark(0.98, net("A"), net("B"), walk="lunes#0", street=("Alfa", "Bravo")),
        mark(0.02, net("A"), net("B"), walk="lunes#1", street=("Bravo", "Charlie")),
    ]
    martes = [mark(0.5, net("X"), walk="martes#0", street=("Alfa", "Bravo"))]
    results = check_map([*lunes, *martes])
    assert [held.abstained for held in results] == [True, True, True]
    report = format_map_check(
        [*lunes, *martes],
        results,
        check_map([*lunes, *martes], by_signal=True),
        check_map([*lunes, *martes], sequence="tie"),
        check_map([*lunes, *martes], sequence="path"),
        check_map([*lunes, *martes], keep_pace=True),
        check_map([*lunes, *martes], by_signal=True, calibrate=True),
    )
    assert "Each outing held out in turn, and its scans located from the other outings" in report
    assert "placed across a mark                    0              0" in report


def test_a_walk_that_a_map_has_by_two_notebooks_is_held_out_whole():
    # The second half of it goes by another name, which says when its first scan was. Taken for
    # another outing, it answered for the end of the first half from a few seconds after it.
    first, then = (f"2026-09-05T17:0{minute}:00-03:00/3f9a2b10" for minute in (0, 5))
    both = [
        mark(0.98, net("A"), net("B"), walk=f"{first}#0", street=("Alfa", "Bravo")),
        mark(0.02, net("A"), net("B"), walk=f"{then}#0", street=("Bravo", "Charlie")),
    ]
    other = mark(0.5, net("X"), walk="2026-09-12T17:00:00-03:00/c41d77e2#0")
    both = as_one(both)
    results = check_map([*both, other])
    assert [held.abstained for held in results] == [True, True, True]
    assert not any(held.own_outing_only for held in results)  # where there is no answer
    summary = map_summary([*both, other])
    assert summary.outings == (first, other.outing) and "2 outings" in summary.describe()
    # By itself it is one outing, and what finds one half by the other is the walk itself.
    assert map_summary(both).outings == (first,)
    assert [held.own_outing_only for held in check_map(both)] == [True, True]
    assert "Each walk held out in turn" in format_map_check(both, *[check_map(both)] * 6)


def test_the_check_reports_both_methods_side_by_side():
    walks = two_walks()
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "Map: 2 fingerprints, 2 walks over 1 stretch, 1 outing." in report
    assert "Each walk held out in turn" in report
    assert "by networks" in report and "and by signal" in report
    assert "scans held out                          2              2" in report
    assert "placed on the right stretch             2              2" in report
    assert "placed across a mark                    0              0" in report
    assert "mean error, of a stretch               5%             5%" in report
    assert "mean error in metres                  5 m            5 m" in report
    assert "median error in metres                5 m            5 m" in report
    assert "The distances cover" not in report  # every stretch has a length
    assert "counted apart rather than averaged" in report


def test_the_check_reports_fractions_when_no_stretch_has_a_length():
    walks = [
        mark(0.2, net("A"), walk="paseo#0", length=None),
        mark(0.4, net("A"), walk="paseo#1", length=None),
    ]
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "mean error, of a stretch              20%            20%" in report
    assert "mean error in metres                    -              -" in report
    assert "The distances cover" not in report  # none has a length, so nothing to explain


def test_the_check_reports_nothing_measurable_when_every_scan_missed():
    walks = [
        mark(0.2, net("A"), walk="paseo#0", street=("Alfa", "Bravo")),
        mark(0.2, net("A"), walk="paseo#1", street=("Charlie", "Delta")),
    ]
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "mean error, of a stretch                -              -" in report
    assert "mean error in metres                    -              -" in report
    assert "landed on the wrong stretch             2              2" in report
    assert "placed on the right stretch             0              0" in report


def test_the_median_of_an_even_and_an_odd_number_of_errors():
    walks = [
        mark(0.0, net("A"), walk="paseo#0"),
        mark(0.2, net("A"), walk="paseo#1"),
        mark(0.6, net("A"), walk="paseo#2"),
    ]
    # Three passes, three errors: the median is the middle one, not an average.
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "median error" in report


def test_nothing_to_check_is_said_rather_than_shown_as_an_empty_table():
    report = format_map_check([], [], [], [], [], [], [])
    assert "Nothing to check" in report and "turn round at the corner" in report


# --- what the review of the design turned up ----------------------------------


def test_a_crossing_spelled_a_little_differently_is_the_same_stretch():
    # A notebook is written by hand, weeks apart. Accents and case drift, and a
    # map that took the drift for a different street would split in two silently.
    assert folded("  Yaguarón   y  18 de Julio ") == folded("yaguaron y 18 de julio")
    # Folded, "bravo" sorts before "yaguaron", so the stretch is turned round.
    assert canonical("yaguaron", "Bravo", 0.25) == ("Bravo", "yaguaron", 0.75)
    here = Place("Yaguarón", "Bravo", 0.2)
    there = Place("yaguaron", "bravo", 0.2)
    assert here.stretch != there.stretch  # the names are kept as they were written
    assert here.key == there.key  # but it is one street


def test_the_folded_name_is_what_groups_the_neighbours():
    here = [
        mark(0.2, net("A"), net("B"), street=("Yaguarón", "Bravo")),
        mark(0.3, net("A"), net("B"), street=("yaguaron", "bravo")),
    ]
    found = locate_scan(here, [net("A"), net("B")])
    assert found is not None and not found.uncertain and found.matches == 2


def test_an_outing_is_named_by_its_first_scan_not_by_its_file(tmp_path, monkeypatch):
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [("2026-09-05T17:05:00-03:00", [ap("Casa")])],
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert outing_name(reconcile(log, nb, by_movement=False)) == "2026-09-05T17:05:00-03:00"


def test_an_outing_whose_scans_all_fell_outside_the_notebook_adds_nothing(tmp_path, monkeypatch):
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [("2026-09-05T19:00:00-03:00", [ap("Casa")])],  # after the last crossing
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert outing_name(reconcile(log, nb, by_movement=False)) == ""
    assert add_to_map(tmp_path / "mapa.jsonl", log, nb) == (0, "")


def test_the_check_says_when_a_map_only_recognised_its_own_walk():
    # Everything here came from one outing, so the map is recognising a walk,
    # not a place, and the report has to say so rather than look accurate.
    walks = two_walks()
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "2 of 2 answers were backed only by the outing the scan came from" in report
    assert "recognising a walk, not a place" in report


def test_a_second_outing_over_the_same_street_is_not_flattered():
    walks = [
        Fingerprint(Place("Alfa", "Bravo", 0.2, None, None, 100.0), (net("A"),), "lunes", "l#0"),
        Fingerprint(Place("Alfa", "Bravo", 0.3, None, None, 100.0), (net("A"),), "martes", "m#0"),
    ]
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "backed only by the outing" not in report


def test_the_map_lives_where_resuming_a_log_will_never_find_it(tmp_path):
    from enodia.system import data_dir, map_path, session_log_path

    environ = {"XDG_DATA_HOME": str(tmp_path)}
    where = map_path(environ)
    assert where.parent != data_dir(environ)  # or --resume would take it for a log
    write_map(where, [Fingerprint(Place("Alfa", "Bravo", 0.5), ())])
    chosen, continuing = session_log_path(data_dir(environ), resume=True)
    assert chosen != where and not continuing


def test_a_map_of_mixed_notebooks_does_not_average_metres_over_a_subset():
    # Half the stretches came from a notebook with coordinates and half did not.
    # Averaging only the measurable half into one "mean error in metres" would
    # report a number over two of four answers, and drop the two worst.
    walks = [
        mark(0.2, net("A"), net("B"), walk="p#0", street=("Alfa", "Bravo"), length=100.0),
        mark(0.3, net("A"), net("B"), walk="p#1", street=("Alfa", "Bravo"), length=100.0),
        mark(0.2, net("C"), net("D"), walk="p#2", street=("Charlie", "Delta"), length=None),
        mark(0.7, net("C"), net("D"), walk="p#3", street=("Charlie", "Delta"), length=None),
    ]
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "placed on the right stretch             4              4" in report
    assert "mean error, of a stretch              30%            30%" in report  # all four
    assert "mean error in metres                 10 m           10 m" in report  # only two
    assert "The distances cover the 2 of 4 answers whose stretch has a known length" in report


def test_the_map_check_names_crossings_written_both_ways_round():
    # Two outings that named one corner in opposite orders. The map holds each
    # half alone, and without this nothing about the report would say so.
    walks = [
        mark(0.2, net("A"), walk="p#0", street=("Agraciada y Freire", "Solari")),
        mark(0.3, net("A"), walk="p#1", street=("Freire y Agraciada", "Solari")),
    ]
    report = format_map_check(
        walks,
        check_map(walks),
        check_map(walks, by_signal=True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )
    assert "written both ways round" in report
    assert '"Agraciada y Freire" and "Freire y Agraciada"' in report
    assert "  Settle on one spelling in the notebook" in report


# --- the scans before a tie ---------------------------------------------------


def lookalike_map():
    """Two corners a scan cannot tell apart, on two streets that share no mark.

    Alfa-Bravo is the street being walked: at 0.7 it hears A, B, C and E, and
    at its corner, 0.9, A and B alone. Charlie-Delta is a corner elsewhere that
    sounds the same: A and B at 0.9, and A, B and D a little back.
    """
    return [
        mark(0.9, net("A"), net("B"), walk="far#0", street=("Charlie", "Delta")),
        mark(0.7, net("A"), net("B"), net("D"), walk="far#0", street=("Charlie", "Delta")),
        mark(0.9, net("A"), net("B"), walk="near#0", street=("Alfa", "Bravo")),
        mark(0.7, net("A"), net("B"), net("C"), net("E"), walk="near#0", street=("Alfa", "Bravo")),
    ]


WALKED = [net("A"), net("B"), net("C"), net("E")]  # Alfa-Bravo beyond doubt
CORNER = [net("A"), net("B")]  # either corner
# Heard on Alfa-Bravo, where C is, but D makes it sound more like Charlie-Delta: 6 to 1.
LEANS_WRONG = [net("A"), net("B"), net("C"), net("D")]
LEANS_RIGHT = [net("A"), net("B"), net("C")]  # Alfa-Bravo, 8 to 1 and no surer
BOTH = pytest.mark.parametrize("sequence", ["tie", "path"])


def test_a_scan_alone_cannot_tell_two_lookalike_corners_apart():
    found = locate_scan(lookalike_map(), CORNER)
    assert found is not None and found.uncertain and found.settled == 0
    assert found.place.stretch == ("Charlie", "Delta")
    assert found.alternative is not None and found.alternative.stretch == ("Alfa", "Bravo")


@BOTH
def test_the_scans_before_a_tie_settle_it(sequence):
    # Walking down Alfa-Bravo, the two scans before this one were unmistakably
    # there, and this one alone could be either corner. A walk does not jump a
    # block in five seconds, so the corner on the street being walked is the one.
    found = locate_sequence(lookalike_map(), [WALKED, WALKED, CORNER], sequence)
    assert found is not None and not found.uncertain and found.settled == 2
    assert found.place.stretch == ("Alfa", "Bravo")
    assert found.alternative is not None and found.alternative.stretch == ("Charlie", "Delta")
    report = format_location(found, "mapa.jsonl")
    # Two lookalike corners, ten metres from each, are said as the corners.
    assert report.startswith('You are at "Bravo"')
    assert 'The scan alone could as easily be at "Delta"' in report
    assert "The 2 scans before it settle it here." in report


@BOTH
def test_a_stretch_sharing_a_mark_with_the_scans_before_is_the_same_walk(sequence):
    # The scan before was on Bravo-Echo, which meets Alfa-Bravo at Bravo.
    beyond = [mark(0.5, net("F"), net("G"), walk="near#1", street=("Bravo", "Echo"))]
    found = locate_sequence(lookalike_map() + beyond, [[net("F"), net("G")], CORNER], sequence)
    assert found is not None and found.settled == 1
    assert found.place.stretch == ("Alfa", "Bravo")
    assert "The scan before it settles it here." in format_location(found, "mapa.jsonl")


@BOTH
def test_a_tie_the_scans_before_cannot_break_stays_a_tie(sequence):
    # Scans before that the map does not know say nothing, and scans before that
    # were torn the same way name both streets: neither helps, and the answer
    # is as uncertain as it was.
    found = locate_sequence(lookalike_map(), [[net("Z")], CORNER], sequence)
    assert found is not None and found.uncertain and found.settled == 0
    found = locate_sequence(lookalike_map(), [CORNER, CORNER, CORNER], sequence)
    assert found is not None and found.uncertain and found.settled == 0


@BOTH
def test_the_scans_before_never_put_a_scan_on_a_map_that_does_not_know_it(sequence):
    assert locate_sequence(lookalike_map(), [WALKED, WALKED, [net("Z")]], sequence) is None
    # And a run of one is the scan alone.
    alone = locate_scan(lookalike_map(), WALKED)
    assert locate_sequence(lookalike_map(), [WALKED], sequence) == alone


def test_following_a_run_places_each_scan_with_the_ones_before_it():
    # A live run: each scan is placed with the scans before it, so the corner
    # a scan alone cannot tell apart is settled by the walk as it happens.
    placed = list(follow(lookalike_map(), [WALKED, WALKED, CORNER]))
    assert [one.place.stretch for one in placed if one is not None] == [("Alfa", "Bravo")] * 3
    assert [one.settled for one in placed if one is not None] == [0, 0, 2]
    # Only the last LOOK_BACK have a say. A torn scan before names both corners
    # and counts for both, so the one sure scan still tips it while it is in
    # reach, and once it has dropped out of the run the run is torn again.
    torn = list(follow(lookalike_map(), [WALKED, *[CORNER] * (LOOK_BACK + 1)]))
    assert torn[-2] is not None and not torn[-2].uncertain and torn[-2].settled == 3
    assert torn[-1] is not None and torn[-1].uncertain
    assert list(follow(lookalike_map(), [])) == []


@BOTH
@pytest.mark.parametrize("how", [{}, {"by_signal": True}, {"by_rarity": False}], ids=str)
def test_a_run_sets_each_scan_against_the_map_once(monkeypatch, sequence, how):
    # What a scan could be is kept for the three after it, and the answers are the ones
    # `locate_sequence` gives, which looks all four up. The run has ties that the scans before
    # settle and that they do not, a scan the map does not know, one that leans the wrong way,
    # and the corner at other levels, which only the signal tells from the corner.
    known, unknown, louder = lookalike_map(), [net("Z")], [net("A", -45), net("B", -80)]
    run = [WALKED, CORNER, unknown, LEANS_RIGHT, CORNER, LEANS_WRONG]
    run += [CORNER, CORNER, CORNER, CORNER, louder, WALKED, CORNER]
    one_by_one = [locate_sequence(known, run[: at + 1], sequence, **how) for at in range(len(run))]
    looked_up, candidates = [], fingerprint._candidates

    def counted(known, networks, *args, **named):
        looked_up.append(networks)
        return candidates(known, networks, *args, **named)

    monkeypatch.setattr(fingerprint, "_candidates", counted)
    placed = list(follow(known, run, sequence, **how))
    assert placed == one_by_one and looked_up == run
    # The other side of a tie is no part of what makes two answers equal.
    assert [one and one.rival for one in placed] == [one and one.rival for one in one_by_one]
    assert {one and (one.uncertain, one.settled > 0) for one in placed} >= {None, (True, False)}
    # Asked of one scan and not of a run, those before it are looked up only for their say.
    looked_up.clear()
    locate_sequence(known, [CORNER, WALKED], sequence, **how)
    assert looked_up == ([WALKED] if sequence == "tie" else [WALKED, CORNER])


@BOTH
@pytest.mark.parametrize("along", ["levels", "matches"])
@pytest.mark.parametrize("how", [{}, {"by_signal": True}, {"by_rarity": False}], ids=str)
def test_the_last_of_some_scans_is_where_a_run_has_it_after_them(sequence, along, how):
    # `--locate` and a run say the same of a scan, but for the pace that a run keeps to.
    known = [*lookalike_map(), *lookalike_blocks()[0], *lookalike_blocks()[1]]
    scans = [InView(scan) for scan in (WALKED, CORNER, [net("Z")], slope(0.2), CORNER, WALKED)]
    run = fingerprint.LiveRun(known, sequence=sequence, along=along, **how)
    steps = run.follow(iter(scans), lambda: 0.0)
    for at, step in enumerate(steps):
        alone = fingerprint.located(known, scans[: at + 1], sequence, along=along, **how)
        # The card is learned as a run goes, and has had nothing to learn from yet.
        assert alone == (step.found and replace(step.found, within_m=None))


@pytest.mark.parametrize("how", [{}, {"by_signal": True}, {"by_rarity": False}], ids=str)
def test_the_looks_at_a_scan_are_the_ones_it_is_located_by(how):
    known = two_minutes_apart()
    scan = InView([net("A"), net("B")], TWO_FOUR)
    looks = fingerprint.looks_at(known, scan, **how)
    found = locate_scan(known, scan, **how)
    assert found.matches == len(looks) == 2 and found.score == looks[0].best
    for look in looks:
        # Each with the scans in it, and how alike each of them is: the mean is the look's.
        assert look.score == pytest.approx(mean(alike for alike, _ in look.scans))
        assert look.best == max(alike for alike, _ in look.scans)
        assert {one.walk for _, one in look.scans} == {look.scans[0][1].walk}
        for alike, one in look.scans:
            assert alike == pytest.approx(
                fingerprint.similarity(
                    fingerprint.Asked(scan),
                    one,
                    how.get("by_signal", False),
                    None if "by_rarity" in how else key_weights(known),
                    TWO_FOUR,
                )
            )
    # No more than there is a say for, and with no floor the ones that have none.
    assert fingerprint.looks_at(known, scan, neighbours=1, **how) == looks[:1]
    barely = InView([net("A"), *(net(name) for name in "MNOPQRSTUVWXYZ")])
    assert (
        fingerprint.looks_at(known, barely, **how)
        == []
        != fingerprint.looks_at(known, barely, floor=0.0, **how)
    )
    assert fingerprint.looks_at(known, [], **how) == []
    # The weights are worked out once by whoever asks of many scans.
    assert fingerprint.looks_at(known, scan, by_rarity=key_weights(known)) == (
        fingerprint.looks_at(known, scan)
    )


def two_minutes_apart():
    """One block walked by two outings, a scan every five seconds, and by a third that heard
    nothing of what they did."""
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)
    return [
        mark(
            step / 4,
            *(net(name) for name in heard),
            walk=f"{outing}#0",
            when=clock + timedelta(days=day, seconds=5 * step),
        )
        for day, (outing, hears) in enumerate(
            {
                "uno": ("AB", "AB", "ABC", "BC", "CD"),
                "dos": ("AC", "AB", "B", "BD", "D"),
                "tres": "ZZZZZ",
            }.items()
        )
        for step, heard in enumerate(hears)
    ]


def test_a_sequence_that_is_neither_tie_nor_path_is_refused():
    with pytest.raises(ValueError, match="'tie' or 'path'"):
        locate_sequence(lookalike_map(), [CORNER], "vote")


def test_the_path_overrules_a_scan_that_was_sure_and_wrong():
    # {A, B, C, D} alone prefers Charlie-Delta 6 to 1 and does not tie, so
    # settling ties leaves it there. Scans before it, unmistakably on
    # Alfa-Bravo, make the likeliest path stay there with a share of 0.76: the
    # jump to Charlie-Delta costs more than the last scan's lean is worth. One
    # such scan gives the same share as three, since what they settle is where
    # the path was, and once is enough for that.
    run = [WALKED, WALKED, WALKED, LEANS_WRONG]
    tie = locate_sequence(lookalike_map(), run, "tie")
    assert tie is not None and tie.place.stretch == ("Charlie", "Delta") and not tie.uncertain
    path = locate_sequence(lookalike_map(), run, "path")
    assert path is not None and path.place.stretch == ("Alfa", "Bravo")
    assert path.settled == 3 and path.alternative is None and not path.uncertain
    assert path.alone is not None and path.alone.stretch == ("Charlie", "Delta")
    report = format_location(path, "mapa.jsonl")
    assert 'The scan alone would have said between "Charlie" and "Delta"' in report
    assert "The 3 scans before it put it here." in report
    one = locate_sequence(lookalike_map(), [WALKED, LEANS_WRONG], "path")
    assert one is not None and one.place.stretch == ("Alfa", "Bravo") and one.settled == 1


def test_earlier_scans_weigh_by_their_evidence():
    # {A, B, C, D} leans 6 to 1 towards Charlie-Delta. A scan before it torn
    # between the two corners adds its candidates and no lean, and the answer
    # is the scan's own, 0.86 for Charlie-Delta, which does not depend on the
    # price of a jump. One before it leaning 8 to 1 the other way turns that
    # into a tie, 0.55; two of them settle it, 0.76; and one that was
    # unmistakably on Alfa-Bravo settles it by itself, 0.76 as well, since a
    # jump costs what it costs whoever asks for it.
    torn = locate_sequence(lookalike_map(), [CORNER, LEANS_WRONG], "path")
    assert torn is not None and torn.place.stretch == ("Charlie", "Delta")
    assert not torn.uncertain and torn.settled == 0 and torn.alone is None
    one = locate_sequence(lookalike_map(), [LEANS_RIGHT, LEANS_WRONG], "path")
    assert one is not None and one.uncertain and one.place.stretch == ("Alfa", "Bravo")
    two = locate_sequence(lookalike_map(), [LEANS_RIGHT, LEANS_RIGHT, LEANS_WRONG], "path")
    assert two is not None and not two.uncertain and two.settled == 2
    assert two.place.stretch == ("Alfa", "Bravo")
    sure = locate_sequence(lookalike_map(), [WALKED, LEANS_WRONG], "path")
    assert sure is not None and not sure.uncertain and sure.settled == 1
    assert sure.place.stretch == ("Alfa", "Bravo")


def test_standing_at_a_lookalike_corner_stays_uncertain_however_long():
    # Four torn scans in a row, which is what scans_from_log hands over after
    # twenty seconds at the corner. Each adds its two candidates and no lean, so
    # the path is as torn as any one of them, 0.50, where four small leans the
    # same way would have added up to a verdict.
    found = locate_sequence(lookalike_map(), [CORNER] * 4, "path")
    assert found is not None and found.uncertain and found.settled == 0


def test_the_path_can_overrule_a_scan_that_was_right():
    # The cost of the flag, on the record. Three scans leaning 6 to 1 towards
    # the lookalike corner and then one leaning 8 to 1 towards Alfa-Bravo: the
    # likeliest path stays on Charlie-Delta with a share of 0.72, and says the
    # last scan alone would have said Alfa-Bravo. Settling ties keeps that
    # scan. A last scan that was beyond doubt is kept by the path too, 0.99:
    # overruling it would cost a jump, and its lean is worth more than one.
    run = [LEANS_WRONG, LEANS_WRONG, LEANS_WRONG, LEANS_RIGHT]
    tie = locate_sequence(lookalike_map(), run, "tie")
    assert tie is not None and tie.place.stretch == ("Alfa", "Bravo") and not tie.uncertain
    path = locate_sequence(lookalike_map(), run, "path")
    assert path is not None and path.place.stretch == ("Charlie", "Delta")
    assert path.settled == 3 and path.alone is not None
    assert path.alone.stretch == ("Alfa", "Bravo")
    sure = locate_sequence(lookalike_map(), [LEANS_WRONG, LEANS_WRONG, LEANS_WRONG, WALKED], "path")
    assert sure is not None and sure.place.stretch == ("Alfa", "Bravo") and sure.alone is None


@BOTH
def test_the_check_in_sequence_settles_what_a_scan_alone_could_not(sequence):
    # Three outings: two down Alfa-Bravo and one past a corner elsewhere that
    # sounds like Alfa-Bravo's. Held out, the last scan of lunes is placed on
    # the lookalike when it stands alone, and where it was when the two scans
    # before it, unmistakably on Alfa-Bravo, get their say, either way they get it.
    def outing(name, *scans):
        return [mark(f, *nets, walk=f"{name}#0", street=street) for f, nets, street in scans]

    elsewhere = ("Charlie", "Delta")
    here = ("Alfa", "Bravo")
    fingerprints = (
        outing("far", (0.9, CORNER, elsewhere), (0.7, [net("A"), net("B"), net("D")], elsewhere))
        + outing("lunes", (0.3, WALKED, here), (0.5, WALKED, here), (0.9, CORNER, here))
        + outing("martes", (0.5, WALKED, here), (0.9, CORNER, here))
    )

    def last(results):
        return next(r for r in results if r.outing == "lunes" and r.truth.fraction == 0.9)

    alone = last(check_map(fingerprints))
    assert alone.wrong_stretch and alone.found is not None and alone.found.uncertain
    run = last(check_map(fingerprints, sequence=sequence))
    assert not run.wrong_stretch and run.found is not None and run.found.settled == 2
    # At the corner itself: the walk left in the map saw it from the same mark.
    assert run.error_fraction == pytest.approx(0.0, abs=0.01)
    report = format_map_check(
        fingerprints,
        check_map(fingerprints),
        check_map(fingerprints, by_signal=True),
        check_map(fingerprints, sequence="tie"),
        check_map(fingerprints, sequence="path"),
        check_map(fingerprints, keep_pace=True),
        check_map(fingerprints, by_signal=True, calibrate=True),
    )
    assert "settling ties" in report and "choosing the path" in report


# --- two outings, which is the only way the map proves anything ---------------


def another_day(tmp_path, monkeypatch, day, drift=0, there_and_back=False):
    """The same block walked again on another day, heard a few dB differently.

    Two runs over one street a week apart is what the map is for, and until
    there are two it can only recognise the walk it was built from. The signals
    move a little between them, the way they do.
    """
    minutes = list(range(1, 9)) if there_and_back else list(range(1, 5))
    stamps = iter(f"2026-09-{day:02d}T17:{minute:02d}:00-03:00" for minute in minutes)
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    log = NetworkLog(tmp_path / f"paseo-{day}.jsonl")
    for step, _ in enumerate(minutes):
        along = step % 4
        log.record_scan(
            [
                ap("Panaderia", bssid="aa:bb:cc:dd:ee:01", dbm=-40 - along * 15 + drift),
                ap("Kiosco", bssid="aa:bb:cc:dd:ee:02", dbm=-85 + along * 15 + drift),
            ],
            "wlan0",
        )
    nb = tmp_path / f"libreta-{day}.txt"
    nb.write_text(
        "17:00 Alfa @ -34.9000, -56.2000\n17:05 Bravo @ -34.9000, -56.1980\n"
        + ("17:10 Alfa @ -34.9000, -56.2000\n" if there_and_back else "")
    )
    return log.path, nb


def test_a_map_of_two_outings_finds_one_of_them_from_the_other(tmp_path, monkeypatch):
    # The honest test of the whole thing: hold out everything one outing left
    # behind, and see whether the other outing can still say where you were.
    mapa = tmp_path / "mapa.jsonl"
    for day, drift in ((5, 0), (12, -3)):
        added, outing = add_to_map(mapa, *another_day(tmp_path, monkeypatch, day, drift))
        assert added == 4 and outing.startswith(f"2026-09-{day:02d}")

    fingerprints = read_map(mapa)
    assert len({one.outing for one in fingerprints}) == 2
    results = check_map(fingerprints, by_signal=True)
    assert len(results) == 8
    assert not any(held.abstained or held.wrong_stretch for held in results)

    # Every answer came from the other week's walk, since holding out one outing
    # here leaves only the other, so the report stops warning that the map is
    # recognising a walk rather than a place.
    assert not any(held.own_outing_only for held in results)
    report = format_map_check(
        fingerprints,
        check_map(fingerprints),
        results,
        check_map(fingerprints, sequence="tie"),
        check_map(fingerprints, sequence="path"),
        check_map(fingerprints, keep_pace=True),
        check_map(fingerprints, by_signal=True, calibrate=True),
    )
    assert "Map: 8 fingerprints, 2 walks over 1 stretch, 2 outings." in report
    assert "backed only by the outing" not in report
    assert "recognising a walk, not a place" not in report


def test_one_outing_alone_can_only_recognise_itself(tmp_path, monkeypatch):
    # The same street, walked twice on one afternoon rather than on two days.
    # There is something to hold out, it is found, and the number is worthless:
    # the map is matching that walk against itself, and says so.
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, *another_day(tmp_path, monkeypatch, 5, there_and_back=True))
    fingerprints = read_map(mapa)
    results = check_map(fingerprints)
    answered = [held for held in results if not held.abstained]
    assert answered and all(held.own_outing_only for held in answered)
    report = format_map_check(
        fingerprints,
        results,
        check_map(fingerprints, by_signal=True),
        check_map(fingerprints, sequence="tie"),
        check_map(fingerprints, sequence="path"),
        check_map(fingerprints, keep_pace=True),
        check_map(fingerprints, by_signal=True, calibrate=True),
    )
    assert "1 outing." in report and "recognising a walk, not a place" in report


def test_the_score_belongs_to_the_street_that_won():
    # One scan of a street that lost can match better than any of the winner's
    # while the winner's look, the scans beside each other, is the better one:
    # a lucky reading is not a look until the scans beside it agree. Reporting
    # the global best beside the winner's name claims a match that street
    # never made.
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)

    def timed(fraction, *networks, walk, street, seconds):
        return mark(
            fraction, *networks, walk=walk, street=street, when=when + timedelta(seconds=seconds)
        )

    steady = [
        timed(
            0.2 + 0.1 * step,
            net("A"),
            net("B"),
            net("C"),
            net("W"),
            walk="steady#0",
            street=("Alfa", "Bravo"),
            seconds=5 * step,
        )
        for step in range(3)
    ]
    lucky = [
        timed(
            0.5,
            net("A"),
            net("B"),
            net("C"),
            walk="lucky#0",
            street=("Bravo", "Charlie"),
            seconds=0,
        ),
        timed(0.55, net("A"), net("X"), walk="lucky#0", street=("Bravo", "Charlie"), seconds=5),
        timed(0.6, net("A"), net("Y"), walk="lucky#0", street=("Bravo", "Charlie"), seconds=10),
    ]
    here = [*steady, *lucky]
    query = [net("A"), net("B"), net("C")]
    found = locate_scan(here, query)
    assert found is not None and not found.uncertain
    assert found.place.stretch == ("Alfa", "Bravo")  # the steady look beats the lucky reading
    steady_match = similarity({n.key: None for n in query}, steady[0], weights=key_weights(here))
    assert found.score == pytest.approx(steady_match) and found.score < 1.0  # not the other's 1.0
    assert found.place.fraction == pytest.approx(0.3)  # the middle of the look, not of the map


# --- one look per walk --------------------------------------------------------


def test_the_weights_say_how_rare_each_network_is_in_the_map():
    everywhere = [mark(f, net("A"), net("B")) for f in (0.2, 0.4, 0.6)]
    weights = key_weights([*everywhere, mark(0.8, net("A"), net("Z"))])
    assert weights(net("A").key) == pytest.approx(log(2))  # heard in all four, never nothing
    assert weights(net("B").key) == pytest.approx(log(1 + 4 / 3))
    assert weights(net("Z").key) == pytest.approx(log(5))  # heard in one
    assert weights("never heard") == pytest.approx(log(5))  # as one heard once


def test_sharing_a_rare_network_is_worth_more_than_sharing_a_common_one():
    # A is heard in every fingerprint of the map, B and C in one each. Two
    # scans that each share one network with the first fingerprint are alike
    # without the weights, a third each. With them, the one sharing the rare
    # network is the better match, and sharing only the common one is worse.
    here = [mark(0.2, net("A"), net("B")), mark(0.8, net("A"), net("C")), mark(0.5, net("A"))]
    weights = key_weights(here)
    common = {net("A").key: None, net("C").key: None}
    rare = {net("B").key: None, net("C").key: None}
    assert similarity(common, here[0]) == similarity(rare, here[0]) == pytest.approx(1 / 3)
    assert similarity(common, here[0], weights=weights) == pytest.approx(0.2)
    assert similarity(rare, here[0], weights=weights) == pytest.approx(0.4)
    # And with every weight the same, the map of one fingerprint, it is the plain Jaccard.
    alone = mark(0.5, net("A"), net("B"), net("C"))
    query = {net("A").key: None, net("Z").key: None}
    assert similarity(query, alone, weights=key_weights([alone])) == similarity(query, alone)


def test_weighing_every_network_alike_is_the_matching_before_the_weights():
    # A scan hearing A and C shares the commoner network with Alfa-Bravo and
    # the rare one with Charlie-Delta. Weighed by rarity that is Charlie-Delta
    # and no tie; counted alike it is a third each and a tie, the answer the
    # plain Jaccard gave, kept so that a real map can measure the weights.
    here = [
        mark(0.2, net("A"), net("B"), walk="one#0", street=("Alfa", "Bravo")),
        mark(0.5, net("B"), net("C"), walk="two#0", street=("Charlie", "Delta")),
        mark(0.5, net("A"), net("D"), net("E"), walk="three#0", street=("Echo", "Foxtrot")),
    ]
    scan = [net("A"), net("C")]
    weighed = locate_scan(here, scan)
    assert weighed is not None and not weighed.uncertain
    assert weighed.place.stretch == ("Charlie", "Delta")
    alike = locate_scan(here, scan, by_rarity=False)
    assert alike is not None and alike.uncertain and alike.alternative is not None
    assert alike.score == pytest.approx(1 / 3)
    assert {alike.place.stretch, alike.alternative.stretch} == {
        ("Alfa", "Bravo"),
        ("Charlie", "Delta"),
    }
    # And the same either way the run is asked, and through the check.
    for sequence in ("tie", "path"):
        run = locate_sequence(here, [scan, scan], sequence, by_rarity=False)
        assert run is not None and run.uncertain
        (followed,) = follow(here, [scan], sequence, by_rarity=False)
        assert followed is not None and followed.uncertain
    assert len(check_map(here, by_rarity=False)) == 3


def test_a_walk_speaks_once_however_often_it_scanned():
    # Five scans of one slow pass down Charlie-Delta, each a fair match, against
    # one scan of another outing on Alfa-Bravo that matches outright. Counted
    # one by one the five filled every seat and outvoted the one. A walk is one
    # look, whoever walked slowest.
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)
    slow = [
        mark(
            0.1 * step,
            net("A"),
            net("B"),
            net("D"),
            walk="slow#0",
            street=("Charlie", "Delta"),
            when=when + timedelta(seconds=5 * step),
        )
        for step in range(5)
    ]
    quick = mark(0.5, net("A"), net("B"), net("C"), walk="quick#0")
    found = locate_scan([*slow, quick], [net("A"), net("B"), net("C")])
    assert found is not None and not found.uncertain and found.matches == 1
    assert found.place.stretch == ("Alfa", "Bravo")


def test_a_stretch_walked_twice_is_not_counted_twice():
    # At a mark the two stretches match about alike, and the one walked twice
    # won there on its walks added up, whichever side of the mark the scan was
    # taken on. A stretch is judged by its best look.
    twice = [
        mark(0.05, net("A"), net("B"), net("C"), walk="lunes#1", street=("Bravo", "Charlie")),
        mark(0.05, net("A"), net("B"), net("C"), walk="martes#1", street=("Bravo", "Charlie")),
    ]
    once = mark(0.95, net("A"), net("B"), net("C"), net("E"), walk="lunes#0")
    found = locate_scan([*twice, once], [net("A"), net("B"), net("C"), net("E")])
    assert found is not None and not found.uncertain and found.matches == 1
    assert found.place.stretch == ("Alfa", "Bravo")


def test_a_walk_that_scanned_rarely_gets_a_look_of_one_scan():
    # Half a minute between scans: none is within reach of another, each is a
    # look by itself, and the best of them stands with no penalty for the pace.
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)
    rare = [
        mark(0.2, net("A"), net("Z"), walk="rare#0", when=when),
        mark(0.5, net("A"), net("B"), walk="rare#0", when=when + timedelta(seconds=30)),
        mark(0.8, net("A"), net("Y"), walk="rare#0", when=when + timedelta(seconds=60)),
    ]
    found = locate_scan(rare, [net("A"), net("B")])
    assert found is not None and found.score == 1.0 and found.matches == 1
    assert found.place.fraction == pytest.approx(0.5)


@pytest.mark.parametrize("first", [True, False], ids=["before", "after"])
def test_what_has_nothing_in_common_with_a_scan_has_no_say_in_where_it_is(first):
    # Two notebooks of one walk, put together, that have some scans each of one time down a block,
    # and one of them has no coordinates. Those with them weighed nought between them all, which is
    # what the coordinates of the answer were divided by.
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)
    one, other = when, when + timedelta(seconds=5)
    there = mark(0.9, net("Z"), walk="paseo#1", when=one if first else other)
    there = replace(there, place=replace(there.place, lat=-34.9, lon=-56.2))
    near = mark(0.1, net("A"), walk="paseo#1", when=other if first else one)
    (look,) = fingerprint.looks_at([there, near], [net("A")], floor=0.1)
    assert len(look.scans) == 2
    found = locate_scan([there, near], [net("A")], floor=0.1)
    assert found is not None and found.place.coordinates is None and found.place.fraction == 0.1


def test_a_similarity_is_not_a_share_of_the_evidence():
    # Two stretches matching 86% and 69% are not a 56/44 split. A tenth of
    # similarity is three to one, so that is better than 6 to 1 and no tie,
    # while 86% against 83% is one.
    def candidate(weight):
        return Candidate(Place("Alfa", "Bravo", 0.5), 0.0, weight, weight, 1, None, (), None)

    clear = [candidate(0.86), candidate(0.69)]
    assert _shares(clear)[0] == pytest.approx(3**1.7 / (3**1.7 + 1))
    assert not _tied(clear)
    assert _tied([candidate(0.86), candidate(0.83)])
    assert not _tied([candidate(0.86)])


def test_a_map_that_cannot_be_read_is_not_an_empty_map(tmp_path):
    # "Not on the map" is a sentence about the street. A map that exists and
    # cannot be opened has to say something about the file instead.
    missing = tmp_path / "todavia-no.jsonl"
    assert read_map(missing) == []
    locked = tmp_path / "mapa"
    locked.mkdir()  # a directory where a file was expected
    with pytest.raises(OSError):
        read_map(locked)


def test_two_cycles_in_the_same_second_are_two_fingerprints():
    # The log keeps time to the second, so two cycles can share one. Grouping
    # the placed scans on the timestamp again, after merged_scans has already
    # grouped them on the cycle, makes the second place vanish and transplants
    # its networks onto the first. The same mistake cycle was introduced to
    # end, one layer downstream.
    when = datetime(2026, 9, 5, 20, 0, 0, tzinfo=TZ)
    here, there = (
        Waypoint(datetime(2026, 9, 5, 20, minute, tzinfo=TZ), name, -34.9, -56.2)
        for minute, name in ((0, "A"), (10, "B"))
    )
    placed = [
        PlacedScan(
            LogRecord("scan", when, cycle=cycle, networks=[net(name)]),
            Position(here, there, fraction),
        )
        for cycle, fraction, name in ((1, 0.1, "A"), (2, 0.2, "B"))
    ]
    prints = fingerprints_from(Reconciliation([here, there], [], placed, 0, 0, []), "paseo")
    assert len(prints) == 2
    assert [one.place.fraction for one in prints] == [0.1, 0.2]
    assert [sorted(one.keys) for one in prints] == [[net("A").key], [net("B").key]]


def test_a_card_that_refuses_does_not_stop_the_others(monkeypatch):
    # The scan loop tolerates this while walking, so a map can be built on
    # wlan1 while wlan0 fails. Refusing to look yourself up with the same two
    # cards, because wlan0 happens to be asked first, would be strange.
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda card: None)

    def scan(interface=None, fresh=False, frequencies=None):
        if interface == "wlan0":
            raise RuntimeError("daemon refused")
        return WifiScan([ap("Casa")], frozenset({2412}))

    monkeypatch.setattr(ifpeek, "wifi_scan", scan)
    # And what the look swept is what wlan1 swept: wlan0 swept nothing of it.
    heard = scan_now(["wlan0", "wlan1"])
    assert [one.ssid for one in heard.networks] == ["Casa"] and heard.swept == {2412}
    with pytest.raises(RadioBlocked, match="wlan0: daemon refused"):
        scan_now(["wlan0"])


def test_a_card_the_daemon_does_not_have_is_no_part_of_the_look(monkeypatch):
    # It was answered, up to ifpeek 1.7.2, as a scan that heard nothing. Taken at its word,
    # the card was one that looked and saw an empty street, and a look with that card alone
    # was a place with no Wi-Fi.
    views = {"wlan0": WifiScan([], None), "wlan1": WifiScan([ap("Casa")], frozenset({2412}))}

    def wifi_scan(interface=None, fresh=False, frequencies=None):
        if interface not in views:
            raise ifpeek.NoWifiInterface("iwd", interface)
        return views[interface]

    monkeypatch.setattr(ifpeek, "interface_rfkill", lambda card: None)
    monkeypatch.setattr(ifpeek, "wifi_scan", wifi_scan)
    with pytest.raises(RadioBlocked, match="wlan9: iwd has no such interface to scan with"):
        scan_now("wlan9")
    heard = scan_now(["wlan9", "wlan1"])
    assert [one.ssid for one in heard.networks] == ["Casa"] and heard.swept == {2412}
    # And a card that is there and hears nothing has looked: an empty street is a look.
    nothing = scan_now("wlan0")
    assert nothing.networks == [] and nothing.swept is None


def test_an_unreadable_radio_switch_does_not_stop_the_other_cards(monkeypatch, capsys):
    # Not being able to read the switch is not the switch being off, and it is
    # certainly no reason to stop asking the rest. The scan loop settled this
    # the same way.
    def switch(card):
        if card == "wlan0":
            raise RuntimeError("sysfs vanished")
        return None

    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", switch)
    monkeypatch.setattr(
        ifpeek,
        "wifi_scan",
        lambda interface=None, fresh=False, frequencies=None: WifiScan([ap("Casa")], None),
    )
    assert [one.ssid for one in scan_now(["wlan0", "wlan1"]).networks] == ["Casa"]
    assert "Could not read the radio switch of wlan0" in capsys.readouterr().out


def test_a_map_line_with_a_number_that_is_not_one_is_refused(tmp_path):
    # A map gets copied about, merged and hand-edited, and JSON carries a string
    # where a latitude belongs without complaining. Found later it is a
    # TypeError from inside an average that had no reason to doubt its input.
    path = tmp_path / "mapa.jsonl"
    path.write_text(
        '{"from": "A", "to": "B", "fraction": 0.5, "lat": "oops", "lon": -56.2, "networks": []}\n'
        '{"from": "A", "to": "B", "fraction": "medio", "networks": []}\n'
        '{"from": "A", "to": "B", "fraction": 7, "networks": []}\n'
        '{"from": "A", "to": "B", "fraction": NaN, "networks": []}\n'
        '{"from": "A", "to": "B", "fraction": 0.5, "lat": NaN, "lon": -56.2, "networks": []}\n'
        '{"from": "A", "to": "B", "fraction": 0.5, "lat": 999, "lon": -56.2, "networks": []}\n'
        '{"from": "A", "to": "B", "fraction": 0.5, "length_m": "largo", "networks": []}\n'
    )
    kept = read_map(path)
    assert len(kept) == 3  # the first, the one whose lat is out of range, and the length_m one
    assert all(one.place.coordinates is None for one in kept)  # half a coordinate is not one
    assert all(one.place.length_m is None for one in kept)


def test_a_network_whose_signal_is_not_a_number_loses_its_signal(tmp_path):
    path = tmp_path / "mapa.jsonl"
    path.write_text(
        '{"from": "A", "to": "B", "fraction": 0.5, "networks": '
        '[{"ssid": "x", "bssid": "aa", "signal_dbm": "fuerte"}]}\n'
    )
    (only,) = read_map(path)
    assert only.networks[0].signal_dbm is None and not only.networks[0].has_signal


def test_two_places_that_share_a_pair_of_names_are_not_averaged_into_one():
    # A stretch is identified by its crossing names, and names are only unique
    # if somebody kept them so, which a map fed one outing at a time cannot
    # check. The middle of Montevideo and Salto is a field.
    here = [
        Fingerprint(
            Place("A", "B", 0.5, -34.90, -56.20, 100.0), (net("A"), net("B")), "uno", "u#0"
        ),
        Fingerprint(
            Place("A", "B", 0.5, -31.40, -57.90, 100.0), (net("A"), net("B")), "dos", "d#0"
        ),
    ]
    found = locate_scan(here, [net("A"), net("B")])
    assert found is not None and found.scattered
    assert found.place.coordinates is None  # the made-up point does not come out of here
    assert found.scattered_m == pytest.approx(420_000, rel=0.1)
    report = format_location(found, "mapa.jsonl")
    assert "420 km apart" in report and "have to be unique across a map" in report


def test_fingerprints_of_one_block_are_not_taken_for_two_places():
    here = [
        Fingerprint(Place("A", "B", f, -34.90, lon, 200.0), (net("A"),), "uno", "u#0")
        for f, lon in ((0.2, -56.200000), (0.8, -56.197811))
    ]
    found = locate_scan(here, [net("A")])
    assert found is not None and not found.scattered
    assert found.place.coordinates is not None


def test_two_walks_that_began_in_the_same_second_are_two_outings(tmp_path, monkeypatch):
    # The clock has one second of resolution, and two walks can begin inside
    # one. Named by the clock alone they were one outing: the map refused the
    # second as already added, and check_map held them out together and called
    # a walk it had never seen a place it knew. So the loop writes down which
    # walk a scan belongs to, the way it already writes down which cycle.
    when = "2026-09-05T17:05:00-03:00"
    notebook = "17:00 Alfa\n17:10 Bravo\n"
    casa, nb_a = walk_log(
        tmp_path / "a", monkeypatch, [(when, [ap("Casa")])], notebook, outing="3f9a2b10"
    )
    bar, nb_b = walk_log(
        tmp_path / "b", monkeypatch, [(when, [ap("Bar")])], notebook, outing="c41d77e2"
    )
    assert outing_name(reconcile(casa, nb_a, by_movement=False)) == f"{when}/3f9a2b10"
    assert outing_name(reconcile(bar, nb_b, by_movement=False)) == f"{when}/c41d77e2"

    mapa = tmp_path / "mapa.jsonl"
    assert add_to_map(mapa, casa, nb_a)[0] == 1
    assert add_to_map(mapa, bar, nb_b)[0] == 1
    assert add_to_map(mapa, casa, nb_a)[0] == 0  # the same one is still the same one
    assert sorted(n.ssid for one in read_map(mapa) for n in one.networks) == ["Bar", "Casa"]


def test_an_outing_added_again_after_its_first_crossing_moved_is_not_added_twice(
    tmp_path, monkeypatch
):
    # The name begins with when the first placed scan was taken, and that is
    # the notebook's doing. Move the first crossing past one scan and the same
    # walk had another name: the map took it a second time, every fingerprint
    # doubled, and check_map held each copy out against the other. It is the
    # same walk at the same moments, whatever it was called when it went in.
    scans = [(f"2026-09-05T17:05:{second:02d}-03:00", [ap("Casa")]) for second in (0, 5, 10, 15)]
    log, nb = walk_log(tmp_path, monkeypatch, scans, "17:00 Alfa\n17:10 Bravo\n", outing="3f9a2b10")
    mapa = tmp_path / "mapa.jsonl"
    # Something else already there, with no outing to its name, in nobody's way.
    write_map(mapa, [Fingerprint(Place("Yi", "Zabala", 0.5), (net("Z"),))])
    first = "2026-09-05T17:05:00-03:00/3f9a2b10"
    assert add_to_map(mapa, log, nb) == (4, first)

    nb.write_text("17:05:03 Alfa\n17:10 Bravo\n")
    moved = outing_name(reconcile(log, nb))
    assert moved == "2026-09-05T17:05:05-03:00/3f9a2b10" != first
    # Refused, and named as the map holds it.
    assert add_to_map(mapa, log, nb) == (0, first)
    assert [one.outing for one in read_map(mapa)] == ["", first, first, first, first]
    assert doubled_walks(read_map(mapa)) == []


def test_two_notebooks_for_two_parts_of_one_walk_both_go_onto_the_map(tmp_path, monkeypatch):
    # Walked two blocks, took a bus, walked two more: one run of the loop, one
    # token, and a notebook for each part, since a notebook has no way to say
    # "not on foot here". They share a walk and not a single scan, so neither
    # is the other one over again.
    scans = [(f"2026-09-05T17:{minute}:00-03:00", [ap("Casa")]) for minute in ("05", "25")]
    log, nb = walk_log(tmp_path, monkeypatch, scans, "17:00 Alfa\n17:10 Bravo\n", outing="3f9a2b10")
    mapa = tmp_path / "mapa.jsonl"
    assert add_to_map(mapa, log, nb) == (1, "2026-09-05T17:05:00-03:00/3f9a2b10")
    nb.write_text("17:20 Charlie\n17:30 Delta\n")
    assert add_to_map(mapa, log, nb) == (1, "2026-09-05T17:25:00-03:00/3f9a2b10")
    assert add_to_map(mapa, log, nb) == (0, "2026-09-05T17:25:00-03:00/3f9a2b10")
    assert len(read_map(mapa)) == 2 and doubled_walks(read_map(mapa)) == []


def test_the_token_is_what_the_walk_wrote_and_the_date_is_not_part_of_it():
    assert outing_token("2026-09-05T17:05:00-03:00/3f9a2b10") == "3f9a2b10"
    assert outing_token("2026-09-05T17:05:00-03:00") == ""  # a log from before the token
    assert outing_token("2026-09-05T17:05:00-03:00/a/b") == "a/b"  # the date holds no slash
    assert outing_token("") == ""


def test_the_same_scan_is_refused_under_the_lock_too_whatever_its_outing_is_called(tmp_path):
    # The second asking, the one that cannot go stale: `add_to_map` asks before
    # it takes the lock, and another run may have put the outing on by then.
    mapa = tmp_path / "mapa.jsonl"
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)

    def scan(name, moment, heard="A"):
        return Fingerprint(Place("A", "B", 0.5), (net(heard),), name, f"{name}#0", moment)

    assert write_map(mapa, [scan("lunes/3f9a2b10", when)], unless_outing="lunes/3f9a2b10") == 1
    assert write_map(mapa, [scan("martes/3f9a2b10", when)], unless_outing="martes/3f9a2b10") == 0
    # And another of that second is not that one: what tells two with no cycle is what they heard.
    other = scan("jueves/3f9a2b10", when, "B")
    assert write_map(mapa, [other], unless_outing="jueves/3f9a2b10") == 1
    later = when + timedelta(minutes=20)
    assert write_map(mapa, [scan("martes/3f9a2b10", later)], unless_outing="martes/3f9a2b10") == 1
    # Another walk at the very same second is another walk.
    assert write_map(mapa, [scan("lunes/c41d77e2", when)], unless_outing="lunes/c41d77e2") == 1
    assert len(read_map(mapa)) == 4


def test_two_scans_of_one_second_are_the_same_two_in_every_placing_of_the_walk():
    when = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)

    def scan(heard, cycle=None, moment=when, channel=2412):
        networks = tuple(replace(net(one), frequency=channel) for one in heard)
        return Fingerprint(Place("A", "B", 0.5), networks, "x", time=moment, cycle=cycle)

    def which(*placings):
        return [sorted(at for _, at in scans) for scans in told_apart(placings)]

    first, second = scan("A", 1), scan("B", 2)
    assert which([first, second], [second], [scan("B")], [scan("C")]) == [[0, 1], [1], [1], [2]]
    # One that heard a part of what another did is that one in a map from before 0.7.0, which had
    # no more of some, and no channel of any. One that says a channel has all that it heard, and
    # one that heard nothing is a part of whatever another did.
    for more in (scan("BC", 2), scan("BC")):
        for less, same in ((scan("B", channel=None), True), (scan("B"), False), (scan(""), False)):
            assert which([more], [less])[1] == which([less], [more])[1] == [0 if same else 1]
    assert which([scan("BC", channel=None)], [scan("B")]) == [[0], [1]]
    assert which([scan("")], [scan("")]) == [[0], [0]]
    # Two that heard the same are two, each of them one of the others, where those have cycles.
    # Where the first to be asked have none, or there is one of them, there is nothing to say so.
    twice, numbered = [scan("A"), scan("A")], [scan("A", 1), scan("A", 2)]
    assert which(numbered, twice) == which(numbered, numbered) == [[0, 1], [0, 1]]
    assert which(twice, numbered) == [[0], [0]] and which(twice[:1], numbered) == [[0], [0]]
    # One that does not say when it was is none of them, and each is given with its scan.
    assert told_apart([[first, scan("A", moment=None)]]) == [{(when, 0): [first]}]


def test_a_map_that_holds_one_walk_twice_is_told_so_by_the_check():
    # What the map was left with by an outing added again under a second name:
    # the same scans twice. Which placing is right is not something the map knows,
    # and the report says it, and what can be done about it, rather than measuring
    # each copy against the other and calling that a result.
    start = datetime(2026, 9, 5, 17, 5, tzinfo=TZ)

    def copy(name, shift=0.0):
        return [
            Fingerprint(
                Place("Alfa", "Bravo", 0.2 * step + shift, None, None, 100.0),
                (net("A"), net("B")),
                name,
                f"{name}#0",
                start + timedelta(seconds=5 * step),
            )
            for step in range(4)
        ]

    once, again = "2026-09-05T17:05:00-03:00/3f9a2b10", "2026-09-05T17:05:05-03:00/3f9a2b10"
    doubled = [*copy(once), *copy(again, 0.01)[1:]]
    assert doubled_walks(doubled) == [(once, again)]
    report = format_map_check(
        doubled,
        check_map(doubled),
        check_map(doubled, by_signal=True),
        check_map(doubled, sequence="tie"),
        check_map(doubled, sequence="path"),
        check_map(doubled, keep_pace=True),
        check_map(doubled, by_signal=True, calibrate=True),
    )
    assert "One walk is in this map more than once, the same scans each time:" in report
    assert f"    {once}\n    {again}\n  Its notebook changed after it was added" in report
    assert "--map-add LOG NOTEBOOK --replace, with the" in report and "--map-merge" in report

    # Two maps put together with cat, where both have the walk: under one name, and then the
    # source of each scan tells the copies apart, or its cycle where they are placed alike.
    def of(source, cycles=True):
        return [
            replace(one, source=source, cycle=at if cycles else None)
            for at, one in enumerate(copy(once), 1)
        ]

    assert doubled_walks([*of("a" * 16), *of("b" * 16)]) == [(once, once)]
    assert doubled_walks([*of("a" * 16), *of("a" * 16), *of("b" * 16)]) == [(once, once, once)]
    assert doubled_walks([*of("a" * 16), *of("a" * 16)]) == [(once, once)]
    # Two scans of one second, which old maps do not number, are not one scan twice.
    assert doubled_walks([*of("", False), *of("", False)]) == []
    mine, theirs = ([replace(one, time=start) for one in of(name * 16)] for name in "ab")
    assert doubled_walks(mine) == []
    # Nor are the ones that each of two placings has of a second, but for the one of both.
    assert doubled_walks([*mine[:2], *theirs[2:]]) == []
    assert doubled_walks([*mine[:2], *theirs[1:]]) == [(once, once)]

    # Two outings on two days, and two parts of one walk, are neither of them that.
    other = "2026-09-12T17:05:00-03:00/c41d77e2"
    apart = [*copy(once), *copy(other)]
    assert doubled_walks(apart) == []
    parts = [*copy(once)[:2], *copy(again)[2:]]
    assert doubled_walks(parts) == []
    # A fingerprint with no time is nothing to go by, nor is what an old map calls a walk
    # that wrote no name when nothing tells its scans apart.
    assert doubled_walks([replace(one, time=None) for one in doubled]) == []
    assert doubled_walks([replace(one, outing="lunes") for one in doubled]) == []
    report = format_map_check(
        apart,
        check_map(apart),
        check_map(apart, by_signal=True),
        check_map(apart, sequence="tie"),
        check_map(apart, sequence="path"),
        check_map(apart, keep_pace=True),
        check_map(apart, by_signal=True, calibrate=True),
    )
    assert "more than once" not in report


def test_a_log_written_before_the_token_existed_is_still_named_by_its_clock(tmp_path, monkeypatch):
    # The same fallback merged_scans keeps for a log written before `cycle`: the
    # walk says who it is when it can, and the clock names it when it cannot.
    log, nb = walk_log(
        tmp_path,
        monkeypatch,
        [("2026-09-05T17:05:00-03:00", [ap("Casa")])],
        "17:00 Alfa\n17:10 Bravo\n",
    )
    assert outing_name(reconcile(log, nb, by_movement=False)) == "2026-09-05T17:05:00-03:00"


def test_two_anonymous_networks_are_not_a_perfect_match(monkeypatch):
    # Both sides have nothing to identify their network by, both come out as the
    # empty key, and the two empty keys agreed completely: a fresh scan of one
    # anonymous router scored 100% against a remembered, different one and the
    # map answered with a place. A coincidence of absence is not evidence.
    def hidden(freq):
        return SeenNetwork(
            ssid="", bssid=None, security=None, frequency=freq, signal_dbm=-50, signal_percent=None
        )

    remembered = Fingerprint(Place("Alfa", "Bravo", 0.5), (hidden(2412),), "vieja", "vieja#0")
    assert remembered.keys == set()
    assert similarity({"": -50.0}, remembered) == 0.0
    assert locate_scan([remembered], [hidden(5180)]) is None


def test_a_card_that_hears_two_anonymous_networks_reports_both(monkeypatch):
    # One empty key cannot stand for every anonymous network two cards heard
    # between them, so they are kept whole instead of folded onto each other.
    monkeypatch.setattr(ifpeek, "get_wifi_interfaces", lambda: ["wlan0", "wlan1"])
    monkeypatch.setattr(fingerprint.ifpeek, "interface_rfkill", lambda card: None)

    def scan(interface=None, fresh=False, frequencies=None):
        heard = AccessPoint(
            ssid="",
            bssid=None,
            security=None,
            frequency=2412 if interface == "wlan0" else 5180,
            signal_dbm=-50,
            signal_percent=None,
            connected=False,
        )
        return WifiScan([heard], None)

    monkeypatch.setattr(fingerprint.ifpeek, "wifi_scan", scan)
    found = scan_now().networks
    assert sorted(n.frequency for n in found) == [2412, 5180]


def test_locating_from_a_log_reads_the_last_walk_in_it(tmp_path):
    # A file can hold several walks, and the last one may have nothing usable in
    # it: a radio blocked for its whole length writes scan_failed and no scans.
    # Read across the file, that answered with where you were last week.
    log = tmp_path / "walk.jsonl"
    log.write_text(
        json.dumps(
            {
                "time": "2026-09-17T17:00:00-03:00",
                "event": "scan",
                "cycle": 1,
                "outing": "vieja111",
                "networks": [{"ssid": "Old place", "bssid": "aa:bb:cc:dd:ee:01"}],
            }
        )
        + "\n"
        + json.dumps(
            {
                "time": "2026-09-18T18:00:00-03:00",
                "event": "scan_failed",
                "outing": "nueva222",
                "reason": "radio soft blocked (rfkill)",
            }
        )
        + "\n"
    )
    with pytest.raises(NotebookError, match="no timestamped scans found"):
        scans_from_log(log)
    assert [n.ssid for n in scans_from_log(log, "vieja111")[-1]] == ["Old place"]


def test_a_match_too_weak_to_be_evidence_cannot_win_by_turning_up_four_times(tmp_path):
    # Two rules that are each right on their own. Some match has to clear the
    # floor, and the street is decided by the evidence for it added up. Together
    # they let four readings that were individually below the floor outvote the
    # one that cleared it, and the answer came back naming the losers' street,
    # scored by the best of them: "you are here, best similarity 11%", under a floor
    # of 15%. Not knowing has to survive being outnumbered.
    def net(name):
        return SeenNetwork(
            ssid=name,
            bssid=f"aa:bb:cc:dd:ee:{ord(name[0]):02x}",
            security=None,
            frequency=2412,
            signal_dbm=-50,
            signal_percent=None,
        )

    query = [net(n) for n in "PQRSTU"]
    over = Fingerprint(Place("Bravo", "Charlie", 0.5), (net("P"),), "o1", "o1#0")
    under = [
        Fingerprint(
            Place("Alfa", "Bravo", 0.5),
            (net("Q"), net("V"), net("W"), net("X")),
            "o2",
            f"o2#{index}",
        )
        for index in range(4)
    ]
    found = locate_scan([over, *under], query, floor=0.15)
    assert found is not None
    assert found.score >= 0.15
    assert found.place.stretch == ("Bravo", "Charlie")

    # And with nothing over the floor at all, the answer is still no answer.
    assert locate_scan(under, query, floor=0.15) is None


def test_a_map_takes_a_whole_outing_or_none_of_it(tmp_path, monkeypatch):
    # `add_to_map` reads a map holding any of an outing's fingerprints as
    # holding the outing, so an append that stopped half way left a walk a third
    # of the way in that the same command could never finish: run again, it
    # found the outing already there and added nothing.
    mapa = tmp_path / "mapa.jsonl"
    prints = [
        Fingerprint(Place("Alfa", "Bravo", index / 3), (net("A"),), "deadbeef", f"deadbeef#{index}")
        for index in range(3)
    ]
    assert write_map(mapa, prints[:1]) == 1  # an earlier outing, already in the map

    calls = {"n": 0}
    real = json.dumps

    def flaky(obj, **kwargs):
        calls["n"] += 1
        if calls["n"] > 1:
            raise OSError("disk full")
        return real(obj, **kwargs)

    monkeypatch.setattr(json, "dumps", flaky)
    with pytest.raises(OSError, match="disk full"):
        write_map(mapa, prints)
    monkeypatch.undo()
    assert len(mapa.read_text(encoding="utf-8").splitlines()) == 1  # nothing half done
    assert write_map(mapa, prints) == 3  # and it can be tried again


def test_a_map_written_to_with_nothing_is_left_alone(tmp_path):
    mapa = tmp_path / "mapa.jsonl"
    assert write_map(mapa, []) == 0
    assert not mapa.exists()


def test_a_map_whose_last_line_lost_its_newline_does_not_swallow_the_next(tmp_path):
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, [Fingerprint(Place("Alfa", "Bravo", 0.5), (net("A"),), "o1", "o1#0")])
    mapa.write_text(mapa.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
    write_map(mapa, [Fingerprint(Place("Alfa", "Bravo", 0.6), (net("B"),), "o2", "o2#0")])
    assert len(read_map(mapa)) == 2


def test_the_map_keeps_the_permissions_it_had(tmp_path):
    # The atomic write fixed a transaction and broke an inode: a file written
    # beside the map is born with whatever the umask says, so moving it into
    # place reopened a map somebody had deliberately shut. This one holds the
    # names and hardware addresses of the neighbours' routers, keyed to the
    # corners they sit near, so who can read it is not a detail.
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, [Fingerprint(Place("A", "B", 0.5), (net("A"),), "o1", "o1#0")])
    assert stat.S_IMODE(mapa.stat().st_mode) == 0o600  # and a new one is born shut

    mapa.chmod(0o640)
    write_map(mapa, [Fingerprint(Place("A", "B", 0.6), (net("B"),), "o2", "o2#0")])
    assert stat.S_IMODE(mapa.stat().st_mode) == 0o640
    assert not (tmp_path / "mapa.jsonl.new").exists()


def test_a_bssid_is_the_same_access_point_in_either_case(tmp_path):
    # Hexadecimal written out has two spellings of every letter, and identity
    # here is one string compared to another. A map holding AA:BB:... and a scan
    # reporting aa:bb:... are one access point, and scored nothing in common.
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_text(
        json.dumps(
            {
                "from": "Alfa",
                "to": "Bravo",
                "fraction": 0.5,
                "networks": [{"ssid": "Casa", "bssid": "AA:BB:CC:DD:EE:FF", "signal_dbm": -50}],
            }
        )
        + "\n"
    )
    (remembered,) = read_map(mapa)
    assert remembered.keys == {"aa:bb:cc:dd:ee:ff"}

    fresh = SeenNetwork(
        ssid="Casa",
        bssid="aa:bb:cc:dd:ee:ff",
        security=None,
        frequency=2412,
        signal_dbm=-50,
        signal_percent=None,
    )
    assert similarity({fresh.key: fresh.strength}, remembered) == 1.0
    assert locate_scan([remembered], [fresh]) is not None


def test_a_map_can_be_counted_without_being_checked(tmp_path):
    # `format_map_check` answers a one-walk map with a sentence saying there is
    # nothing to hold out, and never reaches the line with the numbers on it.
    # Somebody looking at a new map wants those numbers most of all.
    walks = two_walks()
    counted = map_summary(walks)
    assert counted.fingerprints == 2
    assert counted.walks == 2 and counted.stretches == 1
    assert counted.outings == ("paseo",)
    assert counted.describe() == "Map: 2 fingerprints, 2 walks over 1 stretch, 1 outing."
    assert counted.describe() in format_map_check(
        walks,
        check_map(walks),
        check_map(walks, True),
        check_map(walks, sequence="tie"),
        check_map(walks, sequence="path"),
        check_map(walks, keep_pace=True),
        check_map(walks, by_signal=True, calibrate=True),
    )

    assert map_summary([]) == MapSummary(0, 0, 0, ())


def test_a_map_that_is_a_link_is_the_file_it_leads_to(tmp_path):
    # A map in a folder that is synchronised, called from where maps go. The walk went into a
    # file in the place of the link, and the map in the folder never had it.
    folder = tmp_path / "sincronizada"
    folder.mkdir()
    link, mapa = tmp_path / "mapa.jsonl", folder / "barrio.jsonl"
    link.symlink_to(mapa)
    for walks in (1, 2):  # and the first time there is none there yet
        assert write_map(link, [Fingerprint(Place("A", "B", 0.5), ())]) == 1
        assert link.is_symlink() and len(read_map(mapa)) == walks
    # One lock for both names, or two runs would each hold their own.
    assert sorted(one.name for one in tmp_path.iterdir()) == ["mapa.jsonl", "sincronizada"]
    assert sorted(one.name for one in folder.iterdir()) == ["barrio.jsonl", "barrio.jsonl.lock"]


def test_the_map_is_never_written_through_a_link_somebody_left_waiting(tmp_path):
    # The temporary was named after the map, so anybody who could write in that
    # directory could leave a symlink under the name it was about to use. The
    # next outing poured the map through the link into whatever it pointed at,
    # and then left the map itself as that link.
    victim = tmp_path / "victim.txt"
    victim.write_text("something somebody cares about\n")
    mapa = tmp_path / "mapa.jsonl"
    (tmp_path / "mapa.jsonl.new").symlink_to(victim)

    assert write_map(mapa, [Fingerprint(Place("A", "B", 0.5), (net("A"),), "o1", "o1#0")]) == 1
    assert victim.read_text() == "something somebody cares about\n"
    assert not mapa.is_symlink()
    assert len(read_map(mapa)) == 1


def test_a_map_that_could_not_be_moved_into_place_leaves_nothing_behind(tmp_path, monkeypatch):
    mapa = tmp_path / "mapa.jsonl"

    def refuse(source, target):
        raise OSError("cross-device link")

    monkeypatch.setattr(fingerprint.os, "replace", refuse)
    with pytest.raises(OSError, match="cross-device link"):
        write_map(mapa, [Fingerprint(Place("A", "B", 0.5), (net("A"),), "o1", "o1#0")])
    # The lock stays, which is what a lock is. Nothing half-written does.
    assert sorted(path.name for path in tmp_path.iterdir()) == ["mapa.jsonl.lock"]


def test_two_runs_adding_to_the_map_at_once_do_not_lose_one_of_them(tmp_path):
    # Adding an outing is a read, a change and a write. Two of those at once
    # both read the map as it was, both wrote their own outing onto that, and
    # the second to finish left the first one's walk nowhere: no error, no
    # warning, a map quietly missing an outing somebody walked.
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, [Fingerprint(Place("A", "B", 0.1), (net("A"),), "base", "base#0")])
    together = threading.Barrier(4)

    def add(token):
        together.wait()
        write_map(mapa, [Fingerprint(Place("A", "B", 0.5), (net("B"),), token, f"{token}#0")])

    hands = [threading.Thread(target=add, args=(token,)) for token in "WXYZ"]
    for hand in hands:
        hand.start()
    for hand in hands:
        hand.join()
    assert sorted({one.outing for one in read_map(mapa)}) == ["W", "X", "Y", "Z", "base"]


def test_one_outing_added_twice_at_once_still_goes_on_once(tmp_path):
    # The other half of the same window: both runs find the outing absent and
    # both put it on, and a doubled outing pulls every answer towards itself.
    mapa = tmp_path / "mapa.jsonl"
    together = threading.Barrier(2)

    def add():
        together.wait()
        write_map(
            mapa,
            [Fingerprint(Place("A", "B", 0.5), (net("A"),), "once", "once#0")],
            unless_outing="once",
        )

    hands = [threading.Thread(target=add) for _ in range(2)]
    for hand in hands:
        hand.start()
    for hand in hands:
        hand.join()
    assert len(read_map(mapa)) == 1


def test_the_rename_is_on_disk_and_not_only_the_file_it_renamed(tmp_path, monkeypatch):
    # The contents are flushed before the move. The move itself lives in the
    # directory, and until that is on disk too a power cut can leave the name
    # pointing at the file it used to.
    synced = []
    real = fingerprint.os.fsync

    def watched(handle):
        synced.append(os.fstat(handle).st_mode)
        return real(handle)

    monkeypatch.setattr(fingerprint.os, "fsync", watched)
    write_map(tmp_path / "mapa.jsonl", [Fingerprint(Place("A", "B", 0.5), (net("A"),), "o", "w")])
    assert len(synced) == 2
    assert stat.S_ISREG(synced[0]) and stat.S_ISDIR(synced[1])


# --- a walking pace -----------------------------------------------------------


def at(fraction, street=("Alfa", "Bravo"), length=100.0, spread=0.0, lat=None, lon=None):
    """An answer somewhere on a stretch, as locate_sequence would give it."""
    return fingerprint.Location(
        Place(street[0], street[1], fraction, lat, lon, length), 0.9, 1, spread
    )


def test_one_scan_that_jumps_moves_the_answer_only_part_of_the_way():
    # Walking at 1.3 m/s, a scan every second, and then one that lands thirty
    # metres ahead: the answer moves a third of the way, not thirty metres.
    pace = fingerprint.Pace({})
    walked = [pace.keep(at(0.1 + 0.013 * step), float(step)) for step in range(16)]
    assert all(one is not None for one in walked)
    before = walked[-1].place.fraction
    jumped = pace.keep(at(before + 0.013 + 0.30), 16.0)
    assert jumped is not None
    assert jumped.place.fraction - before < 0.15  # short of the jump
    assert jumped.place.fraction > before  # but moved towards it


def test_a_jump_the_scans_keep_saying_is_caught_up_with():
    pace = fingerprint.Pace({})
    for step in range(10):
        pace.keep(at(0.2), float(step))
    answers = [pace.keep(at(0.6), 10.0 + step) for step in range(40)]
    assert all(one is not None for one in answers)
    assert answers[0].place.fraction < 0.4
    # Within a few scans it has caught up, a speed built up carries it a few
    # metres past, and then it settles where the scans are.
    assert answers[4].place.fraction > 0.55
    assert answers[-1].place.fraction == pytest.approx(0.6, abs=0.01)


def test_the_answer_keeps_up_with_a_bicycle():
    # A scan a second, every one of them right, down a long block at 5 m/s,
    # which is twice what the speed is taken for at most. With what a walk was
    # allowed to speed up by until Enodia 0.12.0, the answer was over fifteen
    # metres behind by the end of it, and still falling back.
    def behind(**how):
        pace = fingerprint.Pace.of([], **how)
        kept = [pace.keep(at(0.025 * second, length=200.0), float(second)) for second in range(36)]
        assert kept[-1] is not None
        return (0.025 * 35 - kept[-1].place.fraction) * 200.0

    assert 0.0 < behind() < 7.0
    assert behind(acceleration_ms2=0.1) > 15.0


def test_the_speed_is_never_more_than_a_walk():
    pace = fingerprint.Pace({}, max_speed_ms=1.0)
    pace.keep(at(0.0), 0.0)
    for step in range(1, 30):
        pace.keep(at(1.0), float(step))
    assert pace.walking is not None and pace.walking.speed <= 1.0


def test_the_walk_carries_over_through_the_mark_two_stretches_share():
    # Alfa to Bravo, then Bravo to Charlie: the walk turns the corner at
    # Bravo, and the next stretch starts from where it was going.
    pace = fingerprint.Pace({})
    for step in range(5):
        pace.keep(at(0.6 + 0.08 * step), 5.0 * step)
    assert pace.walking is not None and pace.walking.speed > 0
    turned = pace.keep(at(0.1, street=("Bravo", "Charlie")), 25.0)
    assert turned is not None and turned.place.key == ("bravo", "charlie")
    assert pace.walking.speed > 0  # still going away from Bravo
    # The stretch drawn the other way round, Charlie to Bravo, the same corner.
    pace = fingerprint.Pace({})
    for step in range(5):
        pace.keep(at(0.6 + 0.08 * step), 5.0 * step)
    backwards = pace.keep(at(0.9, street=("Charlie", "Bravo")), 25.0)
    assert backwards is not None and pace.walking.speed < 0  # towards Charlie, down the measure
    # Leaving Alfa-Bravo by Alfa, onto Alfa-Delta, drawn from Alfa.
    pace = fingerprint.Pace({})
    for step in range(5):
        pace.keep(at(0.4 - 0.08 * step), 5.0 * step)
    assert pace.keep(at(0.1, street=("Alfa", "Delta")), 25.0) is not None
    assert pace.walking.speed > 0


def test_a_jump_elsewhere_an_unknown_length_or_a_long_gap_start_again_from_the_scan():
    pace = fingerprint.Pace({})
    pace.keep(at(0.1), 0.0)
    far = pace.keep(at(0.9, street=("Echo", "Foxtrot")), 5.0)
    assert far is not None and far.place.fraction == pytest.approx(0.9)
    later = pace.keep(at(0.1, street=("Echo", "Foxtrot")), 5.0 + fingerprint.PACE_RESET_S + 1)
    assert later is not None and later.place.fraction == pytest.approx(0.1)
    unmeasured = at(0.5, length=None)
    assert pace.keep(unmeasured, 40.0) is unmeasured and pace.walking is None
    # A stretch next door with no length of its own cannot take the walk over.
    pace.keep(at(0.9), 50.0)
    assert pace.walking is not None
    beside = pace.keep(at(0.3, street=("Bravo", "Charlie"), length=None), 55.0)
    assert beside is not None and beside.place.fraction == 0.3
    pace.keep(at(0.9), 60.0)
    pace.walking = fingerprint._Walking(
        Place("Alfa", "Bravo", 0.9, None, None, None), 90.0, 1.0, (1.0, 1.0, 0.0), 60.0
    )
    through = pace.keep(at(0.2, street=("Bravo", "Charlie")), 65.0)
    assert through is not None and through.place.fraction == pytest.approx(0.2)


def test_not_on_the_map_passes_through_and_forgets_nothing():
    pace = fingerprint.Pace({})
    pace.keep(at(0.5), 0.0)
    kept = pace.walking
    assert pace.keep(None, 5.0) is None
    assert pace.walking is kept


def standings(scores, every=1.0, **how):
    """Whether a run is on the map after each of these scans, so many seconds apart.

    Each is how well the scan matched, and None one that matched nothing.
    """
    standing = fingerprint.OnTheMap(**how)
    found = [None if score is None else replace(at(0.5), score=score) for score in scores]
    return [standing.keep(one, every * index) for index, one in enumerate(found)]


def test_a_run_is_lost_once_three_scans_and_five_seconds_have_matched_nothing():
    # Three scans a second apart are over in no time, and the walk that sweeps
    # every channel takes fifteen seconds over them.
    for every, misses in ((1.0, 5), (2.0, 3), (5.0, 3)):
        assert standings([0.4, *[None] * misses], every) == [True] * misses + [False]
    # One that matches in between starts the count again.
    assert all(standings([0.4, None, None, None, None, 0.2, None, None, None, None]))


def test_a_run_is_found_by_its_last_seconds_and_not_by_one_scan():
    # Off the map one in six still hears enough of the last block for a place on
    # it, which up to Enodia 0.12.0 was enough to be shown there.
    stray = [None, None, None, None, None, 0.3] * 5
    assert not any(standings(stray))
    assert any(standings(stray, found_from=0.0))
    found = fingerprint.FOUND_FROM
    assert not any(standings([found - 0.001] * 40)) and all(standings([found + 0.001] * 40))


def test_a_hair_that_adding_up_leaves_does_not_count_against_a_run():
    # The last digit of a similarity goes by the order its networks were added in.
    found, half = nextafter(fingerprint.FOUND_FROM, 0.0), nextafter(0.5, 0.0)
    assert found < fingerprint.FOUND_FROM and standings([found]) == [True]
    standing = fingerprint.OnTheMap()
    standing.keep(replace(at(0.5), score=half), 0.0)
    assert half < 0.5 and standing.average == 0.5


def test_a_share_is_rounded_down_and_a_whole_percentage_is_itself():
    whole = range(101)
    assert [fingerprint.rounded_down(one / 100) for one in whole] == [f"{one}%" for one in whole]
    assert fingerprint.rounded_down(0.17999999) == "17%"


def test_a_run_that_was_found_is_not_lost_for_matching_poorly():
    # An old map matches worse on every one of its streets.
    assert all(standings([0.4] + [fingerprint.SIMILARITY_FLOOR] * 40))


def test_a_scan_counts_for_fifteen_seconds():
    # To be found by, and a scan every twenty seconds is all there is to go by.
    standing = fingerprint.OnTheMap()
    weak = replace(at(0.5), score=0.3)
    assert not standing.keep(None, 0.0) and not standing.keep(weak, 14.9)
    assert standing.keep(weak, 15.0)
    assert standings([None, 0.3, None, None, None, 0.1], every=20.0) == [
        *(False, True, True, True),
        *(False, False),
    ]


def test_a_run_is_found_by_a_scan_that_says_where():
    # The average can reach what it takes on a scan that matched nothing, as an
    # older one like it goes out of it, and there is no place to show for it.
    standing = fingerprint.OnTheMap()
    weak = replace(at(0.5), score=0.4)
    for one, when in ((None, 0.0), (None, 1.0), (weak, 14.0)):
        assert not standing.keep(one, when)
    assert not standing.keep(None, 16.0) and standing.average > fingerprint.FOUND_FROM
    assert standing.keep(weak, 17.0)


def test_a_run_that_starts_again_goes_by_nothing_before_it():
    standing = fingerprint.OnTheMap()
    assert standing.keep(at(0.5), 0.0)
    standing.forget()
    assert not standing.here and standing.average == 0.0
    assert not standing.keep(None, 1.0)


def test_the_pace_says_whether_it_carried_the_walk_or_started_again():
    # The live map's panel gives the speed only once answers have measured it:
    # a walk started again stands still, which is an assumption and not a pace.
    pace = fingerprint.Pace({})
    assert not pace.carried
    pace.keep(at(0.1), 0.0)
    assert not pace.carried  # the first answer
    pace.keep(at(0.2), 5.0)
    assert pace.carried
    pace.keep(at(0.1, street=("Bravo", "Charlie")), 10.0)
    assert pace.carried  # through the mark the two stretches share
    pace.keep(at(0.9, street=("Echo", "Foxtrot")), 15.0)
    assert not pace.carried  # a jump
    pace.keep(at(0.8, street=("Echo", "Foxtrot")), 20.0)
    assert pace.carried
    pace.keep(at(0.7, street=("Echo", "Foxtrot")), 21.0 + fingerprint.PACE_RESET_S)
    assert not pace.carried  # a long gap
    pace.keep(at(0.6, street=("Echo", "Foxtrot")), 56.0)
    assert pace.carried
    pace.keep(at(0.5, length=None), 61.0)
    assert not pace.carried  # no length to measure a pace along


def test_the_kept_place_is_put_on_the_line_the_map_draws_for_its_stretch():
    street = ("Alfa", "Bravo")
    fingerprints = [
        Fingerprint(Place(*street, fraction, -34.9, -56.2 + 0.001 * fraction), ())
        for fraction in (0.0, 0.5, 1.0)
    ]
    pace = fingerprint.Pace.of(fingerprints)
    found = pace.keep(at(0.5, lat=-34.9, lon=-56.1995), 0.0)
    assert found is not None and found.place.coordinates == pytest.approx((-34.9, -56.1995))
    # Withheld coordinates stay withheld, and a stretch with nothing to fit
    # a line to keeps the answer's own.
    assert pace.keep(at(0.5), 5.0).place.coordinates is None
    alone = fingerprint.Pace.of([Fingerprint(Place("C", "D", 0.5, -34.9, -56.2), ())])
    assert alone.lines == {}
    other = alone.keep(at(0.4, street=("C", "D"), lat=-34.8, lon=-56.3), 0.0)
    assert other is not None and other.place.coordinates == (-34.8, -56.3)


def test_the_check_counts_answers_that_moved_faster_than_a_walk():
    def held(truth, found, when):
        return fingerprint.HeldOutScan(
            Place("Alfa", "Bravo", truth, None, None, 100.0), found, 0.0, 0.0, when=when
        )

    run = [
        held(0.1, at(0.1), 0.0),
        held(0.2, at(0.6), 5.0),  # fifty metres in five seconds
        held(0.3, at(0.65), 10.0),  # five
        held(0.4, None, 15.0),
        held(0.5, at(0.5), None),
    ]
    assert fingerprint.jumps(run) == (1, 2)
    other_run = [run[0], replace(run[1], group="another")]
    assert fingerprint.jumps(other_run) == (0, 0)
    unmeasured = [replace(one, found=at(one.truth.fraction, length=None)) for one in run[:2]]
    assert fingerprint.jumps(unmeasured) == (0, 0)


# --- at the corner --------------------------------------------------------------

SOCA, BRITO = "Rivera y Soca", "Rivera y Brito del Pino"


def test_an_answer_a_few_metres_from_a_mark_is_at_that_mark():
    assert Place(SOCA, BRITO, 0.1, length_m=100.0).corner() == SOCA  # ten metres
    assert Place(SOCA, BRITO, 0.2, length_m=100.0).corner() is None  # twenty
    assert Place(SOCA, BRITO, 0.9, length_m=100.0).corner() == BRITO
    assert Place(SOCA, BRITO, 0.1, length_m=300.0).corner() is None  # thirty, on a long block
    # With no length written down anywhere, a block of a hundred metres.
    assert Place(SOCA, BRITO, 0.1).corner() == SOCA
    assert Place(SOCA, BRITO, 0.2).corner() is None
    # A stretch shorter than two of it: whichever mark is nearer.
    assert Place(SOCA, BRITO, 0.6, length_m=20.0).corner() == BRITO
    assert Place(SOCA, BRITO, 0.4, length_m=20.0).corner() == SOCA


def test_a_corner_is_said_as_a_corner_and_a_place_as_a_place():
    corner = fingerprint.Location(Place(SOCA, BRITO, 0.05, length_m=100.0), 0.9, 1, 0.0)
    assert corner.describe() == 'at the corner of "Rivera y Soca"'
    assert corner.corner == SOCA
    assert format_location(corner, "mapa.jsonl").startswith(
        'You are at the corner of "Rivera y Soca"'
    )
    plaza = fingerprint.Location(
        Place("Plaza Independencia", SOCA, 0.05, length_m=100.0), 0.9, 1, 0.0
    )
    assert plaza.describe() == 'at "Plaza Independencia"'
    middle = fingerprint.Location(Place(SOCA, BRITO, 0.5, length_m=100.0), 0.9, 1, 0.0)
    assert middle.describe() == f'between "{SOCA}" and "{BRITO}", 50% of the way'
    assert middle.corner is None
    # The reconciliation's own wording keeps the exact fraction.
    assert Place(SOCA, BRITO, 0.05, length_m=100.0).describe().endswith("5% of the way")


def test_two_stretches_that_meet_at_the_corner_both_answers_are_at_are_not_a_doubt():
    # Walking down Rivera from Soca to Brito del Pino, three metres short of
    # Brito, and a scan that matches the block past Brito about as well. Either
    # way you are at the corner of Rivera y Brito del Pino.
    here = Place(SOCA, BRITO, 0.97, length_m=100.0)
    past = Place(BRITO, "Rivera y Bolívar", 0.04, length_m=100.0)
    found = fingerprint.Location(here, 0.9, 1, 0.0, alternative=past)
    assert not found.uncertain
    report = format_location(found, "mapa.jsonl")
    assert "Uncertain" not in report and "settle" not in report
    # The block past it at its middle, or at its far corner, is a doubt.
    for far in (0.5, 0.97):
        elsewhere = replace(past, fraction=far)
        doubt = fingerprint.Location(here, 0.9, 1, 0.0, alternative=elsewhere)
        assert doubt.uncertain
        assert "Uncertain: it could as easily be" in format_location(doubt, "mapa.jsonl")
    far_corner = fingerprint.Location(here, 0.9, 1, 0.0, alternative=replace(past, fraction=0.97))
    assert format_location(far_corner, "mapa.jsonl").endswith(
        'Uncertain: it could as easily be at the corner of "Rivera y Bolívar"'
    )
    # And in the middle of a block with the alternative at a corner.
    halfway = fingerprint.Location(replace(here, fraction=0.5), 0.9, 1, 0.0, alternative=past)
    assert halfway.uncertain


# --- one card against another -----------------------------------------------------


def block_of_levels(outing="one", start=None, length=100.0):
    """Five places down one block, each with ten networks of its own, all heard strongly.

    Each its own walk: places that share no network are not one look at one place.
    """
    return [
        mark(
            0.1 + 0.2 * place,
            *(
                net(f"n{place}{index}", -55 - index, bssid=f"aa:bb:cc:dd:{place:02x}:{index:02x}")
                for index in range(10)
            ),
            walk=f"{outing}#{place}",
            when=None if start is None else start + timedelta(seconds=5 * place),
            length=length,
        )
        for place in range(5)
    ]


def test_levels_are_shifted_in_dbm_and_in_the_percentage_when_that_is_all_there_is():
    loud = SeenNetwork("Casa", "aa:bb:cc:dd:ee:01", "wpa2", 2412, -60, 70)
    percent = SeenNetwork("Bar", "aa:bb:cc:dd:ee:02", "wpa2", 2412, None, 70)
    silent = SeenNetwork("Pan", "aa:bb:cc:dd:ee:03", "wpa2", 2412, None, None)
    louder, higher, same = fingerprint.shifted([loud, percent, silent], 6.0)
    assert louder.signal_dbm == -54 and louder.signal_percent == 70
    assert higher.signal_percent == 80 and higher.strength == pytest.approx(percent.strength + 6)
    assert same == silent
    assert fingerprint.shifted([percent], 60.0)[0].signal_percent == 100
    assert fingerprint.shifted([percent], -60.0)[0].signal_percent == 0


def test_a_card_reading_low_is_learned_on_the_run_and_corrected():
    street = block_of_levels()
    calibration = fingerprint.Calibration()
    low = [fingerprint.shifted(one.networks, -6.0) for one in street]
    for scan in low[:2]:
        calibration.learn(street, scan)
    assert calibration.measured is None and calibration.offset is None  # twenty pairs
    assert calibration.correct(low[0]) == low[0]
    calibration.learn(street, low[2])
    assert calibration.offset == pytest.approx(-6.0)
    corrected = calibration.correct(low[3])
    assert [one.signal_dbm for one in corrected] == [one.signal_dbm for one in street[3].networks]


def test_only_a_sure_answer_and_a_strong_pair_teach_anything():
    street = block_of_levels()
    calibration = fingerprint.Calibration()
    calibration.learn(street, [net("Nadie", -60, bssid="aa:bb:cc:dd:ff:ff")])  # not on the map
    strangers = [net(f"x{i}", -60, bssid=f"aa:bb:cc:dd:fe:{i:02x}") for i in range(12)]
    unsure = [*street[0].networks[:2], *strangers]
    calibration.learn(street, unsure)  # a poor match
    faint = [replace(one, signal_dbm=-99) for one in street[1].networks]
    calibration.learn(street, faint)  # heard, but too weak on the mean of the two to count
    level_less = [replace(one, signal_dbm=None) for one in street[2].networks]
    calibration.learn(street, level_less)
    assert len(calibration.pairs) == 0
    # Two stretches alike are a doubt about where the scan was, and teach nothing.
    twin = [
        replace(one, place=replace(one.place, name_to="Charlie"), walk=f"twin#{index}")
        for index, one in enumerate(street)
    ]
    calibration.learn([*street, *twin], street[3].networks)
    assert len(calibration.pairs) == 0


def test_a_fingerprint_far_along_the_stretch_is_not_compared_with_the_scan():
    # The same networks at both ends of a long block: the answer is the middle
    # of them, and neither is near enough to it to say what was heard there.
    ends = [mark(fraction, *block_of_levels()[0].networks, length=None) for fraction in (0.1, 0.9)]
    calibration = fingerprint.Calibration()
    calibration.learn(ends, fingerprint.shifted(ends[0].networks, -6.0))
    assert len(calibration.pairs) == 0


def test_an_offset_too_large_to_be_a_card_is_measured_and_not_applied():
    street = block_of_levels()
    calibration = fingerprint.Calibration()
    for one in street[:3]:
        calibration.learn(street, fingerprint.shifted(one.networks, 12.0))
    calibration.pairs.extend([27.0] * 60)
    assert calibration.measured == pytest.approx(27.0) and calibration.offset is None
    assert calibration.correct(street[0].networks) == list(street[0].networks)


def test_the_check_hears_another_card_and_learns_it_back_on_the_run():
    first = datetime(2026, 9, 1, 17, 0, tzinfo=TZ)
    second = first + timedelta(days=1)
    walks = [*block_of_levels("lunes", first), *block_of_levels("martes", second)]
    low = check_map(walks, by_signal=True, card_offset=-6.0)
    back = check_map(walks, by_signal=True, calibrate=True, card_offset=-6.0)
    assert all(one.found is not None for one in low + back)
    # Six decibels low scores every place at exp(-0.6) of what it is.
    assert all(one.found.score == pytest.approx(exp(-0.6)) for one in low)
    # Each outing is a run of its own: three scans to learn, then corrected.
    corrected = [one.corrected_db for one in back]
    assert corrected[:2] == [None, None] and corrected[5:7] == [None, None]
    assert corrected[2:5] == [pytest.approx(-6.0)] * 3
    assert back[4].found.score == pytest.approx(1.0)
    report = format_map_check(
        walks,
        check_map(walks, card_offset=-6.0),
        low,
        check_map(walks, sequence="tie", card_offset=-6.0),
        check_map(walks, sequence="path", card_offset=-6.0),
        check_map(walks, keep_pace=True, card_offset=-6.0),
        back,
        card_offset=-6.0,
    )
    assert "heard as a card reading 6 dB lower would hear them" in " ".join(report.split())
    assert "here it corrected 6 of 10 scans, by -6.0 dB." in " ".join(report.split())
    # With the passes of one outing held out, the whole outing is one run.
    one_outing = [
        replace(one, outing="lunes", walk=f"lunes#{index}") for index, one in enumerate(walks)
    ]
    carried = check_map(one_outing, by_signal=True, calibrate=True, card_offset=-6.0)
    assert [one.corrected_db for one in carried][:2] == [None, None]
    assert all(one.corrected_db == pytest.approx(-6.0) for one in carried[2:])
    never = format_map_check(walks, *[check_map(walks)] * 6)
    assert "here it never had pairs enough to correct anything." in " ".join(never.split())
    assert "heard as a card" not in never


@pytest.mark.parametrize("offset", [float("nan"), float("inf"), float("-inf"), "6", None])
def test_a_card_offset_that_is_not_a_finite_number_is_refused_at_the_door(offset):
    # A NaN got as far as `shifted` rounding the first level to a whole decibel
    # and came back from there as "cannot convert float NaN to integer", which
    # says nothing about which argument was wrong. An infinity, as an OverflowError.
    walks = [
        Fingerprint(Place("Alfa", "Bravo", 0.2, None, None, 100.0), (net("A"),), "lunes", "l#0"),
        Fingerprint(Place("Alfa", "Bravo", 0.3, None, None, 100.0), (net("A"),), "martes", "m#0"),
    ]
    with pytest.raises(ValueError, match="card_offset is a finite number of decibels"):
        check_map(walks, card_offset=offset)
    assert len(check_map(walks, card_offset=-6.0)) == 2  # a number that is one goes through


# --- along the levels -------------------------------------------------------------

A_BSSID, B_BSSID = "aa:bb:cc:dd:0a:01", "aa:bb:cc:dd:0b:01"


def slope(fraction, db=0.0):
    """Two networks across one block: one fading from Alfa, one rising towards Bravo."""
    return (
        net("Alfa-side", round(-50 - 40 * fraction + db), bssid=A_BSSID),
        net("Bravo-side", round(-90 + 40 * fraction + db), bssid=B_BSSID),
    )


def graded_block(length=100.0, outing="one", start=None, where=None):
    """A fingerprint every tenth of the block, each hearing the two networks at its place."""
    return [
        mark(
            step / 10,
            *slope(step / 10),
            walk=f"{outing}#{step}",
            length=length,
            when=None if start is None else start + timedelta(seconds=5 * step),
        )
        if where is None
        else replace(
            mark(step / 10, *slope(step / 10), walk=f"{outing}#{step}", length=length),
            place=Place("Alfa", "Bravo", step / 10, *where(step / 10), length),
        )
        for step in range(11)
    ]


def answer_at(fraction, lat=None, lon=None, length=100.0):
    return fingerprint.Location(Place("Alfa", "Bravo", fraction, lat, lon, length), 0.9, 1, 0.1)


def test_a_scan_is_heard_as_how_near_each_network_sounds():
    # Thirty decibels quieter is ten times further off, at the path loss
    # exponent of a street, and only the proportions are kept.
    cerca, lejos = net("Cerca").key, net("Lejos").key
    heard = fingerprint._direction([net("Cerca", -50), net("Lejos", -80)], None)
    assert heard[cerca] / heard[lejos] == pytest.approx(10.0)
    assert sum(part * part for part in heard.values()) == pytest.approx(1.0)
    # A card that reads every level six decibels low hears the same.
    assert fingerprint._direction([net("Cerca", -56), net("Lejos", -86)], None) == heard
    # Weighed by rarity, the root of it on each side, so that it is the rarity
    # itself once two directions are multiplied together.
    rarity = fingerprint.Rarity({cerca: 4.0}, 1.0)
    weighed = fingerprint._direction([net("Cerca", -50), net("Lejos", -80)], rarity)
    assert weighed[cerca] / weighed[lejos] == pytest.approx(20.0)
    # A network with no level, or nothing to tell it by, says nothing, however
    # loud; and a scan of nothing hears no direction at all.
    mute = net("Mudo", None, bssid="aa:bb:cc:dd:ee:ee")
    hidden = SeenNetwork("", None, "wpa2", 2412, -40, None)
    assert fingerprint._direction([net("Cerca", -50), mute, hidden], None) == {cerca: 1.0}
    assert fingerprint._direction([], None) == {}


def test_the_levels_put_a_scan_near_a_corner_near_that_corner():
    # Taken five metres from Alfa, and answered at 30% by the middle of what
    # matched: what the map heard along the block puts it back where its levels
    # say it was.
    levels = fingerprint.Levels.of(graded_block())
    placed = levels.place(answer_at(0.3), slope(0.05))
    assert placed is not None and placed.place.fraction == pytest.approx(0.05, abs=0.011)
    # A card reading six decibels low lands in the same place.
    low = levels.place(answer_at(0.3), slope(0.05, db=-6.0))
    assert low is not None and low.place.fraction == placed.place.fraction
    far = levels.place(answer_at(0.3), slope(0.95))
    assert far is not None and far.place.fraction == pytest.approx(0.95, abs=0.011)


def test_the_levels_need_a_stretch_with_two_points_and_a_scan_that_shares_a_network():
    lone = fingerprint.Levels.of(graded_block()[:1])
    found = answer_at(0.3)
    assert lone.place(found, slope(0.05)) is found
    levels = fingerprint.Levels.of(graded_block())
    stranger = [net("Nadie", -60, bssid="aa:bb:cc:dd:ff:ff")]
    assert levels.place(found, stranger) is found
    assert levels.place(None, slope(0.05)) is None
    elsewhere = fingerprint.Location(Place("Charlie", "Delta", 0.3), 0.9, 1, 0.1)
    assert levels.place(elsewhere, slope(0.05)) is elsewhere
    # Fingerprints that heard nothing with a level fit nothing either.
    mute = (net("Mudo", None, bssid="aa:bb:cc:dd:ee:ee"),)
    deaf = [replace(one, networks=mute) for one in graded_block()]
    assert fingerprint.Levels.of(deaf).place(found, slope(0.05)) is found


def test_the_levels_without_a_length_take_a_block_of_a_hundred_metres():
    levels = fingerprint.Levels.of(graded_block(length=None))
    placed = levels.place(answer_at(0.3, length=None), slope(0.05))
    assert placed is not None and placed.place.fraction == pytest.approx(0.05, abs=0.011)


def test_a_stretch_is_fitted_by_how_long_its_notebooks_have_it():
    # With a point each two metres. It was as long as the first of them said, so the fit was another
    # one where the lines of the map were in another order.
    known = [
        replace(one, source=f"{length}")
        for length in (80.0, 300.0, 100.0)
        for one in graded_block(length)
    ]
    for some in (known, known[::-1]):
        profile = fingerprint.Levels.of(some).profile(known[0].place.key)
        assert profile is not None and len(profile.grid) == 51


def test_the_levels_choose_only_where_the_map_has_data():
    # Walked for its first third only: the far end is not chosen, however the
    # fit carries on past the last fingerprint.
    near_end = [one for one in graded_block() if one.place.fraction <= 0.3]
    placed = fingerprint.Levels.of(near_end).place(answer_at(0.2), slope(0.9))
    assert placed is not None and placed.place.fraction <= 0.5
    # Two fingerprints at one fraction have no slope to fit: every point fits as
    # well as any other, and the answer stays where the matching put it.
    twice = fingerprint.Levels.of([mark(0.5, *slope(0.2)), mark(0.5, *slope(0.4))])
    assert twice.place(answer_at(0.5), slope(0.3)).place.fraction == 0.5


def test_the_levels_weigh_each_network_as_the_matching_does():
    # Each end of a long block hears its own network and one heard at both, and
    # the scan hears the two ends' networks alike, which neither end does: the
    # ends fit it as well as each other, and it stays on the matching's side.
    alfa = net("Alfa-side", -60, bssid=A_BSSID)
    bravo = net("Bravo-side", -60, bssid=B_BSSID)
    both = net("Ambos", -60)
    ends = [mark(fraction, alfa, both, length=400.0) for fraction in (0.08, 0.1, 0.12)]
    ends += [mark(fraction, bravo, both, length=400.0) for fraction in (0.88, 0.9, 0.92)]
    scan = [replace(alfa, signal_dbm=-55), replace(bravo, signal_dbm=-55)]
    by_alfa, by_bravo = answer_at(0.3, length=400.0), answer_at(0.7, length=400.0)
    alike = fingerprint.Levels.of(ends)
    assert alike.place(by_alfa, scan).place.fraction < 0.5
    assert alike.place(by_bravo, scan).place.fraction > 0.5
    # Heard on another block as well, Alfa's network is the commoner, and
    # Bravo's has the say wherever the matching put the scan; unless rarity is
    # not weighed, as the matching does not weigh it then.
    commoner = [*ends, mark(0.5, alfa, street=("Charlie", "Delta"))]
    assert fingerprint.Levels.of(commoner).place(by_alfa, scan).place.fraction > 0.5
    unweighed = fingerprint.Levels.of(commoner, by_rarity=False)
    assert unweighed.place(by_alfa, scan).place.fraction < 0.5
    # And a rarity worked out elsewhere is the one weighed: `check_map` hands
    # in the rest of the map's.
    told = fingerprint.Levels.of(commoner, fingerprint.Rarity({A_BSSID: 3.0}, 1.0))
    assert told.place(by_bravo, scan).place.fraction < 0.5


def test_the_levels_leave_out_what_the_scan_could_not_hear():
    # The half of the block nearer Alfa hears a 5 GHz network as well, louder
    # than either 2.4 GHz one. A card of 2.4 GHz alone, a fifth of the way
    # along, could not have heard it; counted, its silence put the scan in the
    # half without it.
    cinco = tuned("Cinco", 5180, -40)
    block = [
        replace(one, networks=(*one.networks, cinco)) if one.place.fraction <= 0.5 else one
        for one in graded_block()
    ]
    levels = fingerprint.Levels.of(block)
    alone = InView(list(slope(0.2)), TWO_FOUR)
    placed = levels.place(answer_at(0.5), alone)
    # Where a map that never heard the other band puts it.
    never = fingerprint.Levels.of(graded_block()).place(answer_at(0.5), slope(0.2))
    assert placed is not None and never is not None
    assert placed.place.fraction == never.place.fraction < 0.3
    # A scan that does not say what it swept is set against everything, as in
    # the matching, and so is one that listened on 5 GHz and did not hear it.
    assert levels.place(answer_at(0.5), slope(0.2)).place.fraction > 0.5
    listening = InView(list(slope(0.2)), TWO_FOUR | {5180})
    assert levels.place(answer_at(0.5), listening).place.fraction > 0.5
    # Each kept apart: asked again, the first is answered as it was.
    assert levels.place(answer_at(0.5), alone) == placed
    # A map that kept no frequencies says nothing of where to listen, and all
    # of its networks are set against the scan.
    old = [
        replace(one, networks=tuple(replace(n, frequency=None) for n in one.networks))
        for one in block
    ]
    assert fingerprint.Levels.of(old).place(answer_at(0.5), alone).place.fraction > 0.5


def two_cards_along(level=-40, half=False):
    """The block walked twice: by a card of two bands, which hears one more network on 5 GHz
    from Alfa to half way, and by one of 2.4 GHz alone. With `half`, that one was the only one
    past the middle."""
    cinco = tuned("Cinco", 5180, level)
    two = [
        swept(
            replace(one, networks=(*one.networks, cinco)) if one.place.fraction <= 0.5 else one,
            TWO_FOUR | {5180},
        )
        for one in graded_block(outing="dos bandas")
        if not half or one.place.fraction <= 0.5
    ]
    return two, [swept(one, TWO_FOUR) for one in graded_block(outing="una banda")]


def as_if_unsaid(known):
    return [replace(one, swept=None) for one in known]


def shares_of(levels, key=("Alfa", "Bravo")):
    profile = levels.profile(Place(*key, 0.0).key)
    return profile.grid, profile.shares


def test_each_scan_held_out_is_asked_with_what_it_listened_on():
    # A day each with two cards, and the ones of 2.4 GHz found nothing of the other day where
    # what they had not listened for counted as gone.
    here, _ = one_band_street()
    two = [swept(here, here.listened_on or {n.frequency for n in here.networks})]
    one_band = [swept(mark(0.5, here.networks[0], walk="una banda#0"), TWO_FOUR)]
    assert not any(one.abstained for one in check_map([*two, *one_band], along="matches"))
    unsaid = check_map(as_if_unsaid([*two, *one_band]), along="matches")
    assert all(one.abstained for one in unsaid)


def test_a_network_is_fitted_by_the_fingerprints_that_listened_for_it():
    # A card of one band went along as well, and its silence about the 5 GHz network halved that
    # one all along the block, as if it had been there one time in two.
    two, one_band = two_cards_along()
    cinco = net("Cinco").key
    grid, alone = shares_of(fingerprint.Levels.of(two))
    same, said = shares_of(fingerprint.Levels.of([*two, *one_band]))
    _, unsaid = shares_of(fingerprint.Levels.of(as_if_unsaid([*two, *one_band])))
    assert same == grid
    near = [index for index, where in enumerate(grid) if where <= 0.4]
    assert near
    for index in near:
        assert unsaid[cinco][index] < said[cinco][index] <= alone[cinco][index]
        # Most of what its silence took is given back. Not all: the card of one band heard the
        # other two as if they were all there was, which is more of each than there is.
        assert said[cinco][index] - unsaid[cinco][index] > 0.5 * (
            alone[cinco][index] - unsaid[cinco][index]
        )


def test_a_stretch_mapped_with_one_card_is_fitted_as_it_was():
    # To the last bit: with everybody listening on the same, there is nothing to leave out.
    two, one_band = two_cards_along()
    for known in (two, one_band):
        assert shares_of(fingerprint.Levels.of(known)) == shares_of(
            fingerprint.Levels.of(as_if_unsaid(known))
        )
        for fraction in (0.1, 0.5, 0.8):
            scan = InView(list(slope(fraction)), TWO_FOUR)
            assert fingerprint.Levels.of(known).place(answer_at(0.5), scan) == (
                fingerprint.Levels.of(as_if_unsaid(known)).place(answer_at(0.5), scan)
            )


def test_what_nobody_there_listened_for_takes_nothing_from_how_well_a_scan_fits():
    # Past the middle the map has a card of 2.4 GHz alone. A scan from there by a card of two
    # bands hears a loud network on 5 GHz that nobody would have heard, and it is as like that
    # end of the block as it would be without it.
    two, one_band = two_cards_along(half=True)
    levels = fingerprint.Levels.of([*two, *one_band])
    key = Place("Alfa", "Bravo", 0.0).key
    band = TWO_FOUR | {5180, 5200}
    plain = dict(levels.likeness(key, InView(list(slope(0.9)), band)))
    loud = dict(levels.likeness(key, InView([*slope(0.9), tuned("Dada", 5180, -35)], band)))
    ends = [where for where in plain if where > 0.95]
    assert ends
    for where in ends:
        assert loud[where] == pytest.approx(plain[where])
        assert loud[where] > 0.99
    # Where a card of two bands went, it listened for it and did not hear it.
    near = [where for where in plain if where < 0.4]
    assert near and all(loud[where] < 0.6 * plain[where] for where in near)
    # And one on a channel that neither of the two listened on is no part of any of it.
    other = dict(levels.likeness(key, InView([*slope(0.9), tuned("Dada", 5200, -35)], band)))
    assert other == pytest.approx(plain)
    # A scan with nothing but what nobody there listened for is like no point of it.
    only = [tuned("Cinco", 5180, -40)]
    lone = dict(levels.likeness(key, InView(only, band)))
    assert {lone[where] for where in ends} == {0.0}
    assert lone[0.0] > 0.5


def test_a_network_that_changed_channel_is_where_it_was():
    # A router on 5180 when the block was mapped is on 5200 today, which nobody listened on. It
    # was listened for all the same, on the channel that it was on.
    two, one_band = two_cards_along(half=True)
    levels = fingerprint.Levels.of([*two, *one_band])
    key = Place("Alfa", "Bravo", 0.0).key
    band = TWO_FOUR | {5180, 5200}
    stayed, moved = (
        levels.likeness(key, InView([*slope(0.1), tuned("Cinco", on, -45)], band))
        for on in (5180, 5200)
    )
    assert moved == stayed and max(alike for _, alike in moved) <= 1.0


@pytest.mark.parametrize(
    "listened_on, on, could",
    [
        (None, {2412}, True),
        ({2412}, {2412}, True),
        ({2412}, {5180}, False),
        ({2412}, {None}, True),  # nobody knows what it was on
        ({2412}, {2412, 5180}, True),  # on the one some days, and on the other the rest
        ({2437}, {2412, 5180}, False),
    ],
)
def test_who_could_have_heard_a_network_is_who_listened_where_it_was(listened_on, on, could):
    assert fingerprint._hears(listened_on, frozenset(on)) == could


def test_every_point_of_a_stretch_says_how_like_it_a_scan_is():
    levels = fingerprint.Levels.of(graded_block())
    key = Place("Alfa", "Bravo", 0.0).key
    for fraction in (0.05, 0.5, 0.95):
        there = levels.likeness(key, slope(fraction))
        assert [where for where, _ in there] == sorted(where for where, _ in there)
        best, cosine = max(there, key=lambda one: one[1])
        placed = levels.place(answer_at(0.5), slope(fraction))
        assert best == placed.place.fraction
        assert round(cosine, 9) == placed.rssi_cosine
    # One that hears nothing of what was heard there is like no point of it, and a stretch
    # that nobody has been down has no points.
    assert {cosine for _, cosine in levels.likeness(key, [net("Ajena", -50)])} == {0.0}
    assert levels.likeness(Place("Charlie", "Delta", 0.0).key, slope(0.5)) is None


@pytest.mark.parametrize("heard_on", [None, TWO_FOUR], ids=["all it heard", "one band"])
@pytest.mark.parametrize("by_rarity", [True, False])
def test_the_shares_of_a_fit_add_up_to_it(by_rarity, heard_on):
    # Of three outings with the block each their own way, and one of them with a network that
    # the scan could not hear: whose the fit is, to the last of it.
    block = [
        *graded_block(outing="uno"),
        *(
            replace(one, networks=(*one.networks, tuned("Cinco", 5180, -40)), outing="dos")
            for one in graded_block(outing="dos")[2:8]
        ),
        mark(0.4, net("Ajena", -50), walk="tres#0"),
    ]
    levels = fingerprint.Levels.of(block, by_rarity)
    for fraction in (0.05, 0.5, 0.95):
        scan = InView(list(slope(fraction)), heard_on)
        placed = levels.place(answer_at(0.5), scan)
        shares = levels.shares(placed.place, scan)
        # The line is read at one of the hundred points that the block is worked out at.
        assert sum(share for share, _ in shares) == pytest.approx(placed.rssi_cosine, abs=1e-6)
        assert len(shares) == len(block)
        by_place = {(one.outing, one.place.fraction): share for share, one in shares}
        # The nearest have the most of it, and one with nothing of the scan has none.
        nearest = max(by_place, key=by_place.get)
        assert abs(nearest[1] - placed.place.fraction) <= 0.1
        assert [share for share, one in shares if one.walk == "tres#0"] == [0.0]


@pytest.mark.parametrize("half", [False, True])
def test_the_shares_of_a_fit_add_up_to_it_with_two_cards(half):
    two, one_band = two_cards_along(half=half)
    known = [*two, *one_band]
    levels = fingerprint.Levels.of(known)
    heard = tuned("Cinco", 5180, -45)
    for fraction in (0.05, 0.4, 0.95):
        scan = InView([*slope(fraction), heard], TWO_FOUR | {5180})
        placed = levels.place(answer_at(0.5), scan)
        shares = levels.shares(placed.place, scan)
        assert [one for _, one in shares] == known
        assert sum(share for share, _ in shares) == pytest.approx(placed.rssi_cosine, abs=1e-6)
    # Nor has a network any where the line through it is under nothing, past where it was heard.
    for fraction in (0.6, 0.66, 0.7, 0.76):
        place = Place("Alfa", "Bravo", fraction, None, None, 100.0)
        scan = InView([*slope(fraction), heard], TWO_FOUR | {5180})
        (alike,) = [
            alike
            for where, alike in levels.likeness(place.key, scan)
            if where == pytest.approx(fraction)
        ]
        shares = levels.shares(place, scan)
        assert sum(share for share, _ in shares) == pytest.approx(alike, abs=1e-6)
    # Far from everybody that listened for one of its networks, there are none of that.
    assert levels.shares(Place("Alfa", "Bravo", 0.0), InView([heard], TWO_FOUR | {5180}))
    apart = [mark(0.0, *slope(0.0), length=900.0), mark(0.05, *slope(0.0), length=900.0)]
    lejos = fingerprint.Levels.of(apart)
    shares = lejos.shares(Place("Alfa", "Bravo", 1.0, None, None, 900.0), slope(0.0))
    assert [share for share, _ in shares] == [0.0, 0.0]


def test_a_network_that_was_gone_by_there_has_no_share_of_the_fit():
    # The line through what was heard of it is under nothing at the far corner, which is nothing.
    known = [
        replace(one, networks=(*one.networks, tuned("Dada", 2412, -35)))
        if one.place.fraction < 0.85
        else one
        for one in graded_block()
    ]
    levels, scan = fingerprint.Levels.of(known), [*slope(1.0), tuned("Dada", 2412, -50)]
    place = Place("Alfa", "Bravo", 1.0, None, None, 100.0)
    alike = dict(levels.likeness(place.key, scan))[1.0]
    shares = levels.shares(place, scan)
    assert sum(share for share, _ in shares) == pytest.approx(alike)


def test_there_are_no_shares_of_a_fit_that_there_is_not():
    scan, there = slope(0.3), Place("Alfa", "Bravo", 0.3)
    levels = fingerprint.Levels.of(graded_block())
    assert levels.shares(Place("Charlie", "Delta", 0.3), scan) == []
    assert fingerprint.Levels.of(graded_block()[:1]).shares(there, scan) == []
    # All of them at one point draw no line, and count as much each.
    at_one = [replace(one, place=there) for one in graded_block()[3:5]]
    shares = fingerprint.Levels.of(at_one).shares(there, graded_block()[3].networks)
    assert [share for share, _ in shares] == [pytest.approx(0.5, abs=0.01)] * 2


def lookalike_blocks():
    """Two blocks that hear the same two networks, each walked once: one flat, one graded.

    Along the flat one the two come in alike; along the other, as `slope` hears
    them, one fading from Alfa and one rising towards Bravo. By which networks
    are in view the two are one block.
    """
    clock = datetime(2026, 9, 22, 18, 0, tzinfo=UTC)
    flat = [
        mark(
            step / 10,
            net("Alfa-side", -70, bssid=A_BSSID),
            net("Bravo-side", -70, bssid=B_BSSID),
            walk="llano#0",
            street=("Charlie", "Delta"),
            when=clock + timedelta(seconds=5 * step),
        )
        for step in range(11)
    ]
    graded = [
        mark(
            step / 10,
            *slope(step / 10),
            walk="pendiente#0",
            when=clock + timedelta(minutes=5, seconds=5 * step),
        )
        for step in range(11)
    ]
    return flat, graded


def test_the_levels_settle_a_tie_that_nothing_else_settled():
    flat, graded = lookalike_blocks()
    known = [*flat, *graded]
    scan = list(slope(0.05))
    # By networks the two blocks tie, and the one walked first is the answer.
    found = locate_scan(known, scan)
    assert found is not None and found.uncertain
    assert found.place.key == flat[0].place.key
    assert found.alternative is not None and found.alternative.key == graded[0].place.key
    # Faded as across the graded block, five metres from Alfa: there it is, still
    # uncertain, naming the flat one, and with the graded block's own evidence.
    levels = fingerprint.Levels.of(known)
    placed = levels.place(found, scan)
    assert placed is not None and placed.uncertain
    assert placed.place.key == graded[0].place.key
    assert placed.place.fraction == pytest.approx(0.05, abs=0.011)
    assert placed.alternative == found.place
    assert (placed.outings, found.outings) == (("pendiente",), ("llano",))
    # Asked again, the answer stays where it went.
    assert levels.place(placed, scan) == placed
    # Nor does a walk settle it whose scan before was nowhere on the map, nor a
    # path of one scan: the levels settle those as well.
    for walked in (
        locate_sequence(known, [[net("Nadie")], scan], "tie"),
        locate_sequence(known, [scan], "path"),
    ):
        moved = levels.place(walked, scan)
        assert moved is not None and moved.uncertain and moved.place.key == graded[0].place.key
    # Heard alike, as in the middle of either: the two fit as well as each
    # other, and the tie stays as the matching left it.
    even = [net("Alfa-side", -70, bssid=A_BSSID), net("Bravo-side", -70, bssid=B_BSSID)]
    stays = levels.place(locate_scan(known, even), even)
    assert stays is not None and stays.place.key == flat[0].place.key
    # Either way the tie has had its say, and the other stretch goes with it.
    assert stays.rival is None


def test_the_levels_leave_a_tie_the_walk_settled_as_the_walk_settled_it():
    # The scan before it was on the block next to the flat one, and a walk does
    # not jump a block in five seconds: the tie is settled, and the levels move
    # the answer along the flat block only.
    flat, graded = lookalike_blocks()
    beside = mark(0.5, net("W"), walk="al lado#0", street=("Delta", "Echo"))
    known = [*flat, *graded, beside]
    scan = list(slope(0.05))
    walked = locate_sequence(known, [[net("W")], scan], "tie")
    assert walked is not None and walked.settled == 1
    assert walked.place.key == flat[0].place.key
    placed = fingerprint.Levels.of(known).place(walked, scan)
    assert placed is not None and placed.place.key == flat[0].place.key


def test_a_tie_carries_the_answer_on_its_other_stretch_unless_those_names_are_two_places():
    def candidate(street, outing, apart=None):
        return Candidate(Place(*street, 0.5), 0.0, 0.8, 0.8, 1, None, (outing,), apart)

    first, second = candidate(("Alfa", "Bravo"), "lunes"), candidate(("Charlie", "Delta"), "martes")
    tie = fingerprint._unsettled(first, second)
    assert tie.alternative == second.place and tie.rival is not None
    assert (tie.rival.place, tie.rival.alternative) == (second.place, first.place)
    assert tie.rival.outings == ("martes",)
    # No part of the answer, nor of what makes two answers equal.
    assert tie == fingerprint._location(first, second.place)
    # Names that stand for two places ten kilometres apart: what the map heard
    # along them is two streets', and the tie is left to nothing.
    twice = candidate(("Charlie", "Delta"), "martes", apart=10_000.0)
    assert fingerprint._unsettled(first, twice).rival is None


def test_the_levels_put_the_answer_on_the_line_its_stretch_draws():
    on_the_street = graded_block(where=lambda fraction: (-34.9, -56.2 + 0.001 * fraction))
    levels = fingerprint.Levels.of(on_the_street)
    placed = levels.place(answer_at(0.3, -34.9, -56.1997), slope(0.05))
    assert placed is not None
    assert placed.place.coordinates == pytest.approx((-34.9, -56.2 + 0.001 * placed.place.fraction))
    # An answer whose coordinates were withheld keeps them withheld.
    assert levels.place(answer_at(0.3), slope(0.05)).place.coordinates is None


def test_the_pull_near_a_corner_counts_the_answers_that_went_past_it():
    def held(truth, found, error=0.0, across=False, length=100.0):
        return fingerprint.HeldOutScan(
            Place("Alfa", "Bravo", truth, None, None, length), found, error, 0.0, "", across
        )

    past = Place("Alfa", "Charlie", 0.1, None, None, 100.0)
    beyond = Place("Bravo", "Echo", 0.1, None, None, 100.0)
    results = [
        held(0.05, answer_at(0.25)),  # twenty metres in from Alfa
        held(0.95, answer_at(0.85)),  # ten in from Bravo
        held(0.05, fingerprint.Location(past, 0.9, 1, 0.0), 15.0, True),  # past Alfa
        held(0.05, fingerprint.Location(beyond, 0.9, 1, 0.0), 95.0, True),  # past the other end
        held(0.5, answer_at(0.9)),  # in the middle: not near a corner
        held(0.05, answer_at(0.25), length=None),  # no length to measure it in
        held(0.05, None),
    ]
    assert fingerprint.pulled_in(results) == pytest.approx((20 + 10 - 15) / 3)
    assert fingerprint.pulled_in(results[4:]) is None


def test_the_check_places_along_the_levels_unless_asked_for_the_matches():
    first = datetime(2026, 9, 1, 17, 0, tzinfo=TZ)
    walks = [
        *graded_block(outing="lunes", start=first),
        *graded_block(outing="martes", start=first + timedelta(days=1)),
    ]
    matched = check_map(walks, along="matches")
    levelled = check_map(walks)
    error = lambda results: mean(one.error_m for one in results if one.error_m is not None)  # noqa: E731
    assert error(levelled) < error(matched)
    with pytest.raises(ValueError, match="along is 'matches' or 'levels'"):
        check_map(walks, along="elsewhere")
    report = format_map_check(walks, *[levelled] * 6)
    said = " ".join(report.split())
    assert (
        "placed along its stretch by the levels, which also choose the stretch of a tie that"
        " nothing else settled:" in said
    )
    assert "pulled in, near a corner" in report
    report = format_map_check(walks, *[matched] * 6, along="matches")
    assert "its scans located from the other outings:" in report and "the levels, " not in report


# --- on any map ---------------------------------------------------------------------

BANDS = (2412, 2437, 5180)

# How many maps each property is tried on: enough for it to come to every case
# it is about, and few enough for the fast suite.
DRAWS = 80


def any_map(rng):
    """A small map drawn at random, and a way to walk it: what a property is tried on.

    Two streets of a few blocks each, walked a few times, with a few networks
    along them. Half the time a block hears what one of the blocks before it
    heard, as two blocks that look alike do, which is what makes a tie; and
    each network is loudest somewhere along a block and fades away from there,
    which is what the levels fit. Some blocks have no coordinates, some no
    length, and now and then a walk's names stand for a place three
    kilometres off.

    `scans(count)` walks the streets as a run does, on along a block and round
    the corner onto the next, and from the end of one street onto the other;
    heard now and then on another block or nowhere on the map, by a card that
    may read every level low or high and may sweep only some of the channels.
    It starts on a block of its own choosing, or at the start of `block` when
    one is named.
    """
    networks = [
        SeenNetwork(f"Red {n}", f"aa:bb:cc:00:00:{n:02x}", "wpa2", rng.choice(BANDS), None, None)
        for n in range(rng.randint(2, 5))
    ]
    blocks = []
    for street in (("Alfa", "Bravo", "Charlie", "Delta"), ("Echo", "Foxtrot", "Golf", "Hotel")):
        blocks += list(itertools.pairwise(street))[: rng.randint(1, 3)]
    along = {}
    for number, block in enumerate(blocks):
        if number and rng.random() < 0.5:
            heard = [one for one, _, _ in along[rng.choice(blocks[:number])][0]]
        else:
            heard = rng.sample(networks, rng.randint(1, len(networks)))
        loudest = [(one, rng.random(), rng.randint(-70, -40)) for one in heard]
        lat, lon = -34.9 + rng.uniform(-0.003, 0.003), -56.19 + rng.uniform(-0.003, 0.003)
        line = (lat, lon, rng.uniform(-0.001, 0.001), rng.uniform(-0.001, 0.001))
        length = rng.choice((None, 40.0, 60.0))
        along[block] = (loudest, length, line if rng.random() < 0.7 else None)

    def heard_at(block, fraction, db=0):
        loudest, _, _ = along[block]
        levels = [
            (one, round(level - 40 * abs(fraction - there) + rng.uniform(-3, 3)) + db)
            for one, there, level in loudest
        ]
        return [replace(one, signal_dbm=level) for one, level in levels if level >= -92]

    clock = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)
    known = []
    for number in range(rng.randint(2, 7)):
        block = rng.choice(blocks)
        _, length, line = along[block]
        outing = rng.choice(("lunes", "martes", "jueves"))
        north = 0.03 if rng.random() < 0.1 else 0.0
        for step, fraction in enumerate(sorted(rng.random() for _ in range(rng.randint(1, 5)))):
            lat = lon = None
            if line is not None:
                lat, lon = line[0] + line[2] * fraction + north, line[1] + line[3] * fraction
            known.append(
                Fingerprint(
                    Place(*block, fraction, lat, lon, length),
                    tuple(heard_at(block, fraction)),
                    outing,
                    f"{outing}#{number}",
                    clock + timedelta(minutes=10 * number, seconds=5 * step),
                )
            )

    def scans(count, block=None):
        if block is None:
            which, fraction = rng.randrange(len(blocks)), rng.random()
        else:
            which, fraction = blocks.index(block), 0.0
        db = rng.choice((0, 0, -6, 4))
        run = []
        for _ in range(count):
            roll = rng.random()
            if roll < 0.05:
                run.append([net("Ajena", bssid="aa:bb:cc:ff:ff:ff")])
            else:
                on = blocks[which] if roll < 0.9 else rng.choice(blocks)
                networks = heard_at(on, fraction, db)
                if rng.random() < 0.2:
                    swept = frozenset(rng.sample(BANDS, rng.randint(1, len(BANDS))))
                    networks = InView([one for one in networks if one.frequency in swept], swept)
                run.append(networks)
            fraction += 0.3
            if fraction > 1.0:
                which, fraction = min(which + 1, len(blocks) - 1), fraction - 1.0
        return run

    return known, scans


def card_off_by(scan, db):
    """The same scan as a card would hear it that reads every level `db` decibels off."""
    networks = [replace(one, signal_dbm=one.signal_dbm + db) for one in scan]
    return InView(networks, scan.swept) if isinstance(scan, InView) else networks


def test_a_card_that_reads_every_level_off_is_answered_the_same_on_any_map():
    # The matching asks only which networks are in view, and what a scan hears
    # along the levels is how near each one sounds beside the nearest
    # (`_direction`): neither reads a level on its own. A card that reads every
    # one so many whole decibels off is answered exactly as one that does not,
    # to the last bit: by the matching, along the levels, and in the ties the
    # levels settle.
    rng = random.Random(20261220)
    seen = set()
    for _ in range(DRAWS):
        known, scans = any_map(rng)
        (here,) = scans(1)
        off = card_off_by(here, rng.choice([db for db in range(-20, 21) if db]))
        for weigh in (None, key_weights(known)):
            assert fingerprint._direction(off, weigh) == fingerprint._direction(here, weigh)
        found = locate_scan(known, here)
        assert locate_scan(known, off) == found
        levels = fingerprint.Levels.of(known)
        placed = levels.place(found, here)
        assert levels.place(locate_scan(known, off), off) == placed
        if found is None:
            seen.add("nowhere")
        elif placed.place.key != found.place.key:
            seen.add("on the other stretch of a tie")
        elif placed is not found:
            seen.add("along its stretch")
    assert seen == {"nowhere", "on the other stretch of a tie", "along its stretch"}


def test_an_answer_is_one_of_the_stretches_the_last_scan_matched_on_any_map():
    # "Never make one up" (`locate_sequence`): the scans before the last one
    # have a say only among the stretches the last one matched, and with `tie`
    # only when it could not choose between two, and only between those two.
    # A scan the map does not know stays unknown however sure the scans before
    # it were.
    rng = random.Random(20261220)
    seen = set()
    for _ in range(DRAWS):
        known, scans = any_map(rng)
        run = scans(rng.randint(1, LOOK_BACK + 1))
        candidates = fingerprint._candidates(known, run[-1])
        matched = {one.place.key for one in candidates}
        answers = {sequence: locate_sequence(known, run, sequence) for sequence in ("tie", "path")}
        for found in answers.values():
            assert (found is None) == (not candidates)
            if found is not None:
                named = [found.place, found.alternative, found.alone]
                if found.rival is not None:
                    named.append(found.rival.place)
                assert {place.key for place in named if place is not None} <= matched
                assert found.alternative is None or found.alternative.key != found.place.key
        tie = answers["tie"]
        if tie is None:
            seen.add("nowhere")
        elif not _tied(candidates):
            assert tie == locate_scan(known, run[-1])
            seen.add("sure")
        else:
            torn = {one.place.key for one in candidates[:2]}
            assert tie.place.key in torn
            # However sure the scans before it were of a third stretch.
            for third in candidates[2:]:
                walked = [*scans(LOOK_BACK, third.place.stretch), run[-1]]
                assert locate_sequence(known, walked, "tie").place.key in torn
                seen.add("torn, with a third stretch behind it")
            seen.add("torn")
    assert seen == {"nowhere", "sure", "torn", "torn, with a third stretch behind it"}


def test_the_levels_choose_only_between_the_two_stretches_of_a_tie_on_any_map():
    # Of an answer the levels move the place along its stretch, and nothing
    # else; and the stretch only to the other one of a tie nothing settled,
    # whose answer it then is, naming the stretch the matching put first.
    # Coordinates only where it had them, and asked again it stays where it went.
    rng = random.Random(20261220)
    seen = set()
    for _ in range(DRAWS):
        known, scans = any_map(rng)
        levels = fingerprint.Levels.of(known)
        run = scans(rng.randint(1, LOOK_BACK + 1))
        here = run[-1]
        answers = [
            locate_scan(known, here),
            locate_sequence(known, run, "tie"),
            locate_sequence(known, run, "path"),
        ]
        for found in answers:
            placed = levels.place(found, here)
            if found is None:
                assert placed is None
                continue
            chosen = found if placed.place.key == found.place.key else found.rival
            assert chosen is not None
            assert replace(placed, place=chosen.place) == chosen
            moved = placed.place
            assert (moved.stretch, moved.length_m) == (chosen.place.stretch, chosen.place.length_m)
            assert 0.0 <= moved.fraction <= 1.0
            assert (moved.coordinates is None) == (chosen.place.coordinates is None)
            assert placed is found or placed.rival is None
            assert levels.place(placed, here) == placed
            if chosen is not found:
                assert placed.alternative == found.place
                seen.add("the other stretch")
            elif found.rival is not None:
                seen.add("its own stretch, in a tie")
            if placed is found:
                seen.add("no fit")
            seen.add("with coordinates" if moved.coordinates else "without coordinates")
    assert seen == {
        "the other stretch",
        "its own stretch, in a tie",
        "no fit",
        "with coordinates",
        "without coordinates",
    }


def many_walks(rng):
    """A map of many walks drawn at random, and a way to draw what a scan of it hears.

    Each fingerprint hears a few networks of many, so that a scan shares one
    with a few walks anywhere in the map, and a walk may have heard it on any
    of its fingerprints, not only on the first. Fractions and levels come from
    a few, so that walks often match a scan alike.
    """
    pool = [net(f"Red {n}", bssid=f"aa:bb:cc:00:03:{n:02x}") for n in range(rng.randint(4, 30))]

    def heard():
        return [
            replace(one, signal_dbm=rng.choice((-50, -60, -70)))
            for one in rng.sample(pool, rng.randint(1, 3))
        ]

    blocks = [(f"Norte {n}", f"Sur {n}") for n in range(rng.randint(2, 8))]
    clock = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)
    known = []
    for number in range(rng.randint(8, 40)):
        block = rng.choice(blocks)
        for step in range(rng.randint(1, 3)):
            when = clock + timedelta(minutes=number, seconds=5 * step)
            fraction = rng.choice((0.25, 0.5, 0.75))
            known.append(mark(fraction, *heard(), walk=f"{number}#0", street=block, when=when))
    return known, heard


def test_the_rest_of_a_map_answers_as_the_whole_map_on_any_map_of_many_walks():
    # Set against the walks that heard it (`Rest.near`) or against every
    # fingerprint of the map, a scan is answered alike, to the last bit, by
    # networks and by signal, with the weights `check_map` hands in: walks that
    # heard it on a fingerprint other than their first among them. The order
    # they come in is for the walks of `walks_apart` to pin down.
    rng = random.Random(20261220)
    seen = set()
    for _ in range(DRAWS):
        known, heard = many_walks(rng)
        rest = fingerprint.Rest(known)
        weights = rest.weights
        for _ in range(3):
            scan = heard()
            for by_signal in (False, True):
                whole = fingerprint._candidates(list(known), scan, by_signal, by_rarity=weights)
                assert fingerprint._candidates(rest, scan, by_signal, by_rarity=weights) == whole
                seen.add("a tie" if _tied(whole) else "one stretch" if whole else "nowhere")
    assert seen == {"a tie", "one stretch", "nowhere"}


# --- how far off an answer may be ---------------------------------------------------

CENTRE = (-34.9, -56.19)


def point(east, north):
    """A place so many metres east and north of CENTRE, on the flat earth the band assumes."""
    lat = CENTRE[0] + north / (EARTH_RADIUS_M * radians(1))
    lon = CENTRE[1] + east / (EARTH_RADIUS_M * radians(1) * cos(radians(CENTRE[0])))
    return lat, lon


def straight(start, end):
    """The fitted line of a stretch drawn from one place to another, both in metres."""
    (lat0, lon0), (lat1, lon1) = point(*start), point(*end)
    return (lat0, lat1 - lat0, lon0, lon1 - lon0)


def test_the_lines_of_a_map_are_the_ones_the_pace_keeps_its_answers_to():
    known = [
        Fingerprint(Place("Alfa", "Bravo", 0.2, -34.90, -56.2000, 100.0), (net("A"),)),
        Fingerprint(Place("Alfa", "Bravo", 0.8, -34.90, -56.1994, 100.0), (net("A"),)),
        # One fraction is no line to fit, and neither is a stretch with no coordinates.
        Fingerprint(Place("Charlie", "Delta", 0.5, -34.91, -56.20, 100.0), (net("B"),)),
        Fingerprint(Place("Echo", "Foxtrot", 0.3), (net("C"),)),
        Fingerprint(Place("Echo", "Foxtrot", 0.7), (net("C"),)),
    ]
    lines = fingerprint.stretch_lines(known)
    assert set(lines) == {Place("Alfa", "Bravo", 0.5).key}
    assert fingerprint.Pace.of(known).lines == lines


def placed_by(notebook, *fractions, north=0.0, bend=0.0):
    """Some scans that a notebook has on a block of a hundred metres: how many it has that north of
    CENTRE, and how many more at the middle of it where the block bends."""
    return [
        Fingerprint(
            Place("Alfa", "Bravo", one, *point(100 * one, north + 4 * bend * one * (1 - one))),
            (net("A"),),
            source=notebook,
        )
        for one in fractions
    ]


def north_of(known, *fractions):
    """How many metres north of CENTRE the line of that block is, at each of some fractions of it,
    which are as far to the east as they are down the block."""
    (line,) = fingerprint.stretch_lines(known).values()
    places = [fingerprint._on(line, one) for one in fractions]
    east = [point(100 * one, 0)[1] for one in fractions]
    assert [lon for _, lon in places] == pytest.approx(east, abs=1e-7)
    return [(lat - CENTRE[0]) * EARTH_RADIUS_M * radians(1) for lat, _ in places]


TENTHS = [nth / 10 for nth in range(11)]


@pytest.mark.parametrize("scans", [2, 11, 101])
def test_a_street_is_in_the_middle_of_where_its_notebooks_have_it(scans):
    # Ten metres from one another. It was where the one had it that has the most scans there: with a
    # hundred and one, for three of the other, it was thirty centimetres from that one.
    fast = placed_by("una", *(nth / (scans - 1) for nth in range(scans)))
    slow = placed_by("otra", *TENTHS[1::4], north=10)
    assert north_of([*fast, *slow], 0.0, 0.5, 1.0) == pytest.approx([5, 5, 5], abs=0.01)


def test_one_scan_moves_a_street_where_it_is_and_not_at_the_other_end():
    # It has as much to say of that end as the other notebook, which has the street from one end to
    # the other. Were each scan to weigh what it is of those of its notebook, it would move that end
    # by three quarters of what there is between the two, and the other end the other way.
    alone = placed_by("otra", 0.05, north=10)
    near, far = north_of([*placed_by("una", *TENTHS), *alone], 0.05, 1.0)
    assert near == pytest.approx(5, abs=0.5) and far == pytest.approx(0, abs=0.5)


def test_the_line_of_a_street_that_bends_goes_by_every_scan_of_a_notebook():
    # And not from the first to the last, which at the middle is twenty metres from the street.
    assert north_of(placed_by("una", *TENTHS, bend=20), 0.0, 0.5, 1.0) == pytest.approx([12] * 3)


def by_its_corners(known):
    """Some scans of a notebook that has no coordinates for them, where others have the corners."""
    return [
        replace(one, written=replace(one, place=replace(one.place, lat=None, lon=None)))
        for one in known
    ]


def test_a_street_is_where_those_who_say_where_it_goes_have_it():
    # Whoever does not is straight from corner to corner, as nobody said that it was.
    bent = placed_by("una", *TENTHS, bend=20)
    straight = by_its_corners(placed_by("otra", *TENTHS))
    assert north_of([*bent, *straight], 0.0, 0.5, 1.0) == pytest.approx([12] * 3)
    assert north_of(straight, 0.0, 1.0) == pytest.approx([0, 0], abs=0.01)
    # One scan says where it was and not which way the street goes, and there is that of the others.
    near, far = north_of([*placed_by("una", 0.1, north=3), *straight], 0.0, 1.0)
    assert 0 < far < near < 3


def test_the_scans_of_a_street_that_are_at_one_place_are_no_line():
    # By one notebook, which goes by it twice and has it otherwise each time, or by one each.
    twice = [*placed_by("una", 0.2, north=-3), *placed_by("una", 0.2, north=3)]
    other = placed_by("otra", 0.2, north=10)
    assert fingerprint.stretch_lines(twice) == fingerprint.stretch_lines([*twice, *other]) == {}
    # There is one from there to where another notebook has a scan.
    there = placed_by("otra", 0.8, north=10)
    assert north_of([*twice, *there], 0.2, 0.8) == pytest.approx([0, 10], abs=0.01)


def test_how_far_off_an_answer_may_be_goes_by_how_it_matched_how_old_it_is_and_whose_it_is():
    foot, bicycle, car = (fingerprint.TRAVELS[one] for one in ("foot", "bicycle", "car"))
    assert [foot.band_m(score) for score in (1.0, 0.5, 0.0)] == [10.0, 17.5, 25.0]
    assert [one.band_m(1.0) for one in (foot, bicycle, car)] == [10.0, 15.0, 20.0]
    # Held for four seconds, as far as each of them may have gone meanwhile.
    assert [one.band_m(1.0, 4.0) for one in (foot, bicycle, car)] == [20.0, 35.0, 60.0]


def test_the_pace_somebody_goes_at_is_a_walk_unless_it_is_said_to_be_another():
    walk = fingerprint.Pace({})
    assert (walk.max_speed_ms, walk.acceleration_ms2) == (
        fingerprint.ON_FOOT.max_speed_ms,
        fingerprint.ON_FOOT.acceleration_ms2,
    )


def taken_for(*legs, meter=None, start=0.0):
    """How somebody is taken to be going at each second of `legs`, [(seconds, m/s), ...]."""
    meter, metres, said, now = meter or fingerprint.Speedometer(), 0.0, [], start
    for seconds, speed in legs:
        for _ in range(seconds):
            place = Place("Alfa", "Bravo", 0.5, *point(metres, 0))
            said.append(meter.keep(fingerprint.Location(place, 0.9, 1, 0.0), now).said)
            metres, now = metres + speed, now + 1.0
    return said


@pytest.mark.parametrize(
    ("speed", "goes"),
    [
        (0.0, "on foot"),
        (1.4, "on foot"),
        (3.5, "on foot"),
        (3.7, "by bicycle"),
        (6.0, "by bicycle"),
        (6.2, "by car"),
        (30.0, "by car"),
    ],
)
def test_how_somebody_goes_is_told_by_how_fast_the_answers_move(speed, goes):
    # From the thirtieth second on, and on foot until then: two answers are always some way
    # from each other, and in no time that would be a speed.
    assert taken_for((90, speed)) == ["on foot"] * 29 + [goes] * 61


def test_somebody_is_faster_as_soon_as_they_are_and_slower_only_after_a_while():
    legs = [(60, 1.4), (120, 10.0), (300, 1.4)]
    turns = [(said, len(list(some))) for said, some in itertools.groupby(taken_for(*legs))]
    assert [said for said, _ in turns] == [
        "on foot",
        "by bicycle",
        "by car",
        "by bicycle",
        "on foot",
    ]
    walked, slowly, driven, slower, _ = (many for _, many in turns)
    # In the car for half a minute at the most, and out of it for three and some more.
    assert 10 < walked - 60 < slowly + walked - 60 < 35
    assert 180 < walked + slowly + driven - 180 < walked + slowly + driven + slower - 180 < 225
    # A light of two minutes and a half on the way is no reason to have got off.
    stopped = taken_for((60, 10.0), (150, 0.0), (60, 10.0))
    assert set(stopped[29:]) == {"by car"}


def test_how_somebody_goes_is_forgotten_with_time_or_with_a_clock_that_goes_back():
    meter = fingerprint.Speedometer()
    assert taken_for((60, 10.0), meter=meter)[-1] == "by car"
    # The scans that match nothing take their time too.
    assert meter.keep(None, 59.0 + 180.0).said == "by car"
    assert meter.keep(None, 59.0 + 181.0).said == "on foot"
    # And what comes from after now, by a clock set back, is nothing to go by.
    assert taken_for((60, 10.0), meter=meter, start=300.0)[-1] == "by car"
    assert taken_for((60, 1.4), meter=meter, start=100.0) == ["on foot"] * 60


def test_without_coordinates_there_is_no_telling_how_somebody_goes():
    meter = fingerprint.Speedometer()
    for second in range(60):
        place = Place(f"Real y {second}", f"Real y {second + 1}", 0.5, length_m=100.0)
        assert (
            meter.keep(fingerprint.Location(place, 0.9, 1, 0.0), float(second))
            is fingerprint.ON_FOOT
        )


def test_the_band_is_every_stretch_the_map_knows_within_it_round_the_corner_as_well():
    # Twenty metres short of a corner, with 35 m to be off by: its own block up to
    # the corner, the side street as far as the straight distance reaches, and
    # the block straight on for what is left of it.
    centre = point(-20, 0)
    reach = fingerprint._reach
    assert reach(straight((-100, 0), (0, 0)), centre, 35.0) == pytest.approx((0.45, 1.0))
    assert reach(straight((0, 0), (0, 100)), centre, 35.0) == pytest.approx((0.0, 0.2872), abs=1e-4)
    assert reach(straight((0, 0), (100, 0)), centre, 35.0) == pytest.approx((0.0, 0.15))
    # A block far off, one on the same line but past the next corner, and a line
    # with no length to it: none of them is within reach.
    assert reach(straight((0, 300), (100, 300)), centre, 35.0) is None
    assert reach(straight((100, 0), (200, 0)), centre, 35.0) is None
    corner = point(0, 0)
    assert reach((corner[0], 0.0, corner[1], 0.0), centre, 35.0) is None
    lines = {
        Place("Oeste", "Esquina", 0.5).key: straight((-100, 0), (0, 0)),
        Place("Esquina", "Norte", 0.5).key: straight((0, 0), (0, 100)),
        Place("Esquina", "Este", 0.5).key: straight((0, 0), (100, 0)),
        Place("Lejos", "Mas lejos", 0.5).key: straight((0, 300), (100, 300)),
    }
    here = Place("Oeste", "Esquina", 0.8, *centre, 100.0)
    band = fingerprint.band_of(fingerprint.Location(here, 0.75, 1, 0.0, within_m=35.0), lines)
    assert band is not None and band.radius_m == 35.0 and len(band.pieces) == 3
    (start, end), *_ = band.pieces
    assert distance_metres(*start, *point(-55, 0)) < 0.01 and distance_metres(*end, *corner) < 0.01


def test_the_scan_lies_on_the_band_exactly_when_its_error_is_within_it():
    # What --check-map counts is the straight distance, and the band is drawn so
    # that a place on a street is on it exactly when it is that near.
    centre = point(-20, 0)
    low, high = fingerprint._reach(straight((0, 0), (0, 100)), centre, 35.0)
    for north in (10, 25, 28, 29, 32, 45):
        near = distance_metres(*centre, *point(0, north)) <= 35.0
        assert (low <= north / 100 <= high) is near, north


def test_an_answer_with_its_coordinates_withheld_or_no_line_to_draw_on_has_no_band():
    lines = {Place("Oeste", "Esquina", 0.5).key: straight((-100, 0), (0, 0))}

    def band(place, within_m=35.0):
        answer = fingerprint.Location(place, 0.75, 1, 0.0, within_m=within_m)
        return fingerprint.band_of(answer, lines)

    assert band(Place("Oeste", "Esquina", 0.8)) is None
    assert band(Place("Norte", "Sur", 0.5, *point(0, 50), 100.0)) is None
    # Nor has one that nothing says how far off may be, as a scan by itself is.
    here = Place("Oeste", "Esquina", 0.8, *point(-20, 0), 100.0)
    assert band(here) is not None and band(here, None) is None


def test_the_band_of_a_stop_is_the_streets_that_meet_at_its_corner():
    # A wait written down twice has no line of its own, being one corner, and the live
    # map drew no band there however well it knew the streets around it.
    lines = {
        Place("Oeste", "Esquina", 0.5).key: straight((-100, 0), (0, 0)),
        Place("Esquina", "Este", 0.5).key: straight((0, 0), (100, 0)),
    }
    corner = Place("Esquina", "esquina", 0.0, *point(0, 0), 0.0)
    band = fingerprint.band_of(fingerprint.Location(corner, 0.75, 1, 0.0, within_m=35.0), lines)
    assert band is not None and band.radius_m == 35.0
    ends = [distance_metres(*start, *end) for start, end in band.pieces]
    assert ends == pytest.approx([35.0, 35.0], abs=0.01)


def test_one_walk_has_nothing_to_spread_and_the_answer_does_not_say_it_did():
    lone = fingerprint.Location(Place("Alfa", "Bravo", 0.5, length_m=100.0), 0.8, 1, 0.0)
    assert "spread" not in format_location(lone, "mapa.jsonl")
    agreed = replace(lone, matches=2, spread=0.1)
    assert "spread 10% of the stretch (10 m)" in format_location(agreed, "mapa.jsonl")


def test_the_check_counts_the_answers_the_band_held_and_a_different_street_as_outside_it():
    # An abstention claims no band, and an answer with nothing measured in
    # metres cannot be judged. One on another street is an answer, and outside.
    here = Place("Alfa", "Bravo", 0.5, length_m=100.0)
    sure = fingerprint.Location(here, 1.0, 1, 0.0)  # a band of ten metres, on foot
    elsewhere = fingerprint.Location(Place("Charlie", "Delta", 0.5), 1.0, 1, 0.0)
    results = [
        HeldOutScan(here, sure, 9.0, 0.09),
        HeldOutScan(here, sure, 30.0, 0.30),
        HeldOutScan(here, elsewhere, None, None),
        HeldOutScan(here, None, None, None),
        HeldOutScan(here, sure, None, 0.1),
    ]
    assert fingerprint._within_band(results) == "1 of 3"
    assert fingerprint._column(results)[0][9] == "1 of 3"
    assert fingerprint._column(results, banded=False)[0][9] == "-"


def test_the_band_is_not_judged_where_nothing_was_measured_in_metres():
    here = Place("Alfa", "Bravo", 0.5)
    sure = fingerprint.Location(here, 1.0, 1, 0.0)
    unmeasured = [HeldOutScan(here, sure, None, 0.1), HeldOutScan(here, None, None, None)]
    assert fingerprint._within_band(unmeasured) == "-"


def test_the_check_gives_no_band_for_the_signal_or_for_networks_weighed_alike():
    walks = two_walks()
    results = check_map(walks)

    def row(report):
        (line,) = [one for one in report.splitlines() if "within the band" in one]
        return re.findall(r"\d+ of \d+|-", line.split("within the band")[1])

    assert row(format_map_check(walks, *[results] * 6)) == [
        "2 of 2",
        "-",
        "-",
        "2 of 2",
        "2 of 2",
        "2 of 2",
    ]
    assert row(format_map_check(walks, *[results] * 6, by_rarity=False)) == ["-"] * 6
