"""The terminal as cells to draw on, and the keys pressed on it, on one that nobody is at."""

import errno
import os
import select
import signal
import termios
import threading
import time

import pytest

from enodia import terminal
from enodia.terminal import (
    COLORS_256,
    ENTER,
    LEAVE,
    NO_COLOR,
    TRUE_COLOR,
    Canvas,
    Screen,
    Told,
    aside,
    blend,
    cells_of,
    colours_of,
    full_screen,
    pressed,
    shortened,
    style,
)

INK, PAPER, RED = "#c0c0c0", "#101418", "#ff0000"


# --- colours ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("environ", "colours"),
    [
        ({}, COLORS_256),
        ({"COLORTERM": "truecolor"}, TRUE_COLOR),
        ({"COLORTERM": "24bit"}, TRUE_COLOR),
        ({"COLORTERM": "yes"}, COLORS_256),
        # Whatever it is set to asks for none, and set to nothing it asks for nothing.
        ({"COLORTERM": "truecolor", "NO_COLOR": "0"}, NO_COLOR),
        ({"COLORTERM": "truecolor", "NO_COLOR": ""}, TRUE_COLOR),
    ],
)
def test_the_colours_are_the_ones_the_terminal_says_it_has(environ, colours):
    assert colours_of(environ) == colours


def test_a_colour_is_itself_or_the_nearest_of_the_256_or_none():
    assert style(RED, "#000000", True, TRUE_COLOR) == "\x1b[0;1;38;2;255;0;0;48;2;0;0;0m"
    assert style(RED, "#000000", False, COLORS_256) == "\x1b[0;38;5;196;48;5;16m"
    # The dark of the page is no colour of the cube, whose first step from black is a leap.
    assert style("#ffffff", PAPER, False, COLORS_256) == "\x1b[0;38;5;231;48;5;233m"
    # Bold is not a colour, and says by itself what is the title and what is not.
    assert style(RED, PAPER, True, NO_COLOR) == "\x1b[0;1m"
    assert style(RED, PAPER, False, NO_COLOR) == "\x1b[0m"


def test_a_colour_lets_the_one_behind_it_through():
    assert blend("#ffffff", "#000000", 0.5) == "#808080"
    assert blend(RED, PAPER, 1.0) == RED and blend(RED, PAPER, 0.0) == PAPER


# --- what a text takes ------------------------------------------------------------


def test_a_text_takes_a_cell_for_each_character_there_is_to_look_at():
    assert cells_of("Real 12") == list("Real 12")
    # An accent written apart is on its letter, and one no letter has is nowhere.
    assert cells_of("Jose\u0301 q\u0301") == list("José q")
    assert cells_of("a\u200db") == ["a", "b"]
    # And a wide one takes two.
    assert cells_of("街a") == ["街", "", "a"]


def test_a_name_gives_the_terminal_no_orders():
    assert cells_of("a\x1b[2Jb\tc\n") == list("a [2Jb c ")
    canvas = Canvas(12, 1, INK, PAPER)
    canvas.put(0, 0, "\x1b]0;hola\x07")
    assert canvas.text() == [" ]0;hola    "]


def test_a_text_that_does_not_fit_says_that_it_goes_on():
    assert "".join(shortened("Santiago", 8)) == "Santiago"
    assert "".join(shortened("Santiago", 5)) == "Sant…"
    assert shortened("Santiago", 1) == ["…"] and shortened("Santiago", 0) == []
    assert shortened("Santiago", -3) == []


# --- drawing ----------------------------------------------------------------------


def test_what_is_written_past_an_edge_is_not_there():
    canvas = Canvas(6, 3, INK, PAPER)
    canvas.put(4, 0, "abc")
    canvas.put(-1, 1, "abc")
    canvas.put(0, 3, "abc")
    canvas.put(0, -1, "abc")
    canvas.put_right(6, 2, "ab")
    canvas.put(0, 2, "abcdef", width=3)
    assert canvas.text() == ["    a…", "bc    ", "ab… ab"]


def test_a_part_of_it_is_blanked_and_no_more_than_there_is():
    canvas = Canvas(4, 3, INK, PAPER)
    for y in range(3):
        canvas.put(0, y, "abcd")
    canvas.fill(-2, -1, 4, 2, RED)
    canvas.fill(3, 2, 9, 9, RED)
    assert canvas.text() == ["  cd", "abcd", "abc "]
    assert [cell[2] for cell in canvas.rows[0]] == [RED, RED, PAPER, PAPER]


def test_what_is_written_keeps_the_colour_behind_it_unless_it_brings_its_own():
    canvas = Canvas(3, 1, INK, PAPER)
    canvas.fill(0, 0, 2, 1, RED)
    canvas.put(0, 0, "a")
    canvas.put(1, 0, "b", RED, bold=True, paper=PAPER)
    canvas.mark(2, 0, "●", RED)
    canvas.tint(2, 0, INK)
    assert canvas.rows[0] == [
        ("a", INK, RED, False),
        ("b", RED, PAPER, True),
        ("●", RED, INK, False),
    ]


def test_half_of_a_wide_character_is_a_space():
    # Whatever was written over the other half, or wherever the line ended.
    canvas = Canvas(5, 4, INK, PAPER)
    for y in range(4):
        canvas.put(0, y, "a街道")
    canvas.put(1, 1, "b")
    canvas.put(2, 2, "b")
    canvas.mark(4, 3, "道", INK)
    assert canvas.text() == ["a街道", "ab 道", "a b道", "a街  "]
    # What goes to the terminal is as many cells as the line has.
    for y, line in enumerate(canvas.text()):
        assert canvas.line(y, NO_COLOR) == f"\x1b[0m{line}" and len(cells_of(line)) == 5


def test_a_colour_is_said_once_for_all_that_is_in_it():
    canvas = Canvas(6, 1, INK, PAPER)
    canvas.put(2, 0, "ab", RED)
    plain, red = style(INK, PAPER, False, TRUE_COLOR), style(RED, PAPER, False, TRUE_COLOR)
    assert canvas.line(0, TRUE_COLOR) == f"{plain}  {red}ab{plain}  "


# --- the keys ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sent", "keys"),
    [
        (b"nq?+-", ["n", "q", "?", "+", "-"]),
        (b" \t\r\n", ["space", "tab", "enter", "enter"]),
        (b"\x1b[A\x1b[B\x1b[C\x1b[D", ["up", "down", "right", "left"]),
        # As they are sent to a program that asked for the other set of them.
        (b"\x1bOA\x1bOH\x1bOF", ["up", "home", "end"]),
        (b"\x1b[H\x1b[1~\x1b[7~\x1b[F\x1b[4~\x1b[8~", ["home"] * 3 + ["end"] * 3),
        (b"\x1b[5~\x1b[6~", ["page up", "page down"]),
        # With Ctrl or Shift held down they are the same ones.
        (b"\x1b[1;5C\x1b[5;2~", ["right", "page up"]),
        # What there is no name for is left out whole: F5, Delete, the mouse, a paste.
        (b"\x1b[15~\x1b[3~\x1b[<0;10;5M\x1bOPn\x1b[200~", ["n"]),
        (b"\x1b\x1b[A", ["escape", "up"]),
        (b"\x1bn", ["escape", "n"]),
        (b"\x0c\xc3", ["\x0c", "\xc3"]),
    ],
)
def test_a_key_is_its_character_or_its_name(sent, keys):
    assert pressed(sent) == (keys, b"")


@pytest.mark.parametrize("cut", [b"\x1b", b"\x1b[", b"\x1bO", b"\x1b[1;", b"\x1b[1;5"])
def test_a_key_that_came_in_two_is_kept_until_the_rest_of_it_comes(cut):
    assert pressed(b"n" + cut) == (["n"], cut)


# --- the terminal -----------------------------------------------------------------


@pytest.fixture
def pair():
    """A terminal of twenty cells by three, and the end of it where somebody would be."""
    there, here = os.openpty()
    termios.tcsetwinsize(here, (3, 20))
    yield there, here
    for one in (there, here):
        try:
            os.close(one)
        except OSError:
            pass  # a test hung up


def sent(there, last, found=b""):
    """What a terminal was sent, after what was `found` already, as far as the `last` of it,
    which takes a moment to come."""
    while not found.endswith(last.encode()) and select.select([there], [], [], 2.0)[0]:
        found += os.read(there, 4096)
    return found.decode()


def drawn(*lines, width=20):
    canvas = Canvas(width, len(lines), INK, PAPER)
    for y, line in enumerate(lines):
        canvas.put(0, y, line)
    return canvas


def test_only_the_lines_that_changed_are_sent(pair):
    there, here = pair
    screen = Screen(here, here, NO_COLOR)
    assert screen.size == (20, 3)
    # The first time there is no knowing what was there.
    everything = "".join(
        f"\x1b[{at};1H\x1b[0m{line:<20}" for at, line in enumerate(("uno", "dos", "tres"), 1)
    )
    screen.show(drawn("uno", "dos", "tres"))
    assert sent(there, everything) == f"\x1b[0m\x1b[2J{everything}"
    screen.show(drawn("uno", "dos", "tres"))
    screen.show(drawn("uno", "2", "tres"))
    second = f"\x1b[2;1H\x1b[0m{'2':<20}"
    assert sent(there, second) == second
    # Nor is there after something else has written on it, or with another number of lines.
    screen.forget()
    screen.show(drawn("uno", "dos", "tres"))
    assert sent(there, everything) == f"\x1b[0m\x1b[2J{everything}"
    screen.show(drawn("uno", "dos"))
    fewer = everything[: everything.index("\x1b[3;1H")]
    assert sent(there, fewer) == f"\x1b[0m\x1b[2J{fewer}"


def test_a_terminal_that_takes_a_little_at_a_time_gets_all_of_it(pair, monkeypatch):
    there, here = pair
    real = os.write
    monkeypatch.setattr(terminal.os, "write", lambda where, what: real(where, bytes(what[:7])))
    Screen(here, here, NO_COLOR).show(drawn("─" * 20))
    assert sent(there, "─" * 20) == f"\x1b[0m\x1b[2J\x1b[1;1H\x1b[0m{'─' * 20}"


def full(width=200, height=60):
    """More than a terminal that nobody reads takes: a canvas of characters of three bytes."""
    return drawn(*["─" * width] * height, width=width)


def test_a_terminal_that_takes_nothing_is_not_waited_for(pair):
    there, here = pair
    screen = Screen(here, here, NO_COLOR)
    assert screen.ready
    screen.show(full())
    # It returned, with some of it on the way, and the terminal as any program expects it.
    assert not screen.ready and os.get_blocking(here)
    assert screen.keys(0) == []
    # Once somebody reads again it gets the rest of that one, whole, and then the next.
    found = b""
    for next_one in (drawn("fin", *["─" * 200] * 59, width=200), None):
        while not screen.ready:
            found += os.read(there, 65536)
            assert screen.keys(0) == []
        if next_one is not None:
            screen.show(next_one)
    whole = "".join(f"\x1b[{at};1H\x1b[0m{'─' * 200}" for at in range(1, 61))
    last = f"\x1b[1;1H\x1b[0m{'fin':<200}"
    assert sent(there, last, found) == f"\x1b[0m\x1b[2J{whole}{last}"


def test_waiting_for_a_key_the_rest_is_sent_as_there_is_room(pair):
    there, here = pair
    screen, found = Screen(here, here, NO_COLOR), []
    screen.show(full())
    whole = "".join(f"\x1b[{at};1H\x1b[0m{'─' * 200}" for at in range(1, 61))
    last = "\x1b[60;1H\x1b[0m" + "─" * 200
    reader = threading.Thread(target=lambda: found.append(sent(there, last)))
    reader.start()
    while reader.is_alive():
        assert screen.keys(0.01) == []
    assert found == [f"\x1b[0m\x1b[2J{whole}"]


def test_a_key_is_waited_for_until_there_is_something_to_read_elsewhere(pair):
    there, here = pair
    reads, writes = os.pipe()
    with full_screen(here, here, NO_COLOR) as screen:
        assert screen.keys(0, reads) == []
        os.write(there, b"n")
        assert screen.keys(1.0, reads) == ["n"]
        os.close(writes)  # which wakes it at once
        began = time.monotonic()
        assert screen.keys(20.0, reads) == []
        assert time.monotonic() - began < 10.0
        os.write(there, b"p")
        assert select.select([here], [], [], 1.0)[0]
        assert screen.keys(1.0, reads) == ["p"]
    os.close(reads)


def test_a_terminal_that_does_not_know_its_size_is_taken_for_one_of_the_usual(pair):
    _, here = pair
    termios.tcsetwinsize(here, (0, 0))
    assert Screen(here, here, NO_COLOR).size == (80, 24)


def test_the_keys_are_read_as_they_come(pair):
    there, here = pair
    with full_screen(here, here, NO_COLOR) as screen:
        assert screen.keys(0) == []
        os.write(there, b"n\x1b[C ")
        assert screen.keys(1.0) == ["n", "right", "space"]


def test_the_escape_key_is_told_from_a_key_whose_code_came_in_two(pair, monkeypatch):
    there, here = pair
    with full_screen(here, here, NO_COLOR) as screen:
        os.write(there, b"n\x1b")
        assert screen.keys(1.0) == ["n", "escape"]
        real, rest = screen._read, [b"[", b"C"]

        def reads():
            sent = real()
            if rest:
                os.write(there, rest.pop(0))
            return sent

        monkeypatch.setattr(screen, "_read", reads)
        os.write(there, b"\x1b")
        assert screen.keys(1.0) == ["right"]


def test_the_terminal_is_given_back_as_it_was(pair):
    there, here = pair
    before = termios.tcgetattr(here)
    handler = signal.getsignal(signal.SIGTERM)
    with full_screen(here, here, NO_COLOR):
        during = termios.tcgetattr(here)
        # A key comes as it is pressed, and is not written over what is drawn.
        assert not during[3] & (termios.ICANON | termios.ECHO)
        # Ctrl+C is still Ctrl+C, and Ctrl+Z does not leave whoever pressed it with this.
        assert during[3] & termios.ISIG
        assert during[6][termios.VINTR] == before[6][termios.VINTR]
        assert during[6][termios.VSUSP] == b"\x00"
        # Nor does Ctrl+S have it stand still, with nothing to say why.
        assert before[0] & termios.IXON and not during[0] & termios.IXON
        os.write(there, b"n")
        assert select.select([here], [], [], 1.0)[0]  # it takes a moment to get there
    assert termios.tcgetattr(here) == before
    assert signal.getsignal(signal.SIGTERM) is handler
    assert sent(there, LEAVE) == ENTER + LEAVE
    # A key pressed on the way out is not typed at the prompt that comes next.
    os.write(there, b"\n")
    assert os.read(here, 10) == b"\n"


@pytest.fixture
def interrupted():
    """Ctrl+C as a terminal has it. What a script leaves in the background is started with it
    ignored, and that may be these tests."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


@pytest.mark.usefixtures("interrupted")
@pytest.mark.parametrize(
    ("ends", "how"),
    [
        (lambda: os.kill(os.getpid(), signal.SIGTERM), SystemExit),
        (lambda: os.kill(os.getpid(), signal.SIGHUP), SystemExit),
        (lambda: os.kill(os.getpid(), signal.SIGQUIT), SystemExit),  # Ctrl and the backslash
        (lambda: os.kill(os.getpid(), signal.SIGINT), KeyboardInterrupt),
        (lambda: 1 / 0, ZeroDivisionError),
    ],
)
def test_the_terminal_is_given_back_however_it_ends(pair, ends, how):
    there, here = pair
    before = termios.tcgetattr(here)
    with pytest.raises(how) as stopped, full_screen(here, here, NO_COLOR):
        ends()
        signal.sigtimedwait([], 1.0)  # a signal is seen to between one thing and the next
    if how is SystemExit:
        ended = {128 + one for one in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)}
        assert stopped.value.code in ended
    assert termios.tcgetattr(here) == before
    assert sent(there, LEAVE) == ENTER + LEAVE


@pytest.mark.usefixtures("interrupted")
def test_ctrl_c_pressed_twice_does_not_cut_the_way_out_short(pair, monkeypatch):
    there, here = pair
    before, writes = termios.tcgetattr(here), terminal._write

    def written(screen, text):
        if text == LEAVE:
            os.kill(os.getpid(), signal.SIGINT)
        writes(screen, text)

    monkeypatch.setattr(terminal, "_write", written)
    with pytest.raises(KeyboardInterrupt), full_screen(here, here, NO_COLOR):
        os.kill(os.getpid(), signal.SIGINT)
        signal.sigtimedwait([], 1.0)
    assert termios.tcgetattr(here) == before
    assert sent(there, LEAVE) == ENTER + LEAVE
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


@pytest.mark.parametrize(
    "asks",
    [
        lambda screen: screen.keys(1.0),
        lambda screen: screen.show(drawn("uno")),
        lambda screen: screen.size,
    ],
)
def test_a_terminal_that_is_gone_is_the_end_and_no_other_error(pair, asks):
    there, here = pair
    with pytest.raises(EOFError, match="the terminal is gone"):
        with full_screen(here, here, NO_COLOR) as screen:
            os.close(there)
            asks(screen)


def test_a_terminal_that_answers_with_an_error_is_gone_too(pair, monkeypatch):
    # What a program that its shell left behind gets.
    there, here = pair

    def reads(where, many):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(terminal.os, "read", reads)
    os.write(there, b"n\n")
    with pytest.raises(EOFError):
        Screen(here, here, NO_COLOR).keys(1.0)


# --- what is written meanwhile ----------------------------------------------------


def test_what_is_printed_is_kept_by_lines_each_of_them_once():
    told = Told()
    print("uno", "dos", file=told)
    print("tres\n\ncuatro", file=told, flush=True)
    print("a medias", end="", file=told)
    # From another thread, in the middle of a line of this one.
    other = threading.Thread(target=lambda: print("de otro", file=told))
    other.start()
    other.join()
    assert told.lines == ["uno dos", "tres", "cuatro", "de otro"]
    print(" y entera", file=told)
    print("tres", file=told)
    assert told.lines[4:] == ["a medias y entera"]


def test_what_others_write_on_the_terminal_comes_after_and_once(pair):
    there, here = pair
    with aside(here):
        os.write(here, b"ALSA: uno\nALSA: dos\n")
        started = os.dup(here)  # what a program started now has to write to
        os.write(started, b"ALSA: uno\nsin fin")
        assert not select.select([there], [], [], 0.05)[0]
    assert sent(there, "sin fin\r\n") == "ALSA: uno\r\nALSA: dos\r\nsin fin\r\n"
    # One that is still going writes where it was, and not on the terminal.
    assert os.lseek(started, 0, os.SEEK_CUR) == len("ALSA: uno\nALSA: dos\nALSA: uno\nsin fin")
    os.write(started, b"tarde\n")
    os.close(started)
    os.write(here, b"libre\n")
    assert sent(there, "libre\r\n") == "libre\r\n"


def test_what_does_not_go_to_the_terminal_is_left_where_it_goes():
    reads, writes = os.pipe()
    with aside(writes):
        os.write(writes, b"a un archivo")
        assert os.read(reads, 100) == b"a un archivo"
    for one in (reads, writes):
        os.close(one)


def test_nobody_is_told_of_it_on_a_terminal_that_is_gone(pair):
    there, here = pair
    with aside(here):
        os.write(here, b"ALSA: uno\n")
        os.close(there)
