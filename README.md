![A walker on a Montevideo street, carrying a laptop in a backpack, pressing a headset button and holding a notebook of street crossings.](https://raw.githubusercontent.com/carlosplanchon/enodia/main/assets/enodia_walk.jpg)

# Enodia

**Know where you are in a city from its Wi-Fi alone. No GPS, no location service: a map you walked yourself.**

[![tests](https://github.com/carlosplanchon/enodia/actions/workflows/tests.yml/badge.svg)](https://github.com/carlosplanchon/enodia/actions/workflows/tests.yml)
[![PyPI version](https://img.shields.io/pypi/v/enodia.svg)](https://pypi.org/project/enodia/)
[![Python versions](https://img.shields.io/pypi/pyversions/enodia.svg)](https://pypi.org/project/enodia/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![DeepWiki](https://img.shields.io/badge/Ask-DeepWiki-0394de.svg?labelColor=1e1b1b)](https://deepwiki.com/carlosplanchon/enodia)

Enodia turns a Linux laptop in a backpack into a Wi-Fi scanner that talks. You walk, and it logs every network in reach and tells you through your headphones what changes. At each corner you press the headset button and write the corner down. Back home, Enodia lines the two up: every scan gets its place along your route, every router an estimated position, and the walk becomes a map. Walk those streets again and it tells you where you are, as you go.

It all runs on your machine. The one command that goes online looks your corners up on OpenStreetMap, and only when you ask it to.

![A real walk in Dolores, Uruguay: 31 blocks and 39 corners, and where each of 652 access points probably stands, drawn over the neighbourhood from OpenStreetMap.](https://raw.githubusercontent.com/carlosplanchon/enodia/main/samples/dolores/dolores-plan.svg)

*A real walk, published in [`samples/dolores/`](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores/README.md) with every network pseudonymised: the route, the corners marked along it, and where each access point probably stands. A dot is a router the walk pinned down, a ring one it only heard from around there.*

## What it does

- **Records a walk by ear.** A scan every one to five seconds, depending on your Wi-Fi daemon, every network logged with its signal, and the news in your headphones: "New network found", "Mark 3". Nothing to look at while you walk.
- **Places everything along your route.** It joins the log with the corners you noted, places each scan between two of them, and estimates where each router stands. Out come a plan in SVG, a table in CSV and the walk in GeoJSON.
- **Builds a map from your walks** and tells you where a scan was taken: `between "Rivera y Brito del Pino" and "Rivera y Simón Bolívar", 66% of the way`, or `at the corner of "Rivera y Brito del Pino"`.
- **Follows you live.** `--locate --watch` scans as you walk, says where you are when it changes, and draws you on a page that reloads itself, over the streets, the water and the parks, or on the terminal itself (`--tui`). Neither needs a connection. On a bicycle or in a car, `--travel` has the answers keep up with you, and `--travel auto` works out by itself which of them it is.
- **Draws a walk nobody noted.** With no map, GPS or corners, `--shape` works out the way you went from the networks you heard: [SLAM from Wi-Fi alone](#slam-from-wi-fi-alone).
- **Checks itself.** Each estimate has a command that measures it against the walk: a corner held out and placed again, a block walked twice set against itself, a pass held out and found again from the rest of the map.

### Faster scans, a third of the channels at a time

For more readings between street corners, each scan covers a third of the channels instead of all of them, as often as your card can: every second or two rather than every five. The first scan covers every channel. After that, Enodia revisits channels with strong nearby signals more often and keeps checking the quieter ones. With `-t` you set the pace yourself, and each scan covers as many channels as fit in it. This is `--sweep busy`, the default on the walk and with `--locate --watch`. [Why it is the default](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#the-busy-channels-more-often).

```bash
enodia --preflight                         # check the channels line for your Wi-Fi card
enodia --sweep all                         # every channel each scan, every five seconds
```

Standalone wpa_supplicant and iwd in developer mode (`iwd -E`) let Enodia choose channels. With NetworkManager or standard iwd, each scan still covers every channel, every five seconds. [Wi-Fi daemon setup](https://github.com/carlosplanchon/enodia/blob/main/docs/setup.md#a-daemon-that-can-be-told-which-channels-to-sweep).

## Install

You need Linux, Python 3.11 or newer, and a Wi-Fi interface run by iwd, NetworkManager or wpa_supplicant that you may scan with over D-Bus. For the voice, `espeak-ng`. Without it, Enodia prints what it would have said.

```bash
uv tool install enodia
```

`uv tool upgrade enodia` follows new releases. The proxy support of `--geocode` needs the `socks` extra: `uv tool install "enodia[socks]"`. Before the first walk, [set up the machine](https://github.com/carlosplanchon/enodia/blob/main/docs/setup.md) so that it may scan and hears the headset button. `enodia --preflight` says what is missing, and with `--fix` it puts most of that right, asking before each thing. The lid needs nothing, since Enodia keeps the laptop awake while a walk goes on.

To work on Enodia itself, run `uv sync` in a clone and `uv run enodia` instead. The `main` branch only takes signed commits: [how to sign yours](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification).

## Try it now

The samples live in the repository rather than in the package, so clone it for them. No Wi-Fi card is involved:

```bash
git clone https://github.com/carlosplanchon/enodia.git
cd enodia
enodia --locate samples/synthetic_montevideo/rivera-query.jsonl \
  --map samples/synthetic_montevideo/rivera-map.jsonl --voice none
```

```text
You are between "Rivera y Brito del Pino" and "Rivera y Simón Bolívar", 66% of the way
  around [-34.90311, -56.15854]
  2 walks agree, best similarity 89%, spread 0% of the stretch (1 m)
  from evidence last gathered 2026-09-17 17:02
```

The Montevideo example uses invented radios on real streets. [How the sample was made](https://github.com/carlosplanchon/enodia/blob/main/samples/synthetic_montevideo/README.md).

For real data, try the two walks in Dolores. The first command checks how well the September map finds passes from that same walk and takes about ten seconds. The second holds out a whole walk at a time and locates its scans using the other day's map. Add `--along matches` to it and its `by networks` column gives the totals in the [accuracy table](#how-good-is-it), which was measured that way.

```bash
enodia --check-map --map samples/dolores/dolores-map.jsonl

cat samples/dolores/dolores-map.jsonl samples/dolores_busy/dolores-busy-map.jsonl |
  enodia --check-map --map /dev/stdin
```

To see the September walk over a map, open `samples/dolores/dolores-walk.geojson` in a map viewer that reads GeoJSON, such as [GPXSee](https://www.gpxsee.org/) (on Arch Linux, `sudo pacman -S gpxsee`), or look at `samples/dolores/dolores-plan.svg`, the same walk drawn with no map service at all.

## In the field

Enodia locating a real street corner from Wi-Fi alone.

<p align="center">
  <img src="https://raw.githubusercontent.com/carlosplanchon/enodia/main/assets/esquina_varela_y_solari.jpeg" width="48%" alt="The street signs at the corner of José Pedro Varela and Carlos María Solari in Dolores, photographed at night.">
  <img src="https://raw.githubusercontent.com/carlosplanchon/enodia/main/assets/esquina_varela_y_solari_enodia.jpeg" width="48%" alt="The live map on a laptop at the same corner, at night: the dot on the crossing of José Pedro Varela and Carlos María Solari, the streets around it named, and at the top, 22:45:09 at the corner of Carlos María Solari y José Pedro Varela.">
</p>

*The corner of "Carlos María Solari y José Pedro Varela" in Dolores, marked on the walk in [`samples/dolores/`](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores/README.md) and found again two days later: the street signs on the left, the live map on the right.*

## Your first walk

**1. Check the machine, then walk.**

```bash
enodia --preflight --aloud --log walk.jsonl
enodia --log walk.jsonl
```

Shut the lid and walk: the laptop stays awake until the walk ends. Press the headset button at every corner, the first and the last included. Enodia answers "Mark 1", "Mark 2" and so on. If you wait at one, press again as you go on, and give both marks that corner's name in the next step. Two or three blocks are enough for a first try. Ctrl+C ends the walk.

**2. Write the corners down** in `notebook.txt`, one line per mark:

```text
#1 Rivera y Avenida Doctor Francisco Soca
#2 Rivera y Brito del Pino
```

Without a button, write the time instead of the mark: `17:45:00 Rivera y Brito del Pino`.

**3. Put the walk on the map.**

```bash
enodia --geocode notebook.txt --area Montevideo --streets streets.jsonl --surroundings
enodia --reconcile walk.jsonl notebook.geo.txt --streets streets.jsonl --svg plan.svg
enodia --map-add walk.jsonl notebook.geo.txt --streets streets.jsonl
```

`--geocode` looks the corners up on OpenStreetMap and writes `notebook.geo.txt` beside the notebook, with the streets and the neighbourhood into `streets.jsonl`. It is optional: without coordinates, every place is a fraction of the way between two corners, and two walks meet on the map only where both notebooks call a corner the same.

With a GPS logging beside the walk, `enodia --geotag walk.jsonl notebook.txt gps.jsonl` writes `notebook.gps.txt` instead, each corner where the GPS was as you passed it, and nothing goes online. [How it reads the GPS](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#putting-the-notebook-on-the-map-from-a-gps). And if you noted no corners at all, `enodia --notebook-from-gps walk.jsonl gps.jsonl --streets streets.jsonl` writes the whole notebook, a line for each corner the GPS went past, with the button's marks for those it missed. [How it finds them](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#writing-the-notebook-from-a-gps). Either way, add `--gps gps.jsonl` to `--reconcile` or `--map-add` and the scans between the corners go where the GPS was, stops included. [How it places them](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#placing-the-scans-by-a-gps).

The map says of each walk which log and which notebook it came from, and how its scans were placed. One made by Enodia 0.16.0 or earlier does not, and `enodia --map-upgrade` finds it out from the files, if they are still there. [What it finds](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#a-map-from-before-its-walks-had-sources).

A corner noted late, or early, puts the scans beside it on the wrong block, and nothing in the notebook shows it. `--map-add` says so when one looks it, by your pace and by what your other walks heard there. `enodia --reconcile walk.jsonl notebook.geo.txt --check-corners --out right.txt` writes the notebook with that put right, and `enodia --map-add walk.jsonl right.txt --replace` puts the walk in the map by it. [What it can tell](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#a-corner-noted-late-or-early). It says as well which corners the walk was not at, as where you wrote down the street beside the one that you were on, once somebody else has been down either of them. [How it knows](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#a-corner-that-the-walk-was-not-at).

Somebody else's map of the same town goes into yours with `enodia --map-merge theirs.jsonl`. A walk that both have goes in once, as the one that was put right has it, and it is the same map whichever of you does it. [What it goes by](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#putting-maps-together). A corner is told by where it is, so each of you can call it something else, and a walk that you both recorded counts as one. [How that is told](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#two-people-one-map). `enodia --map-diff theirs.jsonl` says beforehand what the two do not have alike, down to a corner that one of you noted late and which of the two times fits. [What it tells](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#comparing-two-maps). And `enodia --map-split out.jsonl` takes a walk, somebody's walks or a street out of the map, into one of its own. [What it takes](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#taking-a-map-apart).

If several of you go out to map a town, `enodia --walker María` writes in the log who has the laptop, and each walk is checked by what the rest heard as it goes into the map. [What helps](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#people-who-map-a-town-together).

With neither corners nor a GPS, `enodia --shape walk.jsonl --svg shape.svg` can still draw the way you went, if the walk was long enough and crossed itself often enough, and says so if it was not. [What it takes](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#drawing-a-walk-from-its-scans-alone).

The lookup is the one command that goes online. To keep it apart from your own address, send it through Tor: install the `socks` extra (`uv tool install "enodia[socks]"`), start the Tor daemon (on Arch Linux, `sudo pacman -S tor` and `sudo systemctl start tor`), and add `--proxy socks5://127.0.0.1:9050`. [Through Tor](https://github.com/carlosplanchon/enodia/blob/main/docs/methodology.md#through-tor-if-you-want) says what that hides and what it does not.

**4. Come back, and find yourself.**

```bash
enodia --locate --watch --streets streets.jsonl --live-map live.html --log watch.jsonl
```

Open `live.html` in a browser once and leave it open. Or leave the browser out of it: with `--tui` instead of `--live-map live.html`, the map [takes the whole terminal](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#following-a-run-on-the-terminal). `--log` keeps the scans, so the run can be located again later with `--locate watch.jsonl`, against another map or with other flags. With a GPS logging beside you, add `--gps gps.jsonl`: either map shows where the GPS has you too and how far off the answers are, and [a report](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#checking-a-run-against-a-gps) comes when the run ends. Back home, `enodia --locate watch.jsonl --gps gps.jsonl --tui` goes through it again on the terminal, scan by scan, and takes you to each place it went wrong. The log has what the run said too, and `--as-recorded` shows that, and not what comes of working it out again. [How to read it](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#going-through-a-run-on-the-terminal). `enodia --assistant` is a menu for the same steps, the lookup aside: the walk, its notebook from a GPS that went along, the reconciliation, the map, finding yourself, following along on this page or on the terminal, and going through a walk again.

When an answer looks wrong, `enodia --locate watch.jsonl --at 17:42 --map-blame` says which walks it came from, down to the lines of their logs and their notebooks. And `enodia --map-blame` by itself says which streets of the map rest on one walk alone, or on an old one, which is where to walk again. [How to read it](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#following-an-answer-back-to-its-walks).

![The live map in a browser: where the scan puts you on Río Negro, with the streets it may be on shaded around it, the last answers fading behind it, the map's own fingerprints as violet dots, the streets named, and in the corner a panel of what the run is doing.](https://raw.githubusercontent.com/carlosplanchon/enodia/main/assets/enodia_live.png)

*The live map, zoomed in with Follow me.*

## How it works

**Every spot sounds different.** From any point on a street you hear a particular set of Wi-Fi networks, some loud and some faint. That set is the spot's fingerprint (Wi-Fi fingerprinting), and a walk records one every five seconds by default.

**Placing the walk.** You press the button at each corner, and Enodia spreads the scans between two corners along the block at a steady pace (linear interpolation on the clock). A wait at a corner stays at the corner if you marked it twice, when you got there and when you went on. With a GPS log of the walk (`--gps`), each scan goes where the GPS was instead.

**Placing the routers.** Each router goes in the middle of where it was heard, leaning towards where it was loudest (a weighted centroid, with weights from the log-distance path loss model). One heard all along the walk gets a ring instead of a dot, because the walk never pinned it down.

**Finding yourself.** Later, Enodia listens and asks which recorded spot sounds most like now. It counts the networks the two have in common, out of all the ones either of them heard, and a rare network counts for more, the way a distinctive voice in a crowd tells you more than a common one (weighted Jaccard similarity, with rarity weights like IDF). Each earlier walk gets one vote, the block with the best match wins, and you are placed along it between its best matches (k nearest neighbours, one per walk, grouped by block).

**Saying what it does not know.** If nothing sounds alike enough, the answer is "not on the map" (a similarity floor), and while you walk it takes more than one scan to say so, and more than one to take it back (misses in a row, and an average over fifteen seconds). If two blocks sound about as alike, it says so, and the scans just before it decide, since nobody jumps a block in five seconds (a softmax share of the evidence, and a vote of the last three scans). While you walk, the dot moves at a walking pace, or with `--travel` at a bicycle's or a car's (a one-dimensional Kalman filter), and the streets you may be on, two times in three, are shaded around it: the worse the match, the wider the shade (an error band measured between two real outings).

**Checking itself.** Enodia can hide a marked corner and place it from the other marks, or hold out a whole walk and locate its scans from another day's map. On a map built from a single walk, it can hold out one pass down a block at a time. With a GPS that goes along (`--gps gps.jsonl`), it can say how far each answer is from where you really are, on the map as you go or afterwards from the log of the run, all of it in a report or scan by scan (`--tui`).

## SLAM from Wi-Fi alone

Finding yourself takes a map that somebody walked first. Drawing the way you went takes only the walk: `--shape` works it out from which networks were heard and when. No map, no GPS, no corners noted, no compass or step counter, and not even how strong each network was.

![Two lines over the streets of Dolores, Uruguay, that go up and down the same blocks together: in blue the way an outing went by its Wi-Fi scans alone, and in red the way its GPS says that it went. Rings on the blue line mark the 17 times that it heard somewhere it had been.](https://raw.githubusercontent.com/carlosplanchon/enodia/main/samples/dolores_gps/dolores-gps-shape.svg)

*28 minutes and 4.9 km through Dolores, Uruguay, on 23 December 2026. In blue, the way it went by its Wi-Fi scans alone. In red, the GPS of a phone that went along, which is there only to compare. The blue line has no north and no metres of its own, so once it was drawn it was turned, scaled and laid over the red one, as near as it goes. Half of it is within 20 m of where the GPS was at that moment, and nine tenths within 45 m.*

This is graph SLAM (simultaneous localisation and mapping) with a Wi-Fi card for its only sensor:

- **The walk is a chain.** How soon the networks in view change says how far each step went. Standing still adds nothing, and a stretch by bicycle is as long as it was (the odometry of a pose graph, with no heading).
- **Coming back ties it to itself.** The same networks again, minutes later, are a place it had been (loop closures). It found 17 here. One is false, two corners that sound alike, and the rest of the walk outvotes it (a robust loss): that is the long dashed line.
- **Let go, it finds its shape**, the one that pulls least on every step and every return (multidimensional scaling to begin with, then L-BFGS). It takes a few seconds in plain Python, with no numerical library.
- **It says when it cannot tell.** Each return is hidden in turn, to see whether the rest of the walk finds it. When it does not, nothing is drawn: 20 minutes of this same outing were not enough.

With four corners or more that have coordinates, `--corners` puts it on the streets. By five of them taken at random it is 24 m off, against 148 m for straight lines from one to the next.

It has its limits. It takes a long walk that crosses itself, and draws it afterwards, not as you go. It gives the path and stops there, where SLAM usually gives a map as well: Enodia's own is still made from corners or a GPS, since a map cannot tell a guess from a corner somebody stood at. And its constants were chosen on this same outing, the only one so far with a GPS beside it, so another has yet to confirm these figures.

Try it on [that outing](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores_gps/README.md), published with every network pseudonymised, from [a clone](#try-it-now) and with no Wi-Fi card involved:

```bash
enodia --shape samples/dolores_gps/dolores-gps-outing.jsonl --svg shape.svg
```

[How it works, and what was measured](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#the-way-a-walk-went-from-its-scans-alone). [The command](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#drawing-a-walk-from-its-scans-alone).

## How good is it?

**Against a GPS.** The third outing in Dolores, Uruguay, on 23 December 2026, had a phone's GPS beside it, and its map was made from it alone. On the nine blocks it passed more than once, each pass located from the rest was 9 m off on average with the default `--along levels` and 15 m with `--along matches`. Those passes are minutes apart, so expect worse on another day. Located from the 22 September and 3 December maps instead, which were made another way and without a GPS, it was 15 m off against 24 m. As `--locate --watch` runs, the December map alone gave a place to 97% of the scans taken on its streets, 13 m off on average and on the right block 93% of the time, and to 3% of those taken more than 50 m from any of them. [Check your own runs the same way](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#checking-a-run-against-a-gps) · [Both measurements and their limits](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#the-third-outing-against-a-gps) · [The outing and its GPS](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores_gps/README.md)

On 22 September and 3 December 2026, the walker marked the same 39 corners along 31 blocks in Dolores, Uruguay. The December walk used `--sweep busy`. Access points heard on both walks keep the same pseudonyms in the published maps. [September walk](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores/README.md) · [December walk](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores_busy/README.md)

**Finding yourself on another day.** For each scan, `--check-map --along matches` compared the networks in view with the other day's map. The mean error is the distance from the position reconstructed from the marked corners, averaged over scans placed on the recorded block or a block sharing a corner with it. [How the check works](https://github.com/carlosplanchon/enodia/blob/main/docs/methodology.md#does-the-map-actually-find-you)

| Map used | Walk tested | Recorded block | Adjoining block | Other block | No match | Mean error |
|---|---|---:|---:|---:|---:|---:|
| September | December (2,507 scans) | 1,691 | 573 | 8 | 235 | 23 m |
| December | September (518 scans) | 328 | 164 | 0 | 26 | 25 m |
| Both checks | 3,025 scans | 2,019 | 737 | 8 | 261 | 24 m |

- **Where along the block.** With `--along levels`, the default, which places each answer along its block by how near each network sounds, and by the same measure picks between two blocks the matching could not tell apart, the mean error of both checks fell to 13 m: 13 m for the December walk and 16 m for the September one, with 2,216 answers on the recorded block and none on another. [How it works](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#where-along-the-block-from-the-levels) · [Which of two blocks](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#which-of-two-stretches-from-the-levels)
- **The corners.** Holding out each corner in turn and placing it by the clock, the default, gave a mean error along the route of 4 m in September and 3 m in December (`--check-pace`). By the legacy `--pace movement` it was 9 m on both. Both maps were made that way, which was the default up to Enodia 0.12.0.
- **A corner noted late.** With one corner at a time noted 20 seconds late or early in the notebooks of the three outings, `--check-corners` named 228 of 256 by the pace and by what the other two outings had heard, and 214 by the pace alone. With one in every seven off at once it named 166 of 170, and 167. With the corners as they had been noted it named none. [How it tells](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#a-corner-noted-late-is-told-by-its-two-blocks)
- **A corner in the wrong place.** With each of the 43 stretches of a street in those notebooks that have another one beside them noted as that one, it named 187 of their 194 corners by what the other two outings had heard, some of every stretch, and none that was right. [How it tells](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md#a-corner-in-the-wrong-place-is-told-by-what-is-heard-there)
- **The routers.** On the seven blocks walked twice in each outing, the two passes placed the same access points an average of 16% of a block apart in September and 12% in December (`--check-passes`).
- **Finding yourself within one walk.** With one pass held out at a time, matching by networks at the middle of what matched gave a mean error of 38 m in September and 29 m in December. Most September scans landed on an adjoining block because 24 of the 31 blocks had only one pass. The default `--along levels` brought the means to 32 m and 26 m. In December, 10 scans landed on other blocks and 404 went unmatched with `--along matches`. [September report](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores/dolores-map-check.txt) · [December report](https://github.com/carlosplanchon/enodia/blob/main/samples/dolores_busy/dolores-busy-map-check.txt)
- **In the street.** On a separate `--locate --watch` run the day after the September walk, matching by networks in view gave a position for every scan on mapped streets. Including signal strength left a third of those scans without a match.

## Legacy and experimental options

The defaults are the ones to use. These are other ways of doing the same things, and none of them has proved better than its default. Enodia says so when you use one.

| Option | Label | Default | What it does instead | Measured |
|---|---|---|---|---|
| `--pace movement` | legacy | `clock` | Spreads the scans of a block by how much the networks in view change, not by the time | Corners 8 to 9 m off on three outings, against 3 to 5 m |
| `--along matches` | legacy | `levels` | Places you at the middle of the fingerprints that matched | 24 m off between two days, against 13 m |
| `--weigh alike` | legacy | `rarity` | Counts every network the same, common or rare | About the same on three outings |
| `--match signal` | experimental | `networks` | Compares signal strength as well | No answer for 77% of the scans between two days, against 9% |
| `--sequence path` | experimental | `tie` | Lets the scans before the last one overrule it | About the same on three outings |

**Legacy** is how Enodia did it before the default took its place, kept so that an older map can be made again. **Experimental** is something tried since, kept so that it can go on being measured. [How to measure them](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#legacy-and-experimental-options)

## Limits

- The map knows the streets you walked, and it ages as routers move or disappear.
- Positions are estimates, and the report says how far to trust each one. A router the walk only heard from around there is drawn as a ring, never as a dot.
- Enodia has no GPS on purpose: the question is whether a map of radios can place you by itself, and a receiver in the loop would answer it for the radio. GPS belongs as ground truth, written beside a corner in the notebook (`@ -34.9066, -56.2001`), and `--geotag` writes it there from a GPS log of the walk. `--gps` uses the same log to place the scans a map is made of, or to measure how far off the answers of a run were, and never to find you.
- A map is made with one card and walked with another, and no walk has been made with two yet to say what that costs. [`--compare`](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md#two-sets-of-equipment-on-one-walk) sets two logs of one walk against each other, made at once with two sets of equipment, to tell what is the equipment's from what is the method's.
- Fresh scans send probe requests. `--preflight` checks that the scanning address is randomised, and changes nothing.
- Logs and maps hold your neighbours' network names and addresses, and where they are. [`--export-public`](https://github.com/carlosplanchon/enodia/blob/main/docs/export.md) makes a copy you can publish, and says what it cannot hide.

## Documentation

- [Machine setup](https://github.com/carlosplanchon/enodia/blob/main/docs/setup.md): the lid, the Wi-Fi daemon, the voice, the headset button.
- [CLI reference](https://github.com/carlosplanchon/enodia/blob/main/docs/cli.md): every flag, by the command you reach for it with.
- [File formats](https://github.com/carlosplanchon/enodia/blob/main/docs/formats.md): the notebook you write, and the log and streets files Enodia writes.
- [Methodology](https://github.com/carlosplanchon/enodia/blob/main/docs/methodology.md): how scans, routers and fingerprints are placed, and what each check measures.
- [Design notes](https://github.com/carlosplanchon/enodia/blob/main/docs/design.md): each decision, and the failure behind it.
- [Versioned datasets](https://github.com/carlosplanchon/enodia/blob/main/docs/datasets.md): a walk in a folder of its own, with what recorded it, what processed it and a checksum of every file.
- [Publishing a walk](https://github.com/carlosplanchon/enodia/blob/main/docs/export.md): what `--export-public` promises, and what it cannot.
- [From Python](https://github.com/carlosplanchon/enodia/blob/main/docs/library.md): the same operations as function calls.

## License

[MIT](https://github.com/carlosplanchon/enodia/blob/main/LICENSE).
