"""Taking a map from before its walks had sources to where each says what it came from."""

import json
import os
import re
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path

import pytest
from conftest import as_root
from test_compare import CARD, DONGLE
from test_geotag import at, gps, jsonl, route
from test_sources import MADE_WITH, NAME, NOTEBOOK, STOPPED, digest, files, lines, scans

from enodia import cli, dataset, upgrade
from enodia.fingerprint import add_to_map, read_map, read_sources, untold, write_map
from enodia.netlog import one_line
from enodia.sources import FileRead, Replaced
from enodia.streets import read_streets
from enodia.track import GpsTrack
from enodia.upgrade import Files, UpgradeError, format_upgrade, upgrade_map


def older(path, *without):
    """A map as an Enodia up to 0.16.0 wrote it, or before 0.9.0 `without` "frequency"."""
    kept = []
    for row in lines(path):
        if "fraction" in row:
            networks = [
                {key: value for key, value in one.items() if key not in ("cycle", *without)}
                for one in row.pop("networks")
            ]
            row = {key: value for key, value in row.items() if key not in upgrade.FOUND_OUT}
            kept.append({**row, "networks": networks})
    path.write_text("".join(f"{one_line(row)}\n" for row in kept), encoding="utf-8")
    return path


def as_it_was(path):
    """What the fingerprints of a map say of where they are and of what was in view there."""
    return [
        (one.time, one.outing, one.walk, one.place, [(n.key, n.strength) for n in one.networks])
        for one in read_map(path)
    ]


@pytest.fixture
def walk(tmp_path):
    """The files of a walk in a folder of their own, and a map beside it with none."""
    return (*files(tmp_path / "paseo"), tmp_path / "mapa.jsonl")


def a_gps(folder, late=False):
    """The GPS of that walk, with nothing to say for a minute of it. With its clock `late` its
    positions arrive nine seconds after they were, which leaves the clocks in doubt, and none is
    gone by but with `--trust-clock`."""
    reports = route(STOPPED, skip=range(45, 104))
    if late:
        for one in reports:
            one["received"] = (
                datetime.fromisoformat(one["time"]) + timedelta(seconds=9)
            ).isoformat()
    return gps(folder, reports)


@pytest.mark.parametrize("placed_by", ["nothing", "gps", "a gps in doubt"])
@pytest.mark.parametrize("along", ["straight", "streets"])
@pytest.mark.parametrize("by_movement", [False, True], ids=["clock", "movement"])
def test_a_map_comes_out_as_the_one_built_today_whichever_way_it_was_built(
    walk, tmp_path, by_movement, along, placed_by
):
    # Nothing in the old one says which way that was. The one that gives these places is how
    # they were come by.
    log, note, streets, _, mapa = walk
    doubted = placed_by == "a gps in doubt"
    track = a_gps(tmp_path / "paseo", late=doubted)
    beside = None if placed_by == "nothing" else GpsTrack(track, doubted)
    drawn = read_streets(streets) if along == "streets" else None
    add_to_map(mapa, log, note, by_movement, drawn, gps=beside)
    built = mapa.read_bytes()
    before = as_it_was(older(mapa))
    assert mapa.read_bytes() != built
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert mapa.read_bytes() == built and as_it_was(mapa) == before
    assert (found.fingerprints, found.log) == (33, "paseo.jsonl")
    assert found.outing == f"{at(10).isoformat()}/{NAME}"
    assert {found.source.name: found.source} == read_sources(mapa)


def test_each_way_of_placing_that_walk_gives_other_places(walk, tmp_path):
    # Or the test above would pass with half of them taken for the other half.
    log, note, streets, _, _ = walk
    ways = product((False, True), (None, read_streets(streets)), (None, GpsTrack(a_gps(tmp_path))))
    made = set()
    for number, (by_movement, drawn, beside) in enumerate(ways):
        mapa = tmp_path / f"{number}.jsonl"
        add_to_map(mapa, log, note, by_movement, drawn, gps=beside)
        made.add(older(mapa).read_bytes())
    assert len(made) == 8


def test_a_walk_whose_log_is_gone_stays_to_the_last_byte(walk, tmp_path):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    before = older(mapa).read_bytes()
    log.unlink()
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.log is found.source is None and mapa.read_bytes() == before
    assert "no log here has it, so it stays as it was" in format_upgrade("mapa.jsonl", [found])


def test_a_walk_whose_notebook_was_put_right_says_what_its_log_does(walk, tmp_path):
    # The notebook gave the time of a corner wrong and was corrected after the walk had gone in,
    # and the map refuses the walk a second time. The places it has are of a notebook that is gone.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    built = mapa.read_bytes()
    before = as_it_was(older(mapa))
    note.write_text(NOTEBOOK.replace("17:01:50", "17:01:40"), encoding="utf-8")
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert as_it_was(mapa) == before
    assert found.source.placed is None and found.source.log.sha256 == digest(log)
    assert found.source.captures == ({"first_cycle": 1, **MADE_WITH},)
    said = format_upgrade("mapa.jsonl", [found])
    assert "from paseo.jsonl, and how it was placed is not known: no notebook here gives" in said
    # All that the log says of each scan is there: the lines are those of the map built, but
    # for the source they name.
    source, *rows = lines(mapa)
    assert source["placed"] is None and source["swept"] == [2412, 5180]
    for row, whole in zip(rows, map(json.loads, built.splitlines()[1:]), strict=True):
        assert row == {**whole, "source": source["source"]}
    # Asked again with nothing new it is the same, and nothing is written.
    at_first = mapa.stat()
    assert upgrade_map(mapa, [tmp_path / "paseo"]) == [found]
    assert mapa.stat().st_ino == at_first.st_ino
    # And when the notebook as it was turns up, the source that did not know is gone.
    (tmp_path / "vieja.txt").write_text(NOTEBOOK, encoding="utf-8")
    (found,) = upgrade_map(mapa, [tmp_path / "paseo", tmp_path / "vieja.txt"])
    assert found.source.placed.notebook.file == "vieja.txt"
    assert mapa.read_bytes() == built.replace(b'"libreta.txt"', b'"vieja.txt"')


def test_a_log_that_is_missing_some_of_the_scans_is_not_said_to_be_missing(walk, tmp_path):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    before = older(mapa).read_bytes()
    jsonl(log, scans()[:20])
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert (found.log, found.source) == ("paseo.jsonl", None) and mapa.read_bytes() == before
    said = format_upgrade("mapa.jsonl", [found])
    assert "paseo.jsonl has it, but not each scan as it is in the map" in said
    # Nor one that has none of them: it is of that walk, by its name. Of two it is the first.
    jsonl(log, scans(start=1))
    assert upgrade_map(mapa, [tmp_path / "paseo"]) == [found]
    jsonl(tmp_path / "paseo" / "zeta.jsonl", scans()[:10])
    assert upgrade_map(mapa, [tmp_path / "paseo"]) == [found]


def test_two_placings_that_nobody_knows_of_one_walk_are_two(walk, tmp_path):
    # Where its scans are is then all there is to tell one from the other by. In two of these
    # each scan is on the same block, and not as far along it.
    log, note, *_, mapa = walk
    names = set()
    for corner in ("17:01:50", "17:01:48", "17:01:30"):
        note.write_text(NOTEBOOK.replace("17:01:50", corner), encoding="utf-8")
        add_to_map(mapa, log, note)
        older(mapa)
        note.unlink()
        (found,) = upgrade_map(mapa, [log])
        assert found.source.placed is None
        names.add(found.source.name)
        mapa.unlink()
    assert len(names) == 3


def test_what_nothing_tells_from_another_network_is_left_as_somebody_put_it(walk, tmp_path):
    # Enodia writes none in a map, and another program may.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    rows = lines(older(mapa))
    nobodys = {"ssid": "", "bssid": None, "signal_dbm": -80}
    rows[0]["networks"].append(nobodys)
    jsonl(mapa, rows)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.source is not None and found.source.placed is None
    _, first, *_ = lines(mapa)
    assert first["cycle"] == 3 and first["networks"][-1] == nobodys


def test_the_source_of_a_walk_with_some_taken_out_is_the_one_of_all_of_it(walk, tmp_path):
    # Most of its scans listened on both bands, and most of the ones left on one.
    log, note, *_, mapa = walk
    said = scans(**MADE_WITH)
    for record in said[2:12]:
        record["swept"] = [2412]
    for record in said[:12]:
        record["networks"] = [one for one in record["networks"] if one["frequency"] == 2412]
        record["swept"] = [2412]
    jsonl(log, said)
    add_to_map(mapa, log, note)
    source, *rows = lines(mapa)
    assert source["swept"] == [2412, 5180] and rows[0]["swept"] == [2412]
    jsonl(mapa, [source, *rows[:9]])
    built = mapa.read_bytes()
    older(mapa)
    upgrade_map(mapa, [tmp_path / "paseo"])
    assert mapa.read_bytes() == built


def test_a_map_from_before_its_networks_had_a_frequency_gets_each_of_them(walk, tmp_path):
    # Enodia 0.9.0 began to write it.
    log, note, *_, mapa = walk
    for corrected in (False, True):
        add_to_map(mapa, log, note)
        built = lines(mapa)
        older(mapa, "frequency")
        assert "frequency" not in mapa.read_text(encoding="utf-8")
        if corrected:
            note.write_text(NOTEBOOK.replace("17:01:50", "17:01:40"), encoding="utf-8")
        (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
        assert (found.source.placed is None) == corrected
        for row, whole in zip(lines(mapa)[1:], built[1:], strict=True):
            assert row["networks"] == whole["networks"]
        mapa.unlink()


def test_a_frequency_that_is_another_one_is_another_walk(walk, tmp_path):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    text = older(mapa).read_text(encoding="utf-8")
    mapa.write_text(text.replace('"frequency": 5180', '"frequency": 5200', 1), encoding="utf-8")
    before = mapa.read_bytes()
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert (found.log, found.source) == ("paseo.jsonl", None) and mapa.read_bytes() == before
    # And the log that has it so is the one, whatever else there is beside it. It was heard two
    # scans before the first that has a place.
    first, *rest = scans(**MADE_WITH)
    first = json.loads(json.dumps(first).replace("5180", "5200"))
    jsonl(tmp_path / "paseo" / "zeta.jsonl", [first, *rest])
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert (found.log, found.source.placed.pace) == ("zeta.jsonl", "clock")


def test_a_map_from_before_the_scans_were_filled_in_keeps_what_each_heard(
    walk, tmp_path, monkeypatch
):
    # Up to Enodia 0.7.0 a scan that swept one band went in with that band alone. It was placed
    # as it is now, and what it listened on is what it swept.
    log, note, *_, mapa = walk
    monkeypatch.setattr("enodia.fingerprint.filled_in", lambda scans: scans)
    add_to_map(mapa, log, note)
    monkeypatch.undo()
    before = as_it_was(older(mapa))
    for corrected in (False, True):
        if corrected:
            note.write_text(NOTEBOOK.replace("17:01:50", "17:01:40"), encoding="utf-8")
            older(mapa)
        (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
        assert (found.source.placed is None) == corrected and as_it_was(mapa) == before
        source, *rows = lines(mapa)
        assert source["swept"] == [2412]
        both = [row["cycle"] for row in rows if row.get("swept") == [2412, 5180]]
        assert both == list(range(4, 36, 3)) and "cycle" not in rows[1]["networks"][0]


def test_a_stop_that_kept_how_much_of_the_wait_had_gone_by_is_told_all_the_same(walk, tmp_path):
    # Up to Enodia 0.13.0. The share is left as the map has it: it is of a corner.
    log, note, *_, mapa = walk
    note.write_text(
        "17:00:10 A y B @ -34.9, -56.2\n17:01:00 A y C @ -34.9, -56.199\n"
        "17:01:40 A y C @ -34.9, -56.199\n17:02:50 A y D @ -34.9, -56.198\n",
        encoding="utf-8",
    )
    add_to_map(mapa, log, note)
    rows = lines(older(mapa))
    waited = [row for row in rows if row["from"] == row["to"]]
    assert len(waited) == 8 and {row["fraction"] for row in waited} == {0.0}
    for index, row in enumerate(waited):
        row["fraction"] = index / 8
    jsonl(mapa, rows)
    before = as_it_was(mapa)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.source.placed is not None and as_it_was(mapa) == before


def test_what_somebody_did_to_a_map_by_hand_is_left_as_they_did_it(walk, tmp_path):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    rows = lines(older(mapa))
    # Some taken out, a field of their own in two, and lines that are none of these.
    kept = [row for row in rows if row["from"] != "A y C" or row["fraction"] > 0.5]
    kept[0] = {"note": "la esquina del ñandú", **kept[0]}
    kept[1]["networks"][0]["seen_by"] = "vecina"
    kept[2]["networks"][0]["cycle"] = 999
    kept[3]["networks"].insert(1, "ninguna")
    nobodys = {"from": "A y B", "to": "A y C", "fraction": 0.5, "networks": []}
    later = {"source": "e" * 16, "schema": 3, "placed": {"somehow": True}}
    theirs = {**nobodys, "outing": rows[0]["outing"], "source": "e" * 16, "novelty": 1}
    text = [json.dumps(one, ensure_ascii=False) for one in kept]
    apart = ["{half", json.dumps(nobodys), json.dumps(later), json.dumps(theirs)]
    mapa.write_text("\n".join([*apart, *text, '{"source": "e"}']) + "\n", encoding="utf-8")
    before = as_it_was(mapa)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.fingerprints == len(kept) == 26 and as_it_was(mapa) == before
    now = mapa.read_text(encoding="utf-8").splitlines()
    assert now[:4] == apart and now[-1] == '{"source": "e"}'
    source, first, second, third, fourth = map(json.loads, now[4:9])
    assert source["source"] == found.source.name
    assert first["note"] == "la esquina del ñandú" and first["cycle"] == 3
    assert list(first)[-2:] == ["note", "networks"]
    assert second["networks"][0]["seen_by"] == "vecina"
    # But for which scan it was, which this is to find out.
    assert "cycle" not in third["networks"][0] and fourth["networks"][1] == "ninguna"


def test_a_byte_that_is_no_text_is_left_where_it_is(walk, tmp_path):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    broken = b'{"from": "A y B", "to": "A y C", "fraction": 0.5, "networks": [{"ssid": "Caf\xe9"}]}'
    mapa.write_bytes(older(mapa).read_bytes() + broken + b"\n")
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.source.placed is not None
    assert mapa.read_bytes().endswith(broken + b"\n")


@pytest.mark.parametrize("name", [b"Caf\xe9", b"Red \xf0\x9f\x98"], ids=["letter", "cut"])
def test_a_walk_with_such_a_byte_in_a_name_is_brought_up_to_date(name, walk, tmp_path):
    # One of a name cut in the middle of a letter was read as three characters, and was one in
    # the map as it was: it was left as it was, for not going to say the same.
    log, note, *_, mapa = walk
    log.write_bytes(log.read_bytes().replace(b'"Red"', b'"' + name + b'"'))
    add_to_map(mapa, log, note)
    built, mark = mapa.read_bytes(), "\ufffd".encode()
    assert built.count(mark) > 33
    cut = name.lstrip(b"Cafed R")
    mapa.write_bytes(older(mapa).read_bytes().replace(mark, cut))
    assert mapa.read_bytes().count(name) == built.count(mark)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.source is not None and mapa.read_bytes() == built


def test_a_walk_brought_up_to_date_says_how_much_of_it_has_coordinates(walk, tmp_path):
    # As one does that is put in a map now, for whoever has it to choose between it and another.
    log, note, *_, mapa = walk
    note.write_text(NOTEBOOK.replace(" @ -34.900000, -56.198000", ""), encoding="utf-8")
    add_to_map(mapa, log, note)
    built = mapa.read_bytes()
    assert lines(mapa)[0]["coordinates"] == 0.6061
    (found,) = upgrade_map(older(mapa), [tmp_path / "paseo"])
    assert found.source.coordinates == 0.6061 and mapa.read_bytes() == built


def test_a_map_that_is_a_link_is_brought_up_to_date_where_it_is(walk, tmp_path):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    built = mapa.read_bytes()
    older(mapa)
    link = tmp_path / "paseo" / "enlace.jsonl"
    link.symlink_to(mapa)
    upgrade_map(link, [tmp_path / "paseo"])
    assert link.is_symlink() and mapa.read_bytes() == built


def test_only_the_walks_that_do_not_say_are_looked_for(walk, tmp_path):
    log, note, *_, mapa = walk
    beside = files(tmp_path / "otro")
    jsonl(beside[0], scans("bbbb2222"))
    add_to_map(mapa, *beside[:2])
    older(mapa)
    add_to_map(mapa, log, note)
    known = mapa.read_text(encoding="utf-8").splitlines()[33:]
    (found,) = upgrade_map(mapa, [tmp_path / "paseo", tmp_path / "otro"])
    assert found.outing.endswith("/bbbb2222") and found.source.placed is not None
    assert mapa.read_text(encoding="utf-8").splitlines()[34:] == known
    # And with nothing left to find out no file is as much as opened.
    before = mapa.stat()
    assert upgrade_map(mapa, [tmp_path / "paseo"]) == []
    assert mapa.stat().st_ino == before.st_ino


def test_a_map_put_together_of_two_with_one_walk_has_the_source_once(walk, tmp_path):
    # `cat uno.jsonl otro.jsonl > mapa.jsonl`, one of them from before there were sources.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    whole = mapa.read_bytes()
    mapa.write_bytes(whole + older(mapa).read_bytes())
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.fingerprints == 33
    assert mapa.read_bytes() == whole + b"".join(whole.splitlines(keepends=True)[1:])
    # By an Enodia that filled a scan in otherwise, it says that its own listened on another
    # list, and these say what they did.
    jsonl(mapa, [{**lines(mapa)[0], "swept": [2412]}])
    other = mapa.read_bytes() + b"".join(whole.splitlines(keepends=True)[1:])
    mapa.write_bytes(whole)
    mapa.write_bytes(other + older(mapa).read_bytes())
    upgrade_map(mapa, [tmp_path / "paseo"])
    swept = [one.swept for one in read_map(mapa)]
    assert swept == [frozenset({2412})] * 33 + [frozenset({2412, 5180})] * 33
    # And the same walk twice over is each scan twice, and not another one.
    mapa.write_bytes(older(mapa).read_bytes())
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.fingerprints == 66
    cycles = [one.cycle for one in read_map(mapa)]
    assert cycles == [*range(3, 36), *range(3, 36)]


def test_two_notebooks_for_two_parts_of_a_walk_are_told_apart(walk, tmp_path):
    log, note, *_, mapa = walk
    corners = NOTEBOOK.splitlines(keepends=True)
    second = note.with_name("vuelta.txt")
    note.write_text("".join(corners[:2]), encoding="utf-8")
    second.write_text("17:01:51 A y C @ -34.9, -56.199\n" + corners[2], encoding="utf-8")
    assert [add_to_map(mapa, log, one)[0] for one in (note, second)] == [21, 12]
    built = mapa.read_bytes()
    older(mapa)
    found = upgrade_map(mapa, [tmp_path / "paseo"])
    assert [one.source.placed.notebook.file for one in found] == ["libreta.txt", "vuelta.txt"]
    assert mapa.read_bytes() == built


def test_a_walk_that_two_maps_had_otherwise_is_found_by_the_notebook_of_each(walk, tmp_path):
    # Put together, it is part by one of them and part by the other, under the one name since
    # both begin at the same scan. No notebook gives the places of the two parts at once.
    log, note, *_, mapa = walk
    half = note.with_name("media.txt")
    corners = NOTEBOOK.replace("17:01:50", "17:01:20").splitlines(keepends=True)
    half.write_text("".join(corners[:2]), encoding="utf-8")
    parts = {}
    for one in (half, note):
        other = tmp_path / f"{one.stem}.jsonl"
        add_to_map(other, log, one)
        known = read_map(older(other))
        parts[untold(NAME, known)] = known
    (first, some), (second, whole) = parts.items()
    assert first.name != second.name and len(some) == 15
    write_map(
        mapa,
        [
            *(replace(one, source=first.name) for one in some),
            *(replace(one, source=second.name) for one in whole[15:]),
        ],
        sources=[first, second],
    )
    assert len({one.outing for one in read_map(mapa)}) == 1
    before = as_it_was(mapa)
    found = upgrade_map(mapa, [tmp_path / "paseo"])
    assert [one.source.placed.notebook.file for one in found] == ["media.txt", "libreta.txt"]
    assert [one.fingerprints for one in found] == [15, 18] and as_it_was(mapa) == before
    assert set(read_sources(mapa)) == {one.source.name for one in found}
    # Where both are by the same one after all, where they came from is said once.
    built = tmp_path / "construido.jsonl"
    add_to_map(built, log, note)
    names = "1" * 16, "2" * 16
    mapa.write_bytes(b"")
    write_map(
        mapa,
        [replace(one, source=names[at >= 15]) for at, one in enumerate(whole)],
        sources=[replace(second, name=one) for one in names],
    )
    assert len(upgrade_map(mapa, [log, note])) == 2 and mapa.read_bytes() == built.read_bytes()


def test_a_walk_made_to_share_says_which_key_its_names_were_made_with(walk, tmp_path):
    # As its log does, whether its notebook is at hand or not.
    log, note, *_, mapa = walk
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    records[0]["pseudonyms"] = "key-0123456789ab"
    jsonl(log, records)
    add_to_map(mapa, log, note)
    older(mapa)
    for there in ([log], [log, note]):
        (found,) = upgrade_map(mapa, there)
        assert (found.source.placed is None) == (len(there) == 1)
        (source,) = read_sources(mapa).values()
        assert source.pseudonyms == "key-0123456789ab"


def test_the_walks_of_one_log_are_each_looked_for_in_it(walk, tmp_path):
    log, note, *_, mapa = walk
    jsonl(log, [*scans(**MADE_WITH), *scans("bbbb2222", 86400)])
    for one in (NAME, "bbbb2222"):
        add_to_map(mapa, log, note, outing=one)
    built = mapa.read_bytes()
    older(mapa)
    found = upgrade_map(mapa, [tmp_path / "paseo"])
    assert mapa.read_bytes() == built
    assert [one.source.outing for one in found] == [NAME, "bbbb2222"]


def test_a_walk_with_no_name_is_told_by_when_it_was(walk, tmp_path):
    # A log from before a walk wrote one, or of a program that writes none.
    log, note, *_, mapa = walk
    jsonl(log, scans(""))
    add_to_map(mapa, log, note)
    built = mapa.read_bytes()
    before = older(mapa).read_bytes()
    jsonl(tmp_path / "paseo" / "aaaa.jsonl", scans("", 86400))
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert (found.outing, found.log) == (at(10).isoformat(), "paseo.jsonl")
    assert mapa.read_bytes() == built
    mapa.write_bytes(before)
    log.unlink()
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.log is None and mapa.read_bytes() == before


def test_two_scans_of_one_second_that_heard_the_same_are_each_its_own(walk, tmp_path):
    log, note, *_, mapa = walk
    said = scans()
    said[11] = {**said[10], "cycle": 12}
    jsonl(log, said)
    add_to_map(mapa, log, note)
    built = mapa.read_bytes()
    older(mapa)
    upgrade_map(mapa, [tmp_path / "paseo"])
    assert mapa.read_bytes() == built
    note.write_text(NOTEBOOK.replace("17:01:50", "17:01:40"), encoding="utf-8")
    older(mapa)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.source.placed is None
    assert [one.cycle for one in read_map(mapa)] == list(range(3, 36))


def test_what_a_map_says_that_no_log_knows_stays_with_the_walk(walk, tmp_path):
    # Who it is from, and what it was put in the place of. With the second gone, a copy from
    # before the notebook was put right would undo it once the two were put together.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    built = mapa.read_bytes()
    said = {"given_by": ("Ana",), "replaced": Replaced(2, ("0" * 16,), ((at(200), at(210)),))}
    known = older(mapa) and read_map(mapa)
    untold_ = replace(untold(NAME, known), **said)
    known = [replace(one, source=untold_.name) for one in known]
    mapa.write_bytes(b"")
    write_map(mapa, known, sources=[untold_])
    # First with its log alone, and then with the notebook that it was placed by too.
    beside = note.rename(tmp_path / "libreta.txt")
    (found,) = upgrade_map(mapa, [log])
    assert found.source.log.sha256 == digest(log) and found.source.placed is None
    (source,) = read_sources(mapa).values()
    assert source == replace(found.source, **said) and source.name != untold_.name
    (found,) = upgrade_map(mapa, [log, beside])
    (source,) = read_sources(mapa).values()
    assert source.placed is not None and source == replace(found.source, **said)
    # Once more there is nothing to find out, and nothing to write.
    there = mapa.stat().st_ino
    upgrade_map(mapa, [log, beside])
    assert mapa.stat().st_ino == there
    first, *rows = lines(mapa)
    assert rows == [json.loads(line) for line in built.splitlines()[1:]]
    kept = {key: value for key, value in first.items() if key not in ("given_by", "replaced")}
    whole = json.loads(built.splitlines()[0])
    whole["placed"]["notebook"]["file"] = "libreta.txt"
    assert kept == whole
    # And where the map has the walk by that source already, it is what that one says.
    mapa.write_bytes(built)
    write_map(mapa, known, sources=[untold_])
    (found,) = upgrade_map(mapa, [log, beside])
    (source,) = read_sources(mapa).values()
    assert len(read_map(mapa)) == 66 and source == replace(found.source, **said)


def test_a_map_that_would_not_say_the_same_is_not_written(walk, tmp_path, monkeypatch, capsys):
    # The last thing before the file is replaced, for whatever nobody thought of.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    before = older(mapa).read_bytes()
    monkeypatch.setattr(upgrade, "completed", lambda says, one, source: {**says, "fraction": 0})
    with pytest.raises(UpgradeError, match="left as it was"):
        upgrade_map(mapa, [tmp_path / "paseo"])
    assert cli.main(["--map", str(mapa), "--map-upgrade", str(tmp_path / "paseo")]) == 1
    assert "error: " in capsys.readouterr().err and mapa.read_bytes() == before


# --- where the files are ------------------------------------------------------------


def test_the_files_are_told_by_what_is_in_them_and_not_by_their_names(walk, tmp_path):
    log, note, streets, track, mapa = walk
    add_to_map(mapa, log, note, True, read_streets(streets))
    built = mapa.read_text(encoding="utf-8")
    older(mapa)
    box = tmp_path / "caja"
    box.mkdir()
    (box / "dentro").mkdir()
    for path, name in ((log, "a.json"), (streets, "b.jsonl.bak"), (track, "c.json")):
        path.rename(box / name)
    note = note.rename(box / "esquinas")  # which only somebody who names it can say
    # What else there may be in a folder is none of these, and no trouble.
    (box / "mapa.jsonl").write_bytes(mapa.read_bytes())
    (box / "report.txt").write_text("Crossings: 3, from 17:00:10 A y B", encoding="utf-8")
    (box / "foto.txt").write_bytes(b"\xff\xd8\xff\xe0")
    (box / "vacio.jsonl").touch()
    (box / "carpeta.jsonl").mkdir()
    (box / "ido.txt").symlink_to(box / "ido-de-verdad.txt")
    (found,) = upgrade_map(mapa, [box])
    assert found.log == "a.json" and found.source.placed is None
    # Given twice, and by another way of writing where it is, it is one file.
    (found,) = upgrade_map(mapa, [box, note, box / ".." / "caja", box / "a.json"])
    assert found.source.placed.notebook.file == "esquinas"
    for name, now in (("paseo.jsonl", "a.json"), ("calles.jsonl", "b.jsonl.bak")):
        built = built.replace(f'"{name}"', f'"{now}"')
    assert mapa.read_text(encoding="utf-8") == built.replace('"libreta.txt"', '"esquinas"')


def test_a_notebook_for_another_walk_is_not_tried(walk, tmp_path, monkeypatch):
    # Each way of placing a walk takes most of a second in a walk of an hour, and somebody who
    # maps the way to work has a notebook for every day.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    older(mapa)
    folder = tmp_path / "paseo"
    (folder / "aaa.txt").write_text(NOTEBOOK.replace("17:", "18:"), encoding="utf-8")
    (folder / "aab.txt").write_text(NOTEBOOK.replace("A y C", "A y Z"), encoding="utf-8")
    (folder / "aac.txt").write_text(NOTEBOOK.replace("56.199", "56.197"), encoding="utf-8")
    (folder / "aad.txt").write_text(NOTEBOOK.splitlines()[0], encoding="utf-8")
    tried = []

    def placing(log, notebook, *how, **more):
        tried.append(notebook.name)
        return reconcile(log, notebook, *how, **more)

    reconcile = upgrade.reconcile
    monkeypatch.setattr(upgrade, "reconcile", placing)
    (found,) = upgrade_map(mapa, [folder])
    assert found.source.placed.notebook.file == "libreta.txt" and tried == ["libreta.txt"]


def test_what_is_too_long_for_a_notebook_is_not_read_as_one(walk, tmp_path):
    # With no folder named it looks in the one somebody is in, and there can be anything there.
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    older(mapa)
    with note.open("a", encoding="utf-8") as more:
        more.write("# de nadie\n" * 100_000)
    (found,) = upgrade_map(mapa, [note.parent])
    assert found.source.placed is None
    # One that is named is what somebody says it is, wherever among the rest and however.
    (found,) = upgrade_map(mapa, [note.parent, note.parent / ".." / "paseo" / note.name])
    assert found.source.placed.notebook.file == "libreta.txt"


def test_a_gps_that_was_not_on_during_the_walk_is_not_read(walk, tmp_path, monkeypatch):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    older(mapa)
    note.write_text(NOTEBOOK.replace("17:01:50", "17:01:48"), encoding="utf-8")
    gps(
        tmp_path / "paseo",
        [
            dict(one, time=one["time"].replace("05T", "06T"), received=None)
            for one in route(STOPPED)
        ],
    )
    monkeypatch.setattr(upgrade, "GpsTrack", None)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.source.placed is None


def test_a_place_that_is_not_there_is_an_error_and_so_is_a_map_that_is_not(walk, tmp_path):
    log, note, *_, mapa = walk
    with pytest.raises(FileNotFoundError):
        upgrade_map(mapa, [log])
    # And no lock is left where there is nothing to hold.
    assert not list(tmp_path.glob("mapa*"))
    add_to_map(mapa, log, note)
    with pytest.raises(FileNotFoundError):
        upgrade_map(mapa, [log, tmp_path / "nada"])


@as_root
def test_a_file_that_was_named_and_cannot_be_read_is_an_error(walk):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    older(mapa)
    note.chmod(0)
    with pytest.raises(PermissionError):
        upgrade_map(mapa, [log, note])
    # In a folder it is one of the many things there may be in it.
    assert upgrade_map(mapa, [note.parent])[0].source.placed is None


# --- two logs of one walk --------------------------------------------------------------


ONE, OTHER = ({**MADE_WITH, "radios": [card]} for card in (CARD, DONGLE))


@pytest.fixture
def logs(walk, tmp_path):
    """Puts some logs of that walk in its folder in the place of its own, and has the map made
    with one of them, as an older Enodia made it. Gives what the map was before it was older."""
    log, note, *_, mapa = walk
    log.unlink()

    def put(made_with, by_movement=False, **said):
        for name, rows in said.items():
            jsonl(tmp_path / "paseo" / f"{name}.jsonl", rows)
        mapa.unlink(missing_ok=True)
        add_to_map(mapa, tmp_path / "paseo" / f"{made_with}.jsonl", note, by_movement)
        built = mapa.read_bytes()
        older(mapa)
        return built

    return put


@pytest.mark.parametrize("made_with", ["a", "b"])
def test_which_of_two_logs_with_the_same_scans_it_was_is_not_guessed(
    walk, logs, tmp_path, made_with
):
    # The first by its name was taken, and what the walk was recorded with was then a card that
    # had no part in it, for good: a walk that says where it came from is not looked at again.
    *_, mapa = walk
    built = logs(made_with, a=scans(**ONE), b=scans(**OTHER))
    before = mapa.read_bytes()
    for _ in range(2):
        (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
        assert mapa.read_bytes() == before and found.log is found.source is None
        assert [rival.log.name for rival in found.rivals] == ["a.jsonl", "b.jsonl"]
        assert [rival.source.captures[0]["radios"] for rival in found.rivals] == [[CARD], [DONGLE]]
        assert found.differ == ("what recorded it",)
    # Whoever knows says it, by naming that one beside the folder that has them both.
    (found,) = upgrade_map(mapa, [tmp_path / "paseo", tmp_path / "paseo" / f"{made_with}.jsonl"])
    assert mapa.read_bytes() == built and not found.rivals
    # And naming both is to name neither.
    older(mapa)
    named = [tmp_path / "paseo" / name for name in ("a.jsonl", "b.jsonl", "libreta.txt")]
    assert len(upgrade_map(mapa, named)[0].rivals) == 2 and mapa.read_bytes() == before


def test_which_of_two_logs_it_was_is_not_guessed_for_a_walk_with_no_name(walk, logs, tmp_path):
    *_, mapa = walk
    logs("b", a=scans("", **ONE), b=scans("", **OTHER), c=scans("", 86400, **ONE))
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert [rival.log.name for rival in found.rivals] == ["a.jsonl", "b.jsonl"]


@pytest.mark.parametrize("made_with", ["a", "b"])
def test_of_two_logs_the_one_that_says_more_is_the_one(walk, logs, tmp_path, made_with):
    # A copy that lost what recorded it does not say that it was another card.
    *_, mapa = walk
    said = {"a": scans(), "b": scans(), made_with: scans(**ONE)}
    built = logs(made_with, **said)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.log == f"{made_with}.jsonl" and mapa.read_bytes() == built
    # Each may say something that the other does not, and then neither has it all.
    logs("a", a=scans(**ONE, equipment="la de casa"), b=scans(**ONE, kernel="6.1"))
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert len(found.rivals) == 2 and found.differ == ("what recorded it",)
    # And to have been made with one card more is not to say more of the one there was.
    logs("a", a=scans(**ONE), b=scans(**{**ONE, "radios": [CARD, DONGLE]}))
    assert len(upgrade_map(mapa, [tmp_path / "paseo"])[0].rivals) == 2


def test_a_log_that_went_on_or_was_copied_makes_no_difference(walk, logs, tmp_path, monkeypatch):
    # They say the same of the scans that the map has, whatever number each has in its log.
    log, note, *_, mapa = walk
    whole = scans(**ONE)
    whole[50]["capture"] = OTHER  # past the last corner of the notebook
    numbered = [{**row, "cycle": row["cycle"] + 100} for row in whole]
    built = logs("b", b=whole, c=numbered, a=[{**row, "mine": 1} for row in whole[:45]])
    log.write_bytes((tmp_path / "paseo" / "b.jsonl").read_bytes())
    placed = []

    def placing(log, *how, **more):
        placed.append(log.name)
        return reconcile(log, *how, **more)

    reconcile = upgrade.reconcile
    monkeypatch.setattr(upgrade, "reconcile", placing)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.log == "a.jsonl" and not found.rivals
    assert found.source.placed.notebook.file == note.name
    # The one that is there under two names is gone through once.
    assert placed == ["a.jsonl", "b.jsonl", "c.jsonl"]
    older(mapa)
    upgrade_map(mapa, [tmp_path / "paseo" / "b.jsonl", tmp_path / "paseo"])
    assert mapa.read_bytes() == built


def test_what_each_scan_listened_on_has_to_be_the_same_too(walk, logs, tmp_path):
    # A network that is missing says that it was not there only where it was listened for.
    *_, mapa = walk
    wider = [{**row, "swept": [*row["swept"], 5200]} for row in scans(**ONE)]
    logs("b", a=wider, b=scans(**ONE))
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.differ == ("what each scan listened on",) and len(found.rivals) == 2
    logs("b", a=[{**wider[0], "capture": OTHER}, *wider[1:]], b=scans(**ONE))
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.differ == ("what recorded it", "what each scan listened on")
    # The channel of each network as well, which the map says, but for one from before it did.
    both = [{**row, "swept": [*row["swept"], 2417]} for row in scans(**ONE)]
    moved = json.loads(json.dumps(both).replace('"frequency": 2412', '"frequency": 2417'))
    built = logs("b", a=moved, b=both)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.log == "b.jsonl" and mapa.read_bytes() == built
    older(mapa)
    before = mapa.read_bytes()
    (found,) = upgrade_map(mapa, [tmp_path / "paseo" / name for name in ("a.jsonl", "b.jsonl")])
    assert found.log == "b.jsonl" and found.source.placed is None
    mapa.write_bytes(before)
    older(mapa, "frequency")
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert found.differ == ("what each scan listened on",) and len(found.rivals) == 2


@pytest.mark.parametrize(
    ("since", "rivals"),
    [((20, 30), 2), ((35, 36), 2), ((36, 40), 0)],
    ids=["on the way", "at the last corner", "past it"],
)
def test_what_recorded_a_scan_is_what_the_last_run_before_it_was_made_with(
    walk, logs, tmp_path, since, rivals
):
    # The card was another from one scan on, or from a later one. The last scan that is in the
    # map is the thirty-fifth.
    *_, mapa = walk
    said = {"a": scans(**ONE), "b": scans(**ONE)}
    for rows, cycle in zip(said.values(), since, strict=True):
        rows[cycle - 1]["capture"] = OTHER
    logs("b", **said)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert len(found.rivals) == rivals and (found.differ == ("what recorded it",)) == bool(rivals)


@pytest.mark.parametrize("made_with", ["a", "b"])
def test_a_log_that_gives_the_places_goes_before_one_that_has_the_scans(
    walk, logs, tmp_path, made_with
):
    # By the networks it matters which other scans there were, which the map may not have.
    _, note, *_, mapa = walk
    lacking = scans(**OTHER)
    del lacking[4]
    said = {"a": lacking, "b": lacking, made_with: scans(**ONE)}
    logs(made_with, True, **said)
    rows = [row for row in lines(mapa) if row["time"] != at(20).isoformat()]
    jsonl(mapa, rows)
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert (found.log, found.source.placed.pace) == (f"{made_with}.jsonl", "movement")
    # With no notebook to tell them by they are two again.
    older(mapa)
    note.unlink()
    (found,) = upgrade_map(mapa, [tmp_path / "paseo"])
    assert len(found.rivals) == 2 and [one.source.placed for one in found.rivals] == [None, None]


@pytest.mark.parametrize("other", ["card", "sweep"])
def test_what_the_map_says_of_a_walk_already_is_not_changed_for_another_log(
    walk, logs, tmp_path, other
):
    # Somebody said which log it was and had no notebook then. It turns up beside both.
    _, note, *_, mapa = walk
    folder = tmp_path / "paseo"
    wider = [{**row, "swept": [*row["swept"], 5200]} for row in scans(**OTHER)]
    built = logs("b", a=scans(**ONE) if other == "card" else wider, b=scans(**OTHER))
    corners = note.read_bytes()
    note.unlink()
    (found,) = upgrade_map(mapa, [folder / "b.jsonl", folder])
    assert found.log == "b.jsonl" and found.source.placed is None
    said = mapa.read_bytes()
    note.write_bytes(corners)
    # The other one gives its places, and is not the one the map says it is of.
    kept = (folder / "b.jsonl").rename(tmp_path / "b.jsonl")
    (found,) = upgrade_map(mapa, [folder])
    assert (found.log, found.source) == ("a.jsonl", None) and mapa.read_bytes() == said
    kept.rename(folder / "b.jsonl")
    (found,) = upgrade_map(mapa, [folder])
    assert found.log == "b.jsonl" and mapa.read_bytes() == built


# --- the files of a source -----------------------------------------------------------


@pytest.fixture
def source(walk):
    """What a map says of where that walk came from."""
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    (said,) = read_sources(mapa).values()
    return said


@as_root
def test_what_a_folder_has_that_cannot_be_read_is_left_alone(walk, tmp_path, no_pipe_is_opened):
    # The folder is wherever somebody is when they ask, and has whatever they keep there.
    log, note, streets, track, _ = walk
    folder = tmp_path / "paseo"
    for name in ("tubo.jsonl", "tubo.txt"):
        os.mkfifo(folder / name)
    for name in ("ido.jsonl", "ido.txt"):
        (folder / name).symlink_to(tmp_path / "no-esta")
    for name in ("carpeta.jsonl", "carpeta.txt"):
        (folder / name).mkdir()
    for name, beside in (("ajeno.jsonl", log), ("ajeno.txt", note)):
        (folder / name).write_bytes(beside.read_bytes())
        (folder / name).chmod(0)
    found = Files([folder])
    assert (found.logs, found.notebooks) == ([log], [note])
    assert (found.streets, found.tracks) == ([streets], [track])


def test_the_log_of_a_source_is_the_one_that_says_what_it_did(walk, source, tmp_path):
    log, *_ = walk
    folder = tmp_path / "paseo"
    found = Files([folder]).log_of(source)
    assert (found[0], found[2]) == (log, True) and len(found[1]) == 60
    # And of two that do, the one that is called as it was.
    copy = folder / "copia.jsonl"
    copy.write_bytes(log.read_bytes())
    assert Files([folder]).log_of(source)[0] == log
    copy.unlink()
    # Under whatever name it has now, and in a log with more walks in it than that one.
    longer = [*scans("bbbb2222", start=-86400), *lines(log), *scans("cccc3333", start=86400)]
    log.unlink()
    log = jsonl(tmp_path / "todo.jsonl", longer)
    found = Files([folder, tmp_path]).log_of(source)
    assert (found[0], found[2]) == (log, True) and len(found[1]) == 60
    # It is looked for by what it says before it is by its name: what is called as it was is
    # the walk gone on with, and the one as it was is somewhere else.
    jsonl(folder / "paseo.jsonl", [*scans(**MADE_WITH), *scans(start=600)])
    found = Files([folder, tmp_path]).log_of(source)
    assert (found[0], found[2]) == (log, True)
    log.unlink()
    found = Files([folder, tmp_path]).log_of(source)
    assert (found[0].name, len(found[1]), found[2]) == ("paseo.jsonl", 120, False)
    (folder / "paseo.jsonl").unlink()
    assert Files([folder, tmp_path]).log_of(source) is None
    assert Files([]).log_of(source) is None


def test_the_log_of_a_walk_with_no_name_is_told_by_what_it_is_called(walk, tmp_path):
    # Any log from before walks named themselves would do for it otherwise.
    log, note, *_, mapa = walk
    jsonl(log, scans(outing=None))
    add_to_map(mapa, log, note)
    (source,) = read_sources(mapa).values()
    assert Files([tmp_path / "paseo"]).log_of(source)[::2] == (log, True)
    jsonl(log, scans(outing=None)[1:])
    other = jsonl(tmp_path / "paseo" / "antes.jsonl", scans(outing=None, start=-86400))
    assert Files([tmp_path / "paseo"]).log_of(source)[::2] == (log, False)
    log.unlink()
    assert other.exists() and Files([tmp_path / "paseo"]).log_of(source) is None


def test_the_files_of_a_source_are_found_in_a_dataset_that_has_them(walk, source, tmp_path):
    log, note, *_ = walk
    folder, kept = tmp_path / "paseo", tmp_path / "paseo" / "datasets" / "v1"
    dataset.create(log, kept, notebook=note)
    # One's own copy goes before that of a dataset, for as long as it says the same.
    assert Files([folder]).log_of(source)[::2] == (log, True)
    assert Files([folder]).notebook_of(source) == (note, True)
    # And one that has changed since goes after it: what the map has came of the other.
    jsonl(log, [*scans(**MADE_WITH), *scans(start=600)])
    note.write_text(NOTEBOOK.replace("17:01:50", "17:01:40"), encoding="utf-8")
    found = Files([folder])
    path, records, same = found.log_of(source)
    assert (path, len(records), same) == (kept / "outing.jsonl", 60, True)
    assert found.notebook_of(source) == (kept / "notebook.txt", True) and found.datasets.wrong == {}
    # That of a dataset is only taken for it where it is the very one, and is not said to have
    # changed: in another version it is another file, under the same name.
    for name, own in (("outing.jsonl", log), ("notebook.txt", note)):
        (kept / name).write_bytes(own.read_bytes())
    found = Files([folder])
    assert found.log_of(source)[::2] == (log, False)
    assert found.notebook_of(source) == (note, False)
    assert list(found.datasets.wrong) == [kept / "outing.jsonl", kept / "notebook.txt"]
    for own in (log, note):
        own.unlink()
    assert Files([folder]).log_of(source) is None is Files([folder]).notebook_of(source)


def test_the_notebook_of_another_walk_that_is_called_the_same_is_not_this_one_changed(
    walk, tmp_path
):
    # As all of them are in the datasets, and the map of one says no more than that of its own.
    log, note, *_ = walk
    first, second = tmp_path / "datasets" / "uno", tmp_path / "datasets" / "dos"
    dataset.create(log, first, notebook=note, build=True)
    other = files(tmp_path / "otro")
    jsonl(other[0], scans("bbbb2222"))
    other[1].write_text(NOTEBOOK.replace("17:01:50", "17:01:40"), encoding="utf-8")
    dataset.create(other[0], second, notebook=other[1])
    (source,) = read_sources(first / "map.jsonl").values()
    assert source.placed.notebook.file == "notebook.txt"
    assert Files([tmp_path]).notebook_of(source) == (first / "notebook.txt", True)
    (tmp_path / "lejos").mkdir()
    first.rename(tmp_path / "lejos" / "uno")
    assert [one.folder for one in Files([tmp_path]).datasets.found] == [second]
    assert Files([tmp_path]).notebook_of(source) is None is Files([tmp_path]).log_of(source)


def test_the_notebook_of_a_source_is_the_one_that_says_what_it_did(walk, source, tmp_path):
    _, note, *_ = walk
    folder = tmp_path / "paseo"
    copy = folder / "copia.txt"
    copy.write_bytes(note.read_bytes())
    assert Files([folder]).notebook_of(source) == (note, True)
    copy.unlink()
    moved = note.rename(folder / "otra.txt")
    assert Files([folder]).notebook_of(source) == (moved, True)
    # One of the same corners is that of another day, unless it is called as that one was.
    late = NOTEBOOK.replace("17:01:50", "17:01:40")
    note.write_text(late, encoding="utf-8")
    assert Files([folder]).notebook_of(source) == (moved, True)
    moved.write_text(late, encoding="utf-8")
    assert Files([folder]).notebook_of(source) == (note, False)
    note.unlink()
    assert Files([folder]).notebook_of(source) is None
    # And of a placing that nobody knows of, or that names no file, there is none to look for.
    note.write_text(NOTEBOOK, encoding="utf-8")
    unknown = replace(source, placed=None)
    assert Files([folder]).notebook_of(unknown) is None
    unsaid = replace(source, placed=replace(source.placed, notebook=FileRead()))
    assert Files([folder]).notebook_of(unsaid) is None


# --- the command ----------------------------------------------------------------------


def said_by(capsys, *command, status=0):
    assert cli.main([str(part) for part in command]) == status
    out, err = capsys.readouterr()
    return out if status == 0 else err


def test_the_command_says_what_it_found_and_what_it_did_not(walk, tmp_path, capsys):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    other = files(tmp_path / "otro")
    jsonl(other[0], scans("bbbb2222"))
    add_to_map(mapa, *other[:2])
    older(mapa)
    out = said_by(capsys, "--map", mapa, "--map-upgrade", tmp_path / "paseo")
    assert out.splitlines() == [
        f"2 walks in {mapa} did not say where they came from:",
        "  2026-09-05T17:00:10-03:00/3f9a2c1d, 33 fingerprints",
        "    from paseo.jsonl and libreta.txt, by the clock",
        "  2026-09-05T17:00:10-03:00/bbbb2222, 33 fingerprints",
        "    no log here has it, so it stays as it was",
        "Each fingerprint is where it was.",
    ]
    out = said_by(capsys, "--map", mapa, "--map-upgrade", tmp_path / "otro", tmp_path / "paseo")
    assert out.startswith(f"1 walk in {mapa} did not say where it came from:\n")
    out = said_by(capsys, "--map", mapa, "--map-upgrade", tmp_path / "otro")
    assert out == f"Every walk in {mapa} says where it came from already.\n"


def test_with_no_files_named_they_are_looked_for_where_they_are_kept(
    walk, tmp_path, capsys, monkeypatch
):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    older(mapa)
    empty = tmp_path / "vacia"
    empty.mkdir()
    monkeypatch.chdir(empty)
    out = said_by(capsys, "--map", mapa, "--dir", empty, "--map-upgrade")
    assert "no log here has it" in out
    looked = f"Looked in {empty.resolve()}, {tmp_path.resolve()}. "
    looked += "--map-upgrade takes other folders, and files, after it.\n"
    assert out.endswith(looked)
    # Named, it is there that they are looked for and nowhere else.
    monkeypatch.chdir(tmp_path / "paseo")
    out = said_by(capsys, "--map", mapa, "--map-upgrade", empty)
    assert "no log here has it" in out and "Looked in" not in out
    monkeypatch.chdir(empty)
    # With the log there and not the notebook, there is something left to look for.
    beside = log.rename(tmp_path / "paseo.jsonl")
    before = mapa.read_bytes()
    out = said_by(capsys, "--map", mapa, "--dir", empty, "--map-upgrade")
    assert "how it was placed is not known" in out and out.endswith(looked)
    beside.rename(log)
    mapa.write_bytes(before)
    # Where the walks are logged is one of the places, and so is where one is.
    monkeypatch.chdir(tmp_path / "paseo")
    out = said_by(capsys, "--map", mapa, "--dir", tmp_path / "nada", "--map-upgrade")
    assert "from paseo.jsonl and libreta.txt" in out and "Looked in" not in out
    older(mapa)
    monkeypatch.chdir(empty)
    out = said_by(capsys, "--map", mapa, "--dir", tmp_path / "paseo", "--map-upgrade")
    assert "from paseo.jsonl and libreta.txt" in out


def test_the_command_says_which_logs_it_may_be_and_how_to_say_which_it_is(
    walk, logs, tmp_path, capsys, monkeypatch
):
    *_, mapa = walk
    logs("b", a=scans(**ONE), b=scans(**OTHER), c=scans())
    before = mapa.read_bytes()
    monkeypatch.chdir(tmp_path)
    out = said_by(capsys, "--map", mapa, "--map-upgrade", tmp_path / "paseo")
    assert out.splitlines() == [
        f"1 walk in {mapa} did not say where it came from:",
        "  2026-09-05T17:00:10-03:00/3f9a2c1d, 33 fingerprints",
        "    3 logs have each of its scans, and do not say the same of what recorded it:",
        "      paseo/a.jsonl: iwlwifi 1234:5678 with firmware fw-77",
        "      paseo/b.jsonl: mt7921u abcd:0002 with firmware fw-2024",
        "      paseo/c.jsonl: it does not say",
        "    It stays as it was. To say which it is, name that one and the folder of the rest:",
        "    --map-upgrade LOG FOLDER",
        "Each fingerprint is where it was.",
    ]
    assert mapa.read_bytes() == before
    out = said_by(capsys, "--map", mapa, "--map-upgrade", "paseo/b.jsonl", "paseo")
    assert "    from b.jsonl and libreta.txt, by the clock\n" in out
    # Two of one model are told apart by the name each card goes by.
    named = ({**MADE_WITH, "radios": [CARD | {"unit": unit}]} for unit in ("card-1", "card-2"))
    logs("b", **{name: scans(**one) for name, one in zip("ab", named, strict=True)}, c=scans())
    out = said_by(capsys, "--map", mapa, "--map-upgrade", "paseo")
    assert "      paseo/a.jsonl: iwlwifi 1234:5678 (card-1) with firmware fw-77\n" in out
    assert "      paseo/b.jsonl: iwlwifi 1234:5678 (card-2) with firmware fw-77\n" in out
    # With nothing to tell between them in that line, it is their names and no more.
    wider = [{**row, "swept": [*row["swept"], 5200]} for row in scans(**OTHER)]
    logs("b", a=wider, b=scans(**OTHER), c=scans(**OTHER))
    out = said_by(capsys, "--map", mapa, "--map-upgrade", "paseo")
    assert "do not say the same of what each scan listened on:\n      paseo/a.jsonl\n" in out


def test_the_command_refuses_what_it_cannot_do(walk, tmp_path, capsys):
    log, note, *_, mapa = walk
    err = said_by(capsys, "--map", mapa, "--map-upgrade", log, status=1)
    assert err.startswith(f"error: {mapa}: no such map. --map-add builds one")
    add_to_map(mapa, log, note)
    # The map is the one of --map, and somebody will give it here.
    err = said_by(capsys, "--map-upgrade", mapa, status=1)
    assert err.startswith(f"error: {mapa}: that is a map. The one to upgrade is given with --map")
    err = said_by(capsys, "--map", mapa, "--map-upgrade", tmp_path / "nada", status=1)
    assert re.match(r"error: .*No such file or directory: '.*nada'", err)
    # Among other things, as `*` gives it, it is no mistake.
    out = said_by(capsys, "--map", mapa, "--map-upgrade", mapa, log)
    assert "says where it came from already" in out


@pytest.mark.parametrize(
    ("flags", "said"),
    [
        (["--check-map"], "--map-upgrade, --check-map: each of these is a command of its own"),
        (["--pace", "clock"], "--pace: only meaningful together with --reconcile or --map-add"),
        (["--outing", "ab"], "--outing: only meaningful together with --reconcile"),
    ],
)
def test_the_command_goes_alone(flags, said, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--map-upgrade", *flags])
    assert stopped.value.code == 2 and said in capsys.readouterr().err


def test_a_walk_added_again_to_a_map_that_does_not_say_how_it_was_placed(walk, tmp_path, capsys):
    log, note, *_, mapa = walk
    add_to_map(mapa, log, note)
    out = said_by(capsys, "--map", mapa, "--map-add", log, note)
    name = f"{at(10).isoformat()}/{NAME[:8]}"
    assert out == f"The outing of {name} is already in {mapa}: nothing added.\n"
    whole = mapa.read_bytes()
    older(mapa)
    hint = "The map does not say how it was placed, which --map-upgrade finds out.\n"
    out = said_by(capsys, "--map", mapa, "--map-add", log, note)
    assert out.endswith(f"nothing added.\n{hint}")
    upgrade_map(mapa, [Path(log).parent])
    assert mapa.read_bytes() == whole
    assert hint not in said_by(capsys, "--map", mapa, "--map-add", log, note)
    # With half of it known and the other half not, and with its log known and no more.
    rows = whole.splitlines(keepends=True)
    mapa.write_bytes(b"".join(rows[:10] + older(mapa).read_bytes().splitlines(keepends=True)[9:]))
    assert hint in said_by(capsys, "--map", mapa, "--map-add", log, note)
    older(mapa)
    upgrade_map(mapa, [log])
    assert len(read_sources(mapa)) == 1
    assert hint in said_by(capsys, "--map", mapa, "--map-add", log, note)
