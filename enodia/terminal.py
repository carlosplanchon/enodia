"""The terminal as a grid of cells to draw on, and the keys pressed on it.

What is drawn is worked out whole and as text (`Canvas`), and only the lines that changed
are sent (`Screen.show`), so a screen can be looked at without a terminal, and redrawn many
times a second over ssh.

The codes are written by hand, and there are few of them. `curses` wants a terminal there before
anything is drawn, and has its colours be the ones that terminal numbers, each pair of them
declared before it is used.

Nobody waits for the terminal to take what it is sent. One at the far end of a connection that
has stopped takes nothing, and a program that waited for it would stop there as well: it gets
fewer drawings instead, each of them whole.

Whatever is said on the way out, the terminal is given back as it was found: its modes, its
cursor and what was on it (`full_screen`).
"""

from __future__ import annotations

import io
import os
import re
import select
import signal
import tempfile
import termios
import threading
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from functools import lru_cache
from types import FrameType
from typing import NoReturn

# A character, its colour, the one behind it, and whether it is bold.
Cell = tuple[str, str, str, bool]

# How many colours the terminal has: any, the 256 that all of them have, or none, for whoever
# asked for none (https://no-color.org).
TRUE_COLOR, COLORS_256, NO_COLOR = "truecolor", "256", "none"
# The levels of red, green and blue the 256 are made of, after the first sixteen, which each
# terminal has its own of.
LEVELS = (0, 95, 135, 175, 215, 255)

# The other screen, that programs which draw on all of it have, no cursor, and no going on to
# the next line at the end of one; and back.
ENTER = "\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[2J"
LEAVE = "\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"

# How long the rest of a key's code may take to come after its first byte, which is also what
# the Escape key sends. Over ssh the two may come apart.
ESCAPE_S = 0.05
# The keys that send more than a character, by how their codes end, or by the number in them.
BY_LETTER = {"A": "up", "B": "down", "C": "right", "D": "left", "H": "home", "F": "end"}
BY_NUMBER = {"1": "home", "4": "end", "5": "page up", "6": "page down", "7": "home", "8": "end"}
BY_BYTE = {"\t": "tab", "\n": "enter", "\r": "enter", " ": "space"}
# A whole code, and the start of one that may still be coming.
CODE = re.compile(rb"\x1b(?:\[([0-?]*)[ -/]*([@-~])|O([@-~]))")
CUT = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*|O)?\Z")


def colours_of(environ: Mapping[str, str]) -> str:
    """How many colours to draw with, by what the terminal says of itself."""
    if environ.get("NO_COLOR"):
        return NO_COLOR
    # Not every terminal that has them all says so, least of all over ssh, where this is
    # left behind.
    return TRUE_COLOR if environ.get("COLORTERM") in ("truecolor", "24bit") else COLORS_256


@lru_cache(maxsize=1024)
def style(ink: str, paper: str, bold: bool, colours: str) -> str:
    """The code that turns to a colour, "#rrggbb", over another."""
    weight = ";1" if bold else ""
    if colours == NO_COLOR:
        return f"\x1b[0{weight}m"
    return f"\x1b[0{weight};38;{_colour(ink, colours)};48;{_colour(paper, colours)}m"


def _colour(name: str, colours: str) -> str:
    red, green, blue = (int(name[at : at + 2], 16) for at in (1, 3, 5))
    if colours == TRUE_COLOR:
        return f"2;{red};{green};{blue}"

    def off(level: tuple[int, ...]) -> int:
        return sum((one - other) ** 2 for one, other in zip(level, (red, green, blue), strict=True))

    # The nearest of the cube, or of the greys, which are finer than the cube's own.
    steps = [
        min(range(6), key=lambda at, one=one: abs(LEVELS[at] - one)) for one in (red, green, blue)
    ]
    cube = LEVELS[steps[0]], LEVELS[steps[1]], LEVELS[steps[2]]
    grey = min(23, max(0, round(((red + green + blue) / 3 - 8) / 10)))
    if off((8 + 10 * grey,) * 3) < off(cube):
        return f"5;{232 + grey}"
    return f"5;{16 + 36 * steps[0] + 6 * steps[1] + steps[2]}"


def blend(ink: str, paper: str, share: float) -> str:
    """A colour with so much of itself left over another, as if it let the other through."""
    pairs = ((int(ink[at : at + 2], 16), int(paper[at : at + 2], 16)) for at in (1, 3, 5))
    return "#" + "".join(f"{round(one * share + other * (1 - share)):02x}" for one, other in pairs)


def cells_of(text: str) -> list[str]:
    """A text as the cells it takes: one character each, and an empty one after a wide one.

    The names come from files, and none of them gets to give the terminal an order: what is
    not a character to look at is a space. An accent written apart is put on its letter.
    """
    if text.isascii() and text.isprintable():
        return list(text)
    found = []
    for one in unicodedata.normalize("NFC", text):
        kind = unicodedata.category(one)
        if kind.startswith("M") or kind == "Cf":
            continue  # it goes with another, and takes no cell of its own
        found.append(one if one.isprintable() else " ")
        if _wide(one):
            found.append("")
    return found


def _wide(one: str) -> bool:
    """Whether a character takes two cells. None before the first of Korean does."""
    return one >= "\u1100" and unicodedata.east_asian_width(one) in "WF"


def shortened(text: str, width: int) -> list[str]:
    """The cells of a text that has to fit in `width` of them, with "…" where it is cut."""
    cells = cells_of(text)
    if len(cells) <= width:
        return cells
    return [*cells[: width - 1], "…"] if width > 0 else []


class Canvas:
    """A screen being drawn: a grid of cells, from the top left."""

    def __init__(self, width: int, height: int, ink: str, paper: str) -> None:
        self.width, self.height = width, height
        self.ink = ink  # what is written in when nothing else is said
        self.rows: list[list[Cell]] = [[(" ", ink, paper, False)] * width for _ in range(height)]

    def fill(self, x: int, y: int, width: int, height: int, paper: str) -> None:
        """Blank a part of it, in one colour."""
        left, right = max(x, 0), min(x + width, self.width)
        for row in self.rows[max(y, 0) : max(y + height, 0)]:
            row[left:right] = [(" ", self.ink, paper, False)] * (right - left)

    def put(
        self,
        x: int,
        y: int,
        text: str,
        ink: str | None = None,
        *,
        bold: bool = False,
        paper: str | None = None,
        width: int | None = None,
    ) -> None:
        """Write a text from a cell on, cut short where it does not fit in `width` or at the edge.

        Over the colour that is there, unless `paper` gives one.
        """
        if not 0 <= y < self.height:
            return
        room = self.width - x if width is None else min(self.width - x, width)
        row = self.rows[y]
        for at, one in enumerate(shortened(text, room), x):
            if at >= 0:
                row[at] = (one, ink or self.ink, paper or row[at][2], bold)

    def put_right(
        self,
        x: int,
        y: int,
        text: str,
        ink: str | None = None,
        *,
        bold: bool = False,
        paper: str | None = None,
    ) -> None:
        """Write a text that ends just before a cell."""
        self.put(x - len(cells_of(text)), y, text, ink, bold=bold, paper=paper)

    def mark(
        self, x: int, y: int, one: str, ink: str, *, bold: bool = False, paper: str | None = None
    ) -> None:
        """Put one character in a cell of it, which there has to be.

        Over the colour that is there, unless `paper` gives one.
        """
        self.rows[y][x] = (one, ink, paper or self.rows[y][x][2], bold)

    def tint(self, x: int, y: int, paper: str) -> None:
        """Change the colour behind a cell of it, and leave what is in it."""
        one, ink, _, bold = self.rows[y][x]
        self.rows[y][x] = (one, ink, paper, bold)

    def text(self) -> list[str]:
        """The lines of it, without a colour."""
        return ["".join(one for one, _, _, _ in _whole(row)) for row in self.rows]

    def line(self, y: int, colours: str) -> str:
        """A line of it, as the terminal takes it."""
        line, before = [], ""
        for one, ink, paper, bold in _whole(self.rows[y]):
            code = style(ink, paper, bold, colours)
            line.append(one if code == before else code + one)
            before = code
        return "".join(line)


def _whole(row: list[Cell]) -> Iterator[Cell]:
    """The cells of a line, with a space for each half of a wide character left on its own
    by what was written over the other half."""
    wide = False  # whether the cell before was the first half of one
    for at, cell in enumerate(row):
        if wide:
            wide = False
            if cell[0] == "":
                continue
        if cell[0] == "":
            yield " ", *cell[1:]
            continue
        wide = _wide(cell[0])
        if wide and (at + 1 == len(row) or row[at + 1][0] != ""):
            wide = False
            yield " ", *cell[1:]
        else:
            yield cell


def pressed(sent: bytes) -> tuple[list[str], bytes]:
    """The keys in what a terminal sent, and what may be the start of one more.

    A key is its character, or its name when it is not one. One this has no name for is
    left out whole, and not taken for the letters in its code.
    """
    keys = []
    while sent:
        code = CODE.match(sent)
        if code is not None:
            number, letter, other = ((one or b"").decode("ascii") for one in code.groups())
            named = (
                BY_NUMBER.get(number.partition(";")[0])
                if letter == "~"
                else BY_LETTER.get(letter or other)
            )
            keys += [] if named is None else [named]
            sent = sent[code.end() :]
        elif CUT.match(sent):
            return keys, sent
        elif sent[:1] == b"\x1b":
            keys.append("escape")
            sent = sent[1:]
        else:
            one = chr(sent[0])
            keys.append(BY_BYTE.get(one, one))
            sent = sent[1:]
    return keys, b""


@contextmanager
def _somebody_there() -> Iterator[None]:
    """A terminal answers with an error once there is nobody on the other side of it."""
    try:
        yield
    except OSError as exc:
        raise EOFError("the terminal is gone") from exc


class Screen:
    """The terminal, once it is all of it to be drawn on (`full_screen`).

    Asked for anything once it is gone it raises EOFError, as `input` does.
    """

    def __init__(self, keys: int, screen: int, colours: str) -> None:
        self._keys, self._screen = keys, screen
        self.colours = colours
        self._shown: list[list[Cell]] = []  # the lines that are on it, or on their way
        self._left = b""  # what it was sent and has not taken yet

    @property
    def size(self) -> tuple[int, int]:
        """How many cells it is wide, and how many lines tall."""
        with _somebody_there():
            found = os.get_terminal_size(self._screen)
        # One that does not know its size, as over a serial line, says it has none.
        return found.columns or 80, found.lines or 24

    @property
    def ready(self) -> bool:
        """Whether it has taken all that it was sent. Until it has there is no use in drawing."""
        return self._send()

    def show(self, canvas: Canvas) -> None:
        """Put a canvas on it, sending only the lines that are not there already."""
        sent = ""
        if len(canvas.rows) != len(self._shown):
            self._shown = []
            sent = "\x1b[0m\x1b[2J"
        for at, row in enumerate(canvas.rows):
            if not self._shown or row != self._shown[at]:
                sent += f"\x1b[{at + 1};1H{canvas.line(at, self.colours)}"
        self._left += sent.encode("utf-8")
        self._shown = canvas.rows
        self._send()

    def _send(self) -> bool:
        """Send as much as it takes of what is left, and say whether that was all of it."""
        with _somebody_there():
            while self._left:
                # Not to wait is said of the terminal and not of one writing on it, so it is
                # said only for as long as this takes: the shell writes there too, after.
                os.set_blocking(self._screen, False)
                try:
                    self._left = self._left[os.write(self._screen, self._left) :]
                except BlockingIOError:
                    return False
                finally:
                    os.set_blocking(self._screen, True)
        return True

    def forget(self) -> None:
        """Draw all of it the next time, whatever it had: something else has written on it."""
        self._shown = []

    def keys(self, wait_s: float, until: int | None = None) -> list[str]:
        """The keys pressed since the last time, waiting so long at the most for the first.

        Or for less: until there is something to read from another file, or the terminal has
        room for more of what it was sent.
        """
        heard = [self._keys] if until is None else [self._keys, until]
        sending = [self._screen] if self._left else []
        found, room, _ = select.select(heard, sending, [], wait_s)
        if room:
            self._send()
        if self._keys not in found:
            return []
        keys, cut = pressed(self._read())
        while cut and select.select([self._keys], [], [], ESCAPE_S)[0]:
            more, cut = pressed(cut + self._read())
            keys += more
        # Nothing came after it: it was the Escape key.
        return [*keys, "escape"] if cut else keys

    def _read(self) -> bytes:
        with _somebody_there():
            sent = os.read(self._keys, 4096)
        if not sent:  # or with nothing, by how they went
            raise EOFError("the terminal is gone")
        return sent


def _write(screen: int, text: str) -> None:
    left = memoryview(text.encode("utf-8"))
    while left:
        left = left[os.write(screen, left) :]


class Told(io.TextIOBase):
    """What a program prints while its terminal is drawn on: each line of it, once.

    For `sys.stdout` to be meanwhile. What is printed from one thread is put together apart
    from what is printed from another, since a line and the end of it are written separately.
    """

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._begun = threading.local()

    def write(self, text: str) -> int:
        *ended, self._begun.line = (getattr(self._begun, "line", "") + text).split("\n")
        self.lines += [one for one in ended if one and one not in self.lines]
        return len(text)


@contextmanager
def aside(stream: int) -> Iterator[None]:
    """Keep what is written to a stream off the terminal meanwhile, and write it there after.

    For what other programs write. The one that speaks says what it has to complain of straight
    to the terminal, over whatever is drawn on it, and says it again each time it speaks, so
    each line of it comes once. A stream that goes somewhere else is left alone.
    """
    if not os.isatty(stream):
        yield
        return
    with tempfile.TemporaryFile() as kept:
        there = os.dup(stream)
        os.dup2(kept.fileno(), stream)
        try:
            yield
        finally:
            os.dup2(there, stream)
            os.close(there)
            # From where it starts and without going there: whoever is still writing to it
            # writes where it was left, and would go on from here.
            said = os.pread(kept.fileno(), os.fstat(kept.fileno()).st_size, 0)
            lines = dict.fromkeys(said.decode("utf-8", "replace").splitlines())
            with suppress(OSError):
                _write(stream, "".join(f"{one}\n" for one in lines))


def _stopped(number: int, frame: FrameType | None) -> NoReturn:
    """End as the signal asks, but by the way out, where the terminal is put back."""
    raise SystemExit(128 + number)


@contextmanager
def full_screen(keys: int, screen: int, colours: str) -> Iterator[Screen]:
    """Have the whole terminal to draw on, and give it back as it was, however this ends.

    The keys come one at a time and are not written on it. Ctrl+C is still Ctrl+C. Ctrl+Z
    is a key like any other, since whoever stopped here would be left with a terminal that
    writes nothing they type, and so is Ctrl+S, which would have the screen stand still.
    """
    found = termios.tcgetattr(keys)
    asked = termios.tcgetattr(keys)
    asked[0] &= ~termios.IXON
    asked[3] &= ~(termios.ICANON | termios.ECHO)
    asked[6][termios.VMIN], asked[6][termios.VTIME] = 1, 0
    asked[6][termios.VSUSP] = b"\x00"  # which is no character at all, to a terminal
    before = {signal.SIGINT: signal.getsignal(signal.SIGINT)}
    try:
        for one in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            before[one] = signal.signal(one, _stopped)
        termios.tcsetattr(keys, termios.TCSADRAIN, asked)
        _write(screen, ENTER)
        yield Screen(keys, screen, colours)
    finally:
        # Ctrl+C is pressed twice as easily as once, and the second is not to cut this short.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        # The terminal can be what is gone.
        with suppress(OSError):
            _write(screen, LEAVE)
        with suppress(termios.error):
            # And whatever was typed and not read yet is not for whoever reads next.
            termios.tcsetattr(keys, termios.TCSAFLUSH, found)
        for one, what in before.items():
            signal.signal(one, what)
