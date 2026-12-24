"""Tests for drawing the walk as a plan."""

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from enodia.draw import (
    BLOCK,
    DARK_FINGERPRINT,
    DARK_PAPER,
    DARK_ROAD,
    DARK_RULES,
    FINGERPRINT,
    HERE,
    LAND,
    LOST,
    ROAD,
    STATES,
    STREET,
    UNSURE,
    WATER,
    Frame,
    live_map,
    svg_map,
)
from enodia.fingerprint import Band, Fingerprint, Location, Place
from enodia.netlog import LogRecord, SeenNetwork
from enodia.reconcile import Estimate, PlacedNetwork, PlacedScan, Position, Reconciliation, Waypoint
from enodia.streets import Street, StreetMap, distance_metres

TZ = timezone(timedelta(hours=-3))
CORNERS = ((-34.9060, -56.1900), (-34.9060, -56.1888))


def wp(minute, name, place):
    return Waypoint(datetime(2026, 9, 5, 17, minute, tzinfo=TZ), name, place[0], place[1])


def walked(networks=(), streets=None, crossings=CORNERS, scans=3):
    """A reconciliation of a straight block, ready to draw."""
    points = [wp(minute * 2, f"C{minute}", place) for minute, place in enumerate(crossings)]
    placed = [
        PlacedScan(LogRecord("scan"), Position(points[0], points[1], step / max(scans - 1, 1)))
        for step in range(scans)
    ]
    return Reconciliation(points, [], placed, 0, 0, list(networks), streets)


def network(name, place, spread=5.0, plain=40.0, security="wpa2"):
    seen = SeenNetwork(name, "aa:bb:cc:dd:ee:01", security, 2412, -50, None)
    when = datetime(2026, 9, 5, 17, 1, tzinfo=TZ)
    return PlacedNetwork(
        seen,
        Position(wp(0, "C0", CORNERS[0]), wp(2, "C1", CORNERS[1]), 0.5),
        3,
        when,
        when,
        when,
        estimate=Estimate(place[0], place[1], spread, 3, plain),
    )


# --- the frame ----------------------------------------------------------------


def test_the_frame_holds_everything_it_was_built_around():
    frame = Frame.around(CORNERS)
    assert all(frame.holds(place) for place in CORNERS)
    assert not frame.holds((-34.95, -56.30))


def test_the_frame_puts_north_at_the_top_and_east_at_the_right():
    frame = Frame.around(CORNERS)
    assert frame.y(frame.north) < frame.y(frame.south)
    assert frame.x(frame.west) < frame.x(frame.east)
    assert frame.margin <= frame.x(frame.west) <= frame.width - frame.margin


def test_a_frame_around_one_place_does_not_divide_by_zero():
    frame = Frame.around([CORNERS[0], CORNERS[0]])
    assert frame.x(CORNERS[0][1]) > 0 and frame.y(CORNERS[0][0]) > 0
    assert 0 < frame.squeeze <= 1


def test_longitude_is_squeezed_so_the_streets_meet_at_the_angles_they_do():
    # A degree of longitude at 35 south is about 82% of a degree of latitude.
    frame = Frame.around([(-34.906, -56.19), (-34.905, -56.189)])
    assert frame.squeeze == pytest.approx(0.82, abs=0.02)


# --- the picture --------------------------------------------------------------


def test_a_walk_with_no_coordinates_is_not_a_picture():
    bare = Reconciliation([], [], [], 0, 0, [])
    assert svg_map(bare) is None


def test_the_plan_carries_the_crossings_the_route_and_a_scale_bar():
    picture = svg_map(walked())
    assert picture is not None
    assert picture.startswith("<svg xmlns=") and picture.endswith("</svg>")
    assert 'viewBox="0 0 1200' in picture
    assert ">C0<" in picture and ">C1<" in picture  # the crossings, labelled
    assert " m</text>" in picture  # the scale bar
    assert picture.count("<path") == 1  # the route, with no streets to draw


def test_the_streets_and_the_blocks_are_drawn_when_there_are_any():
    streets = StreetMap(
        (Street("Rivera", CORNERS),),
        ((CORNERS[0], (-34.9058, -56.1900), (-34.9058, -56.1895), CORNERS[0]),),
    )
    plain = svg_map(walked())
    drawn = svg_map(walked(streets=streets))
    assert plain is not None and drawn is not None
    assert drawn.count("<path") > plain.count("<path")
    assert f'fill="{BLOCK}"' in drawn  # the block, filled in


def luminance(colour):
    """How light an sRGB colour is, as the contrast between two is measured."""
    channels = [int(colour[at : at + 2], 16) / 255 for at in (1, 3, 5)]
    linear = [one / 12.92 if one <= 0.04045 else ((one + 0.055) / 1.055) ** 2.4 for one in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(one, other):
    lighter, darker = sorted((luminance(one), luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_the_streets_stand_out_from_the_ground_and_the_buildings_from_it_too():
    # Drawn on the paper itself, the streets were white on nearly white, 1.03
    # to one, and only their thin edges showed where they ran.
    assert contrast(ROAD, LAND) >= 1.15 and contrast(STREET, LAND) >= 1.15
    assert contrast(LAND, BLOCK) >= 1.15
    assert contrast(DARK_ROAD, DARK_PAPER) >= 1.15  # as the dark theme already had it


def test_geometry_outside_the_frame_is_left_out_of_the_file():
    far = StreetMap(
        (Street("Lejos", ((-34.95, -56.30), (-34.96, -56.31))),),
        (((-34.95, -56.30), (-34.951, -56.30), (-34.951, -56.301), (-34.95, -56.30)),),
    )
    picture = svg_map(walked(streets=far))
    assert picture is not None and picture.count("<path") == 1  # the route alone


def test_a_street_map_handed_in_beats_the_one_the_reconciliation_carries():
    mine = StreetMap((Street("Rivera", CORNERS),))
    assert svg_map(walked(streets=None), mine) is not None
    assert "<path" in (svg_map(walked(streets=None), mine) or "")


def test_a_pinned_network_is_a_dot_and_a_loose_one_is_a_ring():
    middle = (-34.9060, -56.1894)
    pinned = svg_map(walked([network("Casa", middle, spread=5.0, plain=40.0)]))
    loose = svg_map(walked([network("Lejos", middle, spread=35.0, plain=40.0)]))
    assert pinned is not None and loose is not None
    assert "stroke-dasharray" not in pinned and '#b8442a"/>' in pinned
    assert "stroke-dasharray" in loose  # the ring, with no dot in the middle
    assert "only heard from around there" in loose


def test_the_names_of_the_pinned_networks_are_written_only_when_asked():
    # Small type beside the dot, in the dot's colour. A ring gets no name,
    # since it marks where a network was heard from and not where it is, and
    # a hidden network has none to write. Markup in a name cannot break the
    # file, and neither can a control character, which XML refuses outright.
    middle = (-34.9060, -56.1894)
    drawn = [
        network("Casa", middle),
        network("<b>&", (-34.9060, -56.1896)),
        network("", (-34.9060, -56.1892)),
        network("Lejos", (-34.9060, -56.1890), spread=35.0, plain=40.0),
        network("Libre\x01Bar", (-34.9060, -56.1898), security="open"),
    ]
    quiet = svg_map(walked(drawn))
    assert quiet is not None and 'font-size="6"' not in quiet
    named = svg_map(walked(drawn), names=True)
    assert named is not None and named.count('font-size="6"') == 3
    assert '#b8442a">Casa</text>' in named
    assert "&lt;b&gt;&amp;</text>" in named
    assert '#1f7a4d">Libre Bar</text>' in named
    assert "Lejos" not in named


def test_an_open_network_is_drawn_apart_from_the_rest():
    middle = (-34.9060, -56.1894)
    picture = svg_map(walked([network("Libre", middle, security="open")]))
    assert picture is not None and "#1f7a4d" in picture


def test_a_network_that_was_never_placed_or_fell_outside_is_not_drawn():
    nowhere = network("Fuera", (-34.95, -56.30))
    unplaced = PlacedNetwork(
        nowhere.network,
        nowhere.position,
        1,
        nowhere.first_seen,
        nowhere.first_seen,
        nowhere.first_seen,
    )
    picture = svg_map(walked([nowhere, unplaced]))
    assert picture is not None and "stroke-dasharray" not in picture


def test_a_walk_of_one_scan_still_draws_its_crossings():
    picture = svg_map(walked(scans=1))
    assert picture is not None and ">C0<" in picture and picture.count("<path") == 0


def test_a_crossing_name_with_markup_in_it_cannot_break_the_file():
    points = [wp(0, "A & <b>B</b>", CORNERS[0]), wp(2, "C1", CORNERS[1])]
    picture = svg_map(Reconciliation(points, [], [], 0, 0, []))
    assert picture is not None
    assert "&amp; &lt;b&gt;" in picture and "<b>" not in picture


def test_a_frame_with_no_width_at_all_has_no_scale_bar_to_draw():
    flat = Frame(-34.9, -56.19, -34.9, -56.19, 100.0, 100.0, 10.0)
    from enodia.draw import _scale_bar

    assert _scale_bar(flat) == []


def test_a_crossing_outside_the_frame_is_not_labelled():
    # The frame is built from the placed scans, so a crossing far off the walk
    # can fall outside it: better left out than drawn on the edge.
    points = [wp(0, "Cerca", CORNERS[0]), wp(2, "Lejos", (-34.80, -56.05))]
    placed = [PlacedScan(LogRecord("scan"), Position(points[0], points[0], 0.0))]
    small = Frame.around([CORNERS[0], CORNERS[1]])
    assert not small.holds((-34.80, -56.05))
    picture = svg_map(Reconciliation(points, [], placed, 0, 0, []))
    assert picture is not None and ">Cerca<" in picture


def test_a_crossing_without_coordinates_is_simply_not_drawn():
    points = [
        wp(0, "Cerca", CORNERS[0]),
        Waypoint(datetime(2026, 9, 5, 17, 2, tzinfo=TZ), "Sin lugar"),
        wp(4, "Otra", CORNERS[1]),
    ]
    picture = svg_map(Reconciliation(points, [], [], 0, 0, []))
    assert picture is not None
    assert ">Cerca<" in picture and ">Sin lugar<" not in picture


# --- the neighbourhood --------------------------------------------------------

AROUND = (
    (-34.9068, -56.1908),
    (-34.9068, -56.1880),
    (-34.9052, -56.1880),
    (-34.9052, -56.1908),
    (-34.9068, -56.1908),
)


def angles(picture):
    return [float(one) for one in re.findall(r"rotate\((-?[0-9.]+) ", picture)]


def test_the_neighbourhood_is_drawn_from_the_water_up():
    streets = StreetMap(
        streets=(Street("Rivera", CORNERS),),
        water=((AROUND, ((-34.9062, -56.1898), (-34.9062, -56.1896), (-34.9061, -56.1896))),),
        rivers=(((-34.9066, -56.1905), (-34.9066, -56.1885)),),
        parks=((((-34.9058, -56.1898), (-34.9058, -56.1896), (-34.9057, -56.1896)),),),
        roads=(Street("Rivera", CORNERS), Street("Otra", ((-34.9064, -56.19), (-34.9056, -56.19)))),
    )
    picture = svg_map(walked(streets=streets))
    assert picture is not None
    water = picture.index(f'fill="{WATER}" fill-rule="evenodd"')
    park = picture.index('fill="#cdebb0"')
    road = picture.index('stroke="#fdfcfa"')
    assert water < park < road  # water, parks, streets, from the bottom up
    assert picture.count(" Z") >= 3  # the shore and its island in one even-odd path
    assert f'stroke="{WATER}" stroke-width="4"' in picture  # the river as a line
    assert "\u00a9 OpenStreetMap contributors" in picture


def test_an_area_that_fills_the_frame_is_drawn_though_no_corner_of_it_is_inside():
    lake = (((-35.0, -56.3), (-35.0, -56.1), (-34.8, -56.1), (-34.8, -56.3)),)
    picture = svg_map(walked(streets=StreetMap(water=(lake,))))
    assert picture is not None and f'fill="{WATER}"' in picture
    away = (((-35.0, -56.3), (-35.0, -56.29), (-34.99, -56.29)),)
    elsewhere = svg_map(walked(streets=StreetMap(water=(away,))))
    assert elsewhere is not None and f'fill="{WATER}"' not in elsewhere


def test_the_credit_is_there_only_when_something_of_openstreetmap_is():
    assert "OpenStreetMap" not in (svg_map(walked()) or "")
    assert "OpenStreetMap" not in (svg_map(walked(streets=StreetMap())) or "")
    assert "OpenStreetMap" in (svg_map(walked(streets=StreetMap((Street("R", CORNERS),)))) or "")


def test_a_street_name_never_reads_upside_down():
    # Drawn east to west, and steeply north to south: the text turns with the
    # street, and then by half a turn whenever it would have read backwards.
    west = Street("Hacia el oeste", ((-34.9060, -56.1880), (-34.9060, -56.1908)))
    south = Street("Hacia el sur", ((-34.9050, -56.1899), (-34.9070, -56.1895)))
    north = Street("Hacia el norte", ((-34.9070, -56.1895), (-34.9050, -56.1899)))
    picture = svg_map(walked(streets=StreetMap(roads=(west, south, north))))
    assert picture is not None
    turned = angles(picture)
    assert len(turned) == 6  # each name twice: its halo, then the name
    assert all(-90 < angle <= 90 for angle in turned)
    assert turned[0] == pytest.approx(0.0, abs=0.1)
    assert turned[2] == pytest.approx(turned[4], abs=0.1)  # one street, either way round


def test_a_long_street_is_named_every_so_often_and_not_on_every_block():
    # A kilometre in straight blocks of a hundred metres: a name per block
    # would be ten, and one every 250 m is four.
    blocks = tuple((-34.9060, -56.1900 + step * 0.0011) for step in range(11))
    long_one = Street("Larga", blocks)
    frame_wide = walked(streets=StreetMap(roads=(long_one,)), crossings=(blocks[0], blocks[-1]))
    picture = svg_map(frame_wide)
    assert picture is not None
    assert picture.count(">Larga</text>") == 2 * 4


def test_a_name_too_long_for_its_block_is_left_off_it():
    short = Street("Un nombre larguísimo para una cuadra", CORNERS)
    tiny = ((-34.9060, -56.1900), (-34.9060, -56.18995))
    picture = svg_map(walked(streets=StreetMap(roads=(Street("Corta", tiny), short))))
    assert picture is not None
    assert ">Corta</text>" not in picture


def test_without_the_neighbourhood_the_walked_streets_are_the_ones_named():
    picture = svg_map(walked(streets=StreetMap((Street("Rivera", CORNERS),))))
    assert picture is not None and ">Rivera</text>" in picture


def test_the_frame_shows_the_neighbourhood_around_even_a_short_walk():
    frame = Frame.around(CORNERS)
    assert distance_metres(frame.south, frame.west, CORNERS[0][0], frame.west) >= 199
    assert Frame(0.0, 0.0, 0.0, 0.0, 100.0, 100.0, 10.0).pixels(50) == 0.0


# --- the live map ---------------------------------------------------------------


def fingerprints():
    return [
        Fingerprint(Place("C0", "C1", step / 4, lat, lon), ())
        for step, (lat, lon) in enumerate((-34.9060, -56.1900 + step * 0.0003) for step in range(5))
    ] + [Fingerprint(Place("C0", "C1", 0.5), ())]


HERE_NOW = (-34.9060, -56.1894)


def found(fraction=0.5, alternative=None, scattered_m=None):
    here = Place("C0", "C1", fraction, -34.9060, -56.1894)
    return Location(here, 0.8, 2, 0.1, alternative=alternative, scattered_m=scattered_m)


def dot(page):
    """The colour of the large dot: where the page says you are."""
    (colour,) = re.findall(r'r="7" fill="(#[0-9a-f]+)"', page)
    return colour


def test_the_live_map_reloads_itself_and_says_where_you_are():
    page = live_map(fingerprints(), found(), [HERE_NOW], "17:02:03  C0 to <C1>", None, 5)
    assert page.startswith("<!DOCTYPE html>")
    assert 'content="5"' in page
    assert "17:02:03  C0 to &lt;C1&gt;" in page
    assert dot(page) == HERE
    assert page.count('r="1.6"') == 5  # the fingerprints that have a place, as the grid walked
    assert "OpenStreetMap" not in page
    assert 'content="1"' in live_map(fingerprints(), found(), [], "x", None, 0)


def test_an_unsettled_answer_is_drawn_apart_with_the_spread_of_its_evidence():
    other = Place("C1", "C2", 0.5)
    page = live_map(fingerprints(), found(alternative=other, scattered_m=30.0), [HERE_NOW], "x")
    assert dot(page) == UNSURE
    assert 'fill-opacity="0.12"' in page  # the ring of how far apart the evidence lay


def test_lost_the_page_keeps_the_last_place_it_knew_greyed_and_a_trail_behind():
    trail = [(-34.9060, -56.1900 + step * 0.0002) for step in range(4)]
    page = live_map(fingerprints(), None, trail, "not on the map")
    assert dot(page) == LOST
    assert page.count("<line") - 1 == 3  # three steps of trail, and the scale bar
    empty = live_map(fingerprints(), None, [], "not on the map")
    assert 'r="7"' not in empty


def test_the_maps_fingerprints_are_in_a_colour_no_answer_is_drawn_in():
    # Grey was also the colour of an answer that lost you, and the dot saying
    # so looked like one more of the map's.
    page = live_map(fingerprints(), None, [HERE_NOW], "not on the map")
    assert page.count(f'r="1.6" fill="{FINGERPRINT}"') == 5
    answers = {colour for light_and_dark in STATES.values() for colour in light_and_dark}
    assert FINGERPRINT not in answers and DARK_FINGERPRINT not in answers


def test_the_live_map_draws_the_neighbourhood_and_credits_it():
    streets = StreetMap(roads=(Street("Rivera", CORNERS),))
    page = live_map(fingerprints(), found(), [], "x", streets)
    assert ">Rivera</text>" in page and "OpenStreetMap" in page


def test_the_live_map_zooms_and_keeps_its_zoom_across_the_reload():
    # The page is written again and reloaded every cycle, so the zoom lives in
    # the address, which a reload keeps. Without script it still reloads.
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", None, 5)
    assert '<noscript><meta http-equiv="refresh" content="5"></noscript>' in page
    assert "location.reload()" in page and "}, 5000);" in page
    assert "location.hash" in page and "history.replaceState" in page
    # As named pairs, `#view=x,y,width&follow`, read as such and written by
    # hand so the commas stay commas.
    assert "URLSearchParams" in page and '"view=" +' in page and 'push("follow")' in page
    for button in ('id="in"', 'id="out"', 'id="all"', 'id="follow"'):
        assert button in page, button
    # Where you are, for the view to follow you to.
    (here,) = re.findall(r'data-here="([0-9.]+),([0-9.]+)"', page)
    assert f'cx="{here[0]}" cy="{here[1]}" r="7"' in page
    assert 'data-here="' not in live_map(fingerprints(), None, [], "not on the map")


def test_the_live_map_keeps_a_zoom_pressed_as_it_reloads_or_before_it_has_read_the_map():
    # A reload asks for the address as it was when it set out, and a zoom
    # pressed in the moment before the new page arrived was lost with it: a
    # copy kept in the tab, written as the button is pressed, is what a reload
    # reads first, and a page opened afresh reads the address. An address
    # changed by hand goes to the copy, for the next reload to show. The
    # buttons, drawn before the map and answered by a script after it, did
    # nothing while the map was read: a press then is kept in the head and
    # answered once the map is there, and the keys are heard in the head, once.
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", None, 1)
    head = page[: page.index("<body>")]
    assert 'key = "enodia " + location.pathname' in head and "sessionStorage.getItem(key)" in head
    assert 'how.type === "reload"' in head and "location.hash.slice(1)" in head
    assert 'sessionStorage.setItem(early.key, kept.join("&"))' in page
    assert 'addEventListener("hashchange"' in head
    assert "sessionStorage.setItem(key, location.hash.slice(1))" in head
    assert 'addEventListener("click"' in head and "early.pressed.push(button.id)" in head
    assert page.count('addEventListener("keydown"') == 1 and 'addEventListener("keydown"' in head
    replay = page.index("early.pressed.forEach")
    assert page.index("early.ready = true") < replay < page.index("location.reload()")


def test_the_live_map_credits_openstreetmap_outside_the_picture():
    # Inside the SVG a zoom would carry it off the screen.
    streets = StreetMap(roads=(Street("Rivera", CORNERS),))
    page = live_map(fingerprints(), found(), [], "x", streets)
    assert '<div class="credit">\u00a9 OpenStreetMap contributors</div>' in page
    assert page.index("</svg>") < page.index('class="credit"')


# --- the live map at night --------------------------------------------------------

NEIGHBOURHOOD = StreetMap(
    streets=(Street("Rivera", CORNERS),),
    buildings=((CORNERS[0], (-34.9058, -56.1900), (-34.9058, -56.1895), CORNERS[0]),),
    water=((AROUND,),),
    rivers=(((-34.9066, -56.1905), (-34.9066, -56.1885)),),
    parks=((((-34.9058, -56.1898), (-34.9058, -56.1896), (-34.9057, -56.1896)),),),
    roads=(Street("Rivera", CORNERS), Street("Otra", ((-34.9064, -56.19), (-34.9056, -56.19)))),
)


def test_a_gps_is_a_diamond_in_a_ring_of_its_own_error_over_everything_else():
    there = (-34.9060, -56.1896)  # 18.2 m from the dot
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", gps=(there, 9.1))
    (corners,) = re.findall(r'<path class="gps" d="M ([^"]*) Z"', page)
    points = [tuple(map(float, one.split(","))) for one in corners.split(" L ")]
    (ring,) = re.findall(
        r'<circle class="gps-error" cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"', page
    )
    x, y, error = map(float, ring)
    for middle, axis in ((x, 0), (y, 1)):
        assert sum(point[axis] for point in points) / 4 == pytest.approx(middle, abs=0.1)
    (dot_x,) = re.findall(r'<circle class="you [a-z]+" cx="([\d.]+)"', page)
    # Half as far across as the two are apart, so the ring is to the scale of the map.
    assert error == pytest.approx(abs(float(dot_x) - x) / 2, rel=0.02)
    assert page.index('class="gps"') > page.index('class="you ')


def test_a_gps_says_only_what_it_has_and_nothing_from_outside_the_map():
    def marks(gps):
        page = live_map(fingerprints(), found(), [HERE_NOW], "x", gps=gps)
        return [name for name in ("gps", "gps-error") if f'class="{name}"' in page]

    assert marks(((-34.9060, -56.1896), 5.0)) == ["gps", "gps-error"]
    assert marks(((-34.9060, -56.1896), None)) == ["gps"]  # it gave no error of its own
    assert marks(((-34.9560, -56.1896), 5.0)) == [] and marks(None) == []


def ruled(selector, tag, classes):
    """Whether a rule of the dark theme picks out one element of the drawing."""
    simple = re.fullmatch(r"(\w*)((?:\.[\w-]+)+)", selector)
    if simple is None:
        return False  # the page around the map, not the drawing
    wanted = simple.group(2).split(".")[1:]
    return simple.group(1) in ("", tag) and all(one in classes for one in wanted)


def test_nothing_the_live_map_draws_is_left_light_in_the_dark():
    # Every colour the drawing carries as an attribute has a rule of the dark
    # theme over it, by class, since a rule of CSS outranks an attribute.
    trail = [(-34.9060, -56.1900 + step * 0.0002) for step in range(4)]
    unsure = found(alternative=Place("C1", "C2", 0.5, -34.9060, -56.1890), scattered_m=30.0)
    band = Band(30.0, (((-34.9060, -56.1900), (-34.9060, -56.1888)),))
    page = live_map(
        fingerprints(), unsure, trail, "x", NEIGHBOURHOOD, band=band, gps=(HERE_NOW, 8.0)
    )
    drawing = page[page.index("<svg") : page.index("</svg>")]
    painted = set()
    for tag, attributes in re.findall(r"<(\w+) ([^>]*)>", drawing):
        named = re.search(r'class="([^"]+)"', attributes)
        classes = named.group(1).split() if named else []
        for paint in ("fill", "stroke"):
            if f' {paint}="#' in f" {attributes}":
                painted.add(" ".join(classes))
                assert any(
                    ruled(selector, tag, classes) and f"{paint}:" in rules
                    for selector, rules in DARK_RULES
                ), (tag, attributes)
    assert painted >= {"paper", "water", "river", "park", "building", "road-edge", "road"}
    assert painted >= {"street", "street-edge", "halo", "label", "scale", "fingerprint", "trail"}
    assert painted >= {"ring unsure", "you unsure", "band unsure", "alternative"}
    assert painted >= {"gps", "gps-error"}


def test_the_live_map_is_dark_when_the_system_is_unless_it_was_set_light():
    # The system's dark in a media query, unless the page was set light, and
    # the page's own dark whenever it was set so, the same rules under both.
    page = live_map(fingerprints(), found(), [HERE_NOW], "x")
    style = page[page.index("<style>") : page.index("</style>")]
    system, chosen = style.split("@media (prefers-color-scheme: dark) { ")[1].split(
        " } html.dark", 1
    )
    assert system.startswith("html:not(.light) { color-scheme: dark; }")
    assert chosen.startswith(" { color-scheme: dark; }")
    assert "html.dark" not in system and "html:not(.light)" not in chosen
    for selector, rules in DARK_RULES:
        assert f"html:not(.light) {selector} {{ {rules} }}" in system
        assert f"html.dark {selector} {{ {rules} }}" in chosen


def test_a_button_turns_the_live_map_to_the_other_theme_and_the_address_keeps_it():
    # Kept in the address with the zoom, and read in the head, before anything
    # is drawn, so that a reload does not show the other theme first.
    page = live_map(fingerprints(), found(), [HERE_NOW], "x")
    head = page[: page.index("</head>")]
    assert 'get("theme")' in head and "classList.add(theme)" in head
    assert '<button id="theme" title="Light or dark (t)">Dark</button>' in page
    assert '"t": "theme"' in page and '"theme=" + theme' in page


def test_how_sure_the_answer_is_is_a_class_as_well_as_a_colour():
    # For the dark theme to colour the dot, its ring and the line of words by.
    sure = live_map(fingerprints(), found(), [HERE_NOW], "x")
    unsure = found(alternative=Place("C1", "C2", 0.5), scattered_m=30.0)
    doubtful = live_map(fingerprints(), unsure, [HERE_NOW], "x")
    lost = live_map(fingerprints(), None, [HERE_NOW], "not on the map")
    assert '<circle class="you here"' in sure and '<p class="here">' in sure
    assert '<circle class="you unsure"' in doubtful and '<circle class="ring unsure"' in doubtful
    assert '<p class="unsure">' in doubtful
    # The answer before is in doubt while the scans match nothing, however sure it was.
    held = live_map(fingerprints(), found(), [HERE_NOW], "x", held=True)
    assert '<circle class="you unsure"' in held and '<p class="unsure">' in held
    assert dot(held) == UNSURE and "here" not in re.findall(
        r'class="(?:you|band|ring) (\w+)"', held
    )
    assert '<circle class="you lost"' in lost and '<p class="lost">' in lost


def test_the_plan_shares_the_classes_but_keeps_its_colours_and_takes_no_theme():
    # A file for any viewer: its colours are its own attributes, with no style
    # to turn them dark.
    picture = svg_map(walked(streets=NEIGHBOURHOOD))
    assert picture is not None and "<style" not in picture
    assert '<path class="water" d="' in picture
    assert f'fill="{WATER}" fill-rule="evenodd"' in picture
    assert '<text class="label"' in picture and '<line class="scale"' in picture


# --- the panel of what the run is doing -----------------------------------------------


def test_the_live_map_carries_a_panel_of_what_the_run_knows():
    notes = ["Scan 3: 2 networks heard, 1 of them in the map", "A <b> & C"]
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", notes=notes, written=1.7e9 + 0.5)
    start = page.index('<div class="telemetry">')
    assert start < page.index("<svg")  # beside the picture, where a zoom does not carry it off
    panel = page[start : page.index("<svg")]
    assert '<div id="beat" data-written="1700000000500" data-late="30" hidden></div>' in panel
    assert "<div>Scan 3: 2 networks heard, 1 of them in the map</div>" in panel
    assert "<div>A &lt;b&gt; &amp; C</div>" in panel
    assert "is Enodia still running?" in page


def test_without_notes_or_a_time_the_live_map_has_no_panel_and_no_heartbeat():
    # The page has no clock of its own: only the run that writes it knows when.
    plain = live_map(fingerprints(), found(), [HERE_NOW], "x")
    assert '<div class="telemetry">' not in plain and 'id="beat"' not in plain
    assert "is Enodia still running?" not in plain
    quiet = live_map(fingerprints(), found(), [HERE_NOW], "x", notes=["Scan 1: no networks heard"])
    assert '<div class="telemetry"><div>Scan 1: no networks heard</div></div>' in quiet
    assert 'id="beat"' not in quiet and "is Enodia still running?" not in quiet


def test_the_heartbeat_waits_three_reloads_or_half_a_minute_before_it_turns_amber():
    # Half a minute at the least, since two cards alone can take twenty seconds
    # to scan whatever the interval.
    def late(interval):
        page = live_map(fingerprints(), found(), [HERE_NOW], "x", None, interval, written=0.0)
        (seconds,) = re.findall(r'data-late="([0-9]+)"', page)
        return int(seconds)

    assert [late(0), late(5), late(20)] == [30, 30, 60]
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", None, 5, written=0.0)
    assert "Updated " in page and "No news for " in page and "setInterval(tick, 1000)" in page
    assert "}, 1000);" not in page  # the heartbeat's tick is not the page's reload


def test_the_panel_lets_the_wheel_and_the_drag_through_and_moves_off_narrow_screens():
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", notes=["Scan 1"], written=0.0)
    style = page[page.index("<style>") : page.index("</style>")]
    assert ".telemetry { position: absolute; top: 8px; left: 12px;" in style
    assert "pointer-events: none;" in style
    assert "@media (max-width: 700px) { .telemetry { top: 48px; } }" in style


def test_the_line_on_top_can_wrap_without_the_buttons_or_the_panel_covering_it():
    # A narrow window makes three lines of it, and the buttons, put on the
    # window at a guess of its height, covered the end of it. The map and what
    # floats over it are placed below the line, however tall it is.
    streets = StreetMap(roads=(Street("Rivera", CORNERS),))
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", streets, notes=["1"], written=0.0)
    start = page.index('<div class="stage">')
    assert page.index("</p>") < start
    stage = page[start : page.index("<script>", start)]
    for part in ('<div class="zoom">', '<div class="telemetry">', "<svg", '<div class="credit">'):
        assert part in stage, part
    style = page[page.index("<style>") : page.index("</style>")]
    assert "position: fixed" not in style and "100vh -" not in style


def test_the_panel_follows_the_theme():
    selectors = [selector for selector, _ in DARK_RULES]
    assert ".telemetry" in selectors and "#beat.late" in selectors


# --- how far off the answer may be ------------------------------------------------------


def test_how_far_off_the_answer_may_be_is_drawn_on_the_streets_under_the_fingerprints_and_the_dot():
    # One path for every piece of it, so that where two meet at a corner the
    # shade is not laid on twice, and beneath the map's own dots and yours.
    pieces = (
        ((-34.9060, -56.1900), (-34.9060, -56.1888)),
        ((-34.9064, -56.1894), (-34.9056, -56.1894)),
    )
    page = live_map(fingerprints(), found(), [HERE_NOW], "x", band=Band(35.0, pieces))
    (drawn,) = re.findall(r'<path class="band here" d="([^"]+)"', page)
    assert drawn.count("M") == 2
    band, dots, you = (page.index(one) for one in ('class="band', 'class="fingerprint"', 'r="7"'))
    assert band < dots < you
    assert 'class="band' not in live_map(fingerprints(), found(), [HERE_NOW], "x")
    empty = live_map(fingerprints(), found(), [HERE_NOW], "x", band=Band(35.0, ()))
    assert 'class="band' not in empty


def test_an_uncertain_answer_marks_where_else_it_could_be_with_a_hollow_dot():
    there = Place("C1", "C2", 0.5, -34.9060, -56.1890)
    page = live_map(fingerprints(), found(alternative=there), [HERE_NOW], "x")
    (circle,) = re.findall(r'<circle class="alternative" [^>]*>', page)
    assert 'r="6" fill="none"' in circle and f'stroke="{UNSURE}"' in circle
    # A tie the scans before settled is no doubt, and a place with no
    # coordinates, or one off the picture, has nowhere to be marked.
    settled = replace(found(alternative=there), settled=1)
    unplaced = found(alternative=Place("C1", "C2", 0.5))
    far = found(alternative=Place("C1", "C2", 0.5, -34.95, -56.30))
    for answer in (settled, unplaced, far):
        assert 'class="alternative"' not in live_map(fingerprints(), answer, [HERE_NOW], "x")
