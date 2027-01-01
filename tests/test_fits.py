"""Whether what others heard agrees with what was made of a walk that two maps had in two ways."""

from itertools import count, permutations

import pytest
from test_astray import FOURTH, ON_COLÓN, ROUND, corner, down, there, town_in, went
from test_corners import FIRST, ran

from enodia import fits
from enodia.diff import check_theirs, diff_maps
from enodia.fingerprint import add_to_map
from enodia.fits import CornersCompared, Stands, stands_told, weigh_merge
from enodia.merge import merge_maps


@pytest.fixture
def town(tmp_path):
    return town_in(tmp_path)


@pytest.fixture
def two(tmp_path):
    """Two maps with one walk down Real each, by the notebook that is right and by one that has
    four of its corners on the street beside it."""
    maps = []
    for called, noted in (("bien", {}), ("mal", ON_COLÓN)):
        path = tmp_path / f"{called}.jsonl"
        add_to_map(path, *went(tmp_path / called, down("Real"), noted=noted))
        maps.append(path)
    return maps


def with_walk(town, folder, noted=None, **how):
    """The map of the town with that walk in it too, by a notebook of its own."""
    path = folder / f"con-{len(list(folder.glob('con-*')))}.jsonl"
    path.write_bytes(town.read_bytes())
    add_to_map(path, *went(folder / f"de-{path.stem}", down("Real"), noted=noted, **how))
    return path


def corners_of(mapa, other):
    (one,) = diff_maps(mapa, other).differ
    (pair,) = one.placings
    return pair.corners


# --- At which of two corners a walk was -----------------------------------------


def test_what_others_heard_says_at_which_of_two_corners_a_walk_was(town, two, tmp_path):
    right, wrong = two
    mine = with_walk(town, tmp_path)
    found = corners_of(mine, wrong)
    assert [(one.ours.name, one.theirs.name) for one in found.another] == [
        (corner("Real", nth), corner("Colón", nth)) for nth in range(4, 8)
    ]
    assert [one.which for one in found.stands] == [0, 0, 0, 0]
    assert {len(one.by) for one in found.stands} == {2}
    assert found.votes == (4, 0, 4) and found.by == "what 2 other walks heard"
    # And the other way round it is the second.
    theirs = corners_of(with_walk(town, tmp_path, noted=ON_COLÓN), right)
    assert [one.which for one in theirs.stands] == [1, 1, 1, 1] and theirs.votes == (0, 4, 4)
    # With nobody else in either of the two there is nothing to say.
    alone = corners_of(right, wrong)
    assert alone.stands == (None, None, None, None) and alone.votes == (0, 0, 4)


def test_where_the_two_have_a_corner_of_one_name_it_is_told_which_of_the_places(town, tmp_path):
    mine, moved = (with_walk(town, tmp_path, moved=moved) for moved in ({}, {6: there("Colón", 6)}))
    found = corners_of(mine, moved)
    assert [one.ours.name for one in found.moved] == [corner("Real", 6)] and found.another == ()
    assert [one.which for one in found.stands] == [0]


def test_it_is_told_in_the_comparison_of_two_maps(town, two, tmp_path, capsys):
    mine = with_walk(town, tmp_path)
    said = ran(capsys, "--map", mine, "--map-diff", two[1])
    assert "At 4 times the two have another corner each: " in said
    assert (
        "The walk was at the ones in the map when they were noted, by what 2 other walks heard, "
        "and not at the ones in mal.jsonl."
    ) in said


@pytest.mark.parametrize(
    ("stands", "said"),
    [
        ([None], ""),
        ([None, None], ""),
        (
            [Stands(1, ("a",))],
            (
                "The walk was at the one in su.jsonl when it was noted, by what 1 other walk "
                "heard, and not at the one in the map."
            ),
        ),
        ([Stands(None, ("a", "b"))], "The walk was at neither, by what 2 other walks heard."),
        (
            [Stands(0, ("a",)), Stands(1, ("b",)), Stands(None, ("a",)), None],
            (
                "By what 2 other walks heard the walk was at the one in the map at 1, at the one "
                "in su.jsonl at 1, at neither at 1 and nobody knows where at 1."
            ),
        ),
        (
            [Stands(0, ("a",)), None, None],
            (
                "By what 1 other walk heard the walk was at the one in the map at 1 and nobody "
                "knows where at 2."
            ),
        ),
    ],
)
def test_at_which_of_them_it_was_is_told_of_one_and_of_some(stands, said):
    assert stands_told(stands, "su.jsonl") == said


def test_a_corner_that_is_late_in_one_and_elsewhere_in_the_other_counts_once(town, tmp_path):
    # What the two have otherwise of it is one thing that somebody noted, and it is not for one of
    # them where the time is right in the one and the place in the other.
    mine = with_walk(town, tmp_path, late={6: 40})
    moved = with_walk(town, tmp_path, moved={6: there("Colón", 6)})
    found = corners_of(mine, moved)
    assert [one.which for one in found.fits] == [1] and [one.which for one in found.stands] == [0]
    assert found.votes == (0, 0, 1)
    assert found.by == "the pace of the walk and what 2 other walks heard"


def test_two_that_have_all_of_it_alike_have_nothing_to_be_asked():
    assert CornersCompared(3).votes == (0, 0, 0)


# --- What a merge made of a walk ------------------------------------------------


def test_a_merge_that_took_the_one_that_fits_is_said_to_have(town, two, tmp_path, capsys):
    mine = with_walk(town, tmp_path)
    said = ran(capsys, "--map", mine, "--map-merge", mine.parent / "bien.jsonl")
    assert " fit" not in said  # the two have it by the same notes
    said = ran(capsys, "--map", mine, "--map-merge", two[1])
    kept = "They stay where the map has them" in said
    now = (
        f"aaaa1111: 4 of the 4 corners that the map and {two[1]} do not have alike fit what 2 "
        "other walks heard as the map has them now."
    )
    otherwise = (
        "aaaa1111: 4 of the 4 corners that the map had otherwise fit what 2 other walks heard as "
        "it had them, and not as it has them now. "
    )
    assert said.count(now) == kept and said.count(otherwise) == (not kept)


def test_a_wrong_one_that_somebody_put_in_the_place_of_the_right_is_told(
    town, two, tmp_path, capsys
):
    # As where a corner that was right was put otherwise with --replace. What the maps say of how
    # each came to be has that one go before, and it is right that everybody gets the same map: what
    # was missing is that somebody said so.
    right, _ = two
    log, _ = went(tmp_path / "bien", down("Real"))
    _, bad = went(tmp_path / "mal", down("Real"), noted=ON_COLÓN)
    theirs = tmp_path / "suyo.jsonl"
    theirs.write_bytes(right.read_bytes())
    add_to_map(theirs, log, bad, instead=True)
    mine = with_walk(town, tmp_path)
    before = mine.read_bytes()
    said = ran(capsys, "--map", mine, "--map-merge", theirs)
    assert f"They are where {theirs} has them now" in said
    assert (
        "aaaa1111: 4 of the 4 corners that the map had otherwise fit what 2 other walks heard as "
        "it had them, and not as it has them now. --map-add LOG NOTEBOOK --replace, with the "
        "notebook that it went by, puts it back."
    ) in said
    # And the walk is one that the map just got as it is now, but it is no new one.
    assert "walk added" not in said
    # The other way round it stays as it was, and there it is another way that puts it right.
    good = with_walk(town, tmp_path)
    said = ran(capsys, "--map", theirs, "--map-merge", good)
    assert (
        f"aaaa1111: 4 of the 4 corners that the map and {good} do not have alike fit what 2 other "
        f"walks heard as {good} has them, and not as the map has them now. --replace puts it, and "
        f"each other walk that both have, as {good} has it."
    ) in said
    # With --replace the one of the other map is taken whatever it is.
    mine.write_bytes(before)
    ran(capsys, "--map", mine, "--map-merge", right, "--replace")
    said = ran(capsys, "--map", mine, "--map-merge", two[1], "--replace")
    assert "as it had them, and not as it has them now. --map-add LOG" in said


def copy_of(mapa, called):
    path = mapa.with_name(f"{called}.jsonl")
    path.write_bytes(mapa.read_bytes())
    return path


def wrong_one_that_wins(over):
    """A map with the walk that another has right, by a notebook that has four of its corners on
    the street beside it and goes before. Nothing but their letters says which of the two does."""
    for number in count():
        folder = over.parent / f"mal-{number}"
        log, note = went(folder, down("Real"), noted=ON_COLÓN)
        note.write_text(f"{note.read_text(encoding='utf-8')}# {number}\n", encoding="utf-8")
        path = folder / "suyo.jsonl"
        add_to_map(path, log, note)
        (merged,) = merge_maps(copy_of(over, f"prueba-{number}"), [path])
        if merged.walks[0].as_it_came:
            return path


def told_of_it(capsys, mapa, *maps):
    """What a merge of some maps at once says of which of the ways of the walk fits."""
    _, *said = ran(capsys, "--map", mapa, "--map-merge", *maps).split(" aaaa1111: ")
    return said


def test_a_wrong_one_and_the_same_put_right_at_once_are_told_of_what_they_make(
    town, tmp_path, capsys
):
    # As the maps of somebody from before and from after they put a walk right are. By what there
    # was with the first of them in it, the map had been better off as it was, and it was told how
    # to put it back. And right after, by what there was with the second, that it was right.
    mine = with_walk(town, tmp_path)
    wrong = wrong_one_that_wins(mine)
    right = copy_of(wrong, "corregido")
    add_to_map(right, *went(tmp_path / "bien", down("Real")), instead=True)
    for order in permutations((wrong, right)):
        mapa = copy_of(mine, f"con {order[0].stem} primero")
        (said,) = told_of_it(capsys, mapa, *order)
        assert said == (
            f"4 of the 4 corners that the map and {wrong} do not have alike fit what 2 other "
            "walks heard as the map has them now."
        )


def test_that_the_map_was_better_off_is_told_once_where_a_third_has_it_right_too(
    town, tmp_path, capsys
):
    mine = with_walk(town, tmp_path)
    wrong, same = wrong_one_that_wins(mine), copy_of(mine, "igual")
    for order in permutations((wrong, same)):
        mapa = copy_of(mine, f"con {order[0].stem} primero")
        (said,) = told_of_it(capsys, mapa, *order)
        assert said == (
            "4 of the 4 corners that the map had otherwise fit what 2 other walks heard as it had "
            "them, and not as it has them now. --map-add LOG NOTEBOOK --replace, with the notebook "
            "that it went by, puts it back."
        )
    # To a map that had none of it, it is that one that has it right, and there is the way.
    for order in permutations((wrong, same)):
        mapa = copy_of(town, f"sin ella, {order[0].stem} primero")
        (said, *_) = told_of_it(capsys, mapa, *order)
        assert said.startswith(
            f"4 of the 4 corners that the map and {same} do not have alike fit what 2 other walks "
            f"heard as {same} has them, and not as the map has them now. --map-merge {same} "
            f"--replace puts it, and each other walk that both have, as {same} has it."
        )


def test_each_other_way_that_there_was_of_a_walk_is_asked_about_once(town, tmp_path, monkeypatch):
    # However many of them have it so, and in the one order whatever that of the maps was.
    asked = []
    monkeypatch.setattr(
        fits, "corners_compared", lambda now, other, _: asked.append((now.spelled, other.spelled))
    )
    mine, *others = (with_walk(town, tmp_path, noted={nth: ("Colón", nth)}) for nth in range(2, 5))
    others.append(copy_of(others[0], "otra vez"))
    orders = set()
    for order in permutations(others):
        merged = merge_maps(mapa := copy_of(mine, order[0].stem + " primero"), order)
        assert list(weigh_merge(merged, [])) == [] and mapa.exists()
        orders.add(tuple(asked))
        asked.clear()
    (each,) = orders
    assert len(each) == len(set(each)) == 2 and len({now for now, _ in each}) == 1


def test_where_each_has_a_corner_wrong_it_is_told_of_the_two(town, tmp_path, capsys):
    mine = with_walk(town, tmp_path, noted={3: ("Colón", 3)})
    theirs = with_walk(town, tmp_path, noted={8: ("Colón", 8), 9: ("Colón", 9)})
    said = ran(capsys, "--map", mine, "--map-merge", theirs)
    # By which of the two it is now is for their letters to say, and it is told as it is.
    if "They stay where the map has them" in said:
        assert (
            f"aaaa1111: 2 of the 3 corners that the map and {theirs} do not have alike fit what 2 "
            f"other walks heard as the map has them now, and 1 as {theirs} has it. --map-diff "
            f"{theirs} tells them one by one."
        ) in said
    else:
        assert (
            "aaaa1111: 1 of the 3 corners that the map had otherwise fits what 2 other walks heard "
            "as it has it now, and 2 as it had them. --map-diff tells them one by one, with a copy "
            "of the map from before."
        ) in said


def test_one_corner_is_told_as_one(town, two, tmp_path, capsys):
    mine = with_walk(town, tmp_path, noted={3: ("Colón", 3)})
    said = ran(capsys, "--map", mine, "--map-merge", two[0], "--replace")
    assert (
        "aaaa1111: the one corner that the map had otherwise fits what 2 other walks heard as it "
        "has it now."
    ) in said


def test_nothing_is_said_of_a_walk_that_nobody_else_was_near(two, tmp_path, capsys):
    right, wrong = two
    mapa = tmp_path / "mapa.jsonl"
    mapa.write_bytes(right.read_bytes())
    assert " fit" not in ran(capsys, "--map", mapa, "--map-merge", wrong)


# --- The walks that only the other map has -----------------------------------------


def test_a_walk_that_the_other_map_has_is_asked_before_the_two_are_put_together(
    town, tmp_path, capsys
):
    theirs = tmp_path / "suyo.jsonl"
    add_to_map(theirs, *went(tmp_path / "suyo", down("Real"), FOURTH, -10, noted=ON_COLÓN))
    add_to_map(theirs, *went(tmp_path / "suyo", ROUND, FIRST, -5))
    wrong, right = check_theirs(town, theirs)
    assert [len(one.checked.elsewhere) for one in (wrong, right)] == [4, 0]
    assert wrong.outing.endswith(FOURTH) and not wrong.again
    said = ran(capsys, "--map", town, "--map-diff", theirs)
    assert f"/{FOURTH[:8]} 4 of the 13 corners of its notebook look noted in the wrong" in said
    assert "/aaaa1111 None of the 26 corners of its notebook looks noted at the wrong time" in said
    # And where the two have the same walks there is none to ask.
    merge_maps(town, [theirs])
    assert list(check_theirs(town, theirs)) == []
