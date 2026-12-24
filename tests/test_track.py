"""Scans placed by the GPS that was logging beside the walk, and shared out where it was silent."""

from datetime import timedelta

import pytest
from test_geotag import aboard, arriving, at, gps, jsonl, route, walk, walk_records

from enodia import cli
from enodia.fingerprint import add_to_map, read_map
from enodia.geotag import GeotagError
from enodia.reconcile import check_passes, format_report, reconcile
from enodia.streets import Street, StreetMap
from enodia.track import GpsTrack

WEST, MIDDLE, EAST = (-34.900, -56.200), (-34.900, -56.199), (-34.900, -56.198)
HALF = (-34.900, -56.1995)
NOTEBOOK = (
    "17:00:10 A y B @ -34.900000, -56.200000\n"
    "17:01:50 A y C @ -34.900000, -56.199000\n"
    "17:02:50 A y D @ -34.900000, -56.198000\n"
)
# Halfway down the first block at 30 s, stood there until 90, and off again.
STOPPED = [(0, WEST), (10, WEST), (30, HALF), (90, HALF), (110, MIDDLE), (170, EAST), (300, EAST)]


def placed(tmp_path, reports, log=None, text=NOTEBOOK, trust_clock=False, **options):
    note = tmp_path / "libreta.txt"
    note.write_text(text, encoding="utf-8")
    log = walk(tmp_path) if log is None else log
    track = GpsTrack(gps(tmp_path, reports), trust_clock)
    return reconcile(log, note, by_movement=False, gps=track, **options)


def fractions(result):
    """Each scan's fraction of its block, by the seconds into the walk it was taken at."""
    return {
        round((one.scan.time - at(0)).total_seconds()): one.position.fraction
        for one in result.placed
    }


def test_a_stop_in_the_middle_of_a_block_stays_where_it_was(tmp_path):
    result = placed(tmp_path, route(STOPPED))
    found = fractions(result)
    assert [found[second] for second in (35, 60, 85)] == pytest.approx([0.5] * 3)
    # Half a second on, since a time to the second is the middle of it (`moment_of`).
    assert found[20] == pytest.approx(0.5 * 10.5 / 20, abs=1e-3)
    assert found[140] == pytest.approx(30.5 / 60, abs=1e-3)
    assert result.gps.by_gps == len(result.placed) == 33 and not result.gps.left
    said = format_report(result)
    assert "Scans placed by the GPS: 33 of 33, half within 0 m of their block" in said
    assert "timed by the laptop's time of day, which agreed with GNSS time" in said
    assert "shared out" not in said


def test_without_a_gps_nothing_is_said_of_one(tmp_path):
    note = tmp_path / "libreta.txt"
    note.write_text(NOTEBOOK, encoding="utf-8")
    result = reconcile(walk(tmp_path), note, by_movement=False)
    assert result.gps is None and "GPS" not in format_report(result)
    assert fractions(result)[60] == pytest.approx(0.5)


def test_where_the_gps_was_silent_the_scans_are_shared_out_between_its_positions(tmp_path):
    # Silent from 61 to 100: by the clock alone the scan at 65 would be at 0.55,
    # and the ones after it ahead of where the GPS finds the walk again.
    result = placed(tmp_path, route(STOPPED, skip=range(62, 100)))
    found = fractions(result)
    assert result.gps.left == {"the GPS had no position then": 7}
    assert found[60] == pytest.approx(0.5) and found[100] == pytest.approx(0.7625, abs=1e-3)
    between = [found[second] for second in range(60, 101, 5)]
    assert between == sorted(between)
    assert found[80] == pytest.approx((found[60] + found[100]) / 2)
    assert "7: the GPS had no position then" in format_report(result)


def test_a_block_the_gps_never_saw_is_left_exactly_as_it_was(tmp_path):
    result = placed(tmp_path, route(STOPPED, skip=range(108, 301)))
    before = reconcile(tmp_path / "paseo.jsonl", tmp_path / "libreta.txt", by_movement=False)
    ours, theirs = fractions(result), fractions(before)
    assert all(ours[second] == theirs[second] for second in range(110, 171, 5))
    assert ours[60] != theirs[60] or theirs[60] == 0.5


def test_the_ends_of_a_silence_at_a_crossing_are_the_crossing(tmp_path):
    result = placed(tmp_path, route(STOPPED, skip=range(30)))
    found = fractions(result)
    # The clock has 30 s at 0.2, and the GPS at a half: 20 s is halfway there.
    assert found[10] == 0.0 and found[30] == pytest.approx(0.5)
    assert found[20] == pytest.approx(0.25)


def test_a_scan_far_from_its_block_or_poorly_fixed_is_shared_out(tmp_path):
    away = [(0, WEST), (10, WEST), (30, (-34.8990, -56.1995)), (110, MIDDLE), (300, EAST)]
    result = placed(tmp_path, route(away))
    (why,) = result.gps.left
    assert why == "the GPS was over 25 m from the block the notebook has them on"
    poor = [dict(one, eph=60.0) for one in route(STOPPED)]
    result = placed(tmp_path, poor)
    assert result.gps.by_gps == 0 and result.gps.off_m is None
    assert result.gps.left == {"the GPS put its own error over 25 m": 33}
    assert fractions(result)[35] == pytest.approx(0.25)


@pytest.mark.parametrize(
    "text",
    [
        "17:00:10 A y B\n17:01:50 A y C\n",
        "17:00:10 A y B @ -34.9, -56.2\n17:01:50 A y B @ -34.9, -56.2\n",
    ],
)
def test_a_block_with_no_length_to_be_along_is_left_to_the_notebook(tmp_path, text):
    result = placed(tmp_path, route(STOPPED), text=text)
    assert result.gps.by_gps == 0
    assert list(result.gps.left) == ["their crossings have no coordinates, or are one place"]


def test_a_block_that_bends_is_followed_by_the_metres_along_it(tmp_path):
    corner = (-34.9010, -56.200)
    bent = Street("A", (WEST, corner, (-34.9010, -56.199)))
    text = "17:00:10 A y B @ -34.900000, -56.200000\n17:01:50 A y C @ -34.901000, -56.199000\n"
    legs = [(0, WEST), (10, WEST), (40, corner), (80, corner), (110, bent.line[-1]), (300, EAST)]
    result = placed(tmp_path, route(legs), text=text, streets=StreetMap(streets=(bent,)))
    position = next(one.position for one in result.placed if one.scan.time == at(60))
    assert position.coordinates == pytest.approx(corner)
    late = next(one.position for one in result.placed if one.scan.time == at(95))
    assert late.lat == pytest.approx(-34.9010) and -56.200 < late.lon < -56.199


# --- the clocks -----------------------------------------------------------------


def test_the_shared_clock_places_them_when_the_time_of_day_was_off(tmp_path):
    log = jsonl(tmp_path / "paseo.jsonl", aboard(walk_records(), lambda second: -300.0))
    reports = arriving(route(STOPPED), moved=lambda second: -300.0)
    text = NOTEBOOK.replace("17:00:10", "16:55:10").replace("17:01:50", "16:56:50")
    result = placed(tmp_path, reports, log, text.replace("17:02:50", "16:57:50"))
    assert result.gps.by_gps == len(result.placed) == 33
    assert "timed by the clock the two logs share, good to 0.0 s" in format_report(result)
    assert fractions(result)[60 - 300] == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("late", "said"),
    [
        (9.0, "no position arrived sooner than 9.0 s after the GPS took it"),
        (-9.0, "the laptop's time of day was behind GNSS time by at least 9.0 s"),
    ],
)
def test_a_clock_in_doubt_places_nothing_unless_told(tmp_path, late, said):
    reports = route(STOPPED)
    for second, one in enumerate(reports):
        one["received"] = (at(second) + timedelta(seconds=late)).isoformat()
    result = placed(tmp_path, reports)
    assert result.gps.left == {"the clocks leave their moment in doubt": 33}
    assert said in format_report(result)
    assert placed(tmp_path, reports, trust_clock=True).gps.by_gps == 33


def test_a_gps_log_that_does_not_say_when_positions_arrived_is_used_and_said(tmp_path):
    reports = [{k: v for k, v in one.items() if k != "received"} for one in route(STOPPED)]
    result = placed(tmp_path, reports)
    assert result.gps.by_gps == 33
    assert "could not be checked against GNSS time" in format_report(result)


# --- the map and the commands ---------------------------------------------------


@pytest.fixture
def files(tmp_path):
    records = walk_records()
    for one in records:
        one["networks"] = [{"ssid": "Red", "bssid": "02:00:00:00:00:01", "signal_dbm": -60}]
    note = tmp_path / "libreta.txt"
    note.write_text(NOTEBOOK, encoding="utf-8")
    log = jsonl(tmp_path / "paseo.jsonl", records)
    return str(log), str(note), str(gps(tmp_path, route(STOPPED)))


def test_the_map_keeps_the_scans_where_the_gps_put_them(files, tmp_path, capsys):
    log, note, track = files
    mapa = tmp_path / "mapa.jsonl"
    assert cli.main(["--map-add", log, note, "--gps", track, "--map", str(mapa)]) == 0
    out = capsys.readouterr().out
    assert "Scans placed by the GPS: 33 of 33" in out and "33 fingerprints" in out
    stood = [one for one in read_map(mapa) if at(35) <= one.time <= at(85)]
    assert len(stood) == 11
    assert [one.place.fraction for one in stood] == pytest.approx([0.5] * 11, abs=1e-3)
    other = tmp_path / "otro.jsonl"
    assert add_to_map(other, log, note, gps=GpsTrack(track))[0] == 33
    assert other.read_text(encoding="utf-8") == mapa.read_text(encoding="utf-8")
    # The same outing again is refused, and nothing is said of what was not added.
    assert cli.main(["--map-add", log, note, "--gps", track, "--map", str(mapa)]) == 0
    out = capsys.readouterr().out
    assert "already in" in out and "placed by the GPS" not in out


def test_the_reconciliation_and_its_passes_take_a_gps(files, capsys):
    log, note, track = files
    assert cli.main(["--reconcile", log, note, "--gps", track]) == 0
    assert "Scans placed by the GPS: 33 of 33" in capsys.readouterr().out
    assert cli.main(["--reconcile", log, note, "--gps", track, "--check-passes"]) == 0
    assert check_passes(log, note, gps=GpsTrack(track)) == []


@pytest.mark.parametrize("command", ["--reconcile", "--map-add"])
def test_a_gps_log_with_no_position_is_an_error(files, tmp_path, command, capsys):
    log, note, _ = files
    empty = jsonl(tmp_path / "nada.jsonl", [{"class": "SKY"}])
    with pytest.raises(GeotagError, match="no position with a fix"):
        GpsTrack(empty)
    where = ["--map", str(tmp_path / "m.jsonl")] if command == "--map-add" else []
    assert cli.main([command, log, note, "--gps", str(empty), *where]) == 1
    assert "no position with a fix" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (["--gps", "a"], "--gps: only meaningful together with --reconcile, --map-add, --locate"),
        (["--reconcile", "a", "b", "--gps", "c", "--check-pace"], "not meaningful with --check-p"),
    ],
)
def test_the_command_line_refuses_a_gps_that_cannot_mean_anything(flags, said, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(flags)
    assert stopped.value.code == 2 and said in capsys.readouterr().err
