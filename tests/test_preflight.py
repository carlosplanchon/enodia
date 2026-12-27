"""Tests for the preflight. ifpeek is stood in for; every file root is temporary."""

import ctypes
import os
import subprocess
import time
from contextlib import nullcontext
from pathlib import Path
from typing import ClassVar

import pytest
from conftest import as_root
from ifpeek import WifiDaemon, WifiScan

from enodia import preflight, system
from enodia.button import ButtonMarker, InputDevice
from enodia.preflight import (
    FAIL,
    OK,
    WARN,
    Check,
    check_battery,
    check_button,
    check_channels,
    check_clock,
    check_gps,
    check_interfaces,
    check_lid,
    check_log,
    check_scan,
    check_scan_mac,
    check_voice,
    format_preflight,
    run_preflight,
)
from enodia.voice import ESpeak, VoiceController, VoiceError, VoiceUnavailable


class Radio:
    def __init__(self, interfaces=("wlan0",), blocked=(None,), networks=3, error=None):
        self.interfaces, self.blocked, self.networks, self.error = (
            list(interfaces),
            dict(zip(interfaces, blocked, strict=False)),
            networks,
            error,
        )

    def install(self, monkeypatch):
        monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", lambda: list(self.interfaces))
        monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", lambda i: self.blocked.get(i))

        def scan(interface=None, fresh=False, frequencies=None):
            if self.error:
                raise self.error
            return WifiScan([object()] * self.networks, None)

        monkeypatch.setattr(preflight.ifpeek, "wifi_scan", scan)
        daemons(monkeypatch, **dict.fromkeys(self.interfaces, RuntimeError("no Wi-Fi daemon")))
        return self


def test_interfaces_radio_on_blocked_and_missing(monkeypatch):
    Radio().install(monkeypatch)
    assert check_interfaces() == Check("interfaces", OK, "wlan0 (radio on)")
    Radio(("wlan0", "wlan1"), (None, "soft")).install(monkeypatch)
    assert check_interfaces() == Check("interfaces", WARN, "wlan0 (radio on), wlan1 (soft blocked)")
    Radio(("wlan0",), ("hard",)).install(monkeypatch)
    assert check_interfaces() == Check("interfaces", FAIL, "wlan0 (hard blocked): no radio on")
    Radio(()).install(monkeypatch)
    assert check_interfaces().status == FAIL


def test_scan_ok_empty_refused_and_impossible(monkeypatch):
    Radio(networks=7).install(monkeypatch)
    assert check_scan() == Check("scan", OK, "wlan0: 7 networks found by a fresh scan")
    # A street with no Wi-Fi on it, which is worth a line and no reason to stay home:
    # the daemon scanned with the card, and says that it has it.
    Radio(networks=0).install(monkeypatch)
    daemons(monkeypatch, wlan0=WifiDaemon("iwd", "wlan0", False))
    assert check_scan() == Check("scan", WARN, "wlan0: the daemon scanned, but found no networks")
    Radio(error=PermissionError("not in group 'network'")).install(monkeypatch)
    failed = check_scan()
    assert failed.status == FAIL and "not in group" in failed.detail
    Radio(()).install(monkeypatch)
    assert check_scan() == Check("scan", FAIL, "nothing to scan with")


def test_the_preflight_tries_the_radios_the_walk_will_use(monkeypatch):
    # Checking whichever card the kernel lists first, when -i wlan1 says the
    # walk is on the other one, reports on a radio nobody is taking anywhere.
    Radio(("wlan0", "wlan1"), (None, None), networks=7).install(monkeypatch)
    assert check_interfaces(["wlan1"]).detail == "wlan1 (radio on)"
    assert check_scan(["wlan1"]).detail == "wlan1: 7 networks found by a fresh scan"


def test_one_radio_that_cannot_scan_is_a_warning_and_not_a_reason_to_stay_home(monkeypatch):
    # The monitor asks every interface and carries on with whichever answers.
    broken = Radio(("wlan0", "wlan1"), (None, None), networks=7)
    original = broken.install(monkeypatch)

    def scan(interface=None, fresh=False, frequencies=None):
        if interface == "wlan0":
            raise PermissionError("first radio broken")
        return WifiScan([object()] * 7, None)

    monkeypatch.setattr(preflight.ifpeek, "wifi_scan", scan)
    found = check_scan()
    assert found.status == WARN
    assert "wlan1: 7 networks" in found.detail and "wlan0: first radio broken" in found.detail
    assert original is broken


def test_a_card_the_daemon_does_not_have_is_no_radio_to_walk_with(monkeypatch):
    # A daemon asked to scan with a card it does not have answers as one that scanned and
    # heard nothing. With `-i` and a name typed wrong, the preflight said that the radio
    # was on, that the daemon scanned but found no networks, and that it was ready to go:
    # for a walk that wrote down a scan of nothing every cycle.
    Radio(("wlan0",), networks=0).install(monkeypatch)
    daemons(monkeypatch, wlan9=WifiDaemon("iwd", None, False))
    radios, scan = check_interfaces(["wlan9"]), check_scan(["wlan9"])
    assert radios == Check("interfaces", FAIL, "wlan9 (no such Wi-Fi interface): no radio on")
    assert scan == Check("scan", FAIL, "wlan9: iwd has no such interface to scan with")
    # And what to do about it says which names it could have been.
    for check in (radios, scan):
        assert check.step is not None and check.step.do.endswith(" It has wlan0.")
        assert "which wlan9 is not" in check.step.do and not check.step.run
    assert preflight.next_steps([radios, scan]) == [radios.step]


def test_a_card_that_is_there_beside_one_that_is_not_is_a_warning(monkeypatch):
    # As with a card that is blocked beside one that is not: the walk carries on with
    # whichever answers, and says of the other that it cannot scan.
    Radio(("wlan0",), networks=7).install(monkeypatch)
    daemons(
        monkeypatch, wlan0=WifiDaemon("iwd", "wlan0", False), wlan9=WifiDaemon("iwd", None, False)
    )

    def scan(interface=None, fresh=False, frequencies=None):
        return WifiScan([object()] * 7 if interface == "wlan0" else [], None)

    monkeypatch.setattr(preflight.ifpeek, "wifi_scan", scan)
    radios, found = check_interfaces(["wlan0", "wlan9"]), check_scan(["wlan0", "wlan9"])
    assert radios.status == WARN
    assert radios.detail == "wlan0 (radio on), wlan9 (no such Wi-Fi interface)"
    assert found.status == WARN
    assert found.detail == (
        "wlan0: 7 networks found by a fresh scan, wlan9: iwd has no such interface to scan with"
    )


def test_a_card_of_the_machine_that_the_daemon_does_not_scan_with_cannot_scan(monkeypatch):
    # One that the kernel has and the daemon does not run: no name typed wrong, so what
    # to do about it is to see what the daemon says.
    Radio(("wlan0", "wlan1"), (None, None), networks=0).install(monkeypatch)
    daemons(monkeypatch, wlan1=WifiDaemon("iwd", None, False))
    assert check_interfaces(["wlan1"]) == Check("interfaces", OK, "wlan1 (radio on)")
    scan = check_scan(["wlan1"])
    assert scan == Check("scan", FAIL, "wlan1: iwd has no such interface to scan with")
    assert scan.step is not None and scan.step.run == (
        "systemctl status iwd NetworkManager wpa_supplicant",
    )


def test_a_kernel_that_cannot_be_asked_which_cards_there_are_names_none_missing(monkeypatch):
    # Not knowing which cards there are is not knowing that one is missing.
    Radio(("wlan0",), networks=0).install(monkeypatch)
    daemons(monkeypatch, wlan9=WifiDaemon("iwd", None, False))

    def refuse():
        raise OSError("netlink refused")

    monkeypatch.setattr(preflight.ifpeek, "get_wifi_interfaces", refuse)
    assert check_interfaces(["wlan9"]) == Check("interfaces", OK, "wlan9 (radio on)")
    scan = check_scan(["wlan9"])
    assert scan.status == FAIL and scan.step is not None and scan.step.run


def daemons(monkeypatch, **answers):
    """`ifpeek.wifi_daemon` answering for each interface: a WifiDaemon, or an
    exception to raise."""

    def wifi_daemon(interface=None):
        answer = answers[interface]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(preflight.ifpeek, "wifi_daemon", wifi_daemon)


def test_channels_are_ok_where_the_daemon_sweeps_the_ones_it_is_asked_for(monkeypatch):
    Radio(("wlan0", "wlan1"), (None, None)).install(monkeypatch)
    daemons(
        monkeypatch,
        wlan0=preflight.ifpeek.WifiDaemon("iwd", "wlan0", True),
        wlan1=preflight.ifpeek.WifiDaemon("wpa_supplicant", "wlan1", True),
    )
    assert check_channels() == Check(
        "channels",
        OK,
        "wlan0: iwd in developer mode sweeps the channels it is asked for, "
        "wlan1: wpa_supplicant sweeps the channels it is asked for",
    )


def test_a_daemon_that_sweeps_every_channel_is_a_warning_with_what_to_do(monkeypatch):
    # The walk goes on at the pace of --sweep all there: nothing to stay home for.
    Radio(("wlan0", "wlan1", "wlan2", "wlan3"), (None,) * 4).install(monkeypatch)
    daemons(
        monkeypatch,
        wlan0=preflight.ifpeek.WifiDaemon("iwd", "wlan0", True),
        wlan1=preflight.ifpeek.WifiDaemon("iwd", "wlan1", False),
        wlan2=preflight.ifpeek.WifiDaemon("NetworkManager", "wlan2", False),
        wlan3=preflight.ifpeek.WifiDaemon("iwd", None, False),
    )
    found = check_channels()
    assert found.status == WARN
    assert found.detail == (
        "wlan0: iwd in developer mode sweeps the channels it is asked for, "
        "wlan1: iwd sweeps every channel whatever it is asked, unless it is started in "
        "developer mode (iwd -E), "
        "wlan2: NetworkManager sweeps every channel whatever it is asked, "
        "wlan3: iwd has no such interface to scan with. "
        "Where it cannot be told, the walk sweeps every channel, as --sweep all does"
    )


def test_a_daemon_that_cannot_be_asked_is_said_and_not_raised(monkeypatch):
    Radio().install(monkeypatch)
    daemons(monkeypatch, wlan0=RuntimeError("Scanning needs a Wi-Fi daemon on D-Bus"))
    found = check_channels()
    assert found.status == WARN and found.detail.startswith(
        "wlan0: Scanning needs a Wi-Fi daemon on D-Bus. "
    )
    Radio(()).install(monkeypatch)
    assert check_channels() == Check("channels", WARN, "nothing to scan with")


def test_the_channels_are_checked_only_for_a_walk_that_chooses_them(monkeypatch, tmp_path):
    Radio().install(monkeypatch)
    daemons(monkeypatch, wlan0=preflight.ifpeek.WifiDaemon("iwd", "wlan0", True))
    every = [check.name for check in run_preflight(None, None, "off", tmp_path / "l.jsonl")]
    busy = run_preflight(None, None, "off", tmp_path / "l.jsonl", sweep="busy")
    assert "channels" not in every
    assert [check.name for check in busy] == [*every[:5], "channels", *every[5:]]


class Engine:
    said: ClassVar[list[tuple[str, str]]] = []

    def say(self, text, lang="en-US"):
        Engine.said.append((text, lang))


class MissingEngine:
    def say(self, text, lang="en-US"):
        raise VoiceUnavailable("espeak-ng is not installed")


class EngineWithoutXx:
    """Installed, and exits with an error for a language it does not have, as espeak-ng does."""

    def say(self, text, lang="en-US"):
        if lang == "xx-XX":
            raise VoiceError("/usr/bin/espeak-ng exited with status 1")


def test_voice_actually_speaks(capsys):
    Engine.said.clear()
    assert check_voice(VoiceController(Engine()), aloud=True) == Check(
        "voice", OK, "Engine spoke en-US"
    )
    assert Engine.said == [("Testing English voice", "en-US")]
    assert check_voice(None).status == WARN
    assert check_voice(VoiceController()).status == WARN
    failed = check_voice(VoiceController(MissingEngine()), aloud=True)
    assert failed.status == FAIL and "not installed" in failed.detail


def test_voice_is_tried_in_every_language_the_walk_speaks():
    Engine.said.clear()
    found = check_voice(VoiceController(Engine()), ["en-US", "es-ES", "en-US"], aloud=True)
    assert found == Check("voice", OK, "Engine spoke en-US, es-ES")
    assert Engine.said == [
        ("Testing English voice", "en-US"),
        ("Testeando voz en español", "es-ES"),
    ]
    Engine.said.clear()
    check_voice(VoiceController(Engine()), ["de-DE"], aloud=True)
    assert Engine.said == [("Preflight", "de-DE")]


def test_an_engine_that_runs_and_fails_fails_the_check(capsys):
    # VoiceController.say keeps a walk going past a phrase the engine could not
    # say, and the check used to go through it: an espeak-ng asked for a
    # language it does not have exited with an error and was reported as having
    # spoken.
    found = check_voice(VoiceController(EngineWithoutXx()), ["en-US", "xx-XX"], aloud=True)
    assert found == Check(
        "voice", FAIL, "could not speak xx-XX: /usr/bin/espeak-ng exited with status 1"
    )
    assert capsys.readouterr().out == ""


def test_the_voice_is_tried_without_a_sound_unless_asked_aloud():
    class Quiet(Engine):
        tried: ClassVar[list[str]] = []

        def try_silently(self, lang="en-US"):
            self.tried.append(lang)
            if lang == "xx-XX":
                raise VoiceError("/usr/bin/espeak-ng exited with status 1")

    Engine.said.clear()
    voice = VoiceController(Quiet())
    found = check_voice(voice, ["en-US", "es-ES", "en-US"])
    assert found == Check(
        "voice", OK, "Quiet can speak en-US, es-ES. To hear it: --preflight --aloud"
    )
    assert Quiet.tried == ["en-US", "es-ES"] and Engine.said == []
    failed = check_voice(voice, ["xx-XX"])
    assert failed.status == FAIL and "could not speak xx-XX" in failed.detail


def test_an_engine_that_cannot_be_tried_in_silence_is_not_made_to_speak():
    Engine.said.clear()
    found = check_voice(VoiceController(Engine()))
    assert found.status == WARN and "Engine not tried" in found.detail
    assert Engine.said == []


def test_an_engine_that_cannot_be_started_fails_the_check_and_not_the_preflight(
    monkeypatch, tmp_path
):
    # It ended the preflight in a traceback, with none of the other lines printed.
    engine = tmp_path / "espeak-ng"
    engine.write_bytes(b"\x00\x01 no program")
    engine.chmod(0o755)
    monkeypatch.setattr("enodia.voice.shutil.which", lambda name: str(engine))
    found = check_voice(VoiceController(ESpeak()))
    assert found.status == FAIL
    assert found.detail.startswith(f"could not speak en-US: {engine} could not be run: ")


def test_a_voice_turned_off_is_not_a_missing_engine():
    assert check_voice(None).detail == "off, as asked: Enodia will print instead of speaking"
    assert "no speech engine" in check_voice(VoiceController()).detail


@pytest.fixture
def refused(monkeypatch):
    """A systemd that does not let Enodia keep the laptop awake, as it does not over SSH."""
    monkeypatch.setattr(preflight, "kept_awake", lambda: nullcontext("Access denied"))


def test_the_lid_is_no_trouble_where_enodia_can_keep_the_laptop_awake(monkeypatch, tmp_path):
    # Whatever logind was told to do about it, which it does not do meanwhile.
    conf = tmp_path / "logind.conf"
    conf.write_text("[Login]\nHandleLidSwitch=suspend\n")
    kept = check_lid(conf, ())
    assert kept == Check(
        "lid", OK, "Enodia keeps the laptop awake while it runs, with its lid shut too"
    )
    # A systemd before 257 lets the desktop suspend it all the same.
    monkeypatch.setattr(preflight, "desktop_may_suspend", lambda: True)
    older = check_lid(conf, ())
    assert older.status == OK and "check its power settings" in older.detail


def test_the_laptop_is_let_go_of_once_the_lid_has_been_checked(monkeypatch):
    went = []

    class Held:
        def __enter__(self):
            went.append("held")

        def __exit__(self, *exc_info):
            went.append("let go")

    monkeypatch.setattr(preflight, "kept_awake", Held)
    # And what logind would answer a desktop is asked in between, or it is about nothing.
    monkeypatch.setattr(preflight, "desktop_may_suspend", lambda: went.append("asked"))
    check_lid()
    assert went == ["held", "asked", "let go"]


def test_lid(tmp_path, refused):
    conf = tmp_path / "logind.conf"
    conf.write_text("[Login]\nHandleLidSwitch=ignore\n")
    assert check_lid(conf, ()).status == OK
    conf.write_text("[Login]\nHandleLidSwitch=suspend\n")
    assert check_lid(conf, ()).status == FAIL
    conf.write_text("[Login]\n")
    unset = check_lid(conf, ())
    assert unset.status == FAIL and "closing the lid suspends" in unset.detail
    assert "desktop environment" in unset.detail
    assert "does not let Enodia keep the laptop awake from here (Access denied)" in unset.detail
    assert "over SSH" in unset.step.do


def test_button_off_none_ok_and_denied(tmp_path, monkeypatch):
    import os

    assert check_button(None, "off") == Check("button", OK, "off")
    assert check_button(None, "auto").status == WARN
    fifo = tmp_path / "event4"
    os.mkfifo(fifo)
    assert check_button(ButtonMarker([fifo]), "auto") == Check("button", OK, str(fifo))
    missing = ButtonMarker([tmp_path / "nope"])
    assert check_button(missing, str(tmp_path / "nope")).status == FAIL
    assert check_button(missing, "auto").status == WARN
    from enodia import button as button_module

    monkeypatch.setattr(
        button_module.os, "open", lambda p, f: (_ for _ in ()).throw(PermissionError(13, "denied"))
    )
    denied = check_button(ButtonMarker([fifo]), "auto")
    assert denied.status == WARN and str(fifo) in denied.detail
    assert denied.detail.endswith("Without it, crossings go in the notebook by the spoken time")
    with_gps = check_button(ButtonMarker([fifo]), "auto", gps=True)
    assert with_gps.status == WARN and "--notebook-from-gps" in with_gps.detail
    assert "--notebook-from-gps" in check_button(None, "auto", gps=True).detail
    # One asked for by name is the button the operator counts on.
    assert check_button(ButtonMarker([fifo]), str(fifo), gps=True).status == FAIL


def receiving(monkeypatch, log="gps.jsonl", mode=3, age=0.4, eph=4.6):
    status = {
        "fix": {"mode": mode, "eph": eph},
        "positions": {"last_age_s": age},
        "log": log,
    }
    monkeypatch.setattr(preflight, "asterpipe_status", lambda: status)


def test_gps_logged_unlogged_late_and_absent(monkeypatch):
    assert check_gps() == Check("gps", OK, "not in use: asterpipe is not running")
    receiving(monkeypatch)
    assert check_gps() == Check("gps", OK, "a position within 5 m, logged to gps.jsonl")
    receiving(monkeypatch, eph=None)
    assert check_gps() == Check("gps", OK, "a position, logged to gps.jsonl")
    receiving(monkeypatch, log=None)
    unlogged = check_gps()
    assert unlogged.status == WARN and "without --log" in unlogged.detail
    receiving(monkeypatch, mode=1)
    assert check_gps() == Check("gps", WARN, "asterpipe has no position yet")
    receiving(monkeypatch, age=None, log=None)
    both = check_gps().detail
    assert both.startswith("asterpipe has no position yet, and") and "--log" in both
    receiving(monkeypatch, age=40.0)
    late = check_gps()
    assert late.status == WARN and late.detail.startswith("the last position came 40 s")
    monkeypatch.setattr(preflight, "asterpipe_status", dict)
    assert check_gps().status == WARN and "cannot be read" in check_gps().detail


def test_the_button_line_counts_on_a_gps_only_when_it_is_logged(monkeypatch, tmp_path):
    Radio().install(monkeypatch)

    def button_line():
        checks = run_preflight(None, None, "auto", tmp_path / "l.jsonl")
        return next(one.detail for one in checks if one.name == "button")

    assert "spoken time" in button_line()
    receiving(monkeypatch, log=None)
    assert "spoken time" in button_line()
    receiving(monkeypatch)
    assert "--notebook-from-gps" in button_line()


def test_asterpipe_is_asked_how_it_is_doing(monkeypatch):
    monkeypatch.setattr(system.shutil, "which", lambda name: None)
    assert system.asterpipe_status() is None
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/usr/bin/{name}")

    def answering(code=0, out="", error=None):
        def run(argv, **kwargs):
            assert argv == ["/usr/bin/asterpipe", "status", "--json"]
            if error is not None:
                raise error
            return subprocess.CompletedProcess(argv, code, out)

        monkeypatch.setattr(system.subprocess, "run", run)
        return system.asterpipe_status()

    assert answering(1, "asterpipe up is not running.") is None
    assert answering(out='{"log": null}') == {"log": None}
    assert answering(out="{") == answering(out="[]") == {}
    # And what goes deeper than is read is not an answer either, nor the end of the check.
    assert answering(out='{"log": ' + "[" * 200_000 + "]" * 200_000 + "}") == {}
    assert answering(error=subprocess.TimeoutExpired("asterpipe", 10)) == {}
    assert answering(error=OSError("not a program")) == {}


def supply(root, percent, status="Discharging"):
    (root / "BAT0").mkdir(parents=True)
    (root / "BAT0" / "type").write_text("Battery\n")
    (root / "BAT0" / "capacity").write_text(f"{percent}\n")
    (root / "BAT0" / "status").write_text(f"{status}\n")
    return root


def test_battery_levels(tmp_path):
    assert check_battery(supply(tmp_path / "a", 87)) == Check("battery", OK, "87%, discharging")
    assert check_battery(supply(tmp_path / "b", 35)).status == WARN
    low = check_battery(supply(tmp_path / "c", 12))
    assert low.status == FAIL and "not enough" in low.detail
    assert check_battery(tmp_path / "none").status == WARN


def test_log_explicit_or_per_outing(tmp_path, monkeypatch):
    assert check_log(tmp_path / "mine.jsonl") == Check("log", OK, str(tmp_path / "mine.jsonl"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    fresh = check_log(None)
    assert fresh.status == OK and fresh.detail.startswith("new outing: ")
    assert str(tmp_path / "xdg" / "enodia") in fresh.detail


def test_log_directory_that_cannot_be_made(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setenv("XDG_DATA_HOME", str(blocker))  # a file where a directory must go
    assert check_log(None).status == FAIL


@pytest.mark.parametrize(
    ("synchronized", "age", "status", "said"),
    [
        (True, 720.0, OK, "synchronized, 12 minutes ago"),
        (True, None, OK, "synchronized"),  # chrony, say, which leaves no such file
        (True, 200_000.0, OK, "synchronized"),  # and a file from when it was timesyncd
        (False, 720.0, WARN, "not synchronized, so it may jump"),
        (None, None, WARN, "the kernel does not say"),
    ],
)
def test_the_clock_is_a_warning_at_most(monkeypatch, synchronized, age, status, said):
    monkeypatch.setattr(preflight, "clock_synchronized", lambda: synchronized)
    monkeypatch.setattr(preflight, "since_last_sync", lambda: age)
    found = check_clock()
    assert (found.name, found.status) == ("clock", status)
    assert found.detail.startswith(said) and (status == WARN or found.detail == said)


def test_what_the_kernel_says_of_its_clock(monkeypatch):
    class Libc:
        def __init__(self, answer, error=0):
            self.answer, self.error = answer, error

        def adjtimex(self, timex):
            timex._obj.maxerror = self.error
            return self.answer

    assert system.clock_synchronized() in (True, False)  # the real one
    for libc, expected in (
        (Libc(0, 25_000), True),
        (Libc(5, 16_000_000), False),
        (Libc(5, 25_000), True),  # flagged, and its error still counted: timedatectl says yes
        (Libc(-1), None),
        (object(), None),  # a C library without the call
    ):
        monkeypatch.setattr(ctypes, "CDLL", lambda _name, libc=libc: libc)
        assert system.clock_synchronized() is expected


def test_the_last_synchronization_is_when_its_file_was_touched(tmp_path):
    mark = tmp_path / "synchronized"
    assert system.since_last_sync(mark) is None
    mark.touch()
    now = time.time()
    os.utime(mark, (now - 90, now - 90))
    assert system.since_last_sync(mark) == pytest.approx(90, abs=5)
    os.utime(mark, (now + 900, now + 900))  # the clock went back since
    assert system.since_last_sync(mark) is None


def test_run_and_format(tmp_path, monkeypatch, refused):
    monkeypatch.setattr(preflight, "clock_synchronized", lambda: True)
    Radio().install(monkeypatch)
    conf = tmp_path / "logind.conf"
    conf.write_text("[Login]\nHandleLidSwitch=ignore\n")
    checks = run_preflight(
        VoiceController(Engine()),
        None,
        "off",
        tmp_path / "log.jsonl",
        lid_conf=conf,
        lid_dropins=(),
        battery_root=supply(tmp_path / "power", 90),
        aloud=True,
    )
    assert [c.name for c in checks] == [
        "interfaces",
        "scan",
        "voice",
        "lid",
        "scan mac",
        "button",
        "gps",
        "clock",
        "battery",
        "log",
    ]
    assert [c.name for c in checks if c.status != OK] == ["scan mac"]  # no known daemon
    report = format_preflight(checks)
    assert report.endswith("Ready to go.") and "OK    interfaces  wlan0 (radio on)" in report

    conf.write_text("[Login]\n")
    checks = run_preflight(
        None,
        None,
        "auto",
        None,
        lid_conf=conf,
        lid_dropins=(),
        battery_root=supply(tmp_path / "low", 9),
    )
    report = format_preflight(checks)
    assert report.endswith("Do not go: lid, battery.")


def test_color_paints_status_and_verdict():
    checks = [Check("scan", OK, "fine"), Check("lid", FAIL, "suspends")]
    plain = format_preflight(checks)
    assert "\033[" not in plain
    painted = format_preflight(checks, color=True)
    assert "\033[32mOK   \033[0m scan" in painted
    assert "\033[31mFAIL \033[0m lid" in painted
    assert painted.endswith("\033[1m\033[31mDo not go: lid.\033[0m")
    assert format_preflight([checks[0]], color=True).endswith("\033[1m\033[32mReady to go.\033[0m")


def test_log_check_uses_the_directory_given(tmp_path):
    outings = tmp_path / "paseos"
    fresh = check_log(None, outings)
    assert fresh.status == OK and fresh.detail.startswith(f"new outing: {outings}/")


def test_log_check_continues_a_recent_log_only_when_asked(tmp_path, monkeypatch):
    import os
    import time

    Radio().install(monkeypatch)

    outings = tmp_path / "paseos"
    outings.mkdir()
    recent = outings / "2026-09-14T17-00-00.jsonl"
    recent.write_text("{}\n")
    os.utime(recent, times=(time.time() - 60,) * 2)  # written a minute ago
    assert check_log(None, outings).detail.startswith("new outing: ")
    assert check_log(None, outings, resume=True).detail == f"continuing {recent}"
    assert run_preflight(None, None, "off", None, log_dir=outings, resume=True)[-1].detail == (
        f"continuing {recent}"
    )


class TestScanMac:
    """What the daemons were told about the address a scan goes out under."""

    def _where(self, tmp_path, value=None, iwd=None):
        lib, etc = tmp_path / "lib", tmp_path / "etc"
        lib.mkdir(parents=True, exist_ok=True)
        etc.mkdir(parents=True, exist_ok=True)
        conf = tmp_path / "NetworkManager.conf"
        conf.write_text("[device]\n" + (f"wifi.scan-rand-mac-address={value}\n" if value else ""))
        where = tmp_path / "iwd.conf"
        if iwd:
            where.write_text(f"[General]\nAddressRandomization={iwd}\n")
        return {
            "nm_conf": conf,
            "nm_before": (lib,),
            "nm_after": (etc,),
            "nm_intern": tmp_path / "intern.conf",
            "iwd_conf": where,
        }

    def test_nothing_configured_at_all_is_unknown_and_not_an_ok(self, tmp_path):
        # Scanning also works through wpa_supplicant, which leaves neither of
        # these files behind. Answering with NetworkManager's default would be
        # answering for a daemon that may not be the one running, which is the
        # failure this check exists to catch.
        found = check_scan_mac(**self._where(tmp_path))
        assert found.status == WARN
        assert found.detail.startswith("unknown: no NetworkManager or iwd configuration found")
        assert "wpa_supplicant" in found.detail

    def test_randomisation_turned_off_is_a_warning_that_says_what_it_costs(self, tmp_path):
        found = check_scan_mac(**self._where(tmp_path, value="no"))
        assert found.status == WARN
        assert "wifi.scan-rand-mac-address=no" in found.detail
        assert "under this card's own address" in found.detail
        assert "Only the daemon you actually run" not in found.detail

    def test_iwd_is_reported_as_the_interface_address_and_not_as_the_scan(self, tmp_path):
        # iwd documents AddressRandomization as the address the interface uses.
        # Saying it is what NetworkManager's scanning setting controls would
        # claim more than the manual does.
        found = check_scan_mac(**self._where(tmp_path, iwd="disabled"))
        assert found.status == WARN
        assert "about the address the interface uses" in found.detail
        assert "not established here, so check that yourself" in found.detail
        assert "goes out under this card's own address" not in found.detail

    def test_two_daemons_configured_at_once_says_only_one_is_yours(self, tmp_path):
        found = check_scan_mac(**self._where(tmp_path, value="no", iwd="disabled"))
        assert found.status == WARN
        assert "Only the daemon you actually run is about you." in found.detail

    def test_only_networkmanager_earns_the_word_randomised(self, tmp_path):
        # And only on its own. iwd's setting is about the interface address, and
        # what it does for scanning is not something this has a source for, so
        # it is never half of an OK either.
        found = check_scan_mac(**self._where(tmp_path, value="yes"))
        assert found.status == OK
        assert found.detail == "NetworkManager randomises it (wifi.scan-rand-mac-address=yes)"

        both = check_scan_mac(**self._where(tmp_path, value="yes", iwd="network"))
        assert both.status == WARN
        assert "AddressRandomization=network" in both.detail
        assert "not established here" in both.detail

    def test_a_value_that_is_neither_a_yes_nor_a_no_is_not_a_yes(self, tmp_path):
        # The setting is a boolean. Reading anything that is not an off as an on
        # turned `wifi.scan-rand-mac-address=banana` into a green line saying
        # the scans are randomised, which is the answer this exists not to give.
        found = check_scan_mac(**self._where(tmp_path, value="banana"))
        assert found.status == WARN
        assert "neither of the values it takes" in found.detail
        for yes in ("yes", "true", "1", "on"):
            assert check_scan_mac(**self._where(tmp_path, value=yes)).status == OK
        for no in ("no", "false", "0", "off"):
            assert check_scan_mac(**self._where(tmp_path, value=no)).status == WARN

    def test_device_sections_that_disagree_are_reported_and_not_collapsed(self, tmp_path):
        where = self._where(tmp_path)
        where["nm_conf"].write_text(
            "[device-wlan0]\nwifi.scan-rand-mac-address=yes\n"
            "[device-wlan1]\nwifi.scan-rand-mac-address=no\n"
        )
        found = check_scan_mac(**where)
        assert found.status == WARN
        assert "[device-wlan0]=yes, [device-wlan1]=no" in found.detail
        assert "depends on match-device and is not read here" in found.detail

    def test_iwd_does_it_unless_it_was_told_not_to(self, tmp_path):
        # Whatever the interface's own address is made of, and whatever a
        # NetworkManager that is not the one scanning was told.
        for iwd in (None, "disabled", "network"):
            where = self._where(tmp_path, value="no", iwd=iwd)
            assert check_scan_mac("iwd", **where).status == OK
        for off in ("true", "TRUE", "1"):
            where["iwd_conf"].write_text(f"[Scan]\nDisableMacAddressRandomization={off}\n")
            found = check_scan_mac("iwd", **where)
            assert found.status == WARN and "own address" in found.detail
            assert "DisableMacAddressRandomization" in found.step.do
        for on in (
            "[Scan]\nDisableMacAddressRandomization=false\n",
            "[General]\nDisableMacAddressRandomization=true\n",
        ):
            where["iwd_conf"].write_text(on)
            assert check_scan_mac("iwd", **where).status == OK

    @as_root
    def test_an_iwd_file_that_cannot_be_read_is_not_an_ok(self, tmp_path):
        where = self._where(tmp_path, iwd="network")
        where["iwd_conf"].chmod(0o000)
        try:
            assert check_scan_mac("iwd", **where).status == WARN
            assert check_scan_mac("NetworkManager", **where).status == OK
        finally:
            where["iwd_conf"].chmod(0o600)

    def test_networkmanager_does_it_unless_it_was_told_not_to(self, tmp_path):
        found = check_scan_mac("NetworkManager", **self._where(tmp_path, iwd="disabled"))
        assert found.status == OK and "unless it is told not to" in found.detail
        off = check_scan_mac("NetworkManager", **self._where(tmp_path, value="no", iwd="once"))
        assert off.status == WARN and "iwd" not in off.detail

    def test_wpa_supplicant_is_named_and_not_answered_for(self, tmp_path):
        found = check_scan_mac("wpa_supplicant", **self._where(tmp_path, value="yes"))
        assert found.status == WARN and found.detail.startswith("wpa_supplicant scans")

    def test_the_daemon_asked_about_is_the_one_that_answers_for_every_card(self, monkeypatch):
        def one(name):
            return preflight.ifpeek.WifiDaemon(name, "x", False)

        Radio(("wlan0", "wlan1"), (None, None)).install(monkeypatch)
        assert preflight.scanning_daemon() is None
        daemons(monkeypatch, wlan0=one("iwd"), wlan1=one("iwd"))
        assert preflight.scanning_daemon() == "iwd"
        daemons(monkeypatch, wlan0=one("iwd"), wlan1=one("NetworkManager"))
        assert preflight.scanning_daemon() is None
        assert preflight.scanning_daemon(["wlan1"]) == "NetworkManager"

    def test_the_preflight_asks_about_it(self, monkeypatch, tmp_path):
        Radio().install(monkeypatch)
        names = [check.name for check in run_preflight(None, None, "off", tmp_path / "l.jsonl")]
        assert "scan mac" in names


def test_a_log_that_cannot_be_written_to_fails_before_the_walk(tmp_path):
    # Taking the path on trust is what lets a preflight pass and the first scan
    # of the outing fail, two hours later, with the screen shut in a bag.
    good = tmp_path / "walk.jsonl"
    assert check_log(good) == Check("log", OK, str(good))
    assert good.exists()  # really opened, not just looked at

    nowhere = tmp_path / "no-existe" / "walk.jsonl"
    found = check_log(nowhere)
    assert found.status == FAIL and "cannot be written to" in found.detail


def test_a_radio_switch_that_cannot_be_read_is_said_and_not_raised(monkeypatch):
    # A command whose whole job is to report has no business ending in a
    # traceback because one sysfs read went wrong.
    Radio().install(monkeypatch)

    def explode(interface):
        raise OSError("sysfs vanished")

    monkeypatch.setattr(preflight.ifpeek, "interface_rfkill", explode)
    assert check_interfaces() == Check(
        "interfaces", WARN, "wlan0 (switch unreadable: sysfs vanished): no radio known to be on"
    )

    Radio(("wlan0", "wlan1"), (None, None)).install(monkeypatch)
    monkeypatch.setattr(
        preflight.ifpeek, "interface_rfkill", lambda i: None if i == "wlan0" else explode(i)
    )
    mixed = check_interfaces()
    assert mixed.status == WARN
    assert mixed.detail == "wlan0 (radio on), wlan1 (switch unreadable: sysfs vanished)"


def test_a_configuration_file_behind_a_predicate_is_said_and_not_assumed(tmp_path):
    # Whether NetworkManager loads that file decides whether what it sets
    # applies, and the predicate depends on the daemon's version and its
    # environment, neither of which is read here.
    lib, etc = tmp_path / "lib", tmp_path / "etc"
    lib.mkdir(parents=True)
    etc.mkdir(parents=True)
    (lib / "10-base.conf").write_text("[device]\nwifi.scan-rand-mac-address=yes\n")
    (etc / "90-later.conf").write_text(
        "[.config]\nenable=env:TAG\n\n[device]\nwifi.scan-rand-mac-address=no\n"
    )
    found = check_scan_mac(
        nm_conf=tmp_path / "NetworkManager.conf",
        nm_before=(lib,),
        nm_after=(etc,),
        nm_intern=tmp_path / "intern.conf",
        iwd_conf=tmp_path / "iwd.conf",
    )
    assert found.status == WARN
    assert "90-later.conf" in found.detail
    assert "is not established" in found.detail


@as_root
def test_a_lid_file_that_cannot_be_read_is_not_a_lid_that_is_safe(tmp_path, refused):
    # logind reads that file with its own privileges and this does not, so
    # reporting what the readable files said is a green line about a
    # configuration that may not be the machine's.
    conf = tmp_path / "logind.conf"
    conf.write_text("[Login]\nHandleLidSwitch=ignore\n")
    dropins = tmp_path / "conf.d"
    dropins.mkdir()
    (dropins / "10-base.conf").write_text("[Login]\nHandleLidSwitch=ignore\n")
    private = dropins / "90-private.conf"
    private.write_text("[Login]\nHandleLidSwitch=suspend\n")
    private.chmod(0o000)
    try:
        found = check_lid(conf=conf, dropins=(dropins,))
    finally:
        private.chmod(0o600)
    assert found.status == WARN
    assert "90-private.conf" in found.detail
    assert "cannot say" in found.detail


class TestScanMacFalseGreens:
    """The three ways a privacy check could come back green and be wrong."""

    def _where(self, tmp_path, main):
        (tmp_path / "NetworkManager.conf").write_text(main)
        return {
            "nm_conf": tmp_path / "NetworkManager.conf",
            "nm_before": (),
            "nm_after": (),
            "nm_intern": tmp_path / "intern.conf",
            "iwd_conf": tmp_path / "iwd.conf",
        }

    def test_the_setting_in_a_section_that_does_not_read_it_does_nothing(self, tmp_path):
        # The key parses in any section and only does anything in a device one,
        # so the same line under [main] was reported as the machine's setting.
        found = check_scan_mac(**self._where(tmp_path, "[main]\nwifi.scan-rand-mac-address=yes\n"))
        assert found.status == WARN
        assert "not a section NetworkManager reads device properties from" in found.detail

    def test_a_mask_means_only_some_of_the_address_varies(self, tmp_path):
        # Confirmed against NetworkManager's manual: the mask fixes some bits of
        # the generated address and randomises only the rest.
        found = check_scan_mac(
            **self._where(
                tmp_path,
                "[device]\nwifi.scan-rand-mac-address=yes\n"
                "wifi.scan-generate-mac-address-mask=FF:FF:FF:FF:FF:FF\n",
            )
        )
        assert found.status == WARN
        assert "fixes some bits of the scanning address" in found.detail

    @as_root
    def test_a_file_that_cannot_be_read_is_not_a_file_that_says_nothing(self, tmp_path):
        etc = tmp_path / "etc"
        etc.mkdir()
        private = etc / "90-private.conf"
        private.write_text("[device]\nwifi.scan-rand-mac-address=no\n")
        private.chmod(0o000)
        where = self._where(tmp_path, "[device]\nwifi.scan-rand-mac-address=yes\n")
        where["nm_after"] = (etc,)
        try:
            found = check_scan_mac(**where)
        finally:
            private.chmod(0o600)
        assert found.status == WARN
        assert "90-private.conf (no permission to read it)" in found.detail
        assert "actually in force is not established" in found.detail


# --- what to do about it ---------------------------------------------------------


def device(path, name, *keys, bus=5):
    return InputDevice(path, name, frozenset({164, *keys}), bus)


KEYBOARD = (16, 30, 44)


@pytest.fixture
def denied(monkeypatch):
    from enodia import button as button_module

    def refuse(path, flags):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(button_module.os, "open", refuse)


def test_the_headset_is_named_and_the_keyboard_is_never_to_be_opened(denied):
    typed = device(Path("/dev/input/event3"), "AT Translated Set 2 keyboard", *KEYBOARD)
    headset = device(Path("/dev/input/event13"), "JBL TUNE760NC (AVRCP)")
    hotkeys = device(Path("/dev/input/event6"), "Intel HID events", bus=0x19)
    found = check_button(ButtonMarker([typed, hotkeys, headset]), "auto")
    assert "/dev/input/event13 (JBL TUNE760NC (AVRCP))" in found.detail
    assert found.step.fixes and not found.step.drops
    made, written, *read_again = found.step.run
    assert made == "sudo mkdir -p /run/udev/rules.d"
    assert written.endswith(" | sudo tee -a /run/udev/rules.d/70-enodia-JBL-TUNE760NC-AVRCP.rules")
    assert 'ATTRS{name}=="JBL TUNE760NC (AVRCP)"' in written
    # A keyboard that calls itself the same is still a keyboard.
    assert 'ENV{ID_INPUT_KEYBOARD}!="1"' in written
    assert read_again == [
        "sudo udevadm control --reload",
        "sudo udevadm trigger --settle /dev/input/event13",
    ]
    # With no headset connected what is there is the laptop's own, and is left alone. And so is
    # one that says nothing of itself: a rule for it would be a rule for all of them.
    unnamed = device(Path("/dev/input/event9"), "...")
    for others in ([typed], [hotkeys], [unnamed], [typed, hotkeys, unnamed]):
        alone = check_button(ButtonMarker(others), "auto").step
        assert "leave them as they are" in alone.do and not alone.fixes
        assert alone.run == ("enodia --button list",)
    # The same of a path that the kernel says nothing about.
    assert not check_button(ButtonMarker(["/dev/hidraw3"]), "/dev/hidraw3").step.fixes


def plugged_in(tmp_path):
    """The keys of a laptop and a headset, all of them there and to be read."""
    found = [
        device(tmp_path / "event3", "AT Translated Set 2 keyboard", *KEYBOARD, bus=0x11),
        device(tmp_path / "event6", "Intel HID events", bus=0x19),
        device(tmp_path / "event13", "JBL TUNE760NC (AVRCP)"),
    ]
    for one in found:
        os.mkfifo(one.path)
    return found


def test_a_headset_left_at_home_is_said_whatever_else_has_a_play_key(tmp_path):
    typed, hotkeys, headset = plugged_in(tmp_path)
    alone = check_button(ButtonMarker([typed, hotkeys]), "auto")
    assert alone == Check(
        "button",
        WARN,
        f"no headset button, only keyboard keys: {typed.path} (AT Translated Set 2 keyboard), "
        f"{hotkeys.path} (Intel HID events). Without one, crossings go in the notebook by the "
        "spoken time",
    )
    assert alone.step.do.startswith("Connect the headset") and not alone.step.fixes
    with_gps = check_button(ButtonMarker([typed, hotkeys]), "auto", gps=True)
    assert with_gps.status == WARN and "Without one, the corners can come from the GPS" in (
        with_gps.detail
    )
    # A keyboard that is not the laptop's is no headset either.
    plugged = device(typed.path, "USB Keyboard", *KEYBOARD, bus=3)
    assert check_button(ButtonMarker([plugged]), "auto").status == WARN
    # With the headset there, the line has all that the walk will hear.
    heard = check_button(ButtonMarker([typed, hotkeys, headset]), "auto")
    assert heard.status == OK and heard.step is None
    assert [one.name in heard.detail for one in (typed, hotkeys, headset)] == [True] * 3
    # And one asked for by its path is the one that was asked for.
    assert check_button(ButtonMarker([typed]), str(typed.path)).status == OK


def test_with_nothing_to_be_read_a_headset_left_at_home_is_the_same_line(tmp_path, denied):
    # What is missing is the headset and not a permission, least of all for the keyboard.
    typed, hotkeys, _ = plugged_in(tmp_path)
    alone = check_button(ButtonMarker([typed, hotkeys]), "auto")
    assert alone.status == WARN and alone.detail.startswith("no headset button, only keyboard keys")
    assert "permission" not in alone.detail


def test_a_keyboard_that_can_be_read_does_not_make_up_for_a_headset_that_cannot(
    tmp_path, monkeypatch
):
    typed, _, headset = plugged_in(tmp_path)
    really_open = os.open

    def refuse_the_headset(path, flags):
        if path == headset.path:
            raise PermissionError(13, "denied")
        return really_open(path, flags)

    monkeypatch.setattr(os, "open", refuse_the_headset)
    found = check_button(ButtonMarker([typed, headset]), "auto")
    assert found == Check(
        "button",
        WARN,
        f"no permission to read {headset.path} (JBL TUNE760NC (AVRCP)). Without it, crossings go "
        "in the notebook by the spoken time",
    )
    assert found.step.fixes and "JBL TUNE760NC (AVRCP)" in found.step.run[1]
    # One that is gone by now is not one that is forbidden.
    gone = check_button(ButtonMarker([typed, device(tmp_path / "event14", "Buds")]), "auto")
    assert gone.status == WARN and gone.step is None
    assert f"{tmp_path / 'event14'} (Buds) could not be opened" in gone.detail


def test_two_headsets_are_two_rules_and_two_of_one_name_are_one(denied):
    one = device(Path("/dev/input/event13"), "Buds (AVRCP)")
    same = device(Path("/dev/input/event14"), "Buds (AVRCP)")
    other = device(Path("/dev/input/event15"), "USB DAC", bus=3)
    step = check_button(ButtonMarker([one, same, other]), "auto").step
    # Each in a file of its own: one in /etc hides the one in /run that is called the same.
    assert [line.split("/")[-1] for line in step.run if line.startswith("printf")] == [
        "70-enodia-Buds-AVRCP.rules",
        "70-enodia-USB-DAC.rules",
    ]
    assert len(step.run) == 5
    assert step.run[-1].endswith(" /dev/input/event13 /dev/input/event14 /dev/input/event15")


@pytest.mark.parametrize(
    ("name", "written", "file"),
    [
        ("JBL TUNE760NC (AVRCP)", "JBL TUNE760NC (AVRCP)", "JBL-TUNE760NC-AVRCP"),
        ("Auriculares de José", "Auriculares de José", "Auriculares-de-José"),
        # The end of the name and the start of something else, for udev and then for the shell.
        (
            'x", RUN+="/bin/touch /tmp/owned',
            "x* RUN+*bin*touch *tmp*owned",
            "x-RUN-bin-touch-tmp-owned",
        ),
        ("x'; touch owned; echo '", "x* touch owned* echo *", "x-touch-owned-echo"),
        ("50% %s\\n $HOME `id`", "50* *s*n *HOME *id*", "50-s-n-HOME-id"),
        ("one\ntwo|three?[a]", "one*two*three*a*", "one-two-three-a"),
        ("../../etc/passwd", "..*..*etc*passwd", "etc-passwd"),
        ("-_- x", "-_- x", "x"),
    ],
)
def test_what_a_headset_calls_itself_cannot_write_a_rule_of_its_own(
    denied, tmp_path, name, written, file
):
    step = check_button(ButtonMarker([device(Path("/dev/input/event13"), name)]), "auto").step
    # What the shell makes of the line is the file udev has to read.
    wrote, kept = step.run[1].split(" | ")
    assert kept == f"sudo tee -a /run/udev/rules.d/70-enodia-{file}.rules"
    made = subprocess.run(
        ["sh", "-c", wrote], capture_output=True, text=True, check=True, cwd=tmp_path
    ).stdout
    assert made == (
        'ACTION!="remove", SUBSYSTEM=="input", KERNEL=="event*", '
        f'ATTRS{{name}}=="{written}", ENV{{ID_INPUT_KEYBOARD}}!="1", '
        f'RUN+="/usr/bin/setfacl -m u:{os.getuid()}:r $devnode"\n'
    )
    assert not list(tmp_path.iterdir())


def test_a_device_cannot_write_on_the_terminal_by_its_name(denied):
    rude = device(Path("/dev/input/event9"), "\x1b[2Jbuds")
    assert "\x1b" not in check_button(ButtonMarker([rude]), "auto").detail


def test_a_radio_switched_off_says_how_to_switch_it_on(monkeypatch):
    Radio(("wlan0",), ("soft",)).install(monkeypatch)
    assert check_interfaces().step.run == ("rfkill unblock wifi",)
    Radio(("wlan0",), ("hard",)).install(monkeypatch)
    assert "own switch" in check_interfaces().step.do and not check_interfaces().step.run
    Radio(()).install(monkeypatch)
    assert check_interfaces().step is None


def test_a_scan_refused_and_one_nobody_answered_are_put_right_differently(monkeypatch):
    for refused in (PermissionError("no"), RuntimeError("org.freedesktop.DBus: Access denied")):
        Radio(error=refused).install(monkeypatch)
        assert "usermod" in check_scan().step.run[0]
    Radio(error=RuntimeError("no Wi-Fi daemon on D-Bus")).install(monkeypatch)
    assert check_scan().step.run[0].startswith("systemctl status")


def test_the_scan_says_nothing_to_do_when_its_radio_is_off(monkeypatch, tmp_path):
    Radio(("wlan0",), ("soft",), error=RuntimeError("radio off")).install(monkeypatch)
    checks = run_preflight(None, None, "off", tmp_path / "l.jsonl")
    assert [one.step is None for one in checks[:2]] == [False, True]


def test_iwd_is_put_in_developer_mode_only_where_its_program_is_known(monkeypatch, tmp_path):
    Radio().install(monkeypatch)
    daemons(monkeypatch, wlan0=preflight.ifpeek.WifiDaemon("iwd", "wlan0", False))
    monkeypatch.setattr(preflight, "IWD", (tmp_path / "iwd",))
    assert preflight.check_channels().step is None
    (tmp_path / "iwd").touch()
    step = preflight.check_channels().step
    assert step.do.startswith("Optional") and "SSH" in step.do
    assert "iwctl debug wlan0 autoconnect on" in step.then
    # Until the laptop restarts, or it would start without Wi-Fi from then on.
    assert "/run/systemd/system/iwd.service.d" in step.run[0]
    assert not any("/etc" in command for command in step.run)
    # What the shell makes of the line is the file systemd has to read.
    wrote = step.run[1].split(" | ")[0]
    made = subprocess.run(["sh", "-c", wrote], capture_output=True, text=True, check=True).stdout
    assert made == f"[Service]\nExecStart=\nExecStart={tmp_path / 'iwd'} -E\n"


def test_what_the_lid_step_writes_is_what_the_lid_check_reads(tmp_path, refused):
    main = tmp_path / "logind.conf"
    main.write_text("[Login]\n")
    step = check_lid(main, ()).step
    wrote = step.run[1].split(" | ")[0]
    made = subprocess.run(["sh", "-c", wrote], capture_output=True, text=True, check=True).stdout
    dropin = tmp_path / "conf.d"
    dropin.mkdir()
    (dropin / "zz-enodia.conf").write_text(made)
    assert check_lid(main, (dropin,)).status == OK
    assert Path("/run/systemd/logind.conf.d") in system.LOGIND_DROPINS


def test_only_what_puts_it_right_by_itself_is_for_fix_to_run(monkeypatch, tmp_path, refused):
    """Nothing that installs, that joins a group or that only looks."""
    Radio(("wlan0",), ("soft",)).install(monkeypatch)
    assert check_interfaces().step.fixes
    Radio(("wlan0",), ("hard",)).install(monkeypatch)
    assert not check_interfaces().step.fixes
    for error in (PermissionError("no"), RuntimeError("no Wi-Fi daemon on D-Bus")):
        Radio(error=error).install(monkeypatch)
        assert not check_scan().step.fixes
    monkeypatch.setattr(preflight, "clock_synchronized", lambda: False)
    assert check_clock().step.fixes
    assert check_lid(tmp_path / "none.conf", ()).step.fixes
    monkeypatch.setattr(preflight, "IWD", (tmp_path,))
    daemons(monkeypatch, wlan0=preflight.ifpeek.WifiDaemon("iwd", "wlan0", False))
    assert preflight.check_channels().step.fixes and preflight.check_channels().step.drops
    others = (preflight.INSTALL_VOICE, preflight.CONNECT_HEADSET, preflight.CHARGE)
    assert not any(step.fixes for step in (*others, preflight.WRITABLE))


def test_the_plain_preflight_says_which_steps_fix_would_run(monkeypatch):
    def step(what, **kind):
        return preflight.Step(what, ("run",), **kind)

    checks = [
        Check("channels", WARN, "x", step("Restart it.", fixes=True, drops=True)),
        Check("voice", WARN, "x", step("Install it.")),
        Check("button", WARN, "x", step("Let it be read.", fixes=True)),
        Check("clock", WARN, "x", step("Set it.", fixes=True)),
    ]

    def hint(checks):
        return format_preflight(checks, hint=True).split("\n\n")[-2]

    asks = "With --fix, Enodia asks about {}, and runs what you say yes to."
    # The one that drops the connection is the last of the list, for whoever copies it in order.
    assert "  4. Restart it.\n" in format_preflight(checks)
    assert hint(checks) == asks.format("2, 3 and 4")
    assert hint(checks[:2]) == asks.format("2")
    assert hint(checks[1:2]).startswith("Next steps:")
    assert "--fix" not in format_preflight(checks)
    monkeypatch.setenv("SSH_CONNECTION", "192.0.2.7 50000 192.0.2.8 22")
    assert hint(checks) == asks.format("2 and 3")


def test_the_steps_come_once_each_and_first_what_keeps_the_walk_at_home():
    charge, wait = preflight.CHARGE, preflight.Step("Wait.", ("a", "b"), "Then go.")
    checks = [
        Check("gps", WARN, "x", wait),
        Check("clock", OK, "x", preflight.Step("Never said.")),
        Check("battery", FAIL, "x", charge),
        Check("other", WARN, "x", wait),
        Check("voice", WARN, "x"),
    ]
    report = format_preflight(checks)
    assert report.split("\n\n")[1] == (
        "Next steps:\n"
        "  1. Charge the battery before leaving.\n"
        "  2. Wait.\n"
        "       a\n"
        "       b\n"
        "     Then go."
    )
    assert report.endswith("Do not go: battery.")
    assert "\033[1ma\033[0m" in format_preflight(checks, color=True)
    assert "Next steps" not in format_preflight(checks[-1:])


def test_the_cards_a_name_could_have_been_are_said_as_a_list_is():
    def step(*there):
        return preflight._name_a_card("wlan9", list(there)).do

    assert step().endswith("or leave -i out to walk with every one.")
    assert step("wlan0").endswith("every one. It has wlan0.")
    assert step("wlan0", "wlan1").endswith("every one. It has wlan0 and wlan1.")
    assert step("wlan0", "wlan1", "wlx00").endswith("every one. It has wlan0, wlan1 and wlx00.")
