"""Maps put together, with each scan of each walk in them once."""

import json
import random
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from itertools import count, pairwise, permutations

import pytest
from test_geotag import at, gps, jsonl, route
from test_same import ANOTHER_TOWN, MINE, THEIRS, days, names_in, where
from test_sources import (
    BENT,
    EAST,
    LOG,
    MADE_WITH,
    MIDDLE,
    NAME,
    NOTEBOOK,
    PLACED,
    STOPPED,
    WEST,
    lines,
    scans,
    two_a_second,
)
from test_upgrade import as_it_was, older, said_by

from enodia import cli, merge, placings
from enodia.fingerprint import (
    Fingerprint,
    OtherNamesError,
    Place,
    add_to_map,
    doubled_walks,
    locate_scan,
    map_in,
    map_rows,
    outing_token,
    read_map,
    read_sources,
    share_located,
    walk_of,
    write_map,
)
from enodia.merge import StreetsMerged, format_added, format_merge, merge_maps
from enodia.netlog import SeenNetwork, one_line
from enodia.placings import (
    MapError,
    Scan,
    how_many,
    in_lines,
    placed_otherwise,
    read_placed,
)
from enodia.reconcile import is_stop
from enodia.sources import (
    FileRead,
    Placing,
    Replaced,
    Source,
    has_no_place,
    precedence,
    source_from_json,
    source_to_json,
)
from enodia.streets import Street, StreetMap, read_streets, write_streets
from enodia.track import GpsTrack

# The second corner was noted thirty seconds late in the notebook above, and is right here.
RIGHT = NOTEBOOK.replace("17:01:50", "17:01:20")
# Half of the walk, for one that turned back or lost its notebook.
FIRST_HALF = "".join(NOTEBOOK.splitlines(keepends=True)[:2])
SECOND_HALF = "17:01:51 A y C @ -34.900000, -56.199000\n" + NOTEBOOK.splitlines(keepends=True)[2]
A_DAY = 86400
OTHERS = ("0" * 31 + "1", "0" * 31 + "2")  # what two other walks are called


@pytest.fixture
def walk(tmp_path):
    return walks_in(tmp_path)


@pytest.fixture
def together(tmp_path):
    return maps_in(tmp_path)


def walks_in(tmp_path):
    """What puts a walk in a map by a notebook that says so much, and gives that map."""
    logs = {}

    def placed(name, text=NOTEBOOK, outing=NAME, day=0, into=None, records=None, **how):
        log = logs.get(outing) or jsonl(
            tmp_path / f"paseo-{len(logs)}.jsonl",
            records or scans(outing, day * A_DAY, **MADE_WITH),
        )
        logs[outing] = log
        note, mapa = tmp_path / f"{name}.txt", into or tmp_path / f"{name}.jsonl"
        note.write_text(text, encoding="utf-8")
        assert add_to_map(mapa, log, note, **how)[0]
        return mapa

    return placed


def maps_in(tmp_path):
    """What puts some maps into one that was not there, one after another, and gives it."""
    numbers = count(1)

    def put(*maps, **how):
        mapa = tmp_path / f"junto-{next(numbers)}.jsonl"
        for one in maps:
            merge_maps(mapa, [one], **how)
        return mapa

    return put


def in_every_order(together, *maps):
    """The one map that some maps make in whatever order and however many at a time."""
    made = {together(*order).read_bytes() for order in permutations(maps)}
    for order in permutations(maps):
        at_once, inside = together(), together()
        merge_maps(at_once, order)
        merge_maps(inside, order[1:] or order)
        made |= {at_once.read_bytes(), together(order[0], inside).read_bytes()}
    (one,) = made
    again = together()
    again.write_bytes(one)
    merge_maps(again, [again, *maps])
    assert again.read_bytes() == one
    return again


def places(path, outing=NAME):
    """Where a map has each scan of a walk."""
    found = {one.time: one.place for one in read_map(path) if outing in one.outing}
    assert len(found) == sum(outing in one.outing for one in read_map(path))
    return found


def in_two(together, mapa, many):
    """A map of one walk as two, with so many of its scans in the first and the rest in the
    other, and in each of them what it says of where they are from."""
    rows = mapa.read_bytes().splitlines(keepends=True)
    said = [row for row in rows if b'"fraction"' not in row]
    taken = [row for row in rows if b'"fraction"' in row]
    parts = together(), together()
    for part, some in zip(parts, (taken[:many], taken[many:]), strict=True):
        part.write_bytes(b"".join([*said, *some]))
    return parts


def by_cycle(path):
    """Where a map has each scan of its walk and by which source, by its cycle."""
    found = {one.cycle: (one.source, one.place) for one in read_map(path)}
    assert len(found) == len(read_map(path))
    return found


# --- walks that only one of the maps has ---------------------------------------


def test_maps_with_no_walk_in_common_are_one_after_the_other_by_when_they_were(
    walk, together, tmp_path
):
    maps = [
        walk("lunes"),
        walk("martes", outing=OTHERS[0], day=1),
        walk("jueves", outing=OTHERS[1], day=3),
    ]
    were = [one.read_bytes() for one in maps]
    assert in_every_order(together, *maps).read_bytes() == b"".join(were)
    # The ones that were put in are as they were.
    assert [one.read_bytes() for one in maps] == were
    mapa = tmp_path / "mapa.jsonl"
    first, second = merge_maps(mapa, maps[:2])
    for each in (first, second):  # what the map has with the two of them in it
        assert (each.outings, each.fingerprints) == (2, 66)
    (one,) = second.walks
    assert (one.outing, one.began) == (f"{at(A_DAY + 10).isoformat()}/{OTHERS[0]}", at(A_DAY + 10))
    assert (one.known, one.fingerprints, one.came, one.gone, one.elsewhere) == (
        False,
        33,
        33,
        0,
        0,
    )
    # Once more there is nothing to write, and the file is the very one.
    there = mapa.stat().st_ino
    (same,) = merge_maps(mapa, [maps[0]])
    assert mapa.stat().st_ino == there and same.walks[0].known and same.walks[0].came == 0


def test_two_walks_that_began_at_one_second_are_put_in_the_same_order_by_everybody(walk, together):
    # As all that were exported without --keep-time do: at midnight of the first of 1970.
    maps = [walk("una"), walk("otra", outing=OTHERS[0])]
    assert len(read_map(in_every_order(together, *maps))) == 66


def test_the_walks_of_a_map_go_by_when_they_began(walk, together):
    # Which is before the other for the one that ended after it.
    short = walk("corta", FIRST_HALF, outing=OTHERS[0], records=scans(OTHERS[0])[6:18])
    both, _ = map_in(in_every_order(together, short, walk("larga")).read_bytes())
    assert list(dict.fromkeys(outing_token(one.outing) for one in both)) == [NAME, OTHERS[0]]


def test_the_ways_that_a_walk_was_placed_go_in_the_file_by_which_goes_first(walk):
    # Two of them have no scan of it left, and each says of some that they have no place.
    source = lines(walk("libreta"))[0]
    left = [
        one_line(
            {
                **source,
                "source": name * 16,
                "replaced": {"times": times, "sources": [], "dropped": [[at(s).isoformat()] * 2]},
            }
        )
        for name, times, s in (("a", 2, 10), ("b", 1, 20))
    ]
    written = "".join(f"{line}\n" for line in left).encode()
    placed, others = read_placed("mapa.jsonl", map_rows(written))
    for given in (placed, placed[::-1]):
        assert in_lines(given, others) == (left[::-1], [])
    # And after them what some other program left there, each line once and by its letters.
    assert in_lines([], "zorro murciélago") == (sorted(set("zorro murciélago")), [])


def test_the_scans_of_a_map_go_by_when_they_were(walk, together, tmp_path):
    # Another program wrote it, or somebody put a line back where there was room for it.
    mapa = walk("libreta")
    source, *rows = mapa.read_bytes().splitlines(keepends=True)
    turned = tmp_path / "vuelta.jsonl"
    turned.write_bytes(b"".join([source, *rows[1:], rows[0]]))
    assert in_every_order(together, mapa, turned).read_bytes() == mapa.read_bytes()
    # Nor are they of another source for having its line after them.
    turned.write_bytes(b"".join([*rows, source]))
    assert together(turned).read_bytes() == mapa.read_bytes()


def test_the_same_that_another_program_spelled_otherwise_is_the_same(walk, together, tmp_path):
    mapa, other = walk("libreta"), tmp_path / "otra.jsonl"
    rows = [json.dumps(one, sort_keys=True) for one in lines(mapa)]
    other.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert other.read_bytes() != mapa.read_bytes()
    assert len(read_map(in_every_order(together, mapa, other))) == 33


# --- a walk that is in two of them ---------------------------------------------


def test_a_walk_placed_in_two_ways_is_in_the_map_in_one_and_the_same_for_everybody(walk, together):
    was, right = walk("tarde", NOTEBOOK), walk("bien", RIGHT)
    both = in_every_order(together, was, right)
    assert both.read_bytes() in (was.read_bytes(), right.read_bytes())
    assert len(read_map(both)) == 33 and doubled_walks(read_map(both)) == []
    # And that nothing says which of the two is right is said, with what each of them went by.
    mapa = together(was)
    (merged,) = merge_maps(mapa, [right])
    (one,) = merged.walks
    assert one.known and one.elsewhere == one.fingerprints - 2 == 31  # the ends are where they were
    assert one.apart_m == pytest.approx(17.7, abs=0.1)  # and 27.4 at the corner
    assert one.as_it_came in (0, 31)
    assert [source.placed.notebook.file for source in one.elsewhere_by] == ["tarde.txt", "bien.txt"]


def test_how_far_apart_the_two_places_are_is_told_of_the_scans_that_have_two(walk, together):
    # The first corner was noted later in the other, and the last one goes by another name there.
    was, late = walk("mia"), NOTEBOOK.replace("17:00:10", "17:00:40")
    found = []
    for name, text in (("tarde", late), ("otra", late.replace("A y D", "A y Durazno"))):
        (merged,) = merge_maps(together(was), [walk(name, text)])
        found.append(merged.walks[0])
    moved, both = found
    assert moved.renamed == 0 < moved.apart_m
    assert (both.elsewhere, both.renamed) == (moved.elsewhere + 12, 12)
    assert both.apart_m == moved.apart_m


def test_a_scan_that_two_maps_have_at_one_place_is_there_with_nothing_to_measure_it(walk, together):
    # Nothing in them says how long the blocks are, nor how far a place is from another.
    corners = [line.split(" @ ")[0] for line in NOTEBOOK.splitlines()]
    mapa = walk("sola", "\n".join(corners))
    merged = merge_maps(together(mapa), [mapa])
    assert all(one.place.coordinates is None for one in read_map(mapa))
    assert merged[0].walks[0].elsewhere == 0
    assert "1 walk was there already, each scan where it is." in format_merge(mapa, merged)


@pytest.mark.parametrize("before_first", [True, False])
def test_a_walk_that_was_put_right_stays_so_with_a_copy_from_before(before_first, walk, together):
    # What `--replace` did left no trace, and nobody could tell the one put right from the other.
    was = walk("tarde")
    right = together(was)
    walk("bien", RIGHT, into=right, instead=True)
    both = in_every_order(together, was, right)
    assert both.read_bytes() == right.read_bytes() and places(both) == places(walk("sola", RIGHT))
    maps = (was, right) if before_first else (right, was)
    mapa = together(maps[0])
    (merged,) = merge_maps(mapa, [maps[1]])
    (one,) = merged.walks
    assert (one.elsewhere, one.as_it_came) == (31, 31 if before_first else 0)
    # Put right twice goes before put right once, and the last one was from the first.
    twice = together(right)
    walk("mejor", NOTEBOOK.replace("17:01:50", "17:01:25"), into=twice, instead=True)
    assert in_every_order(together, was, right, twice).read_bytes() == twice.read_bytes()


def test_a_scan_that_lost_its_place_does_not_come_back_with_a_copy_from_before(walk, together):
    # The way to the last corner was never walked, and the notebook that was put right has none.
    was = walk("entera")
    right = together(was)
    walk("media", FIRST_HALF, into=right, instead=True)
    assert len(read_map(right)) == 21
    both = in_every_order(together, was, right)
    assert both.read_bytes() == right.read_bytes()
    mapa = together(was)
    (merged,) = merge_maps(mapa, [right])
    assert (merged.walks[0].gone, merged.walks[0].fingerprints) == (12, 21)
    # Nor with a third map that has them, when what said so has no scan left in the map: the
    # rest of the walk was placed again since, and that is what the map has of it.
    whole = together(right)
    walk("mejor", RIGHT.replace("17:02:50", "17:01:40"), into=whole, instead=True)
    assert in_every_order(together, was, right, whole).read_bytes() == whole.read_bytes()


def test_the_two_halves_of_a_walk_are_the_walk(walk, together):
    first, second = walk("ida", FIRST_HALF), walk("vuelta", SECOND_HALF)
    both = in_every_order(together, first, second)
    assert both.read_bytes() == first.read_bytes() + second.read_bytes()
    assert len(places(both)) == 33
    mapa = together(first)
    (merged,) = merge_maps(mapa, [second])
    (one,) = merged.walks
    assert (one.known, one.came, one.gone, one.elsewhere, one.fingerprints) == (True, 12, 0, 0, 33)
    # Where they overlap, each scan is of the one that goes before, and the rest of the other.
    along = walk("toda", RIGHT)
    walk("mejor", FIRST_HALF.replace("17:01:50", "17:01:30"), into=along, instead=True)
    whole = in_every_order(together, along, walk("tarde"))
    assert len(places(whole)) == len(read_map(whole))


def test_with_replace_it_is_as_the_map_that_is_put_in_has_it(walk, together):
    was, right = walk("tarde"), walk("bien", RIGHT)
    for mine, theirs in ((was, right), (right, was)):
        mapa = together(mine)
        (merged,) = merge_maps(mapa, [theirs], instead=True)
        assert merged.instead and places(mapa) == places(theirs)
        (source,) = read_sources(mapa).values()
        (mine_was,) = read_sources(mine)
        assert source.replaced == Replaced(1, (mine_was,))
        # It is put right from then on, and is not undone by the one that it was before.
        assert in_every_order(together, mapa, mine, theirs).read_bytes() == mapa.read_bytes()
        # Once more there is nothing to put in the place of anything.
        before = mapa.read_bytes()
        merge_maps(mapa, [theirs], instead=True)
        assert mapa.read_bytes() == before
    # One that the map has as they do, or that it did not have, goes in as without it.
    other = walk("martes", outing=OTHERS[0], day=1)
    mapa = together(was)
    merge_maps(mapa, [was, other], instead=True)
    assert mapa.read_bytes() == was.read_bytes() + other.read_bytes()


def test_with_replace_a_walk_is_by_the_notebook_of_theirs_though_it_moves_no_scan(walk, together):
    maps = walk("mia"), walk("suya", NOTEBOOK + "# la que vale\n")
    assert places(maps[0]) == places(maps[1])
    for mine, theirs in permutations(maps):
        mapa = together(mine)
        merge_maps(mapa, [theirs], instead=True)
        ((was,), (now,)) = map(read_sources, (mine, theirs))
        assert {name: one.replaced for name, one in read_sources(mapa).items()} == {
            now: Replaced(1, (was,))
        }


def test_with_replace_a_scan_that_theirs_has_no_place_for_has_none(walk, together):
    whole, half = walk("entera"), walk("media", FIRST_HALF)
    mapa = together(whole)
    (merged,) = merge_maps(mapa, [half], instead=True)
    assert (len(read_map(mapa)), merged.walks[0].gone) == (21, 12)
    (source,) = read_sources(mapa).values()
    assert source.replaced.dropped == ((at(115), at(170)),)
    assert in_every_order(together, mapa, whole, half).read_bytes() == mapa.read_bytes()


def test_with_replace_what_the_map_gives_no_place_is_where_theirs_has_it(walk, together):
    # The two have no scan in common, and it was taken that neither says anything of the other's.
    # The half that was asked for stayed out, and the report had each scan where it was.
    whole, theirs = walk("entera"), walk("vuelta", SECOND_HALF)
    mine = together(whole)
    walk("ida", FIRST_HALF, into=mine, instead=True)
    mapa = together(mine)
    merged = merge_maps(mapa, [theirs])
    (one,) = merged[0].walks
    assert (one.left, one.came, one.fingerprints) == (12, 0, 21)
    assert mapa.read_bytes() == mine.read_bytes()
    said = " ".join(format_merge(mapa, merged).split())
    assert f"was there already. 12 scans of {theirs} did not go in: the map has the walk" in said
    assert f"with no place for any of those. --replace has it as {theirs} does." in said
    merged = merge_maps(mapa, [theirs], instead=True)
    (one,) = merged[0].walks
    assert (one.left, one.came, one.gone, one.fingerprints) == (0, 12, 0, 33)
    assert "12 scans that the map did not have came in" in format_merge(mapa, merged)
    assert places(mapa) == places(mine) | places(theirs)
    assert in_every_order(together, mapa, mine, theirs, whole).read_bytes() == mapa.read_bytes()


def test_with_replace_what_theirs_gives_no_place_has_none_however_often_it_was_put_right(
    walk, together
):
    # Theirs was put right once, and what it says that is nowhere is by itself in the map, where
    # it was put right more times than that.
    whole, mine = walk("entera"), walk("vuelta", SECOND_HALF)
    for note in range(3):
        walk("vuelta", f"{SECOND_HALF}# {note}\n", into=mine, instead=True)
    theirs = together(whole)
    walk("ida", FIRST_HALF, into=theirs, instead=True)
    mapa = together(mine)
    (merged,) = merge_maps(mapa, [theirs], instead=True)
    assert (merged.walks[0].gone, merged.walks[0].came) == (12, 21)
    assert places(mapa) == places(theirs) and len(places(mapa)) == 21
    # Once more, with it or without, there is nothing to say that is not said there.
    before = mapa.read_bytes()
    for instead in (True, False):
        merge_maps(mapa, [theirs], instead)
        assert mapa.read_bytes() == before
    assert in_every_order(together, mapa, mine, theirs, whole).read_bytes() == before


def test_a_half_that_is_put_in_again_is_there_though_the_other_said_that_it_was_nowhere(
    walk, together
):
    # Two maps made into one with `cat`: in the one, the half that was put right has no place for
    # the rest, and the other is of that rest. It had each scan as it was asked for, and so that
    # was not put in, and the first time that the map went through a merge it lost them.
    mapa = together(walk("entera"))
    walk("ida", FIRST_HALF, into=mapa, instead=True)
    rest = walk("vuelta", SECOND_HALF)
    mapa.write_bytes(mapa.read_bytes() + rest.read_bytes())
    assert len(places(together(mapa))) == 21
    walk("vuelta", SECOND_HALF, into=mapa, instead=True)
    assert len(places(mapa)) == len(places(together(mapa))) == 33


def test_with_replace_a_walk_that_theirs_has_by_two_notebooks_is_by_the_two(walk, together):
    # What the one has no place for is where the other has it, and not nowhere.
    mine, theirs = walk("mia", RIGHT), walk("ida", FIRST_HALF)
    walk("vuelta", SECOND_HALF, into=theirs)
    mapa = together(mine)
    merge_maps(mapa, [theirs], instead=True)
    assert places(mapa) == places(theirs) and len(places(mapa)) == 33
    assert [one.replaced.dropped for one in read_sources(mapa).values()] == [(), ()]
    assert in_every_order(together, mapa, mine, theirs).read_bytes() == mapa.read_bytes()


def test_with_replace_a_half_is_not_in_the_place_of_the_one_that_goes_in_with_it(walk, together):
    # The first of theirs has no place for the rest of the walk, and it is there by the second.
    whole, mine = walk("entera"), walk("mia", RIGHT)
    theirs = together(whole)
    walk("ida", FIRST_HALF, into=theirs, instead=True)
    walk("vuelta", SECOND_HALF, into=theirs)
    mapa = together(mine)
    merge_maps(mapa, [theirs], instead=True)
    assert places(mapa) == places(theirs) and len(places(mapa)) == 33
    ((was,), (ours,), (first, second)) = map(read_sources, (whole, mine, theirs))
    assert {name: one.replaced for name, one in read_sources(mapa).items()} == {
        first: Replaced(2, tuple(sorted((was, ours))), ((at(115), at(170)),)),
        second: Replaced(3, tuple(sorted((was, ours, first)))),
    }


@pytest.mark.parametrize("note", range(4))
def test_with_replace_which_of_two_was_put_right_last_there_is_still_so(note, walk, together):
    # Theirs was put right twice, the second time for what the first had no place for, and ours
    # more times than that. Put over ours the two had been so many times alike, and where the
    # first was the one that went before, that the rest had no place was the last word. Which
    # goes before then is told by what they are called, so it is tried with a few notebooks.
    mine = walk("mia")
    for text in (RIGHT, NOTEBOOK, RIGHT):
        walk("mia", text, into=mine, instead=True)
    theirs = walk("suya")
    walk("ida", f"{FIRST_HALF}# {note}\n", into=theirs, instead=True)
    walk("vuelta", SECOND_HALF, into=theirs, instead=True)
    assert [one.replaced.times for one in read_sources(theirs).values()] == [1, 2]
    mapa = together(mine)
    merge_maps(mapa, [theirs], instead=True)
    assert places(mapa) == places(theirs) and len(places(mapa)) == 33


def test_with_replace_what_has_no_place_there_has_none_though_ours_did_not_have_it(walk, together):
    # Or it came back with the map of a third one, from before that was found out.
    whole, mine = walk("entera"), walk("mia", FIRST_HALF.replace("17:01:50", "17:01:40"))
    theirs = together(whole)
    walk("media", FIRST_HALF, into=theirs, instead=True)
    mapa = together(mine)
    merge_maps(mapa, [theirs], instead=True)
    (source,) = read_sources(mapa).values()
    assert places(mapa) == places(theirs) and source.replaced.dropped == ((at(115), at(170)),)
    assert in_every_order(together, mapa, whole, mine).read_bytes() == mapa.read_bytes()


def test_with_replace_a_map_that_was_put_right_more_than_once_is_as_it_is_there(walk, together):
    # The notebook of half of the walk came between two of all of it. No scan is of that one any
    # more, and it still says that some had no place, which is for the maps from before it.
    was = walk("tarde")
    theirs = together(was)
    walk("media", FIRST_HALF, into=theirs, instead=True)
    walk("bien", RIGHT, into=theirs, instead=True)
    assert [len(one.replaced.dropped) for one in read_sources(theirs).values()] == [1, 0]
    mapa = together(walk("mia", RIGHT.replace("17:01:20", "17:01:25")))
    merge_maps(mapa, [theirs], instead=True)
    assert len(places(mapa)) == 33 and places(mapa) == places(theirs)
    assert in_every_order(together, mapa, was, theirs).read_bytes() == mapa.read_bytes()


@pytest.mark.parametrize("best_first", [True, False])
def test_what_is_put_right_in_a_map_that_has_the_walk_twice_stays_so(
    best_first, walk, together, tmp_path
):
    # The notebook that was put right is of a part of the walk, and takes the place of the copy
    # that had been put right before. The other one stayed with the scans that both had, and
    # the map from before, where the first had those, brought it back for them.
    once, half = walk("tarde"), walk("ida", FIRST_HALF)
    walk("bien", RIGHT, into=once, instead=True)
    twice = [once.read_bytes(), walk("vuelta", SECOND_HALF).read_bytes()]
    was = tmp_path / "antes.jsonl"
    was.write_bytes(b"".join(twice if best_first else twice[::-1]))
    now = tmp_path / "ahora.jsonl"
    now.write_bytes(was.read_bytes())
    walk("ida", FIRST_HALF, into=now, instead=True)
    assert places(now) == places(half)
    merge_maps(now, [was])
    assert places(now) == places(half)


@pytest.mark.parametrize("last", [True, False])
def test_each_copy_of_a_walk_is_by_the_line_that_it_has_before_it(last, walk, together):
    # Put right and back again, it is by the same notebook as it was at first, and so by a source
    # of the same name, which says more by then.
    was = walk("tarde")
    right = together(was)
    walk("bien", RIGHT, into=right, instead=True)
    back = together(right)
    walk("tarde", into=back, instead=True)
    both = [back.read_bytes(), was.read_bytes()]
    twice = together()
    twice.write_bytes(b"".join(both if last else both[::-1]))
    assert in_every_order(together, twice, right).read_bytes() == back.read_bytes()


def test_what_is_put_in_goes_before_what_says_that_it_has_no_place(walk, together):
    # A walk that had been put right in the map as many as three times, of which no scan is left,
    # and one that another laptop recorded in the same minutes.
    mapa = walk("media", FIRST_HALF)
    source, *_ = lines(mapa)
    nowhere = {"sources": [], "dropped": [[at(115).isoformat(), at(170).isoformat()]]}
    left = [
        {**source, "source": "1" * 16, "replaced": {"times": 3, **nowhere}},
        {**source, "source": "2" * 16, "outing": OTHERS[0], "replaced": {"times": 7, **nowhere}},
    ]
    with mapa.open("a", encoding="utf-8") as file:
        file.writelines(f"{one_line(one)}\n" for one in left)
    walk("bien", RIGHT, into=mapa, instead=True)
    *_, now = read_sources(mapa).values()
    assert now.replaced == Replaced(4, tuple(sorted(("1" * 16, source["source"]))))
    assert len(places(in_every_order(together, mapa))) == 33


def test_a_map_that_somebody_wrote_other_names_in_is_as_any_other_that_differs(walk, together):
    # The names of its streets put right in the file itself, which leaves its sources as they
    # were. What was said to put it as that one has it did nothing.
    was = walk("libreta")
    now = together(was)
    now.write_bytes(was.read_bytes().replace(b'"A y', b'"Avenida A y'))
    both = in_every_order(together, was, now)
    assert both.read_bytes() in (was.read_bytes(), now.read_bytes())
    for mine, theirs in ((was, now), (now, was)):
        mapa = together(mine)
        said = told(mapa, theirs)
        stayed = mapa.read_bytes() == mine.read_bytes()
        assert said.startswith(
            "3f9a2c1d of 2026-09-05 was there already, and the two have other names for the "
            "streets of 33 of its 33 scans. Nothing says which are right. They "
            + ("stay as the map has them" if stayed else "are as otro.jsonl has them now")
        )
        assert stayed == ("and --replace puts them as otro.jsonl has them." in said)
        mapa = together(mine)
        said = told(mapa, theirs, instead=True)
        assert "They are as otro.jsonl has them now, in the place of the ones that the map" in said
        assert places(mapa) == places(theirs)
        merge_maps(mapa, [mine])
        assert places(mapa) == places(theirs)


@pytest.mark.parametrize("instead", [False, True])
def test_what_says_only_of_some_scans_that_they_have_no_place_is_no_walk(instead, walk, together):
    # The rest of a walk whose other scans went elsewhere, and another whose lines somebody
    # took out of the file, but for the one that says where they had come from.
    mine, theirs = walk("mia"), walk("suya", outing=OTHERS[0], day=1)
    source = lines(mine)[0]
    nowhere = {"times": 1, "sources": [], "dropped": [[at(115).isoformat(), at(170).isoformat()]]}
    left = [
        {**source, "source": "1" * 16, "replaced": nowhere},
        {**source, "source": "2" * 16, "outing": OTHERS[1]},
        {**source, "source": "3" * 16, "outing": OTHERS[1], "replaced": nowhere},
    ]
    with theirs.open("a", encoding="utf-8") as file:
        file.writelines(f"{one_line(one)}\n" for one in left)
    _, second = merge_maps(mapa := together(), [mine, theirs], instead)
    assert [(one.outing[-1], one.known, one.gone) for one in second.walks] == [
        (NAME[-1], True, 12),
        (OTHERS[0][-1], False, 0),
    ]
    assert (second.outings, second.fingerprints) == (2, 21 + 33)
    assert set(read_sources(mapa)) == {source["source"], *read_sources(theirs)} - {"2" * 16}


# --- which of two goes first ---------------------------------------------------


def made(**how):
    return Source("x", NAME, LOG, replace(PLACED, streets=None, gps=None, **how))


UNTOLD = Source("x", NAME, FileRead())


@pytest.mark.parametrize(
    ("better", "worse"),
    [
        # That somebody said it is right, over whatever it was placed by.
        (replace(made(pace="movement"), replaced=Replaced()), Source("x", NAME, LOG, PLACED)),
        (replace(UNTOLD, replaced=Replaced(2)), replace(made(), replaced=Replaced(1))),
        (made(pace="movement"), UNTOLD),
        # With coordinates before all but that and a GPS, and the one with more of them.
        (made(pace="movement"), replace(made(), coordinates=0.99)),
        (UNTOLD, replace(made(), coordinates=0.99)),
        (replace(made(), coordinates=0.61), replace(made(), coordinates=0.6)),
        (replace(made(), placed=PLACED, coordinates=0.4), made()),
        (replace(made(pace="movement"), placed=replace(PLACED, streets=None)), made()),
        (made(), replace(made(), placed=replace(PLACED, gps=None, pace="movement"))),
        (replace(made(), placed=replace(PLACED, gps=None)), made()),
        # By number, and not by letter.
        (made(software={"enodia_version": "0.17.0"}), made(software={"enodia_version": "0.9.1"})),
        (made(software={"enodia_version": "1.0"}), made(software={"enodia_version": "0.17.3"})),
        (made(software={"enodia_version": "0.9.1"}), made(software={"enodia_version": None})),
    ],
    ids=[
        "put right",
        "put right twice",
        "known",
        "coordinates",
        "coordinates of nobody knows what",
        "more coordinates",
        "gps with less of them",
        "gps",
        "clock",
        "streets",
        "later",
        "a first",
        "said",
    ],
)
def test_what_puts_one_placing_before_another(better, worse):
    assert precedence(better) > precedence(worse)


def bare(text, *corners):
    """A notebook with no coordinates at some of its corners, or at any where it is not said."""
    rows = [
        row.split(" @ ")[0] if not corners or row.split(" @ ")[0].endswith(corners) else row
        for row in text.splitlines()
    ]
    return "".join(f"{row}\n" for row in rows)


def located(mapa):
    return sum(one.place.coordinates is not None for one in read_map(mapa))


@pytest.mark.parametrize("before", [False, True], ids=["now", "from before sources"])
@pytest.mark.parametrize("text", [NOTEBOOK, RIGHT], ids=["the same", "another"])
def test_no_walk_loses_its_coordinates_to_a_notebook_with_none(text, before, walk, together):
    # As the notebook that a walk was noted in and the one that `--geocode` made of it are. Which
    # of the two it went by was a matter of their digests, and with that half of the maps of two
    # had not one place left, and were said to have each scan where it was.
    looked_up = walk("con")
    for number in range(4):
        note = walk(f"sin {number}", bare(text) + f"# {number}\n")
        if before:
            older(note)
        maps = [older(together(looked_up)) if before else looked_up, note]
        whole = in_every_order(together, *maps)
        assert located(whole) == 33 and set(places(whole).values()) == set(
            places(looked_up).values()
        )


def test_the_one_with_more_coordinates_has_the_whole_of_a_walk(walk, together):
    # Those of the last corner were not found the first time, and none of the block to it had any.
    first = walk("primera", bare(NOTEBOOK, "A y D"))
    then, none = walk("segunda"), walk("ninguna", bare(NOTEBOOK))
    assert [located(one) for one in (first, then, none)] == [20, 33, 0]
    assert in_every_order(together, first, none).read_bytes() == first.read_bytes()
    assert in_every_order(together, first, then, none).read_bytes() == then.read_bytes()


def test_what_became_of_the_coordinates_is_told(walk, together):
    has, none = walk("con"), walk("sin", bare(NOTEBOOK))
    there = "3f9a2c1d of 2026-09-05 was there already."
    now = "The map has 1 walk and 33 fingerprints now."
    # Where nothing came of it there is nothing to tell.
    same = "1 walk was there already, each scan where it is."
    assert told(together(has), none) == f"{same} {now}"
    assert told(together(none), none) == f"{same} {now}"
    assert told(together(none), has) == (
        f"{there} 33 of its 33 scans have coordinates now, which otro.jsonl has for them. {now}"
    )
    some = walk("algunas", bare(NOTEBOOK, "A y D"))
    assert "13 of its 33 scans have coordinates now, which" in told(together(some), has)
    # With `--replace` it is as somebody asked for it, and they may not know of these.
    lost = together(has)
    assert told(lost, none, instead=True) == (
        f"{there} 33 of its 33 scans had coordinates and have none now, as otro.jsonl has them. "
        f"{now}"
    )
    # And from then on that is what somebody said is right.
    assert told(lost, has) == (
        f"{there} 33 of its 33 scans have coordinates in otro.jsonl and none in the map: those "
        "were put in the place of the ones of otro.jsonl. --replace has them as otro.jsonl does. "
        f"{now}"
    )
    assert told(together(has), lost) == (
        f"{there} 33 of its 33 scans had coordinates and have none now, as otro.jsonl has them: "
        f"those were put in the place of the ones that the map had. {now}"
    )
    # Where they are in two places as well, why that is has been said by then.
    late = walk("tarde", bare(RIGHT))
    said = told(together(late), has)
    assert "They are where otro.jsonl has them now: more of those have coordinates. 33 of" in said
    walk("tarde bien", bare(RIGHT) + "# bien\n", into=late, instead=True)
    said = told(together(late), has)
    assert said.count("put right once") == 1 and said.endswith(
        "none in the map. --replace has them as otro.jsonl does. " + now
    )


def test_the_reason_of_the_most_of_the_scans_is_the_one_that_is_told(walk, together):
    # The longer half of the other was put right once, and the shorter one over that and again.
    half = "".join(NOTEBOOK.splitlines(keepends=True)[1:])
    parts = together(walk("ida", bare(FIRST_HALF)), walk("vuelta", bare(half)))
    walk("ida bien", bare(FIRST_HALF) + "# bien\n", into=parts, instead=True)
    for times in ("una", "otra"):
        walk(f"vuelta {times}", bare(half) + f"# {times} vez\n", into=parts, instead=True)
    assert sorted(one.replaced.times for one in read_sources(parts).values()) == [1, 3]
    lost = (
        "33 of its 33 scans had coordinates and have none now, as otro.jsonl has them: those were"
    )
    assert f"{lost} put right once, and the ones that the map had never." in told(
        walk("mia"), parts
    )


def test_a_scan_at_a_corner_is_in_one_place_with_no_coordinates_either(walk, together):
    # It is the last of a notebook that ends there, and the first of the next block in the other.
    whole, half = walk("entera", bare(NOTEBOOK)), walk("media", bare(FIRST_HALF))
    at_it = [places(one)[at(110)] for one in (whole, half)]
    assert [(one.name_from, one.name_to, one.fraction) for one in at_it] == [
        ("A y C", "A y D", 0.0),
        ("A y B", "A y C", 1.0),
    ]
    assert told(together(whole), half).startswith("1 walk was there already, each scan where")
    # By another name nothing says that it is one corner, and the first of all is at one that is.
    renamed = walk("otra", bare(FIRST_HALF).replace("A y C", "Avenida C esquina A"))
    assert "20 of its 33 scans in two places" in told(together(whole), renamed)
    # Nor is it one that is somewhere else in each of the two, for all that it is called the same.
    moved = walk("corrida", FIRST_HALF.replace("-34.900000, -56.199000", "-34.900800, -56.199000"))
    assert "20 of its 33 scans in two places" in told(together(walk("medida")), moved)
    assert places(moved)[at(110)].fraction == 1.0
    # And down one block that nobody measured a scan is in two places by how far down it is.
    late = told(together(whole), walk("bien", bare(RIGHT)))
    assert "and the two have 31 of its 33 scans in two places. " in late


def test_a_version_that_is_none_is_no_later_than_any(walk, together):
    # A map changes hands, and what it says is what somebody wrote there.
    none = source_to_json(made(software={}))
    for version in ("9" * 5000 + ".1", "mañana", 7, ["1.0"], "", "17"):
        said = {**none, "placed": {**none["placed"], "enodia_version": version}}
        assert precedence(source_from_json(said)) == precedence(source_from_json(none))
    mapa = walk("libreta")
    text = mapa.read_text(encoding="utf-8")
    source, *_ = lines(mapa)
    asked = f'"enodia_version": {json.dumps(source["placed"]["enodia_version"])}'
    assert asked in text
    mapa.write_text(text.replace(asked, f'"enodia_version": "{"9" * 5000}.1"'), encoding="utf-8")
    assert len(read_map(in_every_order(together, mapa, walk("bien", RIGHT)))) == 33


def test_one_placed_the_same_by_two_enodias_of_one_version_is_the_same_for_everybody(
    walk, together, tmp_path
):
    # Neither has a reason to go before the other, and nothing but the letters of the line of
    # its source tells them apart.
    one, other = walk("libreta"), tmp_path / "otra.jsonl"
    text = one.read_text(encoding="utf-8")
    asked = f'"git_commit": {json.dumps(lines(one)[0]["placed"]["git_commit"])}'
    assert text.count(asked) == 1
    other.write_text(text.replace(asked, f'"git_commit": "{"a" * 40}"'), encoding="utf-8")
    assert in_every_order(together, one, other).read_bytes() in (
        one.read_bytes(),
        other.read_bytes(),
    )
    # Where each of them has some of the walk, both are said, and each before what it has.
    for mapa, some in ((one, slice(9)), (other, slice(9, None))):
        source, *rows = mapa.read_bytes().splitlines(keepends=True)
        mapa.write_bytes(b"".join([source, *rows[some]]))
    assert in_every_order(together, one, other).read_bytes() == (
        one.read_bytes() + other.read_bytes()
    )


def test_the_walk_that_a_gps_placed_goes_before_the_one_of_the_clock(walk, together, tmp_path):
    clock = walk("libreta")
    by_gps = walk("con-gps", gps=GpsTrack(gps(tmp_path, route(STOPPED)), True))
    both = in_every_order(together, clock, by_gps)
    assert both.read_bytes() == by_gps.read_bytes()
    mapa = together(by_gps)
    said = format_merge("mapa.jsonl", merge_maps(mapa, [clock]))
    assert "They stay where the map has them: a GPS placed those.\n" in said


def test_the_one_along_the_streets_goes_before_the_one_in_a_straight_line(walk, together):
    straight, along = walk("recta"), walk("calles", streets=BENT)
    assert in_every_order(together, straight, along).read_bytes() == along.read_bytes()


# --- maps from before their walks had sources ----------------------------------


def test_a_map_that_says_nothing_of_its_walks_goes_in_and_says_that_it_does(walk, together):
    old, new = older(walk("vieja")), walk("martes", outing=OTHERS[0], day=1)
    before = old.read_bytes()
    whole = in_every_order(together, old)
    (source,) = read_sources(whole).values()
    assert source.says_nothing and source.outing == NAME
    assert {one.source for one in read_map(whole)} == {source.name}
    assert in_every_order(together, old, new).read_bytes() == whole.read_bytes() + new.read_bytes()
    # And all else that it said is as it was, to the last letter, with nothing more to say.
    assert not any("swept" in row or "cycle" in row for row in lines(whole) if "fraction" in row)
    assert older(whole).read_bytes() == before


def test_the_lines_that_two_maps_have_left_of_such_a_walk_are_known_again(walk, together):
    # Somebody took other lines out of each. Which placing of the walk they are by was told by
    # where all of them are, and the ones of the two were a third one once they were together.
    old = older(walk("vieja"))
    rows = old.read_bytes().splitlines(keepends=True)
    for many in (3, 9, 15, 20):
        one, other = together(), together()
        one.write_bytes(b"".join(rows[:many]))
        other.write_bytes(b"".join(rows[many:]))
        both = in_every_order(together, one, other)
        assert places(both) == places(old) and len(read_sources(both)) == 2
        assert len(read_map(in_every_order(together, both, one, old))) == 33


def test_what_names_a_source_that_is_not_in_the_map_goes_on_naming_it(walk, together):
    # Somebody took the line of it out, and the map of somebody else has it.
    mapa, cut = walk("libreta"), together()
    cut.write_bytes(b"".join(mapa.read_bytes().splitlines(keepends=True)[1:]))
    alone = in_every_order(together, cut)
    assert {one.source for one in read_map(alone)} == set(read_sources(mapa))
    assert set(read_sources(alone)) == set(read_sources(mapa))
    assert in_every_order(together, cut, alone, mapa).read_bytes() == mapa.read_bytes()


def test_a_walk_of_an_old_map_put_right_by_another_stays_so_as_any_other(walk, together):
    # Neither says how it was placed, but the name that the walk gave itself is in both.
    old, half = older(walk("entera")), older(walk("media", FIRST_HALF.replace("A y C", "A y Z")))
    right = together(old)
    (merged,) = merge_maps(right, [half], instead=True)
    assert (merged.walks[0].gone, merged.fingerprints) == (12, 21)
    assert in_every_order(together, right, old, half).read_bytes() == right.read_bytes()


def test_a_walk_that_one_map_says_the_log_of_is_that_one_in_the_other_too(walk, together):
    known = walk("libreta")
    old = older(together(known))
    assert in_every_order(together, old, known).read_bytes() == known.read_bytes()
    mapa = together(old)
    (merged,) = merge_maps(mapa, [known])
    # They are the same places, and it is not to be said that anything moved.
    assert merged.walks[0].elsewhere == 0 and merged.walks[0].known
    assert "1 walk was there already, each scan where it is." in format_merge("m", [merged])


def test_the_copy_that_says_more_of_each_scan_is_the_one_that_goes_in(walk, together):
    # Before 0.9.0 a map did not say which channel each network was on.
    late = older(walk("libreta"))
    early = older(together(late), "frequency")
    assert "frequency" not in early.read_text(encoding="utf-8")
    assert in_every_order(together, early, late).read_bytes() == together(late).read_bytes()
    # And one that lost some of its lines is no reason for another to lose them.
    first, *_ = lines(late)
    some = together()
    some.write_text(f"{one_line(first)}\n", encoding="utf-8")
    assert len(read_map(in_every_order(together, some, late))) == 33


def test_what_is_left_of_a_walk_that_says_nothing_is_called_what_the_whole_was(walk, together):
    # It is told from another placing of it by where its scans are, and some of those went.
    old = older(walk("vieja"))
    half = walk("media", FIRST_HALF)
    (name,), (by_half,) = read_sources(together(old)), read_sources(half)
    both = in_every_order(together, old, half)
    assert Counter(one.source for one in read_map(both)) == {by_half: 21, name: 12}
    # And with the whole of it once more it is that one.
    rows = both.read_bytes().splitlines(keepends=True)
    rest = together()
    rest.write_bytes(b"".join(row for row in rows if name.encode() in row))
    assert len(read_map(rest)) == 12
    assert in_every_order(together, old, rest).read_bytes() == together(old).read_bytes()


def test_what_nothing_says_the_walk_of_has_no_scan_that_is_nowhere(walk, together):
    # In maps that say nothing of their walks, one that gave itself no name. What was put right
    # said that twelve of its scans have no place. With the rest of them by one put right twice
    # nothing was left to say of which walk, and a copy from before had them back if it went
    # last of the three.
    old = older(walk("vieja", outing=""))
    first, *rest = (
        older(walk(name, FIRST_HALF.replace("A y C", name), outing=""))
        for name in ("A y C", "A y D", "A y E")
    )
    once, twice = together(old), together(first)
    (merged,) = merge_maps(once, [first], instead=True)
    assert (merged.walks[0].gone, merged.fingerprints) == (0, 33)
    for one in rest:
        merge_maps(twice, [one], instead=True)
    replaced = [
        one.replaced
        for mapa in (once, twice)
        for one in read_sources(mapa).values()
        if one.replaced
    ]
    assert [(one.times, one.dropped) for one in replaced] == [(1, ()), (2, ())]
    both = in_every_order(together, once, twice, old)
    # Each of them is the same corner of the ground, and what is asked is by which the file has it.
    said = [one.as_written.place.name_to for one in read_map(both)]
    assert Counter(said) == {"A y E": 21, "A y D": 12}
    # And one that says it all the same, which no Enodia writes, is not gone by.
    rows = lines(once)
    (source,) = (row for row in rows if "replaced" in row)
    source["replaced"]["dropped"] = [[at(115).isoformat(), at(170).isoformat()]]
    once.write_text("".join(f"{one_line(row)}\n" for row in rows), encoding="utf-8")
    assert in_every_order(together, once, twice, old).read_bytes() == both.read_bytes()
    mapa = walk("bien", outing="", into=once, instead=True)
    assert len(read_map(mapa)) == 33 and len(read_sources(mapa)) == 1


@pytest.mark.parametrize("change", [("17:01:50", "17:01:20"), ("17:00:10", "17:00:30")])
def test_a_walk_that_gave_itself_no_name_is_known_by_its_log(change, walk, together):
    # What a map calls it is when its first scan with a place was, which changes with the time
    # of the first corner.
    was = walk("tarde", outing="")
    right = together(was)
    walk("bien", NOTEBOOK.replace(*change), outing="", into=right, instead=True)
    both = in_every_order(together, was, right)
    assert both.read_bytes() == right.read_bytes()
    many = 33 if change[0] == "17:01:50" else 29
    assert len(read_map(both)) == len({one.time for one in read_map(both)}) == many
    # Another one of the same hour is another walk, by its log.
    records = scans("", **MADE_WITH)
    records[3]["networks"].pop()
    other = walk("otra", outing=None, records=records)
    assert len(read_map(in_every_order(together, right, other))) == many + 33


@pytest.mark.parametrize("outing", ["", f"{at(0).isoformat()}/{NAME}"], ids=["no walk", "a walk"])
@pytest.mark.parametrize("when", [None, at(0)], ids=["no time", "a time"])
def test_what_does_not_say_which_scan_it_is_is_there_once(when, outing, walk, together, tmp_path):
    # Another program wrote it. Each time that its map was put in it was there once more.
    here = Place("A y B", "A y C", 0.5, None, None, 100.0)
    network = SeenNetwork("Red", "02:00:00:00:00:01", None, 2412, -60, None)
    odd = [
        Fingerprint(replace(here, fraction=one), (network,), outing, outing, when)
        for one in (0.2, 0.7)
    ]
    if outing and when:
        pytest.skip("that says which scan it is")
    first, second = tmp_path / "una.jsonl", tmp_path / "dos.jsonl"
    write_map(first, [odd[0], *odd, odd[0]])
    write_map(second, odd[1:])
    both = in_every_order(together, first, second)
    assert len(read_map(both)) == 2 and len(read_sources(both)) == 1
    came = "1 scan that the map did not have came in. The map has 1 walk and 2 fingerprints now."
    if outing:
        assert told(together(second), first) == f"3f9a2c1d was there already. {came}"
    # In the words of yet another one, and with what may be found out of a scan since.
    again = tmp_path / "en otro orden.jsonl"
    rows = [one | ({"swept": [2412]} if "fraction" in one else {}) for one in lines(both)]
    again.write_text("".join(f"{json.dumps(one, sort_keys=True)}\n" for one in rows), "utf-8")
    assert len(read_map(in_every_order(together, both, again))) == 2
    # And beside the walks of another, or among the scans of one.
    mapa = older(walk("libreta"))
    mixed = tmp_path / "mezcla.jsonl"
    rows = mapa.read_bytes().splitlines(keepends=True)
    mixed.write_bytes(
        b"".join([*rows[:9], *first.read_bytes().splitlines(keepends=True)[:1], *rows[9:]])
    )
    whole = in_every_order(together, mapa, first, mixed)
    assert len(read_map(whole)) == 35 and len(read_sources(whole)) == 2
    named = together(mixed, given_by="Ana")
    # What is of no walk is from nobody, since nothing could say it of the same in another map.
    for one in read_sources(named).values():
        assert one.given_by == (("Ana",) if one.outing else ())
    assert len(read_map(in_every_order(together, named, mixed, mapa))) == 34


# --- two scans of one second ---------------------------------------------------

# A log says when to the second if it is from before Enodia 0.11.0 or was made to share, and the
# second outing of Dolores has two scans in 199 of those. For a while a scan was known by its
# walk and its second, and of two that were in one apart from each other a map had one.


@pytest.mark.parametrize(
    "what, lost",
    [("", range(0)), ("cycle", range(0, 34, 2)), ("cycle", range(34)), ("outing", range(34))],
    ids=["", "some with no cycle", "with no cycle", "with no outing"],
)
def test_a_walk_is_read_as_many_times_as_it_was_put_in_the_map(what, lost, walk):
    # Two scans of one second are of one of those times, whether they say which of the two each
    # is or not, and so are the ones of which only their source says what walk they are of.
    source, *prints = lines(walk("rapida", records=two_a_second()))
    for which in lost:
        del prints[which][what]
    written = "".join(f"{json.dumps(one)}\n" for one in (source, *prints)).encode()
    for times in (1, 2):  # as it is, and after `cat`
        placed, others = read_placed("mapa.jsonl", map_rows(times * written))
        assert [how_many([one]) for one in placed] == times * [34] and others == []


@pytest.mark.parametrize("instead", [False, True], ids=["", "replace"])
def test_a_walk_cut_between_two_scans_of_one_second_is_whole_again(instead, walk, together):
    # With --replace all that the map had of the walk went out, for that one second: 334 of the
    # 2,507 scans of that outing were left.
    mapa = walk("rapida", records=two_a_second())
    assert list(by_cycle(mapa)) == list(range(3, 37))
    for many in range(1, 34, 2):
        parts = in_two(together, mapa, many)
        if not instead:
            assert in_every_order(together, *parts).read_bytes() == mapa.read_bytes()
        for mine, theirs in permutations(parts):
            both = together(mine)
            (merged,) = merge_maps(both, [theirs], instead)
            assert both.read_bytes() == mapa.read_bytes()
            (one,) = merged.walks
            assert (one.known, one.came) == (True, len(read_map(theirs)))
            assert (one.gone, one.elsewhere, one.fingerprints) == (0, 0, 34)


def test_two_scans_of_one_second_with_no_cycle_are_told_apart_by_what_they_heard(walk, together):
    # No map up to Enodia 0.16.0 has the cycle of a scan. Two that heard the same are then one
    # line twice, or two, and nobody can say which.
    old = older(walk("rapida", records=two_a_second()))
    heard = [{(n.key, n.signal_dbm) for n in one.networks} for one in read_map(old)]
    alike = [many for many in range(1, 34, 2) if heard[many - 1] == heard[many]]
    assert 3 <= len(alike) <= 6
    for many in range(1, 34, 2):
        both = in_every_order(together, *in_two(together, old, many))
        assert len(read_map(both)) == (33 if many in alike else 34)
        # Whatever was heard in it is still there, and the whole map has nothing to add but the
        # one that could not be told from the other.
        assert {(one.time, n.key) for one in read_map(both) for n in one.networks} == {
            (one.time, n.key) for one in read_map(old) for n in one.networks
        }
        assert len(read_map(in_every_order(together, both, old))) in (len(read_map(both)), 34)


@pytest.mark.parametrize("many", [4, 18, 30])
def test_a_scan_with_no_cycle_is_in_one_place_where_two_copies_of_its_walk_meet(
    many, walk, together
):
    # The one has what there was of the walk up to a second, and the other from it on, by another
    # notebook. That is no going back in time, and the map had that scan where each of them did.
    one, other = older(walk("una")), older(walk("otra", RIGHT))
    rows = [mapa.read_bytes().splitlines(keepends=True) for mapa in (one, other)]
    both = together()
    both.write_bytes(b"".join([*rows[0][:many], *rows[1][many - 1 :]]))
    there = [places(mapa) for mapa in (one, other, in_every_order(together, both))]
    assert [len(each) for each in there] == [33] * 3
    for nth, (mine, theirs, found) in enumerate(zip(*(e.values() for e in there), strict=True), 1):
        assert found in ((mine, theirs) if nth == many else (mine,) if nth < many else (theirs,))


def test_each_of_the_two_of_the_second_where_two_copies_meet_is_there_once(walk, together):
    # Of the last two of the one it is the first that the other begins with. Not at either end of
    # the walk, where both have it at the one corner, and once more is as good as another scan.
    one = older(walk("una", records=two_a_second()))
    rows = [
        mapa.read_bytes().splitlines(keepends=True) for mapa in (one, older(walk("otra", RIGHT)))
    ]
    heard = Counter((scan.time, scan.heard) for scan in read_map(one))
    for many in range(4, 34, 2):
        both = together()
        both.write_bytes(b"".join([*rows[0][:many], *rows[1][many - 2 :]]))
        found = read_map(in_every_order(together, both))
        assert Counter((scan.time, scan.heard) for scan in found) == heard


def test_two_of_one_second_that_are_not_in_one_place_are_two_and_of_one_copy(walk, together):
    # By the networks they are not, but for the pairs that heard the same. And of two that heard
    # nothing no more is known.
    old = older(walk("rapida", records=two_a_second(), by_movement=True))
    there = [(one.time, one.place.fraction) for one in read_map(old)]
    assert (len(there), len(set(there)), len(dict(there))) == (34, 28, 17)
    alone = in_every_order(together, old)
    assert len(read_map(alone)) == 34 and len(read_sources(alone)) == 1
    rows = [{**one, "networks": []} for one in lines(old)]
    old.write_text("".join(f"{one_line(one)}\n" for one in rows), encoding="utf-8")
    alone = in_every_order(together, old)
    assert len(read_map(alone)) == 34 and len(read_sources(alone)) == 1


def test_the_lines_of_a_map_in_another_order_are_the_map(walk, together):
    # The two of each second the other way round, or all of them by their letters, as `sort`
    # has them. The second outing of Dolores lost 199 scans so, and nothing said it.
    mapa = walk("rapida", records=two_a_second())
    said, *rows = mapa.read_bytes().splitlines(keepends=True)
    turned = [row for two in zip(rows[1::2], rows[::2], strict=True) for row in two]
    for order in (turned, sorted(rows), rows[::-1]):
        other = together()
        other.write_bytes(b"".join([said, *order]))
        assert in_every_order(together, other).read_bytes() == mapa.read_bytes()
        assert merge_maps(other, [mapa])[0].again == 0


def test_of_two_placings_a_scan_is_by_the_better_of_the_ones_that_have_it(walk, together):
    # A line was taken out of the one put right: one of two of a second, where they heard the
    # same (10 is with 9) and where they did not (24, with 23). It is as the other has it.
    was = walk("tarde", records=two_a_second())
    right = together(was)
    walk("bien", RIGHT, into=right, instead=True)
    (old,), (new,) = read_sources(was), read_sources(right)
    assert in_every_order(together, was, right).read_bytes() == right.read_bytes()
    said, *rows = right.read_bytes().splitlines(keepends=True)
    for out in (10, 24):
        some = together()
        some.write_bytes(
            b"".join([said, *(row for row in rows if f'"cycle": {out},'.encode() not in row[:300])])
        )
        assert set(by_cycle(right)) - set(by_cycle(some)) == {out}
        both = in_every_order(together, some, was)
        assert by_cycle(both) == by_cycle(right) | {out: by_cycle(was)[out]}
        assert by_cycle(both)[out][0] == old != new
        assert doubled_walks(read_map(both)) == []
        assert in_every_order(together, both, right).read_bytes() == right.read_bytes()


@pytest.mark.parametrize("without", [(), ("frequency",)], ids=["0.16.0", "0.8.0"])
def test_what_was_put_right_is_not_undone_by_a_map_with_no_cycles(without, walk, together):
    # Which scan each of its own is can only be told by what it heard, two in each second.
    was = walk("tarde", records=two_a_second())
    right = together(was)
    walk("bien", RIGHT, into=right, instead=True)
    old = older(was, *without)
    assert in_every_order(together, old, right).read_bytes() == right.read_bytes()
    assert merge_maps(together(right), [old])[0].walks[0].came == 0


def test_a_map_from_before_a_scan_was_filled_in_has_the_same_scans(walk, together):
    # Before 0.7.0 a scan that swept some of the channels went into a map with what it heard on
    # those, and since then with what was in view on the rest as well.
    mapa = walk("rapida", records=two_a_second())
    old = older(together(mapa), "frequency")
    rows = lines(old)
    for row, one in zip(rows, lines(mapa)[1:], strict=True):
        row["networks"] = [
            network
            for network, now in zip(row["networks"], one["networks"], strict=True)
            if "cycle" not in now
        ]
    old.write_text("".join(f"{one_line(row)}\n" for row in rows), encoding="utf-8")
    assert sum(len(row["networks"]) for row in rows) < sum(
        len(one.networks) for one in read_map(mapa)
    )
    assert in_every_order(together, old, mapa).read_bytes() == mapa.read_bytes()
    # And the other way round, where somebody has it that the older one is right.
    both = together(mapa)
    ((one,),) = (merged.walks for merged in merge_maps(both, [old], instead=True))
    assert (one.fingerprints, one.came, one.gone) == (34, 0, 0)
    heard = [{(one.time, one.heard) for one in read_map(each)} for each in (both, old, mapa)]
    assert heard[0] == heard[1] != heard[2]
    assert in_every_order(together, both, mapa).read_bytes() == both.read_bytes()


def test_each_scan_of_a_second_is_as_the_copy_that_says_more_of_it_has_it(walk, together):
    # One of them says the channels and lost a line, and the other has every line and no channel.
    old = walk("rapida", records=two_a_second())
    late = together(older(old))
    early = together(older(together(late), "frequency"))
    assert list(read_sources(late)) == list(read_sources(early))
    said, *rows = late.read_bytes().splitlines(keepends=True)
    out = 21
    late.write_bytes(b"".join([said, *rows[:out], *rows[out + 1 :]]))
    both = in_every_order(together, late, early)
    assert len(read_map(both)) == 34
    without = [row for row in lines(both)[1:] if "frequency" not in row["networks"][0]]
    (bare,) = without
    assert bare["time"] == json.loads(rows[out])["time"]


@pytest.mark.parametrize("part, other", [(21, 22), (22, 21)], ids=["first", "second"])
@pytest.mark.parametrize("without", [(), ("frequency",)], ids=["0.16.0", "0.8.0"])
def test_each_of_two_is_set_against_its_own_where_one_heard_a_part_of_the_other(
    without, part, other, walk, together
):
    # With no cycle to say it, and no channel, either could be the other's in a map with a line
    # less, and it is the one that heard the most of it that is looked for first.
    whole = together(older(walk("rapida", records=two_a_second()), *without))
    rows = lines(whole)
    rows[part]["networks"] = rows[other]["networks"][:1]
    assert rows[part]["time"] == rows[other]["time"] and len(rows[other]["networks"]) > 1
    less = together()
    for path, some in ((whole, rows), (less, [*rows[:part], *rows[part + 1 :]])):
        path.write_text("".join(f"{one_line(row)}\n" for row in some), encoding="utf-8")
    both = in_every_order(together, whole, less)
    assert both.read_bytes() == in_every_order(together, whole).read_bytes()
    assert sorted(map(one_line, lines(both))) == sorted(map(one_line, rows))


def test_a_scan_that_heard_a_part_of_what_another_did_is_still_another(walk, together):
    # A map from Enodia 0.16.0 has the two, and one with cycles lost the one that heard less. Its
    # other one was taken for both of them, though a scan has all that it heard since 0.7.0.
    now, old = walk("rapida", records=two_a_second()), together()
    said, *rows = lines(now)
    rows[21]["networks"] = rows[20]["networks"][:1]
    assert rows[20]["time"] == rows[21]["time"] and len(rows[20]["networks"]) > 1
    for path, some in ((old, rows), (now, [*rows[:21], *rows[22:]])):
        path.write_text("".join(f"{one_line(row)}\n" for row in [said, *some]), encoding="utf-8")
    both = read_map(in_every_order(together, now, older(old)))
    assert len(both) == 34
    (one,) = (each for each in both if each.cycle is None)
    assert [network.bssid for network in one.networks] == [rows[20]["networks"][0]["bssid"]]


def test_with_replace_a_scan_that_theirs_lost_has_no_place_though_its_second_has(walk, together):
    # Theirs is of a log with a line less. What it says that has no place is a second, and that
    # is of the scans of any other but its own, or the copy from before had the lost one back.
    records = two_a_second()
    was = walk("tarde", records=records)
    lost = [one for one in records if one["cycle"] != 24]
    theirs = walk("bien", RIGHT, outing=None, records=lost)
    mapa = together(was)
    (merged,) = merge_maps(mapa, [theirs], instead=True)
    (one,) = merged.walks
    assert (one.gone, one.came, one.fingerprints) == (1, 0, 33)
    assert by_cycle(mapa) == by_cycle(theirs) and 24 not in by_cycle(mapa)
    (source,) = read_sources(mapa).values()
    assert source.replaced.dropped == ((at(110), at(110)),)
    assert in_every_order(together, mapa, was, theirs).read_bytes() == mapa.read_bytes()


@pytest.mark.parametrize("note", range(4))
def test_with_replace_a_scan_that_theirs_lost_takes_no_other_with_it(note, walk, together):
    # Theirs has the walk by a notebook for each half, and the one with nothing in that second
    # said that it was nowhere. Which of the two goes before is told by what they are called.
    mine = walk("mia", RIGHT, records=two_a_second())
    theirs = walk("ida", FIRST_HALF)
    walk("vuelta", f"{SECOND_HALF}# {note}\n", into=theirs)
    rows = theirs.read_bytes().splitlines(keepends=True)
    theirs.write_bytes(b"".join(row for row in rows if b'"cycle": 30,' not in row[:300]))
    assert by_cycle(mine).keys() - by_cycle(theirs).keys() == {30}
    mapa = together(mine)
    merge_maps(mapa, [theirs], instead=True)
    assert by_cycle(mapa) == by_cycle(theirs)
    assert in_every_order(together, mapa, mine, theirs).read_bytes() == mapa.read_bytes()


def test_past_where_two_notebooks_meet_a_scan_is_on_its_own_block(walk, together):
    # The one with the coordinates has a shop half way down the first block and ends at the second
    # corner, and the other goes on from there. The second block of each is another, and as one
    # pass of that number they were one look: five seconds past the corner the answer was on the
    # way from the shop, where the walk no longer was.
    first, second, _ = NOTEBOOK.splitlines()
    shop = "17:01:00 El almacén @ -34.900000, -56.199500"
    bare = "".join(f"{line.partition(' @')[0]}\n" for line in NOTEBOOK.splitlines())
    mapa = together(walk("corta", f"{first}\n{shop}\n{second}\n"), walk("larga", bare))
    known = read_map(mapa)
    assert [one.walk.rpartition("#")[2] for one in known] == [*"0" * 10, *"1" * 11, *"2" * 12]
    past = known[21:]
    assert {one.place.key for one in past} == {("a y c", "a y d")}
    assert all(locate_scan(known, one.networks).place.key == one.place.key for one in past)


@pytest.mark.parametrize("twice", [False, True], ids=["", "cat"])
def test_a_scan_that_nothing_can_be_said_of_is_where_it_was(twice, walk, together):
    # The walk is by two notebooks, which somebody cut between the two scans of one second, and
    # the first is put right and ends before that. It cannot say that the second has no place,
    # since one of the two has it by the other notebook. The one beside it was taken out all the
    # same, and the map from before brought it back.
    records = two_a_second()
    first = walk("ida", records=records)
    second = walk("vuelta", RIGHT, into=together(first), instead=True, records=records)
    ends = max(by_cycle(walk("corta", FIRST_HALF, records=records)))
    cut = ends + 1
    parts = in_two(together, first, cut - 2)[0], in_two(together, second, cut - 2)[1]
    mapa = together(*parts)
    was, theirs = by_cycle(mapa), read_sources(second).keys()
    assert {cycle for cycle, (name, _) in was.items() if name in theirs} == set(range(cut + 1, 37))
    if twice:  # with the scans of the other notebook by the first as well
        mapa.write_bytes(first.read_bytes() + parts[1].read_bytes())
    before = together()
    before.write_bytes(mapa.read_bytes())
    walk("corta", FIRST_HALF, into=mapa, instead=True, records=records)
    now = by_cycle(mapa)
    assert now.keys() == was.keys()
    moved = {cycle for cycle in now if now[cycle] != was[cycle]}
    assert moved == set(range(3, ends + 1)) and now[cut] == was[cut]
    once = together(mapa, mapa)
    assert in_every_order(together, mapa, before).read_bytes() == once.read_bytes()


# --- what else there may be in the file ----------------------------------------


def test_what_other_programs_left_in_a_map_stays_in_it(walk, together):
    one, other = walk("lunes"), walk("martes", outing=OTHERS[0], day=1)
    left = b'{"note": "caf\xe9"}\n', b"nada\n", b'{"a": 1}\n'
    one.write_bytes(left[1] + one.read_bytes() + left[0])
    other.write_bytes(other.read_bytes() + left[2] + left[1])
    whole = in_every_order(together, one, other).read_bytes()
    assert whole.endswith(b"".join(sorted(left)))
    assert whole.count(b"nada\n") == 1 and len(map_in(whole)[0]) == 66


@pytest.mark.parametrize("name", [b"Caf\xe9", b"Red \xf0\x9f\x98"], ids=["letter", "cut"])
def test_a_name_with_a_byte_that_is_no_text_is_no_obstacle(name, walk, together):
    # Thirty-two bytes are all that one takes, and the last letter may be left in the middle.
    # What was going to be written was read with the byte in it, and it did not say the same.
    old, other = older(walk("vieja")), walk("martes", outing=OTHERS[0], day=1)
    for one in (old, other):
        one.write_bytes(one.read_bytes().replace(b'"Red"', b'"' + name + b'"'))
    heard = [as_it_was(one) for one in (old, other)]
    called = {n.ssid for one in (old, other) for each in read_map(one) for n in each.networks}
    whole = in_every_order(together, old, other)
    assert as_it_was(whole) == heard[0] + heard[1]
    assert {n.ssid for one in read_map(whole) for n in one.networks} == called
    assert called == {name.decode("utf-8", "replace")} and next(iter(called)).count("\ufffd") == 1
    # What did not have to be written again has it as it was.
    assert whole.read_bytes().count(name) == other.read_bytes().count(name) > 33


def test_a_field_that_nobody_here_knows_stays_with_its_scan(walk, together):
    # In a map that says nothing of its walks, whose lines are written again to name a source.
    old = older(walk("vieja"))
    first, *rest = lines(old)
    first["weather"] = "llovizna"
    first["networks"][0]["vendor"] = "x"
    old.write_text("".join(f"{one_line(one)}\n" for one in (first, *rest)), encoding="utf-8")
    before = as_it_was(old)
    mapa = together(old, given_by="Ana")
    source, row, *_ = lines(mapa)
    assert source["given_by"] == ["Ana"] and row["source"] == source["source"]
    assert row["weather"] == "llovizna" and row["networks"][0]["vendor"] == "x"
    assert as_it_was(mapa) == before


def test_a_map_that_a_later_enodia_made_is_for_that_one_to_put_together(walk, together):
    # It may say of a scan what this one would not know to look at.
    mine, theirs = walk("mia"), walk("suya", RIGHT)
    theirs.write_text(
        theirs.read_text(encoding="utf-8").replace('"schema": 2', '"schema": 3'), encoding="utf-8"
    )
    before = mine.read_bytes()
    with pytest.raises(MapError, match="a later Enodia made it"):
        merge_maps(mine, [theirs])
    with pytest.raises(MapError, match="a later Enodia made it"):
        merge_maps(theirs, [mine])
    assert mine.read_bytes() == before


def test_a_map_that_would_not_say_the_same_is_not_written(walk, tmp_path, monkeypatch):
    # The last thing before the file is replaced, for whatever nobody thought of.
    mapa, old = walk("mia", outing=OTHERS[0], day=1), older(walk("vieja"))
    before = mapa.read_bytes()
    monkeypatch.setattr(placings, "completed", lambda says, one, usual: {**says, "fraction": 0})
    with pytest.raises(MapError, match="left as it was"):
        merge_maps(mapa, [old], given_by="Ana")
    assert mapa.read_bytes() == before
    assert not [one for one in tmp_path.iterdir() if ".tmp" in one.name]


# --- whose access points go by other names -------------------------------------


def heard_as(path, addresses, key=None, outing=OTHERS[0]):
    """A map of one walk whose access points go by these names, under a key that it says."""
    source = Source(outing[-1] * 16, outing, FileRead("a.jsonl", "a" * 64), PLACED, pseudonyms=key)
    networks = tuple(SeenNetwork("", one, None, 2412, -60, None) for one in addresses)
    place, name = Place("A y B", "A y C", 0.5, None, None, 100.0), f"{at(0).isoformat()}/{outing}"
    one = Fingerprint(place, networks, name, f"{name}#0", at(0), source.name, 1)
    write_map(path, [one], sources=[source])
    return path


NAMES = ("ap-0123456789ab", "ap-ba9876543210")
ADDRESSES = ("00:00:5e:00:53:01", "00:00:5e:00:53:02")


@pytest.mark.parametrize(
    ("mine", "theirs", "said"),
    [
        (
            (NAMES, "key-000000000001"),
            (NAMES, "key-000000000002"),
            "go by names made with key-000000000002, and those of {} by names made with key-0",
        ),
        (
            (ADDRESSES, None),
            (NAMES, "key-000000000002"),
            "go by names given by --export-public, and those of {} by addresses",
        ),
        ((NAMES, None), (ADDRESSES, None), "go by addresses, and those of {} by names given by"),
        # Names made to look like addresses are of a key, and tell no more by what they look like.
        (
            (ADDRESSES, "key-000000000001"),
            (ADDRESSES, "key-000000000002"),
            "go by names made with key-000000000002, and those of {}",
        ),
    ],
    ids=["two keys", "one key", "as they look", "mac shaped"],
)
def test_maps_whose_access_points_can_never_be_the_same_stay_two(mine, theirs, said, tmp_path):
    one = heard_as(tmp_path / "una.jsonl", *mine)
    other = heard_as(tmp_path / "otra.jsonl", *theirs, outing=OTHERS[1])
    before = one.read_bytes()
    with pytest.raises(MapError) as error:
        merge_maps(one, [other])
    assert f"the access points of {other} {said.format(one)}" in str(error.value)
    assert one.read_bytes() == before
    # Nor does a walk go into such a map by itself.
    (print_,), sources = read_map(other), read_sources(other)
    with pytest.raises(OtherNamesError, match="It goes into a map of its own"):
        write_map(one, [print_], sources=sources.values())
    assert one.read_bytes() == before


@pytest.mark.parametrize(
    ("mine", "theirs"),
    [
        ((NAMES, "key-000000000001"), (NAMES, "key-000000000001")),
        # An export by 0.16.0 does not say which key, and it may be the same.
        ((NAMES, None), (NAMES, "key-000000000001")),
        ((ADDRESSES, None), (ADDRESSES, None)),
        # And of what looks like neither there is nothing to say.
        ((("raro",), None), (NAMES, "key-000000000001")),
    ],
)
def test_the_ones_that_may_be_the_same_are_put_together(mine, theirs, tmp_path, together):
    one = heard_as(tmp_path / "una.jsonl", *mine)
    other = heard_as(tmp_path / "otra.jsonl", *theirs, outing=OTHERS[1])
    assert len(read_map(in_every_order(together, one, other))) == 2


def test_maps_that_a_third_one_has_something_in_common_with_go_together(tmp_path, together):
    # Two of these have nothing in common, and the last was put together with cat out of both.
    one = heard_as(tmp_path / "una.jsonl", NAMES, "key-000000000001")
    other = heard_as(tmp_path / "otra.jsonl", NAMES, "key-000000000002", OTHERS[1])
    both = tmp_path / "ambas.jsonl"
    both.write_bytes(one.read_bytes() + other.read_bytes())
    mapa = together()
    merge_maps(mapa, [one, other, both])
    assert mapa.read_bytes() == together(both, one, other).read_bytes()


# --- who a walk is from --------------------------------------------------------


def test_a_map_says_who_the_walks_that_were_put_in_it_are_from(walk, together):
    mine = walk("mia")
    theirs = walk("suya", outing=OTHERS[0], day=1)
    mapa = together(mine)
    (merged,) = merge_maps(mapa, [theirs], given_by="María")
    assert merged.walks[0].given_by == ("María",)
    assert [one.given_by for one in read_sources(mapa).values()] == [(), ("María",)]
    # Whoever has it from here has it from them.
    assert [one.given_by for one in read_sources(together(mapa, mine)).values()] == [
        (),
        ("María",),
    ]
    # One that was there already, or that says who it is from, is not from who gave the map.
    other = together(mapa)
    merge_maps(other, [mapa, mine], given_by="Berta")
    assert other.read_bytes() == mapa.read_bytes()
    assert together(mapa, given_by="Berta").read_text(encoding="utf-8").count("Berta") == 1
    # With both, both.
    ana = together(theirs, given_by="Ana")
    both = in_every_order(together, mapa, ana)
    assert [one.given_by for one in read_sources(both).values()] == [(), ("Ana", "María")]
    # In the order of the letters, and not in one that is another each time that Enodia runs.
    names = ("Zoe", "Ana", "Hugo", "Inés", "Bruno", "Olga", "Elsa")
    each = [together(theirs, given_by=one) for one in names]
    both = together(*each)
    assert lines(both)[0]["given_by"] == sorted(names)
    assert both.read_bytes() == together(*each[::-1]).read_bytes()


def test_who_a_walk_is_from_stays_when_it_is_put_right(walk, together):
    mapa = walk("suya", given_by="María")
    assert lines(mapa)[0]["given_by"] == ["María"]
    walk("bien", RIGHT, into=mapa, instead=True)
    (source,) = read_sources(mapa).values()
    assert source.given_by == ("María",) and source.replaced.times == 1
    # And it can be said of one that is there, as it is, without moving anything.
    mine = walk("mia")
    was = read_map(mine)
    walk("mia", into=mine, instead=True, given_by="Ana")
    (source,) = read_sources(mine).values()
    assert (source.given_by, source.replaced) == (("Ana",), None) and read_map(mine) == was
    # It is of the walk, whichever of its placings goes in.
    both = in_every_order(together, mapa, mine)
    assert read_map(both) == read_map(mapa)
    assert [one.given_by for one in read_sources(both).values()] == [("Ana", "María")]


# --- a map that has a walk twice, put into itself ------------------------------


def test_a_map_put_together_with_cat_has_each_scan_once_when_it_is_put_into_itself(walk, together):
    was, right = walk("tarde"), walk("bien", RIGHT)
    mapa = together()
    mapa.write_bytes(was.read_bytes() + right.read_bytes())
    assert doubled_walks(read_map(mapa))
    (merged,) = merge_maps(mapa, [mapa])
    assert merged.again == 33 and mapa.read_bytes() == together(was, right).read_bytes()
    assert format_merge("mapa.jsonl", [replace(merged, path="mapa.jsonl")]) == (
        """\
mapa.jsonl put in mapa.jsonl:
  The map had scans more than once: 33 fingerprints went out of it, and each is in it once
  now.
  1 walk was there already, each scan where it is.
  The map has 1 walk and 33 fingerprints now."""
    )
    # Twice the same goes in once as well, which is said once.
    mapa.write_bytes(was.read_bytes() * 2)
    assert [one.again for one in merge_maps(mapa, [mapa, was])] == [33, 0]
    assert mapa.read_bytes() == was.read_bytes()
    # And so it does with no line to say where either of the two is from.
    old = older(together(was))
    mapa.write_bytes(old.read_bytes() * 2)
    assert merge_maps(mapa, [mapa])[0].again == 33
    assert mapa.read_bytes() == together(old).read_bytes()


def test_a_walk_of_one_second_is_told_from_a_copy_of_it_by_its_cycles(tmp_path, together):
    # The scans of a copy go back in time where it begins, but for those of a walk like this.
    source = Source("e" * 16, NAME, LOG, PLACED)
    name = f"{at(0).isoformat()}/{NAME}"
    one = Fingerprint(Place("A y B", "A y C", 0.5), (), name, f"{name}#0", at(0), source.name, 3)
    mapa = tmp_path / "mapa.jsonl"
    write_map(mapa, [one, replace(one, cycle=4)], sources=[source])
    once = mapa.read_bytes()
    assert together(mapa).read_bytes() == once
    source_line, *rows = once.splitlines(keepends=True)
    for copy in (once, b"".join(rows)):  # with a line of its own for its source, and with none
        mapa.write_bytes(source_line + b"".join(rows) + copy)
        assert merge_maps(mapa, [mapa])[0].again == 2 and mapa.read_bytes() == once
    # With a single scan nothing goes back, and the number of its cycle is there once more.
    mapa.write_bytes(source_line + rows[0] * 2)
    assert merge_maps(mapa, [mapa])[0].again == 1 and mapa.read_bytes() == source_line + rows[0]
    # A map from before there were cycles has two scans of one second as two lines alike.
    old = tmp_path / "vieja.jsonl"
    write_map(old, [replace(one, source="", cycle=None)] * 2)
    assert len(read_map(in_every_order(together, old))) == 2


# --- some of them at a time -----------------------------------------------------


def one_that_wins(walk, together, over, text, name):
    """A map with the walk by a notebook that says so much and goes before that of another map,
    where there is nothing but their letters to choose by."""
    for number in count():
        mapa = walk(f"{name}-{number}", f"{text}# {number}\n")
        if places(together(over, mapa)) == places(mapa):
            return mapa


def told_of_each(mapa, *maps, **how):
    """What came of the one walk of each of some maps that are put into another at once, and how
    that is told, but for what the map has in the end."""
    merged = merge_maps(mapa, maps, **how)
    said = format_merge("mapa.jsonl", merged).partition("\n  The map has ")[0]
    for one in maps:
        said = said.replace(f"{one}", one.name)
    each = [
        " ".join(block.split()).partition(" put in mapa.jsonl: ")[2] for block in said.split("\n\n")
    ]
    return {one.path: (one.walks[0], block) for one, block in zip(merged, each, strict=True)}


ONCE = "those were put right once, and the ones"  # which is why the scans go where they do


def put_right(walk, name):
    """A map that had a corner of its walk late and has it right, with that said."""
    was = walk(name, f"{NOTEBOOK}# {name}\n")
    return walk(f"{name} bien", RIGHT, into=was, instead=True)


def test_what_was_put_right_has_the_last_word_whichever_of_two_goes_first(walk, together):
    # Somebody had a corner late in the map that they sent, and right in the next, and the two went
    # in at once. By what there was with the first of them in it the scans were where that one has
    # them, and it was told how to have them back where they had never left.
    mine = walk("mia", RIGHT)
    late = one_that_wins(walk, together, mine, NOTEBOOK, "tarde")
    right = walk("bien", RIGHT, into=together(late), instead=True)
    one_way, other_way = together(mine), together(mine)
    told = told_of_each(one_way, late, right)
    assert told == told_of_each(other_way, right, late)
    assert one_way.read_bytes() == other_way.read_bytes() and places(one_way) == places(mine)
    one, said = told[late]
    assert (one.elsewhere, one.as_it_came, one.as_after) == (31, 0, ())
    assert said.endswith(
        f"They stay where the map has them: those were put in the place of the ones of {late.name}."
    )
    assert told[right][1] == "1 walk was there already, each scan where it is."


def test_what_went_in_after_and_has_the_scans_is_named(walk, together):
    mine, theirs = walk("mia"), walk("suya", NOTEBOOK.replace("17:01:50", "17:01:35"))
    right = put_right(walk, "buena")
    told = told_of_each(mapa := together(mine), theirs, right)
    assert places(mapa) == places(right)
    one, said = told[theirs]
    assert (one.elsewhere, one.as_it_came, one.as_after) == (31, 0, ((right, 31),))
    assert said.endswith(
        f"They are where buena.jsonl, which went in after it, has them now: {ONCE} of suya.jsonl "
        "never."
    )
    # What the map had there is told with the one that took its place, and is no other for that.
    last, then = told[right]
    assert (last.elsewhere, last.as_it_came, last.as_after) == (31, 31, ())
    assert f"They are where buena.jsonl has them now: {ONCE} that the map had never." in then
    # The other way round it was there by then, and the same is told of it.
    told = told_of_each(together(mine), right, theirs)
    assert told[right] == (last, then)
    assert f"They stay where the map has them: {ONCE} of suya.jsonl never." in told[theirs][1]
    # Where the map had none of the walk, what the second of them took the place of has a name.
    told = told_of_each(together(), theirs, right)
    assert told[theirs][1] == "1 walk added, 33 fingerprints."
    assert f"They are where buena.jsonl has them now: {ONCE} of suya.jsonl never." in told[right][1]


def test_with_replace_it_is_the_last_of_them_that_has_a_walk(walk, together):
    mine, right, theirs = walk("mia"), put_right(walk, "buena"), walk("suya", NOTEBOOK + "# suya\n")
    told = told_of_each(mapa := together(mine), right, theirs, instead=True)
    assert places(mapa) == places(theirs) == places(mine)
    # Which is where the map had them, and then nothing came of the two but that it says so.
    assert told[theirs][1] == "1 walk was there already, each scan where it is."
    assert told[right][1].endswith(
        "They stay where the map has them, in the place of the ones of buena.jsonl."
    )
    told = told_of_each(
        mapa := together(mine), theirs, right, put_right(walk, "otra"), instead=True
    )
    assert places(mapa) == places(right)
    assert told[theirs][1].endswith(
        "They are where buena.jsonl, which went in after it, has them now, in the place of the "
        "ones of suya.jsonl."
    )


def test_some_scans_stay_and_some_are_where_one_that_went_in_after_has_them(walk, together):
    first, rest = in_two(together, put_right(walk, "buena"), 15)
    mine, theirs = walk("mia"), walk("suya", NOTEBOOK.replace("17:01:50", "17:01:35"))
    one, said = told_of_each(together(mine), first, theirs, rest)[theirs]
    ((after, many),) = one.as_after
    assert after == rest and 0 < many < one.elsewhere
    assert one.as_it_came == 0 and one.elsewhere_by is None
    assert said.endswith(
        f"{many} of them are where {rest.name}, which went in after it, has them now, and the "
        "rest where the map had them."
    )
    # Or all of them, some by each of the two.
    one, said = told_of_each(together(mine), theirs, first, rest)[theirs]
    assert sorted(path.name for path, _ in one.as_after) == sorted((first.name, rest.name))
    assert sum(many for _, many in one.as_after) == one.elsewhere == 31
    assert said.count("which went in after it, has them now") == 2 and "the rest" not in said


def test_a_scan_that_went_out_is_told_with_the_first_that_says_so_and_no_other(walk, together):
    # Both have the walk put right by the one notebook, that ends before its last scans.
    mine, right = walk("mia"), walk("suya", NOTEBOOK + "# suya\n")
    walk("suya bien", FIRST_HALF, into=right, instead=True)
    later = together(right)
    walk("martes", outing=OTHERS[0], day=1, into=later)
    for order in ((right, later), (later, right)):
        merged = merge_maps(mapa := together(mine), order)
        gone = [one.gone for block in merged for one in block.walks if one.known]
        assert gone == [len(read_map(mine)) - len(read_map(right)), 0] and gone[0] > 0
        assert len(read_map(mapa)) == len(read_map(later))


def test_every_two_ways_of_a_walk_are_kept_and_the_ones_of_the_most_scans_first(walk, together):
    # Each half of it by a notebook of its own, and the whole by another, which both are against.
    halves = walk("primera", FIRST_HALF)
    walk("segunda", SECOND_HALF, into=halves)
    whole = walk("entera", NOTEBOOK.replace("17:01:50", "17:01:35"))
    for mine, theirs in ((halves, whole), (whole, halves)):
        (merged,) = merge_maps(mapa := together(mine), [theirs])
        (one,) = merged.walks
        notebooks = [{way.source.placed.notebook.file for way in two[:2]} for two in one.placings]
        assert sorted(map(sorted, notebooks)) == [
            ["entera.txt", "primera.txt"],
            ["entera.txt", "segunda.txt"],
        ]
        # The second corner was passed after the first half of the scans, and not before it.
        many = Counter(row.get("source") for row in lines(halves)[1:] if "fraction" in row)
        (_, more), (_, less) = many.most_common()
        assert more > less and "primera.txt" in notebooks[0] and len(read_map(mapa)) == 33


def test_how_to_have_a_walk_as_one_of_some_maps_is_to_put_that_one_in_by_itself(walk, together):
    # With all of them again and --replace it would be as the last of them that has it.
    mine, same = walk("mia", RIGHT), walk("igual", RIGHT + "# igual\n")
    wins = one_that_wins(walk, together, together(mine, same), NOTEBOOK, "gana")
    told = told_of_each(mapa := together(mine), same, wins)
    assert places(mapa) == places(wins)
    assert told[same][1].endswith(
        f"Nothing says which are right: {wins.name} went by {wins.stem}.txt, and igual.jsonl by "
        f"igual.txt. They are where {wins.name}, which went in after it, has them now, which is "
        "the same for anybody who has the two, and --map-merge igual.jsonl --replace puts them "
        "where igual.jsonl has them."
    )
    assert f"the map went by mia.txt, and {wins.name} by {wins.stem}.txt." in told[wins][1]
    # Where it is the only one it is that command again.
    said = told_of_each(mapa, same)[same][1]
    assert said.endswith("two, and --replace puts them where igual.jsonl has them.")


def test_what_the_map_has_is_told_once_with_all_of_them_in(walk, together):
    maps = [walk("lunes"), walk("martes", outing=OTHERS[0], day=1)]
    said = format_merge("mapa.jsonl", merge_maps(together(), maps))
    assert said.count("The map has") == 1
    assert said.endswith("\n  The map has 2 walks and 66 fingerprints now.")


def test_who_a_walk_is_from_is_who_the_map_that_it_came_in_says(walk, together):
    # Two people gave it, which is what the map has of it in the end.
    given = [together(walk(name), given_by=name) for name in ("Ana", "Luis")]
    told = told_of_each(mapa := together(), *given)
    assert {one.given_by for one in read_sources(mapa).values()} == {("Ana", "Luis")}
    assert told[given[0]][1] == "1 walk added, 33 fingerprints, from Ana."


# One more corner, in the middle of the first block.
ONE_MORE = NOTEBOOK.replace("\n", "\n17:00:50 A y Bis @ -34.900000, -56.199600\n", 1)


def some_maps(chance, folder):
    """Four maps with some of three walks, by notebooks that have the second corner at one time or
    another, one of them with a corner more, and some with half of the walk or no coordinates for
    some of its corners."""
    folder.mkdir()
    walk, maps = walks_in(folder), []
    for number in range(4):
        mapa = None
        for day, name in enumerate((NAME, *OTHERS)):
            for instead in (False, True):
                if chance.random() < (0.3 if instead else 0.8):
                    late = chance.choice((":01:20", ":01:30", ":01:50", ":02:00"))
                    text = ONE_MORE if number == day + 1 else NOTEBOOK
                    text = text.replace(":01:50", late) + f"# {number} {instead}\n"
                    if chance.random() < 0.3:
                        text = bare(text, *chance.sample(("A y B", "A y C", "A y D"), 2))
                    if chance.random() < (0.6 if instead else 0.1):
                        text = "".join(text.splitlines(keepends=True)[:2])
                    called = f"{number}-{day}-{instead}"
                    mapa = walk(called, text, name, day, into=mapa, instead=instead)
        maps += [mapa] if mapa else []
    return maps


def each_scan_of(mapa):
    """Where a map has each scan of each walk, in the words of its own notebook: a block is in two
    parts in a map where another has a corner in the middle of it, and the scan is where it was."""
    found = {}
    for one in read_map(mapa):
        found.setdefault(outing_token(one.outing), {})[one.time, one.cycle] = one.as_written
    return found


def apart(one, other):
    """Whether two maps have a scan in two places, or under two names."""
    return placed_otherwise((None, Scan("", one)), (None, Scan("", other))) is not None


def has(one):
    return one.place.coordinates is not None


def holds(made, now, came, held):
    """That what is said of a walk is what comes out of the maps themselves, and which of it is of
    any scan.

    :param now: where the map has each scan with all of them in it, `came` where the one that it
        is said of does, and `held` where the map had it before any of them and where each of the
        ones that went in before that one has it.
    """

    def so(scan, some):
        return not apart(now[scan], some[scan]) and has(now[scan]) == has(some[scan])

    both = [scan for scan in now.keys() & came.keys() if any(scan in some for some in held)]
    had = {scan: next(some[scan] for some in held if scan in some) for scan in both}
    before = {scan for scan in both if any(scan in some and so(scan, some) for some in held)}
    new = [scan for scan in both if so(scan, came) and scan not in before]
    moved = sum(apart(had[scan], now[scan]) for scan in new)
    counts = {
        "elsewhere": moved + sum(apart(now[scan], came[scan]) for scan in both),
        "as_it_came": moved,
        "as_after": sum(apart(now[scan], came[scan]) for scan in both if scan not in before),
        "located": sum(has(now[scan]) and not has(had[scan]) for scan in new),
        "lost": sum(has(had[scan]) and not has(now[scan]) for scan in new),
        "without": sum(has(came[scan]) and not has(now[scan]) for scan in both),
        "came": sum(all(scan not in some for some in held) for scan in now.keys() & came.keys()),
        "left": len(came.keys() - now.keys()),
    }
    said = {what: getattr(made, what) for what in counts}
    assert said | {"as_after": sum(many for _, many in made.as_after)} == counts
    return Counter(what for what, many in counts.items() if many)


def streets_hold(streets, prints, held, came):
    """That what is said of the streets of the walks that a map got is so of the map that there
    is, given each scan that there was before, in any of some maps, and the ones that came."""
    down, went = {}, {}
    for one in prints:
        name, scan = outing_token(one.outing), (one.time, one.cycle)
        for side, maps in ((down, held), (went, [came])):
            if any(scan in some.get(name, ()) for some in maps) and not is_stop(*one.place.key):
                side.setdefault(one.place.key, set()).update(one.keys)
    both = down.keys() & went.keys()
    before, now = (set().union(*(some[key] for key in both)) for some in (down, went))
    counts = len(went), len(both), len(now), len(now & before)
    assert (streets.stretches, streets.known, streets.heard, streets.alike) == counts
    return Counter(streets=1)


def test_what_is_said_of_each_map_is_so_of_the_one_that_all_of_them_make(tmp_path):
    # In whatever order they go in. It went by what there was with each of them in and not the
    # rest, and in 300 sets of maps like these 127 of the 1,483 things said of a walk were not so.
    seen, together = Counter(), maps_in(tmp_path)
    for seed in range(6):
        first, *rest = some_maps(random.Random(seed), tmp_path / f"{seed}")
        each = {one: each_scan_of(one) for one in (first, *rest)}
        pairs = set()
        for order in permutations(rest):
            merged = merge_maps(mapa := together(first), order)
            whole, before, gone = each_scan_of(mapa), [each[first]], Counter()
            prints = read_map(mapa)
            pairs.add(
                frozenset(
                    (two.now.spelled, two.other.spelled)
                    for one in merged
                    for walk in one.walks
                    for two in walk.placings
                )
            )
            for one in merged:
                for made in one.walks:
                    name = outing_token(made.outing)
                    held = [some[name] for some in before if name in some]
                    assert made.known == bool(held)
                    if held:
                        seen += holds(made, whole[name], each[one.path][name], held)
                    gone[name] += made.gone
                    for path, many in made.as_after:
                        now, after = whole[name], each[path][name]
                        alike = [
                            s for s in now.keys() & after.keys() if not apart(now[s], after[s])
                        ]
                        assert len(alike) >= many and path in order[order.index(one.path) + 1 :]
                names = {outing_token(walk.outing) for walk in one.walks if not walk.known}
                if names:
                    new = {name: each[one.path][name] for name in names}
                    seen += streets_hold(one.streets, prints, before, new)
                before.append(each[one.path])
            for name, now in whole.items():
                # Each that went out is told of once, with the one that says it has no place, and of
                # one that only a later one had it is told with that one that it did not go in.
                had = next(some[name] for some in before if name in some)
                assert gone[name] == len(had.keys() - now.keys())
            seen["gone"] += gone.total() > 0
        # Which two ways of a walk there are to choose from is no matter of the order either.
        assert len(pairs) == 1
    assert min(seen.values()) > 5 and len(seen) == 10


# --- what the two maps have in common ------------------------------------------


def test_what_the_walks_that_came_have_in_common_with_the_map_is_said(walk, together):
    mapa = together(walk("lunes"))
    tuesday = scans(OTHERS[0], A_DAY)
    (merged,) = merge_maps(mapa, [walk("martes", outing=OTHERS[0], records=tuesday)])
    streets = merged.streets
    assert (streets.stretches, streets.known) == (2, 2)
    assert streets.heard == streets.alike > 20 and not streets.renamed and not streets.far
    # A walk that the map had says nothing of that, and neither does the first of a map.
    assert merge_maps(mapa, [mapa])[0].streets.stretches == 0
    # A wait at a corner is no stretch.
    elsewhere = NOTEBOOK.replace("A y", "Z y").replace("-34.9", "-34.8")
    elsewhere += "17:03:20 Z y D @ -34.800000, -56.198000\n"
    (merged,) = merge_maps(mapa, [walk("lejos", elsewhere, outing=OTHERS[1], day=2)])
    assert (merged.streets.stretches, merged.streets.known, merged.streets.heard) == (2, 0, 0)
    said = format_merge("mapa.jsonl", [merged])
    assert "It went down 2 stretches, none of which the map had." in said


def test_the_streets_that_a_walk_went_down_are_the_ones_of_the_map_that_there_is(walk, together):
    # Somebody noted a corner in the middle of a block, and so it is two for whoever went down it.
    # Of a walk that went in before that one it was told that it had gone down one fewer.
    mine, theirs = walk("lunes"), walk("martes", outing=OTHERS[0], day=1)
    more = walk("jueves", ONE_MORE, OTHERS[1], 3)
    for order in permutations((theirs, more)):
        merged = merge_maps(mapa := together(mine), order)
        assert len({one.place.key for one in read_map(mapa)}) == 3
        assert [(one.streets.stretches, one.streets.known) for one in merged] == [(3, 3)] * 2


def test_the_streets_that_the_map_had_are_those_of_the_scans_that_there_were(walk, together):
    # The map has the first half of a walk. One brings the rest of that and the first half of
    # another, which was down one street, and one the whole of a third, which was down the two. The
    # corner was passed between two scans, for none to be at the end of the one and the other.
    whole = NOTEBOOK.replace("17:01:50", "17:01:48")
    half = "".join(whole.splitlines(keepends=True)[:2])
    mine, theirs = walk("media", half), walk("entera", whole)
    walk("martes", half, OTHERS[0], 1, into=theirs)
    more = walk("jueves", whole, OTHERS[1], 3)

    def told(*maps):
        merged = merge_maps(together(mine), maps)
        return [(one.streets.stretches, one.streets.known) for one in merged]

    assert told(theirs, more) == [(1, 1), (2, 2)]
    assert told(more, theirs) == [(2, 1), (1, 1)]
    # And where the rest of the first comes with the third, the map had none of that before.
    assert told(together(theirs, more)) == [(2, 1)]


def renumbered(records):
    """The same walk among other access points, or among the same under other names."""
    for one in records:
        for network in one["networks"]:
            network["bssid"] = f"0a:{network['bssid'][3:]}"
    return records


def test_a_street_where_nothing_is_what_it_was_is_told(walk, together):
    # As two exports under two keys are, where neither says so.
    mapa = together(walk("lunes"))
    records = renumbered(scans(OTHERS[0], A_DAY))
    (merged,) = merge_maps(mapa, [walk("martes", outing=OTHERS[0], records=records)])
    assert merged.streets.enough and merged.streets.alike == 0
    said = format_merge("mapa.jsonl", [merged])
    assert "None of the access points heard on the streets that both have is in both" in said
    # Of a few there is nothing to say: one shop with one router changed it.
    few = renumbered(scans(OTHERS[1], 2 * A_DAY))
    for one in few:
        one["networks"] = [{**one["networks"][0], "bssid": "0a:00:00:00:00:01"}]
    (merged,) = merge_maps(
        together(walk("libreta")), [walk("pocas", outing=OTHERS[1], records=few)]
    )
    assert merged.streets.alike == 0 and not merged.streets.enough
    assert "None of the access points" not in format_merge("mapa.jsonl", [merged])


def test_a_corner_that_has_another_name_in_the_other_map_is_told(walk, together):
    mapa = together(walk("lunes"))
    text = NOTEBOOK.replace("A y", "Avenida A y")
    theirs = walk("martes", text, outing=OTHERS[0], day=1)
    (merged,) = merge_maps(mapa, [theirs])
    assert merged.streets.renamed == (
        ("Avenida A y B", "A y B"),
        ("Avenida A y C", "A y C"),
        ("Avenida A y D", "A y D"),
    )
    # They are the blocks that the map had, and not as many again beside them.
    assert (merged.streets.stretches, merged.streets.known) == (2, 2)
    assert len({one.place.key for one in read_map(mapa)}) == 2
    said = format_merge("mapa.jsonl", [replace(merged, path="martes.jsonl")])
    assert said.endswith(
        """
  3 corners of martes.jsonl are on the map under another name. By where they are, each is
  one corner, and goes by one of the two:
    Avenida A y B,
      which goes by A y B
    Avenida A y C,
      which goes by A y C
    Avenida A y D,
      which goes by A y D"""
    )
    # Walked the other way they are the same corners, and the next one over is not.
    back = (
        "17:00:10 Avenida A y D @ -34.900000, -56.198000\n"
        "17:01:50 Avenida A y C @ -34.900000, -56.199000\n"
        "17:02:50 Avenida A y E @ -34.901000, -56.199000\n"
    )
    mapa = together(walk("libreta"))
    (merged,) = merge_maps(mapa, [walk("vuelta", back, outing=OTHERS[1], day=2)])
    assert merged.streets.renamed == (("Avenida A y C", "A y C"), ("Avenida A y D", "A y D"))
    # What the map called one is told as well, where it goes by another name from then on.
    names = "Avenida B y A", "Calle B y A"  # by letter, and both of them as many times
    two = [
        walk(f"de {at}", NOTEBOOK.replace("A y B", name), OTHERS[at], at + 3)
        for at, name in enumerate(names)
    ]
    (merged,) = merge_maps(together(walk("otra")), [together(*two)])
    assert merged.streets.renamed == tuple(sorted({(name, "A y B") for name in names}))


def test_a_corner_that_nobody_left_is_told_under_its_other_name(walk, together):
    # It is on no street, and of a walk that was on none nothing was said of what it calls it.
    here = "17:00:10 {0} @ -34.900000, -56.200000\n17:01:50 {0} @ -34.900000, -56.200000\n"
    quiet = walk("quieta", here.format("Avenida B y A"), outing=OTHERS[0], day=1)
    mine = walk("libreta")
    for mapa in (mine, walk("otra", here.format("A y B"), outing=OTHERS[1])):
        (merged,) = merge_maps(together(mapa), [quiet])
        assert merged.streets == StreetsMerged(renamed=(("Avenida B y A", "A y B"),))
    # And of one that went down some, that a map with nothing on any has none of them.
    (merged,) = merge_maps(quiet, [mine])
    assert (merged.streets.stretches, merged.streets.known) == (2, 0)


def test_whose_the_other_name_is_goes_by_whose_walks_they_are(tmp_path):
    # The older of the two is somebody else's, so the map goes on by its own names, and what is
    # told is what theirs are here.
    mapa, theirs = tmp_path / "mapa.jsonl", tmp_path / "ana.jsonl"
    write_map(mapa, days(MINE, 5))
    write_map(theirs, days([(name.replace("Rubio", "Avenida Rubio"), at) for name, at in MINE], 1))
    (merged,) = merge_maps(mapa, [theirs], given_by="Ana")
    assert merged.streets.renamed == tuple(
        (f"Avenida Rubio y {other}", f"Rubio y {other}") for other in ("Alfa", "Bravo", "Charlie")
    )
    # With hers in it, one more that calls them as mine does is told nothing.
    another = tmp_path / "otro.jsonl"
    write_map(another, days(MINE, 9))
    (merged,) = merge_maps(mapa, [another])
    assert merged.streets.renamed == merged.streets.far == ()
    # Nor is one that has them in capitals, or with the two streets the other way round, which are
    # no other names to whoever reads them.
    shouted = [(name.upper(), where) for name, where in MINE]
    for day, corners in enumerate((shouted, THEIRS), start=12):
        write_map(tmp_path / f"{day}.jsonl", days(corners, day))
        (merged,) = merge_maps(mapa, [tmp_path / f"{day}.jsonl"])
        assert merged.streets.renamed == ()


def test_only_the_corners_that_the_new_walks_have_are_told(tmp_path):
    # Theirs has a street in the name of the shop, and with that one the corner before it goes by
    # the other of the two names that the map had for it.
    mapa, theirs = tmp_path / "mapa.jsonl", tmp_path / "martes.jsonl"
    first = days([("Rubio y 1", (100, 0)), ("El almacén", (200, 0))], 0)
    write_map(mapa, [*first, *days([("Avenida Rubio y 1", (100, 0)), ("Sosa y 1", (100, 90))], 1)])
    assert names_in(read_map(mapa)) == {"Rubio y 1", "El almacén", "Sosa y 1"}
    write_map(theirs, days([("Avenida Rubio y 2", (200, 0)), ("Avenida Rubio y 3", (300, 0))], 2))
    (merged,) = merge_maps(mapa, [theirs])
    assert names_in(read_map(mapa)) == {f"Avenida Rubio y {n}" for n in (1, 2, 3)} | {"Sosa y 1"}
    assert merged.streets.renamed == (("El almacén", "Avenida Rubio y 2"),)


def test_a_corner_goes_by_what_it_does_with_all_of_them_in(tmp_path):
    # The second has the street of a corner that the other two have by the name of its shop. What
    # was told with the first was that it goes by what the map had for it, which it no longer did.
    shop, street = tmp_path / "pepe.jsonl", tmp_path / "avenida.jsonl"
    write_map(shop, days([("Sosa y 9", (200, 90)), ("El almacén de Pepe", (200, 0))], 2))
    write_map(street, days([("Avenida Rubio y 2", (200, 0)), ("Avenida Rubio y 3", (300, 0))], 3))
    mine = days([("Rubio y 1", (100, 0)), ("El almacén", (200, 0))], 0)
    mine += days([("Avenida Rubio y 1", (100, 0)), ("Sosa y 1", (100, 90))], 1)
    theirs, ours = ((name, "Avenida Rubio y 2") for name in ("El almacén de Pepe", "El almacén"))
    for order, told in (
        ([shop, street], [(ours, theirs), ()]),
        ([street, shop], [(ours,), (theirs,)]),
    ):
        mapa = tmp_path / f"{order[0].stem}-primero.jsonl"
        write_map(mapa, mine)
        merged = merge_maps(mapa, order)
        assert "Avenida Rubio y 2" in names_in(read_map(mapa))
        # What the map called it is told with the first that has it, and once.
        assert [one.streets.renamed for one in merged] == told


@pytest.mark.parametrize("two", [False, True], ids=["of one map", "of two at once"])
def test_a_corner_goes_by_no_name_of_a_notebook_that_the_map_has_no_more(two, walk, together):
    # The walk that the map had is by another notebook from then on. What a new one calls its
    # corners is set against what there was before, and they were told to go by the names of that.
    mine = walk("mia", NOTEBOOK.replace("A y", "Avenida A y"))
    right = walk("suya", NOTEBOOK + "# suya\n")
    walk("suya bien", into=right, instead=True)
    new = walk("martes", outing=OTHERS[0], day=1, into=None if two else right)
    merged = merge_maps(mapa := together(mine), [new, right] if two else [right])
    assert names_in(read_map(mapa)) == {"A y B", "A y C", "A y D"}
    assert merged[0].streets.renamed == tuple((f"Avenida A y {n}", f"A y {n}") for n in "BCD")


def test_what_a_map_called_a_corner_on_the_way_is_told_to_nobody(walk, together):
    # The first of the two has the walk that the map had with its corners in other words, and the
    # second has it in others yet. Nobody ever had a map that called them what the first does.
    mine = walk("mia", NOTEBOOK.replace("A y", "Avenida A y"))
    once = walk("una", NOTEBOOK + "# una\n")
    walk("una bien", NOTEBOOK.replace("A y", "Calle A y"), into=once, instead=True)
    twice = together(once)
    walk("otra bien", NOTEBOOK + "# otra\n", into=twice, instead=True)
    walk("martes", outing=OTHERS[0], day=1, into=twice)
    first, second = merge_maps(mapa := together(mine), [once, twice])
    assert names_in(read_map(mapa)) == {"A y B", "A y C", "A y D"}
    assert first.streets.renamed == second.streets.renamed == ()


@pytest.mark.parametrize("towns", [(0, 1), (1, 0)], ids=["the map's first", "the map's last"])
def test_a_notebook_that_was_in_two_towns_has_a_corner_of_one_name_in_each(towns, tmp_path):
    # The one in the town of the map is the map's own. The other is as far from it as the towns are,
    # and from the nearest of them where the map has one of the name in two.
    bases = {}, {"base": (-34.9, -54.1)}
    went = [
        replace(one, time=one.time + timedelta(hours=3 * nth), walk=f"{one.walk} of {nth}")
        for nth, town in enumerate(towns)
        for one in days(MINE, 1, **bases[town])
    ]
    write_map(theirs := tmp_path / "martes.jsonl", went)
    for called, more in (("one", []), ("two", days(MINE, 2, **ANOTHER_TOWN))):
        write_map(mapa := tmp_path / f"{called}.jsonl", [*days(MINE, 0), *more])
        (merged,) = merge_maps(mapa, [theirs])
        assert merged.streets.renamed == ()
        assert {words for words, *_ in merged.streets.far} == {name for name, _ in MINE}
        assert {round(away / 1000) for *_, away in merged.streets.far} == {192}
        assert {name for _, name, _ in merged.streets.far} <= names_in(read_map(mapa))


def test_a_corner_that_the_map_gets_from_two_of_the_walks_is_not_far_from_itself(walk, together):
    # The notebook that the map had ends before it, and the one that came has the rest of it.
    mine, theirs = walk("mia", FIRST_HALF), walk("suya", NOTEBOOK + "# suya\n")
    walk("martes", outing=OTHERS[0], day=1, into=theirs)
    (merged,) = merge_maps(mapa := together(mine), [theirs])
    assert names_in(read_map(mapa)) == {"A y B", "A y C", "A y D"}
    assert merged.streets.far == merged.streets.renamed == ()


@pytest.mark.parametrize(("name", "told"), [("A y", 3), ("Z y", 0)], ids=["has", "had"])
def test_a_corner_is_told_to_be_far_from_one_that_is_on_the_map(name, told, walk, together):
    # Of two towns. The walk of the first goes in again by another notebook, with the new one.
    mine, theirs = walk("mia"), walk("suya", NOTEBOOK + "# suya\n")
    walk("suya bien", NOTEBOOK.replace("A y", name) + "#\n", into=theirs, instead=True)
    far = NOTEBOOK.replace("-34.9", "-33.9")
    walk("martes", far, outing=OTHERS[0], day=1, into=theirs)
    (merged,) = merge_maps(mapa := together(mine), [theirs])
    there = names_in(read_map(mapa))
    assert len({one.place.key for one in read_map(mapa)}) == 4
    assert [round(away / 1000) for *_, away in merged.streets.far] == [111] * told
    assert {as_told for _, as_told, _ in merged.streets.far} <= there


def test_how_far_a_corner_is_from_one_that_is_nowhere_is_not_told(tmp_path):
    # The map says nothing of where its own is, so it is that of one of the two towns.
    mapa, theirs = tmp_path / "mapa.jsonl", tmp_path / "martes.jsonl"
    write_map(mapa, days(MINE, 0, placed=False))
    write_map(theirs, [*days(MINE, 1, 2), *days(MINE, 3, **ANOTHER_TOWN)])
    (merged,) = merge_maps(mapa, [theirs])
    assert merged.streets.far == merged.streets.renamed == ()
    assert len({one.place.key for one in read_map(mapa)}) == 6


def test_a_corner_that_is_somewhere_else_under_the_same_name_is_told(walk, together):
    # Two towns with a street of one name, whose crossings the notebooks call the same.
    mapa = together(walk("lunes"))
    theirs = walk("martes", NOTEBOOK.replace("-34.9", "-33.9"), outing=OTHERS[0], day=1)
    (merged,) = merge_maps(mapa, [theirs])
    assert [round(away / 1000) for *_, away in merged.streets.far] == [111, 111, 111]
    assert (merged.streets.stretches, merged.streets.known) == (2, 0)
    said = format_merge("mapa.jsonl", [replace(merged, path="martes.jsonl")])
    assert (
        """
  3 corners of martes.jsonl have the name of one that the map has somewhere else, and each
  is a corner of its own:
    A y B, 111.2 km from there,
      which goes by A y B @ -33.90, -56.20
    A y C, 111.2 km from there,
      which goes by A y C @ -33.90, -56.20
    A y D, 111.2 km from there,
      which goes by A y D @ -33.90, -56.20
"""
        in f"{said}\n"
    )
    assert len({one.place.key for one in read_map(mapa)}) == 4
    # A corner that the two have twenty metres apart is the one corner.
    near = walk("jueves", NOTEBOOK.replace("-34.900000", "-34.900200"), outing=OTHERS[1], day=2)
    (merged,) = merge_maps(together(walk("lunes-otra-vez")), [near])
    assert merged.streets.known == 2 and merged.streets.far == merged.streets.renamed == ()


def test_the_next_walk_in_the_other_town_is_told_nothing_of_its_corners(tmp_path):
    # They were there already, and what is after their names is only where they are.
    mapa, theirs = tmp_path / "mapa.jsonl", tmp_path / "martes.jsonl"
    corners = [("El almacén", (0, 0)), ("Rubio y 1", (100, 0))]
    write_map(mapa, [*days(corners, 0), *days(corners, 1, **ANOTHER_TOWN)])
    assert names_in(read_map(mapa)) > {"El almacén", "Rubio y 1"}
    write_map(theirs, days(corners, 2, **ANOTHER_TOWN))
    (merged,) = merge_maps(mapa, [theirs])
    assert merged.streets.known == 1 and merged.streets.far == merged.streets.renamed == ()


def test_nothing_is_said_of_where_the_streets_of_a_walk_made_to_share_are(walk, together):
    # Without --keep-places the first crossing of every one of them is at nought and nought.
    near = NOTEBOOK.replace("-34.900000, -56.200000", "0.000000, 0.000000")
    near = near.replace("-34.900000, -56.199000", "0.000000, 0.001000")
    near = near.replace("-34.900000, -56.198000", "0.000000, 0.002000")
    mapa = together(walk("lunes", near))
    (merged,) = merge_maps(
        mapa, [walk("martes", near.replace("A y", "Z y"), outing=OTHERS[0], day=1)]
    )
    assert merged.streets.renamed == merged.streets.far == ()


def test_a_few_corners_are_told_one_by_one_and_the_rest_counted(walk, together):
    # Two scans on each, without which nothing says where it begins and ends.
    corners = [
        f"17:0{n // 4}:{15 * (n % 4):02d} A y {n} @ -34.9, {-56.2 + n / 1000:.3f}" for n in range(9)
    ]
    text = "\n".join(corners) + "\n"
    mapa = together(walk("lunes", text))
    theirs = walk("martes", text.replace("A y", "Z y"), outing=OTHERS[0], day=1)
    (merged,) = merge_maps(mapa, [theirs])
    assert len(merged.streets.renamed) == 9
    said = f"{format_merge('mapa.jsonl', [merged])}\n"
    assert said.count("which goes by") == merge.NAMED == 5 and "\n    and 4 more\n" in said


# --- the command ---------------------------------------------------------------


def test_the_command_puts_maps_together_and_says_what_came_of_each(walk, tmp_path, capsys):
    mapa, was, right = tmp_path / "mapa.jsonl", walk("tarde"), walk("bien", RIGHT)
    other = walk("martes", outing=OTHERS[0], day=1)
    command = ("--map", mapa, "--map-merge")
    said = said_by(capsys, *command, was, other, "--from", " María  José ")
    assert said == (
        f"""\
{was} put in {mapa}:
  1 walk added, 33 fingerprints, from María José.

{other} put in {mapa}:
  1 walk added, 33 fingerprints, from María José. It went down 2 stretches, all of which
  the map had, and heard 31 access points on those, all of which had been heard there
  before.
  The map has 2 walks and 66 fingerprints now.

2026-09-05T17:00:10-03:00/3f9a2c1d, given by María José
  There is no telling whether a corner of its notebook was noted late, which takes 6
  blocks with coordinates on both of their corners. What others heard has the walk at 3 of
  them when its notebook does.

2026-09-06T17:00:10-03:00/00000000, given by María José
  There is no telling whether a corner of its notebook was noted late, which takes 6
  blocks with coordinates on both of their corners. What others heard has the walk at 3 of
  them when its notebook does.
"""
    )
    said = " ".join(said_by(capsys, *command, right, "--replace").split())
    assert (
        "3f9a2c1d of 2026-09-05 was there already, and the two have 31 of its 33 scans in two "
        f"places, 18 m apart at the median. They are where {right} has them now, in the place of "
        "the ones that the map had. The map has 2 walks and 66 fingerprints now."
    ) in said
    assert places(mapa) == places(right)
    said = " ".join(said_by(capsys, *command, was).split())
    assert (
        "They stay where the map has them: those were put in the place of the ones of "
        f"{was}. The map has 2 walks" in said
    )
    said = said_by(capsys, "--map", mapa, "--map-blame")
    assert "    given by María José\n" in said
    assert "    put right once since a map first had it\n" in said


def test_nothing_says_which_of_two_is_right_and_the_command_says_what_can_be_done(
    walk, tmp_path, capsys
):
    maps = walk("tarde"), walk("bien", RIGHT)
    said = []
    for one, other in (maps, maps[::-1]):
        mapa = tmp_path / f"con-{one.name}"
        mapa.write_bytes(one.read_bytes())
        told = " ".join(said_by(capsys, "--map", mapa, "--map-merge", other).split())
        went = f"the map went by {one.stem}.txt, and {other} by {other.stem}.txt."
        assert f"Nothing says which are right: {went}" in told
        moved = f"They are where {other} has them now" in told
        assert moved or "They stay where the map has them" in told
        # Which is not for what anybody knows, and how to have it the other way goes with it.
        otherwise = (
            "--map-add LOG NOTEBOOK --replace puts them by the notebook that is."
            if moved
            else f"--replace puts them where {other} has them."
        )
        assert told.count(f"which is the same for anybody who has the two, and {otherwise}") == 1
        said.append(moved)
    # They are the same places in the two maps, so in one of them they were there already.
    assert sorted(said) == [False, True]


@pytest.mark.parametrize(
    ("command", "said"),
    [
        (("--replace",), "--replace: only meaningful together with --map-add or --map-merge"),
        (
            ("--from", "Ana"),
            "--from: only meaningful together with --map-add, --map-merge or --map-split",
        ),
        (
            ("--map-merge", "x.jsonl", "--from", "  "),
            "--from: it takes the name of whoever the walks are from",
        ),
        (("--map-merge",), "argument --map-merge: expected at least one argument"),
        (("--map-merge", "x.jsonl", "--check-map"), "--map-merge"),
        (("--map-merge", "x.jsonl", "--outing", "3f"), "--outing: only meaningful together with"),
    ],
)
def test_what_the_command_does_not_go_with(command, said, capsys):
    with pytest.raises(SystemExit) as ended:
        cli.main(list(command))
    assert ended.value.code == 2 and said in capsys.readouterr().err


def test_what_is_no_map_is_not_put_into_one(walk, tmp_path, capsys):
    mapa, other = walk("libreta"), walk("otra", RIGHT)
    before = mapa.read_bytes()
    log, note, nothing = tmp_path / "paseo-0.jsonl", tmp_path / "libreta.txt", tmp_path / "nada"
    nothing.touch()
    alone = tmp_path / "origen.jsonl"  # which says of a walk where it came from, and has none
    source = {**lines(mapa)[0], "replaced": {"times": 1, "sources": [], "dropped": []}}
    alone.write_bytes(before.splitlines(keepends=True)[0] + f"{one_line(source)}\n".encode())
    command = ("--map", mapa, "--map-merge", other)
    for odd, said in (
        (log, f"{log}: that is a log. --map-add LOG NOTEBOOK puts a walk in the map"),
        (note, f"{note}: there is no map in it"),
        (nothing, f"{nothing}: there is no map in it"),
        (alone, f"{alone}: there is no map in it"),
        (tmp_path / "ninguno.jsonl", "No such file or directory"),
        (tmp_path, "Is a directory"),
    ):
        # Not even the one that is a map goes in.
        err = said_by(capsys, *command, odd, status=1)
        assert err.startswith("error: ") and said in err and mapa.read_bytes() == before
    # And neither is a map put into what is none, whose lines it would put after its own.
    for odd in (log, note):
        was = odd.read_bytes()
        said_by(capsys, "--map", odd, "--map-merge", mapa, status=1)
        assert odd.read_bytes() == was
    # An empty one is a map with nothing in it.
    said_by(capsys, "--map", nothing, "--map-merge", mapa)
    assert nothing.read_bytes() == before


def test_a_walk_can_be_said_to_be_from_somebody_as_it_is_added(walk, tmp_path, capsys):
    walk("libreta")
    log, note, mapa = tmp_path / "paseo-0.jsonl", tmp_path / "libreta.txt", tmp_path / "m.jsonl"
    command = ("--map-add", log, note, "--from", "Ana")
    assert "33 fingerprints" in said_by(capsys, "--map", mapa, *command)
    assert [one.given_by for one in read_sources(mapa).values()] == [("Ana",)]
    # One that was there says nothing of it, and how to have it say so is told.
    before = mapa.read_bytes()
    said = said_by(capsys, "--map", mapa, *command[:-1], "Berta")
    assert "nothing added.\nWith --replace as well, the map says of that one who it is from.\n" in (
        said
    )
    assert mapa.read_bytes() == before
    said_by(capsys, "--map", mapa, *command[:-1], "Berta", "--replace")
    assert [one.given_by for one in read_sources(mapa).values()] == [("Ana", "Berta")]
    assert "--replace as well" not in said_by(capsys, "--map", mapa, *command, "--replace")
    # One whose access points can be none of the map's stays out of it.
    other = heard_as(tmp_path / "claves.jsonl", NAMES, "key-000000000001")
    before = other.read_bytes()
    err = said_by(capsys, "--map", other, *command, status=1)
    assert "error: the access points of that walk go by addresses, and those of" in err
    assert other.read_bytes() == before


def told(mapa, other, **how):
    """What is said of the one walk of a map that is put into another, in one line."""
    (merged,) = merge_maps(mapa, [other], **how)
    said = format_merge("mapa.jsonl", [replace(merged, path="otro.jsonl")])
    return " ".join(said.split()).removeprefix("otro.jsonl put in mapa.jsonl: ")


def test_what_became_of_the_scans_of_a_walk_is_told(walk, together):
    whole, half = walk("entera"), walk("ida", FIRST_HALF)
    assert told(together(half), walk("vuelta", SECOND_HALF)) == (
        "3f9a2c1d of 2026-09-05 was there already. 12 scans that the map did not have came in. "
        "The map has 1 walk and 33 fingerprints now."
    )
    assert told(together(whole), half, instead=True) == (
        "3f9a2c1d of 2026-09-05 was there already. 12 scans that it had went out, and have no "
        "place in it now. The map has 1 walk and 21 fingerprints now."
    )
    assert told(together(whole), whole) == (
        "1 walk was there already, each scan where it is. "
        "The map has 1 walk and 33 fingerprints now."
    )


def test_where_each_of_the_two_has_the_best_of_a_part_that_is_told(walk, together):
    # The first half was put right in one, and the other goes by the clock down the second.
    mine = walk("ida", FIRST_HALF)
    walk("ida", FIRST_HALF.replace("17:01:50", "17:01:30"), into=mine, instead=True)
    walk("vuelta", SECOND_HALF.replace("17:02:50", "17:02:40"), into=mine, by_movement=True)
    said = told(together(mine), walk("toda"))
    many, _, rest = said.partition(" of them are where otro.jsonl has them now, ")
    assert rest.startswith("and the rest where the map had them. ")
    assert 0 < int(many.rpartition(" ")[2]) < 28


def test_which_of_two_that_were_put_right_goes_first_is_told(walk, together):
    # Each of the two on its own, and neither in the place of the other.
    mine, theirs = walk("una"), walk("otra")
    for text in (RIGHT, RIGHT.replace("17:01:20", "17:01:25")):
        walk("una", text, into=mine, instead=True)
    walk("otra", RIGHT.replace("17:01:20", "17:01:30"), into=theirs, instead=True)
    assert (
        "They stay where the map has them: those were put right twice, and the ones of otro.jsonl "
        "once."
    ) in told(together(mine), theirs)
    assert (
        "They are where otro.jsonl has them now: those were put right twice, and the ones that "
        "the map had once."
    ) in told(together(theirs), mine)


@pytest.mark.parametrize(
    ("one", "other", "why"),
    [
        ({}, None, "the others do not say how they were placed"),
        (
            {},
            {"by_movement": True},
            "those were placed by the clock, and the others by the networks",
        ),
        ({"streets": BENT}, {}, "those were placed along the streets as they are drawn"),
    ],
    ids=["known", "clock", "streets"],
)
def test_why_one_of_the_two_goes_first_is_told(one, other, why, walk, together):
    best = walk("mejor", **one)
    worst = older(walk("peor", RIGHT)) if other is None else walk("peor", **other)
    assert f"They stay where the map has them: {why}." in told(together(best), worst)
    assert f"They are where otro.jsonl has them now: {why}." in told(together(worst), best)


def test_the_reason_is_what_the_two_do_not_have_alike_where_both_were_put_right(walk, together):
    best, worst = walk("mejor", FIRST_HALF), walk("peor", FIRST_HALF)
    walk("mejor bien", into=best, instead=True)
    walk("peor bien", RIGHT, into=worst, instead=True, by_movement=True)
    for mapa in (best, worst):
        assert [one.replaced.times for one in read_sources(mapa).values()] == [1]
    assert (
        "They stay where the map has them: those were placed by the clock, and the others by the "
        "networks."
    ) in told(together(best), worst)


def test_a_later_enodia_goes_first_and_that_is_told(walk, together):
    was, now = walk("tarde"), walk("bien", RIGHT)
    text = was.read_text(encoding="utf-8")
    version = json.dumps(lines(was)[0]["placed"]["enodia_version"])
    was.write_text(text.replace(version, '"0.9.1"'), encoding="utf-8")
    assert "They are where otro.jsonl has them now: a later Enodia placed those." in told(
        together(was), now
    )


def test_what_the_two_did_not_both_go_by_is_named_where_there_is_any(walk, together, tmp_path):
    # Two notebooks of one name, in the folders of two people.
    for folder in ("una", "otra"):
        (tmp_path / folder).mkdir()
    one, other = walk("una/libreta"), walk("otra/libreta", RIGHT)
    said = told(together(one), other)
    assert (
        "Nothing says which are right: the map went by libreta.txt, and otro.jsonl by another "
        "libreta.txt. They "
    ) in said
    # One notebook, and two drawings of its streets.
    streets = [tmp_path / f"{name}.jsonl" for name in ("calles", "dibujo")]
    other_way = Street("A", (WEST, (-34.9008, -56.1995), MIDDLE, EAST))
    write_streets(streets[0], BENT)
    write_streets(streets[1], StreetMap((other_way,)))
    one, other = (
        walk("libreta", into=tmp_path / f"con-{path.stem}.jsonl", streets=read_streets(path))
        for path in streets
    )
    assert "the map went by calles.jsonl, and otro.jsonl by dibujo.jsonl. They " in told(
        together(one), other
    )
    # And two maps that do not say, of which there is nothing to name.
    one, other = older(walk("tarde")), older(walk("bien", RIGHT))
    said = told(together(one), other)
    assert "Nothing says which are right. They " in said


# --- whatever the maps are -----------------------------------------------------


class AtRandom:
    """Maps that some people made of the same few walks, each in a way of their own."""

    def __init__(self, seed, folder):
        self.any, self.folder, self.names = random.Random(seed), folder, count()
        # The last of them gave itself no name, as before there were any.
        self.walks = [
            (token, sorted(self.any.choices(range(26), k=self.any.randint(5, 14))), day)
            for day, token in enumerate((*OTHERS, ""))
        ]
        # And some scans heard what the one before them in their second did as well.
        self.heard_both = {
            (day, cycle)
            for _, seconds, day in self.walks
            for cycle, (before, second) in enumerate(pairwise(seconds), 2)
            if before == second and self.often(0.3)
        }

    def placed(self):
        """One of the walks, or a part of it, by some notebook."""
        token, seconds, day = self.any.choice(self.walks)
        # The first two are one notebook with no coordinates and with them, the third has some.
        book = self.any.randint(0, 3)
        first, last = sorted(self.any.choices(sorted(set(seconds)), k=2))
        by = max(book, 1)
        shares = {second: random.Random(f"{by} {second}").random() for second in seconds}
        placing = Placing(
            self.any.choice(["clock", "movement"]),
            FileRead("libreta.txt", f"{book:064x}"),
            software={"enodia_version": self.any.choice(["0.16.0", "0.9.1"])},
        )
        log = FileRead("paseo.jsonl", f"{day:064x}")
        source = Source.of([], log, placing)
        source = replace(source, name=f"{book}{day}{first:07d}{last:07d}", outing=token)
        began = at(day * A_DAY + first).isoformat()
        name = f"{began}/{token}" if token else began

        def place(share):
            block = int(3 * share)
            found = Place("A y B", f"A y {block}", round(share, 4))
            if not book or (book == 2 and block == 1):
                return found
            north, east = ((0, 91), (89, 0), (0, -91))[block]  # to each of the three from B
            lat, lon = where(share * east, share * north)
            return replace(found, lat=lat, lon=lon, length_m=float(abs(north + east))).kept

        prints = [
            Fingerprint(
                place(shares[second]),
                tuple(
                    SeenNetwork("Red", f"02:00:00:00:00:{one:02x}", None, 2412, -60, None)
                    for one in ((cycle - 1, cycle) if (day, cycle) in self.heard_both else (cycle,))
                ),
                name,
                f"{name}#0",
                at(day * A_DAY + second),
                source.name,
                cycle,
            )
            for cycle, second in enumerate(seconds, 1)
            if first <= second <= last
        ]
        return prints, replace(source, coordinates=share_located(prints)), name

    def odd(self):
        """What another program left there, that does not say when it was or of what walk."""
        name = self.any.choice(["", f"{at(A_DAY).isoformat()}/{OTHERS[1]}"])
        place = Place("A y B", "A y C", self.any.choice([0.2, 0.7]))
        return Fingerprint(place, (), name, name, None if name else self.any.choice([None, at(3)]))

    def a_map(self, others):
        """A map that somebody began, or that they had from one of the others, and went on with."""
        mapa = self.folder / f"{next(self.names)}.jsonl"
        mapa.write_bytes(
            self.any.choice(others).read_bytes() if others and self.often(0.6) else b""
        )
        for _ in range(self.any.randint(1, 4)):
            before = mapa.read_bytes()
            if others and self.often(0.15):
                theirs, instead = self.any.choice(others), self.often(0.5)
                merge_maps(mapa, [theirs], instead, self.somebody())
                if instead:
                    self.is_as_theirs_has_it(mapa, theirs)
            elif others and self.often(0.05):
                mapa.write_bytes(before + self.any.choice(others).read_bytes())
            elif self.often(0.05):
                write_map(mapa, [self.odd()])
            elif before and self.often(0.2):
                self.is_in_other_hands(mapa)
            else:
                prints, source, name = self.placed()
                if write_map(mapa, prints, name, [source], self.often(0.7)):
                    self.is_not_undone(mapa, before, prints)
        return mapa

    def is_in_other_hands(self, mapa):
        """What somebody does to a map by hand, and one as an Enodia from before wrote it."""
        rows = mapa.read_bytes().splitlines(keepends=True)
        said = [row for row in rows if b'"fraction"' not in row]
        taken = [row for row in rows if b'"fraction"' in row]
        what = self.any.choice(["cut", "lines out", "another order", "an older one"])
        if what == "cut":
            at = self.any.randint(0, len(taken))
            taken = self.any.choice([taken[:at], taken[at:]]) or taken
        elif what == "lines out":
            taken = [row for row in taken if self.often(0.7)] or taken
        elif what == "another order":
            self.any.shuffle(taken)
        mapa.write_bytes(b"".join([*said, *taken]))
        # One that gave itself no name is another walk in a map that does not say its log.
        if what == "an older one" and all(outing_token(one.outing) for one in read_map(mapa)):
            older(mapa)

    def often(self, share):
        return self.any.random() < share

    def somebody(self):
        return self.any.choice([None, "Ana", "Berta"])

    def is_as_theirs_has_it(self, mapa, theirs):
        """With --replace each scan that theirs has is where it is there, one that is nowhere
        there is nowhere, and that map put in once more has nothing to change."""
        alone, again = (self.folder / f"{name}.jsonl" for name in ("suyo", "otra vez"))
        for one, was in ((alone, b""), (again, mapa.read_bytes())):
            one.write_bytes(was)
            merge_maps(one, [theirs])
        assert again.read_bytes() == mapa.read_bytes()
        # What does not say when it was, or of what walk, is no scan that the two can both have.
        now, there = (
            {key: ways for key, ways in places_of(one).items() if key[0] and key[1]}
            for one in (mapa, alone)
        )
        assert {key: now[key] for key in there} == there
        for walk, when, _ in now.keys() - there.keys():
            assert not any(
                has_no_place(one, when)
                for one in all_sources(alone)
                if walk == (one.outing or one.log.sha256)
            )

    def is_not_undone(self, mapa, before, prints):
        """What was just put in stays where it was put, and what it left with no place has none,
        whoever has the map from before."""
        was, both, alone = (self.folder / f"{name}.jsonl" for name in ("antes", "ambos", "solo"))
        was.write_bytes(before)
        for one, other in ((both, was if before else mapa), (alone, mapa)):
            one.write_bytes(mapa.read_bytes())
            merge_maps(one, [other])
        now, there = places_of(both), places_of(alone)
        assert now.keys() == there.keys()
        for one in prints:
            walk = walk_of(one.outing, read_sources(mapa)[one.source])
            assert now[walk, one.time, one.keys] == [(one.source, one.place)]


def places_of(path):
    """Where each scan of each walk of a map is, and by which source: more than once, if so.

    As it is written there, and not where the corners of others have one that is nowhere.

    A scan is told from the one that it shares a second with by what it heard, since each of
    these heard an access point of its own. By its second alone, as this was, no more was seen
    of what became of the two than the map did."""
    sources, found = read_sources(path), {}
    for one in read_map(path):
        walk = walk_of(one.outing, sources.get(one.source))
        there = one.source, one.as_written.place
        found.setdefault((walk, one.time, one.keys), []).append(there)
    return found


@pytest.mark.parametrize("seed", range(12))
def test_whatever_the_maps_are_everybody_has_the_same_one_of_them(seed, together, tmp_path):
    # Four of the first 286 made like this came out one way or another by which was put first,
    # and one notebook put right of every sixty was undone by a copy from before.
    folder = tmp_path / "mapas"
    folder.mkdir()
    several = AtRandom(seed, folder)
    for _ in range(4):
        maps = []
        for _ in range(3):
            maps.append(several.a_map(maps))
        whole = in_every_order(together, *maps)
        found, had = places_of(whole), [places_of(one) for one in maps]
        for key, ways in found.items():
            if all(key[:2]) and len(ways) > 1:
                # One line twice in a map with no cycles, and nothing says whether it is one scan
                # that `cat` put there again or two of a second that heard the same.
                same = [one for one in read_map(whole) if (one.time, one.keys) == key[1:]]
                assert all(one.cycle is None for one in same) and len(set(ways)) == 1
                assert len(ways) <= max(len(each.get(key, ())) for each in had)
        # No scan is lost but the ones that one of the maps says have no place.
        placeless = [
            (one.outing or one.log.sha256, span)
            for mapa in maps
            for one in all_sources(mapa)
            for span in (one.replaced.dropped if one.replaced else ())
        ]
        for walk, when, _ in {key for each in had for key in each} - found.keys():
            assert any(of == walk and span[0] <= when <= span[1] for of, span in placeless)


def all_sources(path):
    """Every source that a map says, and not only the last of each name."""
    said = (source_from_json(one) for one in lines(path) if "fraction" not in one)
    return [one for one in said if one is not None]


# --- a walk of two laptops ------------------------------------------------------


def test_a_walk_that_another_laptop_recorded_is_told_to_be_the_one_walk(walk, together):
    # Its own notebook calls the corners otherwise, and it was out with the one that the map has.
    mapa = together(walk("lunes"))
    text = NOTEBOOK.replace("A y", "Avenida A y")
    (merged,) = merge_maps(mapa, [walk("laptop", text, outing=OTHERS[0])])
    mine, theirs = NAME[:8], OTHERS[0][:8]
    assert merged.beside == ((theirs, mine),)
    said = format_merge("mapa.jsonl", [merged])
    assert f"{theirs} and {mine} are two logs of one walk, made at once: it counts as one." in said
    assert "The map has 1 walk and 66 fingerprints now." in said
    # Of one that the map had already nothing is said again.
    assert merge_maps(mapa, [mapa])[0].beside == ()


@pytest.mark.parametrize("parted", [True, False], ids=["part", "meet"])
def test_two_laptops_are_told_to_be_of_one_walk_by_all_that_there_is_of_the_two(
    parted, walk, together
):
    # One map has the first half of what the other laptop recorded, and another the whole of it.
    # By the half alone it was told that the two count as one walk, and below that the map has two.
    def heard(scan):
        together_then = (scan["cycle"] <= 14) is parted
        return [
            one if together_then else {**one, "bssid": one["bssid"].replace(":00:00:", ":ee:ee:")}
            for one in scan["networks"]
        ]

    records = [{**one, "networks": heard(one)} for one in scans(OTHERS[0], **MADE_WITH)]
    mine = walk("lunes")
    half = walk("mitad", FIRST_HALF, OTHERS[0], records=records)
    whole = walk("entera", outing=OTHERS[0])
    assert len({one.outing for one in read_map(together(mine, half))}) == (1 if parted else 2)
    for order in permutations((half, whole)):
        merged = merge_maps(mapa := together(mine), order)
        many = len({one.outing for one in read_map(mapa)})
        assert many == (2 if parted else 1) and {one.outings for one in merged} == {many}
        one_walk = () if parted else ((OTHERS[0][:8], NAME[:8]),)
        assert [one.beside for one in merged] == [one_walk, ()]


def test_that_two_logs_are_of_one_walk_is_told_with_the_map_that_the_second_came_in(walk, together):
    mine, laptop = walk("lunes"), walk("laptop", outing=OTHERS[0])
    another = walk("martes", outing=OTHERS[1], day=1)
    for order in permutations((laptop, another)):
        told = {one.path: one.beside for one in merge_maps(together(mine), order)}
        assert told == {laptop: ((OTHERS[0][:8], NAME[:8]),), another: ()}


def test_a_walk_that_goes_in_is_told_what_the_map_makes_of_it(walk, tmp_path):
    mapa = walk("lunes")

    def told(token, notebook="martes.txt"):
        known = read_map(mapa)
        names = {one.as_written.outing for one in known if token in one.as_written.outing}
        return format_added(known, read_sources(mapa), max(names), notebook)

    assert told(NAME) == ""
    walk("martes", NOTEBOOK.replace("A y", "Avenida A y"), OTHERS[0], 1, into=mapa)
    said = told(OTHERS[0])
    assert said.startswith("  3 corners of martes.txt are on the map under another name.")
    assert said.count("which goes by A y ") == 3 and "two logs" not in said
    # What there is in another town is told of the walk that goes there.
    walk("jueves", NOTEBOOK.replace("-34.9", "-33.9"), OTHERS[1], 2, into=mapa)
    said = told(OTHERS[1])
    assert said.startswith("  3 corners of martes.txt have the name of one that the map has somew")
    assert "A y B, 111.2 km from there" in said and "under another name" not in said
    # A second laptop is told to be one, and the second half of a walk that has a notebook of its
    # own is of the log that the first is.
    laptop = "0" * 31 + "3"
    walk("laptop", outing=laptop, into=mapa)
    assert told(laptop) == (
        f"{laptop[:8]} and {NAME[:8]} are two logs of one walk, made at once: it counts as one."
    )
    mapa = walk("mitad", FIRST_HALF)
    walk("la otra", SECOND_HALF, into=mapa)
    assert len({one.as_written.outing for one in read_map(mapa)}) == 2 and told(NAME) == ""
    # And of a walk that is not there, nothing.
    assert format_added(read_map(mapa), read_sources(mapa), "nadie/0", "nada.txt") == ""


@pytest.mark.parametrize(
    ("has", "text", "said"),
    [
        (NOTEBOOK, NOTEBOOK, "2 stretches: the map has all of them where {}."),
        (
            FIRST_HALF,
            NOTEBOOK,
            (
                "2 stretches: the map has 1 of them where {}, and the other 1 nowhere. --geocode "
                "gives a notebook its own."
            ),
        ),
        (NOTEBOOK, FIRST_HALF, "1 stretch: the map has it where {}."),
        ("", NOTEBOOK, ""),
    ],
    ids=["all of them", "some of them", "the one there is", "none"],
)
def test_a_walk_with_no_coordinates_is_told_where_the_map_has_it(walk, has, text, said, capsys):
    def of_no_place(notebook):
        return "".join(f"{row.partition(' @')[0]}\n" for row in notebook.splitlines())

    mapa = walk("lunes", has or of_no_place(NOTEBOOK))
    walk("martes", of_no_place(text), OTHERS[0], 1, into=mapa)
    known, sources = read_map(mapa), read_sources(mapa)
    (name,) = {one.as_written.outing for one in known if OTHERS[0] in one.as_written.outing}
    told = " ".join(format_added(known, sources, name, "martes.txt").split())
    said = said and f"has no coordinates for {said.format('other notebooks have the corners')}"
    assert told == (said and f"martes.txt {said}")
    # As it is of each walk of a map, but for what to do about it.
    report = " ".join(said_by(capsys, "--map", mapa, "--map-blame").split())
    assert report.count("has no coordinates for") == bool(said)
    assert not said or f"its notebook {said.partition('.')[0]} log " in report


def test_the_command_that_adds_a_walk_says_what_the_map_makes_of_it(walk, tmp_path, capsys):
    # There and then, since what the log says is that it is a walk of its own.
    mapa, laptop = walk("lunes"), "0" * 31 + "3"
    walk("laptop", outing=laptop)
    add = ("--map-add", tmp_path / "paseo-1.jsonl", tmp_path / "laptop.txt")
    added, told, corners = said_by(capsys, "--map", mapa, *add).split("\n\n")
    assert added.startswith("33 fingerprints from the outing of ")
    assert " ".join(corners.split()).startswith("There is no telling whether a corner of ")
    assert told == (
        f"{laptop[:8]} and {NAME[:8]} are two logs of one walk, made at once: it counts as one."
    )
    # Of the first walk of a map there is nothing to say but of its corners.
    alone = said_by(capsys, "--map", tmp_path / "sola.jsonl", *add)
    assert alone.startswith("33 fingerprints") and alone.split("\n\n")[1:] == [corners]
