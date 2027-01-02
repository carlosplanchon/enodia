# Every flag

`enodia --help` is the authoritative list, and the one that cannot go out of date. `enodia
--version` says which Enodia this is. Installed with `uv tool install enodia` the command is
`enodia`. From a clone of the repository it is `uv run enodia`, and everything below reads
the same. This page groups the flags by the command you reach for
them with, and says what each is for and what it does when you leave it out.

Short forms: `-i` is `--interface` (repeatable, and without it every Wi-Fi interface is
watched), `-t` is `--interval`, `-l` is `--log`.

A name after `-i` that the Wi-Fi daemon has no card by is a card that cannot scan: the walk says
`Scan failed` for it and writes a `scan_failed` each cycle, `--locate` leaves it out of the look,
and `--preflight` says which Wi-Fi interfaces the machine has.

Without `-i` the interfaces are the ones the machine has at each cycle, and the ones the walk has
scanned with and the machine has no longer: a card pulled out half way is asked for all the same,
and is a card that cannot scan, as one named and not there is. It is asked for to the end of that
run, taken out on purpose or not: a walk stopped and carried on with `--resume` is made with the
cards there are then. A cycle of a walk that has had no card to scan with yet is said, `Interface
not found`, and written as a `scan_failed` that names no card.

Any other word that is no UTF-8, the name of a file as a rule, is taken as it is, and printed with
the byte spelled out: `Log: wa\udcf1lk.jsonl` for a byte F1. So is one typed at a question of
`--assistant`.

What is printed can be cut short by what reads it, as in `enodia --open-networks LOG | head -1`. The
command ends there, with status 1, and says so on its error stream where it had more to do than
print, a `--csv` to write for one.

## On the walk

```bash
enodia                                    # every Wi-Fi interface, the busy channels most often, one log per outing
enodia -i wlan0 -t 10                     # one interface, every 10 s
enodia -l walk.jsonl                      # one log file of your choosing
enodia --dir ~/walks                     # one file per outing, in that directory
enodia --voice none                       # engine: auto (espeak-ng if installed) | espeak | none
enodia --lang en-GB --ssid-lang es-ES        # language of the announcements, and of the network names
enodia --say-status                       # also say "Scanning" and the time every cycle
enodia --say-status --say-signal          # ...and the signal quality, which seldom changes
enodia --say-time-every                   # the time every 5 minutes, never skipped, with or without --say-status
enodia --say-time-every 60                # ...or every minute
enodia --quiet --say-time-every           # only the time, the button's marks and the failures
enodia --quiet --no-hour                  # only the button's marks and the failures
enodia --say-names 0                      # read only the open networks' names, never the rest
enodia --button /dev/input/event7         # mark crossings with that device's button. 'list', 'off'
enodia --no-fresh                         # read the daemon's view instead of scanning
enodia -t 1                               # as many channels a scan as fit in a second (iwd -E or wpa_supplicant)
enodia --sweep all                        # every channel each scan, every 5 s, instead of a third of them
enodia --equipment "antenna on the strap" # what the walk is made with, in the log beside its cards
enodia --walker María                     # who goes out with the laptop, where several people map a town
enodia --no-log-every-scan                # log only connection changes and new networks: no use for a map
enodia --resume                           # carry on with the outing under way, if its log is under 30 minutes old
enodia --cycles 3                         # stop after 3 scans instead of running until Ctrl+C
```

A walk logged with `--no-log-every-scan` cannot be reconciled or added to a map, since the scans
are what those place. Enodia says so before the walk starts.

The first scan of a log says what the walk is made with: each Wi-Fi card as the laptop can tell
it, down to its firmware, its antennas and the daemon that scans with it. `--equipment` adds what
the laptop cannot tell, in a few words of your own: the antenna, a card at the end of a cable,
where the laptop is carried. When two walks of one street come out differently, that is where to
look first for what changed between them. [The formats](formats.md#log-format) say what is
written, and each scan says there what it asked the daemon to sweep and how long that took.

`--walker` says who goes out with the laptop, for where [several people map the same
streets](#people-who-map-a-town-together). It is in the log beside the rest, and the map that the
walk goes into has it from there, so [`--map-blame`](#following-an-answer-back-to-its-walks) and
[`--check-corners`](#a-corner-noted-late-or-early) say whose each walk is, whoever put it in. It is
said on every walk and never remembered. A laptop that goes from hand to hand would go on with the
name of the last one who had it, and nothing would show that. It is in nothing that is made to
share, whatever else is asked to be kept.

Each card goes by a name of its own there, such as `card-1c8a74f992ae`, which tells it from another
of the same model. It is worked out from the address the card was made with, which is not in the
log, with a key that the first walk makes in `$XDG_CONFIG_HOME/enodia/cards.key` and says so. Keep
that file: with another key every card goes by another name. A USB card goes by the same one on two
laptops that have the same `cards.key`.

The laptop stays awake while a walk goes on, or `--locate --watch`, and closing its lid does not
suspend it. The run says so in its `Lid:` line, or [why it cannot](setup.md#the-lid).

## Before the walk

```bash
enodia --preflight                        # check everything an outing needs and exit, the channels included
enodia --preflight --aloud                # ...and hear the voice, in each language of the walk
enodia --preflight --fix                  # ...and put right what it can, asking before each thing
```

`--fix` shows the commands for each thing and runs them if you answer `y` or `yes`. Then it makes
every check again. [What it asks about, and how long each
lasts](setup.md#having-enodia-run-the-commands). The exit status is that of the last checks, 0 to go
and 1 not to, and 2 where there is no terminal to ask on.

## Reading a log back

```bash
enodia --reconcile LOG notebook.txt                            # the report
enodia --reconcile LOG notebook.txt --pace movement            # legacy: by the networks, not on time
enodia --reconcile LOG notebook.txt --gps gps.jsonl             # place the scans by a GPS log
enodia --reconcile LOG notebook.txt --path-loss 2               # weigh the strongest sightings more
enodia --reconcile LOG notebook.txt --outing 3f9a2b10           # one walk of a file that holds several
enodia --reconcile LOG notebook.txt --scans                     # also list where every scan landed
enodia --reconcile LOG notebook.txt --csv networks.csv --geojson walk.geojson
enodia --reconcile LOG notebook.geo.txt --streets streets.jsonl                 # along the streets
enodia --reconcile LOG notebook.geo.txt --streets streets.jsonl --svg plan.svg
enodia --reconcile LOG notebook.geo.txt --streets streets.jsonl --svg plan.svg --svg-names   # and the names
enodia --open-networks LOG                                     # the unencrypted ones, strongest first
```

`--pace clock` is the default and shares each stretch out on time, as a steady walk. A wait is
therefore something the notebook has to say, by [naming the corner twice](formats.md#a-stop),
when you got there and when you went on.

`--pace movement` is legacy, the default up to Enodia 0.12.0. It reads the pace from how much the
networks in view turn over, so that a stop would stay a stop by itself. A hole in the scans, or a
cycle that only one of two cards answered, is no evidence either way to it, and is filled at the
pace of the rest of the stretch. On three real outings it placed the corners 8 to 9 m off, where
the clock was 3 to 5 m off, and [the design notes](design.md#the-clock-shares-out-a-block) say
why. Which one is better for your route is not a matter of opinion: `--check-pace` below measures
it.

`--gps GPS` places the scans by the log of a GPS that was running beside the walk, here and in
`--map-add`, as [explained below](#placing-the-scans-by-a-gps). `--pace` then says only how to
share out those the GPS could not place.

`--path-loss N` is the exponent the sightings are weighed with when an access point is placed,
`10 ** (RSSI / 10n)`. The default is 3, a street with buildings on both sides. Lower makes the
strongest sighting count for more, and at 1 it is weighing by received power. It moves the
access points and what `--check-passes` compares, and nothing about where the scans are, and
the report says which exponent was used whenever it is not the default. It has to be a number
above zero, and anything else is refused before the log is read. On the Dolores
outing, six access points of one house at known coordinates came out 28 m off on average at
3 and 22 m at 1. One house, which is why it is a flag and the default has not moved.

`--outing TOKEN` picks one walk out of a file that holds several, which is what `--log
walk.jsonl` reused every week produces. Without it the last walk in the file is read, and which
one that was is printed whenever there is a choice. TOKEN is the name the walk has in the log, or
as much of the beginning of it as no other walk in the file shares. A name has 32 digits, 8 up to
Enodia 0.16.0, and wherever Enodia tells you one it is by the first 8.

`--streets FILE` places each scan along the street's real shape instead of on the straight line
between two crossings, which is what happens without it, and the report says how many blocks
followed the drawing. `--svg FILE` draws the walk as a plan from that same geometry, with no
tiles fetched, and needs coordinates on the crossings. `--svg-names` writes each pinned
network's name beside its dot, in small type: a plan of a few hundred networks is dense and
the names overlap, but the file is vector and zooms, and a hidden network has no name to
write. The plan then carries your neighbours' network names, as the CSV and the GeoJSON
already do.

`--csv`, `--geojson` and `--svg` each add a line to the report saying where they wrote. The
report itself goes to standard output, so capturing it wants a run without them. Each file is
written whole or not at all: if the disk fills half way, the name keeps the file it had.

## Does any of it work

```bash
enodia --reconcile LOG notebook.geo.txt --check-pace            # which pace method finds the crossings again
enodia --reconcile LOG notebook.txt --check-passes              # how far apart two passes put the same networks
enodia --reconcile LOG notebook.geo.txt --check-corners         # was a corner of it noted late, or early?
enodia --check-map                                             # hold out a pass and locate it from the rest
enodia --check-map --match signal                              # the same, scored on signal as well
enodia --check-map --weigh alike                               # the same, every network counted alike
enodia --check-map --card-offset -6                            # heard as a card reading 6 dB lower would
enodia --locate LOG --gps gps.jsonl                            # a run against where a GPS was, scan by scan
enodia --locate LOG --gps gps.jsonl --tui                      # the same, gone through on the terminal
enodia --compare LOG LOG --map map.jsonl                       # two sets of equipment on one walk, set against each other
```

`--check-pace` needs coordinates on the crossings, since it measures in metres along the walk.
`--check-passes` needs none: it compares two passes over one stretch against each other.
A check of `--reconcile` is printed in place of the report of the walk, so none of the three takes
what goes with that report: `--csv`, `--geojson`, `--svg` and `--scans`. `--check-passes` is the one
of them that places the access points, and so the one that takes `--path-loss`.

`--check-map` needs a map with at least two passes in it, and holds out one outing at a time, or one
pass down one stretch when the map holds a single outing, never a single scan, since a scan's
neighbour was taken five seconds later and sees almost the same networks. A walk that the map has by
two notebooks, one for each half of it, is one outing, and so is one that [two laptops
recorded](#two-people-one-map), each with a log of its own. What is left is the map as it would be
had that one never been in it, with nothing of what it says of the others, such as where a walk with
no coordinates was. Its table has six columns: each scan alone by networks, by signal as well, by
signal with the card calibrated on the run, with the scans before it settling a tie or choosing the
path, the two ways `--sequence` names, and at a walking pace, the way `--locate --watch` runs.
`--card-offset DB` hears every held-out scan as a card reading that many dB higher, or lower when
negative, would hear it, which is what another card costs each column and what calibrating wins
back. Its row "pulled in, near a corner" is how far the answers to scans taken near a corner land
towards the middle of the block, on average, and negative past the corner, the answers that went
into the block next door counted too. Its row "within the band" is how many answers were no further
from where the scan was taken, in a straight line, than the band `--live-map` draws around them on
foot, 10 m and 15 m more for all the similarity short of a perfect match. It promises two in three
on a block the map has. One walked only once is not in the rest of the map, and its scans land on
the block next door, so a map of a single outing holds fewer. It is given only for matching by
networks weighed by rarity, the one way it was measured. [The methodology notes](methodology.md) say
what each of the three can and cannot tell you.

Those three go by your own walks. With the log of a GPS that went along there is a fourth, which
goes by where you really were: [checking a run against a GPS](#checking-a-run-against-a-gps).
`--check-corners` measures nothing of Enodia. It is about what you wrote, and
[further down](#a-corner-noted-late-or-early).

## The map, and finding yourself again

```bash
enodia --map-add LOG notebook.txt                               # add an outing to the map
enodia --map-add LOG notebook.txt --streets streets.jsonl        # along the street shapes
enodia --map-add LOG notebook.txt --replace                      # in place of what the map has of that outing
enodia --locate                                                # scan now: where am I?
enodia --locate LOG                                            # or a log's last scan, with the ones before it
enodia --locate LOG --sequence path                            # experimental: let the scans before it choose the path
enodia --locate --watch                                        # keep scanning: where am I, as it changes
enodia --locate --watch --sweep all                            # every channel each scan, every 5 s
enodia --locate --watch --travel bicycle                       # the answers keep up with a bicycle, or a car
enodia --locate --watch --travel auto                          # by whichever your speed says, on foot or not
enodia --locate --watch --tui                                  # on a map that takes the whole terminal
enodia --locate --match signal                                 # experimental: score on signal strength too
enodia --locate --weigh alike                                  # legacy: count every network the same
enodia --locate --along matches                                # legacy: the middle of what matched, not the levels
enodia --map other.jsonl --locate                               # a map somewhere else
enodia --map-merge maria.jsonl                                  # the walks of another map go into yours
enodia --map-split hers.jsonl --from María                      # and some out of it, into a map of their own
enodia --map-diff maria.jsonl                                   # what your map and another do not have alike
enodia --map-upgrade                                           # have an older map say where it came from
enodia --locate --map-blame                                    # and which walks is that answer from?
```

`--match networks` is the default and matches on which networks are in view, each weighed by how
rare it is in the map: a router heard everywhere says less than one heard on one block. `--match
signal` is experimental. It also weighs how strongly each came in, which is less portable between
radios, since two cards report different numbers for the same room. Between two days it answered
"not on the map" for 77% of the scans, where `--match networks` did for 9%, and where both
answered it was no more exact.

Neither counts what one of the two could not have heard. With a card of 2.4 GHz alone on a map made
with both bands, or the other way round, a network on a channel that one of the two did not listen
to says nothing of the place, and is left out. The map says of each of its walks what it listened
to, but for those that Enodia 0.16.0 or earlier added, until
[`--map-upgrade`](#a-map-from-before-its-walks-had-sources) finds their logs. With the third outing
of Dolores on December's map, made into one of 2.4 GHz alone, it gave a place to 99 scans of a
hundred, where counting the other band as new gave it to 78 ([the
measurement](design.md#a-channel-nobody-swept-is-not-an-absence)).

`--weigh rarity` is that weighing, and the default. `--weigh alike` is legacy: it counts every
network the same, which is what the matching did up to Enodia 0.1.9, and on three real outings it
did about as well.

An outing already in the map is not added twice, and that is asked of its scans and not of its
name, so it stays true after the notebook's first crossing is put right. `--replace` is for that
notebook: what the map has of the outing is taken out, and this goes in where it was refused. The
map says that it was put right, so that [a copy of it from before](#putting-maps-together) does not
undo it. As one goes in its corners are set against the rest of the map, and it says which look
[noted late, or early](#a-corner-noted-late-or-early), and at which [the walk was
not](#a-corner-that-the-walk-was-not-at), of this walk or of one that the map had. What goes in says
where it came from: the log, the notebook, the streets and the GPS it was placed by, each with its
SHA-256, and the pace. [What the map file is](methodology.md#what-the-map-file-is) has all of it,
`--map-blame` [goes from an answer back to it](#following-an-answer-back-to-its-walks), and a map
from before that is brought up to it [further down](#a-map-from-before-its-walks-had-sources).

`--along levels` is the default. What the map heard along the block becomes, at every point of it,
how near each network sounds there, each weighed by its rarity unless `--weigh alike`, and the
answer is the point most like what the scan hears. The stretch is still the one the matching
chose, unless it could not choose between two and the walk did not either: then it is the one of
the two the scan sounds more like, and the answer still names the other and says it is uncertain.
It compares proportions, not what the levels read, so another card lands in the same place, and it
needs no `--match signal`. As in the matching, a network the map heard on a frequency the scan did
not listen on is left out, so a card of one band is not pulled towards wherever the other band
sounds faintest, and what a network sounds like along the block is told by the walks that listened
for it, and by no others. It needs fingerprints along the block to choose from: a map whose
crossings are a few metres apart leaves it nothing to do.

`--along matches` is legacy, the way up to Enodia 0.11.1: the answer is at the middle of the
fingerprints that matched. Between two days it was 24 m off on average, where the levels were 13 m
off, and a third outing, with a GPS, was located from its own other passes 14.8 m off by the middle
and 9.2 m by the levels ([the measurement](design.md#the-third-outing-against-a-gps)).

An answer within 15 m of a mark names it, `at the corner of "Rivera y Soca"`, rather than saying
97% of the way: the error is typically about that size, and a few metres from a corner the
corner is the true answer. A mark that is not a corner of two streets, a plaza, is said as `at
"Plaza Independencia"`. Two stretches that meet at the corner the answer is at are not a doubt
about where you are, so a tie between them is not reported as one.

A fresh scan stands alone. `--locate LOG` has the scans before the last one, and when two
stretches match that scan about as well, the stretch the scans before it were on, or one next to
it, settles which: a walk does not jump a block in five seconds. They choose between two answers
and never make one up, so a scan the map does not know stays unknown however sure the scans
before it were.

A map that is not there is an error for `--locate`, not an empty map: "not on the map" is a
sentence about the street, and a path with a typo in it used to get that answer every cycle
of a `--watch`, for as long as you cared to walk. `--map-add` is what creates a map.

`--locate --watch` keeps the fresh scans coming, one every `--interval` seconds, and places each
with the ones before it the way a log's last scan is placed, so a tie is settled by the walk as
it happens. It prints one line per scan and speaks what changes: a new stretch, or the map
losing you or finding you again, is said in full, and another tenth of the way along the same
stretch is said only when the voice is free, since a percentage said late is another place. A
fresh scan of every channel takes about five seconds per card, so an interval shorter than that
is kept only where the cards sweep what fits in it, as they do by default. `--cycles N` stops it
after N scans, and Ctrl+C whenever.

Whether you are on the map at all is decided by the last scans together, since one is misleading
both ways: on the map a round of a few channels can match nothing between two that do, and a block
or two past its edge a scan now and then still matches a little. The run says where you are once the
scans of the last fifteen seconds match the map by 18% on average, one that matched nothing counting
as nought, and that the map has lost you once three in a row, over five seconds at least, have
matched nothing. Until then the last answer is held: nothing is said, and the live map goes on
showing it, in amber. The line printed for each scan still says what that scan found, and ends in
"not enough to go by" when the run does not take it. A blocked radio starts all of this again. With
`--match signal`, whose similarities are on another scale, three misses in a row lose you and any
match finds you.

By default the watch plans its scans the way the walk does (`--sweep busy`): a third of the
channels a cycle, as often as the card can take them, or as many as fit in `--interval` when it
is given, the busy ones most often and every one within fifteen seconds, under the same two
daemons, iwd started with `-E` or wpa_supplicant, which `--preflight` asks about beforehand.
Under any other daemon, and with `--sweep all`, each scan sweeps every channel, five seconds
apart unless `--interval` says otherwise. A fingerprint is everything in view at one place, so
each scan is located filled in from the scans before it on the channels it did not sweep, as
`--locate LOG` fills in a log, and `--log` records what the scan heard, as the walk's log does.
The pace below was measured on scans a second apart as well as on scans of every channel five
seconds apart. How a tie is settled and how far off an answer may be were chosen on the second
kind, and [the design notes](design.md#the-busy-channels-more-often) say how they do on the first.

Each answer's place along its stretch is kept to a walking pace: a scan that lands thirty metres
from the last one moves the answer part of the way, and a run of them take it all the way, which
is the difference between one noisy scan and having turned round. The stretch is still the one the
scans chose, and only the place along it is kept. It is above all steadier. On a real walk with a
scan a second the dot strayed from the walker's own step by less than half of what it does with
`--no-walking-pace`, which takes each scan's place as it comes, and the answers were half a metre
nearer. `--check-map` measures both on your own map, in its last column.

That is `--travel foot`, the default, and on foot there is nothing to say. On a bicycle or in a car
there is: `--travel bicycle` or `--travel car`. The pace of a walk does not keep up with them. Rides
were made out of the scans of two real outings, and each located from the map of the other. In a car
going at over 27 km/h, a walk's pace left half of the answers more than 37 m behind on one and 26 m
on the other, and a car's left them 25 m and 15 m behind. On average they were 31.3 and 22.2 m off,
and 24.7 and 18.6 m with `--travel car`. On a bicycle they were 24.6 and 16.4 m off, and 21.5 and
15.6 m with `--travel bicycle`.

How far off an answer may be goes by it too, since a car is further on than a walker by the time its
scan has been matched. Forgetting `--travel car` after getting off costs little, some half a metre
at the most, and forgetting it in the car costs all of the above. The rides had speeds that were
made up, and no car's body around the laptop, so a real one may do worse: [a bicycle and a car have
a pace of their own](design.md#a-bicycle-and-a-car-have-a-pace-of-their-own).

With `--travel auto` you need not say it. The run works out which of the three it is by how fast its
own answers move, on average over 45 seconds: a bicycle from 13 km/h on, and a car from 22. It
starts on foot, says `You seem to be going by car` when that changes, and the live map and the
terminal have it too. On the same rides its answers were at most half a metre further off, on
average, than when it is told. It took from 21 to 53 seconds to notice that somebody had got in, and
from two to three minutes to notice that they had got out: it goes by the fastest of the last three
minutes, since a car that waits at a light is a car still. Now and then it takes a bicycle for a
car, which costs next to nothing. The GPS of `--gps` has no part in it, as in nothing else that is
answered, and the report says how you were taken to be going and for how many of the scans. It takes
a map with coordinates.

`--max-speed` is the most your speed is taken for, where the one of `--travel` is not yours: 2.5 m/s
on foot, 8 on a bicycle and 17 in a car. The speed the live map gives never says more than that.
It is a finite number above nought, here and with `--geocode`, and anything else is refused.
With `--travel auto` there is no one speed to say it of, and the two are refused together.
`--no-walking-pace` is as near as `--travel car` in a car, and jumps nearly half as much again from
one scan to the next. A map built on foot and used from a bicycle matches a little worse whatever
the pace, since a scan of every channel takes about five seconds and a bicycle covers a quarter of a
block in that time.

With `--match signal` the run also calibrates the card against the map. Two cards hear the same
network several dB apart, and comparing levels takes that for a poorer match. So wherever
matching on the networks alone is sure of the place, the levels this card heard are set against
the ones the map kept there, and once there are thirty such pairs, about half a minute of walk,
their median corrects every level before it is compared. It is said once: `Calibrated against
the map: this card reads 6 dB below the map's card, and is corrected for that`. It is learned
afresh every run and never kept, since the difference is against the card that built this map,
and a difference past 20 dB is not a card reading differently: it is reported and not corrected.
`--match networks` compares no levels and has nothing to calibrate, and what `--log` records is
what the card heard, uncorrected.

```bash
enodia --locate --watch --log watch.jsonl
enodia --locate watch.jsonl --map other.jsonl
```

With `--log FILE` it also records what it scanned, one scan record per cycle in the walk's own
format, so the run can be located again later with `--locate FILE`, against another map or with
other flags, or [set against a GPS](#checking-a-run-against-a-gps) that went along, which `--gps`
also does as the run goes. Its first scan says what it was made with, as a walk's does, and
`--equipment` adds to it what the laptop cannot tell. It says how the run went about its answers
as well, which is the map it had and the options on this page that decide what is made of a
scan, and after each scan the log has what the run said of it: what the scan matched, and where
the run had you. So where a run had you is in its log, beside what it heard, and not only in
whoever was looking at the screen. `--locate FILE` works the answers out again by the options it is
given, and with `--as-recorded` it [takes the ones that the log has](#a-run-as-its-log-has-it).
[The formats](formats.md#log-format) have both. Without `--log` nothing is written, and `--dir` is
refused: a run that only locates is not an outing, and does not belong among them.

```bash
enodia --locate --watch --live-map live.html --streets streets.jsonl
```

`--live-map FILE` draws the same run: every cycle it writes a page with the map's own fingerprints
as violet dots, where you are as a large one with your last few answers fading behind it, and the
line the terminal printed on top. Open it once in a browser and leave it open, since the page
reloads itself every interval. An answer in doubt is drawn in amber: one the scans could not settle,
or one held over scans that match nothing. When the map loses you the last place it knew stays,
greyed, and the panel says how old it is. Around where you are, the page shades every mapped street
within the distance the answer may be off by, two times in three: 10 m on foot, 15 m on a bicycle
and 20 m in a car, and 15 m more for all the similarity it lacks. While an answer is held it grows
by the second, as you go on meanwhile. An answer the scans could not settle marks the other stretch
it could be on with a hollow dot. The band is not drawn under `--match signal` or `--weigh alike`,
where that distance was never measured. `--streets` adds the streets, and whatever `--surroundings`
brought: the water, the parks and squares and every named street. It needs a map whose fingerprints
carry coordinates, which is one built from a notebook that `--geocode` has been through. A
`--streets` file that is not there is an error, as a missing map is, and not a page quietly drawn
with no streets. The mouse wheel zooms where the pointer is, a drag moves the view, and the buttons
zoom in, out, back to the whole map, or follow you: zoomed in, each reload keeps you in the middle
until you drag the map away. The keys `+`, `-`, `0` and `f` do the same. The page is light or dark
as the system is. The Dark or Light button, or the key `t`, turns it to the other and keeps it
there. The zoom and the theme are kept in the page's address,
`live.html#view=x,y,width&follow&theme=dark`, which is how they last from one reload to the next. A
copy is kept in the browser tab as well, so that a button pressed in the instant a reload sets out
is not lost with it. The buttons and the keys answer from the moment the page appears, even while it
is still reading the map.

A panel at the top left says what the run is doing: how long ago the page was written, the scan by
its cycle number with how many networks it heard and how many of them the map knows, and how many of
the channels it swept itself when the scans before it filled in the rest, how many scans in a row
have matched nothing while an answer is held over them, how well the last seconds match the map when
that is too little for an answer, how old the grey dot is, how sure the answer is and what settled a
tie, in the words `--locate` prints, how far off it may be, how you are taken to be going and how
fast once two answers have measured it, what the run has learned about the card under `--match
signal`, how far off it was by the GPS with [`--gps`](#checking-a-run-against-a-gps), and the log it
is recording to. A page that has stopped changing looks just like a live one, so when no new page
has come for three intervals, and never less than half a minute, the first line turns amber and asks
whether Enodia is still running. When the radio is blocked the page is still written, with the last
place greyed and the panel saying since when.

```bash
enodia --locate --watch --tui --streets streets.jsonl
```

`--tui` needs no browser. It has the map on the whole terminal instead of a line for each scan, with
the panel beside it and every scan before this one to go back to: [following a run on the
terminal](#following-a-run-on-the-terminal). The two can be on at once.

`--sequence tie` is that, and the default. `--sequence path` is experimental. It asks the scans
before it every time, not only on a tie: it chooses the likeliest path through all of them, staying
on a stretch for nothing, stepping onto one that shares a mark for a little, jumping anywhere else
for a lot, and the answer is where that path ends. It can overrule the last scan, in both
directions, and the price of a jump is a number no walk has measured yet. It has done about the
same: with each of three real outings located from the other two, it put 3,237 of 4,808 scans on
the right stretch, and `--sequence tie` put 3,232. On the one walk made with it, it came onto a new
block two scans late once in eighteen turns and was never right where the default was wrong.

## Following an answer back to its walks

```bash
enodia --map-blame                                    # which walks is the map made of, and what rests on one alone?
enodia --map-blame solari                             # who has been down that street, when, and on which lines?
enodia --map-blame puig solari --scans                # the blocks that meet at that corner, scan by scan
enodia --locate --map-blame                           # scan now: where am I, and what says so?
enodia --locate watch.jsonl --at 17:42 --map-blame    # and what said so in that run, at 17:42?
```

A map answers with a place, and what put that place there is some lines of a log, between two lines
of a notebook, from a day that somebody walked down that street. `--map-blame` goes back to them. It
changes nothing, neither in the map nor in the answer.

By itself it says what the map is made of. Each outing comes with who walked it, where
[`--walker`](#on-the-walk) said so, and who it is from, its files, how it was placed and what it was
recorded with, and of one whose notebook has no coordinates how many of its stretches are [where
others have the corners](#two-people-one-map). After them come the stretches, those that the fewest
outings have been down first, and of those the ones where that was longest ago. The top of that list
is where walking again would do the map the most good. An outing is a whole walk, and a pass is one
time that it went down a stretch. These are the maps of the three walks of Dolores put in one file:

```text
map.jsonl: 4808 fingerprints, 126 passes over 41 stretches, 3 outings.
  outing-ae6c33f3ab5f, 2026-09-22 19:04:34 to 19:47:47
    518 fingerprints, 38 passes over 31 stretches
    log       dolores-outing.jsonl
    notebook  dolores-notebook.txt
    dataset   dolores-20260922-01 1.0.3: log, notebook and streets, in samples/dolores
    placed by movement, along the streets of dolores-streets.jsonl
...
Its stretches, the ones that the fewest outings have been down first, and of those the
ones where that was longest ago:
  outings  passes  scans  last walked  stretch
        1       1     37  2026-12-23   Río Negro, José Joaquín Barrenechea to Santiago Gadea
        1       1     44  2026-12-23   José Joaquín Barrenechea, Carlos María Solari to Río Negro
...
        3       6    223  2026-12-23   Grito de Asencio, Carlos María Solari to Río Negro
```

`dataset` is there where a walk has been [packaged](datasets.md). It says which dataset has its
files, in which version, and which of them. The map does not say so itself, and nothing is written
in it: each file is known by its SHA-256, which the map and the manifest of the dataset both have.
So it is right of a map made before there was any dataset. [The guide to
datasets](datasets.md#from-a-map-to-its-datasets) has what it says where there are several versions,
and where the last one has the notebook put right and the map does not.

With words it is about a street: every pass down each of its blocks, in the order that somebody
going down it comes to them. A word has to begin one of the words of the name, whatever its case and
its accents, so Carlos María Solari is `solari` and `maria sol` as well. Where no street is called
that it is the blocks that have those words between the names of their two ends, which for the two
streets of a corner are the ones that meet there:

```text
Carlos María Solari, Carlos P. Puig to Grito de Asencio, 107 m:
  outing               when                             from                       scans  log        notebook
  outing-ae6c33f3ab5f  2026-09-22 19:20:01 to 19:21:01  Carlos P. Puig                13  347-368    15-16
  outing-b09716b3fb44  2026-12-03 21:09:17 to 21:10:26  Carlos P. Puig                70  1199-1293  15-16
  outing-1a011ea7b86a  2026-12-23 02:16:35 to 02:17:09  Carlos P. Puig                39  1012-1060  21-22
...
```

`from` is the end it went down it from. The last two columns are lines of its log and of its
notebook, counted from one as an editor counts them, so that last pass is
`sed -n 1012,1060p dolores-gps-outing.jsonl`, and lines 21 and 22 of the notebook are the two
corners that it was between, with their times. With `--scans` every scan of each pass is under it,
with its own line, how far along the block it was put, and how many networks it has. A walk that
sweeps some channels at a time is filled in with what the scans before it heard on the others, and
those are counted apart, with the lines that they were heard on.

A block goes by the names that the map has for its corners, and [another notebook can have
others](#two-people-one-map). Then it says so under the passes, since those are what is on its
lines. Here one of two notebooks has the street as Solari:

```text
Carlos P. Puig, Carlos María Solari to Río Negro, 107 m:
  outing               when                             from                       scans  log        notebook
  outing-ae6c33f3ab5f  2026-09-22 19:42:12 to 19:43:12  Carlos María Solari           13  754-772    35-36
  outing-b09716b3fb44  2026-12-03 21:31:25 to 21:32:31  Carlos María Solari           67  2772-2850  35-36
  Carlos P. Puig, Carlos María Solari to Río Negro is Carlos P. Puig, Solari to Río Negro
  in the notebook of outing-b09716b3fb44.
```

A walk that two laptops recorded is one outing. Each of its logs has a row of its own, with its own
lines, and the block was walked once.

With `--locate` it is about the answer, which is given as it is without it and then taken apart.
Some of what it says is left out here:

```text
Scan 384 of dolores-gps-outing.jsonl, 2026-12-23 02:12:21, on its line 607:
You are between "Río Negro y José Bonifacio Redruello" and "Río Negro y José Pedro Varela", 20% of the way
...
The passes most like the scan, down that stretch:
  alike  best  outing               when                             from                      scans  log        notebook
    39%   70%  outing-b09716b3fb44  2026-12-03 21:14:44 to 21:14:58  José Pedro Varela            16  1652-1674  19-20
    20%   23%  outing-ae6c33f3ab5f  2026-09-22 19:25:06 to 19:25:21  José Pedro Varela             4  464-470    19-20
    19%   24%  outing-ae6c33f3ab5f  2026-09-22 19:35:08 to 19:35:23  José Bonifacio Redruello      4  633-638    28-29
...
How far along it is comes 88% from outing-b09716b3fb44 and 12% from outing-ae6c33f3ab5f,
by the levels they heard there.
Without outing-b09716b3fb44 it would be at the corner of "Río Negro y José Bonifacio
Redruello", 20 m away.
Without outing-ae6c33f3ab5f it would be the same.
The pace of the run then moved the answer 4 m.
...
```

Those passes are what the block was chosen by, each by the few seconds of it that sounded the most
like the scan, and the ones that sounded like it down other blocks are listed after them. How far
along the block it is was decided apart, by `--along`, and so is said apart. What the answer would
be without each outing is asked of the map again as it would be had that one never been in it, since
where two outings say the same thing either of them can go, however much of the answer it has. Where
more than five have a part in it the five with the most are named and the others counted together,
and it is those five and the ones whose passes are listed that are taken out. It goes by the
`--match`, `--weigh`, `--along` and `--sequence` that the answer goes by. When nothing is enough
like the scan to answer with, it says what came nearest.

`--locate LOG` is about the last scan of the log. `--at` is about any other: it gives the answer that
the run had after that one, by its number, which is the one that `--tui` shows, or by the time,
`HH:MM` or `HH:MM:SS`, which is the last scan that had been taken by then. The log is gone through up
to there as `--locate --watch` does it, so the answer is kept to a pace, by `--travel`, and held
over scans that match nothing, and if the walk is in the map it is left out of it, with whatever
another laptop recorded beside it. Without `--at` it is not, and `--map-blame` says so, since a walk
that is in the map finds itself. `--at` works without
`--map-blame` too. With `--gps` it says how far from the answer the GPS was, and with `--tui` the run
opens at that scan. An answer that was being held is taken apart as the scan that gave it left it,
and that scan is named. That answer is worked out again, by the options given here. The one that the
run itself gave, on the street, is [the one its log has](#a-run-as-its-log-has-it), which
`--as-recorded` gives.

The logs and the notebooks are looked for in the folder where the walks are logged, which `--dir`
changes, beside the map and in the folder you are in, by what is in them and not by what they are
called. Where none of them is the one, it is looked for in the datasets that there are in those
folders, in their `datasets/` and in their `samples/`, and in the ones beside a folder that is a
dataset itself. One that is not there either, or that has changed since, is said to be, and then the
lines are given only of what is still in it as it was. Everything else is in the map. In one from
before its walks said where they came from that is only who and when, and
[`--map-upgrade`](#a-map-from-before-its-walks-had-sources) finds out the rest.

It does not say whether a pass is where it was walked. A corner noted half a minute late puts the
scans on either side of it in the wrong place, and which corner that was is another question, the
one that comes next.

## A corner noted late, or early

```bash
enodia --reconcile LOG notebook.geo.txt --check-corners                  # was a corner of it noted late, or early?
enodia --reconcile LOG notebook.geo.txt --check-corners --out right.txt  # and write it with that put right
enodia --map-add LOG right.txt --replace                                 # the walk goes in the map again, by that one
enodia --check-corners                                                   # and in every walk of the map?
```

The scans between two corners are placed by when the notebook says that you passed each. A corner
noted half a minute late has some forty metres of the next block on the one before it, and that is
where the map tells whoever walks there next that they are. Nothing in the notebook shows it.
`--check-corners` says which corners look noted at another time than they were passed, and when each
would have been.

This is the December walk of Dolores with one of its corners noted 27 seconds late, and the other
two walks in the map. It takes two or three seconds:

```text
1 of the 39 corners of notebook.txt looks noted at the wrong time:

  line 10, 21:04:20, Treinta y Tres Orientales, José Bonifacio Redruello
    Noted 28 s late, give or take 5: 21:03:52 would fit. The block before it took 95 s
    and the one after it 40, which at the pace of the walk are 66 and 64. What the
    others heard has it from 21:03:49 to 21:03:53.

By the pace of the walk, which is 1.5 m/s and from block to block keeps within 7% of
what it is around it, and at 39 of them by what 2 other outings of map.jsonl heard. One
that is 21 s off nearly always shows. Half of them were noted within 3 s of when they
were passed. What others heard has the walk at 39 of them when its notebook does.

--out FILE writes a copy of the notebook with that put right.
```

It goes by two things. One is your pace: a corner noted late has the block before it taking longer
than your blocks do and the one after it less, by as many seconds. The other is what the other walks
of the map heard down those two blocks, which tells by what you were hearing when you were at the
corner. The map is your own, or the one `--map` names. Without one, and where nobody else has been,
it goes by the pace alone, and says so.

**A wait is not a late corner.** Neither is a hurry, nor getting on a bus. A wait makes a block take
longer as well, and a hurry makes it take less, so what gives a corner away is a long block beside
one that is as much too short, in a walk that goes at one pace before them and after them. Of 774
waits that nobody had written down, from 20 seconds to three minutes long, on those three walks,
none had a corner named. Of 126 blocks gone down in half of their time 2 had, or 3 by the pace
alone, and of as many where the walk went on at twice its pace from there, 1 or none. If you
remember that you stood there, it was a wait whatever this says of it, and
[the corner goes on two lines](formats.md#a-stop).

**How far off it has to be.** The end of the report says it of your walk. On those three, one
corner at a time was noted late or early, every one of them, and this is how many were named:

| noted off by | 10 s | 15 s | 20 s | 30 s |
|---|---:|---:|---:|---:|
| with the other two walks in the map | 101 of 258 | 206 of 258 | 228 of 256 | 189 of 198 |
| by the pace alone | 13 of 258 | 115 of 258 | 214 of 256 | 183 of 198 |

The time it gave for them was some 2 seconds off at the median, and as they had been noted none was
named ([the measurement](../samples/dolores_gps/dolores-gps-corners.txt)). Those were two outings at a
walk and one at some 10 km/h, down blocks of a hundred metres.

**Several at once** do not hide each other, nor do two in a row. With one corner in every seven
noted 20 to 35 seconds off, 166 of 170 were named with the other walks in the map and 167 by the
pace alone, and none that was right. With three waits on the same walk that nobody had written down
they were 139, and by the pace alone 127, along with 13 that were right. So where it names several
by the pace alone, and you know that you waited here and there, look at each before you go by it.

**What it cannot tell.**

- By the pace alone, two things have the very blocks of a late corner, and the report says so when it
  names one by that. One is a wait at the corner before that you made up for on the block after: of
  117 like that, with 20 seconds of wait, 102 were named. The other is coordinates that are off along
  the street: with 30 m of it, 51 of 123. With the other walks in the map they were 8 and 6.
- The first corner and the last have a block on one side only, and so has each of the two lines of a
  stop. By the pace alone nothing is told of them. The other walks do tell of one that was noted
  before you got there, or after you had gone on. The other way round you waited at it, for all that
  anybody can tell.
- Nothing is told of a corner beside a block that you waited on, which may have been waited on for
  that much longer. Nor of five or more in a row that are off by the same, since the blocks between
  them take what they should.
- It takes six blocks with coordinates on both of their corners to know your pace, which `--geocode`
  and `--geotag` put there. With fewer it says that there is no telling.
- A pace that changes a lot from one block to the next hides all but the largest, and the report
  says so.
- With every corner noted as late as the next, no block is any longer than it should be. The other
  walks do tell that, and from 15 seconds on it says that the whole of the notebook is off. A watch
  that is not with the clock of the laptop does it, and so does a name left out near the beginning,
  with each one after it at the time of the one before. And so do times without their seconds, which
  are half a minute early on the whole.

**Putting it right.** `--out` writes the notebook under another name, and never over a file that is
there. Each corner that looks off has the time that would fit, with the one it was noted at in a
comment beside it, and every other line is as it was. One that took its time from a button mark has
the time in place of the mark, and the rest keep theirs. Read it before you go by it: it is what
fits, and you were there. Then `--map-add` with `--replace` takes out what the map has of that walk
and puts it in by the new notebook. Where all of a notebook is off alike nothing is written. It may
be the watch, or a name that was left out, and which of the two is for you to say.

`--map-add` asks this of every walk as it goes in, and [`--map-merge`](#putting-maps-together) of
every one that it brings. Where nothing looks off that is one sentence. A walk placed by a GPS
(`--gps`) is not asked, since it does not matter to it when a corner was noted, and `--gps` does not
go with `--check-corners` either: `--notebook-from-gps` writes a notebook that nobody had to note.
Nor do `--csv`, `--geojson`, `--svg`, `--scans`, `--pace` and `--path-loss`, which are of the
networks and of where each scan was.

By itself, `--check-corners` goes through the map, each walk by the notebook that placed it. The map
says which that is, and it is looked for by its SHA-256 where the walks are logged, in the folder of
the map and in the one you are in, or where `--dir` says, and then in [the datasets of
those](datasets.md#from-a-map-to-its-datasets). A walk that somebody gave you has its files with
them, one whose notebook has been changed since has it no longer, and one in a map from Enodia
0.16.0 or earlier says nothing of it until
[`--map-upgrade`](#a-map-from-before-its-walks-had-sources) finds it out. Those are asked by the
corners as the map has them, which [can be worked back from where the scans
are](#comparing-two-maps), and the report says so and why. All that is missing then is which line of
the notebook each corner is on. One that the map has part by one notebook and part by another, which
[putting maps together](#putting-maps-together) can leave, is asked of each of the two, and only of
the corners that the map goes by.

[The design notes](design.md#a-corner-noted-late-is-told-by-its-two-blocks) have what was tried and
how it decides.

## A corner that the walk was not at

```bash
enodia --reconcile LOG notebook.geo.txt --check-corners   # was the walk at each corner of it?
enodia --map-add LOG notebook.geo.txt                     # a walk is asked as it goes in, and so are those of the map
enodia --check-corners                                    # and every walk of the map, by all the others
```

Somebody goes down one street and notes the next one, which goes the same way a block over and
crosses the very same streets. Or notes one corner for another, or has where one is from somebody
who had it wrong. A block of the one street takes what a block of the other does, so the pace of the
walk has nothing to say of it. And from then on the map has a street where what is heard is what is
heard on another.

What the other walks heard does tell, and the same command says it. This is the December walk of
Dolores with five corners of Treinta y Tres Orientales noted as those of Juan Zorrilla de San
Martín, and the other two walks in the map:

```text
5 of the 39 corners of notebook.txt look noted in the wrong place:

  line 7, 21:00:20, Juan Zorrilla de San Martín y Grito de Asencio
    The walk was 92 m from there, at Treinta y Tres Orientales, Grito de Asencio.

  line 8, 21:01:40, Juan Zorrilla de San Martín y Carlos P. Puig
    The walk was 101 m from there, at Treinta y Tres Orientales, Carlos P. Puig.
...
What the walk heard around each of them is what 2 other outings of map.jsonl heard where
this has it, and nothing like what others heard at the corner. The name of another
corner does that, and so do coordinates that are of somewhere else.
```

What the walk heard from some 25 m before each corner to 25 m after it is put where the rest of the
map has the same, as `--locate` puts a scan. The walk was somewhere else if that comes out 50 m from
the corner or more and is little like what others heard at it. On the three walks of Dolores, each
with the other two in the map, this is how many were named ([the
measurement](../samples/dolores_gps/dolores-gps-places.txt)):

| noted wrong | named | right ones named |
|---|---:|---:|
| none of them | | 0 of 129 |
| a stretch of a street, as the street beside it | 187 of 194 | 0 |
| one corner in six, as the nearest one with a street in common | 115 of 119 | 0 |
| one in six, as the furthest one of the walk | 115 of 129 | 0 |

Those were 43 stretches, and each had some of its corners named. Of the single corners, one half had
the name of the other and the rest its coordinates alone.

**It takes somebody else who was there.** Of a corner that no other walk was near nothing is said,
and the end of the report says how many those are. Somebody who went along does not count: what they
heard was placed by the same notes, or by ones made at the same corners. Somebody who was out at the
same hour down other streets does.

**With one other walk it is one word against another.** What this walk heard here is what that one
heard there, so one of the two notebooks has it wrong, and nothing says which. The report then says
that they look noted in the wrong place, *or else* those of the other walk are. One more walk down
either street settles it.

**The one that is wrong may have been in the map for a year.** Nothing shows it until somebody else
goes down there, and then it is not the walk that just came that is to be put right. So as a walk
goes in, those of the map are asked again by what it heard, and what there is to say of them comes
after. This is the third walk of Dolores going into a map that has the second one with that street
wrong:

```text
None of the 51 corners of dolores-gps-notebook.txt looks noted at the wrong time or in
the wrong place, and half of them were noted within 2 s of when they were passed.

With what this walk heard there is something to say of another that town.jsonl has:

2026-12-03T20:54:38-03:00/outing-b09716b3fb44, given by Ana
  5 of the 39 corners of its notebook look noted in the wrong place:
...
With that put right in the notebook, --map-add LOG NOTEBOOK --replace puts the walk in the
map by it.
```

Each of the 43 stretches was found that way, as another walk came in that had it right, and the walk
named was the one that had it wrong. That was with all three in the map. With only the two in it,
which was done with half of the stretches, it said each time that it was one of them.

**All of a notebook may be off**, and then it says that of the whole of it:

- **By a watch that is some minutes off**, each corner is where the walk was some blocks before or
  after. It says by how many seconds, up to a quarter of an hour. From a minute and a half to
  thirteen, on those three walks, it was right to within 8 s.
- **By the notebook of another walk**, most of its corners are somewhere else, and it says that it
  looks like one.
- **By a hand that notes each corner some way before it, or after**, none of them stands out. So
  there is a number for all of them: half were noted within so many seconds of when they were
  passed. It was 2 s on the two of those walks whose corners were marked with a button, and 1 s on
  the third, whose notebook came from its GPS. From 6.5 s on it says that the notebook is off by
  that much, and how many metres of walk that is. With half of the corners noted 12 s off or more it
  said from 8 to 14 s.

A walk like the first two of those has no say of the others, neither as it goes in nor of the ones
that come later, since nothing that it heard is where its notebook has it. To know which one that is
takes a third walk, and three or four of the same blocks are enough. With one other in the map it is
one of the two, and it says that.

With more of them it is told by what each says of each other, and it is the fewest that have to be
off for all of that. So walks count one by one. If somebody whose watch is off has been down some
streets three times, the first two who go down there after them with a good one are told that it is
theirs. When several people go out to map, the time to look at that is the first walk of each.

**What to put in its place is for whoever walked to say.** `--out` puts times right, and no names.
Put the corner right in the notebook by hand, and `--map-add LOG NOTEBOOK --replace` takes the walk
out of the map and puts it in as it says now.

[The design notes](design.md#a-corner-in-the-wrong-place-is-told-by-what-is-heard-there) have how it
decides, and who has a say.

## A map from before its walks had sources

```bash
enodia --map-upgrade                                    # the files are with the walks, by the map or here
enodia --map-upgrade walks/ corners.txt streets.jsonl   # they are in that folder, and those two
enodia --map other.jsonl --map-upgrade walks/           # a map somewhere else
```

What Enodia 0.16.0 or earlier added to a map says where each scan was and nothing of how that was
worked out. `--map-upgrade` finds out, for each walk that does not say, which log it is from, with
which notebook it was placed, along which streets, with which GPS and by which pace, and writes it
in the map. There is nothing to remember and nothing to tell it. It places the walk again with every
notebook it finds that has those corners, each way there is, until every scan comes out where the
map has it and with what the map has it hearing. That is how it was placed.

These are the three walks of Dolores, from before they said, in one map, and the files of two of
them. It takes some four seconds:

```text
3 walks in map.jsonl did not say where they came from:
  2026-09-22T19:04:34-03:00/outing-ae6c33f3ab5f, 518 fingerprints
    from dolores-outing.jsonl and dolores-notebook.txt, by movement, along the streets of
    dolores-streets.jsonl
  2026-12-03T20:54:38-03:00/outing-b09716b3fb44, 2507 fingerprints
    from dolores-busy-outing.jsonl and dolores-busy-notebook.txt, by movement, along the
    streets of dolores-streets.jsonl
  2026-12-23T02:06:04-03:00/outing-1a011ea7b86a, 1783 fingerprints
    no log here has it, so it stays as it was
Each fingerprint is where it was.
```

No fingerprint is moved by it, whatever it finds, and the file is read back and set against the one
from before before it takes its place. So it can be run as often as you like, and with more files
each time: what the map says already is left alone, and what it could not find out is looked for
again. Of each walk it says one of these:

- **From which files, and how.** The map then says all that one made today does, to the last byte.
  Each fingerprint has the scan of the log it came from, and what it listened on.
- **From which log, and that how it was placed is not known.** The scans are in that log, and no
  notebook there gives those places. Most likely it was put right after the walk had gone in, and the
  one that gave them is gone. Each fingerprint has its scan all the same.
- **That several logs have each of its scans, and do not say the same of them.** By one of them
  another card recorded the walk than by the rest, or a scan listened on other channels, and only
  one can be what happened. The walk stays as it was. The logs are named, with what each says
  recorded it, and whoever knows which it was says so by naming that one beside the folder that has
  the rest, as in `--map-upgrade walks/tuesday.jsonl walks/`. A copy of a log that says the same as
  it, or less, is not one of these.
- **That a log has the walk, but not each scan as it is in the map.** Some of the scans are missing
  from it, or somebody changed what they heard, there or in the map, or the map says already that
  something else recorded them. The walk stays as it was.
- **That no log here has it.** It stays as it was too, and finds you as well as it did.

Without a PATH it looks where the walks are logged, which `--dir` changes, in the folder of the map
and in the one you are in, and says so when it did not find everything. A folder is not looked in
past its own files, and of those it takes the logs, the streets and the GPS logs by what is in them
and not by their names, and any `.txt` for a notebook. A file you name can be called anything.

How Enodia places a walk has changed over time. The three walks of Dolores were put on a map by
every version published, each way it had, and what 0.7.0 or a later one made was found out exactly,
all of it. What 0.1.4 or an earlier one placed along streets may come out as the second of those,
since a street was followed otherwise at the time, and so may what 0.6.1 or an earlier one placed by
movement out of a log that a later one wrote.

## Putting maps together

```bash
enodia --map-merge maria.jsonl                              # the walks of that map go into yours
enodia --map-merge maria.jsonl --from María                 # and yours says who they are from
enodia --map-merge maria.jsonl --replace                    # one that both have, as that one has it
enodia --map all.jsonl --map-merge mine.jsonl maria.jsonl   # both into another, which it makes
```

Two maps of one town are worth more as one. Scans of the third outing of Dolores were located 17.5 m
off at the median by the map of the first outing, and 14.1 m with the second in it as well.

A map is lines, and `cat` puts two of them together too, which is right for as long as no walk is in
both. One that is goes in twice, and as a rule in two ways, since it is in both because somebody put
a corner of its notebook right in the meantime. With the second outing of Dolores twice in a map,
once with a corner forty seconds late, the answers in doubt on those streets went from 31 to 68 of
122. `--map-merge` has each scan of each walk in the map once.

Here somebody has the first two outings of Dolores, and had put a corner of the second one right.
María has that second one from before that, and the third. It takes some six seconds, one to put
them together and the rest to go through the corners:

```text
maria.jsonl put in mine.jsonl:
  1 walk added, 1783 fingerprints, from María. It went down 41 stretches, 31 of which the
  map had, and heard 639 access points on those, 569 of which had been heard there before.
  outing-b09716b3fb44 of 2026-12-03 was there already, and the two have 140 of its 2507
  scans in two places, 29 m apart at the median. They stay where the map has them: those
  were put in the place of the ones of maria.jsonl.
  The map has 3 walks and 4808 fingerprints now.

outing-b09716b3fb44: the one corner that the map and maria.jsonl do not have alike fits
the pace of the walk and what 2 other walks heard as the map has it now.

2026-12-23T02:06:04-03:00/outing-1a011ea7b86a, given by María
  None of the 51 corners of its notebook looks noted at the wrong time or in the wrong
  place, and half of them were noted within 2 s of when they were passed.
```

**Where both have a walk, and not the same way**, each scan of it goes where the better of the two
has it. A walk is known by the name that it gave itself when it was recorded, whatever its files are
called and whoever has them, and a scan of it by when it was and by its number in the log, since two
of them can be of one second. The better one is, in this order:

1. the one that was put in the place of another with `--replace`, or that was more times;
2. the one placed by a GPS;
3. the one with coordinates for more of its scans, as when one was made before `--geocode` went
   through its notebook and the other after;
4. the one that says how it was placed, which a map from Enodia 0.16.0 or earlier does not;
5. the one placed by the clock, then along the streets, then by a later Enodia.

Where none of that tells them apart, nothing says which is right, and the report says so and what
to do about it. One of the two goes in until somebody does, and it is the same one for everybody.
[`--map-diff`](#comparing-two-maps) says beforehand which corners the two notebooks do not have
alike, and as a rule which of the two is right.

**What was decided is then set against what was heard.** That list goes by what the maps say of how
each came to be, so that everybody ends with the same map, and the one that it takes can be the one
that is wrong. So once the map is written, the corners that the two do not have alike are set
against the pace of the walk and what the other walks heard. It says how many fit as the map has
them now, and of the ones that fit as the other had them, how to have them so. Then each walk that
the map got is asked which of its corners look [noted at another
time](#a-corner-noted-late-or-early) and at which [it was not](#a-corner-that-the-walk-was-not-at),
and so are the ones that the map had which those are against. It takes none of the files of whoever
sent them, and some seconds for each walk that is new. The map is there by then, so Ctrl+C leaves
out what was still to be said and nothing else.

**It does not matter which goes first**, how many go at a time, or who does it: with the same walks
it is the same file, to the last byte. A map that is put in again changes nothing. So two people can
each go on with a map of their own, and send it to the other whenever they like. Nothing in the map
says which was put into which. It says what its walks are, and where each of them came from.

**Of several at a time** each is told by itself, and by the map that all of them make. Where the
scans of a walk are as one that went in after it has them, that one is named. Each other way that
there was of a walk is set against what was heard once, however many of them have it so, and what is
said of that is the same in whatever order they were given.

**A walk can end up by two notebooks**, where the better of them begins at a later corner than the
other, or ends at an earlier one: each scan is by the better one that has a place for it. It is one
walk all the same, to `--check-map` as to the rest, and one time down a block is one where some of
its scans are by each. `--map-blame` names the two notebooks, and with the name of a street it has
what is by each of them on a row of its own, with the lines of that notebook.

**What was put right stays so.** The map says of a walk what it was put in the place of, how many
times that was done, and which scans had a place before and have none now. A copy from before that,
however old, puts none of them back, and the report says how many were left out. `--map-blame` says
of a walk that it was put right.

**`--replace`** has each walk that both have as the map that is put in has it, whatever the list
above says of the two, and that counts as putting it right. Of several at a time it is as the last
of them that has it, so to have it as one of them put in that one alone. A scan that had no place in
the map gets the one that it has there, and one that has no place there goes out. Coordinates that
the walk had in the map and has not there are gone with it, which the report says.

**`--from`** says who the walks that go in are from, and `--map-add` takes it too. The map keeps it,
`--map-blame` says it, and whoever is given the map from there on has it as well. It is said of what
goes in, and not of a walk that was there already or that says who it is from. To say it of one that
is there, put it in again: `--map-add LOG NOTEBOOK --from NAME --replace`. A name is taken out by
hand, from the line of the source, and out of every copy of the map: one that still has it brings it
back.

**What the two do not agree on** is told. A corner that they call otherwise is one all the same, by
where it is, and goes by one name on the map ([the next section](#two-people-one-map) has which).
Here María has two of the streets in other words:

```text
  10 corners of maria.jsonl are on the map under another name. By where they are, each is
  one corner, and goes by one of the two:
    33 Orientales, Carlos P. Puig,
      which goes by Treinta y Tres Orientales, Carlos P. Puig
...
    and 5 more
```

A corner with the name of one that the map has somewhere else is told as well, with how far that is,
and is a corner of its own. It is that of another town, or one of the two notebooks has it in the
wrong place, and what was heard there [says which](#a-corner-that-the-walk-was-not-at). And it says
when none of the access points heard on the streets that both have is in both, which makes the map
worse than it looks.

**Some maps stay two.** The access points of a walk made with [`--export-public`](#sharing-a-walk)
go by names that its key gives them, so two walks exported with two keys have none in common, and
neither has one of them with a walk as it was recorded. No scan of the one could be found by the
other: with the second outing under another key, those scans of the third were 21.7 m off instead of
14.1, and further than with the first alone. So `--map-merge` puts neither into the other, and
`--map-add` does not either. An export says which key it was, by a name that does not give it away.
One by Enodia 0.16.0 or earlier does not, and then what is said when no access point is in both is
all there is to tell by.

A log is no map, and `--map-add` is what puts one in. A map with something in it from a later Enodia
is left for that one. A walk exported twice, with `--keep-time` and without it, is two walks for all
that a map can tell. And two scans of one second in a map from Enodia 0.16.0 or earlier, which does
not number them, are told apart by what they heard, so two that heard the same are one.

[The design notes](design.md#two-maps-are-one-whoever-puts-them-together) say why it goes by these.

## Taking a map apart

```bash
enodia --map-split hers.jsonl --from María                  # the walks that are from her, in a map of their own
enodia --map-split old.jsonl --outing 2026-09 2026-10       # every walk of those two months
enodia --map-split puig.jsonl --on puig                     # what was heard down one street, out of every walk
enodia --map-split puig.jsonl --on puig --copy              # a copy of that, and the map stays as it was
```

`--map-split FILE` takes what you ask for out of the map and puts it in FILE, a map like any other.
Nothing is thrown away, and it takes no log and no notebook. Out of the map that María's walk
[went into](#putting-maps-together):

```text
Taken out of mine.jsonl and put in hers.jsonl:
  outing-1a011ea7b86a, 2026-12-23 02:06:04 to 02:34:25
    1783 fingerprints on 41 stretches, 10 of which the map has nothing on now
    given by María
  The map has 2 walks and 3025 fingerprints now. --map-merge hers.jsonl puts it back.
```

**`--map-merge` undoes it**, whichever of the two goes into the other, and makes of them the very
file that it makes of the map that there was. Each line goes to one of the two as it is, so a map
without the walk that was added to it last is, to the last byte, the file from before that. Only
what a map from Enodia 0.16.0 or earlier has of a walk that goes in part is written again, for both
parts to say that nothing is known of where it came from.

**What goes** is asked for in three ways, and with more than one of them it is what is all of it at
once:

- `--outing` takes walks, as many as you name. Each goes by how its name begins, which is the one
  that `--map-blame` says, or by how the moment that it began at does: `2026-09` is every walk of
  that September, `2026-09-22` those of one day, and `2026-09-22T19` those that began between seven
  and eight that evening. The beginning of a name has to be that of one walk alone.
- `--from` takes the walks that the map says are from somebody, which is what `--from` had it say
  when they went in.
- `--on` takes what was heard down a street, out of every walk, or between two corners. It is what
  [`--map-blame`](#following-an-answer-back-to-its-walks) shows for the same words.

**A walk can go in part**, with `--on`, as when the routers of one street are not the ones that
there were:

```text
Taken out of mine.jsonl and put in puig.jsonl:
  outing-ae6c33f3ab5f, 2026-09-22 19:39:57 to 19:43:12
    40 of its 518 fingerprints on 3 stretches, all of which the map has nothing on now
  outing-b09716b3fb44, 2026-12-03 21:29:21 to 21:32:31
    190 of its 2507 fingerprints on 3 stretches, all of which the map has nothing on now
...
  The map has 3 walks and 4467 fingerprints now. --map-merge puig.jsonl puts it back.
```

Both files say where each of those walks came from and what was put right in it, so each of the two
is as good a map as the one that they were, and can go into another.

**FILE is made for it.** One that is there is left alone, whatever is in it: `--map-merge` is what
puts a map into another. Where it is all of the map that would go, none of it does, since that is to
rename the file. With `--copy` the map stays as it is, and it can be one that you may only read.

**The routers of a street stay when it goes.** What goes is what was heard down it, and they were
heard from around the corner too. Three walks went down Carlos P. Puig and heard 200 access points
there, and the map without that street still has 179 of them. So this is no way to give a map to
somebody who is not to know where you live. [An export](#sharing-a-walk) is the one to look at for
that.

[The design notes](design.md#a-map-comes-apart-by-its-lines) say why it goes by lines.

## Comparing two maps

```bash
enodia --map-diff maria.jsonl                          # what the map and that one do not have alike
enodia --map mine.jsonl --map-diff backup.jsonl        # of any two
```

There are two maps as soon as somebody copies one: a backup, the one of the other laptop, the one
that a friend went on adding to. `diff` is no use for those. With one time of a notebook put right,
each of the two thousand lines of its walk is another line. `--map-diff` goes by walks, and scan by
scan in the ones that both have, and writes nothing. These are the two maps that
[were put together](#putting-maps-together) above, before they were. It takes some six seconds:

```text
maria.jsonl next to the map, mine.jsonl:
  1 walk is in both and not the same, 1 is only in the map and 1 is only in maria.jsonl.

Only in the map:
  outing-ae6c33f3ab5f, 2026-09-22 19:04:34 to 19:47:47, 518 fingerprints
  It went down 31 stretches, all of which maria.jsonl has, and heard 650 access points on
  those, 560 of which it has there.

Only in maria.jsonl:
  outing-1a011ea7b86a, 2026-12-23 02:06:04 to 02:34:25, 1783 fingerprints
  It went down 41 stretches, 31 of which the map has, and heard 639 access points on
  those, 569 of which it has there.

In both, and not the same:
  outing-b09716b3fb44, 2026-12-03 20:54:38 to 21:36:45
    140 of its 2507 scans are in two places, 29 m apart at the median and 64 m at the
    most.
                 the map                    maria.jsonl
      notebook   dolores-busy-notebook.txt  otherwise.txt
      put right  once                       never
    1 of the 39 corners that both have was noted at two times:
      the map   maria.jsonl  which is    corner
      21:16:09  21:16:49     40 s later  Río Negro y Santiago Gadea
    The one in the map fits the pace of the walk and what 2 other walks heard. The one in
    maria.jsonl looks 37 s late, give or take 5.
    --map-merge would have those scans where the map does: those were put in the place of
    the ones of maria.jsonl. With --replace it would have them where maria.jsonl does.

2026-12-23T02:06:04-03:00/outing-1a011ea7b86a
  None of the 51 corners of its notebook looks noted at the wrong time or in the wrong
  place, and half of them were noted within 2 s of when they were passed.
```

**The notebooks are read out of the maps.** No map has the notebook that a walk was placed by, and
neither of the two has to be at hand. But where each scan is was worked out from when the corners
around it were noted, and that can be worked back. Out of maps of the three outings of Dolores came
all of the 129 corners of their notebooks, each at the second that it was noted and within half a
metre of where it was. So it says which corners were noted at another time in the other, which go by
another name or are somewhere else, and which only one of the two has.

**Which of two times is right** is asked of both notebooks, as
[`--check-corners`](#a-corner-noted-late-or-early) asks it of one: by the pace of the walk, and by
what the other walks of the two maps heard there. It says which one fits, or that neither does and
when it would. Or it says that there is no telling, and how far off a corner has to be for it to
show. Where several corners were noted at two times, the table says it of each. It is what takes the
longest: some six seconds for each walk that has one, with thirty walks in each map.

**At which of two places the walk was** is asked too, of a corner that one of them has somewhere
else or takes for another. It says at which of the two [the walk
was](#a-corner-that-the-walk-was-not-at), where the others heard what it did, or that it was at
neither.

**`--map-merge` goes by none of that**, so the last thing that is said of a walk is which of the two
it would take, and why, and how to have it take the other. That makes this what to run first when
somebody gives you a map with a walk that you have too. The walks that only theirs has come at the
end, with what there is to say of their corners by all that the two maps have, before any of it is
in yours.

It says as well what makes the two not the same where each scan is in one place: that a walk is not
said to be from the same people, that one was placed by another version of Enodia, that a scan has
something else heard in it. Two maps that say the same in another order, or with a walk more than
once in one of them, are said to be the same.

**Not every notebook can be read out of a map.** A walk placed by a GPS has nothing of its corners,
and nor does what some other program put there with its blocks numbered otherwise. Of a wait at the
very end of a walk nothing says when it was over. Of a corner with only a few scans beside it, or
that the walk never got to, a map says less, and then it is said how near: `where (to 13 m), when
(to 55 s)`. Where the notebooks have no coordinates two corners are one by their names alone, and
where only one of the two has some it is said for how many scans, and whether `--map-merge` would
keep those, or why it would not.

It ends with status 0 whether the two are the same or not, and with 1 where one of them cannot be
read. [The design notes](design.md#a-map-has-the-notebook-that-it-was-made-by) say how the notebook
is read.

## Two people, one map

A map can be of several people, each with a notebook of their own, and of walks that more than one
laptop recorded. There is nothing to agree on beforehand, as long as the notebooks have coordinates.
The three outings of Dolores are by one person, so this was tried on them with one of the notebooks
written again as somebody else might have, and with one of the logs shared out between two laptops.

**A corner is where it is, and not what it is called.** Two that are within 25 m of each other are
one, whatever each notebook calls them, and two of one name that are more than 200 m apart are two,
as those of two towns with the same streets are. Two that one same notebook has are two, unless they
are within 5 m. Whoever does not note every corner has one long block where others have several, and
that one is cut at the corners that the others have along it.

The map goes by one name for each: the one that the oldest notebook that has it has for it, so it
goes on calling its corners what it did as more walks go into it. What a walk of somebody else's
([`--from`](#putting-maps-together)) calls it counts only where there is no other name. It goes by
another of the names that it has where that is what puts its blocks down one street, as where half
of the corners of a street are from a notebook that calls it Rubio and the rest from one that calls
it Avenida Rubio. Where two corners have one name, the one that was noted later has where it is
after it, `Rubio y Alfa @ -33.50, -58.20`, which is not read aloud. What each notebook called them
is kept, and [`--map-blame`](#following-an-answer-back-to-its-walks) says it.

A corner with no coordinates has only its name, and is the one of the map that is called the same.
Of two that are, it is the one with more of its notebook around. For it the names do have to agree,
letter case and accents aside. [`--geotag`](#putting-the-notebook-on-the-map-from-a-gps) and
[`--geocode`](#putting-the-notebook-on-the-map) are what gives a notebook its coordinates.

**A walk with no coordinates is on the plan where the others have its corners.** What it heard down
a block goes on the line from one of the two to the other, so an answer that rests on it has a place
to be drawn at. To be called the same is not enough for that, since 18 de Julio y Artigas is a
corner of most towns: the walk has to have heard, at both ends of the block, some of what the others
heard there. Where it did not, or nobody has one of the two, the block is told by its names and is
on no plan. `--map-add` says how many there are of each, and `--map-blame` says it of each outing:

```text
carlos.txt has no coordinates for 41 stretches: the map has 31 of them where other notebooks
have the corners, and the other 10 nowhere. --geocode gives a notebook its own.
```

It is worked out each time that the map is read, and changes nothing in it. So the other ten are on
the plan from the day that somebody with coordinates goes past their corners, and a notebook that
`--geocode` has been over goes in with `--replace`.

**A walk is one, however many laptops recorded it.** Two that went along are two logs, and there can
be a notebook for each. Put both in, since each card heard something that the other did not. The map
finds that they are of one walk, by what the two heard at once, and `--map-add` says so:

```text
8c41d7e2 and 3f9a2b10 are two logs of one walk, made at once: it counts as one.
```

It is one outing, and one time down each of its blocks. `--check-map` holds the two out together,
and `--at` and a log set against a GPS leave out of the map what was recorded beside that log. Taken
for two walks each is found by the other, and the map looks better than it is: of the scans of the
third outing 99 in a hundred were given a place, where 81 are by what the map has from another day.

It takes two clocks within some seconds of each other, as those that the network sets are, and that
the two were recording at once for at least half of one of the two logs. Whoever goes a few steps
behind you all the way is on the same walk, as far as this can tell. Whoever you meet, and go down a
block or two with, is not: that block was walked once, and the rest of each walk is its own.
[`--compare`](#two-sets-of-equipment-on-one-walk) sets two logs like those against each other.

None of this is written in the map, which has each walk as its own notebook has it. It is worked out
each time that the map is read, so there is nothing to bring up to date in one from before, and
nothing that anybody noted is changed. [Which corner is
which](design.md#a-corner-is-where-it-is-whatever-it-is-called) and [which walks are
one](design.md#a-walk-is-one-however-many-recorded-it) have how it is told, and how well.

## People who map a town together

```bash
enodia --walker María --sweep busy                          # each with a laptop and a notebook of their own
enodia --map town.jsonl --map-add LOG notebook.geo.txt      # every walk goes in one map, and is asked about as it does
enodia --map town.jsonl --map-merge maria.jsonl luis.jsonl  # or each keeps a map, and they are put together
enodia --map town.jsonl --check-corners                     # with all of them in, each walk by all the others
```

What there is to check a walk by is what the others heard, so each of several people is what checks
the rest. There is nothing to agree on beforehand but where to go. [Each can write the corners in
their own words](#two-people-one-map).

**Say who walks**, with `--walker`. It is in the log, so it is right whoever puts the walk in the
map, where [`--from`](#putting-maps-together) says whom it was got from. It is there for you to go
and ask what they saw at a corner. Nobody gets a mark for their notes, and the map does not weigh
one person more than another. [The design
notes](design.md#a-corner-in-the-wrong-place-is-told-by-what-is-heard-there) say why.

**Go out at the same hour if you like.** Those who go down other streets are on other walks, and
each has a say of the notes of the rest. Those who go along with somebody are [on one walk with
them](#two-people-one-map), and have none of theirs.

**Have some streets in common.** A walk that goes where nobody else does is asked by its own pace
and nothing else, and a street of it that was noted as the next one goes into the map without a
word. Whoever was at a corner has a say of whether somebody else was. To have one of when, they have
to have been down both of the blocks of six corners at least. So seven blocks in a row that
everybody goes down are enough, on whichever day they do.

**Ask again once every walk is in.** The first one that went into the map was asked by nobody, and
the second by one. A walk that goes in later finds the streets that those have in the wrong place,
but not the corners that they have late, since that would be to go through the whole map each time.
`--check-corners` does go through it.

**Keep the log and the notebook** of each walk, and not only a map. A map is enough to find a corner
that is wrong. To put it right takes the two files, and somebody who was there.

## Checking a run against a GPS

```bash
# In the street, with asterpipe up --log gps.jsonl running in another terminal:
enodia --locate --watch --log watch.jsonl --live-map live.html --gps gps.jsonl

# At home, from the log it kept. How far off was each answer, and without the walking pace?
enodia --locate watch.jsonl --gps gps.jsonl
enodia --locate watch.jsonl --gps gps.jsonl --no-walking-pace
```

Each answer is set against where a GPS was as its scan was taken. The GPS is a log of gpsd's, which
`asterpipe up --log gps.jsonl` writes, and it only measures: no answer has anything of it.

With `--watch` it is done as the run goes, from what the GPS writes meanwhile. The live map has the
GPS on it, a red diamond in a ring of the error it gives itself, and the panel says how far off the
run is:

```text
The answer at 17:45:03 was 12 m from the GPS, the diamond, and 14 m on average so far
```

That answer is from a scan or two before. Where you were at a scan is known once the GPS has given
the position after it, and the last one there is would have you about a second behind. The average
is of the answers given on the map. Off it, the panel says how far you were from the nearest block
the map has. When no new position has come for five seconds the diamond is taken away, and the
panel says for how long. The run goes on whatever becomes of the GPS, and when it ends, by Ctrl+C
or `--cycles`, it prints the report below, without the last scan or two, which were still waiting.
[On the terminal](#following-a-run-on-the-terminal), with `--tui`, it is all there too. Without
either there is only the report.

With the log of a run it is done afterwards: every scan is located again as `--locate --watch`
located it, and set against the whole log of the GPS. This is the third Dolores outing on the map of
the second, some twenty seconds of work:

```text
Map: 2507 fingerprints, 38 walks over 31 stretches, 1 outing.

1783 scans from 02:06:04 to 02:34:25 on 2026-12-23, each located as --locate --watch
locates it, and set against where the GPS was as it was taken:

                          on the map       near it        off it
  scans                         1448            94           241
  given a place           1411 (97%)      61 (65%)        8 (3%)
  on the right block      1316 (93%)             -             -
  mean error                    13 m          53 m          64 m
  median error                  12 m          39 m          65 m
  nine in ten within            24 m          68 m          74 m

  On the map is within 15 m of a block it has, by the GPS, and off it is over 50 m from
  every one, where the right answer is no place at all. The right block is one the GPS was
  within 15 m of. An error is the straight line from where the GPS was to where the run
  had you.

  It ran 3 m behind you, give or take 3: 1 s at the 10 km/h you were going.
  The band that the live map shades around an answer held 1092 of the 1411 given on the
  map. It promises two in three.
  The GPS put its own error at 8 m in the middle, and that is in every distance here.
  Timed by the laptop's time of day, which agreed with GNSS time.
```

- **On the map, near it, off it** is by where the GPS was. A place given off the map is a wrong
  one, however sure it looked, and between the two there is no saying which it should have been.
- **Given a place** counts what the page showed: the last answer too, while the run held it over a
  scan that matched nothing.
- **On the right block** goes by distance and not by name. At a corner any of the blocks that meet
  there will do.
- **Behind you** is how far back along the way you were going the answers were, on average. It
  changes a good deal from one minute to the next, so it comes with what that leaves in doubt, and
  takes ten minutes of moving on the map. The page adds to it what it waits before it reloads.
- **The GPS's own error** is in every figure, so differences of two or three metres say nothing.

Any walk's log will do, and not only a run's: it then says what the run would have shown. When the
walk is in the map already it is left out of it first, since each scan would find itself there, and
a map with nothing else in it has nothing to say. `--outing` picks one walk of a log that holds
several. The clocks are judged as `--geotag` judges them, a scan whose moment they leave in doubt is
left out, and `--trust-clock` uses it anyway. A scan is left out too where the GPS had no position,
or gave its own error as over 25 m, and the report counts them by reason.

A phone that shares its connection is a network that walks with you, and one the map does not have
makes every scan that hears it match a little less. With the phone's own in the log of the third
outing, a run on the first one's map gave a place to 94% of the scans taken on it, and without it to
98%. `asterpipe` reaches the laptop by Bluetooth or a cable, so the phone's Wi-Fi hotspot can stay
off.

`--match`, `--weigh`, `--along`, `--sequence`, `--travel`, `--no-walking-pace` and `--max-speed` do
what they do with `--watch`, so one log can be set against the GPS each way. With `--as-recorded` in
their place it is [what the run said](#a-run-as-its-log-has-it) that is set against it. The logs that
the menu's FOLLOW ALONG keeps are in `watch`, a directory beside the outings.

## Two sets of equipment on one walk

```bash
enodia --compare laptop.jsonl other.jsonl                                   # two logs of one walk, made at once
enodia --compare walk.jsonl                                                 # the two cards of one log
enodia --compare laptop.jsonl other.jsonl --map map.jsonl                   # and where a run on that map had you with each
enodia --compare laptop.jsonl other.jsonl --map map.jsonl --gps gps.jsonl   # and how far each was from a GPS
enodia --compare laptop.jsonl other.jsonl --map map.jsonl --match signal    # the same, worked out another way
```

A map is made with one card and asked where you are with another. What a walk hears is what its
card, its antennas, its firmware and its Wi-Fi daemon make of the street, and how much of an answer
is theirs is nothing one log can say. Two logs of one walk can, made at once with two sets of
equipment: both were at the same place at every moment of it, so what the logs differ in is the
equipment's doing, or how it was asked to scan, and nothing of the street's.

There are two ways to make them. Two laptops carried together, each with a walk of its own
(`enodia --log`), are two logs. A laptop with a second card in it is one walk: Enodia asks every
card in turn and writes a scan for each, in one log, and `--compare` with that one log sets its two
cards against each other. It takes a walk with scans of exactly two. Either way say with
[`--equipment`](#on-the-walk) what no card can tell of itself, since a laptop in a backpack and a
card on the shoulder do not hear the same street. Of a log that holds several walks the last one is
read.

This is the third Dolores outing against itself, since nobody has walked Dolores with two sets yet:
its even scans as one log and its odd ones as another, the second as a card would have logged them
that reads 6 dB lower, hears nothing under -90 dBm and has its clock 12 seconds behind, on the map
of the second outing. Some ten seconds of work:

```text
Two logs of one walk, both scanning for 28 min 15 s of it, from 02:06:09 to 02:34:24 on
2026-12-23:
  A  even.jsonl
  B  odd-lower-behind.jsonl
By what both heard, the clock of B was 12 s behind that of A: that is how the levels they
heard the same networks at are most alike. The times of B are read as 12 s later than its
log has them.

What each was made with, as its log says
  A  nothing in its log says: it was written by Enodia 0.14.0 or earlier, or made to share
     without --keep-equipment
  B  nothing in its log says: it was written by Enodia 0.14.0 or earlier, or made to share
     without --keep-equipment

How each scanned, through the time both did
                                                     A                 B
  scans                                            890               891
  a scan every                                   2.0 s             2.0 s
  a scan took                                        -                 -
  channels swept by a scan                          10                10
  networks heard by a scan                          10                 6
  Every one but the first at the median: half the scans were under it. A dash is what a
  log does not say.

What each heard in that time
                                                     A                 B
  networks                                         739               622
    on 2.4 GHz                                     475               398
    on 5 GHz                                       264               224
  that the other never heard                       124                 7
    at their strongest, median                 -87 dBm           -86 dBm
  that both heard                                  615

How strongly they heard the same networks
  A read 6 dB above B, at the median of 1,655 pairs: a reading by each of one network, no
  more than 2.5 s apart, and -75 dBm or more on the mean of the two. Half of the pairs
  were between +2 and +10 dB, A less B.
  By band: 2.4 GHz +6 dB (1,412 pairs), 5 GHz +6 dB (243 pairs).
  What that costs a map made with one and walked with the other is for --check-map to say:
  --card-offset -6 hears a map as B hears one made with A, and --card-offset 6 as A hears
  one made with B.

Where a run had you with each
  Map: 2507 fingerprints, 38 walks over 31 stretches, 1 outing.
  Each log gone through as --locate --watch goes through its scans.

  Second by second through the time both scanned, each by its last answer unless that was
  over 10 s old: both had you somewhere in 1,356 of the 1,696 seconds, A alone in 55, B
  alone in 32 and neither in 253. Where both did, they had you on the same block in 1,050
  (77%), and 6 m apart at the median, within 22 m nine times in ten.

  Against the GPS, the scans taken on the map:
                                                     A                 B
  scans                                            725               723
  given a place                              707 (98%)         691 (96%)
  on the right block                         652 (92%)         646 (93%)
  mean error                                      14 m              14 m
  median error                                    11 m              12 m
  nine in ten within                              26 m              27 m
  given a place off the map                   6 of 120          7 of 121

  On the map is within 15 m of a block it has, by the GPS, and off it is over 50 m from
  every one, where the right answer is no place at all. The right block is one the GPS was
  within 15 m of, and an error is the straight line from where the GPS was to where the
  run had you.
  Against the log of the GPS, the scans of both were timed by the laptop's time of day,
  which agreed with GNSS time.
```

- **The clocks** are two as well, unless one machine wrote both logs. What both heard says how they
  stood: the levels the two heard one network at are most alike with the times of the second log
  moved by as much as its clock was ahead, and less alike the further from that they are moved. On
  this outing with nothing done to it, the pairs were twice as far from their median with the
  clocks six seconds out, and four times with a minute. It is looked for up to ten minutes either
  way and found to the half second, and the second log is then read by the clock of the first.
  Under 2 s nothing is moved. Two logs that are nowhere more alike than anywhere else are not of
  one walk, and that is refused.
- **What each was made with** is what the first scan of each log says of it, down to the firmware
  and the antennas of each card, and what `--equipment` and `--walker` said. These two say nothing,
  as every log written by Enodia 0.14.0 or earlier and every log made to share without
  `--keep-equipment`. A card plugged in on the way is described at its own first scan, and a side
  that went on with another card says from which scan. In a log written by Enodia 0.16.0 or earlier
  that card is described nowhere, and the report says so. When both say it, a line after them says
  what the two differ in. The `unit` of a card is its own name, by which two of one model are told
  apart. Logs written by Enodia 0.16.0 or earlier have none, and two of one model may be the same in
  all they say.
- **How each scanned** and **what each heard** are through the time both were scanning. A card that
  hears fewer networks hears the faint ones less: what the other never heard came in at -87 dBm at
  its best here.
- **How strongly they heard the same networks** is how far one card reads from the other,
  measured. Each reading of a network by one is set beside the nearest reading of it by the other,
  where that one is the nearest to it too, and the two are a pair when they are no more than
  2.5 s apart, or half as long again as the one that scans less often takes from one scan to the
  next, up to 6 s. The pairs that tell are the strong ones, of -75 dBm or more on the mean of the
  two: a card that misses its faintest networks keeps of them only the readings that came out
  high, and would seem to read nearer than it does. It takes 30 of them. A run that matches by the
  signal learns this number as it goes, against a map. Here it is known, and
  `--check-map --card-offset` says what it costs.
- **Where a run had you with each** needs `--map FILE`, the map each log is gone through on, as
  `--locate --watch` goes through its scans. The two runs are set against each other by the second
  and not by the scan, since each set scans when it does: each by its last answer, as whoever
  follows it sees it, unless that is over 10 s old, or two scans of the one that scans less often.
  With `--gps` each is set against it as [`--locate LOG --gps`](#checking-a-run-against-a-gps) sets
  one, and the table has the scans taken on the map. When the walk is in the map already, by
  either log, it is left out of it first.

What two logs of one card differ by is the measure of all of it, and only what is beyond that is the
equipment's. The same outing with nothing done to its odd scans, on the maps of the two older
outings: the two read the same at the median, with half of the pairs within 4 dB either way, and the
two runs had you on the same block in 78% of the seconds both had a place in, 5.9 m apart at the
median and within 21.8 m nine times in ten. Two readings of one network a second apart are not the
same, and neither are two runs fed alternate scans. With the card that reads 6 dB lower in the place
of the odd scans it was 77%, 6.0 m and 22.1 m, and each was as far from the GPS as before, 13 m at
the median. That card heard 622 networks of the 748, and a run was no worse for it
(`samples/dolores_gps/dolores-gps-equipment.txt`, whose script writes those logs with `--logs`, for
the command to be tried on without a second card).

`--match`, `--weigh`, `--along`, `--sequence`, `--travel`, `--no-walking-pace` and `--max-speed` do
what they do with `--locate --watch`, and take `--map`. That is how the equipment is told from the
way of working it out: what changes between A and B in one report is the equipment's doing, and
what changes from one report to the next, with other options, is the way's. On that outing
`--match signal` gave a place to 72% of the scans on the map where the default gave one to 99%,
and to 65% with the card that reads lower, which is more than the card cost by itself.

One walk is one sample. What a card hears depends on where it is carried and on which way it
faces, so walk the stretch more than once, and change over which of the two is carried where,
before taking a difference for the equipment's.

## Going through a run on the terminal

```bash
enodia --locate watch.jsonl --tui                                          # scan by scan, back and forth
enodia --locate watch.jsonl --gps gps.jsonl --tui                          # with where a GPS was
enodia --locate watch.jsonl --gps gps.jsonl --streets streets.jsonl --tui  # on the streets
```

The report says how many answers were wrong. `--tui` takes you to each of them, to see what the run
had to go by. It locates every scan of the log as `--locate --watch` did, or would have, and shows
them on the whole terminal, one at a time: the answer on the map, the readings beside it, and the
whole run on a line under both. Press `f` for the map alone, and again for the rest.

To try it on the December map of Dolores, run this from the checkout and press
`j`, type `384` and press Enter, or add `--at 384` to it, which opens it there and takes a time of
the day too. From there `n` goes to the next answer that was wrong. The heading comes from
`--tui-title` when given, otherwise from the file name. The clock and date are the scan's.

```bash
enodia --map samples/dolores_busy/dolores-busy-map.jsonl \
  --locate samples/dolores_gps/dolores-gps-outing.jsonl \
  --gps samples/dolores_gps/dolores-gps-track.jsonl \
  --streets samples/dolores/dolores-streets.jsonl \
  --tui --tui-title "Dolores, Uruguay"
```

You look at the first scan while the rest are worked out, which takes some twenty seconds for half
an hour of them. The files are read before that: a second or two, and three more for the log of a
GPS that was on for an hour and a half.

| key | what it does |
|---|---|
| Space | play it, at the pace of the walk, or stop. No scan waits for the next for over 5 seconds |
| `←` `→` | a scan back, or on. `↑` `↓` and `h` `k` `l` also work |
| `j`, or `J` | type a scan number, counting from 1, then Enter. Backspace edits and Esc cancels. |
| `i` | with how often there is a scan among the readings, or without it |
| `b` | with the bars over the line of the run, or the line by itself |
| `f` | the map with all of the screen, or with the readings beside it |
| PgUp, PgDn | 30 scans back, or on |
| Home, End | the first scan, or the last |
| `n`, `p` | the next place something goes wrong, or the one before |
| `-`, `+` | slower, or faster: from half the pace of the walk to 32 times it |
| Tab, or `t` | the map, or a table of the scans |
| `z`, `Z` | nearer, or farther: twice, four times, and back to the whole map. Nearer, the view goes after the GPS, or after the answer. Farther, the map stays in the middle, with more around it |
| `c` | what the scan by itself is like, painted on the blocks, or the trails |
| `g` | with the GPS, or without it |
| `s` | with the names of the streets, or without them |
| `a` | with the access points, or without them |
| `o` | the other block it could be on and what says which, or the readings again |
| `r` | what the radio hears on each channel, or the readings again |
| `,` | how the answers are worked out, to try it in another way |
| `m`, `M` | the next scan that was flagged as the run went on, or the one before |
| `?` | the keys, and what the marks are |
| `q`, or Ctrl+C | leave |

- **On the map** the lighter dots are the surveyed blocks. Fainter streets come from
  `--streets`. So do the water, in dark blue, and the parks and squares, in dark green, when
  that file was written with `--surroundings`. The amber dot is Enodia's estimate and the cyan
  diamond is the GPS reference.
  Each leaves a trail of the last minute and a half. The shaded streets show where the answer
  may be and a ring marks an alternative. When the run loses its place, the dot stays where it
  last was and turns grey, and the panel says for how long there has been no estimate. An arrow
  at the edge points to a position outside the view. Press `Z` to see more of the surrounding
  area, such as a river a few blocks off.
- **The name of a street** is tied to it by a line of dots, and the stretch of the street that is
  there has the lavender of the name. Where the street is not drawn any farther, that stretch goes
  on from the end of it. The names are mostly past the end of the surveyed blocks, so as to hide
  as little as they can. The name of the street the estimate is on has the colour of the estimate,
  and so has the line to it, but not the stretch of the street, since amber dots on a street are
  where you went. It is by the block it is on where there is room. Of the others, a name is light
  when there are surveyed blocks of that street in view and dimmer when there are none. Those that
  there is no room for are left out, more of them the smaller the window, and going nearer or
  farther places them again. Without `--streets` there are only the streets of the surveyed
  blocks, and only where the notebook calls its corners by the two streets that meet there. `s`
  takes the names off and puts them back.
- **Position** shows the street and progress from A to B. PLACED means the run has a fresh
  estimate, and not that it is right. The dot is as amber when the run is in doubt, and then it
  is the panel that says so: UNCERTAIN, or HELD with how old the estimate is. With `--gps`, the
  panel says whether the answer was right and the distance from it to the GPS, with the average up
  to that scan and how far the GPS was from the nearest block of the map. The figure marked ± is the
  GPS receiver's own reported horizontal error. None of them contributes to the Wi-Fi estimate.
- **By the Wi-Fi** shows the match and its mean over the last seconds, with the mean it takes to say
  where when it falls short of it. It also has how many walks agree, the distance within which two
  answers in three fall, how many of the networks in view the map knows, how many channels the scan
  swept, and how you are going and how fast. RSSI cosine is the best fit of the signal levels along
  the chosen block, before the pace filter moves the estimate. A dash means the reading is
  unavailable, as with `--along matches`. Each bar is one recent match, through the selected
  scan, in the colour of its answer. A dot marks a missing match.
- **With `i`** the panel also has how many seconds there are between one scan and the next, on
  average over the last 15. When that is more than twice what is usual in the run up to there it is
  in amber, with the usual after it: `3.1 s > 1.0 s`. A scan of more channels takes longer, and so
  does a card that other programs are using. The time that the radio was blocked counts as time
  between two scans.
- **The line of the run** has all of it, with a white dot at the scan you are looking at. Each cell
  is a few scans and has the colour and the mark of the most common state among them: green for a
  place, amber and broken where it was uncertain or held, grey where there was no answer and a red
  `x` where it was wrong. The dotted part covers scans still being worked out. From 28 lines up
  there are bars over it, of the distance to the GPS up to 50 m, or of the match when the GPS is
  hidden. `b` takes them off, and the map has their place. The times above it give elapsed and total
  log time. The cycle number in the original recording is given too where it differs from the scan
  number.
- **Over the keys** is what there is to say of that scan, in the words of the live map: the other
  place, an answer held over scans that match nothing, how far short the match is, a radio that was
  blocked. An answer that was wrong by the GPS has a red `x` in the panel and how it was wrong, or
  here when the panel is not showing the readings.
- **With `c`** the blocks are painted by how alike each part of them and the scan are, the wider and
  the brighter the more, from the 15% that it takes to match. The brightest is the one that the scan
  was matched to first. When the answer is on another, the levels of the networks or the scans
  before put it there, and the line under the map says so, unless the two blocks meet at the corner
  where it is. When there is no answer, what is painted is what that scan matched by itself, which
  was not enough to say where, and the line says that. These are averages of what was heard around
  each place, so they are mostly less than the match in the panel, which is that of the best
  scan there, and they are not how likely it is that you were there.
- **With `a`** a green triangle is an access point that the scan heard and the map knows, where the
  walks of the map heard it best, and the stronger the scan heard it the lighter it is. That is on
  the street or near it, and not where the access point is, which is most likely in a house. `▲` is
  one that was heard best around one place. `△` is one that was heard about as well all along, or
  fewer than three times, and could be anywhere around there. The green behind the streets is all
  that the map has, brighter where there are more of them. Those that the map does not know have no
  place to be drawn at, and "Networks it knows" in the panel says how many of all it does. When an
  answer is in doubt, look at where the triangles are: they are what it goes by.
- **With `o`** the other block that the answer could be on is in pink, with its `○`, and the panel
  sets the two side by side. With no other named, it is the next most like the scan. The percentage
  of each is how alike the scan and the part of that block most like it are, an average as with `c`,
  and not how likely it is that you are there. "Settled by" is what put the answer on the first: the
  match, the scans before, or the levels, which do not take the doubt away. Under it is what each
  network says, the most telling first: `▲` that it is the block given and `▼` that it is the other,
  and by how many points of similarity the difference between the two would change without it. One
  "not heard" says something too, since the map has it at one of them. They do not add up to the
  difference, because each is taken out alone. The networks go by the end of their address, and the
  ones heard are on the map with the same marks, empty when their place is loose (`△`, `▽`).
- **With `r`** the panel has the channels, by band: a bar for each, as high as the strongest network
  on it, and under it its number and how many networks are there. A scan listens to some of the
  channels, and what the last 20 seconds heard on the rest is filled in, so a bright bar is of this
  scan and a dim one is from before. `─` is a channel that was listened to with nothing on it, and
  `?` one that nobody listened to, which says nothing of what is there. There is a place for each
  channel that the map has a network on, or that the run has heard one on. Under them are the
  strongest networks, by the end of their address: `▲` is one that the map has and `+` one that it
  does not. It is what the networks say of themselves, and not a spectrum: a microwave oven, or how
  busy a channel is, does not show.
- **With `,`** the panel has the options that the answers are worked out by: `--travel`,
  `--no-walking-pace`, `--along`, `--match`, `--weigh` and `--sequence`. `↑` `↓` go from one to
  another, `←` `→` change it, Enter works the whole walk out again and Esc closes the panel. You
  stay at the scan you were at, once the run gets to it. Under them is what came of it, against how
  it was when you opened the log: how many answers were wrong and how far off they were on average,
  with a GPS, and how many scans were given a place and how many of those were in doubt. While it is
  being worked out, both figures are of the scans that both ways have gone through. Each way is
  kept, so going back to one is at once. Under the map are the options as the command takes them.
  One walk is not enough to choose by: what does better on it can do worse on the next. The log of a
  run that was followed has one more, Answers, above them all: `as recorded` shows
  [what the run said](#a-run-as-its-log-has-it) as it went, against what comes of working it out.
- **With `f`** the map has all of the screen, and the line over it says what the run knew and where
  it had you. `o`, `r` and Tab bring back what they show.

What is wrong is what the report counts as wrong: another block, a place given off the map, or none
given on it. The figures are the report's own. Without a GPS nothing says that an answer is wrong,
and `n` goes to where the run was uncertain, held its answer or had none.

At 120 columns by 36 lines in a true-colour terminal all of the figures fit, and from 40 lines the
bars of the last scans do too. Smaller windows omit some, the least important first. Below 66 by 20
only a summary fits. The map is drawn in braille dots, and its shores in quarters of a character.
Press Tab for a table if the terminal font lacks those. A map without coordinates opens on the
table. `NO_COLOR` draws it all without colours, and leaves out the water and the parks. What each
answer was and whether it was wrong are in words and marks too, and how alike a block is in its
width. Which trail is whose, and the shaded streets, are not.

A walk that is in the map is left out of it first, as in the report, and what the report takes this
takes too: `--outing`, `--trust-clock` and the ways of matching.

## A run as its log has it

```bash
enodia --locate watch.jsonl --as-recorded --at 17:42        # what did the run say at 17:42?
enodia --locate watch.jsonl --as-recorded --gps gps.jsonl   # how far off was what it said?
enodia --locate watch.jsonl --as-recorded --tui             # all of it, scan by scan
```

`--locate LOG` works the answers out again, all of them by the options it is given and on the map as
it is now. That is how to see what another way, or another map, would have made of the same walk. It
is not always what the run said: that one may have had other options, or have been given others half
way with `,`, or have been on a map that has changed since. With `--as-recorded` the answers are the
ones that the run gave as it went, which its log has, to the last digit.

What each of them rested on is not in the log: how many walks agreed, which the other block was, how
well the last seconds matched, how fast you were going. That is worked out again as the run did it,
by the options that the log has it going by at each scan, and shown where it comes to the answer
that the log has: the same stretch, within a metre, matched as well to the hundredth, and as much in
doubt. Where it comes to another there is a dash on the screen, and that other one is told apart.
This is the third Dolores outing, followed on the map of the first and gone through on that of the
second:

```text
Scan 700 of watch.jsonl, 2026-12-23 02:17:12, on its line 1399:
You are between "Carlos María Solari y Grito de Asencio" and "Treinta y Tres Orientales, Grito de Asencio", 17% of the way
  around [-33.52343, -58.22243]
  best similarity 23%
  Uncertain: another stretch matched as well, and the log does not say which
  Within about 20 m, 2 times in 3
  The run said so as it went, by its log, and went about it as by default
  Worked out again, on the map as it is now, it comes out otherwise: between "Carlos María
  Solari y Grito de Asencio" and "Treinta y Tres Orientales, Grito de Asencio", 16% of the
  way, with a match of 33%. So what it rested on is not known
```

- **The map** is taken as it was when the run began, as far as it says. The walk itself is left out
  of it, as it always is, and so are the ones walked since, with the corners that they gave it. The
  log has the SHA-256 of the file that the run was on, and when the one at hand is another and
  nothing was left out of it, that is said.
- **With `--at`**, `--map-blame` says what the answer rests on, by the options that the run had at
  that scan. Where the answer comes out otherwise now, that is not told, since it would be of
  another one.
- **With `--gps`** the report is of what the run said, and it comes sooner, since no answer has to
  be worked out for it.
- **With `--tui`** the top of the screen says AS RECORDED, and what is said of a scan has, where the
  run was given other options, which ones hold from there. `,` shows the ones it had at the scan you
  are at, and since which. Change one of them, and the whole walk is worked out with that one and
  the others it had there. Answers, the first of them, goes from `as recorded` to `worked out` and
  back, and it is there without `--as-recorded` too.
- **What it takes** is a log that `--locate --watch --log FILE` wrote, with Enodia 0.16.0 or later.
  The log of a walk has no answers. A scan whose answer is not in the log, as the last one of a run
  that was cut short may not be, is shown as one that the log has none for, and not as one off the
  map. The options that say how answers are worked out are refused with it, since they are the
  run's.

Without it, and with none of those options either, a log is worked out as by default. When that is
not how the run went about it, the command says so on the error stream, and the screen under its
map:

```text
note: the run itself went about its answers as by default, from scan 901 on with --travel bicycle, from scan 1301 on with --along matches, by its log. This is worked out as by default. --as-recorded has what the run said
```

## Choosing on the terminal what to show

```bash
enodia --tui                                  # choose what to show, from what is found
enodia --tui --dir ~/walks --map other.jsonl  # over a different directory and map
enodia --tui --gps gps.jsonl --streets streets.jsonl   # with these already chosen
```

With neither `--locate LOG` nor `--locate --watch`, `--tui` opens on a screen where you choose
which of the two, and the files, without typing a path:

```text
  > Show       < a walk again, scan by scan >                          1 of 2
    Map        ~/.local/share/enodia/map/map.jsonl
    Walk       2026-12-23 02:06  28 min  1783 scans  3f9a2b10
    GPS        ~/walks/gps.jsonl  on for 100% of the walk
    Streets    ~/walks/streets.jsonl
```

`↑` `↓` go from one line to another, `←` `→` change it, Enter starts and `q` leaves. Under the lines
is what there is to know of the one you are at, and all of it as a command, to copy.

- **A walk again** is `--locate LOG --tui`. The walks are those of the directory the outings go in
  and of the runs that were followed and kept, the newest first, each walk of a file by itself. The
  GPS logs offered are the ones that were on during the walk you chose, the one that was on for most
  of it first. They are looked for when you stop at a walk, which takes a moment.
- **A walk as you go** is `--locate --watch --tui`. You choose how you are going (`--travel`),
  whether the scans are kept, in a `watch` directory beside the outings and never among them, and
  whether to set the run against the GPS that is logging now: a running `asterpipe`, or the file of
  `--gps` while something is writing to it. How it scans, and how it works out its answers,
  are changed inside, with `,`.
- **The map, the GPS logs and the streets** are found by what is in them and not by their names,
  where the outings go, beside the map, and in the directory you are in. One that is somewhere else
  is named with its flag, and then it is the one chosen. The rest of the command line is kept as it
  was given, so `enodia --tui --along matches` goes through every walk that way.

When you leave a walk that you went through, you are back at this screen, to choose another. A walk
that is followed ends the command when it ends, with its report under it. What goes wrong, a map
that is not there or one that holds nothing but the walk, is said on this screen.

It is the menu of [`--assistant`](#the-menu-if-you-would-rather-not-remember-any-of-this) for these
two commands, and finds the files as that does. The assistant is for the rest: the walk, the
notebook and the map.

## Following a run on the terminal

```bash
enodia --locate --watch --log watch.jsonl --tui                                          # as you walk
enodia --locate --watch --log watch.jsonl --gps gps.jsonl --streets streets.jsonl --tui  # on the streets, with a GPS
```

With `--watch`, `--tui` is the same screen of a run that is going on. It moves to each scan as it
comes, and a line under the map says how long ago that was:

```text
▶ LIVE                       12:41 so far, the last scan 1 s ago                       scan 745
```

What is said, what is logged, the live map and the report at the end are as they are without it.
Only the line printed for each scan is gone, since the screen has what it said.

You can go back to any scan while the run goes on, and see it as it was then. These keys do
something else here:

| key | what it does |
|---|---|
| Space | stay at this scan, or go back to the run as it goes |
| `←` `→`, PgUp, PgDn, Home, `j`, `n`, `p` | go to another scan and stay there. At the last one, which is where End goes, it follows the run again |
| `,` | how it scans, whether it speaks and how it works out its answers, to change them as you go |
| `m` | flag the scan on the screen in the log, to come back to |
| `M` | go back to the last scan flagged before this one |
| `-`, `+` | nothing, since a run goes at its own pace |
| `q` | end the run, when it is pressed again within ten seconds |
| Ctrl+C | end it at once |

- **With `--gps`** the diamond is where the GPS is now, and it moves between one scan and the next.
  How far off an answer was is known a second or two after it, when the position after it has come.
  Until then the panel keeps what it said of the scan before, and the time it was at. After five
  seconds with no new position the diamond is taken away, and the panel says how long the GPS has
  been quiet.
- **With `,`** you change the run without ending it. There are two things to choose, one under
  the other: `↑` `↓` go from one line to another, `←` `→` change it, and Enter asks for all that
  was changed. Where there is no room for both, the one you are not choosing is left with its
  title, and an arrow to where the rest of it is.
  - **How it scans**: `--sweep`, `--interval` and the voice. The scan that is going on ends as it
    was, and the next one is of the new kind. Under them are how many channels the scans sweep and
    how often there is one, to see what comes of it. With the voice off what is being said is cut
    short and nothing more is said, a blocked radio included, and what was missed is not said when
    it is on again. The log has the change at the scan it starts from. Under a daemon that cannot be
    told what to sweep, `busy` says so and each scan is of every channel.
  - **How it is worked out**: `--travel`, `--max-speed`, `--no-walking-pace`, `--along`, `--weigh`
    and `--sequence`. The next scan is the first to be worked out that way, the one that is going on
    included. The answers before it stay as they were, on the screen and in the log, and the log
    says `ways` again on the scan the new ones hold from. The run does not start again from nothing:
    it is handed the scans of the last four minutes first, and so is where a run that had gone about
    it that way all along would be. That takes a second or two, during which the screen stands still
    and the radio goes on. Travel puts the most you go at to its own figure, and Max speed changes
    it from there. There is none to choose with `auto`, which works that out with the rest, nor with
    the walking pace off, which is what it limits. `--match` is not among them, since a run that
    matches by the signal goes by what the whole run has taught it of the card: it stays as the run
    began. Under them is the scan they hold from, and what it comes to at the scan on the screen:
    how well it matched, how far off it may be and how you are taken to be going. To see a whole
    walk worked out another way, go through its log afterwards, with the same key.
- **When something looks wrong**, press `m`. With `--log` that writes down which scan was on the
  screen, and the run goes on. At home `enodia --locate watch.jsonl --tui` has a `■` at each scan
  flagged, and `m` goes from one to the next, with all that the run had to go by at each and at the
  ones around it. A flag cannot be taken back, and the answers do not go by it. Add `--as-recorded`
  to have [what was on the screen](#a-run-as-its-log-has-it) then, and use the same map as the run
  did, since the log has the scans and the answers, and not what the scans were set against.
- **What the run has to say of itself**, that the card was calibrated or that no position has come
  from the GPS yet, is under the map for ten seconds, and is printed when the screen closes. What
  other programs write on the terminal meanwhile, as the sound system may each time the voice
  speaks, is kept off the map and comes out then too, each line once.
- **When the scans stop coming**, that line turns red and the panel says STALE, after three
  intervals and never less than half a minute. A blocked radio is reported under the map.
- **A terminal that has stalled**, as when the connection under an ssh does, does not hold the run.
  It goes on scanning, speaking and writing its log, and the screen catches up. One that is gone
  ends the run, as it does without `--tui`, and the log has every scan up to then.

`--cycles N` closes the screen by itself after N scans. However the run ends, the terminal is as it
was before, with the report under it if there was a GPS.

## Legacy and experimental options

The defaults are the ones to use. Each of these is another way of doing the same thing, and none
has proved better than its default.

| Option | Label | Default | Measured |
|---|---|---|---|
| `--pace movement` | legacy | `clock` | the corners 9, 9 and 8 m off on three outings, against 4, 3 and 5 m |
| `--along matches` | legacy | `levels` | 24 m off between two days, against 13 m |
| `--weigh alike` | legacy | `rarity` | on three outings, 3,219 of 4,808 scans on the right stretch against 3,229, both 16 m off |
| `--match signal` | experimental | `networks` | no answer for 77% of the scans between two days, against 9% |
| `--sequence path` | experimental | `tie` | on three outings, 3,237 of 4,808 scans on the right stretch against 3,232, both 16 m off |

**Legacy** is how Enodia did it before the default took its place, kept so that an older map or
report can be made again. **Experimental** is something tried since, kept so that it can go on
being measured. Using one prints a line that says so, on standard error, so that a report sent to
a file is the same report:

```text
note: --along matches is legacy: between two days it was 24 m off, where levels, the default, was 13 m off
```

`--check-pace`, `--check-passes`, `--check-map` and `--locate LOG --gps` do not print it, since
comparing the two ways is what they are for. `--check-pace` compares the two paces by itself, and
`--check-map` prints the signal and the path in columns beside the default. For the other two, run
`--check-map` with each and compare the tables, on your own map or on the published ones, which take
a minute to three:

```bash
enodia --map two.jsonl --map-merge samples/dolores/dolores-map.jsonl samples/dolores_busy/dolores-busy-map.jsonl
enodia --map three.jsonl --map-merge two.jsonl samples/dolores_gps/dolores-gps-map.jsonl
enodia --check-map --map two.jsonl
enodia --check-map --map two.jsonl --along matches
enodia --check-map --map three.jsonl
enodia --check-map --map three.jsonl --weigh alike
```

Not every option that is off by default is one of these. `--sweep all`, `--no-fresh` and
`--no-walking-pace`, for instance, are for other situations.

## Putting the notebook on the map

```bash
enodia --geocode notebook.txt --area Montevideo                                 # look the corners up
enodia --geocode notebook.txt --area Montevideo --out notebook.geo.txt           # name the output
enodia --geocode notebook.txt --area Montevideo --marks LOG                     # time the untimed lines
enodia --geocode notebook.txt --area Montevideo --proxy socks5://127.0.0.1:9050
enodia --geocode notebook.txt --area Montevideo --streets streets.jsonl          # keep the street shapes
enodia --geocode notebook.txt --area Montevideo --streets streets.jsonl --surroundings
enodia --geocode notebook.txt --area Montevideo --overpass-url https://overpass.kumi.systems/api/interpreter
enodia --geocode notebook.txt --area Montevideo --marks LOG --max-speed 6         # an outing by bicycle
```

This is the one command in Enodia that goes online, and only when you type it. `--area` is not
optional: without it `Freire` matches a street in Chile. It takes a place as OpenStreetMap names
it, or four numbers `s,w,n,e` for a bounding box.

A public Overpass instance is often too busy to answer, and says so with a 429, a 504 or a page
saying it is too busy. That is asked again three times, after 15, 30 and 60 seconds (or however
long the server asks for, up to two minutes), with a line saying so each time. Anything else it
answers is not asked again, and an error comes out as the sentence the server wrote, not its
HTML. If it is still busy after that, try again later or name another instance with
`--overpass-url`.

`--streets FILE` keeps the shapes of the streets the notebook names, from the same one request.
`--surroundings` adds a second request for the neighbourhood around the corners it found, 300 m
on every side: the buildings, the water, the parks and squares and every named street, walked or
not, all into the same file for `--svg`, `--live-map` and `--tui` to draw. A recreation ground and
a lawn are drawn as a park is. The streets nobody walked are kept apart and never used to place a
scan. The data is OpenStreetMap's, under the Open Database License, and every picture drawn from it
credits it at the foot. A line that already carries coordinates is never looked up again, but its
streets are still asked for, so running `--geocode` on a notebook it has already been through, the
`.geo.txt` itself, is how to fetch the shapes or the neighbourhood afterwards, or the squares that
an older file is without. When there is no street to ask about, the file is left as it was rather
than written empty.

The original notebook is never touched. Without `--out`, the result goes beside it with `.geo`
before the suffix. A result that is already there is never written over, and with a corner
still to look up the command says so before it asks OpenStreetMap anything, not after.
`--proxy` sends the one request through SOCKS5 and the proxy resolves the
hostname, never this machine. `ALL_PROXY` and the rest of the environment are deliberately never
read, and if the proxy cannot be reached nothing is sent. It needs the `socks` extra:
`uv tool install "enodia[socks]"`, or `uv sync --extra socks` in a clone.

The notebook's own times check the answers: a stretch the coordinates say was covered faster
than anyone walks, 2.5 metres a second, is taken for a wrong lookup and neither of its corners
is written. `--max-speed` moves that ceiling, in metres a second, for an outing ridden rather
than walked. [The methodology notes](methodology.md) say what the check can and cannot catch.

## Putting the notebook on the map from a GPS

```bash
enodia --geotag walk.jsonl notebook.txt gps.jsonl                       # where the GPS was at each crossing
enodia --geotag walk.jsonl notebook.txt gps.jsonl --out notebook.gps.txt
enodia --geotag walk.jsonl notebook.txt gps.jsonl --outing 3f9a2b10     # one walk of a log of several
```

The walk never reads a GPS. One that was logging beside it can still give the crossings their
coordinates afterwards, which is where a GPS belongs in Enodia: `--geotag` gives each crossing
the position the GPS had as it was passed, and writes the result beside the notebook with `.gps`
before the suffix. Nothing goes online. The GPS log is gpsd's JSON, one report per line, as
`gpspipe -w > gps.jsonl` or `asterpipe up --log gps.jsonl` writes it, and only the reports with
a fix are read. [The formats](formats.md#a-gps-log) say exactly what is read from it.

The crossings are timed the way `--reconcile` times them: the notebook's times, on the walk's
day and in its time zone, and the button's marks for the lines that have none. That is why the
walk's log comes first. A time written to the second is looked up at the middle of that second,
and one written to the minute is not looked up at all, since anywhere in that minute is most of
a block away. Between two positions a crossing is placed in proportion to the time, and across a
gap of more than three seconds it is not placed.

A place is where all its passes put it: the median of them, written on every line that names it,
and a corner is one place however its two streets are ordered. Passes more than 40 m apart are
not one place, and none of its lines is written: one of the passes names another place, or
carries another time, and the report says which lines they are. A line that already carries
coordinates is left as it is. The original notebook is never touched, and a result already there
is never written over.

What is matched is the laptop's clock, which timed the crossings, against GNSS time, which timed
the positions. Enodia and asterpipe both also write the seconds since the laptop started, a
clock nothing sets, and where both logs have it the crossings are timed by that: NTP moving the
time of day in the middle of the walk moves no crossing, forward or back. The two logs have to come from the same
laptop without a restart in between. With older logs it is the time of day, and asterpipe's
arrival times say whether it was right: a position that arrived before the GPS took it means the
clock was behind. A log written by `gpspipe -w` does not say, and the report says that instead.

A crossing whose moment is more than two seconds in doubt is left without coordinates, with the
reason: the phone held its positions back for minutes around it, its GNSS time jumped, or the
time of day was off and is all there is. `--trust-clock` places those too. A delay that every
position had cannot be told from a clock that was ahead, so when none arrived within two seconds
nothing is placed without that flag.

The street shapes still come from OpenStreetMap. `--geocode notebook.gps.txt --area Montevideo
--streets streets.jsonl` asks for them, and looks up only the lines the GPS left without
coordinates, since a line that carries them is never looked up again.

## Writing the notebook from a GPS

```bash
enodia --notebook-from-gps walk.jsonl gps.jsonl --streets streets.jsonl      # writes walk.notebook.txt
enodia --notebook-from-gps walk.jsonl gps.jsonl --streets streets.jsonl --names-from notebook.geo.txt
enodia --map-add walk.jsonl walk.notebook.txt --streets streets.jsonl --gps gps.jsonl
```

For a walk with a GPS logging beside it whose corners nobody wrote down. Each time the GPS came within
15 m of a corner in the streets file is a crossing, at the moment it was nearest, and the notebook
is written beside the walk's log with coordinates on every line. Nothing goes online, and a notebook
already there is never written over. The GPS log is read as `--geotag` reads it, the times written
are the laptop's, worked out by the same clocks, and a crossing more than two seconds in doubt is
left out and said, unless `--trust-clock` is given.

It writes corners and not every position, because a stretch between two crossings is what the map
learns by. A line for every second makes stretches a few metres long with one scan in each, under
names no other walk will have.

Where the walk left the way between two corners by more than 25 m, because it turned round halfway
down a block or cut through a square, a mark named by its date and time is added where it was
farthest off. Without it those scans would be placed on the block nobody was on. Where the GPS has
no position for more than three seconds, a corner passed then is not guessed without a mark, and the
report names the gap. The crossings are those of the walk, and the one before its first scan and the one after
its last when they were within two minutes.

If you pressed the button along the way, its marks count too:

- A mark at a corner the GPS found, or within 15 seconds of one, is that crossing and adds nothing.
- A mark within 25 m of a corner the GPS did not find, because it strayed or went silent, adds the
  crossing, at the moment you pressed. In a silence of up to 20 seconds the place is worked out from
  the positions either side. If the GPS went silent right at a corner, the mark gives the time.
- Any other mark is left out, and the report gives its line with the time, and the place if it is
  known, for you to put the name in: a silence longer than that, two corners nearly as near, or no
  corner at all.

You need not mark every corner, and one you did not mark is no less a crossing.

A corner is called by its two streets in alphabetical order, so two walks written this way agree.
`--names-from` takes a notebook with coordinates, and a corner within 8 m of one in it keeps the
name it has there. A map joins these blocks to those of an older walk by [where they
are](#two-people-one-map), whatever each calls them, so that is for your notebooks to read alike,
and for a map with corners of which it has the name and no coordinates.

The streets have to be there first. For a neighbourhood you have no file of, write a notebook with
two corners at opposite ends of it, one line each, and ask once: `--geocode corners.txt --area
Montevideo --streets streets.jsonl --surroundings` brings every named street in the box around
them, and some 300 m beyond. The corners of all of them count, and not only of the two you named.

The scans between the corners can go by the GPS too, with `--gps`, as the next section says. Without
it they are shared out by the clock, which put them 4 m from the GPS on average on [the outing it
was tried on](../samples/dolores_gps/README.md), a steady one. A phone that shares its connection is
a network that walks with you, and is worth turning off before you leave.

## Drawing a walk from its scans alone

```bash
enodia --shape walk.jsonl --svg shape.svg                                     # the way it went
enodia --shape walk.jsonl --corners corners.txt --streets streets.jsonl --svg shape.svg
```

For a walk with neither a notebook nor a GPS. From which networks were heard and when, it says each
time that the walk was back somewhere it had been, and `--svg` draws the way it went. [How that is
enough](design.md#the-way-a-walk-went-from-its-scans-alone). Nothing goes online, and nothing goes
into the map.

It takes a walk that crosses itself, round some blocks and back between them, and a long one: of the
third outing, which went at some 10 km/h, 24 minutes were enough and 20 were not. One that goes
somewhere and stays there, or is back once, does not say where it turned: the report says so,
nothing is drawn, and the exit status is 1. The same goes for one with fewer than five networks at a
time for more than a quarter of it, or with a silence of over three minutes that ends somewhere
else, as when the laptop was shut on a bus.

In the drawing:

- The line is solid near a return, which holds it where it is, and dotted where there was none and
  the way it went is more of a guess.
- A red dot is where it was back. A long red bar joins two moments that sound like one place and
  that the rest of the walk has in two, most often two corners that hear alike.
- The bar at the bottom is a minute of the walk at its usual pace, since nothing says how long a
  metre is, or which way is north, or whether it is all in a mirror.

`--corners` says all of that, from a notebook with the coordinates of four crossings or more,
written as any other and not all of them along one street. The drawing has metres then and, with
`--streets`, the streets under it. The report leaves each corner out in turn and says how far off
the others put it. Half of them is about how far off the rest of the walk is, and one that is much
farther off than the others is probably written down wrong.

## Placing the scans by a GPS

```bash
enodia --reconcile walk.jsonl notebook.geo.txt --streets streets.jsonl --gps gps.jsonl
enodia --map-add walk.jsonl notebook.geo.txt --streets streets.jsonl --gps gps.jsonl
```

For any walk with a GPS logging beside it, whoever wrote its notebook: you, the button or
`--notebook-from-gps`. The notebook says which block each scan was on, and the GPS says where on it.
Each scan goes to the point of its block nearest to where the GPS was, so a minute stood at a
traffic light stays at the traffic light instead of being spread along the block. The crossings need
coordinates, which `--geocode` and `--geotag` write.

A scan the GPS cannot place is shared out as `--pace` says, between the nearest scans it did place
or the crossings. The report counts them by reason:

- the GPS had no position then, or gave its own error as over 25 m;
- the clocks leave the moment in doubt, judged as `--geotag` judges them (`--trust-clock` uses them
  anyway);
- the GPS was over 25 m from the block. Many of these mean the notebook is missing a corner, or has
  one at the wrong time;
- the crossings have no coordinates, or are both one place.

The map is written as it always was, so outings with a GPS and without one go into the same map. An
outing already in it is not added again, and goes in by the GPS with `--replace`.

It is worth most when you stopped. On [the outing it was tried on](../samples/dolores_gps/README.md),
covered at an even pace, it placed later scans no better than the clock did.
[Design](design.md#a-gps-beside-the-walk-never-in-it) has the numbers.

## What is spoken

Every message is printed as `Say (Silent: ...) > text`. Events are spoken. The per-cycle status
is only printed unless you pass `--say-status`.

| Message | Spoken by default | With `--say-status` |
|---|---|---|
| "Now connected to ..." and "Now disconnected" | yes | yes |
| "Roaming on ...", between access points of one network | no, printed only | yes |
| "New network found", or "12 new networks" and "2 open" | yes | yes |
| The names of the new networks: all of them up to `--say-names` per cycle (default 3), only the open ones past that | yes, as many as speech keeps up with | same |
| "Interface not found.", at every cycle of a walk that has had no Wi-Fi interface to scan with yet, each of them written as a failed scan | yes | yes |
| "Radio blocked on wlan0", when rfkill has the Wi-Fi radio switched off, and then "Still no scan" and "Scanning again" as for any failed scan | yes | yes |
| "Scan failed on wlan0", then "Still no scan on wlan0" once a minute while it lasts, then "Scanning again on wlan0". A card that went away half way is one of these | yes | yes |
| "Closing the lid may suspend the laptop", at the start of a run that [cannot keep it awake](setup.md#the-lid) | yes | yes |
| "The laptop slept for 12 minutes", on waking from a suspend | yes | yes |
| "Mark 7", on each press of the headset button | yes | yes |
| At the start, "Button ready", "Button unavailable" when [you may not read it](setup.md#reading-the-headset-button), or "No headset button" when there is none, and nothing with `--button off`. "Button lost" if it goes away | yes | yes |
| "Battery at 20 percent", then at 10, while discharging | yes | yes |
| "Scanning", at the start of every cycle | no, printed only | yes |
| "Signal quality is N" | no, printed only | no, printed only. `--say-signal` says it |
| The time, at the end of every cycle, on the 24-hour clock | no, printed only | yes |
| The time every `--say-time-every` seconds, or every five minutes when it has no number, never skipped | with the flag | with the flag, instead of the per-cycle one |

Speech runs in its own thread and never holds up a scan. It is slow (espeak-ng takes nearly four
seconds just to say the time), so when there is more to say than time to say it, network names
are dropped and everything else still gets through. The per-cycle status ("Scanning", the
signal, the time) is said only when the voice is free. Said late it would be wrong, and the time
is what the notebook is written from, so a status that arrives while speech is behind is skipped
and the next cycle brings a current one. Events are never skipped.

What is about the walk itself does not wait for a network's name: a mark of the button, a scan that
failed or came back, a radio or a button that is off or gone, the battery, a suspend, and the time
of `--say-time-every`. A name that is being said is cut short for it, and the names that were
waiting are said after it. Nothing else is cut short, so a mark that comes while another is being
said waits for it.

What the engine fails to say is printed, `could not say`, with the reason, and the next thing is
tried. An engine that does not finish is ended, ten seconds and one more for each byte of the text
after it began, and what was waiting behind it is not said, since it would be late. An engine that
is not installed is the one that is given up on, `voice disabled`.

`--quiet` turns the table around: nothing about networks or connections is spoken (it is all in the
log), and what remains is the time, every cycle or every `--say-time-every` seconds, the button's
marks, and the failures, which you cannot afford to miss. `--no-hour` silences the time everywhere,
`--quiet` included: with a headset button the marks carry it, and `--quiet --no-hour` leaves nothing
but the marks and the failures. If you would rather have the time on a fixed beat,
`--say-time-every` says it every five minutes as an event, never skipped, cutting short the name it
lands in the middle of, and `--say-time-every 60` every minute. It can still be a few seconds late
behind something that is no network's name. Without the flag there is no beat.

Scans keep the interval asked for: a cycle sleeps only what is left of it after the scanning is
done. With no `--interval` the walk chooses it. Each scan sweeps a third of the channels
(`--sweep busy`, the default), and the next comes as soon as the card can take it with a fifth
of the time to spare: a second or two after the last, depending on the card. [The design
notes](design.md#the-busy-channels-more-often) say why a third, and why it is the default. Where
the daemon cannot be told which channels to sweep, that walk is the one of `--sweep all`, every
channel every five seconds, and so is one with `--no-fresh`, which reads the daemon's view every
five seconds and asks for no sweep at all. The walk says that the daemon swept every channel
only when `--sweep busy` was asked for: `--preflight` says it beforehand either way. Every
message is printed whether or not it is spoken, and the log always has every network, so
nothing is lost but the audio.

## Versioned datasets

```sh
enodia --dataset-create LOG [NOTEBOOK] --out DIRECTORY
enodia --dataset-create DATASET --dataset-version 1.1.0 --dataset-build --out DIRECTORY
enodia --dataset-info DATASET
enodia --dataset-verify DATASET
enodia --dataset-export DATASET --out DIRECTORY
enodia --dataset-list [DIRECTORY]
```

[Dataset guide and manifest fields](datasets.md). A new dataset accepts `--dataset-id`
and starts at `--dataset-version 1.0.0`. A new revision keeps the ID and needs a higher
version. A log with several outings needs `--outing TOKEN`. Add `--dataset-build` to
generate a map and report. Here `--gps` supplies a reference track for the dataset.
`--dataset-export` takes `--keep-places`, `--keep-time` and `--keep-equipment` as
[`--export-public`](#sharing-a-walk) does.

## Sharing a walk

```bash
enodia --export-public walk.jsonl notebook.txt --out published/
enodia --export-public walk.jsonl notebook.txt --ssid pseudonym         # names kept apart, not dropped
enodia --export-public walk.jsonl notebook.txt --ssid keep              # names as they are
enodia --export-public walk.jsonl notebook.txt --mac-shaped             # d2:17:43:.. rather than ap-1c8a74f992ae
enodia --export-public walk.jsonl notebook.txt --key-file ~/keys/enodia.key
enodia --export-public walk.jsonl notebook.txt --outing 3f9a2b10          # one walk of a file that holds several
enodia --export-public walk.jsonl notebook.txt --keep-places              # the streets as they are, only the networks hidden
enodia --export-public walk.jsonl notebook.txt --keep-time                # the day and the hour as they were
enodia --export-public walk.jsonl notebook.txt --keep-equipment           # what it was made with, for another to set against its own
```

Both files at once, and `--out` names the directory, `public/` by default. The directory is the
export rather than a place to put files: it is built beside where it goes and moved into place
whole. So `--out` must not already exist, not even empty, since the second run is usually the
one after somebody has read the first line by line. Two exports aimed at one directory are safe
for the same reason: the first to claim the name wins and the second is told the place is taken.
The export is written privately and opened up only when it is complete. To read it privately
before deciding whether to publish it, `chmod 700` it afterwards.

`--keep-places` leaves the crossings named and placed as they are and substitutes only the
networks, for somebody content to publish the streets they walked: the route is then on the map
for anyone to see, and so is roughly where each access point along it stands. The clock is moved
all the same, to 1970-01-01, and `--keep-time` leaves it as it was: the day and the hour of the
walk are then published with it. `--keep-equipment` leaves what the walk was made with, as the
first scan of its log says it: each card with its firmware and its antennas, the Wi-Fi daemon, the
system and its kernel, what `--equipment` said, and of every scan what it asked for, every channel
it swept and how long it took. That is what somebody with other equipment
[sets a walk of theirs against](#two-sets-of-equipment-on-one-walk), and it tells the make of the
laptop and, by the channels its card may tune to, which part of the world it was in.
[Publishing a walk](export.md) says what each choice gives up.

An `event` this does not recognise is left out of the export with the rest of its record, and a
`security` label the backends are not known to write is withheld. Both are counted in the
report. If a real walk reports withheld labels, the daemon is saying something this has not met
and the values are worth passing on.

Every export ends by searching what it is about to write for every address, network name,
interface, name of a card and street name the two source files carry, and names anything it
finds. That is a substring search over the bytes themselves, so an ordinary network name matches
something innocent and the block says so: what it is really for is the field somebody adds to the
log next year and forgets to substitute. Nothing replaces reading the file before publishing it,
which the command says too.

The key lives in `$XDG_CONFIG_HOME/enodia/export.key`, made once with permissions only its
owner can read, and it is what makes two exports months apart agree with each other. Keeping it
is the whole point. Lose it and the next export gives the same router a different name.
It is not the `cards.key` beside it, which [names the Wi-Fi cards](#on-the-walk) in your own
logs and has no part in an export. [Publishing a walk](export.md) says what the export promises,
what it cannot, and why each rule is there.

## The menu, if you would rather not remember any of this

```bash
enodia --assistant                                 # the whole workflow, one screen at a time
enodia --assistant --dir ~/walks --map other.jsonl          # over a different directory and map
enodia --assistant --log walk.jsonl                # over one file, and every walk inside it
enodia --assistant -i wlan0 --voice espeak         # and every walk it starts uses these
enodia --assistant --gps gps.jsonl --streets streets.jsonl  # and it uses these without asking
```

`--assistant` takes the configuration flags and refuses the command ones: `--preflight`,
`--reconcile`, `--map-add`, `--locate`, `--check-map`, `--geocode`, `--geotag`,
`--notebook-from-gps`, `--shape`, `--open-networks`, `--export-public` and `--button list` are
each a command of their own, and the assistant is the menu that runs them. `--compare`,
`--map-merge`, `--map-split`, `--map-diff`, `--map-upgrade`, `--map-blame` and `--check-corners`
over a whole map are commands of their own as well, and are on no screen of the menu yet. Whether a
corner of one notebook was noted late is asked from RECONCILE.
Asking for both at once exits with status 2, the way any other contradiction on the command
line does.

The screens, and where each goes:

```
ENODIA                       the machine, the suggested step, and eight ways on
  1  Start a new outing  ->  the walk, then OUTING COMPLETE
  2  Carry on            ->  the same, resuming the outing under way
  3  Reconcile           ->  WHICH OUTING -> NOTEBOOK FOR ... -> RECONCILE
  4  Add to the map      ->  WHICH OUTING -> NOTEBOOK FOR ... -> runs it
  5  Locate              ->  LOCATE: scan now, from a log's last scan, FOLLOW ALONG,
                             or go through a walk again, scan by scan
  6  Measure the map     ->  --check-map, or why there is nothing to measure yet
  7  Look at the outings ->  OUTINGS
  8  Preflight           ->  every check, and f does what --fix does
  q  Quit

NOTEBOOK FOR ...             the one written for this walk, or the ones that could be
  1  Use it              ->  GPS FOR ... -> THE STREETS -> on
  g  Write it from a GPS ->  GPS FOR ... -> THE STREETS -> WHAT TO CALL THE CORNERS -> on
```

A screen with nothing to choose is not drawn, so with no GPS log and no streets file near, the
notebook is the only question on the way to a report. What is near is the directory of the
outings, the one the map is in and the one you are in, and what a file is goes by what is in it
and not by its name.

- **GPS FOR** is `--gps`, and which log to write the notebook from. It lists the ones that were
  on during that outing, which their times say, and for how much of it. The log a running
  `asterpipe` is writing is among them wherever it is, and for as long as the menu is open after
  asterpipe has stopped.
- **THE STREETS** is `--streets`. It is asked once, since the streets are a neighbourhood's and
  not a walk's.
- **WHAT TO CALL THE CORNERS** is `--names-from`, and comes up only when the map has corners with no
  coordinates, which it knows by their names alone, and the streets file calls some of those
  otherwise.
- **FOLLOW ALONG** is `--locate --watch`. Enter draws the live map, opens it in the browser where
  there is a desktop to open it on, and keeps a log of the scans. Both go in `watch`, a directory
  beside the outings, and `--live-map FILE` puts the page anywhere else. `4` keeps the log too, and
  has the map [on the whole terminal](#following-a-run-on-the-terminal) instead of a page. `t` is
  `--travel`: it changes how you are going, on foot, by bicycle, by car or as your speed says, and
  that stays for the session. With `asterpipe up --log` running, or a GPS writing the file `--gps`
  names, the run is [set against it](#checking-a-run-against-a-gps) as well, on the page or the
  terminal and in a report when it ends, and `g` leaves it out. To work with one of those logs as
  with any outing, start the menu with `--dir` on that directory.
- **Going through a walk again** is `--locate LOG --tui`, [on the whole
  terminal](#going-through-a-run-on-the-terminal). It asks which walk, the outings and the runs that
  FOLLOW ALONG kept alike, and which GPS to set it against when one was on. A run that a GPS
  measured can be gone through as soon as its report is on the screen.

A notebook written here is named after its walk's log, as `--notebook-from-gps` names it, and
after the walk too when the log holds several.

Three keys mean the same thing everywhere. Enter takes the step the screen suggests, which on
the main menu is the one the rules picked and on every other screen is the obvious one. `b`
goes back where back is somewhere else, and `m` returns to the top from a screen where it is
not. A key that is none of these says so and asks again rather than picking the nearest.

Ctrl+C at a prompt abandons the question and returns to the menu. Ctrl+C during a walk ends the
outing and hands the menu back, with the log just written already chosen. Ctrl+D leaves.

## The ones that only make sense together

Enodia refuses a combination that cannot mean anything rather than ignoring half of it, and
says which flag is the odd one.

| flag | needs |
|---|---|
| `--area`, `--marks`, `--proxy`, `--overpass-url` | `--geocode` |
| `--max-speed` | `--geocode`, `--locate --watch`, `--locate LOG` with `--gps`, `--tui` or `--at`, `--compare` with `--map`, or `--tui` alone, and not with `--no-walking-pace` or `--travel auto` |
| `--travel` | `--locate --watch`, `--locate LOG` with `--gps`, `--tui` or `--at`, `--compare` with `--map`, `--tui` alone, or `--assistant` |
| `--out` | `--geocode`, `--geotag`, `--notebook-from-gps`, `--reconcile --check-corners`, `--export-public`, `--dataset-create` or `--dataset-export` |
| `--trust-clock` | `--geotag`, `--notebook-from-gps`, `--gps` or `--assistant` |
| `--names-from` | `--notebook-from-gps`, which needs `--streets` itself |
| `--corners` | `--shape` |
| `--ssid`, `--mac-shaped` | `--export-public` |
| `--key-file`, `--keep-places`, `--keep-time`, `--keep-equipment` | `--export-public` or `--dataset-export` |
| `--dataset-id`, `--dataset-version`, `--dataset-build` | `--dataset-create` |
| `--streets` | `--dataset-create`, `--geocode`, `--reconcile`, `--map-add`, `--notebook-from-gps`, `--shape` with `--corners`, `--live-map`, `--tui` or `--assistant` |
| `--surroundings` | `--geocode` and `--streets` |
| `--live-map` | `--locate --watch` or `--assistant` |
| `--tui` | `--locate LOG`, `--locate --watch`, or neither of them and no other command |
| `--tui-title` | `--tui` |
| `--no-walking-pace` | `--locate --watch`, `--locate LOG` with `--gps`, `--tui` or `--at`, `--compare` with `--map`, or `--tui` alone |
| `--at` | `--locate LOG` |
| `--as-recorded` | `--locate LOG` with `--gps`, `--tui` or `--at`, and none of `--travel`, `--max-speed`, `--no-walking-pace`, `--along`, `--match`, `--weigh` and `--sequence`, which are the run's |
| `--map-blame` | nothing. With words it takes no `--locate`, and with `--locate` it takes no `--watch` and no `--tui`, and a `--gps` only with `--at` |
| `--check-corners` | nothing, and it is then of every walk in the map. With `--reconcile` it is of that notebook, and takes no `--pace` or `--gps` |
| `--replace` | `--map-add` or `--map-merge` |
| `--from` | `--map-add`, `--map-merge` or `--map-split` |
| `--on`, `--copy` | `--map-split`, which needs one or more of `--outing`, `--from` and `--on` itself |
| `--card-offset` | `--check-map` |
| `--aloud` | `--preflight`, or `--assistant` for its preflight screen |
| `--fix` | `--preflight` |
| `--check-pace`, `--check-passes` | `--reconcile` |
| `--csv`, `--geojson` | `--reconcile`, and with none of its three checks |
| `--scans` | `--reconcile` with none of its three checks, or `--map-blame` with words or with `--locate` |
| `--svg` | `--reconcile` with none of its three checks, or `--shape` |
| `--path-loss` | `--reconcile`, and of its three checks only with `--check-passes` |
| `--svg-names` | `--svg`, and not with `--shape`, which draws no networks |
| `--pace` | `--dataset-create --dataset-build`, `--reconcile` or `--map-add`, and not with `--check-corners` |
| `--gps` | `--dataset-create`, `--reconcile`, `--map-add`, `--locate LOG`, `--locate --watch`, `--compare` with `--map` or `--assistant`, and not with `--check-pace` or `--check-corners` |
| `--map`, `--match`, `--weigh`, `--along`, `--sequence` | `--map-add`, `--map-merge`, `--map-split`, `--map-diff`, `--map-upgrade`, `--map-blame`, `--locate`, `--check-map`, `--compare` or `--assistant`, and with `--compare` the last four take `--map`. `--map` alone goes with `--check-corners` too |
| `--outing` | `--dataset-create`, `--reconcile`, `--map-add`, `--map-split`, `--export-public`, `--geotag`, `--notebook-from-gps`, `--shape`, `--locate LOG` or `--geocode --marks`, and only with `--map-split` can it name more than one walk |
| `--watch` | `--locate` scanning live, not `--locate LOG`, and never with `--dir` |
| `--equipment`, `--walker` | the walk, `--locate --watch` with `--log`, or `--preflight` for the walk it checks, and for a walk not with `--no-log-every-scan`, which leaves out of the log the scan that would say it. `--tui` alone and `--assistant` take it for the runs they start, and it is written by the ones that keep a log |
| `--sweep busy` | the walk, `--locate --watch` or `--preflight`, and not with `--no-fresh`, which asks for no sweep to choose channels for. A `--locate` of one scan is a first round, which sweeps every channel. Left out, `--sweep` is `busy` for those three and `all` with `--no-fresh`, and asks nothing of the other commands |

Each of those exits with status 2, the way a bad command line does.

The commands themselves do not combine either. `--preflight`, `--reconcile`, `--map-add`,
`--map-merge`, `--map-split`, `--map-diff`, `--map-upgrade`, `--map-blame`, `--check-corners`,
`--locate`, `--check-map`, `--compare`, `--geocode`, `--geotag`, `--notebook-from-gps`, `--shape`,
`--open-networks`, `--export-public` and `--button list` are each a whole run, so two of them on one
line are refused the same way, instead of one of them running and the other being dropped without a
word. Only `--locate --map-blame` is one run, which gives an answer and takes it apart, and
`--reconcile --check-corners`, which asks it of one notebook. And a number that cannot be used is
refused there too, before anything is read: `--path-loss` has to be above zero, `--interval` and
`--card-offset` have to be finite, and `--max-speed` both.

## Where things are written

Without `--log`, an outing writes to `$XDG_DATA_HOME/enodia/` (that is `~/.local/share/enodia/`
unless you set the variable), or to the directory `--dir` names, in a file named by the time it
started, and the button's marks count from one. The path is printed when the outing starts and
again when it stops, since by then the first line is long gone. `--resume` carries on with the
outing under way instead, when the newest log there was written to less than thirty minutes ago:
a laptop that ran out of battery, a walk stopped by mistake. Older than that, it starts a new
outing like any other run. The log of a GPS in the same directory was written to later than any
walk's, and is never the one carried on. `--log FILE` appends to one file of your choosing,
whatever its age, and there the marks start again from one inside the same file, so restarting
mid-outing with `--log` wants `--resume` too. The fingerprint map lives in
`$XDG_DATA_HOME/enodia/map/map.jsonl`, in a directory of its own so that `--resume` never
mistakes it for an outing's log, and `--map FILE` puts it anywhere you like.

See [the README](../README.md) for what these commands do, and [the design notes](design.md)
for why several of them refuse more than they answer.
