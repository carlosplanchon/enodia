"""Tests for the streets as OpenStreetMap draws them, and for walking along one."""

import json

import pytest
from conftest import no_room_past

from enodia.reconcile import Position, Waypoint, block_line, reconcile
from enodia.streets import (
    Street,
    StreetMap,
    distance_metres,
    joined,
    line_length_m,
    nearest_point,
    point_along,
    read_streets,
    write_streets,
)

# A block that bends north and comes back: the chord misses its middle by 78 m.
BEND = (
    (-34.9000, -56.2000),
    (-34.8995, -56.1990),
    (-34.8993, -56.1975),
    (-34.8995, -56.1960),
    (-34.9000, -56.1950),
)
CURVE = StreetMap((Street("Curva", BEND),))


def test_a_drawn_line_is_measured_along_its_bends_and_not_across_them():
    assert line_length_m(BEND) > distance_metres(*BEND[0], *BEND[-1])
    assert line_length_m(BEND) == pytest.approx(491, abs=5)
    assert line_length_m(BEND[:1]) == 0.0


def test_a_point_along_a_line_is_found_by_distance_walked_not_by_vertex():
    assert point_along(BEND, 0.0) == BEND[0]
    assert point_along(BEND, 1.0) == BEND[-1]
    middle = point_along(BEND, 0.5)
    assert middle[0] == pytest.approx(-34.8993, abs=0.0002)  # on the curve, not on the chord
    assert point_along(BEND, -1.0) == BEND[0] and point_along(BEND, 2.0) == BEND[-1]


def test_a_line_of_one_point_or_no_length_is_that_point():
    assert point_along([(-34.9, -56.2)], 0.5) == (-34.9, -56.2)
    assert point_along([(-34.9, -56.2), (-34.9, -56.2)], 0.5) == (-34.9, -56.2)


def test_the_nearest_point_of_a_line_need_not_be_a_vertex():
    # Beside the middle of the second segment, a little south of it.
    beside = (-34.8996, -56.19825)
    where, point, off = nearest_point(BEND, beside)
    assert where[0] == 1 and 0.3 < where[1] < 0.7
    assert off == pytest.approx(distance_metres(*beside, *point), abs=0.01) and off < 30
    # At a vertex, and written as the start of the next segment whichever side found it.
    assert nearest_point(BEND, BEND[2])[0] == (2, 0.0)
    assert nearest_point(BEND, BEND[-1])[0] == (3, 1.0)  # the last vertex ends the last segment
    # A segment of no length is a point, and being on it is being at it.
    assert nearest_point((BEND[0], BEND[0], BEND[1]), BEND[0])[2] == 0.0


def test_a_mark_halfway_down_a_straight_block_still_gets_its_drawing():
    # OpenStreetMap puts vertices where a way bends or meets another, so a
    # straight block is two vertices two hundred metres apart. Matched to the
    # nearest vertex within 25 m, a mark halfway down it was a hundred metres
    # from either and the block fell back to the chord.
    corner_a, corner_b = (-34.8800, -56.1960), (-34.8800, -56.1938)
    straight = StreetMap((Street("Recta", (corner_a, corner_b)),))
    middle = point_along((corner_a, corner_b), 0.5)
    drawn = straight.between(corner_a, middle)
    assert drawn is not None and drawn[-1] == middle
    assert line_length_m(drawn) == pytest.approx(distance_metres(*corner_a, *middle), abs=1)
    # And on from there, the other half.
    rest = straight.between(middle, corner_b)
    assert rest is not None and line_length_m(rest) == pytest.approx(line_length_m(drawn), abs=1)


def test_the_block_between_two_crossings_is_the_run_of_the_way_between_them():
    drawn = CURVE.between(BEND[0], BEND[-1])
    assert drawn is not None
    assert drawn[0] == BEND[0] and drawn[-1] == BEND[-1]
    assert line_length_m(drawn) == pytest.approx(491, abs=5)


def test_a_block_walked_the_other_way_round_comes_out_the_other_way_round():
    drawn = CURVE.between(BEND[-1], BEND[0])
    assert drawn is not None and drawn[0] == BEND[-1] and drawn[-1] == BEND[0]


def test_a_crossing_nowhere_near_the_drawing_falls_back_to_the_chord():
    assert CURVE.between((-34.95, -56.30), BEND[-1]) is None
    assert CURVE.between(BEND[0], (-34.95, -56.30)) is None


def test_two_crossings_at_the_same_vertex_have_no_block_between_them():
    assert CURVE.between(BEND[0], BEND[0]) is None


def test_a_street_drawn_as_one_point_is_no_help():
    assert StreetMap((Street("Punto", ((-34.9, -56.2),)),)).between(BEND[0], BEND[-1]) is None


def test_a_way_that_loops_the_long_way_round_is_refused_rather_than_followed():
    # The two crossings are 20 m apart but the way between them runs a kilometre.
    detour = (
        (-34.90000, -56.20000),
        (-34.89500, -56.20000),
        (-34.89500, -56.19500),
        (-34.90018, -56.20000),
    )
    assert StreetMap((Street("Vuelta", detour),)).between(detour[0], detour[-1]) is None


def test_the_closest_drawing_wins_when_more_than_one_could_serve():
    near = Street("Cerca", (BEND[0], BEND[-1]))
    far = Street("Lejos", ((-34.90015, -56.20000), (-34.90015, -56.19500)))
    chosen = StreetMap((far, near)).between(BEND[0], BEND[-1])
    assert chosen is not None and len(chosen) == 4  # the two crossings plus the two vertices


def test_a_street_split_into_several_ways_is_one_line_for_the_block_between_them():
    # OpenStreetMap starts a new way wherever a tag changes, so the two marks of
    # one block often sit on different ways of the same street. Looked for one
    # way at a time, that block was never found and fell back to the chord.
    a, m, b = BEND[0], BEND[2], BEND[-1]
    for ways in (((a, m), (m, b)), ((a, m), (b, m)), ((m, a), (m, b)), ((m, a), (b, m))):
        streets = StreetMap(tuple(Street("Curva", way) for way in ways))
        drawn = streets.between(a, b)
        assert drawn is not None and m in drawn, ways
        assert line_length_m(drawn) == pytest.approx(
            distance_metres(*a, *m) + distance_metres(*m, *b), abs=1
        )
        assert len(streets) == 2  # the file still has two ways
    # Three ways, chained whatever order the file lists them in.
    three = StreetMap(
        (Street("Curva", (a, BEND[1])), Street("Curva", (m, b)), Street("Curva", (BEND[1], m)))
    )
    drawn = three.between(a, b)
    assert drawn is not None
    assert line_length_m(drawn) == pytest.approx(line_length_m((a, BEND[1], m, b)), abs=1)
    # Two streets with different names are never chained, whatever they touch.
    assert StreetMap((Street("Una", (a, m)), Street("Otra", (m, b)))).between(a, b) is None


def test_a_block_is_drawn_once_for_each_two_marks_and_handed_back_after(monkeypatch):
    # A reconciliation asks for the block between two crossings again for every
    # scan it places on it. The drawing never changes and neither does the
    # block, so it is drawn the first time and handed back every time after.
    tried = []

    def counted(line, place):
        tried.append(place)
        return nearest_point(line, place)

    monkeypatch.setattr("enodia.streets.nearest_point", counted)
    curve = StreetMap((Street("Curva", BEND),))  # its own, with nothing drawn yet
    drawn = curve.between(BEND[0], BEND[-1])
    once = len(tried)
    assert drawn is not None and once > 0
    assert curve.between(BEND[0], BEND[-1]) is drawn
    assert len(tried) == once
    # The other way round, or with a reach of its own, is another question, and
    # so is the same one asked of another map, even one drawn the same.
    assert curve.between(BEND[-1], BEND[0]) == drawn[::-1]
    assert curve.between(BEND[0], BEND[-1], within_m=10.0) == drawn
    assert StreetMap((Street("Curva", BEND),)).between(BEND[0], BEND[-1]) == drawn
    assert len(tried) == 4 * once


# --- the file -----------------------------------------------------------------


def test_the_drawn_streets_survive_a_round_trip_through_the_file(tmp_path):
    path = tmp_path / "calles.jsonl"
    assert write_streets(path, CURVE) == 1
    back = read_streets(path)
    assert len(back) == 1
    assert back.streets[0].name == "Curva"
    assert back.streets[0].length_m == pytest.approx(line_length_m(BEND), abs=1)
    assert json.loads(path.read_text(encoding="utf-8"))["street"] == "Curva"


def test_streets_that_could_not_all_be_written_leave_the_file_from_before(tmp_path):
    # Written into the name itself, a disk that filled half way left streets that stop
    # in the middle under it, and those are read as a smaller map that looks like any
    # other: every block past the cut back on the straight line between its corners.
    path = tmp_path / "calles.jsonl"
    assert write_streets(path, CURVE) == 1
    before = path.read_bytes()
    many = StreetMap(streets=tuple(Street(f"Calle {n}", BEND) for n in range(40)))
    with no_room_past(len(before) + 50), pytest.raises(OSError, match="File too large"):
        write_streets(path, many)
    assert path.read_bytes() == before and read_streets(path) == CURVE
    assert [one.name for one in tmp_path.iterdir()] == ["calles.jsonl"]
    # And where there was none there is none, with some of the streets in it.
    new = tmp_path / "otras.jsonl"
    with no_room_past(100), pytest.raises(OSError, match="File too large"):
        write_streets(new, many)
    assert [one.name for one in tmp_path.iterdir()] == ["calles.jsonl"]
    assert write_streets(new, many) == 40 and read_streets(new) == many


def test_a_missing_streets_file_reads_as_no_streets_at_all(tmp_path):
    assert len(read_streets(tmp_path / "todavia-no.jsonl")) == 0


def test_a_line_of_the_streets_file_that_is_not_a_street_is_skipped(tmp_path):
    path = tmp_path / "calles.jsonl"
    # The last is one of brackets deeper than is read, which used to end the reading.
    deep = "[" * 200_000 + "]" * 200_000
    path.write_text(
        "\n"
        "no es json\n"
        "[1, 2]\n"
        '{"street": 7, "line": []}\n'
        '{"street": "Sin trazo", "line": "no es una lista"}\n'
        '{"street": "Vacia", "line": []}\n'
        '{"street": "Buena", "line": [[-34.9, -56.2], "torcido", [-34.9, -56.19]]}\n'
        f'{{"street": "Honda", "line": {deep}}}\n'
    )
    back = read_streets(path)
    assert len(back) == 1 and back.streets[0].name == "Buena"
    assert len(back.streets[0].line) == 2  # the malformed point was left out


# --- what it changes about a reconciliation -----------------------------------


def wp(minute, name, place=None):
    from datetime import datetime, timedelta, timezone

    tz = timezone(timedelta(hours=-3))
    lat, lon = place if place else (None, None)
    return Waypoint(datetime(2026, 9, 5, 17, minute, tzinfo=tz), name, lat, lon)


def test_a_position_without_a_drawing_stays_on_the_straight_line():
    here, there = wp(0, "A", BEND[0]), wp(4, "B", BEND[-1])
    plain = Position(here, there, 0.5)
    assert plain.coordinates == pytest.approx((-34.9000, -56.1975))
    assert plain.length_m == pytest.approx(distance_metres(*BEND[0], *BEND[-1]), abs=1)


def test_a_position_with_a_drawing_follows_the_street():
    here, there = wp(0, "A", BEND[0]), wp(4, "B", BEND[-1])
    drawn = Position(here, there, 0.5, block_line(here, there, CURVE))
    assert drawn.coordinates is not None
    assert drawn.coordinates[0] == pytest.approx(-34.8993, abs=0.0002)
    assert drawn.length_m == pytest.approx(491, abs=5)
    # And that is 78 m from where the chord would have put the same scan.
    plain = Position(here, there, 0.5).coordinates
    assert plain is not None
    assert distance_metres(*drawn.coordinates, *plain) == pytest.approx(78, abs=5)


def test_a_crossing_without_coordinates_has_no_block_to_draw():
    assert block_line(wp(0, "A"), wp(4, "B", BEND[-1]), CURVE) is None
    assert block_line(wp(0, "A", BEND[0]), wp(4, "B", BEND[-1]), None) is None


def test_a_whole_reconciliation_places_its_scans_along_the_street(tmp_path, monkeypatch):
    from enodia import netlog
    from enodia.netlog import NetworkLog

    stamps = iter(f"2026-09-05T17:0{minute}:00-03:00" for minute in (1, 2, 3))
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    log = NetworkLog(tmp_path / "paseo.jsonl")
    for _ in range(3):
        log.record_scan([])
    nb = tmp_path / "libreta.txt"
    nb.write_text(f"17:00 A @ {BEND[0][0]}, {BEND[0][1]}\n17:04 B @ {BEND[-1][0]}, {BEND[-1][1]}\n")
    plain = reconcile(log.path, nb, by_movement=False)
    drawn = reconcile(log.path, nb, by_movement=False, streets=CURVE)
    assert plain.streets is None and drawn.streets is CURVE
    middle_plain = plain.placed[1].position.coordinates
    middle_drawn = drawn.placed[1].position.coordinates
    assert middle_plain is not None and middle_drawn is not None
    assert middle_drawn[0] > middle_plain[0]  # on the curve, north of the chord


def test_the_report_says_how_many_blocks_followed_the_drawing(tmp_path, monkeypatch):
    # A streets file that drew none of the blocks walked looked exactly like one
    # that drew them all: every block was on the chord and nothing said so.
    from enodia import netlog
    from enodia.netlog import NetworkLog
    from enodia.reconcile import format_report

    stamps = iter(f"2026-09-05T17:0{minute}:00-03:00" for minute in (1, 3, 5, 7))
    monkeypatch.setattr(netlog, "now_iso", lambda ago=0.0: next(stamps))
    log = NetworkLog(tmp_path / "paseo.jsonl")
    for _ in range(4):
        log.record_scan([])
    nb = tmp_path / "libreta.txt"
    nb.write_text(
        f"17:00 A @ {BEND[0][0]}, {BEND[0][1]}\n17:04 B @ {BEND[-1][0]}, {BEND[-1][1]}\n"
        "17:08 C @ -34.9100, -56.2000\n"
    )
    report = format_report(reconcile(log.path, nb, by_movement=False, streets=CURVE))
    assert (
        "Blocks: 1 of 2 follow the street as drawn, 1 on the straight line between their marks"
        in report
    )
    assert "Blocks:" not in format_report(reconcile(log.path, nb, by_movement=False))
    # A stop written down twice, with a scan in it, is not a block nobody drew.
    ends = [f"{lat}, {lon}" for lat, lon in (BEND[0], BEND[-1])]
    nb.write_text(f"17:00 A @ {ends[0]}\n17:04 B @ {ends[1]}\n17:08 B @ {ends[1]}\n")
    assert "Blocks: 1 of 1 follow" in format_report(reconcile(log.path, nb, streets=CURVE))


def test_the_buildings_go_into_the_file_and_come_back_out(tmp_path):
    path = tmp_path / "calles.jsonl"
    block = ((-34.9, -56.2), (-34.9, -56.199), (-34.8995, -56.199), (-34.9, -56.2))
    assert write_streets(path, StreetMap((Street("Curva", BEND),), (block,))) == 2
    back = read_streets(path)
    assert len(back) == 1 and len(back.buildings) == 1
    assert back.buildings[0] == block


def test_a_building_of_fewer_than_three_corners_is_not_a_building(tmp_path):
    path = tmp_path / "calles.jsonl"
    path.write_text('{"building": [[-34.9, -56.2], [-34.9, -56.19]]}\n{"building": "no"}\n')
    assert read_streets(path).buildings == ()


def test_a_coordinate_that_is_not_a_coordinate_is_dropped_and_not_crashed_on(tmp_path):
    # This file is written once and then lives beside the notebook, where it
    # gets copied about and opened in an editor. A string where a latitude
    # belongs used to end a whole reconciliation in a ValueError out of float().
    path = tmp_path / "calles.jsonl"
    path.write_text(
        '{"street": "Buena", "line": [[-34.9, -56.2], ["oops", -56.19], [-34.89, -56.19]]}\n'
        '{"street": "Fuera del mundo", "line": [[-34.9, -56.2], [-91.0, -56.19]]}\n'
        '{"street": "No numero", "line": [[NaN, -56.2], [-34.9, -56.19]]}\n'
        '{"street": "Media", "line": [[-34.9, -56.2], [-34.89]]}\n'
    )
    back = read_streets(path)
    # Only the one that still has two real points left is a line at all.
    assert [street.name for street in back.streets] == ["Buena"]
    assert back.streets[0].line == ((-34.9, -56.2), (-34.89, -56.19))


def test_a_streets_file_that_cannot_be_read_is_not_a_map_with_no_streets_in_it(tmp_path):
    # A file that is not there is no geometry, which is the ordinary case: it is
    # what --streets names before --geocode has written it. Every other failure
    # is raised, because failing to read the streets is not evidence that there
    # are none, and an empty map places every block on the chord and looks
    # exactly like a good answer.
    assert len(read_streets(tmp_path / "todavia-no.jsonl")) == 0
    folder = tmp_path / "calles.jsonl"
    folder.mkdir()
    with pytest.raises(OSError):
        read_streets(folder)


RING = ((-34.9, -56.2), (-34.9, -56.199), (-34.8995, -56.199), (-34.9, -56.2))
ISLAND = ((-34.8999, -56.1998), (-34.8999, -56.1995), (-34.8997, -56.1995), (-34.8999, -56.1998))


def test_the_neighbourhood_goes_into_the_file_and_comes_back_out_whole(tmp_path):
    path = tmp_path / "calles.jsonl"
    drawn = StreetMap(
        streets=(Street("Curva", BEND),),
        buildings=(RING,),
        water=((RING, ISLAND),),
        rivers=(BEND,),
        parks=((RING,),),
        roads=(Street("Rambla", BEND),),
    )
    assert write_streets(path, drawn) == 6
    assert read_streets(path) == drawn
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [next(iter(row)) for row in rows] == [
        "street",
        "road",
        "building",
        "water",
        "river",
        "park",
    ]


def test_a_street_spelled_with_half_of_a_pair_is_read_with_the_mark_of_it(tmp_path):
    # None is written here: `write_streets` puts the mark of a character that could not
    # be read where a name has half of a pair. A file made by another program may spell
    # one out, and it was read as it stood, a name no file takes: the run that drew the
    # street on its page ended there.
    path = tmp_path / "calles.jsonl"
    line = json.dumps([list(place) for place in BEND])
    path.write_text(
        f'{{"street": "Paso\\ud83d de los Toros", "line": {line}}}\n'
        f'{{"road": "Rambla\\udcf1", "line": {line}}}\n'
        f'{{"street": "Curva", "line": {line}}}\n',
        encoding="utf-8",
    )
    back = read_streets(path)
    assert [one.name for one in back.streets] == ["Paso\ufffd de los Toros", "Curva"]
    assert [one.name for one in back.roads] == ["Rambla\ufffd"]
    assert write_streets(tmp_path / "otra.jsonl", back) == 3
    assert read_streets(tmp_path / "otra.jsonl") == back


def test_a_street_named_with_the_end_of_a_line_is_still_a_street(tmp_path):
    # A name is OpenStreetMap's, which is anybody's to write. What ends a line to
    # `str.splitlines` and is no newline made two lines of the street, and neither one.
    path = tmp_path / "calles.jsonl"
    drawn = StreetMap(
        streets=(Street("Paso\u2028de\x85los\u2029Toros", BEND), Street("Curva", BEND)),
        roads=(Street("Rambla\u2028Sur", BEND),),
    )
    assert write_streets(path, drawn) == 3
    assert read_streets(path) == drawn
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3
    # And a file from before, which has the name as it came.
    rows = [
        {kind: one.name, "line": [list(place) for place in one.line]}
        for kind, one in (
            ("street", drawn.streets[0]),
            ("street", drawn.streets[1]),
            ("road", drawn.roads[0]),
        )
    ]
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    assert len(path.read_text(encoding="utf-8").splitlines()) == 7  # what it was read as
    assert read_streets(path) == drawn


def test_a_file_from_before_the_neighbourhood_reads_as_it_always_did(tmp_path):
    path = tmp_path / "calles.jsonl"
    path.write_text(
        json.dumps({"street": "Curva", "line": [list(place) for place in BEND]})
        + "\n"
        + json.dumps({"building": [list(place) for place in RING]})
        + "\n"
    )
    back = read_streets(path)
    assert back == StreetMap((Street("Curva", BEND),), (RING,))
    assert not StreetMap((Street("Curva", BEND),)).surroundings
    assert back.surroundings


def test_a_street_nobody_walked_is_drawn_and_never_taken_for_a_block():
    # The neighbourhood's roads are every named street in the box. One that
    # runs through both marks would be a better match than the walked street
    # if it were allowed to compete, and it is not.
    beside = StreetMap(roads=(Street("Otra", BEND),))
    assert beside.between(BEND[0], BEND[-1]) is None
    assert CURVE.between(BEND[0], BEND[-1]) is not None


def test_an_area_keeps_the_rings_that_are_rings(tmp_path):
    path = tmp_path / "calles.jsonl"
    path.write_text(
        '{"water": [[[-34.9, -56.2], [-34.9, -56.19]], "no", '
        "[[-34.9, -56.2], [-34.9, -56.19], [-34.89, -56.19]]]}\n"
        '{"water": [[[-34.9, -56.2]]]}\n'
        '{"park": "no"}\n'
        '{"river": [[-34.9, -56.2]]}\n'
        '{"road": 7, "line": [[-34.9, -56.2], [-34.9, -56.19]]}\n'
    )
    back = read_streets(path)
    assert back.water == ((((-34.9, -56.2), (-34.9, -56.19), (-34.89, -56.19)),),)
    assert back.parks == () and back.rivers == () and back.roads == ()


def test_pieces_that_meet_are_joined_whichever_way_round_they_were_drawn():
    a, b, c, d = (0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0)
    # Head to head, tail to tail, and one piece too short to be a line.
    assert joined([(a, b), (c, b), (c, d), (d,)]) == [(a, b, c, d)]
    assert joined([(a, b), (c, d)]) == [(a, b), (c, d)]
