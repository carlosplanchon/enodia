"""The public protocol, including replaying old walks without rewriting them."""

import importlib
import json
import os
import re
import shutil
from pathlib import Path

import pytest
from conftest import as_root

import enodia
from enodia import anonymize, cli, dataset, provenance, read_log
from enodia.dataset import Datasets

SAMPLES = Path(__file__).parents[1] / "samples"


def command(*args):
    return cli.main(list(map(str, args)))


def scan(second, outing="private-run"):
    return {
        "time": f"2026-09-02T04:00:{second:02d}-03:00",
        "event": "scan",
        "outing": outing,
        "interface": "lab-radio",
        "networks": [
            {"ssid": "private-network", "bssid": "00:11:22:33:44:55", "signal_dbm": -45},
        ],
    }


@pytest.fixture
def walk(tmp_path):
    log = tmp_path / "private-walk.jsonl"
    rows = [scan(2), scan(6), scan(8)]
    rows[0]["capture"] = {
        "enodia_version": "0.8.1",
        "ifpeek_version": "1.7.0",
        "os": "private-os",
        "wifi_cards": ["private-model"],
        "sweep": "busy",
        "requested_interval_s": 1,
    }
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    book = tmp_path / "corners.txt"
    book.write_text("04:00:00 Library @ -34.912, -56.200\n04:00:10 Museum @ -34.912, -56.199\n")
    track = tmp_path / "gps.jsonl"
    track.write_text(
        "".join(
            json.dumps(
                {
                    "class": "TPV",
                    "mode": 3,
                    "time": f"2026-09-02T07:00:0{n}Z",
                    "lat": -34.912,
                    "lon": -56.2 + n / 10000,
                    "device": "private-device",
                }
            )
            + "\n"
            for n in (0, 2, 8, 9)
        )
    )
    return log, book, track


def test_capture_settings_once_per_recording_run_even_when_resuming(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "NET", tmp_path / "net")
    path = tmp_path / "walk.jsonl"
    args = cli.build_parser().parse_args(["--sweep", "busy", "-t", "1"])
    first = cli.recording_log(path, args)
    first.record_scan_failed(None, "radio blocked")
    first.record_scan([])
    first.record_scan([])
    resumed = cli.recording_log(path, cli.build_parser().parse_args(["--sweep", "all"]))
    resumed.outing = first.outing
    resumed.record_scan([])
    rows = read_log(path)
    assert [row.capture is not None for row in rows] == [False, True, False, True]
    out = tmp_path / "dataset"
    dataset.create(path, out)
    a, b = dataset.verify(out)["captures"]
    assert (a["enodia_version"], a["sweep"], a["requested_interval_s"]) == (
        enodia.__version__,
        "busy",
        1,
    )
    assert a["ifpeek_version"] and a["first_scan"] == 1
    assert b["first_scan"] == 3 and b["sweep"] == "all"
    assert (out / "outing.jsonl").read_bytes() == path.read_bytes()


@pytest.fixture
def plug_in(tmp_path, monkeypatch):
    """Puts a card in a /sys/class/net of this test's own, in the place of any that had its
    name, with the number the kernel has it by and the address it was made with."""
    net = tmp_path / "net"
    monkeypatch.setattr(provenance, "NET", net)
    monkeypatch.setattr(provenance.ifpeek, "wifi_daemon", lambda card: None)
    for unasked in ("_firmware", "_antennas"):
        monkeypatch.setattr(provenance, unasked, lambda card: None)

    def plug(card, product, number, address="00:00:00:00:00:00"):
        shutil.rmtree(net / card, ignore_errors=True)
        for folder in ("wireless", "phy80211", "device"):
            (net / card / folder).mkdir(parents=True)
        for file, said in (
            ("device/vendor", "0x1234"),
            ("device/device", product),
            ("ifindex", number),
            ("phy80211/macaddress", address),
        ):
            (net / card / file).write_text(f"{said}\n")

    return plug


def test_a_card_plugged_in_on_the_way_is_in_the_manifest_and_in_what_is_shared(tmp_path, plug_in):
    # The manifest had one card, of a walk with the scans of two in its log.
    plug_in("wlan0", "0x0001", 1)
    path = tmp_path / "walk.jsonl"
    log = cli.recording_log(path, cli.build_parser().parse_args([]))
    log.record_scan([], "wlan0", 1)
    plug_in("wlan1", "0x0002", 2)
    for cycle in (2, 3):
        log.record_scan([], "wlan0", cycle)
        log.record_scan([], "wlan1", cycle)
    # And one changed for another under its name, with no scan failed to say so.
    plug_in("wlan1", "0x0003", 3)
    log.record_scan([], "wlan1", 4)
    dataset.create(path, tmp_path / "own")
    dataset.export(tmp_path / "own", tmp_path / "shared", b"k" * 32, keep_equipment=True)
    for made in ("own", "shared"):
        runs = dataset.verify(tmp_path / made)["captures"]
        assert [(run["first_scan"], [radio["id"] for radio in run["radios"]]) for run in runs] == [
            (1, ["1234:0001"]),
            (3, ["1234:0001", "1234:0002"]),
            (6, ["1234:0001", "1234:0003"]),
        ]


def test_a_card_changed_for_another_of_its_model_is_in_the_log_and_in_nothing_that_is_shared(
    tmp_path, plug_in, capsys
):
    # They say all the same of themselves, so the log went on as if there had been no change.
    def walks(name):
        return cli.recording_log(tmp_path / name, cli.build_parser().parse_args([]))

    def units(log):
        rows = enumerate(read_log(log.path), 1)
        return {at: row.capture["radios"][0]["unit"] for at, row in rows if row.capture}

    first, second = "00:00:5e:00:53:01", "00:00:5e:00:53:02"
    plug_in("wlan0", "0x0001", 3, first)
    log = walks("walk.jsonl")
    assert "A new key for naming the Wi-Fi cards was made in" in capsys.readouterr().out
    log.record_scan([], "wlan0", 1)
    plug_in("wlan0", "0x0001", 4, second)
    log.record_scan([], "wlan0", 2)
    plug_in("wlan0", "0x0001", 5, second)  # out and in again, and the same
    log.record_scan([], "wlan0", 3)
    named = units(log)
    assert list(named) == [1, 2] and named[1] != named[2]
    assert all(name.startswith("card-") for name in named.values())
    # On the next walk it goes by the same, and there is no more to say of the key.
    later = walks("later.jsonl")
    later.record_scan([], "wlan0", 1)
    assert units(later) == {1: named[2]} and capsys.readouterr().out == ""
    # The manifest has the cards by the fields of its layout, and the log beside it is the log.
    # What is made to share has the cards there too, and in neither what each goes by.
    own, shared = tmp_path / "own", tmp_path / "shared"
    dataset.create(log.path, own)
    left = dataset.export(own, shared, b"k" * 32, keep_equipment=True)
    assert (own / "outing.jsonl").read_bytes() == log.path.read_bytes() and not left
    for made in (own, shared):
        runs = dataset.verify(made)["captures"]
        assert [(run["first_scan"], run["radios"][0]["id"]) for run in runs] == [
            (1, "1234:0001"),
            (2, "1234:0001"),
        ]
    told = "".join(one.read_text() for one in (own / "manifest.json", *shared.iterdir()))
    for word in ("card-", '"unit"', first, second):
        assert word not in told


def test_hardware_fields_use_only_the_selected_radio(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "NET", tmp_path)
    for radio in ("wlan0", "wlan1"):
        root = tmp_path / radio
        (root / "wireless").mkdir(parents=True)
        device = root / "device"
        device.mkdir()
        (device / "vendor").write_text("0x1234\n")
        (device / "device").write_text("0x5678\n")
        (device / "driver").symlink_to("iwlwifi")
        (device / "serial").write_text("secret")
    (tmp_path / "lo").mkdir()
    assert provenance._cards(None) == ["iwlwifi 1234:5678"] * 2
    assert provenance._cards(["wlan1"]) == ["iwlwifi 1234:5678"]
    assert provenance._cards(["not-a-card"]) == []


def test_build_then_reprocess_with_another_version(walk, tmp_path, capsys, monkeypatch):
    log, book, gps = walk
    first, second = tmp_path / "one", tmp_path / "two"
    assert (
        command(
            "--dataset-create",
            log,
            book,
            "--dataset-id",
            "route-1",
            "--gps",
            gps,
            "--dataset-build",
            "--out",
            first,
        )
        == 0
    )
    old = dataset.verify(first)
    assert old["dataset_version"] == "1.0.0"
    assert old["captures"][0]["enodia_version"] == "0.8.1"
    assert old["processing"]["enodia_version"] == enodia.__version__
    assert old["summary"]["gps_fixes"] == 2
    assert old["summary"]["distance_source"] == "gps_during_scans"
    assert old["summary"]["distance_m"] > 50
    assert old["summary"]["access_points"] == 1
    assert old["processing"]["gps_for_placement"] is False
    for role, source in zip(("log", "notebook", "gps"), walk, strict=True):
        assert (first / dataset.INPUTS[role]).read_bytes() == source.read_bytes()
    assert enodia.read_map(first / "map.jsonl")
    assert "Scans:" in (first / "report.txt").read_text()
    monkeypatch.setattr(provenance, "__version__", "8.0.0")
    assert (
        command(
            "--dataset-create",
            first,
            "--dataset-version",
            "1.0.10",
            "--dataset-build",
            "--pace",
            "movement",
            "--out",
            second,
        )
        == 0
    )
    assert dataset.verify(first) == old
    result = dataset.verify(second)
    assert result["captures"] == old["captures"]
    assert result["dataset_id"] == old["dataset_id"]
    assert result["parent_sha256"] == old["manifest_sha256"]
    assert result["processing"]["enodia_version"] == "8.0.0"
    assert result["processing"]["pace"] == "movement"
    capsys.readouterr()
    assert command("--dataset-info", second) == 0
    assert json.loads(capsys.readouterr().out) == result
    assert command("--dataset-list", tmp_path) == 0
    assert capsys.readouterr().out.count("route-1") == 2


def test_the_street_geometry_given_to_a_revision_stays_in_it_and_measures_its_block(walk, tmp_path):
    log, book, _ = walk
    corners = (
        book.read_text().replace("Library", "Rivera y Soca").replace("Museum", "Rivera y Ponce")
    )
    book.write_text(corners)
    streets = tmp_path / "streets.jsonl"
    bend = [[-34.912, -56.2], [-34.9124, -56.1995], [-34.912, -56.199]]
    streets.write_text(json.dumps({"street": "Rivera", "line": bend}) + "\n")
    first, second = tmp_path / "one", tmp_path / "two"
    dataset.create(log, first, notebook=book, build=True)
    dataset.create(first, second, version="1.1.0", streets=streets, build=True)
    assert dataset.verify(second)["files"]["streets.jsonl"]["role"] == "streets"
    assert (second / "streets.jsonl").read_bytes() == streets.read_bytes()
    along = "1 of 1 follow the street as drawn"
    assert along in (second / "report.txt").read_text()
    assert along not in (first / "report.txt").read_text()


def test_multiple_outings_require_a_choice_and_keep_even_unknown_fields(walk, tmp_path):
    log, _, _ = walk
    out = tmp_path / "chosen"
    chosen = scan(1, "second")
    chosen["extension"] = 5
    raw = json.dumps(chosen) + "\n"
    with log.open("a") as writer:
        writer.write(raw)
    assert command("--dataset-create", log, "--out", out) == 1
    assert command("--dataset-create", log, "--outing", "missing", "--out", out) == 1
    assert not out.exists()
    assert command("--dataset-create", log, "--outing", "sec", "--out", out) == 0
    assert (out / "outing.jsonl").read_text() == raw
    assert dataset.verify(out)["captures"][0]["enodia_version"] is None
    with log.open("a") as writer:
        writer.write(json.dumps(scan(2, "3f9a2c1d5b7e80461c2d3e4f5a6b7c8d")) + "\n")
    with pytest.raises(ValueError, match=r"with --outing from private-run, second, 3f9a2c1d$"):
        dataset.create(log, tmp_path / "other")


@pytest.mark.parametrize(
    "laid",
    [
        "{}\n\u00a0\n{}\n",
        "{}\n\x1c\n{}\n",
        "{}\n\x85\n{}\n",
        "{}\n\u2028\n{}\n",
        "{}\x0c{}\n",
        "{}\r\n{}\r\n",
        "{}\n\n{}\n",
    ],
)
def test_one_walk_of_several_is_chosen_by_the_lines_its_records_were_read_by(walk, tmp_path, laid):
    # A line that holds a no-break space and nothing else is blank to whoever reads text
    # and a line like any other among bytes, and a form feed between two records ends a
    # line to the one and not to the other. The walk was chosen by the lines of the
    # bytes, so there was a line too many or too few to set against the records, and
    # what was said of it was `zip() argument 2 is longer than argument 1`.
    log, _, _ = walk
    mine = log.read_text()
    first, last = scan(1, "second"), scan(3, "second")
    first["extension"] = 5
    theirs = [json.dumps(first), json.dumps(last)]
    log.write_bytes((mine + laid.format(*theirs)).encode("utf-8"))
    out = tmp_path / "chosen"
    assert command("--dataset-create", log, "--outing", "second", "--out", out) == 0
    # Each record as it was written, a line to each.
    assert (out / "outing.jsonl").read_bytes() == "".join(f"{one}\n" for one in theirs).encode()
    assert dataset.verify(out)["summary"]["scans"] == 2
    dataset.create(log, tmp_path / "other", outing="private-run")
    assert (tmp_path / "other" / "outing.jsonl").read_text() == mine


def test_a_network_named_with_the_end_of_a_line_keeps_no_walk_out_of_a_dataset(walk, tmp_path):
    # A log up to Enodia 0.15.0 has such a name as it was heard, and its scan was two
    # lines to whoever read it, neither of them a record. A dataset refuses a log with
    # a line it cannot read, so the walk could not be packaged at all.
    log, _, _ = walk
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    rows[1]["networks"][0] |= {"ssid": "private-\u2028network\x85", "bssid": "00:11:22:33:44:66"}
    other = scan(9, "second")
    other["networks"][0]["ssid"] = "second\u2029network"
    mine = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    log.write_text(mine + json.dumps(other, ensure_ascii=False) + "\n", encoding="utf-8")
    assert len(log.read_text(encoding="utf-8").splitlines()) == 7
    raw, public = tmp_path / "raw", tmp_path / "public"
    dataset.create(log, raw, dataset_id="private-project", outing="private-run")
    # The walk that was chosen, in the bytes it had, with every scan of it counted.
    assert (raw / "outing.jsonl").read_text(encoding="utf-8") == mine
    summary = dataset.verify(raw)["summary"]
    assert (summary["scans"], summary["access_points"]) == (3, 2)
    assert command("--dataset-export", raw, "--key-file", tmp_path / "key", "--out", public) == 0
    assert dataset.verify(public)["summary"]["scans"] == 3
    shared = (public / "outing.jsonl").read_text(encoding="utf-8")
    assert len(shared.splitlines()) == 3 and "private-" not in shared
    assert [len(one.networks) for one in read_log(public / "outing.jsonl")] == [1, 1, 1]
    # And the other walk of the file, by itself.
    dataset.create(log, tmp_path / "other", outing="second")
    (only,) = read_log(tmp_path / "other" / "outing.jsonl")
    assert only.networks[0].ssid == "second\u2029network"


def test_what_survived_a_dataset_with_no_notebook_is_looked_for_as_its_log_has_it(
    tmp_path, monkeypatch
):
    # The search `--export-public` makes, over the one file there is here: a line of the
    # log spells a quote out, and a field that nobody substituted is found with one in it.
    real = anonymize.public_record

    def forgetful(names, shift, record, *how):
        out = real(names, shift, record, *how)
        if out is not None and "interface" in out:
            out["interface"] = record.interface
        return out

    monkeypatch.setattr(anonymize, "public_record", forgetful)
    log = tmp_path / "walk.jsonl"
    rows = [scan(2) | {"interface": 'lab "radio"'}, scan(6) | {"interface": 'lab "radio"'}]
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    dataset.create(log, tmp_path / "raw")
    left = dataset.export(tmp_path / "raw", tmp_path / "public", b"k" * 32)
    assert left == (('lab "radio"', 2),)
    assert (tmp_path / "public" / "outing.jsonl").read_text().count('lab \\"radio\\"') == 2


@pytest.mark.parametrize("version", [None, "1.0.9", "1.0.10", "01.0.11", "1.0", "3.2.bad"])
def test_refuse_reuse_and_downgrades(walk, tmp_path, version):
    out = tmp_path / "v1"
    dataset.create(walk[0], out, version="1.0.10")
    with pytest.raises(ValueError):
        dataset.create(out, tmp_path / "next", version=version)
    assert not (tmp_path / "next").exists()


@pytest.mark.parametrize("with_notebook", [True, False])
def test_export_is_a_new_dataset_built_only_from_approved_fields(walk, tmp_path, with_notebook):
    log, book, gps = walk
    raw, public = tmp_path / "raw", tmp_path / "public"
    dataset.create(
        log,
        raw,
        notebook=book if with_notebook else None,
        gps=gps,
        dataset_id="private-project",
        build=with_notebook,
    )
    key = tmp_path / "key"
    assert command("--dataset-export", raw, "--key-file", key, "--out", public) == 0
    exported = dataset.verify(public)
    assert exported["privacy"]["pseudonymized"]
    assert exported["captures"][0]["enodia_version"] == "0.8.1"
    assert exported["summary"]["gps_fixes"] == 0
    assert exported["summary"]["start"].startswith("1970")
    names = {"manifest.json", "README.md", "outing.jsonl"}
    if with_notebook:
        names.add("notebook.txt")
    assert {file.name for file in public.iterdir()} == names
    text = "".join(file.read_text() for file in public.iterdir())
    for withheld in (
        "2026-09-02",
        "Library",
        "Museum",
        "-34.912",
        "private-",
        "lab-radio",
        "00:11:22:33:44:55",
        key.read_bytes().hex(),
        dataset.info(raw)["manifest_sha256"],
    ):
        assert withheld not in text
    other = tmp_path / "other"
    assert (
        command(
            "--dataset-export",
            raw,
            "--key-file",
            key,
            "--keep-places",
            "--keep-time",
            "--out",
            other,
        )
        == 0
    )
    assert "2026-09-02" in (other / "outing.jsonl").read_text()
    if with_notebook:
        assert "Library" in (other / "notebook.txt").read_text()
    a, b = [read_log(path / "outing.jsonl")[0] for path in (public, other)]
    assert a.networks[0].bssid == b.networks[0].bssid


# A card as a recording describes it (`provenance.radios`), under the name its scans have.
RADIO = {
    "interface": "lab-radio",
    "bus": "pci",
    "id": "1234:5678",
    "subsystem_id": "zz99:yy88",
    "revision": "20",
    "driver": "iwlwifi",
    "driver_version": None,
    "firmware": "fw-7",
    "antennas": {"available_tx": 3, "available_rx": 3, "tx": 3, "rx": 1},
    "daemon": "iwd",
    "takes_frequencies": False,
}


def described(log):
    """The log of the walk, saying what it was made with and what a scan of it asked for."""
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    rows[0]["capture"] |= {
        "git_commit": "c" * 40,
        "radios": [RADIO | {"later": "what a later Enodia says of a card"}],
        "equipment": "private-antenna",
        "walker": "private-name",
    }
    rows[1] |= {"asked": [2412], "swept": [2412, 5180], "took_ms": 4321}
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return log


def test_what_a_walk_was_made_with_is_in_its_manifest_and_out_of_what_is_shared(walk, tmp_path):
    # The manifest has each card as the log describes it, by the fields it knows, and what
    # the owner said of the equipment. The packaged log is the log as it was. What is made
    # to share has none of it, unless it is asked to: not the cards, not what was said of
    # them, and not what each scan asked for and took.
    log = described(walk[0])
    raw, public = tmp_path / "raw", tmp_path / "public"
    dataset.create(log, raw, dataset_id="private-project")
    made = dataset.verify(raw)
    (capture,) = made["captures"]
    assert capture["wifi_cards"] == ["private-model"]
    assert capture["radios"] == [RADIO] and capture["equipment"] == "private-antenna"
    assert made["schema_version"] == 2 and made["privacy"]["equipment_kept"] is True
    page = (raw / "README.md").read_text()
    assert "private-model" not in page and "private-antenna" not in page
    # Who walked is in the log as it was, and not in the manifest, which has no place for it.
    assert "walker" not in capture and "private-name" not in (raw / "manifest.json").read_text()
    assert (raw / "outing.jsonl").read_bytes() == log.read_bytes()
    assert read_log(raw / "outing.jsonl")[1].took_ms == 4321
    assert command("--dataset-export", raw, "--key-file", tmp_path / "key", "--out", public) == 0
    shared = dataset.verify(public)
    assert shared["privacy"]["equipment_kept"] is False
    (capture,) = shared["captures"]
    assert {key for key, said in capture.items() if said is not None} == {
        "first_scan",
        "enodia_version",
        "ifpeek_version",
        "sweep",
    }
    # Words that no digest and no pseudonym can hold by chance, and then the scans themselves.
    text = "".join(file.read_text() for file in public.iterdir())
    for withheld in ("private-", "fw-7", "zz99", '"asked"', "took_ms", "c" * 40):
        assert withheld not in text
    # A frequency is four digits that a digest does hold, once in some 200 times that this is run.
    assert not re.search(r"\b5180\b", text)
    scans = read_log(public / "outing.jsonl")
    assert [(one.capture, one.asked, one.took_ms) for one in scans] == [(None, None, None)] * 3


@pytest.mark.parametrize("with_notebook", [True, False])
def test_what_a_walk_was_made_with_goes_out_when_it_is_asked_to(
    walk, tmp_path, capsys, with_notebook
):
    # With --keep-equipment the instrument goes out with the readings: in the first scan
    # of the log, and from there in the manifest. Each card is under the name its scans
    # have, which is a pseudonym. No commit, and nothing this does not know of a card.
    log = described(walk[0])
    raw, public = tmp_path / "raw", tmp_path / "public"
    dataset.create(log, raw, notebook=walk[1] if with_notebook else None)
    key = tmp_path / "key"
    done = command("--dataset-export", raw, "--key-file", key, "--keep-equipment", "--out", public)
    assert done == 0
    assert "--keep-equipment left what the walk was made with" in capsys.readouterr().out
    shared = dataset.verify(public)
    assert shared["privacy"]["equipment_kept"] is True
    page = (public / "README.md").read_text()
    assert "The log and the manifest describe the equipment the walk was made with." in page
    assert "private-" not in page and "fw-7" not in page
    first, second, _ = read_log(public / "outing.jsonl")
    (capture,) = shared["captures"]
    assert first.interface.startswith("radio-")
    assert capture["radios"] == [RADIO | {"interface": first.interface}]
    assert (capture["equipment"], capture["os"]) == ("private-antenna", "private-os")
    assert (capture["enodia_version"], capture["git_commit"]) == ("0.8.1", None)
    assert (capture["sweep"], capture["requested_interval_s"]) == ("busy", 1)
    mine = {key: said for key, said in capture.items() if not key.startswith(("first", "git"))}
    assert first.capture == mine and second.capture is None
    # Every channel the scan swept, the one nobody was heard on with them.
    assert (second.asked, second.swept, second.took_ms) == ({2412}, {2412, 5180}, 4321)
    text = "".join(file.read_text() for file in public.iterdir())
    for withheld in ("lab-radio", "later", "c" * 40, "00:11:22:33:44:55", "2026-09-02", "-name"):
        assert withheld not in text


def test_a_dataset_of_the_first_layout_is_read_and_its_revision_is_of_the_second(walk, tmp_path):
    # A manifest written before the cards were in it has neither them nor what was said of
    # the equipment. It verifies as it is, and a revision of it is in the layout of now:
    # with what the log says, where it does, and with what the parent had where it does not.
    def as_first(manifest):
        manifest["schema_version"] = 1
        for run in manifest["captures"]:
            del run["radios"], run["equipment"]
        del manifest["privacy"]["equipment_kept"]

    old = tmp_path / "old"
    dataset.create(described(walk[0]), old)
    forged(old, as_first)
    parent = dataset.verify(old)
    assert parent["schema_version"] == 1 and "radios" not in parent["captures"][0]
    dataset.create(old, tmp_path / "new", version="1.1.0")
    revised = dataset.verify(tmp_path / "new")
    assert revised["schema_version"] == 2
    assert revised["parent_sha256"] == parent["manifest_sha256"]
    assert revised["captures"][0]["radios"] == [RADIO]
    assert revised["privacy"]["equipment_kept"] is True
    dataset.export(old, tmp_path / "public", b"k" * 32)
    assert dataset.verify(tmp_path / "public")["schema_version"] == 2

    # A log that says nothing of what recorded it, and a manifest that somebody wrote that in.
    silent = tmp_path / "silent.jsonl"
    silent.write_text("".join(json.dumps(scan(second)) + "\n" for second in (2, 6)))
    dataset.create(silent, tmp_path / "bare")

    def by_hand(manifest):
        as_first(manifest)
        manifest["captures"][0]["sweep"] = "busy"
        manifest["privacy"]["pseudonymized"] = True

    forged(tmp_path / "bare", by_hand)
    dataset.create(tmp_path / "bare", tmp_path / "kept", version="2.0.0")
    kept = dataset.verify(tmp_path / "kept")
    (capture,) = kept["captures"]
    assert (capture["sweep"], capture["radios"], capture["equipment"]) == ("busy", None, None)
    assert kept["privacy"]["equipment_kept"] is False


@pytest.mark.parametrize(
    "radios",
    ["wlan0", ["wlan0"], [{"interface": "wlan0"}], [RADIO | {"firmware": 7}]],
)
def test_a_log_that_describes_no_card_as_one_is_described_is_not_packaged(walk, tmp_path, radios):
    log = described(walk[0])
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    rows[0]["capture"]["radios"] = radios
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    # A card that says less than there is to say of one is described with the rest unknown.
    if radios == [{"interface": "wlan0"}]:
        dataset.create(log, tmp_path / "out")
        (card,) = dataset.verify(tmp_path / "out")["captures"][0]["radios"]
        assert card == dict.fromkeys(RADIO) | {"interface": "wlan0"}
        return
    with pytest.raises(ValueError, match="invalid Wi-Fi card description"):
        dataset.create(log, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_what_a_run_said_stays_in_the_log_and_out_of_what_is_shared(walk, tmp_path):
    # The log of a run that was followed is packaged as it is, with how the run went about
    # its answers and what it said after each scan. What is made to share has the scans.
    log, _, _ = walk
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    here = {"from": "private-corner", "to": "private-square", "fraction": 0.5, "score": 0.7}
    rows[0] |= {"cycle": 1, "ways": {"map": {"file": "private-map.jsonl"}, "travel": "foot"}}
    said = {"found": here, "shown": here}
    answer = {"time": rows[0]["time"], "event": "answer", "outing": "private-run", "cycle": 1}
    rows.insert(1, {**answer, "said": said})
    log.write_text("".join(json.dumps(row) + "\n" for row in rows))
    raw, public = tmp_path / "raw", tmp_path / "public"
    dataset.create(log, raw, dataset_id="private-project")
    assert dataset.verify(raw)["captures"]
    assert (raw / "outing.jsonl").read_bytes() == log.read_bytes()
    first, told, *_ = read_log(raw / "outing.jsonl")
    assert first.ways["map"] == {"file": "private-map.jsonl"} and told.said == said
    assert command("--dataset-export", raw, "--key-file", tmp_path / "key", "--out", public) == 0
    dataset.verify(public)
    text = "".join(file.read_text() for file in public.iterdir())
    for withheld in ("private-", "answer", '"ways"', '"said"', '"found"', '"shown"'):
        assert withheld not in text
    assert [one.event for one in read_log(public / "outing.jsonl")] == ["scan"] * 3


@pytest.mark.parametrize("damage", ["alter", "delete", "extra", "metadata", "symlink", "schema"])
def test_verification_is_fail_closed(walk, tmp_path, damage):
    path = tmp_path / "new"
    dataset.create(walk[0], path)
    data = dataset.verify(path)
    log = path / "outing.jsonl"
    if damage == "alter":
        log.write_text(log.read_text().replace("private-run", "PRIVATE-RUN"))
    elif damage == "extra":
        (path / "private.key").write_text("bad")
    elif damage == "metadata":
        data["dataset_version"] = "4.0.1"
        (path / "manifest.json").write_text(json.dumps(data))
    elif damage == "schema":
        data["schema_version"] = 10
        (path / "manifest.json").write_text(json.dumps(data))
    else:
        log.unlink()
        if damage == "symlink":
            log.symlink_to(walk[0])
    assert command("--dataset-verify", path) == 1
    with pytest.raises(ValueError):
        dataset.export(path, tmp_path / "public", b"a" * 32)
    assert not (tmp_path / "public").exists()


def test_forged_inventory_never_resolves_outside_the_dataset(walk, tmp_path):
    path = tmp_path / "new"
    dataset.create(walk[0], path)
    data = dataset.verify(path)
    data["files"]["../private-walk.jsonl"] = data["files"].pop("outing.jsonl")
    data["manifest_sha256"] = dataset._seal(data)
    (path / "manifest.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="invalid dataset member"):
        dataset.verify(path)


def test_failed_creation_or_interruption_cannot_replace_anything(walk, tmp_path, monkeypatch):
    dst = tmp_path / "empty"
    dst.mkdir()
    with pytest.raises(ValueError, match="already exists"):
        dataset.create(walk[0], dst)
    assert not list(dst.iterdir())
    dst.rmdir()

    def fail(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(dataset, "_finish", fail)
    with pytest.raises(OSError):
        dataset.create(walk[0], dst)
    assert not dst.exists() and not list(tmp_path.glob(".enodia-*"))


def test_bad_inputs_leave_no_package(walk, tmp_path):
    log, book, gps = walk
    out = tmp_path / "bad"
    assert command("--dataset-create", log, "--dataset-build", "--out", out) == 1
    assert command("--dataset-create", log, "--dataset-id", "../../etc", "--out", out) == 1
    gps.write_text(gps.read_text().replace("2026-09-02", "2026-09-01"))
    assert command("--dataset-create", log, book, "--gps", gps, "--out", out) == 1
    log.write_text(log.read_text() + '{"event":"scan"')
    assert command("--dataset-create", log, "--out", out) == 1
    assert not out.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--dataset-id", "test"],
        ["--dataset-create", "a"],
        ["--dataset-create", "a", "b", "c", "--out", "d"],
        ["--dataset-info", "d", "--preflight"],
        ["--dataset-build"],
        ["--dataset-export", "a", "--out", "b", "--ssid", "keep"],
        ["--dataset-list", "--dataset-info", "a"],
    ],
)
def test_misplaced_options_cannot_start_the_radio(options):
    with pytest.raises(SystemExit) as caught:
        command(*options)
    assert caught.value.code == 2


@pytest.mark.parametrize(
    ("folder", "identity", "scans", "aps", "crossings", "marks", "gps"),
    [
        ("dolores", "20260922", 530, 652, 39, 39, 0),
        ("dolores_busy", "20261203", 2575, 719, 39, 39, 0),
        ("dolores_gps", "20261223", 1783, 781, 51, 0, 1702),
    ],
)
def test_dolores_is_a_readable_verified_dataset(
    folder, identity, scans, aps, crossings, marks, gps
):
    data = dataset.verify(SAMPLES / folder)
    assert data["dataset_id"] == f"dolores-{identity}-01"
    assert data["schema_version"] == 2
    # A walk from before a log said what it was made with, and so one that cannot say.
    assert data["captures"][0]["enodia_version"] is None
    assert data["captures"][0]["radios"] is None and not data["privacy"]["equipment_kept"]
    assert data["processing"]["enodia_version"] is None
    assert data["privacy"]["pseudonym_group"] == "dolores"
    stats = data["summary"]
    assert stats["scans"] == scans and stats["access_points"] == aps
    assert (stats["crossings"], stats["button_marks"], stats["gps_fixes"]) == (
        crossings,
        marks,
        gps,
    )
    assert data["notebook_source"] == ("gps" if gps else "button")
    assert (
        data["processing"]["streets_sha256"]
        == (dataset.info(SAMPLES / "dolores")["files"]["dolores-streets.jsonl"]["sha256"])
    )


def test_default_listing_includes_both_examples_and_local_revisions(
    monkeypatch, tmp_path, walk, capsys
):
    monkeypatch.chdir(tmp_path)
    dataset.create(walk[0], Path("datasets/private"), dataset_id="route-1")
    dataset.create(walk[0], Path("samples/example"), dataset_id="route-2")
    assert command("--dataset-list") == 0
    output = capsys.readouterr().out
    assert "route-1" in output and "route-2" in output
    assert "CAPTURE" in output and "PROCESSING" in output
    Path("samples/example/manifest.json").write_text("broken")
    assert command("--dataset-list") == 1
    assert "example" in capsys.readouterr().err


def test_git_is_optional_and_inspects_only_the_code_checkout(monkeypatch, tmp_path):
    monkeypatch.setattr(provenance, "ROOT", tmp_path)
    assert provenance._revision() == (None, None)
    (tmp_path / ".git").mkdir()
    (tmp_path / "pyproject.toml").touch()
    monkeypatch.setenv("GIT_DIR", "wrong")

    def fake_git(command, **options):
        assert "GIT_DIR" not in options["env"]
        assert options["cwd"] == tmp_path
        return "a" * 40 if "rev-parse" in command else " M enodia/cli.py"

    monkeypatch.setattr(provenance.subprocess, "check_output", fake_git)
    assert provenance._revision() == ("a" * 40, True)

    def no_git(command, **options):
        raise FileNotFoundError("git")

    monkeypatch.setattr(provenance.subprocess, "check_output", no_git)
    assert provenance._revision() == (None, None)


def test_pseudonyms_never_carry_private_notes_from_a_forged_manifest(tmp_path, walk):
    path = tmp_path / "input"
    dataset.create(walk[0], path, notebook=walk[1])
    data = dataset.info(path)
    data["notebook_source"] = "do not forward this"
    data["manifest_sha256"] = dataset._seal(data)
    (path / "manifest.json").write_text(json.dumps(data))
    with pytest.raises(ValueError, match="notebook provenance"):
        dataset.export(path, tmp_path / "public", b"k" * 32)
    assert not (tmp_path / "public").exists()


def test_a_flag_that_does_not_apply_is_named_as_it_was_typed(capsys):
    # `--no-fresh` is kept as `fresh`, and there is no `--fresh` to look for.
    with pytest.raises(SystemExit):
        command("--dataset-list", "--no-fresh")
    assert "error: --no-fresh does not apply" in capsys.readouterr().err


@pytest.mark.parametrize("with_notebook", [True, False])
def test_a_neighbour_named_like_a_word_of_the_log_does_not_stop_an_export(
    walk, tmp_path, capsys, with_notebook
):
    # The two letters of a network called `an` are in every "scan". Refused for
    # that, a real walk of 28 minutes past two such networks could not go out.
    log, book, _ = walk
    row = scan(9)
    row["networks"].append({"ssid": "an", "bssid": "00:11:22:33:44:66", "signal_dbm": -60})
    with log.open("a") as more:
        more.write(json.dumps(row) + "\n")
    raw, public = tmp_path / "raw", tmp_path / "public"
    dataset.create(log, raw, notebook=book if with_notebook else None)
    assert command("--dataset-export", raw, "--key-file", tmp_path / "key", "--out", public) == 0
    said = capsys.readouterr().out
    assert "Look at 1 name that went into the export" in said and "'an', 4 times" in said
    assert dataset.verify(public)["summary"]["access_points"] == 2


def forged(path, change):
    """A manifest changed and sealed again, which whoever can write it can do."""
    data = json.loads((path / "manifest.json").read_text())
    change(data)
    data["manifest_sha256"] = dataset._seal(data)
    (path / "manifest.json").write_text(json.dumps(data))


@pytest.mark.parametrize(
    ("said", "change"),
    [
        ("missing dataset inventory", lambda m: m.update(files={})),
        ("invalid role", lambda m: m["files"]["outing.jsonl"].update(role="readme")),
        ("invalid file metadata", lambda m: m["files"]["outing.jsonl"].update(bytes=-1)),
        ("missing scan log", lambda m: m["files"]["outing.jsonl"].update(role="report")),
        ("more than one log", lambda m: m["files"].update(b=m["files"]["outing.jsonl"])),
        ("invalid Git revision", lambda m: m.update(source_commit="main")),
        ("invalid parent digest", lambda m: m.update(parent_sha256="first")),
        ("invalid dataset summary", lambda m: m.update(summary={})),
        ("missing capture provenance", lambda m: m.update(captures=[])),
        ("unordered capture boundaries", lambda m: m.update(captures=m["captures"] * 2)),
        ("invalid capture settings", lambda m: m["captures"][0].pop("os")),
        ("invalid capture boundary", lambda m: m["captures"][0].update(first_scan=0)),
        ("unknown channel sweep", lambda m: m["captures"][0].update(sweep="some")),
        ("invalid kernel", lambda m: m["captures"][0].update(kernel=7)),
        ("invalid Wi-Fi card list", lambda m: m["captures"][0].update(wifi_cards="one")),
        ("invalid scan interval", lambda m: m["captures"][0].update(requested_interval_s="1")),
        ("invalid fresh-scan setting", lambda m: m["captures"][0].update(fresh=1)),
        ("invalid Wi-Fi card description", lambda m: m["captures"][0].update(radios="one")),
        ("invalid Wi-Fi card description", lambda m: m["captures"][0].update(radios=[{}])),
        (
            "invalid Wi-Fi card description",
            lambda m: m["captures"][0].update(radios=[RADIO | {"takes_frequencies": "no"}]),
        ),
        (
            "invalid antenna description",
            lambda m: m["captures"][0].update(radios=[RADIO | {"antennas": {"tx": 1}}]),
        ),
        (
            "invalid antenna description",
            lambda m: m["captures"][0].update(
                radios=[RADIO | {"antennas": dict.fromkeys(RADIO["antennas"], True)}]
            ),
        ),
        ("invalid equipment note", lambda m: m["captures"][0].update(equipment=7)),
        ("invalid capture settings", lambda m: m["captures"][0].pop("radios")),
        ("invalid privacy settings", lambda m: m["privacy"].pop("equipment_kept")),
        ("invalid enodia_version", lambda m: m["captures"][0].update(enodia_version="new")),
        ("invalid Git working tree", lambda m: m["captures"][0].update(git_dirty=1)),
        ("invalid privacy settings", lambda m: m.update(privacy={})),
        ("missing processing provenance", lambda m: m.update(processing={})),
        ("invalid processing operation", lambda m: m["processing"].update(operation="magic")),
        ("summary does not match", lambda m: m["summary"].update(scans=4)),
        ("does not match the log", lambda m: m["captures"][0].update(sweep="all")),
    ],
)
def test_a_manifest_that_cannot_be_right_is_refused_even_well_sealed(
    walk, tmp_path, capsys, said, change
):
    path = tmp_path / "new"
    dataset.create(walk[0], path)
    assert command("--dataset-verify", path) == 0
    assert "OK outing-" in capsys.readouterr().out
    forged(path, change)
    assert command("--dataset-verify", path) == 1
    assert said in capsys.readouterr().err


def test_a_key_twice_in_a_manifest_and_a_second_outing_in_its_log_are_refused(walk, tmp_path):
    path = tmp_path / "new"
    dataset.create(walk[0], path)
    log, manifest = path / "outing.jsonl", path / "manifest.json"
    with log.open("a") as more:
        more.write(json.dumps(scan(9, "second")) + "\n")
    forged(path, lambda m: m["files"].update({log.name: dataset._stamp(log, "log")}))
    with pytest.raises(ValueError, match="exactly one outing"):
        dataset.verify(path)
    manifest.write_text('{"schema_version": 1, ' + manifest.read_text().lstrip("{"))
    with pytest.raises(ValueError, match="duplicate key"):
        dataset.info(path)


def test_a_manifest_nested_deeper_than_is_read_is_no_dataset(walk, tmp_path, capsys):
    # A dataset is somebody else's to make. Python stops reading JSON at some depth with
    # an error that is no ValueError, and a manifest of brackets was a traceback to
    # whoever only asked what the dataset was.
    path = tmp_path / "new"
    dataset.create(walk[0], path)
    manifest = path / "manifest.json"
    deep = "[" * 200_000 + "]" * 200_000
    manifest.write_text(f'{{"deep": {deep}, ' + manifest.read_text().lstrip("{"))
    with pytest.raises(ValueError, match="nested more than 100 deep"):
        dataset.info(path)
    for flag in ("--dataset-info", "--dataset-verify"):
        assert command(flag, path) == 1
        assert "nested more than 100 deep" in capsys.readouterr().err


def test_nothing_is_put_inside_a_dataset_nor_renames_it(walk, tmp_path):
    first = tmp_path / "one"
    dataset.create(walk[0], first)
    with pytest.raises(ValueError, match="outside its parent"):
        dataset.create(first, first / "two", version="1.1.0")
    with pytest.raises(ValueError, match="outside the source"):
        dataset.export(first, first / "public", b"k" * 32)
    inside = first / "key"
    assert command("--dataset-export", first, "--key-file", inside, "--out", tmp_path / "p") == 1
    for given in ({"dataset_id": "other"}, {"outing": "private-run"}):
        with pytest.raises(ValueError, match="keeps its parent's ID"):
            dataset.create(first, tmp_path / "two", version="1.1.0", **given)
    assert dataset.verify(first)["dataset_version"] == "1.0.0"


def test_what_cannot_be_packaged_says_why_and_leaves_nothing(walk, tmp_path, monkeypatch, capsys):
    log, book, _ = walk
    out = tmp_path / "out"
    assert command("--dataset-create", tmp_path / "nowhere.jsonl", "--out", out) == 1
    assert "expected a regular log file" in capsys.readouterr().err
    idle = tmp_path / "idle.jsonl"
    idle.write_text(json.dumps({**scan(2), "event": "new"}) + "\n")
    assert command("--dataset-create", idle, "--out", out) == 1
    assert "no scans" in capsys.readouterr().err
    book.write_text(book.read_text().replace("04:00", "05:00"))
    assert command("--dataset-create", log, book, "--dataset-build", "--out", out) == 1
    assert "no scans between crossings" in capsys.readouterr().err

    def fail(self, target):
        raise OSError("no space left")

    monkeypatch.setattr(Path, "replace", fail)
    assert command("--dataset-create", log, "--out", out) == 1
    assert "no space left" in capsys.readouterr().err
    assert not out.exists() and not list(tmp_path.glob(".enodia-*"))


def test_a_listing_takes_one_dataset_and_refuses_a_file(walk, tmp_path, capsys):
    dataset.create(walk[0], tmp_path / "one", dataset_id="route-1")
    assert command("--dataset-list", tmp_path / "one") == 0
    assert "route-1" in capsys.readouterr().out
    assert command("--dataset-list", walk[0]) == 1
    assert "expected a directory" in capsys.readouterr().err
    assert command("--dataset-verify", tmp_path) == 1
    assert "expected a dataset directory" in capsys.readouterr().err


@as_root
def test_a_folder_that_cannot_be_looked_into_does_not_stop_a_listing(walk, tmp_path, capsys):
    # There is always one in /tmp, and up to Python 3.13 nothing after it was listed.
    shut = tmp_path / "a"
    dataset.create(walk[0], shut / "one")
    dataset.create(walk[0], tmp_path / "z", dataset_id="route-1")
    assert len(Datasets([shut]).found) == 1
    shut.chmod(0)
    try:
        assert command("--dataset-list", tmp_path) == 0
        assert "route-1" in capsys.readouterr().out
        assert [one.dataset for one in Datasets([tmp_path]).found] == ["route-1"]
        assert Datasets([shut]).found == []  # and to look in that one alone is no error
    finally:
        shut.chmod(0o700)


# --- Whose a file is -----------------------------------------------------------


@pytest.fixture
def shelves(walk, tmp_path):
    """Puts a dataset of that walk in a folder, under a name."""

    def put(folder, name, **said):
        dataset.create(walk[0], tmp_path / folder, dataset_id=name, **said)
        return tmp_path / folder

    return put


def at_hand(*folders):
    return [one.dataset for one in Datasets(folders).found]


def test_the_datasets_at_hand_are_looked_for_where_they_are_listed(shelves, tmp_path, monkeypatch):
    for folder in ("here/z", "here/datasets/b", "here/samples/a", "here/samples/deep/er"):
        shelves(folder, Path(folder).name)
    here = tmp_path / "here"
    monkeypatch.chdir(here)
    (here / "linked").symlink_to(shelves("away/other", "other"))
    assert at_hand(here) == ["z", "b", "a"] == at_hand(".", here, here / "samples")
    assert Datasets([here]).wrong == {}  # that a link leads to one is nothing wrong with it
    assert at_hand(here / "samples" / "deep", tmp_path / "away") == ["er", "other"]
    # Where one is asked for that is a dataset, so are the ones beside it, since that is where its
    # other versions are.
    assert at_hand(here / "samples" / "a") == ["a"]
    shelves("here/samples/c", "c")
    assert at_hand(here / "samples" / "a") == ["a", "c"]
    assert at_hand() == []
    with pytest.raises(ValueError, match="nowhere: expected a directory"):
        at_hand(tmp_path / "nowhere")


def test_a_shelf_that_is_a_dataset_is_told_once_and_one_that_is_a_link_is_not(
    shelves, tmp_path, monkeypatch, capsys
):
    here = shelves("here/datasets", "only").parent
    (here / "samples").symlink_to(shelves("away/other", "other").parent)
    monkeypatch.chdir(here)
    assert command("--dataset-list") == 0
    out, err = capsys.readouterr()
    assert [row.split("\t")[0] for row in out.splitlines()] == ["DATASET", "only"] and err == ""
    assert at_hand(here) == ["only"]


def test_what_is_no_dataset_is_told_only_if_it_was_meant_for_one(
    shelves, walk, tmp_path, monkeypatch, no_pipe_is_opened
):
    # Many programs have a manifest.json, and that it is none of these is no news.
    shelves("good", "good")
    for name, said in (
        ("page", '{"name": "a page", "icons": []}'),
        ("versioned", '{"schema_version": 2, "files": {}}'),
        ("torn", '{"schema_version": 2, "dataset_id": "to'),
        ("later", '{"schema_version": 99, "dataset_id": "later"}'),
        ("empty", ""),
    ):
        (tmp_path / name).mkdir()
        (tmp_path / name / "manifest.json").write_text(said)
    for name in ("pipe", "folder"):
        (tmp_path / name).mkdir()
    os.mkfifo(tmp_path / "pipe" / "manifest.json")
    (tmp_path / "folder" / "manifest.json").mkdir()
    found = Datasets([tmp_path])
    assert [one.dataset for one in found.found] == ["good"]
    assert {path.parent.name for path in found.wrong} == {"later", "torn"}
    assert found.wrong[tmp_path / "later" / "manifest.json"] == (
        "unsupported dataset schema. So nothing is said to be of that dataset"
    )
    # One that is longer than that of any walk is not read to find that out.
    monkeypatch.setattr(dataset, "LONGEST_MANIFEST", 40)
    found = Datasets([tmp_path])
    assert found.found == [] and list(found.wrong) == [tmp_path / "torn" / "manifest.json"]


@as_root
def test_nothing_is_said_of_a_manifest_that_cannot_be_read(shelves, tmp_path):
    # Whether it was that of a dataset is in it, and nobody here can tell.
    (shelves("one", "one") / "manifest.json").chmod(0)
    shelves("two", "two")
    found = Datasets([tmp_path])
    assert [one.dataset for one in found.found] == ["two"] and found.wrong == {}


def test_a_file_is_known_by_its_digest_and_read_before_it_is_gone_by(shelves, walk, tmp_path):
    one, two = shelves("a", "one", notebook=walk[1]), shelves("b", "two")
    digests = {name: item["sha256"] for name, item in dataset.info(one)["files"].items()}
    found = Datasets([tmp_path])
    assert [each.file_of(digests["outing.jsonl"]) for each in found.found] == [
        one / "outing.jsonl",
        two / "outing.jsonl",
    ]
    assert [each.has_a("notebook") for each in found.found] == [True, False]
    assert found.found[1].file_of(digests["notebook.txt"]) is None is found.found[0].file_of(None)
    assert found.holding(digests["outing.jsonl"]) == one / "outing.jsonl" and found.wrong == {}
    assert found.holding("0" * 64) is None is found.holding(None)
    # One that is not there as its manifest says is passed over for a copy that is, and told.
    with (one / "outing.jsonl").open("a") as log:
        log.write("\n")
    assert found.holding(digests["outing.jsonl"]) == two / "outing.jsonl"
    (two / "outing.jsonl").rename(tmp_path / "moved.jsonl")
    (two / "outing.jsonl").symlink_to(tmp_path / "moved.jsonl")
    assert found.holding(digests["outing.jsonl"]) is None
    assert found.wrong == dict.fromkeys(
        (one / "outing.jsonl", two / "outing.jsonl"),
        "not the file that the manifest beside it says",
    )


def test_an_ifpeek_that_was_not_installed_as_a_package_has_no_version(monkeypatch):
    def missing(name):
        raise provenance.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(provenance.metadata, "version", missing)
    assert provenance.software()["ifpeek_version"] is None


def test_a_change_to_a_sample_needs_its_version_raised_and_nothing_else(
    walk, tmp_path, monkeypatch
):
    # Every measurement added to a sample changes its folder, and its manifest
    # covers the whole of it.
    monkeypatch.syspath_prepend(str(SAMPLES))
    script = importlib.import_module("migrate_dolores")
    monkeypatch.setattr(script, "HERE", tmp_path)
    (tmp_path / "dolores").mkdir()
    (tmp_path / "dolores" / "dolores-streets.jsonl").touch()
    root = tmp_path / "small"
    root.mkdir()
    walk[0].rename(root / "small-outing.jsonl")
    walk[1].rename(root / "small-notebook.txt")
    (root / "check.py").write_text("print(1)\n")
    (root / "README.md").write_text("# Small\n\nWritten by hand.\n")

    def run(version):
        row = ("small", "20260902", version, "busy", 1, "button", "clock")
        monkeypatch.setattr(script, "OUTINGS", (row,))
        # The sample says nothing of what recorded it, and this log does.
        monkeypatch.setattr(dataset, "verify", dataset.info)
        script.migrate()
        return dataset.info(root), (root / "README.md").read_text()

    first, page = run("1.0.0")
    assert first["parent_sha256"] is None and first["files"]["check.py"]["role"] == "script"
    assert page.startswith("# Small\n\n## Dataset `dolores-20260902-01` · 1.0.0\n")
    assert page.endswith("Written by hand.\n")
    assert run("1.0.0") == (first, page)
    (root / "check.py").write_text("print(2)\n")
    with pytest.raises(ValueError, match=r"changed since 1\.0\.0, raise its version"):
        run("1.0.0")
    second, page = run("1.1.0")
    assert second["parent_sha256"] == first["manifest_sha256"]
    assert page.count("## Dataset") == 1 and "· 1.1.0\n" in page
    assert page.endswith("Written by hand.\n")
    assert run("1.1.0") == (second, page)
    (root / "README.md").write_text("# Small\n\n## Dataset cut short\n")
    with pytest.raises(ValueError, match="incomplete dataset header"):
        run("1.2.0")
