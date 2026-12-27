# Dolores with `--sweep busy`, a second real outing

## Dataset `dolores-20261203-01` · 1.0.3

[Manifest](manifest.json) · Schema 2 · Capture Enodia unknown · Processing Enodia unknown

| Measurement | Value |
| --- | --- |
| First scan | 2026-12-03T20:53:50-03:00 |
| Last scan | 2026-12-03T21:37:08-03:00 |
| Sweep | busy |
| Scans | 2,575 |
| Access points | 719 |
| Distinct blocks | 31 |
| Button marks | 39 |
| Notebook crossings | 39 |
| GPS fixes during scans | 0 |
| Estimated distance | 3,872 m (notebook_chords) |

Network identities are pseudonyms. Review the route and timing before sharing.

Run `enodia --dataset-verify .` in this directory to check its files.

The corners of [the first Dolores outing](../dolores/README.md), all 39 of them and in the same
order, walked again on 2026-12-03 from 20:54 to 21:37 with `--sweep busy` and a scan a second:
31 blocks, 2575 scans and 719 access points. Published with `--export-public --keep-places
--keep-time`, as the first one was, so the streets and the times are real and the networks are
not.

## What is real, and what is not

Real: the streets and their corners, the coordinates, the day and the time of every scan and
every press of the button, every level every network was heard at, and which network is which.

Not real: the name and the address of every network, and the name of the radio, substituted as in
the first outing and with the same key, so a router heard on both walks has the same pseudonym in
both: 549 of these 719 access points are among the first outing's 652. And what each scan swept
is cut to the 26 channels some network of the walk was heard on, as `--export-public` cuts every
walk's ([Publishing a walk](../../docs/export.md) says why): in the walker's own log each scan
swept 13 of the card's 38 channels on average, and in this one 11 of those 26.

What that still gives away is what the first outing gives away: the route is on the map, and so is
roughly where each access point along it stands, and so is when it was walked. The walker chose
that again.

## The files

As in the first outing, the map, the report, the plan and the pass check were made with `--pace
movement`, the default up to Enodia 0.12.0 and legacy now, and the commands name it.

- `dolores-busy-outing.jsonl`, `dolores-busy-notebook.txt`: the outing, as `--export-public`
  wrote it

  ```bash
  enodia --export-public walk.jsonl notebook.geo.txt --keep-places --keep-time --out public
  ```

- The streets are the first outing's, `../dolores/dolores-streets.jsonl`: the corners are the
  same, and the walker's own file of them was that file byte for byte. The
  street data is © OpenStreetMap contributors, available under the Open Database License (ODbL);
  see <https://www.openstreetmap.org/copyright>.

- `dolores-busy-map.jsonl`: the fingerprint map of the outing

  ```bash
  rm -f samples/dolores_busy/dolores-busy-map.jsonl
  enodia --map-add samples/dolores_busy/dolores-busy-outing.jsonl \
    samples/dolores_busy/dolores-busy-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace movement --map samples/dolores_busy/dolores-busy-map.jsonl
  ```

  Its first line says which files it was made from, how, and by which Enodia. That last was noted
  nowhere when this one was made, so here it is null, and what the command writes differs in it alone.

- `dolores-busy-report.txt`: the reconciliation of the outing, with every scan placed

  ```bash
  enodia --reconcile samples/dolores_busy/dolores-busy-outing.jsonl \
    samples/dolores_busy/dolores-busy-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace movement --scans > samples/dolores_busy/dolores-busy-report.txt
  ```

- `dolores-busy-networks.csv`, `dolores-busy-walk.geojson`, `dolores-busy-plan.svg`: the located
  access points, the walk for a map, and the walk as a plan over the neighbourhood. One run writes
  all three, apart from the one above because each of these flags adds a line to the report
  naming the file it wrote. No network is named in any of them, since the export removed the
  names.

  ```bash
  enodia --reconcile samples/dolores_busy/dolores-busy-outing.jsonl \
    samples/dolores_busy/dolores-busy-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace movement --csv samples/dolores_busy/dolores-busy-networks.csv \
    --geojson samples/dolores_busy/dolores-busy-walk.geojson \
    --svg samples/dolores_busy/dolores-busy-plan.svg
  ```

- `dolores-busy-pace-check.txt`: each middle crossing held out and found again, by movement and
  by the clock. On this walk too the clock found them better, 3 m against 9 m, where the first
  outing had 4 m against 9 m.

  ```bash
  enodia --reconcile samples/dolores_busy/dolores-busy-outing.jsonl \
    samples/dolores_busy/dolores-busy-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --check-pace > samples/dolores_busy/dolores-busy-pace-check.txt
  ```

- `dolores-busy-pass-check.txt`: the seven blocks walked twice, the same seven as on the first
  outing, one pass against the other. They disagree by 12% of a stretch on average, against 16%
  on the first outing. On five of them the passes are shifted 4 to 9 m in the direction of
  travel, which is the lag of a scan, and the other two were walked the same way both times.

  ```bash
  enodia --reconcile samples/dolores_busy/dolores-busy-outing.jsonl \
    samples/dolores_busy/dolores-busy-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace movement --check-passes > samples/dolores_busy/dolores-busy-pass-check.txt
  ```

- `dolores-busy-map-check.txt`, `dolores-busy-map-check-levels.txt`: each pass held out and
  located from the rest, by the middle of what matched and by the levels, which is the default

  ```bash
  enodia --check-map --map samples/dolores_busy/dolores-busy-map.jsonl --along matches \
    > samples/dolores_busy/dolores-busy-map-check.txt
  enodia --check-map --map samples/dolores_busy/dolores-busy-map.jsonl \
    > samples/dolores_busy/dolores-busy-map-check-levels.txt
  ```

It is one outing too, so what `--check-map` holds out is again a pass down one stretch and not a
day, and it says so. Each scan here heard 10 networks on average, on the channels it swept,
against 30 on the first outing, and matching by networks 404 of the 2507 scans held out were
answered "not on the map", where none of the first outing's were. The honest test the first
outing's README asks for, one outing held out and located from the other, needs a map of the two,
and that is not among these files.

`tests/test_samples.py` rebuilds every one of these files from the outing and compares it byte
for byte, checks that no network in the outing or the map has anything but a pseudonym, and
counts the pseudonyms the two outings share. With five times the scans of the first outing,
everything here takes seconds to rebuild, the check of the pace a quarter of a minute and the
checks of the map minutes, so all of it but those two checks of the pseudonyms runs only when
asked for, as one job of the CI does on every push:

```bash
ENODIA_SLOW=1 uv run pytest tests/test_samples.py --no-cov
```
