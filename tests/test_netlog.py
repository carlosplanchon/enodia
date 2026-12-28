"""Tests for the JSON Lines log, the reader for the old text format, and open networks."""

import json
import re
import sys
import unicodedata
from dataclasses import replace
from datetime import datetime

import pytest
from ifpeek import AccessPoint

from enodia import netlog
from enodia.netlog import (
    LogRecord,
    NetworkLog,
    SeenNetwork,
    _record_from_json,
    channel_for,
    counted,
    find_open_networks,
    how_long,
    integer,
    last_cycle,
    last_outing,
    lines_of,
    network_from_json,
    one_line,
    outing_called,
    outing_shown,
    outings,
    parse_timestamp,
    read_log,
    read_log_counting,
    readable,
    record_to_json,
    records_for_outing,
    said_in,
    scan_fields,
    seen_network,
    shown,
    writable,
)


def ap(**overrides):
    fields = {
        "ssid": "Home",
        "bssid": "aa:bb:cc:dd:ee:ff",
        "frequency": 5180,
        "signal_dbm": -47,
        "signal_percent": 100,
        "security": "psk",
        "connected": False,
    }
    fields.update(overrides)
    return AccessPoint(**fields)


def written(path):
    """The log as a list of records."""
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def test_channel_for_known_bands():
    assert channel_for(2412) == 1
    assert channel_for(2472) == 13
    assert channel_for(2484) == 14
    assert channel_for(5180) == 36
    assert channel_for(5885) == 177
    assert channel_for(5955) == 1
    assert channel_for(7115) == 233


def test_channel_for_unknown():
    assert channel_for(None) is None
    assert channel_for(1000) is None


def test_a_scanned_access_point_becomes_the_network_the_rest_of_the_code_uses():
    assert seen_network(ap()) == SeenNetwork(
        ssid="Home",
        bssid="aa:bb:cc:dd:ee:ff",
        security="psk",
        frequency=5180,
        signal_dbm=-47,
        signal_percent=100,
        connected=False,
    )


def test_a_network_keeps_how_long_before_the_scan_returned_it_was_heard():
    # ifpeek 1.5.0 reads it off the kernel for every network, and it is what
    # puts a network where it was heard rather than where the sweep ended.
    assert seen_network(ap(seen_ms_ago=3150)).seen_ms_ago == 3150
    assert seen_network(ap(seen_ms_ago=12.7)).seen_ms_ago == 12  # a measurement, like a dBm
    # The kernel holding no reading of it, which is a finding and not a zero.
    assert seen_network(ap()).seen_ms_ago is None
    # The kernel counts it in 32 bits of milliseconds, so nothing it says is
    # longer, and a year of them is an OverflowError once it is made a moment.
    for nonsense in (-1, 2**32, 10**20, float("nan"), True, "3150"):
        assert seen_network(ap(seen_ms_ago=nonsense)).seen_ms_ago is None, nonsense


def test_how_long_ago_a_network_was_heard_is_written_and_read_back(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-14T17:45:03-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_scan([ap(seen_ms_ago=3150), ap(bssid="aa:bb:cc:dd:ee:01")])
    heard, unknown = written(path)[0]["networks"]
    # Written as null when nothing says, like every other field of a network:
    # after a fresh scan that is a network the daemon listed and the kernel did
    # not hear in it, which a file without the field could not tell apart from
    # a log written before the field existed.
    assert heard["seen_ms_ago"] == 3150 and unknown["seen_ms_ago"] is None
    assert [one.seen_ms_ago for one in read_log(path)[0].networks] == [3150, None]


def test_a_scan_writes_the_frequencies_it_swept_and_reads_them_back(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-14T17:45:03-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    log.record_scan([ap()], "wlan0", 1, frozenset({5180, 2412, 2437}))
    # Listened to, and nothing swept: a scan the daemon refused, answered with
    # its view from before. Not the same reading as a radio that cannot say.
    log.record_scan([ap()], "wlan0", 2, frozenset())
    log.record_scan([ap()], "wlan0", 3)
    rows = written(path)
    # In order, and beside the networks they are the frequencies of.
    assert rows[0]["swept"] == [2412, 2437, 5180]
    assert list(rows[0])[-2:] == ["swept", "networks"]
    assert rows[1]["swept"] == [] and "swept" not in rows[2]
    assert [one.swept for one in read_log(path)] == [{2412, 2437, 5180}, frozenset(), None]


def test_a_scan_record_is_handed_back_as_it_was_written(tmp_path):
    # --locate --watch fills in what it locates from the record it wrote, and
    # --locate LOG fills in what it reads back: the two have to be one record.
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    kept = log.record_scan([ap(seen_ms_ago=120)], cycle=4, swept=frozenset({5180}))
    assert kept.is_scan and kept.cycle == 4 and kept.outing == log.outing
    assert read_log(path) == [kept]


def test_frequencies_swept_that_are_not_frequencies_are_left_out(tmp_path):
    # A frequency short is an absence or two not counted, which is the side a
    # bad line ought to fail on. Anything but a list says nothing at all.
    path = tmp_path / "networks.jsonl"
    base = {"time": "2026-09-14T17:45:03-03:00", "event": "scan", "networks": []}
    rows = [
        {**base, "swept": [2412, "5180", None, -5, 2437.0, True]},
        {**base, "swept": "2412,5180"},
        {**base, "swept": {"2412": True}},
        base,
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert [one.swept for one in read_log(path)] == [{2412, 2437}, None, None, None]


def test_a_scan_writes_what_it_asked_for_and_how_long_it_took(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-14T17:45:03-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    # A round of three channels that the daemon made four of, in a third of a second.
    swept = frozenset({2412, 2437, 5180, 5200})
    log.record_scan([ap()], "wlan0", 1, swept, {5180, 2412, 2437}, 0.3336)
    # Every channel asked for, which is no list of them, and nobody timing it.
    log.record_scan([ap()], "wlan0", 2, frozenset({2412}))
    rows = written(path)
    assert rows[0]["asked"] == [2412, 2437, 5180] and rows[0]["took_ms"] == 334
    # What was asked for, what came of it and how long it took, beside the networks.
    assert list(rows[0])[-4:] == ["asked", "swept", "took_ms", "networks"]
    assert "asked" not in rows[1] and "took_ms" not in rows[1]
    first, second = read_log(path)
    assert (first.asked, first.took_ms) == ({2412, 2437, 5180}, 334)
    assert (second.asked, second.took_ms) == (None, None)
    assert record_to_json(first) == rows[0]


WAYS = {
    "map": {"file": "mapa.jsonl", "sha256": "0f" * 32},
    "travel": "bicycle",
    "max_speed": 5.0,
    "walking_pace": True,
    "along": "levels",
    "match": "networks",
    "weigh": "rarity",
    "sequence": "tie",
}
HERE = {
    "from": "Alfa",
    "to": "Bravo",
    "fraction": 0.2,
    "lat": -34.906,
    "lon": -56.19,
    "length_m": 100.0,
    "score": 0.71,
    "within_m": 14.3,
    "uncertain": False,
}


def test_a_run_says_how_it_goes_about_its_answers_on_its_first_scan(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-14T17:45:03-03:00")
    path = tmp_path / "watch.jsonl"
    log = NetworkLog(path, capture={"sweep": "busy"})
    log.goes_by(WAYS)
    log.record_scan([ap()], cycle=1)
    log.record_scan([ap()], cycle=2)
    # And on the first after it is had to go about them otherwise, as `capture` is.
    log.goes_by({**WAYS, "travel": "car"})
    log.record_scan([ap()], cycle=3)
    rows = written(path)
    assert [row.get("ways", {}).get("travel") for row in rows] == ["bicycle", None, "car"]
    # What it was recorded with, and then how it was answered, ahead of what was heard.
    assert list(rows[0])[:6] == ["time", "event", "boot_id", "capture", "ways", "outing"]
    first, second, third = read_log(path)
    assert (first.ways, second.ways, third.capture) == (WAYS, None, None)
    assert record_to_json(first) == rows[0]
    # A walk answers nothing, and says nothing of how.
    walk = tmp_path / "walk.jsonl"
    NetworkLog(walk).record_scan([ap()], "wlan0", 1)
    assert "ways" not in written(walk)[0]


def test_ways_that_could_not_be_written_are_said_by_the_next_scan_that_is(tmp_path):
    # As what the recording was made with is: a disk that was full for one scan is no
    # reason for the log never to say how the run went about it.
    log = NetworkLog(tmp_path / "gone" / "watch.jsonl", capture={"sweep": "busy"})
    log.goes_by(WAYS)
    try:
        log.record_scan([ap()], cycle=1)
    except OSError:
        log.path = tmp_path / "watch.jsonl"
    kept = log.record_scan([ap()], cycle=2)
    assert kept.ways == WAYS and kept.capture == {"sweep": "busy"}
    assert log.record_scan([ap()], cycle=3).ways is None


def test_what_a_run_said_is_a_record_of_its_own_after_the_scan_it_is_of(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-14T17:45:03.250-03:00")
    path = tmp_path / "watch.jsonl"
    log = NetworkLog(path)
    scan = log.record_scan([ap()], cycle=7)
    said = {"found": HERE, "shown": None}
    kept = log.record_answer(7, said)
    assert (kept.event, kept.cycle, kept.said, kept.outing) == ("answer", 7, said, log.outing)
    assert not kept.is_scan and kept.networks == []
    rows = written(path)
    # The scan is as it was without one, and the answer names it by its cycle.
    assert "said" not in rows[0] and "networks" not in rows[1]
    assert list(rows[1]) == ["time", "event", "boot_id", "outing", "cycle", "said"]
    assert rows[1]["said"] == said
    assert read_log(path) == [scan, kept]


def test_ways_and_an_answer_that_are_no_objects_say_nothing(tmp_path):
    # Whatever is inside one is read by whoever goes by it. A string where it belongs is
    # not ways with one word in them.
    path = tmp_path / "watch.jsonl"
    base = {"time": "2026-09-14T17:45:03-03:00", "event": "scan", "networks": []}
    rows = [
        {**base, "ways": "foot", "said": [HERE]},
        {**base, "ways": None, "said": 7},
        {**base, "ways": WAYS, "said": {"found": None, "shown": None}},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert [(one.ways, one.said) for one in read_log(path)] == [
        (None, None),
        (None, None),
        (WAYS, {"found": None, "shown": None}),
    ]


def test_what_no_file_takes_is_a_mark_where_it_was():
    # A byte that is no UTF-8, in the name of a file or an interface or in words typed
    # on a command line, is half of a pair to Python, and a log is UTF-8.
    told = {"map": {"file": "ma\udcf1a.jsonl", "sha256": None}, "cards": ["wl\udcf1", 3, True]}
    assert writable(told) == {
        "map": {"file": "ma\ufffda.jsonl", "sha256": None},
        "cards": ["wl\ufffd", 3, True],
    }
    json.dumps(writable(told), ensure_ascii=False).encode("utf-8")


def test_half_of_a_pair_that_a_line_spells_out_is_read_as_a_mark(tmp_path):
    # JSON spells a character out as `\uXXXX`, and one beyond the first 65,536 as a pair
    # of them. A line with one of a pair and not the other is JSON to Python, which reads
    # the half as it stands: text that no file takes. The scan was read, and the map it
    # was to be added to was not written, nor the copy of the walk made to share.
    half = {
        "time": "2026-09-05T00:00:00-03:00",
        "event": "scan",
        "interface": "wl\udcf10",
        "capture": {"equipment": "antena, se\udcf1al", "radios": [{"interface": "wl\udcf10"}]},
        "networks": [
            {"ssid": "caf\ud83d", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -60},
            {"ssid": "\ude00 last", "bssid": "aa:bb:cc:dd:ee:02", "signal_dbm": -61},
            # A whole pair is the character it spells, and a backslash that is spelled
            # out before a `u` is a backslash and a `u`.
            {"ssid": "whole \U0001f600", "bssid": "aa:bb:cc:dd:ee:03", "signal_dbm": -62},
            {"ssid": "said \\ud83d", "bssid": "aa:bb:cc:dd:ee:04", "signal_dbm": -63},
        ],
    }
    path = tmp_path / "walk.jsonl"
    path.write_text(json.dumps(half) + "\n", encoding="ascii")
    assert "caf\\ud83d" in path.read_text() and "whole \\ud83d\\ude00" in path.read_text()
    (record,), lost = read_log_counting(path)
    assert lost == 0 and record.interface == "wl\ufffd0"
    assert [one.ssid for one in record.networks] == [
        "caf\ufffd",
        "\ufffd last",
        "whole \U0001f600",
        "said \\ud83d",
    ]
    assert record.capture == {
        "equipment": "antena, se\ufffdal",
        "radios": [{"interface": "wl\ufffd0"}],
    }
    # So it is written again, which nothing with half of a pair in it is.
    assert one_line(record_to_json(record)).encode("utf-8")
    # Wherever it is in what the line said, the name of a field among them.
    said = {"k\ud83d": ["a\ud83d", {"b": "\udc00"}, 3, None, True]}
    assert readable(said, json.dumps(said)) == {
        "k\ufffd": ["a\ufffd", {"b": "\ufffd"}, 3, None, True]
    }
    # In the order it had, and with a number or nothing left as it was.
    kept = {"z": 1, "a\ud83d": None, "m": 2.5}
    assert list(readable(kept, json.dumps(kept))) == ["z", "a\ufffd", "m"]
    assert readable(None, '"\\ud83d"') is None and readable("x\ud83d", '"x\\ud83d"') == "x\ufffd"
    # And a line that spells none out is not gone through: a syllable of Korean is spelled
    # with a `d` too.
    plain = {"ssid": "\ud55c\uae00 caf\u00e9"}
    assert "\\ud55c" in json.dumps(plain) and readable(plain, json.dumps(plain)) is plain


def test_what_is_looked_through_for_half_of_a_pair_is_gone_through_however_deep_it_is():
    # With no call inside another for each level: what looks through a line that was
    # read is not to be what gives up on it. Made by hand, and not read out of JSON,
    # since nothing so deep is read any more.
    deep = 3000
    said = told = ["caf\ud83d"]
    for _ in range(deep - 1):
        said = [said]
    assert readable(said, '"caf\\ud83d"') is said
    for _ in range(deep - 1):
        (said,) = said
    assert said is told and told == ["caf\ufffd"]


A_SCAN = '{"time": "2026-09-05T00:00:%02d-03:00", "event": "scan", "cycle": %d, "networks": []%s}'


def nested(levels, inside="1"):
    """JSON that many brackets deep around `inside`, of both kinds, each with a brother
    beside what it holds and a bracket in a name."""
    around = [
        ("[0, ", ', "]"]') if level % 2 else ('{"a": ', ', "b": "}"}') for level in range(levels)
    ]
    opened = "".join(before for before, _ in reversed(around))
    return opened + inside + "".join(after for _, after in around)


@pytest.mark.parametrize("deep", [netlog.DEEPEST + 1, 3_000, 200_000])
def test_a_line_nested_deeper_than_a_record_goes_costs_only_itself(tmp_path, deep):
    # Python reads JSON with a call inside another for each bracket and gives up past
    # some depth, with a RecursionError that nothing here was looking out for: one line
    # of brackets ended the reading of the log, and with it every command that reads
    # one. Where it gives up is another depth on each Python, about a thousand on 3.11
    # and past fifty thousand on 3.15, so a line that one read was a traceback to
    # another. It is one depth now, and each of these is past it on all of them.
    path = tmp_path / "walk.jsonl"
    lines = [
        A_SCAN % (0, 1, ""),
        nested(deep),  # a line of its own
        A_SCAN % (2, 2, f', "said": {nested(deep - 1)}'),  # and in what a record says
        "[" * deep,  # one that was never finished
        A_SCAN % (4, 3, ""),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    records, lost = read_log_counting(path)
    assert [one.cycle for one in records] == [1, 3]
    # Counted, each of them, as a line that was JSON and could not be used: none of
    # them is looked into, to tell the one that was never finished from the others.
    assert lost == 3
    assert [one.cycle for one in read_log(path)] == [1, 3] and last_cycle(path) == 3


def test_a_line_as_deep_as_is_read_is_read_as_any_other(tmp_path):
    # Twenty times as deep as anything written here, and a tenth of where the Python
    # that reads the least gives up.
    assert netlog.DEEPEST == 100
    deep = netlog.DEEPEST
    path = tmp_path / "walk.jsonl"
    half = '"caf\\ud83d"'
    lines = [
        nested(deep),
        A_SCAN % (0, 1, f', "said": {nested(deep - 1, half)}'),
        A_SCAN % (2, 2, f', "said": {nested(deep, half)}'),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    records, lost = read_log_counting(path)
    # The first is JSON and no record, and the last is one level too deep.
    assert [one.cycle for one in records] == [1] and lost == 2
    told = records[0].said
    for _ in range((deep - 1) // 2):
        told = told["a"][1]
    # Read all the way down, where half of a pair was waiting to be marked.
    assert told == {"a": "caf\ufffd", "b": "}"}
    assert json.loads(one_line(record_to_json(records[0])))["said"] == records[0].said


def test_how_deep_a_line_goes_is_counted_without_reading_it():
    too_deep, most = netlog._goes_too_deep, netlog.DEEPEST
    assert not too_deep("[" * most + "]" * most) and too_deep("[" * (most + 1) + "]" * (most + 1))
    assert not too_deep('{"a":' * most + "1" + "}" * most)
    assert too_deep('{"a":' * (most + 1) + "1" + "}" * (most + 1))
    # A scan of four hundred networks has four hundred brackets and is three deep.
    many = json.dumps({"networks": [{"ssid": f"Red {n}", "seen": [n]} for n in range(400)]})
    assert many.count("{") > most and not too_deep(many)
    # A bracket in a name opens nothing, whatever stands beside it in the name: a quote,
    # a backslash, a backslash before a quote, or the end of the name after a backslash.
    for name in ("[" * 300, '"' + "[" * 300, "\\" + "{" * 300, '\\"' + "[" * 300, "[" * 300 + "\\"):
        for written in (json.dumps([name, {name: name}]), json.dumps({name: [name]}, indent=2)):
            assert written.count("[") + written.count("{") > most and not too_deep(written)
            assert said_in(written) == json.loads(written)
        deep = json.dumps(name).join(("[" * most + "[", "]" * most + "]"))
        assert too_deep(deep) and not too_deep(deep[1:-1])
    # Brothers that were closed are not open: a hundred and fifty one after another.
    assert not too_deep("[" + ",".join(["[[]]"] * 150) + "]")
    # And what is no JSON is gone through as far as it goes, for what it opens.
    assert too_deep("[" * (most + 1)) and not too_deep("]" * 500 + "[" * most)


def test_what_some_json_says_is_what_python_reads_in_it():
    assert said_in('{"a": [1, 2.5, null, "\\u00f1"]}') == {"a": [1, 2.5, None, "ñ"]}
    # With how it is read handed on, as a log refuses what is no number.
    with pytest.raises(ValueError, match="NaN"):
        said_in('{"a": NaN}', parse_constant=netlog._refuse_constant)
    assert said_in('{"a": 1, "a": 2}', object_pairs_hook=list) == [("a", 1), ("a", 2)]
    # Bytes are made text of as Python makes text of them: UTF-8 with the mark some
    # editors begin a file with or without it, and the two other ways JSON may be sent.
    spelled = '{"a": "ñ", "b": [1, {"c": "\U0001f4e1"}]}'
    for some in (
        spelled.encode(),
        b"\xef\xbb\xbf" + spelled.encode(),
        spelled.encode("utf-16"),
        spelled.encode("utf-32-le"),
        b'{"a": "\xed\xa0\xbd"}',  # half of a pair, as bytes
    ):
        assert said_in(some) == json.loads(some)
    assert said_in(b'{"a": "\xc3\xb1"}') == {"a": "ñ"}
    for no_json in ("", b"", "{", b'{"a": "\xf1"}', "\ufeff{}"):
        with pytest.raises(ValueError):
            said_in(no_json)
        with pytest.raises(ValueError):
            json.loads(no_json)
    # And what goes too deep is no JSON whether or not it is JSON otherwise.
    for no_json in ("[" * 5000, b"[" * 5000):
        with pytest.raises(ValueError):
            said_in(no_json)
    for deep in ("[" * 101 + "]" * 101, b"[" * 101 + b"]" * 101, ("{" * 101).encode("utf-16")):
        with pytest.raises(ValueError, match="nested more than 100 deep"):
            said_in(deep)


def test_a_line_too_deep_with_what_ends_a_line_in_it_is_one_line_that_was_lost(tmp_path):
    # A line that is JSON as it stands is cut at its newline and nowhere else, and one
    # that is not looked into is taken to be: it is one line to every Python, and not
    # as many as a name in it has of what `str.splitlines` ends a line at.
    path = tmp_path / "walk.jsonl"
    for levels in (netlog.DEEPEST + 1, 200_000):  # past what is read, and past what any reads
        deep = "[" * levels + '"a\u2028b\x85c"' + "]" * levels
        assert lines_of(f"{deep}\n{deep}\n") == [deep, deep, ""]
        path.write_text(f"{A_SCAN % (0, 1, '')}\n{deep}\n{A_SCAN % (2, 2, '')}\n", encoding="utf-8")
        records, lost = read_log_counting(path)
        assert [one.cycle for one in records] == [1, 2] and lost == 1


def test_a_line_takes_whatever_a_record_holds(tmp_path):
    # Half of a pair is what Python makes of a byte that is no UTF-8, in a name read off
    # the system or typed on a command line, and no file takes it. What a recording says
    # of itself was gone through for one, and the name of the card of every record was
    # not: a walk begun with `-i` and such a name ended at its first scan with a log of
    # nothing in it, and so would one whose scan failed for a reason with one in it.
    path = tmp_path / "walk.jsonl"
    log = NetworkLog(path)
    log.record_scan([ap(ssid="Casa")], "wl\udcf1", 1)
    log.record_scan([], "wl\udcf1", 2)
    log.record_scan_failed("wl\udcf1", "no such card as wl\udcf1 \ud83d")
    assert path.read_bytes().count(b"\n") == 3
    scan, quiet, failed = read_log(path)
    assert (scan.interface, quiet.interface, failed.interface) == ("wl\ufffd",) * 3
    assert scan.networks[0].ssid == "Casa" and quiet.is_scan and quiet.networks == []
    assert failed.reason == "no such card as wl\ufffd \ufffd"


def test_one_line_is_a_line_whatever_is_in_it():
    # Wherever half of a pair is, the name of a field among them, and beside the three
    # that end a line to whoever reads the file with `str.splitlines`, which are spelled
    # out as they always were.
    odd = {"k\udcf1": ["a\ud83d", {"b": "\udc00 \u2028 \x85 \u2029"}], "ñ": "\U0001f600"}
    line = one_line(odd)
    assert line == (
        '{"k\ufffd": ["a\ufffd", {"b": "\ufffd \\u2028 \\u0085 \\u2029"}], "ñ": "\U0001f600"}'
    )
    assert line.encode("utf-8") and len(line.splitlines()) == 1
    assert json.loads(line) == {
        "k\ufffd": ["a\ufffd", {"b": "\ufffd \u2028 \x85 \u2029"}],
        "ñ": "\U0001f600",
    }
    # And a line of the first 128 characters alone, which most are, is what JSON makes.
    plain = {"ssid": "Home", "seen": [1, 2.5, None, True], "quote": 'a "b" \\ c\n'}
    assert one_line(plain) == json.dumps(plain) and one_line(plain).isascii()


def test_a_number_that_is_none_is_written_as_nothing(tmp_path):
    # JSON has no word for an infinity or a NaN, Python writes one all the same, and a
    # line with one in it is refused whole by whoever reads the log: the scan that said
    # how the run went about its answers, and what the run was made with.
    odd = {"most": float("inf"), "least": float("-inf"), "score": float("nan")}
    fine = {"speed": 2.5, "scans": 3, "paced": True, "word": "inf"}
    assert writable({**odd, **fine, "each": [float("nan"), 1.0]}) == {
        "most": None,
        "least": None,
        "score": None,
        **fine,
        "each": [None, 1.0],
    }
    path = tmp_path / "watch.jsonl"
    log = NetworkLog(path)
    log.goes_by({**WAYS, "max_speed": float("inf")})
    log.record_scan([ap()], cycle=1)
    log.record_answer(1, {"found": {**HERE, "score": float("nan")}, "shown": None})
    (first, said), lost = netlog.read_log_counting(path)
    assert lost == 0 and first.ways == {**WAYS, "max_speed": None}
    assert said.said["found"] == {**HERE, "score": None}


def test_a_log_takes_the_name_of_a_map_and_of_a_place_whatever_they_are(tmp_path):
    # The file of a map is named in bytes, and a map can spell out half of a pair as the
    # name of a place. Neither keeps a scan or an answer out of the log, nor the ones after.
    path = tmp_path / "watch.jsonl"
    log = NetworkLog(path)
    log.goes_by({**WAYS, "map": {"file": "ma\udcf1ana.jsonl", "sha256": None}})
    log.record_scan([ap()], cycle=1)
    there = {**HERE, "from": json.loads('"Al\\udc80fa"')}
    kept = log.record_answer(1, {"found": there, "shown": there})
    log.record_scan([ap()], cycle=2)
    first, said, second = read_log(path)
    assert first.ways["map"] == {"file": "ma\ufffdana.jsonl", "sha256": None}
    assert said == kept and said.said["found"] == {**HERE, "from": "Al\ufffdfa"}
    assert said.said["shown"] == said.said["found"] and second.cycle == 2
    assert writable("mañana, señal 日本") == "mañana, señal 日本"


def test_how_long_a_scan_took_is_whole_milliseconds_or_is_not_said():
    assert scan_fields(None, None) == {}
    assert scan_fields([5180, 2412], 1.2346) == {"asked": {2412, 5180}, "took_ms": 1235}
    # Nothing asked for is not every channel asked for, and no time at all is a time.
    assert scan_fields(frozenset(), 0.0) == {"asked": frozenset(), "took_ms": 0}
    # A clock that went back did not make the scan come back before it was asked for.
    assert scan_fields(None, -0.5) == {"took_ms": 0}
    for nothing in (float("nan"), float("inf"), True, "0.3"):
        assert scan_fields(None, nothing) == {}
    # No longer than the count a network's own age is kept in.
    assert scan_fields(None, 1e12) == {"took_ms": 2**32 - 1}


def test_what_a_scan_asked_for_and_took_is_checked_as_it_is_read(tmp_path):
    # As what it swept is: a frequency that is none is left out, anything but a list
    # says nothing, and a time that is no count of milliseconds is no time.
    path = tmp_path / "networks.jsonl"
    base = {"time": "2026-09-14T17:45:03-03:00", "event": "scan", "networks": []}
    rows = [
        {**base, "asked": [2412, "5180", None, 2437.0], "took_ms": 331.7},
        {**base, "asked": "2412,5180", "took_ms": "331"},
        {**base, "asked": [], "took_ms": -1},
        {**base, "took_ms": True},
        {**base, "took_ms": 2**40},
        base,
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert [(one.asked, one.took_ms) for one in read_log(path)] == [
        ({2412, 2437}, 331),
        (None, None),
        (frozenset(), None),
        (None, None),
        (None, None),
        (None, None),
    ]


def test_a_network_from_before_the_field_existed_reads_as_heard_with_its_scan(tmp_path):
    path = tmp_path / "networks.jsonl"
    rows = [
        {"ssid": "Old", "bssid": "aa:bb:cc:dd:ee:01"},
        {"ssid": "Edited", "bssid": "aa:bb:cc:dd:ee:02", "seen_ms_ago": -40},
        {"ssid": "Typed", "bssid": "aa:bb:cc:dd:ee:03", "seen_ms_ago": "3150"},
        {"ssid": "Kept", "bssid": "aa:bb:cc:dd:ee:04", "seen_ms_ago": 0},
    ]
    path.write_text(
        json.dumps({"time": "2026-09-14T17:45:03-03:00", "event": "scan", "networks": rows}) + "\n"
    )
    assert [one.seen_ms_ago for one in read_log(path)[0].networks] == [None, None, None, 0]


def test_what_a_backend_does_not_report_is_none_and_not_a_guess():
    network = seen_network(
        ap(bssid=None, frequency=None, signal_dbm=None, security="open", signal_percent=30)
    )
    assert network.bssid is None and network.frequency is None and network.signal_dbm is None
    assert network.security == "open" and network.signal_percent == 30


def test_a_backend_that_names_no_security_is_not_a_backend_that_says_open():
    assert seen_network(ap(security="")).security is None


def test_each_event_is_written_as_one_json_object(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    log.record_connected("Home", "aa:bb:cc:dd:ee:ff", "wlan0")
    log.record_scan([ap()], "wlan1")
    log.record_new_networks([ap(ssid="Cafe", security="open")])
    log.record_disconnected("wlan0")

    records = written(path)
    assert [r["event"] for r in records] == ["connected", "scan", "new", "disconnected"]
    assert all(r["time"] == "2026-09-05T00:00:00-03:00" for r in records)
    assert (records[0]["ssid"], records[0]["bssid"], records[0]["interface"]) == (
        "Home",
        "aa:bb:cc:dd:ee:ff",
        "wlan0",
    )
    assert records[1]["interface"] == "wlan1"
    assert records[2]["networks"][0]["security"] == "open"
    assert "interface" not in records[2]  # the new networks belong to every interface
    # Every record says which walk wrote it, the marks included: one file can
    # hold several, and reading it as one gave a notebook the other walk's times.
    assert len({r["outing"] for r in records}) == 1
    assert records[3] == {
        "time": "2026-09-05T00:00:00-03:00",
        "event": "disconnected",
        "boot_id": netlog.boot_id(),
        "outing": records[3]["outing"],
        "interface": "wlan0",
    }


def test_a_connection_without_a_bssid_records_null(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_connected("Home")
    blocks = read_log(path)
    assert (blocks[0].ssid, blocks[0].bssid, blocks[0].interface) == ("Home", None, None)


def test_hostile_ssids_survive_the_round_trip(tmp_path, monkeypatch):
    # An SSID is chosen by whoever owns the network, and can hold anything the
    # old line-oriented format could not carry.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    nasty = 'Casa, Piso 2 "el fondo"\nEncryption: NONE, Quality: 70/70'
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_scan([ap(ssid=nasty)])

    assert len(path.read_text(encoding="utf-8").splitlines()) == 1  # still one line
    blocks = read_log(path)
    assert len(blocks) == 1 and blocks[0].networks[0].ssid == nasty
    assert not blocks[0].networks[0].open  # the 'Encryption: NONE' in the name confuses nothing


# Everything that ends a line to `str.splitlines`, and so to whatever reads a file with it.
# JSON spells out the first seven inside a name, and leaves the last three as they are.
ENDS_A_LINE_TO_SOME = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"


@pytest.mark.parametrize("end", [*"\x85\u2028\u2029", ENDS_A_LINE_TO_SOME])
def test_a_name_that_ends_a_line_where_no_newline_is_costs_no_scan(tmp_path, end):
    # Thirty-two bytes chosen by a stranger. With one of these three in them the scan
    # was several lines to whoever read the log back, none of them the scan, so it was
    # gone without being counted, and so was every other scan that heard that network.
    path = tmp_path / "walk.jsonl"
    log = NetworkLog(path)
    nasty = f"Casa{end}Ñandú"
    ours, cafe = ap(ssid=nasty, security="open"), ap(ssid="Cafe", bssid="aa:bb:cc:dd:ee:01")
    log.record_scan([ours, cafe], "wlan0", 1)
    log.record_scan([cafe], "wlan0", 2)
    log.record_scan([ours], "wlan0", 3)
    log.record_connected(nasty, "aa:bb:cc:dd:ee:ff", "wlan0")
    records, lost = read_log_counting(path)
    assert lost == 0 and [one.event for one in records] == ["scan", "scan", "scan", "connected"]
    assert [[n.ssid for n in one.networks] for one in records[:3]] == [
        [nasty, "Cafe"],
        ["Cafe"],
        [nasty],
    ]
    assert records[3].ssid == nasty
    # A line to each record for anything that reads the file, with the rest of the name
    # as it was heard.
    written = path.read_text(encoding="utf-8")
    assert len(written.splitlines()) == 4 and written.count("\n") == 4
    assert "Ñandú" in written and not set(end) & set(written.replace("\n", ""))
    # And what goes by what is read: where a walk taken up again goes on from, and the
    # networks that anybody could have joined.
    assert last_cycle(path) == 3
    assert [one.network.ssid for one in find_open_networks(path)] == [nasty]


def test_a_log_with_such_a_name_as_it_was_heard_is_read_whole(tmp_path):
    # Every log up to Enodia 0.15.0 has the name as it came. Those scans are in the
    # file, and were only ever lost on the way out of it.
    path = tmp_path / "walk.jsonl"
    named = ["Otra", "Casa\x85uno", "Casa\u2028dos", "Casa\u2029tres"]
    rows = [
        {
            "time": f"2026-09-05T00:00:0{cycle}-03:00",
            "event": "scan",
            "outing": "3f9a2b10",
            "cycle": cycle,
            "networks": [{"ssid": ssid, "bssid": f"aa:bb:cc:dd:ee:0{cycle}", "signal_dbm": -50}],
        }
        for cycle, ssid in enumerate(named, 1)
    ]
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    assert len(path.read_text(encoding="utf-8").splitlines()) == 7  # what it was read as
    records, lost = read_log_counting(path)
    assert lost == 0 and [one.networks[0].ssid for one in records] == named
    assert outings(records) == ["3f9a2b10"] and last_cycle(path) == 4


def test_a_name_with_a_record_inside_it_is_a_name(tmp_path):
    # Between two of the three, what a stranger wrote was a line of its own to whoever
    # read the log: an empty record out of the middle of a name, in a walk that had none.
    path = tmp_path / "walk.jsonl"
    nasty = "Casa\u2028{}\u2028Rivas"
    row = {
        "time": "2026-09-05T00:00:01-03:00",
        "event": "scan",
        "cycle": 1,
        "networks": [{"ssid": nasty, "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -50}],
    }
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    (only,), lost = read_log_counting(path)
    assert lost == 0 and only.is_scan and only.networks[0].ssid == nasty


SCAN = '{"time": "2026-09-05T00:00:0%d-03:00", "event": "scan", "cycle": %d, "networks": []}'


@pytest.mark.parametrize("end", netlog.CUT_A_LINE)
def test_a_line_that_is_not_json_as_it_stands_is_cut_where_it_always_was(tmp_path, end):
    # Each of the eight ended a line to what read these files, and a file with one of
    # them about its records was read: after each, before each, as `jq --seq` writes the
    # separator of records, or between them with no newline at all. None of those is a
    # line of JSON as it stands, so each is read as it was, and nothing is lost of it.
    path = tmp_path / "walk.jsonl"
    rows = [SCAN % (n, n) for n in (1, 2, 3)]
    for text in (
        "".join(f"{row}{end}\n" for row in rows),
        "".join(f"{end}{row}\n" for row in rows),
        end.join(rows) + "\n",
    ):
        path.write_text(text, encoding="utf-8")
        records, lost = read_log_counting(path)
        assert lost == 0 and [one.cycle for one in records] == [1, 2, 3]
        assert [line for line in lines_of(text) if line] == rows


def test_a_record_is_one_line_to_whatever_reads_it():
    said = {"name": f"a{ENDS_A_LINE_TO_SOME}b", f"k{ENDS_A_LINE_TO_SOME}": ["Ñandú 東京 📶", 1.5]}
    line = one_line(said)
    assert line.splitlines() == [line] == lines_of(line)
    assert json.loads(line) == said
    # Nothing else is spelled out: a name is read by eye as well.
    assert "Ñandú 東京 📶" in line
    assert one_line({"ssid": "a\x85b\u2028c\u2029d"}) == '{"ssid": "a\\u0085b\\u2028c\\u2029d"}'
    # A name that already reads like one of them spelled out is another name, and stays so,
    # as one that has a backslash before one of them does.
    assert json.loads(one_line({"ssid": "a\\u2028b"})) == {"ssid": "a\\u2028b"}
    assert one_line({"ssid": "a\\u2028b"}) == json.dumps({"ssid": "a\\u2028b"})
    assert json.loads(one_line({"ssid": "a\\\u2028b\\"})) == {"ssid": "a\\\u2028b\\"}


def test_a_log_that_went_through_another_system_reads_the_same(tmp_path):
    # Line ends of two characters, as a copy through Windows has them, and of the one
    # that old Macs wrote.
    path = tmp_path / "walk.jsonl"
    log = NetworkLog(path)
    for cycle in (1, 2, 3):
        log.record_scan([ap(ssid=f"Casa\u2028{cycle}")], "wlan0", cycle)
    ours = path.read_bytes()
    assert ours.count(b"\n") == 3 and b"\r" not in ours
    for ends in (b"\r\n", b"\r"):
        path.write_bytes(ours.replace(b"\n", ends))
        records, lost = read_log_counting(path)
        assert lost == 0 and [one.cycle for one in records] == [1, 2, 3]
        assert [one.networks[0].ssid for one in records] == [f"Casa\u2028{n}" for n in (1, 2, 3)]


def test_the_three_are_all_that_ends_a_line_and_json_leaves_as_it_is():
    # What is spelled out is every character there is that ends a line to `str.splitlines`
    # and that JSON writes as it is. One more of them, in a Python to come, and a record
    # with it in a name is two lines again: this is where that is found out.
    every = "".join(map(chr, range(sys.maxunicode + 1)))
    ends = {piece[-1] for piece in every.splitlines(keepends=True)[:-1]}
    assert ends == set(ENDS_A_LINE_TO_SOME) == {"\n", "\r", *netlog.CUT_A_LINE}
    as_they_are = {one for one in ends if one in json.dumps(one, ensure_ascii=False)}
    assert as_they_are == set("\x85\u2028\u2029")
    assert set(netlog.ENDS_NO_LINE.findall(every)) == as_they_are


def test_a_line_that_is_json_as_it_stands_is_cut_at_its_newline_and_nowhere_else():
    assert lines_of("uno\ndos\r\ntres\rcuatro\n") == ["uno", "dos", "tres", "cuatro", ""]
    assert lines_of("") == [""] and lines_of("\n\n") == ["", "", ""]
    # What is a line to `str.splitlines` and is inside a name to JSON.
    whole = '{"ssid": "a\x85b\u2028c\u2029d"}'
    assert len(whole.splitlines()) == 4
    assert lines_of(f"{whole}\n{whole}") == [whole, whole]
    # A line that the battery went in the middle of is no JSON, and is cut as it was:
    # what is left of it is not a record either way.
    unfinished = whole[:-2]
    assert lines_of(f"{whole}\n{unfinished}") == [whole, '{"ssid": "a', "b", "c", "d"]
    # One file may have both.
    assert lines_of(f'{whole}\n\x1e{{"a": 1}}\x0c\n[1]\u2028[2]') == [
        whole,
        "",
        '{"a": 1}',
        "[1]",
        "[2]",
    ]


def test_non_latin_ssids_are_written_readable(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_scan([ap(ssid="Panadería Ñandú 東京")])
    assert "Panadería Ñandú 東京" in path.read_text(encoding="utf-8")


def test_a_truncated_last_line_costs_only_itself(tmp_path, monkeypatch):
    # The battery dies mid-write: everything already written is still readable.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    log.record_scan([ap()])
    log.record_scan([ap(ssid="Cafe")])
    with path.open("a", encoding="utf-8") as f:
        f.write('{"time": "2026-09-05T00:00:01-03:00", "event": "scan", "netw')

    blocks = read_log(path)
    assert len(blocks) == 2
    assert [b.networks[0].ssid for b in blocks] == ["Home", "Cafe"]


def test_read_log_round_trips_every_field(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_scan([ap()], "wlan0")

    block = read_log(path)[0]
    assert block.is_scan and block.interface == "wlan0"
    assert block.time.isoformat() == "2026-09-05T00:00:00-03:00"
    network = block.networks[0]
    assert (network.ssid, network.bssid, network.channel, network.signal_dbm) == (
        "Home",
        "aa:bb:cc:dd:ee:ff",
        36,
        -47,
    )
    assert network.security == "psk" and network.signal_percent == 100


def test_read_log_of_an_empty_file(tmp_path):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    assert read_log(empty) == []


def test_read_jsonl_skips_what_is_not_a_record(tmp_path):
    path = tmp_path / "odd.jsonl"
    path.write_text('{"event": "scan", "networks": "not a list"}\n[1, 2]\n{"event": "scan"}\n')
    blocks = read_log(path)
    assert [b.event for b in blocks] == ["scan", "scan"]
    assert blocks[0].networks == [] and blocks[0].time is None


def test_find_open_networks_keeps_the_strongest_sighting(tmp_path, monkeypatch):
    stamps = iter(["2026-09-05T00:00:00-03:00", "2026-09-05T00:00:05-03:00"])
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    log.record_scan(
        [
            ap(ssid="Cafe", bssid="11:22:33:44:55:66", security="open", signal_dbm=-70),
            ap(ssid="Home", security="psk"),
        ]
    )
    log.record_scan(
        [
            ap(ssid="Cafe", bssid="11:22:33:44:55:66", security="open", signal_dbm=-40),
            ap(ssid="Plaza", bssid="11:22:33:44:55:77", security="open", signal_dbm=-85),
        ]
    )

    found = find_open_networks(path)
    assert [f.network.ssid for f in found] == ["Cafe", "Plaza"]  # sorted by signal
    assert found[0].network.signal_dbm == -40  # the best sighting
    assert found[0].time.isoformat() == "2026-09-05T00:00:05-03:00"
    assert "Home" not in [f.network.ssid for f in found]


def test_a_network_with_nothing_reported_reads_as_nulls(tmp_path):
    path = tmp_path / "odd.jsonl"
    path.write_text(
        '{"time": "2026-09-05T00:00:00-03:00", "event": "scan", "networks": ['
        '{"ssid": "Mystery", "bssid": null, "security": null,'
        ' "channel": null, "signal_dbm": null, "signal_percent": null}]}\n'
    )
    network = read_log(path)[0].networks[0]
    assert network.security is None and not network.open
    assert (network.bssid, network.channel, network.signal_dbm) == (None, None, None)
    assert network.signal_percent is None and network.key == "Mystery"
    assert not network.has_signal and network.strength == -999.0


def test_blank_lines_in_a_log_are_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "gappy.jsonl"
    NetworkLog(path).record_scan([ap()])
    with path.open("a", encoding="utf-8") as f:
        f.write("\n   \n")
    NetworkLog(path).record_scan([ap(ssid="Cafe")])
    assert [b.networks[0].ssid for b in read_log(path)] == ["Home", "Cafe"]


def test_a_record_knows_the_line_of_its_file_that_it_is_on(tmp_path):
    # As an editor counts them, and with the empty ones counted, the one that cannot be read
    # and the one that holds a record more than it should, as `jq --seq` and a form feed after
    # each had them. Whoever is told a line goes to look at it.
    rows = [
        "",
        '{"event": "scan", "cycle": 1}',
        "   ",
        '{"event": "scan", "cycle": ',
        '\x1e{"event": "scan", "cycle": 2}\x0c{"event": "scan", "cycle": 3}',
        '{"event": "mark", "number": 1, "interface": "a\u2028b"}\r',
        '{"event": "scan", "cycle": 4}',
    ]
    path = tmp_path / "paseo.jsonl"
    path.write_bytes("\n".join(rows).encode())
    read = read_log(path)
    assert [(one.cycle, one.line) for one in read] == [(1, 2), (2, 5), (3, 5), (None, 6), (4, 7)]
    # It is where the record was read and no part of what it says, and one that came off the
    # radio was read nowhere.
    assert read[0] == replace(read[0], line=None)
    assert NetworkLog(tmp_path / "otro.jsonl").record_scan([ap()]).line is None


def test_the_frequency_survives_where_a_channel_number_would_not(tmp_path, monkeypatch):
    # Channel 1 is 2412 MHz in 2.4 GHz and 5955 MHz in 6 GHz. Which band an
    # access point is on is what says how far a given signal puts it.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_scan(
        [
            ap(ssid="Vieja", frequency=2412),
            ap(ssid="Nueva", bssid="aa:bb:cc:dd:ee:02", frequency=5955),
        ]
    )
    old, new = read_log(path)[0].networks
    assert old.channel == new.channel == 1
    assert (old.frequency, new.frequency) == (2412, 5955)


def test_a_scan_carries_nothing_but_what_the_radio_heard(tmp_path, monkeypatch):
    # No interface state on a scan: a cycle that cannot be trusted is a
    # `scan_failed` record, so an empty scan is an empty street, nothing else.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    log.record_scan([ap()], "wlan0")
    log.record_scan([], "wlan0")
    full, empty = written(path)
    clock = {"time", "boot_id"}  # and `boottime`, beside a time that is not made up
    assert set(full) == set(empty) == {*clock, "event", "outing", "interface", "networks"}
    assert empty["networks"] == []


def test_an_association_records_its_frequency(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_connected("Home", "aa:bb:cc:dd:ee:ff", "wlan0", 5180, -47, 100)
    record = read_log(path)[0]
    assert record.frequency == 5180 and record.channel == 36


def test_has_signal_with_either_measure():
    from enodia.netlog import SeenNetwork

    dbm_only = SeenNetwork("A", None, None, None, -60, None)
    percent_only = SeenNetwork("B", None, None, None, None, 40)
    neither = SeenNetwork("C", None, None, None, None, None)
    assert dbm_only.has_signal and percent_only.has_signal and not neither.has_signal


def test_scan_failed_and_suspended_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    written = log.record_scan_failed("wlan0", "org.freedesktop.DBus.Error.AccessDenied")
    log.record_suspended(612.34)
    failed, slept = read_log(path)
    assert written == failed
    assert (failed.event, failed.interface, failed.reason) == (
        "scan_failed",
        "wlan0",
        "org.freedesktop.DBus.Error.AccessDenied",
    )
    assert (slept.event, slept.seconds) == ("suspended", 612.3)
    assert not failed.is_scan and not slept.is_scan  # neither counts as an observation


def test_a_mark_round_trips_with_its_number(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T17:52:10-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_mark(7, key=164)
    record = read_log(path)[0]
    assert (record.event, record.number, record.time.isoformat()) == (
        "mark",
        7,
        "2026-09-05T17:52:10-03:00",
    )
    assert written(path)[0]["key"] == 164
    assert not record.is_scan


def test_a_log_line_carrying_nan_is_not_a_record(tmp_path):
    # Python's json reads NaN and Infinity without complaint, and either would
    # poison every average it reached.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-05T17:00:00-03:00", "event": "scan", "networks": '
        '[{"ssid": "x", "bssid": "aa", "signal_dbm": NaN}]}\n'
        '{"time": "2026-09-05T17:01:00-03:00", "event": "scan", "networks": []}\n'
    )
    (only,) = read_log(path)
    assert only.time.minute == 1


def test_a_reading_that_overflows_to_infinity_is_not_a_reading(tmp_path):
    # Refusing the bare NaN and Infinity tokens is not enough, and this is the
    # hole it leaves: 1e400 is ordinary JSON, no parse_constant hook ever sees
    # it, and float() turns it into inf all the same. Every number read back
    # from a file is checked for being finite because of this line.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-05T17:00:00-03:00", "event": "scan", "networks": '
        '[{"ssid": "x", "bssid": "aa", "signal_dbm": 1e400, "frequency": 2412}]}\n'
    )
    (record,) = read_log(path)
    (network,) = record.networks
    assert network.signal_dbm is None
    assert network.frequency == 2412


def test_a_cycle_that_is_not_a_whole_number_counted_from_one_is_not_a_cycle(tmp_path):
    # `last_cycle` takes the max of these, and the monitor calls it in its own
    # constructor, so one hand-edited line used to stop the walk from starting
    # at all with a TypeError comparing a str to an int. A fraction is refused
    # rather than rounded: cycle 1.7 quietly becoming cycle 1 would fold a look
    # at one place into a look at another.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(
                {"time": "2026-09-05T17:00:00-03:00", "event": "scan", "cycle": bad, "networks": []}
            )
            for bad in ("oops", 1.7, 0, -1, None, True, [2], {"n": 1})
        )
        + "\n"
        + json.dumps(
            {"time": "2026-09-05T17:00:01-03:00", "event": "scan", "cycle": 4, "networks": []}
        )
        + "\n"
    )
    assert [record.cycle for record in read_log(path)] == [None] * 8 + [4]
    assert last_cycle(path) == 4


def test_a_mark_number_that_is_not_a_number_never_reaches_the_count(tmp_path):
    # The same arithmetic, in the other place that resumes an outing: the marks
    # already on the paper are counted on from, with a max over these.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"time": "2026-09-05T17:00:00-03:00", "event": "mark", "number": bad})
            for bad in ("oops", 2.5, 0)
        )
        + "\n"
        + json.dumps({"time": "2026-09-05T17:00:01-03:00", "event": "mark", "number": 3})
        + "\n"
    )
    numbers = [record.number for record in read_log(path)]
    assert numbers == [None, None, None, 3]
    assert max([0, *(n for n in numbers if n)]) == 3


def test_a_suspend_of_minus_three_seconds_is_not_a_suspend(tmp_path):
    path = tmp_path / "networks.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"time": "2026-09-05T17:00:00-03:00", "event": "suspended", "seconds": bad})
            for bad in ("oops", -3, None)
        )
        + "\n"
    )
    assert [record.seconds for record in read_log(path)] == [None, None, None]


def test_a_name_that_is_not_a_name_does_not_travel_to_the_report(tmp_path):
    # Nothing crashes on an SSID that came back as a list, which is worse than
    # if it did: it arrives in the report and prints there as ['x'].
    path = tmp_path / "networks.jsonl"
    path.write_text(
        json.dumps(
            {
                "time": "2026-09-05T17:00:00-03:00",
                "event": ["scan"],
                "interface": 5,
                "networks": [
                    {"ssid": ["x"], "bssid": 7, "signal_dbm": -50},
                    {"ssid": "Real", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": -60},
                ],
            }
        )
        + "\n"
    )
    (record,) = read_log(path)
    assert record.event == "" and not record.is_scan  # nothing that is not text is an event
    assert record.interface is None
    assert [(n.ssid, n.bssid) for n in record.networks] == [
        ("", None),
        ("Real", "aa:bb:cc:dd:ee:01"),
    ]


def test_a_measurement_keeps_its_fraction_and_an_identity_does_not():
    # The two answer differently on purpose. -47.5 dBm is a reading with a
    # fraction on it and truncating it loses nothing anybody was going to use.
    assert netlog.whole(-47.5) == -47
    assert integer(-47.5) is None
    assert integer(3) == 3 and integer(3.0) == 3


def test_a_signal_that_no_receiver_could_report_is_not_a_reading(tmp_path):
    # `signal_weight` raises ten to the dBm over thirty, so a dBm of 100000
    # arrived as an OverflowError out of an estimate that had no reason to
    # doubt its input. A plausible-looking 500 is worse: it never raises, it
    # just wins every weighting it is in.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        json.dumps(
            {
                "time": "2026-09-05T17:00:00-03:00",
                "event": "scan",
                "networks": [
                    {"ssid": "Loca", "bssid": "aa:bb:cc:dd:ee:01", "signal_dbm": 100000},
                    {"ssid": "Tambien", "bssid": "aa:bb:cc:dd:ee:02", "signal_percent": 300},
                    {"ssid": "Baja", "bssid": "aa:bb:cc:dd:ee:03", "signal_dbm": -900},
                    {"ssid": "Real", "bssid": "aa:bb:cc:dd:ee:04", "signal_dbm": -47},
                ],
            }
        )
        + "\n"
    )
    (record,) = read_log(path)
    assert [n.signal_dbm for n in record.networks] == [None, None, None, -47]
    assert [n.has_signal for n in record.networks] == [False, False, False, True]


def test_the_live_scan_goes_through_the_same_door_as_the_file():
    # A driver reporting nonsense is no more believable than an edited line, and
    # a walk writes what it heard straight into the file.
    written = seen_network(ap(ssid=["x"], signal_dbm=100000, signal_percent=300, frequency=10**9))
    assert written.ssid == ""
    assert written.signal_dbm is None and written.signal_percent is None
    assert written.frequency is None


def test_a_json_integer_of_four_hundred_digits_is_not_a_number(tmp_path):
    # float() refuses it rather than handing back an infinity, so the check for
    # being finite never got the chance to run.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-05T17:00:00-03:00", "event": "scan", "cycle": 1'
        + "0" * 400
        + ', "networks": [{"ssid": "X", "bssid": "aa", "frequency": 1'
        + "0" * 400
        + "}]}\n"
    )
    (record,) = read_log(path)
    assert record.cycle is None
    assert record.networks[0].frequency is None


def test_the_outing_of_a_log_that_is_not_there_is_nobodys(tmp_path):
    assert last_outing(tmp_path / "todavia-no.jsonl") is None


def test_a_timestamp_with_no_offset_is_not_a_timestamp(tmp_path):
    # Python refuses to compare a naive datetime with an aware one, so one
    # edited line without an offset did not cost itself: it took down every scan
    # in the file, out of the sort that puts them in the order they happened.
    assert parse_timestamp("2026-09-17T17:00:00") is None
    assert parse_timestamp("no es una hora") is None
    assert parse_timestamp("2026-09-17T17:00:00-03:00") is not None
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-17T17:00:00", "event": "scan", "cycle": 1, "networks": []}\n'
        '{"time": "2026-09-17T17:00:01-03:00", "event": "scan", "cycle": 2, "networks": []}\n'
    )
    assert [record.time is None for record in read_log(path)] == [True, False]


def test_a_connected_flag_that_is_not_a_flag_is_not_an_association():
    # "false" is a non-empty string, and bool() of one is True, so a field that
    # meant the opposite of what it said used to arrive as an association.
    assert network_from_json({"ssid": "X", "connected": "false"}).connected is False
    assert network_from_json({"ssid": "X", "connected": 1}).connected is False
    assert network_from_json({"ssid": "X", "connected": True}).connected is True


def test_a_log_of_several_walks_is_read_one_walk_at_a_time(tmp_path):
    path = tmp_path / "networks.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(
                {
                    "time": f"2026-09-{day}T17:00:00-03:00",
                    "event": "scan",
                    "outing": walk,
                    "networks": [],
                }
            )
            for day, walk in (("17", "aaaa1111"), ("17", "aaaa1111"), ("18", "bbbb2222"))
        )
        + "\n"
    )
    records = read_log(path)
    assert outings(records) == ["aaaa1111", "bbbb2222"]
    assert len(records_for_outing(records, "aaaa1111")) == 2
    assert len(records_for_outing(records, "bbbb2222")) == 1
    assert len(records_for_outing(records)) == 1  # the last one, with none asked for
    assert records_for_outing(records, "no-existe") == []
    assert records_for_outing([]) == []


def test_a_walk_is_named_at_random_and_keeps_its_name(tmp_path):
    # Four bytes of it were enough for the walks of one person, and a map can have those of
    # many: among ten thousand, two would have shared one once in eighty-six maps.
    names = {NetworkLog(tmp_path / "paseo.jsonl").outing for _ in range(100)}
    assert len(names) == 100
    assert all(re.fullmatch("[0-9a-f]{32}", name) for name in names)


WALKS = ("3f9a2c1d5b7e80461c2d3e4f5a6b7c8d", "3f9b0000", "", "old11111")


@pytest.mark.parametrize(
    ("wanted", "found"),
    [
        (WALKS[0], WALKS[0]),
        ("3f9a2c1d", WALKS[0]),
        ("3f9a", WALKS[0]),
        ("o", "old11111"),
        # The beginning of two is the name of neither, and so is that of none.
        ("3f9", "3f9"),
        ("cccc", "cccc"),
        # A walk from before they were named, and not the only one that begins with nothing.
        ("", ""),
    ],
)
def test_a_walk_is_meant_by_the_beginning_of_its_name(wanted, found):
    assert outing_called(WALKS, wanted) == found
    assert outing_called(WALKS[:1], "") == ""
    assert outing_called(["3f9a", WALKS[0]], "3f9a") == "3f9a"


def test_a_name_is_told_by_its_first_digits_where_it_is_one_of_ours():
    whole = WALKS[0]
    assert outing_shown(whole) == "3f9a2c1d"
    assert outing_shown(f"2026-12-27T19:04:34-03:00/{whole}") == (
        "2026-12-27T19:04:34-03:00/3f9a2c1d"
    )
    # Whatever is shown is what `--outing` takes.
    assert outing_called(WALKS, outing_shown(whole)) == whole
    for other in ("3f9b0000", "outing-ae6c33f3ab5f", "", "otra vez/2", f"{whole}0", f"x{whole}"):
        assert outing_shown(other) == other
    assert outing_shown(f"\x1b[2J/{whole}") == "\\x1b[2J/3f9a2c1d"


def test_a_log_written_before_the_token_existed_holds_one_walk_called_nothing(tmp_path):
    # No special case anywhere: an old file holds exactly one walk, named "".
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-17T17:00:00-03:00", "event": "scan", "networks": []}\n'
        '{"time": "2026-09-17T17:00:05-03:00", "event": "scan", "networks": []}\n'
    )
    records = read_log(path)
    assert outings(records) == [""]
    assert records_for_outing(records) == records


def test_a_record_that_lost_its_token_does_not_become_a_walk_of_its_own(tmp_path):
    # One line that lost its outing, to an editor or a half-written flush, used
    # to open a walk called "" at the end of the file, and that walk became the
    # one read by default. It belongs to the walk in force where it sits.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-17T17:00:00-03:00", "event": "scan", "outing": "aaaa1111", '
        '"networks": []}\n'
        '{"time": "2026-09-17T17:00:05-03:00", "event": "scan", "networks": []}\n'
    )
    records = read_log(path)
    assert outings(records) == ["aaaa1111"]
    assert last_outing(path) == "aaaa1111"
    assert records_for_outing(records) == records  # the two definitions agree

    # And the old prefix of a file that later started writing tokens is its own
    # walk, the one called "", which is what a whole legacy log is.
    path.write_text(
        '{"time": "2026-09-16T17:00:00-03:00", "event": "scan", "networks": []}\n'
        '{"time": "2026-09-17T17:00:00-03:00", "event": "scan", "outing": "aaaa1111", '
        '"networks": []}\n'
    )
    records = read_log(path)
    assert outings(records) == ["", "aaaa1111"]
    assert len(records_for_outing(records, "")) == 1


# --- one record, written and read by a pair ------------------------------------------


def test_a_record_written_and_read_again_is_the_same_record():
    # The pair is the point. A log is written by one of these and read by the
    # other, and anything they disagree about is a field that leaves by one door
    # and comes back a different shape, which is where `--export-public` kept
    # finding its bugs while it was reading the raw file behind both of them.
    when = parse_timestamp("2026-09-14T17:45:03-03:00")
    networks = [
        SeenNetwork("Casa", "aa:bb:cc:dd:ee:ff", "wpa2", 2412, -47, 55, False, 3150),
        SeenNetwork("", None, None, None, None, 30, False),
    ]
    for record in (
        LogRecord(
            event="scan",
            time=when,
            outing="3f9a2b10",
            interface="wlan0",
            cycle=7,
            networks=networks,
            swept=frozenset({2412, 2437, 5180}),
        ),
        LogRecord(event="scan", time=when, outing="3f9a2b10", networks=[], swept=frozenset()),
        LogRecord(
            event="scan",
            time=when,
            outing="3f9a2b10",
            networks=networks,
            asked=frozenset({2412, 5180}),
            swept=frozenset({2412, 2437, 5180}),
            took_ms=334,
        ),
        # The first scan of a run that is followed, and what the run said after it.
        LogRecord(
            event="scan",
            time=when,
            outing="3f9a2b10",
            cycle=1,
            networks=networks,
            capture={"sweep": "busy"},
            ways=WAYS,
        ),
        LogRecord(
            event="answer",
            time=when,
            outing="3f9a2b10",
            cycle=1,
            said={"found": HERE, "shown": HERE, "going": "bicycle"},
        ),
        LogRecord(event="new", time=when, outing="3f9a2b10", interface="wlan0", networks=networks),
        LogRecord(
            event="connected",
            time=when,
            outing="3f9a2b10",
            interface="wlan0",
            ssid="Casa",
            bssid="aa:bb:cc:dd:ee:ff",
            frequency=5180,
            signal_dbm=-47,
            signal_percent=100,
        ),
        LogRecord(event="disconnected", time=when, outing="3f9a2b10", interface="wlan0"),
        LogRecord(
            event="scan_failed",
            time=when,
            outing="3f9a2b10",
            interface="wlan0",
            reason="radio soft blocked (rfkill)",
        ),
        LogRecord(event="suspended", time=when, outing="3f9a2b10", seconds=42.5),
        LogRecord(event="mark", time=when, outing="3f9a2b10", number=3, key=164),
        LogRecord(event="button_lost", time=when, outing="3f9a2b10", reason="SYN_DROPPED"),
    ):
        assert _record_from_json(record_to_json(record)) == record


def test_a_mark_keeps_the_key_it_was_pressed_with_when_it_is_read_back(tmp_path, monkeypatch):
    # The one field the writer wrote and the reader dropped, which is why the
    # export had to go behind the type to the raw file to keep it.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_mark(3, 164)
    (record,) = read_log(path)
    assert (record.number, record.key) == (3, 164)


def test_a_mark_pressed_by_no_key_at_all_says_nothing_about_a_key(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    NetworkLog(path).record_mark(3)
    assert "key" not in written(path)[0]
    assert read_log(path)[0].key is None


def test_a_scan_that_heard_nothing_still_writes_that_it_heard_nothing(tmp_path, monkeypatch):
    # An empty list is a street with no Wi-Fi on it, and a missing field is a
    # scan that never happened. They are not the same reading.
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: "2026-09-05T00:00:00-03:00")
    path = tmp_path / "networks.jsonl"
    log = NetworkLog(path)
    log.record_scan([], "wlan0", 1)
    log.record_suspended(2.0)
    scan, suspended = written(path)
    assert scan["networks"] == []
    assert "networks" not in suspended


def test_a_line_that_is_json_and_cannot_be_used_is_counted_and_junk_is_not(tmp_path):
    # Junk costs only itself. A line that parses as JSON and carries a number
    # nothing here can represent was a record somebody's walk wrote, and a
    # reader that drops it without a word makes the file quietly shorter.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-14T17:45:03-03:00", "event": "scan", "networks": []}\n'
        "no es json\n"
        "\n"
        '{"time": "2026-09-14T17:46:03-03:00", "event": "scan", "signal_dbm": NaN}\n'
    )
    records, lost = read_log_counting(path)
    assert (len(records), lost) == (1, 1)
    assert read_log(path) == records


def test_json_that_is_not_a_record_at_all_is_a_line_that_could_not_be_used(tmp_path):
    # `[1, 2, 3]` parses and is not a record, which makes it a line this cannot
    # use as much as one carrying a NaN is. Counting only the second made the
    # number smaller than the reason for having it.
    path = tmp_path / "networks.jsonl"
    path.write_text('[1, 2, 3]\n"hola"\n42\nno es json\n')
    assert read_log_counting(path) == ([], 3)


def test_a_count_is_written_with_the_noun_it_counts():
    # "1 outings" was the first line of the report on the first real map.
    assert counted(1, "network") == "1 network"
    assert [counted(n, "network") for n in (0, 2, 31)] == [
        "0 networks",
        "2 networks",
        "31 networks",
    ]
    assert counted(1, "stretch", "stretches") == "1 stretch"
    assert counted(31, "stretch", "stretches") == "31 stretches"


def test_how_long_is_in_seconds_and_then_in_minutes():
    # Ten seconds are some way on foot, and after two minutes they are no longer the point.
    assert [how_long(seconds) for seconds in (0.0, 1.4, 84.0, 119.0)] == [
        "0 s",
        "1 s",
        "84 s",
        "119 s",
    ]
    assert [how_long(seconds) for seconds in (120.0, 725.0, 7200.0)] == [
        "2 min",
        "12 min",
        "120 min",
    ]


def test_a_name_is_shown_with_whatever_is_not_printable_written_out():
    # A name is a stranger's to choose. One with an escape sequence in it
    # cleared the terminal it was listed on, and one with a newline wrote a row
    # of its own into a report.
    assert shown("Casa Rivas") == "Casa Rivas"
    assert shown("Ñandú 📶 café") == "Ñandú 📶 café"
    assert shown("\x1b[2J\x1b[31mgone") == "\\x1b[2J\\x1b[31mgone"
    assert shown("one\ntwo\rthree\tfour") == "one\\ntwo\\rthree\\tfour"
    assert shown("\x9b31m and \x7f") == "\\x9b31m and \\x7f"
    # The ones that turn the direction of the text round, or end a line where
    # no newline is.
    assert shown("abc\u202edef") == "abc\\u202edef"
    assert shown("a\u2028b") == "a\\u2028b"
    assert shown("") == ""
    # A space of another width moves nothing but itself, and is left alone: a
    # name written in Japanese has an ideographic one in the middle.
    assert shown("ホーム\u3000Wi-Fi") == "ホーム\u3000Wi-Fi"
    assert shown("Casa\xa0Rivas\x1b[0m") == "Casa\xa0Rivas\\x1b[0m"
    everything = shown("".join(map(chr, range(0x3100))))
    assert all(ch.isprintable() or unicodedata.category(ch) == "Zs" for ch in everything)
    assert not any(unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") for ch in everything)


# --- the clock nothing sets ----------------------------------------------------


def test_a_record_carries_the_shared_clock_and_a_press_when_it_happened(tmp_path):
    log = NetworkLog(tmp_path / "walk.jsonl")
    before = netlog.boottime()
    log.record_mark(1, ago=2.0)
    (record,) = read_log(log.path)
    assert record.boot_id == netlog.boot_id() and record.boot_id
    assert before is not None and record.boottime is not None and record.time is not None
    # Each is to the millisecond, and 31.926 - 33.926 is a hair more than two seconds.
    assert -2.0 <= round(record.boottime - before, 3) < 0.0
    now = datetime.now().astimezone()
    assert 1.9 < (now - record.time).total_seconds() < 4.0


def test_a_record_of_now_has_both_clocks_with_no_log_to_go_in():
    one = netlog.record_now("scan", cycle=3, boot_id="b1")
    assert (one.event, one.cycle, one.boot_id, one.outing) == ("scan", 3, "b1", None)
    assert one.time is not None and one.time.tzinfo is not None and one.boottime is not None


def test_a_machine_without_that_clock_writes_none(tmp_path, monkeypatch):
    monkeypatch.setattr(netlog, "time", object())
    monkeypatch.setattr(netlog, "BOOT_ID", tmp_path / "none")
    log = NetworkLog(tmp_path / "walk.jsonl")
    log.record_mark(1)
    assert not {"boottime", "boot_id"} & set(json.loads(log.path.read_text(encoding="utf-8")))


def test_milliseconds_survive_the_file_and_a_whole_second_stays_one():
    for stamp in ("2026-09-05T17:00:03.250-03:00", "2026-09-05T17:00:03-03:00"):
        assert record_to_json(_record_from_json({"event": "mark", "time": stamp}))["time"] == stamp


def card(interface, **said):
    return {"interface": interface, "id": "1:2", **said}


def cards_of(path):
    """The scans of a log that say what recorded it, each with its cards, by their place."""
    return {
        at: [(radio["interface"], radio["id"]) for radio in one.capture["radios"]]
        for at, one in enumerate(read_log(path))
        if one.capture is not None
    }


def test_a_card_that_comes_into_a_walk_is_described_at_its_first_scan(tmp_path):
    # One plugged in half way was in no description: two cards in the log, and one in what
    # it said it was made with. One that goes and comes back is looked at again, since
    # what is back under a name may be another card, and said again only if it is.
    there, asked = [card("wlan0")], []

    def cards():
        asked.append(len(there))
        return {"radios": list(there), "wifi_cards": None}

    said = {"radios": list(there), "wifi_cards": None, "sweep": "busy"}
    path = tmp_path / "walk.jsonl"
    log = NetworkLog(path, capture=said, cards=cards)
    log.record_scan([], "wlan0")
    log.record_scan([], "wlan0")
    assert asked == [] and cards_of(path) == {0: [("wlan0", "1:2")]}
    there.append(card("wlan1"))
    log.record_scan([], "wlan1")  # 2
    log.record_scan([], "wlan0")
    log.record_scan([], "wlan1")
    assert asked == [2] and cards_of(path)[2] == [("wlan0", "1:2"), ("wlan1", "1:2")]
    assert read_log(path)[2].capture["sweep"] == "busy"  # and the rest as it was said
    log.record_scan_failed("wlan1", "gone")
    log.record_scan([], "wlan1")  # 6: the same, back
    log.record_scan_failed(None, "no Wi-Fi interface found")
    log.record_scan([], "wlan0")
    assert asked == [2, 2, 2] and list(cards_of(path)) == [0, 2]
    there[1] = card("wlan1", id="3:4")
    log.record_scan([], "wlan1")  # 9: another, under the name of the first
    assert cards_of(path)[9] == [("wlan0", "1:2"), ("wlan1", "3:4")]
    # One that cannot be described is asked about once, and what was said of it stands.
    del there[1]
    log.record_scan_failed("wlan1", "gone")
    log.record_scan([], "wlan1")
    log.record_scan([], "wlan1")
    assert asked == [2] * 4 + [1] and list(cards_of(path)) == [0, 2, 9]


def test_a_card_changed_for_another_between_two_scans_is_told_by_its_number(tmp_path):
    # With a scan a minute there is time for it, and none fails to say that it was gone.
    numbers, there, asked = {"wlan0": "3"}, [card("wlan0")], []

    def cards():
        asked.append(numbers["wlan0"])
        return {"radios": list(there), "wifi_cards": None}

    path = tmp_path / "walk.jsonl"
    log = NetworkLog(path, capture={"radios": there[:]}, cards=cards, number=numbers.get)
    log.record_scan([], "wlan0")
    there[0] = card("wlan0", id="3:4")
    numbers["wlan0"] = "7"
    log.record_scan([], "wlan0")  # 1
    log.record_scan([], "wlan0")
    assert asked == ["7"] and cards_of(path)[1] == [("wlan0", "3:4")]
    numbers["wlan0"] = "8"  # the same one, taken out and put back, or its driver loaded again
    log.record_scan([], heard_by=("wlan0",))
    log.record_scan([], heard_by=("wlan0",))
    assert asked == ["7", "8"] and list(cards_of(path)) == [0, 1]


def test_a_card_that_comes_among_others_that_scan_as_one_is_described_there(tmp_path):
    # The scans of `--locate --watch` name no card: they are what all of them heard. The
    # ones that answered are told apart, and one that is not among them could not scan.
    there, asked = [card("wlan0"), card("wlan1")], []

    def cards():
        asked.append(len(there))
        return {"radios": list(there), "wifi_cards": None}

    path = tmp_path / "watch.jsonl"
    log = NetworkLog(path, capture={"radios": there[:1]}, cards=cards)
    log.record_scan([], heard_by=("wlan0",))
    log.record_scan([], heard_by=("wlan0", "wlan1"))  # 1: it comes in
    log.record_scan([], heard_by=("wlan0", "wlan1"))
    assert asked == [2] and cards_of(path)[1] == [("wlan0", "1:2"), ("wlan1", "1:2")]
    log.record_scan([], heard_by=("wlan0",))
    log.record_scan([], heard_by=("wlan0", "wlan1"))  # 4: it is back, and is the same
    assert asked == [2, 2] and list(cards_of(path)) == [0, 1]
    log.record_scan([], heard_by=("wlan0",))
    there[1] = card("wlan1", id="3:4")
    log.record_scan([], heard_by=("wlan0", "wlan1"))  # 6: and here it is another
    assert cards_of(path)[6] == [("wlan0", "1:2"), ("wlan1", "3:4")]
    log.record_scan([])  # of whoever does not say which, nothing is made
    log.record_scan([], heard_by=("wlan0", "wlan1"))
    assert asked == [2, 2, 2] and list(cards_of(path)) == [0, 1, 6]


def test_what_a_scan_says_recorded_it_has_both_what_was_asked_for_and_the_cards(tmp_path):
    path = tmp_path / "walk.jsonl"
    both = {"radios": [card("wlan0"), card("wlan1")], "wifi_cards": ["a", "b"]}
    log = NetworkLog(path, capture={"radios": None, "sweep": "busy"}, cards=lambda: both)
    log.record_scan([], "wl\udcf1")  # with a name that is no text, and no card of it
    log.captures({"radios": [card("wlan0")], "sweep": "all"})
    log.record_scan([], "wlan1")
    assert [one.capture for one in read_log(path)] == [
        {"radios": None, "sweep": "busy"},
        {**both, "sweep": "all"},
    ]
    plain = NetworkLog(tmp_path / "plain.jsonl", cards=lambda: both)
    plain.record_scan([], "wlan0")  # of a log that says nothing of itself, nothing is asked
    assert read_log(plain.path)[0].capture is None
