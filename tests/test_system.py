"""Tests for what Enodia reads about the machine. Every root is a temporary directory."""

import errno
import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import as_root

from enodia import system
from enodia.system import (
    asterpipe_log,
    battery,
    data_dir,
    files_named,
    kind_of,
    lid_switch_setting,
    made_whole,
    open_page,
    over_ssh,
    scan_mac_setting,
    session_log_path,
    session_logs,
    written_whole,
)

TZ = timezone(timedelta(hours=-3))


def test_data_dir_follows_xdg_or_falls_back_to_home(tmp_path):
    assert data_dir({"XDG_DATA_HOME": "/somewhere/data"}) == Path("/somewhere/data/enodia")
    assert data_dir({}, home=tmp_path) == tmp_path / ".local" / "share" / "enodia"
    assert (
        data_dir({"XDG_DATA_HOME": ""}, home=tmp_path) == tmp_path / ".local" / "share" / "enodia"
    )


def test_a_fresh_directory_gets_a_new_log_named_by_the_time(tmp_path):
    now = datetime(2026, 9, 14, 17, 45, 3, tzinfo=TZ)
    path, continuing = session_log_path(tmp_path / "logs", now)
    assert (path.name, continuing) == ("2026-09-14T17-45-03.jsonl", False)
    assert (tmp_path / "logs").is_dir()


def test_a_log_written_to_recently_is_this_outing(tmp_path):
    recent = tmp_path / "2026-09-14T17-00-00.jsonl"
    recent.write_text("{}\n")
    now = datetime.now().astimezone()
    os.utime(recent, times=((now - timedelta(minutes=5)).timestamp(),) * 2)
    path, continuing = session_log_path(tmp_path, now, resume=True)
    assert (path, continuing) == (recent, True)


def test_a_log_gone_quiet_belongs_to_a_past_outing(tmp_path):
    old = tmp_path / "2026-09-13T17-00-00.jsonl"
    old.write_text("{}\n")
    now = datetime.now().astimezone()
    os.utime(old, times=((now - timedelta(hours=3)).timestamp(),) * 2)
    path, continuing = session_log_path(tmp_path, now, resume=True)
    assert path != old and not continuing
    assert path.parent == tmp_path and path.suffix == ".jsonl"


def test_the_newest_log_is_the_one_considered(tmp_path):
    now = datetime.now().astimezone()
    older, newer = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    for path, minutes in ((older, 200), (newer, 10)):
        path.write_text("{}\n")
        os.utime(path, times=((now - timedelta(minutes=minutes)).timestamp(),) * 2)
    assert session_log_path(tmp_path, now, resume=True) == (newer, True)


def power_supply(root, **supplies):
    for name, files in supplies.items():
        (root / name).mkdir(parents=True)
        for file, value in files.items():
            (root / name / file).write_text(f"{value}\n")
    return root


def test_battery_reads_the_first_battery(tmp_path):
    root = power_supply(
        tmp_path,
        AC={"type": "Mains", "online": 0},
        BAT0={"type": "Battery", "capacity": 63, "status": "Discharging"},
        BAT1={"type": "Battery", "capacity": 100, "status": "Full"},
    )
    assert battery(root) == (63, "Discharging")


def test_battery_without_one(tmp_path):
    assert battery(power_supply(tmp_path, AC={"type": "Mains"})) is None
    assert battery(tmp_path / "missing") is None


def test_battery_skips_what_it_cannot_read(tmp_path):
    root = power_supply(
        tmp_path,
        BAT0={"type": "Battery", "capacity": "unknown"},
        BAT1={"type": "Battery"},
        BAT2={"type": "Battery", "capacity": 41},
    )
    assert battery(root) == (41, "Unknown")


def test_lid_switch_setting_last_one_wins(tmp_path):
    conf = tmp_path / "logind.conf"
    conf.write_text("[Login]\n#HandleLidSwitch=suspend\nHandleLidSwitch=ignore\n")
    assert lid_switch_setting(conf, ())[0] == "ignore"
    dropins = tmp_path / "logind.conf.d"
    dropins.mkdir()
    (dropins / "10-first.conf").write_text("[Login]\nHandleLidSwitch=hibernate\n")
    (dropins / "20-later.conf").write_text("[Login]\nHandleLidSwitch = lock\n")
    assert lid_switch_setting(conf, (dropins,))[0] == "lock"


def test_lid_switch_setting_unset_or_missing(tmp_path):
    conf = tmp_path / "logind.conf"
    conf.write_text("[Login]\n#HandleLidSwitch=suspend\n")
    assert lid_switch_setting(conf, (tmp_path / "nowhere",))[0] is None
    assert lid_switch_setting(tmp_path / "missing.conf", ())[0] is None


def test_by_default_a_run_is_a_new_outing_even_with_a_recent_log(tmp_path):
    recent = tmp_path / "2026-09-14T17-00-00.jsonl"
    recent.write_text("{}\n")
    now = datetime.now().astimezone()
    os.utime(recent, times=((now - timedelta(minutes=5)).timestamp(),) * 2)
    path, continuing = session_log_path(tmp_path, now)
    assert path != recent and not continuing


def nm_files(root, main=None, etc=None, lib=None):
    """A fake NetworkManager tree: /usr/lib first, the main file, then /etc."""
    paths = {}
    for name, value in (("lib", lib), ("etc", etc)):
        directory = root / name
        directory.mkdir(parents=True, exist_ok=True)
        if value:
            (directory / "50-scan.conf").write_text(
                f"[device]\nwifi.scan-rand-mac-address={value}\n"
            )
        paths[name] = (directory,)
    conf = root / "NetworkManager.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    # One section throughout, so these tests are about which file wins and not
    # about which section did.
    conf.write_text("[device]\n" + (f"wifi.scan-rand-mac-address={main}\n" if main else ""))
    return {
        "nm_conf": conf,
        "nm_before": paths["lib"],
        "nm_after": paths["etc"],
        "nm_intern": root / "intern.conf",
        "iwd_conf": root / "no-hay.conf",
    }


def effective(where):
    """The one value NetworkManager ends up with, or what it disagreed about."""
    return sorted(set(scan_mac_setting(**where).devices.values()))


def test_the_scan_mac_setting_is_read_from_the_daemons(tmp_path):
    found = scan_mac_setting(**nm_files(tmp_path / "a"))
    assert (found.devices, found.iwd, found.unsure) == ({}, None, ())
    assert effective(nm_files(tmp_path / "b", main="no")) == ["no"]


def test_networkmanager_reads_usr_lib_first_and_etc_last(tmp_path):
    # NetworkManager's own order, which is not systemd's: /usr/lib, /run, the
    # main file, /etc, then the file it writes itself, later ones winning.
    assert effective(nm_files(tmp_path / "order", main="yes", etc="no", lib="yes")) == ["no"]
    assert effective(nm_files(tmp_path / "vendor", main="yes", lib="no")) == ["yes"]


def test_a_drop_in_name_that_exists_in_etc_hides_the_one_in_usr_lib_entirely(tmp_path):
    # Not key by key: the whole vendor file is skipped. Reading both and letting
    # the later win looks identical until they set different keys, and then a
    # setting nothing is using gets reported as the machine's.
    where = nm_files(tmp_path / "shadow", lib="no")
    (tmp_path / "shadow" / "etc" / "50-scan.conf").write_text("[main]\ndns=none\n")
    assert effective(where) == []


def test_the_file_networkmanager_writes_itself_wins_last(tmp_path):
    where = nm_files(tmp_path / "intern", main="yes", etc="yes")
    where["nm_intern"].write_text("[device]\nwifi.scan-rand-mac-address=no\n")
    assert effective(where) == ["no"]


def test_two_device_sections_can_disagree_and_both_are_kept(tmp_path):
    # match-device can point them at different cards, and which one your card
    # gets is a question this does not answer. Collapsing them to the last one
    # in the file would invent an answer.
    where = nm_files(tmp_path / "devices")
    where["nm_conf"].write_text(
        "[device-wlan0]\nmatch-device=interface-name:wlan0\nwifi.scan-rand-mac-address=yes\n"
        "[device-wlan1]\nmatch-device=interface-name:wlan1\nwifi.scan-rand-mac-address=no\n"
    )
    assert scan_mac_setting(**where).devices == {"device-wlan0": "yes", "device-wlan1": "no"}


def test_iwd_is_read_from_its_own_file(tmp_path):
    where = nm_files(tmp_path / "iwd")
    where["iwd_conf"].write_text("[General]\nAddressRandomization=network\n")
    found = scan_mac_setting(**where)
    assert (found.devices, found.iwd, found.unsure) == ({}, "network", ())


def test_two_outings_started_in_the_same_second_get_different_files(tmp_path):
    now = datetime(2026, 9, 14, 17, 45, 3, tzinfo=TZ)
    first, _ = session_log_path(tmp_path, now)
    first.write_text("{}\n")
    second, _ = session_log_path(tmp_path, now)
    assert second != first and not second.exists()
    second.write_text("{}\n")
    third, _ = session_log_path(tmp_path, now)
    assert third not in (first, second)


def test_the_administrators_drop_in_beats_the_vendors(tmp_path):
    # systemd collects the drop-ins from every directory keyed by filename, keeps
    # the highest-priority copy of each, and reads what is left sorted by name.
    # Walking the directories one after another lets /usr/lib win, which is
    # backwards and would report that the lid is safe when it is not.
    etc, usr = tmp_path / "etc", tmp_path / "usr"
    etc.mkdir()
    usr.mkdir()
    (etc / "90-local.conf").write_text("[Login]\nHandleLidSwitch=ignore\n")
    (usr / "10-vendor.conf").write_text("[Login]\nHandleLidSwitch=suspend\n")
    main = tmp_path / "logind.conf"
    main.write_text("[Login]\n")
    assert lid_switch_setting(main, (etc, usr))[0] == "ignore"


def test_the_same_filename_in_two_directories_is_read_once_from_the_higher(tmp_path):
    etc, usr = tmp_path / "etc", tmp_path / "usr"
    etc.mkdir()
    usr.mkdir()
    (etc / "50-lid.conf").write_text("[Login]\nHandleLidSwitch=ignore\n")
    (usr / "50-lid.conf").write_text("[Login]\nHandleLidSwitch=suspend\n")
    main = tmp_path / "logind.conf"
    main.write_text("[Login]\n")
    assert lid_switch_setting(main, (etc, usr))[0] == "ignore"


def test_the_setting_only_counts_inside_the_login_section(tmp_path):
    conf = tmp_path / "logind.conf"
    conf.write_text("[Sleep]\nHandleLidSwitch=ignore\n")
    assert lid_switch_setting(conf, ())[0] is None
    conf.write_text("[Sleep]\nHandleLidSwitch=suspend\n[Login]\nHandleLidSwitch=ignore\n")
    assert lid_switch_setting(conf, ())[0] == "ignore"


def test_a_networkmanager_file_disabled_by_dot_config_is_not_read(tmp_path):
    # `[.config] enable=false` makes NetworkManager skip the file whole, so
    # reading it and letting its keys win reports a setting nothing is using.
    where = nm_files(tmp_path / "off", lib="no")
    (tmp_path / "off" / "etc" / "90-later.conf").write_text(
        "[.config]\nenable=false\n\n[device]\nwifi.scan-rand-mac-address=yes\n"
    )
    assert effective(where) == ["no"]

    # enable=true is the default said out loud, and changes nothing.
    (tmp_path / "off" / "etc" / "90-later.conf").write_text(
        "[.config]\nenable=true\n\n[device]\nwifi.scan-rand-mac-address=yes\n"
    )
    assert effective(where) == ["yes"]


def test_a_dot_config_predicate_is_reported_as_unread_and_not_guessed_at(tmp_path):
    # `enable` also takes predicates about the daemon's version and environment.
    # Which way they fall decides whether the file applies at all, and neither
    # is read here.
    where = nm_files(tmp_path / "maybe", lib="no")
    later = tmp_path / "maybe" / "etc" / "90-later.conf"
    later.write_text(
        "[.config]\nenable=nm-version-min:1.2\n\n[device]\nwifi.scan-rand-mac-address=yes\n"
    )
    found = scan_mac_setting(**where)
    assert sorted(set(found.devices.values())) == ["no"]
    assert [path for path, _ in found.unsure] == [later]


def test_the_main_file_cannot_be_disabled_by_dot_config(tmp_path):
    where = nm_files(tmp_path / "main")
    where["nm_conf"].write_text(
        "[.config]\nenable=false\n\n[device]\nwifi.scan-rand-mac-address=no\n"
    )
    assert effective(where) == ["no"]


def test_a_log_that_says_it_was_written_in_the_future_is_not_continued(tmp_path):
    # A clock that moved, or an mtime off another machine. A negative age is
    # under every gap there is, and continuing an outing on that basis puts a
    # new walk into somebody else's file.
    old = tmp_path / "2026-09-14T12-00-00.jsonl"
    old.write_text("{}\n")
    ahead = datetime(2026, 9, 14, 12, tzinfo=TZ).timestamp() + 7200
    os.utime(old, (ahead, ahead))
    path, continuing = session_log_path(tmp_path, datetime(2026, 9, 14, 12, tzinfo=TZ), resume=True)
    assert not continuing and path != old


ROWS = {
    "log": {"time": "2026-09-14T12:00:00-03:00", "event": "scan", "networks": []},
    "gps": {"class": "VERSION", "release": "3.25"},
    "map": {"from": "Alfa", "to": "Bravo", "fraction": 0.5, "networks": []},
    "streets": {"road": "Rivera", "line": [[-34.9, -56.1], [-34.9, -56.2]]},
}


def test_a_file_is_told_by_what_is_in_it_and_not_by_its_name(tmp_path, no_pipe_is_opened):
    # They are all called something.jsonl, and nobody has to call any of them
    # anything in particular.
    file = tmp_path / "algo.jsonl"
    for kind, row in ROWS.items():
        file.write_text(json.dumps(row) + "\n")
        assert kind_of(file) == kind
    # A first line cut short says nothing, nor one that is no report, and the
    # next one does.
    file.write_text('{"time": "2026-09-1\n[1, 2]\n{}\n' + json.dumps(ROWS["gps"]) + "\n")
    assert kind_of(file) == "gps"
    for nothing in ("", "17:45 Rivera y Soca\n", '{"name": "otra cosa"}\n', "5\n", '"event"\n'):
        file.write_text(nothing)
        assert kind_of(file) is None
    file.write_bytes(b"\x1f\x8b\x08\x00\xff\xfe\n")
    assert kind_of(file) is None
    # Nor does a byte that is no text say anything against the line that it is in, or a mark of
    # the encoding before the first of all.
    row = json.dumps(ROWS["log"] | {"ssid": "Caf?"}).encode()
    for written in (row.replace(b"?", b"\xe9"), b"\xef\xbb\xbf" + row):
        file.write_bytes(written + b"\n")
        assert kind_of(file) == "log"
    assert kind_of(tmp_path) is None and kind_of(tmp_path / "no-esta.jsonl") is None
    # A pipe is not opened to find out, since that waits for somebody to write to it.
    os.mkfifo(tmp_path / "tubo.jsonl")
    assert kind_of(tmp_path / "tubo.jsonl") is None
    # Nor does a line of brackets, deeper than any Python reads: telling which file this
    # is used to end there, with every command that asks.
    file.write_text("[" * 200_000 + "\n" + json.dumps(ROWS["streets"]) + "\n")
    assert kind_of(file) == "streets"


def test_carrying_on_never_goes_on_inside_the_log_of_a_gps(tmp_path):
    # A GPS logging in the directory of the outings writes every second, so its
    # file is always the newest there. `--resume` took it for the outing under
    # way, and the rest of the walk went into it.
    walk, now = tmp_path / "2026-09-14T11-45-00.jsonl", datetime(2026, 9, 14, 12, tzinfo=TZ)
    walk.write_text(json.dumps(ROWS["log"]) + "\n")
    os.utime(walk, (now.timestamp() - 60, now.timestamp() - 60))
    for kind in ("gps", "map", "streets"):
        beside = tmp_path / f"{kind}.jsonl"
        beside.write_text(json.dumps(ROWS[kind]) + "\n")
        os.utime(beside, (now.timestamp() - 1, now.timestamp() - 1))
    assert session_logs(tmp_path) == [walk]
    assert session_log_path(tmp_path, now, resume=True) == (walk, True)


def test_where_asterpipe_is_writing_is_told_from_the_directory_it_was_started_in(
    tmp_path, monkeypatch
):
    def writing(status):
        monkeypatch.setattr(system, "asterpipe_status", lambda: status)
        return asterpipe_log()

    assert writing({"pid": 1, "log": "/tmp/gps.jsonl"}) == Path("/tmp/gps.jsonl")
    # It says the name it was given, and this process is where the test can know
    # the directory of.
    monkeypatch.chdir(tmp_path)
    assert writing({"pid": os.getpid(), "log": "gps.jsonl"}) == tmp_path / "gps.jsonl"
    # None running, one that logs nowhere, and one that is gone or not to be asked.
    assert writing(None) is None and writing({}) is None
    assert writing({"pid": os.getpid(), "log": None}) is None
    assert writing({"pid": None, "log": "gps.jsonl"}) is None


def test_over_ssh_is_what_its_server_says(monkeypatch):
    assert not over_ssh()
    monkeypatch.setenv("SSH_CONNECTION", "192.0.2.7 50000 192.0.2.8 22")
    assert over_ssh()


def test_a_page_is_opened_only_where_there_is_a_desktop_to_open_it_on(tmp_path, monkeypatch):
    # Without one, `xdg-open` looks for a browser that runs in the terminal, and
    # over ssh it would have opened it on top of the run.
    started = []

    def popen(command, **kwargs):
        if command[0] != "/usr/bin/xdg-open":
            raise OSError("not a program")
        started.append((command, kwargs["start_new_session"]))

    monkeypatch.setattr(system.subprocess, "Popen", popen)
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.chdir(tmp_path)
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    assert not open_page(Path("vivo.html")) and started == []
    for name in ("DISPLAY", "WAYLAND_DISPLAY"):
        with monkeypatch.context() as here:
            here.setenv(name, ":0")
            assert open_page(Path("-vivo.html"))
    # By its whole path, or one that begins with a dash is taken for an option.
    assert started == [(["/usr/bin/xdg-open", str(tmp_path / "-vivo.html")], True)] * 2
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(system.shutil, "which", lambda name: None)
    assert not open_page(Path("vivo.html"))
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/opt/{name}")
    assert not open_page(Path("vivo.html")) and len(started) == 2


def test_listing_the_logs_of_a_directory_creates_nothing(tmp_path):
    # `session_log_path` needs the same list and makes the directory on its way
    # to it, which is right when an outing is about to be written into it and
    # wrong when something only wants to look.
    missing = tmp_path / "todavia-no"
    assert session_logs(missing) == []
    assert not missing.exists()

    here = tmp_path / "paseos"
    here.mkdir()
    older, newer = here / "a.jsonl", here / "b.jsonl"
    older.write_text("{}\n")
    newer.write_text("{}\n")
    os.utime(older, (1_700_000_000, 1_700_000_000))
    os.utime(newer, (1_700_000_100, 1_700_000_100))
    (here / "libreta.txt").write_text("no es un log\n")
    assert session_logs(here) == [newer, older]  # most recent first

    # A name that matches and cannot be asked when it was written costs itself
    # and not the listing. A link to a log that was moved away is the ordinary
    # way to get one, and answering it by hiding every outing the operator has
    # is a directory with one broken name in it reported as an empty one.
    (here / "roto.jsonl").symlink_to(tmp_path / "se-fue.jsonl")
    assert session_logs(here) == [newer, older]


def test_what_is_no_file_is_no_log_whatever_it_is_called(tmp_path, no_pipe_is_opened):
    # The walk hung before its first word with a pipe among the logs, which opens once somebody
    # writes to it. And one that carried on took a folder, the newest there was, for its log.
    log, now = tmp_path / "2026-09-14T11-45-00.jsonl", datetime(2026, 9, 14, 12, tzinfo=TZ)
    log.write_text(json.dumps(ROWS["log"]) + "\n")
    os.mkfifo(tmp_path / "tubo.jsonl")
    (tmp_path / "carpeta.jsonl").mkdir()
    for one, ago in ((log, 60), (tmp_path / "tubo.jsonl", 2), (tmp_path / "carpeta.jsonl", 1)):
        os.utime(one, (now.timestamp() - ago,) * 2)
    assert session_logs(tmp_path) == [log]
    assert session_log_path(tmp_path, now, resume=True) == (log, True)
    # Those of some other name are not asked for, and those of two are, the ones of each together.
    (tmp_path / "libreta.txt").write_text("17:00 A\n")
    assert files_named(tmp_path, "*.txt", "*.jsonl") == [tmp_path / "libreta.txt", log]
    assert files_named(tmp_path / "no-esta", "*") == []


def beside(file):
    """What there is in the folder of a file apart from it."""
    return sorted(one.name for one in file.parent.iterdir() if one != file)


def test_a_file_written_whole_is_there_once_all_of_it_is(tmp_path):
    file = tmp_path / "tabla.csv"
    with written_whole(file, newline="") as out:
        out.write("ssid,señal\r\n")
        # Beside the name until it is all written, under a name nobody can guess.
        assert not file.exists() and len(beside(file)) == 1
        assert beside(file)[0].startswith(".tabla.csv.") and beside(file)[0].endswith(".part")
        out.write("Casa,-60\r\n")
    assert file.read_bytes() == "ssid,señal\r\nCasa,-60\r\n".encode() and beside(file) == []
    # As any file that is made: the mode is what the umask says, and not the 0600 of a
    # temporary, since this is for another program to open.
    made = tmp_path / "hecho-a-mano"
    made.touch()
    assert stat.S_IMODE(file.stat().st_mode) == stat.S_IMODE(made.stat().st_mode)


def test_what_stops_the_writing_leaves_the_file_from_before(tmp_path):
    # Opened to be written, a file is empty before its first line goes in. A disk that
    # filled half way left one that stops in the middle under the name, and nothing of
    # the one that was there: half a table, which reads like the table of a shorter walk.
    file = tmp_path / "tabla.csv"
    file.write_text("the walk of last week\n")
    file.chmod(0o640)
    with pytest.raises(OSError, match="No space left"), written_whole(file) as out:
        out.write("half of the walk of this w")
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    assert file.read_text() == "the walk of last week\n" and beside(file) == []
    # And one that was not there is not there, with half of it in it.
    new = tmp_path / "otra.csv"
    with pytest.raises(ZeroDivisionError), written_whole(new) as out:
        out.write("half")
        1 / 0  # noqa: B018
    assert not new.exists() and beside(file) == []
    # Written again, it keeps the mode that it had: who may read it is not changed by
    # writing it.
    with written_whole(file) as out:
        out.write("the walk of this week\n")
    assert file.read_text() == "the walk of this week\n"
    assert stat.S_IMODE(file.stat().st_mode) == 0o640 and beside(file) == []


def test_a_disk_that_takes_no_more_at_the_end_leaves_the_file_from_before(tmp_path, monkeypatch):
    # What is written is on the disk before the name is given to it, so what cannot be
    # put there, which some disks say only at the end, is found out while the name still
    # holds the file from before.
    file = tmp_path / "plano.svg"
    file.write_text("<svg>before</svg>")

    def full(descriptor):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(system.os, "fsync", full)
    with pytest.raises(OSError, match="No space left"), written_whole(file) as out:
        out.write("<svg>after</svg>")
    assert file.read_text() == "<svg>before</svg>" and beside(file) == []


def test_through_a_link_and_into_what_is_no_file_it_is_written_in_place(tmp_path):
    # There the name is not the file's own, to move another under: a link would be left
    # pointing at the file from before, and a pipe is what `--csv /dev/stdout` writes to.
    real = tmp_path / "donde" / "mapa.geojson"
    real.parent.mkdir()
    real.write_text("{}")
    link = tmp_path / "mapa.geojson"
    link.symlink_to(real)
    with written_whole(link) as out:
        out.write('{"type": "FeatureCollection"}')
    assert link.is_symlink() and real.read_text() == '{"type": "FeatureCollection"}'
    assert beside(link) == ["donde"] and beside(real) == []
    # A link to a file that is not there yet makes it, where it points, as it always did.
    hanging = tmp_path / "colgado.csv"
    hanging.symlink_to(tmp_path / "donde" / "nuevo.csv")
    with written_whole(hanging) as out:
        out.write("a,b\n")
    assert hanging.is_symlink() and (tmp_path / "donde" / "nuevo.csv").read_text() == "a,b\n"
    pipe = tmp_path / "tubo"
    os.mkfifo(pipe)
    reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
    try:
        with written_whole(pipe) as out:
            out.write("a,b\n")
        assert os.read(reader, 100) == b"a,b\n"
    finally:
        os.close(reader)
    assert stat.S_ISFIFO(pipe.stat().st_mode)
    with written_whole("/dev/null") as out:
        out.write("nothing")
    assert stat.S_ISCHR(os.stat("/dev/null").st_mode)


def test_what_could_not_be_written_before_cannot_be_written_now(tmp_path):
    # Said of the name that was asked for, as it was: a folder that is not there, and a
    # name that is a folder.
    with (
        pytest.raises(FileNotFoundError, match="no-esta/tabla"),
        written_whole(tmp_path / "no-esta" / "tabla.csv"),
    ):
        pass
    with pytest.raises(IsADirectoryError), written_whole(tmp_path):
        pass
    assert list(tmp_path.iterdir()) == []
    # And a name under what is a file and no folder, which cannot even be looked at.
    file = tmp_path / "tabla.csv"
    file.write_text("kept\n")
    with pytest.raises(NotADirectoryError), written_whole(file / "otra.csv"):
        pass
    assert file.read_text() == "kept\n" and beside(file) == []


@as_root
def test_a_file_that_may_not_be_written_is_not_written_by_moving_another_under_its_name(tmp_path):
    # Moving a file under a name asks nothing of the file that was there, only of the
    # folder: one that somebody shut against writing would have been written all the same.
    shut = tmp_path / "tabla.csv"
    shut.write_text("kept\n")
    shut.chmod(0o444)
    with pytest.raises(PermissionError, match="tabla"), written_whole(shut) as out:
        out.write("written over\n")
    assert shut.read_text() == "kept\n" and beside(shut) == []
    # And where the folder takes no new file, a file in it that may be written still is,
    # in place, as it always was.
    folder = tmp_path / "cerrada"
    folder.mkdir()
    inside = folder / "tabla.csv"
    inside.write_text("before\n")
    folder.chmod(0o555)
    try:
        with written_whole(inside) as out:
            out.write("after\n")
        assert inside.read_text() == "after\n" and beside(inside) == []
    finally:
        folder.chmod(0o755)


def test_a_file_with_another_name_or_another_owner_is_written_in_place(tmp_path, monkeypatch):
    # Moving a file under a name leaves behind whatever else the file from before was.
    # Another name that it had goes on holding what it held, and somebody else's file
    # becomes the file of whoever wrote it, which its owner may then not write.
    file, other = tmp_path / "tabla.csv", tmp_path / "otro-nombre.csv"
    file.write_text("before\n")
    os.link(file, other)
    with written_whole(file) as out:
        out.write("after\n")
    assert other.read_text() == "after\n" and file.stat().st_ino == other.stat().st_ino
    other.unlink()
    # With one name and one owner it is another file that ends up under the name.
    was = file.stat().st_ino
    with written_whole(file) as out:
        out.write("moved under\n")
    assert file.stat().st_ino != was and file.read_text() == "moved under\n"
    was, owner = file.stat().st_ino, file.stat().st_uid
    monkeypatch.setattr(os, "geteuid", lambda: owner + 1)
    with written_whole(file) as out:
        out.write("in place\n")
    assert file.stat().st_ino == was and file.read_text() == "in place\n"
    assert beside(file) == []


def test_a_file_that_cannot_be_left_as_it_was_but_for_what_it_says_is_written_in_place(
    tmp_path, monkeypatch
):
    file = tmp_path / "tabla.csv"
    file.write_text("before\n")
    was = file.stat().st_ino

    def refused(descriptor, mode):
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

    monkeypatch.setattr(os, "fchmod", refused)
    with written_whole(file) as out:
        out.write("after\n")
    assert file.stat().st_ino == was and file.read_text() == "after\n" and beside(file) == []


@pytest.mark.skipif(
    not set(os.getgroups()) - {os.getegid()}, reason="this user has one group and no other"
)
def test_a_file_written_again_keeps_the_group_it_had(tmp_path):
    # A table left for the others of a group to read is still theirs to read.
    file = tmp_path / "tabla.csv"
    file.write_text("before\n")
    another = min(set(os.getgroups()) - {os.getegid()})
    os.chown(file, -1, another)
    file.chmod(0o640)
    was = file.stat().st_ino
    with written_whole(file) as out:
        out.write("after\n")
    now = file.stat()
    assert now.st_ino != was and now.st_gid == another and stat.S_IMODE(now.st_mode) == 0o640


def test_a_folder_that_will_not_be_flushed_is_no_failure_to_write_the_file(tmp_path, monkeypatch):
    # The file is whole and under its name by then. Some file systems do not flush a
    # folder at all, and on those every table would have been an error after it was
    # written, where writing it in place had worked.
    file = tmp_path / "tabla.csv"
    real = os.fsync

    def no_folders(descriptor):
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))
        real(descriptor)

    monkeypatch.setattr(os, "fsync", no_folders)
    with written_whole(file) as out:
        out.write("whole\n")
    assert file.read_text() == "whole\n" and beside(file) == []


def test_a_new_file_is_there_whole_or_is_not_there(tmp_path):
    # A notebook is never written over, since somebody may have put it right by hand.
    # One that a disk filling up left half written was the notebook of a shorter walk,
    # and it stayed: the next run found it there and left it alone, as it leaves any.
    file = tmp_path / "libreta.geo.txt"
    with pytest.raises(OSError, match="No space left"), made_whole(file, newline="") as out:
        out.write("17:00:00 Agraciada y Fr")
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    assert list(tmp_path.iterdir()) == []
    with made_whole(file, newline="") as out:
        out.write("17:00:00 Agraciada y Freire\r\n")
    assert file.read_bytes() == b"17:00:00 Agraciada y Freire\r\n" and beside(file) == []


def test_what_a_disk_refuses_at_the_end_leaves_no_new_file(tmp_path, monkeypatch):
    file = tmp_path / "libreta.geo.txt"

    def full(descriptor):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError, match="No space left"), made_whole(file) as out:
        out.write("17:00:00 Agraciada y Freire\n")
    assert list(tmp_path.iterdir()) == []


def test_a_new_file_is_never_made_over_what_is_there(tmp_path):
    there = tmp_path / "libreta.geo.txt"
    there.write_text("put right by hand\n")
    link, hanging = tmp_path / "enlace.txt", tmp_path / "colgado.txt"
    link.symlink_to(there)
    hanging.symlink_to(tmp_path / "ninguno.txt")
    for taken in (there, link, hanging, tmp_path):
        with pytest.raises(FileExistsError), made_whole(taken) as out:
            out.write("written over\n")
    # Each as it was: what stops the writing takes away the file it made, and no other.
    assert there.read_text() == "put right by hand\n"
    assert link.is_symlink() and hanging.is_symlink() and not hanging.exists()
    assert sorted(one.name for one in tmp_path.iterdir()) == [
        "colgado.txt",
        "enlace.txt",
        "libreta.geo.txt",
    ]


def test_a_file_that_took_the_name_of_one_half_written_is_not_the_one_taken_away(tmp_path):
    file, other = tmp_path / "libreta.geo.txt", tmp_path / "otra.txt"
    other.write_text("somebody else's\n")
    with pytest.raises(ZeroDivisionError), made_whole(file) as out:
        out.write("half")
        os.replace(other, file)
        1 / 0  # noqa: B018
    assert file.read_text() == "somebody else's\n"


def test_a_file_with_more_set_on_it_than_a_new_one_has_is_written_in_place(tmp_path, monkeypatch):
    # A list of who else may read a file is kept with the file, and so is whatever else
    # was set on it by name. A file moved under its name would have had none of it.
    file = tmp_path / "tabla.csv"
    file.write_text("before\n")
    was = file.stat().st_ino
    set_on = {file: ["security.selinux", "system.posix_acl_access"]}
    monkeypatch.setattr(os, "listxattr", lambda path: set_on.get(Path(path), []))
    with written_whole(file) as out:
        out.write("in place\n")
    assert file.stat().st_ino == was and file.read_text() == "in place\n" and beside(file) == []
    # The label of SELinux is on every file where there is one, and a new file has its own.
    set_on[file] = ["security.selinux"]
    with written_whole(file) as out:
        out.write("moved under\n")
    assert file.stat().st_ino != was and file.read_text() == "moved under\n"

    # And a file system that has no such thing to ask about has nothing set on its files.
    def no_such_thing(path):
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP))

    was = file.stat().st_ino
    monkeypatch.setattr(os, "listxattr", no_such_thing)
    with written_whole(file) as out:
        out.write("moved again\n")
    assert file.stat().st_ino != was and file.read_text() == "moved again\n"
