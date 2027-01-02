# How Enodia argues, and how it checks itself

The [README](../README.md) says what each command does. This says how the estimates are made,
what the three self-checks measure, and what comes out of them. The reports printed below are the
bundled sample's: a **synthetic** route built to have a known answer, not a walk
([what is invented in it](../samples/synthetic_montevideo/README.md)). A number given for the
Dolores outing is from a real walk, published in [`samples/dolores/`](../samples/dolores/README.md)
with the checks it is quoted from.

## Where the access point is

Every network gets the position you were at when its signal was strongest. That is where its scan was, or, in a log that says when within each sweep a network was heard (Enodia 0.7.0 and later), where you were at that moment, which on foot can be several metres before the scan ended. It also gets an estimate of where the *access point* stands, worked out from every place it was heard, which is a different question and a better answer. The estimate is a weighted centroid: under the log-distance model a signal falls off as `RSSI = A - 10 n log d`, so a sighting counts as `10 ** (RSSI / 10n)`, and the unknown transmit power cancels when the weights are normalised. The default path loss exponent is 3, a street with buildings on both sides. At n=1 the strongest sighting would swamp the rest and the estimate would add nothing to it, which is the whole reason for not taking it alone. `--path-loss` changes it, and the report says so when it does. On the Dolores outing, six access points of one house at known coordinates came out 28 m off on average at 3 and 22 m at 1, with the two passes over seven blocks agreeing to 14% of a stretch instead of 16%: evidence pointing one way, from one house, which is why it is a flag and the default has not moved.

With coordinates on the crossings the centroid is a latitude and longitude, and `spread_m` says in metres how far the sightings sat from it. Without them it still runs, in the one dimension a notebook always has: how far along a stretch between two named crossings you were. A notebook of bare crossing names therefore places every access point too, as a fraction of one block, and the spread comes out as a fraction as well.

Sightings from two different stretches are not averaged together. The route is a path, not a ruler: walk a block and turn back, and the same doorway is covered twice at two very different distances from the start, so averaging those puts every access point at the corner you turned round at, the one place none of them is. An access point belongs to the stretch it was loudest on, and only the sightings made there place it. Every pass over that stretch does count, including one that ran the other way, which is what makes the next section possible.

Most of what a walk hears is not on the street it walked. It is inside the block, or a street over, heard faintly from wherever you happened to be, and the estimate still puts a point on the map for it. So each estimate is measured against the same sightings read with the signal ignored, and what is compared is how tightly they gather, not where their middle lands. The sightings have a spread around the weighted estimate and a spread around their own plain middle, and the signal has to bring the first down to three quarters of the second or less. Walk past an access point and its signal peaks sharply, pulling the sightings in around one point. Hear one from a block away and every sighting weighs about the same, the cloud is as wide as the stretch you walked, and the estimate says nothing whatever about where the thing is. The second kind is marked **barely pinned down**, in the report, in the `barely_pinned` column of the CSV and in the GeoJSON properties, and the summary says how many of them there were.

On a synthetic grid walk this separates cleanly: an access point walked straight past came out exactly where it stood and unmarked, while one sitting 100 metres off the route was placed on a street it is not on, 152 metres from the truth, and marked. Before this, the two lines of the report looked alike.

Two biases are worth knowing before you draw anything on a map. A walk down one street sees an access point from a line, and a line says nothing about which side of the street it is on: the estimate lands on the street you walked. Walking a neighbourhood in a grid rather than one street end to end is the cure, since the sightings then spread in two dimensions instead of lying along one. And a centroid is pulled towards the middle of its sightings, so an access point near either end of your route comes out nearer the middle than it is. When the strongest sighting is at the edge of the walk, treat it as a floor on how far away the access point can be, not as a number to average away from.

## Does reading the pace actually help?

The notebook is the only ground truth there is, so it is also the test. `--check-pace` holds out each crossing in turn, reconciles without it, and measures how far along the walk each method puts the scan nearest that crossing's time from where the crossing actually is. Along the walk and not in a straight line: without the crossing, the two legs that met there reconcile as one stretch, and where the route turns at that crossing the one stretch is a chord the corner is nowhere near. On the Dolores outing, a grid of hundred-metre blocks, that put a scan placed at exactly the right moment seventy metres from the corner for both methods alike, at each of the twelve corners the route turned at, and said nothing about the pace. What the methods differ on is how far along the way the scan is, so that is what is measured: the fraction each gave, against the fraction of the two legs the crossing sits at, in metres of the two legs. On the bundled sample, three blocks of Avenida Rivera with a **synthetic** half-minute stop forty percent of the way down the middle one (not a real outing: [its own notes](../samples/synthetic_montevideo/README.md) say what is invented), it reports:

```
Crossings held out, and how far along the walk each method put the nearest scan from them:
  crossing                            by movement   by clock
  Rivera y Brito del Pino                    27 m       17 m
  Rivera y Simón Bolívar                      7 m       13 m  <-

  mean error: 17 m by movement, 15 m by clock
  The clock wins by 2 m: keep --pace clock on this route.
```

Two metres between the methods is nothing: the stop helps the pace at the crossing after it, and the flicker of far routers at the edge of hearing, which reads as movement, costs it at the crossing before. It needs coordinates on at least three crossings in a row, since without them there is no distance to measure. The report says which one won on your route, and if it is the pace, `--pace movement` is one flag away. That the question is answerable with the walk you already did matters more than which way it comes out. On the real outing in Dolores it came out for the clock as well: with each of its 37 middle crossings held out in turn, the nearest scan landed 9 m from it on average by movement and 4 m by the clock ([`dolores-pace-check.txt`](../samples/dolores/dolores-pace-check.txt)). On the two outings after it, it was 9 m against 3 m and 8 m against 5 m. So the clock is the default since then, `--pace movement` is legacy, and a stop is something the notebook says, by [naming the corner twice](formats.md#a-stop). [Why the clock does better](design.md#the-clock-shares-out-a-block) is in the design notes.

## Was a corner noted late?

Everything on this page takes the notebook at its word, and the notebook is a person's. A corner noted half a minute late has some forty metres of one block on another, and none of the checks here would say so: they would measure it. `--check-corners` asks it of the notebook. It goes by the pace of the walk, since a late corner has a long block before it and a short one after, and by what the other walks of the map heard down those two, and says which corners look off and when each would have been passed.

What it takes for a late corner is what nothing else explains. A long block by itself is a wait, and a short one is a hurry. Long ones up to a corner and short ones from there on are somebody who got on a bus. Another walk can be the one whose corner was noted late, and then both blocks of this one took what they take. None of these is said to be a corner that is off. On three real outings, with one corner at a time noted 20 seconds late or early, it named 228 of 256 with the other two outings in the map, and 214 by the pace alone. With the corners as they had been noted it named none, none after any of 774 waits that nobody had written down, and 2 of 126 with a block gone down in half of its time, or 3 by the pace alone ([`dolores-gps-corners.txt`](../samples/dolores_gps/dolores-gps-corners.txt)). Its constants were chosen on those same three. The bundled sample is three blocks long, and there it says that there is no telling: it takes six to know what the pace of a walk is.

[The manual](cli.md#a-corner-noted-late-or-early) has what it prints and how the notebook is put right, and [the design notes](design.md#a-corner-noted-late-is-told-by-its-two-blocks) how it decides. Where two maps have a walk by two notebooks, [`--map-diff`](cli.md#comparing-two-maps) asks it of both, and neither has to be at hand.

## Was the walk there at all?

A corner can be right in its time and wrong in its place, when somebody goes down one street and writes the next one, and then nothing in the walk itself shows it. What others heard does: the scans from around the corner are put where the rest of the map has the same, and that is somewhere else. The same command says it, and it takes another walk that was there. On the three outings of Dolores, each asked by the other two, it named 187 of the 194 corners of 43 stretches that were noted as the street beside them, and none of 387 that were right ([`dolores-gps-places.txt`](../samples/dolores_gps/dolores-gps-places.txt)). Where only one other walk has anything to say, either of the two may be the wrong one, and it says that.

It also gives a number for the whole notebook: half of its corners were noted within so many seconds of when they were passed. It was 2 s on the two outings whose corners were marked with a button, which is some 3 m of walk, and 1 s on the third, whose notebook came from its GPS.

[The manual](cli.md#a-corner-that-the-walk-was-not-at) has what it prints, and [the design notes](design.md#a-corner-in-the-wrong-place-is-told-by-what-is-heard-there) how it decides and who has a say.

## The same block, walked twice

Walk a block, turn round at the corner and walk it back, and you have left a small controlled experiment inside an ordinary outing: the same access points, the same street, the pace and the direction the only things that changed. `--check-passes` finds any stretch the notebook shows walked more than once (two crossings named the same pair of names, whichever way round) and compares what each pass said. It needs no coordinates.

```
Stretches walked more than once, and how far apart the passes put the networks:

  "Rivera y Brito del Pino" to "Rivera y Avenida Doctor Francisco Soca", 142 m
    17:03:05 to 17:04:40, walked there
    17:04:45 to 17:06:20, walked back
    11 networks heard on more than one pass
    the passes disagree by 9% of the stretch (13 m) on average
    shift in the direction of travel: 5% (6 m), which is what a scan's lag looks like

  Mean disagreement over 1 stretch: 9% of a stretch.
```

(The bundled sample's second outing, which turns round at Soca and walks the block back, with the three seconds of scan lag its generator puts into every scan. **Synthetic** radios, not a real outing: [its own notes](../samples/synthetic_montevideo/README.md) say what is invented. On the Dolores outing, the seven blocks walked twice came out 16% of a stretch apart on average.)

Two numbers come out, and they mean different things. The **disagreement** is how far apart the two passes put the same access point. It is a measure of consistency and not of accuracy: it is taken against nothing but the walk itself, so two passes can agree closely and both be displaced from where the access point really stands. Anything that biases both passes the same way is invisible to it, and the straight-street case below is exactly that. The **shift** is systematic rather than random, and it is the more interesting one. A scan sweeps its channels over seconds and is stamped when it finishes, so an access point was always heard a little before it was recorded, which places it a little further along than it really is, in whichever direction you happened to be walking. Walk back and that error reverses. The two estimates therefore straddle the truth, half the gap between them is the lag, and their midpoint cancels it. It is the same reasoning as a reciprocal levelling in surveying. A log written by Enodia 0.7.0 or later says when within its sweep each network was heard, every sighting is placed where you were at that moment, and the lag is gone before the passes are compared. The check then says the shift it reports is what is left with the scans' lag already taken out: the other differences between the passes, how the pace placed the scans themselves, and the one second the clock is kept to. The sample above is a radio that does not say, so the lag is still in it. Written into its log as `seen_ms_ago`, the generator's three seconds take that shift from 5% to 3% of the stretch placed by movement, and from 2% to nothing placed by the clock, which is the pace it was walked at.

Read the shift as an upper bound rather than a measurement: it also absorbs whatever else differed between the passes, such as which side of the street you took or which shoulder the laptop hung from.

## What the map file is

One JSON object per line, like everything else Enodia writes. Each walk in it has a line that says where it came from, its source, and after that a line for each of its scans, a fingerprint: where it was taken, and what was in view there.

```json
{"source": "0a0c513d1eb1938b", "schema": 2, "outing": "sample-r14",
 "log": {"file": "rivera-2026-09-14.jsonl", "sha256": "eab61b417b824ae8…"},
 "placed": {"pace": "movement", "notebook": {"file": "rivera-2026-09-14.txt", "sha256": "4e90dd1018ee8686…"},
            "streets": {"file": "rivera-streets.jsonl", "sha256": "9294d733dd3dddb8…"}, "gps": null,
            "enodia_version": null, "git_commit": null, "git_dirty": null},
 "swept": null, "captures": []}
{"time": "2026-09-14T17:00:15-03:00", "outing": "2026-09-14T17:00:00-03:00/sample-r14", "walk": "2026-09-14T17:00:00-03:00/sample-r14#0",
 "source": "0a0c513d1eb1938b", "cycle": 4,
 "from": "Rivera y Avenida Doctor Francisco Soca", "to": "Rivera y Brito del Pino", "fraction": 0.1354,
 "lat": -34.903126, "lon": -56.156233, "length_m": 142.1,
 "networks": [{"ssid": "sample-ap-01", "bssid": "02:00:00:00:00:01", "frequency": 2437, "signal_dbm": -70}]}
```

Those are the first source of the checked-in sample map and one of its fingerprints, each on several lines here and with its long parts cut short: the place and time are real outputs of the sample pipeline, while the `sample-*` radio identity is explicitly fictitious.

A source says what was recorded, which happened once, and how it was placed, which can be done again. `log` is the log by its name and the SHA-256 of the lines of that walk in it, which for a log of one walk is what `sha256sum` says of the file. `placed` has everything that decides where a scan is: the `pace`, the `notebook`, the `streets` and the `gps`, with whether its clock was trusted, each file by name and SHA-256, or `null` where there was none. Beside them it has the version and the commit of the Enodia that did it. With those files and that way anybody makes the same map, and the samples are published with the files theirs were made from. Which [dataset](datasets.md#from-a-map-to-its-datasets) has them is not in the map, since a walk that is packaged again is the same walk, and `--map-blame` finds it by those SHA-256s. `placed` is `null` whole where nobody knows. `captures` is what each run of the recording was [made with](formats.md#log-format) and who walked it, in the words of its log, and the cycle it began at.

Four more are in a source only where there is something to say. `pseudonyms` is which key the names of the access points were made with, in a walk [made to share](export.md). `given_by` is who the walk is from, a list of whatever names `--from` was given. `replaced` says that this placing was put in the place of another of the same walk: how many `times` that has been done, counting the ones before it, the names of the `sources` that it is in the place of, and in `dropped`, as pairs of times, from which scan to which there are some that had a place before and that this one has none for. And `coordinates` is what share of its scans has any, from 0 to 1, in a walk whose notebook does not say where each of its corners is. The four are left out of the name of the source, which goes on being what the scans were placed by.

`source` is its name, the first sixteen digits of a SHA-256 of what decides where the scans are: the walk's own name, the digests of its files and the pace. Not what the files are called and not which Enodia read them, so the same walk placed again the same way has the same name, and one whose notebook was put right has another. `--map-add --replace` puts that one in the place of the first. [The design notes](design.md#a-map-says-where-each-walk-in-it-came-from) say why each of these is there.

A fingerprint has the `cycle` of its scan, which tells it from another of the same second, and with the log beside the map that is the very line it came from, or a line for each card where several scanned at once. [`--map-blame`](cli.md#following-an-answer-back-to-its-walks) goes there from an answer. A walk that sweeps some channels a cycle is [filled in](design.md#the-busy-channels-more-often) with what the scans before it heard on the others, and each network that came so has the `cycle` of the scan that did hear it. `swept`, in the source, is every frequency its fingerprints listened on, in MHz, between their own scan and the ones that filled it in, and it is `null` where the radio did not say. A fingerprint that listened on others has a `swept` of its own.

`outing` names the walk by when it began and by the token it wrote on its own scans, never by the log's filename. Whether an outing is already in the map is not asked of that name, though: the date in it is when the first scan the notebook placed was taken, and a notebook put right can move it. It is asked of the scans, and one of the same walk with the same `time` and the same `cycle` is already there. A map from Enodia 0.16.0 or earlier has no `cycle`, and in one it is [what the two heard](design.md#two-maps-are-one-whoever-puts-them-together) that says whether they are one. The same walk is the one that wrote the same token or, where a log has none, which no log by a published Enodia lacks, the one whose source has the same log. A `walk` is one outing down one stretch, `outing#segment`: the unit `--check-map` holds out, and the unit that speaks when a scan is placed, since each walk gives one look, the part of it that matched best. `from`, `to` and `fraction` are in the sorted frame, while the names stay as the notebook wrote them, and only what matching uses is kept, and one thing more. The security is left out, since it says nothing about where you are. The frequency each network was heard on says nothing about that either, and it is kept all the same, because it says where to listen for the network: a scan of some channels needs it to tell a network it did not hear from one it never asked about. A network heard with no frequency, on a radio that does not report one, is written without it, and so is every network of a map written before the map kept it. [The design notes](design.md) say why the clock alone was not enough to name an outing.

Each walk is there in the words of its own notebook and under the name that its own log gave it, and what two of them have in common is nowhere in the file. It is found each time that the map is read: that the "Rubio y Argentina" of one is the "Argentina y Rubio" of another, by where each has it, that two walks down one street are on the same blocks though only one of them has every corner, that a walk whose lines have `null` for `lat` and `lon` is where the others have its corners, and that two logs are of one walk, by what they heard at once. So a corner and a walk go by one name each in all that Enodia says of a map, whatever its lines call them. [Two people, one map](cli.md#two-people-one-map) has how that is told, and [the design notes](design.md#a-corner-is-where-it-is-whatever-it-is-called) why it is not written down. A program that reads the lines by itself has to do as much, or ask [`read_map`](library.md) for it.

The lines of a map go in the order they were added, and [putting maps together](cli.md#putting-maps-together) gives them one that is the same for whoever does it: the walks by when they began, the scans of each by when they were, each source before the first scan of it and again wherever scans of another came between, and at the end whatever another program left in the file. In that map each scan of each walk is once, and each names a source: what came with none, as all that Enodia 0.16.0 or earlier put in a map, has one from then on that says that nothing is known of where it came from.

A map made by Enodia 0.16.0 or earlier has the fingerprints and no sources, and is read as it always was. [`--map-upgrade`](cli.md#a-map-from-before-its-walks-had-sources) finds out where its walks came from. The other way round, Enodia 0.16.0 reads a map with sources as the same fingerprints, and one that it adds a walk to is still a map: that walk has no source until it is found out.

A network with nothing to identify it, no BSSID and no name, is kept in the log and left out of the matching: the empty key it would have is the same empty key every other anonymous network in the world has. [The design notes](design.md) say what that cost before it was caught.

Be clear about what this file is. It is a geolocation database of your neighbours' routers, names included, keyed to the street corners they sit near, small enough to mail and easy to grep. A map Enodia creates is readable only by you, and one you have set permissions on keeps them. That is exactly what makes it work and exactly why it is worth keeping to yourself. `.gitignore` excludes `*.jsonl` already. Keeping the SSID is deliberate, because a map you can read by eye is a map you can check. And whoever you give one to has more than the networks: what your files are called, though not the folders they are in, and what recorded each walk, the laptop's Wi-Fi cards and its system among it, with whatever `--equipment` said. They have when you were at each corner too, to the second, since [the notebook can be read out of the map](design.md#a-map-has-the-notebook-that-it-was-made-by). Taking a street out with [`--map-split`](cli.md#taking-a-map-apart) takes what you heard down it, and not its routers.

Every number in the map is checked on the way back in rather than trusted, since it is a file that gets copied about and edited by hand, and a BSSID arrives in one spelling of itself. [The design notes](design.md) say what each check refuses and which bug asked for it.

## Does the map actually find you?

`--check-map` holds out one outing at a time and locates every scan of it from the other outings. An outing is a walk by the token it wrote, so one that the map has by two notebooks, under two names, goes out whole. So does one that two laptops recorded, each with a token of its own: what the one heard is no test for the other, which was a metre away at the very same second. What is left is the map that there would be had that outing never been in it, so nothing that it says of the others is in there either, such as [where a walk with no coordinates was](design.md#a-corner-is-where-it-is-whatever-it-is-called). A map with a single outing holds out one pass down one stretch instead, which is what a `walk` is in the map once it is read, by however many notebooks, so an outing that doubled back is tested on the pass it did not train on, over the same street: the thing worth knowing, from data an ordinary walk already produced, and the report says that such a result is the map recognising a walk rather than a place. Holding out one scan at a time would be worthless: its neighbour was taken five seconds and six metres later and sees almost exactly the same networks, so the map would be scoring itself on a copy of the question. The same fact is why a walk speaks once when a scan is placed: the scans of one pass taken within fifteen seconds of each other are one look at one place, and it is the best look of each walk that votes, not the scans one by one.

```
Map: 144 fingerprints, 7 walks over 3 stretches, 2 outings.

Each outing held out in turn, and its scans located from the other outings:

                                by networks  and by signal  signal, calibrated  settling ties choosing the path  at a walking pace
  scans held out                        144            144                 144            144               144                144
  placed on the right stretch           136            139                 138            136               135                136
  placed across a mark                    8              5                   6              8                 9                  8
  landed on the wrong stretch             0              0                   0              0                 0                  0
  not on the map                          0              0                   0              0                 0                  0
  mean error, of a stretch              18%            17%                 17%            18%               18%                18%
  median error, of a stretch            17%            17%                 17%            17%               17%                16%
  mean error in metres                 23 m           23 m                23 m           23 m              24 m               23 m
  median error in metres               21 m           22 m                22 m           21 m              22 m               22 m
  within the band                 34 of 144              -                   -      34 of 144         31 of 144          35 of 144
  pulled in, near a corner            +12 m          +14 m               +13 m          +12 m             +12 m              +12 m
  moved faster than a walk        22 of 129       9 of 132            9 of 131      22 of 129         23 of 128          17 of 129
```

(Run with `--along matches`, which places each answer at the middle of what matched. The default, `--along levels`, moves these errors by a metre or so on this sample, and much further on real walks: [where along the block](design.md#where-along-the-block-from-the-levels).)

(Two **synthetic** outings over the real 396 m of Avenida Rivera in [`samples/synthetic_montevideo/`](../samples/synthetic_montevideo/README.md), one each way and the second turning back for a block, not real outings.) The error is given twice on purpose. A fraction of a block is comparable between any two stretches, and metres are only known for the stretches whose crossings carry coordinates, so a map that mixes notebooks with and without them says how many of the answers the distances actually cover instead of averaging the measurable half and calling it the whole. Signal adds three answers here: the synthetic radios carry a decibel of noise on every sighting and drift a little between the two days, which is roughly what two walks do to each other, and only a real outing can say what real radios, bodies and days do. Outside the sample neither `--match signal` nor `--sequence path` has done better than its default, and both are experimental: between two days signal left 77% of the scans without an answer where networks left 9%, and on three outings path put 3,237 of 4,808 scans on the right stretch where settling ties put 3,232. `--weigh alike`, which is legacy, runs the same six columns with every network counted the same, which is how the rarity weights are measured on a map: on this one they move no scan between stretches and take two metres off the mean error by networks, 25 m to 23 m. The important structural point is that each pass is held out against the other outing, so none of these answers is the map recognising the walk it trained on. A scan answered on the stretch next door, a few metres past the mark, is placed across a mark and measured through it. Only a stretch with no mark in common is a different street. The last two columns place each scan with the scans before it in the same outing, the way `--locate LOG` does, one for each `--sequence`. Settling ties takes the stretch the scans before it were on, or one sharing a mark with it, and only when two stretches match a scan about as well. Choosing the path takes the likeliest path through all of them, which can overrule the scan itself. On the sample it lags a scan at a mark, since a look a few metres past the mark is barely surer than the one before it and the path needs a margin to move. Two scans in a row there can be several cycles apart where scans fell outside the notebook, and the path prices that as one step. At a walking pace runs the outing the way `--locate --watch` runs a walk: ties settled as in the column before it, and each answer's place along the stretch kept to the pace somebody walks at. Its row is the last one, moved faster than a walk, which counts the steps between two answers in a row on the right stretch that nobody covers in the seconds between them: 22 of 129 settling ties, 17 of 129 at a walking pace. These scans are five seconds apart, and at that distance each one has most of the say in the answer. With a scan a second, as `--sweep busy` takes them, the pace does more: 122 of 601 steps down to 24 on the second Dolores outing, and 118 of 413 down to 33 on the third. The error moves little, 23 m either way here, 25 m either way on the second outing and 19 m to 17 m on the third: what a scan gets wrong along a stretch is mostly a bias that the scans beside it share, which no filter averages away. So it is a steadier answer first, and a little more exact where the scans come every second: [a walk has a pace](design.md#a-walk-has-a-pace). Signal, calibrated is the signal column with the card calibrated on the run, the way `--locate --watch --match signal` calibrates it: the levels this card heard set against the map's wherever the level-free matching is sure of the place, and the median difference corrected before levels are compared. With the map's own card it learns next to nothing, half a decibel on the sample, and changes nothing. `--card-offset DB` hears every held-out scan as another card would: on the Dolores outing a card 6 dB low sent 76 scans off the map by signal instead of 35, and calibrated on the run it learned -6.0 dB and put them back at 34. Pulled in, near a corner is the signed error of the answers to scans taken within a fifth of a block of a corner: positive towards the middle of the block, negative past the corner, and the answers that went past it into the block next door are counted, measured through that corner. Leaving them out is how it first looked like a pull of thirty metres towards the middle on the Dolores outing, when counted whole it is twenty past the corners. On the sample it is +12 m, a real pull inwards. A scan the map does not know stays unknown in every column. The Dolores outing is in [`samples/dolores/`](../samples/dolores/README.md) too, published with `--export-public --keep-places`: the streets real and the networks pseudonymised, with its map and its two checks, with `--along matches` and with the default `--along levels`, beside it. The row "within the band" is 35 of 144 here at a walking pace, short of the two in three that the band promises: it was measured on real outings, and the noise of a synthetic sample follows nothing. On a map of one real outing it is short of that too, since a block walked only once is not in the rest of the map, and its scans land on the block next door: [how far off an answer may be](design.md#how-far-off-an-answer-may-be).

## What comes out

`--csv FILE` writes the located networks as a table, one row per network, with where you were when it came in strongest, the access point estimate along the route (`estimated_from`, `estimated_to`, `estimated_fraction`, `estimated_spread`), whether the walk pinned it down at all (`barely_pinned`) and, when the crossings have coordinates, the estimate on the map and its spread in metres. The table is made for a spreadsheet and a network's name is a stranger's to choose, so a name is written there to be shown and nothing else: whatever in it is not printable is written out, `\n` for a line break, and one that begins with `=`, `+`, `-` or `@`, which a spreadsheet would work out as a formula, gets an apostrophe in front. `--geojson FILE` writes all of it as GeoJSON, every name as it was heard, which uMap or QGIS draw as it is: a Point per network at the estimate, or at the strongest sighting when there is none (`placed_by` says which), a Point per crossing, and the route as a LineString.

## The lookup refuses more than it resolves, on purpose

A corner placed on the wrong street moves every scan of that block, and the reconciliation then comes out confidently wrong, which is worse than coming out short. So each of these is reported by line number and left alone:

- a name that is not two streets ("Plaza Independencia", and "Treinta y Tres" is one street, not a corner of Treinta and Tres: its corners are written with a comma, "Treinta y Tres, Rivera", the one separator that leaves the " y " inside a name alone)
- a street the area does not have under the name you wrote
- two streets that cross in two places, with both places and the distance between them named
- an answer the server admits is incomplete
- a corner the walk says could not have been reached on foot

That last one is the interesting one. **Your own walk checks the lookup.** The notebook has the times, so the coordinates imply a speed for every stretch, and nobody covers eight hundred metres in ninety seconds. A stretch that says they did means one of its two corners is in the wrong place, and since there is no telling which, neither is written. The ceiling is 2.5 metres a second, a slow jog, which leaves room for a time written down a little late and still catches a corner resolved in the wrong part of town, and `--max-speed` raises it for an outing on a bicycle. Only a high speed counts: a slow stretch is someone standing still, which is ordinary. A notebook written with the headset button carries no times of its own, so pass `--marks` with the outing's log and the check runs off the button presses instead. Without it the report says plainly that nothing was checked.

One request goes out for the whole notebook, whatever it costs in corners, and the crossings are worked out here from the answer. Streets are asked for by exact name and never by a pattern, because Overpass matches with POSIX regexes which do not do multibyte Unicode, so `Yaguarón` in a pattern is a coin toss. The tolerance for case and accents is applied at home instead, with the same folding rule the rest of Enodia uses, and a street is recognised under `alt_name` and the other names the map may carry it under.

## Through Tor, if you want

```bash
enodia --geocode notebook.txt --area Montevideo --proxy socks5://127.0.0.1:9050
```

The list of corners somebody is about to walk is not nothing, so the one request can go through a SOCKS5 proxy. `9050` is the Tor daemon, `9150` is Tor Browser. Needs the `socks` extra: `uv tool install "enodia[socks]"`, or `uv sync --extra socks` in a clone.

Four things about it are worth stating rather than assuming. The proxy resolves the hostname, never this machine, so the DNS lookup does not announce what is about to be asked. **If the proxy cannot be reached the command fails and sends nothing**, because a quiet fall back to a direct connection would undo the only thing the flag was for. `ALL_PROXY`, `HTTPS_PROXY` and the rest of the environment are never read, so what the command says is where the request goes: this is structural rather than a rule somebody has to keep remembering, since the module uses `http.client`, which has no idea the environment exists. And `--overpass-url` picks the endpoint, which matters here because several public instances turn Tor exits away. A server that answers that it is busy (429, 502, 503, 504, or its own page saying so) is asked again three times with growing pauses, and nothing else is: a query refused once will be refused again, and one that timed out after three minutes is not worth three more unasked.

Coordinates from OpenStreetMap are ODbL. In your own notebook for your own walk that is nothing to think about. Publishing a database derived from them comes with share-alike obligations.

## Following the street instead of the chord

A scan between two crossings sits some fraction of the way along, and without knowing what the block looks like that has to be a straight line from one corner to the other. The two ends come out right and the middle drifts wherever the block bends.

The lookup already knows better and was throwing it away. The one Overpass request comes back with every way of every street the notebook names, node by node, which is the street drawn. `--streets FILE` keeps it:

```bash
enodia --geocode notebook.txt --area Montevideo --streets streets.jsonl
enodia --reconcile walk.jsonl notebook.geo.txt --streets streets.jsonl
enodia --map-add walk.jsonl notebook.geo.txt --streets streets.jsonl
```

Written by `--geocode`, read by `--reconcile` and `--map-add`, one JSON object per way, coordinates inline so the file stands on its own and nothing is asked of OpenStreetMap again.

A file that is not there yet is no geometry, which is the ordinary case before `--geocode` has written it. A file that is there and cannot be read is an error that stops the command. The difference matters more than it looks: reporting an unreadable file as an empty one puts every block back on the chord, and that answer arrives looking exactly like a good one. Within a file, a shape that is not a shape is skipped, so a coordinate that is not two finite numbers on the earth costs its own point and a line left with fewer than two points is not a line.

On a **synthetic** block that bends north and comes back, the middle scan moves 78 metres: onto the street, from the chord it was on before. The block also stops being 456 metres of straight line and becomes the 491 metres somebody actually walks. That length is what `--check-map` reports distances in and what turns a spread in fractions into metres, so it is not only the picture that improves.

Everything downstream follows without being asked: the access point centroid, the GeoJSON, the coordinates the fingerprint map stores, the distances `--check-pace` measures.

It is entirely optional and it never guesses. Without a streets file, or for a block Enodia has no drawing of, or where the drawing cannot be matched to both crossings within 25 metres, or where the way between them runs more than three times the straight distance (a loop, or the long way round a one-way pair), the position falls back to the straight line, which is what it has always done. The ways of one street are chained end to end before a block is looked for, since OpenStreetMap starts a new way wherever a tag changes, and the report says how many blocks followed the drawing. A mark is matched to the nearest point of the way rather than to a vertex, so a mark halfway down a straight block gets its drawing too.

## Drawing it

```bash
enodia --geocode notebook.txt --area Montevideo --streets streets.jsonl --surroundings
enodia --reconcile walk.jsonl notebook.geo.txt --streets streets.jsonl --svg plan.svg
```

An SVG, written once, that opens in any browser with nothing fetched. The lines are the ones OpenStreetMap draws, rendered here rather than there. `--surroundings` is a second request, asked for separately because the box to ask about is not known until the crossings are: the buildings, the water, the parks and squares and every named street within 300 m of them, which turns the picture from lines into a neighbourhood. The picture leaves 200 m around the walk, or a tenth of the walk's size when that is more, so the river a few blocks off that says where the walk was is in it. The names of the streets are set beside the street and never upside down, one every 250 m at most, and the data is credited at the foot, as the Open Database License asks. `--locate --watch --live-map` draws on the same data, a page per cycle with where the map puts you.

No tiles, and that is deliberate rather than lazy. The OSM wiki says of the standard tile layer that it is *"not designed and suited for heavily used applications"* and asks that bulk downloading be respected, so a distributed tool that fetches tiles is the case the policy is about. Drawing the vector data offline sidesteps all of it, keeps the reconciliation offline, and keeps the geometry measurable instead of only visible.

If you would rather have a real slippy map with a basemap, that already works and always did: `--geojson` writes the walk out and GPXSee, uMap, QGIS or geojson.io draw it over OSM's own map, under their tile arrangements rather than Enodia's.

**What the picture refuses to do is flatter itself.** A dot on a plan of real streets reads as a fact, and most of what a walk hears was never established. So an access point the walk pinned down is a dot, one it did not is a dashed ring the size of how far its sightings were spread, with nothing in the middle, and the legend says how many of each there were. Open networks get their own colour. There is a scale bar, because a plan you cannot measure is a drawing.
