"""Ten seconds before leaving: does everything Enodia needs actually work?

The screen is shut inside a backpack for the next four hours, and every check
here is a failure the operator would otherwise find out about on getting home:
a Wi-Fi daemon that refuses to scan, a voice engine that is not installed, a
lid that suspends the laptop, a headset button nobody may read, a GPS whose
positions nobody is writing down, a clock that is off, a battery that will not
last. Each check answers in one line, and the exit status says whether
to go. What can be put right from a terminal comes after them, as the commands
to do it with: shown and never run, since most of them change the machine and
that is for whoever owns it to decide. `--fix` asks for that decision, and then
runs them (`enodia.repair`).
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from contextlib import closing, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import ifpeek

from enodia.awake import desktop_may_suspend, kept_awake
from enodia.button import ButtonMarker
from enodia.channels import NoSuchCard, scan_with
from enodia.monitor import describe_duration
from enodia.netlog import counted, number, shown, text
from enodia.system import (
    IWD_CONF,
    OFF,
    ON,
    ScanMac,
    asterpipe_status,
    battery,
    clock_synchronized,
    data_dir,
    lid_switch_setting,
    over_ssh,
    scan_mac_setting,
    session_log_path,
    since_last_sync,
)
from enodia.voice import VoiceController, VoiceError, VoiceUnavailable

OK, WARN, FAIL = "OK", "WARN", "FAIL"
COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m"}
BOLD, RESET = "\033[1m", "\033[0m"
BATTERY_WARN_BELOW = 50
BATTERY_FAIL_BELOW = 20
# The kernel gives up on a clock some nine hours after its last synchronization,
# so past this it is another daemon keeping it, and the file is a leftover.
SYNC_IS_OLD_S = 12 * 3600.0
# A phone saving power sends its positions in bursts some seconds apart, so
# past this it is not a burst that is late but the GPS that stopped.
POSITION_IS_OLD_S = 15.0
NO_GPS = "not in use: asterpipe is not running"


# Where distributions put iwd: Arch, and then Debian and Fedora.
IWD = (Path("/usr/lib/iwd/iwd"), Path("/usr/libexec/iwd"))


@dataclass(frozen=True)
class Step:
    """What to do about a check that found something wrong.

    `fixes` is for commands that put it right by themselves, which `--fix` offers to run.
    Not for those that only look, nor for installing something or joining a group, which are
    for the owner of the laptop to type.
    """

    do: str
    run: tuple[str, ...] = ()  # commands, each to be pasted as it is
    then: str = ""  # what they leave behind, or what else has to happen
    fixes: bool = False
    drops: bool = False  # whether they drop the connection the laptop is on


@dataclass(frozen=True)
class Check:
    """One thing that has to be true before an outing, and whether it is."""

    name: str
    status: str
    detail: str
    step: Step | None = field(default=None, compare=False)

    @property
    def failed(self) -> bool:
        return self.status == FAIL


def walking_with(interfaces: Sequence[str] | None = None) -> list[str]:
    """The interfaces the outing will use: the ones asked for, or all of them.

    The preflight has to try what the walk will try. Checking the first Wi-Fi
    card the kernel happens to list, when `-i wlan1` says the walk is on the
    other one, reports on a radio nobody is taking anywhere.
    """
    return list(interfaces) if interfaces else ifpeek.get_wifi_interfaces()


def check_interfaces(interfaces: Sequence[str] | None = None) -> Check:
    """Whether there is a radio to walk with, and whether it is switched on.

    A card that `-i` names and the machine does not have is no radio at all. No switch
    has it off, so it used to be listed here as a radio that was on.
    """
    named = bool(interfaces)
    interfaces = walking_with(interfaces)
    if not interfaces:
        return Check("interfaces", FAIL, "no Wi-Fi interface found")
    there = _wifi_interfaces() if named else None
    states: list[str] = []
    on: list[str] = []
    blocked: dict[str, str] = {}
    unreadable: list[str] = []
    missing: list[str] = []
    for interface in interfaces:
        if there is not None and interface not in there:
            states.append(f"{interface} (no such Wi-Fi interface)")
            missing.append(interface)
            continue
        try:
            block = ifpeek.interface_rfkill(interface)
        # A switch that cannot be read says nothing either way, and saying so is
        # better than a traceback out of a command whose job is to report.
        except Exception as exc:  # noqa: BLE001
            states.append(f"{interface} (switch unreadable: {exc})")
            unreadable.append(interface)
            continue
        states.append(f"{interface} ({block + ' blocked' if block else 'radio on'})")
        if block:
            blocked[interface] = block
        else:
            on.append(interface)
    detail = ", ".join(states)
    step = _switch_on(blocked) or (_name_a_card(missing[0], there or []) if missing else None)
    if not on:
        # Every card answered that it was blocked, which is the one answer worth
        # staying home for. A card whose switch could not be read answered
        # nothing, so counting it as a blocked radio would be putting words in
        # its mouth: the honest verdict is that this does not know, and the scan
        # check right after it asks the radio itself.
        if not unreadable:
            return Check("interfaces", FAIL, detail + ": no radio on", step)
        return Check("interfaces", WARN, detail + ": no radio known to be on", step)
    return Check("interfaces", WARN if blocked or unreadable or missing else OK, detail, step)


def _wifi_interfaces() -> list[str] | None:
    """The Wi-Fi interfaces of this machine, or None where the kernel cannot be asked."""
    try:
        return ifpeek.get_wifi_interfaces()
    # Anything at all: not knowing which cards there are is not knowing that one is missing.
    except Exception:  # noqa: BLE001
        return None


def _name_a_card(interface: str, there: Sequence[str]) -> Step:
    """What to do about a card that was named and is not there: a name typed wrong, as a
    rule, and these are the ones it could have been."""
    *most, last = map(shown, there or [""])
    has = f"{', '.join(most)} and {last}" if most else last
    return Step(
        f"Name a Wi-Fi interface of this machine after -i, which {shown(interface)} is not, "
        f"or leave -i out to walk with every one.{f' It has {has}.' if has else ''}"
    )


def _switch_on(blocked: dict[str, str]) -> Step | None:
    """How to switch on the radios that are off: from here, or with the laptop's own switch."""
    if not blocked:
        return None
    if "hard" in blocked.values():
        return Step("Switch the Wi-Fi on with the laptop's own switch or key: software cannot.")
    return Step("Switch the Wi-Fi radio on:", ("rfkill unblock wifi",), fixes=True)


def check_scan(interfaces: Sequence[str] | None = None) -> Check:
    """Whether a real scan works, on every radio the walk will use.

    Every one and not the first: the monitor asks them all and carries on with
    whichever answer, so a first card that cannot scan is a warning about that
    card and not a reason to stay home.
    """
    cards = walking_with(interfaces)
    if not cards:
        return Check("scan", FAIL, "nothing to scan with")
    answered, broke = [], []
    for card in cards:
        found = _one_scan(card)
        # A daemon that scanned and found nothing answered: that is a quiet
        # street, or a warning worth one line, and not a radio that cannot scan.
        (broke if found.status == FAIL else answered).append(found)
    if not answered:
        return Check("scan", FAIL, ", ".join(one.detail for one in broke), broke[0].step)
    detail = ", ".join(one.detail for one in answered + broke)
    worst = WARN if broke or any(one.status == WARN for one in answered) else OK
    return Check("scan", worst, detail)


def _one_scan(interface: str) -> Check:
    """One scan with a card, as the walk scans with it (`scan_with`).

    A daemon that has no such card answers as one that scanned and heard nothing, and
    that used to be the warning below, with a preflight that said it was ready to go:
    for a walk that would have written down a scan of nothing every cycle. It is a card
    that cannot scan, like any other that cannot.
    """
    try:
        seen = scan_with(interface, fresh=True).access_points
    # Anything at all is a failed preflight, and the reason is the message.
    except Exception as exc:  # noqa: BLE001
        return Check("scan", FAIL, f"{interface}: {exc}", _let_scan(exc, interface))
    if not seen:
        return Check("scan", WARN, f"{interface}: the daemon scanned, but found no networks")
    return Check("scan", OK, f"{interface}: {counted(len(seen), 'network')} found by a fresh scan")


def _let_scan(error: Exception, interface: str) -> Step:
    """What to do about a scan the daemon refused, a card it does not have, or no daemon
    to ask."""
    if isinstance(error, NoSuchCard):
        there = _wifi_interfaces()
        if there and interface not in there:
            return _name_a_card(interface, there)
    said = str(error).lower()
    if isinstance(error, PermissionError) or "denied" in said or "not authorized" in said:
        return Step(
            "Join the group the Wi-Fi daemon answers to, `network` or `wheel` by distribution:",
            ('sudo usermod -aG network "$USER"',),
            "It counts from the next session: log out and back in.",
        )
    return Step(
        "See which Wi-Fi daemon is running, and what it says. One of them has to be:",
        ("systemctl status iwd NetworkManager wpa_supplicant",),
    )


def check_channels(interfaces: Sequence[str] | None = None) -> Check:
    """Whether the Wi-Fi daemon sweeps the channels `--sweep busy` asks it for, on every
    radio the walk will use.

    Only wpa_supplicant does, and iwd in developer mode. Under any other daemon the walk
    sweeps every channel of that card, which is a walk at the pace of `--sweep all` and not
    a reason to stay home: a warning, never a failure. This is where it is said to a walk
    that sweeps the busy channels by default, since the walk says it only to one who asked
    for `--sweep busy`.
    """
    cards = walking_with(interfaces)
    if not cards:
        return Check("channels", WARN, "nothing to scan with")
    told, untold = [], []
    step = None
    for card in cards:
        try:
            daemon = ifpeek.wifi_daemon(card)
        # Anything at all: this only reports, and the scan line has the failure.
        except Exception as exc:  # noqa: BLE001
            untold.append(f"{card}: {exc}")
            continue
        if daemon.takes_frequencies:
            mode = "iwd in developer mode" if daemon.name == "iwd" else daemon.name
            told.append(f"{card}: {mode} sweeps the channels it is asked for")
        elif daemon.interface is None:
            untold.append(f"{card}: {daemon.name} has no such interface to scan with")
        elif daemon.name == "iwd":
            untold.append(
                f"{card}: iwd sweeps every channel whatever it is asked, unless it is started "
                "in developer mode (iwd -E)"
            )
            step = _developer_mode(card)
        else:
            untold.append(f"{card}: {daemon.name} sweeps every channel whatever it is asked")
    detail = ", ".join(told + untold)
    if not untold:
        return Check("channels", OK, detail)
    return Check(
        "channels",
        WARN,
        detail + ". Where it cannot be told, the walk sweeps every channel, as --sweep all does",
        step,
    )


def _developer_mode(card: str) -> Step | None:
    """How to have iwd start in developer mode, where its program is in a place known here.

    Until the laptop restarts, as with the lid: iwd in that mode joins no network
    by itself, and a laptop that starts with no Wi-Fi every day is not what
    somebody getting ready for a walk asked for.
    """
    program = next((path for path in IWD if path.exists()), None)
    if program is None:
        return None
    directory = "/run/systemd/system/iwd.service.d"
    return Step(
        "Optional, for more readings a block: start iwd in developer mode, until the laptop "
        "restarts. This drops the connection you are on and does not bring it back, so not over "
        "SSH:",
        (
            f"sudo mkdir -p {directory}",
            (
                f"printf '[Service]\\nExecStart=\\nExecStart={program} -E\\n' | "
                f"sudo tee {directory}/developer.conf"
            ),
            "sudo systemctl daemon-reload",
            "sudo systemctl restart iwd",
        ),
        "Meanwhile iwd joins no network by itself. To have it join one: "
        f"iwctl debug {card} autoconnect on. With /etc in place of /run it is for good, and the "
        "laptop then starts without Wi-Fi every time.",
        fixes=True,
        drops=True,
    )


# What `--preflight --aloud` says, so that two voices one after the other are heard
# to be two and not one word said twice. A language not here says "Preflight".
INSTALL_VOICE = Step(
    "Install the speech engine, with the first on Arch and the second on Debian or Ubuntu:",
    ("sudo pacman -S espeak-ng", "sudo apt install espeak-ng"),
)
VOICE_TESTS = {"en": "Testing English voice", "es": "Testeando voz en español"}


def check_voice(
    voice: VoiceController | None, langs: Sequence[str] = ("en-US",), aloud: bool = False
) -> Check:
    """Try the engine in every language the walk speaks, without a sound unless `aloud`.

    Finding the binary is not the same as its speaking, so it is run either way.
    What only `aloud` can tell is whether the sound comes out where somebody
    hears it, and the line says so when nobody was given the chance.

    `voice` is None when no voice was wanted, and a controller with no engine in
    it when one was and there is none. An engine of somebody else's that has no
    `try_silently` is not tried in silence, and the line says that too. The engine is asked
    directly and not through `VoiceController.say`, which keeps a walk going
    past a phrase the engine could not say: right on the walk, and exactly the
    failure this check is for. Through it, an espeak-ng that ran and exited with
    an error, as it does for a language it does not have, was reported as having
    spoken.
    """
    if voice is None:
        return Check("voice", WARN, "off, as asked: Enodia will print instead of speaking")
    if voice.selected_voice is None:
        return Check(
            "voice", WARN, "no speech engine: Enodia will print instead of speaking", INSTALL_VOICE
        )
    engine = voice.selected_voice
    name = type(engine).__name__
    if not aloud and not hasattr(engine, "try_silently"):
        return Check("voice", WARN, f"{name} not tried: it cannot be without a sound. See --aloud")
    spoken = list(dict.fromkeys(langs))
    for lang in spoken:
        try:
            if aloud:
                said = VOICE_TESTS.get(lang.split("-")[0].lower(), "Preflight")
                engine.say(text=said, lang=lang)
            else:
                engine.try_silently(lang=lang)
        except VoiceUnavailable as exc:
            return Check("voice", FAIL, str(exc), INSTALL_VOICE)
        except VoiceError as exc:
            step = Step(
                "See which languages the engine has, and choose with --lang and --ssid-lang:",
                ("espeak-ng --voices",),
            )
            return Check("voice", FAIL, f"could not speak {lang}: {exc}", step)
    langs_said = ", ".join(spoken)
    if aloud:
        return Check("voice", OK, f"{name} spoke {langs_said}")
    return Check("voice", OK, f"{name} can speak {langs_said}. To hear it: --preflight --aloud")


# For where Enodia may not do it by itself. In /run, which is emptied when the laptop
# restarts: a laptop that never sleeps with its lid shut is wanted for a walk, and not in
# every bag from then on. The name sorts last, since that is the drop-in logind goes by.
KEEP_AWAKE = Step(
    "Start the walk at the laptop itself: over SSH, systemd does not let Enodia keep it awake. Or "
    "have it stay awake with its lid shut, until it restarts:",
    (
        "sudo mkdir -p /run/systemd/logind.conf.d",
        (
            "printf '[Login]\\nHandleLidSwitch=ignore\\n' | "
            "sudo tee /run/systemd/logind.conf.d/zz-enodia.conf"
        ),
        "sudo systemctl kill -s HUP systemd-logind",
    ),
    "With /etc in place of /run it is for good, in any bag and not only on a walk.",
    fixes=True,
)
DESKTOP = " (a desktop environment may handle the lid itself; check its power settings too)"


def check_lid(conf: Path | None = None, dropins: Sequence[Path] | None = None) -> Check:
    """Whether a walk goes on with the lid shut, by keeping the laptop awake as a walk does.

    For no longer than it takes to ask. What logind was told to do about the lid is read
    only where systemd says no, since otherwise it does nothing about it during a walk.
    """
    with kept_awake() as refused:
        return shutting_the_lid(refused, conf, dropins)


def shutting_the_lid(
    refused: str | None, conf: Path | None = None, dropins: Sequence[Path] | None = None
) -> Check:
    """What shutting the lid does at this moment, for the preflight and for the walk itself.

    `refused` is what `kept_awake` says inside its block: None while it keeps the laptop
    awake, or why systemd does not let it.
    """
    if refused is None:
        awake = "Enodia keeps the laptop awake while it runs, with its lid shut too"
        return Check("lid", OK, awake + (DESKTOP if desktop_may_suspend() else ""))
    kwargs: dict[str, Any] = {}
    if conf is not None:
        kwargs["conf"] = conf
    if dropins is not None:
        kwargs["dropins"] = tuple(dropins)
    setting, unread = lid_switch_setting(**kwargs)
    no = f"systemd does not let Enodia keep the laptop awake from here ({refused}), and "
    if unread:
        # logind reads that file with its own privileges and this does not, so
        # reporting what the files it could read said is a verdict about a
        # configuration that may not be the machine's.
        return Check(
            "lid",
            WARN,
            no
            + "this cannot say what shutting the lid does: "
            + ", ".join(str(path) for path in unread)
            + " is there and cannot be read here, and logind reads it. "
            + (f"The rest of the files say HandleLidSwitch={setting}" if setting else "")
            + DESKTOP,
        )
    if setting in ("ignore", "lock"):
        return Check("lid", OK, f"HandleLidSwitch={setting}" + DESKTOP)
    does = (
        "HandleLidSwitch is not set, so closing the lid suspends it"
        if setting is None
        else f"HandleLidSwitch={setting}, so closing the lid ends the walk"
    )
    return Check("lid", FAIL, no + does + DESKTOP, KEEP_AWAKE)


def scanning_daemon(interfaces: Sequence[str] | None = None) -> str | None:
    """The one Wi-Fi daemon that answers for every card of the walk, or None when that is not known.

    None too for cards that two of them share out, and for a daemon that cannot
    be asked: this only reports, and the scan line has the failure.
    """
    try:
        names = {ifpeek.wifi_daemon(card).name for card in walking_with(interfaces)}
    except Exception:  # noqa: BLE001
        return None
    return names.pop() if len(names) == 1 else None


def _iwd_scan_mac(found: ScanMac, conf: Path) -> Check:
    """What address iwd scans under, which its manual does not say and its source does.

    In `station_scan_trigger`, which both of the scans it can be asked for go
    through, and `scan_build_cmd` (read in 1.0, 2.0, 3.0 and 3.12): a random one,
    while it is joined to no network. A card that cannot have one is made to
    listen without sending anything, unless there is a hidden network to ask
    for. `AddressRandomization` has no part in it, being about the address the
    interface has, which is the one a scan goes out under once it is joined.
    """
    if any(path == conf for path, _ in found.unsure):
        return Check("scan mac", WARN, f"iwd scans, and {conf} cannot be read here to know how")
    if found.iwd_own:
        return Check(
            "scan mac",
            WARN,
            "iwd has DisableMacAddressRandomization on, so every scan of the walk goes out under "
            "this card's own address",
            Step(
                f"Take DisableMacAddressRandomization out of {conf}. It counts from the next time "
                "the laptop starts."
            ),
        )
    return Check(
        "scan mac",
        OK,
        "iwd scans under a random address, or only listens where the card cannot, while it is "
        "joined to no network",
    )


def check_scan_mac(daemon: str | None = None, **where: Any) -> Check:
    """Whether the address a scan goes out under is randomised.

    Asking for a fresh scan makes the card send probe requests, and those carry
    the sender's MAC, so an outing lays a trail under whatever address the card
    is using. This only reads what the Wi-Fi daemon was told, because changing
    it needs root and fights the daemon that owns the interface, and both
    daemons already do it properly when asked.

    `daemon` is the one that answers for the walk's cards (`scanning_daemon`),
    and then only what that one was told matters. Without it, what both were.
    """
    found = scan_mac_setting(**where)
    iwd_conf = where.get("iwd_conf", IWD_CONF)
    if daemon == "iwd":
        return _iwd_scan_mac(found, iwd_conf)
    if daemon == "NetworkManager":
        others = tuple(one for one in found.unsure if one[0] != iwd_conf)
        found = replace(found, iwd=None, unsure=others)
    elif daemon is not None:
        return Check(
            "scan mac",
            WARN,
            f"{daemon} scans, and what address it was told to do it under is not read here",
        )
    worries = []
    told = sorted(set(found.devices.values()))
    if found.unsure:
        # A file that decides the answer and could not be weighed: no permission
        # to open it, or a `[.config] enable=` predicate about the daemon's
        # version or environment. Either way the effective setting is not
        # established, and the daemon reads that file perfectly well itself.
        worries.append(
            "this could not weigh "
            + ", ".join(f"{path} ({why})" for path, why in found.unsure)
            + ", so the configuration that is actually in force is not established"
        )
    if found.elsewhere:
        # The key parses in any section and only does anything in a device one.
        worries.append(
            "wifi.scan-rand-mac-address is set under "
            + ", ".join(f"[{name or 'top'}]" for name in sorted(found.elsewhere))
            + ", which is not a section NetworkManager reads device properties from, so it "
            "does nothing"
        )
    if found.masks:
        # Confirmed against NetworkManager's manual: the mask fixes some bits of
        # the generated address and leaves the rest randomised. How many bits it
        # leaves is not worked out here, so the word is withheld rather than
        # qualified.
        worries.append(
            "wifi.scan-generate-mac-address-mask is set ("
            + ", ".join(f"[{name}]={value}" for name, value in sorted(found.masks.items()))
            + "), which fixes some bits of the scanning address and randomises only the rest, "
            "so how much of it varies is not established here"
        )
    if len(told) > 1:
        # [device-wlan0] and [device-wlan1] can disagree through match-device.
        # Which one applies to the card you walk with is a question about
        # NetworkManager's device matching, and guessing at it here would be
        # reporting a setting this cannot know is yours.
        worries.append(
            "NetworkManager sets wifi.scan-rand-mac-address more than one way ("
            + ", ".join(
                f"[{name or 'top'}]={value}" for name, value in sorted(found.devices.items())
            )
            + "), so which one your card gets depends on match-device and is not read here"
        )
    elif told and told[0].lower() in OFF:
        worries.append(
            f"NetworkManager has wifi.scan-rand-mac-address={told[0]}, so every scan of the "
            "walk goes out under this card's own address"
        )
    elif told and told[0].lower() not in ON:
        # The setting is a boolean, documented as yes by default. Anything that
        # is neither a yes nor a no is a value NetworkManager is not being asked
        # for, and reading it as a yes because it is not a no is how
        # `wifi.scan-rand-mac-address=banana` came back as a green line.
        worries.append(
            f"NetworkManager has wifi.scan-rand-mac-address={told[0]}, which is neither of the "
            "values it takes, so what the daemon made of it is not established here"
        )
    if found.iwd is not None:
        # Said carefully, and never as an OK. iwd documents AddressRandomization
        # as the address the interface uses, which is a related question and not
        # this one, and what it does for scanning specifically is not something
        # this has a source for. Not established is a warning, not a pass.
        worries.append(
            f"iwd has AddressRandomization={found.iwd}, which is about the address the "
            "interface "
            "uses. What iwd does for scanning specifically is not established here, so check "
            "that yourself"
        )
    if worries:
        caveat = (
            " Only the daemon you actually run is about you."
            if told and found.iwd is not None
            else ""
        )
        return Check("scan mac", WARN, ". ".join(worries) + "." + caveat)
    if told:
        # The one case that earns the word: one section, one value, and a value
        # NetworkManager documents, for the setting that is about scanning.
        return Check(
            "scan mac",
            OK,
            f"NetworkManager randomises it (wifi.scan-rand-mac-address={told[0]})",
        )
    if daemon == "NetworkManager":
        return Check(
            "scan mac", OK, "NetworkManager randomises it, as it does unless it is told not to"
        )
    # Neither daemon left a configuration file behind, and scanning works
    # through any of iwd, NetworkManager or wpa_supplicant. Which of the three
    # answered is not known here, so neither is what address it used. Claiming
    # NetworkManager's default would be answering for a daemon that may not be
    # the one running, which is the failure this whole check exists to catch.
    return Check(
        "scan mac",
        WARN,
        "unknown: no NetworkManager or iwd configuration found, and scanning also works "
        "through wpa_supplicant. Which daemon answered, and what address it scanned under, "
        "is not established here",
    )


def check_gps() -> Check:
    """Whether the positions of a GPS are coming in and being written down, when one is in use.

    A warning at most. Enodia walks without a GPS, so that none is running is
    nothing to warn of, and indoors, where this is run, a phone may well have no
    position yet. The one to catch is an asterpipe with no log: everything about
    it looks right, and there is nothing to read once back home.
    """
    status = asterpipe_status()
    if status is None:
        return Check("gps", OK, NO_GPS)
    fix, positions = status.get("fix"), status.get("positions")
    if not isinstance(fix, dict) or not isinstance(positions, dict):
        return Check("gps", WARN, "asterpipe is running and what it says cannot be read")
    log = text(status.get("log"))
    unlogged = "asterpipe is not keeping its positions: it was started without --log"
    keep = Step(
        "Stop asterpipe with Ctrl+C and start it again, writing its positions down:",
        ("asterpipe up --log gps.jsonl",),
    )
    mode, age = number(fix.get("mode")), number(positions.get("last_age_s"))
    if mode is None or mode < 2 or age is None:
        trouble = "asterpipe has no position yet"
    elif age > POSITION_IS_OLD_S:
        trouble = f"the last position came {describe_duration(age)} ago"
    else:
        if log is None:
            return Check("gps", WARN, unlogged, keep)
        error = number(fix.get("eph"), 0.0)
        within = "" if error is None else f" within {error:.0f} m"
        return Check("gps", OK, f"a position{within}, logged to {log}")
    if log is None:
        return Check("gps", WARN, f"{trouble}, and {unlogged}", keep)
    look = Step(
        "Take the phone near a window or outside, and see whether a position comes. If none "
        "does, the second says why:",
        ("asterpipe status", "asterpipe doctor"),
    )
    return Check("gps", WARN, trouble, look)


def check_button(button: ButtonMarker | None, choice: str, gps: bool = False) -> Check:
    """Whether the presses will be heard, by opening what a walk opens, only to ask."""
    opened: list[Path] = []
    if button is not None:
        with closing(button), suppress(PermissionError):  # those that refused are in `denied`
            opened = button.open()
    return pressing_the_button(button, opened, choice, gps)


def counted_on(button: ButtonMarker | None, choice: str) -> list[Path]:
    """The devices whose presses a walk counts on: the one asked for by name, or else those
    that may be a headset.

    A walk listens to the laptop's own keys as well. Going by those, the preflight said OK, and
    the walk that the button was ready, to somebody who had left the headset at home.
    """
    if button is None:
        return []
    known = button.described
    return [
        path
        for path in button.paths
        if choice != "auto" or path not in known or known[path].may_be_headset
    ]


def pressing_the_button(
    button: ButtonMarker | None, opened: Sequence[Path], choice: str, gps: bool = False
) -> Check:
    """What pressing the button does at this moment, for the preflight and for the walk itself.

    `opened` is what could be opened of it. A walk can do without a button, and says so, so it
    is a failure only for a device asked for by name, as `--voice espeak` is for an engine.
    `gps` is whether the positions of one are being logged, which is where the corners can come
    from instead of from the operator's own notes.
    """
    instead = (
        "the corners can come from the GPS, with --notebook-from-gps"
        if gps
        else "crossings go in the notebook by the spoken time"
    )
    trouble = WARN if choice == "auto" else FAIL
    if choice == "off":
        return Check("button", OK, "off")
    if button is None:
        return Check(
            "button",
            WARN,
            f"no input device with media keys. Without one, {instead}",
            CONNECT_HEADSET,
        )
    wanted = counted_on(button, choice)
    if not wanted:
        return Check(
            "button",
            WARN,
            f"no headset button, only keyboard keys: {_devices(button, button.paths)}. "
            f"Without one, {instead}",
            _let_read(button),
        )
    if any(path in wanted for path in opened):
        return Check("button", OK, _devices(button, opened))
    denied = [path for path in wanted if path in button.denied]
    if denied:
        return Check(
            "button",
            trouble,
            f"no permission to read {_devices(button, denied)}. Without it, {instead}",
            _let_read(button),
        )
    return Check(
        "button", trouble, f"{_devices(button, wanted)} could not be opened. Without it, {instead}"
    )


CONNECT_HEADSET = Step(
    "Connect the headset, if it has a button, and run this again. What there is to read:",
    ("enodia --button list",),
)


def _devices(button: ButtonMarker, paths: Sequence[Path]) -> str:
    """Each by its path and by what it calls itself, which is how to tell which it is."""
    known = button.described
    return ", ".join(
        f"{path} ({shown(known[path].name)})" if path in known else str(path) for path in paths
    )


UDEV_RULES = Path("/run/udev/rules.d")  # what is told to udev here lasts until a restart
SETFACL = "/usr/bin/setfacl"  # in full, since udev looks for it nowhere else, and as root


def _let_read(button: ButtonMarker) -> Step:
    """How to be let read the headset, and never the keyboard.

    A laptop's keyboard has a play key, so it is among the devices a button is
    looked for in, and with no headset connected it is the only one. Being let
    read it is no use to a walk, and lets whatever runs as this user read all
    that is typed. For the same reason not the `input` group, which is every
    device there is, but one at a time.

    By a rule for udev and not on the device itself, because a headset that is
    connected again is a new device, which nobody was let read. That happened
    between a preflight and its walk. The rule goes by the device's name, so one
    with no letter in it has none: its rule would be for every device there is.
    """
    known = [button.described[path] for path in button.paths if path in button.described]
    headsets = [one for one in known if one.may_be_headset and any(map(str.isalnum, one.name))]
    if not headsets:
        return replace(
            CONNECT_HEADSET,
            do="Connect the headset, if it has a button, and run this again. What was found is the "
            "keyboard, or other keys of the laptop, which a walk does not need: leave them as they "
            "are. What there is to read:",
        )
    return Step(
        "Let your user read the headset's button, each time it is connected and until the laptop "
        "restarts:",
        (
            f"sudo mkdir -p {UDEV_RULES}",
            *(
                f"printf '{rule}\\n' | sudo tee -a {file}"
                for file, rule in dict.fromkeys(_rule(one.name) for one in headsets)
            ),
            "sudo udevadm control --reload",
            f"sudo udevadm trigger --settle {' '.join(str(one.path) for one in headsets)}",
        ),
        "With /etc in place of /run it is for good.",
        fixes=True,
    )


def _rule(name: str) -> tuple[Path, str]:
    """The rule that lets this user read the devices called this, and the file it goes in.

    A headset calls itself what it likes, and this is for root to follow. So of its name go
    the letters, the digits and what cannot end the quotes it is in, for udev or for the
    shell, and in place of the rest a `*`, which is anything at all. A keyboard is left out
    whatever it is called.

    The file has the headset's name as well. One in `/etc/udev/rules.d` hides the one in `/run`
    that is called the same, so with one name for all of them, a headset that was given its
    rule for good would have left the next one with none. And 70 is after 60-input-id.rules,
    which is what tells udev that a device is a keyboard.

    With `setfacl`, by the user's number. `OWNER=` would be shorter, but for a user who is not
    one of the system's systemd 258 takes no notice of it, and 260 does and says it will stop.
    `uaccess` is for whoever is at the laptop's screen, and not for somebody over SSH.
    """
    safe = re.sub(r"\*+", "*", "".join(c if c.isalnum() or c in " ._()+-" else "*" for c in name))
    words = "-".join(re.findall(r"[^\W_]+", name))
    rule = (
        f'ACTION!="remove", SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{name}}=="{safe}", '
        f'ENV{{ID_INPUT_KEYBOARD}}!="1", RUN+="{SETFACL} -m u:{os.getuid()}:r $devnode"'
    )
    return UDEV_RULES / f"70-enodia-{words}.rules", rule


def check_clock() -> Check:
    """Whether the time of day, which dates every scan and every mark, is right.

    A warning at most: the walk and its map need the times to agree with each
    other, and only a GPS log or somebody else's clock needs them to be right.
    But a walk leaves the network behind, so this is the last chance to set it.
    """
    synchronized = clock_synchronized()
    if synchronized is None:
        return Check("clock", WARN, "the kernel does not say whether it is synchronized")
    if not synchronized:
        return Check(
            "clock",
            WARN,
            "not synchronized, so it may jump mid-walk or be off against a GPS",
            Step(
                "Connect to a network before leaving, and have the clock set from it:",
                ("sudo timedatectl set-ntp true",),
                fixes=True,
            ),
        )
    age = since_last_sync()
    if age is None or age > SYNC_IS_OLD_S:
        return Check("clock", OK, "synchronized")
    return Check("clock", OK, f"synchronized, {describe_duration(age)} ago")


CHARGE = Step("Charge the battery before leaving.")


def check_battery(root: Path | None = None) -> Check:
    reading = battery() if root is None else battery(root)
    if reading is None:
        return Check("battery", WARN, "no battery reported by the kernel")
    percent, status = reading
    detail = f"{percent}%, {status.lower()}"
    if percent < BATTERY_FAIL_BELOW:
        return Check("battery", FAIL, detail + ": not enough for an outing", CHARGE)
    if percent < BATTERY_WARN_BELOW:
        return Check("battery", WARN, detail, CHARGE)
    return Check("battery", OK, detail)


WRITABLE = Step(
    "Name a file you can write to with --log, or a directory with --dir, here and on the walk."
)


def check_log(log: Path | None, log_dir: Path | None = None, resume: bool = False) -> Check:
    if log is not None:
        # Opened for real rather than taken on trust. A path into a directory
        # that is not there passes every look at the string and fails on the
        # first scan, which is two hours later with the screen shut in a bag.
        try:
            with log.open("a", encoding="utf-8"):
                pass
        except OSError as exc:
            return Check("log", FAIL, f"{log} cannot be written to: {exc}", WRITABLE)
        return Check("log", OK, str(log))
    directory = log_dir if log_dir is not None else data_dir()
    try:
        path, continuing = session_log_path(directory, resume=resume)
    except OSError as exc:
        return Check("log", FAIL, f"cannot use {directory}: {exc}", WRITABLE)
    return Check("log", OK, ("continuing " if continuing else "new outing: ") + str(path))


def run_preflight(
    voice: VoiceController | None,
    button: ButtonMarker | None,
    button_choice: str,
    log: Path | None,
    lid_conf: Path | None = None,
    lid_dropins: Sequence[Path] | None = None,
    battery_root: Path | None = None,
    log_dir: Path | None = None,
    resume: bool = False,
    interfaces: Sequence[str] | None = None,
    langs: Sequence[str] = ("en-US",),
    sweep: str = "all",
    aloud: bool = False,
) -> list[Check]:
    """Every check, in the order they matter. The voice is heard only when `aloud`.

    The channels only for a walk with `sweep="busy"`: one that sweeps every channel
    needs nothing of the daemon that the scan has not tried already.
    """
    gps = check_gps()
    logged = gps.status == OK and gps.detail != NO_GPS
    radios, scan = check_interfaces(interfaces), check_scan(interfaces)
    if radios.failed:
        scan = replace(scan, step=None)  # nothing scans with its radio off, and that is said
    return [
        radios,
        scan,
        check_voice(voice, langs, aloud),
        check_lid(lid_conf, lid_dropins),
        check_scan_mac(scanning_daemon(interfaces)),
        *([check_channels(interfaces)] if sweep == "busy" else []),
        check_button(button, button_choice, logged),
        gps,
        check_clock(),
        check_battery(battery_root),
        check_log(log, log_dir, resume),
    ]


def next_steps(checks: Sequence[Check]) -> list[Step]:
    """What to do, each once: first what keeps the walk at home, then what it can do without.

    And last of all what drops the connection, since the clock is set from it.
    """
    steps: list[Step] = []
    for one in sorted(checks, key=lambda check: not check.failed):
        if one.step is not None and one.status != OK and one.step not in steps:
            steps.append(one.step)
    return sorted(steps, key=lambda step: step.drops)


def for_fix(steps: Sequence[Step]) -> list[Step]:
    """The steps `--fix` offers to run, in their order.

    Over SSH, not the one that drops the connection: there it is also the way back in.
    """
    return [one for one in steps if one.fixes and not (one.drops and over_ssh())]


def _paint(status: str, text: str, color: bool) -> str:
    return f"{COLORS[status]}{text}{RESET}" if color else text


def check_lines(checks: Sequence[Check], color: bool = False) -> list[str]:
    """One line per check."""
    return [
        f"{_paint(one.status, f'{one.status:<5}', color)} {one.name:<11} {one.detail}"
        for one in checks
    ]


def step_lines(place: int, step: Step, color: bool = False) -> list[str]:
    """One step under its number: what it is for, its commands, and what they leave behind."""
    lines = [f"  {place}. {step.do}"]
    lines += [f"       {BOLD}{line}{RESET}" if color else f"       {line}" for line in step.run]
    return [*lines, f"     {step.then}"] if step.then else lines


def verdict(checks: Sequence[Check], color: bool = False) -> str:
    """Whether to go, and what it is that says no."""
    failed = [check.name for check in checks if check.failed]
    said = f"Do not go: {', '.join(failed)}." if failed else "Ready to go."
    return f"{BOLD}{_paint(FAIL if failed else OK, said, color)}" if color else said


def format_preflight(checks: Sequence[Check], color: bool = False, hint: bool = False) -> str:
    """One line per check, what to do, and the verdict. With `color`, green, yellow and red.

    With `hint` it also says which of the steps `--fix` would run.
    """
    lines = check_lines(checks, color)
    steps = next_steps(checks)
    if steps:
        lines += ["", "Next steps:"]
    for place, step in enumerate(steps, 1):
        lines += step_lines(place, step, color)
    offered = for_fix(steps)
    if hint and offered:
        places = [str(place) for place, step in enumerate(steps, 1) if step in offered]
        several = f"{', '.join(places[:-1])} and {places[-1]}" if places[1:] else places[0]
        lines += ["", f"With --fix, Enodia asks about {several}, and runs what you say yes to."]
    return "\n".join([*lines, "", verdict(checks, color)])
