"""Maps put together, with each scan of each walk in them once."""

import json
import random
from collections import Counter
from dataclasses import replace
from itertools import count, permutations

import pytest
from test_geotag import at, gps, jsonl, route
from test_same import ANOTHER_TOWN, MINE, THEIRS, days, names_in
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
)
from test_upgrade import as_it_was, older, said_by

from enodia import cli, merge
from enodia.fingerprint import (
    Fingerprint,
    OtherNamesError,
    Place,
    add_to_map,
    doubled_walks,
    map_in,
    read_map,
    read_sources,
    walk_of,
    write_map,
)
from enodia.merge import MergeError, format_added, format_merge, merge_maps
from enodia.netlog import SeenNetwork, one_line
from enodia.sources import (
    FileRead,
    Placing,
    Replaced,
    Source,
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


@pytest.fixture
def together(tmp_path):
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
    assert (first.outings, first.fingerprints) == (1, 33)
    assert (second.outings, second.fingerprints) == (2, 66)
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
    assert (one.had.placed.notebook.file, one.has.placed.notebook.file) == (
        "tarde.txt",
        "bien.txt",
    )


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


def test_with_replace_a_scan_that_theirs_has_no_place_for_has_none(walk, together):
    whole, half = walk("entera"), walk("media", FIRST_HALF)
    mapa = together(whole)
    (merged,) = merge_maps(mapa, [half], instead=True)
    assert (len(read_map(mapa)), merged.walks[0].gone) == (21, 12)
    (source,) = read_sources(mapa).values()
    assert source.replaced.dropped == ((at(115), at(170)),)
    assert in_every_order(together, mapa, whole, half).read_bytes() == mapa.read_bytes()


def test_with_replace_a_walk_that_theirs_has_by_two_notebooks_is_by_the_two(walk, together):
    # What the one has no place for is where the other has it, and not nowhere.
    mine, theirs = walk("mia", RIGHT), walk("ida", FIRST_HALF)
    walk("vuelta", SECOND_HALF, into=theirs)
    mapa = together(mine)
    merge_maps(mapa, [theirs], instead=True)
    assert places(mapa) == places(theirs) and len(places(mapa)) == 33
    assert [one.replaced.dropped for one in read_sources(mapa).values()] == [(), ()]
    assert in_every_order(together, mapa, mine, theirs).read_bytes() == mapa.read_bytes()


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
    write_map(first, [*odd, odd[0]])
    write_map(second, odd[1:])
    both = in_every_order(together, first, second)
    assert len(read_map(both)) == 2 and len(read_sources(both)) == 1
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
    assert len(read_map(in_every_order(together, named, mixed, mapa))) == 34


# --- what else there may be in the file ----------------------------------------


def test_what_other_programs_left_in_a_map_stays_in_it(walk, together):
    one, other = walk("lunes"), walk("martes", outing=OTHERS[0], day=1)
    left = b'{"note": "caf\xe9"}\n', b"nada\n", b'{"a": 1}\n'
    one.write_bytes(left[1] + one.read_bytes() + left[0])
    other.write_bytes(other.read_bytes() + left[2] + left[1])
    whole = in_every_order(together, one, other).read_bytes()
    assert whole.endswith(b"".join(sorted(left)))
    assert whole.count(b"nada\n") == 1 and len(map_in(whole)[0]) == 66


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
    with pytest.raises(MergeError, match="a later Enodia made it"):
        merge_maps(mine, [theirs])
    with pytest.raises(MergeError, match="a later Enodia made it"):
        merge_maps(theirs, [mine])
    assert mine.read_bytes() == before


def test_a_map_that_would_not_say_the_same_is_not_written(walk, tmp_path, monkeypatch):
    # The last thing before the file is replaced, for whatever nobody thought of.
    mapa, old = walk("mia", outing=OTHERS[0], day=1), older(walk("vieja"))
    before = mapa.read_bytes()
    monkeypatch.setattr(merge, "completed", lambda says, one, usual: {**says, "fraction": 0})
    with pytest.raises(MergeError, match="left as it was"):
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
    with pytest.raises(MergeError) as error:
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
  The map has 1 walk and 33 fingerprints now.

{other} put in {mapa}:
  1 walk added, 33 fingerprints, from María José. It went down 2 stretches, all of which
  the map had, and heard 31 access points on those, all of which had been heard there
  before.
  The map has 2 walks and 66 fingerprints now.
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
        (("--from", "Ana"), "--from: only meaningful together with --map-add or --map-merge"),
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
    for where in ("una", "otra"):
        (tmp_path / where).mkdir()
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

    def placed(self):
        """One of the walks, or a part of it, by some notebook."""
        token, seconds, day = self.any.choice(self.walks)
        book = self.any.randint(0, 3)
        first, last = sorted(self.any.choices(sorted(set(seconds)), k=2))
        where = {second: random.Random(f"{book} {second}").random() for second in seconds}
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
        prints = [
            Fingerprint(
                Place("A y B", f"A y {int(3 * where[second])}", round(where[second], 4)),
                (SeenNetwork("Red", f"02:00:00:00:00:{cycle:02x}", None, 2412, -60, None),),
                name,
                f"{name}#0",
                at(day * A_DAY + second),
                source.name,
                cycle,
            )
            for cycle, second in enumerate(seconds, 1)
            if first <= second <= last
        ]
        return prints, source, name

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
                merge_maps(mapa, [self.any.choice(others)], self.often(0.5), self.somebody())
            elif others and self.often(0.05):
                mapa.write_bytes(before + self.any.choice(others).read_bytes())
            elif self.often(0.05):
                write_map(mapa, [self.odd()])
            else:
                prints, source, name = self.placed()
                if write_map(mapa, prints, name, [source], self.often(0.7)):
                    self.is_not_undone(mapa, before, prints)
        return mapa

    def often(self, share):
        return self.any.random() < share

    def somebody(self):
        return self.any.choice([None, "Ana", "Berta"])

    def is_not_undone(self, mapa, before, prints):
        """What was just put in stays where it was put, and what it left with no place has none,
        whoever has the map from before."""
        was, both = self.folder / "antes.jsonl", self.folder / "ambos.jsonl"
        was.write_bytes(before)
        both.write_bytes(mapa.read_bytes())
        merge_maps(both, [was if before else mapa])
        now, there = places_of(both), places_of(mapa)
        assert now.keys() == there.keys()
        for one in prints:
            walk = walk_of(one.outing, read_sources(mapa)[one.source])
            assert now[walk, one.time] == [(one.source, one.place)]


def places_of(path):
    """Where each scan of each walk of a map is, and by which source: more than once, if so."""
    sources, found = read_sources(path), {}
    for one in read_map(path):
        walk = walk_of(one.outing, sources.get(one.source))
        ways = found.setdefault((walk, one.time), [])
        if (one.source, one.place) not in ways:  # two scans of one second are at one place
            ways.append((one.source, one.place))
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
        found = places_of(whole)
        assert all(len(ways) == 1 for (walk, when), ways in found.items() if walk and when)
        # No scan is lost but the ones that one of the maps says have no place.
        placeless = [
            (one.outing or one.log.sha256, span)
            for mapa in maps
            for one in all_sources(mapa)
            for span in (one.replaced.dropped if one.replaced else ())
        ]
        for walk, when in {key for mapa in maps for key in places_of(mapa)} - found.keys():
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


def test_the_command_that_adds_a_walk_says_what_the_map_makes_of_it(walk, tmp_path, capsys):
    # There and then, since what the log says is that it is a walk of its own.
    mapa, laptop = walk("lunes"), "0" * 31 + "3"
    walk("laptop", outing=laptop)
    add = ("--map-add", tmp_path / "paseo-1.jsonl", tmp_path / "laptop.txt")
    added, told = said_by(capsys, "--map", mapa, *add).split("\n\n")
    assert added.startswith("33 fingerprints from the outing of ")
    assert told == (
        f"{laptop[:8]} and {NAME[:8]} are two logs of one walk, made at once: it counts as one.\n"
    )
    # Of the first walk of a map there is nothing else to say.
    alone = said_by(capsys, "--map", tmp_path / "sola.jsonl", *add)
    assert alone.startswith("33 fingerprints") and alone.count("\n") == 1
