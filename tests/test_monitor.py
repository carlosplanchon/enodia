"""Tests for the scan loop. ifpeek is replaced at the module seam; no radio is touched."""

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from ifpeek import AccessPoint, WifiDaemon, WifiScan

from enodia import monitor, netlog
from enodia.button import ButtonMarker
from enodia.channels import INTERVAL
from enodia.monitor import WifiMonitor, network_key
from enodia.netlog import NetworkLog, read_log
from enodia.replay import cycles_of
from enodia.voice import VoiceController

TZ = timezone(timedelta(hours=-3))


def ap(ssid, bssid="aa:bb:cc:dd:ee:01", security="psk", percent=80):
    return AccessPoint(
        ssid=ssid,
        bssid=bssid,
        frequency=2412,
        signal_dbm=-60,
        signal_percent=percent,
        security=security,
        connected=False,
    )


class RecordingVoice(VoiceController):
    def __init__(self):
        super().__init__()
        self.said = []

    def say(self, text, lang="en-US", silent=False, **kwargs):
        self.said.append((text, lang, silent))

    def texts(self):
        return [text for text, _, _ in self.said]


class FakeNet:
    """Stand-in for the ifpeek functions the monitor uses."""

    def __init__(self):
        self.interfaces = ["wlan0"]
        self.essid = "Home"
        self.bssid = "aa:bb:cc:dd:ee:01"
        self.percent = 62
        self.dbm = -55
        self.frequency = 2412
        self.blocked = None  # rfkill: "hard", "soft" or None
        self.aps = []
        self.swept = None  # what the scan swept, when the radio says
        self.scan_error = None
        self.scanned = []
        self.fresh_requests = []
        self.frequencies = []  # what each scan was asked to sweep: None for every channel
        self.daemon_has = None  # the cards the daemon scans with: None for any it is asked of

    def get_wifi_interfaces(self):
        return list(self.interfaces)

    def access_point_essid(self, interface):
        return self.essid

    def access_point_mac_address(self, interface):
        return self.bssid if self.essid else None

    def access_point_signal_percent(self, interface):
        return self.percent

    def access_point_signal_dbm(self, interface):
        return self.dbm if self.essid else None

    def access_point_frequency(self, interface):
        return self.frequency if self.essid else None

    def interface_rfkill(self, interface):
        return self.blocked

    def wifi_scan(self, interface=None, fresh=False, frequencies=None):
        self.scanned.append(interface)
        self.fresh_requests.append(fresh)
        self.frequencies.append(frequencies)
        if self.scan_error:
            raise self.scan_error
        if self.daemon_has is not None and interface not in self.daemon_has:
            raise monitor.ifpeek.NoWifiInterface("iwd", interface)
        return WifiScan(list(self.aps), self.swept)

    def wifi_daemon(self, interface=None):
        has = self.daemon_has is None or interface in self.daemon_has
        return WifiDaemon("iwd", interface if has else None, False)


@pytest.fixture
def net(monkeypatch):
    fake = FakeNet()
    for name in (
        "get_wifi_interfaces",
        "access_point_essid",
        "access_point_mac_address",
        "access_point_signal_percent",
        "access_point_signal_dbm",
        "access_point_frequency",
        "wifi_scan",
        "wifi_daemon",
        "interface_rfkill",
    ):
        monkeypatch.setattr(monitor.ifpeek, name, getattr(fake, name))
    return fake


@pytest.fixture
def mon(net, tmp_path):
    return WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "networks.jsonl"),
        time_between_scans=1,
        sleep=lambda seconds: None,
    )


def log_blocks(mon):
    """What the log records, parsed back."""
    return read_log(mon.log.path)


def log_events(mon):
    return [block.event for block in log_blocks(mon)]


def test_network_key_prefers_bssid():
    assert network_key(ap("Home")) == "aa:bb:cc:dd:ee:01"
    assert network_key(ap("Home", bssid=None)) == "Home"


def test_network_key_is_the_key_the_log_gives_the_network_back_under():
    # A backend may spell an address in capitals, as NetworkManager does, and
    # the log keeps it folded. Those are one network, and one key.
    assert network_key(ap("Home", bssid="AA:BB:CC:DD:EE:01")) == "aa:bb:cc:dd:ee:01"
    assert network_key(ap("Home", bssid="AA:BB:CC:DD:EE:01")) == netlog.seen_network(ap("Home")).key


def test_defaults():
    mon = WifiMonitor()
    assert isinstance(mon.voice, VoiceController)
    assert mon.log.path.name == "networks.jsonl"
    assert mon.interfaces is None
    assert mon.time_between_scans == INTERVAL == 5


@pytest.mark.parametrize("seconds", [float("inf"), float("-inf"), float("nan"), "5"])
def test_an_interval_that_is_not_a_finite_number_is_refused_when_the_monitor_is_built(
    tmp_path, seconds
):
    # Found out by the wait instead, a loop told to wait for infinity scanned
    # once and then ended in an OverflowError from inside the sleep: a cycle
    # into a walk, with the laptop already shut in the backpack.
    with pytest.raises(ValueError, match="time_between_scans is a finite number of seconds"):
        WifiMonitor(
            voice=RecordingVoice(), log=NetworkLog(tmp_path / "n.jsonl"), time_between_scans=seconds
        )
    assert not (tmp_path / "n.jsonl").exists()  # and nothing was written on the way


def test_first_cycle_announces_connection_and_new_networks(mon, net):
    net.aps = [ap("Home"), ap("Cafe", bssid="aa:bb:cc:dd:ee:02", security="open")]
    new = mon.scan_networks()
    assert [a.ssid for a in new] == ["Home", "Cafe"]
    assert mon.voice.said[:3] == [
        ("Scanning", "en-US", True),
        ("Now connected to", "en-US", False),
        ("Home", "es-ES", False),
    ]
    assert ("2 new networks", "en-US", False) in mon.voice.said
    assert ("Cafe", "es-ES", False) in mon.voice.said
    blocks = log_blocks(mon)
    assert [b.event for b in blocks] == ["connected", "scan", "new"]
    assert blocks[0].ssid == "Home"
    assert [n.ssid for n in blocks[1].networks] == ["Home", "Cafe"]
    assert blocks[2].networks[1].open
    assert net.scanned == ["wlan0"]


def test_second_cycle_reports_signal_and_no_new_networks(mon, net):
    net.aps = [ap("Home")]
    mon.scan_networks()
    mon.voice.said.clear()
    assert mon.scan_networks() == []
    assert ("Signal quality is 62", "en-US", True) in mon.voice.said
    assert "New network found" not in mon.voice.texts()
    assert log_events(mon).count("scan") == 2


def test_disconnect_and_reconnect(mon, net):
    mon.scan_networks()
    net.essid = None
    mon.scan_networks()
    assert ("Now disconnected", "en-US", False) in mon.voice.said
    assert "disconnected" in log_events(mon)
    mon.voice.said.clear()
    net.essid = "Work"
    mon.scan_networks()
    assert ("Work", "es-ES", False) in mon.voice.said
    assert log_events(mon).count("connected") == 2


def test_status_is_printed_only_by_default(mon, net):
    net.aps = [ap("Home")]
    mon.scan_networks_loop(cycles=2)
    status = [
        (t, silent)
        for t, _, silent in mon.voice.said
        if t == "Scanning" or t.startswith("Signal quality") or t.endswith("seconds")
    ]
    assert status and all(silent for _, silent in status)


def test_speak_status_says_scanning_and_the_time_but_not_the_signal(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        speak_status=True,
        sleep=lambda seconds: None,
    )
    net.aps = [ap("Home")]
    mon.scan_networks_loop(cycles=2)
    spoken = [text for text, _, silent in mon.voice.said if not silent]
    silent = [text for text, _, silent in mon.voice.said if silent]
    assert "Scanning" in spoken and any(text.endswith("seconds") for text in spoken)
    assert silent == ["Signal quality is 62"]  # printed, never said, without --say-signal


def test_starting_disconnected_says_nothing_about_the_connection(mon, net):
    net.essid = None
    mon.scan_networks()
    mon.scan_networks()
    assert "Now disconnected" not in mon.voice.texts()
    assert "Now connected to" not in mon.voice.texts()
    assert log_events(mon) == ["scan", "scan"]  # the cycle is recorded, with no networks
    assert all(not r.networks for r in log_blocks(mon))


def test_each_interface_is_tracked_separately(mon, net):
    net.interfaces = ["wlan0", "wlan1"]
    mon.scan_networks()
    assert mon.voice.texts().count("Now connected to") == 2
    assert net.scanned == ["wlan0", "wlan1"]


def test_dedup_by_ssid_when_bssid_missing(mon, net):
    net.aps = [ap("Home", bssid=None)]
    assert len(mon.scan_networks()) == 1
    net.aps = [ap("Home", bssid=None, percent=10)]
    assert mon.scan_networks() == []


def test_fresh_scan_is_passed_to_ifpeek(mon, net):
    mon.scan_networks()
    assert net.fresh_requests == [True]
    mon.fresh_scan = False
    mon.scan_networks()
    assert net.fresh_requests == [True, False]


def test_no_interfaces(mon, net):
    net.interfaces = []
    assert mon.scan_networks() == []
    assert ("Interface not found.", "en-US", False) in mon.voice.said
    assert net.scanned == []


def test_scan_failure_is_reported_not_fatal(mon, net, capsys):
    net.scan_error = RuntimeError("no Wi-Fi daemon")
    assert mon.scan_networks() == []
    assert "no Wi-Fi daemon" in capsys.readouterr().out
    assert "connected" in log_events(mon)


def test_no_log_every_scan(mon, net):
    mon.log_every_scan = False
    net.aps = [ap("Home")]
    mon.scan_networks()
    mon.scan_networks()
    events = log_events(mon)
    assert "scan" not in events
    assert events.count("new") == 1


def test_explicit_interfaces_skip_discovery(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        interfaces=["wlan9"],
        sleep=lambda seconds: None,
    )
    net.interfaces = []
    mon.scan_networks()
    assert net.scanned == ["wlan9"]


def test_loop_runs_cycles_and_sleeps_between(net, tmp_path):
    slept = []
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        time_between_scans=7,
        sleep=slept.append,
        clock=lambda: 0.0,
    )
    mon.scan_networks_loop(cycles=3)
    assert slept == [7, 7]
    assert mon.voice.texts().count("Scanning") == 3
    assert sum(1 for text in mon.voice.texts() if text.endswith("seconds")) == 3


def test_loop_sleeps_only_what_is_left_of_the_interval(net, tmp_path):
    # The cycle's own work counts against the wait, so scans keep their cadence
    # instead of drifting by however long speaking and scanning took.
    slept = []
    ticks = iter([0.0, 3.0, 100.0, 103.0, 200.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        time_between_scans=7,
        sleep=slept.append,
        clock=lambda: next(ticks),
    )
    mon.scan_networks_loop(cycles=3)
    assert slept == [4.0, 4.0]


def test_loop_does_not_sleep_when_the_cycle_overruns(net, tmp_path, capsys):
    slept = []
    ticks = iter([0.0, 9.0, 100.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        time_between_scans=7,
        sleep=slept.append,
        clock=lambda: next(ticks),
    )
    mon.scan_networks_loop(cycles=2)
    assert slept == []
    assert "2.0 seconds longer than the interval" in capsys.readouterr().out


def test_a_walk_asked_for_no_interval_scans_every_five_seconds(net, tmp_path):
    slept = []
    ticks = iter([0.0, 3.0, 100.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        time_between_scans=None,
        sleep=slept.append,
        clock=lambda: next(ticks),
    )
    mon.scan_networks_loop(cycles=2)
    assert slept == [2.0]


def test_actual_time_is_said_on_the_24_hour_clock():
    # What is heard is what gets written, and the notebook is read on the 24-hour clock:
    # 17:30 must never be said as "5 hours".
    assert (
        WifiMonitor.actual_time(datetime(2018, 6, 3, 17, 30, 12))
        == "17 hours, 30 minutes, 12 seconds"
    )
    assert (
        WifiMonitor.actual_time(datetime(2018, 6, 3, 12, 0, 0)) == "12 hours, 0 minutes, 0 seconds"
    )
    assert WifiMonitor.actual_time(datetime(2018, 6, 3, 0, 5, 0)) == "0 hours, 5 minutes, 0 seconds"
    pattern = r"(1?[0-9]|2[0-3]) hours, ([0-9]|[1-5][0-9]) minutes, ([0-9]|[1-5][0-9]) seconds"
    assert re.fullmatch(pattern, WifiMonitor.actual_time())


def test_auto_scan_runs_in_a_thread(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(), log=NetworkLog(tmp_path / "n.txt"), sleep=lambda seconds: None
    )
    thread = mon.auto_scan(cycles=1)
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert "Scanning" in mon.voice.texts()


# --- stopping and closing ------------------------------------------------------


class ClosableVoice(RecordingVoice):
    """A voice that queues speech, like BackgroundVoice, and must be closed."""

    def __init__(self):
        super().__init__()
        self.closed = False

    def close(self, timeout=5.0):
        self.closed = True


def test_wait_returns_at_once_when_the_loop_is_stopped(tmp_path):
    # The default wait is the stop flag, so stop() never leaves the loop asleep
    # for a whole interval.
    mon = WifiMonitor(voice=RecordingVoice(), log=NetworkLog(tmp_path / "n.txt"))
    mon.stop()
    started = time.monotonic()
    mon._wait(30)
    assert time.monotonic() - started < 1


def test_auto_scan_is_a_daemon_and_stops_on_request(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        time_between_scans=0.01,
    )
    thread = mon.auto_scan()  # no limit of cycles: only stop() would end it
    assert thread.daemon
    mon.stop()
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_close_stops_the_loop_and_closes_the_voice(net, tmp_path):
    voice = ClosableVoice()
    mon = WifiMonitor(voice=voice, log=NetworkLog(tmp_path / "n.txt"), time_between_scans=0.01)
    mon.auto_scan()
    mon.close()
    assert mon._thread is None
    assert voice.closed


def test_monitor_as_a_context_manager_closes_on_exit(net, tmp_path):
    voice = ClosableVoice()
    with WifiMonitor(
        voice=voice,
        log=NetworkLog(tmp_path / "n.txt"),
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    ) as mon:
        mon.scan_networks_loop(cycles=1)
    assert voice.closed


def test_close_without_a_thread_or_a_closable_voice(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.txt"),
        sleep=lambda seconds: None,
    )
    mon.close()  # there is no thread, and VoiceController has no close()
    assert mon._thread is None


# --- fidelity of the data ------------------------------------------------------


def test_roaming_is_logged_but_not_spoken(mon, net, tmp_path):
    # Two access points of the same extended network: the name never changes,
    # so there is nothing new to say, but the move must be on record.
    mon.scan_networks()
    net.bssid = "aa:bb:cc:dd:ee:99"
    mon.scan_networks()
    said = [text for text, _, silent in mon.voice.said if not silent]
    assert "Roaming on Home" not in said
    assert ("Roaming on Home", "en-US", True) in mon.voice.said  # impreso, no dicho
    connections = [b for b in log_blocks(mon) if b.event == "connected"]
    assert [(b.ssid, b.bssid) for b in connections] == [
        ("Home", "aa:bb:cc:dd:ee:01"),
        ("Home", "aa:bb:cc:dd:ee:99"),
    ]


def test_a_different_network_is_announced_not_treated_as_roaming(mon, net):
    mon.scan_networks()
    net.essid, net.bssid = "Work", "aa:bb:cc:dd:ee:99"
    mon.scan_networks()
    assert "Now connected to" in mon.voice.texts()
    assert "Work" in mon.voice.texts()


def test_scan_blocks_record_the_interface(mon, net):
    net.interfaces = ["wlan0", "wlan1"]
    net.aps = [ap("Home")]
    mon.scan_networks()
    scans = [b for b in read_log(mon.log.path) if b.is_scan]
    assert [b.interface for b in scans] == ["wlan0", "wlan1"]


def test_resume_from_log_seeds_the_networks_already_seen(mon, net):
    net.aps = [ap("Home"), ap("Cafe", bssid="aa:bb:cc:dd:ee:02")]
    mon.scan_networks()
    assert len(mon.scanned_networks) == 2

    restarted = WifiMonitor(
        voice=RecordingVoice(),
        log=mon.log,
        sleep=lambda seconds: None,
    )
    assert restarted.resume_from_log() == 2
    assert restarted.resume_from_log() == 0  # already there: not counted a second time
    assert restarted.scan_networks() == []  # nothing is new, so nothing is announced
    assert "New network found" not in restarted.voice.texts()


def test_resuming_recognises_a_network_whose_address_the_backend_spells_in_capitals(mon, net):
    # The log keeps an address folded and the backend was asked for it raw, so
    # with a backend that answers "AA:BB:..." every network recovered from the
    # log was new again on the first scan after --resume: the whole street said
    # a second time, and a second `new` record written for it.
    net.aps = [ap("Home", bssid="AA:BB:CC:DD:EE:01"), ap("Cafe", bssid="AA:BB:CC:DD:EE:02")]
    assert len(mon.scan_networks()) == 2

    restarted = WifiMonitor(voice=RecordingVoice(), log=mon.log, sleep=lambda seconds: None)
    assert restarted.resume_from_log() == 2
    assert restarted.scan_networks() == []
    assert "2 new networks" not in restarted.voice.texts()
    assert log_events(mon).count("new") == 1


def test_one_network_in_view_is_printed_as_one_network(mon, net, capsys):
    net.aps = [ap("Home")]
    mon.scan_networks()
    assert "wlan0: 1 network\n" in capsys.readouterr().out
    net.aps = [ap("Home"), ap("Cafe", bssid="aa:bb:cc:dd:ee:02")]
    mon.scan_networks()
    assert "wlan0: 2 networks\n" in capsys.readouterr().out


def test_resume_from_a_log_that_is_not_there(tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "missing.txt"),
        sleep=lambda seconds: None,
    )
    assert mon.resume_from_log() == 0


def test_an_association_records_how_the_access_point_came_through(mon, net):
    # The same fields a scanned network carries, so the two can be compared.
    net.dbm, net.frequency, net.percent = -48, 5180, 88
    mon.scan_networks()
    connected = next(r for r in log_blocks(mon) if r.event == "connected")
    assert (connected.ssid, connected.bssid) == ("Home", "aa:bb:cc:dd:ee:01")
    assert (connected.channel, connected.signal_dbm, connected.signal_percent) == (36, -48, 88)


def test_a_roam_records_the_signal_of_the_new_access_point(mon, net):
    mon.scan_networks()
    net.bssid, net.dbm, net.frequency = "aa:bb:cc:dd:ee:99", -70, 2437
    mon.scan_networks()
    roam = [r for r in log_blocks(mon) if r.event == "connected"][1]
    assert (roam.bssid, roam.channel, roam.signal_dbm) == ("aa:bb:cc:dd:ee:99", 6, -70)


def test_a_backend_that_reports_no_signal_records_nulls(mon, net):
    net.dbm, net.frequency, net.percent = None, None, None
    mon.scan_networks()
    connected = next(r for r in log_blocks(mon) if r.event == "connected")
    assert (connected.channel, connected.signal_dbm, connected.signal_percent) == (None, None, None)


def test_a_blocked_radio_is_a_failed_scan_not_an_empty_street(mon, net):
    # An airplane-mode key knocked inside the backpack: the radio hears nothing,
    # and four hours later the log has to say the hole was the radio, not the street.
    net.blocked = "soft"
    net.aps = [ap("Stale")]  # whatever the daemon still holds is not worth recording
    mon.scan_networks()
    assert ("Radio blocked on wlan0", "en-US", False) in mon.voice.said
    assert net.scanned == []
    hole = log_blocks(mon)[-1]
    assert hole.event == "scan_failed" and hole.reason == "radio soft blocked (rfkill)"
    assert "scan" not in log_events(mon)
    net.blocked = None
    mon.scan_networks()
    assert "Scanning again on wlan0" in mon.voice.texts()
    assert log_events(mon).count("scan") == 1 and net.scanned == ["wlan0"]


def test_a_walk_joined_to_no_network_is_not_a_blocked_radio(mon, net):
    # An outing before the Dolores one: the laptop associated to nothing the
    # whole way, forty networks in view, and the kernel calling the interface
    # DOWN. That is every outing, and it must sound like one.
    net.essid = None
    net.aps = [ap("Bar"), ap("Kiosco", bssid="aa:bb:cc:dd:ee:02")]
    mon.scan_networks()
    assert [r.event for r in log_blocks(mon) if r.event != "new"][-1] == "scan"
    assert not any("down" in text or "blocked" in text for text in mon.voice.texts())


def test_a_healthy_empty_scan_is_an_empty_street(mon, net):
    net.aps = []
    mon.scan_networks()
    scan = log_blocks(mon)[-1]
    assert scan.is_scan and scan.networks == []
    assert "Radio blocked on wlan0" not in mon.voice.texts()
    assert not any("failed" in said for said in mon.voice.texts())


def test_a_card_the_daemon_does_not_have_scans_no_empty_street(net, tmp_path, capsys):
    # It was answered with no network and not a word more, up to ifpeek 1.7.2. A walk begun
    # with `-i` and a name typed wrong wrote down a scan of nothing every cycle: a street
    # with no Wi-Fi on it, to whatever read the log.
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "walk.jsonl"),
        interfaces=["wlan9"],
        sleep=lambda seconds: None,
    )
    net.daemon_has = ["wlan0"]
    net.aps = [ap("Home")]
    for _ in range(3):
        assert mon.scan_networks() == []
    records = log_blocks(mon)
    assert [one.event for one in records] == ["connected", *["scan_failed"] * 3]
    assert {one.interface for one in records} == {"wlan9"}
    assert {one.reason for one in records[1:]} == {"iwd has no such interface to scan with"}
    assert "Scan failed on wlan9: iwd has no such interface to scan with" in capsys.readouterr().out
    # Said the once, as any scan that fails is, and no network of the card that is there.
    assert mon.voice.texts().count("Scan failed on wlan9") == 1
    assert mon.scanned_networks == set()


def test_a_card_that_comes_unplugged_is_a_hole_and_not_a_street_gone_quiet(mon, net):
    # The same card that is not there, half way round: the networks that were there are
    # not gone, the card is. And the walk scans again when it is back.
    net.interfaces = ["wlan0", "wlan1"]
    net.aps = [ap("Home")]
    mon.scan_networks()
    net.daemon_has = ["wlan0"]
    mon.scan_networks()
    mon.scan_networks()
    net.daemon_has = None
    mon.scan_networks()
    by_card = {
        card: [one.event for one in log_blocks(mon) if one.interface == card]
        for card in ("wlan0", "wlan1")
    }
    assert by_card["wlan0"] == ["connected", "scan", "scan", "scan", "scan"]
    assert by_card["wlan1"] == ["connected", "scan", "scan_failed", "scan_failed", "scan"]
    assert all(one.networks for one in log_blocks(mon) if one.is_scan)
    said = mon.voice.texts()
    assert said.count("Scan failed on wlan1") == 1 and said.count("Scanning again on wlan1") == 1


def test_an_unreadable_radio_switch_is_reported_not_fatal(mon, net, capsys, monkeypatch):
    def explode(interface):
        raise OSError("sysfs vanished")

    monkeypatch.setattr(monitor.ifpeek, "interface_rfkill", explode)
    net.aps = [ap("Home")]
    mon.scan_networks()
    assert "Could not read the radio switch of wlan0: sysfs vanished" in capsys.readouterr().out
    assert "scan" in log_events(mon)  # the scan went ahead regardless


def test_scans_record_the_frequency_and_which_network_is_ours(mon, net):
    net.aps = [ap("Home"), ap("Cafe", bssid="aa:bb:cc:dd:ee:02")]
    net.aps[0] = net.aps[0]._replace(connected=True, frequency=5955)
    mon.scan_networks()
    home, cafe = [r for r in log_blocks(mon) if r.is_scan][-1].networks
    assert home.frequency == 5955 and home.connected
    assert cafe.frequency == 2412 and not cafe.connected
    # Both fall on channel 1: only the frequency says which band they are on.
    assert home.channel == 1 and cafe.channel == 1


def test_each_scan_records_the_frequencies_it_swept(mon, net):
    # What lets a network missing from the next scan be told from one on a
    # channel that scan never listened to.
    net.aps = [ap("Home")]
    net.swept = frozenset({2412, 2437, 5180})
    mon.scan_networks()
    net.swept = None  # a radio that cannot say
    mon.scan_networks()
    first, second = [r for r in log_blocks(mon) if r.is_scan]
    assert first.swept == {2412, 2437, 5180} and second.swept is None
    rows = [json.loads(line) for line in mon.log.path.read_text(encoding="utf-8").splitlines()]
    assert [row.get("swept") for row in rows if row["event"] == "scan"] == [
        [2412, 2437, 5180],
        None,
    ]


def test_a_walk_of_every_channel_writes_how_long_each_scan_took(net, tmp_path):
    # By a timer of its own, and each card's scan by itself. Every channel is asked
    # for, which is no list of them.
    net.interfaces = ["wlan0", "wlan1"]
    net.aps = [ap("Home")]
    ticks = iter([10.0, 12.5, 12.5, 16.75])
    walking = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "networks.jsonl"),
        time_between_scans=1,
        sleep=lambda seconds: None,
        timer=lambda: next(ticks),
    )
    walking.scan_networks()
    first, second = [r for r in log_blocks(walking) if r.is_scan]
    assert (first.interface, first.asked, first.took_ms) == ("wlan0", None, 2500)
    assert (second.interface, second.asked, second.took_ms) == ("wlan1", None, 4250)
    rows = [json.loads(line) for line in walking.log.path.read_text("utf-8").splitlines()]
    assert ["asked" in row for row in rows if row["event"] == "scan"] == [False, False]


def test_a_scan_that_failed_took_no_time_that_the_next_one_is_written_with(net, tmp_path):
    net.aps = [ap("Home")]
    net.scan_error = RuntimeError("daemon gone")
    ticks = iter([10.0, 20.0, 21.0])
    walking = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "networks.jsonl"),
        time_between_scans=1,
        sleep=lambda seconds: None,
        timer=lambda: next(ticks),
    )
    walking.scan_networks()
    net.scan_error = None
    walking.scan_networks()
    failed, scan = [r for r in log_blocks(walking) if r.event in ("scan_failed", "scan")]
    assert (failed.event, failed.took_ms) == ("scan_failed", None)
    assert (scan.event, scan.took_ms) == ("scan", 1000)


def test_how_long_a_scan_took_is_not_how_long_saying_so_took(net, tmp_path, monkeypatch):
    # A voice that speaks before it returns takes two seconds over "Scanning again",
    # and they are no part of the four tenths the daemon was in answering.
    now = [0.0]
    real = net.wifi_scan

    class Slow(RecordingVoice):
        def say(self, text, lang="en-US", silent=False, **kwargs):
            now[0] += 2.0
            super().say(text, lang, silent, **kwargs)

    def scan(interface=None, fresh=False, frequencies=None):
        now[0] += 0.4
        return real(interface=interface, fresh=fresh, frequencies=frequencies)

    monkeypatch.setattr(monitor.ifpeek, "wifi_scan", scan)
    walking = WifiMonitor(
        voice=Slow(),
        log=NetworkLog(tmp_path / "networks.jsonl"),
        time_between_scans=1,
        sleep=lambda seconds: None,
        timer=lambda: now[0],
    )
    net.aps = [ap("Home")]
    net.scan_error = RuntimeError("daemon gone")
    walking.scan_networks()
    net.scan_error = None
    walking.scan_networks()
    walking.scan_networks()
    assert "Scanning again on wlan0" in walking.voice.texts()
    assert [r.took_ms for r in log_blocks(walking) if r.is_scan] == [400, 400]


BUSY_CARD = frozenset({2412, 2437, 2462, 5180, 5200, 5220, 5240, 5745, 5765, 5785})


def busy_walk(net, tmp_path, monkeypatch, swept=None, interval=0.5, asked_for=True):
    """A monitor with `sweep="busy"` on a card of BUSY_CARD, at a tenth of a
    second a channel, and its clock. Each scan sweeps what it was asked for, or
    what `swept(asked)` says the radio answered. Its sleep is the clock moving.
    `asked_for` False is the command line's default, `--sweep` left out."""
    now = [0.0]
    real = net.wifi_scan

    def timed(interface=None, fresh=False, frequencies=None):
        asked = BUSY_CARD if frequencies is None else frequencies
        now[0] += 0.1 * len(asked)
        net.swept = asked if swept is None else swept(asked)
        return real(interface=interface, fresh=fresh, frequencies=frequencies)

    monkeypatch.setattr(monitor.ifpeek, "wifi_scan", timed)
    walking = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "busy.jsonl"),
        time_between_scans=interval,
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
        clock=lambda: now[0],
        sweep="busy",
        sweep_asked_for=asked_for,
    )
    return walking, now


def aged(ssid, frequency, ago, bssid="aa:bb:cc:dd:ee:02"):
    """A close access point the kernel heard `ago` milliseconds before the scan returned."""
    return AccessPoint(
        ssid=ssid,
        bssid=bssid,
        frequency=frequency,
        signal_dbm=-50,
        signal_percent=100,
        security="psk",
        connected=False,
        seen_ms_ago=ago,
    )


def test_a_busy_walk_sweeps_every_channel_first_and_then_the_ones_planned(
    net, tmp_path, monkeypatch, capsys
):
    walking, now = busy_walk(net, tmp_path, monkeypatch)
    near = aged("Cerca", 5765, ago=100)
    # Listed by iwd from an earlier round, which the kernel holds no reading of.
    before = aged("Antes", 5745, ago=None, bssid="aa:bb:cc:dd:ee:03")
    net.aps = [near, before]
    walking.scan_networks()
    now[0] += 0.1  # the rest of the interval
    walking.scan_networks()
    # Four channels fit in four fifths of half a second: the one swept longest
    # ago, which is the lowest of them all after a round of every one, then
    # the one with a network close by, then the rest by age.
    planned = frozenset({2412, 5765, 2437, 2462})
    assert net.frequencies == [None, planned]
    first, second = [r for r in log_blocks(walking) if r.is_scan]
    # The first is recorded as any scan is, and the second with what its own round heard.
    assert [n.ssid for n in first.networks] == ["Cerca", "Antes"] and first.swept == BUSY_CARD
    assert [n.ssid for n in second.networks] == ["Cerca"] and second.swept == planned
    out = capsys.readouterr().out
    assert "wlan0: 2 networks on 10 channels" in out
    assert "wlan0: 1 network on 4 channels" in out


def test_a_busy_walk_writes_what_each_round_asked_for_and_how_long_it_took(
    net, tmp_path, monkeypatch
):
    # As the planner had the round, by the clock it plans with, and not by the timer.
    walking, now = busy_walk(net, tmp_path, monkeypatch)
    net.aps = [aged("Cerca", 5765, ago=100)]
    walking.scan_networks()
    now[0] += 0.1  # the rest of the interval
    walking.scan_networks()
    first, second = [r for r in log_blocks(walking) if r.is_scan]
    # Every channel the first time, at a tenth of a second each, and then the four planned.
    assert (first.asked, first.swept, first.took_ms) == (None, BUSY_CARD, 1000)
    planned = frozenset({2412, 5765, 2437, 2462})
    assert (second.asked, second.swept, second.took_ms) == (planned, planned, 400)


def test_a_daemon_that_sweeps_more_than_it_was_asked_is_in_the_log_as_one(
    net, tmp_path, monkeypatch
):
    # Which is what the two are written beside each other for: the card and its daemon,
    # by what they did with what they were asked.
    walking, now = busy_walk(net, tmp_path, monkeypatch, swept=lambda asked: BUSY_CARD)
    net.aps = [aged("Cerca", 5765, ago=100)]
    walking.scan_networks()
    now[0] += 0.1
    walking.scan_networks()
    second = [r for r in log_blocks(walking) if r.is_scan][1]
    assert second.asked is not None and len(second.asked) == 4
    assert second.asked < second.swept == BUSY_CARD


def test_the_cards_share_out_the_interval_and_the_channels(net, tmp_path, monkeypatch):
    walking, _ = busy_walk(net, tmp_path, monkeypatch)
    net.interfaces = ["wlan0", "wlan1"]
    walking.scan_networks()
    walking.scan_networks()
    assert walking._planner is not None and set(walking._planner.cards) == {"wlan0", "wlan1"}
    # They scan one after the other: two channels each, where one card alone has four,
    # and the second card not the two the first one has just swept.
    first, second = net.frequencies[2:]
    assert len(first) == len(second) == 2 and not first & second


def test_the_card_left_takes_over_the_channels_of_one_that_went_away(net, tmp_path, monkeypatch):
    # A card the walk goes on asking for is asked for a round at every cycle, and has none.
    # So it has no share of the channels either: the card that is left sweeps them all,
    # as it did when the one that went away was only left out.
    walking, _ = busy_walk(net, tmp_path, monkeypatch)
    net.interfaces = ["wlan0", "wlan1"]
    for _ in range(3):
        walking.scan_networks()
    shared = net.frequencies[-2]
    assert net.scanned[-2:] == ["wlan0", "wlan1"] and len(shared) == 5  # half of the ten
    net.interfaces, net.daemon_has = ["wlan0"], ["wlan0"]
    for _ in range(4):
        walking.scan_networks()
    # What the card that is left was asked for in each of the four, the other after it.
    assert net.scanned[-8:] == ["wlan0", "wlan1"] * 4
    alone = net.frequencies[-8::2]
    # One more round of its half, planned while the other still had its turn. Then rounds
    # of a few channels out of the ten, as one card alone has, which reach the half that
    # was the other's.
    assert len(alone[0]) == 5 and all(0 < len(asked) < 5 for asked in alone[1:])
    assert frozenset().union(*alone[1:]) - shared
    events = [(one.event, one.interface) for one in log_blocks(walking)][-8:]
    assert events == [("scan", "wlan0"), ("scan_failed", "wlan1")] * 4
    # And they share them out again once it is back.
    net.interfaces, net.daemon_has = ["wlan0", "wlan1"], None
    for _ in range(3):
        walking.scan_networks()
    assert [len(asked) for asked in net.frequencies[-2:]] == [5, 5]
    assert not net.frequencies[-2] & net.frequencies[-1]
    assert walking.voice.texts().count("Scanning again on wlan1") == 1


def test_a_busy_walk_asked_for_no_interval_keeps_the_one_its_planner_chooses(
    net, tmp_path, monkeypatch, capsys
):
    walking, now = busy_walk(net, tmp_path, monkeypatch, interval=None)
    walking.scan_networks_loop(cycles=4)
    # A sweep of every channel first, a second of it, at the interval of a walk that
    # sweeps them all. Then four channels a round, a third of the ten, and a round every
    # half second: the 0.4 seconds one takes are four fifths of that.
    assert net.frequencies[0] is None
    assert [len(asked) for asked in net.frequencies[1:]] == [4, 4, 4]
    assert now[0] == pytest.approx(INTERVAL + 0.5 + 0.5 + 0.4)
    waits = re.findall(r"Waiting (\S+) seconds", capsys.readouterr().out)
    assert waits == ["4.0", "0.1", "0.1"]


def test_a_busy_walk_asked_for_an_interval_keeps_it(net, tmp_path, monkeypatch):
    walking, now = busy_walk(net, tmp_path, monkeypatch, interval=2)
    walking.scan_networks_loop(cycles=3)
    assert now[0] == pytest.approx(2 + 2 + 1.0)  # ten channels fit in four fifths of it


def test_a_busy_walk_under_a_daemon_that_sweeps_everything_keeps_the_pace_of_sweep_all(
    net, tmp_path, monkeypatch
):
    # Asked for four channels a round and sweeping all ten, with no interval asked for:
    # a walk that sweeps every channel, and at the interval of one.
    walking, now = busy_walk(
        net, tmp_path, monkeypatch, swept=lambda asked: BUSY_CARD, interval=None
    )
    walking.scan_networks_loop(cycles=3)
    assert [asked if asked is None else len(asked) for asked in net.frequencies] == [None, 4, 4]
    assert now[0] == pytest.approx(2 * INTERVAL + 0.4)


def test_a_busy_walk_that_cannot_scan_does_not_ask_any_faster_for_it(net, tmp_path, monkeypatch):
    # No round, and so nothing the planner has chosen: the interval is the walk's own,
    # and not none, at which the loop would ask a radio switched off without a pause.
    walking, now = busy_walk(net, tmp_path, monkeypatch, interval=None)
    net.blocked = "soft"
    walking.scan_networks_loop(cycles=4)
    assert now[0] == pytest.approx(3 * INTERVAL)
    assert net.frequencies == []


@pytest.mark.parametrize("asked_for", [True, False])
def test_a_round_of_some_channels_that_cannot_say_what_it_swept_swept_nothing(
    asked_for, net, tmp_path, monkeypatch, capsys
):
    # Read as a scan that swept everything, which is how a scan that does not
    # say is read, it would have every network on the channels it left out gone.
    # And it is said by default too: it is the radio's, and not the daemon's.
    walking, now = busy_walk(
        net,
        tmp_path,
        monkeypatch,
        swept=lambda asked: asked if asked == BUSY_CARD else None,
        asked_for=asked_for,
    )
    net.aps = [aged("Cerca", 5765, ago=100)]
    for _ in range(3):
        walking.scan_networks()
        now[0] += 0.1
    assert net.frequencies[0] is None and net.frequencies[1] is not None
    assert net.frequencies[2] is None  # and every channel from then on
    _, second, third = [r for r in log_blocks(walking) if r.is_scan]
    assert second.networks == [] and second.swept == frozenset()
    assert third.swept == BUSY_CARD
    assert capsys.readouterr().out.count("does not say which channels a scan swept") == 1


def test_a_daemon_that_sweeps_every_channel_whatever_it_is_asked_is_named_once(
    net, tmp_path, monkeypatch, capsys
):
    walking, now = busy_walk(net, tmp_path, monkeypatch, swept=lambda asked: BUSY_CARD)
    net.aps = [aged("Cerca", 5765, ago=100)]
    for _ in range(3):
        walking.scan_networks()
        now[0] += 0.1
    out = capsys.readouterr().out
    assert out.count("asked to sweep 4 channels, the Wi-Fi daemon swept 10.") == 1
    # What it heard is what it heard, on every channel.
    assert [len(r.networks) for r in log_blocks(walking) if r.is_scan] == [1, 1, 1]


def test_a_walk_sweeping_the_busy_channels_by_default_does_not_name_the_daemon(
    net, tmp_path, monkeypatch, capsys
):
    # --sweep left out: the walk is then one that sweeps every channel, which the
    # preflight says, and the walk does not, with nobody having asked for otherwise.
    walking, now = busy_walk(
        net, tmp_path, monkeypatch, swept=lambda asked: BUSY_CARD, asked_for=False
    )
    net.aps = [aged("Cerca", 5765, ago=100)]
    for _ in range(3):
        walking.scan_networks()
        now[0] += 0.1
    assert net.frequencies[0] is None and net.frequencies[1] is not None
    assert "the Wi-Fi daemon swept" not in capsys.readouterr().out
    assert [len(r.networks) for r in log_blocks(walking) if r.is_scan] == [1, 1, 1]


def test_a_busy_walk_that_cannot_scan_says_so_as_any_walk_does(net, tmp_path, monkeypatch):
    walking, _ = busy_walk(net, tmp_path, monkeypatch)
    net.scan_error = RuntimeError("daemon gone")
    walking.scan_networks()
    assert "Scan failed on wlan0" in walking.voice.texts()
    assert not [r for r in log_blocks(walking) if r.is_scan]


def test_sweep_is_all_or_busy_and_busy_takes_fresh_scans(net, tmp_path):
    log = NetworkLog(tmp_path / "n.jsonl")
    with pytest.raises(ValueError, match="sweep is 'all' or 'busy', not 'some'"):
        WifiMonitor(voice=RecordingVoice(), log=log, sweep="some")
    with pytest.raises(ValueError, match="takes fresh_scan"):
        WifiMonitor(voice=RecordingVoice(), log=log, sweep="busy", fresh_scan=False)


def test_the_suite_refuses_to_read_the_real_radio(tmp_path):
    # The guard in conftest is what keeps the fakes honest: when the monitor
    # grows a new ifpeek call, or reads sysfs anew, the suite must fail instead
    # of quietly reading this machine's Wi-Fi. This asserts the guard is armed.
    from conftest import RealRadioCall

    with pytest.raises(RealRadioCall, match="was called for real"):
        monitor.ifpeek.get_wifi_interfaces()
    # And it survives the monitor's own defensive `except Exception`.
    with pytest.raises(RealRadioCall):
        WifiMonitor(voice=RecordingVoice(), log=NetworkLog(tmp_path / "n.jsonl")).radio_blocked(
            "wlan0"
        )


# --- failures that used to be silent ------------------------------------------------


def test_a_failed_scan_is_spoken_and_recorded(mon, net):
    net.scan_error = PermissionError("not in group 'network'")
    assert mon.scan_networks() == []
    assert ("Scan failed on wlan0", "en-US", False) in mon.voice.said
    failed = [r for r in log_blocks(mon) if r.event == "scan_failed"]
    assert len(failed) == 1 and failed[0].interface == "wlan0"
    assert "not in group" in failed[0].reason
    assert "scan" not in log_events(mon)  # a failure is not an empty scan


def test_a_walk_with_no_card_to_scan_with_writes_the_hole_it_is_left_with(mon, net, capsys):
    # With no `-i` the cards are whichever the machine has at each cycle, and a cycle in
    # which it had none was said and never written: the log had nothing for it, as if
    # nobody had been there to listen at all.
    net.interfaces = []
    for _ in range(3):
        assert mon.scan_networks() == []
    net.interfaces, net.aps = ["wlan0"], [ap("Home")]
    mon.scan_networks()
    records = [one for one in log_blocks(mon) if one.event in ("scan", "scan_failed")]
    assert [one.event for one in records] == [*["scan_failed"] * 3, "scan"]
    # It names no card, there being none to name, which is what `--locate --watch` writes
    # of the same thing and in the same words.
    assert {(one.interface, one.reason) for one in records[:3]} == {
        (None, "no Wi-Fi interface found")
    }
    written = [json.loads(line) for line in mon.log.path.read_text().splitlines()]
    assert ["interface" in one for one in written if one["event"] == "scan_failed"] == [False] * 3
    # Said as it was, and on the screen as any scan that fails is.
    assert mon.voice.texts().count("Interface not found.") == 3
    assert capsys.readouterr().out.count("Scan failed: no Wi-Fi interface found\n") == 3
    assert net.scanned == ["wlan0"]
    # And what goes through the log has each of them for a cycle in which no card could scan.
    assert [one.event for one in cycles_of(log_blocks(mon))] == [one.event for one in records]


def gone_with_its_card(net, monkeypatch):
    """Have a card that the machine has no longer be joined to nothing, as it is."""
    monkeypatch.setattr(
        monitor.ifpeek,
        "access_point_essid",
        lambda card: net.essid if card in net.interfaces else None,
    )
    monkeypatch.setattr(
        monitor.ifpeek,
        "access_point_mac_address",
        lambda card: net.bssid if card in net.interfaces else None,
    )


def test_a_card_that_goes_away_from_a_walk_that_named_none_is_said_and_written(
    mon, net, monkeypatch, capsys
):
    # Named with `-i` it always was. With none named the cards were the ones the machine
    # had at each cycle, so one pulled out half way was only left out: the other went on
    # scanning, nothing was said of it and nothing written, and in the log its scans
    # stopped as if they had been asked to.
    gone_with_its_card(net, monkeypatch)
    net.interfaces = ["wlan0", "wlan1"]
    net.aps = [ap("Home")]
    mon.scan_networks()
    net.interfaces, net.daemon_has = ["wlan0"], ["wlan0"]
    mon.scan_networks()
    mon.scan_networks()
    net.interfaces, net.daemon_has = ["wlan0", "wlan1"], None
    mon.scan_networks()
    by_card = {
        card: [one.event for one in log_blocks(mon) if one.interface == card]
        for card in ("wlan0", "wlan1")
    }
    assert by_card["wlan0"] == ["connected", "scan", "scan", "scan", "scan"]
    # Asked for all the same, after the ones that are there, and failing as a card named
    # with `-i` does: what it was joined to is over, and each cycle without it is written.
    assert net.scanned == ["wlan0", "wlan1"] * 4
    assert by_card["wlan1"] == [
        "connected",
        "scan",
        "disconnected",
        "scan_failed",
        "scan_failed",
        "connected",
        "scan",
    ]
    failed = [one for one in log_blocks(mon) if one.event == "scan_failed"]
    assert {one.reason for one in failed} == {"iwd has no such interface to scan with"}
    out = capsys.readouterr().out
    assert out.count("Scan failed on wlan1: iwd has no such interface to scan with\n") == 2
    # Said once, and again when it is back. Not as a walk with no card at all is.
    said = mon.voice.texts()
    assert said.count("Scan failed on wlan1") == 1 and said.count("Scanning again on wlan1") == 1
    assert "Interface not found." not in said and "Scan failed on wlan0" not in said
    assert all(one.networks for one in log_blocks(mon) if one.is_scan)


def test_a_walk_whose_only_card_goes_away_goes_on_asking_for_it(mon, net, monkeypatch, capsys):
    # The same with one card, which is most walks. It was "Interface not found" at every
    # cycle, with nothing said when the card was back, and before that nothing written.
    gone_with_its_card(net, monkeypatch)
    net.aps = [ap("Home")]
    mon.scan_networks()
    net.interfaces, net.daemon_has = [], []
    for _ in range(monitor.SCAN_FAILURE_REMINDER + 1):
        assert mon.scan_networks() == []
    net.interfaces, net.daemon_has = ["wlan0"], None
    mon.scan_networks()
    records = log_blocks(mon)
    assert [one.event for one in records] == [
        "connected",
        "scan",
        "new",
        "disconnected",
        *["scan_failed"] * (monitor.SCAN_FAILURE_REMINDER + 1),
        "connected",
        "scan",
    ]
    failed = [one for one in records if one.event == "scan_failed"]
    assert {(one.interface, one.reason) for one in failed} == {
        ("wlan0", "iwd has no such interface to scan with")
    }
    said = mon.voice.texts()
    assert "Interface not found." not in said
    assert [text for text in said if "wlan0" in text or "disconnected" in text] == [
        "Now disconnected",
        "Scan failed on wlan0",
        "Still no scan on wlan0",
        "Scanning again on wlan0",
    ]
    assert "Scan failed on wlan0: iwd has no such interface to scan with" in capsys.readouterr().out
    # To what goes through the log these are a card's, as a radio switched off is, and
    # no cycles of their own: only one that names no card is.
    assert [one.event for one in cycles_of(records)] == ["scan", "scan"]


def test_a_card_that_never_gave_the_walk_a_scan_is_not_one_it_misses(mon, net):
    # Kept for having been there, an interface the daemon never scanned with, which
    # another program put up for a while, would be asked for to the end of the walk.
    net.interfaces, net.daemon_has = ["wlan0", "mon0"], ["wlan0"]
    net.aps = [ap("Home")]
    mon.scan_networks()
    net.interfaces = ["wlan0"]
    mon.scan_networks()
    mon.scan_networks()
    assert net.scanned == ["wlan0", "mon0", "wlan0", "wlan0"]
    failed = [one.interface for one in log_blocks(mon) if one.event == "scan_failed"]
    assert failed == ["mon0"]  # while it was there, and not after


def test_a_walk_carried_on_is_made_with_the_cards_there_are_then(mon, net):
    # What a run has scanned with is its own. A card taken out on purpose is asked for to
    # the end of that run, and of the walk carried on from its log it is no card at all.
    net.interfaces = ["wlan0", "wlan1"]
    net.aps = [ap("Home")]
    mon.scan_networks()
    restarted = WifiMonitor(voice=RecordingVoice(), log=mon.log, sleep=lambda seconds: None)
    restarted.resume_from_log()
    net.interfaces, net.daemon_has = ["wlan0"], ["wlan0"]
    del net.scanned[:]
    restarted.scan_networks()
    assert net.scanned == ["wlan0"]
    assert "scan_failed" not in [one.event for one in log_blocks(mon)]


def test_a_walk_with_its_cards_named_asks_for_those_and_no_other(net, tmp_path):
    # What a walk has scanned with is kept for one that named none. One that named its
    # cards has them for good, and another the machine has is none of its own.
    net.interfaces = ["wlan0", "wlan1"]
    named = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "named.jsonl"),
        interfaces=["wlan1"],
        sleep=lambda seconds: None,
    )
    named.scan_networks()
    net.interfaces = []
    named.scan_networks()
    assert net.scanned == ["wlan1", "wlan1"]


def test_a_machine_that_cannot_say_which_cards_it_has_ends_no_walk(mon, net, monkeypatch, capsys):
    # It was the one question of a cycle with nothing standing behind it: whatever it
    # raised went up through the loop, and that was the end of the walk, in a backpack.
    def refuse():
        raise OSError(24, "Too many open files")

    net.aps = [ap("Home")]
    monkeypatch.setattr(monitor.ifpeek, "get_wifi_interfaces", refuse)
    assert mon.scan_networks() == []
    (failed,) = log_blocks(mon)
    why = "could not ask which Wi-Fi interfaces there are: [Errno 24] Too many open files"
    assert (failed.event, failed.interface, failed.reason) == ("scan_failed", None, why)
    assert f"Scan failed: {why}\n" in capsys.readouterr().out
    assert "Interface not found." in mon.voice.texts() and net.scanned == []
    # The loop goes on, and scans when it can be asked again.
    monkeypatch.setattr(monitor.ifpeek, "get_wifi_interfaces", net.get_wifi_interfaces)
    mon.scan_networks()
    assert [one.event for one in log_blocks(mon)][:3] == ["scan_failed", "connected", "scan"]


def test_a_persistent_failure_is_reminded_not_repeated(mon, net):
    # Spoken the first time and then once every SCAN_FAILURE_REMINDER cycles:
    # the audio channel is scarce, but a heartbeat over an empty log must not
    # sound healthy for four hours.
    net.scan_error = RuntimeError("daemon gone")
    for _ in range(monitor.SCAN_FAILURE_REMINDER * 2 + 1):
        mon.scan_networks()
    said = mon.voice.texts()
    assert said.count("Scan failed on wlan0") == 1
    assert said.count("Still no scan on wlan0") == 2
    assert log_events(mon).count("scan_failed") == monitor.SCAN_FAILURE_REMINDER * 2 + 1


def test_scanning_again_is_announced_once(mon, net):
    net.scan_error = RuntimeError("daemon gone")
    mon.scan_networks()
    mon.scan_networks()
    net.scan_error = None
    net.aps = [ap("Home")]
    mon.scan_networks()
    mon.scan_networks()
    assert mon.voice.texts().count("Scanning again on wlan0") == 1
    assert mon._scan_failures == {}


def test_failures_are_counted_per_interface(mon, net, monkeypatch):
    net.interfaces = ["wlan0", "wlan1"]
    real = net.wifi_scan

    def only_wlan1_fails(interface=None, fresh=False, frequencies=None):
        if interface == "wlan1":
            raise RuntimeError("wlan1 has no daemon")
        return real(interface=interface, fresh=fresh, frequencies=frequencies)

    monkeypatch.setattr(monitor.ifpeek, "wifi_scan", only_wlan1_fails)
    net.aps = [ap("Home")]
    mon.scan_networks()
    assert ("Scan failed on wlan1", "en-US", False) in mon.voice.said
    assert "Scan failed on wlan0" not in mon.voice.texts()
    assert mon._scan_failures == {"wlan1": 1}


def test_describe_duration_for_the_ear():
    assert monitor.describe_duration(1) == "1 second"
    assert monitor.describe_duration(45.4) == "45 seconds"
    assert monitor.describe_duration(60) == "1 minute"
    assert monitor.describe_duration(12 * 60 + 30) == "12 minutes"
    assert monitor.describe_duration(3660) == "1 hour, 1 minute"
    assert monitor.describe_duration(2 * 3600 + 5 * 60) == "2 hours, 5 minutes"


def test_a_suspend_between_cycles_is_noticed_and_said(net, tmp_path):
    # The monotonic clock says five seconds passed; the boot clock says 605.
    # The difference is the ten minutes the lid was closed.
    ticks = iter([0.0, 0.0, 5.0])
    boot = iter([100.0, 705.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: next(ticks),
        boot_clock=lambda: next(boot),
    )
    mon.scan_networks_loop(cycles=2)
    assert ("The laptop slept for 10 minutes", "en-US", False) in mon.voice.said
    slept = [r for r in log_blocks(mon) if r.event == "suspended"]
    assert len(slept) == 1 and slept[0].seconds == pytest.approx(600.0)


def test_clocks_that_agree_mean_no_suspend(net, tmp_path):
    ticks = iter([0.0, 0.0, 5.0])
    boot = iter([100.0, 105.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: next(ticks),
        boot_clock=lambda: next(boot),
    )
    mon.scan_networks_loop(cycles=2)
    assert not any("slept" in text for text in mon.voice.texts())
    assert "suspended" not in log_events(mon)


def test_a_stand_in_clock_alone_turns_suspend_detection_off(net, tmp_path):
    # Measuring a fake monotonic clock against the real boot clock would read
    # as a suspend of hours, so with no boot clock to pair it with there is none.
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )
    assert mon._boot_clock is None
    mon.scan_networks_loop(cycles=3)
    assert "suspended" not in log_events(mon)


def test_the_real_clocks_are_paired_by_default(net, tmp_path, monkeypatch):
    mon = WifiMonitor(voice=RecordingVoice(), log=NetworkLog(tmp_path / "n.jsonl"))
    assert mon._boot_clock is monitor._boottime
    assert monitor._boottime() >= time.monotonic() - 1  # the boot clock is never behind
    # Where the kernel has no boot clock, it falls back to monotonic and never sees a suspend.
    monkeypatch.delattr(monitor.time, "CLOCK_BOOTTIME")
    assert abs(monitor._boottime() - time.monotonic()) < 1


# --- the headset button --------------------------------------------------------------


def test_a_button_press_is_a_numbered_mark(mon, net):
    assert mon.mark(164) == 1
    assert mon.mark() == 2
    assert mon.voice.texts()[-2:] == ["Mark 1", "Mark 2"]
    marks = [r for r in log_blocks(mon) if r.event == "mark"]
    assert [r.number for r in marks] == [1, 2]


def test_marks_carry_on_after_a_restart(mon, net):
    for _ in range(3):
        mon.mark()
    restarted = WifiMonitor(voice=RecordingVoice(), log=mon.log, sleep=lambda seconds: None)
    restarted.resume_from_log()
    assert restarted.marks == 3
    assert restarted.mark() == 4  # "Mark 4", not a second "Mark 1"


def test_use_button_wires_the_marker_and_close_stops_it(mon, net):
    from enodia.button import ButtonMarker

    marker = ButtonMarker([], debounce=0.0)  # nothing to listen to: the thread ends at once
    mon.use_button(marker)
    assert marker.on_press == mon.mark and marker.on_lost is not None
    marker.press(164)
    assert "Mark 1" in mon.voice.texts()
    marker.on_lost("/dev/input/event9")
    assert "Button lost" in mon.voice.texts()
    mon.close()
    assert marker._thread is None and mon.button is marker


# --- saying what is new without hogging the headphones ------------------------------


def test_one_new_network_is_announced_and_named(mon, net):
    net.essid = None  # not associated: the only thing heard is the new network
    net.aps = [ap("Cafe")]
    mon.scan_networks()
    said = [s for s in mon.voice.texts() if s not in ("Scanning",)]
    assert said[:2] == ["New network found", "Cafe"]


def test_a_few_new_networks_are_counted_and_named(mon, net):
    net.aps = [ap("A"), ap("B", bssid="aa:bb:cc:dd:ee:02"), ap("C", bssid="aa:bb:cc:dd:ee:03")]
    mon.scan_networks()
    said = mon.voice.texts()
    assert "3 new networks" in said and "New network found" not in said
    assert [s for s in said if s in ("A", "B", "C")] == ["A", "B", "C"]


def test_many_new_networks_are_counted_and_only_the_open_ones_named(mon, net):
    net.aps = [ap(f"net{i}", bssid=f"aa:bb:cc:dd:ee:{i:02x}") for i in range(10)]
    net.aps[3] = net.aps[3]._replace(ssid="Cafe libre", security="open")
    net.aps[8] = net.aps[8]._replace(ssid="Plaza", security="open")
    mon.scan_networks()
    said = mon.voice.texts()
    assert "10 new networks" in said and "2 open" in said
    assert "Cafe libre" in said and "Plaza" in said
    assert not any(s.startswith("net") for s in said)  # the closed ones are not read out


def test_many_new_networks_with_none_open_is_just_the_count(mon, net):
    net.aps = [ap(f"net{i}", bssid=f"aa:bb:cc:dd:ee:{i:02x}") for i in range(5)]
    mon.scan_networks()
    said = mon.voice.texts()
    assert "5 new networks" in said
    assert not any("open" in s for s in said) and not any(s.startswith("net") for s in said)


def test_say_names_zero_names_only_the_open_ones(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        speak_names_up_to=0,
    )
    net.essid = None
    net.aps = [ap("Cafe"), ap("Plaza libre", bssid="aa:bb:cc:dd:ee:02", security="open")]
    mon.scan_networks()
    said = mon.voice.texts()
    assert "2 new networks" in said and "1 open" in said
    assert "Plaza libre" in said and "Cafe" not in said


# --- the battery ------------------------------------------------------------------


def test_battery_warnings_are_said_once_each_on_the_way_down(net, tmp_path):
    readings = iter(
        [
            (45, "Discharging"),
            (21, "Discharging"),
            (20, "Discharging"),
            (19, "Discharging"),
            (10, "Discharging"),
            (9, "Discharging"),
        ]
    )
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
        battery_reader=lambda: next(readings),
    )
    mon.scan_networks_loop(cycles=6)
    said = [s for s in mon.voice.texts() if s.startswith("Battery")]
    assert said == ["Battery at 20 percent", "Battery at 10 percent"]


def test_a_walk_begun_on_a_low_battery_is_told_so_once(net, tmp_path):
    # Under both thresholds from the first reading. Taken one threshold a cycle,
    # that was "Battery at 8 percent" for the 20 and, five seconds later, the
    # same sentence again for the 10.
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
        battery_reader=lambda: (8, "Discharging"),
    )
    mon.scan_networks_loop(cycles=3)
    assert [s for s in mon.voice.texts() if s.startswith("Battery")] == ["Battery at 8 percent"]


@pytest.mark.parametrize("reading", [(15, "Charging"), (5, "Full"), (15, "Not charging"), None])
def test_no_battery_warning_while_charging_or_without_a_battery(net, tmp_path, reading):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
        battery_reader=lambda: reading,
    )
    mon.scan_networks_loop(cycles=2)
    assert not any(s.startswith("Battery") for s in mon.voice.texts())


def test_the_default_battery_reader_is_the_systems(net, tmp_path):
    from enodia import system

    mon = WifiMonitor(voice=RecordingVoice(), log=NetworkLog(tmp_path / "n.jsonl"))
    assert mon._battery is system.battery


def test_a_name_shared_by_several_access_points_is_said_once(mon, net):
    # Nine open access points of one bus terminal, one SSID: heard in Tres Cruces, once.
    net.essid = None
    net.aps = [ap(f"net{i}", bssid=f"aa:bb:cc:dd:ee:{i:02x}") for i in range(5)] + [
        ap("#Tres Cruces WiFi", bssid=f"aa:bb:cc:dd:ff:{i:02x}", security="open") for i in range(9)
    ]
    mon.scan_networks()
    said = mon.voice.texts()
    assert "14 new networks" in said and "9 open" in said
    assert said.count("#Tres Cruces WiFi") == 1


def test_the_per_cycle_status_is_marked_as_such(net, tmp_path):
    class Listening(RecordingVoice):
        def __init__(self):
            super().__init__()
            self.status = []

        def say(self, text, lang="en-US", silent=False, **kwargs):
            super().say(text, lang, silent)
            if kwargs.get("status"):
                self.status.append(text)

    mon = WifiMonitor(
        voice=Listening(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        speak_status=True,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )
    net.aps = [ap("Home")]
    mon.scan_networks_loop(cycles=2)
    status = mon.voice.status
    assert "Scanning" in status and "Signal quality is 62" in status
    assert any(s.endswith("seconds") for s in status)
    assert "Now connected to" not in status and "New network found" not in status


def test_say_signal_speaks_the_signal_quality(net, tmp_path):
    # 1.7 seconds of a number that seldom changes: off unless asked for, even with --say-status.
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        speak_signal=True,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )
    mon.scan_networks()
    mon.scan_networks()
    assert ("Signal quality is 62", "en-US", False) in mon.voice.said
    assert ("Scanning", "en-US", True) in mon.voice.said  # without --say-status it stays quiet


# --- the time on a fixed beat -----------------------------------------------------


class Listening(RecordingVoice):
    """Records whether each utterance came in as status."""

    def __init__(self):
        super().__init__()
        self.status_of = {}

    def say(self, text, lang="en-US", silent=False, **kwargs):
        super().say(text, lang, silent)
        self.status_of[text] = kwargs.get("status", False)


def test_say_time_every_keeps_a_fixed_beat_as_an_event(net, tmp_path):
    # Cycles start at 0, 5, 10, 15, 20 s. Every 12 s: said at 0 and at 15.
    starts = iter([0.0, 0.0, 5.0, 5.0, 10.0, 10.0, 15.0, 15.0, 20.0])
    mon = WifiMonitor(
        voice=Listening(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        say_time_every=12,
        sleep=lambda seconds: None,
        clock=lambda: next(starts),
    )
    mon.scan_networks_loop(cycles=5)
    times = [text for text, _, silent in mon.voice.said if text.endswith("seconds") and not silent]
    assert len(times) == 2
    assert all(mon.voice.status_of[t] is False for t in times)  # an event: never skipped


def test_say_time_every_replaces_the_per_cycle_time(net, tmp_path):
    starts = iter([0.0, 0.0, 5.0, 5.0, 10.0])
    mon = WifiMonitor(
        voice=Listening(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        speak_status=True,
        say_time_every=60,
        sleep=lambda seconds: None,
        clock=lambda: next(starts),
    )
    mon.scan_networks_loop(cycles=3)
    times = [text for text, _, _ in mon.voice.said if text.endswith("seconds")]
    assert len(times) == 1  # only one, the one on the beat, not three
    assert mon.voice.status_of["Scanning"] is True  # and "Scanning" is still a status


def test_without_say_time_every_the_time_is_status_once_per_cycle(net, tmp_path):
    mon = WifiMonitor(
        voice=Listening(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        speak_status=True,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )
    mon.scan_networks_loop(cycles=3)
    times = [text for text, _, _ in mon.voice.said if text.endswith("seconds")]
    assert len(times) == 3 and all(mon.voice.status_of[t] is True for t in times)


# --- quiet: the time, the marks and the failures, nothing else -----------------------


def quiet_monitor(net, tmp_path, **kwargs):
    return WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        quiet=True,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
        **kwargs,
    )


def test_quiet_says_the_time_and_nothing_about_networks(net, tmp_path):
    mon = quiet_monitor(net, tmp_path)
    net.aps = [ap("Home"), ap("Cafe libre", bssid="aa:bb:cc:dd:ee:02", security="open")]
    mon.scan_networks_loop(cycles=2)
    spoken = [text for text, _, silent in mon.voice.said if not silent]
    printed = [text for text, _, silent in mon.voice.said if silent]
    assert spoken and all(text.endswith("seconds") for text in spoken)  # only the time
    for text in ("Scanning", "Now connected to", "Home", "2 new networks", "Cafe libre"):
        assert text in printed  # impreso, no dicho


def test_quiet_still_says_marks_and_failures(net, tmp_path, capsys):
    mon = quiet_monitor(net, tmp_path)
    mon.mark()
    net.scan_error = RuntimeError("daemon gone")
    mon.scan_networks()
    net.scan_error = None
    net.aps = [ap("Home")]
    mon.scan_networks()  # "Scanning again", which closes the failure
    net.blocked = "hard"
    mon.scan_networks()
    spoken = [text for text, _, silent in mon.voice.said if not silent]
    assert "Mark 1" in spoken and "Scan failed on wlan0" in spoken
    assert "Scanning again on wlan0" in spoken and "Radio blocked on wlan0" in spoken


def test_quiet_with_a_fixed_beat_says_the_time_on_the_beat(net, tmp_path):
    starts = iter([0.0, 0.0, 5.0, 5.0, 10.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        quiet=True,
        say_time_every=60,
        sleep=lambda seconds: None,
        clock=lambda: next(starts),
    )
    mon.scan_networks_loop(cycles=3)
    spoken = [text for text, _, silent in mon.voice.said if not silent]
    assert len(spoken) == 1 and spoken[0].endswith("seconds")


def test_no_hour_silences_the_time_even_in_quiet(net, tmp_path):
    mon = quiet_monitor(net, tmp_path, speak_time=False)
    net.aps = [ap("Home")]
    mon.scan_networks_loop(cycles=2)
    mon.mark()
    spoken = [text for text, _, silent in mon.voice.said if not silent]
    assert spoken == ["Mark 1"]  # nothing but the mark
    assert any(text.endswith("seconds") for text, _, silent in mon.voice.said if silent)


def test_no_hour_with_say_status_keeps_scanning_but_not_the_time(net, tmp_path):
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        speak_status=True,
        speak_time=False,
        sleep=lambda seconds: None,
        clock=lambda: 0.0,
    )
    mon.scan_networks_loop(cycles=2)
    spoken = [text for text, _, silent in mon.voice.said if not silent]
    assert "Scanning" in spoken and not any(text.endswith("seconds") for text in spoken)


def test_no_hour_prints_the_beat_without_saying_it(net, tmp_path):
    starts = iter([0.0, 0.0, 5.0])
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        say_time_every=60,
        speak_time=False,
        sleep=lambda seconds: None,
        clock=lambda: next(starts),
    )
    mon.scan_networks_loop(cycles=2)
    times = [(text, silent) for text, _, silent in mon.voice.said if text.endswith("seconds")]
    assert times and all(silent for _, silent in times)


def test_every_scan_of_a_cycle_is_stamped_with_that_cycle(mon, net):
    # Which records belong to one look at one place is the loop's to say. The
    # clock cannot: it has one second of resolution, and a cycle that straddles
    # a second would come apart afterwards.
    net.interfaces = ["wlan0", "wlan1"]
    net.aps = [ap("Home")]
    mon.scan_networks()
    mon.scan_networks()
    scans = [r for r in log_blocks(mon) if r.is_scan]
    assert [(r.cycle, r.interface) for r in scans] == [
        (1, "wlan0"),
        (1, "wlan1"),
        (2, "wlan0"),
        (2, "wlan1"),
    ]


def test_cycles_carry_on_from_the_log_instead_of_starting_again(net, tmp_path):
    # A restart that writes into a log which already has cycles in it: without
    # this, its first cycle and the first cycle before the restart are one
    # cycle, and the reconciliation folds two places ten minutes apart into a
    # single scan at the earlier of them.
    log = tmp_path / "n.jsonl"
    log.write_text(
        '{"time": "2026-09-05T20:00:00-03:00", "event": "scan", "cycle": 57, "networks": []}\n'
    )
    net.aps = [ap("Home")]
    mon = WifiMonitor(voice=RecordingVoice(), log=NetworkLog(log), sleep=lambda seconds: None)
    mon.scan_networks()
    assert [r.cycle for r in read_log(log) if r.is_scan] == [57, 58]


def test_a_fresh_log_starts_its_cycles_at_one(net, tmp_path):
    net.aps = [ap("Home")]
    mon = WifiMonitor(
        voice=RecordingVoice(), log=NetworkLog(tmp_path / "nuevo.jsonl"), sleep=lambda s: None
    )
    mon.scan_networks()
    assert [r.cycle for r in log_blocks(mon) if r.is_scan] == [1]


def test_a_broken_association_read_does_not_end_the_walk(mon, net, capsys):
    # Reading who you are joined to is a side question. The walk is the
    # scanning, and a D-Bus call for the association falling over used to end
    # the outing with a traceback while the scan itself was fine.
    def explode(interface):
        raise RuntimeError("association D-Bus failed")

    original = monitor.ifpeek.access_point_essid
    monitor.ifpeek.access_point_essid = explode
    try:
        net.aps = [ap("Home")]
        mon.scan_networks()
    finally:
        monitor.ifpeek.access_point_essid = original
    assert "Could not read the association of wlan0" in capsys.readouterr().out
    assert "scan" in log_events(mon)  # and the scan was made all the same


def test_a_hand_edited_cycle_does_not_stop_the_walk_from_starting(tmp_path, net):
    # The constructor reads the log to find out where the cycle numbers got to,
    # so a single poisoned line used to be enough for the monitor never to be
    # built. Nothing about an unreadable old record says the next scan cannot
    # be numbered: it carries on from the numbers it could read.
    log = tmp_path / "networks.jsonl"
    log.write_text(
        '{"time": "2026-09-05T17:00:00-03:00", "event": "scan", "cycle": "oops", '
        '"networks": [{"ssid": "Vieja", "bssid": "aa:bb:cc:dd:ee:09"}]}\n'
        '{"time": "2026-09-05T17:00:05-03:00", "event": "scan", "cycle": 4, "networks": []}\n'
        '{"time": "2026-09-05T17:00:06-03:00", "event": "mark", "number": "oops"}\n'
        '{"time": "2026-09-05T17:00:07-03:00", "event": "mark", "number": 2}\n'
    )
    mon = WifiMonitor(
        voice=RecordingVoice(),
        log=NetworkLog(log),
        sleep=lambda seconds: None,
    )
    assert mon.resume_from_log() == 1
    assert mon.marks == 2
    mon.scan_networks()
    assert read_log(log)[-1].cycle == 5


def test_every_scan_of_one_run_says_which_walk_it_belongs_to(mon, net):
    mon.scan_networks()
    mon.scan_networks()
    walks = {record.outing for record in log_blocks(mon) if record.is_scan}
    assert len(walks) == 1 and None not in walks


def test_a_second_run_into_one_file_is_a_second_walk_unless_it_resumes(net, tmp_path):
    # `--log walk.jsonl` reused every week appends to the same pages, so one
    # file holds several walks and the clock cannot tell them apart. A restart
    # of the same walk is the other case, and --resume is what says which.
    path = tmp_path / "networks.jsonl"

    def started():
        return WifiMonitor(voice=RecordingVoice(), log=NetworkLog(path), sleep=lambda s: None)

    first = started()
    first.scan_networks()
    second = started()
    second.scan_networks()
    walks = [record.outing for record in read_log(path) if record.is_scan]
    assert len(walks) == 2 and walks[0] != walks[1]

    resumed = started()
    resumed.resume_from_log()
    resumed.scan_networks()
    assert [r.outing for r in read_log(path) if r.is_scan][-1] == walks[1]


def test_resuming_a_log_that_never_named_its_walk_keeps_the_new_name(net, tmp_path):
    path = tmp_path / "networks.jsonl"
    path.write_text(
        '{"time": "2026-09-05T17:00:00-03:00", "event": "scan", "cycle": 1, "networks": []}\n'
    )
    mon = WifiMonitor(voice=RecordingVoice(), log=NetworkLog(path), sleep=lambda s: None)
    fresh = mon.log.outing
    mon.resume_from_log()
    assert mon.log.outing == fresh


def test_a_button_mark_says_which_walk_it_belongs_to(mon, net):
    # Every run numbers its marks from one, so a file of two walks holds two
    # mark 1s and the reconciliation has to be able to tell them apart.
    mon.mark()
    mon.scan_networks()
    marks = [record for record in log_blocks(mon) if record.event == "mark"]
    assert len(marks) == 1
    assert marks[0].outing == mon.log.outing
    assert all(record.outing == mon.log.outing for record in log_blocks(mon))


def test_resuming_counts_on_from_this_walks_marks_and_not_the_files(net, tmp_path):
    # Every run numbers its marks from one, so an older walk in the same file
    # that reached mark 100 used to make this one carry on at 101, while the
    # paper in the operator's hand said 3.
    path = tmp_path / "networks.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({**row, "time": row["time"] + "-03:00"})
            for row in (
                {"time": "2026-09-17T17:00:00", "event": "mark", "number": 1, "outing": "vieja111"},
                {
                    "time": "2026-09-17T17:50:00",
                    "event": "mark",
                    "number": 100,
                    "outing": "vieja111",
                },
                {
                    "time": "2026-09-18T18:00:00",
                    "event": "mark",
                    "number": 1,
                    "outing": "nueva222",
                },
                {
                    "time": "2026-09-18T18:10:00",
                    "event": "mark",
                    "number": 2,
                    "outing": "nueva222",
                },
                {
                    "time": "2026-09-18T18:11:00",
                    "event": "scan",
                    "cycle": 1,
                    "outing": "nueva222",
                    "networks": [],
                },
            )
        )
        + "\n"
    )
    mon = WifiMonitor(voice=RecordingVoice(), log=NetworkLog(path), sleep=lambda s: None)
    mon.resume_from_log()
    assert mon.marks == 2
    assert mon.mark() == 3


def test_two_presses_read_together_keep_their_distance_in_the_log(mon, net, monkeypatch):
    # The end of the button's story. The debounce already knew the two presses
    # were two seconds apart, and then the log dated both of them to the moment
    # they were handled: two crossings at one second, and a block of no length.
    from enodia.button import EV_KEY, INPUT_EVENT, ButtonMarker

    marker = ButtonMarker([], on_press=mon.mark, debounce=1.0, clock=lambda: 100.0)
    read, write = os.pipe()
    os.write(
        write,
        INPUT_EVENT.pack(10, 0, EV_KEY, 164, 1) + INPUT_EVENT.pack(12, 0, EV_KEY, 164, 1),
    )
    os.close(write)
    try:
        marker._drain(read)
    finally:
        os.close(read)
    marks = [record for record in log_blocks(mon) if record.event == "mark"]
    assert [record.number for record in marks] == [1, 2]
    assert (marks[1].time - marks[0].time).total_seconds() == pytest.approx(2, abs=0.1)


def test_a_press_that_carries_no_time_is_still_written_at_the_moment_it_is_handled(mon, net):
    mon.mark()
    (record,) = [one for one in log_blocks(mon) if one.event == "mark"]
    assert record.time is not None


def test_a_batch_of_presses_is_written_against_one_reading_of_the_clock(tmp_path, monkeypatch):
    # Each mark dates itself from its own reading of the time of day, and the
    # callbacks before it have already moved that reading on. Two presses two
    # seconds apart came out three seconds apart whenever the pair straddled a
    # second boundary, which is a whole crossing's worth of error from rounding.
    from enodia.button import EV_KEY, INPUT_EVENT, ButtonMarker

    moments = iter(
        [
            datetime(2026, 9, 17, 12, 0, 1, 990000, tzinfo=TZ),
            datetime(2026, 9, 17, 12, 0, 2, 10000, tzinfo=TZ),
        ]
    )
    monkeypatch.setattr(
        netlog,
        "now_iso",
        lambda ago=0.0: (next(moments) - timedelta(seconds=ago)).isoformat(timespec="seconds"),
    )
    log = NetworkLog(tmp_path / "networks.jsonl")
    numbered = {"n": 0}

    def press(code, ago):
        numbered["n"] += 1
        log.record_mark(numbered["n"], code, ago)

    # The process clock moves by exactly the twenty milliseconds the first
    # callback took, which is what the anchor has to cancel.
    ticks = iter([0.0, 0.02])
    marker = ButtonMarker([], on_press=press, debounce=1.0, clock=lambda: next(ticks))
    read, write = os.pipe()
    os.write(
        write,
        INPUT_EVENT.pack(10, 0, EV_KEY, 164, 1) + INPUT_EVENT.pack(12, 0, EV_KEY, 164, 1),
    )
    os.close(write)
    try:
        marker._drain(read)
    finally:
        os.close(read)
    marks = [record.time for record in read_log(log.path) if record.event == "mark"]
    assert (marks[1] - marks[0]).total_seconds() == 2


def test_a_button_overrun_is_said_and_written_down(mon, net):
    # A press that never arrived is a crossing that never arrived, and the
    # numbers said afterwards carry on as if nothing had gone missing, so the
    # paper and the log agree with each other and both are short a corner.
    marker = ButtonMarker([], debounce=0.0)
    mon.use_button(marker)
    assert marker.on_lost_events is not None
    marker.on_lost_events()
    (record,) = [one for one in log_blocks(mon) if one.event == "button_lost"]
    assert record.reason == "SYN_DROPPED"
    assert "Button overflow, a mark may be missing" in mon.voice.texts()
    marker.close()


def test_a_button_that_already_says_it_lost_events_is_left_alone(mon, net):
    told = []
    marker = ButtonMarker([], debounce=0.0, on_lost_events=lambda: told.append("mine"))
    mon.use_button(marker)
    marker.on_lost_events()
    assert told == ["mine"]
    assert "Button overflow, a mark may be missing" not in mon.voice.texts()
    assert not mon.log.path.exists()  # and nothing was written in its name
    marker.close()


class HurriedVoice(RecordingVoice):
    """Also remembers which utterances were marked urgent."""

    def __init__(self):
        super().__init__()
        self.urgent = {}

    def say(self, text, lang="en-US", silent=False, **kwargs):
        super().say(text, lang, silent)
        self.urgent[text] = kwargs.get("urgent", False)


def test_what_is_of_the_walk_itself_waits_for_no_name(net, tmp_path):
    # The good news with the bad: a scan that is back, said after the names, would be
    # heard after the next one that failed.
    net.aps = [ap("Home"), ap("Cafe", bssid="aa:bb:cc:dd:ee:02")]
    ticks, boot = iter([0.0, 0.0, 5.0, 5.0, 10.0]), iter([100.0, 105.0, 710.0])
    mon = WifiMonitor(
        voice=HurriedVoice(),
        log=NetworkLog(tmp_path / "n.jsonl"),
        sleep=lambda seconds: None,
        clock=lambda: next(ticks),
        boot_clock=lambda: next(boot),
        battery_reader=lambda: (8, "Discharging"),
        say_time_every=60,
        speak_time=True,
    )
    mon.actual_time = lambda: "17 hours"
    mon.scan_networks_loop(cycles=3)
    mon.mark()
    mon.button_overran()
    button = SimpleNamespace(on_lost=None, on_lost_events=None, start=lambda: None)
    mon.use_button(button)
    button.on_lost("/dev/input/event0")
    mon.scan_failed("wlan0", "no")
    for _ in range(monitor.SCAN_FAILURE_REMINDER):
        mon.scan_failed("wlan0", "no")
    mon.scan_recovered("wlan0")
    mon.no_card("none")
    urgent = {text for text, is_so in mon.voice.urgent.items() if is_so}
    assert urgent == {
        "17 hours",
        "Battery at 8 percent",
        "The laptop slept for 10 minutes",
        "Mark 1",
        "Button overflow, a mark may be missing",
        "Button lost",
        "Scan failed on wlan0",
        "Still no scan on wlan0",
        "Scanning again on wlan0",
        "Interface not found.",
    }
    # Said ahead of the names of the cycle before, it would have them taken for its own.
    others = mon.voice.urgent.keys() - urgent
    assert {"Now connected to", "Home", "2 new networks", "Cafe"} <= others
