"""How near the way the third Dolores outing went is drawn by its scans alone, set against its GPS.

    uv run python samples/dolores_gps/check_shape.py > samples/dolores_gps/dolores-gps-shape.txt

`--shape` draws a walk from which networks were heard and when. Here the GPS says afterwards how
far off each moment of it was drawn. It has no part in the drawing but one: a shape has no north
and no metres, so to be measured at all it is first laid over the GPS, turned, to scale and moved,
as near as it goes. The last table lays it by a few corners of the notebook, as `--corners` does,
and there the GPS has no part in it.

The constants of `enodia.shape` were chosen on this same walk. So the walk is cut into pieces, and
changed in the ways that another could be different, and the constants are moved, all of them at
once, to see how much of what comes out is theirs.
"""

import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import cache
from statistics import median

from check_gps import HALF, HERE, OUTING, Track
from check_off_the_map import table

from enodia import shape as shapes
from enodia.netlog import LogRecord, read_log
from enodia.reconcile import Waypoint, locate, read_notebook
from enodia.shape import ShapeError, placed, shape_of
from enodia.streets import distance_metres

MINUTES = (24, 20, 16, 12, 8)
EVERY_MIN = 4  # a piece of each length begins every so many minutes
FEW = (4, 5, 6, 8, 12)
DRAWS = 300  # of so many corners, taken at random
AGAIN = 4  # what is left out of it at random is not the same each time, and that matters
MOVED = {"by up to a fifth": 0.2, "by up to two fifths": 0.4}
MOVES = 10
CONSTANTS = (
    *("GRID_S", "PACE_S", "STILL_S", "FEW", "EVERYWHERE", "STEP", "AROUND", "ALIKE", "LATER"),
    *("PACE_OFF", "RETURN_OFF", "NEAREST", "RETURNS_PULL", "TURN_COSTS", "STRAIGHT"),
)
CHOSEN = {name: getattr(shapes, name) for name in (*CONSTANTS, "HIDDEN", "TOO_OFTEN")}


@dataclass(frozen=True)
class Step:
    """A scan of the walk as it is given to be drawn, and where the GPS was when it was taken."""

    scan: LogRecord
    place: tuple[float, float]
    walked: bool = True  # and not made up, while it stood somewhere


@cache
def outing():
    track = Track(HERE / "dolores-gps-track.jsonl")
    return [Step(one, track.at(one.time + HALF)) for one in read_log(OUTING) if one.is_scan]


def later(step, seconds):
    return replace(step, scan=replace(step.scan, time=step.scan.time + timedelta(seconds=seconds)))


def since(step):
    return (step.scan.time - outing()[0].scan.time).total_seconds()


# --- What is changed in it ----------------------------------------------------------


def piece(began_min, minutes):
    return [one for one in outing() if began_min <= since(one) / 60 < began_min + minutes]


def one_in(many, first):
    return outing()[first::many]


def of_the_networks(part, seed):
    """A quarter with fewer networks: the same ones of them left out of every scan."""
    rng, kept = random.Random(seed), {}
    thinned = []
    for step in outing():
        networks = [
            one for one in step.scan.networks if kept.setdefault(one.key, rng.random()) < part
        ]
        thinned.append(replace(step, scan=replace(step.scan, networks=networks)))
    return thinned


def with_stops(*stops):
    """Stood where it was at each of some minutes of it, for so many more, hearing it all again."""
    rng, walk = random.Random(2), outing()
    for at_min, minutes in sorted(stops, reverse=True):
        at = round(at_min * 60)
        near = [one for one in walk if abs(since(one) - at) <= 5]
        place = near[len(near) // 2].place
        stood = [
            Step(replace(rng.choice(near).scan, time=near[-1].scan.time), place, walked=False)
            for _ in range(minutes * 60)
        ]
        stood = [later(one, second) for second, one in enumerate(stood, 1)]
        walk = (
            [one for one in walk if since(one) <= at + 5]
            + stood
            + [later(one, minutes * 60) for one in walk if since(one) > at + 5]
        )
    return walk


def shut(at_min, minutes):
    """The laptop shut there for so long, with nothing heard at all."""
    return [later(one, minutes * 60 if since(one) > at_min * 60 else 0) for one in outing()]


def faster(from_min):
    """Twice as fast from there on, as if on a bicycle: every other scan of it, in half the time."""
    slow = [one for one in outing() if since(one) <= from_min * 60]
    fast = [one for one in outing() if since(one) > from_min * 60][::2]
    return slow + [later(one, (from_min * 60 - since(one)) / 2) for one in fast]


def gone_along(many):
    """With networks that are in every scan of it, as a phone's hotspot is, or those of a bus."""
    hotspot = outing()[0].scan.networks[0]
    along = [replace(hotspot, ssid=None, bssid=f"02:00:00:00:00:{one:02x}") for one in range(many)]
    return [
        replace(one, scan=replace(one.scan, networks=[*one.scan.networks, *along]))
        for one in outing()
    ]


CHANGED = {
    "one scan in five": [(one_in, 5, first) for first in (0, 2, 4)],
    "half of its networks": [(of_the_networks, 0.5, seed) for seed in range(AGAIN)],
    "a quarter of them": [(of_the_networks, 0.25, seed) for seed in range(AGAIN)],
    "a fifth of them": [(of_the_networks, 0.2, seed) for seed in range(AGAIN)],
    "stood 3 min, 3 times": [(with_stops, (5, 3), (12, 3), (21, 3))],
    "an hour before leaving": [(with_stops, (0, 60))],
    "shut for 40 min": [(shut, 11, 40)],
    "twice as fast from 14": [(faster, 14)],
    "6 networks go along": [(gone_along, 6)],
}


# --- How far off it is ---------------------------------------------------------------


def nine_in_ten(errors):
    return sorted(errors)[int(0.9 * len(errors))]


def moments(walk):
    """One in five of its scans, and none of what was made up."""
    return [one for one in walk if one.walked][::5]


def off_by(places, points, ground):
    """How far from where the GPS was at each of some moments the shape puts them."""
    return [
        distance_metres(*place, *ground.place(point))
        for place, point in zip(places, points, strict=True)
    ]


@dataclass(frozen=True)
class Drawn:
    """What came of drawing a walk, or would have, if it could be drawn at all."""

    knows: bool = False  # it says that it can tell
    returns_knew: bool = False  # and so do its returns, when they are hidden
    off_m: float | None = None
    ninth_m: float | None = None


def drawn(task):
    make, *how = task
    return drawn_from(make(*how))


def drawn_from(walk):
    scans, refused = [one.scan for one in walk], False
    try:
        shape = shape_of(scans)
    except ShapeError:
        # What it would have drawn with as few networks as that, had it been let.
        shapes.TOO_OFTEN, refused = 1.0, True
        try:
            shape = shape_of(scans)
        except ShapeError:
            return Drawn()
        finally:
            shapes.TOO_OFTEN = CHOSEN["TOO_OFTEN"]
    return measured(shape, walk, refused)


def over_the_gps(shape, walk):
    """The shape turned, to scale and moved until it is as near the GPS as it goes."""
    return placed(shape, [Waypoint(one.scan.time, "", *one.place) for one in moments(walk)])


def measured(shape, walk, refused=False):
    some = moments(walk)
    places, points = [one.place for one in some], [shape.at(one.scan.time) for one in some]
    errors = off_by(places, points, over_the_gps(shape, walk))
    knows = shape.holds and not refused
    return Drawn(knows, shape.holds, median(errors), nine_in_ten(errors))


def moved(task):
    """The whole walk again, with every constant moved at random, up or down, by no more than so."""
    most, seed = task
    rng = random.Random(seed)
    for name in CONSTANTS:
        setattr(shapes, name, CHOSEN[name] * rng.uniform(1 - most, 1 + most))
    shapes.HIDDEN = 2  # whether it knows is not asked here, and it is most of the work
    try:
        return drawn_from(outing())
    finally:
        for name, value in CHOSEN.items():
            setattr(shapes, name, value)


# --- Said ------------------------------------------------------------------------------


def between(errors):
    errors = [one for one in errors if one is not None]
    if len(errors) < 2:
        return f"{errors[0]:.0f} m" if errors else "-"
    return f"{min(errors):.0f} to {max(errors):.0f} m"


def at_worst(errors):
    """How far off the ones that it cannot tell are.

    There are several ways to lay one of those out, and which of them comes out goes by the
    last digit of a constant. The farthest of a few is about as far either way.
    """
    errors = [one for one in errors if one is not None]
    return f"up to {max(errors):.0f} m" if errors else "-"


def of_the_pieces(whole, found, out):
    lengths, rows = defaultdict(list), []
    lengths["all of it, 28 min"].append(whole)
    for (_, minutes), one in found:
        lengths[f"{minutes} min"].append(one)
    for name, some in lengths.items():
        some_drawn = [one for one in some if one.off_m is not None]
        knows = [one.off_m for one in some_drawn if one.knows]
        others = [one.off_m for one in some_drawn if not one.knows]
        row = (len(knows), between(knows), len(others), at_worst(others))
        rows.append((name, (len(some), *row, len(some) - len(some_drawn))))
    columns = ("pieces", "it can tell", "off by", "it cannot", "would be", "never back")
    table("The whole walk and pieces of it, by how long they are", columns, rows, out)


def of_the_changes(whole, found, out):
    ways, rows = defaultdict(list), []
    ways["as it was"].append(whole)
    for name, one in found:
        ways[name].append(one)
    for name, some in ways.items():
        knows = [one for one in some if one.knows]
        others = [one for one in some if not one.knows]
        off = (between([one.off_m for one in knows]), between([one.ninth_m for one in knows]))
        rows.append(
            (name, (len(knows), *off, len(others), at_worst([one.off_m for one in others])))
        )
    columns = ("it can tell", "off by", "nine in ten", "it cannot", "would be")
    table("The whole walk with something changed", columns, rows, out)
    few = [one for _, one in found if not one.knows]
    fooled = sum(one.returns_knew for one in few)
    print(
        f"\nIn {len(few)} of them it hears too few networks to say that it can tell. By the\n"
        f"returns that it hides, and nothing else, it would have said so in {fooled}.",
        file=out,
    )


def of_the_constants(found, out):
    rows = []
    for name in MOVED:
        errors = [one.off_m for which, one in found if which == name]
        rows.append((name, (len(errors), f"{median(errors):.0f} m", between(errors))))
    columns = ("times", "off by", "from the best to the worst")
    table(f"With its {len(CONSTANTS)} constants moved, all of them at once", columns, rows, out)


def of_the_corners(shape):
    """Laid by a few corners of the notebook, and those joined by straight lines for comparison."""
    crossings = [
        one
        for one in read_notebook(HERE / "dolores-gps-notebook.txt", date.min, shape.began.tzinfo)
        if shape.began <= one.time <= shape.ended
    ]
    some = moments(outing())[::4]
    places, points = [one.place for one in some], [shape.at(one.scan.time) for one in some]
    rng, rows = random.Random(5), []
    for many in FEW:
        offs, others, lines, refused = [], [], [], 0
        for _ in range(DRAWS):
            corners = sorted(rng.sample(crossings, many), key=lambda one: one.time)
            try:
                ground = placed(shape, corners)
            except ShapeError:
                refused += 1
                continue
            offs.append(median(off_by(places, points, ground)))
            others.append(median(one.missed_m for one in ground.corners))
            by_clock = [(one.place, locate(one.scan.time, corners)) for one in some]
            lines.append(
                median(
                    distance_metres(*place, *where.coordinates)
                    for place, where in by_clock
                    if where
                )
            )
        row = (f"{refused / DRAWS:.0%}", f"{median(offs):.0f} m", f"{nine_in_ten(offs):.0f} m")
        rows.append(
            (f"{many} corners", (*row, f"{median(others):.0f} m", f"{median(lines):.0f} m"))
        )
    return rows


def of_the_returns(back, out):
    """The times that it says that it was back, and how far that is from there by the GPS."""
    places = {one.scan.time: one.place for one in outing()}
    times = list(places)

    def where(moment):
        return places[min(times, key=lambda one: abs(one - moment))]

    apart = sorted(distance_metres(*where(one.now), *where(one.then)) for one in back)
    print(
        f"\nIt was back {len(back)} times by its scans. By the GPS half of those were within "
        f"{median(apart):.0f} m\nof where it had been, and the farthest were {apart[-2]:.0f} and "
        f"{apart[-1]:.0f} m away.",
        file=out,
    )


def report(out):
    pieces = [
        (began, minutes) for minutes in MINUTES for began in range(0, 29 - minutes, EVERY_MIN)
    ]
    changes = [(name, task) for name, tasks in CHANGED.items() for task in tasks]
    moves = [(name, (most, seed)) for name, most in MOVED.items() for seed in range(MOVES)]
    with ProcessPoolExecutor() as pool:
        cut = pool.map(drawn, [(piece, *one) for one in pieces])
        changed = pool.map(drawn, [task for _, task in changes])
        shaken = pool.map(moved, [task for _, task in moves])
        shape = shape_of([one.scan for one in outing()])
        whole, corners = measured(shape, outing()), of_the_corners(shape)
        print(
            "How far from the GPS the third outing is drawn by its scans alone, once it is laid\n"
            "over it as near as it goes. Half of its moments are within what each figure says.",
            file=out,
        )
        of_the_pieces(whole, list(zip(pieces, cut, strict=True)), out)
        of_the_changes(whole, list(zip((name for name, _ in changes), changed, strict=True)), out)
        of_the_constants(list(zip((name for name, _ in moves), shaken, strict=True)), out)
    of_the_returns(shape.returns, out)
    columns = ("not enough", "off by", "nine in ten", "by the others", "straight lines")
    table(f"Laid by a few of its corners, {DRAWS} times at random", columns, corners, out)


if __name__ == "__main__":
    report(sys.stdout)
