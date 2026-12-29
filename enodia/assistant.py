"""A guided menu over the commands Enodia already has.

Enodia is nearly seventy flags in one flat parser, and the workflow they add up
to (walk, write the notebook, add to the map, locate, check) is only obvious to
somebody who already knows it. This makes that workflow visible: numbered menus,
one decision per screen, and the state of your own data on the way in.

It is not a chat and not an assistant in the modern sense. Nothing here writes
a sentence it was not given, nothing asks a model anything, and nothing leaves
the machine. Every suggestion is a rule over state that can be read off the
files, and the rules are in `suggestion` where they can be argued with.

Nor is it a second way of doing things. Every screen ends up calling the same
`run_walk`, `run_notebook`, `run_reconcile` or `run_map` the flags call, with the
same arguments object, so there is one implementation of each command and the menu
is a way of filling it in. What the menu adds is memory: it knows which outing
you picked two screens ago, and which streets.

Plain prompts and no `curses`, deliberately. It works over ssh, it works on a
console that cannot draw a box, it copies and pastes, it adds no dependency, and
it is testable by handing it a list of keystrokes.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from enodia.crossings import corners_of, named_corners, notebook_path
from enodia.draw import mapped_places
from enodia.fingerprint import AUTO, TRAVELS, Fingerprint, map_summary, outing_token, read_map
from enodia.geocode import read_crossings
from enodia.geotag import gps_during
from enodia.netlog import outing_shown, outings, read_log, records_for_outing
from enodia.preflight import (
    OK,
    Check,
    check_battery,
    check_gps,
    check_interfaces,
    check_lid,
    check_scan_mac,
    scanning_daemon,
)
from enodia.reconcile import button_marks, folded, merged_scans
from enodia.same import Corners, notebook_of
from enodia.streets import distance_metres, read_streets
from enodia.system import (
    asterpipe_log,
    data_dir,
    files_named,
    kind_of,
    map_path,
    open_page,
    session_log_path,
    session_logs,
    since_written,
)

# Two crossings is the least a notebook can have and still be one: a walk
# between fewer than two corners has no stretch in it to place anything along.
LEAST_CROSSINGS = 2
# What a GPS has to have seen of a walk for its notebook to be written from it
# without asking which: half of it, and a block's worth of ground. A trial at home
# with the phone on the table has all of it, and no corner.
MOST_OF_IT = 0.5
A_BLOCK_M = 80.0
PARTS = 100  # that a walk is counted in at the most, a minute each in one of less
# A log a GPS is still writing had something added to it this many seconds ago at the most.
BEING_WRITTEN_S = 10.0


def count(many: int, one: str, more: str = "") -> str:
    """`1 mark`, `4 marks`. A screen that says "1 marks" reads as a machine."""
    return f"{many} {one if many == 1 else (more or one + 's')}"


@dataclass(frozen=True)
class Outing:
    """One walk, as much as a log file can say about it on its own.

    Everything here is read off the log. What is deliberately absent is any
    notion of whether the outing has been reconciled, because Enodia records
    nothing of the sort anywhere, and a menu that claimed to know it would be
    inventing the one thing the operator is relying on it for. `on_map` is the
    knowable neighbour of that question, and it is knowable cheaply.
    """

    log: Path
    token: str
    began: datetime | None
    ended: datetime | None
    scans: int
    marks: int
    on_map: bool | None
    unreadable: bool = False
    alone: bool = True  # whether the log holds no other walk

    @property
    def name(self) -> str:
        return outing_shown(self.token) or self.log.stem

    @property
    def notebook(self) -> Path:
        """Where its notebook goes when it is written from a GPS.

        Beside its log and named after it, which is what `--notebook-from-gps`
        does, and after the walk too when the log holds several, since the name
        the log gives is one and a notebook is one walk's.
        """
        if self.alone:
            return notebook_path(self.log)
        walk = re.sub(r"[^\w-]+", "-", outing_shown(self.token)) or "unnamed"
        return self.log.with_name(f"{self.log.stem}.{walk}.notebook.txt")

    def describe(self) -> str:
        if self.unreadable:
            return f"{self.log.name}  cannot be read"
        when = self.began.strftime("%Y-%m-%d %H:%M") if self.began else "no time in it"
        lasted = ""
        if self.began is not None and self.ended is not None:
            minutes = round((self.ended - self.began).total_seconds() / 60)
            lasted = f"  {minutes} min"
        return (
            f"{when}  {self.name}  {count(self.scans, 'scan')}  {count(self.marks, 'mark')}"
            f"{lasted}{'  on the map' if self.on_map else ''}"
        )


def logs_dir(args: argparse.Namespace) -> Path:
    """The directory the outings of this session go in."""
    if args.log:
        return Path(args.log).parent
    return Path(args.dir) if args.dir else data_dir()


def known_logs(args: argparse.Namespace) -> list[Path]:
    """Every log the assistant is working over.

    `--log FILE` names one file and means it, the same file the walk would write
    to, so the menu looks at that and at nothing else. Without it, the directory
    the outings go in, newest written first. Reading the default directory while
    the walk writes somewhere else was the assistant offering to reconcile a set
    of outings that had nothing to do with the one it had just recorded.
    """
    if args.log:
        return [Path(args.log)]
    return session_logs(logs_dir(args))


# --- Reading each file once ----------------------------------------------------
#
# A menu is drawn every time a command comes back to it, and what it says is read
# off files: a second for the log of half an hour, and as much again for the map.
# They are read again when they have changed and not before.


def _state(path: Path) -> tuple[int, int]:
    """What tells whether a file has been written to since it was last read."""
    now = path.stat()
    return now.st_mtime_ns, now.st_size


@lru_cache(maxsize=1)
def _map_as_it_was(path: Path, state: tuple[int, int]) -> list[Fingerprint]:
    return read_map(path)


def _the_map(path: Path) -> list[Fingerprint]:
    """`read_map`, once. A map nobody has made yet is empty, and is not one to remember."""
    try:
        state = _state(path)
    except FileNotFoundError:
        return []
    return _map_as_it_was(path, state)


@dataclass(frozen=True)
class Track:
    """A GPS log that was on during an outing: for how much of it, and over how much ground."""

    log: Path
    share: float  # of the time the outing lasted, from 0 to 1
    metres: float  # from one end of where it was to the other

    @property
    def tells_the_corners(self) -> bool:
        """Whether it went along for enough of the walk to write its notebook from."""
        return self.share >= MOST_OF_IT and self.metres >= A_BLOCK_M

    def describe(self) -> str:
        return f"{self.log}  on for {100 * self.share:.0f}% of the walk"


@lru_cache(maxsize=1024)
def _track_as_it_was(
    path: Path, state: tuple[int, int], began: datetime, ended: datetime
) -> Track | None:
    lasted = (ended - began).total_seconds()
    during = gps_during(path, began, ended)
    if not during or lasted <= 0:
        return None
    parts = max(1, min(PARTS, round(lasted / 60)))
    seen = {
        min(parts - 1, int(((fix.received or fix.time) - began).total_seconds() / lasted * parts))
        for fix in during
    }
    lats, lons = [fix.lat for fix in during], [fix.lon for fix in during]
    metres = distance_metres(min(lats), min(lons), max(lats), max(lons))
    return Track(path, len(seen) / parts, metres)


@lru_cache(maxsize=256)
def _crossings_as_they_were(path: Path, state: tuple[int, int]) -> int:
    return len(read_crossings(path))


def crossings_in(path: Path) -> int:
    """How many crossings a file reads as, and none for one that is not there or not text."""
    try:
        return _crossings_as_they_were(path, _state(path))
    except (OSError, ValueError):
        return 0


@lru_cache(maxsize=256)
def _walks_as_they_were(path: Path, state: tuple[int, int]) -> tuple[Outing, ...]:
    """Every walk in one log, with nothing said of the map."""
    records = read_log(path)
    tokens = outings(records)
    found = []
    for token in tokens:
        own = records_for_outing(records, token)
        scans = merged_scans([r for r in own if r.is_scan and r.time is not None])
        stamps = [r.time for r in own if r.time is not None]
        found.append(
            Outing(
                path,
                token,
                min(stamps, default=None),
                max(stamps, default=None),
                len(scans),
                len(button_marks(own)),
                None,
                alone=len(tokens) == 1,
            )
        )
    return tuple(found)


def map_tokens(map_file: Path) -> set[str] | None:
    """The walks a map already holds, by the token their outing name ends with.

    A map's `outing` is `"<when it began>/<token>"`, so the token after the
    slash says which walk it came from without reconciling anything. Cheap, and
    only an indication: `add_to_map` decides for real, and it decides by the
    scans themselves, so that two notebooks for two parts of one walk can both
    go in. A menu that said "already added" and was wrong would only be wrong
    in the direction of not offering something, which the operator can still
    ask for.

    None when the map is there and cannot be read, which is not the same answer
    as an empty map and must not become one: every rule that asks whether an
    outing is on the map would otherwise be answered from a map nobody read.
    """
    known = read_map_quietly(map_file)
    if known is None:
        return None
    names = {one.as_written.outing for one in known}  # each of the logs of one walk by its own
    return {outing_token(name) or name for name in names if name}


def outing_summaries(logs: Sequence[Path], on_map: set[str] | None) -> list[Outing]:
    """Every walk in every log, newest first.

    One walk per walk and not one per file. `--log walk.jsonl` reused every week
    appends to the same pages, and reading only the last one hid every earlier
    outing from a menu whose whole job is to let you pick one. `--outing TOKEN`
    exists on the command line for exactly that case, and this is what makes it
    reachable from the menu.

    A log that cannot be read is listed as unreadable rather than left out: a
    file that is there and silent is worth seeing on the list, and dropping it
    would be the menu deciding on its own that it is not yours.
    """
    found = []
    for path in logs:
        try:
            walks = _walks_as_they_were(path, _state(path))
        except OSError:
            found.append(Outing(path, "", None, None, 0, 0, None, unreadable=True))
            continue
        found += [
            one if on_map is None else replace(one, on_map=bool(one.token) and one.token in on_map)
            for one in walks
        ]
    # Newest first, across the files as well as inside them: which file a walk
    # landed in is an accident of how the outings were started.
    return sorted(found, key=lambda one: (one.began is not None, one.began), reverse=True)


def notebook_candidates(beside: Path, here: Path) -> list[tuple[Path, int]]:
    """The files near a log that read as a notebook, with how many crossings each has.

    Nothing links a log to a notebook somebody wrote. There is no naming
    convention and this does not invent one: it offers what looks like a notebook
    and lets the operator say. `read_crossings` is the same reader `--geocode`
    uses, so a file it finds two crossings in is a file the rest of Enodia would
    accept.
    """
    found: dict[Path, tuple[Path, int]] = {}
    for directory in (beside, here):
        for path in files_named(directory, "*.txt"):
            crossings = crossings_in(path)
            if crossings >= LEAST_CROSSINGS:
                # The same file under two names when `--dir .` is one of the two.
                found.setdefault(path.resolve(), (path, crossings))
    return sorted(found.values())


def notebooks_for(one: Outing) -> list[tuple[Path, int]]:
    """The notebooks one outing could be read with, its own first.

    One written from a GPS is the exception to nothing linking the two: it is
    named after its walk's log. So this walk's goes first, and one that is
    another walk's by its name is not offered for this one.
    """
    found = notebook_candidates(one.log.parent, Path.cwd())
    own = [each for each in found if each[0] == one.notebook]
    return own + [each for each in found if each not in own and not _of_another(each[0], one)]


def _of_another(notebook: Path, one: Outing) -> bool:
    """Whether a notebook is named after a walk that is not this one."""
    walk, from_gps, _ = notebook.name.partition(".notebook.txt")
    if not from_gps or walk == one.log.stem:
        return False
    return walk.startswith(f"{one.log.stem}.") or notebook.with_name(f"{walk}.jsonl").exists()


def written_down(one: Outing, notebooks: Sequence[tuple[Path, int]]) -> bool:
    """Whether an outing has its notebook already, as far as the files near it can say.

    The one named after it, or one that is nobody else's beside a walk with
    marks: the button pressed at the corners is somebody noting them down.
    """
    return any(path == one.notebook or one.marks > 0 for path, _ in notebooks)


def files_of(kind: str, *directories: Path) -> list[Path]:
    """The files of one kind in some directories, each of them once (`kind_of`)."""
    found: dict[Path, Path] = {}
    for directory in directories:
        for path in files_named(directory, "*.json*"):
            if kind_of(path) == kind:
                found.setdefault(path.resolve(), path)
    return list(found.values())


def machine_checks(args: argparse.Namespace) -> list[Check]:
    """The preflight checks cheap enough to run every time a menu is drawn.

    Five of the others are not: `check_scan` asks for a real scan and takes
    seconds, `check_voice` runs the speech engine, `check_gps` runs asterpipe,
    `check_button` opens and closes devices, and `check_log` is not read-only,
    since it creates the directory it is asked about. Those belong
    on the preflight screen, where somebody asked for them.
    """
    return [
        check_interfaces(args.interface),
        check_lid(),
        check_scan_mac(scanning_daemon(args.interface)),
        check_battery(),
    ]


def with_flags(args: argparse.Namespace, **overrides: object) -> argparse.Namespace:
    """The same arguments the command line was given, with this screen's choices on top.

    Built from the real parsed arguments and never from scratch, so that a flag
    added tomorrow is present here with its default instead of missing, and so
    that `enodia --assistant -i wlan0 --voice espeak` walks on wlan0 with espeak.
    The command then runs through exactly the function the flag runs through.

    Never by handing an argv back to argparse, which would be the obvious other
    way and is disqualified: `parser.error` exits the process, and a menu that
    can vanish from inside itself with a usage message is not a menu.

    A name the parser does not define is refused rather than set. Python is
    happy to hang an attribute nobody reads on a namespace, and `ty` cannot see
    through the keywords, so a typo here would be a screen that silently does
    the default thing forever.
    """
    unknown = sorted(set(overrides) - set(vars(args)))
    if unknown:
        raise KeyError(f"not a flag the parser defines: {', '.join(unknown)}")
    return argparse.Namespace(**{**vars(args), **overrides})


@dataclass
class Session:
    """What the assistant knows between one screen and the next."""

    args: argparse.Namespace
    ask: Callable[[str], str]
    say: Callable[[str], None]
    where: str
    map_file: Path
    outing: Outing | None = None
    notebook: Path | None = None
    gps: Path | None = None  # what that outing's scans are to go by, or None for the clock
    streets: Path | None = None
    streets_settled: bool = False  # whether that None is an answer
    names: Path | None = None  # the notebook a new one is to call the corners as
    measured: bool = True  # whether following along is set against a GPS that is on
    # Where asterpipe was writing, each time there was one running to ask.
    asterpipe: list[Path] = field(default_factory=list)

    def read(self) -> str:
        """One answer, with whatever was printed actually on the screen first.

        `print` to a pipe is buffered in blocks, so `enodia --assistant | tee
        walk.txt` would hold the whole menu back and show a prompt with nothing
        above it. One flush is the difference between a menu and a hang.
        """
        sys.stdout.flush()
        return self.ask("> ")


Screen = Callable[[Session], "Screen | None"]


def choose(
    session: Session,
    title: str,
    lines: Iterable[str] = (),
    options: Sequence[tuple[str, str]] = (),
    default: str | None = None,
    back: bool = True,
) -> str:
    """Draw a screen and return the key that was chosen.

    An unknown key asks again rather than picking something, which is the same
    rule the rest of Enodia follows about guessing. Enter takes the default when
    a screen has one, so that the whole of a walk can be got through by pressing
    it. `b` is added here rather than written out on every screen, so that it
    means the same thing and is worded the same way everywhere.
    """
    keyed = [*options, *([("b", "Back")] if back else [])]
    while True:
        session.say("")
        session.say(title)
        for line in lines:
            session.say(line)
        session.say("")
        for key, label in keyed:
            session.say(f"  {'Enter' if key == default else key:<5}  {label}")
        typed = session.read().strip().casefold()
        if not typed and default is not None:
            return default
        if typed in {key for key, _ in keyed}:
            return typed
        session.say(f"\n{typed!r} is not one of these." if typed else "\nNothing chosen.")


NOT_ONE = {
    "gps": "not the log of a GPS, or not there. asterpipe up --log writes one, and gpspipe -w.",
    "streets": "not a streets file, or not there. --geocode --streets writes one.",
}


def ask_path(session: Session, title: str, kind: str | None = None) -> Path | None:
    """A path typed in, or None when nothing was typed or what is there is not of that kind."""
    session.say("")
    session.say(title)
    typed = session.read().strip()
    path = Path(typed).expanduser() if typed else None
    if path is not None and kind is not None and kind_of(path) != kind:
        session.say(f"\n{path}: {NOT_ONE[kind]}")
        return None
    return path


def places_near(session: Session) -> tuple[Path, ...]:
    """Where a file is looked for before anybody is asked to type where it is."""
    return logs_dir(session.args), session.map_file.parent, Path.cwd()


def ask_asterpipe(session: Session) -> Path | None:
    """Where asterpipe is writing, while it is running and can say, remembered for after."""
    log = asterpipe_log()
    if log is not None and log not in session.asterpipe:
        session.asterpipe.append(log)
    return log


def gps_going(session: Session) -> Path | None:
    """The log a GPS is writing right now: a running asterpipe's, or else the one of `--gps`.

    That one only while something is writing to it. It names the log of a walk as
    well, and a run set against last week's would wait all the way for a position.
    """
    log = ask_asterpipe(session)
    if log is None and session.args.gps:
        age = since_written(Path(session.args.gps))
        if age is not None and age < BEING_WRITTEN_S:
            return Path(session.args.gps)
    return log


def gps_files(session: Session) -> list[Path]:
    """The GPS logs there are to look in: asterpipe's, and the ones lying near."""
    found = {path.resolve(): path for path in session.asterpipe}
    for path in files_of("gps", *places_near(session)):
        found.setdefault(path.resolve(), path)
    return list(found.values())


def tracks_of(session: Session, one: Outing, logs: Sequence[Path] | None = None) -> list[Track]:
    """The GPS logs that were on during an outing, the one that was on for most of it first.

    Nothing links one to a walk either, except their times, and those are enough:
    a GPS that was logging over the same half hour was beside this walk. The one
    `--gps` names is the only one where it was on, since it is the one asked for.
    """
    if one.began is None or one.ended is None:
        return []
    asked = [Path(session.args.gps)] if session.args.gps else []
    found = []
    for path in [*asked, *(gps_files(session) if logs is None else logs)]:
        try:
            track = _track_as_it_was(path, _state(path), one.began, one.ended)
        except OSError:
            continue
        if track is not None and path in asked:
            return [track]
        if track is not None:
            found.append(track)
    return sorted(found, key=lambda each: -each.share)


# --- What the state suggests ---------------------------------------------------


@dataclass(frozen=True)
class Suggestion:
    """The step the state points at, and the screen that takes it."""

    said: str
    go: Screen


def suggestion(session: Session) -> Suggestion | None:
    """The next step, from rules over state that can actually be read.

    Every rule below is a condition over a file that exists, asked of the newest
    outing first and then of the ones before it. What is not here matters as
    much: there is no "this outing has not been reconciled", because nothing
    records that, and no "this notebook belongs to this log", because nothing
    links them but the name of one written from a GPS. The honest neighbour of
    the first is "this outing is not on the map", and it is what the rules say.
    """
    known = read_map_quietly(session.map_file)
    walks = outing_summaries(known_logs(session.args), map_tokens(session.map_file))
    usable = [one for one in walks if not one.unreadable and one.scans]
    if not usable:
        return Suggestion(
            "Walk a couple of blocks, and the rest of this has something to work on.", capture
        )
    logs = gps_files(session)
    for one in usable:
        if one.on_map:
            continue
        near = notebooks_for(one)
        tracks = [each for each in tracks_of(session, one, logs) if each.tells_the_corners]
        # One written down goes to the map, and the GPS to place it by is asked
        # about on the way there.
        if tracks and not written_down(one, near):
            return Suggestion(
                f"Write the notebook for {one.name} from {tracks[0].log.name}, the log of a GPS "
                "that was on during that walk.",
                over(one, from_the_gps(reconcile_menu, main_menu)),
            )
        if one is usable[0] and one.marks and not near:
            return Suggestion(
                f"Transcribe the notebook for {one.name}: it has {count(one.marks, 'mark')} "
                "and there is no notebook next to it.",
                outings_list,
            )
        if near and one.on_map is False:
            return Suggestion(
                f"Add {one.name} to the map. It is not on it yet.",
                over(one, pick_notebook(map_add_run, main_menu)),
            )
    if known is None:
        # Every rule left turns on what the map holds, and the map is there and
        # shut. Saying nothing beats working an answer out from a file nobody
        # managed to open.
        return None
    counted = map_summary(known)
    if len(counted.outings) == 1:
        return Suggestion(
            "Walk the same blocks again on another day. A map of one outing finds that "
            "outing and proves nothing, and a second one is what makes the check mean "
            "something.",
            capture,
        )
    if len(counted.outings) > 1:
        return Suggestion("Measure the map: hold a walk out and locate it from the rest.", validate)
    return None


def read_map_quietly(map_file: Path) -> list[Fingerprint] | None:
    """The map, for a screen that is only counting, or None when it cannot be read.

    None and not an empty list. A map that cannot be opened is not a map with
    nothing in it, and every suggestion below turns on how much is in it, so
    reading the one as the other would hand out advice worked out from a file
    nobody managed to open. The commands settled this a while ago and the menu
    has to settle it the same way.
    """
    try:
        return _the_map(map_file)
    except OSError:
        return None


# --- The screens ---------------------------------------------------------------


def main_menu(session: Session) -> Screen | None:
    lines = ["", "This machine"]
    lines += [_checked(check) for check in machine_checks(session.args)]
    options = [
        ("1", "Start a new outing"),
        ("2", "Carry on with the outing under way"),
        ("3", "Reconcile an outing"),
        ("4", "Add an outing to the map"),
        ("5", "Locate: where am I?"),
        ("6", "Measure the map"),
        ("7", "Look at the outings"),
        ("8", "Preflight, every check"),
        ("q", "Quit"),
    ]
    step = suggestion(session)
    if step is not None:
        lines += ["", "Suggested next step", f"  {step.said}"]
        options.insert(0, ("", "take it"))
    chosen = choose(session, "ENODIA", lines, options, default="" if step else None, back=False)
    if chosen == "" and step is not None:
        return step.go
    return {
        "1": capture,
        "2": carry_on,
        "3": pick_outing(pick_notebook(reconcile_menu, main_menu), main_menu),
        "4": map_add,
        "5": locate_menu,
        "6": validate,
        "7": outings_list,
        "8": preflight_screen,
        "q": None,
    }[chosen]


def _checked(check: Check) -> str:
    return f"  {'[' + check.status.lower() + ']':<7}{check.name:<11} {check.detail}"


def capture(session: Session) -> Screen | None:
    return walk(session, resume=False)


def carry_on(session: Session) -> Screen | None:
    return walk(session, resume=True)


def walk(session: Session, resume: bool) -> Screen | None:
    """Run the outing itself, and come back here when it stops.

    Ctrl+C ends the walk and not the program: `run_walk` catches it, closes the
    monitor and returns, which is the whole reason that handler covers the
    function rather than only its loop.
    """
    from enodia.cli import run_walk, walk_log_path

    walking = with_flags(session.args, resume=resume, cycles=0)
    # The path is settled here and handed to the walk, so that afterwards the
    # outing offered is the one this walk wrote and not whatever file happens to
    # be newest. A walk that ends before its first record, a radio that was gone
    # all along, a directory that could not be written: each of those used to
    # come back with the previous outing on an OUTING COMPLETE screen, which is
    # a walk being reported that nobody took.
    wrote = walk_log_path(walking)
    # Which walks the file held before this one went out. `--log FILE` reused
    # means the file can be full of history, so "the newest walk in it" is not
    # the same question as "the walk this run just made", and answering the
    # first put somebody else's outing on an OUTING COMPLETE screen.
    before = {one.token for one in outing_summaries([wrote], None)}
    # Before going out, which is when there is still something to be done about a
    # GPS that is not writing its positions down, or that nobody started.
    session.say(_checked(check_gps()))
    # And where it writes them, since it may well be stopped before the walk is.
    ask_asterpipe(session)
    session.say("")
    session.say("Close the laptop, put it in the bag, and walk. Ctrl+C when you are home.")
    session.say("")
    run_walk(walking, wrote)
    after = [
        one for one in outing_summaries([wrote], map_tokens(session.map_file)) if not one.unreadable
    ]
    # A new outing writes a token nothing has seen before. A resumed one carries
    # the token that was already there, so nothing is new and the walk that was
    # carried on is the newest in the file.
    mine = [one for one in after if one.token not in before] or (after[:1] if resume else [])
    usable = [one for one in mine if one.scans]
    if not usable:
        session.say("")
        if mine:
            session.say(f"Nothing usable was recorded for {mine[0].name}.")
        else:
            session.say(f"Nothing was recorded in {wrote}.")
        return main_menu
    return over(usable[0], outing_complete)


def outing_complete(session: Session) -> Screen | None:
    one = session.outing
    if one is None:  # pragma: no cover - only reached through `walk`, which sets it
        return main_menu
    lines = ["", f"  {one.describe()}", f"  {one.log}"]
    if one.marks:
        lines.append(
            f"  Write the {count(one.marks, 'crossing')} down, one per line, in their order."
        )
    chosen = choose(
        session,
        "OUTING COMPLETE",
        lines,
        [("", "Reconcile it"), ("1", "Add it to the map"), ("m", "Main menu")],
        default="",
        back=False,
    )
    if chosen == "":
        return pick_notebook(reconcile_menu, main_menu)
    if chosen == "1":
        return pick_notebook(map_add_run, main_menu)
    return main_menu


def over(one: Outing, after: Screen) -> Screen:
    """A screen with its outing already chosen, and nothing else of the one before it."""

    def screen(session: Session) -> Screen | None:
        session.outing, session.notebook, session.gps = one, None, None
        return after

    return screen


def pick_outing(
    after: Screen, back: Screen, logs: Callable[[argparse.Namespace], list[Path]] = known_logs
) -> Screen:
    """Choose which walk to work on, then go on to `after`.

    Every walk of every log the assistant is working over, and not only the
    newest of each file, which is what makes `--outing TOKEN` reachable without
    typing it.
    """

    def screen(session: Session) -> Screen | None:
        walks = outing_summaries(logs(session.args), map_tokens(session.map_file))
        if not walks:
            choose(session, "NO OUTINGS", [f"  Nothing in {session.where}."], [], back=True)
            return back
        followed = watch_dir(session.args)
        keys = [
            (str(index + 1), one.describe() + ("  followed" if one.log.parent == followed else ""))
            for index, one in enumerate(walks)
        ]
        chosen = choose(session, "WHICH OUTING", [], keys, default="1")
        if chosen == "b":
            return back
        return over(walks[int(chosen) - 1], after)

    return screen


def pick_notebook(after: Screen, back: Screen) -> Screen:
    """Choose the notebook, from what looks like one, from a path typed in, or from a GPS.

    Then the GPS to place the scans by, and the streets, where there is something
    to choose. A notebook written here has both already.
    """

    def screen(session: Session) -> Screen | None:
        one = session.outing
        if one is None:  # pragma: no cover - every caller picks an outing first
            return back
        ask_asterpipe(session)
        found = notebooks_for(one)
        own = bool(found) and found[0][0] == one.notebook
        tracks = [each for each in tracks_of(session, one) if each.tells_the_corners]
        if own:
            lines = ["", "  The first was written from a GPS, for this walk."]
        elif found:
            lines = [
                "",
                "  Nothing links a log to a notebook, so these are only what look like one.",
            ]
        else:
            lines = ["", "  No file near it looks like one."]
        keys = [
            (str(index + 1), f"{path}  {count(crossings, 'crossing')}")
            for index, (path, crossings) in enumerate(found)
        ]
        if not own:
            keys.append(("g", _write_it_from(tracks)))
        keys.append(("p", "Type a path"))
        from_gps = bool(tracks) and not written_down(one, found)
        chosen = choose(
            session,
            f"NOTEBOOK FOR {one.name}",
            lines,
            keys,
            default="g" if from_gps else "1" if found else "p",
        )
        if chosen == "b":
            return back
        if chosen == "g":
            return from_the_gps(after, screen)
        if chosen == "p":
            typed = ask_path(session, "Where is the notebook?")
            if typed is None:
                return screen
            session.notebook = typed
        else:
            session.notebook = found[int(chosen) - 1][0]
        return pick_gps(pick_streets(after, screen), screen)

    return screen


def _write_it_from(tracks: Sequence[Track]) -> str:
    """How the notebook screen offers to write one, naming the log when only one could be it."""
    if not tracks:
        return "Write it from the log of a GPS"
    if len(tracks) == 1:
        return f"Write it from {tracks[0].log.name}, which was on during this walk"
    return f"Write it from the log of a GPS: {len(tracks)} were on during this walk"


def pick_gps(after: Screen, back: Screen, measuring: bool = False) -> Screen:
    """Choose the GPS log its scans are to go by, where one was on during the walk, or the
    one its answers are to be measured against."""

    def screen(session: Session) -> Screen | None:
        one = session.outing
        if one is None:  # pragma: no cover - every caller picks an outing first
            return back
        tracks = tracks_of(session, one)
        session.gps = tracks[0].log if tracks else None
        if not tracks or (session.args.gps and Path(session.args.gps) == session.gps):
            return after
        if measuring:
            lines = ["", "  With one, each answer is set against where the GPS was."]
        else:
            lines = [
                "",
                "  With one, each scan goes where the GPS was, and a stop stays a stop.",
                "  Without, each block is shared out by the clock, as a steady walk.",
            ]
        keys = [(str(index + 1), each.describe()) for index, each in enumerate(tracks)]
        keys += [("n", "None" if measuring else "None: go by the clock"), ("p", "Type a path")]
        chosen = choose(session, f"GPS FOR {one.name}", lines, keys, default="1")
        if chosen == "b":
            return back
        if chosen == "p":
            session.gps = ask_path(session, WHERE_IS_THE_GPS, "gps")
            return screen if session.gps is None else after
        session.gps = None if chosen == "n" else tracks[int(chosen) - 1].log
        return after

    return screen


WHERE_IS_THE_GPS = "Where is the log of the GPS?"


def pick_track(after: Screen, back: Screen) -> Screen:
    """Choose the GPS log to write the notebook from, unless there is only one that could be."""

    def screen(session: Session) -> Screen | None:
        one = session.outing
        if one is None:  # pragma: no cover - every caller picks an outing first
            return back
        tracks = tracks_of(session, one)
        enough = [each for each in tracks if each.tells_the_corners]
        if len(enough) == 1:
            session.gps = enough[0].log
            return after
        lines = ["", "  The notebook is the corners it went past, and when."]
        lines += [] if tracks else ["  None that was on during this walk was found."]
        keys = [(str(index + 1), each.describe()) for index, each in enumerate(tracks)]
        keys.append(("p", "Type a path"))
        chosen = choose(session, f"GPS FOR {one.name}", lines, keys, default="1" if tracks else "p")
        if chosen == "b":
            return back
        if chosen != "p":
            session.gps = tracks[int(chosen) - 1].log
            return after
        session.gps = ask_path(session, WHERE_IS_THE_GPS, "gps")
        # Back to where it was asked for, and not to a question with one answer.
        return (screen if tracks else back) if session.gps is None else after

    return screen


def pick_streets(after: Screen, back: Screen, needed: bool = False) -> Screen:
    """Choose the streets file, once for the whole session: it is of a place, not of a walk."""

    def screen(session: Session) -> Screen | None:
        if session.streets is not None or (session.streets_settled and not needed):
            return after
        found = files_of("streets", *places_near(session))
        if not found and not needed:
            return after
        if needed:
            lines = ["", "  The corners a GPS can go past are the ones of a streets file."]
        else:
            lines = [
                "",
                "  With one, scans go along the street as it is drawn, and a page has it on it.",
            ]
        if not found:
            lines += [
                "  None was found. --geocode --streets --surroundings writes one, from a notebook",
                "  with two corners of the neighbourhood in it, and beside the logs or the map it",
                "  is found from then on.",
            ]
        keys = [(str(index + 1), str(path)) for index, path in enumerate(found)]
        if not needed:
            keys.append(("n", "None"))
        keys.append(("p", "Type a path"))
        chosen = choose(session, "THE STREETS", lines, keys, default="1" if found else "p")
        if chosen == "b":
            return back
        if chosen == "p":
            session.streets = ask_path(session, "Where is the streets file?", "streets")
            return screen if session.streets is None else after
        if chosen != "n":
            session.streets = found[int(chosen) - 1]
        session.streets_settled = True
        return after

    return screen


def _called_by_the_map(session: Session) -> tuple[set[str], set[str]]:
    """What the notebooks of the map call the corners that it has no coordinates for, and which of
    those are none of the corners of the streets file by name.

    One that the map has somewhere is the same corner whatever a notebook calls it
    (`enodia.same`), and those of the file all have coordinates. Of the rest there is
    the name and nothing else. Only the ones that may be of these streets: a map can
    hold two neighbourhoods, and the other one's are not misnamed here for not being
    in this file.
    """
    if session.streets is None:  # pragma: no cover - only asked once there is one
        return set(), set()
    try:
        corners = corners_of(read_streets(session.streets))
    except OSError:
        corners = []
    if not corners:
        return set(), set()  # the command itself says what is wrong with the file
    lats, lons = [one.place[0] for one in corners], [one.place[1] for one in corners]

    def here(one: Fingerprint) -> bool:
        place = one.place.coordinates
        if place is None:
            return True
        return min(lats) <= place[0] <= max(lats) and min(lons) <= place[1] <= max(lons)

    known = read_map_quietly(session.map_file) or []
    of_the_map = Corners(known)
    nowhere = {
        folded(one.name): named for one, named in of_the_map.noted().items() if one.where is None
    }
    called = {
        folded(nowhere[name][notebook_of(one)])
        for one in known
        for name in of_the_map.placed(one).place.key
        if name in nowhere and here(one)
    }
    return called, called - {folded(one.name) for one in corners}


def pick_names(after: Screen, back: Screen) -> Screen:
    """Choose what to call the corners, where the map knows some of them by name alone.

    Two walks are on one block of the map where its ends are the same two corners,
    and with no coordinates for those only the names say it. Somebody writes
    "Rivera y Soca" where the streets file has it the other way round, and then a
    walk added by the names of the file is a second copy of every block, side by
    side with the first, and nothing says so afterwards.
    """

    def screen(session: Session) -> Screen | None:
        one = session.outing
        if one is None:  # pragma: no cover - every caller picks an outing first
            return back
        session.names = None
        called, otherwise = _called_by_the_map(session)
        if not otherwise:
            return after
        found = []
        for path, _ in notebook_candidates(one.log.parent, Path.cwd()):
            theirs = len(called & {folded(name) for name in named_corners(path)})
            if theirs:
                found.append((path, theirs))
        found.sort(key=lambda each: -each[1])
        some = f"{len(otherwise)} of the {len(called)}" if len(called) > 1 else "it"
        lines = [
            "",
            f"  The map has {count(len(called), 'corner')} here with no coordinates, where two",
            "  walks meet only if both call it the same, and the streets file has",
            f"  {some} by another name or not at all.",
        ]
        keys = [
            (str(index + 1), f"As {path} does, which has {theirs} of the map's")
            for index, (path, theirs) in enumerate(found)
        ]
        keys += [("s", "As the streets file does"), ("p", "As another notebook: type its path")]
        chosen = choose(
            session, "WHAT TO CALL THE CORNERS", lines, keys, default="1" if found else "p"
        )
        if chosen == "b":
            return back
        if chosen == "p":
            session.names = ask_path(session, "Where is that notebook?")
            return screen if session.names is None else after
        if chosen != "s":
            session.names = found[int(chosen) - 1][0]
        return after

    return screen


def from_the_gps(after: Screen, back: Screen) -> Screen:
    """Write the notebook of the chosen outing from the GPS that was on during it."""

    def write(session: Session) -> Screen | None:
        from enodia.cli import run_notebook

        one, gps, streets = session.outing, session.gps, session.streets
        if one is None or gps is None or streets is None:  # pragma: no cover - all chosen by now
            return back
        session.say("")
        refused = run_notebook(
            with_flags(
                session.args,
                notebook_from_gps=[str(one.log), str(gps)],
                streets=str(streets),
                names_from=None if session.names is None else str(session.names),
                outing=one.token,
                out=str(one.notebook),
            )
        )
        if refused:
            # It has said why, and the streets may be why: another neighbourhood's
            # have none of the corners. So they are asked for again.
            session.streets = Path(session.args.streets) if session.args.streets else None
            return back
        session.notebook = one.notebook
        return after

    return pick_track(pick_streets(pick_names(write, back), back, needed=True), back)


def reconcile_menu(session: Session) -> Screen | None:
    from enodia.cli import run_reconcile

    one, notebook = session.outing, session.notebook
    if one is None or notebook is None:  # pragma: no cover - both are set on the way here
        return main_menu
    pair = [str(one.log), str(notebook)]
    lines = ["", f"  Outing    {one.name}", f"  Notebook  {notebook}"]
    lines += [f"  GPS       {session.gps}"] if session.gps is not None else []
    lines += [f"  Streets   {session.streets}"] if session.streets is not None else []
    chosen = choose(
        session,
        "RECONCILE",
        lines,
        [
            ("", "The report"),
            ("1", "The report, with every scan placed"),
            ("2", "Does reading the pace beat the clock?"),
            ("3", "One block walked twice: do the passes agree?"),
            ("4", "Add it to the map"),
            ("5", "Was a corner of the notebook noted late, or early?"),
            ("m", "Main menu"),
        ],
        default="",
        back=False,
    )
    if chosen == "m":
        return main_menu
    if chosen == "4":
        return map_add_run
    run_reconcile(
        with_flags(
            session.args,
            reconcile=pair,
            # Which walk of the file, since the menu lists them all and a file
            # can hold several. This is what `--outing TOKEN` is on the command
            # line, reached by having picked the walk two screens ago.
            outing=one.token,
            scans=chosen == "1",
            check_pace=chosen == "2",
            check_passes=chosen == "3",
            check_corners=chosen == "5",
            # The clock against the pace is a question about doing without one, and so is
            # whether a corner was noted when it was passed.
            gps=None if chosen in ("2", "5") else as_typed(session.gps),
            streets=as_typed(session.streets),
        )
    )
    return reconcile_menu


def as_typed(path: Path | None) -> str | None:
    """A path the way the command line gives one."""
    return None if path is None else str(path)


def map_add(session: Session) -> Screen | None:
    return pick_outing(pick_notebook(map_add_run, main_menu), main_menu)(session)


def map_add_run(session: Session) -> Screen | None:
    from enodia.cli import run_map

    one, notebook = session.outing, session.notebook
    if one is None or notebook is None:  # pragma: no cover - both are set on the way here
        return main_menu
    run_map(
        with_flags(
            session.args,
            map_add=[str(one.log), str(notebook)],
            outing=one.token,
            locate=None,
            check_map=False,
            gps=as_typed(session.gps),
            streets=as_typed(session.streets),
        ),
        session.map_file,
    )
    choose(session, "", [], [("m", "Main menu")], default="m", back=False)
    return main_menu


def locate_menu(session: Session) -> Screen | None:
    from enodia.cli import run_map

    known = read_map_quietly(session.map_file)
    lines = ["", f"  {session.map_file}"]
    if known is None:
        # Not counted as empty. The lookup itself will fail and say why, and a
        # count worked out from a file nobody opened would be a number invented
        # to fill the line.
        lines.append("  This map is there and cannot be read, so what it holds is not known.")
    else:
        lines.insert(1, f"  {map_summary(known).describe()}")
        if not known:
            lines.append("  An empty map places nothing. Add an outing to it first.")
    chosen = choose(
        session,
        "LOCATE",
        lines,
        [
            ("", "Scan now"),
            ("1", "From an outing's last scan"),
            ("2", "Follow along: a scan every few seconds, on a page or on the terminal"),
            ("3", "Go through a walk again, scan by scan"),
            ("m", "Main menu"),
        ],
        default="",
        back=False,
    )
    if chosen == "m":
        return main_menu
    if chosen == "1":
        # The same picker the other commands use, and for the same reason: a
        # file can hold several walks, and "the last scan of that log" would
        # quietly mean the last walk in it rather than the one you meant.
        return pick_outing(locate_from_outing, locate_menu)
    if chosen == "2":
        return follow_along
    if chosen == "3":
        return pick_walk
    run_map(
        with_flags(
            session.args, locate="", watch=False, outing=None, map_add=None, check_map=False
        ),
        session.map_file,
    )
    return locate_menu


ON_THE_TERMINAL = "On the whole terminal, scan by scan, and keep a log of them"


def meanwhile(key: str, drawn: str) -> str:
    """What there is on the terminal while a run goes on, and what ends it, with a key for the
    whole of it taken and what is drawn there."""
    return f"  There is a line here for each scan, until Ctrl+C, or with {key} {drawn}, until q."


def follow_along(session: Session) -> Screen | None:
    """How to follow a walk: on a page, on the terminal or by a line for each scan, and
    written down or not.

    What draws it needs a map with coordinates, and has the streets on it when there is
    a file of them, so that is settled first.
    """
    known = read_map_quietly(session.map_file)
    if not known:
        # Nothing to choose about: the command says what is wrong with the map.
        return followed(session, page=False, log=False)
    if mapped_places(known):
        return pick_streets(follow_on_a_page, locate_menu)
    chosen = choose(
        session,
        "FOLLOW ALONG",
        [
            "",
            "  The map has no coordinates, so there is no page to draw. --geocode gives them.",
            meanwhile("2", "a table of them"),
        ],
        [("", "Keep a log of the scans"), ("1", "Keep none"), ("2", ON_THE_TERMINAL)],
        default="",
    )
    if chosen == "b":
        return locate_menu
    return followed(session, page=False, log=chosen != "1", terminal=chosen == "2")


def follow_on_a_page(session: Session) -> Screen | None:
    """What to keep of following along, and whether a GPS that is on is to measure it."""
    gps = gps_going(session)
    ways, now = [*TRAVELS, AUTO], session.args.travel
    after = ways[(ways.index(now) + 1) % len(ways)]
    going = "on foot, by bicycle or by car, as your speed says"
    lines = [
        "",
        f"  Going    {going if now == AUTO else TRAVELS[now].said}",
        f"  Page     {live_page(session.args)}",
        f"  Log      in {watch_dir(session.args)}",
    ]
    lines += [f"  Streets  {session.streets}"] if session.streets is not None else []
    keys = [
        ("", "Draw the page and keep a log of the scans"),
        ("1", "Only the page"),
        ("2", "Only the log"),
        ("3", "Neither"),
        ("4", ON_THE_TERMINAL),
    ]
    if gps is None:
        # One that keeps no log looks right in everything else, and measures nothing.
        check = check_gps()
        lines += [] if check.status == OK else [f"  GPS      {check.detail}"]
    elif session.measured:
        lines += [
            f"  GPS      {gps}",
            "",
            "  The GPS has no part in the answers. It says how far off each one is, on the",
            "  page or the terminal as it goes and in a report when it ends.",
        ]
        keys.append(("g", "Leave the GPS out of it"))
    else:
        lines.append(f"  GPS      left out: {gps}")
        keys.append(("g", "Say how far off it is by the GPS"))
    by_speed = "Work out how I go by my speed"
    keys.append(("t", by_speed if after == AUTO else f"Follow me {TRAVELS[after].said}"))
    lines += ["", meanwhile("4", "the map")]
    chosen = choose(session, "FOLLOW ALONG", lines, keys, default="")
    if chosen == "b":
        return locate_menu
    if chosen == "t":
        session.args = with_flags(session.args, travel=after)
        return follow_on_a_page
    if chosen == "g":
        session.measured = not session.measured
        return follow_on_a_page
    page, log = chosen in ("", "1"), chosen in ("", "2", "4")
    return followed(session, page, log, gps if session.measured else None, chosen == "4")


def watch_dir(args: argparse.Namespace) -> Path:
    """Where the page and the logs of following along go.

    In a directory of their own, for the reason the map is in one: the newest
    log beside the outings is the one `--resume` carries on, and a walk followed
    on the map is not the outing under way.
    """
    return logs_dir(args) / "watch"


def live_page(args: argparse.Namespace) -> Path:
    """The page to follow a walk on: the one `--live-map` names, or one kept for it."""
    return Path(args.live_map) if args.live_map else watch_dir(args) / "live.html"


def followed(
    session: Session, page: bool, log: bool, gps: Path | None = None, terminal: bool = False
) -> Screen:
    """Follow the walk until it is ended, and come back to where it was asked for."""
    from enodia.cli import run_map

    where = watch_dir(session.args)
    try:
        if page and not session.args.live_map:
            where.mkdir(parents=True, exist_ok=True)
        kept = session_log_path(where)[0] if log else None
    except OSError as exc:
        session.say(f"\nerror: {exc}")
        return locate_menu
    run_map(
        with_flags(
            session.args,
            locate="",
            watch=True,
            outing=None,
            map_add=None,
            check_map=False,
            live_map=str(live_page(session.args)) if page else None,
            tui=terminal,
            streets=as_typed(session.streets) if page or terminal else None,
            # And never into the log of the walk, which is what `--log` names here, nor
            # against the GPS of one, which is what `--gps` does.
            log=as_typed(kept),
            gps=as_typed(gps),
        ),
        session.map_file,
        open_page,
    )
    walks = []
    if kept is not None and kept.exists():
        session.say(f"The scans are in {kept}")
        walks = [one for one in outing_summaries([kept], None) if one.scans]
    if gps is None:
        return locate_menu
    # The report is longer than the menu, which would push it off the screen. And what it
    # says went wrong is there to be looked at.
    keys = [("", "Back to the menu")]
    keys += [("1", "Go through it again, scan by scan")] if walks else []
    if choose(session, "RUN COMPLETE", [], keys, default="", back=False) == "":
        return locate_menu
    session.outing, session.notebook, session.gps = walks[0], None, gps
    return go_through


def walks_kept(args: argparse.Namespace) -> list[Path]:
    """The logs there are to go through again: the outings', and those of following along."""
    return known_logs(args) if args.log else [*known_logs(args), *session_logs(watch_dir(args))]


def pick_walk(session: Session) -> Screen | None:
    """Choose a walk to go through again, a GPS to set it against, and the streets behind it."""
    ask_asterpipe(session)
    against = pick_gps(pick_streets(go_through, pick_walk), pick_walk, measuring=True)
    return pick_outing(against, locate_menu, walks_kept)


def go_through(session: Session) -> Screen | None:
    """A walk on the whole terminal, scan by scan, and then back to where it was asked for."""
    from enodia.cli import run_map

    one = session.outing
    if one is None:  # pragma: no cover - the picker sets it on the way here
        return locate_menu
    run_map(
        with_flags(
            session.args,
            locate=str(one.log),
            outing=one.token,
            watch=False,
            tui=True,
            map_add=None,
            check_map=False,
            gps=as_typed(session.gps),
            streets=as_typed(session.streets),
        ),
        session.map_file,
    )
    return locate_menu


def locate_from_outing(session: Session) -> Screen | None:
    from enodia.cli import run_map

    one = session.outing
    if one is None:  # pragma: no cover - the picker sets it on the way here
        return locate_menu
    run_map(
        with_flags(
            session.args,
            locate=str(one.log),
            outing=one.token,
            map_add=None,
            check_map=False,
            # The one `--gps` names is for placing a walk's scans, and with a log to locate
            # it would have every one of them set against it instead of the last placed.
            gps=None,
        ),
        session.map_file,
    )
    return locate_menu


def validate(session: Session) -> Screen | None:
    from enodia.cli import run_map

    known = read_map_quietly(session.map_file)
    if known is None:
        choose(
            session,
            "THE MAP CANNOT BE READ",
            [
                "",
                f"  {session.map_file} is there and will not open.",
                "  Whether it is worth anything is not a question this can answer about a",
                "  file it could not read, and answering it from an empty one would be an",
                "  invented result rather than a missing one.",
            ],
            [("m", "Main menu")],
            default="m",
            back=False,
        )
        return main_menu
    counted = map_summary(known)
    if len(counted.outings) < LEAST_CROSSINGS:
        # The same argument the README makes: a map of one walk recognises that
        # walk. There is nothing to hold out and so nothing to measure, and
        # saying so beats printing a number that would only flatter it.
        chosen = choose(
            session,
            "NOTHING TO MEASURE YET",
            [
                "",
                f"  {counted.describe()}",
                "  Holding a walk out of a map that has only that walk leaves nothing to",
                "  locate it from. Walk the same blocks again on another day, add that",
                "  outing too, and this becomes a real question.",
            ],
            [("1", "Start that outing now"), ("m", "Main menu")],
            default="m",
            back=False,
        )
        return capture if chosen == "1" else main_menu
    run_map(with_flags(session.args, check_map=True, map_add=None, locate=None), session.map_file)
    choose(session, "", [], [("m", "Main menu")], default="m", back=False)
    return main_menu


def outings_list(session: Session) -> Screen | None:
    walks = outing_summaries(known_logs(session.args), map_tokens(session.map_file))
    lines = ["", f"  {session.where}"]
    lines += [f"  {one.describe()}" for one in walks] or ["  Nothing here yet."]
    lines += [
        "",
        "  Whether an outing has been reconciled is not written down anywhere, so it",
        "  is not shown. Whether it is on the map is, and it is.",
    ]
    choose(session, "OUTINGS", lines, [("m", "Main menu")], default="m", back=False)
    return main_menu


def preflight_screen(session: Session) -> Screen | None:
    from enodia.cli import run_preflight_command

    session.say("")
    run_preflight_command(session.args)
    leave = ("m", "Main menu")
    offer = ("f", "Put right what can be from here, asking before each thing")
    if choose(session, "", [], [offer, leave], default="m", back=False) == "f":
        session.say("")
        run_preflight_command(with_flags(session.args, fix=True), session.ask)
        choose(session, "", [], [leave], default="m", back=False)
    return main_menu


# --- Running it ----------------------------------------------------------------


def run_assistant(
    args: argparse.Namespace,
    ask: Callable[[str], str] | None = None,
    say: Callable[[str], None] = print,
    isatty: Callable[[], bool] | None = None,
) -> int:
    """The menu, until it is left.

    `ask`, `say` and `isatty` are the whole seam: nothing else in this module
    touches the terminal, so a test hands it a list of keystrokes and reads what
    it printed. `ask` resolves to `input` here and not in the signature, because
    a default is bound when the function is defined: named there, the builtin
    would be captured once and the test suite's guard against a stray question
    would have nothing to stand in front of.
    """
    asking = ask if ask is not None else input
    reading = isatty if isatty is not None else sys.stdin.isatty
    if not reading():
        say(
            "--assistant asks questions, and there is no terminal here to ask on. "
            "Run it from a terminal, or use the flags directly: enodia --help."
        )
        return 2
    session = Session(
        args=args,
        ask=asking,
        say=say,
        where=str(args.log or logs_dir(args)),
        map_file=Path(args.map) if args.map else map_path(),
        streets=Path(args.streets) if args.streets else None,
    )
    screen: Screen | None = main_menu
    while screen is not None:
        try:
            screen = screen(session)
        except KeyboardInterrupt:
            # Ctrl+C at a prompt means "not this", not "kill the program". A
            # walk handles its own, so this is only ever a question being
            # abandoned, and the top of the menu is where that lands.
            say("")
            screen = main_menu
        except EOFError:
            # Ctrl+D, or the input running out. Nothing more will be typed.
            say("")
            return 0
    return 0
