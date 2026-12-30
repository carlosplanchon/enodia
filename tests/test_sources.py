"""Where the fingerprints of a map came from, as the map itself says it."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from test_geotag import at, gps, jsonl, route

from enodia import fingerprint
from enodia.fingerprint import (
    Fingerprint,
    Place,
    add_to_map,
    as_added,
    doubled_walks,
    fingerprints_from,
    outing_name,
    read_map,
    read_sources,
    untold,
    write_map,
)
from enodia.merge import merge_maps
from enodia.netlog import read_log, read_walk, records_for_outing
from enodia.provenance import software
from enodia.reconcile import reconcile
from enodia.sources import (
    PLACED_BY,
    FileRead,
    Placing,
    Replaced,
    Source,
    has_no_place,
    how_placed,
    in_place_of,
    source_from_json,
    source_name,
    source_to_json,
)
from enodia.streets import Street, StreetMap, read_streets, write_streets
from enodia.system import kind_of, session_logs
from enodia.track import GpsTrack

WEST, MIDDLE, EAST = (-34.900, -56.200), (-34.900, -56.199), (-34.900, -56.198)
NOTEBOOK = (
    "17:00:10 A y B @ -34.900000, -56.200000\n"
    "17:01:50 A y C @ -34.900000, -56.199000\n"
    "17:02:50 A y D @ -34.900000, -56.198000\n"
)
# The first block goes round something, and is longer than from corner to corner.
BENT = StreetMap((Street("A", (WEST, (-34.9004, -56.1995), MIDDLE, EAST)),))
# Halfway down the first block at 30 s, stood there until 90, and off again.
STOPPED = [
    (0, WEST),
    (10, WEST),
    (30, (-34.900, -56.1995)),
    (90, (-34.900, -56.1995)),
    (110, MIDDLE),
    (170, EAST),
    (300, EAST),
]
NAME = "3f9a2c1d5b7e80461c2d3e4f5a6b7c8d"
MADE_WITH = {"sweep": "busy", "os": "Linux"}


def heard(address, frequency=2412, dbm=-60):
    return {"ssid": "Red", "bssid": address, "frequency": frequency, "signal_dbm": dbm}


def scans(outing=NAME, start=0, **capture):
    """A walk of five minutes with a scan every five seconds: one band each time and the other
    every third, from the first. What is in view changes with each scan, but for the minute in
    which whoever carried it stood still."""
    found = []
    for cycle, second in enumerate(range(0, 300, 5), 1):
        both, still = cycle % 3 == 1, 30 <= second < 90
        here = 6 if still else second // 5
        networks = [heard(f"02:00:00:00:00:{one:02x}", dbm=-60 - one) for one in (here, here + 1)]
        if both:
            networks.append(heard(f"06:00:00:00:00:{here // 4:02x}", 5180, -70 - here // 4))
        found.append(
            {
                "time": at(start + second).isoformat(),
                "event": "scan",
                "interface": "wlan0",
                "cycle": cycle,
                "swept": [2412, 5180] if both else [2412],
                "networks": networks,
            }
        )
    if outing:
        found = [{**one, "outing": outing} for one in found]
    if capture:
        found[0]["capture"] = capture
    return found


def two_a_second(outing=NAME):
    """The scans of a walk with two in each second that has any, as a log to the second has them
    of a card that is done with one and begins the next. The two heard the same in the minute
    that it stood still, and something else in any other."""
    records = scans(outing, **MADE_WITH)
    for first, second in zip(records[::2], records[1::2], strict=True):
        second["time"] = first["time"]
    return records


def files(folder):
    """The log of that walk, its notebook, the streets it went along and what a GPS had of it."""
    folder.mkdir(exist_ok=True)
    note, streets = folder / "libreta.txt", folder / "calles.jsonl"
    note.write_text(NOTEBOOK, encoding="utf-8")
    write_streets(streets, BENT)
    return (
        jsonl(folder / "paseo.jsonl", scans(**MADE_WITH)),
        note,
        streets,
        gps(folder, route(STOPPED)),
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_map_says_which_files_a_walk_came_from_and_how_it_was_placed(tmp_path):
    log, note, streets, track = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note, True, read_streets(streets), gps=GpsTrack(track, True))
    first, *rows = lines(mapa)
    ran = software()
    assert first == {
        "source": first["source"],
        "schema": 2,
        "outing": NAME,
        "log": {"file": "paseo.jsonl", "sha256": digest(log)},
        "placed": {
            "pace": "movement",
            "notebook": {"file": "libreta.txt", "sha256": digest(note)},
            "streets": {"file": "calles.jsonl", "sha256": digest(streets)},
            "gps": {"file": "gps.jsonl", "sha256": digest(track), "trust_clock": True},
            **{key: ran[key] for key in PLACED_BY},
        },
        "swept": [2412, 5180],
        "captures": [{"first_cycle": 1, **MADE_WITH}],
    }
    assert len(first["source"]) == 16
    assert len(rows) == 33 and {row["source"] for row in rows} == {first["source"]}
    said = "from paseo.jsonl and libreta.txt, by movement, along the streets of calles.jsonl, "
    assert how_placed(*read_sources(mapa).values()) == f"{said}where the GPS of gps.jsonl was"


def test_a_walk_placed_by_its_notebook_alone_says_so(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    placed = lines(mapa)[0]["placed"]
    assert (placed["pace"], placed["streets"], placed["gps"]) == ("clock", None, None)
    # `--streets` may name a file that is not there yet, which is no streets at all.
    other = tmp_path / "otro.jsonl"
    add_to_map(other, log, note, streets=read_streets(tmp_path / "nada.jsonl"))
    assert other.read_bytes() == mapa.read_bytes()
    assert how_placed(*read_sources(mapa).values()) == (
        "from paseo.jsonl and libreta.txt, by the clock"
    )


def test_what_was_given_and_came_from_no_file_is_said_to_be_there(tmp_path):
    # A program can have the streets from anywhere, and place the scans by a GPS of its own.
    log, note, _, track = files(tmp_path)

    class Whereabouts:
        read_from, trust_clock = None, False

        def place(self, records, scans, positions):
            return GpsTrack(track).place(records, scans, positions)

    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note, streets=BENT, gps=Whereabouts())
    placed = lines(mapa)[0]["placed"]
    assert placed["streets"] == {"file": None, "sha256": None}
    assert placed["gps"] == {"file": None, "sha256": None, "trust_clock": False}
    said = how_placed(*read_sources(mapa).values())
    assert said.endswith("along the streets of no file, where the GPS of no file was")


def test_a_fingerprint_says_which_scan_it_was_and_which_one_heard_what_it_did_not(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    records = {one.cycle: one for one in read_log(log)}
    rows = lines(mapa)[1:]
    # From 17:00:10 to 17:02:50, which are the third scan and the thirty-fifth.
    assert [row["cycle"] for row in rows] == list(range(3, 36))
    for row in rows:
        assert row["time"] == records[row["cycle"]].time.isoformat()
        here = {one.bssid for one in records[row["cycle"]].networks}
        for network in row["networks"]:
            if network["bssid"] in here:
                assert "cycle" not in network
            else:
                earlier = row["cycle"] - (row["cycle"] - 1) % 3
                assert network["cycle"] == earlier and network["frequency"] == 5180
                assert network["bssid"] in {one.bssid for one in records[earlier].networks}
    assert sum("cycle" in one for row in rows for one in row["networks"]) == 22


def test_what_the_scans_listened_on_is_said_once_and_by_those_that_did_otherwise(tmp_path):
    # Filled in with the ones before it each scan of a walk has listened everywhere, but the
    # ones that had none to look back to, and one of a radio that could not say.
    said = scans()
    for one in said[:7]:
        one["swept"] = [2412]
        one["networks"] = one["networks"][:2]
    del said[20]["swept"]
    log, note, *_ = files(tmp_path)
    jsonl(log, said)
    mapa = tmp_path / "mapa.jsonl"
    result = reconcile(log, note)
    add_to_map(mapa, log, note)
    first, *rows = lines(mapa)
    assert first["swept"] == [2412, 5180]
    otherwise = {row["cycle"]: row["swept"] for row in rows if "swept" in row}
    assert otherwise == {**{cycle: [2412] for cycle in range(3, 10)}, 21: None}
    # And each is read back with what it listened on, whoever it was that said it.
    built = fingerprints_from(result, outing_name(result))
    assert [one.swept for one in read_map(mapa)] == [one.swept for one in built]


def test_a_map_reads_back_as_what_was_added_to_it(tmp_path):
    log, note, streets, _ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    result = reconcile(log, note, streets=read_streets(streets))
    prints = fingerprints_from(result, outing_name(result))
    assert write_map(mapa, prints, sources=[as_added(result.source, prints)]) == 33
    kept = {"security": None, "connected": False, "seen_ms_ago": None}
    for one, built in zip(read_map(mapa), prints, strict=True):
        assert one.place == built.place.kept and one.place != built.place
        assert (one.time, one.cycle, one.source) == (built.time, built.cycle, built.source)
        assert one.networks == tuple(replace(network, **kept) for network in built.networks)
    assert read_sources(mapa) == {result.source.name: as_added(result.source, prints)}


def test_a_source_is_of_the_fingerprints_after_it_until_it_is_said_again(tmp_path):
    # `cat ayer.jsonl hoy.jsonl > mapa.jsonl`, with a walk that both have and a later Enodia
    # filled in from further back. Each has what it listened on in the file it was in.
    log, note, *_ = files(tmp_path)
    ayer, hoy, mapa = (tmp_path / f"{name}.jsonl" for name in ("ayer", "hoy", "mapa"))
    add_to_map(ayer, log, note)
    source, *rows = lines(ayer)
    later = {**source, "swept": [2412], "placed": {**source["placed"], "enodia_version": "9"}}
    jsonl(hoy, [later, *rows])
    mapa.write_bytes(ayer.read_bytes() + hoy.read_bytes())
    swept = [one.swept for one in read_map(mapa)]
    assert swept == [frozenset({2412, 5180})] * 33 + [frozenset({2412})] * 33
    assert read_sources(mapa)[source["source"]].placed.software["enodia_version"] == "9"
    # One that comes before any of it, as in a file that was sorted, has the one there is. And
    # where there is none, as with its line taken out, it does not say what it listened on.
    for given, swept in (([*rows, source], frozenset({2412, 5180})), (rows, None)):
        jsonl(mapa, given)
        assert [one.swept for one in read_map(mapa)] == [swept] * 33
    jsonl(mapa, [*rows, source])


def test_fingerprints_added_to_a_source_the_map_has_go_by_the_one_it_has(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    (source,) = read_sources(mapa).values()
    prints = read_map(mapa)
    other = replace(source, swept=frozenset({5180}))
    write_map(mapa, [replace(prints[0], swept=frozenset({5180}))], sources=[other])
    assert lines(mapa)[-1]["swept"] == [5180] and len(read_sources(mapa)) == 1
    assert read_map(mapa)[-1].swept == {5180}


def test_a_walk_that_was_taken_out_and_is_back_says_which_enodia_placed_it_now(tmp_path):
    # Its fingerprints were deleted by hand and the line of its source was not.
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    source, *rows = lines(mapa)
    jsonl(mapa, [{**source, "placed": {**source["placed"], "enodia_version": "0.0.1"}}])
    assert add_to_map(mapa, log, note)[0] == 33
    assert lines(mapa)[1:] == [source, *rows]
    (now,) = read_sources(mapa).values()
    assert now.placed.software == {key: software()[key] for key in PLACED_BY}


def test_a_source_goes_in_once_and_before_the_first_of_its_fingerprints(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    result = reconcile(log, note)
    prints = fingerprints_from(result, "paseo")
    lone = replace(prints[0], source="", cycle=None, swept=None)
    nobodys = replace(result.source, name="f" * 16)
    assert write_map(mapa, [lone, *prints[:2]], sources=[nobodys, result.source]) == 3
    assert write_map(mapa, prints[2:4], sources=[result.source]) == 2
    kinds = ["source" if "schema" in one else "fingerprint" for one in lines(mapa)]
    assert kinds == ["fingerprint", "source", *["fingerprint"] * 4]
    # An older Enodia adds fingerprints that name none, and one is read that names a source
    # the map has lost.
    assert [bool(one.source) for one in read_map(mapa)] == [False, True, True, True, True]
    text = mapa.read_text(encoding="utf-8").splitlines(keepends=True)
    mapa.write_text("".join(line for line in text if '"schema"' not in line), encoding="utf-8")
    assert read_sources(mapa) == {} and len(read_map(mapa)) == 5
    # Further down than its fingerprints it is their source all the same.
    mapa.write_text("".join([text[0], *text[2:], text[1]]), encoding="utf-8")
    assert list(read_sources(mapa)) == [result.source.name] and len(read_map(mapa)) == 5


def test_a_walk_in_two_notebooks_is_two_sources(tmp_path):
    log, *_ = files(tmp_path)
    first, second = tmp_path / "ida.txt", tmp_path / "vuelta.txt"
    corners = NOTEBOOK.splitlines(keepends=True)
    first.write_text("".join(corners[:2]), encoding="utf-8")
    second.write_text("17:01:51 A y C @ -34.9, -56.199\n" + corners[2], encoding="utf-8")
    mapa = tmp_path / "mapa.jsonl"
    assert [add_to_map(mapa, log, one)[0] for one in (first, second)] == [21, 12]
    one, other = read_sources(mapa).values()
    assert one.outing == other.outing == NAME and one.log == other.log
    assert one.name != other.name
    assert (one.placed.notebook.file, other.placed.notebook.file) == ("ida.txt", "vuelta.txt")


# --- a walk that takes the place of itself -------------------------------------


def test_a_walk_put_in_again_takes_the_place_of_what_the_map_had_of_it(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa, right = tmp_path / "mapa.jsonl", tmp_path / "bien.txt"
    other = jsonl(tmp_path / "otro.jsonl", scans("0" * 32, 1000))
    later = NOTEBOOK.replace("17:0", "17:1").replace("17:10:10", "17:17:00")
    (tmp_path / "otra.txt").write_text(later.replace("17:11:50", "17:18:00"), encoding="utf-8")
    add_to_map(mapa, log, note)
    old, (old_source,) = mapa.read_bytes(), read_sources(mapa)
    # What other programs left in it is kept, down to a byte that is no text and a line that
    # says nothing, and so is another walk.
    add_to_map(mapa, other, tmp_path / "otra.txt")
    others = mapa.read_bytes()[len(old) :] + b'{"note": "caf\xe9"}\nnada\n'
    mapa.write_bytes(old + others)
    right.write_text(NOTEBOOK.replace("17:01:50", "17:01:20"), encoding="utf-8")

    assert add_to_map(mapa, log, right)[0] == 0
    assert mapa.read_bytes() == old + others
    many, name = add_to_map(mapa, log, right, instead=True)
    assert (many, name) == (33, f"{at(10).isoformat()}/{NAME}")
    assert mapa.read_bytes().startswith(others)
    # What went in is what goes into a map that had none of it, and says what it replaced.
    fresh = tmp_path / "nuevo.jsonl"
    add_to_map(fresh, log, right)
    source, *rows = lines(fresh)
    now = [json.loads(line) for line in mapa.read_bytes()[len(others) :].splitlines()]
    replaced = {"times": 1, "sources": [old_source], "dropped": []}
    assert now == [{**source, "replaced": replaced}, *rows]
    # The same way once more is the same map, and nothing to be put in it.
    before = mapa.read_bytes()
    assert add_to_map(mapa, log, right, instead=True) == (0, name)
    assert mapa.read_bytes() == before
    # To go back to the notebook from before is to put the walk in once more, and says so.
    assert add_to_map(mapa, log, note, instead=True)[0] == 33
    (back,) = (one for one in read_sources(mapa).values() if one.outing == NAME)
    assert (back.name, back.replaced) == (old_source, Replaced(2, (source["source"],)))


def test_one_that_is_not_in_the_map_goes_in_as_any_other(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa, other = tmp_path / "mapa.jsonl", tmp_path / "otro.jsonl"
    assert add_to_map(mapa, log, note, instead=True)[0] == add_to_map(other, log, note)[0] == 33
    assert mapa.read_bytes() == other.read_bytes()


def test_the_other_half_of_a_walk_stays_when_one_is_put_right(tmp_path):
    log, *_ = files(tmp_path)
    first, second, right = (tmp_path / f"{name}.txt" for name in ("ida", "vuelta", "bien"))
    corners = NOTEBOOK.splitlines(keepends=True)
    first.write_text("".join(corners[:2]), encoding="utf-8")
    second.write_text("17:01:51 A y C @ -34.9, -56.199\n" + corners[2], encoding="utf-8")
    mapa = tmp_path / "mapa.jsonl"
    for note in (first, second):
        add_to_map(mapa, log, note)
    # Neither has anything to put right as it is, though the map has the other as well.
    assert [add_to_map(mapa, log, note, instead=True)[0] for note in (first, second)] == [0, 0]
    known = read_map(mapa)
    halves = {one.as_written.outing: one.source for one in known}
    mine, other = halves.values()
    assert len({one.outing for one in known}) == 1  # it is one walk, by either of its names
    # Ten seconds more of the walk are now of the first half, and the map has them of the
    # other: two scans, that go where the notebook that was put right has them, since each of
    # them was heard once.
    right.write_text(corners[0] + corners[1].replace("17:01:50", "17:02:00"), encoding="utf-8")
    many, name = add_to_map(mapa, log, right, instead=True)
    assert many == 23
    now = read_map(mapa)
    assert len({one.time for one in now}) == len(now) == 33
    assert {one.as_written.outing for one in now} == halves.keys() and name in halves
    said = read_sources(mapa)
    assert other in said and mine not in said
    # It went over a part of the other as well, and that has no scan without a place for it.
    (corrected,) = said.keys() - {other}
    assert said[corrected].replaced == Replaced(1, tuple(sorted((mine, other))))
    # And one that has more of the other half than of its own takes the place of that.
    second.write_text("17:01:40 A y C @ -34.9, -56.199\n" + corners[2], encoding="utf-8")
    assert add_to_map(mapa, log, second, instead=True)[0] == 15
    assert len({one.time for one in read_map(mapa)}) == len(read_map(mapa)) == 33
    said = read_sources(mapa)
    (last,) = said.keys() - {corrected}
    assert said[last].replaced == Replaced(2, tuple(sorted((mine, other, corrected))))


def test_a_scan_that_a_notebook_put_right_has_no_place_for_is_said_to_have_none(tmp_path):
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    # The last corner was never got to, and what was heard on the way there is nowhere now.
    note.write_text("".join(NOTEBOOK.splitlines(keepends=True)[:2]), encoding="utf-8")
    assert add_to_map(mapa, log, note, instead=True)[0] == 21
    (source,) = read_sources(mapa).values()
    assert source.replaced.dropped == ((at(115), at(170)),)
    assert has_no_place(source, at(140)) and not has_no_place(source, at(110))
    # With the rest of the walk in a notebook of its own it has one again, and that says so.
    second = tmp_path / "vuelta.txt"
    second.write_text(
        "17:01:51 A y C @ -34.9, -56.199\n" + NOTEBOOK.splitlines()[2], encoding="utf-8"
    )
    assert add_to_map(mapa, log, second)[0] == 12
    first, rest = read_sources(mapa).values()
    assert first == source and rest.replaced == Replaced(2, tuple(sorted(source_names(source))))
    assert len({one.time for one in read_map(mapa)}) == len(read_map(mapa)) == 33


def test_a_notebook_put_right_that_is_of_little_of_a_walk_takes_the_place_of_all_of_it(tmp_path):
    # It is the same notebook, with the first and the last of its corners gone. What the map had
    # of the rest stayed as it was where the new one had no more than half of it.
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    note.write_text(
        "17:00:40 A y B @ -34.900000, -56.200000\n17:01:10 A y C @ -34.900000, -56.199000\n",
        encoding="utf-8",
    )
    assert add_to_map(mapa, log, note, instead=True)[0] == len(read_map(mapa)) == 7
    (source,) = read_sources(mapa).values()
    # Each side of it by itself, and none of what is between.
    assert source.replaced.dropped == ((at(10), at(35)), (at(75), at(170)))
    assert [has_no_place(source, at(second)) for second in (35, 40, 70, 75)] == [
        True,
        False,
        False,
        True,
    ]


def source_names(source):
    return {source.name, *source.replaced.sources}


def test_what_a_placing_leaves_without_a_place_is_told_around_what_has_one():
    def taken(*seconds):
        return {(at(second), 0) for second in seconds}

    was, new, other = (Source(name, NAME, FileRead()) for name in ("antes", "nueva", "otra"))
    # The map has a scan at 5, 15 and 30, and this one has the last of them and another at 10.
    source, out = in_place_of(new, taken(10, 30), [(was, taken(5, 15, 30))])
    assert (out, source.replaced) == (
        [0],
        Replaced(1, ("antes",), ((at(5), at(5)), (at(15), at(15)))),
    )
    # One that comes from the same map as this has a place for that of 15, or for one at 10.
    for theirs, dropped in ((15, [5]), (10, [5, 15])):
        source, _ = in_place_of(
            new, taken(30), [(was, taken(5, 15, 30))], beside=[(other, taken(theirs))]
        )
        spans = tuple((at(second), at(second)) for second in dropped)
        assert source.replaced == Replaced(1, ("antes",), spans)
    # And where it says itself that a scan of the map is nowhere, it is in the place of that one,
    # unless the other of the two has it.
    said = replace(new, replaced=Replaced(1, (), ((at(5), at(5)),)))
    assert in_place_of(said, taken(10), [(was, taken(15))]) == (said, [])
    source, out = in_place_of(said, taken(10), [(was, taken(5, 15))])
    assert (out, source.replaced) == ([], Replaced(2, ("antes",), said.replaced.dropped))
    assert in_place_of(said, taken(10), [(was, taken(5))], [(other, taken(5))]) == (said, [])


def test_a_placing_says_nothing_of_a_second_in_which_another_that_stays_has_a_scan():
    # There were two in it, and it is said by when they were. The other one would go with it.
    was, new, other = (Source(name, NAME, FileRead()) for name in ("antes", "nueva", "otra"))
    first, second, later = (at(5), 0), (at(5), 1), (at(10), 0)
    whole = (was, {first, second, later})
    source, out = in_place_of(new, {later}, [whole], beside=[(other, {first})])
    assert (out, source.replaced.dropped) == ([0], ())
    # It is for the one that has the other of the two to say.
    source, _ = in_place_of(other, {first}, [whole], beside=[(new, {later})])
    assert source.replaced.dropped == ((at(5), at(5)),)
    # And so where it is the map that has it, by a notebook that is not put right.
    source, out = in_place_of(
        new, {later}, [(was, {first, later}), (other, {second, (at(15), 0), (at(20), 0)})]
    )
    assert (out, source.replaced.dropped) == ([0], ())
    # One that the new one has too is by that from here on, and the second is for it to tell of.
    source, out = in_place_of(
        new,
        {second, later},
        [(was, {first, later}), (other, {second, (at(15), 0), (at(20), 0)})],
    )
    assert (out, source.replaced.dropped) == ([0], ((at(5), at(5)),))


@pytest.mark.parametrize(
    "before, after, stay",
    [(True, True, 0), (True, False, 0), (False, False, 0), (False, True, 3)],
    ids=["", "no time in these", "no time in any", "no time in what there was"],
)
def test_what_does_not_say_where_it_is_from_is_put_in_the_place_of_all_there_was(
    before, after, stay, tmp_path
):
    # Somebody's own fingerprints, with no log and no token, and maybe not even when each was.
    # No source of theirs can say that one has no place, so the ones there were go out as they are:
    # all but the ones that nothing tells to be any of these.
    mapa = tmp_path / "mapa.jsonl"
    for fraction, seconds, timed in ((0.2, (5, 10, 15), before), (0.7, (5, 10), after)):
        prints = [
            Fingerprint(
                Place("A y B", "A y C", fraction),
                (),
                "un paseo",
                "un paseo#0",
                at(second) if timed else None,
            )
            for second in seconds
        ]
        assert write_map(mapa, prints, "un paseo", instead=True) == len(seconds)
    assert [one.place.fraction for one in read_map(mapa)] == [*stay * [0.2], 0.7, 0.7]
    assert len(lines(mapa)) == stay + 2  # with no source, since there is nothing for one to say


@pytest.mark.parametrize("instead", [False, True], ids=["", "replace"])
@pytest.mark.parametrize("first", [9, 23], ids=["heard the same", "heard others"])
def test_a_log_cut_between_two_scans_of_one_second_goes_in_as_two(first, instead, tmp_path):
    # The second of the two was the first of them, for being of the same second, and the rest of
    # the walk was refused as one that the map had. With --replace it was put in the place of
    # the half that was there.
    _, note, *_ = files(tmp_path)
    records, mapa = two_a_second(), tmp_path / "mapa.jsonl"
    halves = [
        jsonl(tmp_path / f"{name}.jsonl", some)
        for name, some in (("ida", records[:first]), ("vuelta", records[first:]))
    ]
    assert add_to_map(mapa, halves[0], note)[0] == first - 2
    assert add_to_map(mapa, halves[1], note, instead=instead)[0] == 36 - first
    assert [one.cycle for one in read_map(mapa)] == list(range(3, 37))
    assert doubled_walks(read_map(mapa)) == []
    assert not any(one.replaced for one in read_sources(mapa).values())
    # And each of them is in it now.
    for half in halves:
        assert add_to_map(mapa, half, note)[0] == 0


def test_a_scan_that_a_log_lost_has_no_place_though_another_of_its_second_has(tmp_path):
    _, note, *_ = files(tmp_path)
    records, mapa = two_a_second(), tmp_path / "mapa.jsonl"
    add_to_map(mapa, jsonl(tmp_path / "paseo.jsonl", records), note)
    was = tmp_path / "antes.jsonl"
    was.write_bytes(mapa.read_bytes())
    less = jsonl(tmp_path / "otro.jsonl", [one for one in records if one["cycle"] != 24])
    assert add_to_map(mapa, less, note, instead=True)[0] == 33
    (source,) = read_sources(mapa).values()
    assert source.replaced.dropped == ((at(110), at(110)),)
    # The same once more has nothing to change, though it says that one of a second that it has
    # a scan of is nowhere.
    now = mapa.read_bytes()
    assert add_to_map(mapa, less, note, instead=True)[0] == 0
    # A copy from before does not bring it back, nor put the other one out.
    merge_maps(mapa, [was])
    assert mapa.read_bytes() == now
    assert {one.cycle for one in read_map(mapa)} == {*range(3, 37)} - {24}


def test_a_walk_that_was_in_a_map_twice_is_in_it_once_when_it_is_put_right(tmp_path):
    # The same walk twice, in a map that somebody made out of two: by one notebook, and by
    # another that begins ten seconds later and has it under another name for that. Nothing
    # could be put in its place, since each scan of it was there already in the other copy.
    log, note, *_ = files(tmp_path)
    mapa, beside, later = (tmp_path / name for name in ("mapa.jsonl", "otro.jsonl", "tarde.txt"))
    later.write_text(NOTEBOOK.replace("17:00:10", "17:00:20"), encoding="utf-8")
    add_to_map(mapa, log, later)
    add_to_map(beside, log, note)
    twice = beside.read_bytes() + mapa.read_bytes()
    mapa.write_bytes(twice)
    later.write_text(NOTEBOOK.replace("17:00:10", "17:00:30"), encoding="utf-8")
    assert add_to_map(mapa, log, later, instead=True)[0] == 29
    now = read_map(mapa)
    assert len({one.time for one in now}) == len(now) == 29
    assert len({one.source for one in now}) == len(read_sources(mapa)) == 1


@pytest.mark.parametrize("which", [0, 1])
def test_a_walk_that_a_map_has_by_two_notebooks_is_by_the_one_put_in_again(which, tmp_path):
    # Two maps made into one with `cat`, and the notebook that is right is one of the two. The
    # map had each scan where that one has it, so there was nothing to do, and it went on having
    # them where the other has them as well.
    log, note, *_ = files(tmp_path)
    late = tmp_path / "tarde.txt"
    late.write_text(NOTEBOOK.replace("17:01:50", "17:01:30"), encoding="utf-8")
    alone = []
    for name, by in (("una", note), ("otra", late)):
        alone.append(tmp_path / f"{name}.jsonl")
        assert add_to_map(alone[-1], log, by)[0] == 33
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_bytes(b"".join(one.read_bytes() for one in alone))
    assert len(doubled_walks(read_map(mapa))) == 1
    assert add_to_map(mapa, log, (note, late)[which], instead=True)[0] == 33
    (source,), (mine,), (other,) = (
        read_sources(one).values() for one in (mapa, alone[which], alone[1 - which])
    )
    assert source == replace(mine, replaced=Replaced(1, (other.name,)))
    assert read_map(mapa) == read_map(alone[which])
    # And there is nothing left to put right.
    assert add_to_map(mapa, log, (note, late)[which], instead=True)[0] == 0


def test_what_another_notebook_left_nowhere_is_where_the_one_put_in_again_has_it(tmp_path):
    # Two maps made into one with `cat`. In one of them the walk was put right, and part of it was
    # left with no place that the other has, by a notebook of its own. To put that one in again
    # moves none of its scans, and is not for nothing: with the first still saying that some of
    # them are nowhere, 6 of the 33 go as soon as the map is put together with another.
    log, *_ = files(tmp_path)
    corners = NOTEBOOK.splitlines(keepends=True)
    first, second = tmp_path / "ida.txt", tmp_path / "vuelta.txt"
    mapa, beside = tmp_path / "mapa.jsonl", tmp_path / "otro.jsonl"
    for text in ("".join(corners).replace("17:02:50", "17:02:20"), "".join(corners[:2])):
        first.write_text(text, encoding="utf-8")
        add_to_map(mapa, log, first, instead=True)
    second.write_text("17:01:51 A y C @ -34.9, -56.199\n" + corners[2], encoding="utf-8")
    assert add_to_map(beside, log, second)[0] == 12
    # The ones up to 140 it says are nowhere, and of the rest it never had any.
    (says,), (other,) = (read_sources(one).values() for one in (mapa, beside))
    assert says.replaced.dropped == ((at(115), at(140)),)
    mapa.write_bytes(mapa.read_bytes() + beside.read_bytes())
    assert add_to_map(mapa, log, second, instead=True)[0] == 12
    now = {one.name: one for one in read_sources(mapa).values()}
    assert now[says.name] == says and now[other.name].replaced.times == 2
    merge_maps(mapa, [beside])
    assert len({one.time for one in read_map(mapa)}) == len(read_map(mapa)) == 33


def test_a_map_that_lost_the_line_of_a_source_has_it_again_when_its_walk_is_put_in(tmp_path):
    # Each scan is where it is to go already, and nothing says what they were placed by.
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    add_to_map(mapa, log, note)
    source, *prints = mapa.read_bytes().splitlines(keepends=True)
    mapa.write_bytes(b"".join(prints))
    assert add_to_map(mapa, log, note)[0] == 0 and mapa.read_bytes() == b"".join(prints)
    assert add_to_map(mapa, log, note, instead=True)[0] == 33
    (now, *rest) = mapa.read_bytes().splitlines(keepends=True)
    assert rest == prints
    assert {**json.loads(now), "replaced": None} == {**json.loads(source), "replaced": None}


@pytest.mark.parametrize("right_first", [True, False])
def test_a_map_that_has_a_source_in_two_ways_is_gone_by_all_that_it_says(right_first, tmp_path):
    # Two maps put together with cat, where one had the walk put right and back again and the
    # other as it was at first, by the same notebook. The last of the two lines was what
    # counted, and with that one what was put in its place next said that it was the first
    # time, and lost to the map it was made from.
    log, note, *_ = files(tmp_path)
    mapa, was, right = (tmp_path / name for name in ("mapa.jsonl", "otro.jsonl", "bien.txt"))
    right.write_text(NOTEBOOK.replace("17:01:50", "17:01:20"), encoding="utf-8")
    add_to_map(was, log, note)
    for one in (note, right, note):
        add_to_map(mapa, log, one, instead=True)
    both = [mapa.read_bytes(), was.read_bytes()]
    mapa.write_bytes(b"".join(both if right_first else both[::-1]))
    right.write_text(NOTEBOOK.replace("17:01:50", "17:01:30"), encoding="utf-8")
    assert add_to_map(mapa, log, right, instead=True)[0] == 33
    (source,) = read_sources(mapa).values()
    assert source.replaced.times == 3 and len(source.replaced.sources) == 2
    # Nor is it lost where all there is to say, by the notebook that it has, is who it is from.
    one, other = (each.splitlines(keepends=True) for each in both)
    mapa.write_bytes(b"".join([one[0], *other] if right_first else [other[0], *one]))
    assert add_to_map(mapa, log, note, instead=True, given_by="Ana")[0] == 33
    (source,) = read_sources(mapa).values()
    assert source.replaced.times == 2 and source.given_by == ("Ana",)


@pytest.mark.parametrize("change", [("17:01:50", "17:01:20"), ("17:00:10", "17:00:30")])
def test_a_walk_that_gave_itself_no_name_is_known_by_its_log(change, tmp_path):
    # What the map calls it is when its first scan with a place was. With the time of the
    # first corner put right it was another walk, and went in a second time.
    log = jsonl(tmp_path / "viejo.jsonl", scans(""))
    note, mapa = tmp_path / "libreta.txt", tmp_path / "mapa.jsonl"
    note.write_text(NOTEBOOK, encoding="utf-8")
    add_to_map(mapa, log, note)
    before = mapa.read_bytes()
    note.write_text(NOTEBOOK.replace(*change), encoding="utf-8")
    assert add_to_map(mapa, log, note) == (0, at(10).isoformat())
    assert mapa.read_bytes() == before
    many = 33 if change[0] == "17:01:50" else 29
    assert add_to_map(mapa, log, note, instead=True)[0] == many
    assert len(read_map(mapa)) == many and len(read_sources(mapa)) == 1


# --- what a source is called ---------------------------------------------------


LOG, NOTE = FileRead("paseo.jsonl", "a" * 64), FileRead("libreta.txt", "b" * 64)
STREETS, TRACK = FileRead("calles.jsonl", "c" * 64), FileRead("gps.jsonl", "d" * 64)
PLACED = Placing("clock", NOTE, STREETS, TRACK, False, {"enodia_version": "1.0.0"})


def test_the_same_walk_placed_the_same_way_has_the_same_name_wherever_it_was_done():
    name = source_name(NAME, LOG, PLACED)
    renamed = replace(PLACED, notebook=replace(NOTE, file="otra.txt"), software={})
    assert source_name(NAME, replace(LOG, file="walk.jsonl"), renamed) == name
    assert name == "".join(one for one in name if one in "0123456789abcdef") and len(name) == 16


@pytest.mark.parametrize(
    "other",
    [
        ("otro", LOG, PLACED),
        (NAME, replace(LOG, sha256="e" * 64), PLACED),
        (NAME, LOG, None),
        *(
            (NAME, LOG, replace(PLACED, **change))
            for change in (
                {"pace": "movement"},
                {"notebook": replace(NOTE, sha256="e" * 64)},
                {"streets": None},
                {"streets": replace(STREETS, sha256="e" * 64)},
                {"gps": None},
                {"gps": replace(TRACK, sha256="e" * 64)},
                {"trust_clock": True},
            )
        ),
    ],
)
def test_whatever_moves_a_scan_is_another_source(other):
    assert source_name(*other) != source_name(NAME, LOG, PLACED)


def test_the_name_of_a_source_is_not_another_one_with_the_next_enodia():
    # It is written on each line of a map. Were it worked out another way, a map made again
    # from the same files would share no line with the one before.
    assert source_name(NAME, LOG, PLACED) == "c3081add9a19affc"
    assert source_name("", LOG, replace(PLACED, gps=None)) == "f0f88da12e0d52e3"
    assert (
        source_name(NAME, LOG, None, [["2026-09-05T17:00:10-03:00", "A", "B", 0.5]])
        == "a29b0abcafa654f6"
    )
    # Nor that of one which nothing says how it was placed by. Whoever has a walk from before maps
    # said so gives it that name, each by themselves, and has to give it the same.
    when, there = datetime(2026, 9, 5, 17, 0, 10, tzinfo=UTC), Place("A", "B", 0.5, None, None)
    for time, name in ((when, "9400ac2ae2b95bba"), (None, "0995207a9b0f74d1")):
        assert untold("3f9a2c1d", [Fingerprint(there, (), NAME, NAME, time)]).name == name


# --- a source as it is read ------------------------------------------------------


def test_a_source_is_the_same_once_written_and_read():
    placed = replace(
        PLACED, software=dict(zip(PLACED_BY, ("0.17.0", "e" * 40, False), strict=True))
    )
    for one in (
        Source("f" * 16, NAME, LOG, placed, frozenset({2412, 5180}), ({"first_cycle": 1},)),
        Source("f" * 16, "", LOG),
        Source("f" * 16, NAME, LOG, schema=3),  # of a later Enodia, and copied to another map
        Source("f" * 16, NAME, LOG, placed, coordinates=0.6061),
    ):
        assert source_from_json(json.loads(json.dumps(source_to_json(one)))) == one


def test_what_is_not_what_it_should_be_in_a_source_is_not_known():
    whole = source_to_json(Source("f" * 16, NAME, LOG, PLACED, frozenset({2412}), ({"a": 1},)))
    for junk in ({"source": 7}, {"source": ""}, {"schema": 1}, {"schema": "2"}, {"schema": None}):
        assert source_from_json({**whole, **junk}) is None
    broken = source_from_json(
        {
            "source": "f" * 16,
            "schema": 3,
            "outing": 7,
            "log": "paseo.jsonl",
            "placed": {"pace": 3},
            "swept": "2412",
            "captures": {"first_cycle": 1},
        }
    )
    assert broken == Source("f" * 16, "", FileRead(), schema=3)
    odd = source_from_json(
        {
            **whole,
            "log": {"file": 3, "sha256": "a" * 64 + "\n"},
            "placed": {"pace": "clock", "gps": {"trust_clock": 1}, "git_dirty": "no"},
            "captures": [1, {"a": 1}],
            "pseudonyms": "",
        }
    )
    assert odd.log == FileRead() and odd.captures == ({"a": 1},) and odd.pseudonyms is None
    assert source_from_json({**whole, "captures": 5}).captures == ()
    assert odd.placed.notebook == odd.placed.gps == FileRead() and odd.placed.streets is None
    assert odd.placed.trust_clock is False and set(odd.placed.software.values()) == {None}
    # From when to when is two moments, and neither has to come first.
    first, last = at(10).isoformat(), at(60).isoformat()
    spans = [[last, first], [first, last, last], [first, "ayer", last], [first], [3, last], "ayer"]
    said = source_from_json({**whole, "replaced": {"times": 2, "sources": [3], "dropped": spans}})
    assert said.replaced == Replaced(2, (), ((at(10), at(60)),))
    for junk in (7, "dos", {}, {"times": 0}, {"times": "2"}, {"times": True}):
        assert source_from_json({**whole, "replaced": junk}).replaced is None
    for junk in (7, 1.5, -0.1, "0.5", None, True, [0.5]):
        assert source_from_json({**whole, "coordinates": junk}).coordinates == 1.0


def test_a_source_says_how_much_of_its_walk_has_coordinates_where_that_is_not_all(tmp_path):
    log, note, *_ = files(tmp_path)
    corners = NOTEBOOK.splitlines(keepends=True)
    said = {}
    for name, bare in (("todas", ()), ("dos", (2,)), ("ninguna", (0, 1, 2))):
        rows = [f"{row.split(' @ ')[0]}\n" if n in bare else row for n, row in enumerate(corners)]
        note.write_text("".join(rows), encoding="utf-8")
        mapa = tmp_path / f"{name}.jsonl"
        add_to_map(mapa, log, note)
        (source,) = read_sources(mapa).values()
        prints = read_map(mapa)
        has = sum(one.place.coordinates is not None for one in prints)
        assert source.coordinates == round(has / len(prints), 4)
        said[name] = has, lines(mapa)[0].get("coordinates", "not said")
    # And no map that was made with all of them has another line for it.
    assert said == {"todas": (33, "not said"), "dos": (20, 0.6061), "ninguna": (0, 0.0)}


def test_what_is_not_the_number_of_a_scan_in_a_fingerprint_is_none(tmp_path):
    row = {"from": "A y B", "to": "A y C", "fraction": 0.5}
    for junk in ("3", 0, -1, 2.5, True, None, [3]):
        network = {"ssid": "Red", "bssid": "02:00:00:00:00:01", "cycle": junk}
        jsonl(tmp_path / "mapa.jsonl", [{**row, "cycle": junk, "networks": [network]}])
        (one,) = read_map(tmp_path / "mapa.jsonl")
        assert one.cycle is None and one.networks[0].cycle is None


def test_how_a_walk_was_placed_is_told_with_nothing_the_terminal_would_obey():
    # The words are out of a file, and a map changes hands.
    said = how_placed(Source("f" * 16, NAME, LOG, replace(PLACED, pace="\x1b[2J")))
    assert "\x1b" not in said and "by " in said


def test_a_map_that_is_not_there_has_no_sources(tmp_path):
    assert read_sources(tmp_path / "nada.jsonl") == {}


def test_a_map_kept_beside_the_logs_is_not_taken_for_one_of_them(tmp_path):
    # `--resume` goes on with the newest log there is, inside the file it is in, and the first
    # line of a map is a source now.
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "2026-12-27.jsonl"
    add_to_map(mapa, log, note)
    assert kind_of(mapa) == "map" and mapa not in session_logs(tmp_path)
    assert log in session_logs(tmp_path)
    # `sort` puts them all at the top, and of many walks they are more than it looks at.
    source, *_ = lines(mapa)
    assert kind_of(jsonl(mapa, [source] * 30)) == "map"


# --- the walk of a log that a source is of -----------------------------------------


def test_the_digest_of_a_walk_is_that_of_its_file_and_of_its_lines_in_a_longer_one(tmp_path):
    alone = jsonl(tmp_path / "uno.jsonl", scans())
    records, said = read_walk(alone)
    assert said == digest(alone) and len(records) == 60
    # The same walk with others around it, as `--log walk.jsonl` leaves it week after week.
    whole = tmp_path / "varios.jsonl"
    before, after = scans("aaaa1111", -4000), scans("bbbb2222", 4000)
    jsonl(whole, [*before, *scans(), *after])
    assert read_walk(whole, NAME) == (records, said)
    assert read_walk(whole, "bbbb2222")[1] == read_walk(whole)[1] != said
    assert read_walk(whole, "3f9a") == (records, said)
    assert read_walk(whole, "cccc")[0] == []


def test_a_line_that_cannot_be_read_is_of_the_walk_it_is_in_the_middle_of(tmp_path):
    ours = [json.dumps(one) for one in scans()]
    other = [json.dumps(one) for one in scans("aaaa1111", 4000)]
    log = tmp_path / "varios.jsonl"
    log.write_text("\n".join(["{half", *ours[:30], "{half", "", *ours[30:], *other]) + "\n")
    alone = tmp_path / "uno.jsonl"
    alone.write_text("\n".join(["{half", *ours[:30], "{half", *ours[30:]]) + "\n")
    records, said = read_walk(log, NAME)
    assert said == digest(alone) and len(records) == 60
    assert (
        read_walk(log, "aaaa1111")[1]
        == read_walk(jsonl(tmp_path / "otro.jsonl", scans("aaaa1111", 4000)))[1]
    )
    empty = tmp_path / "vacio.jsonl"
    empty.write_text("{half\n")
    assert read_walk(empty) == ([], digest(empty))


def test_each_run_of_a_walk_is_said_with_the_cycle_it_began_at(tmp_path):
    # `--resume` goes on with the walk, with another card perhaps, and says so on its first scan.
    said = scans(**MADE_WITH)
    said[25]["capture"] = {"sweep": "all"}
    log, note, *_ = files(tmp_path)
    source = reconcile(jsonl(log, said), note).source
    assert source.captures == ({"first_cycle": 1, **MADE_WITH}, {"first_cycle": 26, "sweep": "all"})


# --- adding to a map --------------------------------------------------------------


def test_a_byte_that_is_no_text_in_a_map_is_no_obstacle_to_adding_to_it(tmp_path):
    # Every other command read such a map, and this one ended in a traceback.
    log, note, *_ = files(tmp_path)
    mapa = tmp_path / "mapa.jsonl"
    broken = b'{"from": "A y B", "to": "A y C", "fraction": 0.5, "networks": [{"ssid": "Caf\xe9"}]}'
    mapa.write_bytes(broken)
    assert add_to_map(mapa, log, note)[0] == 33
    assert mapa.read_bytes().startswith(broken + b'\n{"source": ')
    assert len(read_map(mapa)) == 34


def test_a_place_keeps_the_digits_that_a_map_has_of_it():
    place = fingerprint.Place("A", "B", 1 / 3, -34.90000049, -56.19999951, 91.449)
    assert place.kept == fingerprint.Place("A", "B", 0.3333, -34.9, -56.2, 91.4)
    assert place.kept.kept == place.kept
    bare = fingerprint.Place("A", "B", 0.25, -34.9, None)
    assert bare.kept == fingerprint.Place("A", "B", 0.25)


def test_a_walk_is_found_by_the_beginning_of_its_name(tmp_path):
    log = jsonl(tmp_path / "varios.jsonl", [*scans("3f9b0000", 4000), *scans()])
    records = read_log(log)
    assert len(records_for_outing(records, "3f9a2c1d")) == 60
    assert records_for_outing(records, "3f9a")[0].time == at(0)
    assert records_for_outing(records, "3f9b")[0].time == at(0) + timedelta(seconds=4000)
    # The beginning of both is the name of neither.
    assert records_for_outing(records, "3f9") == []
