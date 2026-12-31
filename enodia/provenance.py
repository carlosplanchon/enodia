"""Record the software and radio at acquisition time: once per run, and the radio again
when another comes into it.

A log can change hands before anyone builds a dataset. Asking the machine
that packages it which card heard a network would describe the wrong machine.

The radio is described as far as the machine can tell: by sysfs, by the card's
driver, by the kernel and by the Wi-Fi daemon, each asked as anybody may ask it.
None of them can stop a recording: what does not answer is written as not known.
"""

from __future__ import annotations

import array
import fcntl
import os
import platform
import re
import socket
import struct
import subprocess
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from functools import partial
from importlib import metadata
from pathlib import Path
from typing import Any, TypeVar

import ifpeek

from enodia import __version__
from enodia.anonymize import KeptKey, Names, read_key
from enodia.netlog import writable
from enodia.system import config_dir

ROOT = Path(__file__).resolve().parents[1]
NET = Path("/sys/class/net")

# What `ethtool -i` asks a card's driver: an ioctl on any socket, with the name of the
# interface and where the answer is to be written (struct ifreq). The answer is a struct
# ethtool_drvinfo: the command, then the driver, its version, the firmware's, where the
# card is on its bus, the version of its option ROM and twelve bytes kept back, each of
# them text that a nought ends, and five counts.
SIOCETHTOOL, ETHTOOL_GDRVINFO = 0x8946, 3
DRVINFO = struct.Struct("I32s32s32s32s32s12s5I")
IFREQ = 40  # bytes, at the most: a name of sixteen, and the largest thing beside it
# What a driver says where it has nothing to say.
UNSAID = ("", "N/A")

# What `iw phy` asks the kernel: nl80211, over generic netlink. The family of nl80211 has
# no number of its own, so the controller is asked for it by name, and then the card
# (the wiphy) for everything about itself, a part at a time, which is how the kernel asks
# to be asked and the one way a card of many channels has room to answer in. The antennas
# are four numbers in one of the parts.
NETLINK_GENERIC = 16
NLM_F_REQUEST, NLM_F_DUMP = 0x1, 0x300
NLMSG_ERROR, NLMSG_DONE = 2, 3
NLMSG_HEADER, GENL_HEADER, ATTRIBUTE_HEADER = 16, 4, 4
GENL_ID_CTRL, CTRL_CMD_GETFAMILY = 16, 3
CTRL_ATTR_FAMILY_ID, CTRL_ATTR_FAMILY_NAME = 1, 2
NL80211_CMD_GET_WIPHY = 1
NL80211_ATTR_WIPHY, NL80211_ATTR_SPLIT_WIPHY_DUMP = 1, 174
ANTENNAS = {113: "available_tx", 114: "available_rx", 105: "tx", 106: "rx"}
# How long the kernel is waited for, which answers at once or not at all, and how many
# datagrams are read of an answer, many times what a card takes to say all it has: one
# that never said it was done would not be read for ever.
NETLINK_WAIT_S = 1.0
NETLINK_MOST = 512

# The key that the cards are named by (`_unit`). A key of its own and not the one of the
# exports, which a walk has no other use for and which people who publish walks together lend
# each other (`--key-file`). The first half of an address is its maker's, and the sixteen
# million there can be of one maker are gone through in half a minute: to whoever has the key,
# a name is as good as the address.
CARDS_KEY = "cards.key"
CARDS = KeptKey(
    "key for naming the Wi-Fi cards", "it is what gives each of them the same name in every log"
)
# An address as the kernel writes one, and two bits of its first byte: that it is of a group
# of cards, and that nobody was assigned it.
ADDRESS = re.compile("(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")
OF_A_GROUP, MADE_UP = 0b01, 0b10

T = TypeVar("T")


def _revision() -> tuple[str | None, bool | None]:
    """The checkout containing this code, never the current working directory."""
    if not (ROOT / ".git").exists() or not (ROOT / "pyproject.toml").is_file():
        return None, None

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "--no-optional-locks", *args],
            cwd=ROOT,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            stderr=subprocess.DEVNULL,
            timeout=1,
            text=True,
            errors="replace",
        ).strip()

    commit = None
    with suppress(OSError, subprocess.SubprocessError):
        head = git("rev-parse", "--verify", "HEAD")
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
            commit = head
            changed = git("status", "--porcelain", "--", "enodia", "pyproject.toml")
            return commit, bool(changed)
    return commit, None


def software() -> dict[str, Any]:
    """A wheel can give a version without being a Git checkout."""
    commit, dirty = _revision()
    try:
        ifpeek = metadata.version("ifpeek")
    except metadata.PackageNotFoundError:
        ifpeek = None
    return {
        "enodia_version": __version__,
        "git_commit": commit,
        "git_dirty": dirty,
        "ifpeek_version": ifpeek,
    }


def _wifi(interfaces: Sequence[str] | None) -> list[Path]:
    """Where the kernel shows each Wi-Fi interface of the ones asked for, or of them all."""
    found = []
    with suppress(OSError):
        for interface in sorted(NET.iterdir()):
            if interfaces and interface.name not in interfaces:
                continue
            if (interface / "wireless").exists() or (interface / "phy80211").exists():
                found.append(interface)
    return found


def _hex(path: Path) -> str | None:
    """A number of a card as the kernel shows it in hexadecimal, with no `0x` before it."""
    with suppress(OSError, UnicodeError):
        return path.read_text("ascii").strip().removeprefix("0x") or None
    return None


def _ids(base: Path, one: str, other: str) -> str | None:
    """Two of them made one, as `14c3:7961`, or None unless both are there."""
    first, second = _hex(base / one), _hex(base / other)
    return None if first is None or second is None else f"{first}:{second}"


def _linked(link: Path) -> str | None:
    """The name of what a link in sysfs points at: a driver, a bus."""
    with suppress(OSError):
        return link.readlink().name
    return None


def _line(path: Path) -> str | None:
    """What a file of sysfs says in words, or None where there is no such file or nothing in it."""
    with suppress(OSError):
        return path.read_text("utf-8", "replace").strip() or None
    return None


def _cards(interfaces: Sequence[str] | None) -> list[str]:
    """Driver and PCI or USB product IDs, with no MAC, serial or interface name."""
    result = []
    for interface in _wifi(interfaces):
        device = interface / "device"
        ids = _ids(device, "vendor", "device") or _ids(device / "..", "idVendor", "idProduct")
        parts = [part for part in (_linked(device / "driver"), ids) if part is not None]
        if parts:
            result.append(" ".join(parts))
    return result


def _said(raw: bytes) -> str | None:
    """One of the texts of a driver's answer, or None where it has nothing to say."""
    said = raw.split(b"\0", 1)[0].decode("utf-8", "replace").strip()
    return None if said in UNSAID else said


def _firmware(interface: str) -> str | None:
    """The version of the firmware a card runs, as its driver says it, or None where
    the driver says none.

    Asked as `ethtool -i` asks, which anybody may. The version that comes in the same
    answer is left there: on the card this was written with it is the release of the
    kernel, which the recording has already, and the version a driver has of its own
    is the one its module declares (`radios`).
    """
    answer = array.array("B", DRVINFO.pack(ETHTOOL_GDRVINFO, *[b""] * 6, *[0] * 5))
    where, _ = answer.buffer_info()
    # The name as the kernel has it, which is bytes and need not be UTF-8.
    request = struct.pack("16sP", os.fsencode(interface), where).ljust(IFREQ, b"\0")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as door:
        fcntl.ioctl(door, SIOCETHTOOL, request)
    _, _, _, firmware, *_ = DRVINFO.unpack(answer)
    return _said(firmware)


def _attribute(kind: int, value: bytes = b"") -> bytes:
    """One attribute of a netlink message: how long it is, what it is, and its bytes."""
    length = ATTRIBUTE_HEADER + len(value)
    return struct.pack("HH", length, kind) + value + b"\0" * (-length % 4)


def _attributes(data: bytes) -> Iterator[tuple[int, bytes]]:
    """The attributes of a netlink message, each as what it is and its bytes."""
    at = 0
    while at + ATTRIBUTE_HEADER <= len(data):
        length, kind = struct.unpack_from("HH", data, at)
        if length < ATTRIBUTE_HEADER or at + length > len(data):
            return
        # Less the two bits that say how its bytes are to be read.
        yield kind & 0x3FFF, data[at + ATTRIBUTE_HEADER : at + length]
        at += length + (-length % 4)


def _messages(data: bytes) -> Iterator[tuple[int, bytes]]:
    """The messages that came off a netlink socket together, each as what it is and what
    is under its header."""
    at = 0
    while at + NLMSG_HEADER <= len(data):
        length, kind = struct.unpack_from("IH", data, at)
        if length < NLMSG_HEADER or at + length > len(data):
            return
        yield kind, data[at + NLMSG_HEADER : at + length]
        at += length + (-length % 4)


def _answers(
    door: socket.socket, family: int, command: int, asked: bytes, every: bool = False
) -> Iterator[bytes]:
    """Ask a family of generic netlink one thing, and give the attributes of each message
    it answers with: of the one there is, or with `every` of them all until it is done.

    An error ends them, as the end does. It is the answer to a family that is not there
    or to a card that is gone, and whoever asked is left with what came before it.
    """
    body = struct.pack("BBH", command, 0, 0) + asked
    flags = NLM_F_REQUEST | (NLM_F_DUMP if every else 0)
    door.send(struct.pack("IHHII", NLMSG_HEADER + len(body), family, flags, 1, 0) + body)
    for _ in range(NETLINK_MOST):
        for kind, message in _messages(door.recv(65536)):
            if kind in (NLMSG_ERROR, NLMSG_DONE):
                return
            if kind == family:
                yield message[GENL_HEADER:]
        if not every:
            return


def _antennas(interface: Path) -> dict[str, int | None] | None:
    """The antennas of a card: the ones it has to send and to receive with, and the ones
    it is set to use, each a number with one bit to an antenna, so that 3 is two of them.
    None where the kernel says nothing of them, and with all four where it says any:
    the ones it left out are None.

    Asked as `iw phy` asks, which anybody may, of the card by the number the kernel has
    it by. A driver that cannot be asked which are in use says only the ones there are,
    and one that knows of none says nought.
    """
    wiphy = int((interface / "phy80211" / "index").read_text("ascii"))
    found: dict[str, int] = {}
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, NETLINK_GENERIC) as door:
        door.settimeout(NETLINK_WAIT_S)
        door.bind((0, 0))
        family = None
        named = _attribute(CTRL_ATTR_FAMILY_NAME, b"nl80211\0")
        for answer in _answers(door, GENL_ID_CTRL, CTRL_CMD_GETFAMILY, named):
            number = dict(_attributes(answer)).get(CTRL_ATTR_FAMILY_ID, b"")
            if len(number) == 2:
                (family,) = struct.unpack("H", number)
        if family is None:
            return None
        which = struct.pack("I", wiphy)
        asked = _attribute(NL80211_ATTR_SPLIT_WIPHY_DUMP) + _attribute(NL80211_ATTR_WIPHY, which)
        for answer in _answers(door, family, NL80211_CMD_GET_WIPHY, asked, every=True):
            part = dict(_attributes(answer))
            # Of this card and of no other, whatever a kernel makes of being asked for one.
            if part.get(NL80211_ATTR_WIPHY) != which:
                continue
            for kind, name in ANTENNAS.items():
                if len(part.get(kind, b"")) == 4:
                    (found[name],) = struct.unpack("I", part[kind])
    return {name: found.get(name) for name in ANTENNAS.values()} if found else None


def cards_key() -> tuple[bytes | None, str | None]:
    """The key that the cards of this machine are named by, made where there is none yet, and
    a word about it if one is owed.

    None where it cannot be made or read, and the word is then why: the cards have no name,
    and the walk goes on.
    """
    try:
        return read_key(config_dir() / CARDS_KEY, CARDS)
    # Anything at all, as with what a card will not say (`_or_none`).
    except Exception as exc:  # noqa: BLE001
        return None, f"The Wi-Fi cards have no name in this log. {exc}"


def _key_there_is() -> bytes | None:
    """That key, or None where none was made yet. To ask what a card is makes nothing."""
    return cards_key()[0] if (config_dir() / CARDS_KEY).exists() else None


def _unit(interface: Path, key: bytes) -> str | None:
    """The name a card goes by, which tells it from another of the same model in every log of
    this machine, or None where it has no address of its own to be told by.

    Worked out from that address, so that it is the same one every time, and with a key, so
    that the log says which card it was and nobody gets the address back from it.

    By the address the card was made with, which the kernel shows of the card. The one of its
    interface is what others see, and a system may change it so as not to be recognised. A
    card that was made with none is given one by its driver, another each time it is plugged
    in, and that one says of itself that it is nobody's: a card named by it would be a new one
    on every walk.
    """
    address = (_line(interface / "phy80211" / "macaddress") or "").lower()
    if not ADDRESS.fullmatch(address) or not address.strip("0:"):
        return None
    if int(address[:2], 16) & (OF_A_GROUP | MADE_UP):
        return None
    return Names(key).of("card", address)


def _or_none(read: Callable[[], T]) -> T | None:
    """What there is to read of a card, or None where it cannot be read."""
    try:
        return read()
    # Anything at all: this describes the card to whoever reads the log one day, and
    # a card that will not be described is no reason for a walk not to start.
    except Exception:  # noqa: BLE001
        return None


def radios(interfaces: Sequence[str] | None) -> list[dict[str, Any]]:
    """Each Wi-Fi card a recording listens with, as the instrument it is: which card, down
    to whose variant of it and which revision, what runs it, and which daemon scans with it.

    Two cards of one chipset hear differently by their firmware and their antennas, and
    two daemons sweep differently with one card, so this is what a walk made with other
    equipment is to be set against. Every key is in every card, None where the card, its
    driver or the daemon does not say. `interface` is what the scans of a walk call the
    card they are of. No address and no serial number is said, and the name of an
    interface is one only where the system names interfaces by their address (`wlx...`).

    All of that is of the model but for `unit`, the name of the card itself (`_unit`), which
    is None until a recording has made the key that it takes (`cards_key`).

    `driver_version` is the one the driver's module declares, which one that comes with
    the kernel need not: then it is None, and the release of the kernel is what there
    is. The daemon is the one that scans with the card, and a daemon that is running
    and does not have the card is not that.
    """
    key = _or_none(_key_there_is)
    result = []
    for interface in _wifi(interfaces):
        # A card on USB is the device one up from the interface the kernel drives, and
        # that is where it says which it is. On PCI or SDIO the two are one.
        device = interface / "device"
        usb = device / ".."
        ids = _ids(device, "vendor", "device")
        daemon = _or_none(partial(ifpeek.wifi_daemon, interface.name))
        if daemon is not None and daemon.interface is None:
            daemon = None
        result.append(
            {
                "interface": interface.name,
                "unit": None if key is None else _or_none(partial(_unit, interface, key)),
                "bus": _linked(device / "subsystem"),
                "id": ids or _ids(usb, "idVendor", "idProduct"),
                "subsystem_id": _ids(device, "subsystem_vendor", "subsystem_device"),
                "revision": _hex(device / "revision") if ids else _hex(usb / "bcdDevice"),
                "driver": _linked(device / "driver"),
                "driver_version": _line(device / "driver" / "module" / "version"),
                "firmware": _or_none(partial(_firmware, interface.name)),
                "antennas": _or_none(partial(_antennas, interface)),
                "daemon": None if daemon is None else daemon.name,
                "takes_frequencies": None if daemon is None else daemon.takes_frequencies,
            }
        )
    return result


def interface_number(interface: str) -> str | None:
    """The number the kernel has an interface by, or None where it has none of that name.

    It gives each one that appears a number of its own, so one that went and came back has
    another, under the same name. That is read in a few microseconds, at every scan, where
    describing the card again takes some milliseconds and is asked of its driver.
    """
    return _line(NET / interface / "ifindex")


def described_cards(interfaces: Sequence[str] | None) -> dict[str, Any]:
    """What a recording says of its cards, as they are now: at its start, and again when
    one comes into the walk that was not there, or comes back (`NetworkLog`).

    Each asked for as each thing in it is: whatever goes wrong with describing the
    cards, the recording goes on.
    """
    # The name of an interface is bytes to whoever gave it, and need not be text.
    return writable(
        {
            "wifi_cards": _or_none(partial(_cards, interfaces)) or None,
            "radios": _or_none(partial(radios, interfaces)) or None,
        }
    )


def capture_settings(
    interfaces: Sequence[str] | None,
    sweep: str,
    interval: float | None,
    fresh: bool,
    equipment: str | None = None,
    walker: str | None = None,
) -> dict[str, Any]:
    """What a recording was made with and how it was asked to scan: the software, the
    machine, each card, what its owner had to say of the equipment, who went out with it, and what
    was requested.

    What each scan asked for, what it swept and how long it took remain on the scan.
    """
    system = platform.system()
    with suppress(OSError, UnicodeError):
        system = platform.freedesktop_os_release().get("PRETTY_NAME", system)
    said = {
        **software(),
        "os": system,
        "kernel": platform.release(),
        **described_cards(interfaces),
        "equipment": equipment,
        "walker": walker,
        "sweep": sweep,
        "requested_interval_s": interval,
        "fresh": fresh,
    }
    # The words of `--equipment` and of `--walker` are bytes to whoever gave them as well.
    return writable(said)
