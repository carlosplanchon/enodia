# Dolores with a GPS, a third real outing

## Dataset `dolores-20261223-01` · 1.0.8

[Manifest](manifest.json) · Schema 2 · Capture Enodia unknown · Processing Enodia unknown

| Measurement | Value |
| --- | --- |
| First scan | 2026-12-23T02:06:04-03:00 |
| Last scan | 2026-12-23T02:34:25-03:00 |
| Sweep | busy |
| Scans | 1,783 |
| Access points | 781 |
| Distinct blocks | 41 |
| Button marks | 0 |
| Notebook crossings | 51 |
| GPS fixes during scans | 1,702 |
| Estimated distance | 4,864 m (gps_during_scans) |

Network identities are pseudonyms. Review the route and timing before sharing.

Run `enodia --dataset-verify .` in this directory to check its files.

The neighbourhood of [the first](../dolores/README.md) and [the second](../dolores_busy/README.md)
Dolores outings, covered again on 2026-12-23 from 02:06 to 02:34 with `--sweep busy` and a phone's
GPS logged the whole way: 4.9 km, 41 blocks, 1783 scans and 781 access points. No corner was marked
with the button: the notebook was written from the GPS. It was faster than a walk, about 10 km/h at
the median. Published with `--export-public --keep-places --keep-time`, so the streets and the
times are real and the networks are not.

## What is real, and what is not

Real: the route, the GPS positions, the day and the time of every scan, every level every network
was heard at, and which network is which.

Not real: the name and the address of every network, and the name of the radio, substituted as in
the other two outings and with the same key, so a router heard on several has the same pseudonym in
all of them.

Changed or left out before publishing:

- The phone's own hotspot, which went along and was in nine scans of ten, was taken out of the log.
- The export writes times to the second, where the walker's log has milliseconds.
- `dolores-gps-track.jsonl` has the outing and not the rest of the GPS log, before the first
  crossing and after the last. It keeps the last of gpsd's ten reports of each second, without the
  fields that name the laptop's boot and the GPS device.

What that still gives away is what the other outings give away, and more exactly: where the walker
was every second of it. The walker chose that.

## The files

- `dolores-gps-track.jsonl`: the GPS, in gpsd's JSON

- `dolores-gps-notebook.txt`: the 51 crossings, each the moment the GPS was nearest a corner of
  `../dolores/dolores-streets.jsonl`, called as the first outing called it. The street data is © OpenStreetMap contributors, available
  under the Open Database License (ODbL); see <https://www.openstreetmap.org/copyright>.

  ```bash
  rm -f samples/dolores_gps/dolores-gps-notebook.txt
  enodia --notebook-from-gps samples/dolores_gps/dolores-gps-outing.jsonl \
    samples/dolores_gps/dolores-gps-track.jsonl --streets samples/dolores/dolores-streets.jsonl \
    --names-from samples/dolores/dolores-notebook.txt \
    --out samples/dolores_gps/dolores-gps-notebook.txt
  ```

- `dolores-gps-outing.jsonl`: the outing, as `--export-public` wrote it

  ```bash
  enodia --export-public walk.jsonl notebook.txt --keep-places --keep-time --out public
  ```

- `dolores-gps-map.jsonl`: the fingerprint map of the outing. By the clock, since the crossings are
  timed by the GPS and the pace was steady.

  ```bash
  rm -f samples/dolores_gps/dolores-gps-map.jsonl
  enodia --map-add samples/dolores_gps/dolores-gps-outing.jsonl \
    samples/dolores_gps/dolores-gps-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace clock --map samples/dolores_gps/dolores-gps-map.jsonl
  ```

  Its first line says which files it was made from, how, and by which Enodia. That last was noted
  nowhere when this one was made, so here it is null, and what the command writes differs in it alone.

- `dolores-gps-check.txt`: the measurement the documentation quotes. How far from the GPS the map
  puts its scans, how far off the passes of the nine repeated blocks are placed from the rest of the
  map, and how far from the GPS the maps of the other two outings place this one. About a minute.

  ```bash
  uv run python samples/dolores_gps/check_gps.py > samples/dolores_gps/dolores-gps-check.txt
  ```

- `dolores-gps-pace.txt`: why the clock is the default `--pace`. How far from the GPS each of the two
  ways puts these scans, how far from it this outing is located from maps of the other two made each
  way, and how much the networks turn over between two scans, which is what `--pace movement` takes
  for ground covered. About a minute.

  ```bash
  uv run python samples/dolores_gps/check_pace.py > samples/dolores_gps/dolores-gps-pace.txt
  ```

- `dolores-gps-walking-pace.txt`: how soon `--locate --watch` lets the scans move its answer, on foot
  and on wheels. Each of the three outings located from the maps of the other two, and two rides made
  out of this one, at a bicycle's speed and at a car's, with the answers kept to several paces and to
  none: how far off they were, how steady, and how far off the speed the live map gives. A minute and
  a half.

  ```bash
  uv run python samples/dolores_gps/check_walking_pace.py \
    > samples/dolores_gps/dolores-gps-walking-pace.txt
  ```

- `dolores-gps-travel.txt`: what `--travel` makes of somebody on foot, on a bicycle and in a car, and
  how far off it says that an answer may be. Rides made out of this outing and out of December's,
  each located from the map of the other, with the answers kept to the pace of each way of going and
  to none: how far off they were, how far behind and how steady, and how many of them the band held.
  A minute and a half.

  ```bash
  uv run python samples/dolores_gps/check_travel.py > samples/dolores_gps/dolores-gps-travel.txt
  ```

- `dolores-gps-auto.txt`: what `--travel auto` makes of somebody who walks, goes on by car or on a
  bicycle and walks again, and of a car that waits for minutes in queues. How far off the answers
  are, how long the run takes to notice each change, and how it does by other numbers than the ones
  it goes by. What it makes of somebody who goes one way from end to end is in the one before. A
  minute and a quarter.

  ```bash
  uv run python samples/dolores_gps/check_auto.py > samples/dolores_gps/dolores-gps-auto.txt
  ```

- `dolores-gps-off-the-map.txt`: when `--locate --watch` says it is not on the map, on it and off it.
  How often it shows a place the way it decides that now, the way it did up to Enodia 0.12.0 and
  eight others: with each of the three outings located from the maps of the other two, and the car
  too, with the first one's map alone when it was ten and thirteen weeks old, with nothing in the map
  from within 100 m of each scan, and where this outing left the streets of the other two. A minute
  and a quarter.

  ```bash
  uv run python samples/dolores_gps/check_off_the_map.py \
    > samples/dolores_gps/dolores-gps-off-the-map.txt
  ```

- `dolores-gps-held.txt`: how good the answers are that `--locate --watch` holds over scans that
  match nothing, against the ones a scan gave, and how old the last one was where there was none.
  This outing located from the maps of the other two, together and each alone. Half a minute.

  ```bash
  uv run python samples/dolores_gps/check_held.py > samples/dolores_gps/dolores-gps-held.txt
  ```

- `dolores-gps-matches.txt`: what else each scan of this outing is like than the block it was placed
  on, whether the screen says why that is not the one it is most like, and how alike the right one
  was when it was another. It is what `c` paints on the screen of `--tui`, on the maps of the other
  two, together and each alone. Under a minute.

  ```bash
  uv run python samples/dolores_gps/check_matches.py > samples/dolores_gps/dolores-gps-matches.txt
  ```

- `dolores-gps-blame.txt`: what the answers rest on that `--map-blame` takes apart, and one thing
  that it does not say. This outing located on the maps of the other two: how much of each answer is
  of each of them, what there is of it without either, and how far the pace of a run then takes it.
  And whether a corner that was noted late can be told by what the other outings heard on either
  side of it, on the map of all three: one corner at a time noted 15 and 30 seconds late in the
  notebook of each, by how far off the two passes that meet there are and by how far ahead or
  behind. A minute.

  ```bash
  uv run python samples/dolores_gps/check_blame.py > samples/dolores_gps/dolores-gps-blame.txt
  ```

- `dolores-gps-corners.txt`: whether `--check-corners` finds a corner that was noted late, or early,
  and names none that was not. Each of the three outings with the other two as the map, and by its
  own pace alone: with every corner as it was noted, with one at a time noted 10 to 30 seconds off,
  or one of the two lines of a stop, with several at once or two in a row, and with all of them late
  alike. And what is not to be taken for it: a wait that nobody wrote down, a block that was hurried
  down, the walk going on at another pace, coordinates that are off, and the corner of another outing
  being the late one. A minute and a half.

  ```bash
  uv run python samples/dolores_gps/check_corners.py \
    > samples/dolores_gps/dolores-gps-corners.txt
  ```

- `dolores-gps-places.txt`: whether `--check-corners` finds a corner that a walk was not at, and
  names none that it was. Each of the three outings by what the other two heard, as they were noted
  and with a stretch of a street noted as the one beside it, or one corner in six as another. A
  notebook that is all of it off: by its watch, by being that of another walk, and by a hand that is
  some seconds out at each corner, with what this outing makes of a map with such a walk in it. And
  what is told when one that is right goes into a map that has a stretch wrong, with nobody else in
  it and with the third, or when all of the notebook of one is off, and of all three set to one hour
  of one day. Some four minutes.

  ```bash
  uv run python samples/dolores_gps/check_places.py \
    > samples/dolores_gps/dolores-gps-places.txt
  ```

- `dolores-gps-handed.txt`: whether a run that is had to work out its answers otherwise while it
  goes on, with `,` on the screen of `--locate --watch --tui`, is where a run that worked them out
  that way from the first scan would be. This outing followed on the map of the first and had to go
  another way and as by default again every 90 scans, with the scans of the last one, two and four
  minutes handed to the run that takes over, and the same of a run that matches by the signal, with
  what it has learned of the card kept and learned again. How long a change takes on the maps of
  both is said on the terminal after it. Two minutes.

  ```bash
  uv run python samples/dolores_gps/check_handed.py > samples/dolores_gps/dolores-gps-handed.txt
  ```

- `dolores-gps-cards.txt`: what a map answers when the card that made it and the one that asks do
  not hear the same bands. This outing located on December's map as it is, with the map made into
  one of 2.4 GHz alone, whole, in one block of every two and in one pass of every two, and with this
  outing made into that instead. All of it with the two saying what they listened on, and without.
  Half a minute.

  ```bash
  uv run python samples/dolores_gps/check_cards.py > samples/dolores_gps/dolores-gps-cards.txt
  ```

- `dolores-gps-together.txt`: whether two laptops that went along are found to be on one walk, and
  what the check of a map says of itself where they are not. The scans of this outing given in turn
  to one laptop and to the other, the second with the same card, with one that hears 10 dB less or
  with one of 2.4 GHz alone, and from no time to ten minutes behind the first. Half a minute.

  ```bash
  uv run python samples/dolores_gps/check_together.py \
    > samples/dolores_gps/dolores-gps-together.txt
  ```

- `dolores-gps-names.txt`: what a map makes of a walk of somebody else, who calls the corners
  otherwise. The second outing by a notebook that has the two streets of each corner the other way
  round, each corner up to 20 m from where it was, and one of every two left out. Which corners are
  found to be the ones that the map has, and this outing located on the first two so, with the names
  as they are, and with one notebook for both. Under a minute.

  ```bash
  uv run python samples/dolores_gps/check_names.py > samples/dolores_gps/dolores-gps-names.txt
  ```

- `dolores-gps-equipment.txt`: what `--compare` finds between two logs of one walk when one card
  made both, which is what anything it finds between two sets of equipment has to be beyond. This
  outing taken apart into its even scans and its odd ones, how far apart the two read the same
  networks, how alike they are with one clock taken to be some seconds out, which is what two
  clocks are told apart by, and where a run has you with each on the maps of the other two, by
  networks and by the signal, against the GPS. And the same with the odd scans made into what a
  card would have logged that reads 6 dB lower and hears nothing under -90 dBm, and whose clock
  is 12 seconds behind, where what there is to find is known. A minute.

  ```bash
  uv run python samples/dolores_gps/check_equipment.py > samples/dolores_gps/dolores-gps-equipment.txt
  ```

- `dolores-gps-compare.txt`: what `--compare` prints of two of those logs, the even scans against
  the odd ones as that other card would have logged them with its clock behind, each gone through
  on December's map and against the GPS. The script writes the logs it sets against each other
  with `--logs`, for the command to be tried on without a second card. Some ten seconds.

  ```bash
  uv run python samples/dolores_gps/check_equipment.py --logs two
  (cd two && uv run enodia --compare even.jsonl odd-lower-behind.jsonl \
      --map ../samples/dolores_busy/dolores-busy-map.jsonl \
      --gps ../samples/dolores_gps/dolores-gps-track.jsonl) \
      > samples/dolores_gps/dolores-gps-compare.txt
  ```

- `dolores-gps-revisits.txt`: whether the walk could tell that it was somewhere it had already been,
  by its scans alone and with no map, which Enodia does not say on the way. What it finds and what
  it gets wrong by how alike is enough, which way it was going each time, and how many times it
  would have said so. A few seconds.

  ```bash
  uv run python samples/dolores_gps/check_revisits.py \
    > samples/dolores_gps/dolores-gps-revisits.txt
  ```

- `dolores-gps-shape.txt`: how far from its GPS `--shape` draws the outing by its scans alone. All
  of it and pieces of it, and whether it says that it can tell. With fewer scans or networks,
  stopped, shut or faster, and with its constants moved. How far the times it was back are from
  where it had been, and how near a few corners of the notebook put it. A minute or two.

  ```bash
  uv run python samples/dolores_gps/check_shape.py \
    > samples/dolores_gps/dolores-gps-shape.txt
  ```

- `dolores-gps-shape.svg`: the picture of it that the project's own page shows. In blue the outing by
  its scans alone, laid over the GPS in red as near as it goes. A few seconds.

  ```bash
  uv run python samples/dolores_gps/draw_shape.py \
    > samples/dolores_gps/dolores-gps-shape.svg
  ```

- `dolores-gps-run-check.txt`: the outing as `--locate --watch` would have run on December's map, set
  against its GPS: how often it gave a place on the streets of that map and off them, how far off and
  how far behind, and how many of the answers the band held. Under half a minute.

  ```bash
  enodia --locate samples/dolores_gps/dolores-gps-outing.jsonl \
    --gps samples/dolores_gps/dolores-gps-track.jsonl \
    --map samples/dolores_busy/dolores-busy-map.jsonl \
    > samples/dolores_gps/dolores-gps-run-check.txt
  ```

- `dolores-gps-pace-check.txt`: each middle crossing held out and found again, by movement and by the
  clock. On this outing too the clock found them better, 5 m against 8 m.

  ```bash
  enodia --reconcile samples/dolores_gps/dolores-gps-outing.jsonl \
    samples/dolores_gps/dolores-gps-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --check-pace > samples/dolores_gps/dolores-gps-pace-check.txt
  ```

- `dolores-gps-map-check.txt`, `dolores-gps-map-check-levels.txt`: each pass held out and located
  from the rest, over every block, by the middle of what matched and by the levels, which is the
  default

  ```bash
  enodia --check-map --map samples/dolores_gps/dolores-gps-map.jsonl --along matches \
    > samples/dolores_gps/dolores-gps-map-check.txt
  enodia --check-map --map samples/dolores_gps/dolores-gps-map.jsonl \
    > samples/dolores_gps/dolores-gps-map-check-levels.txt
  ```

- `dolores-gps-report.txt`, `dolores-gps-pass-check.txt`: the reconciliation with every scan placed,
  and the nine repeated blocks, one pass against the other

  ```bash
  enodia --reconcile samples/dolores_gps/dolores-gps-outing.jsonl \
    samples/dolores_gps/dolores-gps-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace clock --scans > samples/dolores_gps/dolores-gps-report.txt
  enodia --reconcile samples/dolores_gps/dolores-gps-outing.jsonl \
    samples/dolores_gps/dolores-gps-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace clock --check-passes > samples/dolores_gps/dolores-gps-pass-check.txt
  ```

- `dolores-gps-networks.csv`, `dolores-gps-walk.geojson`, `dolores-gps-plan.svg`: the located access
  points, the walk for a map, and the walk as a plan over the neighbourhood

  ```bash
  enodia --reconcile samples/dolores_gps/dolores-gps-outing.jsonl \
    samples/dolores_gps/dolores-gps-notebook.txt --streets samples/dolores/dolores-streets.jsonl \
    --pace clock --csv samples/dolores_gps/dolores-gps-networks.csv \
    --geojson samples/dolores_gps/dolores-gps-walk.geojson \
    --svg samples/dolores_gps/dolores-gps-plan.svg
  ```

What the numbers say and do not say is in
[the design notes](../../docs/design.md#the-third-outing-against-a-gps), which have a section of its
own for [the walking pace](../../docs/design.md#a-walk-has-a-pace), another for
[a bicycle's and a car's](../../docs/design.md#a-bicycle-and-a-car-have-a-pace-of-their-own), and
others for
[being off the map](../../docs/design.md#one-scan-does-not-say-whether-you-are-on-the-map), for
[how far off an answer may be](../../docs/design.md#how-far-off-an-answer-may-be) and for
[telling where it has been](../../docs/design.md#a-walk-can-tell-where-it-has-been).
`tests/test_samples.py` rebuilds every one of these files but the track and the outing, and compares
it byte for byte. The slower ones run when asked for, as one job of the CI does on every push:

```bash
ENODIA_SLOW=1 uv run pytest tests/test_samples.py --no-cov
```
