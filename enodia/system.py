"""The machine Enodia runs on: where its logs go, what the battery holds, what the lid does.

Everything here reads files the kernel and systemd publish -- sysfs, logind's
configuration -- with the roots as parameters, so that tests hand in a
directory of their own and never look at the machine they run on. The two
exceptions are the clock, whose state the kernel gives only when asked, and
`asterpipe`, which is a command and says for itself how it is doing.
"""

from __future__ import annotations

import ctypes
import os
import re
import secrets
import shutil
import stat
import subprocess
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any

from enodia.netlog import said_in

SESSION_GAP = timedelta(minutes=30)
MAP_FILE = "map.jsonl"
POWER_SUPPLY = Path("/sys/class/power_supply")
LOGIND_CONF = Path("/etc/systemd/logind.conf")
# systemd's own search order, highest priority first (src/basic/constants.h).
# /usr/local/lib was missing here and is a real place distributions use.
LOGIND_DROPINS = (
    Path("/etc/systemd/logind.conf.d"),
    Path("/run/systemd/logind.conf.d"),
    Path("/usr/local/lib/systemd/logind.conf.d"),
    Path("/usr/lib/systemd/logind.conf.d"),
)
SECTION = re.compile(r"^\s*\[([^]]*)\]")
LID_SETTING = re.compile(r"^\s*HandleLidSwitch\s*=\s*(?P<value>\S+)", re.IGNORECASE)
# NetworkManager's own order, and not systemd's: /usr/lib first, then /run,
# then the main file, then /etc, then the internal file it writes itself, with
# the later ones winning. Reusing the logind rule here read it upside down.
NM_CONF = Path("/etc/NetworkManager/NetworkManager.conf")
NM_BEFORE = (Path("/usr/lib/NetworkManager/conf.d"), Path("/run/NetworkManager/conf.d"))
NM_AFTER = (Path("/etc/NetworkManager/conf.d"),)
NM_INTERN = Path("/var/lib/NetworkManager/NetworkManager-intern.conf")
IWD_CONF = Path("/etc/iwd/main.conf")
# Matched wherever they appear rather than inside a named section, the same way
# the lid setting is: a drop-in can put the key under more than one heading and
# the question here is only whether somebody turned it off.
NM_SCAN_MAC = re.compile(r"^\s*wifi\.scan-rand-mac-address\s*=\s*(?P<value>\S+)", re.IGNORECASE)
# A mask fixes some bits of the generated address and leaves the rest to be
# randomised, so with one set "randomised" no longer means the whole address.
NM_SCAN_MASK = re.compile(
    r"^\s*wifi\.scan-generate-mac-address-mask\s*=\s*(?P<value>\S+)", re.IGNORECASE
)
IWD_SCAN_MAC = re.compile(r"^\s*AddressRandomization\s*=\s*(?P<value>\S+)", re.IGNORECASE)
# Not in iwd's manual. Its source reads it, and takes "true", in any case, or "1" for a yes.
IWD_SCAN_OWN_MAC = re.compile(r"^\s*DisableMacAddressRandomization\s*=\s*(?P<value>\S+)")
OFF = ("no", "false", "0", "off", "disabled")
# NetworkManager's booleans, and the reason there are two lists rather than
# one. Reading anything that is not an "off" as an "on" turned
# `wifi.scan-rand-mac-address=banana` into a green line saying the scans are
# randomised, which is the one answer this check exists not to give.
ON = ("yes", "true", "1", "on")
# `[.config] enable=false` makes NetworkManager skip a file whole. It also
# takes predicates (`nm-version-min:1.2`, `env:TAG`, `except:`), and which way
# those fall depends on the running daemon and its environment, neither of
# which is read here, so a file carrying one is reported as unread rather than
# guessed at. The main NetworkManager.conf cannot be disabled this way.
NM_ENABLE = re.compile(r"^\s*enable\s*=\s*(?P<value>\S+)", re.IGNORECASE)


def data_dir(environ: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """Where the logs go: `$XDG_DATA_HOME/enodia`, or `~/.local/share/enodia`."""
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_DATA_HOME")
    root = Path(base) if base else (home or Path.home()) / ".local" / "share"
    return root / "enodia"


def config_dir(environ: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """Where what Enodia is told goes: `$XDG_CONFIG_HOME/enodia`, or `~/.config/enodia`.

    Apart from the data directory, which is where the walks go. All that lives
    here is the key `--export-public` pseudonymises with and the one that the
    Wi-Fi cards are named by, and a secret has no business sitting among the
    outings: `session_log_path` picks the newest file in the data directory to
    resume from, and a directory Enodia writes logs into is not the place to
    leave something that must not be published by accident.
    """
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else (home or Path.home()) / ".config"
    return root / "enodia"


def map_path(environ: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """Where the fingerprint map lives: `<data dir>/map/map.jsonl`.

    In a directory of its own, and not beside the logs, which is not tidiness.
    `session_log_path` resumes the newest log sitting in the data directory, and
    a map taken for one would have scan records appended to it, wrecking both.
    `kind_of` tells them apart, by a first line that a file can always be
    without.
    """
    return data_dir(environ, home) / "map" / MAP_FILE


# What each JSON Lines file of a walk has in every line of it, and the others do
# not: Enodia's log an event, gpsd's a class, the map how far along a block its
# scan was taken, or which source its fingerprints are of, and the streets file
# what each line draws.
KINDS = {
    "log": ("event",),
    "gps": ("class",),
    "map": ("fraction", "source"),
    "streets": ("street", "road", "building", "water", "river", "park"),
}
LINES_TO_TELL = 20  # a first line cut short tells nothing, and the next one does
LONGEST_LINE = 1 << 20  # bytes: far past any scan, and short of a whole file with no line in it


def kind_of(path: Path) -> str | None:
    """Which of the files of a walk this one is, by its first line that says.

    "log", "gps", "map" or "streets", and None for one that is empty, that is
    none of them or that cannot be read. By what is in it and not by its name:
    they are all called something.jsonl, and nobody has to call any of them
    anything in particular. A pipe is none of them, and is not opened to find
    out: that waits for somebody to write to it (`files_named`).

    A byte that is no text says nothing against a line, as to those who read the
    rest of the file: with one network that has such a name in view of each of its
    first scans, a log was none, and no walk of a map was from it.
    """
    if not os.path.isfile(path):
        return None
    try:
        with path.open("rb") as lines:
            for _ in range(LINES_TO_TELL):
                try:
                    line = lines.readline(LONGEST_LINE).decode("utf-8-sig", errors="replace")
                    fields = said_in(line)
                except ValueError:
                    continue
                if isinstance(fields, dict):
                    for kind, given_away_by in KINDS.items():
                        if any(name in fields for name in given_away_by):
                            return kind
    except OSError:
        pass
    return None


def files_named(directory: Path, *patterns: str) -> list[Path]:
    """The files of a directory that are called like one of some patterns, by their names, and
    none where they cannot be listed.

    What is called so and is no file is left out. Whoever lists these opens each of them, to
    see what it is, and to open a pipe is to wait until somebody writes to it. One called
    `x.jsonl` among the logs had every walk hang before its first word, with nothing on the
    screen to say why, on its way to choosing where to record.
    """
    try:
        there = [path for pattern in patterns for path in sorted(directory.glob(pattern))]
    # `Path.glob` swallows the errors it meets while walking, so on this
    # Python a directory that cannot be read comes back empty rather than
    # raising. The guard is for the one that raises instead, and a menu that
    # was only listing files is not worth a traceback either way.
    except OSError:  # pragma: no cover - glob does not raise here
        return []
    return [path for path in there if os.path.isfile(path)]


def session_logs(directory: Path) -> list[Path]:
    """The logs in a directory, the most recently written first, creating nothing.

    `session_log_path` needs this list and makes the directory on its way to it,
    which is right when an outing is about to be written into it and wrong when
    something only wants to look. A directory that is not there holds no logs,
    and so does one that cannot be read: neither is worth a traceback out of a
    menu that was only drawing a list.

    One entry failing is one entry lost and not the listing. A link to a log
    that was moved away cannot be asked when it was written, and answering that
    by handing back nothing turned a directory with one broken name in it into
    an empty one, hiding every outing the operator actually has.

    The log of a GPS is not one of them, nor a map or a streets file, wherever
    it was left. A GPS logging in the same directory writes every second, so its
    file was always the newest, and `--resume` carried the walk on inside it.
    """
    written = []
    for path in files_named(directory, "*.jsonl"):
        with suppress(OSError):  # one that went away since it was listed
            written.append((path.stat().st_mtime, path))
    newest = [path for _, path in sorted(written, reverse=True)]
    return [path for path in newest if kind_of(path) in ("log", None)]


def session_log_path(
    directory: Path,
    now: datetime | None = None,
    gap: timedelta = SESSION_GAP,
    resume: bool = False,
) -> tuple[Path, bool]:
    """The log for this outing, and whether it continues one already under way.

    One outing, one file: a log, a notebook, one reconciliation, and the
    button's marks start from one every time. Every call is a new outing, with
    a fresh file named by the time it starts, unless `resume` asks to carry on:
    then the newest log in `directory` is this outing's if it was written to
    less than `gap` ago, a restart after a crash or a battery swap, and a new
    file it is otherwise.
    """
    now = now if now is not None else datetime.now().astimezone()
    directory.mkdir(parents=True, exist_ok=True)
    logs = session_logs(directory)
    if logs and resume:
        last_written = datetime.fromtimestamp(logs[0].stat().st_mtime).astimezone()
        # A file that says it was written in the future is a clock that moved or
        # an mtime that came off another machine, and a negative age is under
        # every gap there is. Whatever it is, it is not an outing interrupted
        # thirty minutes ago, and continuing one on that basis puts a new walk
        # into somebody else's file.
        if timedelta(0) <= now - last_written < gap:
            return logs[0], True
    # Two outings started inside one second would otherwise be handed the same
    # name, and the second would append to the first: one file holding two
    # walks, with the marks of both numbered from one.
    stem = now.strftime("%Y-%m-%dT%H-%M-%S")
    path = directory / f"{stem}.jsonl"
    twice = 2
    while path.exists():
        path = directory / f"{stem}-{twice}.jsonl"
        twice += 1
    return path, False


def _beside(target: Path) -> tuple[int, Path] | None:
    """A new file beside `target` to write it into, open, and its name. None where moving
    a file under the name would change more than what the file says, or cannot be done,
    and it is to be written in place.

    Through a link, which would be left pointing at the file from before. Into what is no
    file, a pipe or a terminal. Into a file with another name as well, which would go on
    holding what it held under that one. Into somebody else's file, which would become
    this user's, into one with a list of who may read it or anything else set on it that
    a new file is made without (`_set_apart`), and into one that may not be written,
    which is refused there as it always was. And in a folder that takes no new file.
    """
    try:
        before = target.lstat()
    except FileNotFoundError:
        before = None
    except OSError:
        return None
    if before is not None and not (
        stat.S_ISREG(before.st_mode)
        and before.st_nlink == 1
        and before.st_uid == os.geteuid()
        and os.access(target, os.W_OK)
        and not _set_apart(target)
    ):
        return None
    # A name nobody can guess, made with O_EXCL, for the reason the map's own temporary
    # is: a path that is already there is refused, a link somebody left waiting included.
    part = target.with_name(f".{target.name}.{secrets.token_hex(8)}.part")
    try:
        handle = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    except OSError:
        return None
    if before is not None:
        # Whose it is and who may read it are not changed by writing it again: the group
        # and the mode of the file from before, where a new one has those of the umask.
        try:
            if os.fstat(handle).st_gid != before.st_gid:
                os.fchown(handle, -1, before.st_gid)
            os.fchmod(handle, stat.S_IMODE(before.st_mode))
        except OSError:
            os.close(handle)
            part.unlink(missing_ok=True)
            return None
    return handle, part


def _set_apart(target: Path) -> bool:
    """Whether a file has something set on it that a new file beside it is made without:
    an access control list, which is who else may read it, or any other extended
    attribute. The label SELinux gives every file is not one, since a new file is given
    its own. Where the file system has no such thing, there is nothing set."""
    try:
        return any(name != "security.selinux" for name in os.listxattr(target))
    except OSError:
        return False


@contextmanager
def written_whole(path: str | Path, newline: str | None = None) -> Iterator[IO[str]]:
    """A file to write the whole of `path` into, which is at `path` once all of it is
    written and on the disk, and not before.

    What a command writes under a name it was given, the table of `--csv`, the map of
    `--geojson`, a plan, the streets, used to be written into the name itself, and
    opening a file to write empties it before the first line goes in. A disk that filled
    half way through, or anything else that stopped the writing, left a file that ends in
    the middle under the name and nothing of the one that was there. Half a table reads
    like the table of a shorter walk, and streets cut short are a smaller map that looks
    like any other. So the file is written beside the name and moved under it, and until
    then the name holds what it held: the file from before, or none.

    The file keeps the mode and the group the one before had, or has the ones a new file
    is given, since these are for other programs to open. Where a file cannot be moved
    under the name and leave all but its contents as they were (`_beside`), it is written
    in place as it always was.
    """
    target = Path(path)
    made = _beside(target)
    if made is None:
        with target.open("w", encoding="utf-8", newline=newline) as out:
            yield out
        return
    handle, part = made
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline=newline) as out:
            yield out
            # On the disk before the move, so that the name never has a file under it
            # whose contents did not arrive.
            out.flush()
            os.fsync(handle)
        os.replace(part, target)
    finally:
        # Gone already after a move that worked, and not left beside the file after
        # one that did not.
        part.unlink(missing_ok=True)
    # The move is the folder's to keep, and until it is on the disk too a power cut can
    # leave the name with the file from before, which is whole as well. A folder that
    # will not be flushed, as those of some file systems will not, is no failure to
    # write the file.
    with suppress(OSError):
        folder = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


@contextmanager
def made_whole(path: str | Path, newline: str | None = None) -> Iterator[IO[str]]:
    """A new file to write the whole of `path` into, which is there once all of it is
    written and is not there otherwise. A FileExistsError where there is one already, a
    link included, and that one is left as it is.

    For a file that is never written over, a notebook somebody may have put right by
    hand. One of those written half way, by a disk that filled, was the notebook of a
    shorter walk to whatever read it, and it stayed: the next run found it there and
    left it alone, as it leaves any. So it is made under its own name, which is what
    refuses a name that is taken, and taken away again if the writing stops.
    """
    target = Path(path)
    with target.open("x", encoding="utf-8", newline=newline) as out:
        try:
            yield out
            # Now, and not as the file is shut, where what the disk refuses would be
            # found out with the file already left under its name.
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            # The one made here, and not another that has taken its name since.
            with suppress(OSError):
                if os.path.samestat(os.fstat(out.fileno()), target.lstat()):
                    target.unlink()
            raise


class Unreadable(str):
    """A file that is there and could not be read, standing in for its contents.

    Not the same answer as a file that is not there, and the preflight used to
    give both the same one. A drop-in in `/etc` that this cannot open is a file
    logind reads perfectly well with its own privileges, so skipping it and
    reporting what the vendor's copy said is a green line about a configuration
    that is not the machine's. It is a `str` so that every reader can go on
    finding nothing in it, and the ones that report to a person ask whether the
    file was readable before calling the answer settled.
    """

    __slots__ = ()


def _read(path: Path) -> str | None:
    """A file's contents, None when it is not there, `Unreadable` when it is.

    An unreadable file is empty to every parser here, which is what stops a
    permission error from becoming a traceback, and it stays distinguishable to
    anything that has to say how sure it is.
    """
    try:
        return path.read_text(errors="replace").strip()
    except FileNotFoundError:
        return None
    except OSError:
        return Unreadable()


def battery(root: Path = POWER_SUPPLY) -> tuple[int, str] | None:
    """Charge of the first battery, 0-100, and its status ("Discharging", "Charging", "Full");
    None when the machine has no battery the kernel reports."""
    for supply in sorted(root.glob("*")):
        if _read(supply / "type") != "Battery":
            continue
        capacity = _read(supply / "capacity")
        if capacity is None or not capacity.isdigit():
            continue
        return int(capacity), _read(supply / "status") or "Unknown"
    return None


def unreadable(files: Sequence[Path]) -> tuple[Path, ...]:
    """The files of a search that are there and cannot be read."""
    return tuple(path for path in files if isinstance(_read(path), Unreadable))


def _last_setting(
    files: Sequence[Path], pattern: re.Pattern[str], section: str | None = None
) -> str | None:
    """The last time a key is set across a main file and its drop-ins, in order.

    `section` restricts the search to one `[Heading]`, because a key outside the
    heading it belongs to is not configuration, it is a line that looks like it.
    """
    setting = None
    for path in files:
        text = _read(path)
        if text is None:
            continue
        inside = section is None
        for line in text.splitlines():
            heading = SECTION.match(line)
            if heading is not None and section is not None:
                inside = heading.group(1).strip().casefold() == section.casefold()
                continue
            found = pattern.match(line) if inside else None
            if found:
                setting = found.group("value")
    return setting


def dropin_files(main: Path, directories: Sequence[Path]) -> list[Path]:
    """The files systemd would read, in the order it would read them.

    Not simply every directory in turn. systemd collects the drop-ins from all
    of them keyed by filename, keeps the copy from the highest-priority
    directory for each name, and then reads what is left **sorted by filename**,
    the last one winning. Walking the directories one after another instead lets
    `/usr/lib/10-vendor.conf` overwrite `/etc/90-local.conf`, which is backwards:
    the administrator's file is the one that is supposed to win, and here that is
    the difference between reporting that the lid is safe and the laptop
    suspending inside the backpack.
    """
    winners: dict[str, Path] = {}
    for directory in directories:
        for path in sorted(directory.glob("*.conf")):
            winners.setdefault(path.name, path)
    return [main, *(winners[name] for name in sorted(winners))]


def networkmanager_files(
    conf: Path = NM_CONF,
    before: tuple[Path, ...] = NM_BEFORE,
    after: tuple[Path, ...] = NM_AFTER,
    intern: Path = NM_INTERN,
) -> list[Path]:
    """The files NetworkManager reads, in the order it reads them, last winning.

    With the shadowing, which is a separate rule from the ordering and does not
    fall out of it. A `10-wifi.conf` in `/etc/NetworkManager/conf.d` hides the
    `10-wifi.conf` in `/usr/lib` **entirely**, so a key the vendor's copy sets
    and the administrator's does not is simply not applied. Reading both and
    letting the later win looks the same until the two files set different keys,
    and then it reports a setting nothing is actually using.
    """
    # Highest priority first, so the first sighting of a name is the survivor:
    # /etc, then /run, then /usr/lib.
    survives: dict[str, Path] = {}
    for directory in (*reversed(after), *reversed(before)):
        for path in sorted(directory.glob("*.conf")):
            survives.setdefault(path.name, path)

    def kept(directory: Path) -> list[Path]:
        return [
            path for path in sorted(directory.glob("*.conf")) if survives.get(path.name) == path
        ]

    files: list[Path] = []
    for directory in before:
        files.extend(kept(directory))
    files.append(conf)
    for directory in after:
        files.extend(kept(directory))
    files.append(intern)
    return files


def nm_file_enabled(path: Path) -> bool | None:
    """Whether NetworkManager loads this file: True, False, or None for cannot tell.

    A snippet with `[.config] enable=false` is skipped whole, so reading it and
    letting its keys win reports a setting nothing is using. `enable` also takes
    predicates about the daemon's version and environment, and those are not
    evaluated here, so such a file answers None and the caller says it could not
    tell rather than picking an answer.
    """
    text = _read(path)
    if text is None:
        return True
    section = ""
    for line in text.splitlines():
        heading = SECTION.match(line)
        if heading is not None:
            section = heading.group(1).strip().casefold()
            continue
        if section != ".config":
            continue
        setting = NM_ENABLE.match(line)
        if setting is not None:
            value = setting.group("value").casefold()
            if value in ON:
                return True
            if value in OFF:
                return False
            return None
    return True


def _by_section(files: Sequence[Path], pattern: re.Pattern[str]) -> dict[str, str]:
    """The last value each section sets, across the files in the order given."""
    found: dict[str, str] = {}
    for path in files:
        text = _read(path)
        if text is None:
            continue
        section = ""
        for line in text.splitlines():
            heading = SECTION.match(line)
            if heading is not None:
                section = heading.group(1).strip().casefold()
                continue
            setting = pattern.match(line)
            if setting is not None:
                found[section] = setting.group("value")
    return found


@dataclass(frozen=True)
class ScanMac:
    """What the daemons were told about the address a scan goes out under."""

    devices: dict[str, str]
    """`wifi.scan-rand-mac-address` by device section, which is where it counts."""
    elsewhere: dict[str, str]
    """The same key in a section NetworkManager does not read device properties from."""
    masks: dict[str, str]
    """`wifi.scan-generate-mac-address-mask` by device section, when one is set."""
    iwd: str | None
    """iwd's `AddressRandomization`, which is about the interface address."""
    unsure: tuple[tuple[Path, str], ...]
    """Files whose part in the answer could not be established, and why."""
    iwd_own: bool = False
    """Whether iwd was told to scan under the interface's own address, which it does not else."""


def _for_devices(sections: dict[str, str]) -> dict[str, str]:
    """Only the sections NetworkManager reads device properties from.

    `wifi.scan-rand-mac-address` is a device property, so `[device]` and the
    `[device-*]` sections that match by device. The same line under `[main]`
    parses exactly as well and does nothing, and reporting it as the machine's
    setting turned a mistake into a green line saying the scans are randomised.
    """
    return {
        name: value
        for name, value in sections.items()
        if name == "device" or name.startswith("device-")
    }


def _elsewhere(sections: dict[str, str]) -> dict[str, str]:
    """The sections that are not device sections, to be reported as doing nothing."""
    return {
        name: value
        for name, value in sections.items()
        if not (name == "device" or name.startswith("device-"))
    }


def scan_mac_setting(
    nm_conf: Path = NM_CONF,
    nm_before: tuple[Path, ...] = NM_BEFORE,
    nm_after: tuple[Path, ...] = NM_AFTER,
    nm_intern: Path = NM_INTERN,
    iwd_conf: Path = IWD_CONF,
) -> ScanMac:
    """What NetworkManager and iwd say about the MAC a scan goes out under.

    A scan is not only listening. Asking the daemon for a fresh one makes the
    card send probe requests, and a probe request carries the sender's MAC, so
    walking a neighbourhood scanning every few seconds lays down a trail under
    whatever address the card is using. Randomising it is the difference between
    a trail and a series of unrelated sightings.

    Nothing here changes anything: that needs root, it fights the daemon that
    owns the interface, and both daemons already have a supported way to do it
    that survives reconnects. This only reads what they were told, which is what
    the operator wants to know before the zip closes rather than after.

    NetworkManager's half comes back keyed by the section that set it, because
    `[device-wlan0]` and `[device-wlan1]` can say different things through
    `match-device` and then there is no single answer for the machine. Working
    out which one applies to a given card means implementing NetworkManager's
    device matching, so instead the disagreement is handed up and reported.

    The two daemons do not mean the same thing. NetworkManager's
    `wifi.scan-rand-mac-address` is about scanning specifically, and its default
    is a random locally administered address. iwd's `AddressRandomization` is
    documented as the address the interface uses, which is a related question
    and not the same one, so it is handed back separately rather than folded
    into a single verdict about scanning.
    """
    files = networkmanager_files(nm_conf, nm_before, nm_after, nm_intern)
    # The main file cannot be disabled, so its `[.config]` is not consulted.
    read: list[Path] = []
    unsure: list[tuple[Path, str]] = []
    for path in files:
        enabled = True if path == nm_conf else nm_file_enabled(path)
        if enabled is None:
            unsure.append((path, "a [.config] enable= this cannot evaluate"))
        elif enabled:
            read.append(path)
    unsure.extend((path, "no permission to read it") for path in unreadable(read))
    unsure.extend((path, "no permission to read it") for path in unreadable([iwd_conf]))
    return ScanMac(
        _for_devices(_by_section(read, NM_SCAN_MAC)),
        _elsewhere(_by_section(read, NM_SCAN_MAC)),
        _for_devices(_by_section(read, NM_SCAN_MASK)),
        _last_setting([iwd_conf], IWD_SCAN_MAC),
        tuple(unsure),
        (_last_setting([iwd_conf], IWD_SCAN_OWN_MAC, section="Scan") or "").lower()
        in ("true", "1"),
    )


def lid_switch_setting(
    conf: Path = LOGIND_CONF,
    dropins: tuple[Path, ...] = LOGIND_DROPINS,
) -> tuple[str | None, tuple[Path, ...]]:
    """`HandleLidSwitch` as logind will read it, or None when nothing sets it.

    Read the way systemd reads it: the main file, then the drop-ins from every
    search directory collected by filename and sorted by it, with the highest
    priority copy of each name kept, the last one winning. Only `[Login]`
    counts. None means systemd's own default applies, which is `suspend`: the
    walk ends when the zip closes, unless Enodia keeps the laptop awake
    (`awake.kept_awake`). A desktop environment may take the lid switch over and
    ignore all of this, which nothing here can see.
    """
    files = dropin_files(conf, dropins)
    return _last_setting(files, LID_SETTING, section="Login"), unreadable(files)


# --- The clock ---------------------------------------------------------------

TIMESYNCD = Path("/run/systemd/timesync/synchronized")  # touched at every synchronization
MAX_ERROR_US = 16_000_000  # where the kernel's own estimate of the error stops: out of sync


class _Timex(ctypes.Structure):
    """The start of the C library's struct timex, and room for the rest of it."""

    _fields_ = (
        ("modes", ctypes.c_uint),
        ("offset", ctypes.c_long),
        ("freq", ctypes.c_long),
        ("maxerror", ctypes.c_long),
        ("rest", ctypes.c_byte * 512),
    )


def clock_synchronized() -> bool | None:
    """Whether the kernel holds the time of day to be synchronized, or None if it cannot say.

    What `timedatectl` prints, read where it reads it, so that it answers for
    any NTP daemon and without systemd.
    """
    timex = _Timex()  # modes 0, which only reads
    try:
        failed = ctypes.CDLL(None).adjtimex(ctypes.byref(timex)) < 0
    except (OSError, AttributeError):
        return None
    return None if failed else timex.maxerror < MAX_ERROR_US


def since_written(path: Path) -> float | None:
    """Seconds since a file was last written to, or None for one that is not there or says ahead."""
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return None
    return age if age >= 0.0 else None


def since_last_sync(path: Path = TIMESYNCD) -> float | None:
    """Seconds since systemd-timesyncd last set the clock right, or None where it never did."""
    return since_written(path)


def asterpipe_status() -> dict[str, Any] | None:
    """What a running `asterpipe up` says of the GPS it is receiving, or None when none runs.

    Empty when one runs and what it said cannot be read, which is another thing.
    Asked through its command and not by reading its files, whose place and
    whose leftovers are its own business.
    """
    command = shutil.which("asterpipe")
    if command is None:
        return None
    try:
        asked = subprocess.run(
            [command, "status", "--json"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if asked.returncode:
        return None
    try:
        status = said_in(asked.stdout)
    except ValueError:
        return {}
    return status if isinstance(status, dict) else {}


def asterpipe_log() -> Path | None:
    """The file a running `asterpipe up` writes its positions to, or None when there is none.

    It says it the way it was typed, which is as it is from the directory it was
    started in, and that is seldom the one Enodia was.
    """
    status = asterpipe_status() or {}
    log, pid = status.get("log"), status.get("pid")
    if not isinstance(log, str):
        return None
    if Path(log).is_absolute():
        return Path(log)
    try:
        return Path(os.readlink(f"/proc/{pid}/cwd")) / log
    except OSError:
        return None


def over_ssh() -> bool:
    """Whether whoever is typing came in over SSH, by what its server leaves in the environment.

    tmux and screen have the environment they were started with, so inside one that was
    started at the laptop this can say no to somebody who joined it over SSH.
    """
    return bool(os.environ.get("SSH_CONNECTION"))


def open_page(page: Path) -> bool:
    """Open a page in the desktop's browser, and whether there was one to ask.

    Only where there is a desktop. Without one, as over ssh, `xdg-open` looks for a
    browser that runs in a terminal, and would open it in this one, over the run.
    What the browser prints is not the run's either, and it is started apart, so
    that the Ctrl+C that ends the run does not close it. By its absolute path,
    since `xdg-open` takes one that begins with a dash for an option.
    """
    command = shutil.which("xdg-open")
    if command is None or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        subprocess.Popen(
            [command, str(page.absolute())],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    return True
