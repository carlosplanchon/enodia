"""The shape of a walk from its scans alone, on a made-up town where the way it went is known."""

import random
from bisect import bisect_right
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import cache
from itertools import pairwise
from math import dist, exp

import pytest
from conftest import no_room_past

from enodia import cli, shape
from enodia.draw import svg_shape
from enodia.netlog import LogRecord, NetworkLog, SeenNetwork
from enodia.reconcile import Waypoint
from enodia.shape import CORNERS, Return, ShapeError, format_shape, placed, shape_of
from enodia.streets import Street, StreetMap, distance_metres, place_at, write_streets

BEGAN = datetime(2026, 12, 5, 16, 58, tzinfo=timezone(timedelta(hours=-3)))
HOME = (-34.9, -56.2)
# Blocks of a hundred metres: along three streets, one after another, and then down the
# three that cross them, which is back at nine corners.
AROUND_TOWN = [
    *((0, 0), (200, 0), (200, 100), (0, 100), (0, 200), (200, 200)),
    *((260, 200), (260, 260), (160, 260), (160, -40), (90, -40), (90, 260), (30, 260), (30, -40)),
]
SPEED_MS = 2.0


def town(west=-70, size=400, every_m=13.0, seed=4):
    """An access point in every so many metres of it, each way, and as far as it is heard."""
    rng = random.Random(seed)
    spots = range(int(size // every_m))
    return [
        (
            west + (across + rng.random()) * every_m,
            west + (down + rng.random()) * every_m,
            rng.uniform(25, 60),
        )
        for across in spots
        for down in spots
    ]


class Going:
    """Where somebody is who goes from corner to corner, at one speed or at one for each leg."""

    def __init__(self, corners, speeds=None):
        self.corners = corners
        self.times = [0.0]
        for leg, (here, there) in enumerate(pairwise(corners)):
            speed = SPEED_MS if speeds is None else speeds[leg]
            self.times.append(self.times[-1] + dist(here, there) / speed)

    def at(self, second):
        leg = min(max(bisect_right(self.times, second), 1), len(self.corners) - 1)
        (x, y), (x2, y2) = self.corners[leg - 1 : leg + 1]
        share = (second - self.times[leg - 1]) / (self.times[leg] - self.times[leg - 1])
        return x + (x2 - x) * share, y + (y2 - y) * share


@cache
def heard(number):
    address = f"02:00:00:00:{number >> 8:02x}:{number & 255:02x}"
    return SeenNetwork(f"net{number}", address, "wpa2", 2412, -60, None)


def scans_of(going, points=None, every_s=3.0, seed=7):
    """What is heard along the way: an access point nearly always from close by, or not far off."""
    rng = random.Random(seed)
    points = town() if points is None else points
    found = []
    for index in range(int(going.times[-1] / every_s) + 1):
        x, y = going.at(index * every_s)
        networks = [
            heard(number)
            for number, (east, north, reach) in enumerate(points)
            if (off := dist((x, y), (east, north))) < 2.5 * reach
            and rng.random() < exp(-((off / reach) ** 2))
        ]
        when = BEGAN + timedelta(seconds=index * every_s)
        found.append(LogRecord("scan", when, networks=networks))
    return found


def seconds(record):
    return (record.time - BEGAN).total_seconds()


def crossing(going, second, name="Esquina"):
    lat, lon = place_at(HOME, *going.at(second))
    return Waypoint(BEGAN + timedelta(seconds=second), name, lat, lon)


def off_m(ground, found, going):
    """How far off each half minute of the walk is drawn, half of them at the most."""
    offs = []
    for second in range(0, int(going.times[-1]), 30):
        drawn = ground.place(found.at(BEGAN + timedelta(seconds=second)))
        offs.append(distance_metres(*drawn, *place_at(HOME, *going.at(second))))
    return sorted(offs)[len(offs) // 2]


def re_flowed(text):
    return " ".join(text.split())


@pytest.fixture(scope="module")
def going():
    return Going(AROUND_TOWN)


@pytest.fixture(scope="module")
def scans(going):
    return scans_of(going)


@pytest.fixture(scope="module")
def found(scans):
    return shape_of(scans)


@pytest.fixture(scope="module")
def crossings(going):
    """Where it began and every corner it turned at, as a notebook with coordinates has them."""
    return [crossing(going, second, f"C{one}") for one, second in enumerate(going.times[:-1])]


@pytest.fixture(scope="module")
def ground(found, crossings):
    return placed(found, crossings)


@pytest.fixture
def unasked(monkeypatch):
    """Without hiding any return, which is most of what it takes and is asked for on its own."""
    monkeypatch.setattr(shape, "_hidden", lambda returns, *_: tuple(returns))


# --- the shape --------------------------------------------------------------------


def test_the_way_a_walk_went_comes_out_of_what_it_heard(found, ground, going):
    assert found.holds
    assert off_m(ground, found, going) < 25
    # A reach is something of the town's, and nobody said how long it is.
    assert 40 < ground.reach_m < 100
    walked_m = found.walked[-1] * ground.reach_m
    assert walked_m == pytest.approx(SPEED_MS * going.times[-1], rel=0.15)
    assert found.scans == 342
    assert found.began == BEGAN
    assert found.ended == BEGAN + timedelta(seconds=1023)


def test_it_was_back_where_it_was_back(found, going, ground):
    # Within a reach of it, which is about as far as it can be heard to be.
    offs = []
    for one in found.returns:
        now, then = (going.at((moment - BEGAN).total_seconds()) for moment in (one.now, one.then))
        offs.append(dist(now, then) / ground.reach_m)
    assert len(offs) > 5
    assert sorted(offs)[len(offs) // 2] < 0.5
    assert max(offs) < 1.5


def test_a_long_walk_starts_from_some_of_its_points_and_ends_at_the_same_place(
    scans, crossings, going, unasked, monkeypatch
):
    monkeypatch.setattr(shape, "LANDMARKS", 20)
    found = shape_of(scans)
    assert len(found.points) > 40
    assert off_m(placed(found, crossings), found, going) < 25


def test_the_order_the_log_has_its_scans_in_does_not_matter(scans, found, unasked):
    shuffled = random.Random(1).sample(scans, len(scans))
    assert shape_of(shuffled).points == found.points


def test_what_goes_along_with_the_walk_says_nothing_of_where_it_is(scans, found, unasked):
    # A phone's hotspot, and a network with neither a name nor an address, which is
    # nobody's in particular and so not heard again anywhere.
    nobody = SeenNetwork("", None, "open", 2412, -60, None)
    along = [replace(one, networks=[*one.networks, heard(9000), nobody]) for one in scans]
    with_it = shape_of(along)
    assert with_it.points == found.points
    assert with_it.networks == found.networks + 1


def test_what_was_heard_for_most_of_the_time_and_not_of_the_way_says_where_it_is(
    scans, found, unasked
):
    # An hour at home before going out, with the networks of home and no others in it.
    home, rng = scans[:4], random.Random(3)
    sitting = [
        replace(rng.choice(home), time=BEGAN - timedelta(seconds=before))
        for before in range(3600, 0, -5)
    ]
    sat = shape_of([*sitting, *scans])
    assert len(sat.returns) >= len(found.returns)
    assert sat.along(BEGAN) < 2.0
    assert sat.walked[-1] - sat.along(BEGAN) == pytest.approx(found.walked[-1], abs=2.0)


def test_going_faster_for_a_while_is_going_as_far(unasked):
    # The second half of it twice as fast, as if on a bicycle.
    speeds = [SPEED_MS] * 7 + [2 * SPEED_MS] * 6
    faster = Going(AROUND_TOWN, speeds)
    found = shape_of(scans_of(faster))
    half = found.along(BEGAN + timedelta(seconds=faster.times[7]))
    slow_m = SPEED_MS * faster.times[7]
    fast_m = 2 * SPEED_MS * (faster.times[-1] - faster.times[7])
    assert half / found.walked[-1] == pytest.approx(slow_m / (slow_m + fast_m), abs=0.07)
    corners = [crossing(faster, second) for second in faster.times]
    assert off_m(placed(found, corners), found, faster) < 30


def test_standing_somewhere_is_not_going_anywhere(scans, found, going, unasked):
    # Five minutes at a corner, hearing what is heard from there, now one and now another.
    stop, rng = int(going.times[5]), random.Random(2)
    there = [one for one in scans if abs(seconds(one) - stop) <= 6]
    waiting = [
        replace(rng.choice(there), time=BEGAN + timedelta(seconds=stop + since))
        for since in range(0, 300, 2)
    ]
    after = [
        replace(one, time=one.time + timedelta(seconds=300)) for one in scans if seconds(one) > stop
    ]
    before = [one for one in scans if seconds(one) < stop]
    stood = shape_of([*before, *waiting, *after])
    began, ended = (BEGAN + timedelta(seconds=stop + since) for since in (30, 270))
    assert stood.along(ended) - stood.along(began) < 1.0
    assert stood.walked[-1] == pytest.approx(found.walked[-1], abs=2.0)


# --- when there is none ------------------------------------------------------------


@pytest.mark.parametrize("some", [[], [LogRecord("scan", BEGAN)], [LogRecord("scan", BEGAN)] * 2])
def test_without_a_walk_there_is_no_shape(some):
    with pytest.raises(ShapeError, match="there is no walk in it"):
        shape_of(some)


def test_a_walk_that_went_nowhere_has_no_shape(scans):
    still = [replace(one, networks=scans[0].networks) for one in scans[:100]]
    with pytest.raises(ShapeError, match="hardly changed"):
        shape_of(still)
    # Nor does one of a few seconds.
    with pytest.raises(ShapeError, match="hardly changed"):
        shape_of(scans[:3])


def test_with_hardly_any_networks_there_is_no_shape(going):
    # One in twenty of them: whatever two of its moments had in common would be the same one
    # or two, heard from half of the town, and it would seem to be back everywhere.
    with pytest.raises(ShapeError, match=r"for \d+% of it there were fewer than 5 networks"):
        shape_of(scans_of(going, town()[::20]))


def with_few(scans, part):
    """A minute in which each scan hears one network, over and over, for so much of the walk."""
    every_s = 60 / part
    return [
        replace(one, networks=one.networks[:1]) if seconds(one) % every_s < 60 else one
        for one in scans
    ]


def test_with_few_networks_for_a_quarter_of_the_way_it_looks_sure_of_what_it_is_not(scans, unasked):
    # On the third outing, with a fifth of its networks, the few returns that were left came
    # out right when they were hidden, and the rest of it was a hundred metres off.
    assert shape_of(with_few(scans, 0.2)).returns
    with pytest.raises(ShapeError, match=r"for 3\d% of it there were fewer than 5 networks"):
        shape_of(with_few(scans, 0.4))


def test_a_walk_that_never_came_back_has_no_shape():
    straight = Going([(0, 0), (250, 0), (250, 260)])
    with pytest.raises(ShapeError, match="never back anywhere"):
        shape_of(scans_of(straight))


def test_a_walk_that_was_back_only_once_does_not_know_where_it_turned():
    # Round a few blocks and back to the first of them, hearing nothing of where it had
    # been until the very end: it could have been round anything as long.
    round_it = Going([(0, 0), (260, 0), (260, 260), (0, 260), (0, 0), (40, 0)])
    found = shape_of(scans_of(round_it))
    assert len(found.returns) == 1
    assert found.missed_by > 1.0
    assert not found.holds
    said = re_flowed(format_shape(found))
    assert "It was back somewhere it had been 1 time: " in said
    assert "It was hidden, to see how far off the rest of the walk would put it" in said
    assert "so where it turned cannot be told, and no shape is drawn" in said
    assert "--corners" not in said


# --- silences ------------------------------------------------------------------------


def shut(scans, at_s, for_s, missing_s=0):
    """The laptop shut at some point of a walk, and what was left of it when it was opened."""
    later = timedelta(seconds=for_s)
    before = [one for one in scans if seconds(one) <= at_s]
    after = [one for one in scans if seconds(one) > at_s + missing_s]
    return before + [replace(one, time=one.time + later) for one in after]


def test_a_laptop_shut_and_opened_at_one_place_went_nowhere(scans, found, unasked):
    opened = shape_of(shut(scans, at_s=400, for_s=2400))
    began, ended = (BEGAN + timedelta(seconds=one) for one in (430, 2770))
    assert opened.along(ended) - opened.along(began) == pytest.approx(0.0, abs=0.5)
    assert opened.walked[-1] == pytest.approx(found.walked[-1], abs=2.0)


def test_what_nobody_heard_for_a_while_is_taken_to_be_as_fast_as_the_rest(scans, found, unasked):
    # Under three minutes of it, which is as far as that can be trusted.
    missing = [one for one in scans if not 400 < seconds(one) < 570]
    assert shape_of(missing).walked[-1] == pytest.approx(found.walked[-1], rel=0.15)


def test_a_long_silence_that_ends_somewhere_else_is_said_and_not_drawn(scans):
    with pytest.raises(ShapeError, match=r"nothing was heard for \d+ min, \d+ min into it"):
        shape_of(shut(scans, at_s=400, for_s=2400, missing_s=200))
    # And one it began with, as with the Wi-Fi off, has nothing before it to compare with.
    deaf = [replace(one, networks=[]) if seconds(one) < 400 else one for one in scans]
    with pytest.raises(ShapeError, match="nothing was heard for 7 min, 0 s into it"):
        shape_of(deaf)


# --- what is held -----------------------------------------------------------------------


def test_a_part_of_it_with_no_return_near_is_not_held(unasked):
    # As it was, and on out of there along a street that it is not on again.
    out = Going([*AROUND_TOWN, (-270, -40)])
    found = shape_of(scans_of(out, town(west=-300, size=640)))
    assert found.held[len(found.held) // 2]
    assert not any(found.held[-4:])


def test_a_return_that_came_out_in_two_places_holds_neither(found):
    # As two corners that hear alike do, when all of the rest has them a block apart.
    link = found.returns[0].links[0]
    apart = list(found.points)
    x, y = apart[link.now]
    apart[link.now] = (x + 5, y)
    alone = replace(
        found, points=tuple(apart), returns=(Return(BEGAN, BEGAN, (link,), missed_by=0.0),)
    )
    assert not any(alone.held)
    assert any(replace(alone, points=found.points).held)


# --- on the ground -----------------------------------------------------------------------


def test_the_corners_say_whether_it_is_in_a_mirror(found, crossings, ground):
    # The same town seen in one: its corners are east where they were west.
    lon = HOME[1]
    other = [replace(one, lon=2 * lon - one.lon) for one in crossings]
    mirrored = placed(found, other)
    assert mirrored.mirrored != ground.mirrored
    assert mirrored.reach_m == pytest.approx(ground.reach_m, rel=0.01)
    here, there = ground.place(found.points[9]), mirrored.place(found.points[9])
    assert there == pytest.approx((here[0], 2 * lon - here[1]), abs=1e-5)


def test_each_corner_is_looked_for_by_the_others(found, crossings, ground):
    assert [one.name for one in ground.corners] == [one.name for one in crossings]
    assert max(one.missed_m for one in ground.corners) < 80
    # One that was written down in the wrong place is the one the others do not find.
    wrong = list(crossings)
    lat, lon = place_at(HOME, 500, 500)
    wrong[4] = replace(wrong[4], lat=lat, lon=lon)
    missed = {one.name: one.missed_m for one in placed(found, wrong).corners}
    assert max(missed, key=missed.get) == "C4"
    assert missed["C4"] > 300


def test_it_takes_a_few_corners_and_not_all_along_one_street(found, going, crossings):
    with pytest.raises(ShapeError, match=f"takes {CORNERS} crossings.*it has 3"):
        placed(found, crossings[:3])
    # Those without coordinates, or from before the walk or after it, are none.
    bare = [replace(one, lat=None) for one in crossings[3:]]
    after = [replace(one, time=one.time + timedelta(days=1)) for one in crossings[3:]]
    with pytest.raises(ShapeError, match="it has 3"):
        placed(found, [*crossings[:3], *bare, *after])
    along = [crossing(going, second) for second in (0, 30, 60, 90)]
    with pytest.raises(ShapeError, match="too near a line"):
        placed(found, along)
    # Nor is it any use to have been at one of them four times.
    with pytest.raises(ShapeError, match="too near a line, or to each other"):
        placed(found, [crossings[0]] * 4)


# --- said and drawn -----------------------------------------------------------------------


def test_the_report_says_where_it_was_back_and_whether_the_rest_knew(found, ground):
    said = format_shape(found)
    assert said.startswith("17 min of walk, from 342 scans and ")
    first = found.returns[0]
    assert f"\n  {first.now:%H:%M:%S}, where it was at {first.then:%H:%M:%S} (" in said
    assert "\nThey were hidden one at a time" in said
    assert "so its shape can be told. " in said
    assert "It has no north and no metres, and may be in a mirror. With --corners, 4" in said
    placed_said = format_shape(found, ground)
    assert "no north" not in placed_said
    assert f"It was put on the ground by {len(ground.corners)} crossings." in placed_said
    assert f"\n  16:58:00 C0: {ground.corners[0].missed_m:.0f} m\n" in placed_said
    assert re_flowed(placed_said).endswith(" km long.")
    assert max(map(len, placed_said.splitlines())) <= 90


def test_of_many_returns_only_some_are_hidden(scans, monkeypatch):
    monkeypatch.setattr(shape, "HIDDEN", 3)
    found = shape_of(scans)
    asked = [one.missed_by is not None for one in found.returns]
    assert sum(asked) == 3
    assert asked[0]
    assert asked[-1]
    assert "\n3 were hidden one at a time" in format_shape(found)


def test_a_shape_that_is_nowhere_is_drawn_with_no_metres_and_no_streets(found):
    street = StreetMap((Street("Rivera", (HOME, (HOME[0], HOME[1] + 0.002))),))
    drawn = svg_shape(found, streets=street)
    assert "no north, no metres, and maybe in a mirror" in drawn
    assert "a minute at its usual pace" in drawn
    assert "OpenStreetMap" not in drawn
    assert "Rivera" not in drawn
    assert not [line for line in drawn.splitlines() if line.endswith(" m</text>")]
    for words in ("start 16:58", ">17:00<", ">17:15<", "end 17:15"):
        assert words in drawn
    assert drawn.count('class="back"') == len(found.returns)


def test_what_is_a_guess_is_dotted_and_what_is_held_is_not(found):
    drawn = svg_shape(found).splitlines()
    held = [line for line in drawn if 'class="held"' in line]
    guess = [line for line in drawn if 'class="guess"' in line]
    assert held
    assert guess
    assert not any("dasharray" in line for line in held)
    assert all("dasharray" in line for line in guess)


def test_a_placed_shape_is_drawn_on_the_streets_with_its_corners(found, ground):
    street = StreetMap((Street("Rivera", (HOME, (HOME[0], HOME[1] + 0.002))),))
    drawn = svg_shape(found, ground, street)
    assert "no north" not in drawn
    assert "a minute" not in drawn
    assert " m</text>" in drawn
    assert "Rivera" in drawn
    assert "OpenStreetMap contributors" in drawn
    assert ">C12</text>" in drawn
    without = svg_shape(found, ground)
    assert "OpenStreetMap" not in without
    # Nor when the file has none, or a crossing's name could end the drawing.
    odd = replace(ground, corners=(ground.corners[0]._replace(name="<b>&"),))
    nameless = svg_shape(found, odd, StreetMap())
    assert "OpenStreetMap" not in nameless
    assert "&lt;b&gt;&amp;" in nameless


# --- going downhill --------------------------------------------------------------------


def test_the_lowest_of_a_valley_is_at_the_bottom_of_it():
    def valley(at):
        return sum((one - 3.0) ** 2 * (2 + index) for index, one in enumerate(at)), [
            2 * (one - 3.0) * (2 + index) for index, one in enumerate(at)
        ]

    assert shape._lowest(valley, [9.0, -4.0, 0.5]) == pytest.approx([3.0] * 3, abs=1e-3)
    # From the bottom there is nowhere to go.
    assert shape._lowest(valley, [3.0] * 3) == [3.0] * 3


def test_a_slope_that_leads_nowhere_lower_is_left_where_it_is():
    assert shape._lowest(lambda at: (at[0], [-1.0]), [5.0]) == [5.0]


# --- the command ------------------------------------------------------------------------


def written(path, scans, going):
    """A walk as a log, with the button pressed once, at the fifth corner."""
    log = NetworkLog(path)
    pressed = BEGAN + timedelta(seconds=round(going.times[4]))
    for one in (*scans, LogRecord("mark", pressed, number=1)):
        log.write(replace(one, outing="o1"))
    return path


@pytest.fixture(scope="module")
def walk_log(scans, going, tmp_path_factory):
    """A log with the start of the walk, for when its shape is known already."""
    return written(tmp_path_factory.mktemp("walk") / "paseo.jsonl", scans[:3], going)


@pytest.fixture
def known(found, monkeypatch):
    """The shape worked out once for all of them, whatever the log."""
    monkeypatch.setattr(cli, "shape_of", lambda _: found)


def notebook(path, crossings, timed=True):
    lines = [f"{one.time:%H:%M:%S} {one.name} @ {one.lat:.6f}, {one.lon:.6f}" for one in crossings]
    if not timed:
        lines[4] = lines[4].split(" ", 1)[1]  # the fifth, whose time is the button's
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_the_command_says_where_it_was_back_and_draws_it(scans, going, tmp_path, capsys):
    log, plan = written(tmp_path / "paseo.jsonl", scans, going), tmp_path / "forma.svg"
    assert cli.main(["--shape", str(log), "--svg", str(plan)]) == 0
    said = capsys.readouterr().out
    assert "It was back somewhere it had been" in said
    assert said.endswith(f"\nShape drawn into {plan}\n")
    assert "no north" in plan.read_text(encoding="utf-8")
    # A drawing that could not all be written leaves the one from before, whole.
    whole = plan.read_bytes()
    with no_room_past(100):
        assert cli.main(["--shape", str(log), "--svg", str(plan)]) == 1
    assert "error:" in capsys.readouterr().err
    assert plan.read_bytes() == whole and len(whole) > 100
    assert sorted(one.name for one in tmp_path.iterdir()) == ["forma.svg", "paseo.jsonl"]


@pytest.mark.parametrize("timed", [True, False])
def test_the_command_puts_it_on_the_ground_by_a_notebook(
    timed, walk_log, crossings, known, tmp_path, capsys
):
    corners = notebook(tmp_path / "libreta.txt", crossings, timed)
    streets, plan = tmp_path / "calles.jsonl", tmp_path / "forma.svg"
    write_streets(streets, StreetMap((Street("Rivera", (HOME, (HOME[0], HOME[1] + 0.002))),)))
    asked = ["--shape", str(walk_log), "--corners", str(corners)]
    assert cli.main([*asked, "--streets", str(streets), "--svg", str(plan)]) == 0
    assert "It was put on the ground by 13 crossings." in capsys.readouterr().out
    assert "Rivera" in plan.read_text(encoding="utf-8")
    # And with nothing to draw it into, it is only said.
    assert cli.main(asked) == 0
    assert "Shape drawn" not in capsys.readouterr().out


def test_the_command_says_which_file_has_no_answer_in_it(
    walk_log, crossings, known, tmp_path, capsys, monkeypatch
):
    few = notebook(tmp_path / "libreta.txt", crossings[:3])
    assert cli.main(["--shape", str(walk_log), "--corners", str(few)]) == 1
    assert f"error: {few}: it takes 4 crossings" in capsys.readouterr().err
    monkeypatch.setattr(cli, "shape_of", shape_of)
    assert cli.main(["--shape", str(walk_log), "--outing", "otra"]) == 1
    assert f"error: {walk_log}: there is no walk in it" in capsys.readouterr().err


def test_a_shape_that_does_not_hold_is_not_drawn(
    walk_log, crossings, found, tmp_path, capsys, monkeypatch
):
    lost = replace(found, returns=tuple(replace(one, missed_by=9.0) for one in found.returns))
    monkeypatch.setattr(cli, "shape_of", lambda _: lost)
    plan = tmp_path / "forma.svg"
    corners = notebook(tmp_path / "libreta.txt", crossings)
    asked = ["--shape", str(walk_log), "--corners", str(corners), "--svg", str(plan)]
    assert cli.main(asked) == 1
    assert "no shape is drawn" in re_flowed(capsys.readouterr().out)
    assert not plan.exists()


@pytest.mark.parametrize("missing", ["log", "corners", "streets", "svg"])
def test_a_file_that_is_not_there_is_an_error(
    missing, walk_log, crossings, known, tmp_path, capsys
):
    streets = tmp_path / "calles.jsonl"
    write_streets(streets, StreetMap())
    files = {
        "log": walk_log,
        "corners": notebook(tmp_path / "libreta.txt", crossings),
        "streets": streets,
        "svg": tmp_path / "forma.svg",
        missing: tmp_path / "nada" / "aca",
    }
    asked = ["--shape", str(files["log"])]
    for flag in ("corners", "streets", "svg"):
        asked += [f"--{flag}", str(files[flag])]
    assert cli.main(asked) == 1
    said = capsys.readouterr().err
    assert said.startswith("error: ")
    assert str(files[missing]) in said


@pytest.mark.parametrize(
    ("flags", "says"),
    [
        (["--corners", "n.txt"], "--corners: only meaningful together with --shape"),
        (
            ["--shape", "a.jsonl", "--streets", "s.jsonl"],
            "--streets: only meaningful together with",
        ),
        (
            ["--shape", "a.jsonl", "--svg", "p.svg", "--svg-names"],
            "--svg-names: not meaningful with --shape, which draws no networks",
        ),
        (["--svg", "p.svg"], "--svg: only meaningful together with --reconcile or --shape"),
        (["--shape", "a.jsonl", "--check-map"], "each of these is a command of its own"),
        (["--shape", "a.jsonl", "--csv", "a.csv"], "only meaningful together with --reconcile"),
    ],
)
def test_what_does_not_go_with_it_is_an_error(flags, says, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--voice", "none", "--button", "off", *flags])
    assert stopped.value.code == 2
    assert says in capsys.readouterr().err
