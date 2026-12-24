"""Ten seconds before leaving: does everything Enodia needs actually work?

The screen is shut inside a backpack for the next four hours, and every check
here is a failure the operator would otherwise find out about on getting home:
a Wi-Fi daemon that refuses to scan, a voice engine that is not installed, a
lid that suspends the laptop, a headset button nobody may read, a GPS whose
positions nobody is writing down, a clock that is off, a battery that will not
last. Each check answers in one line, and the exit status says whether
to go.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ifpeek

from enodia.button import ButtonMarker
from enodia.monitor import describe_duration
from enodia.netlog import counted, number, text
from enodia.system import (
    OFF,
    ON,
    asterpipe_status,
    battery,
    clock_synchronized,
    data_dir,
    lid_switch_setting,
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


@dataclass(frozen=True)
class Check:
    """One thing that has to be true before an outing, and whether it is."""

    name: str
    status: str
    detail: str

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
    interfaces = walking_with(interfaces)
    if not interfaces:
        return Check("interfaces", FAIL, "no Wi-Fi interface found")
    states: list[str] = []
    on: list[str] = []
    blocked: list[str] = []
    unreadable: list[str] = []
    for interface in interfaces:
        try:
            block = ifpeek.interface_rfkill(interface)
        # A switch that cannot be read says nothing either way, and saying so is
        # better than a traceback out of a command whose job is to report.
        except Exception as exc:  # noqa: BLE001
            states.append(f"{interface} (switch unreadable: {exc})")
            unreadable.append(interface)
            continue
        states.append(f"{interface} ({block + ' blocked' if block else 'radio on'})")
        (blocked if block else on).append(interface)
    detail = ", ".join(states)
    if not on:
        # Every card answered that it was blocked, which is the one answer worth
        # staying home for. A card whose switch could not be read answered
        # nothing, so counting it as a blocked radio would be putting words in
        # its mouth: the honest verdict is that this does not know, and the scan
        # check right after it asks the radio itself.
        if not unreadable:
            return Check("interfaces", FAIL, detail + ": no radio on")
        return Check("interfaces", WARN, detail + ": no radio known to be on")
    return Check("interfaces", WARN if blocked or unreadable else OK, detail)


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
        return Check("scan", FAIL, ", ".join(one.detail for one in broke))
    detail = ", ".join(one.detail for one in answered + broke)
    worst = WARN if broke or any(one.status == WARN for one in answered) else OK
    return Check("scan", worst, detail)


def _one_scan(interface: str) -> Check:
    try:
        seen = ifpeek.scan_access_points(interface=interface, fresh=True)
    # Anything at all is a failed preflight, and the reason is the message.
    except Exception as exc:  # noqa: BLE001
        return Check("scan", FAIL, f"{interface}: {exc}")
    if not seen:
        return Check("scan", WARN, f"{interface}: the daemon scanned, but found no networks")
    return Check("scan", OK, f"{interface}: {counted(len(seen), 'network')} found by a fresh scan")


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
        else:
            untold.append(f"{card}: {daemon.name} sweeps every channel whatever it is asked")
    detail = ", ".join(told + untold)
    if not untold:
        return Check("channels", OK, detail)
    return Check(
        "channels",
        WARN,
        detail + ". Where it cannot be told, the walk sweeps every channel, as --sweep all does",
    )


# What `--preflight --aloud` says, so that two voices one after the other are heard
# to be two and not one word said twice. A language not here says "Preflight".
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
        return Check("voice", WARN, "no speech engine: Enodia will print instead of speaking")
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
            return Check("voice", FAIL, str(exc))
        except VoiceError as exc:
            return Check("voice", FAIL, f"could not speak {lang}: {exc}")
    langs_said = ", ".join(spoken)
    if aloud:
        return Check("voice", OK, f"{name} spoke {langs_said}")
    return Check("voice", OK, f"{name} can speak {langs_said}. To hear it: --preflight --aloud")


def check_lid(conf: Path | None = None, dropins: Sequence[Path] | None = None) -> Check:
    kwargs: dict[str, Any] = {}
    if conf is not None:
        kwargs["conf"] = conf
    if dropins is not None:
        kwargs["dropins"] = tuple(dropins)
    setting, unread = lid_switch_setting(**kwargs)
    caveat = " (a desktop environment may handle the lid itself; check its power settings too)"
    if unread:
        # logind reads that file with its own privileges and this does not, so
        # reporting what the files it could read said is a verdict about a
        # configuration that may not be the machine's.
        return Check(
            "lid",
            WARN,
            "cannot say: "
            + ", ".join(str(path) for path in unread)
            + " is there and cannot be read here, and logind reads it. "
            + (f"The rest of the files say HandleLidSwitch={setting}" if setting else "")
            + caveat,
        )
    if setting is None:
        return Check(
            "lid",
            FAIL,
            "HandleLidSwitch is not set, so closing the lid suspends "
            "the laptop: set HandleLidSwitch=ignore in logind.conf" + caveat,
        )
    if setting in ("ignore", "lock"):
        return Check("lid", OK, f"HandleLidSwitch={setting}" + caveat)
    return Check("lid", FAIL, f"HandleLidSwitch={setting}: closing the lid ends the walk" + caveat)


def check_scan_mac(**where: Any) -> Check:
    """Whether the address a scan goes out under is randomised.

    Asking for a fresh scan makes the card send probe requests, and those carry
    the sender's MAC, so an outing lays a trail under whatever address the card
    is using. This only reads what the Wi-Fi daemon was told, because changing
    it needs root and fights the daemon that owns the interface, and both
    daemons already do it properly when asked.
    """
    found = scan_mac_setting(**where)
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
    unlogged = "asterpipe is not keeping its positions: start it with --log gps.jsonl"
    mode, age = number(fix.get("mode")), number(positions.get("last_age_s"))
    if mode is None or mode < 2 or age is None:
        trouble = "asterpipe has no position yet"
    elif age > POSITION_IS_OLD_S:
        trouble = f"the last position came {describe_duration(age)} ago"
    else:
        if log is None:
            return Check("gps", WARN, unlogged)
        error = number(fix.get("eph"), 0.0)
        within = "" if error is None else f" within {error:.0f} m"
        return Check("gps", OK, f"a position{within}, logged to {log}")
    return Check("gps", WARN, trouble if log is not None else f"{trouble}, and {unlogged}")


def check_button(button: ButtonMarker | None, choice: str, gps: bool = False) -> Check:
    """Whether the presses will be heard. A walk can do without them, and says so.

    A failure only for a device asked for by name, as `--voice espeak` is for an
    engine. `gps` is whether the positions of one are being logged, which is
    where the corners can come from instead of from the operator's own notes.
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
            f"no input device with media keys: {instead}",
        )
    try:
        opened = button.open()
    except PermissionError as exc:
        return Check("button", trouble, f"{exc}. Without it, {instead}")
    finally:
        button.close()
    if not opened:
        return Check(
            "button", trouble, f"none of the devices could be opened. Without it, {instead}"
        )
    return Check("button", OK, ", ".join(str(path) for path in opened))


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
            "not synchronized, so it may jump mid-walk or be off against a GPS: connect to a "
            "network before leaving, with NTP on (sudo timedatectl set-ntp true)",
        )
    age = since_last_sync()
    if age is None or age > SYNC_IS_OLD_S:
        return Check("clock", OK, "synchronized")
    return Check("clock", OK, f"synchronized, {describe_duration(age)} ago")


def check_battery(root: Path | None = None) -> Check:
    reading = battery() if root is None else battery(root)
    if reading is None:
        return Check("battery", WARN, "no battery reported by the kernel")
    percent, status = reading
    detail = f"{percent}%, {status.lower()}"
    if percent < BATTERY_FAIL_BELOW:
        return Check("battery", FAIL, detail + ": not enough for an outing")
    if percent < BATTERY_WARN_BELOW:
        return Check("battery", WARN, detail)
    return Check("battery", OK, detail)


def check_log(log: Path | None, log_dir: Path | None = None, resume: bool = False) -> Check:
    if log is not None:
        # Opened for real rather than taken on trust. A path into a directory
        # that is not there passes every look at the string and fails on the
        # first scan, which is two hours later with the screen shut in a bag.
        try:
            with log.open("a", encoding="utf-8"):
                pass
        except OSError as exc:
            return Check("log", FAIL, f"{log} cannot be written to: {exc}")
        return Check("log", OK, str(log))
    directory = log_dir if log_dir is not None else data_dir()
    try:
        path, continuing = session_log_path(directory, resume=resume)
    except OSError as exc:
        return Check("log", FAIL, f"cannot use {directory}: {exc}")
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
    return [
        check_interfaces(interfaces),
        check_scan(interfaces),
        check_voice(voice, langs, aloud),
        check_lid(lid_conf, lid_dropins),
        check_scan_mac(),
        *([check_channels(interfaces)] if sweep == "busy" else []),
        check_button(button, button_choice, logged),
        gps,
        check_clock(),
        check_battery(battery_root),
        check_log(log, log_dir, resume),
    ]


def format_preflight(checks: Sequence[Check], color: bool = False) -> str:
    """One line per check, and the verdict. With `color`, green, yellow and red."""

    def paint(status: str, text: str) -> str:
        return f"{COLORS[status]}{text}{RESET}" if color else text

    lines = [f"{paint(c.status, f'{c.status:<5}')} {c.name:<11} {c.detail}" for c in checks]
    failed = [check.name for check in checks if check.failed]
    verdict = f"Do not go: {', '.join(failed)}." if failed else "Ready to go."
    if color:
        verdict = f"{BOLD}{paint(FAIL if failed else OK, verdict)}"
    lines += ["", verdict]
    return "\n".join(lines)
