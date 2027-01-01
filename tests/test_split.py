"""Walks taken out of a map and put in another, which putting the two together undoes."""

import fcntl
import json
import os
import random
import re
import stat
from collections import Counter
from pathlib import Path

import pytest
from conftest import no_room_past
from test_geotag import at
from test_merge import (
    A_DAY,
    FIRST_HALF,
    OTHERS,
    RIGHT,
    SECOND_HALF,
    AtRandom,
    all_sources,
    maps_in,
    places,
    places_of,
    walks_in,
)
from test_sources import MADE_WITH, NAME, NOTEBOOK, scans
from test_upgrade import older, said_by

from enodia import cli, split
from enodia.blame import blame_stretches
from enodia.fingerprint import map_in, outing_token, read_map, read_sources, walk_of
from enodia.merge import merge_maps
from enodia.netlog import said_in
from enodia.placings import MapError
from enodia.sources import without_place
from enodia.split import WalkTaken, format_split, split_map
from enodia.upgrade import Files


@pytest.fixture
def walk(tmp_path):
    return walks_in(tmp_path)


@pytest.fixture
def together(tmp_path):
    return maps_in(tmp_path)


@pytest.fixture
def three(walk, tmp_path):
    """A map of three walks, one after another as they were added, and each as a map of its own."""
    alone = [
        walk("lunes"),
        walk("martes", RIGHT, outing=OTHERS[0], day=1),
        walk("jueves", outing=OTHERS[1], day=30),
    ]
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_bytes(b"".join(one.read_bytes() for one in alone))
    return mapa, alone


def is_whole_again(together, before, *parts):
    """Whether the parts of a map are what it was, whichever goes into the other."""
    whole = together(before).read_bytes()
    return {together(*order).read_bytes() for order in (parts, parts[::-1])} == {whole}


def is_shared_out(before, *parts):
    """That each scan of a map is in one of its parts, in the order it had and to the last byte,
    but for the name of a source on the ones that had none, where their walk is in both."""
    was, *now = (
        [row for row in one.read_bytes().splitlines() if b'"fraction"' in row]
        for one in (before, *parts)
    )
    here, there = Counter(was), Counter(row for some in now for row in some)
    gone, again = list((here - there).elements()), list((there - here).elements())
    assert Counter(but_for_its_source(one) for one in gone) == Counter(
        but_for_its_source(one) for one in again
    )
    assert not any(b'"source"' in row for row in gone)
    assert {walk_in(row) for row in gone} <= set.intersection(
        *({walk_in(row) for row in some} for some in now)
    )
    for some in now:
        rows = iter([but_for_its_source(row) for row in was])
        assert all(but_for_its_source(row) in rows for row in some)
    return len(gone)


def but_for_its_source(row):
    return json.dumps({key: value for key, value in said_in(row).items() if key != "source"})


def walk_in(row):
    name = said_in(row)["outing"]
    return outing_token(name) or name


# --- which walks go -------------------------------------------------------------


def test_the_last_walk_that_was_added_leaves_the_file_there_was_before(walk, tmp_path):
    mapa = walk("lunes")
    walk("martes", outing=OTHERS[0], day=1, into=mapa)
    before = mapa.read_bytes()
    walk("jueves", outing=OTHERS[1], day=3, into=mapa)
    part = tmp_path / "parte.jsonl"
    taken = split_map(mapa, part, [OTHERS[1]])
    assert mapa.read_bytes() == before
    assert part.read_bytes() == walk("jueves", outing=OTHERS[1], day=3).read_bytes()
    assert (taken.outings, taken.fingerprints, taken.copied) == (2, 66, False)
    began = at(3 * A_DAY + 10)
    ended = at(3 * A_DAY + 170)
    name = f"{began.isoformat()}/{OTHERS[1]}"
    assert taken.walks == (WalkTaken(name, began, ended, 33, 0, 2, 0),)


@pytest.mark.parametrize("which", range(3))
def test_each_part_is_the_map_that_there_would_be_of_it(which, three, together, tmp_path):
    mapa, alone = three
    before = mapa.read_bytes()
    part = tmp_path / "parte.jsonl"
    split_map(mapa, part, [outing_token(read_map(alone[which])[0].outing)])
    rest = [one.read_bytes() for at, one in enumerate(alone) if at != which]
    assert part.read_bytes() == alone[which].read_bytes()
    assert mapa.read_bytes() == b"".join(rest)
    # And the two are the one there was, which nobody has touched but to put it back.
    merge_maps(mapa, [part])
    assert mapa.read_bytes() == before


def test_what_was_put_together_comes_apart(walk, together, tmp_path):
    mine = together(walk("lunes"), walk("jueves", outing=OTHERS[1], day=3))
    theirs = walk("martes", outing=OTHERS[0], day=1)
    mapa, part = together(mine), tmp_path / "suyo.jsonl"
    merge_maps(mapa, [theirs], given_by="María José")
    split_map(mapa, part, given_by=" maria jose")
    assert mapa.read_bytes() == mine.read_bytes()
    # It is as it was but for saying who it is from.
    assert places(part, OTHERS[0]) == places(theirs, OTHERS[0])
    assert [one.given_by for one in read_sources(part).values()] == [("María José",)]


@pytest.mark.parametrize(
    ("asked", "which"),
    [
        (["3f9a"], [0]),
        (["2026-09"], [0, 1]),
        (["2026-10-05"], [2]),
        (["2026-09-05T17:00:1"], [0]),
        (["2026-09-06 17"], [1]),
        (["2026-10", "3f9a2c1d"], [0, 2]),
        ([NAME], [0]),
    ],
)
def test_a_walk_goes_by_how_its_name_begins_or_by_when_it_did(asked, which, three, tmp_path):
    mapa, alone = three
    part = tmp_path / "parte.jsonl"
    split_map(mapa, part, asked)
    assert part.read_bytes() == b"".join(alone[one].read_bytes() for one in which)


def test_the_name_of_one_walk_is_that_one_though_that_of_another_begins_so(walk, tmp_path):
    mapa = walk("corta", outing="paseo")
    walk("larga", outing="paseo2", day=1, into=mapa)
    part = tmp_path / "parte.jsonl"
    split_map(mapa, part, ["paseo"])
    assert {one.outing for one in read_map(part)} == {f"{at(10).isoformat()}/paseo"}


def test_a_walk_with_no_name_goes_by_when_it_began(walk, tmp_path):
    mapa = walk("sin nombre", outing="")
    walk("martes", outing=OTHERS[0], day=1, into=mapa)
    part = tmp_path / "parte.jsonl"
    (one,) = split_map(mapa, part, ["2026-09-05"]).walks
    assert one.outing == at(10).isoformat() and len(read_map(part)) == len(read_map(mapa)) == 33


def test_what_no_walk_or_more_than_one_is_called_by_is_told(three, tmp_path):
    mapa, _ = three
    before, part = mapa.read_bytes(), tmp_path / "parte.jsonl"
    for asked, said in (
        (
            ["0000"],
            r'"0000" begins the name of 2 walks of .*: 00000000 and 00000000\. It takes more',
        ),
        (["zz"], r'no walk of .* has a name that begins with "zz", and none began then'),
        (["2025"], r'no walk of .* has a name that begins with "2025"'),
        (["3f9a", "2025"], 'begins with "2025"'),
        ([""], 'begins with ""'),
    ):
        with pytest.raises(MapError, match=said):
            split_map(mapa, part, asked)
        assert mapa.read_bytes() == before and not part.exists()


def test_the_walks_that_one_name_begins_are_told_each_by_its_own(walk, tmp_path):
    mapa = walk("lunes")
    walk("martes", outing="3f" + "0" * 30, day=1, into=mapa)
    walk("jueves", outing="3f8" + "0" * 29, day=3, into=mapa)
    with pytest.raises(MapError, match=r"3 walks of .*: 3f000000, 3f800000 and 3f9a2c1d\."):
        split_map(mapa, tmp_path / "parte.jsonl", ["3f"])


def test_what_went_is_told_by_when_it_was_and_from_whom(walk, together, tmp_path):
    # In whatever order the map has them, and whoever it was that somebody said it was from.
    mapa = walk("jueves", outing=OTHERS[1], day=3)
    walk("lunes", into=mapa)
    from_all = together(
        *(together(mapa, given_by=who) for who in ("Delia", "Ana", "Carla", "Berta"))
    )
    backwards = from_all.read_bytes().splitlines(keepends=True)
    from_all.write_bytes(b"".join([*backwards[34:], *backwards[:34]]))
    taken = split_map(from_all, tmp_path / "parte.jsonl", ["2026"], copy=True)
    assert [one.began for one in taken.walks] == [at(10), at(3 * A_DAY + 10)]
    assert {one.given_by for one in taken.walks} == {("Ana", "Berta", "Carla", "Delia")}


def test_a_walk_by_two_notebooks_goes_whole_and_is_told_as_one(walk, together, tmp_path):
    mapa = together(walk("ida", FIRST_HALF), walk("vuelta", SECOND_HALF))
    walk("martes", outing=OTHERS[0], day=1, into=mapa)
    assert len({one.outing for one in map_in(mapa.read_bytes())[0]}) == 3
    before, part = together(mapa), tmp_path / "parte.jsonl"
    (one,) = split_map(mapa, part, ["3f9a"]).walks
    assert (one.outing, one.fingerprints, one.left) == (f"{at(10).isoformat()}/{NAME}", 33, 0)
    assert is_whole_again(together, before, mapa, part)


def test_somebody_the_map_has_nothing_from_is_told_of_with_the_ones_it_has(
    walk, together, tmp_path
):
    mapa, part = together(walk("lunes")), tmp_path / "parte.jsonl"
    with pytest.raises(MapError, match=r"has no walk from Ana\. It says of none who it is from"):
        split_map(mapa, part, given_by="Ana")
    merge_maps(mapa, [walk("martes", outing=OTHERS[0], day=1)], given_by="Berta")
    merge_maps(mapa, [walk("jueves", outing=OTHERS[1], day=3)], given_by="Carla")
    with pytest.raises(MapError, match=r"has no walk from Ana\. It has some from Berta and Carla"):
        split_map(mapa, part, given_by="Ana")
    assert not part.exists()


def test_what_is_asked_for_in_two_ways_is_what_is_both(three, together, tmp_path):
    mapa, _ = three
    merge_maps(mapa, [mapa], given_by="Ana")
    part = tmp_path / "parte.jsonl"
    (one,) = split_map(mapa, part, ["3f9a"], street="c").walks
    assert (one.fingerprints, one.left, one.stretches, one.alone) == (33, 0, 2, 0)
    # The corner of B ends the first block and not the second.
    (one,) = split_map(mapa, tmp_path / "otra.jsonl", ["2026-09-06"], street="b").walks
    assert (one.fingerprints, one.left, one.stretches, one.alone) == (14, 19, 1, 0)
    with pytest.raises(MapError, match=r"nothing in .* is all of what was asked for at once"):
        split_map(mapa, tmp_path / "nada.jsonl", ["2026-09-06"], street="b")


# --- a walk that goes in part ---------------------------------------------------


@pytest.mark.parametrize("words", ["b", "D", "a y d", "c"])
def test_what_goes_of_a_street_is_what_map_blame_says_of_it(words, three, together, tmp_path):
    mapa, _ = three
    before, known = together(mapa), read_map(mapa)
    shown = blame_stretches(known, read_sources(mapa), words, Files(()))
    wanted = {
        one.time for each in shown.stretches for part in each.passes for one in part.fingerprints
    }
    part = tmp_path / "cuadra.jsonl"
    split_map(mapa, part, street=words, copy=words == "c")  # which is the corner of all of it
    assert {one.time for one in read_map(part)} == wanted
    if words != "c":
        assert {one.time for one in read_map(mapa)} == {one.time for one in known} - wanted
        assert is_whole_again(together, before, mapa, part)


def test_each_part_of_a_walk_says_where_it_came_from(walk, together, tmp_path):
    mapa = walk("libreta")
    before, (source, *_) = mapa.read_bytes(), mapa.read_bytes().splitlines()
    named = read_sources(mapa).keys()
    part = tmp_path / "cuadra.jsonl"
    (one,) = split_map(mapa, part, street="d").walks
    assert (one.fingerprints, one.left, one.stretches, one.alone) == (13, 20, 1, 1)
    for each in (mapa, part):
        assert each.read_bytes().splitlines()[0] == source
        assert read_sources(each).keys() == named
    assert before == together(mapa, part).read_bytes()


def test_a_scan_that_has_no_place_does_not_come_back_by_either_part(walk, together, tmp_path):
    # The one put right says of the last block that nobody went down it. With that in one part
    # alone, a copy from before put into the other had the walk go down it again.
    was = walk("entera")
    right = together(was)
    walk(
        "media", FIRST_HALF + "17:01:51 A y F @ -34.899000, -56.199000\n", into=right, instead=True
    )
    assert any(one.replaced.dropped for one in all_sources(right))
    part = tmp_path / "cuadra.jsonl"
    whole = together(right)
    split_map(right, part, street="b")
    assert is_whole_again(together, whole, right, part)
    for each in (right, part):
        assert all(one.replaced.dropped for one in all_sources(each))
        assert not {one.time for one in read_map(together(each, was))} - {
            one.time for one in read_map(whole)
        }


def test_what_has_no_place_is_said_beside_the_scans_of_another_notebook_too(
    walk, together, tmp_path
):
    # Where the one that says it has nothing of its own, and the walk has scans by another.
    was = walk("entera")
    right = together(was)
    walk("media", FIRST_HALF, into=right, instead=True)
    some = SECOND_HALF.replace("17:02:50", "17:02:20")
    later = walk("tramo", some)
    for name in ("tramo bis", "tramo ter"):  # which makes it the better of the two
        walk(name, f"{some}# {name}\n", into=later, instead=True)
    mapa, part = together(right, later), tmp_path / "cuadra.jsonl"
    whole = together(mapa)
    nowhere = {one.time for one in read_map(was)} - {one.time for one in read_map(whole)}
    assert min(nowhere) > at(140)
    split_map(mapa, part, street="d")
    assert {one.source for one in map_in(part.read_bytes())[0]}.isdisjoint(
        one.name for one in all_sources(part) if one.replaced.dropped
    )
    for each in (mapa, part):
        assert nowhere.isdisjoint(one.time for one in read_map(together(each, was)))
    assert is_whole_again(together, whole, mapa, part)


def test_what_is_said_of_a_walk_goes_with_it_though_no_scan_is_by_it(three, walk, tmp_path):
    # As where somebody took the scans of another placing of it out of the file by hand.
    mapa, alone = three
    said = walk("otra", RIGHT.replace("17:01:20", "17:01:30")).read_bytes().splitlines(True)[0]
    mapa.write_bytes(said + mapa.read_bytes())
    split_map(mapa, tmp_path / "otro.jsonl", [OTHERS[1]])
    assert mapa.read_bytes() == said + alone[0].read_bytes() + alone[1].read_bytes()
    split_map(mapa, tmp_path / "parte.jsonl", ["3f9a"])
    assert mapa.read_bytes() == alone[1].read_bytes()
    assert (tmp_path / "parte.jsonl").read_bytes() == said + alone[0].read_bytes()


def test_what_says_only_that_some_scans_have_no_place_goes_with_the_rest_of_its_walk(
    walk, together, tmp_path
):
    # The half that was put right with no place for the other, which another notebook has now.
    mapa = together(walk("entera"))
    walk("media", FIRST_HALF, into=mapa, instead=True)
    walk("mejor", RIGHT.replace("17:02:50", "17:01:40"), into=mapa, instead=True)
    walk("martes", outing=OTHERS[0], day=1, into=mapa)
    before = together(mapa)
    of_it = [one for one in all_sources(before) if one.outing == NAME]
    part, other = tmp_path / "parte.jsonl", tmp_path / "martes.jsonl"
    split_map(mapa, part, ["3f9a"])
    assert all_sources(part) == of_it
    assert {one.outing for one in all_sources(mapa)} == {OTHERS[0]}
    assert is_whole_again(together, before, mapa, part)
    # And it stays where what goes is another walk.
    mapa.write_bytes(before.read_bytes())
    split_map(mapa, other, [OTHERS[0]])
    assert all_sources(mapa) == of_it
    assert is_whole_again(together, before, mapa, other)


def test_the_parts_of_a_walk_that_says_nothing_of_its_source_are_one_still(
    walk, together, tmp_path
):
    # A source is named by what it has, so the two were two placings of the walk to whoever put
    # them together, and to a copy of the whole a third.
    mapa = older(walk("vieja"))
    walk("martes", outing=OTHERS[0], day=1, into=mapa)
    before, part = together(mapa), tmp_path / "cuadra.jsonl"
    rows = mapa.read_bytes().splitlines()
    split_map(mapa, part, street="d", outings=["3f9a"])
    assert {one.name for one in all_sources(part)} < {one.name for one in all_sources(mapa)}
    assert is_whole_again(together, before, mapa, part)
    assert is_whole_again(together, before, mapa, before)
    # One that goes whole, or stays, is as it was: not a line of the map is written again.
    mapa.write_bytes(b"".join(row + b"\n" for row in rows))
    split_map(mapa, tmp_path / "vieja entera.jsonl", ["3f9a"])
    both = [
        *mapa.read_bytes().splitlines(),
        *(tmp_path / "vieja entera.jsonl").read_bytes().splitlines(),
    ]
    assert sorted(both) == sorted(rows)


@pytest.mark.parametrize("meet", [False, True], ids=["each whole", "from where the other ends"])
def test_what_a_map_has_in_two_places_is_in_both_still(meet, walk, together, tmp_path):
    # The scans of a walk with no source had to be written again, and what was written was the
    # whole map with each scan in it once. The other place of each of these was in neither part.
    first, second = (
        older(one).read_bytes().splitlines(keepends=True)
        for one in (walk("una"), walk("otra", RIGHT))
    )
    if meet:  # and one scan is on a street by the one, and on the next one by the other
        first, second = first[:18], second[17:]
    other = walk("martes", outing=OTHERS[0], day=1).read_bytes()
    whole, mapa, part = (tmp_path / f"{name}.jsonl" for name in ("entero", "mapa", "cuadra"))
    for one in (whole, mapa):
        one.write_bytes(b"".join([*first, *second, other]))
    split_map(mapa, part, ["3f9a"], street="d")
    assert is_shared_out(whole, mapa, part) == len(first) + len(second)
    assert is_whole_again(together, whole, mapa, part)
    assert mapa.read_bytes().endswith(other)


def test_a_scan_of_no_walk_is_as_it_was_and_a_letter_that_is_none_is_no_obstacle(
    walk, together, tmp_path
):
    # What does not say of which walk it is, or when it was, is told by all that it says.
    mapa, part = older(walk("vieja")), tmp_path / "cuadra.jsonl"
    rows = mapa.read_bytes().replace(b'"Red"', b'"Caf\xe9"').splitlines(keepends=True)
    loose = [
        re.sub(rb'"outing": "[^"]*", "walk": "[^"]*"', b'"outing": "", "walk": ""', row)
        for row in (rows[2], rows[-2])
    ]
    timeless = [re.sub(rb'"time": "[^"]*"', b'"time": null', row) for row in (rows[3], rows[-3])]
    odd = [b'{"nota": "caf\xe9"}\n', *loose, *timeless]
    assert len({*rows, *odd}) == 38
    mapa.write_bytes(b"".join([*rows, *odd]))
    whole = together(mapa)
    split_map(mapa, part, street="d")
    both = [one.read_bytes().splitlines(keepends=True) for one in (mapa, part)]
    assert [row for row in both[0] if row in odd] == [odd[0], odd[1], odd[3]]
    assert [row for row in both[1] if row in odd] == [odd[2], odd[4]]
    # The rest say that nothing is known of where they came from, as they do once they are in a
    # map with others.
    named = [row for some in both for row in some if row not in odd]
    assert len(named) == 35 and {*named} <= {*whole.read_bytes().splitlines(keepends=True)}
    assert is_whole_again(together, whole, mapa, part)


def test_what_another_program_left_in_the_map_stays_in_it(three, tmp_path):
    mapa, _ = three
    odd = b'{"nota": "comprar pilas"}\nno es json\n'
    rows = mapa.read_bytes().splitlines(keepends=True)
    mapa.write_bytes(b"".join([rows[0], odd, *rows[1:]]))
    part = tmp_path / "parte.jsonl"
    split_map(mapa, part, ["3f9a"])
    assert mapa.read_bytes() == odd + b"".join(rows[34:])
    assert part.read_bytes() == b"".join(rows[:34])


def test_a_walk_of_two_laptops_goes_by_each_of_its_logs(walk, together, tmp_path):
    # It counts as one, and what is asked for is one of the two that recorded it.
    two = together(walk("lunes"), walk("laptop", outing=OTHERS[0]))
    mapa = together(two)
    walk("jueves", outing=OTHERS[1], day=3, into=mapa)
    said = "00000000 is another log of the walk of 3f9a2c1d, and it"
    copy = split_map(mapa, tmp_path / "copia.jsonl", ["3f9a"], copy=True)
    assert f"{said} has both." in " ".join(format_split(copy).split())
    taken = split_map(mapa, tmp_path / "parte.jsonl", ["3f9a"])
    assert taken.beside == (("3f9a2c1d", "00000000"),)
    assert (taken.outings, taken.fingerprints) == (2, 66)
    assert f"{said} still has that one." in " ".join(format_split(taken).split())
    # With both of them out there is nothing to say of either.
    assert split_map(two, tmp_path / "dos.jsonl", ["2026"], copy=True).beside == ()


def test_of_a_street_there_is_nothing_to_say_of_another_log(walk, together, tmp_path):
    # What was heard down it is what was asked for, in either log. One was turned off halfway.
    two = together(walk("lunes"), walk("laptop", FIRST_HALF, outing=OTHERS[0]))
    taken = split_map(two, tmp_path / "cuadra.jsonl", street="b")
    assert [(one.fingerprints, one.left) for one in taken.walks] == [(21, 0), (20, 13)]
    assert taken.beside == ()
    # Of three the two that stay are told, by their names.
    names = ["b" * 32, "a" * 32]
    three_of_them = together(
        walk("la mia"), *(walk(f"de {name[0]}", outing=name) for name in names)
    )
    taken = split_map(three_of_them, tmp_path / "una.jsonl", ["3f9a"])
    assert taken.beside == (("3f9a2c1d", "aaaaaaaa"), ("3f9a2c1d", "bbbbbbbb"))


# --- what is written ------------------------------------------------------------


def test_with_copy_the_map_stays_as_it_is(three, tmp_path):
    mapa, alone = three
    before, was = mapa.read_bytes(), mapa.stat()
    mapa.chmod(0o444)
    part = tmp_path / "parte.jsonl"
    copied = split_map(mapa, part, ["3f9a"], copy=True)
    assert copied.copied and (copied.outings, copied.fingerprints) == (3, 99)
    assert part.read_bytes() == alone[0].read_bytes()
    assert mapa.read_bytes() == before and mapa.stat().st_ino == was.st_ino
    assert not (tmp_path / "mapa.jsonl.lock").exists()  # nothing was written that has to wait
    # All of it is a copy like any other, and with nothing left in the map it is none.
    split_map(mapa, tmp_path / "toda.jsonl", street="c", copy=True)
    assert (tmp_path / "toda.jsonl").read_bytes() == before
    with pytest.raises(MapError, match="nothing would be left of it"):
        split_map(mapa, tmp_path / "otra.jsonl", street="c")
    assert mapa.read_bytes() == before and not (tmp_path / "otra.jsonl").exists()


def test_only_its_owner_can_read_what_was_made_and_the_map_is_as_shut_as_it_was(three, tmp_path):
    mapa, _ = three
    mapa.chmod(0o640)
    part = tmp_path / "parte.jsonl"
    old = os.umask(0)
    try:
        split_map(mapa, part, ["3f9a"])
    finally:
        os.umask(old)
    assert [stat.S_IMODE(one.stat().st_mode) for one in (part, mapa)] == [0o600, 0o640]


@pytest.mark.parametrize("what", ["a file", "a link to nothing", "the map"])
def test_it_never_goes_into_a_file_that_was_there(what, three, tmp_path):
    mapa, _ = three
    before = mapa.read_bytes()
    part = mapa if what == "the map" else tmp_path / "parte.jsonl"
    if what == "a file":
        part.write_text("algo\n", encoding="utf-8")
    elif what == "a link to nothing":
        part.symlink_to(tmp_path / "otro.jsonl")
    with pytest.raises(MapError, match="is there already and was left alone"):
        split_map(mapa, part, ["3f9a"])
    assert mapa.read_bytes() == before and not (tmp_path / "otro.jsonl").exists()
    if what == "a file":
        assert part.read_text(encoding="utf-8") == "algo\n"


def test_a_walk_is_in_one_of_the_two_whatever_stops_it(three, tmp_path, monkeypatch):
    mapa, alone = three
    before, part = mapa.read_bytes(), tmp_path / "parte.jsonl"
    # A disk that fills up as the new one is written, or as the map is.
    for room in (100, len(alone[0].read_bytes()) + 100):
        with no_room_past(room), pytest.raises(OSError):
            split_map(mapa, part, ["3f9a"])
        assert mapa.read_bytes() == before and not part.exists()
    # Somebody who stops it before the map is another one, or right after.
    puts = split.put_in_place
    for after in (False, True):

        def stopped(target, written, after=after):
            if after:
                puts(target, written)
            raise KeyboardInterrupt

        monkeypatch.setattr(split, "put_in_place", stopped)
        with pytest.raises(KeyboardInterrupt):
            split_map(mapa, part, ["3f9a"])
        assert (mapa.read_bytes() == before) is not after and part.exists() is after
    assert part.read_bytes() == alone[0].read_bytes()


def test_the_new_one_is_on_the_disk_before_the_map_loses_anything(three, tmp_path, monkeypatch):
    # With a power cut in between the walk is in both, and never in neither.
    mapa, alone = three
    before, part, done = mapa.read_bytes(), tmp_path / "parte.jsonl", []
    syncs, puts, handles = os.fsync, split.put_in_place, len(os.listdir("/proc/self/fd"))

    def on_the_disk(handle):
        kept = os.fstat(handle)
        done.append(kept.st_size if stat.S_ISREG(kept.st_mode) else Path(f"/proc/self/fd/{handle}"))
        done[-1] = done[-1].resolve() if isinstance(done[-1], Path) else done[-1]
        syncs(handle)

    def put_there(target, written):
        done.append("the map")
        puts(target, written)

    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", on_the_disk)
        patched.setattr(split, "put_in_place", put_there)
        split_map(mapa, part, ["3f9a"])
    assert done[:3] == [len(alone[0].read_bytes()), tmp_path.resolve(), "the map"]
    assert len(os.listdir("/proc/self/fd")) == handles
    # And where it cannot be put on the disk, or the folder it is in cannot, the map has it all.
    for which in (0, 1):
        mapa.write_bytes(before)
        again, left = tmp_path / f"otra-{which}.jsonl", iter(range(9))

        def refused(handle, which=which, left=left):
            if next(left) == which:
                raise OSError("no")
            syncs(handle)

        with monkeypatch.context() as patched, pytest.raises(OSError, match="no"):
            patched.setattr(os, "fsync", refused)
            split_map(mapa, again, ["3f9a"])
        assert mapa.read_bytes() == before and not again.exists()


def test_the_map_is_held_and_is_the_file_that_its_name_leads_to(three, tmp_path, monkeypatch):
    # A walk that somebody added in the meantime would be gone with the map it was added to.
    mapa, alone = three
    named, makes, held = tmp_path / "enlace.jsonl", split._make, []
    named.symlink_to(mapa)

    def made(*args):
        with open(tmp_path / "mapa.jsonl.lock", "rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held.append(True)
        makes(*args)

    monkeypatch.setattr(split, "_make", made)
    split_map(named, tmp_path / "parte.jsonl", ["3f9a"])
    assert held == [True] and named.is_symlink()
    assert mapa.read_bytes() == alone[1].read_bytes() + alone[2].read_bytes()


def test_what_would_not_say_the_same_is_not_written(three, tmp_path, monkeypatch):
    # The last thing before anything is written, for whatever nobody thought of.
    mapa, _ = three
    before, part = mapa.read_bytes(), tmp_path / "parte.jsonl"
    shares = split._Found.shared_out
    for spoiled in (0, 1):

        def lost(found, spoiled=spoiled):
            parts = list(shares(found))
            parts[spoiled] = b"".join(parts[spoiled].splitlines(keepends=True)[:-1])
            return tuple(parts)

        monkeypatch.setattr(split._Found, "shared_out", lost)
        with pytest.raises(MapError, match="left as it was, since what was going to be written"):
            split_map(mapa, part, ["3f9a"])
        assert mapa.read_bytes() == before and not part.exists()


@pytest.mark.parametrize("seed", range(16))
def test_whatever_is_taken_out_of_whatever_map_the_two_are_what_it_was(seed, together, tmp_path):
    any_ = random.Random(seed)
    folder = tmp_path / "mapas"
    folder.mkdir()
    several, maps, done, named = AtRandom(seed, folder), [], 0, 0
    for at_ in range(8):
        maps.append(several.a_map(maps[-3:]))
        whole, mapa = (tmp_path / f"{name}-{at_}.jsonl" for name in ("entero", "mapa"))
        whole.write_bytes(maps[-1].read_bytes())
        if any_.random() < 0.3:
            whole.write_bytes(whole.read_bytes() + any_.choice(maps).read_bytes())
        if seed % 2:
            older(whole)  # whose walks say nothing of where they came from
        mapa.write_bytes(whole.read_bytes())
        prints, sources = map_in(mapa.read_bytes())
        names = sorted({one.outing for one in prints if one.outing})
        how = {}
        if names and any_.random() < 0.6:
            some = any_.sample(names, min(len(names), any_.randint(1, 2)))
            how["outings"] = [outing_token(one) or one for one in some]
        if not how or any_.random() < 0.6:
            how["street"] = any_.choice(["y 0", "y 1", "y 2", "b", "c"])
        part, copy = tmp_path / f"parte-{at_}.jsonl", any_.random() < 0.2
        try:
            taken = split_map(mapa, part, copy=copy, **how)
        except MapError:
            assert mapa.read_bytes() == whole.read_bytes() and not part.exists()
            continue
        done += 1
        assert is_whole_again(together, whole, mapa, part)
        named += 0 if copy else is_shared_out(whole, mapa, part)
        # No copy of the map from before gets back by either what the map says has no place.
        for third in maps[-4:-1]:
            there, with_all, *with_each = (
                places_of(one if one is third else together(one, third))
                for one in (third, whole, part, mapa)
            )
            nowhere = {key for key in there.keys() - with_all.keys() if all(key[:2])}
            for one, after in zip((part, mapa), with_each, strict=True):
                walks = {key[0] for key in places_of(one)}
                assert not {key for key in nowhere if key[0] in walks} & after.keys()
        now = [map_in(one.read_bytes())[0] for one in (part, mapa)]
        # And each says no more of where its scans came from than there is to say of them.
        idle = {one.name for one in all_sources(whole)} - {one.source for one in prints}
        for one, has in zip((part, mapa), now, strict=True):
            said = {source.name for source in all_sources(one) if not without_place(source)}
            assert said <= {each.source for each in has} | idle
        assert mapa.read_bytes() == whole.read_bytes() or not copy
        assert sum(one.fingerprints for one in taken.walks) == len(now[0])
        assert taken.fingerprints == len(now[1])
        if "outings" in how:
            asked = {
                walk_of(one.outing, sources.get(one.source)) for one in prints if one.outing in some
            }
            assert {walk_of(one.outing, sources.get(one.source)) for one in now[0]} <= asked
    assert done > 1 and (named > 0) is bool(seed % 2)


# --- the command ----------------------------------------------------------------


def test_the_command_takes_walks_out_and_says_how_to_put_them_back(walk, tmp_path, capsys):
    mapa, part = tmp_path / "mapa.jsonl", tmp_path / "parte.jsonl"
    mapa.write_bytes(walk("lunes").read_bytes())
    merge_maps(mapa, [walk("martes", RIGHT, outing=OTHERS[0], day=1)], given_by="Ana")
    before = mapa.read_bytes()
    said = said_by(capsys, "--map", mapa, "--map-split", part, "--on", "A", "Y", "d")
    head, _, tail = said.partition("  The map has ")
    assert (
        head
        == f"""\
Taken out of {mapa} and put in {part}:
  3f9a2c1d, 2026-09-05 17:01:50 to 17:02:50
    13 of its 33 fingerprints on 1 stretch, which the map has nothing on now
  00000000, 2026-09-06 17:01:20 to 17:02:50
    19 of its 33 fingerprints on 1 stretch, which the map has nothing on now
    given by Ana
"""
    )
    back = f"--map-merge {part} puts it back."
    assert " ".join(tail.split()) == f"2 walks and 34 fingerprints now. {back}"
    said_by(capsys, "--map", mapa, "--map-merge", part)
    assert mapa.read_bytes() == before
    part = tmp_path / "copia.jsonl"
    said = said_by(capsys, "--map", mapa, "--map-split", part, "--from", "ana", "--copy")
    assert (
        said
        == f"""\
Copied from {mapa} into {part}:
  00000000, 2026-09-06 17:00:10 to 17:02:50
    33 fingerprints on 2 stretches
    given by Ana
  The map is as it was.
"""
    )
    assert mapa.read_bytes() == before
    part = tmp_path / "otra.jsonl"
    said_by(capsys, "--map", mapa, "--map-split", part, "--outing", "3f9a", "--on", "c", "d")
    assert len(read_map(part)) == 13


def test_the_stretches_that_the_map_has_nothing_on_now_are_told(walk, tmp_path, capsys):
    mapa = walk("lunes")
    walk("media", FIRST_HALF, outing=OTHERS[0], day=1, into=mapa)
    command = ("--map", mapa, "--map-split")
    said = said_by(capsys, *command, tmp_path / "a.jsonl", "--outing", "3f9a", "--copy")
    assert "    33 fingerprints on 2 stretches\n" in said
    said = said_by(capsys, *command, tmp_path / "b.jsonl", "--outing", "3f9a")
    assert "    33 fingerprints on 2 stretches, 1 of which the map has nothing on now\n" in said
    said = said_by(
        capsys, "--map", tmp_path / "b.jsonl", *command[2:], tmp_path / "c.jsonl", "--on", "b"
    )
    assert "    20 of its 33 fingerprints on 1 stretch, which the map has nothing on now\n" in said


@pytest.mark.parametrize("again", [1, 2])
def test_a_street_alone_was_gone_down_as_often_as_in_the_map(
    again, walk, together, tmp_path, capsys
):
    # Two people went round a block and down the first street of it again, and of that time the card
    # had one scan. The street alone has nothing of the turn, and the scan was one more of the first
    # time down it. So there was nothing to check the map with.
    went = (
        "17:00:10 A y B @ -34.900000, -56.200000\n",
        "17:01:00 A y C @ -34.900000, -56.199000\n",
        "17:01:50 D y C @ -34.901000, -56.199000\n",
        "17:02:40 D y B @ -34.901000, -56.200000\n",
        "17:03:30 A y B @ -34.900000, -56.200000\n",
        "17:04:20 A y C @ -34.900000, -56.199000\n",
    )
    records = scans(**MADE_WITH)
    mine = walk("mia", "".join(went[:4]), records=records[:42] + records[45 : 45 + again])
    mapa, part = together(mine, walk("suya", "".join(went[3:]))), tmp_path / "calle.jsonl"
    said_by(capsys, "--map", mapa, "--map-split", part, "--on", "A")
    said = said_by(capsys, "--map", part, "--check-map")
    assert said.startswith(f"Map: {10 + again} fingerprints, 2 walks over 1 stretch, 1 outing.\n")


def test_a_wait_at_a_corner_is_no_stretch(walk, tmp_path):
    waited = NOTEBOOK.replace("A y D @ -34.900000, -56.198000", "A y C @ -34.900000, -56.199000")
    mapa = walk("espera", waited)
    whole = split_map(mapa, tmp_path / "toda.jsonl", ["3f9a"], copy=True)
    assert "33 fingerprints on 1 stretch\n" in format_split(whole)
    # What was heard while it lasted was heard on the street that crosses there too.
    other = "17:00:10 C y A @ -34.900000, -56.199000\n17:02:50 C y E @ -34.901000, -56.199000\n"
    walk("cruza", other, outing=OTHERS[0], day=1, into=mapa)
    taken = split_map(mapa, tmp_path / "parte.jsonl", street="c")
    assert [(one.fingerprints, one.left, one.stretches) for one in taken.walks] == [
        (13, 20, 0),
        (33, 0, 1),
    ]
    assert "    13 of its 33 fingerprints, all of them at a stop\n" in format_split(taken)


def test_each_time_that_it_is_said_what_to_take_counts(three, tmp_path, capsys):
    # Of two of one flag the last was the one that was heard, and nothing said so.
    mapa, alone = three
    part = tmp_path / "parte.jsonl"
    said_by(
        capsys,
        "--map",
        mapa,
        "--map-split",
        part,
        "--outing",
        "3f9a",
        "--outing",
        "2026-10",
        "--copy",
    )
    assert part.read_bytes() == alone[0].read_bytes() + alone[2].read_bytes()
    err = said_by(
        capsys,
        "--map",
        mapa,
        "--map-split",
        tmp_path / "b.jsonl",
        "--on",
        "z",
        "--on",
        "b",
        status=1,
    )
    assert 'has no street called "z b"' in err


@pytest.mark.parametrize(
    ("command", "said"),
    [
        (("--map-split", "x.jsonl"), "--map-split: what to take out of the map is needed"),
        (
            ("--map-split", "x.jsonl", "--copy"),
            "--map-split: what to take out of the map is needed",
        ),
        (("--on", "A"), "--on: only meaningful together with --map-split"),
        (("--copy", "--check-map"), "--copy: only meaningful together with --map-split"),
        (("--map-split", "x.jsonl", "--on", "A", "--check-map"), "--map-split"),
        (("--map-split", "x.jsonl", "--from", "  "), "--from: it takes the name of whoever"),
        (("--map-split", "x.jsonl", "--from", "Ana", "--replace"), "--replace: only meaningful"),
        (
            ("--map-add", "a.jsonl", "b.txt", "--outing", "3f", "4a"),
            "--outing: one walk at a time, and it was given 2. Only --map-split takes several",
        ),
        (
            ("--reconcile", "a.jsonl", "b.txt", "--outing", "3f", "--outing", "4a"),
            "--outing: one walk at a time, and it was given 2. Only --map-split takes several",
        ),
        (
            ("--dataset-create", "a.jsonl", "--out", "d", "--outing", "3f", "4a"),
            "--outing: one walk at a time, and it was given 2",
        ),
        (
            ("--dataset-verify", "d", "--outing", "3f"),
            "--outing does not apply to this dataset command",
        ),
        (("--map-split",), "argument --map-split: expected one argument"),
    ],
)
def test_what_the_command_does_not_go_with(command, said, capsys):
    with pytest.raises(SystemExit) as ended:
        cli.main(list(command))
    assert ended.value.code == 2 and said in capsys.readouterr().err


def test_what_is_no_map_has_nothing_to_take_out(walk, tmp_path, capsys):
    mapa, part = walk("libreta"), tmp_path / "parte.jsonl"
    log, note, later = tmp_path / "paseo-0.jsonl", tmp_path / "libreta.txt", tmp_path / "l.jsonl"
    later.write_text(mapa.read_text("utf-8").replace('"schema": 2', '"schema": 3'), "utf-8")
    for odd, said in (
        (log, f"{log}: that is a log."),
        (note, f"{note}: there is no map in it"),
        (later, f"{later}: a later Enodia made it"),
        (tmp_path / "ninguno.jsonl", "ninguno.jsonl: no such map."),
        (tmp_path, "Is a directory"),
    ):
        err = said_by(capsys, "--map", odd, "--map-split", part, "--outing", "3f9a", status=1)
        assert err.startswith("error: ") and said in err and not part.exists()
    err = said_by(capsys, "--map", mapa, "--map-split", part, "--on", "Artigas", status=1)
    assert f'{mapa} has no street called "Artigas", and no corner. --map-blame says which' in err
    err = said_by(
        capsys, "--map", mapa, "--map-split", tmp_path / "no" / "x", "--on", "b", status=1
    )
    assert "No such file or directory" in err
    assert not list(tmp_path.glob("ninguno*"))
    with pytest.raises(FileNotFoundError):  # and it leaves no lock beside what is not there
        split_map(tmp_path / "ninguno.jsonl", part, ["3f9a"])
    assert not list(tmp_path.glob("ninguno*"))
