"""What a map answers when the card that made it and the one that asks hear different bands.

    uv run python samples/dolores_gps/check_cards.py > samples/dolores_gps/dolores-gps-cards.txt

A scan and a fingerprint are compared on what the two of them could have heard, and a map says
what each of its scans listened on. This is what there is without that, when one of the two cards
has 2.4 GHz alone. Nobody has walked Dolores with such a card. What there is is what one of two
bands heard, and a card of one is made out of it by leaving out every network of the other band
and every channel of it from what was swept.

The third outing is gone through as `--locate LOG --gps` does it (`Rerun`) on the map of
December's, 19 days older, and set against its GPS where that map knows the streets. The card of
one band is the one that made the map: all of it, one block of every two, or one pass of every
two down each block, so that most blocks have both. Or it is the one that asks. All of it twice:
with the map and the scans saying what they listened on, and without that, which is how they were
compared before they said.
"""

import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from check_gps import HERE, OLDER, OUTING
from check_off_the_map import table

from enodia.fingerprint import read_map
from enodia.netlog import read_log, records_for_outing
from enodia.replay import ROWS, Rerun, column
from enodia.track import GpsTrack

ONE_BAND_MHZ = 3000  # a frequency under this is of 2.4 GHz


def one_band(taken):
    """A fingerprint, or a scan of the log, as a card of 2.4 GHz alone would have made it."""
    return replace(
        taken,
        networks=tuple(one for one in taken.networks if one.frequency < ONE_BAND_MHZ),
        swept=frozenset(on for on in taken.swept if on < ONE_BAND_MHZ),
    )


def every_other_block(known):
    blocks = sorted({one.place.key for one in known})[::2]
    return [one_band(one) if one.place.key in blocks else one for one in known]


def every_other_pass(known):
    passes = defaultdict(list)
    for one in known:
        if one.walk not in passes[one.place.key]:
            passes[one.place.key].append(one.walk)
    of_one = {(key, walk) for key, walks in passes.items() for walk in walks[1::2]}
    return [one_band(one) if (one.place.key, one.walk) in of_one else one for one in known]


def all_of_it(taken):
    return [one_band(one) for one in taken]


# What is done to the map and to the scans in each case.
CASES = {
    "both with both bands": (list, list),
    "the map with 2.4 GHz": (all_of_it, list),
    "  a block with each": (every_other_block, list),
    "  a pass with each": (every_other_pass, list),
    "the scans with 2.4 GHz": (list, all_of_it),
}
SAID = {"Each saying what it listened on": True, "Without that": False}


def located(case):
    """A run of the third outing against its GPS, as a column of the report of `--gps`."""
    name, said = case
    made, asked = CASES[name]
    known = made(read_map(OLDER[1]))
    scans = asked([one for one in records_for_outing(read_log(OUTING)) if one.is_scan])
    if not said:
        known, scans = ([replace(one, swept=None) for one in each] for each in (known, scans))
    check = Rerun(known, scans, GpsTrack(HERE / "dolores-gps-track.jsonl")).check()
    return column([one for one in check.compared if one.on_map], on_map=True)


def report(out):
    cases = [(name, said) for said in SAID.values() for name in CASES]
    with ProcessPoolExecutor() as pool:
        found = dict(zip(cases, pool.map(located, cases), strict=True))
    scans = found[cases[0]][0]
    print(f"The third outing on December's map: {scans} scans taken where it knows.", file=out)
    for title, said in SAID.items():
        table(title, ROWS[1:], [(name, found[name, said][1:]) for name in CASES], out)


if __name__ == "__main__":
    report(sys.stdout)
