"""The checked-in sample is executable documentation, not a hand-written screenshot."""

import importlib
import importlib.util
import io
import json
import re
import shutil
from collections import Counter
from datetime import date, timedelta, timezone
from pathlib import Path
from statistics import median

import pytest
from conftest import slow

from enodia import cli, dataset
from enodia import reconcile as reconciled
from enodia.blame import blame_map
from enodia.fingerprint import add_to_map, map_as_read, read_map, read_sources
from enodia.noted import corners_noted
from enodia.reconcile import distance_metres, is_stop, read_notebook, route_stretches
from enodia.sources import PLACED_BY
from enodia.streets import read_streets
from enodia.track import GpsTrack

SAMPLES = Path(__file__).parents[1] / "samples"
MONTEVIDEO = SAMPLES / "synthetic_montevideo"
DOLORES = SAMPLES / "dolores"
TZ = timezone(timedelta(hours=-3))
STREETS = ["--streets", str(MONTEVIDEO / "rivera-streets.jsonl")]
OUTINGS = ("rivera-2026-09-14", "rivera-2026-09-17")
# The default up to Enodia 0.12.0, which is what the two older real outings and this one
# were placed by. The clock is the default now, and their READMEs name this in the commands.
MOVEMENT = ["--pace", "movement"]


def generator():
    """The script beside the sample, loaded by path: it is not part of the package."""
    spec = importlib.util.spec_from_file_location("make_rivera", MONTEVIDEO / "make_rivera.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rivera_sample_uses_the_verified_osm_geometry():
    # Four real corners of Avenida Rivera, as --geocode wrote them, and the
    # three blocks between them measured along the street as OpenStreetMap
    # draws it, not along the chord.
    waypoints = read_notebook(MONTEVIDEO / "rivera-2026-09-14.txt", date(2026, 9, 14), TZ)
    assert [(one.name, one.lat, one.lon) for one in waypoints] == [
        ("Rivera y Avenida Doctor Francisco Soca", -34.903126, -56.156023),
        ("Rivera y Brito del Pino", -34.903131, -56.157581),
        ("Rivera y Simón Bolívar", -34.903101, -56.159047),
        ("Rivera y Obligado", -34.903011, -56.160359),
    ]
    streets = read_streets(MONTEVIDEO / "rivera-streets.jsonl")
    lengths = [stretch.length_m for stretch in route_stretches(waypoints, streets)]
    assert lengths == pytest.approx([142.14, 133.79, 120.17], abs=0.1)


def test_the_sample_logs_are_what_the_generator_writes(tmp_path):
    # The radios are invented, and the script that invents them is checked in,
    # so the logs can be made again and compared. A log nobody can regenerate
    # is indistinguishable from one written by hand to agree with the docs.
    written = generator().write_sample(tmp_path)
    assert [one.name for one in written] == [
        "rivera-2026-09-14.jsonl",
        "rivera-2026-09-14.txt",
        "rivera-2026-09-17.jsonl",
        "rivera-2026-09-17.txt",
        "rivera-query.jsonl",
    ]
    for one in written:
        assert one.read_bytes() == (MONTEVIDEO / one.name).read_bytes(), one.name


def build_map(target):
    """The map of both outings, the way samples/synthetic_montevideo/README.md builds it."""
    for outing in OUTINGS:
        log, notebook = MONTEVIDEO / f"{outing}.jsonl", MONTEVIDEO / f"{outing}.txt"
        command = ["--map-add", str(log), str(notebook), *MOVEMENT]
        assert cli.main([*command, "--map", str(target), *STREETS]) == 0


def lines_of_the_map(path):
    """The lines of a map, in order, with no word of which Enodia placed its walks: the ones
    published say none, as the manifests beside them do not, and each release is another."""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        said = json.loads(line)
        if "fraction" not in said:
            said["placed"].update(dict.fromkeys(PLACED_BY))
            line = json.dumps(said, ensure_ascii=False)
        lines.append(line)
    return sorted(lines)


def test_rivera_sample_rebuilds_the_readme_location(tmp_path, capsys):
    mapa = tmp_path / "map.jsonl"
    build_map(mapa)
    capsys.readouterr()
    query = str(MONTEVIDEO / "rivera-query.jsonl")
    assert cli.main(["--locate", query, "--map", str(mapa), "--voice", "none"]) == 0
    out = capsys.readouterr().out
    assert (
        'You are between "Rivera y Brito del Pino" and "Rivera y Simón Bolívar", 66% of the way'
        in out
    )
    assert "around [-34.90311, -56.15854]" in out
    assert "2 walks agree, best similarity 89%, spread 0% of the stretch (1 m)" in out
    assert "from evidence last gathered 2026-09-17 17:02" in out


def reconcile(outing, *extra):
    log, notebook = str(MONTEVIDEO / f"{outing}.jsonl"), str(MONTEVIDEO / f"{outing}.txt")
    return ["--reconcile", log, notebook, *STREETS, *extra]


def test_the_sample_artifacts_are_still_what_the_commands_produce(tmp_path, capsys):
    # A checked-in artifact nobody regenerates is indistinguishable from one
    # written by hand to agree with the documentation, and it drifts silently:
    # change a line of the report and the file beside it goes on describing
    # output the code no longer produces, which is the failure this whole
    # project keeps finding in other forms.
    assert cli.main(reconcile("rivera-2026-09-14", *MOVEMENT, "--scans")) == 0
    assert capsys.readouterr().out == (MONTEVIDEO / "rivera-report.txt").read_text(encoding="utf-8")

    # One run writes all three. Separate from the one above because each of
    # these flags adds a line to the report naming the file it wrote.
    made = {name: tmp_path / name for name in ("networks.csv", "walk.geojson", "plan.svg")}
    flags = ["--csv", str(made["networks.csv"]), "--geojson", str(made["walk.geojson"])]
    flags += [*MOVEMENT, "--svg", str(made["plan.svg"])]
    assert cli.main(reconcile("rivera-2026-09-14", *flags)) == 0
    capsys.readouterr()
    for name, written in made.items():
        beside = MONTEVIDEO / f"rivera-{name}"
        assert written.read_text(encoding="utf-8") == beside.read_text(encoding="utf-8"), beside

    assert cli.main(reconcile("rivera-2026-09-14", "--check-pace")) == 0
    pace = (MONTEVIDEO / "rivera-pace-check.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == pace
    assert cli.main(reconcile("rivera-2026-09-17", *MOVEMENT, "--check-passes")) == 0
    passes = (MONTEVIDEO / "rivera-pass-check.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == passes

    check = ["--check-map", "--map", str(MONTEVIDEO / "rivera-map.jsonl"), "--along", "matches"]
    assert cli.main(check) == 0
    checked = (MONTEVIDEO / "rivera-map-check.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == checked


def test_the_lag_the_sample_puts_in_comes_out_once_the_log_says_when_it_heard(tmp_path, capsys):
    # The generator hears the world three seconds before each scan's stamp and
    # writes null, as a radio that cannot tell would. Written into the log the
    # way a radio that can tell writes it, the lag is what `--check-passes`
    # stops finding, which is what methodology.md and `RepeatedStretch` quote.
    outing = "rivera-2026-09-17"
    rows = [
        json.loads(line)
        for line in (MONTEVIDEO / f"{outing}.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    for row in rows:
        for one in row.get("networks", []):
            one["seen_ms_ago"] = round(generator().LAG_S * 1000)
    timed = tmp_path / f"{outing}.jsonl"
    timed.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    notebook = str(MONTEVIDEO / f"{outing}.txt")
    untimed = MONTEVIDEO / f"{outing}.jsonl"
    for log, pace, said in (
        (untimed, "clock", "2% (3 m), which is what a scan's lag looks like"),
        (timed, "movement", "3% (4 m), with the scans' lag already taken out"),
        (timed, "clock", "0% (0 m), with the scans' lag already taken out"),
    ):
        command = ["--reconcile", str(log), notebook, *STREETS, "--check-passes", "--pace", pace]
        assert cli.main(command) == 0
        assert f"shift in the direction of travel: {said}" in capsys.readouterr().out


def test_the_sample_map_is_what_the_two_outings_build(tmp_path):
    # The map is checked in so that --locate can be run against it without
    # building anything first, which makes it the one artifact most able to
    # disagree with the logs it claims to come from.
    mapa = tmp_path / "map.jsonl"
    build_map(mapa)
    assert lines_of_the_map(mapa) == lines_of_the_map(MONTEVIDEO / "rivera-map.jsonl")


# --- The Dolores outings, published -----------------------------------------------

DOLORES_BUSY = SAMPLES / "dolores_busy"
# The second outing marked the same corners in the same order, so both are
# reconciled along the streets looked up for the first.
DOLORES_STREETS = ["--streets", str(DOLORES / "dolores-streets.jsonl")]
# Each outing's folder, and the name its files begin with.
FIRST = pytest.param(DOLORES, "dolores", id="dolores")
BUSY = pytest.param(DOLORES_BUSY, "dolores-busy", id="dolores-busy")
# A scan a second gave the second outing five times the scans of the first, and
# rebuilding it or checking its pace would add seconds to every run of the
# suite, so those are done only when asked for, with the checks that take minutes.
# The third outing has a GPS for a notebook, so it is placed by the clock and has tests
# of its own below.
DOLORES_GPS = SAMPLES / "dolores_gps"
GPS = pytest.param(DOLORES_GPS, "dolores-gps", id="dolores-gps")
BUSY_SLOWLY = pytest.param(DOLORES_BUSY, "dolores-busy", id="dolores-busy", marks=slow)
GPS_SLOWLY = pytest.param(DOLORES_GPS, "dolores-gps", id="dolores-gps", marks=slow)


def outing_files(folder, prefix):
    return [str(folder / f"{prefix}-outing.jsonl"), str(folder / f"{prefix}-notebook.txt")]


@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY, GPS])
def test_the_real_outing_names_no_network_and_no_address(folder, prefix):
    # Exported with --keep-places: the streets are real and the networks are
    # not. A name or an address that came through as it was would be somebody's
    # router published, so every one is checked against the shape a pseudonym
    # has, in the log and in the map built from it.
    outing = folder / f"{prefix}-outing.jsonl"
    for path in (outing, folder / f"{prefix}-map.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            for network in json.loads(line).get("networks", []):
                assert network["ssid"] == "" or re.fullmatch(r"ssid-[0-9a-f]{12}", network["ssid"])
                assert re.fullmatch(r"ap-[0-9a-f]{12}", network["bssid"]), network["bssid"]
    lines = outing.read_text(encoding="utf-8").splitlines()
    interfaces = {json.loads(line).get("interface") for line in lines}
    assert all(one is None or re.fullmatch(r"radio-[0-9a-f]{12}", one) for one in interfaces)


def test_the_two_real_outings_were_pseudonymised_with_one_key():
    # Keeping the key is what gives a router heard on both walks one pseudonym in
    # both, and the second outing's README counts them. Exported under another
    # key, none of them would match.
    def heard(folder, prefix):
        lines = (folder / f"{prefix}-outing.jsonl").read_text(encoding="utf-8").splitlines()
        return {one["bssid"] for line in lines for one in json.loads(line).get("networks", [])}

    first, busy = heard(DOLORES, "dolores"), heard(DOLORES_BUSY, "dolores-busy")
    assert (len(first), len(busy), len(first & busy)) == (652, 719, 549)


@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY_SLOWLY])
def test_the_real_outing_map_is_what_its_outing_builds(folder, prefix, tmp_path):
    mapa = tmp_path / "map.jsonl"
    command = ["--map-add", *outing_files(folder, prefix), "--map", str(mapa), *DOLORES_STREETS]
    assert cli.main([*command, *MOVEMENT]) == 0
    assert lines_of_the_map(mapa) == lines_of_the_map(folder / f"{prefix}-map.jsonl")


@pytest.mark.parametrize("by_movement", [False, True], ids=["clock", "movement"])
@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY_SLOWLY, GPS_SLOWLY])
def test_the_notebook_of_a_real_outing_comes_out_of_its_map(folder, prefix, by_movement, tmp_path):
    # What `--map-diff` tells two notebooks apart by, with neither of them there.
    mapa, (log, notebook) = tmp_path / "map.jsonl", outing_files(folder, prefix)
    streets = read_streets(DOLORES / "dolores-streets.jsonl")
    add_to_map(mapa, log, notebook, by_movement, streets)
    read = corners_noted(map_as_read(mapa)[0]).values()
    noted = reconciled(log, notebook).waypoints
    assert [(one.name, one.when) for one in read] == [(one.name, one.time) for one in noted]
    for one, there in zip(read, noted, strict=True):
        assert distance_metres(*one.where, there.lat, there.lon) < 0.4


def reconcile_real(folder, prefix, *extra):
    return ["--reconcile", *outing_files(folder, prefix), *DOLORES_STREETS, *extra]


@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY_SLOWLY])
def test_the_real_outing_artifacts_are_what_the_commands_produce(folder, prefix, tmp_path, capsys):
    # The report, the checks of the passes walked twice, and one run for the
    # plan, the table and the GeoJSON, all of them from the exported outing, as
    # the synthetic sample is held to its own.
    assert cli.main(reconcile_real(folder, prefix, *MOVEMENT, "--scans")) == 0
    report = (folder / f"{prefix}-report.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == report
    assert cli.main(reconcile_real(folder, prefix, *MOVEMENT, "--check-passes")) == 0
    passes = (folder / f"{prefix}-pass-check.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == passes
    made = {name: tmp_path / name for name in ("networks.csv", "walk.geojson", "plan.svg")}
    flags = ["--csv", str(made["networks.csv"]), "--geojson", str(made["walk.geojson"])]
    flags += [*MOVEMENT, "--svg", str(made["plan.svg"])]
    assert cli.main(reconcile_real(folder, prefix, *flags)) == 0
    capsys.readouterr()
    for name, written in made.items():
        beside = folder / f"{prefix}-{name}"
        assert written.read_text(encoding="utf-8") == beside.read_text(encoding="utf-8"), beside


@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY_SLOWLY, GPS_SLOWLY])
def test_the_real_outing_pace_check_is_what_the_command_says(folder, prefix, capsys):
    # Every middle crossing held out and found again, by movement and by the
    # clock: on the three outings the clock won, which is why it is the default.
    assert cli.main(reconcile_real(folder, prefix, "--check-pace")) == 0
    pace = (folder / f"{prefix}-pace-check.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == pace


@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY, GPS])
def test_the_real_outing_map_is_followed_back_to_the_dataset_it_is_of(folder, prefix):
    # All three went along the streets that are packaged with the first.
    mapa = folder / f"{prefix}-map.jsonl"
    (known, sealed), sources = map_as_read(mapa), read_sources(mapa)
    blame = blame_map(known, sources, dataset.Datasets([SAMPLES]), sealed)
    own = dataset.info(folder)
    ((outing,), (of_it,)) = blame.outings, blame.kept
    (kept,) = outing.kept.values()
    assert [one.folder for one in of_it.versions] == [folder] == [kept[0].versions[0].folder]
    assert (of_it.dataset, of_it.versions[0].version) == (own["dataset_id"], own["dataset_version"])
    has = [(one.versions[0].folder, one.files) for one in kept]
    if folder == DOLORES:
        assert has == [(DOLORES, ("log", "notebook", "streets"))]
    else:
        assert has == [(folder, ("log", "notebook")), (DOLORES, ("streets",))]


@slow
@pytest.mark.parametrize(("folder", "prefix"), [FIRST, BUSY, GPS])
@pytest.mark.parametrize(
    ("flags", "check"), [(["--along", "matches"], "map-check"), ([], "map-check-levels")]
)
def test_the_real_outing_map_check_is_what_the_command_says(folder, prefix, flags, check, capsys):
    # The numbers the documentation quotes for the Dolores outings, which for
    # the first were for a long time the ones nobody but its walker could
    # reproduce.
    mapa = folder / f"{prefix}-map.jsonl"
    artifact = folder / f"{prefix}-{check}.txt"
    assert cli.main(["--check-map", "--map", str(mapa), *flags]) == 0
    assert capsys.readouterr().out == artifact.read_text(encoding="utf-8")


# --- The third outing, against its GPS -----------------------------------------------


def test_the_gps_track_is_the_outing_and_nothing_around_it():
    # The rest of the log says where the walker was before and after, which is
    # not part of the outing, and which laptop heard it.
    rows = (DOLORES_GPS / "dolores-gps-track.jsonl").read_text(encoding="utf-8").splitlines()
    fields = [json.loads(row) for row in rows]
    assert (
        fields[0]["time"] >= "2026-12-23T05:05:35" and fields[-1]["time"] <= "2026-12-23T05:34:51"
    )
    assert not {"boot_id", "received_boottime", "device"} & {key for one in fields for key in one}


def test_the_gps_notebook_is_what_the_command_writes(tmp_path):
    made = tmp_path / "notebook.txt"
    files = [str(DOLORES_GPS / f"dolores-gps-{name}.jsonl") for name in ("outing", "track")]
    names = ["--names-from", str(DOLORES / "dolores-notebook.txt"), "--out", str(made)]
    assert cli.main(["--notebook-from-gps", *files, *DOLORES_STREETS, *names]) == 0
    beside = DOLORES_GPS / "dolores-gps-notebook.txt"
    assert made.read_text(encoding="utf-8") == beside.read_text(encoding="utf-8")


def test_the_gps_places_every_scan_of_its_outing_near_its_block():
    track = GpsTrack(DOLORES_GPS / "dolores-gps-track.jsonl")
    streets = read_streets(DOLORES / "dolores-streets.jsonl")
    log, notebook = outing_files(DOLORES_GPS, "dolores-gps")
    result = reconciled(log, notebook, streets=streets, gps=track)
    assert result.gps.by_gps == len(result.placed) == 1783
    assert result.gps.off_m < 3.0


@slow
def test_the_gps_outing_artifacts_are_what_the_commands_produce(tmp_path, capsys):
    mapa = tmp_path / "map.jsonl"
    clock = [*DOLORES_STREETS, "--pace", "clock"]
    files = outing_files(DOLORES_GPS, "dolores-gps")
    assert cli.main(["--map-add", *files, "--map", str(mapa), *clock]) == 0
    assert lines_of_the_map(mapa) == lines_of_the_map(DOLORES_GPS / "dolores-gps-map.jsonl")
    capsys.readouterr()
    for flag, name in (("--scans", "report"), ("--check-passes", "pass-check")):
        assert cli.main(["--reconcile", *files, *clock, flag]) == 0
        beside = DOLORES_GPS / f"dolores-gps-{name}.txt"
        assert capsys.readouterr().out == beside.read_text(encoding="utf-8"), beside
    made = {name: tmp_path / name for name in ("networks.csv", "walk.geojson", "plan.svg")}
    flags = ["--csv", str(made["networks.csv"]), "--geojson", str(made["walk.geojson"])]
    flags += ["--svg", str(made["plan.svg"])]
    assert cli.main(["--reconcile", *files, *clock, *flags]) == 0
    for name, written in made.items():
        beside = DOLORES_GPS / f"dolores-gps-{name}"
        assert written.read_text(encoding="utf-8") == beside.read_text(encoding="utf-8"), beside


@slow
def test_the_gps_check_is_what_its_script_reports(monkeypatch):
    # The numbers the README and the design notes quote.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_gps").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-check.txt").read_text(encoding="utf-8")


@slow
def test_the_run_set_against_the_gps_is_what_the_command_reports(capsys):
    # What the manual shows of the report, and the numbers the README gives.
    log, track = (str(DOLORES_GPS / f"dolores-gps-{one}.jsonl") for one in ("outing", "track"))
    mapa = str(DOLORES_BUSY / "dolores-busy-map.jsonl")
    assert cli.main(["--locate", log, "--gps", track, "--map", mapa]) == 0
    kept = (DOLORES_GPS / "dolores-gps-run-check.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == kept


def test_the_manual_shows_the_report_of_a_run_as_it_is():
    manual = (SAMPLES.parent / "docs" / "cli.md").read_text(encoding="utf-8")
    kept = (DOLORES_GPS / "dolores-gps-run-check.txt").read_text(encoding="utf-8")
    assert f"```text\n{kept}```\n" in manual


@slow
def test_the_two_paces_against_the_gps_are_what_their_script_reports(monkeypatch):
    # The numbers the design notes give for the clock being the default.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_pace").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-pace.txt").read_text(encoding="utf-8")


@slow
def test_the_walking_pace_of_the_outings_is_what_its_script_reports(monkeypatch):
    # The numbers the manual and the design notes give for how soon the answer
    # gives way to the scans, on foot, on a bicycle and in a car.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_walking_pace").report(out)
    beside = DOLORES_GPS / "dolores-gps-walking-pace.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_what_travel_makes_of_a_ride_is_what_its_script_reports(monkeypatch):
    # The numbers the manual and the design notes give for the pace and the band on foot, on
    # a bicycle and in a car.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_travel").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-travel.txt").read_text(encoding="utf-8")


@slow
def test_what_travel_auto_makes_of_a_trip_is_what_its_script_reports(monkeypatch):
    # The numbers the manual and the design notes give for a run that works out by itself how
    # somebody goes, when they get in and out on the way and when a car is in queues.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_auto").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-auto.txt").read_text(encoding="utf-8")


@slow
def test_when_the_outings_are_off_the_map_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for how a live run decides that it is
    # on the map, and for how far off an answer given off it is.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_off_the_map").report(out)
    beside = DOLORES_GPS / "dolores-gps-off-the-map.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_how_good_a_held_answer_is_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for drawing one as an answer in doubt.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_held").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-held.txt").read_text(encoding="utf-8")


@slow
def test_what_else_a_scan_is_like_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for painting it on the blocks.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_matches").report(out)
    beside = DOLORES_GPS / "dolores-gps-matches.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


def shown_in_the_manual(section, manual="cli.md", kind="text"):
    """What the manual says that the commands of one of its sections print, in order. Or what it
    says to run, where that is the `kind` of block asked for, and in another of the guides."""
    manual = (SAMPLES.parent / "docs" / manual).read_text(encoding="utf-8")
    text = manual.partition(f"\n## {section}\n")[2].partition("\n## ")[0]
    return re.findall(rf"```{kind}\n(.*?)```\n", text, flags=re.S)


def assert_shows(printed, report):
    """That a report is what was printed, but for what a line of three dots in it leaves out."""
    for piece in filter(None, re.split(r"^\.\.\.\n", report, flags=re.M)):
        _, there, printed = printed.partition(piece)
        assert there == piece, piece


def heard_in(prints):
    return {network.bssid for one in prints for network in one.networks}


def in_other_words(*said):
    """The notebook of the second outing with some streets by other names, each after its own."""
    notebook = (DOLORES_BUSY / "dolores-busy-notebook.txt").read_text(encoding="utf-8")
    for street, other in zip(said[::2], said[1::2], strict=True):
        notebook = notebook.replace(street, other)
    Path("otherwise.txt").write_text(notebook, encoding="utf-8")


@slow
def test_the_manual_follows_an_answer_back_as_the_command_does(tmp_path, monkeypatch, capsys):
    # On the maps of the three outings put one after another, which is a map, with what each
    # outing is packaged with told by its manifest. What the manual leaves out of a report is a
    # line of three dots in it.
    names = {DOLORES: "dolores", DOLORES_BUSY: "dolores-busy", DOLORES_GPS: "dolores-gps"}
    with open(tmp_path / "map.jsonl", "wb") as mapa:
        for folder, name in names.items():
            mapa.write((folder / f"{name}-map.jsonl").read_bytes())
            for one in (f"{name}-outing.jsonl", f"{name}-notebook.txt"):
                (tmp_path / one).symlink_to(folder / one)
            kept = tmp_path / "samples" / folder.name
            kept.mkdir(parents=True)
            shutil.copy(folder / "manifest.json", kept)
    monkeypatch.chdir(tmp_path)
    # And one with the second outing by a notebook that has a street by another name.
    Path("two.jsonl").write_bytes((DOLORES / "dolores-map.jsonl").read_bytes())
    in_other_words("Carlos María Solari", "Solari")
    second = ["--map-add", "dolores-busy-outing.jsonl", "otherwise.txt"]
    assert cli.main([*second, "--map", "two.jsonl"]) == 0
    capsys.readouterr()
    asked = (
        ("map.jsonl", ["--map-blame"]),
        ("map.jsonl", ["--map-blame", "puig", "solari"]),
        ("two.jsonl", ["--map-blame", "puig", "solari"]),
        ("map.jsonl", ["--locate", "dolores-gps-outing.jsonl", "--at", "384", "--map-blame"]),
    )
    shown = shown_in_the_manual("Following an answer back to its walks")
    for (mapa, flags), report in zip(asked, shown, strict=True):
        assert cli.main(["--map", mapa, "--voice", "none", *flags]) == 0
        assert_shows(capsys.readouterr().out, report)


@slow
def test_the_manual_says_what_two_maps_call_otherwise_as_the_command_does(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    Path("mine.jsonl").write_bytes((DOLORES / "dolores-map.jsonl").read_bytes())
    in_other_words("Carlos María Solari", "Solari", "Treinta y Tres Orientales", "33 Orientales")
    second = ["--map-add", str(DOLORES_BUSY / "dolores-busy-outing.jsonl"), "otherwise.txt"]
    assert cli.main([*second, "--map", "maria.jsonl"]) == 0
    capsys.readouterr()
    assert cli.main(["--map-merge", "maria.jsonl", "--map", "mine.jsonl"]) == 0
    _, report = shown_in_the_manual("Putting maps together")
    assert_shows(capsys.readouterr().out, report)


@slow
def test_the_manual_compares_joins_and_parts_two_maps_as_the_commands_do(
    tmp_path, monkeypatch, capsys
):
    # Two people have the second outing: one had a corner of it noted late and put it right.
    monkeypatch.chdir(tmp_path)
    for folder, name in ((DOLORES, "dolores"), (DOLORES_BUSY, "dolores-busy")):
        for one in outing_files(folder, name):
            Path(Path(one).name).symlink_to(one)
    first = ["dolores-outing.jsonl", "dolores-notebook.txt"]
    second, right = "dolores-busy-outing.jsonl", "dolores-busy-notebook.txt"
    in_other_words("21:16:09 ", "21:16:49 ")
    for mapa, *of_it in (
        ("mine.jsonl", *first),
        ("mine.jsonl", second, "otherwise.txt"),
        ("mine.jsonl", second, right, "--replace"),
        ("maria.jsonl", second, "otherwise.txt"),
        ("maria.jsonl", *outing_files(DOLORES_GPS, "dolores-gps")),
    ):
        assert cli.main(["--map", mapa, "--map-add", *of_it]) == 0
    capsys.readouterr()

    def printed(*command):
        assert cli.main(["--map", "mine.jsonl", *command]) == 0
        return capsys.readouterr().out

    before = Path("mine.jsonl").read_bytes()
    (report,) = shown_in_the_manual("Comparing two maps")
    assert_shows(printed("--map-diff", "maria.jsonl"), report)
    report, _ = shown_in_the_manual("Putting maps together")
    assert_shows(printed("--map-merge", "maria.jsonl", "--from", "María"), report)
    whole = Path("mine.jsonl").read_bytes()
    (hers, puig) = shown_in_the_manual("Taking a map apart")
    assert_shows(printed("--map-split", "hers.jsonl", "--from", "María"), hers)
    assert Path("mine.jsonl").read_bytes() == before
    printed("--map-merge", "hers.jsonl")
    assert_shows(printed("--map-split", "puig.jsonl", "--on", "puig"), puig)
    # Without a street the map still has most of the routers of it.
    gone, left = (heard_in(read_map(one)) for one in ("puig.jsonl", "mine.jsonl"))
    assert (len(gone), len(gone & left)) == (200, 179)
    printed("--map-merge", "puig.jsonl")
    assert Path("mine.jsonl").read_bytes() == whole
    heard = {}  # what was heard on each block, and at each corner that somebody waited at
    for one in read_map("mine.jsonl"):
        heard.setdefault(one.place.key, set()).update(heard_in([one]))
    blocks_of = Counter(network for there in heard.values() for network in there)
    shares = [
        round(100 * sum(blocks_of[network] > 1 for network in there) / len(there))
        for stretch, there in heard.items()
        if not is_stop(*stretch)
    ]
    assert (len(shares), median(shares), min(shares)) == (41, 94, 72)


@slow
def test_what_the_answers_rest_on_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for asking the map again without each outing, and for
    # not saying of a pass how far off the others put it.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_blame").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-blame.txt").read_text(encoding="utf-8")


@slow
def test_which_corners_are_found_to_be_noted_late_is_what_its_script_reports(monkeypatch):
    # The numbers the manual and the design notes give for `--check-corners`, and for what it
    # does not take for a late corner.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_corners").report(out)
    beside = DOLORES_GPS / "dolores-gps-corners.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_which_corners_a_walk_is_found_not_to_have_been_at_is_what_its_script_reports(monkeypatch):
    # The numbers the manual and the design notes give for the same command, of a corner that is
    # in the wrong place, of a notebook that is all of it off, and of a map that had one wrong.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_places").report(out)
    beside = DOLORES_GPS / "dolores-gps-places.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_the_manual_checks_the_corners_of_a_walk_as_the_command_does(tmp_path, monkeypatch, capsys):
    # On the second outing, with one of its corners noted late and with some of a street noted as
    # the one beside it. And on the third as it goes into a map that has the second one so.
    monkeypatch.chdir(tmp_path)
    others = ((DOLORES, "dolores"), (DOLORES_GPS, "dolores-gps"))
    for one in (*outing_files(*others[0]), *outing_files(*others[1])):
        Path(Path(one).name).symlink_to(one)
    Path("map.jsonl").write_bytes(
        b"".join((folder / f"{name}-map.jsonl").read_bytes() for folder, name in others)
    )
    log, right = outing_files(DOLORES_BUSY, "dolores-busy")
    noted = Path(right).read_text(encoding="utf-8")
    asked = ["--map", "map.jsonl", "--reconcile", log, "notebook.txt", "--check-corners"]

    def printed(notebook, *command):
        Path("notebook.txt").write_text(notebook, encoding="utf-8")
        assert cli.main([*command]) == 0
        return capsys.readouterr().out

    (late,) = shown_in_the_manual("A corner noted late, or early")
    assert noted.count("21:03:53 ") == 1
    assert_shows(printed(noted.replace("21:03:53 ", "21:04:20 "), *asked), late)

    # Where the next street crosses each of them, by what the map calls that street.
    street, beside = "Treinta y Tres Orientales", "Juan Zorrilla de San Martín"
    crossed = {
        "Grito de Asencio": (-33.521999, -58.223454),
        "Carlos P. Puig": (-33.521498, -58.222440),
        "José Pedro Varela": (-33.521026, -58.221516),
        "José Bonifacio Redruello": (-33.520562, -58.220588),
        "Santiago Gadea": (-33.520119, -58.219688),
    }
    lines = noted.splitlines(keepends=True)
    for nth, (other, where) in enumerate(crossed.items(), 6):
        time, _, name = lines[nth].partition(" ")
        assert name.startswith(f"{street}, {other} @ ")
        lines[nth] = f"{time} {beside} y {other} @ {where[0]}, {where[1]}\n"
    away, later = shown_in_the_manual("A corner that the walk was not at")
    assert_shows(printed("".join(lines), *asked), away)
    town = ["--map", "town.jsonl", "--map-add"]
    printed("".join(lines), *town, "dolores-outing.jsonl", "dolores-notebook.txt")
    printed("".join(lines), *town, log, "notebook.txt", "--from", "Ana")
    assert_shows(printed("", *town, "dolores-gps-outing.jsonl", "dolores-gps-notebook.txt"), later)


@slow
def test_where_a_run_is_that_was_had_to_go_otherwise_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for the scans that are handed to the run that takes
    # over, when how a run works out its answers is changed while it goes on.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_handed").report(out)
    beside = DOLORES_GPS / "dolores-gps-handed.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_what_two_cards_of_other_bands_make_of_one_map_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for a map that says what each of its scans listened on.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_cards").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-cards.txt").read_text(encoding="utf-8")


@slow
def test_whether_two_logs_are_found_to_be_of_one_walk_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for a walk that two laptops recorded, and for what the
    # check of a map makes of it where nobody notices.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_together").report(out)
    beside = DOLORES_GPS / "dolores-gps-together.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_what_somebody_elses_notebook_makes_of_a_map_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for a corner being where it is, whatever it is called.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_names").report(out)
    assert out.getvalue() == (DOLORES_GPS / "dolores-gps-names.txt").read_text(encoding="utf-8")


@slow
def test_what_two_logs_of_one_card_differ_by_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for what `--compare` finds between two logs of one
    # walk that one card made, and of another card made out of one of them.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_equipment").report(out)
    beside = DOLORES_GPS / "dolores-gps-equipment.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


@slow
def test_two_logs_set_against_each_other_are_what_the_command_reports(
    monkeypatch, tmp_path, capsys
):
    # What the manual shows of the report: the even scans of the outing against the odd
    # ones as a card would have logged them that reads lower and whose clock is behind,
    # which the script writes for the command to be tried on.
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    assert importlib.import_module("check_equipment").write_logs(tmp_path) == [
        "even.jsonl",
        "odd.jsonl",
        "odd-lower.jsonl",
        "odd-lower-behind.jsonl",
    ]
    monkeypatch.chdir(tmp_path)
    mapa = str(DOLORES_BUSY / "dolores-busy-map.jsonl")
    track = str(DOLORES_GPS / "dolores-gps-track.jsonl")
    logs = ["even.jsonl", "odd-lower-behind.jsonl"]
    assert cli.main(["--compare", *logs, "--map", mapa, "--gps", track]) == 0
    kept = (DOLORES_GPS / "dolores-gps-compare.txt").read_text(encoding="utf-8")
    assert capsys.readouterr().out == kept


def test_the_manual_shows_two_logs_set_against_each_other_as_they_are():
    manual = (SAMPLES.parent / "docs" / "cli.md").read_text(encoding="utf-8")
    kept = (DOLORES_GPS / "dolores-gps-compare.txt").read_text(encoding="utf-8")
    assert f"```text\n{kept}```\n" in manual


def test_whether_a_walk_knows_where_it_has_been_is_what_its_script_reports(monkeypatch):
    # The numbers the design notes give for something that is not in the program yet.
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_revisits").report(out)
    beside = DOLORES_GPS / "dolores-gps-revisits.txt"
    assert out.getvalue() == beside.read_text(encoding="utf-8")


def about_the_same(now, kept, share=0.0):
    """The same words, and every number within 3 of what it was, or within that share of it.

    Another processor may round the last digit another way, and by the time the shape of a walk
    has come to rest that has moved it by up to a metre.
    """
    number = r"-?\d+(?:\.\d+)?"
    said, before = (re.sub(number, "#", " ".join(text.split())) for text in (now, kept))
    assert said == before
    for one, other in zip(re.findall(number, now), re.findall(number, kept), strict=True):
        assert abs(float(one) - float(other)) <= max(3, share * float(other)), (one, other)


@slow
def test_how_near_a_walk_is_drawn_by_its_scans_alone_is_what_its_script_reports(monkeypatch):
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("check_shape").report(out)
    kept = (DOLORES_GPS / "dolores-gps-shape.txt").read_text(encoding="utf-8")
    about_the_same(out.getvalue(), kept, share=0.1)


@slow
def test_the_picture_of_it_is_what_its_script_draws(monkeypatch):
    out = io.StringIO()
    monkeypatch.syspath_prepend(str(DOLORES_GPS))
    importlib.import_module("draw_shape").report(out)
    kept = (DOLORES_GPS / "dolores-gps-shape.svg").read_text(encoding="utf-8")
    about_the_same(out.getvalue(), kept)


@slow
def test_the_manifests_of_the_outings_are_what_their_script_writes(monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(SAMPLES))
    # With no version to raise it only checks, and a test has no business writing here.
    monkeypatch.setattr(dataset, "newer", lambda *versions: False)
    importlib.import_module("migrate_dolores").migrate()
    assert capsys.readouterr().out.count("dolores-2026") == 3


# --- Busy against all, simulated ----------------------------------------------------

SWEEP = SAMPLES / "sweep_simulation"


@slow
def test_the_sweep_simulation_is_what_its_script_reports(monkeypatch):
    # The numbers its README and the design notes quote. Imported by name from
    # its folder rather than loaded by path, since it hands each street to a
    # process of its own and those find it by name.
    monkeypatch.syspath_prepend(str(SWEEP))
    simulation = importlib.import_module("simulate_sweep")
    out = io.StringIO()
    simulation.report(range(1, 11), out)
    assert out.getvalue() == (SWEEP / "sweep-check.txt").read_text(encoding="utf-8")
