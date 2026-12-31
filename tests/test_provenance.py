"""What a recording says it was made with. No card is asked: sysfs, the driver, the kernel
and the daemon are all made up here."""

import ctypes
import hashlib
import json
import re
import stat
import struct
from pathlib import Path

import ifpeek
import pytest
from ifpeek import WifiDaemon

from enodia import provenance
from enodia.anonymize import key_path, read_key
from enodia.provenance import capture_settings, radios
from enodia.system import config_dir

# The two that ask the kernel, as they are: under a test the module has ones that refuse
# in their place (`no_cards`), and here they are handed a driver and a kernel made up.
ask_the_driver, ask_the_kernel = provenance._firmware, provenance._antennas


def u32(number):
    return struct.pack("=I", number)


def attr(kind, value=b""):
    """A netlink attribute as the kernel writes one, padded to four bytes."""
    length = 4 + len(value)
    return struct.pack("=HH", length, kind) + value + b"\0" * (-length % 4)


def message(kind, body, flags=0):
    """A netlink message: its length, what it is, its flags, which request and from whom."""
    return struct.pack("=IHHII", 16 + len(body), kind, flags, 1, 0) + body


def genl(command, *attributes, version=1):
    """What is under the header of a generic netlink message: the command, and attributes."""
    return struct.pack("=BBH", command, version, 0) + b"".join(attributes)


NL80211 = 43  # the number the controller gives the family here: it has none of its own
FAMILY = message(16, genl(1, attr(2, b"nl80211\0"), attr(1, struct.pack("=H", NL80211))))
DONE = message(3, struct.pack("=i", 0), flags=2)
REFUSED = message(2, struct.pack("=i", -19) + bytes(16))


def part(wiphy, *attributes):
    """One part of what the kernel says of a card, which each begins with which card it is."""
    said = (attr(1, u32(wiphy)), attr(2, b"phy\0"), attr(46, u32(7)), *attributes)
    return message(NL80211, genl(3, *said), flags=2)


class Door:
    """A netlink socket that answers with what a test has for it, a datagram a time."""

    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []
        self.opened = self.bound = self.waits = None
        self.shut = False

    def __call__(self, *how):
        self.opened = how
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.shut = True

    def settimeout(self, seconds):
        self.waits = seconds

    def bind(self, address):
        self.bound = address

    def send(self, data):
        self.sent.append(data)
        return len(data)

    def recv(self, most):
        if not self.answers:
            raise TimeoutError("timed out")
        return self.answers.pop(0)


@pytest.fixture
def net(tmp_path, monkeypatch):
    """A /sys/class/net of this test's own."""
    monkeypatch.setattr(provenance, "NET", tmp_path / "net")
    (tmp_path / "net").mkdir()
    return tmp_path / "net"


def wifi(net, name, index):
    card = net / name
    (card / "wireless").mkdir(parents=True)
    (card / "phy80211").mkdir()
    (card / "phy80211" / "index").write_text(f"{index}\n")
    return card


def on_pci(net, name="wlan0", index=0):
    """A card on PCI, where the interface the kernel drives is the card."""
    card = wifi(net, name, index)
    device = card / "device"
    device.mkdir()
    for file, said in (
        ("vendor", "0x14c3"),
        ("device", "0x7961"),
        ("subsystem_vendor", "0x17aa"),
        ("subsystem_device", "0xe0bc"),
        ("revision", "0x02"),
    ):
        (device / file).write_text(said + "\n")
    (device / "driver").symlink_to("../../bus/pci/drivers/mt7921e")
    (device / "subsystem").symlink_to("../../bus/pci")
    return card


def on_usb(net, name="wlan1", index=1):
    """A card on USB, which says which it is one up from the interface the kernel drives,
    with a driver built apart from the kernel, whose module says which version it is."""
    card = wifi(net, name, index)
    plugged = net.parent / "usb" / "1-2"
    driven = plugged / "1-2:1.0"
    driven.mkdir(parents=True)
    for file, said in (("idVendor", "0e8d"), ("idProduct", "7612"), ("bcdDevice", "0100")):
        (plugged / file).write_text(said + "\n")
    (plugged / "serial").write_text("00c0caabcdef\n")
    driver = net.parent / "bus" / "usb" / "drivers" / "mt76x2u"
    (driver / "module").mkdir(parents=True)
    (driver / "module" / "version").write_text("v5.6.4\n")
    (driven / "driver").symlink_to(driver)
    (driven / "subsystem").symlink_to(net.parent / "bus" / "usb")
    (card / "device").symlink_to(driven)
    return card


def asked_about(monkeypatch, firmware=None, antennas=None, daemons=None):
    """Stand in what a card is asked beyond sysfs: its driver, the kernel and its daemon."""

    def of_the_driver(interface):
        return (firmware or {})[interface]

    def of_the_kernel(interface):
        return (antennas or {})[interface.name]

    def daemon(interface=None):
        return (daemons or {})[interface]

    monkeypatch.setattr(provenance, "_firmware", of_the_driver)
    monkeypatch.setattr(provenance, "_antennas", of_the_kernel)
    monkeypatch.setattr(ifpeek, "wifi_daemon", daemon)


def test_a_card_is_described_as_the_instrument_it_is(net, monkeypatch):
    on_pci(net)
    (net / "lo").mkdir()
    two_of_two = {"available_tx": 3, "available_rx": 3, "tx": 3, "rx": 3}
    asked_about(
        monkeypatch,
        firmware={"wlan0": "fw-20260101"},
        antennas={"wlan0": two_of_two},
        daemons={"wlan0": WifiDaemon("iwd", "wlan0", True)},
    )
    assert radios(None) == [
        {
            "interface": "wlan0",
            "unit": None,  # since there is no key to name it by, which a recording makes
            "bus": "pci",
            "id": "14c3:7961",
            "subsystem_id": "17aa:e0bc",
            "revision": "02",
            "driver": "mt7921e",
            # A driver that comes with the kernel, whose module declares no version.
            "driver_version": None,
            "firmware": "fw-20260101",
            "antennas": two_of_two,
            "daemon": "iwd",
            "takes_frequencies": True,
        }
    ]
    # What the manifest of a dataset has of it is what it had.
    assert provenance._cards(None) == ["mt7921e 14c3:7961"]


def test_a_card_on_usb_says_which_it_is_one_up_from_its_interface(net, monkeypatch):
    on_usb(net)
    none_known = {"available_tx": 0, "available_rx": 0, "tx": None, "rx": None}
    asked_about(
        monkeypatch,
        firmware={"wlan1": None},
        antennas={"wlan1": none_known},
        daemons={"wlan1": WifiDaemon("NetworkManager", "wlan1", False)},
    )
    (card,) = radios(None)
    assert (card["bus"], card["id"], card["revision"]) == ("usb", "0e8d:7612", "0100")
    assert (card["subsystem_id"], card["driver"]) == (None, "mt76x2u")
    # The version is the one its module declares, as one built apart from the kernel does.
    assert (card["driver_version"], card["firmware"]) == ("v5.6.4", None)
    assert card["antennas"] == none_known
    assert (card["daemon"], card["takes_frequencies"]) == ("NetworkManager", False)
    # The number the adapter was made with is its own, and stays where it is.
    assert "00c0caabcdef" not in str(card)
    assert provenance._cards(None) == ["mt76x2u 0e8d:7612"]


def of_one_model(net, monkeypatch, **addresses):
    """Cards that say all the same of themselves, each with the address it was made with."""
    for index, (name, address) in enumerate(addresses.items()):
        (on_pci(net, name, index) / "phy80211" / "macaddress").write_text(f"{address}\n")
    daemon = WifiDaemon("iwd", "wlan0", True)
    asked_about(monkeypatch, *(dict.fromkeys(addresses, one) for one in ("fw-1", None, daemon)))


def test_two_cards_of_one_model_go_by_a_name_each(net, monkeypatch):
    # They said the same of themselves to the last word, so that one changed for the other
    # half way through a walk was written nowhere.
    of_one_model(net, monkeypatch, wlan0="00:00:5e:00:53:01", wlan1="00:00:5e:00:53:02")
    assert [card["unit"] for card in radios(None)] == [None, None]
    key, told = provenance.cards_key()
    one, other = radios(None)
    assert one["unit"] != other["unit"]
    assert all(re.fullmatch("card-[0-9a-f]{12}", card["unit"]) for card in (one, other))
    assert {k: v for k, v in one.items() if other[k] != v}.keys() == {"interface", "unit"}
    # It is not the address, nor what somebody who had one to try would make of it.
    said = json.dumps([one, other])
    assert not any(part in said for part in ("5e0053", "5e:00:53", key.hex()))
    bare = hashlib.sha256(b"00:00:5e:00:53:01").hexdigest()
    assert one["unit"] != f"card-{bare[:12]}"
    # And it keeps it: under another interface, on another day, and whatever address the
    # system goes by with it.
    (net / "wlan1").rename(net / "wlan7")
    (net / "wlan7" / "address").write_text("d6:11:22:33:44:55\n")
    (again,) = radios(["wlan7"])
    assert again["unit"] == other["unit"]
    assert provenance.cards_key() == (key, None) and "A new key for naming the Wi-Fi cards" in told


def test_the_key_of_the_cards_is_none_of_the_exports_and_is_made_by_a_recording(net, monkeypatch):
    of_one_model(net, monkeypatch, wlan0="00:00:5e:00:53:01")
    capture_settings(None, "busy", None, True)
    kept = config_dir() / "cards.key"
    assert not kept.exists()  # to ask what a card is makes nothing
    key, _ = provenance.cards_key()
    assert kept.read_bytes() == key and stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert not key_path().exists() and read_key(key_path())[0] != key
    # On another machine, with another key, it goes by another name.
    here = radios(None)[0]["unit"]
    kept.write_bytes(b"k" * 32)
    assert radios(None)[0]["unit"] not in (here, None)


@pytest.mark.parametrize(
    "address",
    [
        "02:00:5e:00:53:01",  # made up by its driver, another each time it is plugged in
        "01:00:5e:00:53:01",  # of a group of cards
        "00:00:00:00:00:00",
        "00:00:5e:00:53",
        "00:00:5e:00:53:01:02",
        "not an address",
        "",
        None,
    ],
)
def test_a_card_with_no_address_of_its_own_has_no_name(address, net, monkeypatch):
    of_one_model(net, monkeypatch, wlan0=address)
    if address is None:
        (net / "wlan0" / "phy80211" / "macaddress").unlink()
    provenance.cards_key()
    (card,) = radios(None)
    assert card["unit"] is None and card["firmware"] == "fw-1"


def test_one_spelling_of_an_address_is_one_card(net, monkeypatch):
    provenance.cards_key()
    of_one_model(net, monkeypatch, wlan0="00:00:5E:00:53:0F", wlan1="00:00:5e:00:53:0f")
    one, same = radios(None)
    assert one["unit"] == same["unit"] is not None


def test_a_key_that_cannot_be_had_leaves_the_cards_unnamed_and_described(net, monkeypatch):
    of_one_model(net, monkeypatch, wlan0="00:00:5e:00:53:01")
    kept = config_dir() / "cards.key"
    kept.parent.mkdir(parents=True)

    def told(why):
        key, word = provenance.cards_key()
        assert key is None
        assert word.startswith("The Wi-Fi cards have no name in this log. ") and why in word
        (card,) = radios(None)
        assert (card["unit"], card["firmware"]) == (None, "fw-1")
        assert "--key-file" not in word  # which is the way to name the other key, and not this

    kept.write_bytes(b"short")
    told("holds 5 bytes and a key is 32. Delete it to have a new one made.")
    kept.unlink()
    kept.mkdir()
    told("is not a regular file")
    kept.rmdir()
    kept.symlink_to(net / "nowhere")
    told("does not lead to a file that can be read")
    # Nor does a machine where nobody has a home to keep it in.
    monkeypatch.delenv("XDG_CONFIG_HOME")

    def homeless():
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", homeless)
    told("Could not determine home directory.")


def test_only_the_cards_a_recording_listens_with_are_described(net, monkeypatch):
    on_pci(net)
    on_usb(net)
    said = {"wlan0": "a", "wlan1": "b"}
    daemons = {name: WifiDaemon("wpa_supplicant", name, True) for name in said}
    asked_about(monkeypatch, said, {"wlan0": None, "wlan1": None}, daemons)
    assert [card["interface"] for card in radios(None)] == ["wlan0", "wlan1"]
    assert [card["firmware"] for card in radios(["wlan1"])] == ["b"]
    assert radios(["not-a-card"]) == []


def test_what_a_card_will_not_say_is_unsaid_and_stops_nothing(net, monkeypatch):
    # No driver to ask, a kernel that does not answer and no daemon on D-Bus: the card is
    # in the log all the same, with every key, and the walk starts.
    wifi(net, "wlan0", 0)

    def gone(*args, **kwargs):
        raise OSError(19, "No such device")

    def silent(interface):
        raise TimeoutError("timed out")

    def none(interface=None):
        raise RuntimeError("Scanning needs a Wi-Fi daemon on D-Bus")

    monkeypatch.setattr(provenance, "_firmware", gone)
    monkeypatch.setattr(provenance, "_antennas", silent)
    monkeypatch.setattr(ifpeek, "wifi_daemon", none)
    (card,) = radios(None)
    assert card.pop("interface") == "wlan0"
    assert len(card) == 11 and set(card.values()) == {None}


def test_a_daemon_that_does_not_have_the_card_is_not_the_one_that_scans_with_it(net, monkeypatch):
    # iwd is running and the card is none of its own: written as iwd, it would read as
    # iwd that cannot be told what to sweep, which is another thing.
    on_pci(net)
    asked_about(
        monkeypatch,
        firmware={"wlan0": None},
        antennas={"wlan0": None},
        daemons={"wlan0": WifiDaemon("iwd", None, False)},
    )
    (card,) = radios(None)
    assert (card["daemon"], card["takes_frequencies"]) == (None, None)


def test_the_driver_is_asked_as_ethtool_asks_it(monkeypatch):
    asked = []

    def ioctl(door, request, argument):
        name, where = struct.unpack_from("16sP", argument)
        asked.append((request, name.rstrip(b"\0"), len(argument), ctypes.string_at(where, 4)))
        said = (b"mt7921e", b"6.12.1", b"fw-20260101", b"0000:03:00.0", b"", b"")
        answer = provenance.DRVINFO.pack(3, *said, 0, 0, 0, 0, 0)
        ctypes.memmove(where, answer, len(answer))
        return 0

    monkeypatch.setattr(provenance.fcntl, "ioctl", ioctl)
    assert ask_the_driver("wlan0") == "fw-20260101"
    # SIOCETHTOOL, the interface in a struct ifreq, and ETHTOOL_GDRVINFO where the
    # answer is to be written, which is the 196 bytes of a struct ethtool_drvinfo.
    assert asked == [(0x8946, b"wlan0", 40, u32(3))] and provenance.DRVINFO.size == 196
    # By the name the kernel has it by, which is bytes and need not be UTF-8.
    assert ask_the_driver("wl\udcf1") == "fw-20260101" and asked[1][1] == b"wl\xf1"


@pytest.mark.parametrize("nothing", [b"", b"N/A", b"  "])
def test_a_driver_with_nothing_to_say_of_its_firmware_says_none(nothing, monkeypatch):
    def ioctl(door, request, argument):
        _, where = struct.unpack_from("16sP", argument)
        answer = provenance.DRVINFO.pack(3, b"bridge", b"2.3", nothing, b"N/A", b"", b"", *[0] * 5)
        ctypes.memmove(where, answer, len(answer))
        return 0

    monkeypatch.setattr(provenance.fcntl, "ioctl", ioctl)
    assert ask_the_driver("br0") is None


def test_a_text_of_the_driver_is_read_as_far_as_it_goes():
    assert provenance._said(b"1.0\0left over from another") == "1.0"
    assert provenance._said(b"x" * 32) == "x" * 32
    assert provenance._said(b"caf\xc3\xa9 \xff\0") == "café \ufffd"


def test_the_antennas_are_asked_of_the_kernel_as_iw_asks(net, monkeypatch):
    card = wifi(net, "wlan0", 2)
    antennas = (attr(113, u32(3)), attr(114, u32(7)), attr(105, u32(1)), attr(106, u32(3)))
    door = Door(
        FAMILY,
        # A part at a time, as many as come together, and of this card alone.
        part(2) + part(2, attr(22, b"\0" * 9)),
        part(5, attr(113, u32(15)), attr(114, u32(15))) + part(2, *antennas),
        part(2, attr(71, u32(4))) + DONE,
    )
    monkeypatch.setattr(provenance.socket, "socket", door)
    assert ask_the_kernel(card) == {"available_tx": 3, "available_rx": 7, "tx": 1, "rx": 3}
    assert door.opened == (16, 3, 16) and door.bound == (0, 0)  # AF_NETLINK, raw, generic
    assert door.waits == provenance.NETLINK_WAIT_S and door.shut and not door.answers
    # The controller is asked which family nl80211 is, and then that family for the
    # whole of the card with this number, a part at a time.
    family, wiphy = door.sent
    assert family == message(16, genl(3, attr(2, b"nl80211\0"), version=0), flags=0x1)
    asked = genl(1, attr(174), attr(1, u32(2)), version=0)
    assert wiphy == message(NL80211, asked, flags=0x301)


def test_a_driver_that_cannot_be_asked_which_antennas_are_in_use_says_the_ones_there_are(
    net, monkeypatch
):
    card = wifi(net, "wlan0", 0)
    door = Door(FAMILY, part(0, attr(113, u32(1)), attr(114, u32(1))), DONE)
    monkeypatch.setattr(provenance.socket, "socket", door)
    # With all four all the same, for whoever reads it to find each where it looks.
    assert ask_the_kernel(card) == {"available_tx": 1, "available_rx": 1, "tx": None, "rx": None}


@pytest.mark.parametrize(
    "answers",
    [
        [REFUSED],  # no nl80211 in this kernel
        [FAMILY, REFUSED],  # the card is gone
        [FAMILY, part(0), DONE],  # a kernel that says nothing of antennas
        [FAMILY, part(1, attr(113, u32(3))), DONE],  # another card's, and not this one's
        [FAMILY, part(0, attr(113, b"\x03")), DONE],  # not the four bytes of a number
        [message(16, genl(1, attr(1, b"\x2b"))), DONE],  # a family with no number
        [FAMILY[:-3], DONE],  # cut short
        [b"", DONE],
    ],
)
def test_antennas_the_kernel_does_not_say_are_none(answers, net, monkeypatch):
    card = wifi(net, "wlan0", 0)
    door = Door(*answers)
    monkeypatch.setattr(provenance.socket, "socket", door)
    assert ask_the_kernel(card) is None and door.shut


def test_an_error_ends_what_the_kernel_says_of_a_card_with_what_came_before(net, monkeypatch):
    card = wifi(net, "wlan0", 0)
    door = Door(FAMILY, part(0, attr(113, u32(3))) + REFUSED + part(0, attr(114, u32(3))), DONE)
    monkeypatch.setattr(provenance.socket, "socket", door)
    assert ask_the_kernel(card) == {
        "available_tx": 3,
        "available_rx": None,
        "tx": None,
        "rx": None,
    }
    assert door.answers == [DONE]


def test_a_kernel_that_never_says_it_is_done_is_not_waited_for_forever(net, monkeypatch):
    card = wifi(net, "wlan0", 0)
    monkeypatch.setattr(provenance, "NETLINK_MOST", 3)
    door = Door(FAMILY, *[part(0, attr(113, u32(3)))] * 10)
    monkeypatch.setattr(provenance.socket, "socket", door)
    assert ask_the_kernel(card)["available_tx"] == 3
    assert len(door.answers) == 7
    # And one that stops answering is the socket's own time running out, for `radios`.
    monkeypatch.setattr(provenance.socket, "socket", Door(FAMILY))
    with pytest.raises(TimeoutError):
        ask_the_kernel(card)


def test_a_card_with_no_number_in_the_kernel_is_asked_nothing(net, monkeypatch):
    card = net / "wlan0"
    (card / "wireless").mkdir(parents=True)
    door = Door(FAMILY, DONE)
    monkeypatch.setattr(provenance.socket, "socket", door)
    with pytest.raises(OSError):
        ask_the_kernel(card)
    assert door.opened is None


def test_attributes_and_messages_that_are_cut_short_end_where_they_are_whole():
    whole = attr(1, u32(7)) + attr(0x8002, b"ab")
    assert list(provenance._attributes(whole)) == [(1, u32(7)), (2, b"ab")]
    assert list(provenance._attributes(whole[:-3])) == [(1, u32(7))]
    assert list(provenance._attributes(struct.pack("=HH", 2, 1) + whole)) == []
    assert provenance._attribute(5, b"abc") == struct.pack("=HH", 7, 5) + b"abc\0"
    two = message(43, b"abcd") + message(3, b"")
    assert list(provenance._messages(two)) == [(43, b"abcd"), (3, b"")]
    assert list(provenance._messages(two[:-1])) == [(43, b"abcd")]
    assert list(provenance._messages(struct.pack("=IHHII", 8, 43, 0, 1, 0))) == []


def test_a_recording_says_its_cards_and_what_its_owner_said_of_the_equipment(net, monkeypatch):
    on_pci(net)
    asked_about(
        monkeypatch,
        firmware={"wlan0": "fw-20260101"},
        antennas={"wlan0": None},
        daemons={"wlan0": WifiDaemon("iwd", "wlan0", False)},
    )
    said = capture_settings(None, "busy", None, True, "antenna out of the backpack", "María")
    assert said["wifi_cards"] == ["mt7921e 14c3:7961"]
    assert [card["firmware"] for card in said["radios"]] == ["fw-20260101"]
    assert (said["equipment"], said["walker"]) == ("antenna out of the backpack", "María")
    assert (said["sweep"], said["requested_interval_s"], said["fresh"]) == ("busy", None, True)
    # A description that went wrong in a way nobody thought of stops no recording.
    with monkeypatch.context() as patch:
        patch.setattr(provenance, "radios", lambda interfaces: 1 / 0)
        assert capture_settings(None, "busy", None, True)["radios"] is None
    # And with no card to describe and nothing said, each is there to say so.
    nothing = capture_settings(["not-a-card"], "all", 5, False)
    assert (nothing["radios"], nothing["equipment"], nothing["walker"]) == (None, None, None)
    asked_for = ["sweep", "requested_interval_s", "fresh"]
    assert list(nothing)[-6:] == ["radios", "equipment", "walker", *asked_for]


def test_what_no_file_takes_is_made_writable_before_it_reaches_the_log(net, monkeypatch):
    # An interface is bytes to the kernel, and so are the words of a command line. Where
    # they are no UTF-8, Python has them as text that cannot be written, and the scan
    # that carried them would not be, nor any after it.
    wifi(net, "wl\udcf1", 0)
    monkeypatch.setattr(provenance, "_firmware", lambda interface: "fw")
    monkeypatch.setattr(provenance, "_antennas", lambda interface: None)
    monkeypatch.setattr(ifpeek, "wifi_daemon", lambda interface=None: None)
    said = capture_settings(None, "busy", None, True, "antena, se\udcf1al", "Bego\udcf1a")
    assert (said["equipment"], said["walker"]) == ("antena, se\ufffdal", "Bego\ufffda")
    assert [card["interface"] for card in said["radios"]] == ["wl\ufffd"]
    assert "\ufffd" in json.dumps(said, ensure_ascii=False).encode("utf-8").decode("utf-8")
    # What can be written is as it was.
    assert capture_settings(None, "busy", None, True, "antena, señal")["equipment"] == (
        "antena, señal"
    )


def test_under_a_test_no_card_is_asked_of_this_machine(net):
    # The guard of the suite: a card that a test builds is one whose driver and kernel
    # the test answers for, or the test would be told of a real card with its name.
    from conftest import RealRadioCall

    card = wifi(net, "wlan0", 0)
    with pytest.raises(RealRadioCall):
        provenance._firmware("wlan0")
    with pytest.raises(RealRadioCall):
        provenance._antennas(card)
    with pytest.raises(RealRadioCall):
        radios(None)
