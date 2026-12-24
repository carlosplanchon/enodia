"""A run of `--locate --watch` gone through again from its log, and set against a GPS."""

import pytest
from test_cli import heard, two_streets, watching
from test_geotag import at, gps, jsonl, route

from enodia import cli, netlog
from enodia.fingerprint import (
    Fingerprint,
    LiveRun,
    Pace,
    Place,
    read_map,
    without_walk,
    write_map,
)
from enodia.netlog import network_from_json, read_log, records_for_outing
from enodia.replay import RunCheckError, check_run, format_run_check, replay
from enodia.streets import distance_metres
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
    check = checked(tmp_path, two_a_second, WALKED, by_signal=True, max_speed_ms=None)
    assert len(check.compared) == 72 and "The band" not in format_run_check(check)


def test_a_walk_that_is_in_the_map_is_left_out_of_it(tmp_path):
    mine = fingerprints(outing="2026-09-05T17:00:00-03:00/o1", days=0)
    check = checked(tmp_path, two_a_second, WALKED, [*fingerprints(), *mine])
    assert check.itself == ("2026-09-05T17:00:00-03:00/o1",)
    assert check.summary.fingerprints == 300
    said = format_run_check(check)
    assert "This walk is in the map too, as 2026-09-05T17:00:00-03:00/o1, and was left" in said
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


@pytest.mark.parametrize("how", [["--locate"], ["--locate", "--watch"]])
def test_a_run_is_set_against_a_gps_once_there_is_a_log_of_it(how, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main([*how, "--gps", "gps.jsonl"])
    assert stopped.value.code == 2
    assert "--gps: with --locate it takes a LOG. Record the run with --log" in (
        capsys.readouterr().err
    )
