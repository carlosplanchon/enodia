"""Tests for giving a notebook's crossings the coordinates a GPS had as they were passed."""

import json
from datetime import UTC, datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path

import pytest
from conftest import no_room_past

from enodia import geotag
from enodia.geotag import (
    Fix,
    GeotagError,
    LiveGps,
    format_geotagging,
    geotag_notebook,
    geotagged_path,
    gps_during,
    moment_of,
    position_at,
    read_gps,
    write_geotagged,
)
from enodia.reconcile import NotebookError
from enodia.streets import distance_metres

TZ = timezone(timedelta(hours=-3))
START = datetime(2026, 9, 5, 17, 0, 0, tzinfo=TZ)
FREIRE = (-34.9000, -56.2000)  # Agraciada y Freire
SOLARI = (-34.9010, -56.1980)  # Agraciada y Solari, some 210 m away
KIOSK = (-34.9005, -56.2005)


def at(seconds):
    return START + timedelta(seconds=seconds)


def jsonl(path, records):
    path.write_text("".join(json.dumps(one) + "\n" for one in records), encoding="utf-8")
    return path


def walk_records(marks=(), outing="o1", start=0):
    """One outing: a scan every five seconds for five minutes, and the button's marks."""
    scans = [
        {
            "time": at(second).isoformat(timespec="seconds"),
            "event": "scan",
            "outing": outing,
            "cycle": cycle,
            "networks": [],
        }
        for cycle, second in enumerate(range(start, start + 300, 5), 1)
    ]
    presses = [
        {
            "time": at(second).isoformat(timespec="seconds"),
            "event": "mark",
            "number": number,
            "outing": outing,
        }
        for number, second in marks
    ]
    return scans + presses


def walk(tmp_path, marks=()):
    return jsonl(tmp_path / "paseo.jsonl", walk_records(marks))


def notebook(tmp_path, text, name="libreta.txt"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="")
    return path


def tpv(seconds, lat, lon, eph=4.0, arrived=0.3, **more):
    """One of gpsd's reports, as asterpipe logs it: GNSS time in UTC, arrival in local time."""
    when = at(seconds).astimezone(UTC)
    fields = {
        "class": "TPV",
        "mode": 3,
        "time": when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "lat": lat,
        "lon": lon,
        "eph": eph,
    }
    if arrived is not None:
        fields["received"] = (at(seconds) + timedelta(seconds=arrived)).isoformat(
            timespec="milliseconds"
        )
    return {**fields, **more}


def route(legs, skip=(), **kwargs):
    """A report a second along straight legs, [(second, (lat, lon)), ...], but the `skip`ped."""
    reports = []
    for (first, here), (last, there) in pairwise(legs):
        for second in range(first, last):
            share = (second - first) / (last - first)
            lat = here[0] + share * (there[0] - here[0])
            lon = here[1] + share * (there[1] - here[1])
            if second not in skip:
                reports.append(tpv(second, lat, lon, **kwargs))
    final, where = legs[-1]
    if final not in skip:
        reports.append(tpv(final, *where, **kwargs))
    return reports


def gps(tmp_path, reports, name="gps.jsonl"):
    path = tmp_path / name
    path.write_text(
        "".join((one if isinstance(one, str) else json.dumps(one)) + "\n" for one in reports),
        encoding="utf-8",
    )
    return path


# Freire, Solari, back to Freire, and on to the kiosk: at Freire at 10 and 150 seconds.
THERE_AND_BACK = [
    (0, (-34.9000, -56.2010)),
    (10, FREIRE),
    (80, SOLARI),
    (150, FREIRE),
    (190, KIOSK),
]


# --- reading the GPS ----------------------------------------------------------


def test_only_reports_with_a_position_are_read(tmp_path):
    path = gps(
        tmp_path,
        [
            {"class": "VERSION", "release": "3.28"},
            {"class": "SKY", "time": "2026-09-05T20:00:00.000Z", "hdop": 0.9},
            tpv(0, *FREIRE, mode=1),  # still looking
            tpv(1, *FREIRE, time=None),  # no date known yet
            tpv(2, 95.0, -56.2),  # no such latitude
            tpv(3, *FREIRE, time="2026-09-05T20:00:03"),  # no offset: no one moment
            '{"class":"TPV","mode":3,"time":"2026-09-05T20:00:04.000Z","lat":NaN,"lon":-56.2}',
            "[1, 2, 3]",
            tpv(5, *FREIRE),
            '{"class":"TPV","mode":3,"time":"2026-09-05T20:00:0',  # the battery went
        ],
    )
    assert [fix.time for fix in read_gps(path)] == [at(5)]


def test_an_epoch_reported_again_and_again_is_one_position_arriving_with_the_first(tmp_path):
    path = gps(
        tmp_path,
        [
            tpv(0, *FREIRE, eph=9.0, arrived=0.5),
            tpv(0, *FREIRE, eph=6.0, arrived=0.2),
            tpv(0, *FREIRE, eph=4.0, arrived=0.9),
        ],
    )
    (fix,) = read_gps(path)
    assert fix.eph == 4.0  # the last report, written with the whole epoch heard
    assert fix.received == at(0.2)


def test_positions_come_back_in_the_order_they_were_taken_and_without_arrivals_too(tmp_path):
    # gpspipe -w writes no arrival time, and a phone replaying a queue sends old ones late.
    path = gps(tmp_path, [tpv(2, *FREIRE, arrived=None), tpv(1, *SOLARI, arrived=None)])
    fixes = read_gps(path)
    assert [fix.time for fix in fixes] == [at(1), at(2)]
    assert all(fix.received is None for fix in fixes)


def test_a_report_is_a_line_to_each_way_of_reading_the_log(tmp_path):
    # gpsd says in each report which device it is of, by a name that is the system's.
    # With what ends a line to `str.splitlines` in it, the whole log lost that position
    # and the log read as it grows, which cuts at newlines, did not.
    odd = json.dumps({**tpv(1, *SOLARI), "device": "/dev/gps\u2028uno\x85"}, ensure_ascii=False)
    path = gps(tmp_path, [tpv(0, *FREIRE)])
    live = LiveGps(path)
    also(path, odd + "\n", tpv(2, *KIOSK))
    assert live.read() and [fix.time for fix in live.fixes] == [at(1), at(2)]
    assert [fix.time for fix in read_gps(path)] == [at(0), at(1), at(2)]
    assert read_gps(path)[1:] == live.fixes


# --- where the GPS was ----------------------------------------------------------


def also(path, *reports):
    """What a GPS that is still going writes next: whole reports, or the text as it is."""
    with path.open("a", encoding="utf-8") as log:
        for one in reports:
            log.write(one if isinstance(one, str) else json.dumps(one) + "\n")


def test_a_log_still_being_written_is_read_from_where_it_was_and_only_once(tmp_path):
    path = gps(tmp_path, route([(0, FREIRE), (5, SOLARI)]))
    live = LiveGps(path)
    assert not live.read() and live.fixes == []  # what it held already is of before
    also(path, tpv(6, *SOLARI), {"class": "SKY"}, "not JSON\n", tpv(7, *KIOSK))
    assert live.read()
    assert [(one.time, (one.lat, one.lon)) for one in live.fixes] == [
        (at(6), SOLARI),
        (at(7), KIOSK),
    ]
    assert not live.read() and len(live.fixes) == 2
    # And from then on it reads as the whole of it does.
    also(path, tpv(8, *KIOSK, eph=9.0))
    assert live.read() and live.fixes == read_gps(path)[-3:]


def test_a_report_half_written_waits_for_the_rest_of_it(tmp_path):
    path = gps(tmp_path, [])
    live = LiveGps(path)  # empty, as asterpipe makes it before the phone sends anything
    whole = json.dumps(tpv(1, *FREIRE))
    also(path, whole[:40])
    assert not live.read()
    also(path, whole[40:])
    assert not live.read()  # nothing says that it is all there until the line ends
    also(path, "\n" + whole[:10])
    assert live.read() and [one.time for one in live.fixes] == [at(1)]


def test_an_epoch_told_again_while_it_is_followed_is_no_new_position(tmp_path):
    # Ten reports to each second from some phones. The last is kept, with when the first
    # arrived, and none after the first is news that the GPS is still going.
    path = gps(tmp_path, [])
    live = LiveGps(path)
    also(path, tpv(1, *FREIRE, eph=30.0, arrived=0.2, received_boottime=101.2, boot_id="b1"))
    assert live.read()
    also(path, tpv(1, *SOLARI, eph=5.0, arrived=0.9, received_boottime=101.9, boot_id="b1"))
    assert not live.read()
    (one,) = live.fixes
    assert (one.lat, one.lon) == SOLARI and one.eph == 5.0
    assert (one.received - at(1)).total_seconds() == pytest.approx(0.2) and one.boottime == 101.2
    # One the phone sends late goes where its time puts it.
    also(path, tpv(3, *KIOSK), tpv(2, *KIOSK))
    assert live.read() and [one.time for one in live.fixes] == [at(1), at(2), at(3)]


def test_a_log_begun_again_or_gone_does_not_stop_who_is_reading_it(tmp_path):
    path = gps(tmp_path, route([(0, FREIRE), (60, SOLARI)]))
    live = LiveGps(path)
    also(path, tpv(61, *SOLARI), '{"class": "TPV", "ti')
    assert live.read()
    path.unlink()
    assert not live.read() and len(live.fixes) == 1
    # asterpipe started again under the same name: shorter, and all of it is new. The half
    # of a line that the other one left is not the start of this one's.
    gps(tmp_path, [tpv(70, *KIOSK)])
    assert live.read() and [one.time for one in live.fixes] == [at(61), at(70)]


def test_only_the_log_of_a_gps_is_followed(tmp_path):
    with pytest.raises(GeotagError, match=r"paseo.jsonl: not the log of a GPS. It is read as"):
        LiveGps(walk(tmp_path))
    with pytest.raises(FileNotFoundError):
        LiveGps(tmp_path / "no.jsonl")


def test_the_positions_of_a_walk_are_found_in_a_log_of_many_without_reading_it(
    tmp_path, monkeypatch
):
    # asterpipe adds to one file for as long as it is given the same name, so a
    # walk is a few minutes somewhere in weeks of it. Three hours here, with a
    # line of something else and one cut short beside every position.
    beside = [json.dumps({"class": "SKY", "satellites": []}), '{"class": "TPV", "mo']
    log = gps(
        tmp_path,
        [row for second in range(0, 10_800, 2) for row in (tpv(second, *FREIRE), *beside)],
    )
    read = []
    real = geotag._fix_from
    monkeypatch.setattr(geotag, "_fix_from", lambda fields: read.append(1) or real(fields))
    found = gps_during(log, at(3600), at(5400))
    assert len(read) < 3 * geotag.GPS_LOOKS
    arrived = [one.received for one in found if one.received is not None]
    assert len(arrived) == len(found) > 400 and arrived == sorted(arrived)
    # From one end of the half hour to the other, and nothing outside of it.
    assert at(3600) <= arrived[0] <= at(3610) and at(5390) <= arrived[-1] <= at(5400)
    # Before the log, after it, and between two of its lines.
    for began, ended in ((-900, -600), (10_900, 11_500), (7200.4, 7201.9)):
        assert gps_during(log, at(began), at(ended)) == []


def test_a_walk_with_few_positions_beside_it_gets_every_one_of_them(tmp_path):
    reports = [tpv(second, *FREIRE, arrived=None) for second in (0, 30, 60, 90)]
    # By the GPS's own time where the log does not say when each one arrived,
    # and the first and the last moment of the walk are the walk's.
    log = gps(tmp_path, [{"class": "VERSION"}, *reports, {"class": "TPV", "mode": 1}])
    assert [one.time for one in gps_during(log, at(30), at(90))] == [at(30), at(60), at(90)]
    assert [one.time for one in gps_during(log, at(-5), at(0))] == [at(0)]
    assert gps_during(gps(tmp_path, [], "vacio.jsonl"), at(0), at(90)) == []


def test_a_report_nested_deeper_than_is_read_costs_only_itself(tmp_path):
    # Python reads JSON by calling itself and stops at some depth, with an error that is
    # no ValueError: one line of brackets in the log ended the reading of all of it, by
    # each of the three ways there are of reading one.
    deep = '{"class": "SKY", "satellites": ' + "[" * 200_000 + "]" * 200_000 + "}\n"
    path = gps(tmp_path, [tpv(0, *FREIRE)])
    live = LiveGps(path)
    also(path, deep, tpv(1, *SOLARI), deep, tpv(2, *KIOSK))
    assert live.read() and [fix.time for fix in live.fixes] == [at(1), at(2)]
    assert [fix.time for fix in read_gps(path)] == [at(0), at(1), at(2)]
    assert [fix.time for fix in gps_during(path, at(-5), at(5))] == [at(0), at(1), at(2)]


def fixes(*seconds_and_places, eph=(None, None)):
    return [
        Fix(at(second), lat, lon, error)
        for (second, (lat, lon)), error in zip(seconds_and_places, eph, strict=False)
    ]


def test_a_moment_between_two_positions_is_placed_in_proportion():
    found, why = position_at(fixes((0, FREIRE), (1, SOLARI), eph=(3.0, 5.0)), at(0.25))
    assert why == "" and found is not None
    assert found.lat == pytest.approx(FREIRE[0] + 0.25 * (SOLARI[0] - FREIRE[0]))
    assert found.lon == pytest.approx(FREIRE[1] + 0.25 * (SOLARI[1] - FREIRE[1]))
    assert found.eph == 5.0  # the worse of the two


def test_a_moment_on_a_position_is_that_position():
    track = fixes((0, FREIRE), (1, SOLARI))
    assert position_at(track, at(1)) == (track[1], "")


def test_across_a_gap_the_gps_says_nothing_rather_than_cut_a_corner():
    found, why = position_at(fixes((0, FREIRE), (5, SOLARI)), at(2))
    assert found is None
    assert why == "the GPS has no position between 17:00:00 and 17:00:05"


def test_outside_the_log_it_says_where_the_log_begins_or_ends():
    track = fixes((10, FREIRE), (11, SOLARI))
    assert position_at(track, at(5)) == (None, "the GPS log only begins at 17:00:10")
    assert position_at(track, at(20)) == (None, "the GPS log ends at 17:00:11")
    # A log of another day says which day.
    assert position_at(track, at(86_400)) == (None, "the GPS log ends at 2026-09-05 17:00:11")
    assert position_at([], at(0)) == (None, "the GPS log has no position in it")


def test_a_time_to_the_second_stands_for_the_middle_of_its_second():
    assert moment_of(at(10)) == at(10.5)
    assert moment_of(at(10.25)) == at(10.25)  # a time that says more is taken at its word


# --- the notebook ---------------------------------------------------------------


def test_button_marks_are_placed_where_the_gps_was_half_a_second_after_them(tmp_path):
    log = walk(tmp_path, marks=[(1, 10), (2, 80)])
    nb = notebook(tmp_path, "#1 Agraciada y Freire\n#2 Agraciada y Solari\n")
    result = geotag_notebook(log, nb, gps(tmp_path, route([(0, FREIRE), (100, SOLARI)])))
    for line, second in ((1, 10.5), (2, 80.5)):
        share = second / 100
        assert result.found[line] == pytest.approx(
            (
                FREIRE[0] + share * (SOLARI[0] - FREIRE[0]),
                FREIRE[1] + share * (SOLARI[1] - FREIRE[1]),
            )
        )
    assert result.skipped == []


def test_the_notebooks_times_are_on_the_walks_day_and_in_its_time_zone(tmp_path):
    # The GPS is in UTC and the notebook in Montevideo's time, three hours behind.
    # Read in any other zone, no crossing falls inside the five minutes of the log.
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    path = gps(tmp_path, route(THERE_AND_BACK))
    result = geotag_notebook(walk(tmp_path), nb, path)
    assert sorted(result.found) == [1, 2]
    assert distance_metres(*result.found[2], *SOLARI) < 3.0


def test_a_place_passed_twice_is_where_its_passes_put_it_on_every_line(tmp_path):
    nb = notebook(
        tmp_path,
        "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n17:02:30 Agraciada y Freire\n",
    )
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    assert result.found[1] == result.found[3]
    assert distance_metres(*result.found[1], *FREIRE) < 2.0
    assert (result.places, result.placed, result.repeated) == (2, 2, 1)
    assert 0.0 < result.spread_m < 5.0  # half a second on, one way and then the other


def test_passes_that_disagree_leave_the_place_unwritten_and_name_its_lines(tmp_path):
    # The second "Freire" was Solari: the time is right and the name is not.
    nb = notebook(
        tmp_path,
        "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Freire\n17:02:30 Agraciada y Freire\n",
    )
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    assert result.found == {}
    (skipped,) = result.skipped
    assert skipped.line == 1
    assert skipped.reason.startswith("passed 2")  # some 210 m
    assert "(lines 1, 2 and 3)" in skipped.reason


def test_a_time_to_the_minute_is_not_looked_up_and_takes_its_places_other_passes(tmp_path):
    nb = notebook(
        tmp_path,
        "17:00:10 Agraciada y Freire\n"
        "17:01:20 Agraciada y Solari\n"
        "17:02 Agraciada y Freire\n"
        "17:04 Plaza Independencia\n",
    )
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    assert result.found[3] == result.found[1]
    assert result.repeated == 0  # one pass measured, the other only named
    (skipped,) = result.skipped
    assert (skipped.line, skipped.name) == (4, "Plaza Independencia")
    assert skipped.reason.startswith("17:04 has no seconds")


def test_a_crossing_in_a_gap_of_the_gps_says_so(tmp_path):
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:03:10 Kiosco\n")
    track = route([*THERE_AND_BACK, (250, SOLARI)], skip=range(187, 193))
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, track))
    assert sorted(result.found) == [1]
    (skipped,) = result.skipped
    assert skipped.reason == "the GPS has no position between 17:03:06 and 17:03:13"


def test_a_line_that_already_carries_coordinates_is_left_as_it_is(tmp_path):
    nb = notebook(
        tmp_path,
        "17:00:10 Agraciada y Freire @ -34.900000, -56.200000\n17:01:20 Agraciada y Solari\n",
    )
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    assert sorted(result.found) == [2]


def test_both_spellings_of_a_corner_are_one_place_and_the_report_says_so(tmp_path):
    nb = notebook(
        tmp_path,
        "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n17:02:30 Freire y Agraciada\n",
    )
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    assert result.found[1] == result.found[3]
    assert result.confusable == [("Agraciada y Freire", "Freire y Agraciada")]
    assert "settle on one spelling" in format_geotagging(result, Path("x"), 3)


def test_the_walk_is_one_walk_of_the_log(tmp_path):
    # Two walks in one file, both pressing marks 1 and 2: the GPS went on the first.
    log = jsonl(
        tmp_path / "paseos.jsonl",
        walk_records([(1, 10), (2, 80)], outing="o1")
        + walk_records([(1, 86_410), (2, 86_480)], outing="o2", start=86_400),
    )
    nb = notebook(tmp_path, "#1 Agraciada y Freire\n#2 Agraciada y Solari\n")
    path = gps(tmp_path, route(THERE_AND_BACK))
    assert sorted(geotag_notebook(log, nb, path, outing="o1").found) == [1, 2]
    last = geotag_notebook(log, nb, path)  # the last walk, as everywhere a log is read
    assert last.found == {}
    assert last.skipped[0].reason == "the GPS log ends at 2026-09-05 17:03:10"
    with pytest.raises(NotebookError, match="no walk called 'o3'"):
        geotag_notebook(log, nb, path, outing="o3")


def test_a_gps_log_with_no_position_is_an_error_that_says_what_is_read(tmp_path):
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    with pytest.raises(GeotagError, match="gpsd's JSON"):
        geotag_notebook(walk(tmp_path), nb, gps(tmp_path, [tpv(0, *FREIRE, mode=1)]))


def test_a_notebook_without_a_crossing_is_an_error(tmp_path):
    nb = notebook(tmp_path, "# nothing walked yet\n\n")
    with pytest.raises(GeotagError, match="no crossings found"):
        geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))


def test_a_walk_without_scans_is_an_error(tmp_path):
    log = jsonl(tmp_path / "vacio.jsonl", [{"time": at(0).isoformat(), "event": "mark"}])
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    with pytest.raises(NotebookError, match="no timestamped scans"):
        geotag_notebook(log, nb, gps(tmp_path, route(THERE_AND_BACK)))


# --- the laptop's clock --------------------------------------------------------


@pytest.mark.parametrize(
    ("arrived", "said"),
    [
        (0.3, "The laptop's clock agreed with GNSS time: the promptest position arrived\n0.3 s"),
        (-1.5, "A position arrived 1.5 s before the GPS took it"),
        (3.0, "No position arrived sooner than 3.0 s after the GPS took it"),
        (None, "The GPS log does not say when its positions arrived"),
    ],
)
def test_the_clock_that_timed_the_crossings_is_checked_by_when_positions_arrived(
    tmp_path, arrived, said
):
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    track = gps(tmp_path, route(THERE_AND_BACK, arrived=arrived))
    result = geotag_notebook(walk(tmp_path), nb, track)
    assert said in format_geotagging(result, Path("x"), 2)


# --- the clock the two logs share ------------------------------------------------

UP = 5_000.0  # the laptop had been on this long when the walk began


def aboard(records, moved=lambda second: 0.0, boot="b1"):
    """A walk's records with the shared clock, and the time of day moved by `moved(second)`."""
    found = []
    for one in records:
        true = datetime.fromisoformat(one["time"])
        second = (true - START).total_seconds()
        wall = (true + timedelta(seconds=moved(second))).isoformat(timespec="milliseconds")
        found.append({**one, "time": wall, "boottime": UP + second, "boot_id": boot})
    return found


def arriving(reports, late=lambda second: 0.2, moved=lambda second: 0.0, boot="b1"):
    """gpsd's reports as asterpipe logs them, each `late(second)` after the GPS took it."""
    found = []
    for one in reports:
        second = (datetime.fromisoformat(one["time"]) - START).total_seconds()
        there = second + late(second)
        wall = at(there + moved(there)).isoformat(timespec="milliseconds")
        shared = {"received": wall, "received_boottime": UP + there, "boot_id": boot}
        found.append({**one, **shared})
    return found


MARKS = [(1, 10), (2, 80), (3, 150)]
MARKED = "#1 Agraciada y Freire\n#2 Agraciada y Solari\n#3 Agraciada y Freire\n"
STAY = [*THERE_AND_BACK, (290, KIOSK)]


def shared_run(tmp_path, walked, reports, text=MARKED, **options):
    log = jsonl(tmp_path / "paseo.jsonl", walked)
    return geotag_notebook(log, notebook(tmp_path, text), gps(tmp_path, reports), **options)


def test_the_time_of_day_set_in_the_middle_of_the_walk_moves_no_crossing(tmp_path):
    # NTP puts the clock 40 s on between the first corner and the second.
    def moved(second):
        return 40.0 if second > 50 else 0.0

    result = shared_run(
        tmp_path, aboard(walk_records(MARKS), moved), arriving(route(STAY), moved=moved)
    )
    # Only the phone's own 0.2 s is left, at three metres a second.
    assert distance_metres(*result.found[1], *FREIRE) < 1.0
    assert distance_metres(*result.found[2], *SOLARI) < 1.0
    assert (result.shared, result.timed) == (3, 0)
    report = format_geotagging(result, Path("x"), 3)
    assert "The laptop's time of day was moved 40.0 s while the logs ran." in report
    assert "agreed on GNSS time to within 0.0 s" in report


def test_a_clock_that_was_slow_all_along_moves_no_crossing_either(tmp_path):
    result = shared_run(
        tmp_path,
        aboard(walk_records(MARKS), lambda second: -30.0),
        arriving(route(STAY), moved=lambda second: -30.0),
    )
    assert distance_metres(*result.found[2], *SOLARI) < 1.0
    assert "was behind\nby at least 29.8 s, which moved none" in format_geotagging(
        result, Path("x"), 3
    )


def test_positions_sent_in_bursts_are_lined_up_by_the_promptest_of_each(tmp_path):
    result = shared_run(
        tmp_path,
        aboard(walk_records(MARKS)),
        arriving(route(STAY), late=lambda second: 0.2 + (-second % 15)),
    )
    assert distance_metres(*result.found[2], *SOLARI) < 1.0
    assert result.doubt_s < 0.1


def test_a_time_in_the_notebook_is_read_off_the_records_around_it(tmp_path):
    text = "17:00:10 Agraciada y Freire\n17:02:00 Agraciada y Solari\n"

    def moved(second):
        return 40.0 if second > 50 else 0.0

    # Solari was passed at 80 s, when the clock that was read out said 17:02:00.
    walked, reports = aboard(walk_records(), moved), arriving(route(STAY), moved=moved)
    result = shared_run(tmp_path, walked, reports, text)
    assert distance_metres(*result.found[2], *SOLARI) < 3.0
    # 17:01:10 is in the hole the clock jumped over: no moment had that time.
    text = "17:00:10 Agraciada y Freire\n17:01:10 Agraciada y Solari\n"
    result = shared_run(tmp_path, walked, reports, text)
    assert sorted(result.found) == [1]
    assert result.skipped[0].reason == "the laptop's clock was moved 40.0 s around then"
    trusted = shared_run(tmp_path, walked, reports, text, trust_clock=True)
    assert sorted(trusted.found) == [1, 2]


def test_positions_held_back_around_a_crossing_leave_it_unwritten_unless_told(tmp_path):
    # Late by five seconds from the second corner on, and for longer than is looked at.
    walked = aboard(walk_records([(1, 10), (2, 250)]))
    legs = [(0, FREIRE), (200, SOLARI), (500, KIOSK)]
    reports = arriving(route(legs), late=lambda second: 5.0 if second > 80 else 0.2)
    text = "#1 Agraciada y Freire\n#2 Kiosco\n"
    result = shared_run(tmp_path, walked, reports, text)
    assert sorted(result.found) == [1]
    assert result.skipped[0].reason.startswith("the positions around it leave its moment 4.8 s")
    assert sorted(shared_run(tmp_path, walked, reports, text, trust_clock=True).found) == [1, 2]


def test_a_gnss_time_that_jumps_is_doubted_and_not_followed(tmp_path):
    # A phone that has not heard of the leap seconds yet runs 18 s ahead.
    early = [
        {**one, "received_boottime": one["received_boottime"] - 18.0}
        for one in arriving(route([(0, FREIRE), (20, FREIRE)]))
    ]
    later = arriving(route([(21, FREIRE), (400, SOLARI)]))
    result = shared_run(tmp_path, aboard(walk_records([(1, 30), (2, 200)])), early + later,
                        "#1 Agraciada y Freire\n#2 Agraciada y Solari\n")  # fmt: skip
    assert result.found == {}
    assert all("its GNSS time jumped" in one.reason for one in result.skipped)


def test_no_arrival_anywhere_near_a_crossing_is_said(tmp_path):
    reports = arriving(route(STAY), late=lambda second: 1.0 if second > 280 else 900.0)
    result = shared_run(tmp_path, aboard(walk_records(MARKS)), reports)
    assert "no position reached the laptop within 150 s of it" in [
        one.reason for one in result.skipped
    ]


def test_a_delay_every_position_had_cannot_be_told_from_a_fast_clock(tmp_path):
    walked, reports = aboard(walk_records(MARKS)), arriving(route(STAY), late=lambda second: 3.0)
    result = shared_run(tmp_path, walked, reports)
    assert result.found == {}
    assert "looked up that much too early" in format_geotagging(result, Path("x"), 0)
    assert len(shared_run(tmp_path, walked, reports, trust_clock=True).found) == 3


def test_logs_of_two_starts_of_the_laptop_go_by_the_time_of_day(tmp_path):
    result = shared_run(tmp_path, aboard(walk_records(MARKS)), arriving(route(STAY), boot="b2"))
    assert (result.shared, result.timed) == (0, 3)
    assert distance_metres(*result.found[2], *SOLARI) < 1.0
    assert "The laptop's clock agreed" in format_geotagging(result, Path("x"), 3)


def test_the_shared_clock_does_without_the_time_of_day_in_the_gps_log(tmp_path):
    reports = [{**one, "received": None} for one in arriving(route(STAY))]
    result = shared_run(tmp_path, aboard(walk_records(MARKS)), reports)
    assert len(result.found) == 3
    assert "to within 0.0 s.\n" in format_geotagging(result, Path("x"), 3) + "\n"


def test_an_epoch_reported_twice_keeps_its_first_arrival_on_the_shared_clock(tmp_path):
    reports = [tpv(0, *FREIRE, received_boottime=when, boot_id="b1") for when in (10.2, 10.6, None)]
    (fix,) = read_gps(gps(tmp_path, reports))
    assert (fix.boottime, fix.boot_id) == (10.2, "b1")


@pytest.mark.parametrize("arrived", [-1.5, 3.0])
def test_a_time_of_day_that_was_off_places_nothing_unless_told(tmp_path, arrived):
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    track = gps(tmp_path, route(THERE_AND_BACK, arrived=arrived))
    assert geotag_notebook(walk(tmp_path), nb, track).found == {}
    assert len(geotag_notebook(walk(tmp_path), nb, track, trust_clock=True).found) == 2


# --- the second notebook -------------------------------------------------------


def test_the_second_notebook_carries_the_coordinates_and_every_other_byte(tmp_path):
    text = (
        "# Agraciada, ida y vuelta\r\n"
        "17:00:10 Agraciada y Freire   # la esquina del kiosco\r\n"
        "17:01:20 Agraciada y Solari\r\n"
    )
    nb = notebook(tmp_path, text)
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    target = geotagged_path(nb)
    assert target.name == "libreta.gps.txt"
    assert write_geotagged(nb, target, result) == 2
    with target.open(encoding="utf-8", newline="") as written:
        lines = written.read().splitlines(keepends=True)
    assert lines[0] == "# Agraciada, ida y vuelta\r\n"
    assert lines[1].startswith("17:00:10 Agraciada y Freire @ -34.9")
    assert lines[1].endswith("   # la esquina del kiosco\r\n")
    assert lines[2].startswith("17:01:20 Agraciada y Solari @ -34.9")
    with nb.open(encoding="utf-8", newline="") as original:
        assert original.read() == text


def test_a_notebook_already_there_is_never_written_over(tmp_path):
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    target = notebook(tmp_path, "my own corners\n", name="libreta.gps.txt")
    with pytest.raises(GeotagError, match="already there and was left alone"):
        write_geotagged(nb, target, result)
    assert target.read_text(encoding="utf-8") == "my own corners\n"


def test_a_notebook_that_could_not_all_be_written_is_not_there(tmp_path):
    # Half of one is the notebook of a shorter walk, and a notebook that is there is
    # never written over: the run after the disk was made room on left it alone.
    nb = notebook(tmp_path, "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n")
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    target = geotagged_path(nb)
    before = sorted(one.name for one in tmp_path.iterdir())
    with no_room_past(30), pytest.raises(OSError, match="File too large"):
        write_geotagged(nb, target, result)
    assert sorted(one.name for one in tmp_path.iterdir()) == before
    assert write_geotagged(nb, target, result) == 2
    assert target.read_text(encoding="utf-8").count("\n") == 2


def test_the_report_says_what_was_placed_and_what_was_not_and_why(tmp_path):
    nb = notebook(
        tmp_path,
        "17:00:10 Agraciada y Freire\n17:01:20 Agraciada y Solari\n17:04 Plaza Independencia\n",
    )
    result = geotag_notebook(walk(tmp_path), nb, gps(tmp_path, route(THERE_AND_BACK)))
    report = format_geotagging(result, Path("libreta.gps.txt"), 2)
    assert report.startswith(
        "3 crossings at 3 places, and 191 positions in the GPS log, from 17:00:00 to 17:03:10.\n"
        "2 lines gained coordinates, written to libreta.gps.txt.\n"
        "gpsd put the error of the positions used at 4 m in the middle, and 4 m at worst.\n"
    )
    assert "  line 3, Plaza Independencia: 17:04 has no seconds" in report
    placed = notebook(tmp_path, "17:00:10 A y B @ -34.9, -56.2\n17:01:20 C y D @ -34.9, -56.1\n")
    whole = geotag_notebook(walk(tmp_path), placed, gps(tmp_path, route(THERE_AND_BACK)))
    assert "Every line already carries coordinates" in format_geotagging(whole, Path("x"), 0)
    nothing = notebook(tmp_path, "17:04 A y B\n17:05 C y D\n", name="nada.txt")
    none = geotag_notebook(walk(tmp_path), nothing, gps(tmp_path, route(THERE_AND_BACK)))
    assert "No line gained coordinates" in format_geotagging(none, Path("x"), 0)
