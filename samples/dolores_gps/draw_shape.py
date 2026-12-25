"""The third Dolores outing as its scans alone draw it, over the way its GPS says that it went.

    uv run python samples/dolores_gps/draw_shape.py > samples/dolores_gps/dolores-gps-shape.svg

The picture of the README. The blue line is what `--shape` makes of which networks were heard and
when, and the GPS has no part in it. A shape has no north and no metres, so once it is made it is
laid over the red line as near as it goes, the way `check_shape.py` does to say how far off it is.
"""

import sys
from math import cos, radians

from check_gps import HERE
from check_shape import outing, over_the_gps

from enodia.draw import (
    CROSSING,
    GPS,
    LAND,
    PAPER,
    ROUTE,
    Frame,
    _attribution,
    _background,
    _beside,
    _legend_words,
    _path,
    _scale_bar,
)
from enodia.shape import shape_of
from enodia.streets import read_streets

WIDTH = 800.0  # about what a page shows it at, so that the names can be read
MARGIN = 20.0
STRIP = 36.0  # for what each line is
AIR_M = 55.0  # around the GPS, and enough for a shape that is off by less
RED = f'fill="none" stroke="{GPS}" stroke-width="2.5"'
BLUE = f'fill="none" stroke="{ROUTE}" stroke-width="3.5"'
RING = f'r="4" fill="{PAPER}" stroke="{ROUTE}" stroke-width="2"'
TIE = f'stroke="{ROUTE}" stroke-width="1.5" stroke-dasharray="4 3"'
ROUND = 'stroke-linecap="round" stroke-linejoin="round"'


def around(places):
    """A window with the GPS in it. The shape is left out of what it goes by: it is what moves."""
    lats, lons = zip(*places, strict=True)
    air = AIR_M / 111_320
    squeeze = cos(radians(sum(lats) / len(lats)))
    south, north = min(lats) - air, max(lats) + air
    west, east = min(lons) - air / squeeze, max(lons) + air / squeeze
    tall = (north - south) / ((east - west) * squeeze)
    return Frame(south, west, north, east, WIDTH, (WIDTH - 2 * MARGIN) * tall + 2 * MARGIN, MARGIN)


def legend():
    """What each line is, in a strip of its own above the map, where it hides no street."""
    y = STRIP / 2
    out = [f'<rect width="100%" height="{STRIP:.0f}" fill="{PAPER}"/>']
    lines = (
        (20.0, BLUE, "from its Wi-Fi scans alone"),
        (232.0, RED, "from a phone's GPS, to compare"),
    )
    for left, line, words in lines:
        out.append(f'<path d="M{left:.1f},{y:.1f} L{left + 28:.1f},{y:.1f}" {line} {ROUND}/>')
        out.append(_legend_words(left, y, words))
    left = 476.0
    out += tie(left + 3, y, left + 25, y)
    out.append(_legend_words(left, y, "the same place, by what it heard: a loop closure"))
    return out


def named(x, y, words):
    """The name of a line beside a point of it, on a halo, as the hours are."""
    where = f'x="{x:.1f}" y="{y:.1f}" font-size="12" text-anchor="middle"'
    return [
        f'<text {where} fill="none" stroke="{PAPER}" stroke-width="3">{words}</text>',
        f'<text {where} fill="{CROSSING}">{words}</text>',
    ]


def tie(x, y, x2, y2):
    return [
        f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" {TIE}/>',
        f'<circle cx="{x:.1f}" cy="{y:.1f}" {RING}/>',
        f'<circle cx="{x2:.1f}" cy="{y2:.1f}" {RING}/>',
    ]


def report(out):
    walk = outing()
    shape = shape_of([one.scan for one in walk])
    ground = over_the_gps(shape, walk)
    track = [one.place for one in walk]
    points = [ground.place(point) for point in shape.points]
    frame = around(track)
    height = frame.height + STRIP

    def where(when):
        lat, lon = ground.place(shape.at(when))
        return frame.x(lon), frame.y(lat)

    drawn = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {frame.width:.0f} '
            f'{height:.0f}" width="{frame.width:.0f}" height="{height:.0f}">'
        ),
        f'<rect width="100%" height="100%" fill="{LAND}"/>',
        f'<g transform="translate(0 {STRIP:.0f})">',
        *_background(frame, read_streets(HERE.parent / "dolores" / "dolores-streets.jsonl")),
        f'<path d="{_path(frame, track)}" {RED} {ROUND}/>',
        f'<path d="{_path(frame, points)}" {BLUE} {ROUND}/>',
    ]
    for one in shape.returns:
        drawn += tie(*where(one.now), *where(one.then))
    for when, words in ((shape.began, "start"), (shape.ended, "end")):
        x, y = where(when)
        drawn.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{CROSSING}"/>')
        drawn += _beside(x, y, f"{words} {when:%H:%M}")
    # Where they are farthest west they are well apart, with nothing else around.
    lat, lon = min(track, key=lambda place: place[1])
    drawn += named(frame.x(lon), frame.y(lat) - 12, "GPS")
    lat, lon = min(points, key=lambda place: place[1])
    drawn += named(frame.x(lon), frame.y(lat) + 20, "Wi-Fi alone")
    drawn += [*_scale_bar(frame), _attribution(frame), "</g>", *legend(), "</svg>"]
    print("\n".join(drawn), file=out)


if __name__ == "__main__":
    report(sys.stdout)
