"""Whether two logs of one walk are found to be one, and what the map says of itself where not.

    uv run python samples/dolores_gps/check_together.py \
        > samples/dolores_gps/dolores-gps-together.txt

Two laptops that go along on a walk are two logs, and what they heard is one thing that happened.
`--check-map` sets each outing against the others to say how the map does on another day, and one
half of a walk against the other half is no other day.

Nobody has walked Dolores with two laptops. What there is is a scan a second and more, so the
scans of the third outing are given in turn to one laptop and to the other. The second is made to
have another card: 10 dB lower and deaf to what that leaves under -85 dBm, or with 2.4 GHz alone.
And it is made to come behind, as somebody else on the same streets would, by so many seconds:
the first two rows are what two laptops in one bag do, and the last ones two people who have
nothing to do with one another. How much of the time each is found beside the other is the very
measure that the map goes by (`enodia.same`), and it takes half of it for the two to be one walk.

The check is that of `--check-map` on a map of the second outing and of the third, scans by
networks alone and placed by the levels: with the third as one log, as two that are taken for two
outings, which is what they were taken for before, and as two that are found to be one.
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import timedelta
from statistics import mean, median

from check_gps import HERE, OLDER
from check_off_the_map import table

from enodia.fingerprint import check_map, read_map
from enodia.same import _in_order, _set_beside, as_one

ONE_BAND_MHZ = 3000  # a frequency under this is of 2.4 GHz
LOWER_DB, FLOOR_DBM = 10, -85
BEHIND_S = (0, 5, 10, 15, 20, 30, 45, 60, 120, 600)


def lower(one):
    heard = (each for each in one.networks if each.signal_dbm - LOWER_DB >= FLOOR_DBM)
    fainter = (replace(each, signal_dbm=each.signal_dbm - LOWER_DB) for each in heard)
    return replace(one, networks=tuple(fainter))


def one_band(one):
    return replace(
        one,
        networks=tuple(each for each in one.networks if each.frequency < ONE_BAND_MHZ),
        swept=frozenset(on for on in one.swept if on < ONE_BAND_MHZ),
    )


CARDS = {
    "the same card": lambda one: one,
    f"{LOWER_DB} dB lower": lower,
    "2.4 GHz alone": one_band,
}


def third():
    return read_map(HERE / "dolores-gps-map.jsonl")


def two_laptops(card, behind_s=0):
    """The third outing as two logs of one walk: every other scan is of another laptop."""
    found = []
    for at, one in enumerate(third()):
        if at % 2:
            outing = f"{one.outing}-otra"  # the token of the walk is the end of its name
            when = one.time + timedelta(seconds=behind_s)
            walk = one.walk.replace(one.outing, outing)
            one = replace(card(one), outing=outing, walk=walk, source="", time=when)
        found.append(one)
    return found


def beside(case):
    """How much of the time the second of two laptops is found beside the first."""
    name, behind = case
    prints = two_laptops(CARDS[name], behind)
    first, second = (_in_order(prints[at::2]) for at in (0, 1))
    sides = _set_beside(first, second)
    return sides.beside.total() / sides.met.total()


def as_checked(case):
    """The third outing as `--check-map` has it, in a map with the second."""
    known = {
        "one": third(),
        "two": two_laptops(lambda one: one),
        "both": two_laptops(lambda one: one),
    }[case]
    if case == "both":
        known = as_one(known)
    names = {one.outing for one in known}
    held = [one for one in check_map([*read_map(OLDER[1]), *known]) if one.outing in names]
    errors = sorted(one.error_m for one in held if one.error_m is not None)
    right = sum(one.found is not None and one.found.place.key == one.truth.key for one in held)
    placed = sum(one.found is not None for one in held)
    return (
        f"{placed} ({placed / len(held):.0%})",
        f"{right} ({right / placed:.0%})",
        f"{mean(errors):.0f} m",
        f"{median(errors):.0f} m",
        f"{errors[int(0.9 * len(errors))]:.0f} m",
    )


def report(out):
    cases = [(name, behind) for behind in BEHIND_S for name in CARDS]
    kinds = ("one", "both", "two")
    with ProcessPoolExecutor() as pool:
        shares = dict(zip(cases, pool.map(beside, cases), strict=True))
        checked = dict(zip(kinds, pool.map(as_checked, kinds), strict=True))
    rows = [
        (f"{behind} s behind", [f"{shares[name, behind]:.0%}" for name in CARDS])
        for behind in BEHIND_S
    ]
    table("How much of the time one is found beside the other", tuple(CARDS), rows, out)
    names = {
        "one": "one log",
        "both": "two, found to be of one walk",
        "two": "two, taken for two walks",
    }
    heads = ("given a place", "on the right block", "mean", "median", "nine in ten")
    title = "What the third outing's scans have in a map with the second, held out"
    table(title, heads, [(names[one], checked[one]) for one in kinds], out)


if __name__ == "__main__":
    report(sys.stdout)
