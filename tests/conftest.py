"""Nothing in the test suite may read this machine's network.

Every ifpeek function is replaced by one that raises, so a call that no test
deliberately stood in for fails loudly instead of quietly returning whatever
this laptop's Wi-Fi happens to be doing. Without this, adding a new ifpeek call
to the monitor leaves the suite green while it silently reads the real radio,
and the tests start depending on the machine they run on.
"""

import importlib
import os
import resource
import socket
from contextlib import contextmanager, nullcontext
from pathlib import Path

import ifpeek
import pytest

from enodia import assistant, button, cli, geocode, netlog, preflight, provenance, repair

# Every callable ifpeek exposes, minus its types (AccessPoint and friends, which
# the tests build stand-in data with).
SYSTEM_CALLS = tuple(
    sorted(
        name
        for name in dir(ifpeek)
        if not name.startswith("_")
        and callable(getattr(ifpeek, name))
        and not isinstance(getattr(ifpeek, name), type)
    )
)


class RealRadioCall(BaseException):
    """A test reached the real network, or the real input devices.

    Deliberately not an `Exception`: the monitor catches those on purpose, so
    that a Wi-Fi daemon falling over mid-outing does not kill the scan loop.
    A guard that those clauses can swallow is no guard.
    """


def _refuse(name):
    def refuse(*args, **kwargs):
        raise RealRadioCall(
            f"ifpeek.{name} was called for real. Stand it in from the test's "
            f"fake instead: reading this machine's network makes the test "
            f"depend on the machine it runs on."
        )

    return refuse


@pytest.fixture(autouse=True)
def no_radio(monkeypatch):
    """Refuse every ifpeek call a test has not deliberately stood in for."""
    for name in SYSTEM_CALLS:
        monkeypatch.setattr(ifpeek, name, _refuse(name))


def _ask_no_card(what):
    def refuse(*args, **kwargs):
        raise RealRadioCall(
            f"enodia.provenance.{what} was called for real. Stand it in: it asks the kernel of "
            "this machine about a card, and a test that builds a card of its own would be "
            "told of whichever real one has its name or its number."
        )

    return refuse


@pytest.fixture(autouse=True)
def no_cards(monkeypatch):
    """No Wi-Fi card of this machine is described in a log, unless a test builds one to describe.

    A recording says what it was made with, by asking the kernel which cards there are and
    then each of them, its driver and its daemon, about itself. Under a test there are none,
    and of one that a test builds neither the driver nor the kernel is asked: the test says
    what they answer.
    """
    monkeypatch.setattr(provenance, "NET", Path(os.devnull) / "net")
    for what in ("_firmware", "_antennas"):
        monkeypatch.setattr(provenance, what, _ask_no_card(what))


@pytest.fixture(autouse=True)
def no_gps(monkeypatch):
    """No asterpipe running, whatever this machine has, unless a test says how one is doing."""
    monkeypatch.setattr(preflight, "asterpipe_status", lambda: None)
    monkeypatch.setattr(assistant, "asterpipe_log", lambda: None)


@pytest.fixture(autouse=True)
def no_lock(monkeypatch):
    """systemd is asked for nothing, and is taken to keep the laptop awake for all that ask,
    unless a test says otherwise."""
    for module in (cli, preflight):
        monkeypatch.setattr(module, "kept_awake", nullcontext)
    monkeypatch.setattr(preflight, "desktop_may_suspend", lambda: False)


def _run_nothing(line):
    """`repair.run_line`, refusing to change the machine of whoever is running the suite."""
    raise RealRadioCall(
        f"{line!r} was about to be run for real. Stand in enodia.repair.run_line: what --fix runs "
        "restarts daemons and writes for root, and no test may do that to the machine it is on."
    )


@pytest.fixture(autouse=True)
def nothing_put_right(monkeypatch):
    """No command that `--fix` offers is run, and nobody came in over SSH unless a test says so."""
    monkeypatch.setattr(repair, "run_line", _run_nothing)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)


_real_now_iso, _real_boottime = netlog.now_iso, netlog.boottime


@pytest.fixture(autouse=True)
def one_clock(monkeypatch):
    """No seconds since the start of the machine beside a time of day a test made up.

    A walk whose scans are written a minute apart in no time at all is, by those
    seconds, one whose clock was set forward a minute before every scan.
    """

    def boottime(ago=0.0):
        return _real_boottime(ago) if netlog.now_iso is _real_now_iso else None

    monkeypatch.setattr(netlog, "boottime", boottime)


_real_open_socket = geocode.open_socket


def _only_fake_sockets(
    host,
    port,
    proxy=None,
    timeout=geocode.READ_TIMEOUT_S,
    connect=socket.create_connection,
    import_socks=importlib.import_module,
):
    """open_socket, refusing the real network; a stood-in `connect` passes through.

    Refuses on the default still being the real one rather than on being called
    at all, the way `_only_fake_devices` does, so that every line of `open_socket`
    (the SOCKS branch, `rdns=True`, the missing-PySocks branch) is still reachable
    from a test without anything leaving this machine.
    """
    if connect is socket.create_connection:
        raise RealRadioCall(
            "a real socket was opened. Stand in the `connect` argument of "
            "enodia.geocode.open_socket, or the `fetch` argument of geocode_notebook: "
            "no test may go out to the network, and a lookup that quietly did would "
            "depend on OpenStreetMap being up and on whoever is watching the wire."
        )
    return _real_open_socket(host, port, proxy, timeout, connect, import_socks)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Refuse to open a real socket unless a test stands the connection in."""
    monkeypatch.setattr(geocode, "open_socket", _only_fake_sockets)


_real_list_input_devices = button.list_input_devices


def _only_fake_devices(sysfs=button.SYSFS_INPUT, devices=button.DEV_INPUT):
    """list_input_devices, refusing the real /sys and /dev; a fake tree passes through."""
    if sysfs == button.SYSFS_INPUT or devices == button.DEV_INPUT:
        raise RealRadioCall(
            "the real input devices were listed. Stand in enodia.cli.find_button_devices or "
            "list_input_devices, or pass --button off: tests must not depend on what is "
            "plugged into the machine they run on."
        )
    return _real_list_input_devices(sysfs, devices)


@pytest.fixture(autouse=True)
def no_input_devices(monkeypatch):
    """Refuse to list the real /sys/class/input unless a test stands it in."""
    monkeypatch.setattr(button, "list_input_devices", _only_fake_devices)
    monkeypatch.setattr(cli, "list_input_devices", _only_fake_devices)


def _only_scripted_answers(prompt=""):
    """`input`, refusing the real keyboard.

    The assistant and `--preflight --fix` ask questions, and a test that
    reached this would not fail: it would sit waiting for a key that is never
    coming, in a suite nobody is watching. Every test hands `run_assistant` its
    own `ask`, and stands in `cli.input` for `--fix`.
    """
    raise RealRadioCall(
        "a test asked the real keyboard a question. Pass `ask=` to "
        "enodia.assistant.run_assistant, or stand in enodia.cli.input: a suite that waits for a "
        "keystroke hangs instead of failing."
    )


@pytest.fixture(autouse=True)
def no_keyboard(monkeypatch):
    """Refuse to read the real keyboard unless a test scripts the answers."""
    for module in (assistant, cli):
        monkeypatch.setattr(module, "input", _only_scripted_answers, raising=False)


def _open_no_page(page):
    """`open_page`, refusing the browser of whoever is running the suite."""
    raise RealRadioCall(
        f"{page} was opened for real. Stand in enodia.assistant.open_page: a suite that opens "
        "windows on the screen of whoever runs it is not one to run twice."
    )


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    """Refuse to open a page unless a test stands the browser in."""
    monkeypatch.setattr(assistant, "open_page", _open_no_page)


# Several tests make a file unreadable to check that Enodia says so instead of
# reporting an empty one. Root is not stopped by a mode of 000, so those tests
# would fail for a reason that has nothing to do with the code. Skipped rather
# than quietly passing: a check that does not check anything is worse than one
# that is not there.
as_root = pytest.mark.skipif(
    os.geteuid() == 0, reason="root reads a file whose mode is 000, so there is nothing to test"
)


@pytest.fixture
def no_pipe_is_opened(monkeypatch):
    """To open a pipe is to wait until somebody writes to it, and here nobody ever does."""
    opens = Path.open

    def opened(path, *args, **options):
        assert not path.is_fifo(), path
        return opens(path, *args, **options)

    monkeypatch.setattr(Path, "open", opened)


@contextmanager
def no_room_past(size):
    """While this lasts a file takes `size` bytes and no more, which is what a disk that
    fills up half way through a file does to whoever is writing it.

    By the limit the kernel keeps on the size of a file this process writes, so that the
    write that fails is a real one, in whatever writes the file and however it goes
    about it. Python has the signal that comes with it ignored, and gets the error.
    """
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


# The real outing's map check takes minutes, and the rest of the suite seconds.
# Run with ENODIA_SLOW=1, which one job of the CI does on every push: skipped
# everywhere else rather than dropped, so it cannot be forgotten either.
slow = pytest.mark.skipif(
    not os.environ.get("ENODIA_SLOW"), reason="minutes long: run with ENODIA_SLOW=1"
)


@pytest.fixture(autouse=True)
def data_dir_in_tmp(monkeypatch, tmp_path):
    """Logs written by default go to a temporary XDG_DATA_HOME, never to $HOME."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))


@pytest.fixture(autouse=True)
def config_dir_in_tmp(monkeypatch, tmp_path):
    """And so do the export key and the one that the cards are named by, which are
    secrets this suite must not leave behind.

    Its sibling above covers the logs. Without this one, the first test that
    exported anything, or recorded a walk, would make a real key in the real home
    of whoever ran the suite, once, quietly, and it would still be there years later.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
