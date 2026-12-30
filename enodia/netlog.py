"""Enodia's log: one JSON object per line.

JSON Lines because of what the log is and where it is written. It is appended to
while walking, from a laptop that may run out of battery mid-line, so a record
has to be one line and a truncated last line has to cost only itself. And its
most hostile input is the SSIDs of other people's networks, which anyone can
choose and which may hold commas, quotes or newlines that no line-oriented text
format survives. What a backend cannot report is `null` here, not a question
mark that has to be parsed back into nothing.
"""

from __future__ import annotations

import json
import re
import secrets
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import pairwise
from math import isfinite
from pathlib import Path
from typing import Any

SCAN_EVENT = "scan"
NEW_EVENT = "new"
CONNECTED_EVENT = "connected"
DISCONNECTED_EVENT = "disconnected"
SCAN_FAILED_EVENT = "scan_failed"
SUSPENDED_EVENT = "suspended"
MARK_EVENT = "mark"
# A scan that somebody following a run asked to come back to. Not a `mark`, which is a crossing.
FLAG_EVENT = "flag"
# What a run that is followed said after a scan: where it had somebody, if anywhere. A record
# of its own, after the scan it is of, and not a field of it: a scan is what the radio heard
# and is written as soon as it is, before anything is made of it, so that one the run fell
# over is in the log to be gone through again.
ANSWER_EVENT = "answer"
# The kernel said it threw input away. A mark is a street corner, so a mark
# that never arrived moves every crossing after it, and the hole belongs in
# the file rather than only in whatever the operator happened to hear.
BUTTON_LOST_EVENT = "button_lost"


def now_iso(ago: float = 0.0) -> str:
    """Local time as ISO 8601 with offset, e.g. 2026-09-05T00:14:03.250-03:00.

    `ago` moves it back by that many seconds. A button press the kernel
    timestamped two seconds before the read that delivered it happened two
    seconds ago, and dating it to the moment it was handled put two crossings at
    the same second.
    """
    when = datetime.now().astimezone()
    return (when - timedelta(seconds=ago)).isoformat(timespec="milliseconds")


BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


def boottime(ago: float = 0.0) -> float | None:
    """Seconds since the machine started, asleep or awake, `ago` seconds back.

    The time of day is set by whoever keeps it, NTP usually, and may jump in the
    middle of a walk. Nothing sets this one, so it is what lines a walk up with
    another log of the same machine. None where the kernel does not keep it.
    """
    if not hasattr(time, "CLOCK_BOOTTIME"):
        return None
    return round(time.clock_gettime(time.CLOCK_BOOTTIME) - ago, 3)


def boot_id() -> str | None:
    """Which start of the machine `boottime` counts from, or None where nothing says."""
    try:
        return BOOT_ID.read_text(encoding="ascii").strip() or None
    except OSError:
        return None


def channel_for(frequency_mhz: int | None) -> int | None:
    """Wi-Fi channel number for a centre frequency in MHz (2.4, 5 and 6 GHz bands)."""
    if frequency_mhz is None:
        return None
    if frequency_mhz == 2484:
        return 14
    if 2412 <= frequency_mhz <= 2472:
        return (frequency_mhz - 2407) // 5
    if 5000 <= frequency_mhz <= 5895:
        return (frequency_mhz - 5000) // 5
    if 5955 <= frequency_mhz <= 7115:
        return (frequency_mhz - 5950) // 5
    return None


# --- What a log holds, however it was written --------------------------------


def parse_timestamp(value: str) -> datetime | None:
    """A record timestamp, in ISO 8601, with its offset from UTC.

    The offset is not optional. Every timestamp Enodia writes carries one, and a
    walk crosses the end of daylight saving like any other hour of the year, so
    a bare wall clock does not say which of two moments it means. Worse, Python
    refuses to compare a naive datetime with an aware one, so a single edited
    line without an offset did not cost itself: it took down every scan in the
    file, out of the sort that puts them in the order they happened.
    """
    try:
        found = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return None if found.utcoffset() is None else found


@dataclass(frozen=True)
class SeenNetwork:
    """One network as some scan saw it."""

    ssid: str
    bssid: str | None
    security: str | None
    frequency: int | None
    signal_dbm: int | None
    signal_percent: int | None
    connected: bool = False
    # How long before its record's time the radio last heard this network, in
    # milliseconds, or None when nothing says. A sweep of every channel takes
    # seconds and its record is written when the sweep ends, so this is what
    # puts a network where it was heard rather than where the sweep finished.
    # It is never negative as heard or as read back. `merged_scans` counts it
    # from the first record of a cycle instead, and a network that a later card
    # heard after that first record was written comes out below nought.
    seen_ms_ago: int | None = None
    # The cycle of the scan that heard it, for one put into a later scan that did not
    # listen on its channel (`filled_in`), and None for one that its own scan heard. A log
    # has every network in the scan that heard it, so this is written in a map and never in
    # a log.
    cycle: int | None = None

    @property
    def channel(self) -> int | None:
        """The channel this frequency falls on. Derived, and ambiguous across
        bands: only the frequency says which band it is."""
        return channel_for(self.frequency)

    @property
    def key(self) -> str:
        """Identity across scans: the BSSID, or the SSID when the backend gives none.

        The address in one spelling of itself, since hexadecimal written out has
        two of every letter and this string is what one network being another is
        decided by. `address` already settles that at both doors a network comes
        in by, and it is settled again here because `locate_scan` takes networks
        from a caller as well, and an identity should not depend on how the
        object was built. The SSID is left alone: "Casa" and "casa" are two
        names somebody chose, not two spellings of one.
        """
        return self.bssid.casefold() if self.bssid else self.ssid

    @property
    def identified(self) -> bool:
        """Whether this network can be told apart from another one at all.

        A backend that reports no BSSID, which iwd sometimes does not, and a
        network that hides its SSID leave nothing to identify it by, and the
        empty key that results is not an identity: it is the same empty key
        every other anonymous network in the world has. Two of them are not
        evidence of anything, and everything here that folds, matches or counts
        networks by key has to leave them out, or a fresh anonymous network
        scores a perfect match against a remembered one and a map reports a
        coincidence of absence as a place.
        """
        return bool(self.key)

    @property
    def open(self) -> bool:
        """True when the network is unencrypted."""
        return self.security == "open"

    @property
    def has_signal(self) -> bool:
        """Whether the backend reported any strength at all for this sighting."""
        return self.signal_dbm is not None or self.signal_percent is not None

    @property
    def strength(self) -> float:
        """Comparable strength: dBm when the backend reports it, else estimated
        from the percentage. With no signal at all it is low enough to lose
        every comparison -- check `has_signal` rather than the value."""
        if self.signal_dbm is not None:
            return float(self.signal_dbm)
        if self.signal_percent is None:
            return -999.0
        return -100.0 + 0.6 * self.signal_percent


@dataclass
class LogRecord:
    """One record of a log: a scan, a list of new networks, or a connection change."""

    event: str
    time: datetime | None = None
    interface: str | None = None
    ssid: str | None = None
    bssid: str | None = None
    frequency: int | None = None
    signal_dbm: int | None = None
    signal_percent: int | None = None
    reason: str | None = None
    seconds: float | None = None
    number: int | None = None
    # The key code of the button that was pressed for a mark. Nothing reads it
    # to place anything, and it is here because a record has to be able to come
    # back whole: a field the writer writes and the reader drops is a field the
    # export had to go behind this type to find, and that second reader of the
    # same file is what every round of this month's bugs came out of.
    key: int | None = None
    cycle: int | None = None
    outing: str | None = None
    networks: list[SeenNetwork] = field(default_factory=list)
    # The frequencies, in MHz, a scan swept, as the kernel named them while it
    # was waited for. A network on one of them that is not in `networks` was
    # listened for and not heard. One on a frequency that is not was never
    # listened for, and missing from the list says nothing about it. None where
    # the radio could not say, and in every log written before Enodia 0.7.0,
    # which reads as it always did: every network missing is missing.
    swept: frozenset[int] | None = None
    # What the scan asked the Wi-Fi daemon to sweep, where it asked for some frequencies
    # and not for every one, and how many milliseconds it was in coming back. Beside
    # `swept` they say what a card and its daemon make of what they are asked: more
    # channels than that, or longer over the same ones than another card. A network of
    # a scan of some channels was heard by that scan where its `seen_ms_ago` is no more
    # than `took_ms`. Both None in every log written by Enodia 0.15.0 or earlier, and
    # `asked` in a scan of every channel since.
    asked: frozenset[int] | None = None
    took_ms: int | None = None
    # The same moment as `time` by the clock nothing sets, in seconds since the
    # machine started, and which start that was. None in every log written
    # before Enodia 0.11.0.
    boottime: float | None = None
    boot_id: str | None = None
    # What `time` said in the log, where `steadied` had to change it.
    wall: datetime | None = field(default=None, compare=False)
    # Which line of its file it was read from, counted from one as an editor counts them. None
    # of one that came off the radio, and of a cycle put together from the records of its cards.
    line: int | None = field(default=None, compare=False)

    # First successful scan of each recording run, including a --resume, and of each part of
    # one from where somebody changed how it scans.
    # Private metadata. public_record deliberately leaves this field out.
    capture: dict[str, Any] | None = None
    # How a run that is followed goes about its answers from this scan on: on which map, and
    # with which of the options of `--locate --watch` for that (`enodia.replay.ways_to_json`).
    # On the first scan of each run that keeps a log, and on the first after somebody had it
    # go about them otherwise. None in every other scan, in the log of a walk, which answers
    # nothing, and in every log written by Enodia 0.15.0 or earlier.
    ways: dict[str, Any] | None = None
    # What the run said after the scan of this `cycle`, in an `answer`: what the scan matched
    # and where the run had somebody after it (`enodia.replay.said_of`).
    # Both name streets, so `public_record` leaves the one out and the export the other.
    said: dict[str, Any] | None = None
    # Which key made the names that a walk made to share has for its access points, on its first
    # scan (`enodia.anonymize.Names.key_name`). None in every other log, whose networks go by
    # the address each was heard with, and in an export by Enodia 0.16.0 or earlier.
    pseudonyms: str | None = None

    @property
    def is_scan(self) -> bool:
        return self.event == SCAN_EVENT

    @property
    def channel(self) -> int | None:
        """The channel of the access point this record associated to, if any."""
        return channel_for(self.frequency)


# What a receiver can actually report. A card hears from about -100 dBm at the
# edge of usable up to -20 with the router on the desk, and a percentage is a
# percentage. A number outside these is not a reading, and here that is not
# merely untidy: `signal_weight` raises ten to the dBm over thirty, so 100000
# arrives as an OverflowError out of an estimate that had no reason to doubt
# its input, and a plausible-looking 500 silently wins every weighting it is in.
SIGNAL_DBM = (-130.0, 0.0)
PERCENT = (0.0, 100.0)
# Generous on purpose: 2.4, 5 and 6 GHz are what anybody walks past, but 900 MHz
# and 60 GHz radios exist and refusing a real reading is worse than carrying an
# odd one. Nothing here does arithmetic on a frequency, only `channel_for`,
# which answers None for anything it does not recognise.
FREQUENCY_MHZ = (100.0, 100_000.0)
# The kernel counts how long ago it heard a network in 32 bits of milliseconds,
# a little under fifty days, so nothing it reports is longer. A longer one is
# not a reading, and it is refused here rather than where it is turned into a
# moment: a year of milliseconds is an OverflowError out of `datetime`.
SEEN_MS_AGO = (0.0, float(2**32 - 1))


def number(value: Any, low: float | None = None, high: float | None = None) -> float | None:
    """A finite number in range, or None for anything else that turned up.

    A log or a map is a file that gets copied about and edited by hand, and JSON
    will happily carry a string where a latitude belongs, or a NaN, which Python
    reads without complaint and which then poisons every average it reaches.
    Refused at the door, where it is one line, rather than found later as a
    TypeError from inside an arithmetic that had no reason to doubt its input.

    Each network of a map is asked for five of these. So nothing is made anew at
    each call: a union of the two types and an infinity out of its name were a
    quarter of the time that it took to read a map.
    """
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        found = float(value)
    except OverflowError:
        # A JSON integer of four hundred digits is an int in Python, and float()
        # refuses it rather than handing back an infinity to be caught below.
        return None
    if not isfinite(found):  # NaN, and both infinities
        return None
    if (low is not None and found < low) or (high is not None and found > high):
        return None
    return found


def whole(value: Any, low: float | None = None, high: float | None = None) -> int | None:
    """A finite number in range as an int, or None. For measurements, where -47.5 is -47.

    A radio that reports a fraction of a dBm has measured something real, and
    dropping the fraction loses nothing anybody was going to use.
    """
    found = number(value, low, high)
    return None if found is None else int(found)


def integer(value: Any, low: int | None = None, high: int | None = None) -> int | None:
    """A whole number, or None. For the numbers that name something, not measure it.

    A cycle and a mark on the paper are identities: cycle 1 is a look at one
    place and mark 1 is a corner somebody wrote down. A fraction there does not
    mean a finer reading, it means the value is not what it says it is, and
    rounding 1.7 down would hand back an answer that collides with the real 1.
    So it is refused rather than rounded.
    """
    found = number(value, low, high)
    return None if found is None or found != int(found) else int(found)


def frequencies(value: Any) -> frozenset[int] | None:
    """The frequencies a scan swept, or None when the record does not say.

    Each one is checked as a network's frequency is, and one that is not a
    frequency is dropped while the rest are kept. What is in the set is read as
    the channels listened to, so a frequency short is an absence or two not
    counted, which is the side a bad line ought to fail on. Anything but a list
    says nothing, and an empty list says that nothing was swept.
    """
    if not isinstance(value, list):
        return None
    found = (whole(one, *FREQUENCY_MHZ) for one in value)
    return frozenset(one for one in found if one is not None)


def address(value: Any) -> str | None:
    """A BSSID as one spelling of itself, or None.

    Hexadecimal written out has two spellings of every letter, and the identity
    of a network is this string compared to another one. `AA:BB:CC:DD:EE:FF` in
    a map and `aa:bb:cc:dd:ee:ff` in a scan are one access point and scored
    nothing in common, so a perfect match came back as "not on the map". The
    file is hand-edited and copied about, which is exactly how the two spellings
    end up in one map.
    """
    found = text(value)
    return None if found is None else found.casefold()


def counted(number: int, one: str, many: str | None = None) -> str:
    """A count with its noun: "1 network", "2 networks", "1 stretch", "3 stretches".

    `many` is the plural when adding an s does not make it. A sentence that
    always wrote the plural read "1 outings" on the first line of the report on
    the first real map, which is the line somebody with a new map reads first.
    """
    return f"{number} {one if number == 1 else many or one + 's'}"


def how_long(seconds: float) -> str:
    """How long something has gone on for: "84 s", and from two minutes on, "12 min"."""
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"


def shown(name: str) -> str:
    """A name as it can be printed: whatever in it is not printable, written out.

    A network's name is thirty-two bytes chosen by a stranger, and it gets here
    from the air. Printed as it came, a name holding an escape sequence cleared
    or recoloured the terminal it was listed on, and one holding a newline put
    a line of its own wording into a reconciliation report, shaped like every
    other row of it. So each character `str.isprintable` refuses, the control
    characters and the ones that turn the direction of the text round among
    them, is written the way Python would escape it, `\\x1b` or `\\n` or
    `\\u202e`. The name can still be told from its neighbour, and it is seen for
    what it holds rather than obeyed. A space of another width is left as it
    is, though Python counts it among them: it moves nothing but itself, and a
    name written in Japanese has one in the middle as a matter of course.

    Only for what a person reads. The log, the map and the GeoJSON keep every
    name exactly as it was heard: those are for a program to read back.
    """
    if name.isprintable():
        return name
    return "".join(
        ch
        if ch.isprintable() or unicodedata.category(ch) == "Zs"
        else ch.encode("unicode_escape").decode("ascii")
        for ch in name
    )


# What Python makes of a byte that is no UTF-8, in a name read off the system or in words
# typed on the command line: half of a pair, which no file takes.
UNWRITABLE = re.compile(r"[\ud800-\udfff]")


def writable(value: Any) -> Any:
    """What a recording says of itself, with nothing in it that a file does not take.

    The name of an interface is bytes to the kernel, and so are the words of a command
    line, the name of a file among them. Where they are no UTF-8 they reach Python as
    text that cannot be written, and the scan that carried them would not be, nor any
    scan after it. Each such byte becomes the mark of a character that could not be read.
    So does half of a pair that a file of JSON spelled out, as the name of a place may be.

    And a number that is none, an infinity or a NaN, is nothing: JSON has no word for it,
    Python writes one all the same, and whoever reads the log refuses the whole line.
    """
    if isinstance(value, str):
        return UNWRITABLE.sub("\ufffd", value)
    if isinstance(value, float) and number(value) is None:
        return None
    if isinstance(value, dict):
        return {key: writable(one) for key, one in value.items()}
    if isinstance(value, list):
        return [writable(one) for one in value]
    return value


# How a line of JSON spells out half of a pair, whichever half it is.
SPELLS_HALF = re.compile(r"\\u[dD][89a-fA-F]")


def _marked(said: Any) -> Any:
    """What a line said, with a mark for each half of a pair: in a name, in the name of a
    field, and however far inside.

    It is changed as it stands, being nobody else's yet, and gone through with no call
    inside another: JSON is read nested far deeper than Python calls, and a line that was
    read is not to be lost to being looked at.
    """
    if isinstance(said, str):
        return UNWRITABLE.sub("\ufffd", said)
    inside = [said]
    while inside:
        holder = inside.pop()
        if isinstance(holder, dict):
            for key, one in list(holder.items()):
                del holder[key]
                holder[UNWRITABLE.sub("\ufffd", key)] = (
                    _marked(one) if isinstance(one, str) else one
                )
                if isinstance(one, dict | list):
                    inside.append(one)
        elif isinstance(holder, list):
            for index, one in enumerate(holder):
                if isinstance(one, str):
                    holder[index] = _marked(one)
                elif isinstance(one, dict | list):
                    inside.append(one)
    return said


def readable(said: Any, line: str) -> Any:
    """What a line of JSON said, with nothing in it that cannot be written again.

    JSON spells any character out as `\\uXXXX`, and one beyond the first 65,536 as two
    of them, a pair. A line may spell out one of a pair and not the other: a name cut
    in the middle of one by whatever wrote the file, or a file somebody made up. That
    is a line of JSON to Python, which reads the half as it stands, and it is text that
    cannot be written again. The scan it came in was read, and then the map it was to
    be added to was not written, nor the copy of the walk made to share, and what was
    written of it for another program stopped at the name.

    So half of a pair is read as the mark of a character that could not be read, which
    is what a byte that is no UTF-8 is read as in the same name, and what a recording
    writes for one (`writable`). The scan is kept, and the name is one a file takes.
    A line is gone through only where it spells one out, which next to none does.
    """
    return _marked(said) if SPELLS_HALF.search(line) else said


# How far inside one another the brackets of a line may go for the line to be read. A
# scan goes five deep with what the walk was made with in it, so nothing that is written
# here comes near it, and it is well short of where the Python that reads the least gives up.
DEEPEST = 100
JSONS_OWN_BRACKET = re.compile(r"[][{}]")


def _goes_too_deep(written: str) -> bool:
    """Whether some JSON has more than DEEPEST brackets open at once, anywhere along it.

    By counting, and without reading it as JSON, which is the thing to be spared. Text
    with that many brackets in it at all is rare, and only that is gone through: a
    bracket inside a name opens nothing, so the names are taken out first, a name being
    what lies between two quotes that no backslash stands before.
    """
    if written.count("[") + written.count("{") <= DEEPEST:
        return False
    # A backslash before a backslash is the two of them and says nothing of what follows,
    # so those go first, and then a quote with one before it is a quote inside a name.
    plain = written.replace("\\\\", "").replace('\\"', "")
    open_now = 0
    for bracket in JSONS_OWN_BRACKET.findall("".join(plain.split('"')[::2])):
        if bracket in "[{":
            open_now += 1
            if open_now > DEEPEST:
                return True
        else:
            open_now -= 1
    return False


def said_in(written: str | bytes, **how: Any) -> Any:
    """What some JSON says, as `json.loads` reads it, and with `how` handed on to it. A
    line of a file as a rule, or the whole of a short file.

    A ValueError for what is no JSON, as there, and for JSON that goes deeper than
    DEEPEST. Python reads JSON with a call inside another for each bracket, and gives up
    past some depth with a RecursionError, which nothing that reads a file here was
    looking out for: one line of brackets ended the reading of a whole log, and every
    command that reads one. The depth is another on each Python, a thousand on 3.11 and
    over fifty thousand on 3.15, so a line that one of them took for a record, and put
    in a dataset to share, was a traceback to another. So what is read is as deep as
    DEEPEST and no deeper, on all of them, which is far past anything written here.

    Bytes are made text of as `json.loads` makes text of them, so that nothing but how
    deep it goes is read differently here.
    """
    if isinstance(written, bytes):
        written = written.decode(json.detect_encoding(written), "surrogatepass")
    if _goes_too_deep(written):
        raise ValueError(f"JSON nested more than {DEEPEST} deep")
    return json.loads(written, **how)


# What ends a line to `str.splitlines`, and to whatever reads a file with it, and that
# JSON leaves as it is inside a name: the "next line" of the old control characters, and
# the two separators Unicode has, of lines and of paragraphs. The other seven that end a
# line to it, the newline among them, JSON spells out.
ENDS_NO_LINE = re.compile("[\x85\u2028\u2029]")
# Those three, and half of a pair: all that JSON writes as it is and a line cannot hold.
NOT_AS_IT_IS = re.compile("[\x85\u2028\u2029\ud800-\udfff]")


def _as_a_line_holds_it(found: re.Match[str]) -> str:
    """One of the three spelled out, or the mark of a character that could not be read."""
    one = found.group()
    return "\ufffd" if UNWRITABLE.match(one) else f"\\u{ord(one):04x}"


def one_line(fields: Any) -> str:
    """A record as the one line of a file that it is, without the newline that ends it.

    A name is written as it is, with its accents and in its own letters, so that a
    file can be read by eye. A network's is thirty-two bytes chosen by a stranger, and
    any of three characters in one made several lines of its scan to whoever read the
    file back, none of them the scan: it was gone, with every other that heard the
    network, and as a rule no count of the lines that were lost had it. So those three
    are spelled out, as JSON spells out a newline, and the name read back is the name.

    And half of a pair, which no file takes, is written as the mark of a character that
    could not be read, wherever in the record it is. What a recording says of itself
    is gone through for one as it is taken (`writable`), and what a line of a file
    spells out as it is read (`readable`), and the name of the card of every record was
    neither: a walk begun with `-i` and a name with a byte that is no UTF-8 in it ended
    at its first scan, with a log of nothing. Whatever else may hold one, the reason a
    scan failed for or a field nobody has thought of yet, a walk is not ended by it:
    the line is one a file takes because of what writes it, and not of what it holds.
    """
    spelled = json.dumps(fields, ensure_ascii=False)
    # None of them is among the first 128, which is all that most lines are made of.
    return spelled if spelled.isascii() else NOT_AS_IT_IS.sub(_as_a_line_holds_it, spelled)


# All that ends a line to `str.splitlines` and is no newline: the three, and five that
# JSON spells out inside a name.
CUT_A_LINE = "\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"


def _is_json(line: str) -> bool:
    """Whether a line is JSON as it stands, whatever it is JSON of.

    One that goes deeper than is read (`said_in`) is taken to be, unread: it is not
    looked into on any Python, and so it is one line, and one that was lost, to all.
    """
    if _goes_too_deep(line):
        return True
    try:
        json.loads(line)
    except ValueError:
        return False
    return True


def lines_of(written: str) -> list[str]:
    """The lines of a file that has a record to a line, each as it was written.

    A line ends at a newline. `str.splitlines`, which is what cut these files, ends
    one at eight more characters, and three of them can be inside a name as they are,
    which is how every file up to Enodia 0.15.0 has them: the record was several
    lines then, and none of them the record. So a line that is JSON as it stands is
    cut nowhere else, and such a record is read whole.

    A line that is not is cut where it always was. A file with a form feed after
    each record was read, and one with the separator of records before each, which
    is how `jq --seq` writes them, and neither is to be read any less for this.
    This is what reads a log, a map, the streets and the log of a GPS.
    """
    lines = written.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not any(end in written for end in CUT_A_LINE):
        return lines
    cut: list[str] = []
    for line in lines:
        if any(end in line for end in CUT_A_LINE) and not _is_json(line):
            cut += line.splitlines()
        else:
            cut.append(line)
    return cut


def text(value: Any) -> str | None:
    """A string, or None. A number where a name belongs is not a name.

    Nothing crashes on an SSID that came back as a list, which is worse than if
    it did: it travels all the way to the report and prints there as `['x']`.
    """
    return value if isinstance(value, str) else None


def network_from_json(fields: dict[str, Any]) -> SeenNetwork:
    """One scanned network, read back from the shape `network_to_json` writes.

    The file's door into the type. `seen_network` is the radio's, and the two
    end at the same object, so a network read off the disk and a network heard a
    second ago are one kind of thing rather than two that resemble each other.
    """
    security = fields.get("security")
    return SeenNetwork(
        ssid=text(fields.get("ssid")) or "",
        bssid=address(fields.get("bssid")) or None,
        security=security.lower() if isinstance(security, str) and security else None,
        frequency=whole(fields.get("frequency"), *FREQUENCY_MHZ),
        signal_dbm=whole(fields.get("signal_dbm"), *SIGNAL_DBM),
        signal_percent=whole(fields.get("signal_percent"), *PERCENT),
        # `is True` and not `bool(...)`: the string "false" is a non-empty
        # string, and turning it into a network you were associated to is the
        # one kind of answer this whole boundary exists to refuse.
        connected=fields.get("connected") is True,
        # Absent from every log written before Enodia 0.7.0, which reads as it
        # always did: each network heard when its scan was written.
        seen_ms_ago=whole(fields.get("seen_ms_ago"), *SEEN_MS_AGO),
    )


def _record_from_json(fields: dict[str, Any], line: int | None = None) -> LogRecord:
    stamp = fields.get("time")
    networks = fields.get("networks")
    return LogRecord(
        event=text(fields.get("event")) or "",
        time=parse_timestamp(stamp) if isinstance(stamp, str) else None,
        interface=text(fields.get("interface")),
        ssid=text(fields.get("ssid")),
        bssid=address(fields.get("bssid")),
        frequency=whole(fields.get("frequency"), *FREQUENCY_MHZ),
        signal_dbm=whole(fields.get("signal_dbm"), *SIGNAL_DBM),
        signal_percent=whole(fields.get("signal_percent"), *PERCENT),
        reason=text(fields.get("reason")),
        outing=text(fields.get("outing")),
        # A cycle and a mark number are counted from one, and both are compared
        # with `max` on the way to deciding what the next one is. A string here
        # used to stop `--resume` and the monitor's own constructor with a
        # TypeError out of an arithmetic that had no reason to doubt its input.
        seconds=number(fields.get("seconds"), 0.0),
        number=integer(fields.get("number"), 1),
        # Counted from zero, unlike the two above: the kernel's key codes begin
        # at KEY_RESERVED, which is 0.
        key=integer(fields.get("key"), 0),
        cycle=integer(fields.get("cycle"), 1),
        networks=[
            network_from_json(n)
            for n in (networks if isinstance(networks, list) else [])
            if isinstance(n, dict)
        ],
        swept=frequencies(fields.get("swept")),
        asked=frequencies(fields.get("asked")),
        # In the 32 bits a network's own age is counted in, which no scan comes near.
        took_ms=whole(fields.get("took_ms"), *SEEN_MS_AGO),
        boottime=number(fields.get("boottime"), 0.0),
        boot_id=text(fields.get("boot_id")),
        capture=_described(fields.get("capture")),
        ways=_described(fields.get("ways")),
        said=_described(fields.get("said")),
        pseudonyms=text(fields.get("pseudonyms")),
        line=line,
    )


def _described(value: Any) -> dict[str, Any] | None:
    """What a record says in words of its own making, as it was written, or None for
    anything that is not that: whoever reads one of its fields checks it as it is read."""
    return value if isinstance(value, dict) else None


def record_to_json(record: LogRecord) -> dict[str, Any]:
    """One record as it is written, which is the inverse of `_record_from_json`.

    The two are a pair on purpose. A log is written by this and read by that, and
    an export of a log is written by neither and read by both, so anything the
    pair disagrees about is a thing that leaves by one door and comes back a
    different shape. That is not a tidiness argument: `--export-public` used to
    copy fields out of the raw JSON alongside them, and a `cycle` of "abc" went
    out as "abc" and came back as nothing, out of a command whose whole job is
    knowing exactly what it published.

    A field that is None is left out rather than written as null, which is what
    the writing side did when it simply did not pass one. `networks` is the
    exception: a scan that heard nothing is a street with no Wi-Fi on it, and an
    empty list is how it says so.
    """
    out: dict[str, Any] = {}
    if record.time is not None:
        # To the millisecond, except where it was only ever known to the second.
        whole_second = record.time.microsecond == 0
        out["time"] = record.time.isoformat(timespec="seconds" if whole_second else "milliseconds")
    out["event"] = record.event
    named: tuple[tuple[str, Any], ...] = (
        ("boottime", record.boottime),
        ("boot_id", record.boot_id),
        ("capture", record.capture),
        ("pseudonyms", record.pseudonyms),
        ("ways", record.ways),
        ("outing", record.outing),
        ("interface", record.interface),
        ("cycle", record.cycle),
        ("ssid", record.ssid),
        ("bssid", record.bssid),
        ("frequency", record.frequency),
        ("signal_dbm", record.signal_dbm),
        ("signal_percent", record.signal_percent),
        ("reason", record.reason),
        ("seconds", record.seconds),
        ("number", record.number),
        ("key", record.key),
        ("asked", None if record.asked is None else sorted(record.asked)),
        ("swept", None if record.swept is None else sorted(record.swept)),
        ("took_ms", record.took_ms),
        ("said", record.said),
    )
    out.update({name: value for name, value in named if value is not None})
    if record.event in (SCAN_EVENT, NEW_EVENT):
        out["networks"] = [network_to_json(one) for one in record.networks]
    return out


def network_to_json(seen: SeenNetwork) -> dict[str, Any]:
    """One network as it is written, the inverse of `network_from_json`.

    Every field written, none of them left out. A network is a row of readings
    and a reading that is missing is itself the finding: iwd reports no BSSID
    and no frequency, and a file that left those out would read as a file that
    was never asked.
    """
    return {
        "ssid": seen.ssid,
        "bssid": seen.bssid,
        "security": seen.security,
        "frequency": seen.frequency,
        "signal_dbm": seen.signal_dbm,
        "signal_percent": seen.signal_percent,
        "connected": seen.connected,
        "seen_ms_ago": seen.seen_ms_ago,
    }


# --- How a log is written ----------------------------------------------------


def seen_network(ap: Any) -> SeenNetwork:
    """An ifpeek `AccessPoint` as the network the rest of the code works with.

    The radio's own door into the type, beside `network_from_json`, which is the
    file's. Both end at the same object, so a live scan and a scan read back an
    hour later are the same thing and not two things that resemble each other.

    The frequency is kept in MHz, as reported, not as a channel number: a
    channel is derived and ambiguous across bands -- channel 1 is 2412 MHz in
    2.4 GHz and 5955 MHz in 6 GHz -- and which band an access point is on is
    what says how far away a given signal strength puts it.

    Anything the backend does not report -- iwd gives no BSSID or frequency --
    is None. Security is kept as the backend spells it, lowercased, with
    "open" for an unencrypted network.

    `seen_ms_ago` is how long before the scan returned the kernel last heard
    the network, which ifpeek reads off the kernel for every backend. It is
    None for one the kernel holds no reading of: after a fresh scan, a network
    the daemon lists from an earlier one.
    """
    security = (ap.security or "").lower()
    # Checked on the way in as well as on the way out. A driver that reports a
    # signal of 100000, or a percentage of 300, is no more believable than an
    # edited line, and a walk writes what it heard straight to the file.
    return SeenNetwork(
        ssid=text(ap.ssid) or "",
        bssid=address(ap.bssid),
        security=security or None,
        frequency=whole(ap.frequency, *FREQUENCY_MHZ),
        signal_dbm=whole(ap.signal_dbm, *SIGNAL_DBM),
        signal_percent=whole(ap.signal_percent, *PERCENT),
        connected=bool(ap.connected),
        seen_ms_ago=whole(ap.seen_ms_ago, *SEEN_MS_AGO),
    )


def record_now(
    event: str, interface: str | None = None, ago: float = 0.0, **fields: Any
) -> LogRecord:
    """A record of something that happened `ago` seconds back, by both clocks, written nowhere.

    The clock goes through `parse_timestamp` on its way in, which looks like
    a detour and is the point: the timestamp of a live capture enters by the
    same door as the timestamp of a line read back off the disk, so there is
    one moment in the program and not a string in one half and a datetime in
    the other.
    """
    return LogRecord(
        event=event,
        time=parse_timestamp(now_iso(ago)),
        boottime=boottime(ago),
        interface=interface or None,
        **fields,
    )


def scan_fields(asked: Iterable[int] | None, took: float | None) -> dict[str, Any]:
    """What a scan record says of how the scan went, from what it asked the daemon to sweep
    (None: every frequency) and the seconds it took (None: nobody timed it).

    To the millisecond, as the age of a network is, and never less than nought: a clock
    that went back did not make the scan come back before it was asked for. Seconds that
    are no number say nothing.
    """
    fields: dict[str, Any] = {}
    if asked is not None:
        fields["asked"] = frozenset(asked)
    seconds = number(took)
    if seconds is not None:
        fields["took_ms"] = round(min(max(seconds * 1000.0, SEEN_MS_AGO[0]), SEEN_MS_AGO[1]))
    return fields


# No number of an interface: that of one that was never looked at.
NEVER = ""


def _radio_of(capture: Mapping[str, Any], interface: str) -> Any:
    """The card behind `interface` as what recorded a walk describes it, or None."""
    for radio in capture.get("radios") or ():
        if radio.get("interface") == interface:
            return radio
    return None


class NetworkLog:
    """Append-only JSON Lines log of scans and connection changes.

    `capture` is what the walk is recorded with, which its first scan says, and `cards`
    asks what cards there are now (`provenance.described_cards`), for one that comes into
    the walk later to be described as well. `number` is what the kernel has an interface by
    (`provenance.interface_number`), which is another when it is another card.
    """

    def __init__(
        self,
        path: str | Path = "networks.jsonl",
        *,
        capture: dict[str, Any] | None = None,
        cards: Callable[[], dict[str, Any]] | None = None,
        number: Callable[[str], str | None] = lambda interface: None,
    ) -> None:
        self.path = Path(path)
        self._cards, self._number = cards, number
        self.captures(capture)
        self._ways: dict[str, Any] | None = None
        # One handle on a file is one run of the loop, and that is one walk, so
        # every record it writes says which. `--resume` replaces this with the
        # token already in the file, since that run is the same walk continuing.
        self.outing = new_outing()
        self._boot_id = boot_id()

    def write(self, record: LogRecord) -> None:
        """Append one record, serialised the one way records are serialised."""
        with self.path.open("a", encoding="utf-8") as f:
            f.write(one_line(record_to_json(record)) + "\n")

    def _append(
        self, event: str, interface: str | None = None, ago: float = 0.0, **fields: Any
    ) -> LogRecord:
        """Build the record this walk is writing, hand it to the serializer, and return it."""
        record = record_now(
            event, interface, ago, boot_id=self._boot_id, outing=self.outing, **fields
        )
        self.write(record)
        return record

    def record_scan(
        self,
        ap_list: Iterable[Any],
        interface: str | None = None,
        cycle: int | None = None,
        swept: Iterable[int] | None = None,
        asked: Iterable[int] | None = None,
        took: float | None = None,
        heard_by: Sequence[str] = (),
    ) -> LogRecord:
        """Record every access point seen in a scan on `interface`, and return the record.

        `cycle` numbers the pass of the loop this scan belongs to. Watching two
        interfaces writes a record each, and they are one look at one place from
        one pair of feet: the reconciliation has to put them back together
        before it reads the pace off them, and the timestamp cannot be trusted
        to say so, since it has one second of resolution and a cycle whose scans
        straddle a second would come apart. The loop knows when a cycle begins,
        so it says.

        A scan record is always what the radio heard. A cycle whose scan cannot
        be trusted, because the daemon refused it or the radio was switched off,
        is recorded as `scan_failed` instead, never as a scan, so an empty list
        here is a street with no Wi-Fi on it.

        `swept` is the frequencies the scan swept, which ifpeek hears the kernel
        name, and None where it could not. It is what lets a network missing
        from the list be told from one on a channel nobody listened to: the
        first is evidence of having moved on, and the second only of a scan
        that did not look there.

        `asked` is the frequencies it asked the daemon to sweep, or None when it asked
        for every one, and `took` how many seconds it was in coming back, or None where
        nobody timed it (`scan_fields`).

        `heard_by` is the cards that a scan with no `interface` is of, where it is what
        several heard between them, as those of `--locate --watch` are. It is not written.
        It is for the log to know when one of them is new to it (`_made_with`).

        The record is returned as it was written, its time included, for a run
        that goes on to use the scan: `--locate --watch` fills in what it
        locates from this record, so that the log, read back and filled in,
        sets the same scans against the map as the run did.
        """
        fields: dict[str, Any] = {"networks": [seen_network(ap) for ap in ap_list]}
        if cycle is not None:
            fields["cycle"] = cycle
        if swept is not None:
            fields["swept"] = frozenset(swept)
        fields.update(scan_fields(asked, took))
        of = heard_by if interface is None else (interface,)
        record = self._append(
            SCAN_EVENT, interface, capture=self._made_with(of), ways=self._ways, **fields
        )
        # Of several cards that scan as one, one that is not in this is one that could not,
        # and nothing else says so.
        if interface is None and heard_by:
            for card in self._looked_at.keys() - {writable(card) for card in heard_by}:
                del self._looked_at[card]
        self._capture = self._ways = None
        return record

    def _made_with(self, cards: Iterable[str]) -> dict[str, Any] | None:
        """What a scan of these cards is to say recorded it, or None where that is said.

        The first scan says it, and described the cards there were as the walk began. One
        plugged in half way was in no description, and whoever set the two against each
        other was told that both were the first. So a card is looked at when it gives the
        walk its first scan, and again when it is back after it could not scan: what is back
        under a name may be another card. One changed for another between two scans, with
        none failed, is told by the number the kernel has its interface by. It is said again
        where that is not what was said.
        """
        if self._settings is None or self._cards is None:
            return self._capture
        # By their names as the description has them.
        numbers = {writable(card): self._number(card) for card in cards}
        new = {card for card, one in numbers.items() if self._looked_at.get(card, NEVER) != one}
        if new:
            self._looked_at |= numbers
            now, said = self._cards(), self._settings
            # Of one that cannot be described now, what was said of it stands.
            if any(
                (radio := _radio_of(now, card)) is not None and radio != _radio_of(said, card)
                for card in new
            ):
                self._capture = self._settings = {**said, **now}
        return self._capture

    def record_answer(self, cycle: int, said: dict[str, Any]) -> LogRecord:
        """Record what a run that is followed said after the scan of a cycle, and return it.

        After the scan and apart from it: the scan is in the log before anything is made of
        it. Its time is when the answer was given, which is the scan's and what it took to
        work out.

        A place is named by whoever made the map, and a map can spell out half of a pair
        (`"\\udc80"`), which is a name that no file takes. The answer is written all the
        same, with a mark where that was, as what a recording says of itself is.
        """
        return self._append(ANSWER_EVENT, cycle=cycle, said=writable(said))

    def record_new_networks(
        self, new_networks: Iterable[Any], interface: str | None = None
    ) -> None:
        """Record the access points seen for the first time."""
        self._append(NEW_EVENT, interface, networks=[seen_network(ap) for ap in new_networks])

    def record_connected(
        self,
        actual_network: str,
        bssid: str | None = None,
        interface: str | None = None,
        frequency: int | None = None,
        signal_dbm: int | None = None,
        signal_percent: int | None = None,
    ) -> None:
        """Record an association to `actual_network`, as the access point comes through.

        The BSSID is what tells one access point from another inside a network
        that has several, so two of these records with the same name and
        different BSSIDs are a roam, not a reconnection. The signal is written
        in the same fields a scanned network uses, and is what makes a roam
        readable afterwards: you moved because the first one was fading.
        """
        self._append(
            CONNECTED_EVENT,
            interface,
            ssid=str(actual_network),
            bssid=bssid,
            frequency=frequency,
            signal_dbm=signal_dbm,
            signal_percent=signal_percent,
        )

    def record_disconnected(self, interface: str | None = None) -> None:
        """Record a disconnection."""
        self._append(DISCONNECTED_EVENT, interface)

    def record_scan_failed(
        self, interface: str | None, reason: str, cycle: int | None = None
    ) -> LogRecord:
        """Record a cycle whose scan the Wi-Fi daemon refused or could not do, and return it.

        Without it, a cycle that produced no scan looks like a cycle that never
        happened, and the reconciliation reads the hole as a street with nothing
        on it. `cycle` is which one it was, where a run may be asked to flag it.

        A card that is back after it is looked at again (`_made_with`), and with no card
        named it was all of them that could not scan.
        """
        if interface is None:
            self._looked_at.clear()
        else:
            self._looked_at.pop(writable(interface), None)
        return self._append(SCAN_FAILED_EVENT, interface, reason=reason, cycle=cycle)

    def record_suspended(self, seconds: float) -> None:
        """Record, on waking, that the machine was asleep for `seconds`."""
        self._append(SUSPENDED_EVENT, seconds=round(seconds, 1))

    def record_button_lost(self, reason: str) -> None:
        """Record that the button's own queue overran and presses may be missing.

        Not a mark and not a failure to scan: the radio is fine and the walk goes
        on. What it says is that the numbered marks either side of it may not be
        consecutive, which is the one thing a reconciliation cannot work out for
        itself from a notebook that counts from one.
        """
        self._append(BUTTON_LOST_EVENT, reason=reason)

    def record_mark(self, number: int, key: int | None = None, ago: float = 0.0) -> None:
        """Record a press of the headset button: crossing `number`, passed `ago` seconds back.

        The notebook line that names this crossing carries the same number, so
        the time comes from here and the name from the paper. Which makes this
        time the whole point of the button, and `ago` is what keeps it the time
        of the press rather than the time the press was dealt with.
        """
        self._append(MARK_EVENT, ago=ago, number=number, key=key)

    def captures(self, settings: dict[str, Any] | None) -> None:
        """Have the next scan say what it is recorded with and how it was asked for: the first
        of a walk, and one that is not asked for as the ones before it were."""
        self._capture = self._settings = settings
        # The cards whose description is known to be of the card that is there, each with the
        # number of its interface when it was looked at.
        described = [radio.get("interface") for radio in (settings or {}).get("radios") or ()]
        self._looked_at: dict[str, str | None] = {
            name: self._number(name) for name in described if isinstance(name, str)
        }

    def goes_by(self, ways: dict[str, Any]) -> None:
        """Have the next scan say how the run that is followed goes about its answers from
        it on: the first of the run, and the first after it is had to go about them otherwise.

        With nothing in them that a file does not take: the map is named by its file, and
        the name of a file is bytes.
        """
        self._ways = writable(ways)

    def record_flag(self, cycle: int) -> None:
        """Record that somebody following the run wants to come back to the scan of a cycle.

        It names the cycle, since they may have gone back to an earlier one, and its time is
        when they asked.
        """
        self._append(FLAG_EVENT, cycle=cycle)


# --- Naming one walk of a file -----------------------------------------------


def new_outing() -> str:
    """A token naming one run of the loop, written on every scan it records.

    An outing used to be named by when its first placed scan happened, and the
    clock has one second of resolution, so two walks that began inside the same
    second were one outing: the map refused the second as already added, and
    `check_map` held the two out together and called it one walk. It is the
    lesson `cycle` taught one layer down, arriving one layer up. Random bytes
    are not a clock and cannot collide by two people being quick.

    Four of them, up to Enodia 0.16.0, were enough for the walks of one person.
    A map can have those of many, and two of one name in it are one walk to
    whatever goes by the name: the menu has the second on the map already when
    it never went in, and a run set against a GPS has them both left out. Among
    ten thousand walks of four bytes each there are two like that in one map of
    eighty-six. With sixteen it is not a thing that happens. A walk is named once
    and keeps its name, so the ones there are keep theirs.
    """
    return secrets.token_hex(16)


def outing_called(walks: Iterable[str], wanted: str) -> str:
    """Which walk somebody means: the one of that name, or else the only one whose name
    begins as they wrote it.

    A name is thirty-two digits, where up to Enodia 0.16.0 it was eight, and nobody types
    that many. The first few tell a walk from the others of a file, as they tell a commit
    from the others of a repository. What begins none of them, or several, comes back as it
    was written, and is then the name of no walk to whoever looks for it, or of the one that
    is called just that.
    """
    begun = [name for name in dict.fromkeys(walks) if name.startswith(wanted)]
    return begun[0] if wanted and len(begun) == 1 else wanted


# A name as `new_outing` makes them.
A_WALK = re.compile(r"\b([0-9a-f]{8})[0-9a-f]{24}\b")


def outing_shown(name: str) -> str:
    """The name of a walk as a person is told it, in a log or in a map: with the first eight
    of its thirty-two digits, which is all that the longest name had up to Enodia 0.16.0.

    A menu of walks with the whole of each was too wide for the terminal it is on, and nobody
    would compare them past the first few. `--outing` takes these for the whole
    (`outing_called`). A name that was not made so is told as it is, but for what a terminal
    would obey (`shown`): it is out of a file, and a map changes hands.
    """
    return shown(A_WALK.sub(r"\1", name))


def last_outing(path: str | Path) -> str | None:
    """The outing the last record of a log belongs to, or None when it says none.

    What `--resume` needs: carrying on into a file is carrying on with the walk
    that is already in it, not beginning a second one that happens to share the
    pages.
    """
    try:
        records = read_log(path)
    except OSError:
        return None
    return next((r.outing for r in reversed(records) if r.outing), None)


def _walks(records: Sequence[LogRecord]) -> list[tuple[str, LogRecord]]:
    """Each record with the walk it belongs to, carrying the last name seen.

    A record that names no walk belongs to the walk in force where it sits. Only
    the ones before any name at all are the walk called "", which is what a log
    written before the token existed is, whole. Reading every unnamed record as
    the start of another walk let one line that lost its token, to an editor or
    a half-written flush, turn into a walk of its own at the end of the file and
    become the one read by default.
    """
    current = ""
    found = []
    for record in records:
        if record.outing:
            current = record.outing
        found.append((current, record))
    return found


def outings(records: Sequence[LogRecord]) -> list[str]:
    """Every walk a log holds, in the order they began."""
    found: list[str] = []
    for name, _ in _walks(records):
        if name not in found:
            found.append(name)
    return found


def records_for_outing(records: Sequence[LogRecord], outing: str | None = None) -> list[LogRecord]:
    """The records of one walk. Without a name, of the last walk in the file.

    `--log walk.jsonl` reused every week appends to the same pages, so a file is
    not a walk and reading it as one went wrong in two ways that both looked
    like an answer. The day came from the first scan in the file, so a notebook
    of the second walk was read against the first walk's date and every scan
    fell outside it. And the button marks of the two walks both counted from
    one, so the second walk's mark 1 took the place of the first walk's, and a
    notebook of `#1` and `#2` was given times from a walk on another day.

    The beginning of a name does for the whole of it (`outing_called`).
    """
    walks = _walks(records)
    wanted = _the_one(walks, outing)
    return steadied([record for name, record in walks if name == wanted])


def _the_one(walks: Sequence[tuple[str, LogRecord]], outing: str | None) -> str:
    """The walk that is meant by `outing`, or the last one of the file without it."""
    if outing is None:
        return walks[-1][0] if walks else ""
    return outing_called((name for name, _ in walks), outing)


CLOCK_SET_S = 0.25  # the time of day moving this much at once was set
CLOCK_NUDGE = 500e-6  # and this much a second is the most NTP moves it without setting it


def steadied(records: Sequence[LogRecord]) -> list[LogRecord]:
    """The records with their times on one clock, where the time of day was set in between.

    Set back, it put scans after the crossing they came before, and the
    crossings themselves out of order; set forward, it stretched the block it
    happened on. `boottime` says how long really passed, so the times are
    written again from it, as they would read had the clock been from the start
    what it was at the end: whoever set it was putting it right.

    A walk whose clock nobody set comes back as it was, to the last record, and
    so does one from before logs carried `boottime`.
    """
    boots: dict[str, list[tuple[float, float]]] = {}
    for record in records:
        if record.time is not None and record.boottime is not None and record.boot_id:
            offset = record.time.timestamp() - record.boottime
            boots.setdefault(record.boot_id, []).append((record.boottime, offset))
    right: dict[str, float] = {}
    for boot, kept in boots.items():
        kept.sort()
        if any(
            abs(later[1] - earlier[1]) > CLOCK_SET_S + CLOCK_NUDGE * (later[0] - earlier[0])
            for earlier, later in pairwise(kept)
        ):
            right[boot] = kept[-1][1]
    if not right:
        return list(records)
    found = []
    for record in records:
        if record.time is not None and record.boottime is not None and record.boot_id in right:
            offset = record.time.timestamp() - record.boottime
            by = timedelta(seconds=round(right[record.boot_id] - offset, 3))
            record = replace(record, time=record.time + by, wall=record.time)
        found.append(record)
    return found


class WalkClock:
    """What the time of day was along a walk during which it was set.

    For the times nobody's program wrote: one in the notebook was read off the
    clock as it stood, and has to be moved as the records around it were.
    """

    def __init__(self, records: Sequence[LogRecord]) -> None:
        moments = sorted(
            (one.time, one.time - one.wall if one.wall is not None else timedelta())
            for one in records
            if one.time is not None
        )
        # Each stretch between two settings: its first and last record, and how
        # far the times in it were moved.
        self._stretches: list[tuple[datetime, datetime, timedelta]] = []
        for moment, by in moments:
            if self._stretches:
                first, _, before = self._stretches[-1]
                if abs((by - before).total_seconds()) <= CLOCK_SET_S:
                    self._stretches[-1] = (first, moment, by)
                    continue
            self._stretches.append((moment, moment, by))

    @property
    def moved_s(self) -> float:
        """The farthest apart two of the clock's settings were, in seconds."""
        moves = [by.total_seconds() for _, _, by in self._stretches]
        return max(moves, default=0.0) - min(moves, default=0.0)

    def moments(self, said: datetime) -> tuple[list[datetime], float]:
        """When the clock said `said`, earliest first, and the doubt where it never did.

        Twice, where it was set back over that time. Never, where it was set
        forward past it, and then the answer is when it was set, in doubt by as
        much as it was moved.
        """
        found: list[datetime] = []
        missed: list[tuple[timedelta, datetime]] = []
        last = len(self._stretches) - 1
        for index, (_, _, by) in enumerate(self._stretches):
            moment = said + by
            # Somewhere between one stretch's last record and the next one's
            # first the clock was set, so both reach across that.
            if index > 0 and moment < (start := self._stretches[index - 1][1]):
                missed.append((start - moment, start))
            elif index < last and moment > (end := self._stretches[index + 1][0]):
                missed.append((moment - end, end))
            else:
                found.append(moment)
        if found:
            return sorted(found), 0.0
        return [min(missed)[1]], self.moved_s


def last_cycle(path: str | Path) -> int:
    """The highest cycle number already in a log, or 0 when there is none.

    A cycle number says which records are one look at one place, so it has to be
    unique inside the file and not merely inside the process that wrote it. A
    restart begins counting from one again, and without this the first cycle of
    the second run and the first of the first become one cycle, folding two
    positions ten minutes apart into a single scan at the earlier one.
    """
    try:
        records = read_log(path)
    except OSError:
        return 0
    return max([0, *(r.cycle for r in records if r.cycle is not None)])


def _refuse_constant(name: str) -> float:
    """Python's json reads NaN and Infinity happily. Nothing here can use them."""
    raise ValueError(f"{name} is not a number this can use")


def _unusable(line: str) -> int:
    """1 when the line is JSON this cannot use, 0 when it is not JSON at all.

    Junk is junk and costs only itself. A line that parses as JSON and carries
    NaN or an infinity is different: it was a record somebody's walk wrote, and
    a reader that drops it silently makes the file smaller without saying so.
    """
    return int(_is_json(line))


def read_log_counting(path: str | Path) -> tuple[list[LogRecord], int]:
    """Parse a log, and say how many of its lines were JSON this cannot use.

    A line that cannot be read is a line that was never finished -- the battery
    went, the process was killed mid-write -- and it costs only itself. The
    count is for the one caller that has to name what it did not carry:
    `--export-public` publishes a copy of a walk, and a copy quietly shorter
    than the walk is the thing that command exists not to do.
    """
    read = list(_lines_read(path))
    # JSON, and not a record. `[1, 2, 3]` is a line this cannot use as much as one
    # carrying a NaN is, and counting only the second made the number smaller than
    # the reason for having it.
    lost = sum(_unusable(line) for line, record in read if record is None)
    return [record for _, record in read if record is not None], lost


def _lines_read(path: str | Path) -> Iterator[tuple[str, LogRecord | None]]:
    """Each line of a log that has something on it, with the record it is, or None.

    A record knows which line it is on, for whoever is told of it to go and look. By the
    newlines alone, as an editor counts, and what `lines_of` cuts one more time is on the
    line it was cut from.
    """
    written = Path(path).read_text(encoding="utf-8", errors="replace")
    for at, whole_line in enumerate(written.split("\n"), 1):
        for line in lines_of(whole_line):
            if not line.strip():
                continue
            try:
                fields = said_in(line, parse_constant=_refuse_constant)
            except ValueError:
                fields = None
            record = None
            if isinstance(fields, dict):
                record = _record_from_json(readable(fields, line), at)
            yield line, record


def read_log(path: str | Path) -> list[LogRecord]:
    """Parse a log, skipping any line that is not a whole JSON object."""
    return read_log_counting(path)[0]


def read_walk(path: str | Path, outing: str | None = None) -> tuple[list[LogRecord], str]:
    """The records of one walk of a log, as `records_for_outing` has them, and which log of
    it that was: the SHA-256 of the lines of that walk, each ended by a newline.

    For a log that holds no other walk that is the file, and what `sha256sum` says of it. Of
    the walk's own lines and not of the file, since `--log walk.jsonl` reused every week is
    another file after each walk, while what it has of the ones before is what it had. It is
    also what a dataset made of that walk has for a log (`--dataset-create --outing`).

    A line that could not be read is of the walk it is in the middle of, as one that names no
    walk is, and at the top of a file it is of the first: that walk lost a line, and is not
    the same as with no line lost.
    """
    read = list(_lines_read(path))
    records = [record for _, record in read if record is not None]
    walks = _walks(records)
    wanted, current, digest = _the_one(walks, outing), walks[0][0] if walks else "", sha256()
    for line, record in read:
        if record is not None and record.outing:
            current = record.outing
        if current == wanted:
            digest.update(f"{line}\n".encode())
    return records_for_outing(records, wanted), digest.hexdigest()


# --- Open networks -----------------------------------------------------------


@dataclass(frozen=True)
class OpenNetwork:
    """An unencrypted network in a log, as its strongest sighting saw it."""

    network: SeenNetwork
    time: datetime | None


def find_open_networks(path: str | Path) -> list[OpenNetwork]:
    """The unencrypted networks recorded in a log, strongest first.

    One entry per network, not per sighting: the same open network seen on
    forty scans is one place you could have connected, not forty.
    """
    best: dict[str, OpenNetwork] = {}
    for record in read_log(path):
        for network in record.networks:
            if not network.open or not network.identified:
                continue
            current = best.get(network.key)
            if current is None or network.strength > current.network.strength:
                best[network.key] = OpenNetwork(network, record.time)
    return sorted(best.values(), key=lambda found: found.network.strength, reverse=True)
