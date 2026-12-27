"""Where `--tui` starts when it is given nothing to show: what to look at, chosen on the terminal.

`--locate LOG --tui` goes through a walk again and `--locate --watch --tui` follows one, and
either takes a map, and may take the log of a GPS and the streets around: four paths to type.
Here they are found and chosen from. The walks there are, the GPS that was on during each of
them and the streets near them are looked for as the assistant looks for them
(`enodia.assistant`), and what is chosen is run by the function that the flags run, with the
arguments of the command line and these on top. So nothing is done here that the command line
cannot ask for, and the screen says how it would.

A walk that was gone through comes back here, for another to be chosen. A walk that is followed
ends the command when it ends, with its report under it.
"""

from __future__ import annotations

import argparse
import io
import os
import shlex
import sys
import textwrap
from collections.abc import Sequence
from contextlib import redirect_stderr, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from enodia.assistant import (
    Outing,
    Session,
    Track,
    as_typed,
    files_of,
    gps_going,
    logs_dir,
    outing_summaries,
    places_near,
    read_map_quietly,
    tracks_of,
    walks_kept,
    watch_dir,
    with_flags,
)
from enodia.fingerprint import AUTO, TRAVELS, map_summary
from enodia.netlog import counted, outing_shown
from enodia.system import map_path, session_log_path
from enodia.terminal import Canvas
from enodia.tui import (
    AMBER,
    CORAL,
    IDLE_S,
    MUTED,
    PAPER,
    REDRAW,
    RULE,
    SELECTED,
    STRIP,
    TEXT,
    WHITE,
    Terminal,
)

AGAIN, FOLLOW = "again", "follow"
# The least it is drawn in, and how long no key has to come before what takes a while is
# looked for, so that going past a walk is not waiting for its GPS.
LEAST = (44, 12)
QUIET_S = 0.15
KEYS = (("↑ ↓", "choose"), ("← →", "change"), ("Enter", "start"), ("q", "quit"))


@dataclass
class Line:
    """One thing to choose: what it is called, what there is to choose from, and which."""

    name: str
    values: list[tuple[str, Any]]  # each as it is said, and what it is
    hint: str = ""
    none: str = ""  # what to say where there is nothing to choose from
    at: int = 0

    @property
    def value(self) -> Any:
        return self.values[self.at][1] if self.values else None

    @property
    def word(self) -> str:
        return self.values[self.at][0] if self.values else self.none

    def turn(self, by: int) -> None:
        """Go on to the next of them, or back, and round at either end."""
        if self.values:
            self.at = (self.at + by) % len(self.values)


def _near(path: Path) -> str:
    """A path as somebody would write it: from their own directory where it is under it."""
    with suppress(ValueError, RuntimeError):
        return f"~/{path.relative_to(Path.home())}"
    return str(path)


def _the_walk(one: Outing, followed: Path) -> str:
    when = one.began.strftime("%Y-%m-%d %H:%M") if one.began else "no time in it"
    lasted = ""
    if one.began is not None and one.ended is not None:
        lasted = f"  {round((one.ended - one.began).total_seconds() / 60)} min"
    kept = "  followed" if one.log.parent == followed else ""
    return f"{when}{lasted}  {counted(one.scans, 'scan')}  {one.name}{kept}"


def maps_near(session: Session) -> list[Path]:
    """The maps there are to choose from: the one that was asked for or that is where maps
    go, and the ones lying near."""
    asked = session.map_file
    first = [asked] if session.args.map or asked.exists() else []
    found: dict[Path, Path] = {}
    for path in [*first, *files_of("map", *places_near(session))]:
        found.setdefault(path.resolve(), path)
    return list(found.values())


@dataclass
class Start:
    """What somebody is choosing, before any of it is read."""

    session: Session
    chosen: int = 0  # which line
    said: str = ""  # what came of the last thing that was asked for, when it went wrong
    # What to run, once somebody has asked for it: the arguments, and the map.
    wanted: tuple[argparse.Namespace, Path] | None = None
    left: bool = False
    _looked: tuple[Outing | None, Path | None] | None = field(default=None, repr=False)
    _maps: dict[Path, str] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        session, args = self.session, self.session.args
        self.what = Line(
            "Show",
            [("a walk again, scan by scan", AGAIN), ("a walk as you go, live", FOLLOW)],
        )
        self.map = Line(
            "Map",
            [(_near(path), path) for path in maps_near(session)],
            none="none found. --map-add builds one, and --map says where one is",
        )
        followed = watch_dir(args)
        walks = [
            one
            for one in outing_summaries(walks_kept(args), None)
            if one.scans and not one.unreadable
        ]
        self.walk = Line(
            "Walk",
            [(_the_walk(one, followed), one) for one in walks],
            none=f"none in {session.where}. --dir says where they are",
        )
        self.gps = Line("GPS", [("none", None)])
        streets = [] if session.streets is None else [session.streets]
        found: dict[Path, Path] = {}
        for path in [*streets, *files_of("streets", *places_near(session))]:
            found.setdefault(path.resolve(), path)
        self.streets = Line(
            "Streets",
            [*((_near(path), path) for path in found.values()), ("none", None)],
            "What OpenStreetMap draws around the map, for it to be drawn on. --streets names one.",
        )
        travels = [*TRAVELS, AUTO]
        self.travel = Line(
            "Going",
            [(name, name) for name in travels],
            "The answers are kept to the pace of it. With auto the run works out which it is.",
            at=travels.index(args.travel),
        )
        self.keep = Line(
            "Log",
            [(f"kept in {_near(followed)}", True), ("not kept", False)],
            "With a log the run can be gone through again afterwards, and m flags a scan in it.",
        )
        going = gps_going(session)
        self.beside = Line(
            "GPS",
            [*([] if going is None else [(_near(going), going)]), ("none", None)],
            "The log that a GPS is writing now, to set each answer against. It has no part in "
            "them. asterpipe up --log FILE writes one, and --gps names one.",
        )

    @property
    def lines(self) -> list[Line]:
        """What there is to choose, which goes by what is to be shown."""
        if self.what.value == AGAIN:
            return [self.what, self.map, self.walk, self.gps, self.streets]
        return [self.what, self.map, self.travel, self.keep, self.beside, self.streets]

    @property
    def state(self) -> tuple[object, ...]:
        """What is on the screen of it. There is something to draw when this is another."""
        return (
            self.chosen,
            tuple(one.at for one in self.lines),
            self.said,
            self.pending,
            len(self._maps),
        )

    @property
    def pending(self) -> bool:
        """Whether something that is chosen has not been looked at yet."""
        return self._looked != (self.walk.value, self.map.value)

    def look(self) -> None:
        """Read what takes a while: how much the map has, and which GPS was on during the walk."""
        one, chart = self.walk.value, self.map.value
        if chart is not None and chart not in self._maps:
            known = read_map_quietly(chart)
            if not chart.exists():
                self._maps[chart] = "There is no such file."
            else:
                self._maps[chart] = "It cannot be read." if known is None else _how_much(known)
        before = self._looked[0] if self._looked is not None else None
        if one is not before:
            tracks = [] if one is None else tracks_of(self.session, one)
            self.gps = Line(
                "GPS",
                [*((_the_track(track), track) for track in tracks), ("none", None)],
                "Each answer is set against where the GPS was. It has no part in them."
                if tracks
                else "No log of a GPS that was on during this walk was found. --gps names one.",
            )
        self._looked = one, chart

    def hint(self, line: Line) -> str:
        """What there is to know of the line that somebody is at."""
        if line is self.what:
            if line.value == AGAIN:
                return "Every scan of a log is located again, to go back and forth through."
            return "It scans now and says where you are, until q. , changes how it goes about it."
        if line is self.map:
            path = line.value
            return "" if path is None else self._maps.get(path, "")
        if line is self.walk:
            return "" if line.value is None else _near(line.value.log)
        if line is self.gps and self.pending:
            return "Looking for a GPS that was on during this walk."
        return line.hint

    def as_command(self) -> str:
        """What is chosen as the command line asks for it."""
        said, chart = ["enodia"], self.map.value
        if chart is not None and chart != map_path():
            said += ["--map", str(chart)]
        if self.what.value == AGAIN:
            one, track = self.walk.value, self.gps.value
            said += ["--locate", "LOG" if one is None else str(one.log)]
            if one is not None and not one.alone:
                said += ["--outing", outing_shown(one.token)]
            if track is not None:
                said += ["--gps", str(track.log)]
        else:
            said += ["--locate", "--watch"]
            said += ["--log", "FILE"] if self.keep.value else []
            if self.beside.value is not None:
                said += ["--gps", str(self.beside.value)]
            if self.travel.value != "foot":
                said += ["--travel", self.travel.value]
        if self.streets.value is not None:
            said += ["--streets", str(self.streets.value)]
        return " ".join([*map(shlex.quote, said), "--tui"])

    def ask(self) -> None:
        """Have what is chosen run, or say why it cannot be."""
        self.said, chart, args = "", self.map.value, self.session.args
        if chart is None:
            self.said = "There is no map to look anything up in."
            return
        streets = as_typed(self.streets.value)
        if self.what.value == AGAIN:
            one, track = self.walk.value, self.gps.value
            if one is None:
                self.said = "There is no walk to go through."
                return
            asked = with_flags(
                args,
                locate=str(one.log),
                outing=one.token,
                watch=False,
                tui=True,
                gps=None if track is None else str(track.log),
                streets=streets,
            )
        else:
            kept = None
            if self.keep.value:
                try:
                    kept = session_log_path(watch_dir(args))[0]
                except OSError as exc:
                    self.said = f"error: {exc}"
                    return
            asked = with_flags(
                args,
                locate="",
                watch=True,
                tui=True,
                # Never into the log of a walk, which is what `--log` names here.
                log=as_typed(kept),
                gps=as_typed(self.beside.value),
                streets=streets,
                travel=self.travel.value,
            )
        self.wanted = asked, chart


def _how_much(known: Sequence[Any]) -> str:
    summary = map_summary(known)
    return (
        f"{counted(summary.fingerprints, 'fingerprint')}, {counted(summary.walks, 'walk')} over "
        f"{counted(summary.stretches, 'stretch', 'stretches')}."
    )


def _the_track(track: Track) -> str:
    return f"{_near(track.log)}  on for {track.share:.0%} of the walk"


def press(key: str, start: Start) -> None:
    """Do what a key asks for."""
    lines = start.lines
    if key in ("q", "escape"):
        start.left = True
        return
    start.said = ""
    if key in ("up", "k"):
        start.chosen = (start.chosen - 1) % len(lines)
    elif key in ("down", "j", "tab"):
        start.chosen = (start.chosen + 1) % len(lines)
    elif key in ("left", "h", "right", "l", "space"):
        lines[start.chosen].turn(-1 if key in ("left", "h") else 1)
        # The lines are others when what is to be shown is.
        start.chosen = min(start.chosen, len(start.lines) - 1)
    elif key == "enter":
        if start.pending:
            start.look()
        start.ask()


def _tail(text: str, width: int) -> str:
    """A text in so many cells, without its beginning where it is too long: the end of a path
    is what tells it from another."""
    if len(text) <= width:
        return text
    return f"…{text[len(text) - width + 1 :]}" if width > 0 else ""


def draw(start: Start, width: int, height: int) -> Canvas:
    """The whole screen."""
    canvas = Canvas(width, height, TEXT, PAPER)
    if width < LEAST[0] or height < LEAST[1]:
        canvas.put(0, 0, f"Choosing takes {LEAST[0]} by {LEAST[1]}. q leaves", TEXT)
        return canvas
    top = 3 if height >= 24 else 1
    canvas.fill(0, 0, width, top, STRIP)
    if top > 1:
        canvas.put(0, 2, "─" * width, RULE)
    canvas.put(2, top // 2, "◉  E N O D I A", AMBER, bold=True)
    canvas.put(18, top // 2, "/  START", TEXT, bold=True)
    lines = start.lines
    y = top + 1
    named = max(len(one.name) for one in lines) + 4
    for at, line in enumerate(lines):
        here, several = at == start.chosen, len(line.values) > 1
        if here:
            canvas.fill(0, y + at, width, 1, SELECTED)
        canvas.put(2, y + at, ">" if here else "", AMBER, bold=True)
        canvas.put(4, y + at, line.name, WHITE if here else MUTED, bold=here)
        count = f"{line.at + 1} of {len(line.values)}" if here and several else ""
        room = width - 4 - named - 2 - (len(count) + 2 if count else 0)
        word = line.word
        if line is start.gps and start.pending:
            word = "…"
        elif here and several:
            word = f"< {_tail(word, room - 4)} >"
        ink = AMBER if here else TEXT if line.values else CORAL
        canvas.put(4 + named, y + at, _tail(word, room), ink, bold=here)
        canvas.put_right(width - 2, y + at, count, MUTED)
    y += len(lines) + 1
    # As many lines of each as there is room for over the keys, and the command first, whole
    # where it can be: it is there to be copied.
    room = height - 1 - y
    command = textwrap.wrap(
        f"As a command: {start.as_command()}",
        width - 4,
        max_lines=max(room - 3, 2),
        placeholder=" …",
        break_on_hyphens=False,
    )
    notes = textwrap.wrap(start.hint(lines[start.chosen]), width - 4, max_lines=2)
    for line in notes[: max(room - len(command) - 1, 0)]:
        canvas.put(2, y, line, MUTED)
        y += 1
    if start.said and y + 1 < height - 1 - len(command):
        for line in textwrap.wrap(start.said, width - 4, max_lines=2):
            canvas.put(2, y + 1, line, CORAL, bold=True)
            y += 1
    for at, line in enumerate(command[:room], height - 1 - min(len(command), room)):
        if at >= y:
            canvas.put(2, at, line, TEXT)
    canvas.fill(0, height - 1, width, 1, STRIP)
    x = 2
    for key, does in KEYS:
        canvas.put(x, height - 1, key, AMBER, bold=True)
        canvas.put(x + len(key) + 1, height - 1, does, TEXT)
        x += len(key) + len(does) + 4
    return canvas


def choose(start: Start, screen: Terminal) -> None:
    """Show what there is to choose until somebody asks for it (`Start.wanted`), or leaves."""
    shown: tuple[object, ...] | None = None
    while not start.left and start.wanted is None:
        asked = screen.size, start.state
        if asked != shown and screen.ready:
            screen.show(draw(start, *screen.size))
            shown = asked
        keys = screen.keys(QUIET_S if start.pending else IDLE_S)
        for key in keys:
            if key == REDRAW:
                screen.forget()
                shown = None
            else:
                press(key, start)
        if start.pending and not keys:
            start.look()


def run_start(args: argparse.Namespace) -> int:
    """`--tui` alone: choose what to show, show it, and come back for more of it."""
    # Imported here: cli is what reaches this, and what this reaches back into.
    from enodia.cli import run_map
    from enodia.terminal import colours_of, full_screen

    where = str(args.log or logs_dir(args))
    session = Session(
        args=args,
        ask=lambda _: "",
        say=lambda _: None,
        where=where,
        map_file=Path(args.map) if args.map else map_path(),
        streets=Path(args.streets) if args.streets else None,
    )
    # Each log is read to say what is in it, which nothing is drawn before.
    print(f"Looking at the walks in {where}", flush=True)
    start = Start(session)
    colours = colours_of(os.environ)
    while True:
        # Ctrl+C leaves, and so does a terminal that is gone.
        start.left = True
        with suppress(KeyboardInterrupt, EOFError):
            with full_screen(sys.stdin.fileno(), sys.stdout.fileno(), colours) as screen:
                start.left = False
                choose(start, screen)
        if start.left or start.wanted is None:
            return 0
        (asked, chart), start.wanted = start.wanted, None
        if asked.watch:
            return run_map(asked, chart)
        # What goes wrong is said here, since the screen is back over it at once.
        told = io.StringIO()
        with redirect_stderr(told):
            status = run_map(asked, chart)
        errors = told.getvalue().strip().splitlines()
        start.said = errors[-1] if status and errors else ""
