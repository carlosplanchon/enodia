"""The notebook written from a GPS: which corners, when, and what happens between them."""

from datetime import datetime, timedelta

import pytest
from conftest import no_room_past
from test_geotag import START, aboard, arriving, at, gps, jsonl, route, tpv, walk, walk_records

from enodia import cli
from enodia.crossings import (
    corners_of,
    format_notebook,
    notebook_from_gps,
    notebook_path,
    notebook_text,
    passes,
    write_notebook,
)
from enodia.geotag import GeotagError
from enodia.netlog import read_log, records_for_outing
from enodia.reconcile import NotebookError, read_notebook, reconcile
from enodia.streets import Street, StreetMap, write_streets

# Three streets down and two across: blocks of some 111 m by 91 m.
NORTH, SOUTH = -34.900, -34.901
WEST, MIDDLE, EAST = -56.200, -56.199, -56.198


def across(name, lat):
    return Street(name, ((lat, WEST), (lat, MIDDLE), (lat, EAST)))


def down(name, lon):
    return Street(name, ((NORTH, lon), (SOUTH, lon)))


TOWN = StreetMap(
    streets=(across("Agraciada", NORTH), down("Freire", WEST)),
    roads=(across("Brasil", SOUTH), down("Solari", MIDDLE), down("Treinta y Tres", EAST)),
)
# Along Agraciada past Freire at 10 s, Solari at 70 and Treinta y Tres at 130, and on.
ALONG = [
    (0, (NORTH, WEST - 0.0002)),
    (10, (NORTH, WEST)),
    (70, (NORTH, MIDDLE)),
    (130, (NORTH, EAST)),
    (300, (NORTH, EAST + 0.003)),
]


def made(tmp_path, legs=ALONG, streets=TOWN, log=None, reports=None, **options):
    log = walk(tmp_path) if log is None else log
    track = gps(tmp_path, route(legs) if reports is None else reports)
    return notebook_from_gps(log, track, streets, **options)


def lines(result):
    return [line.split(" @ ")[0] for line in notebook_text(result.crossed).splitlines()]


# --- the corners ----------------------------------------------------------------


def test_the_crossings_are_the_corners_gone_past_when_the_gps_was_nearest(tmp_path):
    result = made(tmp_path)
    assert lines(result) == [
        "date 2026-09-05",
        "17:00:10 Agraciada y Freire",
        "17:01:10 Agraciada y Solari",
        "17:02:10 Agraciada, Treinta y Tres",
    ]
    assert "@ -34.900000, -56.199000" in notebook_text(result.crossed)
    # From the first scan to the last every five seconds, those from 10 to 130.
    assert (result.scans, result.covered) == (60, 25)


def test_what_is_written_is_a_notebook_the_reconciliation_reads(tmp_path):
    result = made(tmp_path)
    target = notebook_path(tmp_path / "paseo.jsonl")
    assert target.name == "paseo.notebook.txt"
    write_notebook(target, result)
    read = read_notebook(target, START.date(), START.tzinfo)
    assert [one.time for one in read] == [at(10), at(70), at(130)]
    assert len(reconcile(tmp_path / "paseo.jsonl", target, streets=TOWN).placed) == 25
    with pytest.raises(GeotagError, match="already there and was left alone"):
        write_notebook(target, result)
    # And one that could not all be written is not there, to be left alone the next time.
    target.unlink()
    with no_room_past(30), pytest.raises(OSError, match="File too large"):
        write_notebook(target, result)
    assert not target.exists()
    write_notebook(target, result)
    assert len(read_notebook(target, START.date(), START.tzinfo)) == 3


def test_one_street_under_two_names_is_no_corner():
    # The notebook called it Rivera, and OpenStreetMap calls it by its whole name.
    whole = Street("Avenida General Rivera", ((NORTH, WEST), (NORTH, MIDDLE), (NORTH, EAST)))
    town = StreetMap(streets=(across("Rivera", NORTH),), roads=(whole, down("Solari", MIDDLE)))
    assert [one.name for one in corners_of(town)] == ["Rivera y Solari"]


def test_a_wide_avenue_has_one_corner_in_the_middle_of_its_two_ways():
    apart = 0.0002  # 22 m
    ways = tuple(
        Street("Bulevar", ((lat, WEST), (lat, MIDDLE), (lat, EAST)))
        for lat in (NORTH, NORTH - apart)
    )
    crossing = Street("Solari", ((NORTH, MIDDLE), (NORTH - apart, MIDDLE), (SOUTH, MIDDLE)))
    (corner,) = corners_of(StreetMap(roads=(*ways, crossing)))
    assert corner.place == pytest.approx((NORTH - apart / 2, MIDDLE))
    assert corner.across_m == pytest.approx(11, abs=0.5)


def test_with_no_corner_to_look_for_nothing_is_gone_past():
    assert passes([], []) == []


def test_two_streets_that_meet_twice_far_apart_have_two_corners():
    ring = Street("Rambla", ((NORTH, WEST), (SOUTH, MIDDLE), (NORTH, EAST)))
    corners = corners_of(StreetMap(roads=(across("Agraciada", NORTH), ring)))
    assert [one.name for one in corners] == ["Agraciada y Rambla"] * 2


def test_a_name_with_what_begins_a_comment_or_a_position_is_written_without_it():
    town = StreetMap(roads=(across("Calle #7", NORTH), down("Paso @ Sur", MIDDLE)))
    assert [one.name for one in corners_of(town)] == ["Calle 7 y Paso Sur"]


def test_a_corner_another_notebook_names_keeps_its_name(tmp_path):
    other = tmp_path / "otra.txt"
    other.write_text(
        "10:00:00 Solari y Agraciada @ -34.90003, -56.19901\n"
        "10:01:00 Plaza\n"
        "10:02:00 Lejos y Nada @ -34.95, -56.25\n",
        encoding="utf-8",
    )
    result = made(tmp_path, names_from=other)
    assert [one.name for one in result.crossed] == [
        "Agraciada y Freire",
        "Solari y Agraciada",
        "Agraciada, Treinta y Tres",
    ]
    other.write_text("10:00:00 Solari y Agraciada\n10:01:00 Plaza\n", encoding="utf-8")
    assert made(tmp_path, names_from=other).crossed[1].name == "Agraciada y Solari"


# --- between them ---------------------------------------------------------------


def test_turning_round_halfway_down_a_block_is_marked_where_it_turned(tmp_path):
    # Without the mark, the scans of those forty seconds would all be at the corner.
    half = (NORTH, (WEST + MIDDLE) / 2)
    legs = [
        (0, (NORTH, WEST - 0.0002)),
        (10, (NORTH, WEST)),
        (30, half),
        (50, (NORTH, WEST)),
        (100, (SOUTH, WEST)),
        (110, (SOUTH - 0.0002, WEST)),
    ]
    result = made(tmp_path, legs)
    assert lines(result)[1:] == [
        "17:00:10 Agraciada y Freire",
        "17:00:30 GPS 2026-09-05 17:00:30",
        "17:00:50 Agraciada y Freire",
        "17:01:40 Brasil y Freire",
    ]
    assert result.crossed[1].place == pytest.approx(half)
    said = format_notebook(result, tmp_path / "x.txt")
    assert "3 crossings at 2 corners" in said
    assert "a mark was added where it was\nfarthest off:\n  GPS 2026-09-05 17:00:30" in said


def test_leaving_the_street_between_two_corners_is_followed_with_marks(tmp_path):
    # Out north of Agraciada, along behind it, and back in at the next corner.
    away = NORTH + 0.0006
    legs = [
        (0, (NORTH, WEST - 0.0002)),
        (10, (NORTH, WEST)),
        (30, (away, WEST)),
        (60, (away, MIDDLE)),
        (80, (NORTH, MIDDLE)),
        (90, (NORTH, MIDDLE + 0.0002)),
    ]
    result = made(tmp_path, legs)
    marks = [one for one in result.crossed if one.mark]
    assert [one.place for one in marks] == [
        pytest.approx((away, WEST)),
        pytest.approx((away, MIDDLE)),
    ]


def test_a_block_that_bends_is_followed_as_it_is_drawn_and_needs_no_mark(tmp_path):
    bend = (NORTH + 0.0005, (WEST + MIDDLE) / 2)
    curved = Street("Rambla", ((NORTH, WEST), bend, (NORTH, MIDDLE)))
    town = StreetMap(streets=(curved,), roads=(down("Freire", WEST), down("Solari", MIDDLE)))
    legs = [(0, (NORTH, WEST)), (40, bend), (80, (NORTH, MIDDLE)), (90, (SOUTH, MIDDLE))]
    assert not any(one.mark for one in made(tmp_path, legs, town).crossed)
    # Drawn only as neighbourhood, the reconciliation takes the straight line.
    straight = StreetMap(roads=(curved, down("Freire", WEST), down("Solari", MIDDLE)))
    assert [one.mark for one in made(tmp_path, legs, straight).crossed] == [False, True, False]


def test_standing_at_a_corner_while_the_position_strays_is_one_crossing(tmp_path):
    stray = (NORTH + 0.00017, WEST)  # 19 m, out of reach of the corner and back
    legs = [
        (0, (NORTH, WEST - 0.0004)),
        (20, (NORTH, WEST - 0.00005)),
        (30, stray),
        (40, (NORTH, WEST)),
        (50, stray),
        (60, (NORTH, WEST + 0.00005)),
        (120, (NORTH, MIDDLE)),
        (130, (NORTH, MIDDLE + 0.0002)),
    ]
    assert lines(made(tmp_path, legs))[1:] == [
        "17:00:40 Agraciada y Freire",
        "17:02:00 Agraciada y Solari",
    ]


def test_a_corner_turned_while_the_gps_was_silent_is_not_guessed_and_is_said(tmp_path):
    reports = route(ALONG, skip=range(60, 81))
    result = made(tmp_path, reports=reports)
    assert [one.name for one in result.crossed] == [
        "Agraciada y Freire",
        "Agraciada, Treinta y Tres",
    ]
    said = format_notebook(result, tmp_path / "x.txt")
    assert "a corner passed then is not in the notebook:\n  17:00:59 to 17:01:21" in said


def test_two_corners_in_one_second_are_the_nearer_of_them(tmp_path):
    close = MIDDLE + 0.000002  # a fifth of a metre on
    town = StreetMap(roads=(*TOWN.roads, *TOWN.streets, down("Pasaje", close)))
    town = StreetMap(
        roads=tuple(
            Street(one.name, ((NORTH, WEST), (NORTH, MIDDLE), (NORTH, close), (NORTH, EAST)))
            if one.name == "Agraciada"
            else one
            for one in town.roads
        )
    )
    assert lines(made(tmp_path, streets=town))[1:] == [
        "17:00:10 Agraciada y Freire",
        "17:01:10 Agraciada y Solari",
        "17:02:10 Agraciada, Treinta y Tres",
    ]


def test_only_the_walk_is_written_and_the_crossings_either_side_of_it(tmp_path):
    # The scans run from 100 to 395 seconds. Freire at 10 is two crossings before
    # them, Solari at 70 is the last before, and nothing is left out after.
    log = jsonl(tmp_path / "tarde.jsonl", walk_records(start=100))
    result = made(tmp_path, log=log)
    assert [one.name for one in result.crossed] == [
        "Agraciada y Solari",
        "Agraciada, Treinta y Tres",
    ]
    # And one long before the walk is another errand's.
    later = jsonl(tmp_path / "mas.jsonl", walk_records(start=195))
    assert [one.name for one in made(tmp_path, log=later).crossed] == ["Agraciada, Treinta y Tres"]


# --- the button -----------------------------------------------------------------


def pressed(tmp_path, *marks):
    """The walk with the button pressed, as (number, second)."""
    return walk(tmp_path, marks)


def test_a_mark_at_a_crossing_the_gps_found_is_that_crossing(tmp_path):
    # On the corner, a little early, and late enough to be well down the block.
    plain = notebook_text(made(tmp_path).crossed)
    log = pressed(tmp_path, (1, 10), (2, 65), (3, 143))
    result = made(tmp_path, log=log)
    assert notebook_text(result.crossed) == plain
    assert (result.marks, result.agreed, result.unplaced) == (3, 3, [])
    said = format_notebook(result, tmp_path / "x.txt")
    assert "The button was pressed 3 times, 3 of them at crossings already found." in said
    assert "NAME" not in said


def test_a_mark_in_a_short_silence_says_the_corner_was_there(tmp_path):
    # Silent from 63 to 77, going past Solari at 70.
    reports = route(ALONG, skip=range(64, 77))
    # By the GPS alone it was passed when the positions came back, seven seconds late.
    assert lines(made(tmp_path, reports=reports))[2] == "17:01:17 Agraciada y Solari"
    # A mark to the second is taken for the middle of it, and written to the nearest.
    result = made(tmp_path, reports=reports, log=pressed(tmp_path, (7, 70)))
    assert lines(result)[1:] == [
        "17:00:10 Agraciada y Freire",
        "17:01:11 Agraciada y Solari",
        "17:02:10 Agraciada, Treinta y Tres",
    ]
    assert result.crossed[1].place == (NORTH, MIDDLE)
    said = format_notebook(result, tmp_path / "x.txt")
    assert "the button says when:\n  17:01:11 Agraciada y Solari, mark 7" in said
    assert "within 0 m of every one of the others" in said
    assert "unless\nthe button marked it:\n  17:01:03 to 17:01:17" in said


def test_a_mark_pressed_late_on_a_bicycle_is_of_the_crossing_just_passed(tmp_path):
    legs = [(0, (NORTH, WEST - 0.0002)), (10, (NORTH, WEST)), (30, (NORTH, MIDDLE))]
    legs += [(50, (NORTH, EAST)), (300, (NORTH, EAST))]
    result = made(tmp_path, legs, log=pressed(tmp_path, (2, 39)))  # 43 m on
    assert (len(result.crossed), result.agreed, result.unplaced) == (3, 1, [])


def test_a_mark_where_the_gps_strayed_from_the_corner_says_it_was_there(tmp_path):
    # 20 m north of the street all along: too far to have gone past any corner.
    away = 0.00018
    legs = [(second, (lat + away, lon)) for second, (lat, lon) in ALONG]
    assert made(tmp_path, legs).crossed == []
    log = pressed(tmp_path, (1, 10), (2, 70), (3, 72), (4, 130))
    result = made(tmp_path, legs, log=log)
    assert [one.name for one in result.crossed] == [
        "Agraciada y Freire",
        "Agraciada y Solari",
        "Agraciada, Treinta y Tres",
    ]
    assert (result.marks, result.agreed) == (4, 1)  # 3 is 2 again, pressed twice
    assert [one.pressed for one in result.crossed] == [1, 2, 4]
    assert "every one of" not in format_notebook(result, tmp_path / "x.txt")


def test_a_mark_at_no_corner_is_said_with_the_line_to_fill_in(tmp_path):
    result = made(tmp_path, log=pressed(tmp_path, (5, 40)))
    assert len(result.crossed) == 3 and result.agreed == 0
    said = format_notebook(result, tmp_path / "x.txt")
    assert "  17:00:40 NAME @ -34.900000, -56.199492\n    mark 5: 45 m from the nearest" in said


def test_a_mark_in_a_long_silence_is_given_no_place(tmp_path):
    reports = route(ALONG, skip=range(40, 101))
    result = made(tmp_path, reports=reports, log=pressed(tmp_path, (2, 70)))
    assert [one.name for one in result.crossed] == [
        "Agraciada y Freire",
        "Agraciada, Treinta y Tres",
    ]
    said = format_notebook(result, tmp_path / "x.txt")
    assert "  17:01:10 NAME\n    mark 2: the GPS had no position then" in said


def test_a_corner_come_back_to_after_a_long_silence_is_two_crossings(tmp_path):
    # Past Freire at 10, silent until 50, and pressed there again, 20 m off the street.
    off = (NORTH + 0.00018, WEST)
    legs = [(0, (NORTH, WEST - 0.0002)), (10, (NORTH, WEST)), (50, off), (300, off)]
    reports = route(legs, skip=range(12, 50))
    result = made(tmp_path, reports=reports, log=pressed(tmp_path, (1, 60)))
    assert result.agreed == 0 and not result.unplaced


def test_a_mark_between_two_corners_as_near_is_not_guessed(tmp_path):
    close = MIDDLE + 0.0003  # 27 m on
    street = Street("Agraciada", ((NORTH, WEST), (NORTH, MIDDLE), (NORTH, close), (NORTH, EAST)))
    town = StreetMap(roads=(street, down("Solari", MIDDLE), down("Pasaje", close)))
    legs = [(0, (NORTH + 0.00016, MIDDLE + 0.00014)), (300, (NORTH + 0.00016, MIDDLE + 0.00014))]
    result = made(tmp_path, legs, town, log=pressed(tmp_path, (9, 70)))
    assert result.crossed == []
    assert [one.why for one in result.unplaced] == [
        "as near Agraciada y Pasaje as Agraciada y Solari"
    ]


def test_a_mark_whose_moment_is_in_doubt_is_not_placed_unless_told(tmp_path):
    late = [dict(one) for one in route(ALONG, skip=range(64, 77))]
    for one in late:
        taken = datetime.fromisoformat(one["time"])
        one["received"] = (taken + timedelta(seconds=9)).isoformat()
    log = pressed(tmp_path, (7, 70))
    result = made(tmp_path, reports=late, log=log)
    assert [one.why for one in result.unplaced] == ["the laptop's clock was off, as said above"]
    trusted = made(tmp_path, reports=late, log=log, trust_clock=True)
    assert [one.pressed for one in trusted.crossed] == [None, 7, None]


def test_a_mark_with_no_number_is_no_mark(tmp_path):
    log = walk(tmp_path)
    with log.open("a", encoding="utf-8") as more:
        more.write(f'{{"time": "{at(40).isoformat()}", "event": "mark", "outing": "o1"}}\n')
    assert made(tmp_path, log=log).marks == 0


# --- the clocks -----------------------------------------------------------------


def on_board(tmp_path, moved, reports=None):
    """A walk and a GPS log that share a clock, the laptop's time of day `moved` as they ran."""
    log = jsonl(tmp_path / "paseo.jsonl", aboard(walk_records(), moved))
    return log, arriving(route(ALONG) if reports is None else reports, moved=moved)


def test_the_times_are_the_laptops_when_its_clock_was_off(tmp_path):
    log, reports = on_board(tmp_path, lambda second: -300.0)
    result = made(tmp_path, log=log, reports=reports)
    assert lines(result)[1:] == [
        "16:55:10 Agraciada y Freire",
        "16:56:10 Agraciada y Solari",
        "16:57:10 Agraciada, Treinta y Tres",
    ]
    assert result.covered == 25


@pytest.mark.parametrize("step", [-20.0, 40.0])
def test_a_clock_set_during_the_walk_is_read_back_at_the_right_moments(tmp_path, step):
    # The notebook says what the clock said, and the reconciliation puts it right.
    log, reports = on_board(tmp_path, lambda second: step if second >= 100 else 0.0)
    result = made(tmp_path, log=log, reports=reports)
    target = tmp_path / "hecha.txt"
    write_notebook(target, result)
    placed = reconcile(log, target, streets=TOWN)
    first = records_for_outing(read_log(log))[0].time
    since = [(one.time - first).total_seconds() for one in placed.waypoints]
    assert since == pytest.approx([10, 70, 130], abs=1.0)


def test_a_crossing_the_clocks_leave_in_doubt_is_left_out_unless_told(tmp_path):
    late = [dict(one, received=None) for one in route(ALONG)]
    for second, one in enumerate(late):
        one["received"] = (at(second) + timedelta(seconds=9)).isoformat()
    result = made(tmp_path, reports=late)
    assert not result.crossed and len(result.doubtful) == 3
    said = format_notebook(result, tmp_path / "x.txt")
    assert "so none was written" in said and "Left out, since when they were passed" in said
    assert "17:00:10 Agraciada y Freire: the laptop's clock was off" in said
    assert len(made(tmp_path, reports=late, trust_clock=True).crossed) == 3


def test_a_walk_past_midnight_dates_the_day_it_goes_into(tmp_path):
    hours = 7 * 3600 - 60  # so that a minute in is midnight
    log = jsonl(tmp_path / "noche.jsonl", walk_records(start=hours))
    reports = route([(hours + second, where) for second, where in ALONG])
    result = made(tmp_path, log=log, reports=reports)
    assert lines(result) == [
        "date 2026-09-05",
        "23:59:10 Agraciada y Freire",
        "date 2026-09-06",
        "00:00:10 Agraciada y Solari",
        "00:01:10 Agraciada, Treinta y Tres",
    ]
    target = tmp_path / "hecha.txt"
    write_notebook(target, result)
    read = read_notebook(target, START.date(), START.tzinfo)
    assert [one.time for one in read] == [at(hours + second) for second in (10, 70, 130)]


# --- what it refuses ------------------------------------------------------------


def test_what_there_is_nothing_to_make_a_notebook_from_is_an_error(tmp_path):
    with pytest.raises(NotebookError, match="no walk called 'o9'"):
        made(tmp_path, outing="o9")
    with pytest.raises(NotebookError, match="no timestamped scans"):
        made(tmp_path, log=jsonl(tmp_path / "vacio.jsonl", []))
    with pytest.raises(GeotagError, match="no position with a fix"):
        made(tmp_path, reports=[{"class": "SKY"}])
    with pytest.raises(GeotagError, match="draws no corner"):
        made(tmp_path, streets=StreetMap(roads=(across("Agraciada", NORTH),)))


# --- the command ----------------------------------------------------------------


@pytest.fixture
def files(tmp_path):
    calles = tmp_path / "calles.jsonl"
    write_streets(calles, TOWN)
    return [str(walk(tmp_path)), str(gps(tmp_path, route(ALONG)))], ["--streets", str(calles)]


def test_the_command_writes_the_notebook_beside_the_log_and_never_over_one(files, tmp_path, capsys):
    given, streets = files
    assert cli.main(["--notebook-from-gps", *given, *streets]) == 0
    out = capsys.readouterr().out
    target = tmp_path / "paseo.notebook.txt"
    assert f"3 crossings at 3 corners, written to {target}." in out
    assert "The GPS came within 0 m of every one of them" in out
    assert "25 of 60 scans are between them." in out
    assert "The laptop's clock agreed with GNSS time" in out
    before = target.read_text(encoding="utf-8")
    assert cli.main(["--notebook-from-gps", *given, *streets]) == 1
    assert "already there and was left alone" in capsys.readouterr().err
    assert target.read_text(encoding="utf-8") == before
    mine = tmp_path / "mia.txt"
    names = ["--names-from", str(target), "--out", str(mine)]
    assert cli.main(["--notebook-from-gps", *given, *streets, *names]) == 0
    assert mine.read_text(encoding="utf-8") == before


def test_the_command_that_finds_no_two_crossings_writes_nothing_and_exits_one(
    files, tmp_path, capsys
):
    (log, _), streets = files
    still = gps(tmp_path, [tpv(second, NORTH, WEST) for second in range(300)], "quieto.jsonl")
    assert cli.main(["--notebook-from-gps", log, str(still), *streets]) == 1
    assert "went past 1 corner" in capsys.readouterr().out
    assert not (tmp_path / "paseo.notebook.txt").exists()


def test_a_streets_file_that_is_not_there_says_what_writes_one(files, tmp_path, capsys):
    given, _ = files
    missing = str(tmp_path / "no.jsonl")
    assert cli.main(["--notebook-from-gps", *given, "--streets", missing]) == 1
    assert "no such streets file. --geocode --streets --surroundings" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (["--notebook-from-gps", "a", "b"], "--notebook-from-gps: --streets is needed"),
        (["--names-from", "a"], "--names-from: only meaningful together with --notebook-from-gps"),
        (
            ["--notebook-from-gps", "a", "b", "--streets", "c", "--geotag", "d", "e", "f"],
            "--geotag, --notebook-from-gps: each of these is a command of its own",
        ),
    ],
)
def test_the_command_line_refuses_what_cannot_mean_anything(flags, said, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(flags)
    assert stopped.value.code == 2 and said in capsys.readouterr().err
