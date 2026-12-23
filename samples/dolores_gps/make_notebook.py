"""The notebook of the third Dolores outing, written from its GPS rather than from a button.

    uv run python samples/dolores_gps/make_notebook.py

A crossing is each time the GPS went within 15 m of a corner OpenStreetMap draws, at the
moment it was nearest, read every tenth of a second on the straight line between two
positions a second apart. A corner the first outing's notebook names keeps that name, so the
maps of the outings agree on what the blocks are called.
"""

import json
import sys
from collections import defaultdict
from datetime import date, timedelta, timezone
from itertools import pairwise
from pathlib import Path

from enodia.geotag import read_gps
from enodia.reconcile import read_notebook
from enodia.streets import distance_metres

HERE = Path(__file__).resolve().parent
DOLORES = HERE.parent / "dolores"
TRACK = HERE / "dolores-gps-track.jsonl"
TZ = timezone(timedelta(hours=-3))
NEAR_M = 15.0  # how near a corner is going past it
SAME_CORNER_M = 8.0  # how near a corner of the first notebook is that corner
STEPS = 10  # to a second


def corners():
    """Every point where two streets of different names meet, and the names."""
    names = defaultdict(set)
    for line in (DOLORES / "dolores-streets.jsonl").read_text(encoding="utf-8").splitlines():
        fields = json.loads(line)
        name = fields.get("street") or fields.get("road")
        if name:
            for point in fields["line"]:
                names[tuple(point)].add(name)
    return {point: sorted(here) for point, here in names.items() if len(here) > 1}


def track():
    """Where the GPS was, ten times a second, as (when, lat, lon)."""
    fixes = read_gps(TRACK)
    fine = []
    for here, there in pairwise(fixes):
        for step in range(STEPS):
            share = step / STEPS
            fine.append(
                (
                    here.time + (there.time - here.time) * share,
                    here.lat + (there.lat - here.lat) * share,
                    here.lon + (there.lon - here.lon) * share,
                )
            )
    return fine


def crossings():
    """(when, how near, corner, its streets) for every time past a corner, in order."""
    fine, found = track(), []
    for corner, names in corners().items():
        near = []
        for when, lat, lon in fine:
            off = distance_metres(lat, lon, *corner)
            if off < NEAR_M:
                near.append((off, when))
            elif near:
                off, when = min(near)
                found.append((when, off, corner, names))
                near = []
        if near:
            off, when = min(near)
            found.append((when, off, corner, names))
    return sorted(found)


def notebook():
    first = read_notebook(DOLORES / "dolores-notebook.txt", date(2026, 9, 22), TZ)
    lines = ["date 2026-12-23"]
    for when, _, corner, names in crossings():
        off, known = min((distance_metres(*corner, one.lat, one.lon), one.name) for one in first)
        # A street with an " y " in it is parted from the other by a comma.
        joint = ", " if any(" y " in name for name in names) else " y "
        name = known if off < SAME_CORNER_M else joint.join(names)
        clock = (when.astimezone(TZ) + timedelta(seconds=0.5)).strftime("%H:%M:%S")
        lines.append(f"{clock} {name} @ {corner[0]:.6f}, {corner[1]:.6f}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.stdout.write(notebook())
